//! Live `openbeyondraid` (`OBR1` + `OBR2`) storage manager shared by both in-process
//! desktop mode and the remote `opendrobo-daemon` HTTP/JSON server.

use std::fs::{self, OpenOptions};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Instant, SystemTime, UNIX_EPOCH};

use openbeyondraid::block_pool::{BlockPool, PoolFormat, PoolSummary};
use openbeyondraid::disk::{calc_usable_chunks, read_exact_file_at, short_id, write_all_file_at};
use openbeyondraid::obr1::{DATA_ARENA_OFFSET as OBR1_ARENA_OFF, Obr1OpenOptions, Obr1Pool};
use openbeyondraid::obr2::{OBR2_DATA_ARENA_OFFSET, Obr2OpenOptions, Obr2Pool};
use openbeyondraid::{ObrError, Result, detect_disk_format};
use opendrobo_proto::{
    BaySlot, BayStatus, BenchAction, BenchSnapshotResponse, CapacityBreakdown, ChassisKind,
    HealthLevel, HealthVerdict, LogEvent, LogLevel, PoolMode, PoolSnapshot, PoolSummaryDto,
    format_bytes, redundancy_name,
};

use crate::drobo5d_ro::PhysicalDrobo5dProvider;

pub const BLOCK_SIZE: u32 = 4096;

/// One chassis entry managed by `LiveBenchManager` — either a local `OBR1`/`OBR2` pool
/// or a strictly read-only physical Drobo DAS unit (`SG_IO` Mode Page `0x3A`).
pub enum BenchTarget {
    Obr(LiveBenchPool),
    Physical5d(PhysicalDrobo5dProvider),
}

impl BenchTarget {
    pub fn name(&self) -> String {
        match self {
            Self::Obr(p) => p.name.clone(),
            Self::Physical5d(p) => p.display_name(),
        }
    }

    pub fn snapshot(&mut self) -> PoolSnapshot {
        match self {
            Self::Obr(p) => p.snapshot(),
            Self::Physical5d(p) => p.snapshot(),
        }
    }

    pub fn pool_uuid(&mut self) -> String {
        match self {
            Self::Obr(p) => p.summary.pool_uuid.clone(),
            Self::Physical5d(p) => p.snapshot().summary.pool_uuid,
        }
    }

    pub fn apply(&mut self, action: BenchAction) -> Result<String> {
        match self {
            Self::Obr(p) => p.apply(action),
            Self::Physical5d(p) => {
                let desc = format!("{action:?}");
                p.log_guard_block(&desc);
                Err(ObrError::PolicyBlocked(format!(
                    "Blocked {desc}: physical Drobo 5D provider is strictly read-only (zero write/reset SCSI commands)."
                )))
            }
        }
    }
}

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

    fn is_fenced(&self) -> bool {
        match self {
            Self::Obr1(p) => p.is_fenced(),
            Self::Obr2(p) => p.is_fenced(),
        }
    }
}

fn summary_to_dto(s: &PoolSummary) -> PoolSummaryDto {
    PoolSummaryDto {
        pool_uuid: s.pool_uuid.clone(),
        generation: s.generation,
        redundancy: s.redundancy,
        configured_redundancy: s.configured_redundancy,
        redundancy_name: s.redundancy_name.clone(),
        block_size: s.block_size,
        virtual_size: s.virtual_size,
        usable_capacity: s.usable_capacity,
        present_disks: s.present_disks,
        known_disks: s.known_disks,
        allocated_stripes: s.allocated_stripes,
        logical_allocated_bytes: s.logical_allocated_bytes,
        metadata_bytes: s.metadata_bytes,
        per_disk_used_chunks: s.per_disk_used_chunks.clone(),
    }
}

struct BayBacking {
    slot: BaySlot,
    path: Option<PathBuf>,
}

/// One live, disk-backed OpenBeyondRAID chassis managed by the backend.
pub struct LiveBenchPool {
    pub name: String,
    pub model_name: String,
    pub pmu_name: String,
    pub chassis: ChassisKind,
    pub mode: PoolMode,
    format: PoolFormat,
    pub dir: PathBuf,
    is_sandbox: bool,
    durable: bool,
    bays: Vec<BayBacking>,
    pub summary: PoolSummary,
    pub last_scrub_chunks: usize,
    pub total_rot_detected: usize,
    pub total_rot_healed: usize,
    pub last_op_ms: Option<f64>,
    pub events: Vec<LogEvent>,
    handle: Option<LiveHandle>,
    next_stripe_id: u64,
    next_bay_seq: u64,
}

/// Top-level storage manager holding all live `OBR1`/`OBR2` pools and read-only physical Drobos.
pub struct LiveBenchManager {
    pub host: String,
    pub instance_id: String,
    pub sandbox_root: PathBuf,
    pub pools: Vec<BenchTarget>,
    pub selected: usize,
    pub ticks: u64,
    revision: u64,
}

fn new_instance_id() -> String {
    static SEQ: AtomicU64 = AtomicU64::new(1);
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    let seq = SEQ.fetch_add(1, Ordering::Relaxed);
    format!("{:x}-{:x}-{:x}", std::process::id(), nanos, seq)
}

/// Return a private per-user default sandbox directory for `app_role` (e.g. `"daemon"` or `"app"`),
/// avoiding both predictable shared `/tmp` paths and lock collisions between local processes.
pub fn default_sandbox_dir(app_role: &str) -> PathBuf {
    let leaf = format!("opendrobo-{app_role}-bench");
    if let Ok(state_home) = std::env::var("XDG_STATE_HOME") {
        if !state_home.is_empty() {
            return PathBuf::from(state_home).join(&leaf);
        }
    }
    if let Ok(home) = std::env::var("HOME") {
        if !home.is_empty() {
            return PathBuf::from(home).join(".local").join("state").join(&leaf);
        }
    }
    #[cfg(windows)]
    {
        if let Ok(local_app_data) = std::env::var("LOCALAPPDATA") {
            if !local_app_data.is_empty() {
                return PathBuf::from(local_app_data).join(&leaf);
            }
        }
        if let Ok(profile) = std::env::var("USERPROFILE") {
            if !profile.is_empty() {
                return PathBuf::from(profile)
                    .join("AppData")
                    .join("Local")
                    .join(&leaf);
            }
        }
        let user = std::env::var("USERNAME")
            .ok()
            .filter(|u| !u.is_empty())
            .unwrap_or_else(|| "default".to_string());
        std::env::temp_dir().join(format!("{leaf}-{user}"))
    }
    #[cfg(unix)]
    {
        // Fallback: UID-scoped directory inside temp_dir (created mode 0700 and owner+mode verified).
        // SAFETY: `geteuid()` has no preconditions and always succeeds.
        let uid = unsafe { libc::geteuid() };
        std::env::temp_dir().join(format!("{leaf}-{uid}"))
    }
}

