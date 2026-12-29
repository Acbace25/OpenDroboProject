//! Positional I/O, advisory file locking, checked geometry math, and fault-injection hooks.

use std::fs::{File, OpenOptions};
use std::io;
#[cfg(unix)]
use std::os::fd::AsRawFd;
#[cfg(unix)]
use std::os::unix::fs::{FileExt, MetadataExt};
#[cfg(windows)]
use std::os::windows::fs::FileExt;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::error::{ObrError, Result};

/// Unique OS identity for a backing disk file (`(st_dev, st_ino)` on Unix,
/// `(volume_serial, file_index)` on Windows).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct FileIdentity {
    pub dev: u64,
    pub ino: u64,
}

#[cfg(windows)]
mod win_fs {
    use std::ffi::c_void;
    use std::fs::File;
    use std::io;
    use std::os::windows::io::AsRawHandle;

    pub const LOCKFILE_FAIL_IMMEDIATELY: u32 = 0x0000_0001;
    pub const LOCKFILE_EXCLUSIVE_LOCK: u32 = 0x0000_0002;
    pub const ERROR_LOCK_VIOLATION: i32 = 33;
    // Matches Python `beyondraid/open_beyondraid/pool.py` so Rust and Python
    // share the same mandatory-lock sentinel outside normal data-arena I/O.
    const SENTINEL_OFFSET_LOW: u32 = 0;
    const SENTINEL_OFFSET_HIGH: u32 = (1u64 << 60 >> 32) as u32;

    #[repr(C)]
    struct Overlapped {
        internal: usize,
        internal_high: usize,
        offset: u32,
        offset_high: u32,
        h_event: *mut c_void,
    }

    #[repr(C)]
    struct ByHandleFileInformation {
        file_attributes: u32,
        creation_time: [u32; 2],
        last_access_time: [u32; 2],
        last_write_time: [u32; 2],
        volume_serial_number: u32,
        file_size_high: u32,
        file_size_low: u32,
        number_of_links: u32,
        file_index_high: u32,
        file_index_low: u32,
    }

    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn LockFileEx(
            h_file: *mut c_void,
            dw_flags: u32,
            dw_reserved: u32,
            n_number_of_bytes_to_lock_low: u32,
            n_number_of_bytes_to_lock_high: u32,
            lp_overlapped: *mut Overlapped,
        ) -> i32;
        fn UnlockFileEx(
            h_file: *mut c_void,
            dw_reserved: u32,
            n_number_of_bytes_to_unlock_low: u32,
            n_number_of_bytes_to_unlock_high: u32,
            lp_overlapped: *mut Overlapped,
        ) -> i32;
        fn GetFileInformationByHandle(
            h_file: *mut c_void,
            lp_file_information: *mut ByHandleFileInformation,
        ) -> i32;
    }

    fn sentinel_overlapped() -> Overlapped {
        Overlapped {
            internal: 0,
            internal_high: 0,
            offset: SENTINEL_OFFSET_LOW,
            offset_high: SENTINEL_OFFSET_HIGH,
            h_event: std::ptr::null_mut(),
        }
    }

    pub fn lock_file(file: &File, read_only: bool) -> io::Result<()> {
        let flags = if read_only {
            LOCKFILE_FAIL_IMMEDIATELY
        } else {
            LOCKFILE_FAIL_IMMEDIATELY | LOCKFILE_EXCLUSIVE_LOCK
        };
        let mut overlapped = sentinel_overlapped();
        // SAFETY: `file.as_raw_handle()` is valid for the borrow duration and
        // `overlapped` points to a properly initialized `OVERLAPPED` struct.
        let ok = unsafe { LockFileEx(file.as_raw_handle(), flags, 0, 1, 0, &mut overlapped) };
        if ok == 0 {
            Err(io::Error::last_os_error())
        } else {
            Ok(())
        }
    }

    pub fn unlock_file(file: &File) {
        let mut overlapped = sentinel_overlapped();
        // SAFETY: `file.as_raw_handle()` is valid until `file` drops and
        // `overlapped` matches the sentinel byte range acquired in `lock_file`.
        unsafe {
            UnlockFileEx(file.as_raw_handle(), 0, 1, 0, &mut overlapped);
        }
    }

    pub fn file_identity(file: &File) -> io::Result<(u64, u64)> {
        let mut info = std::mem::MaybeUninit::<ByHandleFileInformation>::zeroed();
        // SAFETY: `file.as_raw_handle()` is valid and `info` points to writable
        // memory matching Windows' `BY_HANDLE_FILE_INFORMATION` layout.
        let ok = unsafe { GetFileInformationByHandle(file.as_raw_handle(), info.as_mut_ptr()) };
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        // SAFETY: `GetFileInformationByHandle` returned nonzero, initializing `info`.
        let info = unsafe { info.assume_init() };
        let dev = u64::from(info.volume_serial_number);
        let ino = (u64::from(info.file_index_high) << 32) | u64::from(info.file_index_low);
        Ok((dev, ino))
    }
}

