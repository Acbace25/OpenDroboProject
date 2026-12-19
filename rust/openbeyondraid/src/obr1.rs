//! Byte-compatible Rust implementation of OpenBeyondRAID v1 (`OBR1`).
//!
//! Interoperates 100% bidirectionally with Python `beyondraid.open_beyondraid.OpenBeyondRaidPool`:
//! - `OBR1DISK` 4 KiB headers (`CRC32C` over bytes `0..56`)
//! - `OBR1SB01` A/B alternating 64 KiB CoW superblocks (and legacy `OBR1SB00` read support)
//! - Order-independent highest-generation split-brain detection & uncommitted `add_disk` recovery
//! - Live handle fencing on partial publish, exclusive/shared `flock`, positional `pread`/`pwrite`
//! - Mixed-size free-space-weighted allocation, `Mirror2`/`Mirror3`/`XOR`/`RS_PQ`, atomic SDR↔DDR relayout

use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::path::Path;

use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::block_pool::{
    BlockPool, PoolFormat, PoolSummary, RebalanceReport, RebuildReport, RelayoutReport, ScrubReport,
};
use crate::disk::{calc_usable_chunks, read_exact_file_at, write_all_file_at, FileIdentity, LockedMember, WriteHook, WriteKind};
use crate::error::{ObrError, Result};
use crate::parity::{crc32c, rs_encode_pq, rs_recover_pq, xor_into};

pub const DISK_MAGIC: &[u8; 8] = b"OBR1DISK";
pub const SB_MAGIC_V0: &[u8; 8] = b"OBR1SB00";
pub const SB_MAGIC_V1: &[u8; 8] = b"OBR1SB01";
pub const FORMAT_VERSION: u32 = 1;

pub const DISK_HEADER_SIZE: usize = 4096;
pub const SB_SLOT_SIZE: usize = 65536;
pub const SB_SLOT_A_OFFSET: u64 = 0x1000;
pub const SB_SLOT_B_OFFSET: u64 = SB_SLOT_A_OFFSET + SB_SLOT_SIZE as u64;
pub const DATA_ARENA_OFFSET: u64 = SB_SLOT_B_OFFSET + SB_SLOT_SIZE as u64; // 0x21000

/// Parsed 4 KiB `OBR1DISK` header.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Obr1DiskHeader {
    pub pool_uuid: String,
    pub disk_uuid: String,
    pub block_size: u32,
    pub total_chunks: u32,
    pub redundancy: u32,
}

/// Column placement entry inside a committed OBR1 stripe (alphabetical field order matches Python JSON).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr1Col {
    pub chunk: u64,
    pub crc: u32,
    pub disk: String,
    pub role: String,
}

/// Logical stripe descriptor inside OBR1 superblock JSON.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr1Stripe {
    pub cols: Vec<Obr1Col>,
    pub k: usize,
    pub mode: String,
}

/// Committed OBR1 superblock JSON state.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr1State {
    pub disks: BTreeMap<String, u64>,
    #[serde(default = "default_redundancy")]
    pub redundancy: usize,
    pub stripes: BTreeMap<String, Obr1Stripe>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub virtual_size: Option<u64>,
}

fn default_redundancy() -> usize {
    1
}

/// Options for creating or opening an `Obr1Pool`.
#[derive(Clone, Default)]
pub struct Obr1OpenOptions {
    pub fsync: bool,
    pub read_only: bool,
    pub write_hook: Option<WriteHook>,
}

impl Obr1OpenOptions {
    pub fn durable() -> Self {
        Self {
            fsync: true,
            read_only: false,
            write_hook: None,
        }
    }

    pub fn read_only() -> Self {
        Self {
            fsync: false,
            read_only: true,
            write_hook: None,
        }
    }
}

pub fn pack_disk_header(
    pool_uuid: &[u8; 16],
    disk_uuid: &[u8; 16],
    block_size: u32,
    total_chunks: u32,
    redundancy: u32,
) -> Vec<u8> {
    let mut raw = vec![0u8; DISK_HEADER_SIZE];
    raw[0..8].copy_from_slice(DISK_MAGIC);
    raw[8..12].copy_from_slice(&FORMAT_VERSION.to_le_bytes());
    raw[12..28].copy_from_slice(pool_uuid);
    raw[28..44].copy_from_slice(disk_uuid);
    raw[44..48].copy_from_slice(&block_size.to_le_bytes());
    raw[48..52].copy_from_slice(&total_chunks.to_le_bytes());
    raw[52..56].copy_from_slice(&redundancy.to_le_bytes());
    let crc = crc32c(&raw[0..56]);
    raw[56..60].copy_from_slice(&crc.to_le_bytes());
    raw
}

pub fn parse_disk_header(raw: &[u8]) -> Result<Obr1DiskHeader> {
    if raw.len() < 60 {
        return Err(ObrError::InvalidFormat("Truncated OBR1 disk header".into()));
    }
    if &raw[0..8] != DISK_MAGIC {
        return Err(ObrError::InvalidFormat(format!(
            "Not an OBR1 disk (magic={:?})",
            &raw[0..8]
        )));
    }
    let ver = u32::from_le_bytes(raw[8..12].try_into().unwrap());
    if ver != FORMAT_VERSION {
        return Err(ObrError::InvalidFormat(format!(
            "Unsupported OBR1 disk format version {ver}"
        )));
    }
    let stored_crc = u32::from_le_bytes(raw[56..60].try_into().unwrap());
    let calc = crc32c(&raw[0..56]);
    if calc != stored_crc {
        return Err(ObrError::Integrity(format!(
            "OBR1 disk header CRC32C mismatch (0x{calc:08X} != 0x{stored_crc:08X})"
        )));
    }
    let pool_u = Uuid::from_bytes(raw[12..28].try_into().unwrap()).simple().to_string();
    let disk_u = Uuid::from_bytes(raw[28..44].try_into().unwrap()).simple().to_string();
    let block_size = u32::from_le_bytes(raw[44..48].try_into().unwrap());
    let total_chunks = u32::from_le_bytes(raw[48..52].try_into().unwrap());
    let redundancy = u32::from_le_bytes(raw[52..56].try_into().unwrap());
    if block_size == 0 || (block_size & (block_size - 1)) != 0 {
        return Err(ObrError::InvalidFormat(format!(
            "Invalid OBR1 block_size {block_size}"
        )));
    }
    Ok(Obr1DiskHeader {
        pool_uuid: pool_u,
        disk_uuid: disk_u,
        block_size,
        total_chunks,
        redundancy,
    })
}