/// Ensure `dir` exists as a private, real (non-symlink) directory. On Unix, also
/// verifies ownership by the current user and no group/other permissions (`mode & 0o077 == 0`).
fn ensure_private_dir_no_symlink(dir: &Path) -> Result<()> {
    match fs::symlink_metadata(dir) {
        Ok(meta) => {
            if meta.file_type().is_symlink() {
                return Err(ObrError::PolicyBlocked(format!(
                    "Refusing symlink sandbox directory: {}",
                    dir.display()
                )));
            }
            if !meta.is_dir() {
                return Err(ObrError::InvalidArgument(format!(
                    "Sandbox path is not a directory: {}",
                    dir.display()
                )));
            }
            #[cfg(unix)]
            {
                use std::os::unix::fs::MetadataExt;
                // SAFETY: `geteuid()` has no preconditions.
                let euid = unsafe { libc::geteuid() };
                if meta.uid() != euid {
                    return Err(ObrError::PolicyBlocked(format!(
                        "Refusing sandbox directory {} not owned by current user (uid {} != {euid})",
                        dir.display(),
                        meta.uid()
                    )));
                }
                let perms = meta.mode() & 0o777;
                if (perms & 0o077) != 0 {
                    return Err(ObrError::PolicyBlocked(format!(
                        "Refusing sandbox directory {} with non-private permissions {:04o} (expected 0700)",
                        dir.display(),
                        perms
                    )));
                }
            }
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            if let Some(parent) = dir.parent() {
                if !parent.as_os_str().is_empty() && !parent.exists() {
                    fs::create_dir_all(parent)?;
                }
            }
            #[allow(unused_mut)]
            let mut builder = fs::DirBuilder::new();
            #[cfg(unix)]
            {
                use std::os::unix::fs::DirBuilderExt;
                builder.mode(0o700);
            }
            builder.create(dir)?;
        }
        Err(e) => return Err(e.into()),
    }
    Ok(())
}