/// Event kind passed to optional power-cut fault-injection hooks.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WriteKind {
    Chunk,
    MetaPage,
    Superblock,
}

/// Fault-injection hook used in deterministic chaos/power-cut tests.
///
/// - Return `Ok(None)` to allow the full write normally.
/// - On `WriteKind::Superblock`, return `Ok(Some(trunc_len))` to simulate a torn superblock
///   write of `trunc_len` bytes followed by power loss. (For `Chunk` / `MetaPage`, `Ok(Some(_))`
///   is treated as `Ok(None)` — return `Err(ObrError::SimulatedPowerCut(_))` to abort a chunk write.)
/// - Return `Err(ObrError::SimulatedPowerCut(_))` to abort before writing any bytes.
pub type WriteHook = Arc<dyn Fn(WriteKind, &str, u64) -> Result<Option<usize>> + Send + Sync>;

/// UTF-8-safe display truncation for disk UUIDs and identifiers.
pub fn short_id(s: &str, max_chars: usize) -> String {
    s.chars().take(max_chars).collect()
}

/// One block-aligned slice produced by [`BlockRangeIter`].
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct BlockSlice {
    pub block_idx: u64,
    pub in_block_offset: usize,
    pub len: usize,
    pub buf_offset: usize,
}

/// Checked byte-range splitter over fixed-size blocks (shared by OBR1 and OBR2).
pub struct BlockRangeIter {
    pos: u64,
    end: u64,
    buf_pos: usize,
    block_size: u64,
}

impl BlockRangeIter {
    pub fn new(offset: u64, length: usize, block_size: u32, virtual_size: u64) -> Result<Self> {
        let bs = u64::from(block_size);
        if bs == 0 {
            return Err(ObrError::InvalidArgument("block_size cannot be 0".into()));
        }
        let end = offset
            .checked_add(length as u64)
            .ok_or_else(|| ObrError::InvalidArgument("offset + length overflow".into()))?;
        if end > virtual_size {
            return Err(ObrError::NoSpace(format!(
                "I/O range exceeds virtual_size ({end} > {virtual_size})"
            )));
        }
        Ok(Self {
            pos: offset,
            end,
            buf_pos: 0,
            block_size: bs,
        })
    }

    pub fn end(&self) -> u64 {
        self.end
    }
}

impl Iterator for BlockRangeIter {
    type Item = BlockSlice;

    fn next(&mut self) -> Option<Self::Item> {
        if self.pos >= self.end {
            return None;
        }
        let block_idx = self.pos / self.block_size;
        let in_block_offset = (self.pos % self.block_size) as usize;
        let max_in_block = (self.block_size as usize) - in_block_offset;
        let rem = (self.end - self.pos) as usize;
        let len = max_in_block.min(rem);
        let buf_offset = self.buf_pos;
        self.pos += len as u64;
        self.buf_pos += len;
        Some(BlockSlice {
            block_idx,
            in_block_offset,
            len,
            buf_offset,
        })
    }
}

/// Verify that `data_arena_offset + total_chunks * block_size <= file_len` without overflow.
pub fn validate_backing_geometry(
    path: &Path,
    file_len: u64,
    data_arena_offset: u64,
    total_chunks: u64,
    block_size: u32,
) -> Result<()> {
    let arena_bytes = total_chunks
        .checked_mul(u64::from(block_size))
        .ok_or_else(|| ObrError::InvalidFormat("member total_chunks * block_size overflow".into()))?;
    let required_len = data_arena_offset
        .checked_add(arena_bytes)
        .ok_or_else(|| ObrError::InvalidFormat("member arena end offset overflow".into()))?;
    if required_len > file_len {
        return Err(ObrError::InvalidFormat(format!(
            "Member {} is shorter ({file_len} B) than header declares ({required_len} B for {total_chunks} chunks)",
            path.display()
        )));
    }
    Ok(())
}

/// An open, locked member disk handle performing strictly positional `pread`/`pwrite` I/O.
#[derive(Debug)]
pub struct LockedMember {
    pub path: PathBuf,
    pub disk_uuid: String,
    pub total_chunks: u64,
    pub block_size: u32,
    pub data_arena_offset: u64,
    pub identity: FileIdentity,
    file: File,
    read_only: bool,
    locked: bool,
}

