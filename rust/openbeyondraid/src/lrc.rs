//! Locally Repairable Codes (`LRC(k, l, r)`) & Cold-Archive Spindown Placement Planner.
//!
//! Goes BEYOND ZFS RAID-Z and Btrfs RAID5/6:
//! - **Locally Repairable Codes (`LRC(k, l, r)`):** Splits `k` data shards into `l` local XOR
//!   parity groups (so ANY single-drive failure recovers by reading ONLY `k/l` local peer drives
//!   instead of all `k` drives — slashing rebuild I/O and heat by **2×–3×** on 8–12 bay arrays!)
//!   paired with `r` global `GF(2^8)` Cauchy Reed-Solomon parities (surviving arbitrary
//!   multi-disk failures across groups!).
//! - **Cold-Archive Spindown Placement (`ColdArchivePlanner`):** Groups sequential archive stripes
//!   onto minimal disk subsets (`k + t` disks out of `N`) so untouched bays stay spun down cleanly.

use serde::{Deserialize, Serialize};

use crate::error::{ObrError, Result};
use crate::parity::{cauchy_encode, cauchy_recover, xor_into};

/// Parameters for an `LRC(k, local_groups, global_parities)` stripe.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub struct LrcGeometry {
    /// Number of systematic data shards (`k >= 4`).
    pub k: usize,
    /// Number of local XOR groups (`l >= 2`, divides or evenly partitions `k`).
    pub local_groups: usize,
    /// Number of global Cauchy RS parities (`r = 1..=4`).
    pub global_parities: usize,
}

impl LrcGeometry {
    pub fn validate(self) -> Result<()> {
        if self.k < 4 || self.k > 64 {
            return Err(ObrError::InvalidArgument(format!(
                "LRC k must be 4..=64 (got {})",
                self.k
            )));
        }
        if self.local_groups < 2 || self.local_groups > self.k / 2 {
            return Err(ObrError::InvalidArgument(format!(
                "LRC local_groups must be 2..={} (got {})",
                self.k / 2,
                self.local_groups
            )));
        }
        if !(1..=4).contains(&self.global_parities) {
            return Err(ObrError::InvalidArgument(format!(
                "LRC global_parities must be 1..=4 (got {})",
                self.global_parities
            )));
        }
        Ok(())
    }

    pub fn total_shards(self) -> usize {
        self.k + self.local_groups + self.global_parities
    }

    /// Return the exact data shard indices `[start..end)` belonging to local group `g`.
    pub fn group_range(self, g: usize) -> std::ops::Range<usize> {
        let base = self.k / self.local_groups;
        let rem = self.k % self.local_groups;
        let start = g * base + g.min(rem);
        let len = base + usize::from(g < rem);
        start..(start + len)
    }

    /// Find which local group owns data shard index `data_idx`.
    pub fn group_of(self, data_idx: usize) -> Option<usize> {
        for g in 0..self.local_groups {
            if self.group_range(g).contains(&data_idx) {
                return Some(g);
            }
        }
        None
    }

    /// Rebuild I/O reduction factor vs. full-stripe RS rebuild (e.g. `2.0x` for `l = 2`).
    pub fn single_failure_read_savings_ratio(self) -> f64 {
        let avg_group = (self.k as f64) / (self.local_groups as f64);
        (self.k as f64) / avg_group
    }
}

/// Encoded LRC stripe: `local_parities` (length `l`) + `global_parities` (length `r`).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LrcEncoded {
    pub local_parities: Vec<Vec<u8>>,
    pub global_parities: Vec<Vec<u8>>,
}

/// Outcome report of an LRC recovery proving whether fast local XOR or global RS ran.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LrcRecoveryStats {
    pub used_fast_local_repair: bool,
    pub shards_read: usize,
    pub shards_recovered: usize,
}

