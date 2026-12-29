//! Extended `OBR2` lifecycle, operational health, planner, snapshot, hot-spare, maintenance,
//! membership portability, and `OBR1 -> OBR2` verified migration operations.
//!
//! Built cleanly upon Rico Trevisan's (`@ricotrevisan`) `Obr2Pool` core in [`crate::obr2`].

use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};
use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use uuid::Uuid;

use crate::block_pool::{
    AutoHealReport, BlockPool, BlockSizeMigrationReport, CompressionCodec, DataServicesReport,
    DetailedScrubReport, DiskTier, DiskTierEntry, EncryptionStatusReport, ExpandPlan, ExpandReport,
    FailureSurvivalPoint, LunIntent, MembershipDiskEntry, MembershipMap, MembershipVerifyReport,
    MigrationReport, Obr2HealthReport, Obr2LunHint, Obr2Profile, OptimizePlan,
    OptimizeProfileReport, PhysicalTrimReport, PoolFormat, PoolHealthState, ReplaceReport,
    ScenarioPlan, SnapshotDiffReport, SnapshotRollbackReport, SnapshotSummary,
    TierMigrationReport, TierStatsReport, VirtualExpandReport, WhatIfRemoval,
};
use crate::cache::{ArcCacheStats, WibResilverReport, WriteCachePolicy, WriteIntentBitmap};
use crate::crypto::KeyMaterial;
use crate::datasets::{
    ChecksumAlgo, DatasetCloneReport, DatasetCreateConfig, DatasetSnapshot, DatasetSummary,
    Obr2Dataset, RecursiveSnapshotReport,
};
use crate::disk::{
    calc_usable_chunks, read_exact_file_at, short_id, write_all_file_at, BlockRangeIter,
    LockedMember, WriteKind,
};
use crate::error::{ObrError, Result};
use crate::obr1::{Obr1OpenOptions, Obr1Pool};
use crate::obr2::{
    compare_obr2_profiles, pack_obr2_disk_header, parse_obr2_disk_header, plan_obr2_profile,
    uuid_from_hex, Obr2DiskEntry, Obr2OpenOptions, Obr2Pool, Obr2Snapshot, Obr2StripeMode,
    SlotAllocator, MAX_OBR2_BLOCK_SIZE, MAX_REDUNDANCY, OBR2_DATA_ARENA_OFFSET,
    OBR2_DISK_HEADER_SIZE, OBR2_SB_SLOT_SIZE,
};
use crate::parity::{cauchy_encode, crc32c};
use crate::perf::{IoSchedulerConfig, PoolTelemetrySnapshot};
use crate::policy::{
    evaluate_smart_health, try_probe_smartctl, PolicyTickReport, PoolPolicyConfig,
    SmartFleetReport, SmartVerdict,
};
use crate::replication::{
    receive_snapshot_stream, send_snapshot_stream, ReceiveStreamReport, SendStreamReport,
};
use crate::topology::{VdevGroup, VdevStatusEntry, VdevStatusReport};

fn unix_now() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_secs())
}

fn push_audit_event(events: &mut Vec<String>, msg: String) {
    events.push(msg);
    if events.len() > 32 {
        let drain = events.len() - 32;
        events.drain(..drain);
    }
}

/// Optional cooperative bandwidth limiter for spinning-rust background operations.
struct BandwidthPacer {
    max_bytes_per_sec: u64,
    started: Instant,
    bytes_moved: u64,
}

impl BandwidthPacer {
    fn new(max_mbps: Option<u64>) -> Option<Self> {
        let mbps = max_mbps.filter(|&v| v > 0)?;
        Some(Self {
            max_bytes_per_sec: mbps.saturating_mul(1024 * 1024),
            started: Instant::now(),
            bytes_moved: 0,
        })
    }

    fn account(&mut self, bytes: u64) {
        self.bytes_moved = self.bytes_moved.saturating_add(bytes);
        if self.max_bytes_per_sec == 0 {
            return;
        }
        let target_ms = self
            .bytes_moved
            .saturating_mul(1000)
            .checked_div(self.max_bytes_per_sec)
            .unwrap_or(0);
        let elapsed_ms = self.started.elapsed().as_millis() as u64;
        if target_ms > elapsed_ms {
            std::thread::sleep(Duration::from_millis((target_ms - elapsed_ms).min(250)));
        }
    }
}

fn check_not_paused(pause_flag: Option<&AtomicBool>) -> bool {
    pause_flag.is_some_and(|f| f.load(Ordering::Relaxed))
}

// ---------------------------------------------------------------------------
// 5. Explicit Capacity / Survival / What-If Scenario Planner
// ---------------------------------------------------------------------------

/// Compute a complete capacity, failure-survival, and "What if I remove drive #i?" scenario plan.
pub fn plan_obr2_scenario(
    disk_sizes_bytes: &[u64],
    desired_usable_bytes: Option<u64>,
    max_simultaneous_failures: Option<usize>,
    block_size_override: Option<u32>,
) -> Result<ScenarioPlan> {
    let all_profiles = compare_obr2_profiles(disk_sizes_bytes, block_size_override)?;
    let want_t = max_simultaneous_failures
        .unwrap_or(2)
        .clamp(1, MAX_REDUNDANCY);

    // Choose the highest-efficiency profile that satisfies `max_simultaneous_failures` (and desired_usable if possible).
    let chosen = all_profiles
        .iter()
        .find(|p| {
            p.redundancy >= want_t
                && desired_usable_bytes.map_or(true, |need| p.usable_capacity_bytes >= need)
        })
        .or_else(|| all_profiles.iter().find(|p| p.redundancy >= want_t))
        .unwrap_or_else(|| all_profiles.last().unwrap())
        .clone();

    let bs = u64::from(chosen.recommended_block_size);
    let mut chunk_counts: Vec<u64> = disk_sizes_bytes
        .iter()
        .map(|&sz| sz.saturating_sub(OBR2_DATA_ARENA_OFFSET) / bs)
        .collect();
    chunk_counts.sort_unstable();

    // Worst-case failure survival table: assume the LARGEST `f` drives fail simultaneously!
    let mut survival_table = Vec::new();
    let max_dead = disk_sizes_bytes.len().min(MAX_REDUNDANCY);
    for dead in 1..=max_dead {
        let surviving = disk_sizes_bytes.len().saturating_sub(dead);
        let still_survives_data = dead <= chosen.redundancy;
        let rem_t = chosen.redundancy.saturating_sub(dead);
        // Remaining usable capacity if the pool were rebuilt on the smallest surviving drives at `rem_t`
        let worst_chunks = &chunk_counts[..surviving];
        let worst_usable = if still_survives_data && surviving >= 1 {
            calc_usable_chunks(worst_chunks, rem_t.max(1).min(surviving.saturating_sub(1)))
                .saturating_mul(bs)
        } else {
            0
        };
        survival_table.push(FailureSurvivalPoint {
            dead_drives: dead,
            surviving_drives: surviving,
            worst_case_usable_bytes: worst_usable,
            still_survives_data,
            remaining_fault_tolerance: rem_t,
        });
    }

    // "What if I remove drive #i?" scenarios
    let mut what_if_removals = Vec::with_capacity(disk_sizes_bytes.len());
    for (idx, &sz) in disk_sizes_bytes.iter().enumerate() {
        let rem_chunks: Vec<u64> = disk_sizes_bytes
            .iter()
            .enumerate()
            .filter(|&(j, _)| j != idx)
            .map(|(_, &s)| s.saturating_sub(OBR2_DATA_ARENA_OFFSET) / bs)
            .collect();
        let still_meets = rem_chunks.len() >= chosen.redundancy + 1;
        let rem_usable = if still_meets {
            calc_usable_chunks(&rem_chunks, chosen.redundancy).saturating_mul(bs)
        } else {
            0
        };
        what_if_removals.push(WhatIfRemoval {
            removed_index: idx,
            removed_size_bytes: sz,
            remaining_usable_bytes: rem_usable,
            usable_delta_bytes: chosen.usable_capacity_bytes.saturating_sub(rem_usable),
            still_meets_redundancy: still_meets,
        });
    }

    let meets_desired_usable =
        desired_usable_bytes.map_or(true, |need| chosen.usable_capacity_bytes >= need);
    let meets_max_failures =
        max_simultaneous_failures.map_or(true, |f| chosen.redundancy >= f);

    Ok(ScenarioPlan {
        recommended: chosen,
        all_profiles,
        desired_usable_bytes,
        max_simultaneous_failures,
        meets_desired_usable,
        meets_max_failures,
        survival_table,
        what_if_removals,
    })
}

// ---------------------------------------------------------------------------
// Obr2Pool Extended Operational Methods (Items #1–#4, #6–#14)
// ---------------------------------------------------------------------------

impl Obr2Pool {
    /// Non-destructive dry-run plan for adding 1 or more member drives (`obr expand-plan`).
    pub fn expand_plan<P: AsRef<Path>>(
        &self,
        new_disk_paths: &[P],
        rebalance: bool,
    ) -> Result<ExpandPlan> {
        if new_disk_paths.is_empty() {
            return Err(ObrError::InvalidArgument(
                "At least one new disk path must be specified for expand_plan".into(),
            ));
        }
        let mut adding_sizes = Vec::with_capacity(new_disk_paths.len());
        let mut adding_chunks = Vec::with_capacity(new_disk_paths.len());
        let mut blocking_reason = None;
        let bs = u64::from(self.block_size);

        for p in new_disk_paths {
            let meta = std::fs::metadata(p.as_ref())?;
            let len = meta.len();
            adding_sizes.push(len);
            if len <= OBR2_DATA_ARENA_OFFSET {
                blocking_reason = Some(format!(
                    "New disk '{}' ({len} B) is smaller than OBR2 data arena offset ({OBR2_DATA_ARENA_OFFSET} B)",
                    p.as_ref().display()
                ));
                adding_chunks.push(0);
            } else {
                let tc = (len - OBR2_DATA_ARENA_OFFSET) / bs;
                if tc < 8 {
                    blocking_reason = Some(format!(
                        "New disk '{}' needs at least 8 chunks (has {tc})",
                        p.as_ref().display()
                    ));
                }
                adding_chunks.push(tc);
            }
        }

        let current_primary_counts: Vec<u64> = self
            .disks
            .iter()
            .filter(|(s, _)| !self.ext_meta.spare_slots.contains(s))
            .map(|(_, d)| d.total_chunks)
            .collect();
        let current_usable_bytes =
            calc_usable_chunks(&current_primary_counts, self.redundancy).saturating_mul(bs);
        let mut projected_counts = current_primary_counts.clone();
        projected_counts.extend_from_slice(&adding_chunks);
        let projected_usable_bytes =
            calc_usable_chunks(&projected_counts, self.redundancy).saturating_mul(bs);

        let stripes_to_rebalance = if rebalance { self.stripes.len() } else { 0 };
        let estimated_bytes_to_move = if rebalance {
            self.stripes.values().fold(0u64, |acc, st| {
                acc.saturating_add((st.cols.len() as u64).saturating_mul(bs))
            })
        } else {
            0
        };

        Ok(ExpandPlan {
            feasible: blocking_reason.is_none(),
            blocking_reason,
            adding_disk_sizes: adding_sizes,
            current_disks: self.disks.len(),
            new_disk_count: self.disks.len() + new_disk_paths.len(),
            current_usable_bytes,
            projected_usable_bytes,
            usable_gain_bytes: projected_usable_bytes.saturating_sub(current_usable_bytes),
            stripes_to_rebalance,
            estimated_bytes_to_move,
        })
    }

    /// Atomically add 1+ member disks AND optionally CoW-rebalance stripes across the new capacity
    /// in ONE single generation bump (`obr expand`).
    pub fn expand_disks<P: AsRef<Path>>(
        &mut self,
        new_disk_paths: &[P],
        rebalance: bool,
    ) -> Result<ExpandReport> {
        self.require_writable()?;
        if new_disk_paths.is_empty() {
            return Err(ObrError::InvalidArgument(
                "At least one new disk path must be specified".into(),
            ));
        }

        let previous_disks = self.disks.len();
        let previous_usable_bytes = self.usable_capacity_bytes();
        let pool_uuid_bytes = uuid_from_hex(&self.pool_uuid)?;
        let mut next_slot = match self.disk_table.keys().next_back() {
            None => 0u16,
            Some(&m) => m
                .checked_add(1)
                .ok_or_else(|| ObrError::NoSpace("OBR2 disk slot table exhausted".into()))?,
        };

        let mut seen_new_ids = BTreeSet::new();
        let mut prepared: Vec<(u16, LockedMember, String, u64)> = Vec::new();

        for p in new_disk_paths {
            let (file, id, file_len, canonical) = LockedMember::open_locked(p.as_ref(), false)?;
            if self.identities.contains(&id) || !seen_new_ids.insert(id) {
                return Err(ObrError::InvalidArgument(format!(
                    "Duplicate or already-member disk: {}",
                    canonical.display()
                )));
            }
            if file_len <= OBR2_DATA_ARENA_OFFSET {
                return Err(ObrError::InvalidArgument(format!(
                    "New disk too small for OBR2: {}",
                    canonical.display()
                )));
            }
            let total = (file_len - OBR2_DATA_ARENA_OFFSET) / u64::from(self.block_size);
            if total < 8 {
                return Err(ObrError::InvalidArgument(format!(
                    "New disk needs at least 8 chunks: {}",
                    canonical.display()
                )));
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

            let du_raw = Uuid::new_v4();
            let du_hex = du_raw.simple().to_string();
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

            let member = LockedMember::from_open(
                canonical,
                du_hex.clone(),
                total,
                self.block_size,
                OBR2_DATA_ARENA_OFFSET,
                id,
                file,
                false,
            );
            prepared.push((next_slot, member, du_hex, total));
            next_slot = next_slot
                .checked_add(1)
                .ok_or_else(|| ObrError::NoSpace("OBR2 disk slot table exhausted".into()))?;
        }

        let joining_refs: Vec<(u16, &LockedMember)> =
            prepared.iter().map(|(s, m, _, _)| (*s, m)).collect();
        let mut next_table = self.disk_table.clone();
        for (slot, _, du_hex, total) in &prepared {
            next_table.insert(
                *slot,
                Obr2DiskEntry {
                    disk_slot: *slot,
                    disk_uuid: du_hex.clone(),
                    total_chunks: *total,
                },
            );
        }

        let mut next_stripes = self.stripes.clone();
        let mut rebalanced_stripes = 0usize;
        if rebalance && !self.stripes.is_empty() {
            let mut alloc =
                SlotAllocator::from_pool_with_opts(self, &joining_refs, &BTreeSet::new(), true);
            let ids: Vec<u64> = self.stripes.keys().copied().collect();
            for id in ids {
                let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc_many(
                    &refs,
                    self.redundancy,
                    &mut alloc,
                    &joining_refs,
                )?;
                next_stripes.insert(id, staged);
                rebalanced_stripes += 1;
            }
        }

        let mut next_ext = self.ext_meta.clone();
        next_ext.audit.last_expand_gen = Some(self.generation + 1);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: expanded pool +{} disk(s) ({} -> {}), rebalanced {} stripe(s)",
                self.generation + 1,
                prepared.len(),
                previous_disks,
                previous_disks + prepared.len(),
                rebalanced_stripes
            ),
        );

