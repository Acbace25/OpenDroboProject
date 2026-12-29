//! Nested / Multi-Vdev Topologies, Declarative Pool Specs (`obr apply`),
//! Partial-Pool Forensic Rescue (`obr rescue`), and Multipath SCSI Persistent Reservations.

use std::collections::BTreeSet;
use std::fs::File;
use std::io::Write;
use std::path::Path;
use std::sync::Mutex;

use serde::{Deserialize, Serialize};

use crate::block_pool::{CompressionCodec, DiskTier, LunIntent, Obr2Profile};
use crate::cache::WriteCachePolicy;
use crate::datasets::{ChecksumAlgo, DatasetCreateConfig, DatasetQos};
use crate::disk::{read_exact_file_at, LockedMember};
use crate::error::Result;
use crate::obr2::{
    parse_obr2_disk_header, parse_obr2_superblock, Obr2DiskHeader, Obr2OpenOptions, Obr2Pool,
    Obr2RootSuperblock, OBR2_DISK_HEADER_SIZE, OBR2_SB_SLOT_A_OFFSET, OBR2_SB_SLOT_B_OFFSET,
    OBR2_SB_SLOT_SIZE,
};
use crate::policy::PoolPolicyConfig;

// ---------------------------------------------------------------------------
// 1. Nested / Multi-Vdev Topologies (`VdevGroup`)
// ---------------------------------------------------------------------------

/// Redundancy topology for an independent vdev group inside a multi-vdev `OBR2` pool.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum VdevKind {
    /// Pure mirror group (fast random IOPS, 2..=5 way mirrors).
    Mirror,
    /// Generalized Cauchy Reed-Solomon group with explicit parity width `t = 1..=4`.
    CauchyRs { redundancy: u8 },
    /// Auto-adaptive mixed mirror + Cauchy RS vdev.
    Mixed,
}

impl VdevKind {
    pub fn parse(s: &str) -> Option<Self> {
        match s.trim().to_ascii_lowercase().as_str() {
            "mirror" => Some(Self::Mirror),
            "sdr" | "rs1" | "cauchy1" => Some(Self::CauchyRs { redundancy: 1 }),
            "ddr" | "rs2" | "cauchy2" => Some(Self::CauchyRs { redundancy: 2 }),
            "tdr" | "rs3" | "cauchy3" => Some(Self::CauchyRs { redundancy: 3 }),
            "qdr" | "rs4" | "cauchy4" => Some(Self::CauchyRs { redundancy: 4 }),
            "mixed" | "auto" => Some(Self::Mixed),
            _ => None,
        }
    }
}

/// Named independent disk subset (vdev) inside an `OBR2` pool (`OBR2MET2`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct VdevGroup {
    pub name: String,
    pub kind: VdevKind,
    pub disk_slots: Vec<u16>,
    #[serde(default)]
    pub tier: DiskTier,
}

/// Live inspection entry for one [`VdevGroup`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct VdevStatusEntry {
    pub name: String,
    pub kind: VdevKind,
    pub tier: DiskTier,
    pub disk_slots: Vec<u16>,
    pub present_disks: usize,
    pub total_disks: usize,
    pub free_chunks: u64,
    pub total_chunks: u64,
}

/// Pool-wide multi-vdev status report (`obr vdev status`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct VdevStatusReport {
    pub vdevs: Vec<VdevStatusEntry>,
    pub unassigned_slots: Vec<u16>,
}