/// Serialize `OBR1SB01` (header + JSON payload + trailing CRC32C over `[0, 20 + plen)`).
pub fn pack_superblock(generation: u64, state: &Obr1State) -> Result<Vec<u8>> {
    let payload = serde_json::to_vec(state)?;
    if payload.is_empty() || payload.len() > SB_SLOT_SIZE - 24 {
        return Err(ObrError::NoSpace(format!(
            "OBR1 superblock JSON exceeds 64 KiB slot ({} B > {} B)",
            payload.len(),
            SB_SLOT_SIZE - 24
        )));
    }
    let mut raw = vec![0u8; SB_SLOT_SIZE];
    raw[0..8].copy_from_slice(SB_MAGIC_V1);
    raw[8..16].copy_from_slice(&generation.to_le_bytes());
    raw[16..20].copy_from_slice(&(payload.len() as u32).to_le_bytes());
    raw[20..20 + payload.len()].copy_from_slice(&payload);
    let crc = crc32c(&raw[0..20 + payload.len()]);
    raw[20 + payload.len()..24 + payload.len()].copy_from_slice(&crc.to_le_bytes());
    Ok(raw)
}

/// Parse either `OBR1SB01` or legacy `OBR1SB00` with strict slot parity `(gen & 1) == slot_idx`.
pub fn parse_superblock(raw: &[u8], slot_idx: u64) -> Option<(u64, Obr1State, serde_json::Value)> {
    if raw.len() < 24 {
        return None;
    }
    let magic = &raw[0..8];
    let generation = u64::from_le_bytes(raw[8..16].try_into().unwrap());
    let plen = u32::from_le_bytes(raw[16..20].try_into().unwrap()) as usize;
    if (generation & 1) != slot_idx || plen == 0 || 24 + plen > raw.len().min(SB_SLOT_SIZE) {
        return None;
    }

    let payload = if magic == SB_MAGIC_V1 {
        let calc = crc32c(&raw[0..20 + plen]);
        let stored = u32::from_le_bytes(raw[20 + plen..24 + plen].try_into().unwrap());
        if calc != stored {
            return None;
        }
        &raw[20..20 + plen]
    } else if magic == SB_MAGIC_V0 {
        let slice = &raw[24..24 + plen];
        let calc = crc32c(slice);
        let stored = u32::from_le_bytes(raw[20..24].try_into().unwrap());
        if calc != stored {
            return None;
        }
        slice
    } else {
        return None;
    };

    let canonical: serde_json::Value = serde_json::from_slice(payload).ok()?;
    let obj = canonical.as_object()?;
    if !obj.get("disks")?.is_object() || !obj.get("stripes")?.is_object() {
        return None;
    }
    let state: Obr1State = serde_json::from_value(canonical.clone()).ok()?;
    Some((generation, state, canonical))
}

fn uuid_from_hex(hex: &str) -> Result<[u8; 16]> {
    let parsed = Uuid::parse_str(hex)
        .map_err(|e| ObrError::InvalidFormat(format!("invalid UUID '{hex}': {e}")))?;
    Ok(*parsed.as_bytes())
}

/// OpenBeyondRAID v1 (`OBR1`) Copy-on-Write mixed-drive-size storage pool.
pub struct Obr1Pool {
    pub pool_uuid: String,
    pub block_size: u32,
    pub redundancy: usize,
    pub generation: u64,
    pub state: Obr1State,
    pub disks: BTreeMap<String, LockedMember>,
    identities: HashSet<FileIdentity>,
    fsync: bool,
    read_only: bool,
    fenced: bool,
    write_hook: Option<WriteHook>,
}