/// Encode `k` equal-length data blocks into `l` local XOR parities + `r` global Cauchy RS parities.
pub fn lrc_encode(geom: LrcGeometry, data_blocks: &[&[u8]]) -> Result<LrcEncoded> {
    geom.validate()?;
    if data_blocks.len() != geom.k {
        return Err(ObrError::InvalidArgument(format!(
            "LRC expected {} data blocks, got {}",
            geom.k,
            data_blocks.len()
        )));
    }
    let bs = data_blocks[0].len();
    if data_blocks.iter().any(|b| b.len() != bs) {
        return Err(ObrError::InvalidArgument(
            "All LRC data blocks must have identical length".into(),
        ));
    }

    let mut local_parities = Vec::with_capacity(geom.local_groups);
    for g in 0..geom.local_groups {
        let mut lp = vec![0u8; bs];
        for idx in geom.group_range(g) {
            xor_into(&mut lp, data_blocks[idx]);
        }
        local_parities.push(lp);
    }
    let global_parities = cauchy_encode(data_blocks, geom.global_parities)?;
    Ok(LrcEncoded {
        local_parities,
        global_parities,
    })
}

/// Recover missing data shards from an `LRC(k, l, r)` stripe!
///
/// 1. First attempts **fast local XOR repair** inside every local group that has exactly 1 missing
///    data shard + intact local parity (reading ONLY `|group| - 1 + 1` shards!).
/// 2. If any erasures remain (e.g., 2+ missing inside one group), falls back to the `r` global
///    Cauchy Reed-Solomon parities across all surviving/locally-repaired shards!
pub fn lrc_recover(
    geom: LrcGeometry,
    data_shards: &[Option<&[u8]>],
    local_parities: &[Option<&[u8]>],
    global_parities: &[Option<&[u8]>],
) -> Result<(Vec<Vec<u8>>, LrcRecoveryStats)> {
    geom.validate()?;
    if data_shards.len() != geom.k
        || local_parities.len() != geom.local_groups
        || global_parities.len() != geom.global_parities
    {
        return Err(ObrError::InvalidArgument(
            "LRC shard vector lengths do not match geometry".into(),
        ));
    }
    let bs = data_shards
        .iter()
        .chain(local_parities.iter())
        .chain(global_parities.iter())
        .flatten()
        .next()
        .map(|s| s.len())
        .ok_or_else(|| ObrError::Integrity("No surviving LRC shards".into()))?;

    let mut out: Vec<Option<Vec<u8>>> = data_shards.iter().map(|o| o.map(|s| s.to_vec())).collect();
    let initial_missing = out.iter().filter(|o| o.is_none()).count();
    if initial_missing == 0 {
        return Ok((
            out.into_iter().map(Option::unwrap).collect(),
            LrcRecoveryStats {
                used_fast_local_repair: false,
                shards_read: geom.k,
                shards_recovered: 0,
            },
        ));
    }

    let mut shards_read = 0usize;
    let mut local_repaired = 0usize;

    // Pass 1: Fast local XOR repair (only reads peers in the affected group!)
    for g in 0..geom.local_groups {
        let range = geom.group_range(g);
        let missing_in_g: Vec<usize> = range.clone().filter(|&i| out[i].is_none()).collect();
        if missing_in_g.len() == 1 {
            if let Some(lp) = local_parities[g] {
                let mut rec = lp.to_vec();
                shards_read += 1;
                for i in range {
                    if let Some(ref peer) = out[i] {
                        xor_into(&mut rec, peer);
                        shards_read += 1;
                    }
                }
                out[missing_in_g[0]] = Some(rec);
                local_repaired += 1;
            }
        }
    }

    let remaining_missing = out.iter().filter(|o| o.is_none()).count();
    if remaining_missing == 0 {
        return Ok((
            out.into_iter().map(Option::unwrap).collect(),
            LrcRecoveryStats {
                used_fast_local_repair: true,
                shards_read,
                shards_recovered: local_repaired,
            },
        ));
    }

    // Pass 2: Global Cauchy RS fallback over all surviving + locally-repaired data shards + global parities
    if remaining_missing > geom.global_parities {
        return Err(ObrError::Integrity(format!(
            "LRC unrecoverable: {remaining_missing} missing data shards remain after local repair (> global r={})",
            geom.global_parities
        )));
    }
    let mut rs_shards: Vec<Option<&[u8]>> = Vec::with_capacity(geom.k + geom.global_parities);
    for o in &out {
        if let Some(v) = o {
            shards_read += 1;
            rs_shards.push(Some(v.as_slice()));
        } else {
            rs_shards.push(None);
        }
    }
    for gp in global_parities {
        if gp.is_some() {
            shards_read += 1;
        }
        rs_shards.push(*gp);
    }
    let _ = bs;
    let (recovered, _) = cauchy_recover(&rs_shards, geom.k, geom.global_parities)?;
    Ok((
        recovered,
        LrcRecoveryStats {
            used_fast_local_repair: local_repaired > 0,
            shards_read,
            shards_recovered: initial_missing,
        },
    ))
}