// ---------------------------------------------------------------------------
// 2. Declarative Pool & Dataset Configuration (`obr apply -f spec.json`)
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DeclarativeDatasetSpec {
    pub name: String,
    pub virtual_size: u64,
    #[serde(default)]
    pub redundancy: Option<usize>,
    #[serde(default)]
    pub compression: Option<CompressionCodec>,
    #[serde(default)]
    pub checksum: Option<ChecksumAlgo>,
    #[serde(default)]
    pub intent: Option<LunIntent>,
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
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DeclarativeVdevSpec {
    pub name: String,
    pub kind: VdevKind,
    pub disk_slots: Vec<u16>,
    #[serde(default)]
    pub tier: DiskTier,
}

/// Declarative desired-state configuration for an `OBR2` pool (`obr apply`).
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct DeclarativePoolSpec {
    #[serde(default)]
    pub profile: Option<Obr2Profile>,
    #[serde(default)]
    pub compression: Option<CompressionCodec>,
    #[serde(default)]
    pub checksum: Option<ChecksumAlgo>,
    #[serde(default)]
    pub dedup_enabled: Option<bool>,
    #[serde(default)]
    pub adaptive_striping: Option<bool>,
    #[serde(default)]
    pub write_cache_policy: Option<WriteCachePolicy>,
    #[serde(default)]
    pub verify_reads: Option<bool>,
    #[serde(default)]
    pub policy: Option<PoolPolicyConfig>,
    #[serde(default)]
    pub vdevs: Vec<DeclarativeVdevSpec>,
    #[serde(default)]
    pub datasets: Vec<DeclarativeDatasetSpec>,
}

/// Summary of declarative convergence changes applied by [`apply_declarative_spec`].
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct ApplySpecReport {
    pub actions_applied: Vec<String>,
    pub datasets_created: usize,
    pub vdevs_configured: usize,
    pub final_generation: u64,
}

/// Converge a live `OBR2` pool idempotently to match a [`DeclarativePoolSpec`].
pub fn apply_declarative_spec(
    pool: &mut Obr2Pool,
    spec: &DeclarativePoolSpec,
) -> Result<ApplySpecReport> {
    let mut rep = ApplySpecReport::default();

    if let Some(codec) = spec.compression {
        pool.set_compression(codec)?;
        rep.actions_applied
            .push(format!("compression={}", codec.display_name()));
    }
    if let Some(algo) = spec.checksum {
        pool.set_checksum_algo(algo)?;
        rep.actions_applied
            .push(format!("checksum={}", algo.display_name()));
    }
    if let Some(dedup) = spec.dedup_enabled {
        pool.set_dedup(dedup)?;
        rep.actions_applied.push(format!("dedup={dedup}"));
    }
    if let Some(adaptive) = spec.adaptive_striping {
        pool.set_adaptive_striping(adaptive)?;
        rep.actions_applied
            .push(format!("adaptive_striping={adaptive}"));
    }
    if let Some(wcp) = spec.write_cache_policy {
        pool.set_write_cache_policy(wcp)?;
        rep.actions_applied
            .push(format!("write_cache_policy={}", wcp.display_name()));
    }
    if let Some(vr) = spec.verify_reads {
        pool.set_verify_reads(vr)?;
        rep.actions_applied.push(format!("verify_reads={vr}"));
    }
    if let Some(ref pol) = spec.policy {
        pool.set_policy(pol.clone())?;
        rep.actions_applied.push("policy=updated".into());
    }
    for v in &spec.vdevs {
        pool.define_vdev_group(VdevGroup {
            name: v.name.clone(),
            kind: v.kind,
            disk_slots: v.disk_slots.clone(),
            tier: v.tier,
        })?;
        rep.vdevs_configured += 1;
        rep.actions_applied.push(format!("vdev={}", v.name));
    }
    for ds in &spec.datasets {
        if pool.get_dataset_summary(&ds.name).is_none() {
            pool.create_dataset(DatasetCreateConfig {
                name: ds.name.clone(),
                virtual_size: ds.virtual_size,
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
            })?;
            rep.datasets_created += 1;
            rep.actions_applied.push(format!("dataset:create={}", ds.name));
        }
    }
    if let Some(prof) = spec.profile {
        pool.pin_profile(Some(prof))?;
        rep.actions_applied.push(format!("pin_profile={prof:?}"));
    }

    rep.final_generation = pool.generation();
    Ok(rep)
}

// ---------------------------------------------------------------------------
// 3. Partial-Pool Strictly Read-Only Forensic Rescue (`obr rescue`)
// ---------------------------------------------------------------------------

/// Per-disk forensic inspection line returned by [`forensic_rescue_pool`].
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ForensicDiskScan {
    pub path: String,
    pub pool_uuid: Option<String>,
    pub disk_uuid: Option<String>,
    pub block_size: Option<u32>,
    pub total_chunks: Option<u64>,
    pub highest_valid_generation: Option<u64>,
    pub notes: Vec<String>,
}

/// Result of a strictly read-only forensic scan & extraction of a damaged/partial `OBR2` pool.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ForensicRescueReport {
    pub scanned_disks: Vec<ForensicDiskScan>,
    pub pool_uuid: Option<String>,
    pub recovered_generation: Option<u64>,
    pub stripes_total: usize,
    pub stripes_recovered: usize,
    pub stripes_unrecoverable: usize,
    pub unrecoverable_stripe_ids: Vec<u64>,
    pub bytes_extracted: u64,
    pub output_path: Option<String>,
}

