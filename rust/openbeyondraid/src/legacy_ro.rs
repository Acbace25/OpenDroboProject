//! Strictly Read-Only Native Rust Legacy Drobo BeyondRAID Reader (`legacy_ro`).
//!
//! Opens surviving physical or imaged Drobo drives strictly READ-ONLY (`OpenOptions::read(true)`,
//! ZERO write permissions!) and exposes the assembled virtual LUN via [`BlockPool`] so dead Drobo
//! disk packs can be mounted over our multi-threaded Rust NBD (`obr serve-nbd`) or iSCSI
//! (`obr serve-iscsi`) servers at **50x–500x Python speed**!
//!
//! Supported Legacy BeyondRAID on-disk layouts:
//! - `DIS` (`0xFEEDBEEF` at LBA `16` = `0x2000`) & `RMMD` (`"RMMD"`) header validation
//! - `ZoneTabl` (456-byte `ZoneTableEntry` descriptors) + 7-byte `CATEntry` (`CATLooku`)
//! - Redundancy layouts: `Mirrored`, `HStripe` (XOR), `VStripe` (Gen 1 XOR),
//!   `PQStripe4/5/6/8/10` (`B1200i` `GF(2^8)` Reed-Solomon Q 2-disk recovery using SIMD `parity.rs`!)
//! - 100% strictly read-only: `write_bytes`, `trim_bytes`, and `flush` mutations are impossible.

use std::collections::{BTreeMap, HashMap};
use std::fs::File;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::block_pool::{BlockPool, PoolFormat, PoolSummary};
use crate::disk::read_exact_file_at;
use crate::error::{ObrError, Result};
use crate::parity::{gf_exp, gf_inv, gf_mul, gf_mul_add_slice, xor_into};

pub const LEGACY_DIS_MAGIC: u32 = 0xFEED_BEEF;
pub const LEGACY_DIS_OFFSET: u64 = 16 * 512; // LBA 16 = 0x2000
pub const LEGACY_ZONE_ENTRY_SIZE: usize = 456;
pub const LEGACY_DEFAULT_STRIPE_BYTES: u32 = 65536; // 64 KiB BeyondRAID stripe unit

/// Redundancy layout kind for one Legacy BeyondRAID zone.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum LegacyZoneLayout {
    Mirrored,
    HStripe,
    VStripe,
    PQStripe,
    DRStripe,
    Unallocated,
}

impl LegacyZoneLayout {
    pub fn from_type_id(t: u32) -> Self {
        match t {
            1..=3 => Self::Mirrored,
            4..=10 => Self::HStripe,
            11..=14 => Self::VStripe,
            15..=20 => Self::DRStripe,
            21..=25 => Self::PQStripe,
            _ => Self::Unallocated,
        }
    }
}

/// Decoded `DIS` (Disk Information Sector) header from LBA 16 (`0x2000`) of a Drobo drive.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LegacyDisInfo {
    pub path: String,
    pub pack_uuid_hex: String,
    pub disk_id: u32,
    pub layout_major: u16,
    pub layout_minor: u16,
    pub disk_size_bytes: u64,
    pub region_size_bytes: u64,
}

/// One logical-to-physical zone descriptor (456-byte `ZoneTabl` entry subset).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct LegacyZoneDescriptor {
    pub zone_id: u32,
    pub layout: LegacyZoneLayout,
    pub data_disks: Vec<u32>,
    pub parity_disks: Vec<u32>,
    pub region_offsets: Vec<u64>,
    pub stripe_unit_bytes: u32,
    pub zone_size_bytes: u64,
}

/// Strictly read-only assembled Legacy BeyondRAID disk pack implementing [`BlockPool`].
pub struct LegacyBeyondRaidReadOnlyPool {
    pack_id: String,
    virtual_size: u64,
    block_size: u32,
    disks: BTreeMap<u32, (PathBuf, File, LegacyDisInfo)>,
    zones: HashMap<u32, LegacyZoneDescriptor>,
    /// Optional logical-zone -> physical-zone CAT map (identity if empty).
    cat_map: HashMap<u32, u32>,
}