impl Obr1Pool {
    /// Create and format a brand-new `OBR1` pool across `disk_paths`.
    pub fn create<P: AsRef<Path>>(
        disk_paths: &[P],
        redundancy: usize,
        block_size: u32,
        virtual_size: Option<u64>,
        fsync: bool,
    ) -> Result<Self> {
        if redundancy != 1 && redundancy != 2 {
            return Err(ObrError::InvalidArgument(
                "OBR1 redundancy must be 1 (SDR) or 2 (DDR)".into(),
            ));
        }
        if block_size == 0 || (block_size & (block_size - 1)) != 0 {
            return Err(ObrError::InvalidArgument(
                "block_size must be a non-zero power of two".into(),
            ));
        }
        if disk_paths.len() < redundancy + 1 {
            return Err(ObrError::InvalidArgument(format!(
                "Need at least {} disks for redundancy={redundancy}",
                redundancy + 1
            )));
        }

        let pool_uuid_raw = Uuid::new_v4();
        let pool_uuid = pool_uuid_raw.simple().to_string();
        let mut identities = HashSet::new();
        let mut disks = BTreeMap::new();
        let mut disk_meta = BTreeMap::new();
        let mut staged_headers: Vec<(String, [u8; 16], u32)> = Vec::new();

        // Phase 1: lock and validate EVERY disk before writing any bytes.
        for p in disk_paths {
            let (file, id, file_len, canonical) = LockedMember::open_locked(p.as_ref(), false)?;
            if !identities.insert(id) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate member file: {}",
                    canonical.display()
                )));
            }
            if file_len <= DATA_ARENA_OFFSET {
                return Err(ObrError::InvalidArgument(format!(
                    "Disk file too small for OBR1: {}",
                    canonical.display()
                )));
            }
            let total_chunks = (file_len - DATA_ARENA_OFFSET) / u64::from(block_size);
            if total_chunks < 4 || total_chunks > u64::from(u32::MAX) {
                return Err(ObrError::InvalidArgument(format!(
                    "Disk file chunk count out of OBR1 range ({total_chunks}): {}",
                    canonical.display()
                )));
            }
            let du_raw = Uuid::new_v4();
            let du_hex = du_raw.simple().to_string();
            disk_meta.insert(du_hex.clone(), total_chunks);
            staged_headers.push((du_hex.clone(), *du_raw.as_bytes(), total_chunks as u32));
            disks.insert(
                du_hex.clone(),
                LockedMember::from_open(
                    canonical,
                    du_hex,
                    total_chunks,
                    block_size,
                    DATA_ARENA_OFFSET,
                    id,
                    file,
                    false,
                ),
            );
        }

        // Phase 2: write 4 KiB header + 128 KiB cleared dual superblock slots on every member.
        let zeros = vec![0u8; SB_SLOT_SIZE * 2];
        for (du_hex, du_bytes, total) in &staged_headers {
            let hdr = pack_disk_header(
                pool_uuid_raw.as_bytes(),
                du_bytes,
                block_size,
                *total,
                redundancy as u32,
            );
            let mut prologue = Vec::with_capacity(DISK_HEADER_SIZE + zeros.len());
            prologue.extend_from_slice(&hdr);
            prologue.extend_from_slice(&zeros);
            disks[du_hex].write_all_at(0, &prologue, fsync)?;
        }

        let counts: Vec<u64> = disk_meta.values().copied().collect();
        let usable = calc_usable_chunks(&counts, redundancy) * u64::from(block_size);
        let vsize = virtual_size.unwrap_or_else(|| usable.max(u64::from(block_size) * 16));
        let state = Obr1State {
            disks: disk_meta,
            redundancy,
            stripes: BTreeMap::new(),
            virtual_size: Some(vsize),
        };

        let mut pool = Self {
            pool_uuid,
            block_size,
            redundancy,
            generation: 0,
            state: state.clone(),
            disks,
            identities,
            fsync,
            read_only: false,
            fenced: false,
            write_hook: None,
        };
        pool.commit_superblock(0, state, None)?;
        Ok(pool)
    }

    /// Open an existing `OBR1` pool in any bay order (including degraded or read-only).
    pub fn open<P: AsRef<Path>>(disk_paths: &[P], opts: Obr1OpenOptions) -> Result<Self> {
        if disk_paths.is_empty() {
            return Err(ObrError::InvalidArgument("No disk paths provided".into()));
        }

        let mut identities = HashSet::new();
        let mut disks: BTreeMap<String, LockedMember> = BTreeMap::new();
        let mut had_valid_sb: BTreeMap<String, bool> = BTreeMap::new();
        let mut pool_uuid = String::new();
        let mut block_size = 0u32;
        let mut best_gen: Option<u64> = None;
        let mut best_state: Option<Obr1State> = None;
        let mut best_canonical: Option<serde_json::Value> = None;
        let mut best_redundancy = 1usize;
        let mut conflict = false;

        for p in disk_paths {
            let (file, id, _file_len, canonical) =
                LockedMember::open_locked(p.as_ref(), opts.read_only)?;
            if !identities.insert(id) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate member file: {}",
                    canonical.display()
                )));
            }
            let mut raw_hdr = vec![0u8; DISK_HEADER_SIZE];
            read_exact_file_at(&file, 0, &mut raw_hdr)?;
            let info = parse_disk_header(&raw_hdr)?;
            if disks.is_empty() {
                pool_uuid = info.pool_uuid.clone();
                block_size = info.block_size;
                best_redundancy = info.redundancy as usize;
            } else if info.pool_uuid != pool_uuid || info.block_size != block_size {
                return Err(ObrError::InvalidFormat(format!(
                    "Disk {} belongs to a different OBR1 pool or geometry",
                    canonical.display()
                )));
            }
            if disks.contains_key(&info.disk_uuid) {
                return Err(ObrError::InvalidFormat(format!(
                    "Duplicate disk UUID: {}",
                    info.disk_uuid
                )));
            }

            let mut disk_has_sb = false;
            for (idx, off) in [(0u64, SB_SLOT_A_OFFSET), (1u64, SB_SLOT_B_OFFSET)] {
                let mut sb_raw = vec![0u8; SB_SLOT_SIZE];
                if read_exact_file_at(&file, off, &mut sb_raw).is_err() {
                    continue;
                }
                if let Some((generation, state, canon_val)) = parse_superblock(&sb_raw, idx) {
                    disk_has_sb = true;
                    match best_gen {
                        None => {
                            best_gen = Some(generation);
                            best_state = Some(state);
                            best_canonical = Some(canon_val);
                            best_redundancy = info.redundancy as usize;
                            conflict = false;
                        }
                        Some(cur) if generation > cur => {
                            best_gen = Some(generation);
                            best_state = Some(state);
                            best_canonical = Some(canon_val);
                            best_redundancy = info.redundancy as usize;
                            conflict = false;
                        }
                        Some(cur) if generation == cur => {
                            if best_canonical.as_ref() != Some(&canon_val) {
                                conflict = true;
                            }
                        }
                        Some(_) => {}
                    }
                }
            }
            had_valid_sb.insert(info.disk_uuid.clone(), disk_has_sb);
            disks.insert(
                info.disk_uuid.clone(),
                LockedMember::from_open(
                    canonical,
                    info.disk_uuid,
                    u64::from(info.total_chunks),
                    block_size,
                    DATA_ARENA_OFFSET,
                    id,
                    file,
                    opts.read_only,
                ),
            );
        }

        let (generation, mut state) = match (best_gen, best_state) {
            (Some(g), Some(s)) => (g, s),
            _ => {
                return Err(ObrError::InvalidFormat(
                    "No valid OBR1 superblock found on provided disks".into(),
                ));
            }
        };
        if conflict {
            return Err(ObrError::SplitBrain {
                generation,
                detail: "conflicting OBR1 metadata across disks".into(),
            });
        }

        // Handle uncommitted `add_disk()` candidates cleanly (matching pool_uuid, zero valid superblocks).
        let uncommitted: Vec<String> = disks
            .keys()
            .filter(|du| !state.disks.contains_key(*du))
            .cloned()
            .collect();
        for du in uncommitted {
            if *had_valid_sb.get(&du).unwrap_or(&false) {
                return Err(ObrError::InvalidFormat(format!(
                    "Disk {du} has a valid superblock but is not a member of the committed pool"
                )));
            }
            if let Some(removed) = disks.remove(&du) {
                identities.remove(&removed.identity);
            }
        }

        let redundancy = if state.redundancy == 0 {
            state.redundancy = best_redundancy;
            best_redundancy
        } else {
            state.redundancy
        };

        Ok(Self {
            pool_uuid,
            block_size,
            redundancy,
            generation,
            state,
            disks,
            identities,
            fsync: opts.fsync,
            read_only: opts.read_only,
            fenced: opts.read_only,
            write_hook: opts.write_hook,
        })
    }

    pub fn set_write_hook(&mut self, hook: Option<WriteHook>) {
        self.write_hook = hook;
    }

    pub fn is_fenced(&self) -> bool {
        self.fenced
    }

    fn require_writable(&self) -> Result<()> {
        if self.read_only {
            return Err(ObrError::Fenced("Pool opened read-only".into()));
        }
        if self.fenced {
            return Err(ObrError::Fenced(
                "Pool fenced after partial publish; close and reopen before writing".into(),
            ));
        }
        Ok(())
    }

    pub fn usable_capacity_bytes(&self) -> u64 {
        let counts: Vec<u64> = self.disks.values().map(|d| d.total_chunks).collect();
        calc_usable_chunks(&counts, self.redundancy) * u64::from(self.block_size)
    }

    fn used_chunks_per_disk(&self) -> BTreeMap<String, BTreeSet<u64>> {
        let mut used: BTreeMap<String, BTreeSet<u64>> = self
            .state
            .disks
            .keys()
            .map(|du| (du.clone(), BTreeSet::new()))
            .collect();
        for stripe in self.state.stripes.values() {
            for col in &stripe.cols {
                used.entry(col.disk.clone()).or_default().insert(col.chunk);
            }
        }
        used
    }

    fn allocate_disks(
        &self,
        count: usize,
        extra_used: Option<&BTreeMap<String, BTreeSet<u64>>>,
    ) -> Result<Vec<(String, u64)>> {
        let mut used = self.used_chunks_per_disk();
        if let Some(extra) = extra_used {
            for (du, set) in extra {
                used.entry(du.clone()).or_default().extend(set.iter().copied());
            }
        }

        let mut candidates: Vec<(u64, String, u64)> = Vec::new();
        for (du, disk) in &self.disks {
            let u = used.get(du);
            let used_len = u.map_or(0, BTreeSet::len) as u64;
            if used_len >= disk.total_chunks {
                continue;
            }
            let free_cnt = disk.total_chunks - used_len;
            let next_chunk = (0..disk.total_chunks)
                .find(|c| u.map_or(true, |set| !set.contains(c)))
                .unwrap();
            candidates.push((free_cnt, du.clone(), next_chunk));
        }
        // Sort descending by free chunks, then ascending by disk UUID (matches Python exact order)
        candidates.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
        if candidates.len() < count {
            return Err(ObrError::NoSpace(format!(
                "Not enough free disks/chunks to allocate {count} columns (have {})",
                candidates.len()
            )));
        }
        Ok(candidates
            .into_iter()
            .take(count)
            .map(|(_, du, ch)| (du, ch))
            .collect())
    }

    fn write_chunk_checked(&self, du: &str, chunk: u64, data: &[u8]) -> Result<()> {
        if let Some(ref hook) = self.write_hook {
            hook(WriteKind::Chunk, du, chunk)?;
        }
        let disk = self.disks.get(du).ok_or_else(|| {
            ObrError::InvalidFormat(format!("Missing target disk {du} during chunk write"))
        })?;
        disk.write_chunk(chunk, data, self.fsync)
    }

    fn commit_superblock(
        &mut self,
        new_gen: u64,
        new_state: Obr1State,
        joining: Option<&LockedMember>,
    ) -> Result<()> {
        self.require_writable()?;
        let sb_bytes = pack_superblock(new_gen, &new_state)?;
        let slot_off = if (new_gen & 1) == 0 {
            SB_SLOT_A_OFFSET
        } else {
            SB_SLOT_B_OFFSET
        };

        let mut attempted = false;
        let res: Result<()> = (|| {
            for (du, disk) in &self.disks {
                let trunc = match &self.write_hook {
                    Some(hook) => hook(WriteKind::Superblock, du, new_gen)?,
                    None => None,
                };
                attempted = true;
                let payload = match trunc {
                    Some(t) => &sb_bytes[..t.min(sb_bytes.len())],
                    None => sb_bytes.as_slice(),
                };
                disk.write_all_at(slot_off, payload, self.fsync)?;
                if let Some(t) = trunc {
                    return Err(ObrError::SimulatedPowerCut(format!(
                        "Simulated torn superblock write ({t} B) on {} gen {new_gen}",
                        &du[..du.len().min(8)]
                    )));
                }
            }
            if let Some(disk) = joining {
                let trunc = match &self.write_hook {
                    Some(hook) => hook(WriteKind::Superblock, &disk.disk_uuid, new_gen)?,
                    None => None,
                };
                attempted = true;
                let payload = match trunc {
                    Some(t) => &sb_bytes[..t.min(sb_bytes.len())],
                    None => sb_bytes.as_slice(),
                };
                disk.write_all_at(slot_off, payload, self.fsync)?;
                if let Some(t) = trunc {
                    return Err(ObrError::SimulatedPowerCut(format!(
                        "Simulated torn superblock write ({t} B) on joining {} gen {new_gen}",
                        &disk.disk_uuid[..disk.disk_uuid.len().min(8)]
                    )));
                }
            }
            Ok(())
        })();

        match res {
            Ok(()) => {
                self.redundancy = new_state.redundancy;
                self.state = new_state;
                self.generation = new_gen;
                Ok(())
            }
            Err(err) => {
                if attempted {
                    self.fenced = true;
                }
                Err(err)
            }
        }
    }

    fn stage_stripe_chunks(
        &self,
        data_blocks: &[&[u8]],
        redundancy: usize,
        extra_used: Option<&mut BTreeMap<String, BTreeSet<u64>>>,
    ) -> Result<Obr1Stripe> {
        let k = data_blocks.len();
        if k == 0 || data_blocks.iter().any(|b| b.len() != self.block_size as usize) {
            return Err(ObrError::InvalidArgument(format!(
                "Each block must be exactly {} B",
                self.block_size
            )));
        }

        let cols_needed = if k == 1 { redundancy + 1 } else { k + redundancy };
        let alloc = self.allocate_disks(cols_needed, extra_used.as_deref())?;
        let mut cols = Vec::with_capacity(cols_needed);

        let mode = if k == 1 {
            let c = crc32c(data_blocks[0]);
            for (du, ch) in &alloc {
                self.write_chunk_checked(du, *ch, data_blocks[0])?;
                cols.push(Obr1Col {
                    role: "M".into(),
                    disk: du.clone(),
                    chunk: *ch,
                    crc: c,
                });
            }
            format!("Mirror{}", redundancy + 1)
        } else if redundancy == 1 {
            let (p_blk, _) = rs_encode_pq(data_blocks)?;
            for (idx, &blk) in data_blocks.iter().enumerate() {
                let (du, ch) = &alloc[idx];
                self.write_chunk_checked(du, *ch, blk)?;
                cols.push(Obr1Col {
                    role: format!("D{idx}"),
                    disk: du.clone(),
                    chunk: *ch,
                    crc: crc32c(blk),
                });
            }
            let (du_p, ch_p) = &alloc[k];
            self.write_chunk_checked(du_p, *ch_p, &p_blk)?;
            cols.push(Obr1Col {
                role: "P".into(),
                disk: du_p.clone(),
                chunk: *ch_p,
                crc: crc32c(&p_blk),
            });
            format!("XOR{}", k + 1)
        } else {
            let (p_blk, q_blk) = rs_encode_pq(data_blocks)?;
            for (idx, &blk) in data_blocks.iter().enumerate() {
                let (du, ch) = &alloc[idx];
                self.write_chunk_checked(du, *ch, blk)?;
                cols.push(Obr1Col {
                    role: format!("D{idx}"),
                    disk: du.clone(),
                    chunk: *ch,
                    crc: crc32c(blk),
                });
            }
            let (du_p, ch_p) = &alloc[k];
            self.write_chunk_checked(du_p, *ch_p, &p_blk)?;
            cols.push(Obr1Col {
                role: "P".into(),
                disk: du_p.clone(),
                chunk: *ch_p,
                crc: crc32c(&p_blk),
            });
            let (du_q, ch_q) = &alloc[k + 1];
            self.write_chunk_checked(du_q, *ch_q, &q_blk)?;
            cols.push(Obr1Col {
                role: "Q".into(),
                disk: du_q.clone(),
                chunk: *ch_q,
                crc: crc32c(&q_blk),
            });
            format!("RS_PQ_{}", k + 2)
        };

        if let Some(extra) = extra_used {
            for (du, ch) in alloc {
                extra.entry(du).or_default().insert(ch);
            }
        }
        Ok(Obr1Stripe { cols, k, mode })
    }

    pub fn write_stripe(&mut self, stripe_id: u64, data_blocks: &[&[u8]]) -> Result<Obr1Stripe> {
        self.require_writable()?;
        let entry = self.stage_stripe_chunks(data_blocks, self.redundancy, None)?;
        let mut new_state = self.state.clone();
        new_state.stripes.insert(stripe_id.to_string(), entry.clone());
        self.commit_superblock(self.generation + 1, new_state, None)?;
        Ok(entry)
    }

    pub fn read_stripe(&self, stripe_id: u64) -> Result<(Vec<Vec<u8>>, Vec<String>)> {
        let key = stripe_id.to_string();
        let entry = self
            .state
            .stripes
            .get(&key)
            .ok_or(ObrError::Unallocated(stripe_id))?;
        let k = entry.k;
        let mut notes = Vec::new();
        let mut data_in: Vec<Option<Vec<u8>>> = vec![None; k];
        let mut p_in: Option<Vec<u8>> = None;
        let mut q_in: Option<Vec<u8>> = None;

        for col in &entry.cols {
            let short = &col.disk[..col.disk.len().min(8)];
            let Some(disk) = self.disks.get(&col.disk) else {
                notes.push(format!("missing {} ({short})", col.role));
                continue;
            };
            let raw = match disk.read_chunk(col.chunk) {
                Ok(r) => r,
                Err(e) => {
                    notes.push(format!("read error on {} ({short}) chunk {}: {e}", col.role, col.chunk));
                    continue;
                }
            };
            if crc32c(&raw) != col.crc {
                notes.push(format!("BIT-ROT detected on {} ({short}) chunk {}", col.role, col.chunk));
                continue;
            }
            if col.role == "M" {
                return Ok((vec![raw], notes));
            } else if col.role == "P" {
                p_in = Some(raw);
            } else if col.role == "Q" {
                q_in = Some(raw);
            } else if let Some(idx_str) = col.role.strip_prefix('D') {
                if let Ok(idx) = idx_str.parse::<usize>() {
                    if idx < k {
                        data_in[idx] = Some(raw);
                    }
                }
            }
        }

        if entry.mode.starts_with("Mirror") {
            return Err(ObrError::Integrity(format!(
                "Stripe {stripe_id}: no intact mirror copy survived"
            )));
        }

        if entry.mode.starts_with("XOR") {
            let missing: Vec<usize> = data_in
                .iter()
                .enumerate()
                .filter_map(|(i, b)| if b.is_none() { Some(i) } else { None })
                .collect();
            if missing.is_empty() {
                return Ok((data_in.into_iter().map(|b| b.unwrap()).collect(), notes));
            }
            if missing.len() > 1 || p_in.is_none() {
                return Err(ObrError::Integrity(format!(
                    "Stripe {stripe_id}: too many missing/corrupt XOR columns"
                )));
            }
            let idx = missing[0];
            let mut rec = p_in.unwrap();
            for (i, b) in data_in.iter().enumerate() {
                if i != idx {
                    if let Some(v) = b {
                        xor_into(&mut rec, v);
                    }
                }
            }
            if crc32c(&rec) != entry.cols[idx].crc {
                return Err(ObrError::Integrity(format!(
                    "Stripe {stripe_id}: reconstructed XOR block failed CRC32C"
                )));
            }
            data_in[idx] = Some(rec);
            return Ok((data_in.into_iter().map(|b| b.unwrap()).collect(), notes));
        }

        let data_refs: Vec<Option<&[u8]>> = data_in.iter().map(|b| b.as_deref()).collect();
        let (recovered, _, _) = rs_recover_pq(&data_refs, p_in.as_deref(), q_in.as_deref())?;
        for (idx, blk) in recovered.iter().enumerate() {
            if crc32c(blk) != entry.cols[idx].crc {
                return Err(ObrError::Integrity(format!(
                    "Stripe {stripe_id}: reconstructed RS block D{idx} failed CRC32C"
                )));
            }
        }
        Ok((recovered, notes))
    }

    pub fn trim_stripe(&mut self, stripe_id: u64) -> Result<bool> {
        self.require_writable()?;
        let key = stripe_id.to_string();
        if !self.state.stripes.contains_key(&key) {
            return Ok(false);
        }
        let mut new_state = self.state.clone();
        new_state.stripes.remove(&key);
        self.commit_superblock(self.generation + 1, new_state, None)?;
        Ok(true)
    }

    pub fn add_disk<P: AsRef<Path>>(&mut self, disk_path: P) -> Result<String> {
        self.require_writable()?;
        let (file, id, file_len, canonical) = LockedMember::open_locked(disk_path.as_ref(), false)?;
        if self.identities.contains(&id) {
            return Err(ObrError::InvalidArgument(format!(
                "Already a member disk: {}",
                canonical.display()
            )));
        }
        if file_len <= DATA_ARENA_OFFSET {
            return Err(ObrError::InvalidArgument("New disk too small".into()));
        }
        let total = (file_len - DATA_ARENA_OFFSET) / u64::from(self.block_size);
        if total < 4 || total > u64::from(u32::MAX) {
            return Err(ObrError::InvalidArgument("New disk chunk count out of range".into()));
        }
        let mut existing_hdr = vec![0u8; DISK_HEADER_SIZE];
        if read_exact_file_at(&file, 0, &mut existing_hdr).is_ok() {
            if let Ok(info) = parse_disk_header(&existing_hdr) {
                if self.state.disks.contains_key(&info.disk_uuid) {
                    return Err(ObrError::InvalidArgument(format!(
                        "Already a member disk: {}",
                        canonical.display()
                    )));
                }
            }
        }

        let du_raw = Uuid::new_v4();
        let du_hex = du_raw.simple().to_string();
        let pool_uuid_bytes = uuid_from_hex(&self.pool_uuid)?;
        let hdr = pack_disk_header(
            &pool_uuid_bytes,
            du_raw.as_bytes(),
            self.block_size,
            total as u32,
            self.redundancy as u32,
        );
        let mut prologue = Vec::with_capacity(DISK_HEADER_SIZE + SB_SLOT_SIZE * 2);
        prologue.extend_from_slice(&hdr);
        prologue.resize(DISK_HEADER_SIZE + SB_SLOT_SIZE * 2, 0);
        write_all_file_at(&file, 0, &prologue, self.fsync)?;

        let joining = LockedMember::from_open(
            canonical,
            du_hex.clone(),
            total,
            self.block_size,
            DATA_ARENA_OFFSET,
            id,
            file,
            false,
        );
        let mut new_state = self.state.clone();
        new_state.disks.insert(du_hex.clone(), total);
        self.commit_superblock(self.generation + 1, new_state, Some(&joining))?;
        self.identities.insert(id);
        self.disks.insert(du_hex.clone(), joining);
        Ok(du_hex)
    }

    /// Atomic single-generation SDR ↔ DDR relayout.
    pub fn relayout_redundancy(&mut self, target_redundancy: usize) -> Result<RelayoutReport> {
        self.require_writable()?;
        if target_redundancy != 1 && target_redundancy != 2 {
            return Err(ObrError::InvalidArgument(
                "target_redundancy must be 1 (SDR) or 2 (DDR)".into(),
            ));
        }
        if self.disks.len() < target_redundancy + 1 {
            return Err(ObrError::NoSpace(format!(
                "Need at least {} healthy disks for redundancy={target_redundancy}",
                target_redundancy + 1
            )));
        }

        let mut keys: Vec<(u64, String)> = self
            .state
            .stripes
            .keys()
            .filter_map(|k| k.parse::<u64>().ok().map(|id| (id, k.clone())))
            .collect();
        keys.sort_by_key(|(id, _)| *id);

        let mut extra_used: BTreeMap<String, BTreeSet<u64>> = BTreeMap::new();
        let mut migrated: BTreeMap<String, Obr1Stripe> = BTreeMap::new();
        for (id, key) in &keys {
            let entry = &self.state.stripes[key];
            if entry.cols.len().saturating_sub(entry.k) == target_redundancy {
                continue;
            }
            let (blocks, _) = self.read_stripe(*id)?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_chunks(&refs, target_redundancy, Some(&mut extra_used))?;
            migrated.insert(key.clone(), staged);
        }

        let migrated_count = migrated.len();
        let skipped_count = self.state.stripes.len() - migrated_count;
        if migrated_count > 0 || self.redundancy != target_redundancy {
            let mut new_state = self.state.clone();
            new_state.stripes.extend(migrated);
            new_state.redundancy = target_redundancy;
            self.commit_superblock(self.generation + 1, new_state, None)?;
        }
        Ok(RelayoutReport {
            migrated: migrated_count,
            skipped: skipped_count,
            redundancy: self.redundancy,
        })
    }

    pub fn scrub(&mut self, repair: bool) -> Result<ScrubReport> {
        if repair {
            self.require_writable()?;
        }
        let mut report = ScrubReport::default();
        let mut keys: Vec<(u64, String)> = self
            .state
            .stripes
            .keys()
            .filter_map(|k| k.parse::<u64>().ok().map(|id| (id, k.clone())))
            .collect();
        keys.sort_by_key(|(id, _)| *id);

        for (id, key) in keys {
            report.stripes_checked += 1;
            let entry = self.state.stripes[&key].clone();
            let mut corrupt_cols = Vec::new();
            for col in &entry.cols {
                report.chunks_checked += 1;
                let Some(disk) = self.disks.get(&col.disk) else {
                    report.missing_cols += 1;
                    continue;
                };
                match disk.read_chunk(col.chunk) {
                    Err(_) => {
                        report.read_errors += 1;
                        corrupt_cols.push(col.clone());
                    }
                    Ok(raw) => {
                        if crc32c(&raw) != col.crc {
                            report.bitrot_detected += 1;
                            corrupt_cols.push(col.clone());
                        }
                    }
                }
            }
            if !corrupt_cols.is_empty() && repair {
                let (data_blocks, _) = self.read_stripe(id)?;
                let refs: Vec<&[u8]> = data_blocks.iter().map(|b| b.as_slice()).collect();
                let (p_blk, q_blk) = if entry.k > 1 {
                    rs_encode_pq(&refs)?
                } else {
                    (Vec::new(), Vec::new())
                };
                for col in &corrupt_cols {
                    let good: &[u8] = if col.role == "M" {
                        &data_blocks[0]
                    } else if col.role == "P" {
                        &p_blk
                    } else if col.role == "Q" {
                        &q_blk
                    } else {
                        let idx: usize = col
                            .role
                            .strip_prefix('D')
                            .and_then(|s| s.parse().ok())
                            .ok_or_else(|| ObrError::InvalidFormat(format!("Bad role {}", col.role)))?;
                        &data_blocks[idx]
                    };
                    if crc32c(good) != col.crc {
                        return Err(ObrError::Integrity(format!(
                            "Stripe {id}: reconstructed {} failed CRC32C",
                            col.role
                        )));
                    }
                    self.write_chunk_checked(&col.disk, col.chunk, good)?;
                    report.healed += 1;
                }
            }
        }
        Ok(report)
    }

    pub fn rebuild_degraded(&mut self) -> Result<RebuildReport> {
        self.require_writable()?;
        let mut rebuilt = 0;
        let mut healthy = 0;
        let mut keys: Vec<(u64, String)> = self
            .state
            .stripes
            .keys()
            .filter_map(|k| k.parse::<u64>().ok().map(|id| (id, k.clone())))
            .collect();
        keys.sort_by_key(|(id, _)| *id);

        for (id, key) in keys {
            let entry = self.state.stripes[&key].clone();
            let mut needs = false;
            for col in &entry.cols {
                match self.disks.get(&col.disk) {
                    None => {
                        needs = true;
                        break;
                    }
                    Some(disk) => match disk.read_chunk(col.chunk) {
                        Err(_) => {
                            needs = true;
                            break;
                        }
                        Ok(raw) if crc32c(&raw) != col.crc => {
                            needs = true;
                            break;
                        }
                        Ok(_) => {}
                    },
                }
            }
            if !needs {
                healthy += 1;
                continue;
            }
            let (blocks, _) = self.read_stripe(id)?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let new_entry = self.stage_stripe_chunks(&refs, self.redundancy, None)?;
            let mut new_state = self.state.clone();
            new_state.stripes.insert(key, new_entry);
            self.commit_superblock(self.generation + 1, new_state, None)?;
            rebuilt += 1;
        }
        Ok(RebuildReport { rebuilt, healthy })
    }

    pub fn rebalance(&mut self) -> Result<RebalanceReport> {
        self.require_writable()?;
        let mut moved = 0;
        let mut keys: Vec<(u64, String)> = self
            .state
            .stripes
            .keys()
            .filter_map(|k| k.parse::<u64>().ok().map(|id| (id, k.clone())))
            .collect();
        keys.sort_by_key(|(id, _)| *id);

        for (id, key) in keys {
            let (blocks, _) = self.read_stripe(id)?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let new_entry = self.stage_stripe_chunks(&refs, self.redundancy, None)?;
            let mut new_state = self.state.clone();
            new_state.stripes.insert(key, new_entry);
            self.commit_superblock(self.generation + 1, new_state, None)?;
            moved += 1;
        }
        Ok(RebalanceReport { moved })
    }

    fn check_no_multiblock_overlap(&self, offset: u64, end: u64) -> Result<()> {
        let bs = u64::from(self.block_size);
        for (key, entry) in &self.state.stripes {
            if entry.k != 1 {
                if let Ok(stripe_id) = key.parse::<u64>() {
                    let s_start = stripe_id.saturating_mul(bs);
                    let s_end = (stripe_id.saturating_add(entry.k as u64)).saturating_mul(bs);
                    if s_start < end && offset < s_end {
                        return Err(ObrError::MultiBlockOverlap {
                            stripe_id,
                            k: entry.k,
                        });
                    }
                }
            }
        }
        Ok(())
    }
}