/// Strictly read-only emergency forensic scanner & extractor for damaged or sub-quorum `OBR2` disks.
///
/// Opens every disk strictly read-only (`read_only_unlocked`), reports exact per-disk headers and
/// superblock generations, and when `output_image` is provided extracts every surviving stripe
/// (zero-filling unrecoverable gaps and listing their exact stripe IDs so nothing is silent!).
pub fn forensic_rescue_pool<P: AsRef<Path>>(
    disk_paths: &[P],
    output_image: Option<&Path>,
    encryption_key: Option<crate::crypto::KeyMaterial>,
) -> Result<ForensicRescueReport> {
    let mut scans = Vec::with_capacity(disk_paths.len());
    let mut valid_paths: Vec<&Path> = Vec::new();
    let mut pool_uuid: Option<String> = None;

    for p in disk_paths {
        let path = p.as_ref();
        let mut scan = ForensicDiskScan {
            path: path.display().to_string(),
            pool_uuid: None,
            disk_uuid: None,
            block_size: None,
            total_chunks: None,
            highest_valid_generation: None,
            notes: Vec::new(),
        };
        match LockedMember::open_read_only_unlocked(path) {
            Err(e) => scan.notes.push(format!("open failed: {e}")),
            Ok((file, _id, _len, _canon)) => {
                let mut hdr_raw = vec![0u8; OBR2_DISK_HEADER_SIZE];
                if let Err(e) = read_exact_file_at(&file, 0, &mut hdr_raw) {
                    scan.notes.push(format!("header read failed: {e}"));
                } else {
                    match parse_obr2_disk_header(&hdr_raw) {
                        Err(e) => scan.notes.push(format!("invalid OBR2 header: {e}")),
                        Ok(Obr2DiskHeader {
                            pool_uuid: pu,
                            disk_uuid: du,
                            block_size: bs,
                            total_chunks: tc,
                            ..
                        }) => {
                            if pool_uuid.is_none() {
                                pool_uuid = Some(pu.clone());
                            }
                            scan.pool_uuid = Some(pu);
                            scan.disk_uuid = Some(du);
                            scan.block_size = Some(bs);
                            scan.total_chunks = Some(tc);
                            let mut max_gen: Option<u64> = None;
                            for (idx, off) in [
                                (0u64, OBR2_SB_SLOT_A_OFFSET),
                                (1u64, OBR2_SB_SLOT_B_OFFSET),
                            ] {
                                let mut sb_raw = vec![0u8; OBR2_SB_SLOT_SIZE];
                                if read_exact_file_at(&file, off, &mut sb_raw).is_ok() {
                                    if let Ok(Some(Obr2RootSuperblock { generation, .. })) =
                                        parse_obr2_superblock(&sb_raw, idx)
                                    {
                                        max_gen = Some(max_gen.map_or(generation, |g| g.max(generation)));
                                    }
                                }
                            }
                            scan.highest_valid_generation = max_gen;
                            valid_paths.push(path);
                        }
                    }
                }
            }
        }
        scans.push(scan);
    }

    if valid_paths.is_empty() {
        return Ok(ForensicRescueReport {
            scanned_disks: scans,
            pool_uuid,
            recovered_generation: None,
            stripes_total: 0,
            stripes_recovered: 0,
            stripes_unrecoverable: 0,
            unrecoverable_stripe_ids: Vec::new(),
            bytes_extracted: 0,
            output_path: None,
        });
    }

    let mut opts = Obr2OpenOptions::read_only_unlocked();
    opts.encryption_key = encryption_key;
    let pool = Obr2Pool::open(&valid_paths, opts)?;
    let ids = pool.stripe_ids();
    let bs = u64::from(pool.block_size);
    let mut recovered = 0usize;
    let mut unrecoverable = Vec::new();
    let mut bytes_extracted = 0u64;

    let mut out_file = match output_image {
        Some(op) => {
            let f = File::create(op)?;
            f.set_len(pool.virtual_size)?;
            Some(f)
        }
        None => None,
    };

    for &sid in &ids {
        match pool.read_stripe(sid) {
            Ok((blocks, _notes)) => {
                recovered += 1;
                let flat_len = (blocks.len() as u64).saturating_mul(bs);
                bytes_extracted = bytes_extracted.saturating_add(flat_len);
                if let Some(ref mut f) = out_file {
                    use std::io::Seek;
                    let off = sid.saturating_mul(bs);
                    f.seek(std::io::SeekFrom::Start(off))?;
                    for b in &blocks {
                        f.write_all(b)?;
                    }
                }
            }
            Err(_) => {
                unrecoverable.push(sid);
            }
        }
    }
    if let Some(ref mut f) = out_file {
        f.flush()?;
    }

    Ok(ForensicRescueReport {
        scanned_disks: scans,
        pool_uuid: Some(pool.pool_uuid().to_string()),
        recovered_generation: Some(pool.generation()),
        stripes_total: ids.len(),
        stripes_recovered: recovered,
        stripes_unrecoverable: unrecoverable.len(),
        unrecoverable_stripe_ids: unrecoverable,
        bytes_extracted,
        output_path: output_image.map(|p| p.display().to_string()),
    })
}