impl LockedMember {
    /// Open and acquire a non-blocking advisory lock (exclusive for R/W, shared for RO).
    pub fn open_locked(path: &Path, read_only: bool) -> Result<(File, FileIdentity, u64, PathBuf)> {
        let canonical = std::fs::canonicalize(path)?;
        let file = if read_only {
            OpenOptions::new().read(true).open(&canonical)?
        } else {
            OpenOptions::new().read(true).write(true).open(&canonical)?
        };
        #[cfg(unix)]
        let id = {
            let op = if read_only {
                libc::LOCK_SH | libc::LOCK_NB
            } else {
                libc::LOCK_EX | libc::LOCK_NB
            };
            // SAFETY: `file.as_raw_fd()` is a valid open descriptor owned by `file`.
            let rc = unsafe { libc::flock(file.as_raw_fd(), op) };
            if rc != 0 {
                let err = io::Error::last_os_error();
                if err.kind() == io::ErrorKind::WouldBlock
                    || err.raw_os_error() == Some(libc::EWOULDBLOCK)
                    || err.raw_os_error() == Some(libc::EAGAIN)
                {
                    return Err(ObrError::Locked(canonical.display().to_string()));
                }
                return Err(ObrError::Io(err));
            }
            let meta = file.metadata()?;
            FileIdentity {
                dev: meta.dev(),
                ino: meta.ino(),
            }
        };
        #[cfg(windows)]
        let id = {
            if let Err(err) = win_fs::lock_file(&file, read_only) {
                if err.kind() == io::ErrorKind::WouldBlock
                    || err.raw_os_error() == Some(win_fs::ERROR_LOCK_VIOLATION)
                {
                    return Err(ObrError::Locked(canonical.display().to_string()));
                }
                return Err(ObrError::Io(err));
            }
            let (dev, ino) = win_fs::file_identity(&file)?;
            FileIdentity { dev, ino }
        };
        let len = file.metadata()?.len();
        Ok((file, id, len, canonical))
    }

    /// Open strictly read-only WITHOUT acquiring an advisory lock (for forensic recovery /
    /// live-inspection when another process holds an exclusive lock).
    pub fn open_read_only_unlocked(path: &Path) -> Result<(File, FileIdentity, u64, PathBuf)> {
        let canonical = std::fs::canonicalize(path)?;
        let file = OpenOptions::new().read(true).open(&canonical)?;
        #[cfg(unix)]
        let id = {
            let meta = file.metadata()?;
            FileIdentity {
                dev: meta.dev(),
                ino: meta.ino(),
            }
        };
        #[cfg(windows)]
        let id = {
            let (dev, ino) = win_fs::file_identity(&file)?;
            FileIdentity { dev, ino }
        };
        let len = file.metadata()?.len();
        Ok((file, id, len, canonical))
    }

    pub fn from_open(
        path: PathBuf,
        disk_uuid: String,
        total_chunks: u64,
        block_size: u32,
        data_arena_offset: u64,
        identity: FileIdentity,
        file: File,
        read_only: bool,
    ) -> Self {
        Self::from_open_with_lock(
            path,
            disk_uuid,
            total_chunks,
            block_size,
            data_arena_offset,
            identity,
            file,
            read_only,
            true,
        )
    }

    #[allow(clippy::too_many_arguments)]
    pub fn from_open_with_lock(
        path: PathBuf,
        disk_uuid: String,
        total_chunks: u64,
        block_size: u32,
        data_arena_offset: u64,
        identity: FileIdentity,
        file: File,
        read_only: bool,
        locked: bool,
    ) -> Self {
        Self {
            path,
            disk_uuid,
            total_chunks,
            block_size,
            data_arena_offset,
            identity,
            file,
            read_only,
            locked,
        }
    }

    /// Checked conversion from logical chunk index to byte offset within the member file.
    pub fn chunk_offset(&self, chunk_idx: u64) -> Result<u64> {
        if chunk_idx >= self.total_chunks {
            return Err(ObrError::InvalidFormat(format!(
                "chunk {chunk_idx} out of range for disk {} (total {})",
                short_id(&self.disk_uuid, 8),
                self.total_chunks
            )));
        }
        let byte_off = chunk_idx
            .checked_mul(u64::from(self.block_size))
            .ok_or_else(|| ObrError::InvalidFormat("chunk_idx * block_size overflow".into()))?;
        self.data_arena_offset
            .checked_add(byte_off)
            .ok_or_else(|| ObrError::InvalidFormat("chunk offset overflow".into()))
    }

