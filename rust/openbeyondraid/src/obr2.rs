//! OpenBeyondRAID v2 (`OBR2`) — Scalable, Crash-Safe CoW Mixed-Drive Storage Engine.
//!
//! Solves all three architectural limits of `OBR1`:
//! 1. **No 64 KiB JSON metadata ceiling:** Compact binary extent records compressed with `zstd`
//!    and stored in a 2-level Copy-on-Write replicated metadata tree inside the chunk arena
//!    (`4 KiB Root Superblock` -> `Replicated Manifest Chunk` -> `Replicated Metadata Chunks`),
//!    scaling cleanly to millions of stripes while tolerating up to `t` failed/bit-rotted drives.
//! 2. **Configurable `t = 1..=4` redundancy (`SDR`, `DDR`, `TDR`, `QDR`):** Uses `Mirror(t+1)` for
//!    single-block writes and systematic `GF(2^8)` Cauchy Reed-Solomon for multi-block stripes.
//! 3. **Hardware-accelerated `CRC32C` + fast nibble-split `GF(2^8)` + positional `pread`/`pwrite`.**

use std::collections::{BTreeMap, BTreeSet, HashSet};
use std::path::{Path, PathBuf};
use std::time::Instant;

use ring::digest;
use serde::{Deserialize, Serialize};
use uuid::Uuid;

use crate::block_pool::{
    BlockPool, CompressionCodec, DiskTier, EvacuateReport, LunIntent, Obr2LunHint, Obr2OpAudit,
    Obr2Profile, OptimizeProfileReport, PoolFormat, PoolSummary, ProfileRecommendation,
    RebalanceReport, RebuildReport, RelayoutReport, ScrubReport, ShrinkPlan, ShrinkReport,
    VirtualShrinkReport,
};
use crate::cache::{ArcReadCache, WriteCachePolicy, WriteIntentBitmap};
use crate::crypto::{
    hex_decode, hex_encode, EncryptionCipher, KeyMaterial, PoolCryptoContext,
    PoolEncryptionMetadata,
};
use crate::datasets::{ChecksumAlgo, Obr2Dataset};
use crate::disk::{
    calc_usable_chunks, read_exact_file_at, short_id, validate_backing_geometry, write_all_file_at,
    BlockRangeIter, FileIdentity, LockedMember, WriteHook, WriteKind,
};
use crate::error::{ObrError, Result};
use crate::parity::{cauchy_encode, cauchy_recover_data, crc32c};
use crate::perf::{IoSchedulerConfig, PoolTelemetry};
use crate::policy::PoolPolicyConfig;
use crate::topology::VdevGroup;

pub const OBR2_DISK_MAGIC: &[u8; 8] = b"OBR2DISK";
pub const OBR2_SB_MAGIC: &[u8; 8] = b"OBR2SB01";
pub const OBR2_META_MAGIC: &[u8; 8] = b"OBR2META";
/// Backward-compatible extended metadata magic (stripe map + length-prefixed JSON `Obr2ExtMeta`:
/// CoW snapshots, hot-spares, LUN hints, and persistent operational audit trail).
pub const OBR2_META_EXT_MAGIC: &[u8; 8] = b"OBR2MET2";
pub const OBR2_MANIFEST_MAGIC: &[u8; 8] = b"OBR2MFST";
/// Chained multi-chunk manifest segment magic (`>100 TB` / large extent-map scale,
/// 100% backward-compatible with single-chunk `OBR2MFST`).
pub const OBR2_MANIFEST_DIR_MAGIC: &[u8; 8] = b"OBR2MDIR";
pub const OBR2_VERSION: u32 = 2;

/// Superblock bitflag (`OBR2SB01` body byte 1): pool frozen for maintenance (`obr freeze` / `obr thaw`).
pub const OBR2_FLAG_FROZEN: u8 = 0x01;
/// Superblock bitflag (`OBR2SB01` body byte 1): admin pinned profile stored in body byte 2.
pub const OBR2_FLAG_PROFILE_PINNED: u8 = 0x02;
/// Superblock bitflag (`OBR2SB01` body byte 1): paranoid read policy — verify ALL `k+t` shards on read.
pub const OBR2_FLAG_VERIFY_READS: u8 = 0x04;
/// Superblock bitflag (`OBR2SB01` body byte 1): native AEAD pool-level encryption at rest enabled.
pub const OBR2_FLAG_ENCRYPTED: u8 = 0x08;
/// Framing magic placed inside a compressed data chunk (`[magic:8][comp_len:u32 LE][zstd bytes][zero pad]`).
const OBR2_COMP_MAGIC: &[u8; 8] = b"OBR2ZS01";

pub const OBR2_DISK_HEADER_SIZE: usize = 4096;
pub const OBR2_SB_SLOT_SIZE: usize = 4096;
pub const OBR2_SB_SLOT_A_OFFSET: u64 = 0x1000;
pub const OBR2_SB_SLOT_B_OFFSET: u64 = 0x2000;
pub const OBR2_DATA_ARENA_OFFSET: u64 = 0x3000; // 12 KiB

pub const MAX_REDUNDANCY: usize = 4;
/// Upper bound on OBR2 block size (16 MiB) to bound single-chunk metadata allocations on open.
pub const MAX_OBR2_BLOCK_SIZE: u32 = 16 * 1024 * 1024;
/// Upper bound on decompressed OBR2 extent-map metadata bytes (64 MiB).
pub const MAX_OBR2_META_RAW_BYTES: u32 = 64 * 1024 * 1024;
/// Upper bound on compressed OBR2 extent-map metadata bytes (64 MiB + 1 MiB framing slack).
const MAX_OBR2_META_COMPRESSED_BYTES: u32 = MAX_OBR2_META_RAW_BYTES + 1024 * 1024;
/// Maximum indirection levels for multi-chunk `OBR2MDIR` manifest trees.
pub const MAX_OBR2_MANIFEST_DEPTH: usize = 4;
/// Upper bound on serialized `OBR2MFST` / `OBR2MDIR` payload size (8 MiB).
pub const MAX_OBR2_MANIFEST_BYTES: usize = 8 * 1024 * 1024;

/// Physical pointer to a single replicated chunk (used for CoW metadata manifest & pages).
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord)]
pub struct ChunkReplica {
    pub disk_slot: u16,
    pub chunk: u64,
    pub crc: u32,
}

/// Column placement for an `OBR2` stripe.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2Col {
    /// `0..k` = data block `i`, `k..k+t` = parity shard `r` (or mirror copy when `mode == Mirror`).
    pub shard_idx: u16,
    pub disk_slot: u16,
    pub chunk: u64,
    pub crc: u32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[repr(u8)]
pub enum Obr2StripeMode {
    Mirror = 1,
    CauchyRs = 2,
}

/// Committed `OBR2` stripe metadata (compact binary on disk).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2Stripe {
    pub mode: Obr2StripeMode,
    pub k: u16,
    pub t: u8,
    pub cols: Vec<Obr2Col>,
}

/// Detached 16-byte AEAD authentication metadata stored per encrypted block in `OBR2MET2`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2BlockAuth {
    pub nonce_epoch: u64,
    pub tag_hex: String,
    /// When a block is shared via deduplication on an encrypted pool, records the original
    /// stripe ID bound into the AEAD AAD so decrypting aliases remains valid even if the
    /// original stripe is later overwritten or trimmed.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub aad_stripe_id: Option<u64>,
}

/// Content-addressed deduplication index entry (`SHA-256(plaintext) -> physical mirror placement`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2DedupEntry {
    pub cols: Vec<Obr2Col>,
    pub t: u8,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub block_auth: Option<Obr2BlockAuth>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub compressed_len: Option<u32>,
}

/// Named zero-copy CoW generation snapshot stored inside `OBR2MET2`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2Snapshot {
    pub name: String,
    pub generation: u64,
    pub created_unix: u64,
    pub virtual_size: u64,
    pub stripe_count: u64,
    pub stripes: BTreeMap<u64, Obr2Stripe>,
    #[serde(default)]
    pub stripe_auth_tags: BTreeMap<String, Obr2BlockAuth>,
    #[serde(default)]
    pub compressed_blocks: BTreeMap<String, u32>,
    #[serde(default)]
    pub block_sha256: BTreeMap<String, String>,
}

/// Extended optional `OBR2MET2` pool metadata (zstd-compressed alongside the stripe map).
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2ExtMeta {
    #[serde(default)]
    pub snapshots: BTreeMap<String, Obr2Snapshot>,
    #[serde(default)]
    pub spare_slots: BTreeSet<u16>,
    #[serde(default)]
    pub auto_replace_spare: bool,
    #[serde(default)]
    pub reserved_free_chunks: u64,
    #[serde(default)]
    pub luns: BTreeMap<String, Obr2LunHint>,
    #[serde(default)]
    pub audit: Obr2OpAudit,
    #[serde(default)]
    pub encryption: Option<PoolEncryptionMetadata>,
    #[serde(default)]
    pub compression: CompressionCodec,
    #[serde(default)]
    pub dedup_enabled: bool,
    #[serde(default)]
    pub disk_tiers: BTreeMap<u16, DiskTier>,
    #[serde(default)]
    pub scheduler: IoSchedulerConfig,
    #[serde(default)]
    pub stripe_auth_tags: BTreeMap<String, Obr2BlockAuth>,
    #[serde(default)]
    pub compressed_blocks: BTreeMap<String, u32>,
    #[serde(default)]
    pub dedup_table: BTreeMap<String, Obr2DedupEntry>,
    #[serde(default)]
    pub nonce_counter: u64,
    #[serde(default)]
    pub datasets: BTreeMap<String, Obr2Dataset>,
    #[serde(default)]
    pub checksum_algo: ChecksumAlgo,
    #[serde(default)]
    pub block_sha256: BTreeMap<String, String>,
    #[serde(default)]
    pub adaptive_striping: bool,
    #[serde(default)]
    pub write_cache_policy: WriteCachePolicy,
    #[serde(default)]
    pub write_intent_bitmap: WriteIntentBitmap,
    #[serde(default)]
    pub vdev_groups: BTreeMap<String, VdevGroup>,
    #[serde(default)]
    pub policy: PoolPolicyConfig,
}

impl Obr2ExtMeta {
    pub fn is_empty(&self) -> bool {
        self.snapshots.is_empty()
            && self.spare_slots.is_empty()
            && !self.auto_replace_spare
            && self.reserved_free_chunks == 0
            && self.luns.is_empty()
            && self.audit == Obr2OpAudit::default()
            && self.encryption.is_none()
            && self.compression == CompressionCodec::None
            && !self.dedup_enabled
            && self.disk_tiers.is_empty()
            && self.scheduler == IoSchedulerConfig::default()
            && self.stripe_auth_tags.is_empty()
            && self.compressed_blocks.is_empty()
            && self.dedup_table.is_empty()
            && self.nonce_counter == 0
            && self.datasets.is_empty()
            && self.checksum_algo == ChecksumAlgo::Crc32c
            && self.block_sha256.is_empty()
            && !self.adaptive_striping
            && self.write_cache_policy == WriteCachePolicy::StrictFsync
            && self.write_intent_bitmap.is_empty()
            && self.vdev_groups.is_empty()
            && self.policy == PoolPolicyConfig::default()
    }
}

/// Registered member disk inside the `OBR2` root superblock.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Obr2DiskEntry {
    pub disk_slot: u16,
    pub disk_uuid: String,
    pub total_chunks: u64,
}

/// Compact 4 KiB Root Superblock payload (`OBR2SB01`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Obr2RootSuperblock {
    pub generation: u64,
    pub redundancy: u8,
    pub flags: u8,
    pub pinned_profile: Option<Obr2Profile>,
    pub virtual_size: u64,
    pub stripe_count: u64,
    pub meta_raw_bytes: u32,
    pub meta_compressed_bytes: u32,
    pub meta_crc32c: u32,
    pub disks: Vec<Obr2DiskEntry>,
    pub manifest_replicas: Vec<ChunkReplica>,
}

/// Options for opening an `Obr2Pool`.
///
/// [`Default`] opens a writable, durable (`fsync: true`) pool so callers never
/// accidentally disable crash-safety barriers. Use [`Obr2OpenOptions::non_durable`]
/// explicitly for scratch/benchmark pools where `fsync` is not required.
#[derive(Clone)]
pub struct Obr2OpenOptions {
    pub fsync: bool,
    pub read_only: bool,
    /// Permit writable open even without a strict majority of committed known members
    /// (`present_disks * 2 <= known_disks`). Keep `false` by default to prevent split-brain
    /// across disjoint subsets; set `true` only when deliberately recovering a lost-quorum pool.
    pub allow_degraded_write: bool,
    /// When `read_only` is `true`, allow opening even if another process/host holds an
    /// exclusive OS advisory lock (for emergency recovery inspection only!).
    pub allow_unlocked_read_only: bool,
    /// Force paranoid full-shard (`k + t`) CRC32C verification on every read regardless of superblock flag.
    pub verify_reads: bool,
    /// Optional passphrase or 256-bit keyfile required to unlock an encrypted `OBR2` pool.
    pub encryption_key: Option<KeyMaterial>,
    pub write_hook: Option<WriteHook>,
}

impl Default for Obr2OpenOptions {
    fn default() -> Self {
        Self::durable()
    }
}

impl Obr2OpenOptions {
    pub fn durable() -> Self {
        Self {
            fsync: true,
            read_only: false,
            allow_degraded_write: false,
            allow_unlocked_read_only: false,
            verify_reads: false,
            encryption_key: None,
            write_hook: None,
        }
    }

    pub fn non_durable() -> Self {
        Self {
            fsync: false,
            read_only: false,
            allow_degraded_write: false,
            allow_unlocked_read_only: false,
            verify_reads: false,
            encryption_key: None,
            write_hook: None,
        }
    }

    pub fn read_only() -> Self {
        Self {
            fsync: false,
            read_only: true,
            allow_degraded_write: false,
            allow_unlocked_read_only: false,
            verify_reads: false,
            encryption_key: None,
            write_hook: None,
        }
    }

    /// Emergency read-only open that bypasses OS advisory locks when another process holds the pool.
    pub fn read_only_unlocked() -> Self {
        Self {
            fsync: false,
            read_only: true,
            allow_degraded_write: false,
            allow_unlocked_read_only: true,
            verify_reads: false,
            encryption_key: None,
            write_hook: None,
        }
    }

    /// Attach key material to unlock an encrypted `OBR2` pool on open.
    pub fn with_encryption_key(mut self, key: KeyMaterial) -> Self {
        self.encryption_key = Some(key);
        self
    }
}

#[derive(Debug, Clone)]
pub struct Obr2DiskHeader {
    pub pool_uuid: String,
    pub disk_uuid: String,
    pub block_size: u32,
    pub total_chunks: u64,
    pub redundancy: u8,
}

/// Per-member disk telemetry & free-space breakdown returned by [`Obr2Pool::layout_info`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2DiskStatus {
    pub disk_slot: u16,
    pub disk_uuid: String,
    pub path: Option<String>,
    pub present: bool,
    pub total_chunks: u64,
    pub used_chunks: u64,
    pub free_chunks: u64,
}

/// Detailed structural inspection snapshot of an `OBR2` pool (metadata tree, manifest mode, disks).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2LayoutInfo {
    pub pool_uuid: String,
    pub generation: u64,
    pub block_size: u32,
    pub redundancy: usize,
    pub manifest_format: String,
    pub manifest_segments: usize,
    pub metadata_pages: usize,
    pub metadata_raw_bytes: usize,
    pub metadata_compressed_bytes: usize,
    pub mirror_stripes: usize,
    pub cauchy_rs_stripes: usize,
    pub has_stale_members: bool,
    pub disks: Vec<Obr2DiskStatus>,
}

// -------------------------------------------------------------------------
// Binary encoding helpers (explicit little-endian, bounds-checked, zero UB)
// -------------------------------------------------------------------------

struct BinReader<'a> {
    buf: &'a [u8],
    pos: usize,
}

impl<'a> BinReader<'a> {
    fn new(buf: &'a [u8]) -> Self {
        Self { buf, pos: 0 }
    }
    fn remaining(&self) -> usize {
        self.buf.len().saturating_sub(self.pos)
    }
    fn take(&mut self, n: usize) -> Result<&'a [u8]> {
        if self.pos.checked_add(n).map_or(true, |end| end > self.buf.len()) {
            return Err(ObrError::InvalidFormat("Unexpected EOF in OBR2 binary record".into()));
        }
        let s = &self.buf[self.pos..self.pos + n];
        self.pos += n;
        Ok(s)
    }
    fn u8(&mut self) -> Result<u8> {
        Ok(self.take(1)?[0])
    }
    fn u16(&mut self) -> Result<u16> {
        Ok(u16::from_le_bytes(self.take(2)?.try_into().unwrap()))
    }
    fn u32(&mut self) -> Result<u32> {
        Ok(u32::from_le_bytes(self.take(4)?.try_into().unwrap()))
    }
    fn u64(&mut self) -> Result<u64> {
        Ok(u64::from_le_bytes(self.take(8)?.try_into().unwrap()))
    }
}

pub fn pack_obr2_disk_header(
    pool_uuid: &[u8; 16],
    disk_uuid: &[u8; 16],
    block_size: u32,
    total_chunks: u64,
    redundancy: u8,
) -> Vec<u8> {
    let mut raw = vec![0u8; OBR2_DISK_HEADER_SIZE];
    raw[0..8].copy_from_slice(OBR2_DISK_MAGIC);
    raw[8..12].copy_from_slice(&OBR2_VERSION.to_le_bytes());
    raw[12..28].copy_from_slice(pool_uuid);
    raw[28..44].copy_from_slice(disk_uuid);
    raw[44..48].copy_from_slice(&block_size.to_le_bytes());
    raw[48..56].copy_from_slice(&total_chunks.to_le_bytes());
    raw[56] = redundancy;
    let crc = crc32c(&raw[0..60]);
    raw[60..64].copy_from_slice(&crc.to_le_bytes());
    raw
}

pub fn parse_obr2_disk_header(raw: &[u8]) -> Result<Obr2DiskHeader> {
    if raw.len() < 64 {
        return Err(ObrError::InvalidFormat("Truncated OBR2 disk header".into()));
    }
    if &raw[0..8] != OBR2_DISK_MAGIC {
        return Err(ObrError::InvalidFormat(format!(
            "Not an OBR2 disk (magic={:?})",
            &raw[0..8]
        )));
    }
    let ver = u32::from_le_bytes(raw[8..12].try_into().unwrap());
    if ver != OBR2_VERSION {
        return Err(ObrError::InvalidFormat(format!(
            "Unsupported OBR2 version {ver}"
        )));
    }
    let stored_crc = u32::from_le_bytes(raw[60..64].try_into().unwrap());
    let calc = crc32c(&raw[0..60]);
    if calc != stored_crc {
        return Err(ObrError::Integrity(format!(
            "OBR2 disk header CRC32C mismatch (0x{calc:08X} != 0x{stored_crc:08X})"
        )));
    }
    let pool_uuid = Uuid::from_bytes(raw[12..28].try_into().unwrap()).simple().to_string();
    let disk_uuid = Uuid::from_bytes(raw[28..44].try_into().unwrap()).simple().to_string();
    let block_size = u32::from_le_bytes(raw[44..48].try_into().unwrap());
    let total_chunks = u64::from_le_bytes(raw[48..56].try_into().unwrap());
    let redundancy = raw[56];
    if !block_size.is_power_of_two() || block_size < 4096 || block_size > MAX_OBR2_BLOCK_SIZE {
        return Err(ObrError::InvalidFormat(format!(
            "Invalid OBR2 block_size {block_size} (must be power of two in 4096..={MAX_OBR2_BLOCK_SIZE})"
        )));
    }
    if redundancy == 0 || redundancy as usize > MAX_REDUNDANCY {
        return Err(ObrError::InvalidFormat(format!(
            "Invalid OBR2 redundancy {redundancy}"
        )));
    }
    Ok(Obr2DiskHeader {
        pool_uuid,
        disk_uuid,
        block_size,
        total_chunks,
        redundancy,
    })
}

pub(crate) fn uuid_from_hex(hex: &str) -> Result<[u8; 16]> {
    let u = Uuid::parse_str(hex)
        .map_err(|e| ObrError::InvalidFormat(format!("invalid UUID '{hex}': {e}")))?;
    Ok(*u.as_bytes())
}

fn encode_profile_code(p: Option<Obr2Profile>) -> u8 {
    match p {
        None => 0,
        Some(Obr2Profile::MaxSpeed) => 1,
        Some(Obr2Profile::Balanced) => 2,
        Some(Obr2Profile::MaxProtection) => 3,
    }
}

fn decode_profile_code(code: u8) -> Option<Obr2Profile> {
    match code {
        1 => Some(Obr2Profile::MaxSpeed),
        2 => Some(Obr2Profile::Balanced),
        3 => Some(Obr2Profile::MaxProtection),
        _ => None,
    }
}

pub fn pack_obr2_superblock(sb: &Obr2RootSuperblock) -> Result<Vec<u8>> {
    let mut body = Vec::with_capacity(512);
    body.push(sb.redundancy);
    let mut flags = sb.flags;
    if sb.pinned_profile.is_some() {
        flags |= OBR2_FLAG_PROFILE_PINNED;
    } else {
        flags &= !OBR2_FLAG_PROFILE_PINNED;
    }
    body.push(flags);
    body.push(encode_profile_code(sb.pinned_profile));
    body.push(0u8); // reserved
    body.extend_from_slice(&sb.virtual_size.to_le_bytes());
    body.extend_from_slice(&sb.stripe_count.to_le_bytes());
    body.extend_from_slice(&sb.meta_raw_bytes.to_le_bytes());
    body.extend_from_slice(&sb.meta_compressed_bytes.to_le_bytes());
    body.extend_from_slice(&sb.meta_crc32c.to_le_bytes());
    body.extend_from_slice(&(sb.disks.len() as u16).to_le_bytes());
    body.extend_from_slice(&(sb.manifest_replicas.len() as u16).to_le_bytes());

    for d in &sb.disks {
        body.extend_from_slice(&d.disk_slot.to_le_bytes());
        body.extend_from_slice(&uuid_from_hex(&d.disk_uuid)?);
        body.extend_from_slice(&d.total_chunks.to_le_bytes());
    }
    for r in &sb.manifest_replicas {
        body.extend_from_slice(&r.disk_slot.to_le_bytes());
        body.extend_from_slice(&r.chunk.to_le_bytes());
        body.extend_from_slice(&r.crc.to_le_bytes());
    }

    if body.len() > OBR2_SB_SLOT_SIZE - 24 {
        return Err(ObrError::NoSpace(format!(
            "OBR2 root superblock exceeds 4 KiB slot ({} B)",
            body.len()
        )));
    }
    let mut raw = vec![0u8; OBR2_SB_SLOT_SIZE];
    raw[0..8].copy_from_slice(OBR2_SB_MAGIC);
    raw[8..16].copy_from_slice(&sb.generation.to_le_bytes());
    raw[16..20].copy_from_slice(&(body.len() as u32).to_le_bytes());
    raw[20..20 + body.len()].copy_from_slice(&body);
    let crc = crc32c(&raw[0..20 + body.len()]);
    raw[20 + body.len()..24 + body.len()].copy_from_slice(&crc.to_le_bytes());
    Ok(raw)
}