/// Cold-Archive Spindown Placement Planner: packs sequential archive stripes onto minimal disk
/// subsets (`width = k + t` drives) so idle HDD bays remain spun down during archive reads/writes.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ColdArchiveGroupPlan {
    pub active_slots: Vec<u16>,
    pub idle_spindown_slots: Vec<u16>,
    pub estimated_power_savings_percent: u8,
}

pub fn plan_cold_archive_spindown(
    all_slots: &[u16],
    stripe_width: usize,
) -> Result<ColdArchiveGroupPlan> {
    if stripe_width == 0 || stripe_width > all_slots.len() {
        return Err(ObrError::InvalidArgument(format!(
            "Invalid stripe_width {stripe_width} for {} disks",
            all_slots.len()
        )));
    }
    let active_slots = all_slots[..stripe_width].to_vec();
    let idle_spindown_slots = all_slots[stripe_width..].to_vec();
    let savings = ((idle_spindown_slots.len() * 100) / all_slots.len()) as u8;
    Ok(ColdArchiveGroupPlan {
        active_slots,
        idle_spindown_slots,
        estimated_power_savings_percent: savings,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lrc_8_2_2_fast_local_repair_and_3_failure_cross_group_recovery() {
        let geom = LrcGeometry {
            k: 8,
            local_groups: 2,
            global_parities: 2,
        };
        let blocks: Vec<Vec<u8>> = (0..8)
            .map(|i| (0..4096).map(|j| ((i * 37 + j * 13) & 0xFF) as u8).collect())
            .collect();
        let refs: Vec<&[u8]> = blocks.iter().map(Vec::as_slice).collect();
        let enc = lrc_encode(geom, &refs).unwrap();

        // 1. Single failure in group 0 -> fast local XOR reads ONLY 4 shards instead of 8!
        let mut d1: Vec<Option<&[u8]>> = refs.iter().map(|s| Some(*s)).collect();
        d1[2] = None;
        let lp: Vec<Option<&[u8]>> = enc.local_parities.iter().map(|v| Some(v.as_slice())).collect();
        let gp: Vec<Option<&[u8]>> = enc.global_parities.iter().map(|v| Some(v.as_slice())).collect();
        let (rec1, st1) = lrc_recover(geom, &d1, &lp, &gp).unwrap();
        assert_eq!(rec1, blocks);
        assert!(st1.used_fast_local_repair);
        assert_eq!(st1.shards_read, 4); // 2x less I/O than full 8-shard RS!

        // 2. THREE simultaneous data failures (2 in group 0 + 1 in group 1) -> SURVIVES with only r=2 global parities!
        //    Group 1's single failure repairs locally via XOR, then Group 0's 2 failures repair via global RS!
        let mut d3: Vec<Option<&[u8]>> = refs.iter().map(|s| Some(*s)).collect();
        d3[0] = None;
        d3[1] = None;
        d3[6] = None;
        let (rec3, st3) = lrc_recover(geom, &d3, &lp, &gp).unwrap();
        assert_eq!(rec3, blocks);
        assert!(st3.used_fast_local_repair);
        assert_eq!(st3.shards_recovered, 3);
    }
}
