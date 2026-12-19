//! Positional I/O, advisory file locking, and fault-injection hooks for member disks.

use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::fs::{FileExt, MetadataExt};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use crate::error::{ObrError, Result};

/// Unique OS identity for a backing disk file (`(st_dev, st_ino)` on Unix).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub struct FileIdentity {
    pub dev: u64,
    pub ino: u64,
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
/// - Return `Ok(Some(trunc_len))` to simulate a torn write of `trunc_len` bytes followed by power loss.
/// - Return `Err(ObrError::SimulatedPowerCut(_))` to abort before writing any bytes.
pub type WriteHook = Arc<dyn Fn(WriteKind, &str, u64) -> Result<Option<usize>> + Send + Sync>;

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
}

impl LockedMember {
    /// Open and acquire a non-blocking `flock` (exclusive for R/W, shared for RO).
    pub fn open_locked(path: &Path, read_only: bool) -> Result<(File, FileIdentity, u64, PathBuf)> {
        let canonical = std::fs::canonicalize(path)?;
        let file = if read_only {
            OpenOptions::new().read(true).open(&canonical)?
        } else {
            OpenOptions::new().read(true).write(true).open(&canonical)?
        };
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
        let id = FileIdentity {
            dev: meta.dev(),
            ino: meta.ino(),
        };
        Ok((file, id, meta.len(), canonical))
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
        Self {
            path,
            disk_uuid,
            total_chunks,
            block_size,
            data_arena_offset,
            identity,
            file,
            read_only,
        }
    }

    /// Positional exact read (`pread` loop handling partial reads).
    pub fn read_exact_at(&self, offset: u64, len: usize) -> Result<Vec<u8>> {
        let mut buf = vec![0u8; len];
        read_exact_file_at(&self.file, offset, &mut buf)?;
        Ok(buf)
    }

    /// Positional complete write (`pwrite` loop handling short writes) + optional `sync_data`.
    pub fn write_all_at(&self, offset: u64, data: &[u8], fsync: bool) -> Result<()> {
        if self.read_only {
            return Err(ObrError::Fenced(format!(
                "member {} is opened read-only",
                self.path.display()
            )));
        }
        write_all_file_at(&self.file, offset, data, fsync)
    }

    pub fn read_chunk(&self, chunk_idx: u64) -> Result<Vec<u8>> {
        if chunk_idx >= self.total_chunks {
            return Err(ObrError::InvalidFormat(format!(
                "chunk {chunk_idx} out of range for disk {} (total {})",
                self.disk_uuid, self.total_chunks
            )));
        }
        let off = self
            .data_arena_offset
            .checked_add(chunk_idx * u64::from(self.block_size))
            .ok_or_else(|| ObrError::InvalidFormat("chunk offset overflow".into()))?;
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
                self.disk_uuid, self.total_chunks
            )));
        }
        let off = self
            .data_arena_offset
            .checked_add(chunk_idx * u64::from(self.block_size))
            .ok_or_else(|| ObrError::InvalidFormat("chunk offset overflow".into()))?;
        self.write_all_at(off, data, fsync)
    }

    pub fn sync_all(&self) -> Result<()> {
        self.file.sync_all()?;
        Ok(())
    }
}

impl Drop for LockedMember {
    fn drop(&mut self) {
        // Explicitly unlock the open file description on drop so concurrent `fork()`
        // in another thread cannot briefly extend the `flock` lifetime before `exec()`.
        // SAFETY: `self.file.as_raw_fd()` is a valid open descriptor until `self.file` drops.
        unsafe {
            libc::flock(self.file.as_raw_fd(), libc::LOCK_UN);
        }
    }
}

pub fn read_exact_file_at(file: &File, offset: u64, buf: &mut [u8]) -> Result<()> {
    let mut read = 0;
    while read < buf.len() {
        let n = file.read_at(&mut buf[read..], offset + read as u64)?;
        if n == 0 {
            return Err(ObrError::Io(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                format!(
                    "short positional read at offset {} (got {read} of {} bytes)",
                    offset,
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
        let n = file.write_at(&data[written..], offset + written as u64)?;
        if n == 0 {
            return Err(ObrError::Io(io::Error::new(
                io::ErrorKind::WriteZero,
                format!("zero-byte positional write at offset {}", offset + written as u64),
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
    ordered[..ordered.len() - redundancy].iter().sum()
}
