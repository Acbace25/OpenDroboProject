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

/// Result of a graceful CoW disk evacuation / retirement (`OBR2`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EvacuateReport {
    pub evacuated_disk_uuid: String,
    pub was_present: bool,
    pub stripes_migrated: usize,
    pub stripes_untouched: usize,
    pub remaining_disks: usize,
    pub generation: u64,
}

/// High-level storage optimization profile for `OBR2` pools.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Obr2Profile {
    /// Maximum speed & usable capacity (`t = 1` SDR, wide striping, `64 KiB` recommended blocks).
    MaxSpeed,
    /// Balanced fault tolerance & speed (`t = 2` DDR on 4+ drives, `t = 1` on 2–3 drives).
    Balanced,
    /// Maximum protection (auto-scales up to `t = 4` QDR on 6+ drives, `t = 3` TDR on 5 drives,
    /// `t = 2` DDR on 3–4 drives, `t = 1` SDR on 2 drives).
    MaxProtection,
}

impl Obr2Profile {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "speed" | "max-speed" | "max_speed" | "maxspeed" => Some(Self::MaxSpeed),
            "balanced" | "balance" => Some(Self::Balanced),
            "protection" | "max-protection" | "max_protection" | "maxprotection" | "safe" => {
                Some(Self::MaxProtection)
            }
            _ => None,
        }
    }

    pub fn display_name(self) -> &'static str {
        match self {
            Self::MaxSpeed => "Max Speed (SDR — Highest Throughput & Capacity)",
            Self::Balanced => "Balanced (DDR — Protection & Speed Sweet Spot)",
            Self::MaxProtection => "Max Protection (Auto up to QDR — Survives up to 4 Dead Drives)",
        }
    }
}

/// Capacity & geometry projection for a given drive set and `Obr2Profile`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ProfileRecommendation {
    pub profile: Obr2Profile,
    pub profile_name: String,
    pub disk_count: usize,
    pub redundancy: usize,
    pub max_simultaneous_drive_failures: usize,
    pub recommended_block_size: u32,
    pub preferred_data_width_k: usize,
    pub raw_capacity_bytes: u64,
    pub usable_capacity_bytes: u64,
    pub parity_overhead_bytes: u64,
    /// Storage efficiency in tenths of a percent (e.g. `750` == `75.0%`).
    pub efficiency_percent_x10: u32,
    pub summary: String,
}

/// Result of applying an optimization profile to an existing `OBR2` pool.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OptimizeProfileReport {
    pub profile: Obr2Profile,
    pub previous_redundancy: usize,
    pub new_redundancy: usize,
    pub stripes_migrated: usize,
    pub rebalanced_stripes: usize,
    pub usable_capacity_bytes: u64,
    pub generation: u64,
}

/// Non-destructive dry-run feasibility report for shrinking an `OBR2` array by 1 or more drives.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ShrinkPlan {
    pub feasible: bool,
    pub blocking_reason: Option<String>,
    pub retiring_disk_uuids: Vec<String>,
    pub remaining_disks: usize,
    pub stripes_to_migrate: usize,
    pub stripes_untouched: usize,
    pub chunks_to_relocate: u64,
    pub current_usable_bytes: u64,
    pub projected_usable_bytes: u64,
    pub remaining_free_chunks_after: u64,
}

/// Result of an atomic multi-disk CoW physical array shrink (`OBR2`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ShrinkReport {
    pub retired_disk_uuids: Vec<String>,
    pub stripes_migrated: usize,
    pub stripes_untouched: usize,
    pub remaining_disks: usize,
    pub previous_usable_bytes: u64,
    pub new_usable_bytes: u64,
    pub generation: u64,
}

/// Result of shrinking an `OBR2` pool's thin-provisioned virtual LUN size.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct VirtualShrinkReport {
    pub previous_virtual_size: u64,
    pub new_virtual_size: u64,
    pub highest_allocated_byte: u64,
    pub generation: u64,
}

