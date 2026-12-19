//! Live `openbeyondraid` (`OBR1` + `OBR2`) storage controller backing the Hardware Bench UI.
//!
//! Every action executes real `Obr1Pool` / `Obr2Pool` disk operations on sandboxed `.img`
//! member files (never touching `/dev/*` or `/mnt/*`): real CoW writes, real CRC32C bit-rot
//! injection and parity self-healing scrubs, real degraded drive pulls + rebuilds, real
//! `add_disk()` online expansion, real `TRIM`, and real atomic `relayout_redundancy(1..=4)`.

use std::collections::BTreeSet;
use std::fs::{self, OpenOptions};
use std::os::unix::fs::FileExt;
use std::path::{Path, PathBuf};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use openbeyondraid::block_pool::{BlockPool, PoolFormat, PoolSummary};
use openbeyondraid::disk::calc_usable_chunks;
use openbeyondraid::obr1::{DATA_ARENA_OFFSET as OBR1_ARENA_OFF, Obr1OpenOptions, Obr1Pool};
use openbeyondraid::obr2::{OBR2_DATA_ARENA_OFFSET, Obr2OpenOptions, Obr2Pool};
use openbeyondraid::{ObrError, Result, detect_disk_format};

pub const BLOCK_SIZE: u32 = 4096;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ChassisKind {
    FourBay,
    FiveBay,
    EightBay,
    TwelveBay,
}

impl ChassisKind {
    pub fn bay_count(self) -> usize {
        match self {
            Self::FourBay => 4,
            Self::FiveBay => 5,
            Self::EightBay => 8,
            Self::TwelveBay => 12,
        }
    }

    pub fn bezel_grid(self) -> (usize, usize) {
        match self {
            Self::FourBay => (1, 4),
            Self::FiveBay => (1, 5),
            Self::EightBay => (2, 4),
            Self::TwelveBay => (4, 3),
        }
    }

    pub fn family(self) -> &'static str {
        match self {
            Self::FourBay => "4-bay (Mini / Gen3)",
            Self::FiveBay => "5-bay (5D / 5N / 5N2)",
            Self::EightBay => "8-bay (B800fs / B810n)",
            Self::TwelveBay => "12-bay (B1200i)",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PoolMode {
    Obr2Native,
    Obr1Compatible,
    ReadOnly,
}

impl PoolMode {
    pub fn label(self) -> &'static str {
        match self {
            Self::Obr2Native => "OBR2 Native R/W Pool",
            Self::Obr1Compatible => "OBR1 Compatible Pool",
            Self::ReadOnly => "OBR1 · STRICT READ-ONLY",
        }
    }

    pub fn short(self) -> &'static str {
        match self {
            Self::Obr2Native => "OBR2 R/W",
            Self::Obr1Compatible => "OBR1 R/W",
            Self::ReadOnly => "Read-Only",
        }
    }

    pub fn is_read_only(self) -> bool {
        matches!(self, Self::ReadOnly)
    }