// ---------------------------------------------------------------------------
// 4. Multipath & SCSI-3 Persistent Reservation Fencing (`ReservationManager`)
// ---------------------------------------------------------------------------

/// SCSI-3 Persistent Reservation state for dual-host multipath HA fencing over iSCSI.
#[derive(Debug, Default)]
pub struct ReservationManager {
    inner: Mutex<ReservationState>,
}

#[derive(Debug, Default)]
struct ReservationState {
    generation: u32,
    registered_keys: BTreeSet<u64>,
    holder_key: Option<u64>,
    reservation_type: u8, // 1 = Write Exclusive, 3 = Exclusive Access, etc.
}

impl ReservationManager {
    pub fn new() -> Self {
        Self::default()
    }

    /// Register a host initiator key (`PR-OUT REGISTER`).
    pub fn register(&self, key: u64) -> u32 {
        let mut g = self.inner.lock().unwrap();
        if key != 0 {
            g.registered_keys.insert(key);
        }
        g.generation = g.generation.wrapping_add(1);
        g.generation
    }

    /// Acquire exclusive write reservation (`PR-OUT RESERVE`).
    pub fn reserve(&self, key: u64, res_type: u8) -> bool {
        let mut g = self.inner.lock().unwrap();
        if !g.registered_keys.contains(&key) {
            return false;
        }
        match g.holder_key {
            None => {
                g.holder_key = Some(key);
                g.reservation_type = res_type;
                true
            }
            Some(h) if h == key => true,
            Some(_) => false,
        }
    }

    /// Preempt another host's reservation (`PR-OUT PREEMPT`) — fences stale HA node immediately!
    pub fn preempt(&self, my_key: u64, victim_key: u64, res_type: u8) -> bool {
        let mut g = self.inner.lock().unwrap();
        if !g.registered_keys.contains(&my_key) {
            return false;
        }
        g.registered_keys.remove(&victim_key);
        if g.holder_key == Some(victim_key) {
            g.holder_key = Some(my_key);
            g.reservation_type = res_type;
        }
        g.generation = g.generation.wrapping_add(1);
        true
    }

    /// Release a held reservation (`PR-OUT RELEASE`).
    pub fn release(&self, key: u64) -> bool {
        let mut g = self.inner.lock().unwrap();
        if g.holder_key == Some(key) {
            g.holder_key = None;
            g.reservation_type = 0;
            true
        } else {
            false
        }
    }

    /// Check whether a write from `initiator_key` is permitted under active HA reservation.
    pub fn check_write_allowed(&self, initiator_key: Option<u64>) -> bool {
        let g = self.inner.lock().unwrap();
        match g.holder_key {
            None => true,
            Some(h) => initiator_key == Some(h),
        }
    }

    /// Encode SCSI `PERSISTENT RESERVE IN` Read Keys (SA `0x00`) payload.
    pub fn encode_pr_in_keys(&self) -> Vec<u8> {
        let g = self.inner.lock().unwrap();
        let add_len = (g.registered_keys.len() * 8) as u32;
        let mut out = Vec::with_capacity(8 + add_len as usize);
        out.extend_from_slice(&g.generation.to_be_bytes());
        out.extend_from_slice(&add_len.to_be_bytes());
        for k in &g.registered_keys {
            out.extend_from_slice(&k.to_be_bytes());
        }
        out
    }

    /// Encode SCSI `PERSISTENT RESERVE IN` Read Reservation (SA `0x01`) payload.
    pub fn encode_pr_in_reservation(&self) -> Vec<u8> {
        let g = self.inner.lock().unwrap();
        let mut out = Vec::with_capacity(24);
        out.extend_from_slice(&g.generation.to_be_bytes());
        if let Some(h) = g.holder_key {
            out.extend_from_slice(&16u32.to_be_bytes());
            out.extend_from_slice(&h.to_be_bytes());
            out.extend_from_slice(&[0u8; 5]);
            out.push(g.reservation_type);
            out.extend_from_slice(&[0u8; 2]);
        } else {
            out.extend_from_slice(&0u32.to_be_bytes());
        }
        out
    }
}