/// Non-destructive dry-run plan for live multi-disk physical expansion (`obr expand-plan`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ExpandPlan {
    pub feasible: bool,
    pub blocking_reason: Option<String>,
    pub adding_disk_sizes: Vec<u64>,
    pub current_disks: usize,
    pub new_disk_count: usize,
    pub current_usable_bytes: u64,
    pub projected_usable_bytes: u64,
    pub usable_gain_bytes: u64,
    pub stripes_to_rebalance: usize,
    pub estimated_bytes_to_move: u64,
}

/// Result of an atomic single-generation multi-disk expansion (+ optional CoW rebalance).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ExpandReport {
    pub added_disk_uuids: Vec<String>,
    pub previous_disks: usize,
    pub new_disk_count: usize,
    pub rebalanced_stripes: usize,
    pub previous_usable_bytes: u64,
    pub new_usable_bytes: u64,
    pub generation: u64,
}

/// Result of growing an `OBR2` pool's thin-provisioned virtual LUN size (`obr expand-virtual`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct VirtualExpandReport {
    pub previous_virtual_size: u64,
    pub new_virtual_size: u64,
    pub generation: u64,
}

/// Pre-flight dry-run plan for online profile migration (`obr optimize --dry-run`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct OptimizePlan {
    pub feasible: bool,
    pub blocking_reason: Option<String>,
    pub profile: Obr2Profile,
    pub pinned_profile: Option<Obr2Profile>,
    pub pinned_conflict: bool,
    pub current_redundancy: usize,
    pub target_redundancy: usize,
    pub stripes_to_migrate: usize,
    pub bytes_to_move: u64,
    pub estimated_eta_ms: u64,
    pub generation_delta: u64,
    pub current_usable_bytes: u64,
    pub projected_usable_bytes: u64,
}

/// Result of first-class failed/retiring disk replacement (`obr replace`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReplaceReport {
    pub old_disk_uuid: String,
    pub new_disk_uuid: String,
    pub stripes_rebuilt: usize,
    pub stripes_untouched: usize,
    pub bytes_rebuilt: u64,
    pub vulnerable_stripes_before: usize,
    pub vulnerable_stripes_after: usize,
    pub percent_complete: u8,
    pub remaining_disks: usize,
    pub generation: u64,
}

/// Product-grade integrity & bit-rot attribution scrub report (`obr scrub`).
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct DetailedScrubReport {
    pub stripes_checked: usize,
    pub chunks_checked: usize,
    pub bitrot_detected: usize,
    pub silent_corrections: usize,
    pub read_errors: usize,
    pub missing_cols: usize,
    pub unrecoverable_stripes: usize,
    /// Exact mapping from member `disk_uuid` -> number of corrupt/unreadable chunks found on that drive.
    pub per_disk_bad_chunks: BTreeMap<String, usize>,
    pub rate_limited: bool,
    pub cancelled: bool,
    pub generation: u64,
}

/// Worst-case capacity & redundancy point after `dead_drives` simultaneous failures.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FailureSurvivalPoint {
    pub dead_drives: usize,
    pub surviving_drives: usize,
    pub worst_case_usable_bytes: u64,
    pub still_survives_data: bool,
    pub remaining_fault_tolerance: usize,
}

/// "What if I remove drive #i?" capacity & redundancy projection.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct WhatIfRemoval {
    pub removed_index: usize,
    pub removed_size_bytes: u64,
    pub remaining_usable_bytes: u64,
    pub usable_delta_bytes: u64,
    pub still_meets_redundancy: bool,
}

/// Comprehensive capacity, survival, and what-if scenario plan (`plan_obr2_scenario`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ScenarioPlan {
    pub recommended: ProfileRecommendation,
    pub all_profiles: Vec<ProfileRecommendation>,
    pub desired_usable_bytes: Option<u64>,
    pub max_simultaneous_failures: Option<usize>,
    pub meets_desired_usable: bool,
    pub meets_max_failures: bool,
    pub survival_table: Vec<FailureSurvivalPoint>,
    pub what_if_removals: Vec<WhatIfRemoval>,
}

