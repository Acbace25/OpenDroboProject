//! Btrfs-class operational capabilities for `OBR2`:
//!
//! 1. **Per-Dataset `send` / `receive`** (`send_dataset_snapshot_stream`, `receive_dataset_snapshot_stream`)
//! 2. **CoW Defragmentation, Live Re-Compression & Wide-Stripe Coalescing** (`defragment_pool`)
//! 3. **Out-of-Band Deduplication Sweep** (`dedup_sweep` — like Btrfs `bees` / `duperemove`)
//! 4. **Filtered / Capped Balance** (`rebalance_filtered` — like `btrfs balance start -dusage=... -dlimit=...`)
//! 5. **Server-Side O(1) Reflink Block-Range Copy** (`reflink_copy_range` — like `cp --reflink=always`)
//! 6. **Detailed `btrfs fi usage`-Style Space & Fragmentation Report** (`space_usage_report`)

use std::collections::{BTreeMap, BTreeSet};
use std::io::{Read, Write};
use std::time::{Duration, Instant};

use ring::digest;
use serde::{Deserialize, Serialize};

use crate::crypto::hex_encode;
use crate::datasets::{ChecksumAlgo, DatasetCreateConfig};
use crate::error::{ObrError, Result};
use crate::obr2::{
    Obr2BlockAuth, Obr2DedupEntry, Obr2Pool, Obr2Stripe, Obr2StripeMode, SlotAllocator,
};
use crate::parity::crc32c;
use crate::replication::{
    ReceiveStreamReport, ReplicationHeader, SendStreamReport, OBR2_SEND_MAGIC, OBR2_SEND_VERSION,
};

const REC_WRITE_STRIPE: u8 = 0x01;
const REC_DELETE_STRIPE: u8 = 0x02;
const REC_TRAILER: u8 = 0xFF;

// ---------------------------------------------------------------------------
// Public Reports
// ---------------------------------------------------------------------------

/// `btrfs filesystem usage`-style pool space & fragmentation breakdown (`obr usage`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SpaceUsageReport {
    pub raw_capacity_bytes: u64,
    pub usable_capacity_bytes: u64,
    pub allocated_physical_bytes: u64,
    pub unallocated_physical_bytes: u64,
    pub root_data_mirror_bytes: u64,
    pub root_data_cauchy_bytes: u64,
    pub parity_overhead_bytes: u64,
    pub metadata_replica_bytes: u64,
    pub snapshot_unique_bytes: u64,
    pub datasets_logical_bytes: u64,
    pub datasets_count: usize,
    pub compression_saved_bytes: u64,
    pub dedup_saved_bytes: u64,
    /// Percentage of adjacent logical stripes with non-contiguous physical chunk layout (tenths of a percent).
    pub fragmentation_percent_x10: u32,
    /// Spread between heaviest-used and lightest-used primary disk (tenths of a percent).
    pub disk_skew_percent_x10: u32,
}

/// Result of CoW defragmentation, retroactive re-compression, and optional wide-stripe coalescing (`obr defrag`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DefragReport {
    pub stripes_defragged: usize,
    pub extents_coalesced: usize,
    pub blocks_recompressed: usize,
    pub bytes_saved_recompression: u64,
    pub fragmentation_before_x10: u32,
    pub fragmentation_after_x10: u32,
    pub generation: u64,
}

/// Result of an out-of-band `SHA-256` deduplication sweep (`obr dedup sweep`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DedupSweepReport {
    pub stripes_scanned: usize,
    pub unique_hashes: usize,
    pub duplicate_stripes_collapsed: usize,
    pub physical_chunks_freed: u64,
    pub bytes_reclaimed: u64,
    pub generation: u64,
}

/// Result of a Btrfs-style filtered & capped balance (`obr rebalance --overloaded-pct ...`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct FilteredBalanceReport {
    pub stripes_evaluated: usize,
    pub stripes_moved: usize,
    pub stripes_skipped: usize,
    pub bytes_moved: u64,
    pub skew_before_x10: u32,
    pub skew_after_x10: u32,
    pub generation: u64,
}

/// Result of a server-side O(1) CoW reflink block-range clone (`obr reflink`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ReflinkReport {
    pub source_dataset: Option<String>,
    pub dest_dataset: Option<String>,
    pub source_start_block: u64,
    pub dest_start_block: u64,
    pub blocks_reflinked: u64,
    pub zero_blocks_skipped: u64,
    pub physical_chunks_allocated: u64,
    pub generation: u64,
}

// ---------------------------------------------------------------------------
// Fragmentation Helper
// ---------------------------------------------------------------------------

fn compute_fragmentation_x10(stripes: &BTreeMap<u64, Obr2Stripe>) -> u32 {
    if stripes.len() < 2 {
        return 0;
    }
    let mut pairs = 0u64;
    let mut non_contig = 0u64;
    let mut prev: Option<(u64, u16, u64)> = None; // (end_sid, first_slot, first_chunk)
    for (&sid, st) in stripes {
        if let Some(first_col) = st.cols.first() {
            if let Some((prev_end, p_slot, p_chunk)) = prev {
                if sid == prev_end {
                    pairs += 1;
                    let is_contig =
                        first_col.disk_slot == p_slot && first_col.chunk == p_chunk + 1;
                    if !is_contig {
                        non_contig += 1;
                    }
                }
            }
            prev = Some((sid + u64::from(st.k), first_col.disk_slot, first_col.chunk));
        }
    }
    if pairs == 0 {
        return 0;
    }
    ((non_contig * 1000) / pairs) as u32
}