pub fn local_hostname() -> String {
    if let Ok(name) = fs::read_to_string("/etc/hostname") {
        let trimmed = name.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    std::env::var("HOSTNAME")
        .or_else(|_| std::env::var("HOST"))
        .or_else(|_| std::env::var("COMPUTERNAME"))
        .unwrap_or_else(|_| "localhost".to_string())
}

impl LiveBenchManager {
    /// Start with an empty manager (for `--no-sandbox` with `--drobo-sg` / `--discover-das`).
    pub fn empty() -> Self {
        Self {
            host: local_hostname(),
            instance_id: new_instance_id(),
            sandbox_root: PathBuf::new(),
            pools: Vec::new(),
            selected: 0,
            ticks: 0,
            revision: 1,
        }
    }

    /// Attach a strictly read-only physical Drobo DAS provider at the front of the bench.
    pub fn attach_physical_5d(&mut self, mut provider: PhysicalDrobo5dProvider) {
        let _ = provider.snapshot(); // prime initial read-only telemetry
        self.pools.insert(0, BenchTarget::Physical5d(provider));
        self.selected = 0;
        self.revision = self.revision.saturating_add(1);
    }

    /// Provision (or reopen) the four real sandboxed `OBR1`/`OBR2` pools inside `root`.
    pub fn open_sandbox(root: &Path, reset: bool) -> Result<Self> {
        const SANDBOX_DIRS: [&str; 4] = [
            "studio-obr2-5bay",
            "vault-obr2-8bay-tdr",
            "gen3-obr1-4bay",
            "archive-obr1-ro",
        ];
        ensure_private_dir_no_symlink(root)?;
        if reset {
            // Never delete arbitrary user directories or follow symlinks — remove only our four known subdirs.
            for sub in SANDBOX_DIRS {
                let p = root.join(sub);
                if let Ok(meta) = fs::symlink_metadata(&p) {
                    if meta.file_type().is_symlink() {
                        return Err(ObrError::PolicyBlocked(format!(
                            "Refusing symlink inside sandbox workspace: {}",
                            p.display()
                        )));
                    }
                    if meta.is_dir() {
                        fs::remove_dir_all(&p)?;
                    }
                }
            }
        }

        let studio = init_or_open_sandbox_pool(
            &root.join("studio-obr2-5bay"),
            "Studio",
            "Drobo 5N2",
            "TI MSP430F2252",
            ChassisKind::FiveBay,
            PoolMode::Obr2Native,
            2,
            &[1024, 1536, 2048, 3072],
        )?;
        let vault = init_or_open_sandbox_pool(
            &root.join("vault-obr2-8bay-tdr"),
            "Vault",
            "Drobo B810n",
            "TI MSP430F2272",
            ChassisKind::EightBay,
            PoolMode::Obr2Native,
            3,
            &[768, 768, 1024, 1024, 1280, 1536, 2048, 2560],
        )?;
        let gen3 = init_or_open_sandbox_pool(
            &root.join("gen3-obr1-4bay"),
            "Gen3",
            "Drobo Gen3",
            "TI MSP430F2252",
            ChassisKind::FourBay,
            PoolMode::Obr1Compatible,
            1,
            &[768, 1024, 1280, 1536],
        )?;
        let archive_ro = init_or_open_sandbox_pool(
            &root.join("archive-obr1-ro"),
            "Archive RO",
            "Drobo 5N",
            "TI MSP430F2252",
            ChassisKind::FiveBay,
            PoolMode::ReadOnly,
            2,
            &[768, 1024, 1024, 1536, 2048],
        )?;

        Ok(Self {
            host: local_hostname(),
            instance_id: new_instance_id(),
            sandbox_root: root.to_path_buf(),
            pools: vec![
                BenchTarget::Obr(studio),
                BenchTarget::Obr(vault),
                BenchTarget::Obr(gen3),
                BenchTarget::Obr(archive_ro),
            ],
            selected: 0,
            ticks: 0,
            revision: 1,
        })
    }

    /// Open a user-supplied set of existing `OBR1` or `OBR2` `.img` files directly.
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
        // Always open user-supplied `--open` pools with durable fsync enabled and majority quorum.
        let durable = !read_only;
        let handle = open_handle(fmt, paths, read_only, durable, false)?;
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
            fmt,
            dir.clone(),
            paths,
            handle,
            false,
            durable,
        );
        Ok(Self {
            host: local_hostname(),
            instance_id: new_instance_id(),
            sandbox_root: dir,
            pools: vec![BenchTarget::Obr(pool)],
            selected: 0,
            ticks: 0,
            revision: 1,
        })
    }

    pub fn tick(&mut self) {
        self.ticks = self.ticks.wrapping_add(1);
    }

    pub fn snapshot_response(&mut self) -> BenchSnapshotResponse {
        BenchSnapshotResponse {
            host: self.host.clone(),
            instance_id: self.instance_id.clone(),
            revision: self.revision,
            selected: self.selected,
            pools: self.pools.iter_mut().map(BenchTarget::snapshot).collect(),
        }
    }

    pub fn apply(&mut self, pool_index: Option<usize>, action: BenchAction) -> Result<String> {
        self.apply_checked(pool_index, None, action)
    }

    pub fn apply_checked(
        &mut self,
        pool_index: Option<usize>,
        expected_pool_uuid: Option<&str>,
        action: BenchAction,
    ) -> Result<String> {
        if let BenchAction::SelectPool(ix) = action {
            if ix >= self.pools.len() {
                return Err(ObrError::InvalidArgument(format!("No pool index {ix}")));
            }
            self.selected = ix;
            self.revision = self.revision.saturating_add(1);
            return Ok(format!("Switched bench to {}", self.pools[ix].name()));
        }
        let target_ix = pool_index.unwrap_or(self.selected);
        if target_ix >= self.pools.len() {
            return Err(ObrError::InvalidArgument(format!(
                "No pool index {target_ix}"
            )));
        }
        if let Some(expected_uuid) = expected_pool_uuid {
            let actual_uuid = self.pools[target_ix].pool_uuid();
            if actual_uuid != expected_uuid {
                return Err(ObrError::InvalidArgument(format!(
                    "Target pool changed on daemon (expected UUID {expected_uuid}, found {actual_uuid}); refresh snapshot before retrying"
                )));
            }
        }
        self.selected = target_ix;
        let res = self.pools[target_ix].apply(action);
        self.revision = self.revision.saturating_add(1);
        res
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
            allow_demo_actions: self.is_sandbox && !self.mode.is_read_only(),
            dir_display: self.dir.display().to_string(),
            bays: self.bays.iter().map(|b| b.slot.clone()).collect(),
            summary: summary_to_dto(&self.summary),
            capacity: cap,
            relayout_options,
            health,
            capacity_leds,
            total_rot_detected: self.total_rot_detected,
            total_rot_healed: self.total_rot_healed,
            last_scrub_chunks: self.last_scrub_chunks,
            last_op_ms: self.last_op_ms,
            telemetry_summary: None,
            events: self.events.clone(),
        }
    }

    fn capacity_for(&self, t: usize) -> CapacityBreakdown {
        let bs = u64::from(self.summary.block_size);
        let present_chunks: Vec<u64> = self
            .bays
            .iter()
            .filter(|b| matches!(b.slot.status, BayStatus::Healthy | BayStatus::Warning))
            .map(|b| b.slot.total_chunks)
            .collect();
        let raw_chunks: u64 = present_chunks.iter().sum();
        let supported = present_chunks.len() >= t + 1;
        let usable_chunks = if supported {
            calc_usable_chunks(&present_chunks, t)
        } else {
            0
        };

        let mut sorted = present_chunks;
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

        let used_bytes = self.summary.logical_allocated_bytes;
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
        let pulled = self
            .bays
            .iter()
            .filter(|b| b.slot.status == BayStatus::Pulled)
            .count();
        let missing_known = self
            .summary
            .known_disks
            .saturating_sub(self.summary.present_disks);
        let offline = pulled.max(missing_known);
        let rot: usize = self.bays.iter().map(|b| b.slot.bitrot_chunks).sum();
        let eff = self.summary.redundancy;
        if eff < 0 {
            HealthVerdict {
                level: HealthLevel::Critical,
                headline: format!(
                    "CRITICAL: {offline} drive(s) offline — stripe redundancy exhausted!"
                ),
            }
        } else if eff == 0 {
            HealthVerdict {
                level: HealthLevel::Critical,
                headline: if offline > 0 {
                    format!(
                        "Degraded ({offline} drive(s) offline) — data readable via parity, 0 failures left."
                    )
                } else {
                    "Degraded (stale metadata/member superblock) — run Scrub & self-heal to restore redundancy.".into()
                },
            }
        } else if offline > 0 {
            HealthVerdict {
                level: HealthLevel::Warning,
                headline: format!(
                    "Degraded ({offline} offline) — still protected against {eff} more failure(s)."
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

    fn log(&mut self, level: LogLevel, tag: &str, message: impl Into<String>) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_or(0, |d| d.as_secs());
        let h = (secs / 3600) % 24;
        let m = (secs / 60) % 60;
        let s = secs % 60;
        self.events.push(LogEvent {
            time: format!("{h:02}:{m:02}:{s:02}"),
            tag: tag.to_string(),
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
            if let Some(du) = &bay.slot.disk_uuid {
                bay.slot.used_chunks = summary.per_disk_used_chunks.get(du).copied().unwrap_or(0);
            } else {
                bay.slot.used_chunks = 0;
            }
        }
        self.summary = summary;
    }

    fn active_disk_paths(&self) -> Vec<PathBuf> {
        self.bays
            .iter()
            .filter(|b| matches!(b.slot.status, BayStatus::Healthy | BayStatus::Warning))
            .filter_map(|b| b.path.clone())
            .collect()
    }

    fn reopen_active(&mut self) -> Result<()> {
        let paths = self.active_disk_paths();
        if paths.is_empty() {
            return Err(ObrError::Integrity("No seated drives remaining".into()));
        }
        let prev = self.handle.take();
        drop(prev);
        let h = open_handle(
            self.format,
            &paths,
            self.mode.is_read_only(),
            self.durable,
            self.is_sandbox,
        )?;
        self.handle = Some(h);
        self.sync_from_handle();
        Ok(())
    }

    fn verify_all_stripes_readable(&self) -> Result<usize> {
        let Some(handle) = self.handle.as_ref() else {
            return Err(ObrError::Closed("Pool handle closed".into()));
        };
        match handle {
            LiveHandle::Obr1(p) => {
                let mut ok = 0;
                for id in p.stripe_ids() {
                    p.read_stripe(id)?;
                    ok += 1;
                }
                Ok(ok)
            }
            LiveHandle::Obr2(p) => {
                let mut ok = 0;
                for id in p.stripe_ids() {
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
                "Blocked {action:?}: {} is opened strictly read-only.",
                self.name
            );
            self.log(LogLevel::Error, "GUARD", msg.clone());
            return Err(ObrError::ReadOnly(msg));
        }
        if !self.is_sandbox
            && matches!(
                action,
                BenchAction::WriteSampleData
                    | BenchAction::TrimSampleData
                    | BenchAction::InjectBitRot { .. }
                    | BenchAction::AddBay { .. }
                    | BenchAction::PullBay(_)
                    | BenchAction::ReinsertBay(_)
            )
        {
            let msg = format!(
                "Blocked {action:?}: demo/simulation bench actions are disabled on user-supplied --open pools to protect real data."
            );
            self.log(LogLevel::Error, "GUARD", msg.clone());
            return Err(ObrError::PolicyBlocked(msg));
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
        self.last_op_ms = Some(t0.elapsed().as_secs_f64() * 1000.0);
        res
    }

    fn do_pull_bay(&mut self, idx: usize) -> Result<String> {
        let Some(bay) = self.bays.get(idx) else {
            return Err(ObrError::InvalidArgument(format!("Invalid bay {idx}")));
        };
        if !matches!(bay.slot.status, BayStatus::Healthy | BayStatus::Warning) {
            return Err(ObrError::InvalidArgument(format!("Bay {idx} is not seated")));
        }
        let seated_count = self
            .bays
            .iter()
            .filter(|b| matches!(b.slot.status, BayStatus::Healthy | BayStatus::Warning))
            .count();
        let configured_t = self.summary.configured_redundancy;
        if seated_count <= 1 {
            return Err(ObrError::Integrity("Cannot pull the last remaining drive".into()));
        }

        let prev_status = self.bays[idx].slot.status;
        self.bays[idx].slot.status = BayStatus::Pulled;
        if let Err(err) = self.reopen_active() {
            self.bays[idx].slot.status = prev_status;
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
                let msg = format!(
                    "Pulled Bay {idx} — redundancy exceeded ({err})! Reinsert to recover."
                );
                self.log(LogLevel::Error, "PULL", msg.clone());
                Ok(msg)
            }
        }
    }

    fn do_reinsert_bay(&mut self, idx: usize) -> Result<String> {
        let Some(bay) = self.bays.get(idx) else {
            return Err(ObrError::InvalidArgument(format!("Invalid bay {idx}")));
        };
        if bay.slot.status != BayStatus::Pulled {
            return Err(ObrError::InvalidArgument(format!("Bay {idx} is not pulled")));
        }
        self.bays[idx].slot.status = BayStatus::Healthy;
        self.bays[idx].slot.bitrot_chunks = 0;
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
        const MIN_BAY_KB: usize = 256;
        const MAX_BAY_KB: usize = 65_536; // 64 MiB cap for sandbox bench drives
        if !(MIN_BAY_KB..=MAX_BAY_KB).contains(&size_kb) {
            return Err(ObrError::InvalidArgument(format!(
                "size_kb ({size_kb}) must be between {MIN_BAY_KB} and {MAX_BAY_KB} KiB"
            )));
        }
        let added_bytes: u64 = (size_kb as u64)
            .checked_mul(1024)
            .ok_or_else(|| ObrError::InvalidArgument("size_kb overflow".into()))?;

        let slot_idx = match target_bay {
            Some(i) if i < self.bays.len() && self.bays[i].slot.status == BayStatus::Empty => i,
            Some(i) => {
                return Err(ObrError::InvalidArgument(format!("Bay {i} is not empty")));
            }
            None => self
                .bays
                .iter()
                .position(|b| b.slot.status == BayStatus::Empty)
                .ok_or_else(|| ObrError::InvalidArgument("Every bay on this chassis is full".into()))?,
        };

        // Pick a fresh, non-colliding filename and create exclusively (never truncate an existing member!).
        let mut img_path = None;
        for _ in 0..64 {
            let seq = self.next_bay_seq;
            self.next_bay_seq = self.next_bay_seq.wrapping_add(1);
            let candidate = self
                .dir
                .join(format!("bay_{slot_idx}_{size_kb}k_{seq}.img"));
            match fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&candidate)
            {
                Ok(file) => {
                    if let Err(err) = file.set_len(added_bytes) {
                        drop(file);
                        let _ = fs::remove_file(&candidate);
                        return Err(err.into());
                    }
                    img_path = Some(candidate);
                    break;
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e.into()),
            }
        }
        let img_path = img_path.ok_or_else(|| {
            ObrError::InvalidArgument("Could not allocate a unique filename for new bay".into())
        })?;

        let add_res: Result<(String, u64, Option<String>)> = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => p.add_disk(&img_path).map(|du| {
                let total = p.disk_total_chunks(&du).unwrap_or(0);
                let rebal_err = p.rebalance().err().map(|e| e.to_string());
                (du, total, rebal_err)
            }),
            Some(LiveHandle::Obr2(p)) => p.add_disk(&img_path).map(|du| {
                let total = p.disk_total_chunks(&du).unwrap_or(0);
                let rebal_err = p.rebalance().err().map(|e| e.to_string());
                (du, total, rebal_err)
            }),
            None => Err(ObrError::Closed("Pool not open".into())),
        };
        let (du, total_chunks, rebal_err) = match add_res {
            Ok(v) => v,
            Err(err) => {
                // Only remove the new image if the commit definitely did NOT publish!
                // On ambiguous commit / fenced handle, preserve the candidate image on disk.
                let pool_fenced = self.handle.as_ref().is_some_and(LiveHandle::is_fenced);
                if !err.is_ambiguous_commit() && !pool_fenced {
                    let _ = fs::remove_file(&img_path);
                }
                return Err(err);
            }
        };
        {
            let bay = &mut self.bays[slot_idx];
            bay.path = Some(img_path);
            bay.slot.disk_uuid = Some(du.clone());
            bay.slot.size_bytes = added_bytes;
            bay.slot.total_chunks = total_chunks;
            bay.slot.status = BayStatus::Healthy;
            bay.slot.bitrot_chunks = 0;
        }
        self.sync_from_handle();

        if let Some(err) = rebal_err {
            let msg = format!(
                "Added {} into Bay {slot_idx} (UUID {}) at gen {}, but CoW rebalance failed: {err}",
                format_bytes(added_bytes),
                short_id(&du, 8),
                self.summary.generation
            );
            self.log(LogLevel::Warn, "EXPAND", msg.clone());
            return Ok(msg);
        }

        let msg = format!(
            "Added {} into Bay {slot_idx} (UUID {}) — online expansion + CoW rebalance committed at gen {}.",
            format_bytes(added_bytes),
            short_id(&du, 8),
            self.summary.generation
        );
        self.log(LogLevel::Ok, "EXPAND", msg.clone());
        Ok(msg)
    }

    fn do_inject_bitrot(&mut self, target_bay: Option<usize>) -> Result<String> {
        let Some(handle) = self.handle.as_ref() else {
            return Err(ObrError::Closed("Pool not open".into()));
        };

        let target_uuid = target_bay.and_then(|i| self.bays.get(i)?.slot.disk_uuid.clone());
        let (disk_uuid, disk_path, chunk_idx, arena_off, bs) = match handle {
            LiveHandle::Obr1(p) => {
                let (du, path, ch) = p
                    .sample_allocated_chunk(target_uuid.as_deref())
                    .ok_or_else(|| {
                        ObrError::InvalidArgument("No allocated chunk on that bay to corrupt".into())
                    })?;
                (du, path, ch, OBR1_ARENA_OFF, u64::from(p.block_size()))
            }
            LiveHandle::Obr2(p) => {
                let (du, path, ch) = p
                    .sample_allocated_chunk(target_uuid.as_deref())
                    .ok_or_else(|| {
                        ObrError::InvalidArgument("No allocated chunk on that bay to corrupt".into())
                    })?;
                (du, path, ch, OBR2_DATA_ARENA_OFFSET, u64::from(p.block_size()))
            }
        };
        let bay_idx = self
            .bays
            .iter()
            .position(|b| b.slot.disk_uuid.as_deref() == Some(disk_uuid.as_str()))
            .ok_or_else(|| {
                ObrError::InvalidArgument("Allocated disk is not mapped to any chassis bay".into())
            })?;
        let file_off = arena_off
            .checked_add(
                chunk_idx
                    .checked_mul(bs)
                    .ok_or_else(|| ObrError::InvalidFormat("chunk offset overflow".into()))?,
            )
            .and_then(|v| v.checked_add(64))
            .ok_or_else(|| ObrError::InvalidFormat("bit-rot target offset overflow".into()))?;

        let f = OpenOptions::new().read(true).write(true).open(&disk_path)?;
        let mut bytes = [0u8; 8];
        read_exact_file_at(&f, file_off, &mut bytes)?;
        for b in &mut bytes {
            *b ^= 0xFF;
        }
        write_all_file_at(&f, file_off, &bytes, false)?;
        f.sync_data()?;

        let report = match self.handle.as_mut() {
            Some(LiveHandle::Obr1(p)) => p.scrub(false)?,
            Some(LiveHandle::Obr2(p)) => p.scrub(false)?,
            None => unreachable!(),
        };
        self.total_rot_detected += 1;
        self.bays[bay_idx].slot.bitrot_chunks += 1;
        self.bays[bay_idx].slot.status = BayStatus::Warning;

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
            None => return Err(ObrError::Closed("Pool not open".into())),
        };
        let ms = t0.elapsed().as_secs_f64() * 1000.0;
        self.last_scrub_chunks = report.chunks_checked;
        self.total_rot_healed += report.healed;

        for bay in &mut self.bays {
            if bay.slot.bitrot_chunks > 0 {
                bay.slot.healed_chunks += bay.slot.bitrot_chunks;
                bay.slot.bitrot_chunks = 0;
                if bay.slot.status == BayStatus::Warning {
                    bay.slot.status = BayStatus::Healthy;
                }
            }
        }
        self.sync_from_handle();

        let (level, msg) = if report.healed > 0 {
            let level = if report.missing_cols > 0 || report.read_errors > 0 {
                LogLevel::Warn
            } else {
                LogLevel::Ok
            };
            let suffix = if report.missing_cols > 0 || report.read_errors > 0 {
                format!(
                    " ({} missing col(s), {} read error(s) remain).",
                    report.missing_cols, report.read_errors
                )
            } else {
                "!".into()
            };
            (
                level,
                format!(
                    "Scrubbed {} chunks in {:.2} ms — healed {} bit-rotted chunk(s) from live parity{suffix}",
                    report.chunks_checked, ms, report.healed
                ),
            )
        } else if report.missing_cols > 0 || report.read_errors > 0 || report.bitrot_detected > 0 {
            (
                LogLevel::Warn,
                format!(
                    "Scrubbed {} chunks across {} stripes in {:.2} ms — degraded: {} missing col(s), {} read error(s), {} bit-rot.",
                    report.chunks_checked,
                    report.stripes_checked,
                    ms,
                    report.missing_cols,
                    report.read_errors,
                    report.bitrot_detected
                ),
            )
        } else {
            (
                LogLevel::Ok,
                format!(
                    "Scrubbed {} chunks across {} stripes in {:.2} ms — 0 errors (100% CRC32C verified).",
                    report.chunks_checked, report.stripes_checked, ms
                ),
            )
        };
        self.log(level, "SCRUB", msg.clone());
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
            None => return Err(ObrError::Closed("Pool not open".into())),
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
                let ids = p.stripe_ids();
                for id in ids.into_iter().rev().take(4) {
                    if p.stripe_count() <= 2 {
                        break;
                    }
                    if p.trim_stripe(id)? {
                        trimmed += 1;
                    }
                }
            }
            Some(LiveHandle::Obr2(p)) => {
                let ids = p.stripe_ids();
                for id in ids.into_iter().rev().take(4) {
                    if p.stripe_count() <= 2 {
                        break;
                    }
                    if p.trim_stripe(id)? {
                        trimmed += 1;
                    }
                }
            }
            None => return Err(ObrError::Closed("Pool not open".into())),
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
            None => return Err(ObrError::Closed("Pool not open".into())),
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

fn open_handle(
    fmt: PoolFormat,
    paths: &[PathBuf],
    read_only: bool,
    durable: bool,
    allow_degraded_write: bool,
) -> Result<LiveHandle> {
    match fmt {
        PoolFormat::Obr1 => {
            let mut opts = if read_only {
                Obr1OpenOptions::read_only()
            } else if durable {
                Obr1OpenOptions::durable()
            } else {
                Obr1OpenOptions::non_durable()
            };
            opts.allow_degraded_write = allow_degraded_write;
            Ok(LiveHandle::Obr1(Obr1Pool::open(paths, opts)?))
        }
        PoolFormat::Obr2 => {
            let mut opts = if read_only {
                Obr2OpenOptions::read_only()
            } else if durable {
                Obr2OpenOptions::durable()
            } else {
                Obr2OpenOptions::non_durable()
            };
            opts.allow_degraded_write = allow_degraded_write;
            Ok(LiveHandle::Obr2(Obr2Pool::open(paths, opts)?))
        }
    }
}

#[allow(clippy::too_many_arguments)]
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
    ensure_private_dir_no_symlink(dir)?;
    let mut existing: Vec<PathBuf> = Vec::new();
    for entry in fs::read_dir(dir)? {
        let path = entry?.path();
        if path.extension().and_then(|s| s.to_str()) != Some("img") {
            continue;
        }
        let meta = fs::symlink_metadata(&path)?;
        if meta.file_type().is_symlink() {
            return Err(ObrError::PolicyBlocked(format!(
                "Refusing symlink image in sandbox directory: {}",
                path.display()
            )));
        }
        if meta.is_file() {
            existing.push(path);
        }
    }
    existing.sort();

    let (disk_paths, fmt, handle) = if !existing.is_empty() {
        let detected = detect_disk_format(&existing[0])?;
        let h = open_handle(detected, &existing, mode.is_read_only(), false, true)?;
        (existing, detected, h)
    } else {
        let mut paths = Vec::with_capacity(sizes_kb.len());
        for (i, &kb) in sizes_kb.iter().enumerate() {
            let p = dir.join(format!("bay_{i}_{kb}k.img"));
            let file = fs::OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&p)?;
            file.set_len((kb as u64) * 1024)?;
            paths.push(p);
        }
        let (fmt, handle) = match mode {
            PoolMode::Obr2Native => {
                let mut p = Obr2Pool::create(&paths, redundancy, BLOCK_SIZE, None, false)?;
                let bs = BLOCK_SIZE as usize;
                let k = (paths.len() - redundancy).clamp(2, 5);
                let wide: Vec<Vec<u8>> = (0..k).map(|i| pattern_block((i + 1) as u8, bs)).collect();
                let wide_refs: Vec<&[u8]> = wide.iter().map(Vec::as_slice).collect();
                p.write_stripe(0, &wide_refs)?;
                let batch: Vec<(u64, Vec<Vec<u8>>)> = (10..26u64)
                    .map(|id| (id, vec![pattern_block((id & 0xFF) as u8, bs)]))
                    .collect();
                p.write_stripes_batch(&batch)?;
                (PoolFormat::Obr2, LiveHandle::Obr2(p))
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
                (PoolFormat::Obr1, LiveHandle::Obr1(p))
            }
            PoolMode::ReadOnly | PoolMode::PhysicalReadOnly => {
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
                (PoolFormat::Obr1, open_handle(PoolFormat::Obr1, &paths, true, false, false)?)
            }
        };
        (paths, fmt, handle)
    };

    Ok(build_live_pool(
        name,
        model_name,
        pmu_name,
        chassis,
        mode,
        fmt,
        dir.to_path_buf(),
        &disk_paths,
        handle,
        true,
        false,
    ))
}

