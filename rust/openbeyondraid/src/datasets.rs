//! ZFS-style independent virtual volumes / Datasets (`Obr2Dataset`) on top of a unified `OBR2` pool.
//!
//! Each dataset shares the pool's mixed-drive physical capacity while maintaining:
//! - Independent logical block address space (`0..virtual_size`)
//! - Independent redundancy (`t = 1..=4`, overriding pool default)
//! - Independent transparent compression (`CompressionCodec`) and checksum algorithm (`ChecksumAlgo`)
//! - Strict **Quota**, **RefQuota**, and **Reservation** accounting
//! - Per-dataset zero-copy CoW snapshots, **recursive pool+dataset snapshots**, and **writable instant clones**
//! - Per-dataset **QoS / I/O priority** hints (`DatasetQos`)
//! - Native [`BlockPool`] adapter ([`DatasetBlockPool`]) so any individual dataset can be exported directly
//!   as its own **RFC 3720 iSCSI LUN** or **NBD export**!

use std::collections::BTreeMap;
use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};

use crate::block_pool::{BlockPool, CompressionCodec, LunIntent, PoolSummary};
use crate::error::{ObrError, Result};
use crate::obr2::{Obr2BlockAuth, Obr2Pool, Obr2Stripe};

/// Configurable per-pool / per-dataset end-to-end integrity checksum algorithm.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum ChecksumAlgo {
    /// Hardware-accelerated CRC32C (`13+ GB/s`, default for high throughput).
    #[default]
    Crc32c,
    /// Cryptographic SHA-256 verification alongside CRC32C (paranoid tamper/collision immunity).
    Sha256,
}

impl ChecksumAlgo {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "crc32c" | "crc" | "fast" => Some(Self::Crc32c),
            "sha256" | "sha-256" | "paranoid" => Some(Self::Sha256),
            _ => None,
        }
    }

    pub fn display_name(self) -> &'static str {
        match self {
            Self::Crc32c => "crc32c",
            Self::Sha256 => "sha256",
        }
    }
}

/// Per-dataset I/O scheduling priority class (`DatasetQos`).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum IoPriority {
    Low,
    #[default]
    Normal,
    High,
    Realtime,
}

impl IoPriority {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "low" => Some(Self::Low),
            "normal" | "default" => Some(Self::Normal),
            "high" => Some(Self::High),
            "realtime" | "rt" => Some(Self::Realtime),
            _ => None,
        }
    }
}

/// Per-dataset Quality-of-Service / I/O throttling hints persisted in `OBR2MET2`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct DatasetQos {
    #[serde(default)]
    pub max_iops: Option<u32>,
    #[serde(default)]
    pub max_mbps: Option<u32>,
    #[serde(default)]
    pub priority: IoPriority,
}

/// Zero-copy CoW snapshot belonging to one specific [`Obr2Dataset`].
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct DatasetSnapshot {
    pub name: String,
    pub generation: u64,
    pub created_unix: u64,
    pub virtual_size: u64,
    pub stripes: BTreeMap<u64, Obr2Stripe>,
    #[serde(default)]
    pub stripe_auth_tags: BTreeMap<String, Obr2BlockAuth>,
    #[serde(default)]
    pub compressed_blocks: BTreeMap<String, u32>,
    #[serde(default)]
    pub block_sha256: BTreeMap<String, String>,
}

/// Independent ZFS-style virtual volume / dataset persisted inside `OBR2MET2`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2Dataset {
    pub name: String,
    pub virtual_size: u64,
    /// Per-dataset redundancy (`1..=4`, independent of the pool's default redundancy!).
    pub redundancy: usize,
    #[serde(default)]
    pub compression: CompressionCodec,
    #[serde(default)]
    pub checksum: ChecksumAlgo,
    #[serde(default)]
    pub intent: LunIntent,
    #[serde(default)]
    pub quota_bytes: Option<u64>,
    #[serde(default)]
    pub refquota_bytes: Option<u64>,
    #[serde(default)]
    pub reservation_bytes: u64,
    #[serde(default)]
    pub read_only: bool,
    #[serde(default)]
    pub vdev_group: Option<String>,
    #[serde(default)]
    pub qos: DatasetQos,
    #[serde(default)]
    pub cloned_from: Option<String>,
    #[serde(default)]
    pub stripes: BTreeMap<u64, Obr2Stripe>,
    #[serde(default)]
    pub stripe_auth_tags: BTreeMap<String, Obr2BlockAuth>,
    #[serde(default)]
    pub compressed_blocks: BTreeMap<String, u32>,
    #[serde(default)]
    pub block_sha256: BTreeMap<String, String>,
    #[serde(default)]
    pub snapshots: BTreeMap<String, DatasetSnapshot>,
}

/// Parameters for creating a new independent [`Obr2Dataset`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DatasetCreateConfig {
    pub name: String,
    pub virtual_size: u64,
    pub redundancy: Option<usize>,
    pub compression: Option<CompressionCodec>,
    pub checksum: Option<ChecksumAlgo>,
    pub intent: Option<LunIntent>,
    pub quota_bytes: Option<u64>,
    pub refquota_bytes: Option<u64>,
    pub reservation_bytes: u64,
    pub read_only: bool,
    pub vdev_group: Option<String>,
    pub qos: DatasetQos,
}