// ---------------------------------------------------------------------------
// Obr2Pool Btrfs-Class Operational Methods
// ---------------------------------------------------------------------------

impl Obr2Pool {
    /// Compute a complete `btrfs filesystem usage`-style space & fragmentation breakdown (`obr usage`).
    pub fn space_usage_report(&self) -> SpaceUsageReport {
        let bs = u64::from(self.block_size);
        let used = self.used_chunks_per_slot();
        let mut raw_bytes = 0u64;
        let mut alloc_phys = 0u64;
        for (&slot, entry) in &self.disk_table {
            if !self.ext_meta.spare_slots.contains(&slot) {
                raw_bytes = raw_bytes.saturating_add(entry.total_chunks.saturating_mul(bs));
                let u = used.get(&slot).map_or(0, BTreeSet::len) as u64;
                alloc_phys = alloc_phys.saturating_add(u.saturating_mul(bs));
            }
        }
        let usable = self.usable_capacity_bytes();
        let unalloc_phys = raw_bytes.saturating_sub(alloc_phys);

        let mut mirror_bytes = 0u64;
        let mut cauchy_bytes = 0u64;
        let mut parity_bytes = 0u64;
        let mut live_chunks: BTreeSet<(u16, u64)> = BTreeSet::new();
        for st in self.stripes.values() {
            let data_b = u64::from(st.k).saturating_mul(bs);
            let total_col_b = (st.cols.len() as u64).saturating_mul(bs);
            match st.mode {
                Obr2StripeMode::Mirror => mirror_bytes = mirror_bytes.saturating_add(data_b),
                Obr2StripeMode::CauchyRs => cauchy_bytes = cauchy_bytes.saturating_add(data_b),
            }
            parity_bytes = parity_bytes.saturating_add(total_col_b.saturating_sub(data_b));
            for c in &st.cols {
                live_chunks.insert((c.disk_slot, c.chunk));
            }
        }

        let mut snap_uniq_chunks: BTreeSet<(u16, u64)> = BTreeSet::new();
        for snap in self.ext_meta.snapshots.values() {
            for st in snap.stripes.values() {
                for c in &st.cols {
                    if !live_chunks.contains(&(c.disk_slot, c.chunk)) {
                        snap_uniq_chunks.insert((c.disk_slot, c.chunk));
                    }
                }
            }
        }

        let datasets_logical_bytes: u64 = self
            .list_datasets()
            .into_iter()
            .map(|d| d.used_logical_bytes)
            .sum();

        let svc = self.data_services_status();
        let health = self.health_status();
        SpaceUsageReport {
            raw_capacity_bytes: raw_bytes,
            usable_capacity_bytes: usable,
            allocated_physical_bytes: alloc_phys,
            unallocated_physical_bytes: unalloc_phys,
            root_data_mirror_bytes: mirror_bytes,
            root_data_cauchy_bytes: cauchy_bytes,
            parity_overhead_bytes: parity_bytes,
            metadata_replica_bytes: (self.committed_meta_chunks.len() as u64).saturating_mul(bs),
            snapshot_unique_bytes: (snap_uniq_chunks.len() as u64).saturating_mul(bs),
            datasets_logical_bytes,
            datasets_count: self.ext_meta.datasets.len(),
            compression_saved_bytes: svc.compression_saved_bytes,
            dedup_saved_bytes: svc.dedup_saved_bytes,
            fragmentation_percent_x10: compute_fragmentation_x10(&self.stripes),
            disk_skew_percent_x10: health.rebalance_skew_percent_x10,
        }
    }