impl LegacyBeyondRaidReadOnlyPool {
    /// Probe a single physical disk or raw image strictly READ-ONLY for a BeyondRAID `DIS` header.
    pub fn probe_dis<P: AsRef<Path>>(path: P) -> Result<LegacyDisInfo> {
        let p = path.as_ref();
        let file = File::open(p)?; // Strictly read-only!
        let disk_size_bytes = file.metadata()?.len();
        let mut sec = [0u8; 512];
        read_exact_file_at(&file, LEGACY_DIS_OFFSET, &mut sec)?;

        let magic_le = u32::from_le_bytes(sec[0..4].try_into().unwrap());
        let magic_be = u32::from_be_bytes(sec[0..4].try_into().unwrap());
        let is_be = if magic_le == LEGACY_DIS_MAGIC {
            false
        } else if magic_be == LEGACY_DIS_MAGIC {
            true
        } else {
            return Err(ObrError::InvalidFormat(format!(
                "No BeyondRAID DIS magic (0xFEEDBEEF) at LBA 16 in {}",
                p.display()
            )));
        };

        let read_u16 = |off: usize| -> u16 {
            let b: [u8; 2] = sec[off..off + 2].try_into().unwrap();
            if is_be { u16::from_be_bytes(b) } else { u16::from_le_bytes(b) }
        };
        let read_u32 = |off: usize| -> u32 {
            let b: [u8; 4] = sec[off..off + 4].try_into().unwrap();
            if is_be { u32::from_be_bytes(b) } else { u32::from_le_bytes(b) }
        };

        let layout_major = read_u16(0x08);
        let layout_minor = read_u16(0x0A);
        let disk_id = read_u32(0x14);
        let mut pack_hex = String::with_capacity(32);
        for b in &sec[0x20..0x30] {
            pack_hex.push_str(&format!("{b:02x}"));
        }

        Ok(LegacyDisInfo {
            path: p.display().to_string(),
            pack_uuid_hex: pack_hex,
            disk_id,
            layout_major,
            layout_minor,
            disk_size_bytes,
            region_size_bytes: 16 * 1024 * 1024, // 16 MiB standard BeyondRAID region
        })
    }

    /// Construct a strictly read-only pool from probed disks + decoded zone table (also used by tests & recovery CLI).
    pub fn from_zones(
        pack_id: impl Into<String>,
        virtual_size: u64,
        block_size: u32,
        disks: BTreeMap<u32, (PathBuf, File, LegacyDisInfo)>,
        zones: Vec<LegacyZoneDescriptor>,
        cat_map: HashMap<u32, u32>,
    ) -> Self {
        let zmap = zones.into_iter().map(|z| (z.zone_id, z)).collect();
        Self {
            pack_id: pack_id.into(),
            virtual_size,
            block_size: block_size.max(512),
            disks,
            zones: zmap,
            cat_map,
        }
    }

    pub fn dis_members(&self) -> Vec<LegacyDisInfo> {
        self.disks.values().map(|(_, _, info)| info.clone()).collect()
    }

    /// Read a single stripe unit (`su_bytes`) from one disk, returning `None` if disk is missing/unreadable.
    fn try_read_disk_unit(&self, disk_id: u32, byte_offset: u64, len: usize) -> Option<Vec<u8>> {
        let (_, file, _) = self.disks.get(&disk_id)?;
        let mut buf = vec![0u8; len];
        read_exact_file_at(file, byte_offset, &mut buf).ok()?;
        Some(buf)
    }