/// Parse an `OBR2SB01` root superblock with strict slot parity `(gen & 1) == slot_idx`.
///
/// Returns `Ok(None)` for uninitialized/torn slots (bad magic, length, parity, or CRC32C),
/// and `Err(ObrError::InvalidFormat)` if a CRC-verified superblock fails binary decode.
pub fn parse_obr2_superblock(raw: &[u8], slot_idx: u64) -> Result<Option<Obr2RootSuperblock>> {
    if raw.len() < 24 || &raw[0..8] != OBR2_SB_MAGIC {
        return Ok(None);
    }
    let generation = u64::from_le_bytes(raw[8..16].try_into().unwrap());
    let plen = u32::from_le_bytes(raw[16..20].try_into().unwrap()) as usize;
    if (generation & 1) != slot_idx || plen == 0 || 24 + plen > raw.len().min(OBR2_SB_SLOT_SIZE) {
        return Ok(None);
    }
    let stored_crc = u32::from_le_bytes(raw[20 + plen..24 + plen].try_into().unwrap());
    if crc32c(&raw[0..20 + plen]) != stored_crc {
        return Ok(None);
    }

    let mut r = BinReader::new(&raw[20..20 + plen]);
    let redundancy = r.u8()?;
    let flags = r.u8()?;
    let pinned_code = r.u8()?;
    let _reserved = r.u8()?;
    let pinned_profile = if (flags & OBR2_FLAG_PROFILE_PINNED) != 0 {
        decode_profile_code(pinned_code)
    } else {
        None
    };
    let virtual_size = r.u64()?;
    let stripe_count = r.u64()?;
    let meta_raw_bytes = r.u32()?;
    let meta_compressed_bytes = r.u32()?;
    let meta_crc32c = r.u32()?;
    let disk_count = r.u16()? as usize;
    let replica_count = r.u16()? as usize;

    let mut disks = Vec::with_capacity(disk_count);
    for _ in 0..disk_count {
        let disk_slot = r.u16()?;
        let uuid_bytes: [u8; 16] = r.take(16)?.try_into().unwrap();
        let total_chunks = r.u64()?;
        disks.push(Obr2DiskEntry {
            disk_slot,
            disk_uuid: Uuid::from_bytes(uuid_bytes).simple().to_string(),
            total_chunks,
        });
    }
    let mut manifest_replicas = Vec::with_capacity(replica_count);
    for _ in 0..replica_count {
        let disk_slot = r.u16()?;
        let chunk = r.u64()?;
        let crc = r.u32()?;
        manifest_replicas.push(ChunkReplica {
            disk_slot,
            chunk,
            crc,
        });
    }
    if r.pos != plen {
        return Err(ObrError::InvalidFormat(format!(
            "CRC-valid OBR2 superblock gen {generation} has {} trailing bytes",
            plen.saturating_sub(r.pos)
        )));
    }
    Ok(Some(Obr2RootSuperblock {
        generation,
        redundancy,
        flags,
        pinned_profile,
        virtual_size,
        stripe_count,
        meta_raw_bytes,
        meta_compressed_bytes,
        meta_crc32c,
        disks,
        manifest_replicas,
    }))
}

/// Encode the full stripe extent map (plus optional `OBR2MET2` extended metadata trailer) into a
/// compact binary stream before zstd compression.
fn encode_stripe_map_with_ext(
    stripes: &BTreeMap<u64, Obr2Stripe>,
    ext_meta: &Obr2ExtMeta,
) -> Result<Vec<u8>> {
    let has_ext = !ext_meta.is_empty();
    let mut out = Vec::with_capacity(16 + stripes.len() * 44);
    out.extend_from_slice(if has_ext {
        OBR2_META_EXT_MAGIC
    } else {
        OBR2_META_MAGIC
    });
    out.extend_from_slice(&(stripes.len() as u64).to_le_bytes());
    for (&stripe_id, st) in stripes {
        out.extend_from_slice(&stripe_id.to_le_bytes());
        out.push(st.mode as u8);
        out.push(st.t);
        out.extend_from_slice(&st.k.to_le_bytes());
        out.extend_from_slice(&(st.cols.len() as u16).to_le_bytes());
        for col in &st.cols {
            out.extend_from_slice(&col.shard_idx.to_le_bytes());
            out.extend_from_slice(&col.disk_slot.to_le_bytes());
            out.extend_from_slice(&col.chunk.to_le_bytes());
            out.extend_from_slice(&col.crc.to_le_bytes());
        }
    }
    if has_ext {
        let ext_bytes = serde_json::to_vec(ext_meta)?;
        let ext_len = u32::try_from(ext_bytes.len())
            .map_err(|_| ObrError::NoSpace("OBR2MET2 extended metadata exceeds u32".into()))?;
        out.extend_from_slice(&ext_len.to_le_bytes());
        out.extend_from_slice(&ext_bytes);
    }
    Ok(out)
}

fn decode_stripe_map_with_ext(raw: &[u8]) -> Result<(BTreeMap<u64, Obr2Stripe>, Obr2ExtMeta)> {
    let mut r = BinReader::new(raw);
    let magic = r.take(8)?;
    let has_ext = if magic == OBR2_META_MAGIC {
        false
    } else if magic == OBR2_META_EXT_MAGIC {
        true
    } else {
        return Err(ObrError::InvalidFormat("Bad OBR2 metadata map magic".into()));
    };
    let count_u64 = r.u64()?;
    // Minimum encoded size per stripe header is 14 bytes (8 + 1 + 1 + 2 + 2).
    let max_stripes = (r.remaining() / 14) as u64;
    if count_u64 > max_stripes {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 stripe count {count_u64} exceeds remaining payload bytes ({})",
            r.remaining()
        )));
    }
    let count = count_u64 as usize;
    let mut stripes = BTreeMap::new();
    for _ in 0..count {
        let stripe_id = r.u64()?;
        let mode = match r.u8()? {
            1 => Obr2StripeMode::Mirror,
            2 => Obr2StripeMode::CauchyRs,
            m => return Err(ObrError::InvalidFormat(format!("Unknown OBR2 stripe mode {m}"))),
        };
        let t = r.u8()?;
        let k = r.u16()?;
        let col_cnt = r.u16()? as usize;
        // Each encoded column is 16 bytes (2 + 2 + 8 + 4).
        if col_cnt > r.remaining() / 16 {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 stripe {stripe_id} col_cnt {col_cnt} exceeds remaining payload bytes ({})",
                r.remaining()
            )));
        }
        let mut cols = Vec::with_capacity(col_cnt);
        for _ in 0..col_cnt {
            let shard_idx = r.u16()?;
            let disk_slot = r.u16()?;
            let chunk = r.u64()?;
            let crc = r.u32()?;
            cols.push(Obr2Col {
                shard_idx,
                disk_slot,
                chunk,
                crc,
            });
        }
        if stripes
            .insert(stripe_id, Obr2Stripe { mode, k, t, cols })
            .is_some()
        {
            return Err(ObrError::InvalidFormat(format!(
                "Duplicate OBR2 stripe_id {stripe_id} in metadata map"
            )));
        }
    }
    let ext_meta = if has_ext {
        let ext_len = r.u32()? as usize;
        let ext_slice = r.take(ext_len)?;
        serde_json::from_slice::<Obr2ExtMeta>(ext_slice)
            .map_err(|e| ObrError::InvalidFormat(format!("Bad OBR2MET2 ext JSON: {e}")))?
    } else {
        Obr2ExtMeta::default()
    };
    if r.remaining() != 0 {
        return Err(ObrError::InvalidFormat(format!(
            "Trailing {} bytes in OBR2 stripe metadata map",
            r.remaining()
        )));
    }
    Ok((stripes, ext_meta))
}

/// Encode a manifest chunk listing the ordered replicated metadata page pointers.
fn encode_manifest(pages: &[Vec<ChunkReplica>]) -> Vec<u8> {
    let mut out = Vec::with_capacity(16 + pages.len() * 48);
    out.extend_from_slice(OBR2_MANIFEST_MAGIC);
    out.extend_from_slice(&(pages.len() as u32).to_le_bytes());
    for page_replicas in pages {
        out.extend_from_slice(&(page_replicas.len() as u16).to_le_bytes());
        for rep in page_replicas {
            out.extend_from_slice(&rep.disk_slot.to_le_bytes());
            out.extend_from_slice(&rep.chunk.to_le_bytes());
            out.extend_from_slice(&rep.crc.to_le_bytes());
        }
    }
    out
}

fn encoded_stripe_map_len(stripes: &BTreeMap<u64, Obr2Stripe>) -> usize {
    let mut total = 16usize; // 8-byte magic + 8-byte count
    for st in stripes.values() {
        total = total
            .saturating_add(14)
            .saturating_add(st.cols.len().saturating_mul(16));
    }
    total
}

fn encoded_stripe_entry_len(cols_len: usize) -> usize {
    14usize.saturating_add(cols_len.saturating_mul(16))
}

fn encode_manifest_dir(
    chunks: &[Vec<ChunkReplica>],
    payload_len: u32,
    payload_crc: u32,
) -> Vec<u8> {
    let mut out = Vec::with_capacity(20 + chunks.len() * 48);
    out.extend_from_slice(OBR2_MANIFEST_DIR_MAGIC);
    out.extend_from_slice(&payload_len.to_le_bytes());
    out.extend_from_slice(&payload_crc.to_le_bytes());
    out.extend_from_slice(&(chunks.len() as u32).to_le_bytes());
    for reps in chunks {
        out.extend_from_slice(&(reps.len() as u16).to_le_bytes());
        for rep in reps {
            out.extend_from_slice(&rep.disk_slot.to_le_bytes());
            out.extend_from_slice(&rep.chunk.to_le_bytes());
            out.extend_from_slice(&rep.crc.to_le_bytes());
        }
    }
    out
}

fn decode_manifest_dir(
    raw: &[u8],
    block_size: u32,
    exact_len: bool,
) -> Result<(usize, u32, Vec<Vec<ChunkReplica>>)> {
    let mut r = BinReader::new(raw);
    let magic = r.take(8)?;
    if magic != OBR2_MANIFEST_DIR_MAGIC {
        return Err(ObrError::InvalidFormat("Bad OBR2 manifest dir magic".into()));
    }
    let payload_len = r.u32()? as usize;
    let payload_crc = r.u32()?;
    let chunk_count = r.u32()? as usize;
    if payload_len == 0 || payload_len > MAX_OBR2_MANIFEST_BYTES {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 manifest dir payload_len {payload_len} out of bounds (1..={MAX_OBR2_MANIFEST_BYTES})"
        )));
    }
    let expected_chunks = payload_len.div_ceil(block_size as usize);
    if chunk_count != expected_chunks {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 manifest dir chunk_count {chunk_count} does not match expected {expected_chunks}"
        )));
    }
    if chunk_count > r.remaining() / 2 {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 manifest dir chunk_count {chunk_count} exceeds remaining chunk bytes ({})",
            r.remaining()
        )));
    }
    let mut chunks = Vec::with_capacity(chunk_count);
    for _ in 0..chunk_count {
        let rep_count = r.u16()? as usize;
        if rep_count > r.remaining() / 14 {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 manifest dir rep_count {rep_count} exceeds remaining chunk bytes ({})",
                r.remaining()
            )));
        }
        let mut reps = Vec::with_capacity(rep_count);
        for _ in 0..rep_count {
            let disk_slot = r.u16()?;
            let chunk = r.u64()?;
            let crc = r.u32()?;
            reps.push(ChunkReplica {
                disk_slot,
                chunk,
                crc,
            });
        }
        chunks.push(reps);
    }
    if exact_len && r.remaining() != 0 {
        return Err(ObrError::InvalidFormat(format!(
            "Trailing {} bytes in OBR2 manifest dir payload",
            r.remaining()
        )));
    }
    Ok((payload_len, payload_crc, chunks))
}

fn decode_manifest(
    raw: &[u8],
    expected_pages: usize,
    exact_len: bool,
) -> Result<Vec<Vec<ChunkReplica>>> {
    let mut r = BinReader::new(raw);
    let magic = r.take(8)?;
    if magic != OBR2_MANIFEST_MAGIC {
        return Err(ObrError::InvalidFormat("Bad OBR2 manifest magic".into()));
    }
    let page_count = r.u32()? as usize;
    if page_count != expected_pages {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 manifest page_count {page_count} does not match expected {expected_pages}"
        )));
    }
    // Minimum encoded size per page entry is 2 bytes (rep_count: u16).
    if page_count > r.remaining() / 2 {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 manifest page_count {page_count} exceeds remaining chunk bytes ({})",
            r.remaining()
        )));
    }
    let mut pages = Vec::with_capacity(page_count);
    for _ in 0..page_count {
        let rep_count = r.u16()? as usize;
        // Each encoded replica is 14 bytes (2 + 8 + 4).
        if rep_count > r.remaining() / 14 {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 manifest rep_count {rep_count} exceeds remaining chunk bytes ({})",
                r.remaining()
            )));
        }
        let mut reps = Vec::with_capacity(rep_count);
        for _ in 0..rep_count {
            let disk_slot = r.u16()?;
            let chunk = r.u64()?;
            let crc = r.u32()?;
            reps.push(ChunkReplica {
                disk_slot,
                chunk,
                crc,
            });
        }
        pages.push(reps);
    }
    if exact_len && r.remaining() != 0 {
        return Err(ObrError::InvalidFormat(format!(
            "Trailing {} bytes in OBR2 manifest payload",
            r.remaining()
        )));
    }
    Ok(pages)
}

fn validate_replica_list(
    replicas: &[ChunkReplica],
    disk_table: &BTreeMap<u16, Obr2DiskEntry>,
    label: &str,
) -> Result<()> {
    if replicas.is_empty() {
        return Err(ObrError::InvalidFormat(format!(
            "OBR2 {label} has zero replicas"
        )));
    }
    let mut seen_slots = HashSet::new();
    for rep in replicas {
        let entry = disk_table.get(&rep.disk_slot).ok_or_else(|| {
            ObrError::InvalidFormat(format!(
                "OBR2 {label} references unknown disk slot {}",
                rep.disk_slot
            ))
        })?;
        if !seen_slots.insert(rep.disk_slot) {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 {label} places duplicate replicas on disk slot {}",
                rep.disk_slot
            )));
        }
        if rep.chunk >= entry.total_chunks {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 {label} chunk {} out of range for disk slot {} (total_chunks={})",
                rep.chunk, rep.disk_slot, entry.total_chunks
            )));
        }
    }
    Ok(())
}

fn validate_obr2_state(
    sb: &Obr2RootSuperblock,
    disk_table: &BTreeMap<u16, Obr2DiskEntry>,
    present_disks: &BTreeMap<u16, LockedMember>,
    manifest_tree_replicas: &[Vec<ChunkReplica>],
    manifest_pages: &[Vec<ChunkReplica>],
    stripes: &BTreeMap<u64, Obr2Stripe>,
    allow_dedup_aliasing: bool,
) -> Result<()> {
    if sb.redundancy == 0 || sb.redundancy as usize > MAX_REDUNDANCY {
        return Err(ObrError::InvalidFormat(format!(
            "Invalid OBR2 superblock redundancy {}",
            sb.redundancy
        )));
    }
    for (&slot, member) in present_disks {
        let Some(entry) = disk_table.get(&slot) else {
            return Err(ObrError::InvalidFormat(format!(
                "Present OBR2 disk slot {slot} missing from committed disk table"
            )));
        };
        if member.total_chunks != entry.total_chunks {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 disk slot {slot} header total_chunks ({}) does not match committed superblock ({})",
                member.total_chunks, entry.total_chunks
            )));
        }
    }
    let mut meta_physical: HashSet<(u16, u64)> = HashSet::new();
    validate_replica_list(&sb.manifest_replicas, disk_table, "manifest")?;
    for rep in &sb.manifest_replicas {
        if !meta_physical.insert((rep.disk_slot, rep.chunk)) {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 manifest aliases physical chunk (slot {}, chunk {})",
                rep.disk_slot, rep.chunk
            )));
        }
    }
    for (idx, tree_reps) in manifest_tree_replicas.iter().enumerate() {
        validate_replica_list(tree_reps, disk_table, &format!("manifest tree chunk {idx}"))?;
        for rep in tree_reps {
            if !meta_physical.insert((rep.disk_slot, rep.chunk)) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 manifest tree chunk {idx} aliases physical chunk (slot {}, chunk {})",
                    rep.disk_slot, rep.chunk
                )));
            }
        }
    }
    for (idx, page_reps) in manifest_pages.iter().enumerate() {
        validate_replica_list(page_reps, disk_table, &format!("meta page {idx}"))?;
        for rep in page_reps {
            if !meta_physical.insert((rep.disk_slot, rep.chunk)) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 meta page {idx} aliases physical chunk (slot {}, chunk {})",
                    rep.disk_slot, rep.chunk
                )));
            }
        }
    }
    let mut seen_physical: HashSet<(u16, u64)> = meta_physical.clone();
    for (&stripe_id, st) in stripes {
        let k = usize::from(st.k);
        let t = usize::from(st.t);
        if k == 0 || t == 0 || t > MAX_REDUNDANCY {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 stripe {stripe_id} has invalid (k={k}, t={t})"
            )));
        }
        let expected_cols = match st.mode {
            Obr2StripeMode::Mirror => {
                if k != 1 {
                    return Err(ObrError::InvalidFormat(format!(
                        "OBR2 Mirror stripe {stripe_id} must have k=1 (got {k})"
                    )));
                }
                t + 1
            }
            Obr2StripeMode::CauchyRs => {
                if k < 2 {
                    return Err(ObrError::InvalidFormat(format!(
                        "OBR2 CauchyRs stripe {stripe_id} must have k>=2 (got {k})"
                    )));
                }
                k + t
            }
        };
        if st.cols.len() != expected_cols {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 stripe {stripe_id} expected {expected_cols} columns, got {}",
                st.cols.len()
            )));
        }
        let mut seen_slots = HashSet::with_capacity(st.cols.len());
        let mut seen_shards = vec![false; expected_cols];
        for col in &st.cols {
            let s_idx = usize::from(col.shard_idx);
            if s_idx >= expected_cols || seen_shards[s_idx] {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id} has invalid or duplicate shard_idx {}",
                    col.shard_idx
                )));
            }
            seen_shards[s_idx] = true;
            let entry = disk_table.get(&col.disk_slot).ok_or_else(|| {
                ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id} references unknown disk slot {}",
                    col.disk_slot
                ))
            })?;
            if !seen_slots.insert(col.disk_slot) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id} places duplicate columns on disk slot {}",
                    col.disk_slot
                )));
            }
            if col.chunk >= entry.total_chunks {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id} chunk {} out of range for disk slot {} (total_chunks={})",
                    col.chunk, col.disk_slot, entry.total_chunks
                )));
            }
            if meta_physical.contains(&(col.disk_slot, col.chunk)) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id} aliases metadata chunk (slot {}, chunk {})",
                    col.disk_slot, col.chunk
                )));
            }
            if !allow_dedup_aliasing && !seen_physical.insert((col.disk_slot, col.chunk)) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id} aliases physical chunk (slot {}, chunk {}) already referenced",
                    col.disk_slot, col.chunk
                )));
            }
        }
    }
    Ok(())
}

/// Free-space-weighted CoW chunk allocator for batch operations & relayout
/// (`O(D log D)` per stripe allocation over `D` disks, with per-slot monotonic cursor scan).
pub(crate) struct SlotAllocator {
    /// Per-slot `(total_chunks, next_scan_cursor, used_set)`.
    slots: BTreeMap<u16, (u64, u64, BTreeSet<u64>)>,
}

impl SlotAllocator {
    pub(crate) fn from_pool(pool: &Obr2Pool, joining: Option<(u16, &LockedMember)>) -> Self {
        let j_slice: Vec<(u16, &LockedMember)> = joining.into_iter().collect();
        Self::from_pool_with_opts(pool, &j_slice, &BTreeSet::new(), true)
    }

    pub(crate) fn from_pool_excluding_set(
        pool: &Obr2Pool,
        joining: Option<(u16, &LockedMember)>,
        excluded_slots: &BTreeSet<u16>,
    ) -> Self {
        let j_slice: Vec<(u16, &LockedMember)> = joining.into_iter().collect();
        Self::from_pool_with_opts(pool, &j_slice, excluded_slots, true)
    }

    pub(crate) fn from_pool_with_opts(
        pool: &Obr2Pool,
        joining: &[(u16, &LockedMember)],
        excluded_slots: &BTreeSet<u16>,
        exclude_spares: bool,
    ) -> Self {
        let mut used_map = pool.used_chunks_per_slot();
        let mut slots = BTreeMap::new();
        for (&slot, disk) in &pool.disks {
            if excluded_slots.contains(&slot) {
                continue;
            }
            if exclude_spares && pool.ext_meta.spare_slots.contains(&slot) {
                continue;
            }
            let u = used_map.remove(&slot).unwrap_or_default();
            slots.insert(slot, (disk.total_chunks, 0u64, u));
        }
        for &(slot, disk) in joining {
            if !excluded_slots.contains(&slot) {
                let u = used_map.remove(&slot).unwrap_or_default();
                slots.insert(slot, (disk.total_chunks, 0u64, u));
            }
        }
        Self { slots }
    }

    pub(crate) fn total_free_chunks(&self) -> u64 {
        self.slots
            .values()
            .map(|(total, _, used)| total.saturating_sub(used.len() as u64))
            .sum()
    }

    pub(crate) fn reserve(&mut self, slot: u16, chunk: u64) {
        if let Some((_, _, used)) = self.slots.get_mut(&slot) {
            used.insert(chunk);
        }
    }

    pub(crate) fn allocate(&mut self, count: usize) -> Result<Vec<(u16, u64)>> {
        self.allocate_with_tier(count, &BTreeMap::new(), None)
    }

    /// Tier-aware CoW chunk allocator: prefers fast SSD/WriteLog disks when `prefer_fast == Some(true)`
    /// or capacity HDDs when `prefer_fast == Some(false)`, while ALWAYS enforcing `count` distinct
    /// physical slots so `t`-disk fault isolation is never compromised.
    pub(crate) fn allocate_with_tier(
        &mut self,
        count: usize,
        disk_tiers: &BTreeMap<u16, DiskTier>,
        prefer_fast: Option<bool>,
    ) -> Result<Vec<(u16, u64)>> {
        let mut candidates: Vec<(u8, u64, u16)> = self
            .slots
            .iter()
            .filter_map(|(&slot, (total, _, used))| {
                let used_len = used.len() as u64;
                if used_len < *total {
                    let tier = disk_tiers.get(&slot).copied().unwrap_or(DiskTier::CapacityHdd);
                    let rank: u8 = match prefer_fast {
                        Some(true) => match tier {
                            DiskTier::FastSsd | DiskTier::WriteLog => 2,
                            DiskTier::ReadCache => 1,
                            DiskTier::CapacityHdd => 0,
                        },
                        Some(false) => match tier {
                            DiskTier::CapacityHdd => 2,
                            DiskTier::ReadCache => 1,
                            DiskTier::FastSsd | DiskTier::WriteLog => 0,
                        },
                        None => 0,
                    };
                    Some((rank, *total - used_len, slot))
                } else {
                    None
                }
            })
            .collect();
        candidates.sort_by(|a, b| {
            b.0.cmp(&a.0)
                .then_with(|| b.1.cmp(&a.1))
                .then_with(|| a.2.cmp(&b.2))
        });
        if candidates.len() < count {
            return Err(ObrError::NoSpace(format!(
                "Not enough free disks/chunks to allocate {count} columns (have {})",
                candidates.len()
            )));
        }
        let mut chosen = Vec::with_capacity(count);
        for (_, _, slot) in candidates.into_iter().take(count) {
            let (total, cursor, used) = self.slots.get_mut(&slot).unwrap();
            let mut ch = *cursor;
            while ch < *total && used.contains(&ch) {
                ch += 1;
            }
            if ch >= *total {
                return Err(ObrError::NoSpace(format!(
                    "Disk slot {slot} exhausted during CoW allocation"
                )));
            }
            used.insert(ch);
            *cursor = ch + 1;
            chosen.push((slot, ch));
        }
        Ok(chosen)
    }
}