    /// Positional exact read (`pread` loop handling partial reads).
    pub fn read_exact_at(&self, offset: u64, len: usize) -> Result<Vec<u8>> {
        let mut buf = vec![0u8; len];
        read_exact_file_at(&self.file, offset, &mut buf)?;
        Ok(buf)
    }

    /// Positional complete write (`pwrite` loop handling short writes) + optional `sync_all`.
    pub fn write_all_at(&self, offset: u64, data: &[u8], fsync: bool) -> Result<()> {
        if self.read_only {
            return Err(ObrError::ReadOnly(format!(
                "member {} is opened read-only",
                self.path.display()
            )));
        }
        write_all_file_at(&self.file, offset, data, fsync)
    }

    pub fn read_chunk(&self, chunk_idx: u64) -> Result<Vec<u8>> {
        let off = self.chunk_offset(chunk_idx)?;
        self.read_exact_at(off, self.block_size as usize)
    }

    pub fn write_chunk(&self, chunk_idx: u64, data: &[u8], fsync: bool) -> Result<()> {
        if data.len() != self.block_size as usize {
            return Err(ObrError::InvalidArgument(format!(
                "chunk must be exactly {} bytes (got {})",
                self.block_size,
                data.len()
            )));
        }
        if chunk_idx >= self.total_chunks {
            return Err(ObrError::NoSpace(format!(
                "chunk {chunk_idx} exceeds disk {} capacity ({})",
                short_id(&self.disk_uuid, 8),
                self.total_chunks
            )));
        }
        let off = self.chunk_offset(chunk_idx)?;
        self.write_all_at(off, data, fsync)
    }

    pub fn sync_all(&self) -> Result<()> {
        self.file.sync_all()?;
        Ok(())
    }

    /// Propagate physical TRIM / hole-punch (`FALLOC_FL_PUNCH_HOLE` on Linux) for a freed chunk
    /// so sparse backing files and SSDs reclaim space cleanly without changing file length.
    pub fn punch_hole_chunk(&self, chunk: u64) -> Result<bool> {
        if self.read_only {
            return Err(ObrError::ReadOnly(format!(
                "Cannot TRIM/punch hole on read-only disk {}",
                self.path.display()
            )));
        }
        if chunk >= self.total_chunks {
            return Err(ObrError::InvalidArgument(format!(
                "Chunk {chunk} out of range (total_chunks={})",
                self.total_chunks
            )));
        }
        let off = self
            .data_arena_offset
            .checked_add(chunk.saturating_mul(u64::from(self.block_size)))
            .ok_or_else(|| ObrError::InvalidArgument("chunk offset overflow".into()))?;
        #[cfg(target_os = "linux")]
        {
            // SAFETY: `self.file.as_raw_fd()` is an open writable file descriptor owned by `self`.
            let rc = unsafe {
                libc::fallocate(
                    self.file.as_raw_fd(),
                    libc::FALLOC_FL_PUNCH_HOLE | libc::FALLOC_FL_KEEP_SIZE,
                    off as libc::off_t,
                    self.block_size as libc::off_t,
                )
            };
            if rc == 0 {
                return Ok(true);
            }
            let err = io::Error::last_os_error();
            // Filesystems that don't support hole-punching return EOPNOTSUPP/ENOSYS — treat gracefully!
            if matches!(
                err.raw_os_error(),
                Some(libc::EOPNOTSUPP) | Some(libc::ENOSYS) | Some(libc::EINVAL)
            ) {
                return Ok(false);
            }
            return Err(ObrError::Io(err));
        }
        #[cfg(not(target_os = "linux"))]
        {
            let _ = off;
            Ok(false)
        }
    }
}

impl Drop for LockedMember {
    fn drop(&mut self) {
        if !self.locked {
            return;
        }
        // Explicitly release the lock on drop (on Unix so concurrent `fork()`
        // in another thread cannot briefly extend `flock` before `exec()`).
        #[cfg(unix)]
        // SAFETY: `self.file.as_raw_fd()` is a valid open descriptor until `self.file` drops.
        unsafe {
            libc::flock(self.file.as_raw_fd(), libc::LOCK_UN);
        }
        #[cfg(windows)]
        win_fs::unlock_file(&self.file);
    }
}

#[cfg(unix)]
fn read_at_platform(file: &File, buf: &mut [u8], pos: u64) -> io::Result<usize> {
    file.read_at(buf, pos)
}

#[cfg(windows)]
fn read_at_platform(file: &File, buf: &mut [u8], pos: u64) -> io::Result<usize> {
    file.seek_read(buf, pos)
}