/// Per-LUN workload hint stored in `OBR2MET2` (physical pool stays unified).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum LunIntent {
    #[default]
    General,
    SequentialMedia,
    RandomDb,
    BackupArchive,
}

impl LunIntent {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "general" | "default" => Some(Self::General),
            "media" | "sequential" | "sequential-media" | "sequential_media" => {
                Some(Self::SequentialMedia)
            }
            "db" | "database" | "random" | "random-db" | "random_db" => Some(Self::RandomDb),
            "backup" | "archive" | "backup-archive" | "backup_archive" => Some(Self::BackupArchive),
            _ => None,
        }
    }

    pub fn default_preferred_block_size(self) -> u32 {
        match self {
            Self::SequentialMedia | Self::BackupArchive => 65_536,
            Self::RandomDb => 4_096,
            Self::General => 16_384,
        }
    }
}

/// Named virtual LUN sub-range & workload hint inside an `OBR2` pool.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2LunHint {
    pub name: String,
    pub offset_bytes: u64,
    pub length_bytes: u64,
    pub intent: LunIntent,
    pub preferred_block_size: u32,
    pub read_only: bool,
}

/// Public summary of a zero-copy CoW generation snapshot (`obr snapshot list`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SnapshotSummary {
    pub name: String,
    pub generation: u64,
    pub created_unix: u64,
    pub virtual_size: u64,
    pub stripe_count: u64,
    pub pinned_unique_chunks: u64,
}

/// Persistent operational audit trail stored in `OBR2MET2`.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2OpAudit {
    pub last_scrub_gen: Option<u64>,
    pub last_scrub_bitrot: usize,
    pub last_scrub_healed: usize,
    pub last_scrub_unrecoverable: usize,
    pub last_optimize_gen: Option<u64>,
    pub last_expand_gen: Option<u64>,
    pub last_shrink_gen: Option<u64>,
    pub last_replace_gen: Option<u64>,
    #[serde(default)]
    pub recent_events: Vec<String>,
}

/// Overall operational health state reported by `obr status`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum PoolHealthState {
    Healthy,
    Degraded,
    Critical,
    Frozen,
    Fenced,
}

/// Comprehensive pool health model (`Obr2Pool::health_status()` / `obr status`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Obr2HealthReport {
    pub state: PoolHealthState,
    pub pool_uuid: String,
    pub generation: u64,
    pub block_size: u32,
    pub virtual_size: u64,
    pub usable_capacity_bytes: u64,
    pub configured_redundancy: usize,
    pub effective_redundancy: i32,
    pub present_disks: usize,
    pub known_disks: usize,
    pub missing_disk_uuids: Vec<String>,
    pub spare_disk_uuids: Vec<String>,
    pub auto_replace_spare: bool,
    pub pinned_profile: Option<Obr2Profile>,
    pub frozen: bool,
    pub fenced: bool,
    pub verify_reads: bool,
    pub free_chunks: u64,
    pub reserved_free_chunks: u64,
    /// Spread between heaviest-used and lightest-used primary disk (tenths of a percent, e.g. `125` = `12.5%`).
    pub rebalance_skew_percent_x10: u32,
    pub snapshot_count: usize,
    pub lun_count: usize,
    pub audit: Obr2OpAudit,
}

/// Exported disk descriptor inside a portable [`MembershipMap`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MembershipDiskEntry {
    pub disk_slot: u16,
    pub disk_uuid: String,
    pub total_chunks: u64,
    pub is_spare: bool,
    pub last_known_path: Option<String>,
}

/// Portable JSON membership map for migrating drives to a new host (`obr membership export`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MembershipMap {
    pub format: PoolFormat,
    pub pool_uuid: String,
    pub generation: u64,
    pub redundancy: usize,
    pub block_size: u32,
    pub virtual_size: u64,
    pub pinned_profile: Option<Obr2Profile>,
    pub frozen: bool,
    pub verify_reads: bool,
    pub disks: Vec<MembershipDiskEntry>,
    pub snapshot_names: Vec<String>,
}