    /// CoW Defragmentation, retroactive re-compression (`btrfs fi defrag -czstd`), and optional
    /// wide-stripe coalescing (`k=1` Mirror runs -> wide `CauchyRs(k, t)` stripes) in ONE atomic generation!
    pub fn defragment_pool(
        &mut self,
        recompress: bool,
        coalesce_wide: bool,
    ) -> Result<DefragReport> {
        self.require_writable()?;
        let frag_before = compute_fragmentation_x10(&self.stripes);
        if self.stripes.is_empty() {
            return Ok(DefragReport {
                stripes_defragged: 0,
                extents_coalesced: 0,
                blocks_recompressed: 0,
                bytes_saved_recompression: 0,
                fragmentation_before_x10: frag_before,
                fragmentation_after_x10: frag_before,
                generation: self.generation,
            });
        }

        let bs = u64::from(self.block_size);
        let old_comp_saved: u64 = self
            .ext_meta
            .compressed_blocks
            .values()
            .map(|&cl| bs.saturating_sub(u64::from(cl)))
            .sum();

        let primary_present = self
            .disks
            .keys()
            .filter(|s| !self.ext_meta.spare_slots.contains(s))
            .count();
        let max_k = if coalesce_wide && self.ext_meta.adaptive_striping {
            primary_present.saturating_sub(self.redundancy).clamp(1, 8)
        } else {
            1
        };

        // Read all logical stripes in ascending order
        let ordered_ids: Vec<u64> = self.stripes.keys().copied().collect();
        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes: BTreeMap<u64, Obr2Stripe> = BTreeMap::new();
        let mut next_ext = self.ext_meta.clone();
        let mut nonce = next_ext.nonce_counter;
        let codec = next_ext.compression;
        let cksum = next_ext.checksum_algo;

        let mut stripes_defragged = 0usize;
        let mut extents_coalesced = 0usize;
        let mut blocks_recompressed = 0usize;

        let mut i = 0usize;
        while i < ordered_ids.len() {
            let sid = ordered_ids[i];
            let entry = &self.stripes[&sid];

            // Try coalescing a contiguous run of `k == 1` Mirror stripes into wide `CauchyRs(run, t)`!
            if max_k >= 2 && entry.k == 1 {
                let mut run = 1usize;
                while run < max_k && i + run < ordered_ids.len() {
                    let next_sid = ordered_ids[i + run];
                    if next_sid == sid + (run as u64) && self.stripes[&next_sid].k == 1 {
                        run += 1;
                    } else {
                        break;
                    }
                }
                if run >= 2 {
                    let mut plain_blocks = Vec::with_capacity(run);
                    for r in 0..run {
                        let r_sid = ordered_ids[i + r];
                        let (blks, _) = self.read_stripe(r_sid)?;
                        plain_blocks.push(blks.into_iter().next().unwrap());
                        next_ext.stripe_auth_tags.remove(&format!("{r_sid}:0"));
                        next_ext.compressed_blocks.remove(&format!("{r_sid}:0"));
                        next_ext.block_sha256.remove(&format!("{r_sid}:0"));
                    }
                    let refs: Vec<&[u8]> = plain_blocks.iter().map(Vec::as_slice).collect();
                    let staged = self.stage_transformed_blocks_generic(
                        sid,
                        &refs,
                        self.redundancy,
                        codec,
                        cksum,
                        None,
                        &mut alloc,
                        &mut nonce,
                        &mut next_ext.stripe_auth_tags,
                        &mut next_ext.compressed_blocks,
                        &mut next_ext.block_sha256,
                    )?;
                    next_stripes.insert(sid, staged);
                    extents_coalesced += 1;
                    stripes_defragged += run;
                    if recompress && codec.zstd_level().is_some() {
                        blocks_recompressed += run;
                    }
                    i += run;
                    continue;
                }
            }

            if recompress {
                let (plain_blocks, _) = self.read_stripe(sid)?;
                let was_comp = next_ext.compressed_blocks.contains_key(&format!("{sid}:0"));
                let refs: Vec<&[u8]> = plain_blocks.iter().map(Vec::as_slice).collect();
                let staged = self.stage_transformed_blocks_generic(
                    sid,
                    &refs,
                    self.redundancy,
                    codec,
                    cksum,
                    None,
                    &mut alloc,
                    &mut nonce,
                    &mut next_ext.stripe_auth_tags,
                    &mut next_ext.compressed_blocks,
                    &mut next_ext.block_sha256,
                )?;
                if !was_comp && next_ext.compressed_blocks.contains_key(&format!("{sid}:0")) {
                    blocks_recompressed += plain_blocks.len();
                }
                next_stripes.insert(sid, staged);
            } else {
                let (raw_blocks, _) = self.read_stripe_raw_entry(sid, entry)?;
                let refs: Vec<&[u8]> = raw_blocks.iter().map(Vec::as_slice).collect();
                let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
                next_stripes.insert(sid, staged);
            }
            stripes_defragged += 1;
            i += 1;
        }
        next_ext.nonce_counter = nonce;

        let new_comp_saved: u64 = next_ext
            .compressed_blocks
            .values()
            .map(|&cl| bs.saturating_sub(u64::from(cl)))
            .sum();
        let frag_after = compute_fragmentation_x10(&next_stripes);

        next_ext.audit.recent_events.push(format!(
            "gen {}: defrag {} stripes (coalesced={}, recompressed={}, frag {:.1}%->{:.1}%)",
            self.generation + 1,
            stripes_defragged,
            extents_coalesced,
            blocks_recompressed,
            f64::from(frag_before) / 10.0,
            f64::from(frag_after) / 10.0,
        ));
        if next_ext.audit.recent_events.len() > 32 {
            let drain = next_ext.audit.recent_events.len() - 32;
            next_ext.audit.recent_events.drain(..drain);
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
        self.arc_cache.clear();

        Ok(DefragReport {
            stripes_defragged,
            extents_coalesced,
            blocks_recompressed,
            bytes_saved_recompression: new_comp_saved.saturating_sub(old_comp_saved),
            fragmentation_before_x10: frag_before,
            fragmentation_after_x10: frag_after,
            generation: self.generation,
        })
    }

    /// Out-of-band `SHA-256` deduplication sweep across all committed `k=1` stripes (like Btrfs `bees`/`duperemove`).
    ///
    /// Works even when inline `dedup_enabled` is `false` (zero write-path hashing overhead!) AND works
    /// safely on encrypted + compressed pools by preserving canonical `aad_stripe_id` bindings!
    pub fn dedup_sweep(&mut self) -> Result<DedupSweepReport> {
        self.require_writable()?;
        let bs = u64::from(self.block_size);
        let mut next_stripes = self.stripes.clone();
        let mut next_ext = self.ext_meta.clone();

        // Map plaintext SHA-256 -> (canonical_sid, canonical_stripe, canonical_auth, canonical_comp_len, canonical_sha)
        let mut seen: BTreeMap<
            String,
            (u64, Obr2Stripe, Option<Obr2BlockAuth>, Option<u32>, Option<String>),
        > = BTreeMap::new();

        let mut scanned = 0usize;
        let mut collapsed = 0usize;
        let mut chunks_freed = 0u64;

        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for sid in ids {
            let entry = self.stripes[&sid].clone();
            if entry.k != 1 {
                continue;
            }
            scanned += 1;
            let (blocks, _) = self.read_stripe(sid)?;
            let hash = hex_encode(digest::digest(&digest::SHA256, &blocks[0]).as_ref());
            let key = format!("{sid}:0");

            if let Some((canon_sid, canon_st, canon_auth, canon_comp, canon_sha)) = seen.get(&hash)
            {
                // Already sharing identical physical chunks? Skip!
                if entry.cols == canon_st.cols {
                    continue;
                }
                if entry.t != canon_st.t {
                    continue;
                }
                chunks_freed = chunks_freed.saturating_add(entry.cols.len() as u64);
                next_stripes.insert(sid, canon_st.clone());
                if let Some(auth) = canon_auth {
                    next_ext.stripe_auth_tags.insert(
                        key.clone(),
                        Obr2BlockAuth {
                            nonce_epoch: auth.nonce_epoch,
                            tag_hex: auth.tag_hex.clone(),
                            aad_stripe_id: Some(auth.aad_stripe_id.unwrap_or(*canon_sid)),
                        },
                    );
                } else {
                    next_ext.stripe_auth_tags.remove(&key);
                }
                if let Some(clen) = canon_comp {
                    next_ext.compressed_blocks.insert(key.clone(), *clen);
                } else {
                    next_ext.compressed_blocks.remove(&key);
                }
                if let Some(sh) = canon_sha {
                    next_ext.block_sha256.insert(key, sh.clone());
                }
                next_ext.dedup_table.insert(
                    hash.clone(),
                    Obr2DedupEntry {
                        cols: canon_st.cols.clone(),
                        t: canon_st.t,
                        block_auth: canon_auth.as_ref().map(|a| Obr2BlockAuth {
                            nonce_epoch: a.nonce_epoch,
                            tag_hex: a.tag_hex.clone(),
                            aad_stripe_id: Some(a.aad_stripe_id.unwrap_or(*canon_sid)),
                        }),
                        compressed_len: *canon_comp,
                    },
                );
                collapsed += 1;
            } else {
                let auth = next_ext.stripe_auth_tags.get(&key).cloned();
                let comp = next_ext.compressed_blocks.get(&key).copied();
                let sha = next_ext.block_sha256.get(&key).cloned();
                seen.insert(hash, (sid, entry, auth, comp, sha));
            }
        }

        if collapsed > 0 {
            next_ext.audit.recent_events.push(format!(
                "gen {}: out-of-band dedup sweep collapsed {} duplicate stripe(s) ({} chunks freed)",
                self.generation + 1,
                collapsed,
                chunks_freed
            ));
            if next_ext.audit.recent_events.len() > 32 {
                let drain = next_ext.audit.recent_events.len() - 32;
                next_ext.audit.recent_events.drain(..drain);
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
            self.arc_cache.clear();
        }

        Ok(DedupSweepReport {
            stripes_scanned: scanned,
            unique_hashes: seen.len(),
            duplicate_stripes_collapsed: collapsed,
            physical_chunks_freed: chunks_freed,
            bytes_reclaimed: chunks_freed.saturating_mul(bs),
            generation: self.generation,
        })
    }

    /// Btrfs-style filtered & capped balance (`obr rebalance --overloaded-pct ... --max-stripes ...`).
    ///
    /// Moves ONLY stripes touching disks at or above `min_disk_usage_pct` (and/or matching `only_redundancy`),
    /// capped at `max_stripes` with optional `max_bandwidth_mbps` pacing!
    pub fn rebalance_filtered(
        &mut self,
        min_disk_usage_pct: Option<u32>,
        max_stripes: Option<usize>,
        only_redundancy: Option<usize>,
        max_bandwidth_mbps: Option<u64>,
    ) -> Result<FilteredBalanceReport> {
        self.require_writable()?;
        let skew_before = self.health_status().rebalance_skew_percent_x10;
        let used = self.used_chunks_per_slot();

        let overloaded_slots: BTreeSet<u16> = if let Some(thresh) = min_disk_usage_pct {
            self.disks
                .iter()
                .filter_map(|(&slot, m)| {
                    if self.ext_meta.spare_slots.contains(&slot) || m.total_chunks == 0 {
                        return None;
                    }
                    let u = used.get(&slot).map_or(0, BTreeSet::len) as u64;
                    let pct = ((u128::from(u) * 100) / u128::from(m.total_chunks)) as u32;
                    (pct >= thresh).then_some(slot)
                })
                .collect()
        } else {
            self.disks.keys().copied().collect()
        };

        let bs = u64::from(self.block_size);
        let limit = max_stripes.unwrap_or(usize::MAX);
        let max_bps = max_bandwidth_mbps.unwrap_or(0).saturating_mul(1024 * 1024);
        let started = Instant::now();

        let mut alloc = SlotAllocator::from_pool(self, None);
        let mut next_stripes = self.stripes.clone();
        let mut evaluated = 0usize;
        let mut moved = 0usize;
        let mut skipped = 0usize;
        let mut bytes_moved = 0u64;

        let ids: Vec<u64> = self.stripes.keys().copied().collect();
        for id in ids {
            evaluated += 1;
            let entry = &self.stripes[&id];
            let touches_hot = entry
                .cols
                .iter()
                .any(|c| overloaded_slots.contains(&c.disk_slot));
            let red_ok = only_redundancy.map_or(true, |r| usize::from(entry.t) == r);
            if !touches_hot || !red_ok || moved >= limit {
                skipped += 1;
                continue;
            }
            let (raw_blocks, _) = self.read_stripe_raw_entry(id, entry)?;
            let refs: Vec<&[u8]> = raw_blocks.iter().map(Vec::as_slice).collect();
            let staged = self.stage_stripe_with_alloc(&refs, self.redundancy, &mut alloc)?;
            let mb = (staged.cols.len() as u64).saturating_mul(bs);
            bytes_moved = bytes_moved.saturating_add(mb);
            if max_bps > 0 {
                let target_ms = bytes_moved.saturating_mul(1000) / max_bps;
                let elapsed_ms = started.elapsed().as_millis() as u64;
                if target_ms > elapsed_ms {
                    std::thread::sleep(Duration::from_millis((target_ms - elapsed_ms).min(100)));
                }
            }
            next_stripes.insert(id, staged);
            moved += 1;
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
                None,
                None,
                false,
            )?;
        }
        let skew_after = self.health_status().rebalance_skew_percent_x10;
        Ok(FilteredBalanceReport {
            stripes_evaluated: evaluated,
            stripes_moved: moved,
            stripes_skipped: skipped,
            bytes_moved,
            skew_before_x10: skew_before,
            skew_after_x10: skew_after,
            generation: self.generation,
        })
    }

    /// Server-side O(1) CoW Reflink block-range copy (`cp --reflink=always` semantics!).
    ///
    /// Zero-copy clones `block_count` single-block stripes from `(src_dataset, src_start_blk)` to
    /// `(dst_dataset, dst_start_blk)` — works within a dataset, across datasets, or between root & dataset
    /// with ZERO physical chunk allocations while staying 100% CoW-safe & encryption-safe!
    pub fn reflink_copy_range(
        &mut self,
        src_dataset: Option<&str>,
        src_start_blk: u64,
        dst_dataset: Option<&str>,
        dst_start_blk: u64,
        block_count: u64,
    ) -> Result<ReflinkReport> {
        self.require_writable()?;
        if block_count == 0 {
            return Ok(ReflinkReport {
                source_dataset: src_dataset.map(str::to_string),
                dest_dataset: dst_dataset.map(str::to_string),
                source_start_block: src_start_blk,
                dest_start_block: dst_start_blk,
                blocks_reflinked: 0,
                zero_blocks_skipped: 0,
                physical_chunks_allocated: 0,
                generation: self.generation,
            });
        }
        let bs = u64::from(self.block_size);
        let src_vsize = match src_dataset {
            None => self.virtual_size,
            Some(name) => self
                .ext_meta
                .datasets
                .get(name)
                .ok_or_else(|| ObrError::InvalidArgument(format!("Source dataset '{name}' not found")))?
                .virtual_size,
        };
        let dst_vsize = match dst_dataset {
            None => self.virtual_size,
            Some(name) => {
                let d = self.ext_meta.datasets.get(name).ok_or_else(|| {
                    ObrError::InvalidArgument(format!("Destination dataset '{name}' not found"))
                })?;
                if d.read_only {
                    return Err(ObrError::ReadOnly(format!(
                        "Destination dataset '{name}' is read-only"
                    )));
                }
                d.virtual_size
            }
        };
        if src_start_blk.saturating_add(block_count).saturating_mul(bs) > src_vsize {
            return Err(ObrError::InvalidArgument(
                "Reflink source range exceeds source virtual_size".into(),
            ));
        }
        if dst_start_blk.saturating_add(block_count).saturating_mul(bs) > dst_vsize {
            return Err(ObrError::InvalidArgument(
                "Reflink destination range exceeds destination virtual_size".into(),
            ));
        }

        // Snapshot source entries BEFORE mutating (supports overlapping self-reflink cleanly!)
        let mut captured: Vec<(
            u64,
            Option<(Obr2Stripe, Option<Obr2BlockAuth>, Option<u32>, Option<String>)>,
        )> = Vec::with_capacity(block_count as usize);

        for i in 0..block_count {
            let s_blk = src_start_blk + i;
            let s_key = format!("{s_blk}:0");
            let item = match src_dataset {
                None => self.stripes.get(&s_blk).map(|st| {
                    (
                        st.clone(),
                        self.ext_meta.stripe_auth_tags.get(&s_key).cloned(),
                        self.ext_meta.compressed_blocks.get(&s_key).copied(),
                        self.ext_meta.block_sha256.get(&s_key).cloned(),
                    )
                }),
                Some(sname) => {
                    let ds = &self.ext_meta.datasets[sname];
                    ds.stripes.get(&s_blk).map(|st| {
                        (
                            st.clone(),
                            ds.stripe_auth_tags.get(&s_key).cloned(),
                            ds.compressed_blocks.get(&s_key).copied(),
                            ds.block_sha256.get(&s_key).cloned(),
                        )
                    })
                }
            };
            if let Some((ref st, _, _, _)) = item {
                if st.k != 1 {
                    return Err(ObrError::InvalidArgument(format!(
                        "Reflink requires single-block stripes (source block {s_blk} has k={})",
                        st.k
                    )));
                }
            }
            captured.push((s_blk, item));
        }

        let mut next_root = self.stripes.clone();
        let mut next_ext = self.ext_meta.clone();
        let mut reflinked = 0u64;
        let mut zeros = 0u64;

        for (i, (orig_s_blk, maybe)) in captured.into_iter().enumerate() {
            let d_blk = dst_start_blk + (i as u64);
            let d_key = format!("{d_blk}:0");
            match maybe {
                None => {
                    zeros += 1;
                    match dst_dataset {
                        None => {
                            next_root.remove(&d_blk);
                            next_ext.stripe_auth_tags.remove(&d_key);
                            next_ext.compressed_blocks.remove(&d_key);
                            next_ext.block_sha256.remove(&d_key);
                        }
                        Some(dname) => {
                            let ds = next_ext.datasets.get_mut(dname).unwrap();
                            ds.stripes.remove(&d_blk);
                            ds.stripe_auth_tags.remove(&d_key);
                            ds.compressed_blocks.remove(&d_key);
                            ds.block_sha256.remove(&d_key);
                        }
                    }
                }
                Some((st, auth, comp, sha)) => {
                    reflinked += 1;
                    let bound_auth = auth.map(|a| Obr2BlockAuth {
                        nonce_epoch: a.nonce_epoch,
                        tag_hex: a.tag_hex,
                        aad_stripe_id: Some(a.aad_stripe_id.unwrap_or(orig_s_blk)),
                    });
                    // Register a dedup marker when reflinking on root so `validate_obr2_state` allows shared root chunks
                    if dst_dataset.is_none() {
                        next_ext.dedup_table.insert(
                            format!("reflink:{orig_s_blk}->{d_blk}"),
                            Obr2DedupEntry {
                                cols: st.cols.clone(),
                                t: st.t,
                                block_auth: bound_auth.clone(),
                                compressed_len: comp,
                            },
                        );
                        next_root.insert(d_blk, st);
                        if let Some(a) = bound_auth {
                            next_ext.stripe_auth_tags.insert(d_key.clone(), a);
                        } else {
                            next_ext.stripe_auth_tags.remove(&d_key);
                        }
                        if let Some(c) = comp {
                            next_ext.compressed_blocks.insert(d_key.clone(), c);
                        } else {
                            next_ext.compressed_blocks.remove(&d_key);
                        }
                        if let Some(s) = sha {
                            next_ext.block_sha256.insert(d_key, s);
                        } else {
                            next_ext.block_sha256.remove(&d_key);
                        }
                    } else {
                        let ds = next_ext.datasets.get_mut(dst_dataset.unwrap()).unwrap();
                        ds.stripes.insert(d_blk, st);
                        if let Some(a) = bound_auth {
                            ds.stripe_auth_tags.insert(d_key.clone(), a);
                        } else {
                            ds.stripe_auth_tags.remove(&d_key);
                        }
                        if let Some(c) = comp {
                            ds.compressed_blocks.insert(d_key.clone(), c);
                        } else {
                            ds.compressed_blocks.remove(&d_key);
                        }
                        if let Some(s) = sha {
                            ds.block_sha256.insert(d_key, s);
                        } else {
                            ds.block_sha256.remove(&d_key);
                        }
                    }
                }
            }
        }

        // Enforce destination dataset quota/refquota if copying into a dataset
        if let Some(dname) = dst_dataset {
            let ds = &next_ext.datasets[dname];
            let referenced: u64 = ds
                .stripes
                .values()
                .fold(0u64, |acc, s| acc.saturating_add(u64::from(s.k).saturating_mul(bs)));
            if let Some(rq) = ds.refquota_bytes {
                if referenced > rq {
                    return Err(ObrError::NoSpace(format!(
                        "Reflink exceeds dataset '{dname}' refquota ({referenced} B > {rq} B)"
                    )));
                }
            }
            if let Some(q) = ds.quota_bytes {
                if referenced > q {
                    return Err(ObrError::NoSpace(format!(
                        "Reflink exceeds dataset '{dname}' quota ({referenced} B > {q} B)"
                    )));
                }
            }
        }

        self.commit_generation_full(
            self.generation + 1,
            next_root,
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

        Ok(ReflinkReport {
            source_dataset: src_dataset.map(str::to_string),
            dest_dataset: dst_dataset.map(str::to_string),
            source_start_block: src_start_blk,
            dest_start_block: dst_start_blk,
            blocks_reflinked: reflinked,
            zero_blocks_skipped: zeros,
            physical_chunks_allocated: 0,
            generation: self.generation,
        })
    }

    /// Serialize a single dataset's CoW snapshot (full or incremental) into an `OBR2SEND` v1 stream!
    pub fn send_dataset_snapshot<W: Write>(
        &self,
        dataset_name: &str,
        snapshot_name: &str,
        incremental_base: Option<&str>,
        mut writer: W,
    ) -> Result<SendStreamReport> {
        let ds = self.ext_meta.datasets.get(dataset_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Dataset '{dataset_name}' not found"))
        })?;
        let target = ds.snapshots.get(snapshot_name).ok_or_else(|| {
            ObrError::InvalidArgument(format!(
                "Snapshot '{snapshot_name}' not found on dataset '{dataset_name}'"
            ))
        })?;
        let base = match incremental_base {
            Some(b) => Some(ds.snapshots.get(b).ok_or_else(|| {
                ObrError::InvalidArgument(format!(
                    "Incremental base snapshot '{b}' not found on dataset '{dataset_name}'"
                ))
            })?),
            None => None,
        };

        let mut to_send = Vec::new();
        let mut to_delete = Vec::new();
        if let Some(b) = base {
            let all_ids: BTreeSet<u64> = target
                .stripes
                .keys()
                .chain(b.stripes.keys())
                .copied()
                .collect();
            for sid in all_ids {
                match (b.stripes.get(&sid), target.stripes.get(&sid)) {
                    (Some(old_st), Some(new_st)) if old_st != new_st => to_send.push(sid),
                    (None, Some(_)) => to_send.push(sid),
                    (Some(_), None) => to_delete.push(sid),
                    _ => {}
                }
            }
        } else {
            to_send.extend(target.stripes.keys().copied());
        }

        let hdr = ReplicationHeader {
            source_pool_uuid: self.pool_uuid.clone(),
            dataset_name: Some(dataset_name.to_string()),
            snapshot_name: snapshot_name.to_string(),
            incremental_base: incremental_base.map(str::to_string),
            source_generation: target.generation,
            block_size: self.block_size,
            virtual_size: target.virtual_size,
            stripe_records: to_send.len() as u64,
            deleted_records: to_delete.len() as u64,
        };
        let hdr_json = serde_json::to_vec(&hdr)?;

        let mut hasher = digest::Context::new(&digest::SHA256);
        let mut written = 0u64;
        let mut write_h = |w: &mut W, b: &[u8]| -> Result<()> {
            w.write_all(b)?;
            hasher.update(b);
            written += b.len() as u64;
            Ok(())
        };

        write_h(&mut writer, OBR2_SEND_MAGIC)?;
        write_h(&mut writer, &OBR2_SEND_VERSION.to_le_bytes())?;
        write_h(&mut writer, &(hdr_json.len() as u32).to_le_bytes())?;
        write_h(&mut writer, &hdr_json)?;

        let mut payload_bytes = 0u64;
        for &sid in &to_send {
            let entry = &target.stripes[&sid];
            let (blocks, _) = self.read_stripe_entry_with_meta(
                sid,
                entry,
                &target.stripe_auth_tags,
                &target.compressed_blocks,
            )?;
            Self::verify_block_sha256_map(sid, &blocks, &target.block_sha256)?;
            let k = blocks.len() as u16;
            let mut flat = Vec::with_capacity(blocks.len() * (self.block_size as usize));
            for b in &blocks {
                flat.extend_from_slice(b);
            }
            let crc = crc32c(&flat);
            write_h(&mut writer, &[REC_WRITE_STRIPE])?;
            write_h(&mut writer, &sid.to_le_bytes())?;
            write_h(&mut writer, &k.to_le_bytes())?;
            write_h(&mut writer, &(flat.len() as u32).to_le_bytes())?;
            write_h(&mut writer, &crc.to_le_bytes())?;
            write_h(&mut writer, &flat)?;
            payload_bytes += flat.len() as u64;
        }
        for &sid in &to_delete {
            write_h(&mut writer, &[REC_DELETE_STRIPE])?;
            write_h(&mut writer, &sid.to_le_bytes())?;
        }

        let digest_val = hasher.finish();
        let mut sha = [0u8; 32];
        sha.copy_from_slice(digest_val.as_ref());
        writer.write_all(&[REC_TRAILER])?;
        writer.write_all(&sha)?;
        writer.flush()?;
        written += 33;

        Ok(SendStreamReport {
            snapshot_name: hdr.snapshot_name,
            incremental_base: hdr.incremental_base,
            stripes_sent: to_send.len() as u64,
            stripes_deleted: to_delete.len() as u64,
            payload_bytes,
            stream_bytes: written,
            sha256_hex: hex_encode(&sha),
        })
    }

    /// Verify and apply a per-dataset `OBR2SEND` v1 replication stream onto `dest_dataset_override`
    /// (or the stream's original `dataset_name`), auto-creating the destination dataset if needed!
    pub fn receive_dataset_snapshot<R: Read>(
        &mut self,
        mut reader: R,
        dest_dataset_override: Option<&str>,
    ) -> Result<ReceiveStreamReport> {
        self.require_writable()?;
        let mut hasher = digest::Context::new(&digest::SHA256);
        let read_h = |r: &mut R, h: &mut digest::Context, buf: &mut [u8]| -> Result<()> {
            r.read_exact(buf)?;
            h.update(buf);
            Ok(())
        };

        let mut magic = [0u8; 8];
        read_h(&mut reader, &mut hasher, &mut magic)?;
        if &magic != OBR2_SEND_MAGIC {
            return Err(ObrError::InvalidFormat("Invalid OBR2SEND stream magic".into()));
        }
        let mut ver_b = [0u8; 4];
        read_h(&mut reader, &mut hasher, &mut ver_b)?;
        if u32::from_le_bytes(ver_b) != OBR2_SEND_VERSION {
            return Err(ObrError::InvalidFormat("Unsupported OBR2SEND version".into()));
        }
        let mut hlen_b = [0u8; 4];
        read_h(&mut reader, &mut hasher, &mut hlen_b)?;
        let hlen = u32::from_le_bytes(hlen_b) as usize;
        if hlen == 0 || hlen > 1024 * 1024 {
            return Err(ObrError::InvalidFormat("Invalid OBR2SEND header length".into()));
        }
        let mut hdr_raw = vec![0u8; hlen];
        read_h(&mut reader, &mut hasher, &mut hdr_raw)?;
        let hdr: ReplicationHeader = serde_json::from_slice(&hdr_raw)?;
        if hdr.block_size != self.block_size {
            return Err(ObrError::InvalidArgument(format!(
                "Dataset replication block_size mismatch ({} != {})",
                hdr.block_size, self.block_size
            )));
        }
        let target_ds = dest_dataset_override
            .map(str::to_string)
            .or_else(|| hdr.dataset_name.clone())
            .ok_or_else(|| {
                ObrError::InvalidArgument(
                    "Stream has no dataset_name and no destination dataset override was supplied"
                        .into(),
                )
            })?;

        let bs = hdr.block_size as usize;
        let mut writes: Vec<(u64, Vec<u8>)> = Vec::new();
        let mut deletes: Vec<u64> = Vec::new();
        let mut payload_bytes = 0u64;

        loop {
            let mut tag = [0u8; 1];
            reader.read_exact(&mut tag)?;
            if tag[0] == REC_TRAILER {
                break;
            }
            hasher.update(&tag);
            match tag[0] {
                REC_WRITE_STRIPE => {
                    let mut meta = [0u8; 18];
                    read_h(&mut reader, &mut hasher, &mut meta)?;
                    let sid = u64::from_le_bytes(meta[0..8].try_into().unwrap());
                    let k = u16::from_le_bytes(meta[8..10].try_into().unwrap()) as usize;
                    let dlen = u32::from_le_bytes(meta[10..14].try_into().unwrap()) as usize;
                    let ecrc = u32::from_le_bytes(meta[14..18].try_into().unwrap());
                    if k != 1 || dlen != bs {
                        return Err(ObrError::InvalidFormat(format!(
                            "Dataset stream stripe {sid} invalid size/k (k={k}, len={dlen})"
                        )));
                    }
                    let mut flat = vec![0u8; dlen];
                    read_h(&mut reader, &mut hasher, &mut flat)?;
                    if crc32c(&flat) != ecrc {
                        return Err(ObrError::Integrity(format!(
                            "Dataset stream CRC32C mismatch on stripe {sid}"
                        )));
                    }
                    payload_bytes += dlen as u64;
                    writes.push((sid, flat));
                }
                REC_DELETE_STRIPE => {
                    let mut sid_b = [0u8; 8];
                    read_h(&mut reader, &mut hasher, &mut sid_b)?;
                    deletes.push(u64::from_le_bytes(sid_b));
                }
                other => {
                    return Err(ObrError::InvalidFormat(format!(
                        "Unknown OBR2SEND record tag 0x{other:02x}"
                    )));
                }
            }
        }
        let mut expected_sha = [0u8; 32];
        reader.read_exact(&mut expected_sha)?;
        if hasher.finish().as_ref() != expected_sha {
            return Err(ObrError::Integrity(
                "Dataset replication stream SHA-256 trailer mismatch".into(),
            ));
        }

        // Auto-create destination dataset if absent; verify incremental base if present
        if self.get_dataset_summary(&target_ds).is_none() {
            if hdr.incremental_base.is_some() {
                return Err(ObrError::InvalidArgument(format!(
                    "Incremental dataset receive requires existing destination dataset '{target_ds}'"
                )));
            }
            let mut cfg = DatasetCreateConfig::simple(&target_ds, hdr.virtual_size);
            cfg.checksum = Some(ChecksumAlgo::Crc32c);
            self.create_dataset(cfg)?;
        } else if let Some(ref base) = hdr.incremental_base {
            let has_base = self
                .ext_meta
                .datasets
                .get(&target_ds)
                .is_some_and(|d| d.snapshots.contains_key(base));
            if !has_base {
                return Err(ObrError::InvalidArgument(format!(
                    "Incremental receive requires base snapshot '{base}' on dataset '{target_ds}'"
                )));
            }
        }

        let bsu = u64::from(self.block_size);
        for (sid, data) in &writes {
            self.write_dataset_bytes(&target_ds, sid.saturating_mul(bsu), data)?;
        }
        for &sid in &deletes {
            let _ = self.trim_dataset_bytes(&target_ds, sid.saturating_mul(bsu), bsu)?;
        }
        // Bookmark snapshot on destination dataset (replacing same-name if re-received)
        if let Some(ds) = self.ext_meta.datasets.get(&target_ds) {
            if ds.snapshots.contains_key(&hdr.snapshot_name) {
                let mut next_ext = self.ext_meta.clone();
                if let Some(d) = next_ext.datasets.get_mut(&target_ds) {
                    d.snapshots.remove(&hdr.snapshot_name);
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
            }
        }
        self.create_dataset_snapshot(&target_ds, &hdr.snapshot_name)?;

        Ok(ReceiveStreamReport {
            source_pool_uuid: hdr.source_pool_uuid,
            snapshot_name: hdr.snapshot_name,
            incremental_base: hdr.incremental_base,
            stripes_written: writes.len() as u64,
            stripes_deleted: deletes.len() as u64,
            payload_bytes,
            verified_sha256: hex_encode(&expected_sha),
            destination_generation: self.generation,
        })
    }
}