/// Compute recommended redundancy, block size, and exact mixed-size capacity for an `Obr2Profile`.
pub fn plan_obr2_profile(
    disk_sizes_bytes: &[u64],
    profile: Obr2Profile,
    block_size_override: Option<u32>,
) -> Result<ProfileRecommendation> {
    let n = disk_sizes_bytes.len();
    if n < 2 {
        return Err(ObrError::InvalidArgument(
            "OBR2 requires at least 2 disks to plan a redundant pool".into(),
        ));
    }
    let recommended_block_size = match block_size_override {
        Some(bs) => {
            if bs < 4096 || bs > MAX_OBR2_BLOCK_SIZE || !bs.is_power_of_two() {
                return Err(ObrError::InvalidArgument(format!(
                    "OBR2 block_size must be a power of two in 4096..={MAX_OBR2_BLOCK_SIZE}"
                )));
            }
            bs
        }
        None => match profile {
            Obr2Profile::MaxSpeed => 65_536,
            Obr2Profile::Balanced => 16_384,
            Obr2Profile::MaxProtection => 4_096,
        },
    };
    let redundancy = match profile {
        Obr2Profile::MaxSpeed => 1,
        Obr2Profile::Balanced => {
            if n >= 4 {
                2
            } else {
                1
            }
        }
        Obr2Profile::MaxProtection => match n {
            0 | 1 | 2 => 1,
            3 | 4 => 2,
            5 => 3,
            _ => MAX_REDUNDANCY,
        },
    };
    let preferred_data_width_k = match profile {
        Obr2Profile::MaxSpeed => n.saturating_sub(redundancy).clamp(1, 8),
        Obr2Profile::Balanced | Obr2Profile::MaxProtection => {
            n.saturating_sub(redundancy).clamp(1, 4)
        }
    };

    let bs = u64::from(recommended_block_size);
    let chunk_counts: Vec<u64> = disk_sizes_bytes
        .iter()
        .map(|&sz| sz.saturating_sub(OBR2_DATA_ARENA_OFFSET) / bs)
        .collect();
    let raw_capacity_bytes: u64 = chunk_counts
        .iter()
        .fold(0u64, |acc, &c| acc.saturating_add(c.saturating_mul(bs)));
    let usable_capacity_bytes =
        calc_usable_chunks(&chunk_counts, redundancy).saturating_mul(bs);
    let parity_overhead_bytes = raw_capacity_bytes.saturating_sub(usable_capacity_bytes);
    let efficiency_percent_x10 = if raw_capacity_bytes == 0 {
        0
    } else {
        ((u128::from(usable_capacity_bytes) * 1000) / u128::from(raw_capacity_bytes)) as u32
    };
    let red_tag = match redundancy {
        1 => "SDR (1-disk parity)",
        2 => "DDR (2-disk parity)",
        3 => "TDR (3-disk Cauchy RS)",
        4 => "QDR (4-disk Cauchy RS)",
        _ => "Custom parity",
    };
    let summary = format!(
        "{red_tag}, {preferred_data_width_k}+{} stripe width, {} KiB blocks, {:.1}% efficiency",
        redundancy,
        recommended_block_size / 1024,
        f64::from(efficiency_percent_x10) / 10.0
    );

    Ok(ProfileRecommendation {
        profile,
        profile_name: profile.display_name().to_string(),
        disk_count: n,
        redundancy,
        max_simultaneous_drive_failures: redundancy,
        recommended_block_size,
        preferred_data_width_k,
        raw_capacity_bytes,
        usable_capacity_bytes,
        parity_overhead_bytes,
        efficiency_percent_x10,
        summary,
    })
}

/// Compare all 3 `OBR2` optimization presets (`MaxSpeed`, `Balanced`, `MaxProtection`) side-by-side.
pub fn compare_obr2_profiles(
    disk_sizes_bytes: &[u64],
    block_size_override: Option<u32>,
) -> Result<Vec<ProfileRecommendation>> {
    Ok(vec![
        plan_obr2_profile(disk_sizes_bytes, Obr2Profile::MaxSpeed, block_size_override)?,
        plan_obr2_profile(disk_sizes_bytes, Obr2Profile::Balanced, block_size_override)?,
        plan_obr2_profile(
            disk_sizes_bytes,
            Obr2Profile::MaxProtection,
            block_size_override,
        )?,
    ])
}

/// OpenBeyondRAID v2 (`OBR2`) scalable mixed-drive storage pool.
pub struct Obr2Pool {
    pub(crate) pool_uuid: String,
    pub(crate) block_size: u32,
    pub(crate) redundancy: usize,
    pub(crate) generation: u64,
    pub(crate) virtual_size: u64,
    pub(crate) disk_table: BTreeMap<u16, Obr2DiskEntry>,
    pub(crate) uuid_to_slot: BTreeMap<String, u16>,
    pub(crate) disks: BTreeMap<u16, LockedMember>,
    pub(crate) stripes: BTreeMap<u64, Obr2Stripe>,
    /// Multi-block (`k > 1`) stripes indexed by `stripe_id -> k`, making overlap checks O(1)
    /// when a pool only holds single-block (`k == 1`) stripes.
    pub(crate) wide_stripes: BTreeMap<u64, u16>,
    /// Currently committed CoW metadata chunks (manifest segments + pages) so new allocations never overwrite them!
    pub(crate) committed_meta_chunks: BTreeSet<(u16, u64)>,
    pub(crate) manifest_replicas: Vec<ChunkReplica>,
    /// Child replicated manifest chunks when promoted to multi-level `OBR2MDIR` tree.
    pub(crate) manifest_tree_replicas: Vec<Vec<ChunkReplica>>,
    pub(crate) page_replicas: Vec<Vec<ChunkReplica>>,
    pub(crate) has_stale_members: bool,
    pub(crate) fresh_member_count: usize,
    pub(crate) last_meta_raw_bytes: usize,
    pub(crate) last_meta_compressed_bytes: usize,
    pub(crate) identities: HashSet<FileIdentity>,
    pub(crate) fsync: bool,
    pub(crate) read_only: bool,
    pub(crate) fenced: bool,
    pub(crate) frozen: bool,
    pub(crate) pinned_profile: Option<Obr2Profile>,
    pub(crate) verify_reads: bool,
    pub(crate) ext_meta: Obr2ExtMeta,
    pub(crate) crypto: Option<PoolCryptoContext>,
    pub(crate) telemetry: PoolTelemetry,
    pub(crate) arc_cache: ArcReadCache,
    pub(crate) write_hook: Option<WriteHook>,
}