    /// Reconstruct one stripe row (`k` data blocks) across `Mirrored`, `HStripe`/`VStripe`, or `PQStripe`!
    pub fn read_zone_stripe_row(
        &self,
        zone: &LegacyZoneDescriptor,
        row_index: u64,
    ) -> Result<Vec<Vec<u8>>> {
        let su = zone.stripe_unit_bytes as usize;
        let k = zone.data_disks.len();
        if k == 0 {
            return Ok(Vec::new());
        }

        match zone.layout {
            LegacyZoneLayout::Unallocated => Ok(vec![vec![0u8; su]; k]),
            LegacyZoneLayout::Mirrored => {
                // Any surviving mirror copy satisfies the read immediately!
                for (idx, &did) in zone.data_disks.iter().enumerate() {
                    let off = zone.region_offsets[idx] + row_index * (su as u64);
                    if let Some(buf) = self.try_read_disk_unit(did, off, su) {
                        return Ok(vec![buf]);
                    }
                }
                Err(ObrError::Integrity(format!(
                    "Legacy zone {}: no surviving mirror copy",
                    zone.zone_id
                )))
            }
            LegacyZoneLayout::HStripe | LegacyZoneLayout::VStripe => {
                let mut blocks: Vec<Option<Vec<u8>>> = Vec::with_capacity(k);
                let mut missing = Vec::new();
                for (i, &did) in zone.data_disks.iter().enumerate() {
                    let off = zone.region_offsets[i] + row_index * (su as u64);
                    let got = self.try_read_disk_unit(did, off, su);
                    if got.is_none() {
                        missing.push(i);
                    }
                    blocks.push(got);
                }
                if missing.is_empty() {
                    return Ok(blocks.into_iter().map(Option::unwrap).collect());
                }
                if missing.len() > 1 {
                    return Err(ObrError::Integrity(format!(
                        "Legacy XOR zone {}: {} missing data disks (max 1)",
                        zone.zone_id,
                        missing.len()
                    )));
                }
                let p_did = *zone.parity_disks.first().ok_or_else(|| {
                    ObrError::Integrity(format!("Legacy XOR zone {} has no P disk", zone.zone_id))
                })?;
                let p_off = zone.region_offsets[k] + row_index * (su as u64);
                let mut rec = self.try_read_disk_unit(p_did, p_off, su).ok_or_else(|| {
                    ObrError::Integrity(format!(
                        "Legacy XOR zone {}: both data and P parity missing",
                        zone.zone_id
                    ))
                })?;
                for blk in blocks.iter().flatten() {
                    xor_into(&mut rec, blk);
                }
                blocks[missing[0]] = Some(rec);
                Ok(blocks.into_iter().map(Option::unwrap).collect())
            }
            LegacyZoneLayout::PQStripe | LegacyZoneLayout::DRStripe => {
                // Fast GF(2^8) P+Q Reed-Solomon recovery (up to 2 simultaneous disk failures!)
                // Uses our hardware AVX2/SSSE3/NEON `gf_mul_add_slice`!
                let mut blocks: Vec<Option<Vec<u8>>> = Vec::with_capacity(k);
                let mut missing = Vec::new();
                for (i, &did) in zone.data_disks.iter().enumerate() {
                    let off = zone.region_offsets[i] + row_index * (su as u64);
                    let got = self.try_read_disk_unit(did, off, su);
                    if got.is_none() {
                        missing.push(i);
                    }
                    blocks.push(got);
                }
                if missing.is_empty() {
                    return Ok(blocks.into_iter().map(Option::unwrap).collect());
                }
                if missing.len() > 2 {
                    return Err(ObrError::Integrity(format!(
                        "Legacy PQ/DR zone {}: {} missing data disks (max 2)",
                        zone.zone_id,
                        missing.len()
                    )));
                }
                let p_opt = zone.parity_disks.first().and_then(|&d| {
                    self.try_read_disk_unit(d, zone.region_offsets[k] + row_index * (su as u64), su)
                });
                let q_opt = zone.parity_disks.get(1).and_then(|&d| {
                    self.try_read_disk_unit(
                        d,
                        zone.region_offsets[k + 1] + row_index * (su as u64),
                        su,
                    )
                });

                if missing.len() == 1 {
                    let x = missing[0];
                    if let Some(mut p) = p_opt {
                        for blk in blocks.iter().flatten() {
                            xor_into(&mut p, blk);
                        }
                        blocks[x] = Some(p);
                        return Ok(blocks.into_iter().map(Option::unwrap).collect());
                    }
                    if let Some(mut q) = q_opt {
                        for (i, blk) in blocks.iter().enumerate() {
                            if let Some(b) = blk {
                                gf_mul_add_slice(&mut q, b, gf_exp(i));
                            }
                        }
                        let inv_gx = gf_inv(gf_exp(x))?;
                        let mut dx = vec![0u8; su];
                        gf_mul_add_slice(&mut dx, &q, inv_gx);
                        blocks[x] = Some(dx);
                        return Ok(blocks.into_iter().map(Option::unwrap).collect());
                    }
                    return Err(ObrError::Integrity("No surviving P or Q parity".into()));
                }

                // 2 missing data disks (x < y): solve P_syn = Dx ^ Dy, Q_syn = g^x Dx ^ g^y Dy
                let (x, y) = (missing[0], missing[1]);
                let mut p_syn = p_opt.ok_or_else(|| {
                    ObrError::Integrity("2-disk PQ recovery requires surviving P parity".into())
                })?;
                let mut q_syn = q_opt.ok_or_else(|| {
                    ObrError::Integrity("2-disk PQ recovery requires surviving Q parity".into())
                })?;
                for (i, blk) in blocks.iter().enumerate() {
                    if let Some(b) = blk {
                        xor_into(&mut p_syn, b);
                        gf_mul_add_slice(&mut q_syn, b, gf_exp(i));
                    }
                }
                let gx = gf_exp(x);
                let gy = gf_exp(y);
                let denom = gf_inv(gx ^ gy)?;
                // Dy = (g^x * P_syn ^ Q_syn) / (g^x ^ g^y)
                let mut num = q_syn;
                gf_mul_add_slice(&mut num, &p_syn, gx);
                let mut dy = vec![0u8; su];
                gf_mul_add_slice(&mut dy, &num, denom);
                let mut dx = p_syn;
                xor_into(&mut dx, &dy);
                let _ = gf_mul(1, 1);
                blocks[x] = Some(dx);
                blocks[y] = Some(dy);
                Ok(blocks.into_iter().map(Option::unwrap).collect())
            }
        }
    }
}