#[cfg(unix)]
fn write_at_platform(file: &File, buf: &[u8], pos: u64) -> io::Result<usize> {
    file.write_at(buf, pos)
}

#[cfg(windows)]
fn write_at_platform(file: &File, buf: &[u8], pos: u64) -> io::Result<usize> {
    file.seek_write(buf, pos)
}

pub fn read_exact_file_at(file: &File, offset: u64, buf: &mut [u8]) -> Result<()> {
    let mut read = 0;
    while read < buf.len() {
        let pos = offset
            .checked_add(read as u64)
            .ok_or_else(|| ObrError::InvalidFormat("positional read offset overflow".into()))?;
        let n = match read_at_platform(file, &mut buf[read..], pos) {
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e.into()),
        };
        if n == 0 {
            return Err(ObrError::Io(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                format!(
                    "short positional read at offset {offset} (got {read} of {} bytes)",
                    buf.len()
                ),
            )));
        }
        read += n;
    }
    Ok(())
}

pub fn write_all_file_at(file: &File, offset: u64, data: &[u8], fsync: bool) -> Result<()> {
    let mut written = 0;
    while written < data.len() {
        let pos = offset
            .checked_add(written as u64)
            .ok_or_else(|| ObrError::InvalidFormat("positional write offset overflow".into()))?;
        let n = match write_at_platform(file, &data[written..], pos) {
            Ok(n) => n,
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            Err(e) => return Err(e.into()),
        };
        if n == 0 {
            return Err(ObrError::Io(io::Error::new(
                io::ErrorKind::WriteZero,
                format!("zero-byte positional write at offset {pos}"),
            )));
        }
        written += n;
    }
    if fsync {
        file.sync_all()?;
    }
    Ok(())
}

/// Drobo-style mixed-drive usable chunk capacity:
/// sum of all drive chunk counts minus the `redundancy` largest drives.
pub fn calc_usable_chunks(chunk_counts: &[u64], redundancy: usize) -> u64 {
    if chunk_counts.len() <= redundancy {
        return 0;
    }
    let mut ordered = chunk_counts.to_vec();
    ordered.sort_unstable();
    ordered[..ordered.len() - redundancy]
        .iter()
        .copied()
        .fold(0u64, u64::saturating_add)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn locked_member_enforces_shared_exclusive_locks_and_positional_io() {
        let tmp = tempfile::tempdir().unwrap();
        let path = tmp.path().join("member.img");
        std::fs::write(&path, vec![0u8; 64 * 1024]).unwrap();

        let (rw_file, rw_id, len, canon) = LockedMember::open_locked(&path, false).unwrap();
        assert_eq!(len, 64 * 1024);
        assert!(matches!(
            LockedMember::open_locked(&path, false),
            Err(ObrError::Locked(_))
        ));
        assert!(matches!(
            LockedMember::open_locked(&path, true),
            Err(ObrError::Locked(_))
        ));

        let rw = LockedMember::from_open(
            canon,
            "test-disk".into(),
            12,
            4096,
            4096,
            rw_id,
            rw_file,
            false,
        );
        let payload = vec![0xA5u8; 4096];
        rw.write_chunk(3, &payload, false).unwrap();
        assert_eq!(rw.read_chunk(3).unwrap(), payload);
        drop(rw);

        let (ro1_file, ro1_id, _, ro1_canon) = LockedMember::open_locked(&path, true).unwrap();
        let (ro2_file, ro2_id, _, ro2_canon) = LockedMember::open_locked(&path, true).unwrap();
        assert_eq!(ro1_id, rw_id);
        assert_eq!(ro2_id, rw_id);
        assert!(matches!(
            LockedMember::open_locked(&path, false),
            Err(ObrError::Locked(_))
        ));

        let ro1 = LockedMember::from_open(
            ro1_canon,
            "test-disk".into(),
            12,
            4096,
            4096,
            ro1_id,
            ro1_file,
            true,
        );
        let ro2 = LockedMember::from_open(
            ro2_canon,
            "test-disk".into(),
            12,
            4096,
            4096,
            ro2_id,
            ro2_file,
            true,
        );
        assert_eq!(ro1.read_chunk(3).unwrap(), payload);
        assert_eq!(ro2.read_chunk(3).unwrap(), payload);
        drop(ro1);
        drop(ro2);

        let (file_again, id_again, _, _) = LockedMember::open_locked(&path, false).unwrap();
        assert_eq!(id_again, rw_id);
        let member_again = LockedMember::from_open(
            path,
            "test-disk".into(),
            12,
            4096,
            4096,
            id_again,
            file_again,
            false,
        );
        assert_eq!(member_again.read_chunk(3).unwrap(), payload);
    }
}