    pub fn max_redundancy(self) -> usize {
        match self {
            Self::Obr2Native => 4,
            Self::Obr1Compatible => 2,
            Self::ReadOnly => 0,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BayStatus {
    Healthy,
    Warning,
    Pulled,
    Empty,
}

impl BayStatus {
    pub fn label(self) -> &'static str {
        match self {
            Self::Healthy => "Healthy",
            Self::Warning => "Bit-rot detected",
            Self::Pulled => "Pulled / offline",
            Self::Empty => "Empty bay",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LedColor {
    Off,
    Green,
    Amber,
    Red,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Led {
    pub color: LedColor,
    pub blink: bool,
    pub alternate: LedColor,
    pub activity: bool,
}

impl Led {
    pub fn steady(color: LedColor) -> Self {
        Self {
            color,
            blink: false,
            alternate: color,
            activity: false,
        }
    }

    pub fn blinking(color: LedColor, alternate: LedColor) -> Self {
        Self {
            color,
            blink: true,
            alternate,
            activity: true,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HealthLevel {
    Good,
    Warning,
    Critical,
    ReadOnly,
}

#[derive(Clone, Debug)]
pub struct HealthVerdict {
    pub level: HealthLevel,
    pub headline: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum LogLevel {
    Info,
    Ok,
    Warn,
    Error,
}

#[derive(Clone, Debug)]
pub struct LogEvent {
    pub time: String,
    pub tag: &'static str,
    pub level: LogLevel,
    pub message: String,
}

/// Physical slot inside a live bench chassis.
#[derive(Clone, Debug)]
pub struct BaySlot {
    pub index: usize,
    pub path: Option<PathBuf>,
    pub disk_uuid: Option<String>,
    pub size_bytes: u64,
    pub total_chunks: u64,
    pub used_chunks: u64,
    pub status: BayStatus,
    pub bitrot_chunks: usize,
    pub healed_chunks: usize,
}

impl BaySlot {
    pub fn short_uuid(&self) -> String {
        match &self.disk_uuid {
            Some(u) => format!("UUID {}", &u[..u.len().min(12)]),
            None => "empty bay".into(),
        }
    }
}

/// Breakdown of mixed-drive pool capacity in bytes for a target redundancy `t`.
#[derive(Clone, Copy, Debug, Default)]
pub struct CapacityBreakdown {
    pub raw_bytes: u64,
    pub usable_bytes: u64,
    pub used_bytes: u64,
    pub free_bytes: u64,
    pub parity_bytes: u64,
    pub beyond_reach_bytes: u64,
    pub supported: bool,
}

/// Real underlying OpenBeyondRAID handle (either `OBR1` or `OBR2`).
enum LiveHandle {
    Obr1(Obr1Pool),
    Obr2(Obr2Pool),
}

impl LiveHandle {
    fn summary(&self) -> PoolSummary {
        match self {
            Self::Obr1(p) => p.summary(),
            Self::Obr2(p) => p.summary(),
        }
    }
}

/// One live, disk-backed OpenBeyondRAID chassis on the Hardware Bench.
pub struct LiveBenchPool {
    pub name: String,
    pub model_name: String,
    pub pmu_name: String,
    pub chassis: ChassisKind,
    pub mode: PoolMode,
    pub dir: PathBuf,
    pub bays: Vec<BaySlot>,
    pub summary: PoolSummary,
    pub last_scrub_chunks: usize,
    pub total_rot_detected: usize,
    pub total_rot_healed: usize,
    pub last_op_ms: Option<f64>,
    pub events: Vec<LogEvent>,
    handle: Option<LiveHandle>,
    next_stripe_id: u64,
}

/// Immutable view snapshot passed to the GPUI view layer so rendering never borrows mutable handles.
#[derive(Clone, Debug)]
pub struct PoolSnapshot {
    pub name: String,
    pub model_name: String,
    pub pmu_name: String,
    pub chassis: ChassisKind,
    pub mode: PoolMode,
    pub dir_display: String,
    pub bays: Vec<BaySlot>,
    pub summary: PoolSummary,
    pub capacity: CapacityBreakdown,
    pub relayout_options: Vec<(usize, CapacityBreakdown)>,
    pub health: HealthVerdict,
    pub capacity_leds: usize,
    pub total_rot_detected: usize,
    pub total_rot_healed: usize,
    pub last_scrub_chunks: usize,
    pub last_op_ms: Option<f64>,
    pub events: Vec<LogEvent>,
}

impl PoolSnapshot {
    pub fn bay_led(&self, index: usize) -> Led {
        let Some(bay) = self.bays.get(index) else {
            return Led::steady(LedColor::Off);
        };
        match bay.status {
            BayStatus::Healthy => Led::steady(LedColor::Green),
            BayStatus::Warning => Led::blinking(LedColor::Amber, LedColor::Green),
            BayStatus::Pulled => Led::blinking(LedColor::Red, LedColor::Off),
            BayStatus::Empty => Led::steady(LedColor::Off),
        }
    }

    pub fn power_led(&self) -> Led {
        match self.health.level {
            HealthLevel::Good | HealthLevel::ReadOnly => Led::steady(LedColor::Green),
            HealthLevel::Warning => Led::blinking(LedColor::Amber, LedColor::Green),
            HealthLevel::Critical => Led::blinking(LedColor::Red, LedColor::Amber),
        }
    }
}

/// Interactive actions triggered by the Hardware Bench UI or tests.
#[derive(Clone, Debug)]
pub enum BenchAction {
    SelectPool(usize),
    PullBay(usize),
    ReinsertBay(usize),
    AddBay { bay: Option<usize>, size_kb: usize },
    InjectBitRot { bay: Option<usize> },
    ScrubAndHeal,
    WriteSampleData,
    TrimSampleData,
    SetRedundancy(usize),
}

/// Top-level live storage manager holding all real `OBR1`/`OBR2` bench pools.
pub struct LiveBenchManager {
    pub sandbox_root: PathBuf,
    pub pools: Vec<LiveBenchPool>,
    pub selected: usize,
    pub ticks: u64,
}

impl LiveBenchManager {
    /// Provision (or reopen) the 4 real sandboxed disk pools in `root`.
    /// Safe and 100% offline: operates strictly on `.img` files inside `root`.
    pub fn open_sandbox(root: &Path, reset: bool) -> Result<Self> {
        if reset && root.exists() {
            fs::remove_dir_all(root)?;
        }
        fs::create_dir_all(root)?;

        let studio = init_or_open_sandbox_pool(
            &root.join("studio-obr2-5bay"),
            "Studio",
            "Drobo 5N2",
            "TI MSP430F2252",
            ChassisKind::FiveBay,
            PoolMode::Obr2Native,
            2,
            &[1024, 1536, 2048, 3072], // 4 filled + 1 empty bay for live `add_disk()`!
        )?;

        let vault = init_or_open_sandbox_pool(
            &root.join("vault-obr2-8bay-tdr"),
            "Vault",
            "Drobo B810n",
            "TI MSP430F2272",
            ChassisKind::EightBay,
            PoolMode::Obr2Native,
            3,
            &[768, 768, 1024, 1024, 1280, 1536, 2048, 2560], // 8-bay TDR (survives 3 failures!)
        )?;

        let gen3 = init_or_open_sandbox_pool(
            &root.join("gen3-obr1-4bay"),
            "Gen3",
            "Drobo Gen3",
            "TI MSP430F2252",
            ChassisKind::FourBay,
            PoolMode::Obr1Compatible,
            1,
            &[768, 1024, 1280, 1536], // 100% Python-compatible OBR1
        )?;

        let archive_ro = init_or_open_sandbox_pool(
            &root.join("archive-obr1-ro"),
            "Archive RO",
            "Drobo 5N",
            "TI MSP430F2252",
            ChassisKind::FiveBay,
            PoolMode::ReadOnly,
            2,
            &[768, 1024, 1024, 1536, 2048], // Real OBR1 opened strictly read_only=true!
        )?;

        Ok(Self {
            sandbox_root: root.to_path_buf(),
            pools: vec![studio, vault, gen3, archive_ro],
            selected: 0,
            ticks: 0,
        })
    }

    /// Open a user-supplied list of existing `OBR1` or `OBR2` `.img` files directly.
    pub fn open_custom_disks(paths: &[PathBuf], read_only: bool) -> Result<Self> {
        if paths.is_empty() {
            return Err(ObrError::InvalidArgument("No disk images provided".into()));
        }
        let fmt = detect_disk_format(&paths[0])?;
        let mode = if read_only {
            PoolMode::ReadOnly
        } else {
            match fmt {
                PoolFormat::Obr1 => PoolMode::Obr1Compatible,
                PoolFormat::Obr2 => PoolMode::Obr2Native,
            }
        };
        let chassis = match paths.len() {
            0..=4 => ChassisKind::FourBay,
            5 => ChassisKind::FiveBay,
            6..=8 => ChassisKind::EightBay,
            _ => ChassisKind::TwelveBay,
        };
        let handle = open_handle(fmt, paths, read_only)?;
        let dir = paths[0]
            .parent()
            .map(Path::to_path_buf)
            .unwrap_or_else(|| PathBuf::from("."));
        let pool = build_live_pool(
            "Custom Pool",
            match chassis {
                ChassisKind::FourBay => "Drobo Gen3",
                ChassisKind::FiveBay => "Drobo 5N2",
                ChassisKind::EightBay => "Drobo B810n",
                ChassisKind::TwelveBay => "Drobo B1200i",
            },
            "Host Disks",
            chassis,
            mode,
            dir,
            paths,
            handle,
        );
        Ok(Self {
            sandbox_root: paths[0]
                .parent()
                .map(Path::to_path_buf)
                .unwrap_or_else(|| PathBuf::from(".")),
            pools: vec![pool],
            selected: 0,
            ticks: 0,
        })
    }

    pub fn tick(&mut self) {
        self.ticks = self.ticks.wrapping_add(1);
    }

    pub fn snapshots(&self) -> (usize, u64, Vec<PoolSnapshot>) {
        let snaps = self.pools.iter().map(LiveBenchPool::snapshot).collect();
        (self.selected, self.ticks, snaps)
    }

    pub fn apply(&mut self, action: BenchAction) -> Result<String> {
        match action {
            BenchAction::SelectPool(ix) => {
                if ix >= self.pools.len() {
                    return Err(ObrError::InvalidArgument(format!("No pool index {ix}")));
                }
                self.selected = ix;
                Ok(format!("Switched bench to {}", self.pools[ix].name))
            }
            other => {
                let pool = &mut self.pools[self.selected];
                pool.apply(other)
            }
        }
    }
}

impl LiveBenchPool {
    pub fn snapshot(&self) -> PoolSnapshot {
        let cap = self.capacity_for(self.summary.configured_redundancy);
        let max_t = if self.mode == PoolMode::Obr2Native { 4 } else { 2 };
        let relayout_options = (1..=4)
            .map(|t| {
                let mut c = self.capacity_for(t);
                if t > max_t {
                    c.supported = false;
                }
                (t, c)
            })
            .collect();
        let health = self.health();
        let capacity_leds = if cap.usable_bytes == 0 {
            0
        } else {
            let frac = (cap.used_bytes as f64 / cap.usable_bytes as f64).clamp(0.0, 1.0);
            ((frac * 10.0).ceil() as usize).clamp(if cap.used_bytes > 0 { 1 } else { 0 }, 10)
        };

        PoolSnapshot {
            name: self.name.clone(),
            model_name: self.model_name.clone(),
            pmu_name: self.pmu_name.clone(),
            chassis: self.chassis,
            mode: self.mode,
            dir_display: self.dir.display().to_string(),
            bays: self.bays.clone(),
            summary: self.summary.clone(),
            capacity: cap,
            relayout_options,
            health,
            capacity_leds,
            total_rot_detected: self.total_rot_detected,
            total_rot_healed: self.total_rot_healed,
            last_scrub_chunks: self.last_scrub_chunks,
            last_op_ms: self.last_op_ms,
            events: self.events.clone(),
        }
    }

    fn capacity_for(&self, t: usize) -> CapacityBreakdown {
        let bs = u64::from(self.summary.block_size);
        let present_chunks: Vec<u64> = self
            .bays
            .iter()
            .filter(|b| matches!(b.status, BayStatus::Healthy | BayStatus::Warning))
            .map(|b| b.total_chunks)
            .collect();
        let raw_chunks: u64 = present_chunks.iter().sum();
        let supported = present_chunks.len() >= t + 1;
        let usable_chunks = if supported {
            calc_usable_chunks(&present_chunks, t)
        } else {
            0
        };

        // Compute exact mixed-drive parity vs unprotected excess chunks:
        // Sorting chunk counts ascending, the top `t` drives cannot use capacity above
        // the `(n - t - 1)`-th drive's tier; everything below that tier contributes parity.
        let mut sorted = present_chunks.clone();
        sorted.sort_unstable();
        let (parity_chunks, beyond_chunks) = if !supported {
            (0, raw_chunks)
        } else {
            let cap_tier = sorted[sorted.len() - t - 1];
            let beyond: u64 = sorted[sorted.len() - t..]
                .iter()
                .map(|&c| c.saturating_sub(cap_tier))
                .sum();
            let parity = raw_chunks
                .saturating_sub(usable_chunks)
                .saturating_sub(beyond);
            (parity, beyond)
        };

        let used_bytes = (self.summary.allocated_stripes as u64) * bs;
        let usable_bytes = usable_chunks * bs;
        CapacityBreakdown {
            raw_bytes: raw_chunks * bs,
            usable_bytes,
            used_bytes: used_bytes.min(usable_bytes),
            free_bytes: usable_bytes.saturating_sub(used_bytes),
            parity_bytes: parity_chunks * bs,
            beyond_reach_bytes: beyond_chunks * bs,
            supported,
        }
    }

    fn health(&self) -> HealthVerdict {
        if self.mode.is_read_only() {
            return HealthVerdict {
                level: HealthLevel::ReadOnly,
                headline: format!(
                    "Read-only pool locked ({} stripes, gen {}). Writes disabled at storage engine.",
                    self.summary.allocated_stripes, self.summary.generation
                ),
            };
        }
        let pulled = self.bays.iter().filter(|b| b.status == BayStatus::Pulled).count();
        let rot: usize = self.bays.iter().map(|b| b.bitrot_chunks).sum();
        let eff = self.summary.redundancy;
        if eff < 0 {
            HealthVerdict {
                level: HealthLevel::Critical,
                headline: format!(
                    "CRITICAL: {} drive(s) offline — stripe redundancy exhausted!",
                    pulled
                ),
            }
        } else if pulled > 0 && eff == 0 {
            HealthVerdict {
                level: HealthLevel::Critical,
                headline: format!(
                    "Degraded ({pulled} bay(s) pulled) — data readable via parity, 0 failures left."
                ),
            }
        } else if pulled > 0 {
            HealthVerdict {
                level: HealthLevel::Warning,
                headline: format!(
                    "Degraded ({pulled} pulled) — still protected against {eff} more failure(s)."
                ),
            }
        } else if rot > 0 {
            HealthVerdict {
                level: HealthLevel::Warning,
                headline: format!(
                    "{rot} silent bit-rot chunk(s) detected on disk — run Scrub & self-heal."
                ),
            }
        } else {
            HealthVerdict {
                level: HealthLevel::Good,
                headline: format!(
                    "Protected against any {eff} drive failure{} (gen {}, {} stripes).",
                    if eff == 1 { "" } else { "s" },
                    self.summary.generation,
                    self.summary.allocated_stripes
                ),
            }
        }
    }

    fn log(&mut self, level: LogLevel, tag: &'static str, message: impl Into<String>) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.as_secs());
        let h = (secs / 3600) % 24;
        let m = (secs / 60) % 60;
        let s = secs % 60;
        self.events.push(LogEvent {
            time: format!("{h:02}:{m:02}:{s:02}"),
            tag,
            level,
            message: message.into(),
        });
        if self.events.len() > 120 {
            let drain = self.events.len() - 120;
            self.events.drain(..drain);
        }
    }

    fn sync_from_handle(&mut self) {
        let Some(handle) = self.handle.as_ref() else {
            return;
        };
        let summary = handle.summary();
        for bay in &mut self.bays {
            if let Some(du) = &bay.disk_uuid {
                let short = &du[..du.len().min(8)];
                bay.used_chunks = summary.per_disk_used_chunks.get(short).copied().unwrap_or(0);
            } else {
                bay.used_chunks = 0;
            }
        }
        self.summary = summary;
    }

    fn active_disk_paths(&self) -> Vec<PathBuf> {
        self.bays
            .iter()
            .filter(|b| matches!(b.status, BayStatus::Healthy | BayStatus::Warning))
            .filter_map(|b| b.path.clone())
            .collect()
    }

    fn reopen_active(&mut self) -> Result<()> {
        let fmt = match self.mode {
            PoolMode::Obr2Native => PoolFormat::Obr2,
            PoolMode::Obr1Compatible | PoolMode::ReadOnly => PoolFormat::Obr1,
        };
        let paths = self.active_disk_paths();
        if paths.is_empty() {
            return Err(ObrError::Integrity("No seated drives remaining".into()));
        }
        // Drop current handle first so `flock` releases cleanly before reopening!
        let prev = self.handle.take();
        drop(prev);
        match open_handle(fmt, &paths, self.mode.is_read_only()) {
            Ok(h) => {
                self.handle = Some(h);
                self.sync_from_handle();
                Ok(())
            }
            Err(err) => Err(err),
        }
    }

    fn verify_all_stripes_readable(&self) -> Result<usize> {
        let Some(handle) = self.handle.as_ref() else {
            return Err(ObrError::Fenced("Pool handle closed".into()));
        };
        match handle {
            LiveHandle::Obr1(p) => {
                let mut ok = 0;
                for key in p.state.stripes.keys() {
                    if let Ok(id) = key.parse::<u64>() {
                        p.read_stripe(id)?;
                        ok += 1;
                    }
                }
                Ok(ok)
            }
            LiveHandle::Obr2(p) => {
                let mut ok = 0;
                for &id in p.stripes.keys() {
                    p.read_stripe(id)?;
                    ok += 1;
                }
                Ok(ok)
            }
        }
    }

    pub fn apply(&mut self, action: BenchAction) -> Result<String> {
        if self.mode.is_read_only() {
            let msg = format!(
                "Blocked {action:?}: {} is opened strictly read-only (Obr1OpenOptions::read_only).",
                self.name
            );
            self.log(LogLevel::Error, "GUARD", msg.clone());
            return Err(ObrError::Fenced(msg));
        }

        let t0 = Instant::now();
        let res = match action {
            BenchAction::SelectPool(_) => Ok(String::new()),
            BenchAction::PullBay(idx) => self.do_pull_bay(idx),
            BenchAction::ReinsertBay(idx) => self.do_reinsert_bay(idx),
            BenchAction::AddBay { bay, size_kb } => self.do_add_bay(bay, size_kb),
            BenchAction::InjectBitRot { bay } => self.do_inject_bitrot(bay),
            BenchAction::ScrubAndHeal => self.do_scrub_and_heal(),
            BenchAction::WriteSampleData => self.do_write_sample_data(),
            BenchAction::TrimSampleData => self.do_trim_sample_data(),
            BenchAction::SetRedundancy(t) => self.do_relayout(t),
        };
        let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;
        self.last_op_ms = Some(elapsed_ms);
        res
    }

    fn do_pull_bay(&mut self, idx: usize) -> Result<String> {
        let Some(bay) = self.bays.get(idx) else {
            return Err(ObrError::InvalidArgument(format!("Invalid bay {idx}")));
        };
        if !matches!(bay.status, BayStatus::Healthy | BayStatus::Warning) {
            return Err(ObrError::InvalidArgument(format!("Bay {idx} is not seated")));
        }
        let seated_count = self
            .bays
            .iter()
            .filter(|b| matches!(b.status, BayStatus::Healthy | BayStatus::Warning))
            .count();
        let configured_t = self.summary.configured_redundancy;
        if seated_count <= 1 {
            return Err(ObrError::Integrity("Cannot pull the last remaining drive".into()));
        }

        let prev_status = self.bays[idx].status;
        self.bays[idx].status = BayStatus::Pulled;
        if let Err(err) = self.reopen_active() {
            self.bays[idx].status = prev_status;
            let _ = self.reopen_active();
            self.log(LogLevel::Error, "PULL", format!("Pull bay {idx} aborted: {err}"));
            return Err(err);
        }

        match self.verify_all_stripes_readable() {
            Ok(verified) => {
                let eff = self.summary.redundancy;
                let msg = format!(
                    "Pulled Bay {idx} — reopened degraded; {verified}/{verified} stripes verified via live parity (headroom {eff}/{configured_t})."
                );
                self.log(LogLevel::Warn, "PULL", msg.clone());
                Ok(msg)
            }
            Err(err) => {
                let msg = format!("Pulled Bay {idx} — redundancy exceeded ({err})! Reinsert to recover.");
                self.log(LogLevel::Error, "PULL", msg.clone());
                Ok(msg)
            }
        }
    }

    fn do_reinsert_bay(&mut self, idx: usize) -> Result<String> {
        let Some(bay) = self.bays.get(idx) else {
            return Err(ObrError::InvalidArgument(format!("Invalid bay {idx}")));
        };
        if bay.status != BayStatus::Pulled {
            return Err(ObrError::InvalidArgument(format!("Bay {idx} is not pulled")));
        }
        self.bays[idx].status = BayStatus::Healthy;
        self.bays[idx].bitrot_chunks = 0;
        self.reopen_active()?;

        let rebuild_res = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => p.rebuild_degraded().map(|r| r.rebuilt),
            Some(LiveHandle::Obr2(p)) => p.rebuild_degraded().map(|r| r.rebuilt),
            None => Ok(0),
        };
        self.sync_from_handle();
        match rebuild_res {
            Ok(rebuilt) => {
                let msg = format!(
                    "Reinserted Bay {idx} — real CoW rebuild completed ({rebuilt} stripes refreshed, gen {}).",
                    self.summary.generation
                );
                self.log(LogLevel::Ok, "REBUILD", msg.clone());
                Ok(msg)
            }
            Err(ObrError::NoSpace(_)) => {
                let msg = format!(
                    "Reinserted Bay {idx} ({}/{} seated) — reinsert remaining pulled bay(s) to complete wide-stripe rebuild.",
                    self.summary.present_disks, self.summary.known_disks
                );
                self.log(LogLevel::Info, "INSERT", msg.clone());
                Ok(msg)
            }
            Err(err) => Err(err),
        }
    }

    fn do_add_bay(&mut self, target_bay: Option<usize>, size_kb: usize) -> Result<String> {
        let slot_idx = match target_bay {
            Some(i) if i < self.bays.len() && self.bays[i].status == BayStatus::Empty => i,
            Some(i) => {
                return Err(ObrError::InvalidArgument(format!("Bay {i} is not empty")));
            }
            None => self
                .bays
                .iter()
                .position(|b| b.status == BayStatus::Empty)
                .ok_or_else(|| ObrError::InvalidArgument("Every bay on this chassis is full".into()))?,
        };

        let img_path = self.dir.join(format!("bay_{slot_idx}_{size_kb}k.img"));
        fs::write(&img_path, vec![0u8; size_kb * 1024])?;

        let (du, total_chunks) = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => {
                let du = p.add_disk(&img_path)?;
                let total = p.disks[&du].total_chunks;
                let _ = p.rebalance();
                (du, total)
            }
            Some(LiveHandle::Obr2(p)) => {
                let du = p.add_disk(&img_path)?;
                let slot = p.uuid_to_slot[&du];
                let total = p.disks[&slot].total_chunks;
                let _ = p.rebalance();
                (du, total)
            }
            None => return Err(ObrError::Fenced("Pool not open".into())),
        };

        let added_bytes = (size_kb as u64) * 1024;
        {
            let bay = &mut self.bays[slot_idx];
            bay.path = Some(img_path);
            bay.disk_uuid = Some(du.clone());
            bay.size_bytes = added_bytes;
            bay.total_chunks = total_chunks;
            bay.status = BayStatus::Healthy;
            bay.bitrot_chunks = 0;
        }
        self.sync_from_handle();

        let msg = format!(
            "Added {} into Bay {slot_idx} (UUID {}) — online expansion + CoW rebalance committed at gen {}.",
            format_bytes(added_bytes),
            &du[..du.len().min(8)],
            self.summary.generation
        );
        self.log(LogLevel::Ok, "EXPAND", msg.clone());
        Ok(msg)
    }

    fn do_inject_bitrot(&mut self, target_bay: Option<usize>) -> Result<String> {
        let Some(handle) = self.handle.as_ref() else {
            return Err(ObrError::Fenced("Pool not open".into()));
        };

        // Pick a real committed chunk on disk (honoring target_bay if selected) and flip bytes!
        let (bay_idx, disk_path, file_off, chunk_idx) = match handle {
            LiveHandle::Obr1(p) => {
                let target_uuid = target_bay.and_then(|i| self.bays.get(i)?.disk_uuid.clone());
                let mut chosen = None;
                for st in p.state.stripes.values() {
                    for col in &st.cols {
                        if let Some(ref want) = target_uuid {
                            if &col.disk != want {
                                continue;
                            }
                        }
                        if let Some(member) = p.disks.get(&col.disk) {
                            if let Some(b_idx) = self
                                .bays
                                .iter()
                                .position(|b| b.disk_uuid.as_deref() == Some(col.disk.as_str()))
                            {
                                let off = OBR1_ARENA_OFF + col.chunk * u64::from(p.block_size) + 64;
                                chosen = Some((b_idx, member.path.clone(), off, col.chunk));
                                break;
                            }
                        }
                    }
                    if chosen.is_some() {
                        break;
                    }
                }
                chosen.ok_or_else(|| {
                    ObrError::InvalidArgument("No allocated chunk on that bay to corrupt".into())
                })?
            }
            LiveHandle::Obr2(p) => {
                let target_uuid = target_bay.and_then(|i| self.bays.get(i)?.disk_uuid.clone());
                let mut chosen = None;
                for st in p.stripes.values() {
                    for col in &st.cols {
                        let Some(member) = p.disks.get(&col.disk_slot) else {
                            continue;
                        };
                        if let Some(ref want) = target_uuid {
                            if &member.disk_uuid != want {
                                continue;
                            }
                        }
                        if let Some(b_idx) = self.bays.iter().position(|b| {
                            b.disk_uuid.as_deref() == Some(member.disk_uuid.as_str())
                        }) {
                            let off =
                                OBR2_DATA_ARENA_OFFSET + col.chunk * u64::from(p.block_size) + 64;
                            chosen = Some((b_idx, member.path.clone(), off, col.chunk));
                            break;
                        }
                    }
                    if chosen.is_some() {
                        break;
                    }
                }
                chosen.ok_or_else(|| {
                    ObrError::InvalidArgument("No allocated chunk on that bay to corrupt".into())
                })?
            }
        };

        // Flip 8 bytes directly in the disk image (bypassing the pool, just like silent media rot!)
        let f = OpenOptions::new().read(true).write(true).open(&disk_path)?;
        let mut bytes = [0u8; 8];
        f.read_at(&mut bytes, file_off)?;
        for b in &mut bytes {
            *b ^= 0xFF;
        }
        f.write_at(&bytes, file_off)?;
        f.sync_data()?;

        // Run a real read-only scrub to confirm CRC32C catches it immediately!
        let report = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => p.scrub(false)?,
            Some(LiveHandle::Obr2(p)) => p.scrub(false)?,
            None => unreachable!(),
        };
        self.total_rot_detected += 1;
        self.bays[bay_idx].bitrot_chunks += 1;
        self.bays[bay_idx].status = BayStatus::Warning;

        let msg = format!(
            "Flipped 8 bytes on Bay {bay_idx} chunk {chunk_idx} — live CRC32C scrub flagged {} corrupt chunk(s)!",
            report.bitrot_detected
        );
        self.log(LogLevel::Warn, "BIT-ROT", msg.clone());
        Ok(msg)
    }

    fn do_scrub_and_heal(&mut self) -> Result<String> {
        let t0 = Instant::now();
        let report = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => p.scrub(true)?,
            Some(LiveHandle::Obr2(p)) => p.scrub(true)?,
            None => return Err(ObrError::Fenced("Pool not open".into())),
        };
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        self.last_scrub_chunks = report.chunks_checked;
        self.total_rot_healed += report.healed;

        for bay in &mut self.bays {
            if bay.bitrot_chunks > 0 {
                bay.healed_chunks += bay.bitrot_chunks;
                bay.bitrot_chunks = 0;
                if bay.status == BayStatus::Warning {
                    bay.status = BayStatus::Healthy;
                }
            }
        }
        self.sync_from_handle();

        let msg = if report.healed > 0 {
            format!(
                "Scrubbed {} chunks in {:.2} ms — healed {} bit-rotted chunk(s) from live parity!",
                report.chunks_checked, ms, report.healed
            )
        } else {
            format!(
                "Scrubbed {} chunks across {} stripes in {:.2} ms — 0 errors (100% CRC32C verified).",
                report.chunks_checked, report.stripes_checked, ms
            )
        };
        self.log(LogLevel::Ok, "SCRUB", msg.clone());
        Ok(msg)
    }

    fn do_write_sample_data(&mut self) -> Result<String> {
        let t0 = Instant::now();
        let mut written = 0usize;
        let bs = self.summary.block_size as usize;
        let base_id = self.next_stripe_id;
        match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => {
                for i in 0..4u64 {
                    let id = base_id + i;
                    let payload = pattern_block((id & 0xFF) as u8, bs);
                    p.write_stripe(id, &[&payload])?;
                    written += 1;
                }
            }
            Some(LiveHandle::Obr2(p)) => {
                let batch: Vec<(u64, Vec<Vec<u8>>)> = (0..4u64)
                    .map(|i| (base_id + i, vec![pattern_block(((base_id + i) & 0xFF) as u8, bs)]))
                    .collect();
                p.write_stripes_batch(&batch)?;
                written = batch.len();
            }
            None => return Err(ObrError::Fenced("Pool not open".into())),
        }
        self.next_stripe_id += written as u64;
        self.sync_from_handle();
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        let msg = format!(
            "Committed {written} CoW stripes in {:.2} ms -> gen {} (meta: {}).",
            ms,
            self.summary.generation,
            format_bytes(self.summary.metadata_bytes as u64)
        );
        self.log(LogLevel::Ok, "WRITE", msg.clone());
        Ok(msg)
    }

    fn do_trim_sample_data(&mut self) -> Result<String> {
        let mut trimmed = 0usize;
        match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => {
                let ids: Vec<u64> = p
                    .state
                    .stripes
                    .keys()
                    .filter_map(|k| k.parse::<u64>().ok())
                    .collect();
                let mut sorted = ids;
                sorted.sort_unstable();
                // Keep at least 2 seed stripes so bit-rot & parity demos always have data!
                for id in sorted.into_iter().rev().take(4) {
                    if p.state.stripes.len() <= 2 {
                        break;
                    }
                    if p.trim_stripe(id)? {
                        trimmed += 1;
                    }
                }
            }
            Some(LiveHandle::Obr2(p)) => {
                let ids: Vec<u64> = p.stripes.keys().copied().collect();
                for id in ids.into_iter().rev().take(4) {
                    if p.stripes.len() <= 2 {
                        break;
                    }
                    if p.trim_stripe(id)? {
                        trimmed += 1;
                    }
                }
            }
            None => return Err(ObrError::Fenced("Pool not open".into())),
        }
        self.sync_from_handle();
        let msg = if trimmed > 0 {
            format!(
                "TRIM / DISCARD reclaimed {trimmed} stripe(s) at gen {} ({} remaining).",
                self.summary.generation, self.summary.allocated_stripes
            )
        } else {
            "Pool already at minimum 2 baseline stripes (write more data before trimming).".into()
        };
        self.log(LogLevel::Info, "TRIM", msg.clone());
        Ok(msg)
    }

    fn do_relayout(&mut self, target: usize) -> Result<String> {
        let max_t = self.mode.max_redundancy();
        if target == 0 || target > max_t {
            let msg = format!(
                "{} supports redundancy up to t={max_t} (cannot switch to {}).",
                self.mode.short(),
                redundancy_name(target)
            );
            self.log(LogLevel::Warn, "RELAYOUT", msg.clone());
            return Err(ObrError::InvalidArgument(msg));
        }
        let t0 = Instant::now();
        let rep = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => p.relayout_redundancy(target)?,
            Some(LiveHandle::Obr2(p)) => p.relayout_redundancy(target)?,
            None => return Err(ObrError::Fenced("Pool not open".into())),
        };
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        self.sync_from_handle();
        let msg = format!(
            "Atomic single-generation relayout to {} (t={}) in {:.2} ms: {} stripe(s) migrated, gen {}.",
            redundancy_name(rep.redundancy),
            rep.redundancy,
            ms,
            rep.migrated,
            self.summary.generation
        );
        self.log(LogLevel::Ok, "RELAYOUT", msg.clone());
        Ok(msg)
    }
}

fn open_handle(fmt: PoolFormat, paths: &[PathBuf], read_only: bool) -> Result<LiveHandle> {
    match fmt {
        PoolFormat::Obr1 => {
            let mut opts = if read_only {
                Obr1OpenOptions::read_only()
            } else {
                Obr1OpenOptions::default()
            };
            opts.fsync = false;
            Ok(LiveHandle::Obr1(Obr1Pool::open(paths, opts)?))
        }
        PoolFormat::Obr2 => {
            let mut opts = if read_only {
                Obr2OpenOptions::read_only()
            } else {
                Obr2OpenOptions::default()
            };
            opts.fsync = false;
            Ok(LiveHandle::Obr2(Obr2Pool::open(paths, opts)?))
        }
    }
}

fn init_or_open_sandbox_pool(
    dir: &Path,
    name: &str,
    model_name: &str,
    pmu_name: &str,
    chassis: ChassisKind,
    mode: PoolMode,
    redundancy: usize,
    sizes_kb: &[usize],
) -> Result<LiveBenchPool> {
    fs::create_dir_all(dir)?;
    let mut existing: Vec<PathBuf> = fs::read_dir(dir)?
        .filter_map(|e| e.ok().map(|e| e.path()))
        .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("img"))
        .collect();
    existing.sort();

    let fmt = match mode {
        PoolMode::Obr2Native => PoolFormat::Obr2,
        PoolMode::Obr1Compatible | PoolMode::ReadOnly => PoolFormat::Obr1,
    };

    let (disk_paths, handle) = if !existing.is_empty() && detect_disk_format(&existing[0]).is_ok() {
        let h = open_handle(fmt, &existing, mode.is_read_only())?;
        (existing, h)
    } else {
        let mut paths = Vec::with_capacity(sizes_kb.len());
        for (i, &kb) in sizes_kb.iter().enumerate() {
            let p = dir.join(format!("bay_{i}_{kb}k.img"));
            fs::write(&p, vec![0u8; kb * 1024])?;
            paths.push(p);
        }
        let handle = match mode {
            PoolMode::Obr2Native => {
                let mut p = Obr2Pool::create(&paths, redundancy, BLOCK_SIZE, None, false)?;
                let bs = BLOCK_SIZE as usize;
                // Seed multi-block Cauchy RS stripe + mirror stripes so parity is immediately live!
                let k = (paths.len() - redundancy).clamp(2, 5);
                let wide: Vec<Vec<u8>> = (0..k).map(|i| pattern_block((i + 1) as u8, bs)).collect();
                let wide_refs: Vec<&[u8]> = wide.iter().map(Vec::as_slice).collect();
                p.write_stripe(0, &wide_refs)?;
                let batch: Vec<(u64, Vec<Vec<u8>>)> = (10..26u64)
                    .map(|id| (id, vec![pattern_block((id & 0xFF) as u8, bs)]))
                    .collect();
                p.write_stripes_batch(&batch)?;
                LiveHandle::Obr2(p)
            }
            PoolMode::Obr1Compatible => {
                let mut p = Obr1Pool::create(&paths, redundancy, BLOCK_SIZE, None, false)?;
                let bs = BLOCK_SIZE as usize;
                let k = (paths.len() - redundancy).clamp(2, 3);
                let wide: Vec<Vec<u8>> = (0..k).map(|i| pattern_block((i + 11) as u8, bs)).collect();
                let wide_refs: Vec<&[u8]> = wide.iter().map(Vec::as_slice).collect();
                p.write_stripe(0, &wide_refs)?;
                for id in 10..22u64 {
                    p.write_stripe(id, &[&pattern_block((id & 0xFF) as u8, bs)])?;
                }
                LiveHandle::Obr1(p)
            }
            PoolMode::ReadOnly => {
                {
                    let mut p = Obr1Pool::create(&paths, redundancy, BLOCK_SIZE, None, false)?;
                    let bs = BLOCK_SIZE as usize;
                    let wide: Vec<Vec<u8>> = (0..3).map(|i| pattern_block((i + 30) as u8, bs)).collect();
                    let wide_refs: Vec<&[u8]> = wide.iter().map(Vec::as_slice).collect();
                    p.write_stripe(0, &wide_refs)?;
                    for id in 10..24u64 {
                        p.write_stripe(id, &[&pattern_block((id & 0xFF) as u8, bs)])?;
                    }
                }
                open_handle(PoolFormat::Obr1, &paths, true)?
            }
        };
        (paths, handle)
    };

    Ok(build_live_pool(
        name,
        model_name,
        pmu_name,
        chassis,
        mode,
        dir.to_path_buf(),
        &disk_paths,
        handle,
    ))
}

#[allow(clippy::too_many_arguments)]
fn build_live_pool(
    name: &str,
    model_name: &str,
    pmu_name: &str,
    chassis: ChassisKind,
    mode: PoolMode,
    dir: PathBuf,
    disk_paths: &[PathBuf],
    handle: LiveHandle,
) -> LiveBenchPool {
    let summary = handle.summary();
    let bay_count = chassis.bay_count().max(disk_paths.len());
    let mut bays = Vec::with_capacity(bay_count);
    let mut used_paths = BTreeSet::new();

    for idx in 0..bay_count {
        if let Some(p) = disk_paths.get(idx) {
            let canonical = fs::canonicalize(p).unwrap_or_else(|_| p.clone());
            used_paths.insert(canonical.clone());
            let (du, total_chunks) = match &handle {
                LiveHandle::Obr1(pool) => pool
                    .disks
                    .values()
                    .find(|m| m.path == canonical)
                    .map(|m| (Some(m.disk_uuid.clone()), m.total_chunks))
                    .unwrap_or((None, 0)),
                LiveHandle::Obr2(pool) => pool
                    .disks
                    .values()
                    .find(|m| m.path == canonical)
                    .map(|m| (Some(m.disk_uuid.clone()), m.total_chunks))
                    .unwrap_or((None, 0)),
            };
            let size_bytes = fs::metadata(&canonical).map_or(0, |m| m.len());
            let used_chunks = du
                .as_deref()
                .and_then(|u| summary.per_disk_used_chunks.get(&u[..u.len().min(8)]).copied())
                .unwrap_or(0);
            bays.push(BaySlot {
                index: idx,
                path: Some(canonical),
                disk_uuid: du,
                size_bytes,
                total_chunks,
                used_chunks,
                status: BayStatus::Healthy,
                bitrot_chunks: 0,
                healed_chunks: 0,
            });
        } else {
            bays.push(BaySlot {
                index: idx,
                path: None,
                disk_uuid: None,
                size_bytes: 0,
                total_chunks: 0,
                used_chunks: 0,
                status: BayStatus::Empty,
                bitrot_chunks: 0,
                healed_chunks: 0,
            });
        }
    }

    let mut pool = LiveBenchPool {
        name: name.to_string(),
        model_name: model_name.to_string(),
        pmu_name: pmu_name.to_string(),
        chassis,
        mode,
        dir,
        bays,
        summary: summary.clone(),
        last_scrub_chunks: 0,
        total_rot_detected: 0,
        total_rot_healed: 0,
        last_op_ms: None,
        events: Vec::new(),
        handle: Some(handle),
        next_stripe_id: 100,
    };
    let meta_desc = match pool.mode {
        PoolMode::Obr2Native => format!(
            "OBR2 zstd CoW metadata ({})",
            format_bytes(summary.metadata_bytes as u64)
        ),
        PoolMode::Obr1Compatible | PoolMode::ReadOnly => format!(
            "OBR1SB01 JSON ({} / 64 KiB)",
            format_bytes(summary.metadata_bytes as u64)
        ),
    };
    pool.log(
        LogLevel::Info,
        "MOUNT",
        format!(
            "Live {} mounted: {} member(s), {} (t={}), gen {}, {}.",
            pool.mode.short(),
            summary.present_disks,
            redundancy_name(summary.configured_redundancy),
            summary.configured_redundancy,
            summary.generation,
            meta_desc
        ),
    );
    pool
}

pub fn redundancy_name(t: usize) -> &'static str {
    match t {
        1 => "SDR",
        2 => "DDR",
        3 => "TDR",
        4 => "QDR",
        _ => "—",
    }
}

pub fn format_bytes(bytes: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KiB", "MiB", "GiB", "TiB"];
    let mut val = bytes as f64;
    let mut unit = 0;
    while val >= 1024.0 && unit < UNITS.len() - 1 {
        val /= 1024.0;
        unit += 1;
    }
    if unit == 0 {
        format!("{bytes} B")
    } else if val >= 100.0 {
        format!("{val:.0} {}", UNITS[unit])
    } else {
        format!("{val:.1} {}", UNITS[unit])
    }
}

fn pattern_block(seed: u8, len: usize) -> Vec<u8> {
    (0..len)
        .map(|i| seed.wrapping_mul(37).wrapping_add(((i * 17) ^ (i >> 3)) as u8))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn live_sandbox_end_to_end_obr2_and_obr1_actions() {
        let td = tempfile::tempdir().unwrap();
        let mut mgr = LiveBenchManager::open_sandbox(td.path(), true).unwrap();
        assert_eq!(mgr.pools.len(), 4);

        // 1. Studio (5-bay OBR2 DDR with 1 empty bay): inject real bit-rot -> scrub self-heals!
        mgr.apply(BenchAction::InjectBitRot { bay: Some(0) }).unwrap();
        assert_eq!(mgr.pools[0].bays[0].status, BayStatus::Warning);
        let msg = mgr.apply(BenchAction::ScrubAndHeal).unwrap();
        assert!(msg.contains("healed 1"), "{msg}");
        assert_eq!(mgr.pools[0].bays[0].status, BayStatus::Healthy);

        // 2. Online add_disk into empty Bay 4, then atomic relayout DDR -> TDR -> SDR!
        mgr.apply(BenchAction::AddBay {
            bay: Some(4),
            size_kb: 2048,
        })
        .unwrap();
        assert_eq!(mgr.pools[0].bays[4].status, BayStatus::Healthy);
        mgr.apply(BenchAction::SetRedundancy(3)).unwrap();
        assert_eq!(mgr.pools[0].summary.redundancy, 3);
        mgr.apply(BenchAction::SetRedundancy(1)).unwrap();
        assert_eq!(mgr.pools[0].summary.redundancy, 1);

        // 3. Vault (8-bay OBR2 TDR): pull 3 drives simultaneously -> all stripes still verify!
        mgr.apply(BenchAction::SelectPool(1)).unwrap();
        for bay in [0, 3, 7] {
            let msg = mgr.apply(BenchAction::PullBay(bay)).unwrap();
            assert!(msg.contains("verified via live parity"), "{msg}");
        }
        assert_eq!(mgr.pools[1].summary.redundancy, 0);
        // Reinsert all 3 -> real CoW rebuild restores TDR!
        for bay in [0, 3, 7] {
            mgr.apply(BenchAction::ReinsertBay(bay)).unwrap();
        }
        assert_eq!(mgr.pools[1].summary.redundancy, 3);

        // 4. Write & TRIM real stripes on Gen3 (OBR1)
        mgr.apply(BenchAction::SelectPool(2)).unwrap();
        let before = mgr.pools[2].summary.allocated_stripes;
        mgr.apply(BenchAction::WriteSampleData).unwrap();
        assert_eq!(mgr.pools[2].summary.allocated_stripes, before + 4);
        mgr.apply(BenchAction::TrimSampleData).unwrap();
        assert_eq!(mgr.pools[2].summary.allocated_stripes, before);

        // 5. Archive RO (OBR1 Read-Only): every write action MUST be rejected!
        mgr.apply(BenchAction::SelectPool(3)).unwrap();
        for action in [
            BenchAction::PullBay(0),
            BenchAction::InjectBitRot { bay: Some(0) },
            BenchAction::ScrubAndHeal,
            BenchAction::WriteSampleData,
            BenchAction::SetRedundancy(1),
        ] {
            assert!(mgr.apply(action).is_err());
        }
    }
}