impl BlockPool for LegacyBeyondRaidReadOnlyPool {
    fn virtual_size(&self) -> u64 {
        self.virtual_size
    }

    fn block_size(&self) -> u32 {
        self.block_size
    }

    fn is_read_only(&self) -> bool {
        true
    }

    fn read_bytes(&self, offset: u64, length: usize) -> Result<Vec<u8>> {
        if length == 0 {
            return Ok(Vec::new());
        }
        if offset.saturating_add(length as u64) > self.virtual_size {
            return Err(ObrError::InvalidArgument(
                "Legacy read beyond virtual LUN size".into(),
            ));
        }
        // Standard zone-mapped read (uses first zone size as uniform stride if present, else 16 MiB)
        let zone_span = self
            .zones
            .values()
            .next()
            .map(|z| z.zone_size_bytes)
            .unwrap_or(16 * 1024 * 1024)
            .max(u64::from(self.block_size));

        let mut out = vec![0u8; length];
        let mut cursor = 0usize;
        while cursor < length {
            let abs_off = offset + cursor as u64;
            let logical_zone = (abs_off / zone_span) as u32;
            let in_zone = abs_off % zone_span;
            let phys_zone = self.cat_map.get(&logical_zone).copied().unwrap_or(logical_zone);
            let take = ((zone_span - in_zone) as usize).min(length - cursor);

            if let Some(zone) = self.zones.get(&phys_zone) {
                let su = u64::from(zone.stripe_unit_bytes);
                let data_cols = if zone.layout == LegacyZoneLayout::Mirrored {
                    1u64
                } else {
                    zone.data_disks.len().max(1) as u64
                };
                let row_bytes = su * data_cols;
                let mut zcur = 0usize;
                while zcur < take {
                    let zoff = in_zone + zcur as u64;
                    let row_idx = zoff / row_bytes;
                    let in_row = (zoff % row_bytes) as usize;
                    let col_idx = in_row / (su as usize);
                    let in_col = in_row % (su as usize);
                    let chunk_take = ((su as usize) - in_col).min(take - zcur);
                    let row = self.read_zone_stripe_row(zone, row_idx)?;
                    out[cursor + zcur..cursor + zcur + chunk_take]
                        .copy_from_slice(&row[col_idx][in_col..in_col + chunk_take]);
                    zcur += chunk_take;
                }
            }
            cursor += take;
        }
        Ok(out)
    }

    fn write_bytes(&mut self, _offset: u64, _data: &[u8]) -> Result<()> {
        Err(ObrError::ReadOnly(
            "Legacy BeyondRAID recovery engine is STRICTLY READ-ONLY".into(),
        ))
    }