#[allow(clippy::too_many_arguments)]
fn build_live_pool(
    name: &str,
    model_name: &str,
    pmu_name: &str,
    chassis: ChassisKind,
    mode: PoolMode,
    format: PoolFormat,
    dir: PathBuf,
    disk_paths: &[PathBuf],
    handle: LiveHandle,
    is_sandbox: bool,
    durable: bool,
) -> LiveBenchPool {
    let summary = handle.summary();
    let bay_count = chassis.bay_count().max(disk_paths.len());
    let mut bays = Vec::with_capacity(bay_count);

    for idx in 0..bay_count {
        if let Some(p) = disk_paths.get(idx) {
            let canonical = fs::canonicalize(p).unwrap_or_else(|_| p.clone());
            let (du, total_chunks) = match &handle {
                LiveHandle::Obr1(pool) => pool
                    .disk_info_by_path(&canonical)
                    .map(|(u, c)| (Some(u), c))
                    .unwrap_or((None, 0)),
                LiveHandle::Obr2(pool) => pool
                    .disk_info_by_path(&canonical)
                    .map(|(u, c)| (Some(u), c))
                    .unwrap_or((None, 0)),
            };
            let size_bytes = fs::metadata(&canonical).map_or(0, |m| m.len());
            let used_chunks = du
                .as_deref()
                .and_then(|u| summary.per_disk_used_chunks.get(u).copied())
                .unwrap_or(0);
            bays.push(BayBacking {
                slot: BaySlot {
                    index: idx,
                    disk_uuid: du,
                    drive_model: None,
                    size_bytes,
                    total_chunks,
                    used_chunks,
                    status: BayStatus::Healthy,
                    bitrot_chunks: 0,
                    healed_chunks: 0,
                },
                path: Some(canonical),
            });
        } else {
            bays.push(BayBacking {
                slot: BaySlot {
                    index: idx,
                    disk_uuid: None,
                    drive_model: None,
                    size_bytes: 0,
                    total_chunks: 0,
                    used_chunks: 0,
                    status: BayStatus::Empty,
                    bitrot_chunks: 0,
                    healed_chunks: 0,
                },
                path: None,
            });
        }
    }

    let next_stripe_id = match &handle {
        LiveHandle::Obr1(p) => p
            .stripe_ids()
            .into_iter()
            .max()
            .map_or(100, |m| m.saturating_add(1).max(100)),
        LiveHandle::Obr2(p) => p
            .stripe_ids()
            .into_iter()
            .max()
            .map_or(100, |m| m.saturating_add(1).max(100)),
    };

    let mut pool = LiveBenchPool {
        name: name.to_string(),
        model_name: model_name.to_string(),
        pmu_name: pmu_name.to_string(),
        chassis,
        mode,
        format,
        dir,
        is_sandbox,
        durable,
        bays,
        summary: summary.clone(),
        last_scrub_chunks: 0,
        total_rot_detected: 0,
        total_rot_healed: 0,
        last_op_ms: None,
        events: Vec::new(),
        handle: Some(handle),
        next_stripe_id,
        next_bay_seq: 1,
    };
    let meta_desc = match pool.mode {
        PoolMode::Obr2Native => format!(
            "OBR2 zstd CoW metadata ({})",
            format_bytes(summary.metadata_bytes as u64)
        ),
        PoolMode::Obr1Compatible | PoolMode::ReadOnly | PoolMode::PhysicalReadOnly => format!(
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

fn pattern_block(seed: u8, len: usize) -> Vec<u8> {
    (0..len)
        .map(|i| seed.wrapping_mul(37).wrapping_add(((i * 17) ^ (i >> 3)) as u8))
        .collect()
}
impl LiveBenchManager {
    /// Return live `OBR2` operational health & structural layout snapshots for every mounted OBR2 pool.
    pub fn obr2_status_reports(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "mode": pool.mode,
                        "health": obr2.health_status(),
                        "layout": obr2.layout_info(),
                    }));
                }
            }
        }
        out
    }

    /// Run `OBR2` profile dry-run plan or live optimization over the daemon API (strictly fenced against RO/5D targets).
    pub fn obr2_optimize_pool(
        &mut self,
        pool_index: usize,
        profile: openbeyondraid::Obr2Profile,
        dry_run: bool,
        force: bool,
    ) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked OBR2 optimize: physical Drobo 5D provider is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() && !dry_run {
                    return Err(ObrError::ReadOnly(
                        "Cannot optimize a read-only pool".into(),
                    ));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument(
                        "Target pool is not an OBR2 pool".into(),
                    ));
                };
                if dry_run {
                    let plan = obr2.optimize_plan(profile)?;
                    Ok(serde_json::to_value(&plan)?)
                } else {
                    let rep = obr2.optimize_for_profile_opts(profile, force, None, None)?;
                    pool.summary = obr2.summary();
                    self.revision = self.revision.saturating_add(1);
                    Ok(serde_json::to_value(&rep)?)
                }
            }
        }
    }

    /// List CoW snapshots for an `OBR2` pool (or all OBR2 pools when `pool_index` is `None`).
    pub fn obr2_snapshots(&self, pool_index: Option<usize>) -> Result<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if pool_index.is_some_and(|want| want != idx) {
                continue;
            }
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "snapshots": obr2.list_snapshots(),
                    }));
                }
            }
        }
        Ok(serde_json::json!({ "pools": out }))
    }

    /// Execute a CoW snapshot lifecycle action (`create`, `rollback`, `delete`, `diff`) on an `OBR2` pool.
    pub fn obr2_snapshot_op(
        &mut self,
        pool_index: usize,
        op: &str,
        name: &str,
        to_target: Option<&str>,
    ) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked snapshot op: physical Drobo 5D provider is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() && op != "diff" {
                    return Err(ObrError::ReadOnly(
                        "Cannot mutate snapshots on a read-only pool".into(),
                    ));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument(
                        "Target pool is not an OBR2 pool".into(),
                    ));
                };
                let val = match op {
                    "create" => serde_json::to_value(obr2.create_snapshot(name)?)?,
                    "rollback" => serde_json::to_value(obr2.rollback_snapshot(name)?)?,
                    "delete" => serde_json::json!({ "deleted": obr2.delete_snapshot(name)? }),
                    "diff" => serde_json::to_value(obr2.diff_snapshots(name, to_target)?)?,
                    other => {
                        return Err(ObrError::InvalidArgument(format!(
                            "Unknown snapshot op '{other}' (expected create|rollback|delete|diff)"
                        )));
                    }
                };
                pool.summary = obr2.summary();
                self.revision = self.revision.saturating_add(1);
                Ok(val)
            }
        }
    }

    /// Return tiered storage stats for all mounted `OBR2` pools.
    pub fn obr2_tiers(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "tiers": obr2.tier_stats(),
                    }));
                }
            }
        }
        out
    }

    /// Return active data services (compression, dedup, encryption) for all mounted `OBR2` pools.
    pub fn obr2_services(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "services": obr2.data_services_status(),
                        "encryption": obr2.encryption_status(),
                        "scheduler": obr2.telemetry_snapshot().scheduler,
                    }));
                }
            }
        }
        out
    }

    /// Update compression, dedup, or I/O scheduler tuning on an `OBR2` pool.
    pub fn obr2_update_services(
        &mut self,
        pool_index: usize,
        compression: Option<openbeyondraid::CompressionCodec>,
        dedup: Option<bool>,
        queue_depth: Option<u16>,
    ) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked data services update: physical Drobo 5D provider is strictly read-only."
                    .into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() {
                    return Err(ObrError::ReadOnly(
                        "Cannot modify data services on a read-only pool".into(),
                    ));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument(
                        "Target pool is not an OBR2 pool".into(),
                    ));
                };
                if let Some(codec) = compression {
                    obr2.set_compression(codec)?;
                }
                if let Some(d) = dedup {
                    obr2.set_dedup(d)?;
                }
                if let Some(qd) = queue_depth {
                    let mut cfg = obr2.telemetry_snapshot().scheduler;
                    cfg.queue_depth = qd;
                    obr2.set_io_scheduler(cfg)?;
                }
                pool.summary = obr2.summary();
                self.revision = self.revision.saturating_add(1);
                Ok(serde_json::json!({
                    "services": obr2.data_services_status(),
                    "scheduler": obr2.telemetry_snapshot().scheduler,
                }))
            }
        }
    }

    /// Return live performance telemetry for all mounted `OBR2` pools.
    pub fn obr2_telemetry(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "telemetry": obr2.telemetry_snapshot(),
                    }));
                }
            }
        }
        out
    }

    /// Render Prometheus / OpenMetrics text exposition (`GET /metrics`) across all mounted pools.
    pub fn prometheus_metrics(&self) -> String {
        let mut s = String::with_capacity(2048);
        s.push_str("# HELP obr2_pool_usable_bytes Usable protected pool capacity in bytes\n");
        s.push_str("# TYPE obr2_pool_usable_bytes gauge\n");
        s.push_str("# HELP obr2_pool_allocated_bytes Logical allocated bytes in pool\n");
        s.push_str("# TYPE obr2_pool_allocated_bytes gauge\n");
        s.push_str("# HELP obr2_pool_generation Current committed CoW superblock generation\n");
        s.push_str("# TYPE obr2_pool_generation counter\n");
        s.push_str("# HELP obr2_pool_redundancy Effective minimum surviving redundancy level\n");
        s.push_str("# TYPE obr2_pool_redundancy gauge\n");
        s.push_str("# HELP obr2_pool_snapshots Number of committed CoW snapshots\n");
        s.push_str("# TYPE obr2_pool_snapshots gauge\n");
        s.push_str("# HELP obr2_pool_read_ops_total Total logical read operations\n");
        s.push_str("# TYPE obr2_pool_read_ops_total counter\n");
        s.push_str("# HELP obr2_pool_write_ops_total Total logical write operations\n");
        s.push_str("# TYPE obr2_pool_write_ops_total counter\n");
        s.push_str("# HELP obr2_pool_read_latency_p99_us 99th percentile read latency in microseconds\n");
        s.push_str("# TYPE obr2_pool_read_latency_p99_us gauge\n");
        s.push_str("# HELP obr2_pool_dedup_saved_bytes Logical bytes saved by deduplication\n");
        s.push_str("# TYPE obr2_pool_dedup_saved_bytes gauge\n");
        s.push_str("# HELP obr2_pool_compression_saved_bytes Logical bytes saved by transparent zstd compression\n");
        s.push_str("# TYPE obr2_pool_compression_saved_bytes gauge\n");

        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                let name = pool.name.replace('"', "'");
                let uuid = &pool.summary.pool_uuid;
                let labels = format!("pool=\"{name}\",uuid=\"{uuid}\",index=\"{idx}\"");
                s.push_str(&format!(
                    "obr2_pool_usable_bytes{{{labels}}} {}\n",
                    pool.summary.usable_capacity
                ));
                s.push_str(&format!(
                    "obr2_pool_allocated_bytes{{{labels}}} {}\n",
                    pool.summary.logical_allocated_bytes
                ));
                s.push_str(&format!(
                    "obr2_pool_generation{{{labels}}} {}\n",
                    pool.summary.generation
                ));
                s.push_str(&format!(
                    "obr2_pool_redundancy{{{labels}}} {}\n",
                    pool.summary.redundancy
                ));
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    let tel = obr2.telemetry_snapshot();
                    let svc = obr2.data_services_status();
                    s.push_str(&format!(
                        "obr2_pool_snapshots{{{labels}}} {}\n",
                        obr2.list_snapshots().len()
                    ));
                    s.push_str(&format!(
                        "obr2_pool_read_ops_total{{{labels}}} {}\n",
                        tel.read_ops
                    ));
                    s.push_str(&format!(
                        "obr2_pool_write_ops_total{{{labels}}} {}\n",
                        tel.write_ops
                    ));
                    s.push_str(&format!(
                        "obr2_pool_read_latency_p99_us{{{labels}}} {}\n",
                        tel.read_latency_p99_us
                    ));
                    s.push_str(&format!(
                        "obr2_pool_dedup_saved_bytes{{{labels}}} {}\n",
                        svc.dedup_saved_bytes
                    ));
                    s.push_str(&format!(
                        "obr2_pool_compression_saved_bytes{{{labels}}} {}\n",
                        svc.compression_saved_bytes
                    ));
                    let arc = obr2.arc_stats();
                    let smart = obr2.smart_fleet_health();
                    s.push_str(&format!(
                        "obr2_pool_arc_hits_total{{{labels}}} {}\n",
                        arc.hits
                    ));
                    s.push_str(&format!(
                        "obr2_pool_arc_misses_total{{{labels}}} {}\n",
                        arc.misses
                    ));
                    s.push_str(&format!(
                        "obr2_pool_datasets{{{labels}}} {}\n",
                        obr2.list_datasets().len()
                    ));
                    s.push_str(&format!(
                        "obr2_pool_wib_dirty_stripes{{{labels}}} {}\n",
                        obr2.write_intent_bitmap().total_dirty_entries()
                    ));
                    s.push_str(&format!(
                        "obr2_pool_smart_failing_disks{{{labels}}} {}\n",
                        smart.failing_disks
                    ));
                    let usage = obr2.space_usage_report();
                    s.push_str(&format!(
                        "obr2_pool_fragmentation_percent_x10{{{labels}}} {}\n",
                        usage.fragmentation_percent_x10
                    ));
                }
            }
        }
        s
    }

    /// List all datasets across mounted `OBR2` pools.
    pub fn obr2_datasets(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "datasets": obr2.list_datasets(),
                    }));
                }
            }
        }
        out
    }

    /// Execute a dataset lifecycle op (`create`, `delete`, `snapshot`, `rollback`, `clone`, `recursive_snapshot`).
    pub fn obr2_dataset_op(
        &mut self,
        pool_index: usize,
        op: &str,
        name: &str,
        virtual_size: Option<u64>,
        redundancy: Option<usize>,
        quota_bytes: Option<u64>,
        snap: Option<&str>,
        source: Option<&str>,
    ) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked dataset op: physical Drobo 5D provider is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() {
                    return Err(ObrError::ReadOnly(
                        "Cannot mutate datasets on a read-only pool".into(),
                    ));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument(
                        "Target pool is not an OBR2 pool".into(),
                    ));
                };
                let val = match op {
                    "create" => {
                        let mut cfg = openbeyondraid::DatasetCreateConfig::simple(
                            name,
                            virtual_size.unwrap_or(128 * 1024),
                        );
                        cfg.redundancy = redundancy;
                        cfg.quota_bytes = quota_bytes;
                        serde_json::to_value(obr2.create_dataset(cfg)?)?
                    }
                    "delete" => serde_json::json!({ "deleted": obr2.delete_dataset(name)? }),
                    "snapshot" => serde_json::to_value(obr2.create_dataset_snapshot(
                        name,
                        snap.unwrap_or("snap"),
                    )?)?,
                    "rollback" => serde_json::to_value(obr2.rollback_dataset_snapshot(
                        name,
                        snap.unwrap_or("snap"),
                    )?)?,
                    "clone" => serde_json::to_value(obr2.clone_dataset(
                        source.unwrap_or(name),
                        snap.unwrap_or("snap"),
                        name,
                    )?)?,
                    "recursive_snapshot" => {
                        serde_json::to_value(obr2.create_recursive_snapshot(name)?)?
                    }
                    other => {
                        return Err(ObrError::InvalidArgument(format!(
                            "Unknown dataset op '{other}'"
                        )));
                    }
                };
                pool.summary = obr2.summary();
                self.revision = self.revision.saturating_add(1);
                Ok(val)
            }
        }
    }

    pub fn obr2_arc_and_vdevs(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "arc": obr2.arc_stats(),
                        "vdevs": obr2.vdev_status(),
                        "wib_dirty_stripes": obr2.write_intent_bitmap().total_dirty_entries(),
                        "policy": obr2.policy_config(),
                    }));
                }
            }
        }
        out
    }

    pub fn obr2_smart_reports(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "smart": obr2.smart_fleet_health(),
                    }));
                }
            }
        }
        out
    }

    pub fn obr2_policy_tick(&mut self, pool_index: usize) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked policy tick: physical Drobo 5D is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() {
                    return Err(ObrError::ReadOnly("Cannot run policy tick on RO pool".into()));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument("Not an OBR2 pool".into()));
                };
                let rep = obr2.run_policy_tick()?;
                pool.summary = obr2.summary();
                self.revision = self.revision.saturating_add(1);
                Ok(serde_json::to_value(rep)?)
            }
        }
    }

    pub fn obr2_physical_trim(&mut self, pool_index: usize) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked physical TRIM: physical Drobo 5D is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() {
                    return Err(ObrError::ReadOnly("Cannot TRIM a read-only pool".into()));
                }
                let Some(LiveHandle::Obr2(ref obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument("Not an OBR2 pool".into()));
                };
                Ok(serde_json::to_value(obr2.reclaim_free_space_trim(Some(256))?)?)
            }
        }
    }

    pub fn obr2_usage_reports(&self) -> Vec<serde_json::Value> {
        let mut out = Vec::new();
        for (idx, target) in self.pools.iter().enumerate() {
            if let BenchTarget::Obr(pool) = target {
                if let Some(LiveHandle::Obr2(ref obr2)) = pool.handle {
                    out.push(serde_json::json!({
                        "pool_index": idx,
                        "name": pool.name,
                        "usage": obr2.space_usage_report(),
                    }));
                }
            }
        }
        out
    }

    pub fn obr2_defrag(
        &mut self,
        pool_index: usize,
        recompress: bool,
        coalesce_wide: bool,
    ) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked defrag: physical Drobo 5D is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() {
                    return Err(ObrError::ReadOnly("Cannot defrag a read-only pool".into()));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument("Not an OBR2 pool".into()));
                };
                let rep = obr2.defragment_pool(recompress, coalesce_wide)?;
                pool.summary = obr2.summary();
                self.revision = self.revision.saturating_add(1);
                Ok(serde_json::to_value(rep)?)
            }
        }
    }

    pub fn obr2_dedup_sweep(&mut self, pool_index: usize) -> Result<serde_json::Value> {
        let target = self.pools.get_mut(pool_index).ok_or_else(|| {
            ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
        })?;
        match target {
            BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                "Blocked dedup sweep: physical Drobo 5D is strictly read-only.".into(),
            )),
            BenchTarget::Obr(pool) => {
                if pool.mode.is_read_only() {
                    return Err(ObrError::ReadOnly("Cannot dedup sweep a read-only pool".into()));
                }
                let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                    return Err(ObrError::InvalidArgument("Not an OBR2 pool".into()));
                };
                let rep = obr2.dedup_sweep()?;
                pool.summary = obr2.summary();
                self.revision = self.revision.saturating_add(1);
                Ok(serde_json::to_value(rep)?)
            }
        }
    }

    /// Unlock and attach an encrypted (or standard) `OBR2` pool at runtime via `POST /api/v1/obr2/unlock`.
    pub fn attach_encrypted_obr2_pool(
        &mut self,
        disk_paths: &[PathBuf],
        key: Option<openbeyondraid::KeyMaterial>,
        name: Option<String>,
        read_only: bool,
    ) -> Result<(usize, String, String)> {
        if disk_paths.is_empty() {
            return Err(ObrError::InvalidArgument(
                "At least one disk path is required to unlock an OBR2 pool".into(),
            ));
        }
        let mut opts = Obr2OpenOptions::default();
        opts.read_only = read_only;
        opts.encryption_key = key;
        let obr2 = Obr2Pool::open(disk_paths, opts)?;
        let summary = obr2.summary();
        let pool_uuid = summary.pool_uuid.clone();
        let display_name = name.unwrap_or_else(|| format!("OBR2 Encrypted ({})", short_id(&pool_uuid, 8)));

        let mut bays = Vec::new();
        for (i, d) in obr2.layout_info().disks.iter().enumerate() {
            let p = d.path.as_ref().map(PathBuf::from);
            let size_bytes = p
                .as_ref()
                .and_then(|pp| fs::metadata(pp).ok().map(|m| m.len()))
                .unwrap_or(d.total_chunks * u64::from(summary.block_size));
            bays.push(BayBacking {
                slot: BaySlot {
                    index: i,
                    disk_uuid: Some(d.disk_uuid.clone()),
                    drive_model: Some(format!("Bay {} Disk", i + 1)),
                    size_bytes,
                    status: if d.present { BayStatus::Healthy } else { BayStatus::Pulled },
                    used_chunks: summary.per_disk_used_chunks.get(&d.disk_uuid).copied().unwrap_or(0),
                    total_chunks: d.total_chunks,
                    bitrot_chunks: 0,
                    healed_chunks: 0,
                },
                path: p,
            });
        }

        let chassis = match bays.len() {
            0..=4 => ChassisKind::FourBay,
            5 => ChassisKind::FiveBay,
            6..=8 => ChassisKind::EightBay,
            _ => ChassisKind::TwelveBay,
        };
        let dir = disk_paths[0]
            .parent()
            .map(Path::to_path_buf)
            .unwrap_or_else(|| self.sandbox_root.clone());
        let mode = if read_only {
            PoolMode::ReadOnly
        } else {
            PoolMode::Obr2Native
        };
        let live = LiveBenchPool {
            name: display_name.clone(),
            model_name: "OpenBeyondRAID v2 (Unlocked)".into(),
            pmu_name: "Software CoW + AEAD".into(),
            chassis,
            mode,
            format: PoolFormat::Obr2,
            dir,
            is_sandbox: false,
            durable: true,
            bays,
            summary,
            last_scrub_chunks: 0,
            total_rot_detected: 0,
            total_rot_healed: 0,
            last_op_ms: None,
            events: vec![LogEvent {
                time: "now".into(),
                tag: "OBR2".into(),
                level: LogLevel::Ok,
                message: format!("Unlocked & attached OBR2 pool {}", short_id(&pool_uuid, 8)),
            }],
            handle: Some(LiveHandle::Obr2(obr2)),
            next_stripe_id: 1,
            next_bay_seq: 100,
        };
        let idx = self.pools.len();
        self.pools.push(BenchTarget::Obr(live));
        self.revision = self.revision.saturating_add(1);
        Ok((idx, pool_uuid, display_name))
    }

    /// Execute one background maintenance job step (`scrub`, `defrag`, `dedup_sweep`, `policy_tick`, `trim`).
    pub fn obr2_execute_job(
        &mut self,
        pool_index: usize,
        job_kind: &str,
        recompress: bool,
        coalesce_wide: bool,
    ) -> Result<serde_json::Value> {
        match job_kind {
            "scrub" => {
                let target = self.pools.get_mut(pool_index).ok_or_else(|| {
                    ObrError::InvalidArgument(format!("Invalid pool_index {pool_index}"))
                })?;
                match target {
                    BenchTarget::Physical5d(_) => Err(ObrError::PolicyBlocked(
                        "Physical Drobo 5D is strictly read-only".into(),
                    )),
                    BenchTarget::Obr(pool) => {
                        let repair = !pool.mode.is_read_only();
                        let Some(LiveHandle::Obr2(ref mut obr2)) = pool.handle else {
                            return Err(ObrError::InvalidArgument("Not an OBR2 pool".into()));
                        };
                        let rep = obr2.scrub_detailed(repair, None, None, None, None)?;
                        pool.summary = obr2.summary();
                        self.revision = self.revision.saturating_add(1);
                        Ok(serde_json::to_value(rep)?)
                    }
                }
            }
            "defrag" => self.obr2_defrag(pool_index, recompress, coalesce_wide),
            "dedup_sweep" => self.obr2_dedup_sweep(pool_index),
            "policy_tick" => self.obr2_policy_tick(pool_index),
            "trim" => self.obr2_physical_trim(pool_index),
            other => Err(ObrError::InvalidArgument(format!(
                "Unknown OBR2 background job_kind '{other}' (expected scrub|defrag|dedup_sweep|policy_tick|trim)"
            ))),
        }
    }
}