impl BlockPool for Obr1Pool {
    fn virtual_size(&self) -> u64 {
        if let Some(v) = self.state.virtual_size {
            return v;
        }
        let counts: Vec<u64> = self.state.disks.values().copied().collect();
        let usable = calc_usable_chunks(&counts, self.redundancy) * u64::from(self.block_size);
        usable.max(u64::from(self.block_size) * 16)
    }

    fn block_size(&self) -> u32 {
        self.block_size
    }

    fn is_read_only(&self) -> bool {
        self.read_only
    }

    fn read_bytes(&self, offset: u64, length: usize) -> Result<Vec<u8>> {
        if length == 0 {
            return Ok(Vec::new());
        }
        let end = offset
            .checked_add(length as u64)
            .ok_or_else(|| ObrError::InvalidArgument("offset + length overflow".into()))?;
        if end > self.virtual_size() {
            return Err(ObrError::InvalidArgument(format!(
                "Read beyond virtual_size ({end} > {})",
                self.virtual_size()
            )));
        }
        self.check_no_multiblock_overlap(offset, end)?;

        let bs = self.block_size as usize;
        let bs_u64 = u64::from(self.block_size);
        let mut out = Vec::with_capacity(length);
        let mut pos = offset;
        let zero_blk = vec![0u8; bs];
        while pos < end {
            let blk_idx = pos / bs_u64;
            let in_blk = (pos % bs_u64) as usize;
            let take = (bs - in_blk).min((end - pos) as usize);
            if self.state.stripes.contains_key(&blk_idx.to_string()) {
                let (blks, _) = self.read_stripe(blk_idx)?;
                out.extend_from_slice(&blks[0][in_blk..in_blk + take]);
            } else {
                out.extend_from_slice(&zero_blk[in_blk..in_blk + take]);
            }
            pos += take as u64;
        }
        Ok(out)
    }