        self.commit_generation_full(
            self.generation + 1,
            next_stripes,
            self.redundancy,
            next_table,
            &joining_refs,
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;

        let mut added_disk_uuids = Vec::with_capacity(prepared.len());
        for (slot, member, du_hex, _) in prepared {
            self.identities.insert(member.identity);
            self.uuid_to_slot.insert(du_hex.clone(), slot);
            self.disks.insert(slot, member);
            added_disk_uuids.push(du_hex);
        }

        Ok(ExpandReport {
            added_disk_uuids,
            previous_disks,
            new_disk_count: self.disks.len(),
            rebalanced_stripes,
            previous_usable_bytes,
            new_usable_bytes: self.usable_capacity_bytes(),
            generation: self.generation,
        })
    }

    /// Atomically grow the thin-provisioned virtual LUN size (`obr expand-virtual`).
    pub fn expand_virtual_size(&mut self, new_virtual_size: u64) -> Result<VirtualExpandReport> {
        self.require_writable()?;
        let bs = u64::from(self.block_size);
        if new_virtual_size < bs || (new_virtual_size % bs) != 0 {
            return Err(ObrError::InvalidArgument(format!(
                "new_virtual_size ({new_virtual_size}) must be a non-zero multiple of block_size ({bs})"
            )));
        }
        if new_virtual_size < self.virtual_size {
            return Err(ObrError::InvalidArgument(format!(
                "new_virtual_size ({new_virtual_size}) is smaller than current virtual_size ({}); use shrink_virtual_size instead",
                self.virtual_size
            )));
        }
        let previous_virtual_size = self.virtual_size;
        if new_virtual_size != previous_virtual_size {
            let mut next_ext = self.ext_meta.clone();
            next_ext.audit.last_expand_gen = Some(self.generation + 1);
            push_audit_event(
                &mut next_ext.audit.recent_events,
                format!(
                    "gen {}: expanded virtual LUN {} -> {} B",
                    self.generation + 1,
                    previous_virtual_size,
                    new_virtual_size
                ),
            );
            self.commit_generation_full(
                self.generation + 1,
                self.stripes.clone(),
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                Some(new_virtual_size),
                Some(next_ext),
                None,
                false,
            )?;
        }
        Ok(VirtualExpandReport {
            previous_virtual_size,
            new_virtual_size: self.virtual_size,
            generation: self.generation,
        })
    }

    // -----------------------------------------------------------------------
    // 2. Online Profile Migration With Constraints & Pinning
    // -----------------------------------------------------------------------