/// Result of verifying physical/image disks on a new host against an exported [`MembershipMap`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MembershipVerifyReport {
    pub matches: bool,
    pub pool_uuid: String,
    pub expected_generation: u64,
    pub observed_generation: u64,
    pub missing_uuids: Vec<String>,
    pub extra_uuids: Vec<String>,
    pub notes: Vec<String>,
}

/// Read verification policy knob (`--verify-reads`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Obr2ReadPolicy {
    /// Fast path: read & CRC32C-verify the `k` systematic data shards; read parity only on error.
    FastDataFirst,
    /// Paranoid path: read & CRC32C-verify ALL `k + t` data and parity/mirror shards on every read.
    VerifyAllShards,
}

/// Write path mode documentation & introspection enum.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum Obr2WritePolicy {
    /// Full-stripe CoW write (`write_stripe` / `write_stripes_batch`): zero read-before-write.
    FullStripeCow,
    /// Sub-block Read-Modify-Write CoW (`write_bytes`): reads existing block, stages new CoW chunk,
    /// commits atomically via alternating `OBR2SB01` superblock (never overwrites live data in-place).
    ReadModifyWriteCow,
}

/// Result of one-shot verified `OBR1 -> OBR2` pool migration (`obr migrate-obr1`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MigrationReport {
    pub source_pool_uuid: String,
    pub target_pool_uuid: String,
    pub source_format: PoolFormat,
    pub target_format: PoolFormat,
    pub target_redundancy: usize,
    pub block_size: u32,
    pub stripes_copied: usize,
    pub logical_bytes_copied: u64,
    pub source_bitrot_healed_during_copy: usize,
    pub verified_byte_for_byte: bool,
}

/// Result of a full pool-wide block-size migration (`Obr2Pool::migrate_block_size`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct BlockSizeMigrationReport {
    pub source_pool_uuid: String,
    pub target_pool_uuid: String,
    pub old_block_size: u32,
    pub new_block_size: u32,
    pub target_redundancy: usize,
    pub virtual_size: u64,
    pub logical_bytes_migrated: u64,
    pub verified_byte_for_byte: bool,
}

/// Physical performance tier assigned to an `OBR2` member disk (`OBR2MET2`).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
pub enum DiskTier {
    /// Primary bulk capacity tier (spinning HDDs or default unassigned disks).
    #[default]
    CapacityHdd,
    /// Hot/promote SSD tier for latency-sensitive data and random workloads.
    FastSsd,
    /// Dedicated SSD read-cache / hot-read acceleration tier.
    ReadCache,
    /// Dedicated low-latency SSD write-log (SLOG / intent tier).
    WriteLog,
}

impl DiskTier {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "hdd" | "capacity" | "capacity-hdd" | "capacity_hdd" => Some(Self::CapacityHdd),
            "ssd" | "fast" | "fast-ssd" | "fast_ssd" | "promote" => Some(Self::FastSsd),
            "read-cache" | "read_cache" | "readcache" | "l2arc" => Some(Self::ReadCache),
            "write-log" | "write_log" | "writelog" | "slog" => Some(Self::WriteLog),
            _ => None,
        }
    }

    pub fn is_fast(self) -> bool {
        !matches!(self, Self::CapacityHdd)
    }

    pub fn display_name(self) -> &'static str {
        match self {
            Self::CapacityHdd => "capacity-hdd",
            Self::FastSsd => "fast-ssd",
            Self::ReadCache => "read-cache",
            Self::WriteLog => "write-log",
        }
    }
}

/// Transparent user-data compression codec (`OBR2MET2`).
///
/// Compression runs strictly **before** AEAD encryption (`compress -> encrypt -> parity`),
/// and automatically falls back to raw storage for incompressible blocks (zero bloat).
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
pub enum CompressionCodec {
    #[default]
    None,
    ZstdFast,
    ZstdBalanced,
    ZstdMax,
}