impl DatasetCreateConfig {
    pub fn simple(name: impl Into<String>, virtual_size: u64) -> Self {
        Self {
            name: name.into(),
            virtual_size,
            redundancy: None,
            compression: None,
            checksum: None,
            intent: None,
            quota_bytes: None,
            refquota_bytes: None,
            reservation_bytes: 0,
            read_only: false,
            vdev_group: None,
            qos: DatasetQos::default(),
        }
    }
}

/// Public summary of a dataset (`obr dataset list`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DatasetSummary {
    pub name: String,
    pub virtual_size: u64,
    pub used_logical_bytes: u64,
    pub referenced_bytes: u64,
    pub redundancy: usize,
    pub compression: CompressionCodec,
    pub checksum: ChecksumAlgo,
    pub intent: LunIntent,
    pub quota_bytes: Option<u64>,
    pub refquota_bytes: Option<u64>,
    pub reservation_bytes: u64,
    pub read_only: bool,
    pub vdev_group: Option<String>,
    pub qos: DatasetQos,
    pub cloned_from: Option<String>,
    pub stripe_count: usize,
    pub snapshot_count: usize,
    pub snapshot_names: Vec<String>,
}

/// Result of creating a recursive CoW snapshot across root + every dataset in one atomic generation.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RecursiveSnapshotReport {
    pub snapshot_name: String,
    pub root_included: bool,
    pub datasets_snapshotted: Vec<String>,
    pub generation: u64,
}

/// Result of creating a zero-copy writable clone dataset from a dataset snapshot.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DatasetCloneReport {
    pub source_dataset: String,
    pub source_snapshot: String,
    pub clone_name: String,
    pub inherited_stripes: usize,
    pub generation: u64,
}

/// [`BlockPool`] adapter binding one specific [`Obr2Dataset`] inside an `Arc<Mutex<Obr2Pool>>`
/// so individual datasets can be exported directly as independent RFC 3720 iSCSI LUNs or NBD exports!
pub struct DatasetBlockPool {
    pool: Arc<Mutex<Obr2Pool>>,
    dataset_name: String,
}

impl DatasetBlockPool {
    pub fn new(pool: Arc<Mutex<Obr2Pool>>, dataset_name: impl Into<String>) -> Result<Self> {
        let name = dataset_name.into();
        {
            let guard = pool
                .lock()
                .map_err(|_| ObrError::Closed("Pool mutex poisoned".into()))?;
            if guard.get_dataset_summary(&name).is_none() {
                return Err(ObrError::InvalidArgument(format!(
                    "Dataset '{name}' does not exist in pool"
                )));
            }
        }
        Ok(Self {
            pool,
            dataset_name: name,
        })
    }
}

impl BlockPool for DatasetBlockPool {
    fn virtual_size(&self) -> u64 {
        self.pool
            .lock()
            .ok()
            .and_then(|p| p.get_dataset_summary(&self.dataset_name))
            .map_or(0, |d| d.virtual_size)
    }

    fn block_size(&self) -> u32 {
        self.pool.lock().map_or(4096, |p| p.block_size())
    }

    fn is_read_only(&self) -> bool {
        self.pool
            .lock()
            .ok()
            .and_then(|p| {
                Some(
                    p.is_read_only()
                        || p.get_dataset_summary(&self.dataset_name)
                            .is_some_and(|d| d.read_only),
                )
            })
            .unwrap_or(true)
    }

    fn read_bytes(&self, offset: u64, length: usize) -> Result<Vec<u8>> {
        let guard = self
            .pool
            .lock()
            .map_err(|_| ObrError::Closed("Pool mutex poisoned".into()))?;
        guard.read_dataset_bytes(&self.dataset_name, offset, length)
    }

    fn write_bytes(&mut self, offset: u64, data: &[u8]) -> Result<()> {
        let mut guard = self
            .pool
            .lock()
            .map_err(|_| ObrError::Closed("Pool mutex poisoned".into()))?;
        guard.write_dataset_bytes(&self.dataset_name, offset, data)
    }

    fn trim_bytes(&mut self, offset: u64, length: u64) -> Result<usize> {
        let mut guard = self
            .pool
            .lock()
            .map_err(|_| ObrError::Closed("Pool mutex poisoned".into()))?;
        guard.trim_dataset_bytes(&self.dataset_name, offset, length)
    }

    fn flush(&self) -> Result<()> {
        let guard = self
            .pool
            .lock()
            .map_err(|_| ObrError::Closed("Pool mutex poisoned".into()))?;
        guard.flush()
    }

    fn summary(&self) -> PoolSummary {
        let guard = self.pool.lock().unwrap();
        let mut s = guard.summary();
        if let Some(ds) = guard.get_dataset_summary(&self.dataset_name) {
            s.virtual_size = ds.virtual_size;
            s.allocated_stripes = ds.stripe_count;
            s.logical_allocated_bytes = ds.used_logical_bytes;
            s.configured_redundancy = ds.redundancy;
        }
        s
    }
}