impl Obr2Pool {
    /// Create a brand-new natively encrypted `OBR2` pool (`AES-256-GCM` or `ChaCha20-Poly1305`).
    pub fn create_encrypted<P: AsRef<Path>>(
        disk_paths: &[P],
        redundancy: usize,
        block_size: u32,
        virtual_size: Option<u64>,
        fsync: bool,
        cipher: EncryptionCipher,
        key: &KeyMaterial,
        kdf_iterations: Option<u32>,
    ) -> Result<Self> {
        let mut pool = Self::create(disk_paths, redundancy, block_size, virtual_size, fsync)?;
        let (ctx, enc_meta) = PoolCryptoContext::create(cipher, key, kdf_iterations)?;
        let mut next_ext = pool.ext_meta.clone();
        next_ext.encryption = Some(enc_meta);
        pool.crypto = Some(ctx);
        pool.commit_generation_full(
            pool.generation + 1,
            pool.stripes.clone(),
            pool.redundancy,
            pool.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(pool)
    }
    /// Create a brand-new `OBR2` pool automatically tuned for `MaxSpeed`, `Balanced`, or `MaxProtection`.
    pub fn create_with_profile<P: AsRef<Path>>(
        disk_paths: &[P],
        profile: Obr2Profile,
        block_size_override: Option<u32>,
        virtual_size: Option<u64>,
        fsync: bool,
    ) -> Result<(Self, ProfileRecommendation)> {
        let mut sizes = Vec::with_capacity(disk_paths.len());
        for p in disk_paths {
            let meta = std::fs::metadata(p.as_ref())?;
            sizes.push(meta.len());
        }
        let rec = plan_obr2_profile(&sizes, profile, block_size_override)?;
        let pool = Self::create(
            disk_paths,
            rec.redundancy,
            rec.recommended_block_size,
            virtual_size,
            fsync,
        )?;
        Ok((pool, rec))
    }

    /// Create a brand-new `OBR2` pool with redundancy `t` in `1..=4` (`SDR`, `DDR`, `TDR`, `QDR`).
    pub fn create<P: AsRef<Path>>(
        disk_paths: &[P],
        redundancy: usize,
        block_size: u32,
        virtual_size: Option<u64>,
        fsync: bool,
    ) -> Result<Self> {
        if redundancy == 0 || redundancy > MAX_REDUNDANCY {
            return Err(ObrError::InvalidArgument(format!(
                "OBR2 redundancy must be 1..={MAX_REDUNDANCY} (got {redundancy})"
            )));
        }
        if block_size < 4096 || block_size > MAX_OBR2_BLOCK_SIZE || !block_size.is_power_of_two() {
            return Err(ObrError::InvalidArgument(format!(
                "OBR2 block_size must be a power of two in 4096..={MAX_OBR2_BLOCK_SIZE}"
            )));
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
        let mut disk_table = BTreeMap::new();
        let mut uuid_to_slot = BTreeMap::new();
        let mut staged_headers: Vec<(u16, [u8; 16], u64)> = Vec::new();

        for (idx, p) in disk_paths.iter().enumerate() {
            let slot = idx as u16;
            let (file, id, file_len, canonical) = LockedMember::open_locked(p.as_ref(), false)?;
            if !identities.insert(id) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate member file: {}",
                    canonical.display()
                )));
            }
            if file_len <= OBR2_DATA_ARENA_OFFSET {
                return Err(ObrError::InvalidArgument(format!(
                    "Disk file too small for OBR2: {}",
                    canonical.display()
                )));
            }
            let total_chunks = (file_len - OBR2_DATA_ARENA_OFFSET) / u64::from(block_size);
            if total_chunks < 8 {
                return Err(ObrError::InvalidArgument(format!(
                    "Disk file needs at least 8 chunks for OBR2: {}",
                    canonical.display()
                )));
            }
            let du_raw = Uuid::new_v4();
            let du_hex = du_raw.simple().to_string();
            disk_table.insert(
                slot,
                Obr2DiskEntry {
                    disk_slot: slot,
                    disk_uuid: du_hex.clone(),
                    total_chunks,
                },
            );
            uuid_to_slot.insert(du_hex.clone(), slot);
            staged_headers.push((slot, *du_raw.as_bytes(), total_chunks));
            disks.insert(
                slot,
                LockedMember::from_open(
                    canonical,
                    du_hex,
                    total_chunks,
                    block_size,
                    OBR2_DATA_ARENA_OFFSET,
                    id,
                    file,
                    false,
                ),
            );
        }

        let zeros = vec![0u8; OBR2_SB_SLOT_SIZE * 2];
        for (slot, du_bytes, total) in &staged_headers {
            let hdr = pack_obr2_disk_header(
                pool_uuid_raw.as_bytes(),
                du_bytes,
                block_size,
                *total,
                redundancy as u8,
            );
            let mut prologue = Vec::with_capacity(OBR2_DISK_HEADER_SIZE + zeros.len());
            prologue.extend_from_slice(&hdr);
            prologue.extend_from_slice(&zeros);
            disks[slot].write_all_at(0, &prologue, fsync)?;
        }

        let counts: Vec<u64> = disk_table.values().map(|d| d.total_chunks).collect();
        let usable = calc_usable_chunks(&counts, redundancy) * u64::from(block_size);
        let vsize = virtual_size.unwrap_or_else(|| usable.max(u64::from(block_size) * 16));

        let fresh_member_count = disks.len();
        let mut pool = Self {
            pool_uuid,
            block_size,
            redundancy,
            generation: 0,
            virtual_size: vsize,
            disk_table,
            uuid_to_slot,
            disks,
            stripes: BTreeMap::new(),
            wide_stripes: BTreeMap::new(),
            committed_meta_chunks: BTreeSet::new(),
            manifest_replicas: Vec::new(),
            manifest_tree_replicas: Vec::new(),
            page_replicas: Vec::new(),
            has_stale_members: false,
            fresh_member_count,
            last_meta_raw_bytes: 0,
            last_meta_compressed_bytes: 0,
            identities,
            fsync,
            read_only: false,
            fenced: false,
            frozen: false,
            pinned_profile: None,
            verify_reads: false,
            ext_meta: Obr2ExtMeta::default(),
            crypto: None,
            telemetry: PoolTelemetry::default(),
            arc_cache: ArcReadCache::default(),
            write_hook: None,
        };
        pool.commit_generation(0, pool.stripes.clone(), pool.redundancy, pool.disk_table.clone(), None)?;
        Ok(pool)
    }

    /// Open an existing `OBR2` pool in any bay order (including degraded up to `t` missing drives).
    pub fn open<P: AsRef<Path>>(disk_paths: &[P], opts: Obr2OpenOptions) -> Result<Self> {
        if disk_paths.is_empty() {
            return Err(ObrError::InvalidArgument("No disk paths provided".into()));
        }
        if opts.allow_unlocked_read_only && !opts.read_only {
            return Err(ObrError::InvalidArgument(
                "allow_unlocked_read_only requires read_only=true".into(),
            ));
        }

        let mut identities = HashSet::new();
        let mut raw_members: BTreeMap<String, (Obr2DiskHeader, LockedMember, Option<u64>)> =
            BTreeMap::new();
        let mut pool_uuid = String::new();
        let mut block_size = 0u32;
        let mut best_sb: Option<Obr2RootSuperblock> = None;
        let mut conflict = false;

        for p in disk_paths {
            let (file, id, file_len, canonical, holds_lock) = if opts.allow_unlocked_read_only {
                let (f, id, len, c) = LockedMember::open_read_only_unlocked(p.as_ref())?;
                (f, id, len, c, false)
            } else {
                let (f, id, len, c) = LockedMember::open_locked(p.as_ref(), opts.read_only)?;
                (f, id, len, c, true)
            };
            if !identities.insert(id) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate member file: {}",
                    canonical.display()
                )));
            }
            let mut raw_hdr = vec![0u8; OBR2_DISK_HEADER_SIZE];
            read_exact_file_at(&file, 0, &mut raw_hdr)?;
            let info = parse_obr2_disk_header(&raw_hdr)?;
            validate_backing_geometry(
                &canonical,
                file_len,
                OBR2_DATA_ARENA_OFFSET,
                info.total_chunks,
                info.block_size,
            )?;
            if raw_members.is_empty() {
                pool_uuid = info.pool_uuid.clone();
                block_size = info.block_size;
            } else if info.pool_uuid != pool_uuid || info.block_size != block_size {
                return Err(ObrError::InvalidFormat(format!(
                    "Disk {} belongs to a different OBR2 pool or geometry",
                    canonical.display()
                )));
            }
            if raw_members.contains_key(&info.disk_uuid) {
                return Err(ObrError::InvalidFormat(format!(
                    "Duplicate disk UUID: {}",
                    info.disk_uuid
                )));
            }

            let mut member_max_gen: Option<u64> = None;
            for (idx, off) in [(0u64, OBR2_SB_SLOT_A_OFFSET), (1u64, OBR2_SB_SLOT_B_OFFSET)] {
                let mut sb_raw = vec![0u8; OBR2_SB_SLOT_SIZE];
                // Fail closed on superblock I/O errors so an unreadable newer slot can never
                // silently cause writable recovery to roll back onto an older generation.
                read_exact_file_at(&file, off, &mut sb_raw)?;
                if let Some(sb) = parse_obr2_superblock(&sb_raw, idx)? {
                    member_max_gen =
                        Some(member_max_gen.map_or(sb.generation, |g| g.max(sb.generation)));
                    match &best_sb {
                        None => {
                            best_sb = Some(sb);
                            conflict = false;
                        }
                        Some(cur) if sb.generation > cur.generation => {
                            best_sb = Some(sb);
                            conflict = false;
                        }
                        Some(cur) if sb.generation == cur.generation => {
                            if cur != &sb {
                                conflict = true;
                            }
                        }
                        Some(_) => {}
                    }
                }
            }

            let member = LockedMember::from_open_with_lock(
                canonical,
                info.disk_uuid.clone(),
                info.total_chunks,
                block_size,
                OBR2_DATA_ARENA_OFFSET,
                id,
                file,
                opts.read_only,
                holds_lock,
            );
            raw_members.insert(info.disk_uuid.clone(), (info, member, member_max_gen));
        }

        let sb = best_sb.ok_or_else(|| {
            ObrError::InvalidFormat("No valid OBR2 superblock found on provided disks".into())
        })?;
        if conflict {
            return Err(ObrError::SplitBrain {
                generation: sb.generation,
                detail: "conflicting OBR2 root superblocks across disks".into(),
            });
        }

        let mut disk_table = BTreeMap::new();
        let mut uuid_to_slot = BTreeMap::new();
        for entry in &sb.disks {
            if disk_table.insert(entry.disk_slot, entry.clone()).is_some() {
                return Err(ObrError::InvalidFormat(format!(
                    "Duplicate OBR2 disk_slot {} in superblock",
                    entry.disk_slot
                )));
            }
            if uuid_to_slot
                .insert(entry.disk_uuid.clone(), entry.disk_slot)
                .is_some()
            {
                return Err(ObrError::InvalidFormat(format!(
                    "Duplicate OBR2 disk_uuid {} in superblock",
                    entry.disk_uuid
                )));
            }
        }

        let mut disks = BTreeMap::new();
        let mut kept_identities = HashSet::new();
        let mut stale_slots: Vec<u16> = Vec::new();
        let mut fresh_member_count = 0usize;
        for (du, (_hdr, member, member_max_gen)) in raw_members {
            if let Some(&slot) = uuid_to_slot.get(&du) {
                if member_max_gen != Some(sb.generation) {
                    stale_slots.push(slot);
                } else {
                    fresh_member_count += 1;
                }
                kept_identities.insert(member.identity);
                disks.insert(slot, member);
            } else if member_max_gen.is_some() {
                return Err(ObrError::InvalidFormat(format!(
                    "Disk {du} has a valid OBR2 superblock but is not in committed membership"
                )));
            }
            // Otherwise: uncommitted add_disk candidate — dropped cleanly on open.
        }
        let mut has_stale_members = !stale_slots.is_empty();

        // Require strict majority quorum on writable open by default so disjoint subsets
        // cannot independently accept writes and cause silent split-brain on reassembly.
        if !opts.read_only
            && !opts.allow_degraded_write
            && disks.len().saturating_mul(2) <= disk_table.len()
        {
            return Err(ObrError::PolicyBlocked(format!(
                "Refusing writable OBR2 open without majority quorum ({}/{} known disks present); open read-only or set allow_degraded_write=true",
                disks.len(),
                disk_table.len()
            )));
        }

        if sb.meta_raw_bytes > MAX_OBR2_META_RAW_BYTES {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 meta_raw_bytes {} exceeds safety limit ({MAX_OBR2_META_RAW_BYTES})",
                sb.meta_raw_bytes
            )));
        }
        if sb.meta_compressed_bytes > MAX_OBR2_META_COMPRESSED_BYTES {
            return Err(ObrError::InvalidFormat(format!(
                "OBR2 meta_compressed_bytes {} exceeds safety limit ({MAX_OBR2_META_COMPRESSED_BYTES})",
                sb.meta_compressed_bytes
            )));
        }
        validate_replica_list(&sb.manifest_replicas, &disk_table, "manifest")?;

        // Load replicated manifest root (single-chunk `OBR2MFST` or multi-level `OBR2MDIR` tree).
        let expected_pages = (sb.meta_compressed_bytes as usize)
            .div_ceil(block_size as usize)
            .max(1);
        let mut committed_meta_chunks = BTreeSet::new();
        for rep in &sb.manifest_replicas {
            if !committed_meta_chunks.insert((rep.disk_slot, rep.chunk)) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 manifest aliases physical chunk (slot {}, chunk {})",
                    rep.disk_slot, rep.chunk
                )));
            }
        }
        let mut manifest_tree_replicas: Vec<Vec<ChunkReplica>> = Vec::new();
        let mut cur = read_replicated_chunk(&disks, &sb.manifest_replicas, "manifest")?;
        let manifest_pages = {
            let mut decoded_pages = None;
            for depth in 0..=MAX_OBR2_MANIFEST_DEPTH {
                if cur.starts_with(OBR2_MANIFEST_MAGIC) {
                    decoded_pages = Some(decode_manifest(&cur, expected_pages, depth > 0)?);
                    break;
                } else if cur.starts_with(OBR2_MANIFEST_DIR_MAGIC) {
                    if depth == MAX_OBR2_MANIFEST_DEPTH {
                        return Err(ObrError::InvalidFormat(
                            "OBR2 manifest directory depth exceeds limit".into(),
                        ));
                    }
                    let (payload_len, payload_crc, level_chunks) =
                        decode_manifest_dir(&cur, block_size, depth > 0)?;
                    let mut reassembled = Vec::with_capacity(payload_len);
                    for (idx, child_reps) in level_chunks.into_iter().enumerate() {
                        let label = format!("manifest tree L{depth}[{idx}]");
                        validate_replica_list(&child_reps, &disk_table, &label)?;
                        for rep in &child_reps {
                            if !committed_meta_chunks.insert((rep.disk_slot, rep.chunk)) {
                                return Err(ObrError::InvalidFormat(format!(
                                    "OBR2 {label} aliases physical chunk (slot {}, chunk {})",
                                    rep.disk_slot, rep.chunk
                                )));
                            }
                        }
                        let chunk = read_replicated_chunk(&disks, &child_reps, &label)?;
                        let remaining = payload_len.saturating_sub(reassembled.len());
                        let take = remaining.min(chunk.len());
                        reassembled.extend_from_slice(&chunk[..take]);
                        manifest_tree_replicas.push(child_reps);
                    }
                    if reassembled.len() != payload_len {
                        return Err(ObrError::Integrity(format!(
                            "OBR2 manifest tree payload truncated ({} != {payload_len})",
                            reassembled.len()
                        )));
                    }
                    if crc32c(&reassembled) != payload_crc {
                        return Err(ObrError::Integrity(
                            "OBR2 manifest tree payload CRC32C mismatch".into(),
                        ));
                    }
                    cur = reassembled;
                } else {
                    return Err(ObrError::InvalidFormat("Bad OBR2 manifest magic".into()));
                }
            }
            decoded_pages.ok_or_else(|| {
                ObrError::InvalidFormat("OBR2 manifest directory depth exceeds limit".into())
            })?
        };
        let target_compressed = sb.meta_compressed_bytes as usize;
        let mut compressed = Vec::with_capacity(target_compressed);
        for (page_idx, page_reps) in manifest_pages.iter().enumerate() {
            validate_replica_list(page_reps, &disk_table, &format!("meta page {page_idx}"))?;
            for rep in page_reps {
                committed_meta_chunks.insert((rep.disk_slot, rep.chunk));
            }
            let chunk = read_replicated_chunk(&disks, page_reps, &format!("meta page {page_idx}"))?;
            let remaining = target_compressed.saturating_sub(compressed.len());
            let take = remaining.min(chunk.len());
            compressed.extend_from_slice(&chunk[..take]);
        }
        if compressed.len() != target_compressed {
            return Err(ObrError::Integrity(format!(
                "OBR2 compressed metadata truncated ({} != {target_compressed})",
                compressed.len()
            )));
        }
        if crc32c(&compressed) != sb.meta_crc32c {
            return Err(ObrError::Integrity(
                "OBR2 compressed metadata stream CRC32C mismatch".into(),
            ));
        }
        let decompressed = zstd::bulk::decompress(&compressed, sb.meta_raw_bytes as usize)
            .map_err(|e| ObrError::Integrity(format!("OBR2 zstd metadata decode failed: {e}")))?;
        let (stripes, ext_meta) = decode_stripe_map_with_ext(&decompressed)?;
        if stripes.len() as u64 != sb.stripe_count {
            return Err(ObrError::Integrity(format!(
                "OBR2 stripe count mismatch (header {}, decoded {})",
                sb.stripe_count,
                stripes.len()
            )));
        }
        let allow_dedup = ext_meta.dedup_enabled || !ext_meta.dedup_table.is_empty();
        validate_obr2_state(
            &sb,
            &disk_table,
            &disks,
            &manifest_tree_replicas,
            &manifest_pages,
            &stripes,
            allow_dedup,
        )?;
        // Fail-closed encryption unlock check: if pool is encrypted (superblock flag OR ext_meta),
        // require valid key material before exposing ANY data or returning a handle!
        let is_encrypted = (sb.flags & OBR2_FLAG_ENCRYPTED) != 0 || ext_meta.encryption.is_some();
        let crypto = if is_encrypted {
            let Some(ref enc_meta) = ext_meta.encryption else {
                return Err(ObrError::InvalidFormat(
                    "OBR2 superblock marks pool encrypted, but encryption metadata is missing".into(),
                ));
            };
            let Some(ref key_mat) = opts.encryption_key else {
                return Err(ObrError::PolicyBlocked(
                    "OBR2 pool is encrypted at rest — supply passphrase or keyfile to unlock".into(),
                ));
            };
            Some(PoolCryptoContext::unlock(enc_meta, key_mat)?)
        } else {
            None
        };
        // Validate extended metadata references (snapshot chunk bounds + spare slot membership).
        for &sp_slot in &ext_meta.spare_slots {
            if !disk_table.contains_key(&sp_slot) {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 hot-spare references unknown disk slot {sp_slot}"
                )));
            }
        }
        for (snap_name, snap) in &ext_meta.snapshots {
            for (&sid, st) in &snap.stripes {
                for col in &st.cols {
                    let Some(entry) = disk_table.get(&col.disk_slot) else {
                        return Err(ObrError::InvalidFormat(format!(
                            "OBR2 snapshot '{snap_name}' stripe {sid} references unknown disk slot {}",
                            col.disk_slot
                        )));
                    };
                    if col.chunk >= entry.total_chunks {
                        return Err(ObrError::InvalidFormat(format!(
                            "OBR2 snapshot '{snap_name}' stripe {sid} chunk {} out of range for slot {}",
                            col.chunk, col.disk_slot
                        )));
                    }
                }
            }
        }
        for (ds_name, ds) in &ext_meta.datasets {
            for (&sid, st) in &ds.stripes {
                for col in &st.cols {
                    let Some(entry) = disk_table.get(&col.disk_slot) else {
                        return Err(ObrError::InvalidFormat(format!(
                            "OBR2 dataset '{ds_name}' stripe {sid} references unknown disk slot {}",
                            col.disk_slot
                        )));
                    };
                    if col.chunk >= entry.total_chunks {
                        return Err(ObrError::InvalidFormat(format!(
                            "OBR2 dataset '{ds_name}' stripe {sid} chunk {} out of range for slot {}",
                            col.chunk, col.disk_slot
                        )));
                    }
                }
            }
            for (ds_snap_name, dsnap) in &ds.snapshots {
                for (&sid, st) in &dsnap.stripes {
                    for col in &st.cols {
                        let Some(entry) = disk_table.get(&col.disk_slot) else {
                            return Err(ObrError::InvalidFormat(format!(
                                "OBR2 dataset '{ds_name}@{ds_snap_name}' stripe {sid} references unknown disk slot {}",
                                col.disk_slot
                            )));
                        };
                        if col.chunk >= entry.total_chunks {
                            return Err(ObrError::InvalidFormat(format!(
                                "OBR2 dataset '{ds_name}@{ds_snap_name}' stripe {sid} chunk {} out of range for slot {}",
                                col.chunk, col.disk_slot
                            )));
                        }
                    }
                }
            }
        }

        // Roll forward any stale present members BEFORE returning a writable handle so
        // subsequent CoW chunk allocations cannot overwrite chunks still referenced by
        // an older fallback superblock before the next generation is published.
        if !opts.read_only && has_stale_members {
            let sb_bytes = pack_obr2_superblock(&sb)?;
            let slot_off = if (sb.generation & 1) == 0 {
                OBR2_SB_SLOT_A_OFFSET
            } else {
                OBR2_SB_SLOT_B_OFFSET
            };
            for &slot in &stale_slots {
                disks[&slot].write_all_at(slot_off, &sb_bytes, opts.fsync)?;
            }
            fresh_member_count = disks.len();
            has_stale_members = false;
        }

        let wide_stripes = stripes
            .iter()
            .filter_map(|(&id, st)| (st.k > 1).then_some((id, st.k)))
            .collect();
        let frozen = (sb.flags & OBR2_FLAG_FROZEN) != 0;
        let verify_reads = opts.verify_reads || (sb.flags & OBR2_FLAG_VERIFY_READS) != 0;

        Ok(Self {
            pool_uuid,
            block_size,
            redundancy: sb.redundancy as usize,
            generation: sb.generation,
            virtual_size: sb.virtual_size,
            disk_table,
            uuid_to_slot,
            disks,
            stripes,
            wide_stripes,
            committed_meta_chunks,
            manifest_replicas: sb.manifest_replicas,
            manifest_tree_replicas,
            page_replicas: manifest_pages,
            has_stale_members,
            fresh_member_count,
            last_meta_raw_bytes: sb.meta_raw_bytes as usize,
            last_meta_compressed_bytes: sb.meta_compressed_bytes as usize,
            identities: kept_identities,
            fsync: opts.fsync,
            read_only: opts.read_only,
            fenced: false,
            frozen,
            pinned_profile: sb.pinned_profile,
            verify_reads,
            ext_meta,
            crypto,
            telemetry: PoolTelemetry::default(),
            arc_cache: ArcReadCache::default(),
            write_hook: opts.write_hook,
        })
    }

    pub fn pool_uuid(&self) -> &str {
        &self.pool_uuid
    }

    pub fn snapshot_by_name(&self, name: &str) -> Option<&Obr2Snapshot> {
        self.ext_meta.snapshots.get(name)
    }

    pub fn is_encrypted(&self) -> bool {
        self.ext_meta.encryption.is_some()
    }

    pub fn redundancy(&self) -> usize {
        self.redundancy
    }

    pub fn generation(&self) -> u64 {
        self.generation
    }

    pub fn has_stale_members(&self) -> bool {
        self.has_stale_members
    }

    pub fn stripe_ids(&self) -> Vec<u64> {
        self.stripes.keys().copied().collect()
    }

    pub fn stripe_count(&self) -> usize {
        self.stripes.len()
    }

    pub(crate) fn manifest_chunk_count(&self) -> usize {
        usize::from(!self.manifest_replicas.is_empty()) + self.manifest_tree_replicas.len()
    }

    #[cfg(test)]
    fn manifest_tree_chunk_on_disk(&self, disk_path: &Path) -> Option<u64> {
        let canonical = std::fs::canonicalize(disk_path).ok()?;
        let slot = self.disks.iter().find_map(|(&s, d)| (d.path == canonical).then_some(s))?;
        self.manifest_tree_replicas
            .iter()
            .flat_map(|reps| reps.iter())
            .find(|r| r.disk_slot == slot)
            .map(|r| r.chunk)
    }

    pub(crate) fn all_meta_replica_sets(&self) -> impl Iterator<Item = &[ChunkReplica]> {
        std::iter::once(self.manifest_replicas.as_slice())
            .chain(self.manifest_tree_replicas.iter().map(Vec::as_slice))
            .chain(self.page_replicas.iter().map(Vec::as_slice))
    }

    pub fn disk_total_chunks(&self, disk_uuid: &str) -> Option<u64> {
        let slot = self.uuid_to_slot.get(disk_uuid)?;
        self.disk_table.get(slot).map(|d| d.total_chunks)
    }

    pub fn disk_info_by_path(&self, canonical_path: &Path) -> Option<(String, u64)> {
        self.disks
            .values()
            .find(|m| m.path == canonical_path)
            .map(|m| (m.disk_uuid.clone(), m.total_chunks))
    }

    pub fn sample_allocated_chunk(
        &self,
        target_disk_uuid: Option<&str>,
    ) -> Option<(String, PathBuf, u64)> {
        for st in self.stripes.values() {
            for col in &st.cols {
                let Some(member) = self.disks.get(&col.disk_slot) else {
                    continue;
                };
                if let Some(want) = target_disk_uuid {
                    if member.disk_uuid != want {
                        continue;
                    }
                }
                return Some((member.disk_uuid.clone(), member.path.clone(), col.chunk));
            }
        }
        None
    }

    pub fn disk_path_by_uuid(&self, disk_uuid: &str) -> Option<&Path> {
        let slot = self.uuid_to_slot.get(disk_uuid)?;
        self.disks.get(slot).map(|d| d.path.as_path())
    }

    pub fn first_stripe_chunk_location(&self, stripe_id: u64) -> Option<(PathBuf, u64)> {
        let entry = self.stripes.get(&stripe_id)?;
        entry.cols.iter().find_map(|col| {
            self.disks
                .get(&col.disk_slot)
                .map(|disk| (disk.path.clone(), col.chunk))
        })
    }

    pub fn disk_chunk_for_stripe(&self, stripe_id: u64, disk_path: &Path) -> Option<u64> {
        let canonical = std::fs::canonicalize(disk_path).ok()?;
        let entry = self.stripes.get(&stripe_id)?;
        entry.cols.iter().find_map(|col| {
            self.disks
                .get(&col.disk_slot)
                .filter(|d| d.path == canonical)
                .map(|_| col.chunk)
        })
    }

    pub fn logical_allocated_bytes(&self) -> u64 {
        let bs = u64::from(self.block_size);
        self.stripes.values().fold(0u64, |acc, st| {
            acc.saturating_add(u64::from(st.k).saturating_mul(bs))
        })
    }

    pub fn set_write_hook(&mut self, hook: Option<WriteHook>) {
        self.write_hook = hook;
    }

    /// Detailed structural inspection snapshot (metadata tree, manifest format, per-disk slots).
    pub fn layout_info(&self) -> Obr2LayoutInfo {
        let used = self.used_chunks_per_slot();
        let mut mirror_stripes = 0usize;
        let mut cauchy_rs_stripes = 0usize;
        for st in self.stripes.values() {
            match st.mode {
                Obr2StripeMode::Mirror => mirror_stripes += 1,
                Obr2StripeMode::CauchyRs => cauchy_rs_stripes += 1,
            }
        }
        let manifest_format = if !self.manifest_tree_replicas.is_empty() {
            "OBR2MDIR".to_string()
        } else {
            "OBR2MFST".to_string()
        };
        let disks = self
            .disk_table
            .iter()
            .map(|(&slot, entry)| {
                let member = self.disks.get(&slot);
                let used_chunks = used.get(&slot).map_or(0, BTreeSet::len) as u64;
                Obr2DiskStatus {
                    disk_slot: slot,
                    disk_uuid: entry.disk_uuid.clone(),
                    path: member.map(|m| m.path.display().to_string()),
                    present: member.is_some(),
                    total_chunks: entry.total_chunks,
                    used_chunks,
                    free_chunks: entry.total_chunks.saturating_sub(used_chunks),
                }
            })
            .collect();
        Obr2LayoutInfo {
            pool_uuid: self.pool_uuid.clone(),
            generation: self.generation,
            block_size: self.block_size,
            redundancy: self.redundancy,
            manifest_format,
            manifest_segments: self.manifest_chunk_count(),
            metadata_pages: self.page_replicas.len(),
            metadata_raw_bytes: self.last_meta_raw_bytes,
            metadata_compressed_bytes: self.last_meta_compressed_bytes,
            mirror_stripes,
            cauchy_rs_stripes,
            has_stale_members: self.has_stale_members,
            disks,
        }
    }

    pub fn is_fenced(&self) -> bool {
        self.fenced
    }

    pub fn is_frozen(&self) -> bool {
        self.frozen
    }

    pub fn pinned_profile(&self) -> Option<Obr2Profile> {
        self.pinned_profile
    }

    pub fn verify_reads_enabled(&self) -> bool {
        self.verify_reads
    }

    pub(crate) fn require_writable_allow_frozen(&self) -> Result<()> {
        if self.read_only {
            return Err(ObrError::ReadOnly("OBR2 pool opened read-only".into()));
        }
        if self.fenced {
            return Err(ObrError::AmbiguousCommit(
                "OBR2 pool fenced after partial publish; reopen before writing".into(),
            ));
        }
        Ok(())
    }

    pub(crate) fn require_writable(&self) -> Result<()> {
        self.require_writable_allow_frozen()?;
        if self.frozen {
            return Err(ObrError::PolicyBlocked(
                "OBR2 pool is frozen for maintenance (no gen bumps allowed); run `obr thaw` first"
                    .into(),
            ));
        }
        Ok(())
    }

    pub fn usable_capacity_bytes(&self) -> u64 {
        let counts: Vec<u64> = self
            .disks
            .iter()
            .filter(|(slot, _)| !self.ext_meta.spare_slots.contains(slot))
            .map(|(_, d)| d.total_chunks)
            .collect();
        calc_usable_chunks(&counts, self.redundancy) * u64::from(self.block_size)
    }

    pub(crate) fn used_chunks_per_slot(&self) -> BTreeMap<u16, BTreeSet<u64>> {
        let mut used: BTreeMap<u16, BTreeSet<u64>> = self
            .disk_table
            .keys()
            .map(|&slot| (slot, BTreeSet::new()))
            .collect();
        for st in self.stripes.values() {
            for col in &st.cols {
                used.entry(col.disk_slot).or_default().insert(col.chunk);
            }
        }
        // Pin every chunk referenced by ANY active CoW snapshot so live writes never overwrite it!
        for snap in self.ext_meta.snapshots.values() {
            for st in snap.stripes.values() {
                for col in &st.cols {
                    used.entry(col.disk_slot).or_default().insert(col.chunk);
                }
            }
        }
        // Pin every chunk referenced by ANY independent dataset & dataset snapshot!
        for ds in self.ext_meta.datasets.values() {
            for st in ds.stripes.values() {
                for col in &st.cols {
                    used.entry(col.disk_slot).or_default().insert(col.chunk);
                }
            }
            for snap in ds.snapshots.values() {
                for st in snap.stripes.values() {
                    for col in &st.cols {
                        used.entry(col.disk_slot).or_default().insert(col.chunk);
                    }
                }
            }
        }
        for &(slot, chunk) in &self.committed_meta_chunks {
            used.entry(slot).or_default().insert(chunk);
        }
        used
    }

    pub(crate) fn write_chunk_checked_many(
        &self,
        kind: WriteKind,
        slot: u16,
        chunk: u64,
        data: &[u8],
        joining: &[(u16, &LockedMember)],
    ) -> Result<()> {
        let disk = if let Some(d) = self.disks.get(&slot) {
            d
        } else if let Some((_, jdisk)) = joining.iter().find(|(jslot, _)| *jslot == slot) {
            *jdisk
        } else {
            return Err(ObrError::InvalidFormat(format!("Unknown disk slot {slot}")));
        };
        if let Some(ref hook) = self.write_hook {
            hook(kind, &disk.disk_uuid, chunk)?;
        }
        disk.write_chunk(chunk, data, self.fsync)
    }

    /// Estimate total uncompressed `OBR2MET2` metadata size including extended JSON payload.
    fn projected_meta_raw_bytes(&self, stripe_map_len: usize) -> usize {
        if self.ext_meta.is_empty() {
            stripe_map_len
        } else {
            let ext_len = serde_json::to_vec(&self.ext_meta).map(|v| v.len()).unwrap_or(0);
            stripe_map_len.saturating_add(12).saturating_add(ext_len)
        }
    }

    /// Garbage-collect `dedup_table` entries whose physical chunks are no longer referenced by
    /// any live root stripe, dataset stripe, or snapshot stripe (prevents unbounded stale pins).
    fn prune_orphaned_dedup_entries(
        root_stripes: &BTreeMap<u64, Obr2Stripe>,
        ext_meta: &mut Obr2ExtMeta,
    ) {
        if ext_meta.dedup_table.is_empty() {
            return;
        }
        let mut live: BTreeSet<(u16, u64)> = BTreeSet::new();
        for st in root_stripes.values() {
            for col in &st.cols {
                live.insert((col.disk_slot, col.chunk));
            }
        }
        for snap in ext_meta.snapshots.values() {
            for st in snap.stripes.values() {
                for col in &st.cols {
                    live.insert((col.disk_slot, col.chunk));
                }
            }
        }
        for ds in ext_meta.datasets.values() {
            for st in ds.stripes.values() {
                for col in &st.cols {
                    live.insert((col.disk_slot, col.chunk));
                }
            }
            for snap in ds.snapshots.values() {
                for st in snap.stripes.values() {
                    for col in &st.cols {
                        live.insert((col.disk_slot, col.chunk));
                    }
                }
            }
        }
        ext_meta.dedup_table.retain(|_, entry| {
            !entry.cols.is_empty()
                && entry
                    .cols
                    .iter()
                    .all(|c| live.contains(&(c.disk_slot, c.chunk)))
        });
    }

    pub(crate) fn root_vdev_excluded_slots(&self) -> BTreeSet<u16> {
        if self.ext_meta.vdev_groups.is_empty() {
            return BTreeSet::new();
        }
        let mut vdev_slots: BTreeSet<u16> = BTreeSet::new();
        for vg in self.ext_meta.vdev_groups.values() {
            for &s in &vg.disk_slots {
                vdev_slots.insert(s);
            }
        }
        let unassigned_healthy = self
            .disks
            .keys()
            .filter(|s| !vdev_slots.contains(s) && !self.ext_meta.spare_slots.contains(s))
            .count();
        // Isolate root-pool writes from dedicated vdev groups whenever unassigned drives can satisfy `t+1`.
        if unassigned_healthy >= self.redundancy + 1 {
            vdev_slots
        } else {
            BTreeSet::new()
        }
    }

    pub(crate) fn write_chunk_checked(
        &self,
        kind: WriteKind,
        slot: u16,
        chunk: u64,
        data: &[u8],
        joining: Option<(u16, &LockedMember)>,
    ) -> Result<()> {
        let j_slice: Vec<(u16, &LockedMember)> = joining.into_iter().collect();
        self.write_chunk_checked_many(kind, slot, chunk, data, &j_slice)
    }

    /// Stage replicated CoW zstd metadata pages + manifest, then atomically flip the 4 KiB root superblock.
    pub(crate) fn commit_generation(
        &mut self,
        new_gen: u64,
        new_stripes: BTreeMap<u64, Obr2Stripe>,
        new_redundancy: usize,
        new_disk_table: BTreeMap<u16, Obr2DiskEntry>,
        joining: Option<(u16, &LockedMember)>,
    ) -> Result<()> {
        let j_slice: Vec<(u16, &LockedMember)> = joining.into_iter().collect();
        self.commit_generation_full(
            new_gen,
            new_stripes,
            new_redundancy,
            new_disk_table,
            &j_slice,
            &BTreeSet::new(),
            None,
            None,
            None,
            false,
        )
    }

    #[allow(clippy::too_many_arguments)]
    pub(crate) fn commit_generation_full(
        &mut self,
        new_gen: u64,
        new_stripes: BTreeMap<u64, Obr2Stripe>,
        new_redundancy: usize,
        new_disk_table: BTreeMap<u16, Obr2DiskEntry>,
        joining: &[(u16, &LockedMember)],
        excluded_slots: &BTreeSet<u16>,
        virtual_size_override: Option<u64>,
        ext_meta_override: Option<Obr2ExtMeta>,
        flags_override: Option<(bool, Option<Obr2Profile>, bool)>,
        allow_when_frozen: bool,
    ) -> Result<()> {
        if allow_when_frozen {
            self.require_writable_allow_frozen()?;
        } else {
            self.require_writable()?;
        }
        let bs = self.block_size as usize;
        let next_virtual_size = virtual_size_override.unwrap_or(self.virtual_size);
        let mut next_ext = ext_meta_override.unwrap_or_else(|| self.ext_meta.clone());
        Self::prune_orphaned_dedup_entries(&new_stripes, &mut next_ext);
        let (next_frozen, next_pinned, next_verify) =
            flags_override.unwrap_or((self.frozen, self.pinned_profile, self.verify_reads));

        // Protect ALL chunks referenced by old state, new stripes, AND active snapshots!
        // Also exclude hot-spare slots from receiving metadata replicas.
        let mut combined_excl = excluded_slots.clone();
        for &sp in &next_ext.spare_slots {
            combined_excl.insert(sp);
        }
        let mut alloc = SlotAllocator::from_pool_with_opts(self, joining, &combined_excl, false);
        for st in new_stripes.values() {
            for col in &st.cols {
                alloc.reserve(col.disk_slot, col.chunk);
            }
        }
        for snap in next_ext.snapshots.values() {
            for st in snap.stripes.values() {
                for col in &st.cols {
                    alloc.reserve(col.disk_slot, col.chunk);
                }
            }
        }
        for ds in next_ext.datasets.values() {
            for st in ds.stripes.values() {
                for col in &st.cols {
                    alloc.reserve(col.disk_slot, col.chunk);
                }
            }
            for snap in ds.snapshots.values() {
                for st in snap.stripes.values() {
                    for col in &st.cols {
                        alloc.reserve(col.disk_slot, col.chunk);
                    }
                }
            }
        }

        // 1. Encode and zstd-compress the binary extent map (+ optional OBR2MET2 ext metadata).
        let raw_map = encode_stripe_map_with_ext(&new_stripes, &next_ext)?;
        let meta_raw_bytes = u32::try_from(raw_map.len())
            .ok()
            .filter(|&n| n <= MAX_OBR2_META_RAW_BYTES)
            .ok_or_else(|| {
                ObrError::NoSpace(format!(
                    "OBR2 uncompressed metadata ({} B) exceeds maximum ({MAX_OBR2_META_RAW_BYTES} B)",
                    raw_map.len()
                ))
            })?;
        let compressed = zstd::bulk::compress(&raw_map, 1)
            .map_err(|e| ObrError::InvalidFormat(format!("zstd compress failed: {e}")))?;
        let meta_compressed_bytes = u32::try_from(compressed.len())
            .ok()
            .filter(|&n| n <= MAX_OBR2_META_COMPRESSED_BYTES)
            .ok_or_else(|| {
                ObrError::NoSpace(format!(
                    "OBR2 compressed metadata ({} B) exceeds maximum ({MAX_OBR2_META_COMPRESSED_BYTES} B)",
                    compressed.len()
                ))
            })?;
        let meta_crc = crc32c(&compressed);

        // 2. Stage metadata stream chunks across active primary (non-spare, non-excluded) drives.
        let active_primary_total = self
            .disks
            .keys()
            .filter(|s| !combined_excl.contains(s))
            .count()
            + joining.iter().filter(|(s, _)| !combined_excl.contains(s)).count();
        let present_total = self
            .disks
            .keys()
            .filter(|s| !excluded_slots.contains(s))
            .count()
            + joining.len();
        let replica_factor = active_primary_total.min(new_redundancy + 1).max(1);

        let mut new_meta_chunks = BTreeSet::new();
        let mut page_pointers: Vec<Vec<ChunkReplica>> = Vec::new();
        let chunks_iter: Vec<&[u8]> = if compressed.is_empty() {
            vec![&[]]
        } else {
            compressed.chunks(bs).collect()
        };

        for slice in chunks_iter {
            let mut padded = vec![0u8; bs];
            padded[..slice.len()].copy_from_slice(slice);
            let chunk_crc = crc32c(&padded);
            let chosen = alloc.allocate(replica_factor)?;
            let mut reps = Vec::with_capacity(replica_factor);
            for (slot, ch) in chosen {
                self.write_chunk_checked_many(WriteKind::MetaPage, slot, ch, &padded, joining)?;
                new_meta_chunks.insert((slot, ch));
                reps.push(ChunkReplica {
                    disk_slot: slot,
                    chunk: ch,
                    crc: chunk_crc,
                });
            }
            page_pointers.push(reps);
        }

        // 3. Stage the replicated manifest (single-chunk `OBR2MFST`, or multi-level `OBR2MDIR` tree).
        let mut payload = encode_manifest(&page_pointers);
        if payload.len() > MAX_OBR2_MANIFEST_BYTES {
            return Err(ObrError::NoSpace(format!(
                "OBR2 manifest ({} B) exceeds maximum ({MAX_OBR2_MANIFEST_BYTES} B)",
                payload.len()
            )));
        }
        let mut manifest_tree_replicas: Vec<Vec<ChunkReplica>> = Vec::new();
        let mut depth = 0usize;
        while payload.len() > bs {
            depth += 1;
            if depth > MAX_OBR2_MANIFEST_DEPTH {
                return Err(ObrError::NoSpace(format!(
                    "OBR2 manifest directory depth exceeds maximum ({MAX_OBR2_MANIFEST_DEPTH})"
                )));
            }
            let payload_len = u32::try_from(payload.len())
                .ok()
                .filter(|&n| (n as usize) <= MAX_OBR2_MANIFEST_BYTES)
                .ok_or_else(|| {
                    ObrError::NoSpace(format!(
                        "OBR2 manifest ({} B) exceeds maximum ({MAX_OBR2_MANIFEST_BYTES} B)",
                        payload.len()
                    ))
                })?;
            let payload_crc = crc32c(&payload);
            let mut level_chunks: Vec<Vec<ChunkReplica>> = Vec::new();
            for slice in payload.chunks(bs) {
                let mut padded = vec![0u8; bs];
                padded[..slice.len()].copy_from_slice(slice);
                let chunk_crc = crc32c(&padded);
                let chosen = alloc.allocate(replica_factor)?;
                let mut reps = Vec::with_capacity(replica_factor);
                for (slot, ch) in chosen {
                    self.write_chunk_checked_many(WriteKind::MetaPage, slot, ch, &padded, joining)?;
                    new_meta_chunks.insert((slot, ch));
                    reps.push(ChunkReplica {
                        disk_slot: slot,
                        chunk: ch,
                        crc: chunk_crc,
                    });
                }
                level_chunks.push(reps);
            }
            let next_payload = encode_manifest_dir(&level_chunks, payload_len, payload_crc);
            if next_payload.len() >= payload.len() {
                return Err(ObrError::NoSpace(format!(
                    "OBR2 manifest directory failed to shrink ({} B -> {} B); increase block_size",
                    payload.len(),
                    next_payload.len()
                )));
            }
            manifest_tree_replicas.extend(level_chunks);
            payload = next_payload;
        }
        let mut manifest_chunk = vec![0u8; bs];
        manifest_chunk[..payload.len()].copy_from_slice(&payload);
        let manifest_crc = crc32c(&manifest_chunk);
        let manifest_alloc = alloc.allocate(replica_factor)?;
        let mut manifest_replicas = Vec::with_capacity(replica_factor);
        for (slot, ch) in manifest_alloc {
            self.write_chunk_checked_many(WriteKind::MetaPage, slot, ch, &manifest_chunk, joining)?;
            new_meta_chunks.insert((slot, ch));
            manifest_replicas.push(ChunkReplica {
                disk_slot: slot,
                chunk: ch,
                crc: manifest_crc,
            });
        }

        // 4. Flip alternating A/B 4 KiB root superblock across all present members (joining LAST,
        //    and NEVER onto an excluded/evacuated slot!).
        let mut sb_flags = 0u8;
        if next_frozen {
            sb_flags |= OBR2_FLAG_FROZEN;
        }
        if next_pinned.is_some() {
            sb_flags |= OBR2_FLAG_PROFILE_PINNED;
        }
        if next_verify {
            sb_flags |= OBR2_FLAG_VERIFY_READS;
        }
        if next_ext.encryption.is_some() {
            sb_flags |= OBR2_FLAG_ENCRYPTED;
        }
        let sb = Obr2RootSuperblock {
            generation: new_gen,
            redundancy: new_redundancy as u8,
            flags: sb_flags,
            pinned_profile: next_pinned,
            virtual_size: next_virtual_size,
            stripe_count: new_stripes.len() as u64,
            meta_raw_bytes,
            meta_compressed_bytes,
            meta_crc32c: meta_crc,
            disks: new_disk_table.values().cloned().collect(),
            manifest_replicas: manifest_replicas.clone(),
        };
        let sb_bytes = pack_obr2_superblock(&sb)?;
        let slot_off = if (new_gen & 1) == 0 {
            OBR2_SB_SLOT_A_OFFSET
        } else {
            OBR2_SB_SLOT_B_OFFSET
        };

        let effective_fsync =
            self.fsync && next_ext.write_cache_policy != WriteCachePolicy::BatteryBackedWriteBack;
        let mut attempted = false;
        let res: Result<()> = (|| {
            for (&slot, disk) in &self.disks {
                if excluded_slots.contains(&slot) {
                    continue;
                }
                let trunc = match &self.write_hook {
                    Some(hook) => hook(WriteKind::Superblock, &disk.disk_uuid, new_gen)?,
                    None => None,
                };
                attempted = true;
                let payload = match trunc {
                    Some(t) => &sb_bytes[..t.min(sb_bytes.len())],
                    None => sb_bytes.as_slice(),
                };
                disk.write_all_at(slot_off, payload, effective_fsync)?;
                if let Some(t) = trunc {
                    return Err(ObrError::SimulatedPowerCut(format!(
                        "Simulated torn OBR2 superblock write ({t} B) on {} gen {new_gen}",
                        short_id(&disk.disk_uuid, 8)
                    )));
                }
            }
            for &(_, jdisk) in joining {
                let trunc = match &self.write_hook {
                    Some(hook) => hook(WriteKind::Superblock, &jdisk.disk_uuid, new_gen)?,
                    None => None,
                };
                attempted = true;
                let payload = match trunc {
                    Some(t) => &sb_bytes[..t.min(sb_bytes.len())],
                    None => sb_bytes.as_slice(),
                };
                jdisk.write_all_at(slot_off, payload, effective_fsync)?;
                if let Some(t) = trunc {
                    return Err(ObrError::SimulatedPowerCut(format!(
                        "Simulated torn OBR2 superblock write ({t} B) on joining {} gen {new_gen}",
                        short_id(&jdisk.disk_uuid, 8)
                    )));
                }
            }
            Ok(())
        })();

        match res {
            Ok(()) => {
                self.wide_stripes = new_stripes
                    .iter()
                    .filter_map(|(&id, st)| (st.k > 1).then_some((id, st.k)))
                    .collect();
                self.generation = new_gen;
                self.redundancy = new_redundancy;
                self.virtual_size = next_virtual_size;
                self.stripes = new_stripes;
                self.disk_table = new_disk_table;
                self.committed_meta_chunks = new_meta_chunks;
                self.manifest_replicas = manifest_replicas;
                self.manifest_tree_replicas = manifest_tree_replicas;
                self.page_replicas = page_pointers;
                self.has_stale_members = false;
                self.fresh_member_count = present_total;
                self.last_meta_raw_bytes = meta_raw_bytes as usize;
                self.last_meta_compressed_bytes = compressed.len();
                self.frozen = next_frozen;
                self.pinned_profile = next_pinned;
                self.verify_reads = next_verify;
                self.ext_meta = next_ext;
                Ok(())
            }
            Err(err) => {
                if attempted {
                    self.fenced = true;
                    return Err(match err {
                        ObrError::SimulatedPowerCut(msg) => ObrError::SimulatedPowerCut(msg),
                        other => ObrError::AmbiguousCommit(other.to_string()),
                    });
                }
                Err(err)
            }
        }
    }

    pub(crate) fn stage_stripe_with_alloc_many(
        &self,
        data_blocks: &[&[u8]],
        redundancy: usize,
        allocator: &mut SlotAllocator,
        joining: &[(u16, &LockedMember)],
    ) -> Result<Obr2Stripe> {
        self.stage_stripe_with_tier_many(data_blocks, redundancy, allocator, joining, None)
    }

    pub(crate) fn stage_stripe_with_tier_many(
        &self,
        data_blocks: &[&[u8]],
        redundancy: usize,
        allocator: &mut SlotAllocator,
        joining: &[(u16, &LockedMember)],
        prefer_fast: Option<bool>,
    ) -> Result<Obr2Stripe> {
        let k = data_blocks.len();
        if k == 0 || data_blocks.iter().any(|b| b.len() != self.block_size as usize) {
            return Err(ObrError::InvalidArgument(format!(
                "Each block must be exactly {} B",
                self.block_size
            )));
        }

        let cols_needed = if k == 1 { redundancy + 1 } else { k + redundancy };
        let alloc = allocator.allocate_with_tier(cols_needed, &self.ext_meta.disk_tiers, prefer_fast)?;
        let mut cols = Vec::with_capacity(cols_needed);

        let mode = if k == 1 {
            let c = crc32c(data_blocks[0]);
            for (idx, &(slot, ch)) in alloc.iter().enumerate() {
                self.write_chunk_checked_many(WriteKind::Chunk, slot, ch, data_blocks[0], joining)?;
                cols.push(Obr2Col {
                    shard_idx: idx as u16,
                    disk_slot: slot,
                    chunk: ch,
                    crc: c,
                });
            }
            Obr2StripeMode::Mirror
        } else {
            // Wire rayon multi-threaded parity across wide multi-parity stripes (>= 64 KiB, t >= 2)!
            let parity = if redundancy >= 2 && self.block_size >= 65536 {
                let owned: Vec<Vec<u8>> = data_blocks.iter().map(|b| b.to_vec()).collect();
                let res = crate::perf::encode_stripes_parallel(&[owned], redundancy)?;
                res.into_iter().next().unwrap_or_default()
            } else {
                cauchy_encode(data_blocks, redundancy)?
            };
            for (idx, &blk) in data_blocks.iter().enumerate() {
                let (slot, ch) = alloc[idx];
                self.write_chunk_checked_many(WriteKind::Chunk, slot, ch, blk, joining)?;
                cols.push(Obr2Col {
                    shard_idx: idx as u16,
                    disk_slot: slot,
                    chunk: ch,
                    crc: crc32c(blk),
                });
            }
            for (r, p_blk) in parity.iter().enumerate() {
                let (slot, ch) = alloc[k + r];
                self.write_chunk_checked_many(WriteKind::Chunk, slot, ch, p_blk, joining)?;
                cols.push(Obr2Col {
                    shard_idx: (k + r) as u16,
                    disk_slot: slot,
                    chunk: ch,
                    crc: crc32c(p_blk),
                });
            }
            Obr2StripeMode::CauchyRs
        };

        Ok(Obr2Stripe {
            mode,
            k: k as u16,
            t: redundancy as u8,
            cols,
        })
    }

    pub(crate) fn stage_stripe_with_alloc(
        &self,
        data_blocks: &[&[u8]],
        redundancy: usize,
        allocator: &mut SlotAllocator,
    ) -> Result<Obr2Stripe> {
        self.stage_stripe_with_alloc_many(data_blocks, redundancy, allocator, &[])
    }

    fn prefer_fast_tier_for_stripe(&self, stripe_id: u64) -> Option<bool> {
        if self.ext_meta.disk_tiers.is_empty() {
            return None;
        }
        let off = stripe_id.saturating_mul(u64::from(self.block_size));
        for lun in self.ext_meta.luns.values() {
            if off >= lun.offset_bytes && off < lun.offset_bytes.saturating_add(lun.length_bytes) {
                return match lun.intent {
                    LunIntent::RandomDb => Some(true),
                    LunIntent::SequentialMedia | LunIntent::BackupArchive => Some(false),
                    LunIntent::General => None,
                };
            }
        }
        // If pool has explicit WriteLog (SLOG) disks, prefer them for single-block writes automatically.
        if self
            .ext_meta
            .disk_tiers
            .values()
            .any(|&t| matches!(t, DiskTier::WriteLog))
        {
            return Some(true);
        }
        None
    }

    fn compress_block_if_beneficial(codec: CompressionCodec, raw: &[u8]) -> (Vec<u8>, Option<u32>) {
        let Some(level) = codec.zstd_level() else {
            return (raw.to_vec(), None);
        };
        if raw.len() <= 16 {
            return (raw.to_vec(), None);
        }
        if let Ok(compressed) = zstd::bulk::compress(raw, level) {
            if 12 + compressed.len() < raw.len() {
                let mut framed = vec![0u8; raw.len()];
                framed[0..8].copy_from_slice(OBR2_COMP_MAGIC);
                framed[8..12].copy_from_slice(&(compressed.len() as u32).to_le_bytes());
                framed[12..12 + compressed.len()].copy_from_slice(&compressed);
                return (framed, Some(compressed.len() as u32));
            }
        }
        (raw.to_vec(), None)
    }

    fn decompress_block_if_marked(
        buf: &[u8],
        comp_len: Option<u32>,
        expected_bs: usize,
    ) -> Result<Vec<u8>> {
        let Some(clen) = comp_len else {
            return Ok(buf.to_vec());
        };
        let cl = clen as usize;
        if buf.len() < 12 + cl || &buf[0..8] != OBR2_COMP_MAGIC {
            return Err(ObrError::Integrity(
                "Corrupt or missing OBR2ZS01 compressed block header".into(),
            ));
        }
        let stored_len = u32::from_le_bytes(buf[8..12].try_into().unwrap());
        if stored_len != clen {
            return Err(ObrError::Integrity(format!(
                "Compressed block length mismatch ({stored_len} != {clen})"
            )));
        }
        let out = zstd::bulk::decompress(&buf[12..12 + cl], expected_bs)
            .map_err(|e| ObrError::Integrity(format!("OBR2 zstd block decompress failed: {e}")))?;
        if out.len() != expected_bs {
            return Err(ObrError::Integrity(format!(
                "Decompressed block size mismatch ({} != {expected_bs})",
                out.len()
            )));
        }
        Ok(out)
    }

    fn clear_stripe_transform_meta(ext: &mut Obr2ExtMeta, stripe_id: u64, old_k: u16) {
        for i in 0..old_k {
            let key = format!("{stripe_id}:{i}");
            ext.stripe_auth_tags.remove(&key);
            ext.compressed_blocks.remove(&key);
            ext.block_sha256.remove(&key);
        }
    }

    pub(crate) fn missing_primary_slots(&self) -> Vec<u16> {
        self.disk_table
            .keys()
            .copied()
            .filter(|s| !self.disks.contains_key(s) && !self.ext_meta.spare_slots.contains(s))
            .collect()
    }

    /// Reusable logical block transform (`compress -> sha256 -> encrypt -> stage`) shared by
    /// both the root pool AND independent [`Obr2Dataset`] volumes!
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn stage_transformed_blocks_generic(
        &self,
        stripe_id: u64,
        data_blocks: &[&[u8]],
        redundancy: usize,
        compression: CompressionCodec,
        checksum: ChecksumAlgo,
        prefer_fast: Option<bool>,
        allocator: &mut SlotAllocator,
        nonce_counter: &mut u64,
        auth_tags: &mut BTreeMap<String, Obr2BlockAuth>,
        comp_blocks: &mut BTreeMap<String, u32>,
        sha_map: &mut BTreeMap<String, String>,
    ) -> Result<Obr2Stripe> {
        let k = data_blocks.len();
        if k == 0 || data_blocks.iter().any(|b| b.len() != self.block_size as usize) {
            return Err(ObrError::InvalidArgument(format!(
                "Each block must be exactly {} B",
                self.block_size
            )));
        }
        let mut prepared_blocks: Vec<Vec<u8>> = Vec::with_capacity(k);
        for (idx, &raw) in data_blocks.iter().enumerate() {
            let key = format!("{stripe_id}:{idx}");
            if checksum == ChecksumAlgo::Sha256 {
                let d = digest::digest(&digest::SHA256, raw);
                sha_map.insert(key.clone(), hex_encode(d.as_ref()));
            } else {
                sha_map.remove(&key);
            }
            let (after_comp, comp_len) = Self::compress_block_if_beneficial(compression, raw);
            if let Some(clen) = comp_len {
                comp_blocks.insert(key.clone(), clen);
                self.telemetry
                    .record_compression(raw.len().saturating_sub(clen as usize) as u64);
            } else {
                comp_blocks.remove(&key);
            }
            let final_blk = if let Some(ref crypto) = self.crypto {
                *nonce_counter = nonce_counter.saturating_add(1);
                let epoch = *nonce_counter;
                let (ct, tag) = crypto.seal_fixed_block(
                    &self.pool_uuid,
                    stripe_id,
                    idx as u16,
                    epoch,
                    &after_comp,
                )?;
                auth_tags.insert(
                    key,
                    Obr2BlockAuth {
                        nonce_epoch: epoch,
                        tag_hex: hex_encode(&tag),
                        aad_stripe_id: None,
                    },
                );
                ct
            } else {
                auth_tags.remove(&key);
                after_comp
            };
            prepared_blocks.push(final_blk);
        }
        let refs: Vec<&[u8]> = prepared_blocks.iter().map(Vec::as_slice).collect();
        self.stage_stripe_with_tier_many(&refs, redundancy, allocator, &[], prefer_fast)
    }

    pub(crate) fn verify_block_sha256_map(
        stripe_id: u64,
        blocks: &[Vec<u8>],
        sha_map: &BTreeMap<String, String>,
    ) -> Result<()> {
        for (idx, blk) in blocks.iter().enumerate() {
            let key = format!("{stripe_id}:{idx}");
            if let Some(expected_hex) = sha_map.get(&key) {
                let actual = hex_encode(digest::digest(&digest::SHA256, blk).as_ref());
                if &actual != expected_hex {
                    return Err(ObrError::Integrity(format!(
                        "SHA-256 end-to-end checksum mismatch on stripe {stripe_id}:{idx}"
                    )));
                }
            }
        }
        Ok(())
    }

    /// Apply opt-in dedup (for `k == 1`), transparent zstd compression, and native AEAD encryption
    /// (`dedup -> compress -> encrypt -> parity`) and stage the stripe onto disk.
    fn stage_logical_stripe(
        &self,
        stripe_id: u64,
        data_blocks: &[&[u8]],
        redundancy: usize,
        allocator: &mut SlotAllocator,
        next_stripes: &BTreeMap<u64, Obr2Stripe>,
        next_ext: &mut Obr2ExtMeta,
    ) -> Result<Obr2Stripe> {
        let k = data_blocks.len();
        if k == 0 || data_blocks.iter().any(|b| b.len() != self.block_size as usize) {
            return Err(ObrError::InvalidArgument(format!(
                "Each block must be exactly {} B",
                self.block_size
            )));
        }
        let old_k = next_stripes.get(&stripe_id).map_or(0, |s| s.k);
        Self::clear_stripe_transform_meta(next_ext, stripe_id, old_k);

        // 1. Opt-in SHA-256 content-addressed deduplication for single-block writes (`k == 1`).
        let dedup_hash = if next_ext.dedup_enabled && k == 1 {
            let d = digest::digest(&digest::SHA256, data_blocks[0]);
            Some(hex_encode(d.as_ref()))
        } else {
            None
        };
        if let Some(ref hash) = dedup_hash {
            if let Some(existing) = next_ext.dedup_table.get(hash).cloned() {
                if usize::from(existing.t) == redundancy
                    && existing.cols.len() == redundancy + 1
                    && existing.cols.iter().all(|c| self.disks.contains_key(&c.disk_slot))
                {
                    // Ensure all shared physical chunks are still referenced by at least one live stripe
                    // (so CoW allocator could never have reclaimed/overwritten them).
                    let all_live = existing.cols.iter().all(|ec| {
                        next_stripes.values().any(|st| {
                            st.cols
                                .iter()
                                .any(|c| c.disk_slot == ec.disk_slot && c.chunk == ec.chunk)
                        })
                    });
                    if all_live {
                        let key = format!("{stripe_id}:0");
                        if let Some(clen) = existing.compressed_len {
                            next_ext.compressed_blocks.insert(key.clone(), clen);
                        }
                        if let Some(auth) = existing.block_auth {
                            next_ext.stripe_auth_tags.insert(key, auth);
                        }
                        self.telemetry.record_dedup_hit(u64::from(self.block_size));
                        return Ok(Obr2Stripe {
                            mode: Obr2StripeMode::Mirror,
                            k: 1,
                            t: redundancy as u8,
                            cols: existing.cols,
                        });
                    }
                }
            }
        }

        // 2. Transparent compression -> SHA-256 checksum -> native AEAD encryption per block.
        let mut prepared_blocks: Vec<Vec<u8>> = Vec::with_capacity(k);
        let mut first_comp_len: Option<u32> = None;
        let mut first_block_auth: Option<Obr2BlockAuth> = None;
        for (idx, &raw) in data_blocks.iter().enumerate() {
            let key = format!("{stripe_id}:{idx}");
            if next_ext.checksum_algo == ChecksumAlgo::Sha256 {
                let d = digest::digest(&digest::SHA256, raw);
                next_ext.block_sha256.insert(key.clone(), hex_encode(d.as_ref()));
            }
            let (after_comp, comp_len) =
                Self::compress_block_if_beneficial(next_ext.compression, raw);
            if let Some(clen) = comp_len {
                next_ext.compressed_blocks.insert(key.clone(), clen);
                let saved = raw.len().saturating_sub(clen as usize) as u64;
                self.telemetry.record_compression(saved);
                if idx == 0 {
                    first_comp_len = Some(clen);
                }
            }
            let final_blk = if let Some(ref crypto) = self.crypto {
                next_ext.nonce_counter = next_ext.nonce_counter.saturating_add(1);
                let epoch = next_ext.nonce_counter;
                let (ct, tag) = crypto.seal_fixed_block(
                    &self.pool_uuid,
                    stripe_id,
                    idx as u16,
                    epoch,
                    &after_comp,
                )?;
                let auth = Obr2BlockAuth {
                    nonce_epoch: epoch,
                    tag_hex: hex_encode(&tag),
                    aad_stripe_id: None,
                };
                if idx == 0 {
                    first_block_auth = Some(Obr2BlockAuth {
                        nonce_epoch: epoch,
                        tag_hex: auth.tag_hex.clone(),
                        aad_stripe_id: Some(stripe_id),
                    });
                }
                next_ext.stripe_auth_tags.insert(key, auth);
                ct
            } else {
                after_comp
            };
            prepared_blocks.push(final_blk);
        }

        let refs: Vec<&[u8]> = prepared_blocks.iter().map(Vec::as_slice).collect();
        let prefer_fast = self.prefer_fast_tier_for_stripe(stripe_id);
        let entry = self.stage_stripe_with_tier_many(&refs, redundancy, allocator, &[], prefer_fast)?;

        if let Some(hash) = dedup_hash {
            next_ext.dedup_table.insert(
                hash,
                Obr2DedupEntry {
                    cols: entry.cols.clone(),
                    t: entry.t,
                    block_auth: first_block_auth,
                    compressed_len: first_comp_len,
                },
            );
        }
        // Record dirty stripe in Write-Intent Bitmap (WIB) for any currently absent primary disk!
        let missing = self.missing_primary_slots();
        if !missing.is_empty() {
            next_ext
                .write_intent_bitmap
                .record_dirty_for_missing_slots(missing, stripe_id);
        }
        Ok(entry)
    }

    pub(crate) fn untransform_blocks_after_read(
        &self,
        stripe_id: u64,
        raw_blocks: Vec<Vec<u8>>,
        auth_tags: &BTreeMap<String, Obr2BlockAuth>,
        comp_map: &BTreeMap<String, u32>,
    ) -> Result<Vec<Vec<u8>>> {
        let bs = self.block_size as usize;
        let mut out = Vec::with_capacity(raw_blocks.len());
        for (idx, blk) in raw_blocks.into_iter().enumerate() {
            let key = format!("{stripe_id}:{idx}");
            let after_dec = if let Some(auth) = auth_tags.get(&key) {
                let Some(ref crypto) = self.crypto else {
                    return Err(ObrError::PolicyBlocked(
                        "Cannot decrypt block without unlocked pool crypto context".into(),
                    ));
                };
                let tag_vec = hex_decode(&auth.tag_hex)?;
                if tag_vec.len() != 16 {
                    return Err(ObrError::Integrity(format!(
                        "Invalid AEAD tag length on stripe {stripe_id}:{idx}"
                    )));
                }
                let mut tag = [0u8; 16];
                tag.copy_from_slice(&tag_vec);
                let aad_sid = auth.aad_stripe_id.unwrap_or(stripe_id);
                crypto.open_fixed_block(
                    &self.pool_uuid,
                    aad_sid,
                    idx as u16,
                    auth.nonce_epoch,
                    &blk,
                    &tag,
                )?
            } else if self.crypto.is_some() {
                return Err(ObrError::Integrity(format!(
                    "Encrypted pool stripe {stripe_id}:{idx} is missing AEAD authentication tag"
                )));
            } else {
                blk
            };
            let plain = Self::decompress_block_if_marked(
                &after_dec,
                comp_map.get(&key).copied(),
                bs,
            )?;
            out.push(plain);
        }
        Ok(out)
    }

    pub fn write_stripe(&mut self, stripe_id: u64, data_blocks: &[&[u8]]) -> Result<Obr2Stripe> {
        self.require_writable()?;
        let t0 = Instant::now();
        let cols_needed = if data_blocks.len() == 1 {
            self.redundancy + 1
        } else {
            data_blocks.len().saturating_add(self.redundancy)
        };
        let old_len = self
            .stripes
            .get(&stripe_id)
            .map_or(0, |st| encoded_stripe_entry_len(st.cols.len()));
        let new_raw_len = self.projected_meta_raw_bytes(
            encoded_stripe_map_len(&self.stripes)
                .saturating_sub(old_len)
                .saturating_add(encoded_stripe_entry_len(cols_needed)),
        );
        if new_raw_len > MAX_OBR2_META_RAW_BYTES as usize {
            return Err(ObrError::NoSpace(format!(
                "OBR2 uncompressed metadata ({new_raw_len} B) would exceed maximum ({MAX_OBR2_META_RAW_BYTES} B)"
            )));
        }
        let vdev_excl = self.root_vdev_excluded_slots();
        let mut alloc = SlotAllocator::from_pool_excluding_set(self, None, &vdev_excl);
        let mut next_stripes = self.stripes.clone();
        let mut next_ext = self.ext_meta.clone();
        let entry = self.stage_logical_stripe(
            stripe_id,
            data_blocks,
            self.redundancy,
            &mut alloc,
            &next_stripes,
            &mut next_ext,
        )?;
        if self.ext_meta.reserved_free_chunks > 0
            && alloc.total_free_chunks() < self.ext_meta.reserved_free_chunks
        {
            return Err(ObrError::NoSpace(format!(
                "Write would breach reserved spare headroom ({} free chunks remaining < {} reserved)",
                alloc.total_free_chunks(),
                self.ext_meta.reserved_free_chunks
            )));
        }
        next_stripes.insert(stripe_id, entry.clone());
        self.commit_generation_full(
            self.generation + 1,
            next_stripes,
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        self.arc_cache.invalidate(None, stripe_id);
        self.telemetry.record_write(
            (data_blocks.len() as u64).saturating_mul(u64::from(self.block_size)),
            t0.elapsed().as_micros() as u64,
        );
        Ok(entry)
    }

    /// Batch-write many stripes in ONE atomic CoW generation (`O(D log D)` allocation per stripe).
    pub fn write_stripes_batch(&mut self, batch: &[(u64, Vec<Vec<u8>>)]) -> Result<()> {
        self.require_writable()?;
        if batch.is_empty() {
            return Ok(());
        }
        let t0 = Instant::now();
        // Pre-flight raw metadata size before staging any data chunks.
        let mut projected_cols: BTreeMap<u64, usize> = BTreeMap::new();
        for (stripe_id, blocks) in batch {
            let cols_needed = if blocks.len() == 1 {
                self.redundancy + 1
            } else {
                blocks.len().saturating_add(self.redundancy)
            };
            projected_cols.insert(*stripe_id, cols_needed);
        }
        let mut projected_len = encoded_stripe_map_len(&self.stripes);
        for (&stripe_id, &cols_needed) in &projected_cols {
            let old_len = self
                .stripes
                .get(&stripe_id)
                .map_or(0, |st| encoded_stripe_entry_len(st.cols.len()));
            projected_len = projected_len
                .saturating_sub(old_len)
                .saturating_add(encoded_stripe_entry_len(cols_needed));
        }
        let projected_total = self.projected_meta_raw_bytes(projected_len);
        if projected_total > MAX_OBR2_META_RAW_BYTES as usize {
            return Err(ObrError::NoSpace(format!(
                "OBR2 uncompressed metadata ({projected_total} B) would exceed maximum ({MAX_OBR2_META_RAW_BYTES} B)"
            )));
        }
        let vdev_excl = self.root_vdev_excluded_slots();
        let mut alloc = SlotAllocator::from_pool_excluding_set(self, None, &vdev_excl);
        let mut next_stripes = self.stripes.clone();
        let mut next_ext = self.ext_meta.clone();
        let mut total_bytes = 0u64;
        for (stripe_id, blocks) in batch {
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let entry = self.stage_logical_stripe(
                *stripe_id,
                &refs,
                self.redundancy,
                &mut alloc,
                &next_stripes,
                &mut next_ext,
            )?;
            next_stripes.insert(*stripe_id, entry);
            total_bytes = total_bytes
                .saturating_add((blocks.len() as u64).saturating_mul(u64::from(self.block_size)));
        }
        if self.ext_meta.reserved_free_chunks > 0
            && alloc.total_free_chunks() < self.ext_meta.reserved_free_chunks
        {
            return Err(ObrError::NoSpace(format!(
                "Batch write would breach reserved spare headroom ({} free chunks remaining < {} reserved)",
                alloc.total_free_chunks(),
                self.ext_meta.reserved_free_chunks
            )));
        }
        self.commit_generation_full(
            self.generation + 1,
            next_stripes,
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        for (stripe_id, _) in batch {
            self.arc_cache.invalidate(None, *stripe_id);
        }
        self.telemetry
            .record_write(total_bytes, t0.elapsed().as_micros() as u64);
        Ok(())
    }

    pub fn read_stripe(&self, stripe_id: u64) -> Result<(Vec<Vec<u8>>, Vec<String>)> {
        let entry = self
            .stripes
            .get(&stripe_id)
            .ok_or(ObrError::Unallocated(stripe_id))?;
        // Serve from ARC read cache on fast path (bypass when paranoid `--verify-reads` is active!)
        if !self.verify_reads {
            if let Some(cached) = self.arc_cache.get(None, stripe_id) {
                self.telemetry.record_read(
                    (cached.len() as u64).saturating_mul(u64::from(self.block_size)),
                    1,
                );
                return Ok((cached, Vec::new()));
            }
        }
        let (blocks, notes) = self.read_stripe_entry(stripe_id, entry)?;
        if !self.verify_reads {
            self.arc_cache.insert(None, stripe_id, blocks.clone());
        }
        Ok((blocks, notes))
    }

    pub(crate) fn read_stripe_entry(
        &self,
        stripe_id: u64,
        entry: &Obr2Stripe,
    ) -> Result<(Vec<Vec<u8>>, Vec<String>)> {
        let (plain, notes) = self.read_stripe_entry_with_meta(
            stripe_id,
            entry,
            &self.ext_meta.stripe_auth_tags,
            &self.ext_meta.compressed_blocks,
        )?;
        Self::verify_block_sha256_map(stripe_id, &plain, &self.ext_meta.block_sha256)?;
        Ok((plain, notes))
    }

    pub(crate) fn read_stripe_entry_with_meta(
        &self,
        stripe_id: u64,
        entry: &Obr2Stripe,
        auth_tags: &BTreeMap<String, Obr2BlockAuth>,
        comp_map: &BTreeMap<String, u32>,
    ) -> Result<(Vec<Vec<u8>>, Vec<String>)> {
        let t0 = Instant::now();
        let (raw_blocks, notes) = self.read_stripe_raw_entry(stripe_id, entry)?;
        let plain =
            self.untransform_blocks_after_read(stripe_id, raw_blocks, auth_tags, comp_map)?;
        let is_fast = entry.cols.iter().any(|c| {
            self.ext_meta
                .disk_tiers
                .get(&c.disk_slot)
                .is_some_and(|t| t.is_fast())
        });
        self.telemetry.record_tier_read(is_fast);
        self.telemetry.record_read(
            (plain.len() as u64).saturating_mul(u64::from(self.block_size)),
            t0.elapsed().as_micros() as u64,
        );
        Ok((plain, notes))
    }

    /// Read & CRC32C-verify / Cauchy-reconstruct raw on-disk blocks WITHOUT decrypting or
    /// decompressing — used by internal physical migrations (`relayout`, `rebalance`, `rebuild`,
    /// `shrink`, `replace`, `scrub`, `promote`/`evict`) so ciphertext & auth tags stay invariant!
    pub(crate) fn read_stripe_raw_entry(
        &self,
        stripe_id: u64,
        entry: &Obr2Stripe,
    ) -> Result<(Vec<Vec<u8>>, Vec<String>)> {
        let k = entry.k as usize;
        let t = entry.t as usize;
        let mut notes = Vec::new();

        if entry.mode == Obr2StripeMode::Mirror {
            let mut first_good: Option<Vec<u8>> = None;
            for col in &entry.cols {
                let Some(disk) = self.disks.get(&col.disk_slot) else {
                    notes.push(format!("missing mirror slot {}", col.disk_slot));
                    continue;
                };
                let Ok(raw) = disk.read_chunk(col.chunk) else {
                    notes.push(format!("read error on slot {} chunk {}", col.disk_slot, col.chunk));
                    continue;
                };
                if crc32c(&raw) != col.crc {
                    notes.push(format!(
                        "BIT-ROT detected on slot {} chunk {}",
                        col.disk_slot, col.chunk
                    ));
                    continue;
                }
                if first_good.is_none() {
                    first_good = Some(raw);
                    if !self.verify_reads {
                        return Ok((vec![first_good.unwrap()], notes));
                    }
                }
            }
            if let Some(good) = first_good {
                return Ok((vec![good], notes));
            }
            return Err(ObrError::Integrity(format!(
                "OBR2 stripe {stripe_id}: no intact mirror copy survived"
            )));
        }

        // Cauchy RS(k, t): fast path reads ONLY the `k` systematic data shards first.
        // If `verify_reads` is enabled (`--verify-reads`), parity shards are ALWAYS read and
        // CRC32C-verified too so silent parity bit-rot surfaces immediately!
        let mut shards: Vec<Option<Vec<u8>>> = vec![None; k + t];
        let mut healthy_data = 0usize;
        for col in entry.cols.iter().filter(|c| usize::from(c.shard_idx) < k) {
            let s_idx = usize::from(col.shard_idx);
            let Some(disk) = self.disks.get(&col.disk_slot) else {
                notes.push(format!("missing shard {s_idx} on slot {}", col.disk_slot));
                continue;
            };
            let Ok(raw) = disk.read_chunk(col.chunk) else {
                notes.push(format!(
                    "read error on shard {s_idx} slot {} chunk {}",
                    col.disk_slot, col.chunk
                ));
                continue;
            };
            if crc32c(&raw) != col.crc {
                notes.push(format!(
                    "BIT-ROT detected on shard {s_idx} slot {} chunk {}",
                    col.disk_slot, col.chunk
                ));
                continue;
            }
            shards[s_idx] = Some(raw);
            healthy_data += 1;
        }

        if healthy_data == k && !self.verify_reads {
            let data_blocks = shards
                .into_iter()
                .take(k)
                .map(|opt| opt.expect("all k data shards verified"))
                .collect();
            return Ok((data_blocks, notes));
        }

        // Degraded OR `verify_reads` path: read parity shards too.
        for col in entry.cols.iter().filter(|c| usize::from(c.shard_idx) >= k) {
            let s_idx = usize::from(col.shard_idx);
            let Some(disk) = self.disks.get(&col.disk_slot) else {
                notes.push(format!("missing shard {s_idx} on slot {}", col.disk_slot));
                continue;
            };
            let Ok(raw) = disk.read_chunk(col.chunk) else {
                notes.push(format!(
                    "read error on shard {s_idx} slot {} chunk {}",
                    col.disk_slot, col.chunk
                ));
                continue;
            };
            if crc32c(&raw) != col.crc {
                notes.push(format!(
                    "BIT-ROT detected on shard {s_idx} slot {} chunk {}",
                    col.disk_slot, col.chunk
                ));
                continue;
            }
            if s_idx < shards.len() {
                shards[s_idx] = Some(raw);
            }
        }

        if healthy_data == k {
            let data_blocks = shards
                .into_iter()
                .take(k)
                .map(|opt| opt.expect("all k data shards verified"))
                .collect();
            return Ok((data_blocks, notes));
        }

        let shard_refs: Vec<Option<&[u8]>> = shards.iter().map(|s| s.as_deref()).collect();
        let recovered_data = cauchy_recover_data(&shard_refs, k, t)?;
        for (idx, blk) in recovered_data.iter().enumerate() {
            let Some(col) = entry.cols.iter().find(|c| usize::from(c.shard_idx) == idx) else {
                return Err(ObrError::InvalidFormat(format!(
                    "OBR2 stripe {stripe_id}: missing column metadata for data shard {idx}"
                )));
            };
            if crc32c(blk) != col.crc {
                return Err(ObrError::Integrity(format!(
                    "OBR2 stripe {stripe_id}: reconstructed data shard {idx} failed CRC32C"
                )));
            }
        }
        Ok((recovered_data, notes))
    }

    pub fn trim_stripe(&mut self, stripe_id: u64) -> Result<bool> {
        self.require_writable()?;
        let Some(old) = self.stripes.get(&stripe_id) else {
            return Ok(false);
        };
        let old_k = old.k;
        let mut next = self.stripes.clone();
        next.remove(&stripe_id);
        let mut next_ext = self.ext_meta.clone();
        Self::clear_stripe_transform_meta(&mut next_ext, stripe_id, old_k);
        self.commit_generation_full(
            self.generation + 1,
            next,
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        self.arc_cache.invalidate(None, stripe_id);
        self.telemetry.record_trim();
        Ok(true)
    }

    /// Online mixed-size drive expansion (transactional: joins only if superblock commits).
    pub fn add_disk<P: AsRef<Path>>(&mut self, disk_path: P) -> Result<String> {
        self.require_writable()?;
        let (file, id, file_len, canonical) = LockedMember::open_locked(disk_path.as_ref(), false)?;
        if self.identities.contains(&id) {
            return Err(ObrError::InvalidArgument(format!(
                "Already a member disk: {}",
                canonical.display()
            )));
        }
        if file_len <= OBR2_DATA_ARENA_OFFSET {
            return Err(ObrError::InvalidArgument("New disk too small for OBR2".into()));
        }
        let total = (file_len - OBR2_DATA_ARENA_OFFSET) / u64::from(self.block_size);
        if total < 8 {
            return Err(ObrError::InvalidArgument("New disk needs at least 8 chunks".into()));
        }
        let mut existing = vec![0u8; OBR2_DISK_HEADER_SIZE];
        if read_exact_file_at(&file, 0, &mut existing).is_ok() {
            if let Ok(info) = parse_obr2_disk_header(&existing) {
                if self.uuid_to_slot.contains_key(&info.disk_uuid) {
                    return Err(ObrError::InvalidArgument(format!(
                        "Already a member disk: {}",
                        canonical.display()
                    )));
                }
            }
        }

        let next_slot = match self.disk_table.keys().next_back() {
            None => 0,
            Some(&max_slot) => max_slot.checked_add(1).ok_or_else(|| {
                ObrError::NoSpace("OBR2 disk slot table exhausted (u16::MAX)".into())
            })?,
        };
        let du_raw = Uuid::new_v4();
        let du_hex = du_raw.simple().to_string();
        let pool_uuid_bytes = uuid_from_hex(&self.pool_uuid)?;
        let hdr = pack_obr2_disk_header(
            &pool_uuid_bytes,
            du_raw.as_bytes(),
            self.block_size,
            total,
            self.redundancy as u8,
        );
        let mut prologue = Vec::with_capacity(OBR2_DISK_HEADER_SIZE + OBR2_SB_SLOT_SIZE * 2);
        prologue.extend_from_slice(&hdr);
        prologue.resize(OBR2_DISK_HEADER_SIZE + OBR2_SB_SLOT_SIZE * 2, 0);
        write_all_file_at(&file, 0, &prologue, self.fsync)?;

        let joining = LockedMember::from_open(
            canonical,
            du_hex.clone(),
            total,
            self.block_size,
            OBR2_DATA_ARENA_OFFSET,
            id,
            file,
            false,
        );
        let mut next_table = self.disk_table.clone();
        next_table.insert(
            next_slot,
            Obr2DiskEntry {
                disk_slot: next_slot,
                disk_uuid: du_hex.clone(),
                total_chunks: total,
            },
        );
        self.commit_generation(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            next_table,
            Some((next_slot, &joining)),
        )?;
        self.identities.insert(id);
        self.uuid_to_slot.insert(du_hex.clone(), next_slot);
        self.disks.insert(next_slot, joining);
        Ok(du_hex)
    }

    /// Atomic single-generation relayout between ANY `t` in `1..=4` (`SDR <-> DDR <-> TDR <-> QDR`).
    pub fn relayout_redundancy(&mut self, target_redundancy: usize) -> Result<RelayoutReport> {
        self.require_writable()?;
        if target_redundancy == 0 || target_redundancy > MAX_REDUNDANCY {
            return Err(ObrError::InvalidArgument(format!(
                "target_redundancy must be 1..={MAX_REDUNDANCY}"
            )));
        }
        if self.disks.len() < target_redundancy + 1 {
            return Err(ObrError::NoSpace(format!(
                "Need at least {} healthy disks for redundancy={target_redundancy}",
                target_redundancy + 1
            )));
        }

        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let mut migrated = 0usize;
        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for id in ids {
            let entry = &self.stripes[&id];
            if entry.t as usize == target_redundancy {
                continue;
            }
            let (blocks, _) = self.read_stripe_raw_entry(id, entry)?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc(&refs, target_redundancy, &mut alloc)?;
            next_stripes.insert(id, staged);
            migrated += 1;
        }
        let skipped = self.stripes.len() - migrated;
        if migrated > 0 || self.redundancy != target_redundancy {
            self.commit_generation(
                self.generation + 1,
                next_stripes,
                target_redundancy,
                self.disk_table.clone(),
                None,
            )?;
        }
        Ok(RelayoutReport {
            migrated,
            skipped,
            redundancy: self.redundancy,
        })
    }

    fn check_meta_replica_set(
        &self,
        reps: &[ChunkReplica],
        target_replicas: usize,
        report: &mut ScrubReport,
    ) -> usize {
        let mut issues = 0usize;
        let mut healthy_present = 0usize;
        for rep in reps {
            report.chunks_checked += 1;
            let Some(disk) = self.disks.get(&rep.disk_slot) else {
                report.missing_cols += 1;
                issues += 1;
                continue;
            };
            match disk.read_chunk(rep.chunk) {
                Err(_) => {
                    report.read_errors += 1;
                    issues += 1;
                }
                Ok(raw) if crc32c(&raw) != rep.crc => {
                    report.bitrot_detected += 1;
                    issues += 1;
                }
                Ok(_) => {
                    healthy_present += 1;
                }
            }
        }
        if healthy_present < target_replicas {
            issues = issues.max(target_replicas - healthy_present);
        }
        issues
    }

    fn meta_needs_rebuild(&self) -> bool {
        let target_replicas = self.disks.len().min(self.redundancy + 1).max(1);
        let check_set = |reps: &[ChunkReplica]| -> bool {
            let mut healthy_present = 0usize;
            for rep in reps {
                let Some(disk) = self.disks.get(&rep.disk_slot) else {
                    return true;
                };
                match disk.read_chunk(rep.chunk) {
                    Ok(raw) if crc32c(&raw) == rep.crc => healthy_present += 1,
                    _ => return true,
                }
            }
            healthy_present < target_replicas
        };
        self.all_meta_replica_sets().any(check_set)
    }

    pub fn scrub(&mut self, repair: bool) -> Result<ScrubReport> {
        if repair {
            self.require_writable()?;
        }
        let mut report = ScrubReport::default();
        let target_meta_replicas = self.disks.len().min(self.redundancy + 1).max(1);
        let mut meta_issues = 0usize;
        for reps in self.all_meta_replica_sets() {
            meta_issues += self.check_meta_replica_set(reps, target_meta_replicas, &mut report);
        }

        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for id in ids {
            report.stripes_checked += 1;
            let entry = self.stripes[&id].clone();
            let mut corrupt = Vec::new();
            for col in &entry.cols {
                report.chunks_checked += 1;
                let Some(disk) = self.disks.get(&col.disk_slot) else {
                    report.missing_cols += 1;
                    continue;
                };
                match disk.read_chunk(col.chunk) {
                    Err(_) => {
                        report.read_errors += 1;
                        corrupt.push(col.clone());
                    }
                    Ok(raw) => {
                        if crc32c(&raw) != col.crc {
                            report.bitrot_detected += 1;
                            corrupt.push(col.clone());
                        }
                    }
                }
            }
            if !corrupt.is_empty() && repair {
                let (data_blocks, _) = self.read_stripe_raw_entry(id, &entry)?;
                let parity_blocks = if entry.mode == Obr2StripeMode::CauchyRs {
                    let refs: Vec<&[u8]> = data_blocks.iter().map(|b| b.as_slice()).collect();
                    cauchy_encode(&refs, entry.t as usize)?
                } else {
                    Vec::new()
                };
                for col in &corrupt {
                    let good: &[u8] = if entry.mode == Obr2StripeMode::Mirror {
                        &data_blocks[0]
                    } else if (col.shard_idx as usize) < entry.k as usize {
                        &data_blocks[col.shard_idx as usize]
                    } else {
                        &parity_blocks[col.shard_idx as usize - entry.k as usize]
                    };
                    if crc32c(good) != col.crc {
                        return Err(ObrError::Integrity(format!(
                            "OBR2 stripe {id}: reconstructed shard {} failed CRC32C",
                            col.shard_idx
                        )));
                    }
                    self.write_chunk_checked(WriteKind::Chunk, col.disk_slot, col.chunk, good, None)?;
                    report.healed += 1;
                }
            }
        }
        // Also scrub every dataset's live stripes (and dataset snapshots)!
        let ds_names: Vec<String> = self.ext_meta.datasets.keys().cloned().collect();
        for ds_name in ds_names {
            let ds_entries: Vec<(u64, Obr2Stripe)> = self.ext_meta.datasets[&ds_name]
                .stripes
                .iter()
                .map(|(&id, e)| (id, e.clone()))
                .collect();
            for (id, entry) in ds_entries {
                report.stripes_checked += 1;
                let mut corrupt = Vec::new();
                for col in &entry.cols {
                    report.chunks_checked += 1;
                    let Some(disk) = self.disks.get(&col.disk_slot) else {
                        report.missing_cols += 1;
                        continue;
                    };
                    match disk.read_chunk(col.chunk) {
                        Err(_) => {
                            report.read_errors += 1;
                            corrupt.push(col.clone());
                        }
                        Ok(raw) if crc32c(&raw) != col.crc => {
                            report.bitrot_detected += 1;
                            corrupt.push(col.clone());
                        }
                        Ok(_) => {}
                    }
                }
                if !corrupt.is_empty() && repair {
                    let (data_blocks, _) = self.read_stripe_raw_entry(id, &entry)?;
                    let parity_blocks = if entry.mode == Obr2StripeMode::CauchyRs {
                        let refs: Vec<&[u8]> = data_blocks.iter().map(|b| b.as_slice()).collect();
                        cauchy_encode(&refs, entry.t as usize)?
                    } else {
                        Vec::new()
                    };
                    for col in &corrupt {
                        let good: &[u8] = if entry.mode == Obr2StripeMode::Mirror {
                            &data_blocks[0]
                        } else if (col.shard_idx as usize) < entry.k as usize {
                            &data_blocks[col.shard_idx as usize]
                        } else {
                            &parity_blocks[col.shard_idx as usize - entry.k as usize]
                        };
                        if crc32c(good) != col.crc {
                            return Err(ObrError::Integrity(format!(
                                "OBR2 dataset '{ds_name}' stripe {id}: reconstructed shard {} failed CRC32C",
                                col.shard_idx
                            )));
                        }
                        self.write_chunk_checked(WriteKind::Chunk, col.disk_slot, col.chunk, good, None)?;
                        report.healed += 1;
                    }
                }
            }
        }
        if repair && (meta_issues > 0 || self.has_stale_members) {
            self.commit_generation(
                self.generation + 1,
                self.stripes.clone(),
                self.redundancy,
                self.disk_table.clone(),
                None,
            )?;
            report.healed += meta_issues;
        }
        Ok(report)
    }

    pub fn rebuild_degraded(&mut self) -> Result<RebuildReport> {
        self.require_writable()?;
        let mut rebuilt = 0;
        let mut healthy = 0;
        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for id in ids {
            let entry = &self.stripes[&id];
            let mut needs = false;
            for col in &entry.cols {
                match self.disks.get(&col.disk_slot) {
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
            let (blocks, _) = self.read_stripe_raw_entry(id, entry)?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
            next_stripes.insert(id, staged);
            rebuilt += 1;
        }
        // Also rebuild degraded dataset & dataset-snapshot stripes!
        let mut next_ext = self.ext_meta.clone();
        let mut ext_changed = false;
        let ds_names: Vec<String> = next_ext.datasets.keys().cloned().collect();
        for ds_name in ds_names {
            let ds_red = next_ext.datasets[&ds_name].redundancy;
            let ds_ids: Vec<u64> = next_ext.datasets[&ds_name].stripes.keys().copied().collect();
            for sid in ds_ids {
                let entry = next_ext.datasets[&ds_name].stripes[&sid].clone();
                let needs = entry.cols.iter().any(|col| match self.disks.get(&col.disk_slot) {
                    None => true,
                    Some(d) => d.read_chunk(col.chunk).map_or(true, |raw| crc32c(&raw) != col.crc),
                });
                if !needs {
                    healthy += 1;
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                next_ext.datasets.get_mut(&ds_name).unwrap().stripes.insert(sid, staged);
                rebuilt += 1;
                ext_changed = true;
            }
            let snap_names: Vec<String> = next_ext.datasets[&ds_name].snapshots.keys().cloned().collect();
            for sname in snap_names {
                let sids: Vec<u64> = next_ext.datasets[&ds_name].snapshots[&sname].stripes.keys().copied().collect();
                for sid in sids {
                    let entry = next_ext.datasets[&ds_name].snapshots[&sname].stripes[&sid].clone();
                    let needs = entry.cols.iter().any(|col| match self.disks.get(&col.disk_slot) {
                        None => true,
                        Some(d) => d.read_chunk(col.chunk).map_or(true, |raw| crc32c(&raw) != col.crc),
                    });
                    if !needs {
                        continue;
                    }
                    let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                    let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                    let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                    next_ext.datasets.get_mut(&ds_name).unwrap().snapshots.get_mut(&sname).unwrap().stripes.insert(sid, staged);
                    rebuilt += 1;
                    ext_changed = true;
                }
            }
        }
        let needs_meta = self.meta_needs_rebuild();
        if rebuilt > 0 || needs_meta || self.has_stale_members {
            self.commit_generation_full(
                self.generation + 1,
                next_stripes,
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                None,
                if ext_changed { Some(next_ext) } else { None },
                None,
                false,
            )?;
            if rebuilt == 0 && needs_meta {
                rebuilt = 1;
            }
        }
        Ok(RebuildReport { rebuilt, healthy })
    }

    pub fn rebalance(&mut self) -> Result<RebalanceReport> {
        self.require_writable()?;
        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        let mut moved = ids.len();
        for id in ids {
            let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
            next_stripes.insert(id, staged);
        }
        let mut next_ext = self.ext_meta.clone();
        let mut ext_changed = false;
        let ds_names: Vec<String> = next_ext.datasets.keys().cloned().collect();
        for ds_name in ds_names {
            let ds_red = next_ext.datasets[&ds_name].redundancy;
            let ds_ids: Vec<u64> = next_ext.datasets[&ds_name].stripes.keys().copied().collect();
            for sid in ds_ids {
                let entry = next_ext.datasets[&ds_name].stripes[&sid].clone();
                let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                next_ext.datasets.get_mut(&ds_name).unwrap().stripes.insert(sid, staged);
                moved += 1;
                ext_changed = true;
            }
        }
        if moved > 0 {
            self.commit_generation_full(
                self.generation + 1,
                next_stripes,
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                None,
                if ext_changed { Some(next_ext) } else { None },
                None,
                false,
            )?;
        }
        Ok(RebalanceReport { moved })
    }

    /// Optimize a live `OBR2` pool for `MaxSpeed`, `Balanced`, or `MaxProtection`.
    ///
    /// Delegates to [`Obr2Pool::optimize_for_profile_opts`] (respecting pinned profiles & pre-flight constraints).
    pub fn optimize_for_profile(&mut self, profile: Obr2Profile) -> Result<OptimizeProfileReport> {
        self.optimize_for_profile_opts(profile, false, None, None)
    }

    /// Resolve a slice of disk paths to unique `(slot, uuid)` pairs belonging to this pool.
    pub(crate) fn resolve_slots_by_paths<P: AsRef<Path>>(&self, paths: &[P]) -> Result<Vec<(u16, String)>> {
        if paths.is_empty() {
            return Err(ObrError::InvalidArgument(
                "At least one target disk must be specified".into(),
            ));
        }
        let mut seen = BTreeSet::new();
        let mut out = Vec::with_capacity(paths.len());
        for p in paths {
            let canonical = std::fs::canonicalize(p.as_ref()).map_err(|e| {
                ObrError::InvalidArgument(format!(
                    "Cannot resolve disk path '{}': {e}",
                    p.as_ref().display()
                ))
            })?;
            let Some((&slot, member)) = self.disks.iter().find(|(_, d)| d.path == canonical) else {
                return Err(ObrError::InvalidArgument(format!(
                    "Disk '{}' is not a present member of this OBR2 pool",
                    canonical.display()
                )));
            };
            if !seen.insert(slot) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate target disk '{}'",
                    canonical.display()
                )));
            }
            out.push((slot, member.disk_uuid.clone()));
        }
        Ok(out)
    }

    /// Resolve a slice of disk UUIDs (present OR permanently missing/dead) to `(slot, uuid)` pairs.
    pub(crate) fn resolve_slots_by_uuids(&self, uuids: &[&str]) -> Result<Vec<(u16, String)>> {
        if uuids.is_empty() {
            return Err(ObrError::InvalidArgument(
                "At least one target disk UUID must be specified".into(),
            ));
        }
        let mut seen = BTreeSet::new();
        let mut out = Vec::with_capacity(uuids.len());
        for &u in uuids {
            let Some(&slot) = self.uuid_to_slot.get(u) else {
                return Err(ObrError::InvalidArgument(format!(
                    "Disk UUID '{u}' is not a member of this OBR2 pool"
                )));
            };
            if !seen.insert(slot) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate target disk UUID '{u}'"
                )));
            }
            out.push((slot, u.to_string()));
        }
        Ok(out)
    }

    /// Non-destructive dry-run feasibility plan for physically shrinking the pool by removing 1+ disks.
    pub fn shrink_plan<P: AsRef<Path>>(&self, remove_paths: &[P]) -> Result<ShrinkPlan> {
        let targets = self.resolve_slots_by_paths(remove_paths)?;
        Ok(self.compute_shrink_plan(&targets))
    }

    /// Non-destructive dry-run feasibility plan by UUID (supports present AND dead/missing drives!).
    pub fn shrink_plan_by_uuids(&self, uuids: &[&str]) -> Result<ShrinkPlan> {
        let targets = self.resolve_slots_by_uuids(uuids)?;
        Ok(self.compute_shrink_plan(&targets))
    }

    fn compute_shrink_plan(&self, targets: &[(u16, String)]) -> ShrinkPlan {
        let excluded: BTreeSet<u16> = targets.iter().map(|(s, _)| *s).collect();
        let retiring_disk_uuids: Vec<String> = targets.iter().map(|(_, u)| u.clone()).collect();
        let present_retired = excluded
            .iter()
            .filter(|s| self.disks.contains_key(s))
            .count();
        let remaining_disks = self.disks.len().saturating_sub(present_retired);
        let current_usable_bytes = self.usable_capacity_bytes();
        let remaining_counts: Vec<u64> = self
            .disks
            .iter()
            .filter(|(s, _)| !excluded.contains(s))
            .map(|(_, d)| d.total_chunks)
            .collect();
        let projected_usable_bytes =
            calc_usable_chunks(&remaining_counts, self.redundancy) * u64::from(self.block_size);

        let mut stripes_to_migrate = 0usize;
        let mut stripes_untouched = 0usize;
        let mut chunks_to_relocate = 0u64;
        let mut width_blocker: Option<String> = None;

        for (&id, entry) in &self.stripes {
            if entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                stripes_to_migrate += 1;
                let cols_needed = if entry.k == 1 {
                    self.redundancy + 1
                } else {
                    usize::from(entry.k) + self.redundancy
                };
                chunks_to_relocate = chunks_to_relocate.saturating_add(cols_needed as u64);
                if width_blocker.is_none() && remaining_disks < cols_needed {
                    width_blocker = Some(format!(
                        "Stripe {id} requires {cols_needed} distinct disks, but only {remaining_disks} would remain"
                    ));
                }
            } else {
                stripes_untouched += 1;
            }
        }

        // Count root stripes, root snapshot stripes, AND dataset + dataset-snapshot stripes!
        let mut extra_entries_to_migrate: Vec<(String, u64, usize)> = Vec::new();
        for (sname, snap) in &self.ext_meta.snapshots {
            for (&sid, entry) in &snap.stripes {
                if entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                    let cols_needed = if entry.k == 1 {
                        self.redundancy + 1
                    } else {
                        usize::from(entry.k) + self.redundancy
                    };
                    stripes_to_migrate += 1;
                    chunks_to_relocate = chunks_to_relocate.saturating_add(cols_needed as u64);
                    extra_entries_to_migrate.push((format!("snap:{sname}"), sid, cols_needed));
                }
            }
        }
        for (dname, ds) in &self.ext_meta.datasets {
            for (&sid, entry) in &ds.stripes {
                if entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                    let cols_needed = if entry.k == 1 {
                        ds.redundancy + 1
                    } else {
                        usize::from(entry.k) + ds.redundancy
                    };
                    stripes_to_migrate += 1;
                    chunks_to_relocate = chunks_to_relocate.saturating_add(cols_needed as u64);
                    if width_blocker.is_none() && remaining_disks < cols_needed {
                        width_blocker = Some(format!(
                            "Dataset '{dname}' stripe {sid} requires {cols_needed} distinct disks, but only {remaining_disks} would remain"
                        ));
                    }
                    extra_entries_to_migrate.push((format!("ds:{dname}"), sid, cols_needed));
                }
            }
            for (sname, dsnap) in &ds.snapshots {
                for (&sid, entry) in &dsnap.stripes {
                    if entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                        let cols_needed = if entry.k == 1 {
                            ds.redundancy + 1
                        } else {
                            usize::from(entry.k) + ds.redundancy
                        };
                        stripes_to_migrate += 1;
                        chunks_to_relocate = chunks_to_relocate.saturating_add(cols_needed as u64);
                        extra_entries_to_migrate.push((format!("ds:{dname}@{sname}"), sid, cols_needed));
                    }
                }
            }
        }

        let mut blocking_reason = None;
        if remaining_disks < self.redundancy + 1 {
            blocking_reason = Some(format!(
                "Redundancy={} requires at least {} remaining healthy disks (would leave {remaining_disks})",
                self.redundancy,
                self.redundancy + 1
            ));
        } else if let Some(msg) = width_blocker {
            blocking_reason = Some(msg);
        }

        // Simulate exact CoW placement on the surviving disks (data + datasets + snapshots + metadata)!
        let mut dry_alloc = SlotAllocator::from_pool_excluding_set(self, None, &excluded);
        if blocking_reason.is_none() {
            for (&id, entry) in &self.stripes {
                if !entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                    continue;
                }
                let cols_needed = if entry.k == 1 {
                    self.redundancy + 1
                } else {
                    usize::from(entry.k) + self.redundancy
                };
                if let Err(e) = dry_alloc.allocate(cols_needed) {
                    blocking_reason = Some(format!(
                        "Insufficient free space on surviving disks to relocate stripe {id}: {e}"
                    ));
                    break;
                }
            }
        }
        if blocking_reason.is_none() {
            for (label, sid, cols_needed) in &extra_entries_to_migrate {
                if let Err(e) = dry_alloc.allocate(*cols_needed) {
                    blocking_reason = Some(format!(
                        "Insufficient free space on surviving disks to relocate {label} stripe {sid}: {e}"
                    ));
                    break;
                }
            }
        }
        if blocking_reason.is_none() {
            let replica_factor = remaining_disks.min(self.redundancy + 1).max(1);
            let meta_chunks = self.page_replicas.len().max(1) + self.manifest_chunk_count().max(1);
            for _ in 0..meta_chunks {
                if let Err(e) = dry_alloc.allocate(replica_factor) {
                    blocking_reason = Some(format!(
                        "Insufficient free space on surviving disks for CoW metadata commit: {e}"
                    ));
                    break;
                }
            }
        }

        ShrinkPlan {
            feasible: blocking_reason.is_none(),
            blocking_reason,
            retiring_disk_uuids,
            remaining_disks,
            stripes_to_migrate,
            stripes_untouched,
            chunks_to_relocate,
            current_usable_bytes,
            projected_usable_bytes,
            remaining_free_chunks_after: dry_alloc.total_free_chunks(),
        }
    }

    /// Atomically shrink the physical array by evacuating & retiring 1 OR MORE drives in a single CoW generation!
    ///
    /// Runs `shrink_plan()` pre-flight first — if surviving drives lack space or redundancy width,
    /// fails cleanly BEFORE staging any chunks or mutating committed metadata.
    pub fn shrink_disks<P: AsRef<Path>>(&mut self, remove_paths: &[P]) -> Result<ShrinkReport> {
        self.require_writable()?;
        let targets = self.resolve_slots_by_paths(remove_paths)?;
        self.shrink_slots(&targets)
    }

    /// Atomically shrink the array by UUIDs (supports retiring healthy drives AND cleaning up dead/missing drives!).
    pub fn shrink_disks_by_uuid(&mut self, uuids: &[&str]) -> Result<ShrinkReport> {
        self.require_writable()?;
        let targets = self.resolve_slots_by_uuids(uuids)?;
        self.shrink_slots(&targets)
    }

    fn shrink_slots(&mut self, targets: &[(u16, String)]) -> Result<ShrinkReport> {
        self.require_writable()?;
        let plan = self.compute_shrink_plan(targets);
        if !plan.feasible {
            return Err(ObrError::NoSpace(
                plan.blocking_reason
                    .unwrap_or_else(|| "Pool shrink is not feasible".into()),
            ));
        }

        let excluded: BTreeSet<u16> = targets.iter().map(|(s, _)| *s).collect();
        let previous_usable_bytes = self.usable_capacity_bytes();
        let mut alloc = SlotAllocator::from_pool_excluding_set(self, None, &excluded);
        let mut next_stripes = self.stripes.clone();
        let mut stripes_migrated = 0usize;
        let mut stripes_untouched = 0usize;

        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for id in ids {
            let touches_target = self.stripes[&id]
                .cols
                .iter()
                .any(|c| excluded.contains(&c.disk_slot));
            if !touches_target {
                stripes_untouched += 1;
                continue;
            }
            let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
            next_stripes.insert(id, staged);
            stripes_migrated += 1;
        }

        let mut next_table = self.disk_table.clone();
        for &slot in &excluded {
            next_table.remove(&slot);
        }
        // Also migrate any CoW snapshot, dataset, and dataset-snapshot stripes touching retiring slots!
        let mut next_ext = self.ext_meta.clone();
        for &slot in &excluded {
            next_ext.spare_slots.remove(&slot);
            next_ext.disk_tiers.remove(&slot);
        }
        for vg in next_ext.vdev_groups.values_mut() {
            vg.disk_slots.retain(|s| !excluded.contains(s));
        }
        for snap in next_ext.snapshots.values_mut() {
            let snap_ids: Vec<u64> = snap.stripes.keys().copied().collect();
            for sid in snap_ids {
                let touches = snap.stripes[&sid]
                    .cols
                    .iter()
                    .any(|c| excluded.contains(&c.disk_slot));
                if !touches {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &snap.stripes[&sid])?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
                snap.stripes.insert(sid, staged);
                stripes_migrated += 1;
            }
        }
        let ds_names: Vec<String> = next_ext.datasets.keys().cloned().collect();
        for ds_name in ds_names {
            let ds_red = next_ext.datasets[&ds_name].redundancy;
            let ds_ids: Vec<u64> = next_ext.datasets[&ds_name].stripes.keys().copied().collect();
            for sid in ds_ids {
                let entry = next_ext.datasets[&ds_name].stripes[&sid].clone();
                if !entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                next_ext.datasets.get_mut(&ds_name).unwrap().stripes.insert(sid, staged);
                stripes_migrated += 1;
            }
            let s_names: Vec<String> = next_ext.datasets[&ds_name].snapshots.keys().cloned().collect();
            for sname in s_names {
                let sids: Vec<u64> = next_ext.datasets[&ds_name].snapshots[&sname].stripes.keys().copied().collect();
                for sid in sids {
                    let entry = next_ext.datasets[&ds_name].snapshots[&sname].stripes[&sid].clone();
                    if !entry.cols.iter().any(|c| excluded.contains(&c.disk_slot)) {
                        continue;
                    }
                    let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                    let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                    let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                    next_ext.datasets.get_mut(&ds_name).unwrap().snapshots.get_mut(&sname).unwrap().stripes.insert(sid, staged);
                    stripes_migrated += 1;
                }
            }
        }
        next_ext.audit.last_shrink_gen = Some(self.generation + 1);
        next_ext.audit.recent_events.push(format!(
            "gen {}: shrunk pool by {} disk(s) -> {} remaining ({} stripes migrated)",
            self.generation + 1,
            targets.len(),
            self.disks.len().saturating_sub(
                targets.iter().filter(|(s, _)| self.disks.contains_key(s)).count()
            ),
            stripes_migrated
        ));
        if next_ext.audit.recent_events.len() > 32 {
            let drain = next_ext.audit.recent_events.len() - 32;
            next_ext.audit.recent_events.drain(..drain);
        }

        self.commit_generation_full(
            self.generation + 1,
            next_stripes,
            self.redundancy,
            next_table,
            &[],
            &excluded,
            None,
            Some(next_ext),
            None,
            false,
        )?;

        for (slot, uuid) in targets {
            if let Some(removed) = self.disks.remove(slot) {
                self.identities.remove(&removed.identity);
            }
            self.uuid_to_slot.remove(uuid);
        }

        Ok(ShrinkReport {
            retired_disk_uuids: targets.iter().map(|(_, u)| u.clone()).collect(),
            stripes_migrated,
            stripes_untouched,
            remaining_disks: self.disks.len(),
            previous_usable_bytes,
            new_usable_bytes: self.usable_capacity_bytes(),
            generation: self.generation,
        })
    }

    /// Atomically shrink the thin-provisioned virtual LUN size after filesystem shrink + TRIM.
    ///
    /// Verifies that ZERO allocated stripes lie beyond `new_virtual_size` (never truncating user data!).
    pub fn shrink_virtual_size(&mut self, new_virtual_size: u64) -> Result<VirtualShrinkReport> {
        self.require_writable()?;
        let bs = u64::from(self.block_size);
        if new_virtual_size < bs || (new_virtual_size % bs) != 0 {
            return Err(ObrError::InvalidArgument(format!(
                "new_virtual_size ({new_virtual_size}) must be a non-zero multiple of block_size ({bs})"
            )));
        }
        if new_virtual_size > self.virtual_size {
            return Err(ObrError::InvalidArgument(format!(
                "new_virtual_size ({new_virtual_size}) exceeds current virtual_size ({})",
                self.virtual_size
            )));
        }
        let highest_allocated_byte = self
            .stripes
            .iter()
            .map(|(&id, st)| id.saturating_add(u64::from(st.k)).saturating_mul(bs))
            .max()
            .unwrap_or(0);
        if new_virtual_size < highest_allocated_byte {
            return Err(ObrError::InvalidArgument(format!(
                "Cannot shrink virtual_size to {new_virtual_size} B: allocated data still exists up to {highest_allocated_byte} B (shrink filesystem & TRIM tail blocks first)"
            )));
        }
        let previous_virtual_size = self.virtual_size;
        if new_virtual_size != previous_virtual_size {
            self.commit_generation_full(
                self.generation + 1,
                self.stripes.clone(),
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                Some(new_virtual_size),
                None,
                None,
                false,
            )?;
        }
        Ok(VirtualShrinkReport {
            previous_virtual_size,
            new_virtual_size: self.virtual_size,
            highest_allocated_byte,
            generation: self.generation,
        })
    }

    /// Gracefully evacuate and retire a present member disk by path (CoW zero-degradation shrink).
    pub fn evacuate_disk<P: AsRef<Path>>(&mut self, disk_path: P) -> Result<EvacuateReport> {
        self.require_writable()?;
        let targets = self.resolve_slots_by_paths(&[disk_path])?;
        let (slot, uuid) = targets[0].clone();
        let was_present = self.disks.contains_key(&slot);
        let rep = self.shrink_slots(&[(slot, uuid.clone())])?;
        Ok(EvacuateReport {
            evacuated_disk_uuid: uuid,
            was_present,
            stripes_migrated: rep.stripes_migrated,
            stripes_untouched: rep.stripes_untouched,
            remaining_disks: rep.remaining_disks,
            generation: rep.generation,
        })
    }

    /// Gracefully evacuate and retire a member disk by UUID (works for BOTH present aging drives
    /// and permanently failed/missing drives whose stripes can still be reconstructed from parity!).
    pub fn evacuate_disk_by_uuid(&mut self, disk_uuid: &str) -> Result<EvacuateReport> {
        self.require_writable()?;
        let targets = self.resolve_slots_by_uuids(&[disk_uuid])?;
        let (slot, uuid) = targets[0].clone();
        let was_present = self.disks.contains_key(&slot);
        let rep = self.shrink_slots(&[(slot, uuid.clone())])?;
        Ok(EvacuateReport {
            evacuated_disk_uuid: uuid,
            was_present,
            stripes_migrated: rep.stripes_migrated,
            stripes_untouched: rep.stripes_untouched,
            remaining_disks: rep.remaining_disks,
            generation: rep.generation,
        })
    }

    fn check_no_multiblock_overlap(&self, offset: u64, end: u64) -> Result<()> {
        if self.wide_stripes.is_empty() {
            return Ok(());
        }
        let bs = u64::from(self.block_size);
        for (&stripe_id, &k) in &self.wide_stripes {
            let s_start = stripe_id.saturating_mul(bs);
            let s_end = stripe_id.saturating_add(u64::from(k)).saturating_mul(bs);
            if s_start < end && offset < s_end {
                return Err(ObrError::MultiBlockOverlap {
                    stripe_id,
                    k: usize::from(k),
                });
            }
        }
        Ok(())
    }
    fn find_covering_stripe(&self, block_idx: u64) -> Option<(u64, usize)> {
        if self.stripes.contains_key(&block_idx) {
            return Some((block_idx, 0));
        }
        if let Some((&start, &k)) = self.wide_stripes.range(..=block_idx).next_back() {
            if start.saturating_add(u64::from(k)) > block_idx {
                return Some((start, (block_idx - start) as usize));
            }
        }
        None
    }

    fn read_logical_block(&self, block_idx: u64) -> Result<Vec<u8>> {
        let bs = self.block_size as usize;
        if let Some((sid, inner)) = self.find_covering_stripe(block_idx) {
            let (blks, _) = self.read_stripe(sid)?;
            Ok(blks
                .into_iter()
                .nth(inner)
                .unwrap_or_else(|| vec![0u8; bs]))
        } else {
            Ok(vec![0u8; bs])
        }
    }
}