    fn write_bytes(&mut self, offset: u64, data: &[u8]) -> Result<()> {
        self.require_writable()?;
        if data.is_empty() {
            return Ok(());
        }
        let end = offset
            .checked_add(data.len() as u64)
            .ok_or_else(|| ObrError::InvalidArgument("offset + length overflow".into()))?;
        if end > self.virtual_size() {
            return Err(ObrError::NoSpace(format!(
                "Write beyond virtual_size ({end} > {})",
                self.virtual_size()
            )));
        }
        self.check_no_multiblock_overlap(offset, end)?;

        let bs = self.block_size as usize;
        let bs_u64 = u64::from(self.block_size);
        let mut pos = offset;
        let mut data_pos = 0usize;
        let mut staged: BTreeMap<String, Obr1Stripe> = BTreeMap::new();
        let mut extra_used: BTreeMap<String, BTreeSet<u64>> = BTreeMap::new();

        while pos < end {
            let blk_idx = pos / bs_u64;
            let in_blk = (pos % bs_u64) as usize;
            let take = (bs - in_blk).min((end - pos) as usize);
            let piece = &data[data_pos..data_pos + take];

            let full_blk = if in_blk == 0 && take == bs {
                piece.to_vec()
            } else {
                let mut cur = if self.state.stripes.contains_key(&blk_idx.to_string()) {
                    self.read_stripe(blk_idx)?.0.into_iter().next().unwrap()
                } else {
                    vec![0u8; bs]
                };
                cur[in_blk..in_blk + take].copy_from_slice(piece);
                cur
            };

            let stripe = self.stage_stripe_chunks(&[&full_blk], self.redundancy, Some(&mut extra_used))?;
            staged.insert(blk_idx.to_string(), stripe);
            pos += take as u64;
            data_pos += take;
        }

        let mut new_state = self.state.clone();
        new_state.stripes.extend(staged);
        self.commit_superblock(self.generation + 1, new_state, None)
    }