    /// Pin (or unpin) a storage profile in `OBR2SB01` so auto-relayout never overrides admin intent.
    pub fn pin_profile(&mut self, profile: Option<Obr2Profile>) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: pinned profile -> {:?}", self.generation + 1, profile),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            Some((self.frozen, profile, self.verify_reads)),
            false,
        )
    }

    /// Non-destructive dry-run plan before running `optimize_for_profile_opts`.
    pub fn optimize_plan(&self, profile: Obr2Profile) -> Result<OptimizePlan> {
        let bs = u64::from(self.block_size);
        let primary_sizes: Vec<u64> = self
            .disks
            .iter()
            .filter(|(s, _)| !self.ext_meta.spare_slots.contains(s))
            .map(|(_, d)| OBR2_DATA_ARENA_OFFSET.saturating_add(d.total_chunks.saturating_mul(bs)))
            .collect();
        let rec = plan_obr2_profile(&primary_sizes, profile, Some(self.block_size))?;
        let pinned_conflict = self
            .pinned_profile
            .is_some_and(|pinned| pinned != profile);

        let mut blocking_reason = None;
        let max_k = self
            .wide_stripes
            .values()
            .copied()
            .max()
            .map(usize::from)
            .unwrap_or(1);
        let max_supported_t = primary_sizes.len().saturating_sub(max_k).min(MAX_REDUNDANCY);
        if rec.redundancy > max_supported_t {
            blocking_reason = Some(format!(
                "Profile {:?} requests redundancy={} on {} primary disks, but wide stripe width k={max_k} caps redundancy at {max_supported_t}",
                profile,
                rec.redundancy,
                primary_sizes.len()
            ));
        }

        let mut stripes_to_migrate = 0usize;
        let mut bytes_to_move = 0u64;
        let mut dry_alloc = SlotAllocator::from_pool(self, None);
        if blocking_reason.is_none() {
            for (&id, st) in &self.stripes {
                if st.t as usize == rec.redundancy && self.redundancy == rec.redundancy {
                    // Rebalance pass still moves existing stripes once
                    stripes_to_migrate += 1;
                } else if st.t as usize != rec.redundancy {
                    stripes_to_migrate += 1;
                }
                let cols_needed = if st.k == 1 {
                    rec.redundancy + 1
                } else {
                    usize::from(st.k) + rec.redundancy
                };
                bytes_to_move = bytes_to_move.saturating_add((cols_needed as u64).saturating_mul(bs));
                if let Err(e) = dry_alloc.allocate(cols_needed) {
                    blocking_reason = Some(format!(
                        "Insufficient free chunks to migrate stripe {id} to {:?} (t={}): {e}",
                        profile, rec.redundancy
                    ));
                    break;
                }
            }
        }
        if blocking_reason.is_none() {
            let rep_factor = primary_sizes.len().min(rec.redundancy + 1).max(1);
            let meta_chunks = self.page_replicas.len().max(1) + self.manifest_chunk_count().max(1);
            for _ in 0..meta_chunks {
                if let Err(e) = dry_alloc.allocate(rep_factor) {
                    blocking_reason = Some(format!(
                        "Insufficient free chunks for CoW metadata commit during profile migration: {e}"
                    ));
                    break;
                }
            }
        }

        // Conservative 100 MB/s baseline ETA estimate (in ms, >= 1 ms when moving bytes)
        let estimated_eta_ms = if bytes_to_move == 0 {
            0
        } else {
            ((bytes_to_move.saturating_mul(1000)) / (100 * 1024 * 1024)).max(1)
        };
        let generation_delta = if stripes_to_migrate > 0 || self.redundancy != rec.redundancy {
            1
        } else {
            0
        };

        Ok(OptimizePlan {
            feasible: blocking_reason.is_none(),
            blocking_reason,
            profile,
            pinned_profile: self.pinned_profile,
            pinned_conflict,
            current_redundancy: self.redundancy,
            target_redundancy: rec.redundancy,
            stripes_to_migrate,
            bytes_to_move,
            estimated_eta_ms,
            generation_delta,
            current_usable_bytes: self.usable_capacity_bytes(),
            projected_usable_bytes: rec.usable_capacity_bytes,
        })
    }

    /// Constrained online profile migration with pinned-profile check, free-chunk preflight,
    /// optional bandwidth throttling (`max_bandwidth_mbps`), and cooperative pause/cancel flag.
    pub fn optimize_for_profile_opts(
        &mut self,
        profile: Obr2Profile,
        force: bool,
        max_bandwidth_mbps: Option<u64>,
        pause_flag: Option<&AtomicBool>,
    ) -> Result<OptimizeProfileReport> {
        self.require_writable()?;
        let plan = self.optimize_plan(profile)?;
        if plan.pinned_conflict && !force {
            return Err(ObrError::PolicyBlocked(format!(
                "Pool profile is pinned to {:?}; refusing override to {:?} (pass force=true / --force or unpin first)",
                plan.pinned_profile.unwrap(),
                profile
            )));
        }
        if !plan.feasible {
            return Err(ObrError::NoSpace(
                plan.blocking_reason
                    .unwrap_or_else(|| "Profile optimization is not feasible".into()),
            ));
        }

        let previous_redundancy = self.redundancy;
        let target_t = plan.target_redundancy;
        let mut pacer = BandwidthPacer::new(max_bandwidth_mbps);
        let bs = u64::from(self.block_size);

        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let mut migrated = 0usize;
        let mut rebalanced = 0usize;

        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for id in ids {
            if check_not_paused(pause_flag) {
                return Err(ObrError::PolicyBlocked(
                    "Profile optimization paused/cancelled before commit; pool left cleanly at previous generation".into(),
                ));
            }
            let same_t = self.stripes[&id].t as usize == target_t;
            let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc(&refs, target_t, &mut alloc)?;
            if let Some(ref mut p) = pacer {
                p.account((staged.cols.len() as u64).saturating_mul(bs));
            }
            next_stripes.insert(id, staged);
            if same_t {
                rebalanced += 1;
            } else {
                migrated += 1;
            }
        }

        if migrated > 0 || rebalanced > 0 || self.redundancy != target_t {
            let mut next_ext = self.ext_meta.clone();
            next_ext.audit.last_optimize_gen = Some(self.generation + 1);
            push_audit_event(
                &mut next_ext.audit.recent_events,
                format!(
                    "gen {}: optimized profile -> {:?} (t={} -> {}, migrated={}, rebalanced={})",
                    self.generation + 1,
                    profile,
                    previous_redundancy,
                    target_t,
                    migrated,
                    rebalanced
                ),
            );
            let next_pinned = if force && plan.pinned_conflict {
                Some(profile)
            } else {
                self.pinned_profile
            };
            self.commit_generation_full(
                self.generation + 1,
                next_stripes,
                target_t,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                None,
                Some(next_ext),
                Some((self.frozen, next_pinned, self.verify_reads)),
                false,
            )?;
        }

        Ok(OptimizeProfileReport {
            profile,
            previous_redundancy,
            new_redundancy: self.redundancy,
            stripes_migrated: migrated,
            rebalanced_stripes: rebalanced,
            usable_capacity_bytes: self.usable_capacity_bytes(),
            generation: self.generation,
        })
    }

    // -----------------------------------------------------------------------
    // 3. First-Class Failed / Retiring Drive Replacement (`obr replace`)
    // -----------------------------------------------------------------------

    /// Replace a failed, missing, or aging member disk (`old_uuid`) with a fresh disk (`new_disk_path`),
    /// rebuilding ONLY the stripes (+ snapshot stripes) that lived on `old_uuid` in ONE atomic CoW gen!
    pub fn replace_disk<P: AsRef<Path>>(
        &mut self,
        old_uuid: &str,
        new_disk_path: P,
        max_bandwidth_mbps: Option<u64>,
        pause_flag: Option<&AtomicBool>,
    ) -> Result<ReplaceReport> {
        self.require_writable()?;
        let Some(&old_slot) = self.uuid_to_slot.get(old_uuid) else {
            return Err(ObrError::InvalidArgument(format!(
                "Old disk UUID '{old_uuid}' is not a member of this OBR2 pool"
            )));
        };

        let (file, id, file_len, canonical) = LockedMember::open_locked(new_disk_path.as_ref(), false)?;
        if self.identities.contains(&id) {
            return Err(ObrError::InvalidArgument(format!(
                "Replacement disk '{}' is already a member of this pool",
                canonical.display()
            )));
        }
        let bs = u64::from(self.block_size);
        if file_len <= OBR2_DATA_ARENA_OFFSET {
            return Err(ObrError::InvalidArgument("Replacement disk too small for OBR2".into()));
        }
        let total = (file_len - OBR2_DATA_ARENA_OFFSET) / bs;
        if total < 8 {
            return Err(ObrError::InvalidArgument(
                "Replacement disk needs at least 8 chunks".into(),
            ));
        }

        let new_slot = match self.disk_table.keys().next_back() {
            None => 0,
            Some(&m) => m
                .checked_add(1)
                .ok_or_else(|| ObrError::NoSpace("OBR2 disk slot table exhausted".into()))?,
        };
        let du_raw = Uuid::new_v4();
        let new_uuid = du_raw.simple().to_string();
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

        let new_member = LockedMember::from_open(
            canonical,
            new_uuid.clone(),
            total,
            self.block_size,
            OBR2_DATA_ARENA_OFFSET,
            id,
            file,
            false,
        );

        let mut excluded = BTreeSet::new();
        excluded.insert(old_slot);
        let joining_refs = [(new_slot, &new_member)];
        let mut alloc = SlotAllocator::from_pool_with_opts(self, &joining_refs, &excluded, true);
        let mut pacer = BandwidthPacer::new(max_bandwidth_mbps);

        let mut next_stripes = self.stripes.clone();
        let mut stripes_rebuilt = 0usize;
        let mut stripes_untouched = 0usize;
        let mut bytes_rebuilt = 0u64;

        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        let vulnerable_before = ids
            .iter()
            .filter(|id| {
                self.stripes[id]
                    .cols
                    .iter()
                    .any(|c| c.disk_slot == old_slot || !self.disks.contains_key(&c.disk_slot))
            })
            .count();

        for id in ids {
            if check_not_paused(pause_flag) {
                return Err(ObrError::PolicyBlocked(
                    "Disk replacement paused/cancelled before commit; pool untouched".into(),
                ));
            }
            let touches_old = self.stripes[&id]
                .cols
                .iter()
                .any(|c| c.disk_slot == old_slot);
            if !touches_old {
                stripes_untouched += 1;
                continue;
            }
            let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc_many(
                &refs,
                self.redundancy,
                &mut alloc,
                &joining_refs,
            )?;
            let moved_b = (staged.cols.len() as u64).saturating_mul(bs);
            bytes_rebuilt = bytes_rebuilt.saturating_add(moved_b);
            if let Some(ref mut p) = pacer {
                p.account(moved_b);
            }
            next_stripes.insert(id, staged);
            stripes_rebuilt += 1;
        }

        // Also rebuild any CoW snapshot, dataset, and dataset-snapshot stripes that lived on `old_slot`!
        let mut next_ext = self.ext_meta.clone();
        next_ext.spare_slots.remove(&old_slot);
        next_ext.disk_tiers.remove(&old_slot);
        for vg in next_ext.vdev_groups.values_mut() {
            for s in &mut vg.disk_slots {
                if *s == old_slot {
                    *s = new_slot;
                }
            }
        }
        for snap in next_ext.snapshots.values_mut() {
            let sids: Vec<u64> = snap.stripes.keys().copied().collect();
            for sid in sids {
                if !snap.stripes[&sid].cols.iter().any(|c| c.disk_slot == old_slot) {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &snap.stripes[&sid])?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc_many(
                    &refs,
                    self.redundancy,
                    &mut alloc,
                    &joining_refs,
                )?;
                snap.stripes.insert(sid, staged);
                stripes_rebuilt += 1;
            }
        }
        let ds_names: Vec<String> = next_ext.datasets.keys().cloned().collect();
        for ds_name in ds_names {
            let ds_red = next_ext.datasets[&ds_name].redundancy;
            let ds_ids: Vec<u64> = next_ext.datasets[&ds_name].stripes.keys().copied().collect();
            for sid in ds_ids {
                let entry = next_ext.datasets[&ds_name].stripes[&sid].clone();
                if !entry.cols.iter().any(|c| c.disk_slot == old_slot) {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc_many(
                    &refs,
                    ds_red,
                    &mut alloc,
                    &joining_refs,
                )?;
                bytes_rebuilt = bytes_rebuilt.saturating_add((staged.cols.len() as u64).saturating_mul(bs));
                next_ext.datasets.get_mut(&ds_name).unwrap().stripes.insert(sid, staged);
                stripes_rebuilt += 1;
            }
            let s_names: Vec<String> = next_ext.datasets[&ds_name].snapshots.keys().cloned().collect();
            for sname in s_names {
                let sids: Vec<u64> = next_ext.datasets[&ds_name].snapshots[&sname].stripes.keys().copied().collect();
                for sid in sids {
                    let entry = next_ext.datasets[&ds_name].snapshots[&sname].stripes[&sid].clone();
                    if !entry.cols.iter().any(|c| c.disk_slot == old_slot) {
                        continue;
                    }
                    let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                    let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                    let staged = self.stage_stripe_with_alloc_many(
                        &refs,
                        ds_red,
                        &mut alloc,
                        &joining_refs,
                    )?;
                    bytes_rebuilt = bytes_rebuilt.saturating_add((staged.cols.len() as u64).saturating_mul(bs));
                    next_ext.datasets.get_mut(&ds_name).unwrap().snapshots.get_mut(&sname).unwrap().stripes.insert(sid, staged);
                    stripes_rebuilt += 1;
                }
            }
        }

        let mut next_table = self.disk_table.clone();
        next_table.remove(&old_slot);
        next_table.insert(
            new_slot,
            Obr2DiskEntry {
                disk_slot: new_slot,
                disk_uuid: new_uuid.clone(),
                total_chunks: total,
            },
        );

        next_ext.audit.last_replace_gen = Some(self.generation + 1);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: replaced disk {} -> {} ({} stripes rebuilt)",
                self.generation + 1,
                short_id(old_uuid, 8),
                short_id(&new_uuid, 8),
                stripes_rebuilt
            ),
        );

        self.commit_generation_full(
            self.generation + 1,
            next_stripes,
            self.redundancy,
            next_table,
            &joining_refs,
            &excluded,
            None,
            Some(next_ext),
            None,
            false,
        )?;

        if let Some(removed) = self.disks.remove(&old_slot) {
            self.identities.remove(&removed.identity);
        }
        self.uuid_to_slot.remove(old_uuid);
        self.identities.insert(new_member.identity);
        self.uuid_to_slot.insert(new_uuid.clone(), new_slot);
        self.disks.insert(new_slot, new_member);

        let vulnerable_after = self
            .stripes
            .values()
            .filter(|st| st.cols.iter().any(|c| !self.disks.contains_key(&c.disk_slot)))
            .count();

        Ok(ReplaceReport {
            old_disk_uuid: old_uuid.to_string(),
            new_disk_uuid: new_uuid,
            stripes_rebuilt,
            stripes_untouched,
            bytes_rebuilt,
            vulnerable_stripes_before: vulnerable_before,
            vulnerable_stripes_after: vulnerable_after,
            percent_complete: 100,
            remaining_disks: self.disks.len(),
            generation: self.generation,
        })
    }

    // -----------------------------------------------------------------------
    // 4. Product-Grade Integrity & Bit-Rot Attribution Scrub (`obr scrub`)
    // -----------------------------------------------------------------------

    /// Full or partial CRC32C scrub with exact per-disk bad-chunk attribution, unrecoverable block
    /// counting, optional bandwidth throttling, cooperative pause/cancel, and persistent audit!
    pub fn scrub_detailed(
        &mut self,
        repair: bool,
        start_stripe: Option<u64>,
        max_stripes: Option<usize>,
        max_bandwidth_mbps: Option<u64>,
        pause_flag: Option<&AtomicBool>,
    ) -> Result<DetailedScrubReport> {
        if repair {
            self.require_writable()?;
        }
        let mut rep = DetailedScrubReport {
            rate_limited: max_bandwidth_mbps.is_some_and(|v| v > 0),
            generation: self.generation,
            ..DetailedScrubReport::default()
        };
        let mut pacer = BandwidthPacer::new(max_bandwidth_mbps);
        let bs = u64::from(self.block_size);

        let record_bad = |disk_table: &BTreeMap<u16, Obr2DiskEntry>,
                          map: &mut BTreeMap<String, usize>,
                          slot: u16| {
            let key = disk_table
                .get(&slot)
                .map(|e| e.disk_uuid.clone())
                .unwrap_or_else(|| format!("slot-{slot}"));
            *map.entry(key).or_insert(0) += 1;
        };

        // 1. Verify metadata manifest segments & pages
        let mut meta_issues = 0usize;
        let target_reps = self
            .disks
            .keys()
            .filter(|s| !self.ext_meta.spare_slots.contains(s))
            .count()
            .min(self.redundancy + 1)
            .max(1);
        for reps in self.all_meta_replica_sets()
        {
            let mut healthy = 0usize;
            for r in reps {
                rep.chunks_checked += 1;
                let Some(disk) = self.disks.get(&r.disk_slot) else {
                    rep.missing_cols += 1;
                    meta_issues += 1;
                    continue;
                };
                match disk.read_chunk(r.chunk) {
                    Err(_) => {
                        rep.read_errors += 1;
                        record_bad(&self.disk_table, &mut rep.per_disk_bad_chunks, r.disk_slot);
                        meta_issues += 1;
                    }
                    Ok(raw) if crc32c(&raw) != r.crc => {
                        rep.bitrot_detected += 1;
                        record_bad(&self.disk_table, &mut rep.per_disk_bad_chunks, r.disk_slot);
                        meta_issues += 1;
                    }
                    Ok(_) => healthy += 1,
                }
            }
            if healthy < target_reps {
                meta_issues = meta_issues.max(target_reps - healthy);
            }
        }

        // 2. Verify data + parity chunks across the requested stripe window
        let mut ids: Vec<u64> = self
            .stripes
            .keys()
            .copied()
            .filter(|&id| start_stripe.map_or(true, |s| id >= s))
            .collect();
        if let Some(lim) = max_stripes {
            ids.truncate(lim);
        }

        for id in ids {
            if check_not_paused(pause_flag) {
                rep.cancelled = true;
                break;
            }
            rep.stripes_checked += 1;
            let entry = self.stripes[&id].clone();
            let mut corrupt = Vec::new();
            for col in &entry.cols {
                rep.chunks_checked += 1;
                if let Some(ref mut p) = pacer {
                    p.account(bs);
                }
                let Some(disk) = self.disks.get(&col.disk_slot) else {
                    rep.missing_cols += 1;
                    continue;
                };
                match disk.read_chunk(col.chunk) {
                    Err(_) => {
                        rep.read_errors += 1;
                        record_bad(&self.disk_table, &mut rep.per_disk_bad_chunks, col.disk_slot);
                        corrupt.push(col.clone());
                    }
                    Ok(raw) if crc32c(&raw) != col.crc => {
                        rep.bitrot_detected += 1;
                        record_bad(&self.disk_table, &mut rep.per_disk_bad_chunks, col.disk_slot);
                        corrupt.push(col.clone());
                    }
                    Ok(_) => {}
                }
            }
            if !corrupt.is_empty() {
                match self.read_stripe_raw_entry(id, &entry) {
                    Err(_) => {
                        rep.unrecoverable_stripes += 1;
                    }
                    Ok((data_blocks, _)) if repair => {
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
                                rep.unrecoverable_stripes += 1;
                                continue;
                            }
                            self.write_chunk_checked(
                                WriteKind::Chunk,
                                col.disk_slot,
                                col.chunk,
                                good,
                                None,
                            )?;
                            rep.silent_corrections += 1;
                        }
                    }
                    Ok(_) => {}
                }
            }
        }

        // 2b. Verify & auto-heal every dataset's live stripes too!
        if !rep.cancelled {
            let ds_names: Vec<String> = self.ext_meta.datasets.keys().cloned().collect();
            'ds_scrub: for ds_name in ds_names {
                let ds_entries: Vec<(u64, crate::obr2::Obr2Stripe)> = self.ext_meta.datasets[&ds_name]
                    .stripes
                    .iter()
                    .map(|(&id, e)| (id, e.clone()))
                    .collect();
                for (id, entry) in ds_entries {
                    if check_not_paused(pause_flag) {
                        rep.cancelled = true;
                        break 'ds_scrub;
                    }
                    rep.stripes_checked += 1;
                    let mut corrupt = Vec::new();
                    for col in &entry.cols {
                        rep.chunks_checked += 1;
                        if let Some(ref mut p) = pacer {
                            p.account(bs);
                        }
                        let Some(disk) = self.disks.get(&col.disk_slot) else {
                            rep.missing_cols += 1;
                            continue;
                        };
                        match disk.read_chunk(col.chunk) {
                            Err(_) => {
                                rep.read_errors += 1;
                                record_bad(&self.disk_table, &mut rep.per_disk_bad_chunks, col.disk_slot);
                                corrupt.push(col.clone());
                            }
                            Ok(raw) if crc32c(&raw) != col.crc => {
                                rep.bitrot_detected += 1;
                                record_bad(&self.disk_table, &mut rep.per_disk_bad_chunks, col.disk_slot);
                                corrupt.push(col.clone());
                            }
                            Ok(_) => {}
                        }
                    }
                    if !corrupt.is_empty() {
                        match self.read_stripe_raw_entry(id, &entry) {
                            Err(_) => {
                                rep.unrecoverable_stripes += 1;
                            }
                            Ok((data_blocks, _)) if repair => {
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
                                        rep.unrecoverable_stripes += 1;
                                        continue;
                                    }
                                    self.write_chunk_checked(
                                        WriteKind::Chunk,
                                        col.disk_slot,
                                        col.chunk,
                                        good,
                                        None,
                                    )?;
                                    rep.silent_corrections += 1;
                                }
                            }
                            Ok(_) => {}
                        }
                    }
                }
            }
        }

        if repair && !rep.cancelled {
            let mut next_ext = self.ext_meta.clone();
            next_ext.audit.last_scrub_gen = Some(self.generation + 1);
            next_ext.audit.last_scrub_bitrot = rep.bitrot_detected;
            next_ext.audit.last_scrub_healed = rep.silent_corrections + meta_issues;
            next_ext.audit.last_scrub_unrecoverable = rep.unrecoverable_stripes;
            push_audit_event(
                &mut next_ext.audit.recent_events,
                format!(
                    "gen {}: scrub checked {} stripes ({} bit-rot, {} healed, {} unrecoverable)",
                    self.generation + 1,
                    rep.stripes_checked,
                    rep.bitrot_detected,
                    rep.silent_corrections + meta_issues,
                    rep.unrecoverable_stripes
                ),
            );
            self.commit_generation_full(
                self.generation + 1,
                self.stripes.clone(),
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                None,
                Some(next_ext),
                None,
                false,
            )?;
            rep.silent_corrections += meta_issues;
            rep.generation = self.generation;
        }
        Ok(rep)
    }

    // -----------------------------------------------------------------------
    // 6. Hot-Spare / Standby Policy (`obr spare`)
    // -----------------------------------------------------------------------

    /// Mark or unmark a present disk as a hot-spare (standby drives hold ZERO primary data).
    ///
    /// When marking a disk as a hot-spare, any existing primary data/metadata on it is
    /// automatically CoW-evacuated onto remaining primary drives first!
    pub fn set_hot_spare(&mut self, disk_uuid: &str, is_spare: bool) -> Result<()> {
        self.require_writable()?;
        let Some(&slot) = self.uuid_to_slot.get(disk_uuid) else {
            return Err(ObrError::InvalidArgument(format!(
                "Disk UUID '{disk_uuid}' is not a member of this OBR2 pool"
            )));
        };
        if !self.disks.contains_key(&slot) {
            return Err(ObrError::InvalidArgument(format!(
                "Disk {} is not present; cannot change hot-spare state",
                short_id(disk_uuid, 8)
            )));
        }

        let mut next_ext = self.ext_meta.clone();
        let mut next_stripes = self.stripes.clone();
        if is_spare {
            if next_ext.spare_slots.contains(&slot) {
                return Ok(());
            }
            let remaining_primary = self
                .disks
                .keys()
                .filter(|&&s| s != slot && !next_ext.spare_slots.contains(&s))
                .count();
            if remaining_primary < self.redundancy + 1 {
                return Err(ObrError::NoSpace(format!(
                    "Cannot mark {} as hot-spare: redundancy={} needs at least {} primary disks (would leave {remaining_primary})",
                    short_id(disk_uuid, 8),
                    self.redundancy,
                    self.redundancy + 1
                )));
            }
            let mut excl = next_ext.spare_slots.clone();
            excl.insert(slot);
            let mut alloc = SlotAllocator::from_pool_with_opts(self, &[], &excl, false);
            let ids: Vec<u64> = self.stripes.keys().copied().collect();
            for id in ids {
                if !self.stripes[&id].cols.iter().any(|c| c.disk_slot == slot) {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
                next_stripes.insert(id, staged);
            }
            // Evacuate snapshots, datasets, and dataset-snapshots off the new hot-spare too!
            for snap in next_ext.snapshots.values_mut() {
                let sids: Vec<u64> = snap.stripes.keys().copied().collect();
                for sid in sids {
                    if !snap.stripes[&sid].cols.iter().any(|c| c.disk_slot == slot) {
                        continue;
                    }
                    let (blocks, _) = self.read_stripe_raw_entry(sid, &snap.stripes[&sid])?;
                    let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                    let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
                    snap.stripes.insert(sid, staged);
                }
            }
            let ds_names: Vec<String> = next_ext.datasets.keys().cloned().collect();
            for ds_name in ds_names {
                let ds_red = next_ext.datasets[&ds_name].redundancy;
                let ds_ids: Vec<u64> = next_ext.datasets[&ds_name].stripes.keys().copied().collect();
                for sid in ds_ids {
                    let entry = next_ext.datasets[&ds_name].stripes[&sid].clone();
                    if !entry.cols.iter().any(|c| c.disk_slot == slot) {
                        continue;
                    }
                    let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                    let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                    let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                    next_ext.datasets.get_mut(&ds_name).unwrap().stripes.insert(sid, staged);
                }
                let s_names: Vec<String> = next_ext.datasets[&ds_name].snapshots.keys().cloned().collect();
                for sname in s_names {
                    let sids: Vec<u64> = next_ext.datasets[&ds_name].snapshots[&sname].stripes.keys().copied().collect();
                    for sid in sids {
                        let entry = next_ext.datasets[&ds_name].snapshots[&sname].stripes[&sid].clone();
                        if !entry.cols.iter().any(|c| c.disk_slot == slot) {
                            continue;
                        }
                        let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                        let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                        let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                        next_ext.datasets.get_mut(&ds_name).unwrap().snapshots.get_mut(&sname).unwrap().stripes.insert(sid, staged);
                    }
                }
            }
            next_ext.spare_slots.insert(slot);
        } else {
            next_ext.spare_slots.remove(&slot);
        }

        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: disk {} hot-spare={is_spare}",
                self.generation + 1,
                short_id(disk_uuid, 8)
            ),
        );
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
        )
    }

    /// Configure standby auto-replace policy and partial-spare reserved free-chunk headroom.
    pub fn set_spare_policy(
        &mut self,
        auto_replace_spare: bool,
        reserved_free_chunks: u64,
    ) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.auto_replace_spare = auto_replace_spare;
        next_ext.reserved_free_chunks = reserved_free_chunks;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: spare policy auto_replace={auto_replace_spare}, reserved_free_chunks={reserved_free_chunks}",
                self.generation + 1
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    /// Promote the largest healthy hot-spare to replace a failed/missing disk (`failed_uuid`) in ONE CoW gen!
    pub fn activate_hot_spare(&mut self, failed_uuid: &str) -> Result<ReplaceReport> {
        self.require_writable()?;
        let Some(&old_slot) = self.uuid_to_slot.get(failed_uuid) else {
            return Err(ObrError::InvalidArgument(format!(
                "Failed disk UUID '{failed_uuid}' is not in this pool"
            )));
        };
        // Pick the largest healthy standby hot-spare!
        let Some((spare_slot, spare_uuid)) = self
            .ext_meta
            .spare_slots
            .iter()
            .filter_map(|&s| self.disks.get(&s).map(|d| (d.total_chunks, s, d.disk_uuid.clone())))
            .max_by_key(|(tc, _, _)| *tc)
            .map(|(_, s, u)| (s, u))
        else {
            return Err(ObrError::NoSpace(
                "No healthy standby hot-spare disk is available in this OBR2 pool".into(),
            ));
        };

        let mut excluded = BTreeSet::new();
        excluded.insert(old_slot);
        // Allow allocating onto `spare_slot` while keeping any OTHER spares excluded!
        let mut alloc_excl = self.ext_meta.spare_slots.clone();
        alloc_excl.remove(&spare_slot);
        alloc_excl.insert(old_slot);
        let mut alloc = SlotAllocator::from_pool_with_opts(self, &[], &alloc_excl, false);

        let bs = u64::from(self.block_size);
        let mut next_stripes = self.stripes.clone();
        let mut stripes_rebuilt = 0usize;
        let mut stripes_untouched = 0usize;
        let mut bytes_rebuilt = 0u64;
        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        let vulnerable_before = ids
            .iter()
            .filter(|id| {
                self.stripes[id]
                    .cols
                    .iter()
                    .any(|c| c.disk_slot == old_slot || !self.disks.contains_key(&c.disk_slot))
            })
            .count();

        for id in ids {
            if !self.stripes[&id].cols.iter().any(|c| c.disk_slot == old_slot) {
                stripes_untouched += 1;
                continue;
            }
            let (blocks, _) = self.read_stripe_raw_entry(id, &self.stripes[&id])?;
            let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
            let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
            bytes_rebuilt = bytes_rebuilt.saturating_add((staged.cols.len() as u64).saturating_mul(bs));
            next_stripes.insert(id, staged);
            stripes_rebuilt += 1;
        }

        let mut next_ext = self.ext_meta.clone();
        next_ext.spare_slots.remove(&spare_slot);
        next_ext.spare_slots.remove(&old_slot);
        next_ext.disk_tiers.remove(&old_slot);
        for vg in next_ext.vdev_groups.values_mut() {
            for s in &mut vg.disk_slots {
                if *s == old_slot {
                    *s = spare_slot;
                }
            }
        }
        for snap in next_ext.snapshots.values_mut() {
            let sids: Vec<u64> = snap.stripes.keys().copied().collect();
            for sid in sids {
                if !snap.stripes[&sid].cols.iter().any(|c| c.disk_slot == old_slot) {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &snap.stripes[&sid])?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
                snap.stripes.insert(sid, staged);
                stripes_rebuilt += 1;
            }
        }
        let ds_names: Vec<String> = next_ext.datasets.keys().cloned().collect();
        for ds_name in ds_names {
            let ds_red = next_ext.datasets[&ds_name].redundancy;
            let ds_ids: Vec<u64> = next_ext.datasets[&ds_name].stripes.keys().copied().collect();
            for sid in ds_ids {
                let entry = next_ext.datasets[&ds_name].stripes[&sid].clone();
                if !entry.cols.iter().any(|c| c.disk_slot == old_slot) {
                    continue;
                }
                let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                bytes_rebuilt = bytes_rebuilt.saturating_add((staged.cols.len() as u64).saturating_mul(bs));
                next_ext.datasets.get_mut(&ds_name).unwrap().stripes.insert(sid, staged);
                stripes_rebuilt += 1;
            }
            let s_names: Vec<String> = next_ext.datasets[&ds_name].snapshots.keys().cloned().collect();
            for sname in s_names {
                let sids: Vec<u64> = next_ext.datasets[&ds_name].snapshots[&sname].stripes.keys().copied().collect();
                for sid in sids {
                    let entry = next_ext.datasets[&ds_name].snapshots[&sname].stripes[&sid].clone();
                    if !entry.cols.iter().any(|c| c.disk_slot == old_slot) {
                        continue;
                    }
                    let (blocks, _) = self.read_stripe_raw_entry(sid, &entry)?;
                    let refs: Vec<&[u8]> = blocks.iter().map(|b| b.as_slice()).collect();
                    let staged = self.stage_stripe_with_alloc(&refs, ds_red, &mut alloc)?;
                    bytes_rebuilt = bytes_rebuilt.saturating_add((staged.cols.len() as u64).saturating_mul(bs));
                    next_ext.datasets.get_mut(&ds_name).unwrap().snapshots.get_mut(&sname).unwrap().stripes.insert(sid, staged);
                    stripes_rebuilt += 1;
                }
            }
        }
        let mut next_table = self.disk_table.clone();
        next_table.remove(&old_slot);
        next_ext.audit.last_replace_gen = Some(self.generation + 1);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: promoted hot-spare {} replacing {} ({} stripes rebuilt)",
                self.generation + 1,
                short_id(&spare_uuid, 8),
                short_id(failed_uuid, 8),
                stripes_rebuilt
            ),
        );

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
        if let Some(removed) = self.disks.remove(&old_slot) {
            self.identities.remove(&removed.identity);
        }
        self.uuid_to_slot.remove(failed_uuid);

        let vulnerable_after = self
            .stripes
            .values()
            .filter(|st| st.cols.iter().any(|c| !self.disks.contains_key(&c.disk_slot)))
            .count();

        Ok(ReplaceReport {
            old_disk_uuid: failed_uuid.to_string(),
            new_disk_uuid: spare_uuid,
            stripes_rebuilt,
            stripes_untouched,
            bytes_rebuilt,
            vulnerable_stripes_before: vulnerable_before,
            vulnerable_stripes_after: vulnerable_after,
            percent_complete: 100,
            remaining_disks: self.disks.len(),
            generation: self.generation,
        })
    }

    // -----------------------------------------------------------------------
    // 7. CoW Generation Snapshots (`obr snapshot`)
    // -----------------------------------------------------------------------

    /// Create an instant zero-copy CoW snapshot bookmark freezing the current generation's data!
    pub fn create_snapshot(&mut self, name: &str) -> Result<SnapshotSummary> {
        self.require_writable()?;
        let trimmed = name.trim();
        if trimmed.is_empty() || trimmed.len() > 64 {
            return Err(ObrError::InvalidArgument(
                "Snapshot name must be 1..=64 characters".into(),
            ));
        }
        if self.ext_meta.snapshots.contains_key(trimmed) {
            return Err(ObrError::InvalidArgument(format!(
                "Snapshot '{trimmed}' already exists"
            )));
        }
        let snap = Obr2Snapshot {
            name: trimmed.to_string(),
            generation: self.generation,
            created_unix: unix_now(),
            virtual_size: self.virtual_size,
            stripe_count: self.stripes.len() as u64,
            stripes: self.stripes.clone(),
            stripe_auth_tags: self.ext_meta.stripe_auth_tags.clone(),
            compressed_blocks: self.ext_meta.compressed_blocks.clone(),
            block_sha256: self.ext_meta.block_sha256.clone(),
        };
        let mut next_ext = self.ext_meta.clone();
        next_ext.snapshots.insert(trimmed.to_string(), snap);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: created CoW snapshot '{}' ({} stripes pinned)",
                self.generation + 1,
                trimmed,
                self.stripes.len()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(self
            .list_snapshots()
            .into_iter()
            .find(|s| s.name == trimmed)
            .unwrap())
    }

    /// List all committed CoW snapshots with exact pinned unique chunk counts.
    pub fn list_snapshots(&self) -> Vec<SnapshotSummary> {
        let mut live_chunks: BTreeSet<(u16, u64)> = BTreeSet::new();
        for st in self.stripes.values() {
            for col in &st.cols {
                live_chunks.insert((col.disk_slot, col.chunk));
            }
        }
        self.ext_meta
            .snapshots
            .values()
            .map(|snap| {
                let mut uniq = 0u64;
                for st in snap.stripes.values() {
                    for col in &st.cols {
                        if !live_chunks.contains(&(col.disk_slot, col.chunk)) {
                            uniq += 1;
                        }
                    }
                }
                SnapshotSummary {
                    name: snap.name.clone(),
                    generation: snap.generation,
                    created_unix: snap.created_unix,
                    virtual_size: snap.virtual_size,
                    stripe_count: snap.stripe_count,
                    pinned_unique_chunks: uniq,
                }
            })
            .collect()
    }

    /// Delete a named CoW snapshot, immediately releasing its uniquely pinned chunks for reuse.
    pub fn delete_snapshot(&mut self, name: &str) -> Result<bool> {
        self.require_writable()?;
        if !self.ext_meta.snapshots.contains_key(name) {
            return Ok(false);
        }
        let mut next_ext = self.ext_meta.clone();
        next_ext.snapshots.remove(name);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: deleted snapshot '{name}'", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(true)
    }

    /// Read a frozen stripe directly from a named CoW snapshot (even after live writes/TRIMs!).
    pub fn read_snapshot_stripe(
        &self,
        snapshot_name: &str,
        stripe_id: u64,
    ) -> Result<(Vec<Vec<u8>>, Vec<String>)> {
        let snap = self.ext_meta.snapshots.get(snapshot_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Snapshot '{snapshot_name}' not found"))
        })?;
        let entry = snap
            .stripes
            .get(&stripe_id)
            .ok_or(ObrError::Unallocated(stripe_id))?;
        self.read_stripe_entry_with_meta(
            stripe_id,
            entry,
            &snap.stripe_auth_tags,
            &snap.compressed_blocks,
        )
    }

    /// Read arbitrary bytes from a named CoW snapshot at point-in-time `offset..offset+length`.
    pub fn read_snapshot_bytes(
        &self,
        snapshot_name: &str,
        offset: u64,
        length: usize,
    ) -> Result<Vec<u8>> {
        let snap = self.ext_meta.snapshots.get(snapshot_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Snapshot '{snapshot_name}' not found"))
        })?;
        if length == 0 {
            return Ok(Vec::new());
        }
        let iter = BlockRangeIter::new(offset, length, self.block_size, snap.virtual_size)
            .map_err(|e| match e {
                ObrError::NoSpace(msg) => ObrError::InvalidArgument(msg),
                other => other,
            })?;
        let bs = self.block_size as usize;
        let zero_blk = vec![0u8; bs];
        let mut out = Vec::with_capacity(length);
        for slice in iter {
            // Support BOTH single-block stripes AND wide Cauchy stripes (`k > 1`)!
            let covering = snap
                .stripes
                .range(..=slice.block_idx)
                .next_back()
                .and_then(|(&sid, entry)| {
                    if slice.block_idx < sid.saturating_add(u64::from(entry.k)) {
                        Some((sid, (slice.block_idx - sid) as usize, entry))
                    } else {
                        None
                    }
                });
            if let Some((sid, sub_idx, entry)) = covering {
                let (blks, _) = self.read_stripe_entry_with_meta(
                    sid,
                    entry,
                    &snap.stripe_auth_tags,
                    &snap.compressed_blocks,
                )?;
                out.extend_from_slice(
                    &blks[sub_idx][slice.in_block_offset..slice.in_block_offset + slice.len],
                );
            } else {
                out.extend_from_slice(
                    &zero_blk[slice.in_block_offset..slice.in_block_offset + slice.len],
                );
            }
        }
        Ok(out)
    }

    /// Clone a frozen CoW snapshot into a separate independent `OBR2` pool for offline testing/repair!
    pub fn clone_snapshot_to_pool<P: AsRef<Path>>(
        &self,
        snapshot_name: &str,
        target_disks: &[P],
        target_redundancy: Option<usize>,
    ) -> Result<MigrationReport> {
        let snap = self.ext_meta.snapshots.get(snapshot_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Snapshot '{snapshot_name}' not found"))
        })?;
        let red = target_redundancy.unwrap_or(self.redundancy);
        let mut cloned = Obr2Pool::create(
            target_disks,
            red,
            self.block_size,
            Some(snap.virtual_size),
            self.fsync,
        )?;
        let mut batch = Vec::with_capacity(snap.stripes.len());
        let mut logical_bytes = 0u64;
        let mut bitrot_healed = 0usize;
        for (&sid, entry) in &snap.stripes {
            let (blocks, notes) = self.read_stripe_entry_with_meta(
                sid,
                entry,
                &snap.stripe_auth_tags,
                &snap.compressed_blocks,
            )?;
            bitrot_healed += notes.iter().filter(|n| n.contains("BIT-ROT")).count();
            logical_bytes =
                logical_bytes.saturating_add((blocks.len() as u64) * u64::from(self.block_size));
            batch.push((sid, blocks));
        }
        cloned.write_stripes_batch(&batch)?;
        for (sid, expected) in &batch {
            let (actual, _) = cloned.read_stripe(*sid)?;
            if &actual != expected {
                return Err(ObrError::Integrity(format!(
                    "Snapshot clone verification mismatch on stripe {sid}"
                )));
            }
        }
        Ok(MigrationReport {
            source_pool_uuid: self.pool_uuid.clone(),
            target_pool_uuid: cloned.pool_uuid().to_string(),
            source_format: PoolFormat::Obr2,
            target_format: PoolFormat::Obr2,
            target_redundancy: red,
            block_size: self.block_size,
            stripes_copied: batch.len(),
            logical_bytes_copied: logical_bytes,
            source_bitrot_healed_during_copy: bitrot_healed,
            verified_byte_for_byte: true,
        })
    }

    /// Atomic O(1) CoW rollback of the live pool back to a named snapshot in a single generation!
    ///
    /// Preserves all existing snapshots (including the target snapshot) and advances the
    /// generation monotonically so crash-recovery and replication lineage never regress.
    pub fn rollback_snapshot(&mut self, name: &str) -> Result<SnapshotRollbackReport> {
        self.require_writable()?;
        let snap = self.ext_meta.snapshots.get(name).cloned().ok_or_else(|| {
            ObrError::InvalidArgument(format!("Snapshot '{name}' not found"))
        })?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.stripe_auth_tags = snap.stripe_auth_tags.clone();
        next_ext.compressed_blocks = snap.compressed_blocks.clone();
        next_ext.block_sha256 = snap.block_sha256.clone();
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: rolled back live pool to snapshot '{}' (gen {}, {} stripes)",
                self.generation + 1,
                name,
                snap.generation,
                snap.stripes.len()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            snap.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            Some(snap.virtual_size),
            Some(next_ext),
            None,
            false,
        )?;
        self.arc_cache.clear();
        Ok(SnapshotRollbackReport {
            snapshot_name: snap.name,
            rolled_back_to_generation: snap.generation,
            new_generation: self.generation,
            restored_stripes: self.stripes.len(),
            virtual_size: self.virtual_size,
        })
    }

    /// Compare two snapshots (or a snapshot against live pool state when `to_snapshot` is `None`).
    pub fn diff_snapshots(
        &self,
        from_snapshot: &str,
        to_snapshot: Option<&str>,
    ) -> Result<SnapshotDiffReport> {
        let from = self.ext_meta.snapshots.get(from_snapshot).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Snapshot '{from_snapshot}' not found"))
        })?;
        let (to_label, to_stripes) = match to_snapshot {
            Some(name) => {
                let s = self.ext_meta.snapshots.get(name).ok_or_else(|| {
                    ObrError::InvalidArgument(format!("Snapshot '{name}' not found"))
                })?;
                (name.to_string(), &s.stripes)
            }
            None => ("@live".to_string(), &self.stripes),
        };
        let all_ids: BTreeSet<u64> = from
            .stripes
            .keys()
            .chain(to_stripes.keys())
            .copied()
            .collect();
        let bs = u64::from(self.block_size);
        let mut added = Vec::new();
        let mut modified = Vec::new();
        let mut removed = Vec::new();
        let mut unchanged = 0usize;
        let mut transfer = 0u64;
        for sid in all_ids {
            match (from.stripes.get(&sid), to_stripes.get(&sid)) {
                (None, Some(new_st)) => {
                    added.push(sid);
                    transfer = transfer.saturating_add(u64::from(new_st.k).saturating_mul(bs));
                }
                (Some(_), None) => removed.push(sid),
                (Some(old_st), Some(new_st)) => {
                    if old_st == new_st {
                        unchanged += 1;
                    } else {
                        modified.push(sid);
                        transfer = transfer.saturating_add(u64::from(new_st.k).saturating_mul(bs));
                    }
                }
                (None, None) => {}
            }
        }
        Ok(SnapshotDiffReport {
            from_snapshot: from_snapshot.to_string(),
            to_target: to_label,
            added_stripes: added,
            modified_stripes: modified,
            removed_stripes: removed,
            unchanged_stripes: unchanged,
            estimated_transfer_bytes: transfer,
        })
    }

    // -----------------------------------------------------------------------
    // 19. Pool-Level Encryption, Key Rotation & Native Replication Wrappers
    // -----------------------------------------------------------------------

    /// Inspect the pool's native AEAD encryption configuration and lock state.
    pub fn encryption_status(&self) -> EncryptionStatusReport {
        match &self.ext_meta.encryption {
            Some(meta) => EncryptionStatusReport {
                enabled: true,
                cipher: Some(meta.cipher.name().to_string()),
                kdf_iterations: meta.kdf_iterations,
                key_version: meta.key_generation as u32,
                unlocked: self.crypto.is_some(),
            },
            None => EncryptionStatusReport {
                enabled: false,
                cipher: None,
                kdf_iterations: 0,
                key_version: 0,
                unlocked: true,
            },
        }
    }

    /// Rotate the pool's passphrase or keyfile in O(1) without rewriting user data chunks.
    pub fn rotate_encryption_key(
        &mut self,
        new_key: &KeyMaterial,
        kdf_iterations: Option<u32>,
    ) -> Result<EncryptionStatusReport> {
        self.require_writable()?;
        let Some(ref mut ctx) = self.crypto else {
            return Err(ObrError::PolicyBlocked(
                "Pool is not encrypted; create an encrypted pool to use key rotation".into(),
            ));
        };
        let new_meta = ctx.rotate_key(new_key, kdf_iterations)?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.encryption = Some(new_meta);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: rotated pool encryption KEK -> key_gen={}",
                self.generation + 1,
                ctx.key_generation()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(self.encryption_status())
    }

    /// Serialize a snapshot (full or incremental) as an `OBR2SEND` v1 replication stream.
    pub fn send_snapshot<W: Write>(
        &self,
        snapshot_name: &str,
        incremental_base: Option<&str>,
        writer: W,
    ) -> Result<SendStreamReport> {
        send_snapshot_stream(self, snapshot_name, incremental_base, writer)
    }

    /// Verify and apply an `OBR2SEND` v1 replication stream onto this pool.
    pub fn receive_snapshot<R: Read>(&mut self, reader: R) -> Result<ReceiveStreamReport> {
        receive_snapshot_stream(self, reader)
    }

    // -----------------------------------------------------------------------
    // 20. Tiered Storage & SSD Caching (`obr tier`)
    // -----------------------------------------------------------------------

    /// Assign a performance tier (`CapacityHdd`, `FastSsd`, `ReadCache`, `WriteLog`) to a disk.
    pub fn set_disk_tier(&mut self, disk_uuid: &str, tier: DiskTier) -> Result<()> {
        self.require_writable()?;
        let Some(&slot) = self.uuid_to_slot.get(disk_uuid) else {
            return Err(ObrError::InvalidArgument(format!(
                "Disk UUID '{disk_uuid}' is not a member of this OBR2 pool"
            )));
        };
        let mut next_ext = self.ext_meta.clone();
        if tier == DiskTier::CapacityHdd {
            next_ext.disk_tiers.remove(&slot);
        } else {
            next_ext.disk_tiers.insert(slot, tier);
        }
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: disk {} tier -> {}",
                self.generation + 1,
                short_id(disk_uuid, 8),
                tier.display_name()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    /// Report per-disk tier distribution and hot/cold stripe placement statistics.
    pub fn tier_stats(&self) -> TierStatsReport {
        let used = self.used_chunks_per_slot();
        let mut disks = Vec::with_capacity(self.disk_table.len());
        let mut total_fast_free = 0u64;
        let mut total_cap_free = 0u64;
        for (&slot, entry) in &self.disk_table {
            let tier = self
                .ext_meta
                .disk_tiers
                .get(&slot)
                .copied()
                .unwrap_or(DiskTier::CapacityHdd);
            let present = self.disks.contains_key(&slot);
            let u = used.get(&slot).map_or(0, BTreeSet::len) as u64;
            let free = if present {
                entry.total_chunks.saturating_sub(u)
            } else {
                0
            };
            if present && !self.ext_meta.spare_slots.contains(&slot) {
                if tier.is_fast() {
                    total_fast_free = total_fast_free.saturating_add(free);
                } else {
                    total_cap_free = total_cap_free.saturating_add(free);
                }
            }
            disks.push(DiskTierEntry {
                disk_slot: slot,
                disk_uuid: entry.disk_uuid.clone(),
                tier,
                present,
                total_chunks: entry.total_chunks,
                used_chunks: u,
                free_chunks: free,
            });
        }
        let mut fast_stripes = 0usize;
        let mut cap_stripes = 0usize;
        let mut mixed_stripes = 0usize;
        for st in self.stripes.values() {
            let mut has_fast = false;
            let mut has_cap = false;
            for c in &st.cols {
                let is_f = self
                    .ext_meta
                    .disk_tiers
                    .get(&c.disk_slot)
                    .is_some_and(|t| t.is_fast());
                if is_f {
                    has_fast = true;
                } else {
                    has_cap = true;
                }
            }
            match (has_fast, has_cap) {
                (true, false) => fast_stripes += 1,
                (false, true) => cap_stripes += 1,
                (true, true) => mixed_stripes += 1,
                (false, false) => {}
            }
        }
        TierStatsReport {
            disks,
            fast_tier_stripes: fast_stripes,
            capacity_tier_stripes: cap_stripes,
            mixed_tier_stripes: mixed_stripes,
            total_fast_free_chunks: total_fast_free,
            total_capacity_free_chunks: total_cap_free,
        }
    }

    fn migrate_stripes_tier(
        &mut self,
        stripe_ids: &[u64],
        target_tier: DiskTier,
    ) -> Result<TierMigrationReport> {
        self.require_writable()?;
        let prefer_fast = target_tier.is_fast();
        let target_ids: Vec<u64> = if stripe_ids.is_empty() {
            self.stripes.keys().copied().collect()
        } else {
            stripe_ids.to_vec()
        };
        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let mut moved = 0usize;
        let mut skipped = 0usize;
        for id in target_ids {
            let Some(entry) = self.stripes.get(&id) else {
                skipped += 1;
                continue;
            };
            let (blocks, _) = self.read_stripe_raw_entry(id, entry)?;
            let refs: Vec<&[u8]> = blocks.iter().map(Vec::as_slice).collect();
            let staged = self.stage_stripe_with_tier_many(
                &refs,
                self.redundancy,
                &mut alloc,
                &[],
                Some(prefer_fast),
            )?;
            next_stripes.insert(id, staged);
            moved += 1;
        }
        if moved > 0 {
            let mut next_ext = self.ext_meta.clone();
            push_audit_event(
                &mut next_ext.audit.recent_events,
                format!(
                    "gen {}: migrated {} stripe(s) toward tier {}",
                    self.generation + 1,
                    moved,
                    target_tier.display_name()
                ),
            );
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
        }
        Ok(TierMigrationReport {
            stripes_moved: moved,
            stripes_skipped: skipped,
            target_tier,
            generation: self.generation,
        })
    }

    /// Promote hot stripes onto `FastSsd`/`WriteLog` disks (preserving full `t`-disk fault isolation).
    pub fn promote_stripes_to_fast_tier(&mut self, stripe_ids: &[u64]) -> Result<TierMigrationReport> {
        self.migrate_stripes_tier(stripe_ids, DiskTier::FastSsd)
    }

    /// Evict cold stripes down onto `CapacityHdd` disks (freeing SSD tier headroom).
    pub fn evict_stripes_to_capacity_tier(
        &mut self,
        stripe_ids: &[u64],
    ) -> Result<TierMigrationReport> {
        self.migrate_stripes_tier(stripe_ids, DiskTier::CapacityHdd)
    }

    // -----------------------------------------------------------------------
    // 21. Transparent Compression & Opt-In Deduplication (`obr compression|dedup`)
    // -----------------------------------------------------------------------

    /// Enable or configure transparent per-block `zstd` compression (auto-skips incompressible blocks).
    pub fn set_compression(&mut self, codec: CompressionCodec) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.compression = codec;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: compression codec -> {}",
                self.generation + 1,
                codec.display_name()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    /// Enable or disable opt-in content-addressed SHA-256 deduplication.
    ///
    /// Note: deduplication maintains an in-metadata SHA-256 index (~128 B per unique block);
    /// keep disabled on memory-constrained hosts unless workloads have high duplicate ratios.
    pub fn set_dedup(&mut self, enabled: bool) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.dedup_enabled = enabled;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: dedup_enabled={enabled}", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    /// Report live compression, deduplication, and encryption status & space savings.
    pub fn data_services_status(&self) -> DataServicesReport {
        let bs = u64::from(self.block_size);
        let compression_saved_bytes: u64 = self
            .ext_meta
            .compressed_blocks
            .values()
            .map(|&clen| bs.saturating_sub(u64::from(clen)))
            .sum();

        // Count how many live stripes share identical physical chunk sets (dedup savings!)
        let mut seen_sets: BTreeSet<Vec<(u16, u64)>> = BTreeSet::new();
        let mut shared_stripes = 0usize;
        for st in self.stripes.values() {
            let sig: Vec<(u16, u64)> = st.cols.iter().map(|c| (c.disk_slot, c.chunk)).collect();
            if !seen_sets.insert(sig) {
                shared_stripes += 1;
            }
        }
        DataServicesReport {
            compression: self.ext_meta.compression,
            dedup_enabled: self.ext_meta.dedup_enabled,
            dedup_ram_warning: "Opt-in feature: SHA-256 dedup table consumes RAM & metadata (~128 B per unique block). Recommended for VM/container/backup workloads with high duplication.".into(),
            dedup_unique_hashes: self.ext_meta.dedup_table.len(),
            dedup_shared_stripes: shared_stripes,
            dedup_saved_bytes: (shared_stripes as u64).saturating_mul(bs),
            compressed_blocks: self.ext_meta.compressed_blocks.len(),
            compression_saved_bytes,
            encrypted: self.ext_meta.encryption.is_some(),
            encryption_cipher: self
                .ext_meta
                .encryption
                .as_ref()
                .map(|m| m.cipher.name().to_string()),
        }
    }

    // -----------------------------------------------------------------------
    // 22. Automated Hot-Spare Auto-Heal & Proactive Live Hot-Replace
    // -----------------------------------------------------------------------

    /// Automatically promote healthy standby hot-spares to replace every missing primary disk!
    pub fn auto_heal_with_spares(&mut self) -> Result<AutoHealReport> {
        self.require_writable()?;
        let missing_uuids: Vec<String> = self
            .disk_table
            .iter()
            .filter(|(slot, _)| {
                !self.disks.contains_key(slot) && !self.ext_meta.spare_slots.contains(slot)
            })
            .map(|(_, entry)| entry.disk_uuid.clone())
            .collect();
        let spares_initial = self
            .ext_meta
            .spare_slots
            .iter()
            .filter(|s| self.disks.contains_key(s))
            .count();
        let mut replacements = Vec::new();
        let mut remaining = Vec::new();
        for uuid in &missing_uuids {
            let has_spare = self
                .ext_meta
                .spare_slots
                .iter()
                .any(|s| self.disks.contains_key(s));
            if has_spare {
                let rep = self.activate_hot_spare(uuid)?;
                replacements.push(rep);
            } else {
                remaining.push(uuid.clone());
            }
        }
        Ok(AutoHealReport {
            auto_replace_enabled: self.ext_meta.auto_replace_spare,
            missing_disks_found: missing_uuids.len(),
            spares_available: spares_initial,
            replacements,
            remaining_missing_uuids: remaining,
        })
    }

    /// Proactive live hot-replace of a present aging (or missing) disk with a fresh replacement
    /// in ONE atomic CoW generation — zero degradation window when the old drive is still online!
    pub fn hot_replace_disk<P: AsRef<Path>>(
        &mut self,
        old_uuid: &str,
        new_disk_path: P,
    ) -> Result<ReplaceReport> {
        self.replace_disk(old_uuid, new_disk_path, None, None)
    }

    // -----------------------------------------------------------------------
    // 23. Live Telemetry & Persistent I/O Scheduler Tuning (`obr perf`)
    // -----------------------------------------------------------------------

    /// Read a lock-light snapshot of live IOPS, read/write latency percentiles, and tier/dedup/compression stats.
    pub fn telemetry_snapshot(&self) -> PoolTelemetrySnapshot {
        self.telemetry.snapshot(self.ext_meta.scheduler.clone())
    }

    /// Persist validated I/O scheduler & parallelism parameters into `OBR2MET2`.
    pub fn set_io_scheduler(&mut self, cfg: IoSchedulerConfig) -> Result<()> {
        self.require_writable()?;
        cfg.validate()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.scheduler = cfg.clone();
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: io_scheduler queue_depth={} coalesce={} threads={}",
                self.generation + 1,
                cfg.queue_depth,
                cfg.coalesce_window_blocks,
                cfg.parallel_parity_threads
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    // -----------------------------------------------------------------------
    // 24. Independent ZFS-Style Datasets / Virtual Volumes (`obr dataset`)
    // -----------------------------------------------------------------------

    fn summarize_dataset(&self, ds: &Obr2Dataset) -> DatasetSummary {
        let bs = u64::from(self.block_size);
        let referenced_bytes = ds.stripes.values().fold(0u64, |acc, st| {
            acc.saturating_add(u64::from(st.k).saturating_mul(bs))
        });
        let mut live_chunks: BTreeSet<(u16, u64)> = BTreeSet::new();
        for st in ds.stripes.values() {
            for c in &st.cols {
                live_chunks.insert((c.disk_slot, c.chunk));
            }
        }
        let mut snap_only_stripes = 0u64;
        for snap in ds.snapshots.values() {
            for st in snap.stripes.values() {
                if st
                    .cols
                    .iter()
                    .any(|c| !live_chunks.contains(&(c.disk_slot, c.chunk)))
                {
                    snap_only_stripes += u64::from(st.k);
                }
            }
        }
        let used_logical_bytes =
            referenced_bytes.saturating_add(snap_only_stripes.saturating_mul(bs));
        DatasetSummary {
            name: ds.name.clone(),
            virtual_size: ds.virtual_size,
            used_logical_bytes,
            referenced_bytes,
            redundancy: ds.redundancy,
            compression: ds.compression,
            checksum: ds.checksum,
            intent: ds.intent,
            quota_bytes: ds.quota_bytes,
            refquota_bytes: ds.refquota_bytes,
            reservation_bytes: ds.reservation_bytes,
            read_only: ds.read_only,
            vdev_group: ds.vdev_group.clone(),
            qos: ds.qos.clone(),
            cloned_from: ds.cloned_from.clone(),
            stripe_count: ds.stripes.len(),
            snapshot_count: ds.snapshots.len(),
            snapshot_names: ds.snapshots.keys().cloned().collect(),
        }
    }

    /// Create an independent virtual volume / dataset with its own redundancy, compression,
    /// checksum algorithm, quota/refquota/reservation, QoS, and optional vdev group!
    pub fn create_dataset(&mut self, cfg: DatasetCreateConfig) -> Result<DatasetSummary> {
        self.require_writable()?;
        let name = cfg.name.trim().to_string();
        if name.is_empty() || name.len() > 64 {
            return Err(ObrError::InvalidArgument(
                "Dataset name must be 1..=64 characters".into(),
            ));
        }
        if self.ext_meta.datasets.contains_key(&name) {
            return Err(ObrError::InvalidArgument(format!(
                "Dataset '{name}' already exists"
            )));
        }
        let bs = u64::from(self.block_size);
        if cfg.virtual_size < bs || (cfg.virtual_size % bs) != 0 {
            return Err(ObrError::InvalidArgument(format!(
                "Dataset virtual_size ({}) must be a non-zero multiple of block_size ({bs})",
                cfg.virtual_size
            )));
        }
        let red = cfg.redundancy.unwrap_or(self.redundancy);
        if red == 0 || red > MAX_REDUNDANCY {
            return Err(ObrError::InvalidArgument(format!(
                "Dataset redundancy must be 1..={MAX_REDUNDANCY} (got {red})"
            )));
        }
        if let Some(ref vg) = cfg.vdev_group {
            if !self.ext_meta.vdev_groups.contains_key(vg) {
                return Err(ObrError::InvalidArgument(format!(
                    "Unknown vdev_group '{vg}'"
                )));
            }
        }
        let existing_res: u64 = self
            .ext_meta
            .datasets
            .values()
            .map(|d| d.reservation_bytes)
            .sum();
        if cfg.reservation_bytes > 0
            && existing_res.saturating_add(cfg.reservation_bytes) > self.usable_capacity_bytes()
        {
            return Err(ObrError::NoSpace(format!(
                "Dataset reservation {} B exceeds remaining pool usable capacity ({} B)",
                cfg.reservation_bytes,
                self.usable_capacity_bytes().saturating_sub(existing_res)
            )));
        }
        let ds = Obr2Dataset {
            name: name.clone(),
            virtual_size: cfg.virtual_size,
            redundancy: red,
            compression: cfg.compression.unwrap_or(self.ext_meta.compression),
            checksum: cfg.checksum.unwrap_or(self.ext_meta.checksum_algo),
            intent: cfg.intent.unwrap_or(LunIntent::General),
            quota_bytes: cfg.quota_bytes,
            refquota_bytes: cfg.refquota_bytes,
            reservation_bytes: cfg.reservation_bytes,
            read_only: cfg.read_only,
            vdev_group: cfg.vdev_group,
            qos: cfg.qos,
            cloned_from: None,
            stripes: BTreeMap::new(),
            stripe_auth_tags: BTreeMap::new(),
            compressed_blocks: BTreeMap::new(),
            block_sha256: BTreeMap::new(),
            snapshots: BTreeMap::new(),
        };
        let mut next_ext = self.ext_meta.clone();
        next_ext.datasets.insert(name.clone(), ds);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: created dataset '{name}' (vsize={}, t={red})",
                self.generation + 1,
                cfg.virtual_size
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(self.get_dataset_summary(&name).unwrap())
    }

    pub fn delete_dataset(&mut self, name: &str) -> Result<bool> {
        self.require_writable()?;
        if !self.ext_meta.datasets.contains_key(name) {
            return Ok(false);
        }
        let mut next_ext = self.ext_meta.clone();
        next_ext.datasets.remove(name);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: deleted dataset '{name}'", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        self.arc_cache.clear();
        Ok(true)
    }

    pub fn list_datasets(&self) -> Vec<DatasetSummary> {
        self.ext_meta
            .datasets
            .values()
            .map(|ds| self.summarize_dataset(ds))
            .collect()
    }

    pub fn get_dataset_summary(&self, name: &str) -> Option<DatasetSummary> {
        self.ext_meta
            .datasets
            .get(name)
            .map(|ds| self.summarize_dataset(ds))
    }

    /// Read arbitrary bytes from an independent [`Obr2Dataset`] (uses ARC read cache!).
    pub fn read_dataset_bytes(&self, dataset_name: &str, offset: u64, length: usize) -> Result<Vec<u8>> {
        let ds = self.ext_meta.datasets.get(dataset_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Dataset '{dataset_name}' not found"))
        })?;
        if length == 0 {
            return Ok(Vec::new());
        }
        let iter = BlockRangeIter::new(offset, length, self.block_size, ds.virtual_size)
            .map_err(|e| match e {
                ObrError::NoSpace(msg) => ObrError::InvalidArgument(msg),
                other => other,
            })?;
        let bs = self.block_size as usize;
        let zero_blk = vec![0u8; bs];
        let mut out = Vec::with_capacity(length);
        for slice in iter {
            if let Some(entry) = ds.stripes.get(&slice.block_idx) {
                let blks = if !self.verify_reads {
                    if let Some(cached) = self.arc_cache.get(Some(dataset_name), slice.block_idx) {
                        cached
                    } else {
                        let (b, _) = self.read_stripe_entry_with_meta(
                            slice.block_idx,
                            entry,
                            &ds.stripe_auth_tags,
                            &ds.compressed_blocks,
                        )?;
                        Self::verify_block_sha256_map(slice.block_idx, &b, &ds.block_sha256)?;
                        self.arc_cache.insert(Some(dataset_name), slice.block_idx, b.clone());
                        b
                    }
                } else {
                    let (b, _) = self.read_stripe_entry_with_meta(
                        slice.block_idx,
                        entry,
                        &ds.stripe_auth_tags,
                        &ds.compressed_blocks,
                    )?;
                    Self::verify_block_sha256_map(slice.block_idx, &b, &ds.block_sha256)?;
                    b
                };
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

    /// Write arbitrary bytes into an independent [`Obr2Dataset`], enforcing dataset `read_only`,
    /// `quota_bytes`, `refquota_bytes`, per-dataset redundancy/compression/checksum, and optional `vdev_group`!
    pub fn write_dataset_bytes(
        &mut self,
        dataset_name: &str,
        offset: u64,
        data: &[u8],
    ) -> Result<()> {
        self.require_writable()?;
        if data.is_empty() {
            return Ok(());
        }
        let ds_ro = self
            .ext_meta
            .datasets
            .get(dataset_name)
            .ok_or_else(|| ObrError::InvalidArgument(format!("Dataset '{dataset_name}' not found")))?;
        if ds_ro.read_only {
            return Err(ObrError::ReadOnly(format!(
                "Dataset '{dataset_name}' is read-only"
            )));
        }
        let vsize = ds_ro.virtual_size;
        let ds_red = ds_ro.redundancy;
        let ds_comp = ds_ro.compression;
        let ds_cksum = ds_ro.checksum;
        let prefer_fast = match ds_ro.intent {
            LunIntent::RandomDb => Some(true),
            LunIntent::SequentialMedia | LunIntent::BackupArchive => Some(false),
            LunIntent::General => None,
        };
        let (vdev_excl, effective_ds_red): (BTreeSet<u16>, usize) =
            if let Some(ref vg_name) = ds_ro.vdev_group {
                let vg = self.ext_meta.vdev_groups.get(vg_name).ok_or_else(|| {
                    ObrError::InvalidArgument(format!("Dataset references unknown vdev '{vg_name}'"))
                })?;
                let allowed: BTreeSet<u16> = vg.disk_slots.iter().copied().collect();
                let excl = self
                    .disks
                    .keys()
                    .copied()
                    .filter(|s| !allowed.contains(s))
                    .collect();
                let eff_red = match vg.kind {
                    crate::topology::VdevKind::Mirror => ds_red.min(vg.disk_slots.len().saturating_sub(1)).max(1),
                    crate::topology::VdevKind::CauchyRs { redundancy } => {
                        usize::from(redundancy).clamp(1, 4)
                    }
                    crate::topology::VdevKind::Mixed => ds_red,
                };
                (excl, eff_red)
            } else {
                (BTreeSet::new(), ds_red)
            };

        let iter = BlockRangeIter::new(offset, data.len(), self.block_size, vsize)?;
        let bs = self.block_size as usize;
        let mut alloc = SlotAllocator::from_pool_with_opts(self, &[], &vdev_excl, true);
        let mut next_ext = self.ext_meta.clone();
        let mut nonce = next_ext.nonce_counter;
        let mut invalidated = Vec::new();

        let ds_mut = next_ext.datasets.get_mut(dataset_name).unwrap();
        for slice in iter {
            let piece = &data[slice.buf_offset..slice.buf_offset + slice.len];
            let block_buf = if slice.in_block_offset == 0 && slice.len == bs {
                piece.to_vec()
            } else {
                let mut cur = if ds_mut.stripes.contains_key(&slice.block_idx) {
                    let e = &ds_mut.stripes[&slice.block_idx];
                    self.read_stripe_entry_with_meta(
                        slice.block_idx,
                        e,
                        &ds_mut.stripe_auth_tags,
                        &ds_mut.compressed_blocks,
                    )?
                    .0
                    .into_iter()
                    .next()
                    .unwrap()
                } else {
                    vec![0u8; bs]
                };
                cur[slice.in_block_offset..slice.in_block_offset + slice.len]
                    .copy_from_slice(piece);
                cur
            };
            let staged = self.stage_transformed_blocks_generic(
                slice.block_idx,
                &[&block_buf],
                effective_ds_red,
                ds_comp,
                ds_cksum,
                prefer_fast,
                &mut alloc,
                &mut nonce,
                &mut ds_mut.stripe_auth_tags,
                &mut ds_mut.compressed_blocks,
                &mut ds_mut.block_sha256,
            )?;
            ds_mut.stripes.insert(slice.block_idx, staged);
            invalidated.push(slice.block_idx);
        }
        next_ext.nonce_counter = nonce;

        let projected_sum = self.summarize_dataset(&next_ext.datasets[dataset_name]);
        if let Some(rq) = projected_sum.refquota_bytes {
            if projected_sum.referenced_bytes > rq {
                return Err(ObrError::NoSpace(format!(
                    "Dataset '{dataset_name}' refquota exceeded ({} B > {rq} B)",
                    projected_sum.referenced_bytes
                )));
            }
        }
        if let Some(q) = projected_sum.quota_bytes {
            if projected_sum.used_logical_bytes > q {
                return Err(ObrError::NoSpace(format!(
                    "Dataset '{dataset_name}' quota exceeded ({} B > {q} B)",
                    projected_sum.used_logical_bytes
                )));
            }
        }

        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        for sid in invalidated {
            self.arc_cache.invalidate(Some(dataset_name), sid);
        }
        Ok(())
    }

    pub fn trim_dataset_bytes(
        &mut self,
        dataset_name: &str,
        offset: u64,
        length: u64,
    ) -> Result<usize> {
        self.require_writable()?;
        let ds_ro = self.ext_meta.datasets.get(dataset_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Dataset '{dataset_name}' not found"))
        })?;
        if ds_ro.read_only {
            return Err(ObrError::ReadOnly(format!(
                "Dataset '{dataset_name}' is read-only"
            )));
        }
        let end = offset
            .checked_add(length)
            .ok_or_else(|| ObrError::InvalidArgument("offset + length overflow".into()))?;
        if end > ds_ro.virtual_size {
            return Err(ObrError::InvalidArgument(
                "Dataset TRIM beyond virtual_size".into(),
            ));
        }
        let bs = u64::from(self.block_size);
        let start_blk = offset.div_ceil(bs);
        let end_blk = end / bs;
        let mut next_ext = self.ext_meta.clone();
        let ds_mut = next_ext.datasets.get_mut(dataset_name).unwrap();
        let mut trimmed = 0usize;
        let mut removed = Vec::new();
        for blk in start_blk..end_blk {
            if let Some(old) = ds_mut.stripes.remove(&blk) {
                for i in 0..old.k {
                    let key = format!("{blk}:{i}");
                    ds_mut.stripe_auth_tags.remove(&key);
                    ds_mut.compressed_blocks.remove(&key);
                    ds_mut.block_sha256.remove(&key);
                }
                removed.push(blk);
                trimmed += 1;
            }
        }
        if trimmed > 0 {
            self.commit_generation_full(
                self.generation + 1,
                self.stripes.clone(),
                self.redundancy,
                self.disk_table.clone(),
                &[],
                &BTreeSet::new(),
                None,
                Some(next_ext),
                None,
                false,
            )?;
            for sid in removed {
                self.arc_cache.invalidate(Some(dataset_name), sid);
            }
        }
        Ok(trimmed)
    }

    pub fn create_dataset_snapshot(&mut self, dataset_name: &str, snap_name: &str) -> Result<DatasetSummary> {
        self.require_writable()?;
        let trimmed = snap_name.trim();
        if trimmed.is_empty() || trimmed.len() > 64 {
            return Err(ObrError::InvalidArgument("Invalid snapshot name".into()));
        }
        let mut next_ext = self.ext_meta.clone();
        let ds = next_ext.datasets.get_mut(dataset_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Dataset '{dataset_name}' not found"))
        })?;
        if ds.snapshots.contains_key(trimmed) {
            return Err(ObrError::InvalidArgument(format!(
                "Snapshot '{trimmed}' already exists on dataset '{dataset_name}'"
            )));
        }
        ds.snapshots.insert(
            trimmed.to_string(),
            DatasetSnapshot {
                name: trimmed.to_string(),
                generation: self.generation,
                created_unix: unix_now(),
                virtual_size: ds.virtual_size,
                stripes: ds.stripes.clone(),
                stripe_auth_tags: ds.stripe_auth_tags.clone(),
                compressed_blocks: ds.compressed_blocks.clone(),
                block_sha256: ds.block_sha256.clone(),
            },
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(self.get_dataset_summary(dataset_name).unwrap())
    }

    pub fn rollback_dataset_snapshot(
        &mut self,
        dataset_name: &str,
        snap_name: &str,
    ) -> Result<DatasetSummary> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        let ds = next_ext.datasets.get_mut(dataset_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Dataset '{dataset_name}' not found"))
        })?;
        let snap = ds.snapshots.get(snap_name).cloned().ok_or_else(|| {
            ObrError::InvalidArgument(format!(
                "Snapshot '{snap_name}' not found on dataset '{dataset_name}'"
            ))
        })?;
        ds.virtual_size = snap.virtual_size;
        ds.stripes = snap.stripes;
        ds.stripe_auth_tags = snap.stripe_auth_tags;
        ds.compressed_blocks = snap.compressed_blocks;
        ds.block_sha256 = snap.block_sha256;
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        self.arc_cache.clear();
        Ok(self.get_dataset_summary(dataset_name).unwrap())
    }

    pub fn create_recursive_snapshot(&mut self, snap_name: &str) -> Result<RecursiveSnapshotReport> {
        self.require_writable()?;
        let trimmed = snap_name.trim();
        if trimmed.is_empty() || trimmed.len() > 64 {
            return Err(ObrError::InvalidArgument("Invalid snapshot name".into()));
        }
        if self.ext_meta.snapshots.contains_key(trimmed) {
            return Err(ObrError::InvalidArgument(format!(
                "Root snapshot '{trimmed}' already exists"
            )));
        }
        let now = unix_now();
        let mut next_ext = self.ext_meta.clone();
        next_ext.snapshots.insert(
            trimmed.to_string(),
            Obr2Snapshot {
                name: trimmed.to_string(),
                generation: self.generation,
                created_unix: now,
                virtual_size: self.virtual_size,
                stripe_count: self.stripes.len() as u64,
                stripes: self.stripes.clone(),
                stripe_auth_tags: self.ext_meta.stripe_auth_tags.clone(),
                compressed_blocks: self.ext_meta.compressed_blocks.clone(),
                block_sha256: self.ext_meta.block_sha256.clone(),
            },
        );
        let mut ds_names = Vec::new();
        for (dname, ds) in next_ext.datasets.iter_mut() {
            ds.snapshots.insert(
                trimmed.to_string(),
                DatasetSnapshot {
                    name: trimmed.to_string(),
                    generation: self.generation,
                    created_unix: now,
                    virtual_size: ds.virtual_size,
                    stripes: ds.stripes.clone(),
                    stripe_auth_tags: ds.stripe_auth_tags.clone(),
                    compressed_blocks: ds.compressed_blocks.clone(),
                    block_sha256: ds.block_sha256.clone(),
                },
            );
            ds_names.push(dname.clone());
        }
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: created recursive CoW snapshot '{trimmed}' across root + {} dataset(s)",
                self.generation + 1,
                ds_names.len()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(RecursiveSnapshotReport {
            snapshot_name: trimmed.to_string(),
            root_included: true,
            datasets_snapshotted: ds_names,
            generation: self.generation,
        })
    }

    pub fn clone_dataset(
        &mut self,
        source_dataset: &str,
        snapshot_name: &str,
        clone_name: &str,
    ) -> Result<DatasetCloneReport> {
        self.require_writable()?;
        let cname = clone_name.trim();
        if cname.is_empty() || cname.len() > 64 {
            return Err(ObrError::InvalidArgument("Invalid clone dataset name".into()));
        }
        if self.ext_meta.datasets.contains_key(cname) {
            return Err(ObrError::InvalidArgument(format!(
                "Dataset '{cname}' already exists"
            )));
        }
        let src = self.ext_meta.datasets.get(source_dataset).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Source dataset '{source_dataset}' not found"))
        })?;
        let snap = src.snapshots.get(snapshot_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!(
                "Snapshot '{snapshot_name}' not found on dataset '{source_dataset}'"
            ))
        })?;
        let inherited = snap.stripes.len();
        let cloned = Obr2Dataset {
            name: cname.to_string(),
            virtual_size: snap.virtual_size,
            redundancy: src.redundancy,
            compression: src.compression,
            checksum: src.checksum,
            intent: src.intent,
            quota_bytes: src.quota_bytes,
            refquota_bytes: src.refquota_bytes,
            reservation_bytes: 0,
            read_only: false,
            vdev_group: src.vdev_group.clone(),
            qos: src.qos.clone(),
            cloned_from: Some(format!("{source_dataset}@{snapshot_name}")),
            stripes: snap.stripes.clone(),
            stripe_auth_tags: snap.stripe_auth_tags.clone(),
            compressed_blocks: snap.compressed_blocks.clone(),
            block_sha256: snap.block_sha256.clone(),
            snapshots: BTreeMap::new(),
        };
        let mut next_ext = self.ext_meta.clone();
        next_ext.datasets.insert(cname.to_string(), cloned);
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: zero-copy cloned {source_dataset}@{snapshot_name} -> '{cname}' ({inherited} stripes)",
                self.generation + 1
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(DatasetCloneReport {
            source_dataset: source_dataset.to_string(),
            source_snapshot: snapshot_name.to_string(),
            clone_name: cname.to_string(),
            inherited_stripes: inherited,
            generation: self.generation,
        })
    }

    // -----------------------------------------------------------------------
    // 25. ARC Read Cache, Write-Intent Bitmap Fast Re-Silver & Write-Cache Policy
    // -----------------------------------------------------------------------

    pub fn arc_stats(&self) -> ArcCacheStats {
        self.arc_cache.stats()
    }

    pub fn set_arc_capacity(&self, max_entries: usize) {
        self.arc_cache.resize(max_entries);
    }

    pub fn set_write_cache_policy(&mut self, policy: WriteCachePolicy) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.write_cache_policy = policy;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: write_cache_policy -> {}",
                self.generation + 1,
                policy.display_name()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    pub fn write_intent_bitmap(&self) -> &WriteIntentBitmap {
        &self.ext_meta.write_intent_bitmap
    }

    pub fn fast_resilver_with_wib(&mut self) -> Result<WibResilverReport> {
        self.require_writable()?;
        let returning_slots: Vec<u16> = self
            .ext_meta
            .write_intent_bitmap
            .dirty_by_slot
            .keys()
            .copied()
            .filter(|s| self.disks.contains_key(s))
            .collect();
        if returning_slots.is_empty() {
            return Ok(WibResilverReport {
                slots_resilvered: Vec::new(),
                dirty_stripes_processed: 0,
                stripes_rebuilt: 0,
                clean_stripes_skipped: self.stripes.len(),
                generation: self.generation,
            });
        }
        let mut dirty_union: BTreeSet<u64> = BTreeSet::new();
        for &slot in &returning_slots {
            dirty_union.extend(self.ext_meta.write_intent_bitmap.dirty_for_slot(slot));
        }

        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let mut rebuilt = 0usize;
        for &sid in &dirty_union {
            let Some(entry) = self.stripes.get(&sid) else {
                continue;
            };
            let (raw_blocks, _) = self.read_stripe_raw_entry(sid, entry)?;
            let refs: Vec<&[u8]> = raw_blocks.iter().map(Vec::as_slice).collect();
            let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
            next_stripes.insert(sid, staged);
            rebuilt += 1;
        }

        let mut next_ext = self.ext_meta.clone();
        for &slot in &returning_slots {
            next_ext.write_intent_bitmap.clear_slot(slot);
        }
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: WIB fast re-silver rebuilt {} dirty stripe(s) across {} returning slot(s)",
                self.generation + 1,
                rebuilt,
                returning_slots.len()
            ),
        );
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
        Ok(WibResilverReport {
            slots_resilvered: returning_slots,
            dirty_stripes_processed: dirty_union.len(),
            stripes_rebuilt: rebuilt,
            clean_stripes_skipped: self.stripes.len().saturating_sub(rebuilt),
            generation: self.generation,
        })
    }

    // -----------------------------------------------------------------------
    // 26. Configurable Checksum Mode & Adaptive Wide-Stripe Coalescing
    // -----------------------------------------------------------------------

    pub fn set_checksum_algo(&mut self, algo: ChecksumAlgo) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.checksum_algo = algo;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!(
                "gen {}: checksum_algo -> {}",
                self.generation + 1,
                algo.display_name()
            ),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    pub fn set_adaptive_striping(&mut self, enabled: bool) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.adaptive_striping = enabled;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: adaptive_striping={enabled}", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    // -----------------------------------------------------------------------
    // 27. Physical Member Disk TRIM / Hole-Punch Propagation (`obr trim`)
    // -----------------------------------------------------------------------

    pub fn reclaim_free_space_trim(&self, max_chunks_per_disk: Option<u64>) -> Result<PhysicalTrimReport> {
        self.require_writable()?;
        let used = self.used_chunks_per_slot();
        let bs = u64::from(self.block_size);
        let mut rep = PhysicalTrimReport {
            os_supported: cfg!(target_os = "linux"),
            ..PhysicalTrimReport::default()
        };
        for (&slot, member) in &self.disks {
            let used_set = used.get(&slot);
            let mut punched_here = 0u64;
            let limit = max_chunks_per_disk.unwrap_or(member.total_chunks);
            let mut scanned = 0u64;
            for ch in 0..member.total_chunks {
                if used_set.is_some_and(|u| u.contains(&ch)) {
                    continue;
                }
                if scanned >= limit {
                    break;
                }
                scanned += 1;
                rep.free_chunks_scanned += 1;
                if member.punch_hole_chunk(ch)? {
                    rep.chunks_punched += 1;
                    rep.bytes_reclaimed = rep.bytes_reclaimed.saturating_add(bs);
                    punched_here += 1;
                }
            }
            if punched_here > 0 {
                rep.disks_trimmed += 1;
            }
        }
        Ok(rep)
    }

    // -----------------------------------------------------------------------
    // 28. Nested / Multi-Vdev Topologies (`obr vdev`)
    // -----------------------------------------------------------------------

    pub fn define_vdev_group(&mut self, group: VdevGroup) -> Result<VdevStatusReport> {
        self.require_writable()?;
        if group.name.trim().is_empty() || group.disk_slots.is_empty() {
            return Err(ObrError::InvalidArgument(
                "Vdev group requires non-empty name and at least 1 disk slot".into(),
            ));
        }
        for &slot in &group.disk_slots {
            if !self.disk_table.contains_key(&slot) {
                return Err(ObrError::InvalidArgument(format!(
                    "Vdev '{}' references unknown disk slot {slot}",
                    group.name
                )));
            }
        }
        let mut next_ext = self.ext_meta.clone();
        for &slot in &group.disk_slots {
            if group.tier != DiskTier::CapacityHdd {
                next_ext.disk_tiers.insert(slot, group.tier);
            }
        }
        next_ext.vdev_groups.insert(group.name.clone(), group);
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(self.vdev_status())
    }

    pub fn remove_vdev_group(&mut self, name: &str) -> Result<bool> {
        self.require_writable()?;
        if !self.ext_meta.vdev_groups.contains_key(name) {
            return Ok(false);
        }
        let mut next_ext = self.ext_meta.clone();
        next_ext.vdev_groups.remove(name);
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(true)
    }

    pub fn vdev_status(&self) -> VdevStatusReport {
        let used = self.used_chunks_per_slot();
        let mut assigned = BTreeSet::new();
        let mut vdevs = Vec::new();
        for vg in self.ext_meta.vdev_groups.values() {
            let mut present = 0usize;
            let mut total_c = 0u64;
            let mut free_c = 0u64;
            for &slot in &vg.disk_slots {
                assigned.insert(slot);
                if let Some(entry) = self.disk_table.get(&slot) {
                    total_c = total_c.saturating_add(entry.total_chunks);
                    if self.disks.contains_key(&slot) {
                        present += 1;
                        let u = used.get(&slot).map_or(0, BTreeSet::len) as u64;
                        free_c = free_c.saturating_add(entry.total_chunks.saturating_sub(u));
                    }
                }
            }
            vdevs.push(VdevStatusEntry {
                name: vg.name.clone(),
                kind: vg.kind,
                tier: vg.tier,
                disk_slots: vg.disk_slots.clone(),
                present_disks: present,
                total_disks: vg.disk_slots.len(),
                free_chunks: free_c,
                total_chunks: total_c,
            });
        }
        let unassigned_slots = self
            .disk_table
            .keys()
            .copied()
            .filter(|s| !assigned.contains(s))
            .collect();
        VdevStatusReport {
            vdevs,
            unassigned_slots,
        }
    }

    // -----------------------------------------------------------------------
    // 29. Autonomous Policy Engine & Host SMART Predictive Health
    // -----------------------------------------------------------------------

    pub fn policy_config(&self) -> &PoolPolicyConfig {
        &self.ext_meta.policy
    }

    pub fn set_policy(&mut self, policy: PoolPolicyConfig) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        next_ext.policy = policy;
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: updated autonomous pool policy", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    pub fn run_policy_tick(&mut self) -> Result<PolicyTickReport> {
        self.require_writable()?;
        let pol = self.ext_meta.policy.clone();
        let mut rep = PolicyTickReport::default();

        if pol.auto_heal_on_missing {
            let heal = self.auto_heal_with_spares()?;
            if !heal.replacements.is_empty() {
                rep.healed_missing_disks = heal.replacements.len();
                rep.actions_taken.push(format!(
                    "auto-healed {} missing disk(s) via hot-spare",
                    heal.replacements.len()
                ));
            }
        }

        if !self.ext_meta.write_intent_bitmap.is_empty() {
            let wib = self.fast_resilver_with_wib()?;
            if wib.stripes_rebuilt > 0 {
                rep.actions_taken.push(format!(
                    "WIB fast re-silvered {} dirty stripe(s)",
                    wib.stripes_rebuilt
                ));
            }
        }

        if pol.auto_rebalance_skew_pct > 0 {
            let skew_pct = self.health_status().rebalance_skew_percent_x10 / 10;
            if skew_pct >= pol.auto_rebalance_skew_pct {
                let rb = self.rebalance()?;
                rep.rebalanced_stripes = rb.moved;
                rep.actions_taken.push(format!(
                    "auto-rebalanced {} stripe(s) (skew {}% >= {}%)",
                    rb.moved, skew_pct, pol.auto_rebalance_skew_pct
                ));
            }
        }

        if pol.auto_scrub_every_gens > 0 {
            let last = self.ext_meta.audit.last_scrub_gen.unwrap_or(0);
            if self.generation.saturating_sub(last) >= pol.auto_scrub_every_gens {
                let bw = (pol.max_background_mbps > 0).then_some(pol.max_background_mbps);
                let sc = self.scrub_detailed(true, None, None, bw, None)?;
                rep.scrubbed_stripes = sc.stripes_checked;
                rep.bitrot_healed = sc.silent_corrections;
                rep.actions_taken.push(format!(
                    "auto-scrubbed {} stripe(s) ({} healed)",
                    sc.stripes_checked, sc.silent_corrections
                ));
            }
        }

        if pol.auto_trim_free_chunks {
            let tr = self.reclaim_free_space_trim(Some(256))?;
            rep.trimmed_physical_chunks = tr.chunks_punched;
            if tr.chunks_punched > 0 {
                rep.actions_taken.push(format!(
                    "physical TRIM reclaimed {} chunk(s)",
                    tr.chunks_punched
                ));
            }
        }

        rep.final_generation = self.generation;
        Ok(rep)
    }

    pub fn smart_fleet_health(&self) -> SmartFleetReport {
        let mut disks = Vec::with_capacity(self.disk_table.len());
        let mut healthy = 0usize;
        let mut warning = 0usize;
        let mut failing = 0usize;
        for (&slot, entry) in &self.disk_table {
            let path = self.disks.get(&slot).map(|m| m.path.clone());
            let (source, temp, realloc, pending, uncorr, crc, poh) = match &path {
                Some(p) => match try_probe_smartctl(p) {
                    Some((t, r, pe, u, c, po)) => ("smartctl".to_string(), t, r, pe, u, c, po),
                    None => ("pool-telemetry".to_string(), None, 0, 0, 0, 0, None),
                },
                None => ("offline".to_string(), None, 0, 0, 1, 0, None),
            };
            let h = evaluate_smart_health(
                entry.disk_uuid.clone(),
                path.map(|p| p.display().to_string()),
                source,
                temp,
                realloc,
                pending,
                uncorr,
                crc,
                None,
                poh,
            );
            match h.verdict {
                SmartVerdict::Healthy => healthy += 1,
                SmartVerdict::Warning => warning += 1,
                SmartVerdict::PredictiveFailure => failing += 1,
            }
            disks.push(h);
        }
        let overall = if failing > 0 {
            SmartVerdict::PredictiveFailure
        } else if warning > 0 {
            SmartVerdict::Warning
        } else {
            SmartVerdict::Healthy
        };
        SmartFleetReport {
            overall_verdict: overall,
            healthy_disks: healthy,
            warning_disks: warning,
            failing_disks: failing,
            disks,
        }
    }

    // -----------------------------------------------------------------------
    // 8. Per-LUN Intent / QoS Hints (`obr lun`)
    // -----------------------------------------------------------------------

    pub fn define_lun(&mut self, hint: Obr2LunHint) -> Result<()> {
        self.require_writable()?;
        if hint.name.trim().is_empty() {
            return Err(ObrError::InvalidArgument("LUN name cannot be empty".into()));
        }
        let end = hint
            .offset_bytes
            .checked_add(hint.length_bytes)
            .ok_or_else(|| ObrError::InvalidArgument("LUN range overflow".into()))?;
        if hint.length_bytes == 0 || end > self.virtual_size {
            return Err(ObrError::InvalidArgument(format!(
                "LUN '{}' range {}..{end} exceeds pool virtual_size ({})",
                hint.name, hint.offset_bytes, self.virtual_size
            )));
        }
        let mut next_ext = self.ext_meta.clone();
        next_ext.luns.insert(hint.name.clone(), hint);
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )
    }

    pub fn remove_lun(&mut self, name: &str) -> Result<bool> {
        self.require_writable()?;
        if !self.ext_meta.luns.contains_key(name) {
            return Ok(false);
        }
        let mut next_ext = self.ext_meta.clone();
        next_ext.luns.remove(name);
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            None,
            false,
        )?;
        Ok(true)
    }

    pub fn list_luns(&self) -> Vec<Obr2LunHint> {
        self.ext_meta.luns.values().cloned().collect()
    }

    // -----------------------------------------------------------------------
    // 9. Unified Pool Health Model (`obr status`)
    // -----------------------------------------------------------------------

    /// Single authoritative operational health snapshot (`Healthy / Degraded / Critical / Frozen / Fenced`).
    pub fn health_status(&self) -> Obr2HealthReport {
        let sum = self.summary();
        let used = self.used_chunks_per_slot();
        let mut missing_disk_uuids = Vec::new();
        let mut spare_disk_uuids = Vec::new();
        let mut free_chunks = 0u64;
        let mut min_used_pct = 1000u32;
        let mut max_used_pct = 0u32;
        let mut primary_present = 0usize;

        for (&slot, entry) in &self.disk_table {
            if self.ext_meta.spare_slots.contains(&slot) {
                spare_disk_uuids.push(entry.disk_uuid.clone());
            }
            if let Some(member) = self.disks.get(&slot) {
                let u = used.get(&slot).map_or(0, BTreeSet::len) as u64;
                if !self.ext_meta.spare_slots.contains(&slot) {
                    free_chunks = free_chunks.saturating_add(member.total_chunks.saturating_sub(u));
                    let pct_x10 = if member.total_chunks == 0 {
                        0
                    } else {
                        ((u128::from(u) * 1000) / u128::from(member.total_chunks)) as u32
                    };
                    min_used_pct = min_used_pct.min(pct_x10);
                    max_used_pct = max_used_pct.max(pct_x10);
                    primary_present += 1;
                }
            } else {
                missing_disk_uuids.push(entry.disk_uuid.clone());
            }
        }
        let rebalance_skew_percent_x10 = if primary_present >= 2 {
            max_used_pct.saturating_sub(min_used_pct)
        } else {
            0
        };

        let state = if self.fenced {
            PoolHealthState::Fenced
        } else if self.frozen {
            PoolHealthState::Frozen
        } else if sum.redundancy < 0 {
            PoolHealthState::Critical
        } else if !missing_disk_uuids.is_empty()
            || (sum.redundancy as usize) < self.redundancy
            || self.has_stale_members
        {
            PoolHealthState::Degraded
        } else {
            PoolHealthState::Healthy
        };

        Obr2HealthReport {
            state,
            pool_uuid: self.pool_uuid.clone(),
            generation: self.generation,
            block_size: self.block_size,
            virtual_size: self.virtual_size,
            usable_capacity_bytes: sum.usable_capacity,
            configured_redundancy: self.redundancy,
            effective_redundancy: sum.redundancy,
            present_disks: self.disks.len(),
            known_disks: self.disk_table.len(),
            missing_disk_uuids,
            spare_disk_uuids,
            auto_replace_spare: self.ext_meta.auto_replace_spare,
            pinned_profile: self.pinned_profile,
            frozen: self.frozen,
            fenced: self.fenced,
            verify_reads: self.verify_reads,
            free_chunks,
            reserved_free_chunks: self.ext_meta.reserved_free_chunks,
            rebalance_skew_percent_x10,
            snapshot_count: self.ext_meta.snapshots.len(),
            lun_count: self.ext_meta.luns.len(),
            audit: self.ext_meta.audit.clone(),
        }
    }

    // -----------------------------------------------------------------------
    // 11. Portable Membership Map Export (`obr membership export/verify`)
    // -----------------------------------------------------------------------

    pub fn export_membership_map(&self) -> MembershipMap {
        let disks = self
            .disk_table
            .iter()
            .map(|(&slot, entry)| MembershipDiskEntry {
                disk_slot: slot,
                disk_uuid: entry.disk_uuid.clone(),
                total_chunks: entry.total_chunks,
                is_spare: self.ext_meta.spare_slots.contains(&slot),
                last_known_path: self
                    .disks
                    .get(&slot)
                    .map(|m| m.path.display().to_string()),
            })
            .collect();
        MembershipMap {
            format: PoolFormat::Obr2,
            pool_uuid: self.pool_uuid.clone(),
            generation: self.generation,
            redundancy: self.redundancy,
            block_size: self.block_size,
            virtual_size: self.virtual_size,
            pinned_profile: self.pinned_profile,
            frozen: self.frozen,
            verify_reads: self.verify_reads,
            disks,
            snapshot_names: self.ext_meta.snapshots.keys().cloned().collect(),
        }
    }

    // -----------------------------------------------------------------------
    // 12 & 14. Maintenance Freeze/Thaw & Paranoid `--verify-reads` Policy
    // -----------------------------------------------------------------------

    /// Enter persistent maintenance freeze mode (`obr freeze`): zero writes/gen bumps permitted until `thaw()`.
    pub fn freeze(&mut self) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: pool FROZEN for maintenance", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            Some((true, self.pinned_profile, self.verify_reads)),
            false,
        )
    }

    /// Leave maintenance freeze mode (`obr thaw`): re-enables normal CoW writes & lifecycle operations.
    pub fn thaw(&mut self) -> Result<()> {
        self.require_writable_allow_frozen()?;
        if !self.frozen {
            return Ok(());
        }
        let mut next_ext = self.ext_meta.clone();
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: pool THAWED (writes re-enabled)", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            Some((false, self.pinned_profile, self.verify_reads)),
            true,
        )
    }

    /// Persist or toggle paranoid `VerifyAllShards` read policy (`--verify-reads`).
    pub fn set_verify_reads(&mut self, enabled: bool) -> Result<()> {
        self.require_writable()?;
        let mut next_ext = self.ext_meta.clone();
        push_audit_event(
            &mut next_ext.audit.recent_events,
            format!("gen {}: verify_reads={enabled}", self.generation + 1),
        );
        self.commit_generation_full(
            self.generation + 1,
            self.stripes.clone(),
            self.redundancy,
            self.disk_table.clone(),
            &[],
            &BTreeSet::new(),
            None,
            Some(next_ext),
            Some((self.frozen, self.pinned_profile, enabled)),
            false,
        )
    }

    // -----------------------------------------------------------------------
    // 13. Full Pool-Wide Block-Size Migration (Honest Clean Rewrite)
    // -----------------------------------------------------------------------

    /// Perform a full, verified pool-wide migration to a new `block_size` on fresh target disks.
    ///
    /// Never half-mixes block sizes inside one pool: reads the entire logical address space of
    /// `self` and writes non-zero blocks into a brand-new `OBR2` pool with `new_block_size`,
    /// verifying every migrated block byte-for-byte before returning.
    pub fn migrate_block_size<P: AsRef<Path>>(
        &self,
        target_disks: &[P],
        new_block_size: u32,
        target_redundancy: Option<usize>,
    ) -> Result<BlockSizeMigrationReport> {
        if new_block_size < 4096
            || new_block_size > MAX_OBR2_BLOCK_SIZE
            || !new_block_size.is_power_of_two()
        {
            return Err(ObrError::InvalidArgument(format!(
                "Invalid target block_size {new_block_size}"
            )));
        }
        if !self.wide_stripes.is_empty() {
            return Err(ObrError::InvalidArgument(
                "Pool-wide block-size migration operates on byte-addressable pools (k=1 block stripes)"
                    .into(),
            ));
        }
        let red = target_redundancy.unwrap_or(self.redundancy);
        let aligned_vsize = self
            .virtual_size
            .div_ceil(u64::from(new_block_size))
            .saturating_mul(u64::from(new_block_size));
        let mut dst = Obr2Pool::create(
            target_disks,
            red,
            new_block_size,
            Some(aligned_vsize),
            self.fsync,
        )?;

        // Collect every distinct destination block index overlapping any allocated source block.
        let src_bs = u64::from(self.block_size);
        let dst_bs = u64::from(new_block_size);
        let mut dst_blocks: BTreeSet<u64> = BTreeSet::new();
        for &src_blk in self.stripes.keys() {
            let start = src_blk.saturating_mul(src_bs);
            let end = start.saturating_add(src_bs);
            let d0 = start / dst_bs;
            let d1 = end.saturating_sub(1) / dst_bs;
            for db in d0..=d1 {
                dst_blocks.insert(db);
            }
        }

        let mut logical_bytes_migrated = 0u64;
        for db in &dst_blocks {
            let off = db.saturating_mul(dst_bs);
            let read_len = (self.virtual_size.saturating_sub(off)).min(dst_bs) as usize;
            let mut buf = self.read_bytes(off, read_len)?;
            buf.resize(dst_bs as usize, 0);
            dst.write_bytes(off, &buf)?;
            logical_bytes_migrated = logical_bytes_migrated.saturating_add(dst_bs);
        }

        // Byte-for-byte verification across every migrated block!
        for db in &dst_blocks {
            let off = db.saturating_mul(dst_bs);
            let read_len = (self.virtual_size.saturating_sub(off)).min(dst_bs) as usize;
            let mut expected = self.read_bytes(off, read_len)?;
            expected.resize(dst_bs as usize, 0);
            let actual = dst.read_bytes(off, dst_bs as usize)?;
            if actual != expected {
                return Err(ObrError::Integrity(format!(
                    "Block-size migration verification mismatch at offset {off}"
                )));
            }
        }

        Ok(BlockSizeMigrationReport {
            source_pool_uuid: self.pool_uuid.clone(),
            target_pool_uuid: dst.pool_uuid().to_string(),
            old_block_size: self.block_size,
            new_block_size,
            target_redundancy: red,
            virtual_size: dst.virtual_size(),
            logical_bytes_migrated,
            verified_byte_for_byte: true,
        })
    }
}