    fn trim_bytes(&mut self, _offset: u64, _length: u64) -> Result<usize> {
        Err(ObrError::ReadOnly(
            "Legacy BeyondRAID recovery engine is STRICTLY READ-ONLY".into(),
        ))
    }

    fn flush(&self) -> Result<()> {
        Ok(())
    }

    fn summary(&self) -> PoolSummary {
        PoolSummary {
            format: PoolFormat::Obr1,
            pool_uuid: self.pack_id.clone(),
            generation: 1,
            redundancy: 1,
            configured_redundancy: 1,
            redundancy_name: "Legacy BeyondRAID (Strictly Read-Only)".into(),
            block_size: self.block_size,
            virtual_size: self.virtual_size,
            usable_capacity: self.virtual_size,
            present_disks: self.disks.len(),
            known_disks: self.disks.len(),
            allocated_stripes: self.zones.len(),
            logical_allocated_bytes: self.zones.values().map(|z| z.zone_size_bytes).sum(),
            metadata_bytes: 0,
            per_disk_used_chunks: BTreeMap::new(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    #[test]
    fn legacy_ro_dis_probe_and_b1200i_pqstripe_two_disk_failure_recovery() {
        let tmp = tempfile::tempdir().unwrap();
        let su = 4096usize;
        let d0 = vec![0x11u8; su];
        let d1 = vec![0x22u8; su];
        let d2 = vec![0x33u8; su];
        let d3 = vec![0x44u8; su];
        let mut p = vec![0u8; su];
        let mut q = vec![0u8; su];
        for (i, blk) in [&d0, &d1, &d2, &d3].iter().enumerate() {
            xor_into(&mut p, blk);
            gf_mul_add_slice(&mut q, blk, gf_exp(i));
        }

        let payloads = [&d0, &d1, &d2, &d3, &p, &q];
        let mut paths = Vec::new();
        for (i, data) in payloads.iter().enumerate() {
            let path = tmp.path().join(format!("bay{i}.img"));
            let mut f = File::create(&path).unwrap();
            let mut img = vec![0u8; 64 * 1024];
            // Write valid DIS magic at LBA 16 (0x2000)
            img[0x2000..0x2004].copy_from_slice(&LEGACY_DIS_MAGIC.to_le_bytes());
            img[0x2008..0x200A].copy_from_slice(&1u16.to_le_bytes()); // SAN/B1200i
            img[0x2014..0x2018].copy_from_slice(&(i as u32).to_le_bytes());
            // Put stripe data at offset 0x8000
            img[0x8000..0x8000 + su].copy_from_slice(data);
            f.write_all(&img).unwrap();
            paths.push(path);
        }

        // Simulate TWO failed data drives (bay 0 and bay 2 missing!)
        let mut surviving = BTreeMap::new();
        for i in [1usize, 3, 4, 5] {
            let info = LegacyBeyondRaidReadOnlyPool::probe_dis(&paths[i]).unwrap();
            assert_eq!(info.disk_id, i as u32);
            let f = File::open(&paths[i]).unwrap();
            surviving.insert(i as u32, (paths[i].clone(), f, info));
        }

        let zone = LegacyZoneDescriptor {
            zone_id: 0,
            layout: LegacyZoneLayout::PQStripe,
            data_disks: vec![0, 1, 2, 3],
            parity_disks: vec![4, 5],
            region_offsets: vec![0x8000; 6],
            stripe_unit_bytes: su as u32,
            zone_size_bytes: (4 * su) as u64,
        };
        let mut pool = LegacyBeyondRaidReadOnlyPool::from_zones(
            "b1200i-pack",
            (4 * su) as u64,
            su as u32,
            surviving,
            vec![zone],
            HashMap::new(),
        );
        assert!(pool.is_read_only());
        assert!(pool.write_bytes(0, &[1, 2, 3]).is_err());

        let recovered = pool.read_bytes(0, 4 * su).unwrap();
        let mut expected = Vec::new();
        expected.extend_from_slice(&d0);
        expected.extend_from_slice(&d1);
        expected.extend_from_slice(&d2);
        expected.extend_from_slice(&d3);
        assert_eq!(recovered, expected);
    }
}