impl CompressionCodec {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "none" | "off" | "disabled" => Some(Self::None),
            "fast" | "zstd-fast" | "zstd_fast" | "lz4" => Some(Self::ZstdFast),
            "zstd" | "balanced" | "zstd-balanced" | "zstd_balanced" | "on" => {
                Some(Self::ZstdBalanced)
            }
            "max" | "zstd-max" | "zstd_max" | "best" => Some(Self::ZstdMax),
            _ => None,
        }
    }

    pub fn zstd_level(self) -> Option<i32> {
        match self {
            Self::None => None,
            Self::ZstdFast => Some(1),
            Self::ZstdBalanced => Some(3),
            Self::ZstdMax => Some(9),
        }
    }

    pub fn display_name(self) -> &'static str {
        match self {
            Self::None => "none",
            Self::ZstdFast => "zstd-fast",
            Self::ZstdBalanced => "zstd-balanced",
            Self::ZstdMax => "zstd-max",
        }
    }
}

/// Point-in-time diff between two snapshots (or between a snapshot and live pool state).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SnapshotDiffReport {
    pub from_snapshot: String,
    pub to_target: String,
    pub added_stripes: Vec<u64>,
    pub modified_stripes: Vec<u64>,
    pub removed_stripes: Vec<u64>,
    pub unchanged_stripes: usize,
    pub estimated_transfer_bytes: u64,
}

/// Result of an atomic O(1) CoW snapshot rollback (`obr snapshot rollback`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SnapshotRollbackReport {
    pub snapshot_name: String,
    pub rolled_back_to_generation: u64,
    pub new_generation: u64,
    pub restored_stripes: usize,
    pub virtual_size: u64,
}

/// Per-disk tier allocation breakdown inside [`TierStatsReport`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DiskTierEntry {
    pub disk_slot: u16,
    pub disk_uuid: String,
    pub tier: DiskTier,
    pub present: bool,
    pub total_chunks: u64,
    pub used_chunks: u64,
    pub free_chunks: u64,
}

/// Pool-wide tiered storage summary (`obr tier status`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TierStatsReport {
    pub disks: Vec<DiskTierEntry>,
    pub fast_tier_stripes: usize,
    pub capacity_tier_stripes: usize,
    pub mixed_tier_stripes: usize,
    pub total_fast_free_chunks: u64,
    pub total_capacity_free_chunks: u64,
}

/// Result of promoting hot stripes to SSD or evicting cold stripes to HDD.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TierMigrationReport {
    pub stripes_moved: usize,
    pub stripes_skipped: usize,
    pub target_tier: DiskTier,
    pub generation: u64,
}

/// Summary of active advanced data services (compression, deduplication, encryption).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DataServicesReport {
    pub compression: CompressionCodec,
    pub dedup_enabled: bool,
    pub dedup_ram_warning: String,
    pub dedup_unique_hashes: usize,
    pub dedup_shared_stripes: usize,
    pub dedup_saved_bytes: u64,
    pub compressed_blocks: usize,
    pub compression_saved_bytes: u64,
    pub encrypted: bool,
    pub encryption_cipher: Option<String>,
}

/// Pool-level AEAD encryption status report (`obr crypto status`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct EncryptionStatusReport {
    pub enabled: bool,
    pub cipher: Option<String>,
    pub kdf_iterations: u32,
    pub key_version: u32,
    pub unlocked: bool,
}

/// Result of automated hot-spare healing across all missing drives (`obr spare auto-heal`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AutoHealReport {
    pub auto_replace_enabled: bool,
    pub missing_disks_found: usize,
    pub spares_available: usize,
    pub replacements: Vec<ReplaceReport>,
    pub remaining_missing_uuids: Vec<String>,
}

/// Result of propagating physical TRIM / hole-punch (`FALLOC_FL_PUNCH_HOLE`) across free chunks.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PhysicalTrimReport {
    pub disks_trimmed: usize,
    pub free_chunks_scanned: u64,
    pub chunks_punched: u64,
    pub bytes_reclaimed: u64,
    pub os_supported: bool,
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