// ---------------------------------------------------------------------------
// 11 (Verify). Rehydrate / Verify Moved Drives Against Exported MembershipMap
// ---------------------------------------------------------------------------

/// Verify a set of disks on a new host against a previously exported [`MembershipMap`].
pub fn verify_membership_map<P: AsRef<Path>>(
    disk_paths: &[P],
    expected: &MembershipMap,
) -> Result<MembershipVerifyReport> {
    let pool = Obr2Pool::open(disk_paths, Obr2OpenOptions::read_only())?;
    let mut notes = Vec::new();
    let expected_uuids: BTreeSet<String> = expected
        .disks
        .iter()
        .map(|d| d.disk_uuid.clone())
        .collect();
    let observed_uuids: BTreeSet<String> = pool
        .disks
        .values()
        .map(|d| d.disk_uuid.clone())
        .collect();

    let missing_uuids: Vec<String> = expected_uuids
        .difference(&observed_uuids)
        .cloned()
        .collect();
    let extra_uuids: Vec<String> = observed_uuids
        .difference(&expected_uuids)
        .cloned()
        .collect();

    if pool.pool_uuid() != expected.pool_uuid {
        notes.push(format!(
            "Pool UUID mismatch: expected {}, got {}",
            expected.pool_uuid,
            pool.pool_uuid()
        ));
    }
    if pool.generation() < expected.generation {
        notes.push(format!(
            "Observed generation {} is OLDER than exported generation {} (possible stale disk subset!)",
            pool.generation(),
            expected.generation
        ));
    } else if pool.generation() > expected.generation {
        notes.push(format!(
            "Observed generation {} is newer than exported generation {}",
            pool.generation(),
            expected.generation
        ));
    }
    if !missing_uuids.is_empty() {
        notes.push(format!("Missing {} expected member disk(s)", missing_uuids.len()));
    }
    if !extra_uuids.is_empty() {
        notes.push(format!("Found {} additional member disk(s)", extra_uuids.len()));
    }

    let matches = pool.pool_uuid() == expected.pool_uuid
        && pool.generation() >= expected.generation
        && missing_uuids.is_empty();

    Ok(MembershipVerifyReport {
        matches,
        pool_uuid: pool.pool_uuid().to_string(),
        expected_generation: expected.generation,
        observed_generation: pool.generation(),
        missing_uuids,
        extra_uuids,
        notes,
    })
}

