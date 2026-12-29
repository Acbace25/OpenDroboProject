//! OpenBeyondRAID (`OBR1` & `OBR2`) clean-room Rust storage engine.
//!
//! - [`obr1`]: 100% byte-compatible implementation of Python `OpenBeyondRAID v1` (`OBR1DISK` + `OBR1SB01`/`OBR1SB00`).
//! - [`obr2`]: Next-generation scalable engine with replicated zstd-compressed CoW metadata trees
//!   (no 64 KiB JSON limit), generalized `GF(2^8)` Cauchy Reed-Solomon (`t = 1..=4` drive failures),
//!   CoW snapshots/clones/rollback, native AEAD encryption, tiered storage, compression, and dedup.
//! - [`crypto`]: Native pool-level AEAD encryption (`AES-256-GCM` & `ChaCha20-Poly1305`) with key rotation.
//! - [`replication`]: Native `OBR2SEND` v1 full & incremental snapshot send/receive stream engine.
//! - [`perf`]: Multi-threaded `rayon` parity, I/O scheduler config, live telemetry & mixed-workload bench.
//! - [`parity`]: Hardware-accelerated `CRC32C` + fast `GF(2^8)` RS P+Q and Cauchy RS math.
//! - [`nbd`]: Hardened fixed-newstyle R/W NBD server over any [`BlockPool`].
//! - [`iscsi`]: Pure-Rust RFC 3720 iSCSI target server + NFSv4/SMB3 share config generator.
//! - [`ublk`]: Linux `ublk` io_uring device geometry & command dispatcher.

pub mod block_pool;
pub mod btree;
pub mod btrfs_ops;
pub mod cache;
pub mod crypto;
pub mod datasets;
pub mod disk;
pub mod error;
pub mod iscsi;
pub mod legacy_ro;
pub mod lrc;
pub mod nbd;
pub mod obr1;
pub mod obr2;
pub mod obr2_ops;
pub mod parity;
pub mod perf;
pub mod policy;
pub mod replication;
pub mod s3;
pub mod topology;
pub mod ublk;
pub mod wal;

use std::fs::File;
use std::path::Path;

pub use block_pool::{
    AutoHealReport, BlockPool, BlockSizeMigrationReport, CompressionCodec, DataServicesReport,
    DetailedScrubReport, DiskTier, DiskTierEntry, EncryptionStatusReport, EvacuateReport,
    ExpandPlan, ExpandReport, FailureSurvivalPoint, LunIntent, MembershipDiskEntry, MembershipMap,
    MembershipVerifyReport, MigrationReport, Obr2HealthReport, Obr2LunHint, Obr2OpAudit,
    Obr2Profile, Obr2ReadPolicy, Obr2WritePolicy, OptimizePlan, OptimizeProfileReport,
    PhysicalTrimReport, PoolFormat, PoolHealthState, PoolSummary, ProfileRecommendation,
    RebalanceReport, RebuildReport, RelayoutReport, ReplaceReport, ScenarioPlan, ScrubReport,
    ShrinkPlan, ShrinkReport, SnapshotDiffReport, SnapshotRollbackReport, SnapshotSummary,
    TierMigrationReport, TierStatsReport, VirtualExpandReport, VirtualShrinkReport, WhatIfRemoval,
};
pub use btree::{
    ExtentRun, MerkleBTreeStore, MerkleDiffEntry, MerkleNode, MerkleVerifyReport, NodeHash,
    OBR2_BTREE_MAGIC,
};
pub use btrfs_ops::{
    DedupSweepReport, DefragReport, FilteredBalanceReport, ReflinkReport, SpaceUsageReport,
};
pub use legacy_ro::{
    LegacyBeyondRaidReadOnlyPool, LegacyDisInfo, LegacyZoneDescriptor, LegacyZoneLayout,
    LEGACY_DIS_MAGIC, LEGACY_DIS_OFFSET,
};
pub use lrc::{
    lrc_encode, lrc_recover, plan_cold_archive_spindown, ColdArchiveGroupPlan, LrcEncoded,
    LrcGeometry, LrcRecoveryStats,
};
pub use s3::{ContinuousSyncState, Obr2S3Gateway};
pub use wal::{
    Obr2WalRing, TxgBatcher, TxgFlushReport, WalOpKind, WalRecord, WalRecoveryReport,
    OBR2_WAL_MAGIC,
};
pub use cache::{
    ArcCacheStats, ArcReadCache, WibResilverReport, WriteCachePolicy, WriteIntentBitmap,
};
pub use crypto::{EncryptionCipher, KeyMaterial, PoolCryptoContext, PoolEncryptionMetadata};
pub use datasets::{
    ChecksumAlgo, DatasetBlockPool, DatasetCloneReport, DatasetCreateConfig, DatasetQos,
    DatasetSnapshot, DatasetSummary, IoPriority, Obr2Dataset, RecursiveSnapshotReport,
};
pub use disk::{WriteHook, WriteKind};
pub use error::{ObrError, Result};
pub use iscsi::{generate_share_config, IscsiTargetServer};
pub use obr1::{Obr1OpenOptions, Obr1Pool};
pub use obr2::{
    compare_obr2_profiles, plan_obr2_profile, Obr2DiskStatus, Obr2ExtMeta, Obr2LayoutInfo,
    Obr2OpenOptions, Obr2Pool, Obr2Snapshot,
};
pub use obr2_ops::{migrate_obr1_to_obr2, plan_obr2_scenario, verify_membership_map};
pub use perf::{
    encode_stripes_parallel, recover_stripes_parallel, run_mixed_workload_benchmark,
    BenchmarkReport, IoSchedulerConfig, PoolTelemetry, PoolTelemetrySnapshot,
};
pub use policy::{
    evaluate_smart_health, run_soak_chaos_suite, PolicyTickReport, PoolPolicyConfig,
    SmartDiskHealth, SmartFleetReport, SmartVerdict, SoakChaosReport,
};
pub use replication::{
    receive_snapshot_stream, send_snapshot_stream, ReceiveStreamReport, ReplicationHeader,
    SendStreamReport,
};
pub use topology::{
    apply_declarative_spec, forensic_rescue_pool, ApplySpecReport, DeclarativeDatasetSpec,
    DeclarativePoolSpec, DeclarativeVdevSpec, ForensicDiskScan, ForensicRescueReport,
    ReservationManager, VdevGroup, VdevKind, VdevStatusEntry, VdevStatusReport,
};

/// Detect whether a member disk image is formatted as `OBR1` or `OBR2`.
pub fn detect_disk_format(path: &Path) -> Result<PoolFormat> {
    let file = File::open(path)?;
    let mut magic = [0u8; 8];
    disk::read_exact_file_at(&file, 0, &mut magic)?;
    if &magic == obr1::DISK_MAGIC {
        Ok(PoolFormat::Obr1)
    } else if &magic == obr2::OBR2_DISK_MAGIC {
        Ok(PoolFormat::Obr2)
    } else {
        Err(ObrError::InvalidFormat(format!(
            "Unrecognized OpenBeyondRAID disk magic {:?} in {}",
            magic,
            path.display()
        )))
    }
}