    fn trim_bytes(&mut self, offset: u64, length: u64) -> Result<usize> {
        self.require_writable()?;
        if length == 0 {
            return Ok(0);
        }
        let end = offset
            .checked_add(length)
            .ok_or_else(|| ObrError::InvalidArgument("offset + length overflow".into()))?;
        if end > self.virtual_size() {
            return Err(ObrError::InvalidArgument(format!(
                "TRIM beyond virtual_size ({end} > {})",
                self.virtual_size()
            )));
        }
        self.check_no_multiblock_overlap(offset, end)?;

        let bs = u64::from(self.block_size);
        let start_blk = (offset + bs - 1) / bs;
        let end_blk = end / bs;
        let mut trimmed = 0;
        let mut new_state = self.state.clone();
        for blk_idx in start_blk..end_blk {
            if new_state.stripes.remove(&blk_idx.to_string()).is_some() {
                trimmed += 1;
            }
        }
        if trimmed > 0 {
            self.commit_superblock(self.generation + 1, new_state, None)?;
        }
        Ok(trimmed)
    }

    fn flush(&self) -> Result<()> {
        let mut first_err = None;
        for disk in self.disks.values() {
            if let Err(e) = disk.sync_all() {
                if first_err.is_none() {
                    first_err = Some(e);
                }
            }
        }
        match first_err {
            Some(e) => Err(e),
            None => Ok(()),
        }
    }

