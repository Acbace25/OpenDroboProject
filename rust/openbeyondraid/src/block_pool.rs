//! Common pool trait and structured reports shared by OBR1, OBR2, NBD, ublk, and UI layers.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::error::Result;

/// On-disk format version identifier.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum PoolFormat {
    Obr1,
    Obr2,
}

/// High-level summary of a mounted pool (JSON-serializable for CLI / GPUI / Web dashboards).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PoolSummary {
    pub format: PoolFormat,
    pub pool_uuid: String,
    pub generation: u64,
    /// Effective minimum redundancy across all committed stripes (-1 = unrecoverable).
    pub redundancy: i32,
    pub configured_redundancy: usize,
    pub redundancy_name: String,
    pub block_size: u32,
    pub virtual_size: u64,
    pub usable_capacity: u64,
    pub present_disks: usize,
    pub known_disks: usize,
    pub allocated_stripes: usize,
    #[serde(default)]
    pub logical_allocated_bytes: u64,
    pub metadata_bytes: usize,
    pub per_disk_used_chunks: BTreeMap<String, u64>,
}

/// Result of a full-pool CRC32C scrub.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ScrubReport {
    pub stripes_checked: usize,
    pub chunks_checked: usize,
    pub bitrot_detected: usize,
    pub read_errors: usize,
    pub healed: usize,
    pub missing_cols: usize,
}

/// Result of an atomic redundancy relayout.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RelayoutReport {
    pub migrated: usize,
    pub skipped: usize,
    pub redundancy: usize,
}

/// Result of a degraded stripe rebuild.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RebuildReport {
    pub rebuilt: usize,
    pub healthy: usize,
}

/// Result of a CoW rebalance.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RebalanceReport {
    pub moved: usize,
}

/// Unified byte-addressable block device interface implemented by both `Obr1Pool` and `Obr2Pool`.
/// Allows NBD (`src/nbd.rs`), Linux `ublk` (`src/ublk.rs`), and the CLI to serve either format transparently.
pub trait BlockPool: Send {
    fn virtual_size(&self) -> u64;
    fn block_size(&self) -> u32;
    fn is_read_only(&self) -> bool;
    fn read_bytes(&self, offset: u64, length: usize) -> Result<Vec<u8>>;
    fn write_bytes(&mut self, offset: u64, data: &[u8]) -> Result<()>;
    fn trim_bytes(&mut self, offset: u64, length: u64) -> Result<usize>;
    fn flush(&self) -> Result<()>;
    fn summary(&self) -> PoolSummary;
}