fn read_replicated_chunk(
    disks: &BTreeMap<u16, LockedMember>,
    replicas: &[ChunkReplica],
    label: &str,
) -> Result<Vec<u8>> {
    for rep in replicas {
        if let Some(disk) = disks.get(&rep.disk_slot) {
            if let Ok(raw) = disk.read_chunk(rep.chunk) {
                if crc32c(&raw) == rep.crc {
                    return Ok(raw);
                }
            }
        }
    }
    Err(ObrError::Integrity(format!(
        "OBR2 {label}: no intact replica survived across {} pointers",
        replicas.len()
    )))
}

impl BlockPool for Obr2Pool {
    fn virtual_size(&self) -> u64 {
        self.virtual_size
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
        let iter = BlockRangeIter::new(offset, length, self.block_size, self.virtual_size)
            .map_err(|e| match e {
                ObrError::NoSpace(msg) => ObrError::InvalidArgument(msg),
                other => other,
            })?;
        if !self.ext_meta.adaptive_striping {
            self.check_no_multiblock_overlap(offset, iter.end())?;
        }

        let bs = self.block_size as usize;
        let mut out = Vec::with_capacity(length);
        let zero_blk = vec![0u8; bs];
        for slice in iter {
            if self.ext_meta.adaptive_striping {
                let blk = self.read_logical_block(slice.block_idx)?;
                out.extend_from_slice(
                    &blk[slice.in_block_offset..slice.in_block_offset + slice.len],
                );
            } else if self.stripes.contains_key(&slice.block_idx) {
                let (blks, _) = self.read_stripe(slice.block_idx)?;
                out.extend_from_slice(
                    &blks[0][slice.in_block_offset..slice.in_block_offset + slice.len],
                );
            } else {
                out.extend_from_slice(
                    &zero_blk[slice.in_block_offset..slice.in_block_offset + slice.len],
                );
            }
        }
        Ok(out)
    }