// ---------------------------------------------------------------------------
// 18. One-Shot Verified OBR1 -> OBR2 Migration (`obr migrate-obr1`)
// ---------------------------------------------------------------------------

/// Safely migrate an existing `OBR1` pool (opened STRICTLY READ-ONLY!) into a brand-new `OBR2` pool,
/// reconstructing any degraded/bit-rotted stripes during copy and verifying every stripe byte-for-byte!
pub fn migrate_obr1_to_obr2<P1: AsRef<Path>, P2: AsRef<Path>>(
    obr1_disks: &[P1],
    target_obr2_disks: &[P2],
    target_redundancy: Option<usize>,
    target_profile: Option<Obr2Profile>,
    verify: bool,
    fsync: bool,
) -> Result<MigrationReport> {
    let src = Obr1Pool::open(obr1_disks, Obr1OpenOptions::read_only())?;
    let src_sum = src.summary();
    let bs = src.block_size();
    let vsize = src.virtual_size();

    let (mut dst, red) = if let Some(prof) = target_profile {
        let (p, rec) = Obr2Pool::create_with_profile(
            target_obr2_disks,
            prof,
            Some(bs),
            Some(vsize),
            fsync,
        )?;
        (p, rec.redundancy)
    } else {
        let r = target_redundancy.unwrap_or(src_sum.configured_redundancy);
        let p = Obr2Pool::create(target_obr2_disks, r, bs, Some(vsize), fsync)?;
        (p, r)
    };

    let stripe_ids = src.stripe_ids();
    let mut batch: Vec<(u64, Vec<Vec<u8>>)> = Vec::with_capacity(stripe_ids.len());
    let mut logical_bytes = 0u64;
    let mut healed_during_copy = 0usize;

    for sid in stripe_ids {
        let (blocks, notes) = src.read_stripe(sid)?;
        healed_during_copy += notes.iter().filter(|n| n.contains("BIT-ROT")).count();
        logical_bytes = logical_bytes.saturating_add((blocks.len() as u64) * u64::from(bs));
        batch.push((sid, blocks));
    }

    dst.write_stripes_batch(&batch)?;

    if verify {
        for (sid, expected) in &batch {
            let (actual, _) = dst.read_stripe(*sid)?;
            if &actual != expected {
                return Err(ObrError::Integrity(format!(
                    "OBR1 -> OBR2 migration verification mismatch on stripe {sid}"
                )));
            }
        }
    }

    Ok(MigrationReport {
        source_pool_uuid: src_sum.pool_uuid,
        target_pool_uuid: dst.pool_uuid().to_string(),
        source_format: PoolFormat::Obr1,
        target_format: PoolFormat::Obr2,
        target_redundancy: red,
        block_size: bs,
        stripes_copied: batch.len(),
        logical_bytes_copied: logical_bytes,
        source_bitrot_healed_during_copy: healed_during_copy,
        verified_byte_for_byte: verify,
    })
}
