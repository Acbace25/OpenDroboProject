//! OpenBeyondRAID (`OBR1` & `OBR2`) clean-room Rust storage engine.
//!
//! - [`obr1`]: 100% byte-compatible implementation of Python `OpenBeyondRAID v1` (`OBR1DISK` + `OBR1SB01`/`OBR1SB00`).
//! - [`obr2`]: Next-generation scalable engine with replicated zstd-compressed CoW metadata trees
//!   (no 64 KiB JSON limit) and generalized `GF(2^8)` Cauchy Reed-Solomon (`t = 1..=4` drive failures).
//! - [`parity`]: Hardware-accelerated `CRC32C` + fast `GF(2^8)` RS P+Q and Cauchy RS math.
//! - [`nbd`]: Hardened fixed-newstyle R/W NBD server over any [`BlockPool`].
//! - [`ublk`]: Linux `ublk` io_uring device geometry & command dispatcher.

pub mod block_pool;
pub mod disk;
pub mod error;
pub mod nbd;
pub mod obr1;
pub mod obr2;
pub mod obr2_ops;
pub mod parity;
pub mod ublk;

use std::fs::File;
use std::path::Path;

pub use block_pool::{
    BlockPool, BlockSizeMigrationReport, DetailedScrubReport, EvacuateReport, ExpandPlan,
    ExpandReport, FailureSurvivalPoint, LunIntent, MembershipDiskEntry, MembershipMap,
    MembershipVerifyReport, MigrationReport, Obr2HealthReport, Obr2LunHint, Obr2OpAudit,
    Obr2Profile, Obr2ReadPolicy, Obr2WritePolicy, OptimizePlan, OptimizeProfileReport, PoolFormat,
    PoolHealthState, PoolSummary, ProfileRecommendation, RebalanceReport, RebuildReport,
    RelayoutReport, ReplaceReport, ScenarioPlan, ScrubReport, ShrinkPlan, ShrinkReport,
    SnapshotSummary, VirtualExpandReport, VirtualShrinkReport, WhatIfRemoval,
};
pub use disk::{WriteHook, WriteKind};
pub use error::{ObrError, Result};
pub use obr1::{Obr1OpenOptions, Obr1Pool};
pub use obr2::{
    compare_obr2_profiles, plan_obr2_profile, Obr2DiskStatus, Obr2ExtMeta, Obr2LayoutInfo,
    Obr2OpenOptions, Obr2Pool, Obr2Snapshot,
};
pub use obr2_ops::{migrate_obr1_to_obr2, plan_obr2_scenario, verify_membership_map};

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