    fn summary(&self) -> PoolSummary {
        let used = self.used_chunks_per_disk();
        let raw_min = self
            .state
            .stripes
            .values()
            .map(|entry| {
                let present = entry
                    .cols
                    .iter()
                    .filter(|c| self.disks.contains_key(&c.disk))
                    .count() as i32;
                present - entry.k as i32
            })
            .min()
            .unwrap_or(self.redundancy as i32);
        let effective = if raw_min < 0 { -1 } else { raw_min };
        let redundancy_name = match effective {
            -1 => "FAILED (unrecoverable stripe(s))".into(),
            0 => "Degraded (no remaining redundancy)".into(),
            1 => "SDR (Single Disk Redundancy)".into(),
            2 => "DDR (Dual Disk Redundancy)".into(),
            n => format!("{n}-Disk Redundancy"),
        };
        let meta_bytes = serde_json::to_vec(&self.state).map_or(0, |v| v.len());
        let per_disk_used_chunks = self
            .disks
            .keys()
            .map(|du| {
                let short = du[..du.len().min(8)].to_string();
                let cnt = used.get(du).map_or(0, BTreeSet::len) as u64;
                (short, cnt)
            })
            .collect();

        PoolSummary {
            format: PoolFormat::Obr1,
            pool_uuid: self.pool_uuid.clone(),
            generation: self.generation,
            redundancy: effective,
            configured_redundancy: self.redundancy,
            redundancy_name,
            block_size: self.block_size,
            virtual_size: self.virtual_size(),
            usable_capacity: self.usable_capacity_bytes(),
            present_disks: self.disks.len(),
            known_disks: self.state.disks.len(),
            allocated_stripes: self.state.stripes.len(),
            metadata_bytes: meta_bytes,
            per_disk_used_chunks,
        }
    }
}