    fn write_bytes(&mut self, offset: u64, data: &[u8]) -> Result<()> {
        self.require_writable()?;
        if data.is_empty() {
            return Ok(());
        }
        let t0 = Instant::now();
        let iter = BlockRangeIter::new(offset, data.len(), self.block_size, self.virtual_size)?;
        if !self.ext_meta.adaptive_striping {
            self.check_no_multiblock_overlap(offset, iter.end())?;
        }

        let bs = self.block_size as usize;
        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let mut next_ext = self.ext_meta.clone();
        let mut invalidated_sids: Vec<u64> = Vec::new();

        // Adaptive wide-stripe coalescing path: split any overlapping wide stripes and
        // pack contiguous full-block runs into wide CauchyRs(k, t) stripes!
        let slices: Vec<_> = iter.collect();
        if self.ext_meta.adaptive_striping {
            let first_blk = slices[0].block_idx;
            let last_blk = slices[slices.len() - 1].block_idx;
            // Split any pre-existing wide stripe overlapping [first_blk..=last_blk]
            let overlapping_wide: Vec<(u64, u16)> = self
                .wide_stripes
                .iter()
                .filter(|&(&ws, &wk)| ws <= last_blk && ws + u64::from(wk) > first_blk)
                .map(|(&ws, &wk)| (ws, wk))
                .collect();
            for (ws, wk) in overlapping_wide {
                let (old_blocks, _) = self.read_stripe(ws)?;
                next_stripes.remove(&ws);
                Self::clear_stripe_transform_meta(&mut next_ext, ws, wk);
                invalidated_sids.push(ws);
                for (i, blk) in old_blocks.into_iter().enumerate() {
                    let b_idx = ws + (i as u64);
                    if b_idx < first_blk || b_idx > last_blk {
                        let st = self.stage_logical_stripe(
                            b_idx,
                            &[&blk],
                            self.redundancy,
                            &mut alloc,
                            &next_stripes,
                            &mut next_ext,
                        )?;
                        next_stripes.insert(b_idx, st);
                        invalidated_sids.push(b_idx);
                    }
                }
            }

            let primary_present = self
                .disks
                .keys()
                .filter(|s| !self.ext_meta.spare_slots.contains(s))
                .count();
            let max_k = primary_present.saturating_sub(self.redundancy).clamp(1, 8);

            let mut idx = 0usize;
            while idx < slices.len() {
                let s0 = &slices[idx];
                // Check if we can coalesce a contiguous run of full-block aligned writes into CauchyRs(k, t)
                if max_k >= 2 && s0.in_block_offset == 0 && s0.len == bs {
                    let mut run = 1usize;
                    while run < max_k && idx + run < slices.len() {
                        let sn = &slices[idx + run];
                        if sn.block_idx == s0.block_idx + (run as u64)
                            && sn.in_block_offset == 0
                            && sn.len == bs
                        {
                            run += 1;
                        } else {
                            break;
                        }
                    }
                    if run >= 2 {
                        let mut blk_refs: Vec<&[u8]> = Vec::with_capacity(run);
                        for r in 0..run {
                            let sl = &slices[idx + r];
                            next_stripes.remove(&sl.block_idx);
                            invalidated_sids.push(sl.block_idx);
                            blk_refs.push(&data[sl.buf_offset..sl.buf_offset + sl.len]);
                        }
                        let stripe = self.stage_logical_stripe(
                            s0.block_idx,
                            &blk_refs,
                            self.redundancy,
                            &mut alloc,
                            &next_stripes,
                            &mut next_ext,
                        )?;
                        next_stripes.insert(s0.block_idx, stripe);
                        idx += run;
                        continue;
                    }
                }
                let piece = &data[s0.buf_offset..s0.buf_offset + s0.len];
                let stripe = if s0.in_block_offset == 0 && s0.len == bs {
                    self.stage_logical_stripe(
                        s0.block_idx,
                        &[piece],
                        self.redundancy,
                        &mut alloc,
                        &next_stripes,
                        &mut next_ext,
                    )?
                } else {
                    let mut cur = self.read_logical_block(s0.block_idx)?;
                    cur[s0.in_block_offset..s0.in_block_offset + s0.len].copy_from_slice(piece);
                    self.stage_logical_stripe(
                        s0.block_idx,
                        &[&cur],
                        self.redundancy,
                        &mut alloc,
                        &next_stripes,
                        &mut next_ext,
                    )?
                };
                next_stripes.insert(s0.block_idx, stripe);
                invalidated_sids.push(s0.block_idx);
                idx += 1;
            }
        } else {
            for slice in slices {
                let piece = &data[slice.buf_offset..slice.buf_offset + slice.len];
                let stripe = if slice.in_block_offset == 0 && slice.len == bs {
                    self.stage_logical_stripe(
                        slice.block_idx,
                        &[piece],
                        self.redundancy,
                        &mut alloc,
                        &next_stripes,
                        &mut next_ext,
                    )?
                } else {
                    let mut cur = if self.stripes.contains_key(&slice.block_idx) {
                        self.read_stripe(slice.block_idx)?.0.into_iter().next().unwrap()
                    } else {
                        vec![0u8; bs]
                    };
                    cur[slice.in_block_offset..slice.in_block_offset + slice.len]
                        .copy_from_slice(piece);
                    self.stage_logical_stripe(
                        slice.block_idx,
                        &[&cur],
                        self.redundancy,
                        &mut alloc,
                        &next_stripes,
                        &mut next_ext,
                    )?
                };
                next_stripes.insert(slice.block_idx, stripe);
                invalidated_sids.push(slice.block_idx);
            }
        }

        self.commit_generation_full(
            self.generation + 1,
            next_stripes,
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        for sid in invalidated_sids {
            self.arc_cache.invalidate(None, sid);
        }
        self.telemetry
            .record_write(data.len() as u64, t0.elapsed().as_micros() as u64);
        Ok(())
    }

    fn trim_bytes(&mut self, offset: u64, length: u64) -> Result<usize> {
        self.require_writable()?;
        if length == 0 {
            return Ok(0);
        }
        let end = offset
            .checked_add(length)
            .ok_or_else(|| ObrError::InvalidArgument("offset + length overflow".into()))?;
        if end > self.virtual_size {
            return Err(ObrError::InvalidArgument(format!(
                "TRIM beyond virtual_size ({end} > {})",
                self.virtual_size
            )));
        }
        if !self.ext_meta.adaptive_striping {
            self.check_no_multiblock_overlap(offset, end)?;
        }

        let bs = u64::from(self.block_size);
        let start_blk = offset.div_ceil(bs);
        let end_blk = end / bs;
        let mut trimmed = 0;
        let mut next = self.stripes.clone();
        let mut next_ext = self.ext_meta.clone();
        let mut removed_sids = Vec::new();
        for blk_idx in start_blk..end_blk {
            if let Some(old) = next.get(&blk_idx) {
                let k = old.k;
                if blk_idx + u64::from(k) <= end_blk {
                    next.remove(&blk_idx);
                    Self::clear_stripe_transform_meta(&mut next_ext, blk_idx, k);
                    removed_sids.push(blk_idx);
                    trimmed += usize::from(k);
                }
            }
        }
        if trimmed > 0 {
            self.commit_generation_full(
                self.generation + 1,
                next,
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                None,
                Some(next_ext),
                None,
                false,
            )?;
            for sid in removed_sids {
                self.arc_cache.invalidate(None, sid);
            }
            self.telemetry.record_trim();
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
        let used = self.used_chunks_per_slot();
        let stripe_min = self
            .stripes
            .values()
            .map(|entry| {
                let present = entry
                    .cols
                    .iter()
                    .filter(|c| self.disks.contains_key(&c.disk_slot))
                    .count() as i32;
                present - i32::from(entry.k)
            })
            .min()
            .unwrap_or(self.redundancy as i32);
        let meta_min = self
            .all_meta_replica_sets()
            .filter(|reps| !reps.is_empty())
            .map(|reps| {
                let present = reps
                    .iter()
                    .filter(|r| self.disks.contains_key(&r.disk_slot))
                    .count() as i32;
                present - 1
            })
            .min()
            .unwrap_or(self.redundancy as i32);
        let sb_red = (self.fresh_member_count as i32 - 1).min(self.redundancy as i32);
        let raw_min = stripe_min.min(meta_min).min(sb_red);
        let effective = if raw_min < 0 { -1 } else { raw_min };
        let redundancy_name = match effective {
            -1 => "FAILED (unrecoverable stripe(s))".into(),
            0 => "Degraded (no remaining redundancy)".into(),
            1 => "SDR (Single Disk Redundancy)".into(),
            2 => "DDR (Dual Disk Redundancy)".into(),
            3 => "TDR (Triple Disk Redundancy — Cauchy RS)".into(),
            4 => "QDR (Quad Disk Redundancy — Cauchy RS)".into(),
            n => format!("{n}-Disk Redundancy"),
        };

        let per_disk_used_chunks = self
            .disks
            .iter()
            .map(|(&slot, disk)| {
                let cnt = used.get(&slot).map_or(0, BTreeSet::len) as u64;
                (disk.disk_uuid.clone(), cnt)
            })
            .collect();

        PoolSummary {
            format: PoolFormat::Obr2,
            pool_uuid: self.pool_uuid.clone(),
            generation: self.generation,
            redundancy: effective,
            configured_redundancy: self.redundancy,
            redundancy_name,
            block_size: self.block_size,
            virtual_size: self.virtual_size,
            usable_capacity: self.usable_capacity_bytes(),
            present_disks: self.disks.len(),
            known_disks: self.disk_table.len(),
            allocated_stripes: self.stripes.len(),
            logical_allocated_bytes: self.logical_allocated_bytes(),
            metadata_bytes: self.last_meta_compressed_bytes,
            per_disk_used_chunks,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn manifest_dir_roundtrip_and_corruption_guards() {
        let chunks = vec![
            vec![
                ChunkReplica {
                    disk_slot: 0,
                    chunk: 10,
                    crc: 0x1122_3344,
                },
                ChunkReplica {
                    disk_slot: 1,
                    chunk: 11,
                    crc: 0x1122_3344,
                },
            ],
            vec![
                ChunkReplica {
                    disk_slot: 2,
                    chunk: 12,
                    crc: 0x5566_7788,
                },
                ChunkReplica {
                    disk_slot: 3,
                    chunk: 13,
                    crc: 0x5566_7788,
                },
            ],
        ];
        let encoded = encode_manifest_dir(&chunks, 6000, 0xDEAD_BEEF);
        let (len, crc, decoded) = decode_manifest_dir(&encoded, 4096, true).unwrap();
        assert_eq!(len, 6000);
        assert_eq!(crc, 0xDEAD_BEEF);
        assert_eq!(decoded, chunks);

        // Padded buffer allowed when exact_len = false, rejected when exact_len = true.
        let mut padded = encoded.clone();
        padded.resize(4096, 0);
        assert!(decode_manifest_dir(&padded, 4096, false).is_ok());
        assert!(decode_manifest_dir(&padded, 4096, true).is_err());

        // Bad magic, zero len, oversized len, mismatched chunk_count, truncated replica.
        let mut bad_magic = encoded.clone();
        bad_magic[0] ^= 0xFF;
        assert!(decode_manifest_dir(&bad_magic, 4096, true).is_err());

        let zero_len = encode_manifest_dir(&[], 0, 0);
        assert!(decode_manifest_dir(&zero_len, 4096, true).is_err());

        let huge_len = encode_manifest_dir(&chunks, (MAX_OBR2_MANIFEST_BYTES as u32) + 1, 0);
        assert!(decode_manifest_dir(&huge_len, 4096, true).is_err());

        let wrong_chunks = encode_manifest_dir(&chunks, 4096, 0);
        assert!(decode_manifest_dir(&wrong_chunks, 4096, true).is_err());

        assert!(decode_manifest_dir(&encoded[..encoded.len() - 1], 4096, false).is_err());
    }

    #[test]
    fn multichunk_manifest_survives_failures_bitrot_and_power_cut() {
        let dir = tempfile::tempdir().unwrap();
        let disk_bytes: u64 = 128 * 1024 * 1024;
        let disks: Vec<PathBuf> = (0..6)
            .map(|i| {
                let p = dir.path().join(format!("d{i}.img"));
                let f = std::fs::File::create(&p).unwrap();
                f.set_len(disk_bytes).unwrap();
                p
            })
            .collect();

        // 1. Small pool stays single-chunk (backwards-compatible OBR2MFST).
        {
            let small_dir = tempfile::tempdir().unwrap();
            let small_disks: Vec<PathBuf> = (0..6)
                .map(|i| {
                    let p = small_dir.path().join(format!("s{i}.img"));
                    let f = std::fs::File::create(&p).unwrap();
                    f.set_len(2 * 1024 * 1024).unwrap();
                    p
                })
                .collect();
            let mut pool =
                Obr2Pool::create(&small_disks, 4, 4096, Some(256 * 4096), false).unwrap();
            let blk = vec![0x42u8; 4096];
            pool.write_stripe(0, &[&blk]).unwrap();
            assert_eq!(pool.manifest_chunk_count(), 1);
            assert!(pool.manifest_tree_replicas.is_empty());
        }

        // 2. Stage 14,000 high-entropy Mirror5 stripes (6-disk QDR, replica_factor=5) so
        //    compressed metadata spans >56 pages (manifest > 4,096 B) and promotes to a
        //    replicated multi-chunk OBR2MDIR tree.
        let stripe_count = 14_000u64;
        let mut expected_samples = Vec::new();
        let mut rng: u64 = 0x51A7_E026_CAFE_1234;
        let mut next_u64 = || {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            rng
        };
        let mut ch_order: Vec<u64> = (16..16 + stripe_count).collect();
        for i in (1..ch_order.len()).rev() {
            let j = (next_u64() as usize) % (i + 1);
            ch_order.swap(i, j);
        }

        let prev_gen = {
            let mut pool = Obr2Pool::create(&disks, 4, 4096, Some(1024 * 4096), false).unwrap();
            let bs = pool.block_size as usize;
            let mut buf = vec![0u8; bs];
            let mut next_stripes = BTreeMap::new();
            for i in 0..stripe_count {
                let sid = next_u64();
                let ch = ch_order[i as usize];
                let seed = next_u64();
                buf[..8].copy_from_slice(&seed.to_le_bytes());
                let crc = crc32c(&buf);
                let mut cols = Vec::with_capacity(5);
                for slot in 0..5u16 {
                    let off = OBR2_DATA_ARENA_OFFSET + ch * (bs as u64);
                    pool.disks[&slot].write_all_at(off, &buf[..8], false).unwrap();
                    cols.push(Obr2Col {
                        shard_idx: slot,
                        disk_slot: slot,
                        chunk: ch,
                        crc,
                    });
                }
                if matches!(i, 0 | 1 | 7_000 | 13_999) {
                    expected_samples.push((sid, buf.clone()));
                }
                next_stripes.insert(
                    sid,
                    Obr2Stripe {
                        mode: Obr2StripeMode::Mirror,
                        k: 1,
                        t: 4,
                        cols,
                    },
                );
            }
            pool.commit_generation(
                pool.generation + 1,
                next_stripes,
                pool.redundancy,
                pool.disk_table.clone(),
                None,
            )
            .unwrap();
            assert!(
                pool.manifest_chunk_count() > 1,
                "expected multi-chunk OBR2MDIR manifest, got {} chunk(s) ({} meta pages)",
                pool.manifest_chunk_count(),
                pool.page_replicas.len()
            );
            assert!(!pool.manifest_tree_replicas.is_empty());
            pool.generation
        };

        // 3. Reopen with only 2 of 6 disks (4 simultaneous failures = full t=4 QDR survival).
        {
            let pool = Obr2Pool::open(&disks[0..2], Obr2OpenOptions::read_only()).unwrap();
            assert!(pool.manifest_chunk_count() > 1);
            for (sid, want) in &expected_samples {
                assert_eq!(&pool.read_stripe(*sid).unwrap().0[0], want);
            }
        }

        // 4. Mid-manifest-tree power cut leaves previous committed generation 100% intact.
        {
            use std::sync::atomic::{AtomicUsize, Ordering};
            use std::sync::Arc;
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::non_durable()).unwrap();
            let pages = pool.page_replicas.len();
            let seen = Arc::new(AtomicUsize::new(0));
            let seen_c = Arc::clone(&seen);
            let target = pages * 5 + 2; // inside child manifest chunk staging
            pool.set_write_hook(Some(Arc::new(move |kind, _du, _ch| {
                if kind == WriteKind::MetaPage && seen_c.fetch_add(1, Ordering::SeqCst) == target {
                    return Err(ObrError::SimulatedPowerCut("mid-manifest-tree".into()));
                }
                Ok(None)
            })));
            let err = pool
                .commit_generation(
                    pool.generation + 1,
                    pool.stripes.clone(),
                    pool.redundancy,
                    pool.disk_table.clone(),
                    None,
                )
                .unwrap_err();
            assert!(matches!(err, ObrError::SimulatedPowerCut(_)));
            drop(pool);

            let reopened = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
            assert_eq!(reopened.generation(), prev_gen);
            assert!(reopened.manifest_chunk_count() > 1);
            for (sid, want) in &expected_samples {
                assert_eq!(&reopened.read_stripe(*sid).unwrap().0[0], want);
            }
        }

        // 5. Flip a byte inside a child manifest tree chunk (non-root OBR2MDIR leaf) on a disk
        //    that carries one, then verify scrub detects and heals it across the live pool.
        let (target_disk, child_chunk) = {
            let pool = Obr2Pool::open(&disks, Obr2OpenOptions::read_only()).unwrap();
            disks
                .iter()
                .find_map(|p| pool.manifest_tree_chunk_on_disk(p).map(|ch| (p.clone(), ch)))
                .expect("expected child manifest chunk on at least one disk")
        };
        {
            let f = std::fs::OpenOptions::new()
                .read(true)
                .write(true)
                .open(&target_disk)
                .unwrap();
            let off = OBR2_DATA_ARENA_OFFSET + child_chunk * 4096 + 5;
            let mut b = [0u8; 1];
            read_exact_file_at(&f, off, &mut b).unwrap();
            b[0] ^= 0xFF;
            write_all_file_at(&f, off, &b, false).unwrap();
        }
        {
            let mut pool = Obr2Pool::open(&disks, Obr2OpenOptions::non_durable()).unwrap();
            let s1 = pool.scrub(false).unwrap();
            assert!(
                s1.bitrot_detected > 0,
                "scrub must catch bit-rot in child OBR2MDIR manifest chunk"
            );
            let s2 = pool.scrub(true).unwrap();
            assert!(s2.healed > 0, "scrub(repair=true) must heal child manifest bit-rot");
            let s3 = pool.scrub(false).unwrap();
            assert_eq!(s3.bitrot_detected, 0);
        }

        // 6. Drop disk 5 (degraded 5/6): verify missing_cols>0 on metadata/manifest, rebuild_degraded()
        //    restores full t=4 QDR redundancy across the 5 survivors, and reopening with 1 survivor works.
        {
            let mut pool = Obr2Pool::open(&disks[0..5], Obr2OpenOptions::non_durable()).unwrap();
            assert!(pool.summary().redundancy < 4);
            assert!(pool.scrub(false).unwrap().missing_cols > 0);
            let rep = pool.rebuild_degraded().unwrap();
            assert!(rep.rebuilt >= 1);
            assert_eq!(pool.summary().redundancy, 4);
        }
        {
            let pool = Obr2Pool::open(&disks[3..4], Obr2OpenOptions::read_only()).unwrap();
            assert!(pool.manifest_chunk_count() > 1);
            for (sid, want) in &expected_samples {
                assert_eq!(&pool.read_stripe(*sid).unwrap().0[0], want);
            }
        }
    }
}
