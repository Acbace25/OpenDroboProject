//! PROTOTYPE — throwaway in-memory mock of what OpenDrobo manages.
//!
//! Everything in here is plain Rust with no GPUI and no I/O: nothing opens a
//! block device, a mount point, a socket or a file. The three UI variants only
//! ever talk to [`OpenDroboPrototypeState`], so `cargo test` exercises the
//! whole "backend" of the prototype on machines that cannot link GPUI.
//!
//! Drive sizes are whole decimal gigabytes (`u64`), the unit printed on a
//! drive label. Bays are numbered from 0, like the Virtual Drobo front panel.

use std::collections::BTreeSet;
use std::fmt;

// ---------------------------------------------------------------------------
// Chassis and pool vocabulary
// ---------------------------------------------------------------------------

/// The four physical bay counts OpenDrobo knows about.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ChassisKind {
    /// Drobo Mini / Drobo Gen3.
    FourBay,
    /// Drobo 5D / 5N / 5N2.
    FiveBay,
    /// Drobo B800fs / B810n.
    EightBay,
    /// Drobo B1200i.
    TwelveBay,
}

impl ChassisKind {
    pub fn bay_count(self) -> usize {
        match self {
            ChassisKind::FourBay => 4,
            ChassisKind::FiveBay => 5,
            ChassisKind::EightBay => 8,
            ChassisKind::TwelveBay => 12,
        }
    }

    /// Bay grid on the front bezel as `(columns, rows)`.
    pub fn bezel_grid(self) -> (usize, usize) {
        match self {
            ChassisKind::FourBay => (1, 4),
            ChassisKind::FiveBay => (1, 5),
            ChassisKind::EightBay => (2, 4),
            ChassisKind::TwelveBay => (4, 3),
        }
    }

    pub fn family(self) -> &'static str {
        match self {
            ChassisKind::FourBay => "4-bay (Mini / Gen3)",
            ChassisKind::FiveBay => "5-bay (5D / 5N / 5N2)",
            ChassisKind::EightBay => "8-bay (B800fs / B810n)",
            ChassisKind::TwelveBay => "12-bay (B1200i)",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Chassis {
    pub kind: ChassisKind,
    /// Marketing model name, e.g. `Drobo 5N2`.
    pub model: &'static str,
    /// Power-management MCU shown next to the power LED.
    pub pmu: &'static str,
}

/// How the disk pack is driven.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PoolMode {
    /// `OBR2` native read/write pool: Cauchy Reed-Solomon `t = 1..4`, B-tree metadata.
    Obr2Native,
    /// `OBR1` compatible pool: `Mirror` / `XOR` / `RS P+Q`, 64 KiB JSON superblocks.
    Obr1Compatible,
    /// Dead-chassis Legacy BeyondRAID recovery pack. Never written to.
    LegacyReadOnly,
}

impl PoolMode {
    pub fn label(self) -> &'static str {
        match self {
            PoolMode::Obr2Native => "OBR2 Native R/W Pool",
            PoolMode::Obr1Compatible => "OBR1 Compatible Pool",
            PoolMode::LegacyReadOnly => "Legacy BeyondRAID (STRICT READ-ONLY)",
        }
    }

    pub fn short(self) -> &'static str {
        match self {
            PoolMode::Obr2Native => "OBR2 R/W",
            PoolMode::Obr1Compatible => "OBR1",
            PoolMode::LegacyReadOnly => "Legacy RO",
        }
    }

    pub fn is_read_only(self) -> bool {
        matches!(self, PoolMode::LegacyReadOnly)
    }

    /// Highest redundancy a relayout may target. Legacy packs cannot relayout at all.
    pub fn max_redundancy(self) -> u8 {
        match self {
            PoolMode::Obr2Native => 4,
            PoolMode::Obr1Compatible => 2,
            PoolMode::LegacyReadOnly => 0,
        }
    }

    pub fn metadata_label(self) -> &'static str {
        match self {
            PoolMode::Obr2Native => "CoW B-tree (zlib nodes)",
            PoolMode::Obr1Compatible => "64 KiB JSON superblock (OBR1SB01, A/B CoW)",
            PoolMode::LegacyReadOnly => "CAT + ZoneTabl (in-place, read-only)",
        }
    }

    pub fn backend_label(self) -> &'static str {
        match self {
            PoolMode::Obr2Native => "ublk (mock)",
            PoolMode::Obr1Compatible => "NBD R/W 127.0.0.1:10810 (mock)",
            PoolMode::LegacyReadOnly => "NBD RO 127.0.0.1:10809 (mock)",
        }
    }

    pub fn checksum_label(self) -> &'static str {
        match self {
            PoolMode::LegacyReadOnly => "none (no per-block checksums)",
            _ => "CRC32C per block",
        }
    }
}

/// `SDR` / `DDR` / `TDR` / `QDR` for `t = 1..4`.
pub fn redundancy_name(t: u8) -> &'static str {
    match t {
        1 => "SDR",
        2 => "DDR",
        3 => "TDR",
        4 => "QDR",
        _ => "—",
    }
}

/// Long form, e.g. `Triple Disk Redundancy`.
pub fn redundancy_long_name(t: u8) -> &'static str {
    match t {
        1 => "Single Disk Redundancy",
        2 => "Dual Disk Redundancy",
        3 => "Triple Disk Redundancy",
        4 => "Quad Disk Redundancy",
        _ => "No redundancy",
    }
}

/// `12.0 TB`, `310 GB`.
pub fn format_gb(gb: u64) -> String {
    if gb >= 1000 {
        format!("{:.1} TB", gb as f64 / 1000.0)
    } else {
        format!("{gb} GB")
    }
}

/// Same as [`format_gb`] for the fractional per-drive shares.
pub fn format_gb_f(gb: f64) -> String {
    if gb >= 1000.0 {
        format!("{:.1} TB", gb / 1000.0)
    } else {
        format!("{gb:.0} GB")
    }
}

/// `1 drive`, `3 drives`.
fn count(n: usize, noun: &str) -> String {
    format!("{n} {noun}{}", if n == 1 { "" } else { "s" })
}

pub fn format_bytes(bytes: u64) -> String {
    const UNITS: [&str; 5] = ["B", "KB", "MB", "GB", "TB"];
    let mut value = bytes as f64;
    let mut unit = 0;
    while value >= 1000.0 && unit < UNITS.len() - 1 {
        value /= 1000.0;
        unit += 1;
    }
    if unit == 0 {
        format!("{bytes} B")
    } else {
        format!("{value:.1} {}", UNITS[unit])
    }
}

// ---------------------------------------------------------------------------
// Mixed-drive tier capacity math (pure functions)
// ---------------------------------------------------------------------------

/// One horizontal band of the pack in which the same set of drives takes part.
#[derive(Clone, Debug, PartialEq)]
pub struct Tier {
    /// Band start and end, measured as an offset into every member drive.
    pub from_gb: u64,
    pub to_gb: u64,
    /// Indices into the `sizes` slice passed to [`tier_layout`].
    pub members: Vec<usize>,
    /// `false` when fewer than `t + 1` drives reach this band.
    pub protected: bool,
    pub data_gb: u64,
    pub parity_gb: u64,
    pub unprotected_gb: u64,
}

impl Tier {
    pub fn width(&self) -> usize {
        self.members.len()
    }

    pub fn height_gb(&self) -> u64 {
        self.to_gb - self.from_gb
    }
}

/// What one drive contributes. Parity rotates, so the shares are fractional.
#[derive(Clone, Debug, PartialEq)]
pub struct DriveShare {
    pub size_gb: u64,
    pub data_gb: f64,
    pub parity_gb: f64,
    pub unprotected_gb: f64,
}

#[derive(Clone, Debug, PartialEq)]
pub struct TierLayout {
    pub t: u8,
    /// `false` when the pack has fewer than `t + 1` drives.
    pub supported: bool,
    pub raw_gb: u64,
    pub usable_gb: u64,
    pub parity_gb: u64,
    /// Space on the largest drives that no stripe of width `t + 1` can reach.
    pub unprotected_gb: u64,
    pub tiers: Vec<Tier>,
    /// Same order as the input sizes.
    pub per_drive: Vec<DriveShare>,
}

/// Lay out drives of arbitrary sizes so that any `t` of them can fail.
///
/// Every stripe puts at most one chunk on a drive and carries `t` parity
/// chunks. The pack is cut into bands at each distinct drive size; a band that
/// `n` drives reach holds `n - t` data and `t` parity chunks per row, and a
/// band that fewer than `t + 1` drives reach cannot be protected at all. The
/// result is the familiar rule "usable = total minus the `t` largest drives".
pub fn tier_layout(sizes_gb: &[u64], t: u8) -> TierLayout {
    let t_us = t as usize;
    let raw_gb: u64 = sizes_gb.iter().sum();
    let mut per_drive: Vec<DriveShare> = sizes_gb
        .iter()
        .map(|&size_gb| DriveShare {
            size_gb,
            data_gb: 0.0,
            parity_gb: 0.0,
            unprotected_gb: 0.0,
        })
        .collect();

    let mut cuts: Vec<u64> = sizes_gb.iter().copied().filter(|&s| s > 0).collect();
    cuts.sort_unstable();
    cuts.dedup();

    let mut tiers = Vec::new();
    let mut from_gb = 0;
    for to_gb in cuts {
        let members: Vec<usize> = (0..sizes_gb.len())
            .filter(|&ix| sizes_gb[ix] >= to_gb)
            .collect();
        let width = members.len();
        let height = to_gb - from_gb;
        let protected = t >= 1 && width > t_us;
        let (data_gb, parity_gb, unprotected_gb) = if protected {
            ((width - t_us) as u64 * height, t as u64 * height, 0)
        } else {
            (0, 0, width as u64 * height)
        };
        for &ix in &members {
            if protected {
                per_drive[ix].data_gb += height as f64 * (width - t_us) as f64 / width as f64;
                per_drive[ix].parity_gb += height as f64 * t as f64 / width as f64;
            } else {
                per_drive[ix].unprotected_gb += height as f64;
            }
        }
        tiers.push(Tier {
            from_gb,
            to_gb,
            members,
            protected,
            data_gb,
            parity_gb,
            unprotected_gb,
        });
        from_gb = to_gb;
    }

    TierLayout {
        t,
        supported: t >= 1 && sizes_gb.iter().filter(|&&s| s > 0).count() > t_us,
        raw_gb,
        usable_gb: tiers.iter().map(|tier| tier.data_gb).sum(),
        parity_gb: tiers.iter().map(|tier| tier.parity_gb).sum(),
        unprotected_gb: tiers.iter().map(|tier| tier.unprotected_gb).sum(),
        tiers,
        per_drive,
    }
}

/// Stripe geometry name for a band `width` drives wide at redundancy `t`.
pub fn tier_geometry(mode: PoolMode, width: usize, t: u8) -> String {
    let t_us = t as usize;
    if t == 0 || width <= t_us {
        return "unprotected".to_string();
    }
    let data = width - t_us;
    match mode {
        PoolMode::LegacyReadOnly => match (t, width) {
            (1, 2) => "Mirrored".to_string(),
            (1, _) => format!("HStripe{width}"),
            (2, 3) => "Mirrored x3".to_string(),
            _ => format!("DRStripe{width}"),
        },
        _ if data == 1 => format!("Mirror{width}"),
        _ => match t {
            1 => format!("XOR {data}+1"),
            2 => format!("RS P+Q {data}+2"),
            _ => format!("Cauchy RS {data}+{t}"),
        },
    }
}

// ---------------------------------------------------------------------------
// Bays, drives, LEDs
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RebuildKind {
    /// A returning or replacement drive catching up; the pool is degraded meanwhile.
    Resync,
    /// A brand-new drive being folded into the pool; redundancy is unaffected.
    Expand,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BayState {
    Empty,
    Healthy,
    /// The drive works but scrubs keep repairing it.
    Warning,
    Rebuilding {
        percent: u8,
        kind: RebuildKind,
    },
    Failed,
    /// The pool expects a drive here and the bay is open.
    Missing,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Drive {
    pub size_gb: u64,
    pub product: &'static str,
    pub serial: String,
    /// Corrupt blocks nobody has noticed yet. Only a scrub finds them.
    pub latent_rot_blocks: u32,
    /// Blocks a scrub has repaired on this drive so far.
    pub healed_blocks: u32,
    /// A dead drive cannot be reinserted, only replaced.
    pub dead: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Bay {
    pub index: usize,
    pub state: BayState,
    /// The drive the pool knows for this bay. Kept while `Missing` or `Failed`.
    pub drive: Option<Drive>,
    /// Flickers with I/O; drives the pulsing activity LED.
    pub active: bool,
}

impl Bay {
    /// Counts towards redundancy right now.
    pub fn is_online(&self) -> bool {
        matches!(
            self.state,
            BayState::Healthy
                | BayState::Warning
                | BayState::Rebuilding {
                    kind: RebuildKind::Expand,
                    ..
                }
        )
    }

    /// The pool has stripes on this bay's drive, present or not.
    pub fn is_member(&self) -> bool {
        self.drive.is_some() && self.state != BayState::Empty
    }

    pub fn size_gb(&self) -> u64 {
        self.drive.as_ref().map_or(0, |drive| drive.size_gb)
    }

    pub fn state_label(&self) -> String {
        match self.state {
            BayState::Empty => "Empty".to_string(),
            BayState::Healthy => "Healthy".to_string(),
            BayState::Warning => "Warning".to_string(),
            BayState::Rebuilding {
                percent,
                kind: RebuildKind::Resync,
            } => {
                format!("Rebuilding {percent}%")
            }
            BayState::Rebuilding {
                percent,
                kind: RebuildKind::Expand,
            } => {
                format!("Expanding {percent}%")
            }
            BayState::Failed => "Failed".to_string(),
            BayState::Missing => "Missing".to_string(),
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

/// What a front-panel bay light is doing.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Led {
    pub color: LedColor,
    /// Blinks between `color` and `alternate`.
    pub blink: bool,
    pub alternate: LedColor,
    /// Brief brightening with I/O.
    pub activity: bool,
}

impl Led {
    const fn solid(color: LedColor) -> Self {
        Led {
            color,
            blink: false,
            alternate: LedColor::Off,
            activity: false,
        }
    }
}

// ---------------------------------------------------------------------------
// Events, telemetry, recovery tree
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum EventLevel {
    Info,
    Ok,
    Warn,
    Error,
    /// A write was refused by the Legacy Read-Only guard.
    Guard,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Event {
    /// Mock wall clock, `HH:MM:SS`.
    pub time: String,
    pub level: EventLevel,
    /// Short subsystem tag, e.g. `SCRUB`.
    pub tag: &'static str,
    pub message: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Scrub {
    pub percent: u8,
    pub found: u32,
    pub healed: u32,
    pub unrecoverable: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Relayout {
    pub from: u8,
    pub to: u8,
    pub percent: u8,
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Counters {
    pub rot_injected: u32,
    pub rot_detected: u32,
    pub rot_healed: u32,
    pub rot_unrecoverable: u32,
    pub scrubs_completed: u32,
    pub trim_reclaimed_gb: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Telemetry {
    pub read_mbps: u32,
    pub write_mbps: u32,
    pub iops: u32,
    /// Latency of the last metadata commit.
    pub commit_ms: u32,
}

/// Metadata facts for the telemetry panels, one shape per on-disk format.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum MetadataStats {
    /// `OBR1`: the whole extent map is one JSON document in a 64 KiB slot.
    JsonSuperblock {
        generation: u64,
        json_bytes: u32,
        slot_limit_bytes: u32,
        active_slot: char,
    },
    /// `OBR2`: copy-on-write B-tree.
    BTree {
        generation: u64,
        depth: u8,
        nodes: u32,
        zlib_ratio_percent: u8,
    },
    /// Legacy: read straight from the dead chassis' tables.
    LegacyTables { active_zones: u32, lun_count: u8 },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct StripeHealth {
    pub total: u64,
    pub healthy: u64,
    /// Readable, with less than full redundancy.
    pub degraded: u64,
    pub rebuilding: u64,
    pub unreadable: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FsNode {
    pub name: &'static str,
    pub is_dir: bool,
    pub size_bytes: u64,
    pub children: Vec<FsNode>,
}

impl FsNode {
    fn dir(name: &'static str, children: Vec<FsNode>) -> Self {
        FsNode {
            name,
            is_dir: true,
            size_bytes: 0,
            children,
        }
    }

    fn file(name: &'static str, size_bytes: u64) -> Self {
        FsNode {
            name,
            is_dir: false,
            size_bytes,
            children: Vec::new(),
        }
    }

    /// Bytes of every file underneath (or of the file itself).
    pub fn total_bytes(&self) -> u64 {
        if self.is_dir {
            self.children.iter().map(FsNode::total_bytes).sum()
        } else {
            self.size_bytes
        }
    }

    pub fn file_count(&self) -> usize {
        if self.is_dir {
            self.children.iter().map(FsNode::file_count).sum()
        } else {
            1
        }
    }
}

/// One row of the flattened recovery tree.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct FsRow<'a> {
    pub depth: usize,
    pub path: String,
    pub node: &'a FsNode,
}

/// The filesystem found inside a Legacy pack, browsed read-only.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct RecoveryVolume {
    pub fs_kind: &'static str,
    pub label: &'static str,
    pub block_size: u32,
    pub root: FsNode,
    /// Paths whose SHA-256 has been computed this session.
    pub verified: BTreeSet<String>,
    /// Paths "recovered" this session. Nothing is written anywhere.
    pub recovered: BTreeSet<String>,
}

impl RecoveryVolume {
    /// Depth-first rows. Directories in `collapsed` hide their children.
    pub fn rows(&self, collapsed: &BTreeSet<String>) -> Vec<FsRow<'_>> {
        fn walk<'a>(
            node: &'a FsNode,
            parent: &str,
            depth: usize,
            collapsed: &BTreeSet<String>,
            out: &mut Vec<FsRow<'a>>,
        ) {
            let path = format!("{parent}/{}", node.name);
            out.push(FsRow {
                depth,
                path: path.clone(),
                node,
            });
            if node.is_dir && !collapsed.contains(&path) {
                for child in &node.children {
                    walk(child, &path, depth + 1, collapsed, out);
                }
            }
        }
        let mut out = Vec::new();
        for child in &self.root.children {
            walk(child, "", 0, collapsed, &mut out);
        }
        out
    }

    pub fn find(&self, path: &str) -> Option<&FsNode> {
        let mut node = &self.root;
        for part in path.split('/').filter(|part| !part.is_empty()) {
            node = node.children.iter().find(|child| child.name == part)?;
        }
        Some(node)
    }
}

/// Mock digest: 64 hex characters derived from the path, stable across runs.
/// It stands in for the SHA-256 the real recovery tool computes from file data.
pub fn mock_sha256(path: &str) -> String {
    let mut state: u64 = 0x6a09_e667_f3bc_c908;
    for byte in path.bytes() {
        state = (state ^ byte as u64).wrapping_mul(0x0000_0100_0000_01b3);
    }
    let mut out = String::with_capacity(64);
    for _ in 0..4 {
        state = splitmix(&mut state);
        out.push_str(&format!("{state:016x}"));
    }
    out
}

fn splitmix(state: &mut u64) -> u64 {
    *state = state.wrapping_add(0x9e37_79b9_7f4a_7c15);
    let mut z = *state;
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

// ---------------------------------------------------------------------------
// Actions and their refusals
// ---------------------------------------------------------------------------

/// Everything a variant can ask the mock to do.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Action {
    SelectPool(usize),
    PullBay(usize),
    ReinsertBay(usize),
    /// Hard-fail the drive in a bay (Lab only).
    FailBay(usize),
    /// Swap a failed, missing or worn-out drive for a new one.
    ReplaceDrive {
        bay: usize,
        size_gb: u64,
    },
    /// Put a new drive in an empty bay; `None` picks the first empty one.
    AddDrive {
        bay: Option<usize>,
        size_gb: u64,
    },
    /// Corrupt blocks silently; `None` picks an online drive.
    InjectBitRot {
        bay: Option<usize>,
        blocks: u32,
    },
    StartScrub,
    SetRedundancy(u8),
    Trim,
    /// Simulate a failure without touching the pack.
    ToggleWhatIf(usize),
    ClearWhatIf,
    VerifySha256(String),
    /// Mock file recovery; nothing is written.
    RecoverPath(String),
}

impl Action {
    /// `true` when the action would write to the member disks.
    pub fn writes_to_pack(&self) -> bool {
        matches!(
            self,
            Action::PullBay(_)
                | Action::ReinsertBay(_)
                | Action::FailBay(_)
                | Action::ReplaceDrive { .. }
                | Action::AddDrive { .. }
                | Action::InjectBitRot { .. }
                | Action::StartScrub
                | Action::SetRedundancy(_)
                | Action::Trim
        )
    }

    /// Short imperative name for logs and refusals.
    pub fn name(&self) -> &'static str {
        match self {
            Action::SelectPool(_) => "select pool",
            Action::PullBay(_) => "pull bay",
            Action::ReinsertBay(_) => "reinsert bay",
            Action::FailBay(_) => "fail drive",
            Action::ReplaceDrive { .. } => "replace drive",
            Action::AddDrive { .. } => "add drive",
            Action::InjectBitRot { .. } => "inject bit-rot",
            Action::StartScrub => "scrub & self-heal",
            Action::SetRedundancy(_) => "relayout",
            Action::Trim => "TRIM",
            Action::ToggleWhatIf(_) => "what-if",
            Action::ClearWhatIf => "clear what-if",
            Action::VerifySha256(_) => "verify SHA-256",
            Action::RecoverPath(_) => "recover",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ActionError {
    /// The Legacy Read-Only guard refused a write.
    LegacyReadOnly {
        action: &'static str,
    },
    NoSuchPool(usize),
    NoSuchBay(usize),
    BayEmpty(usize),
    BayOccupied(usize),
    BayNotMissing(usize),
    BayNotReplaceable(usize),
    DriveDead(usize),
    NoEmptyBay,
    NoOnlineDrive,
    PoolOffline,
    Busy(&'static str),
    AlreadyAtRedundancy(u8),
    UnsupportedRedundancy {
        requested: u8,
        max: u8,
    },
    NotEnoughDrives {
        requested: u8,
        have: usize,
    },
    InsufficientStagingSpace {
        used_gb: u64,
        usable_gb: u64,
        requested: u8,
    },
    NotARecoveryPack,
    NoSuchPath(String),
    NotAFile(String),
}

impl fmt::Display for ActionError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            ActionError::LegacyReadOnly { action } => {
                write!(
                    f,
                    "Legacy pack is strictly read-only: \"{action}\" was not run"
                )
            }
            ActionError::NoSuchPool(ix) => write!(f, "there is no pool {ix}"),
            ActionError::NoSuchBay(ix) => write!(f, "this chassis has no bay {ix}"),
            ActionError::BayEmpty(ix) => write!(f, "bay {ix} is empty"),
            ActionError::BayOccupied(ix) => write!(f, "bay {ix} already holds a drive"),
            ActionError::BayNotMissing(ix) => write!(f, "bay {ix} has no pulled drive to reinsert"),
            ActionError::BayNotReplaceable(ix) => {
                write!(f, "bay {ix} holds a working drive; nothing to replace")
            }
            ActionError::DriveDead(ix) => {
                write!(f, "the drive from bay {ix} is dead; replace it instead")
            }
            ActionError::NoEmptyBay => write!(f, "every bay is occupied"),
            ActionError::NoOnlineDrive => write!(f, "no online drive to target"),
            ActionError::PoolOffline => {
                write!(f, "pool is offline; bring drives back before anything else")
            }
            ActionError::Busy(what) => write!(f, "{what} is already running"),
            ActionError::AlreadyAtRedundancy(t) => {
                write!(f, "pool is already {} (t={t})", redundancy_name(*t))
            }
            ActionError::UnsupportedRedundancy { requested, max } => {
                write!(
                    f,
                    "t={requested} is not available here (this format stops at t={max})"
                )
            }
            ActionError::NotEnoughDrives { requested, have } => write!(
                f,
                "t={requested} needs at least {} drives; the pool has {have}",
                requested + 1
            ),
            ActionError::InsufficientStagingSpace {
                used_gb,
                usable_gb,
                requested,
            } => write!(
                f,
                "insufficient staging space for t={requested}: {} used, {} usable; old generation stays active",
                format_gb(*used_gb),
                format_gb(*usable_gb)
            ),
            ActionError::NotARecoveryPack => {
                write!(f, "only Legacy recovery packs have a recovery browser")
            }
            ActionError::NoSuchPath(path) => write!(f, "no such path: {path}"),
            ActionError::NotAFile(path) => write!(f, "{path} is a folder; pick a single file"),
        }
    }
}

impl std::error::Error for ActionError {}

// ---------------------------------------------------------------------------
// Survivability and health
// ---------------------------------------------------------------------------

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Verdict {
    /// Nothing failed; full headroom.
    FullyProtected,
    /// Failures absorbed, and more can be.
    Degraded,
    /// Failures absorbed, and the next one loses data.
    NoHeadroom,
    /// More drives gone than the redundancy covers.
    DataLoss,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Survivability {
    /// Bays counted as gone: really offline plus simulated.
    pub failed_bays: Vec<usize>,
    pub simulated: usize,
    /// Failures the pool is laid out to absorb.
    pub tolerance: u8,
    pub survives: bool,
    /// Further failures the pool could take. Negative when data is lost.
    pub headroom: i32,
    /// Usable capacity of the surviving drives at the same redundancy.
    pub usable_after_gb: u64,
    /// The survivors can restore full redundancy without a new drive.
    pub can_self_heal: bool,
    pub verdict: Verdict,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum HealthLevel {
    Good,
    Working,
    Warning,
    Critical,
    Offline,
    ReadOnly,
}

/// The single thing the Overview should offer next.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum NextStep {
    Run(Action),
    OpenRecoveryBrowser,
    Nothing,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HealthSummary {
    pub level: HealthLevel,
    pub headline: String,
    pub detail: String,
    pub next_label: String,
    pub next_reason: String,
    pub next: NextStep,
}

// ---------------------------------------------------------------------------
// Pool
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Pool {
    pub name: &'static str,
    pub chassis: Chassis,
    pub mode: PoolMode,
    /// Configured `t`. Flips only when a relayout publishes.
    pub redundancy: u8,
    pub bays: Vec<Bay>,
    pub used_gb: u64,
    pub filesystem: &'static str,
    /// Space freed by deleted files that TRIM has not handed back yet.
    pub pending_trim_gb: u64,
    pub scrub: Option<Scrub>,
    pub relayout: Option<Relayout>,
    /// Bays the user pretends have failed.
    pub what_if: BTreeSet<usize>,
    pub counters: Counters,
    pub generation: u64,
    pub telemetry: Telemetry,
    pub days_since_scrub: u32,
    pub recovery: Option<RecoveryVolume>,
    /// Newest last.
    pub events: Vec<Event>,
}

const MAX_EVENTS: usize = 240;
/// Repairs after which a drive is flagged as wearing out.
const WARNING_HEALED_BLOCKS: u32 = 8;

impl Pool {
    pub fn bay_count(&self) -> usize {
        self.bays.len()
    }

    /// Bay indices of member drives, in bay order.
    pub fn member_bays(&self) -> Vec<usize> {
        self.bays
            .iter()
            .filter(|bay| bay.is_member())
            .map(|bay| bay.index)
            .collect()
    }

    /// Sizes of member drives, in bay order (matches [`Pool::member_bays`]).
    pub fn member_sizes_gb(&self) -> Vec<u64> {
        self.bays
            .iter()
            .filter(|bay| bay.is_member())
            .map(Bay::size_gb)
            .collect()
    }

    /// The layout the pool is running right now.
    pub fn layout(&self) -> TierLayout {
        tier_layout(&self.member_sizes_gb(), self.redundancy)
    }

    /// The layout the same drives would have at another redundancy.
    pub fn layout_at(&self, t: u8) -> TierLayout {
        tier_layout(&self.member_sizes_gb(), t)
    }

    pub fn usable_gb(&self) -> u64 {
        self.layout().usable_gb
    }

    pub fn free_gb(&self) -> u64 {
        self.usable_gb().saturating_sub(self.used_gb)
    }

    pub fn used_fraction(&self) -> f32 {
        let usable = self.usable_gb();
        if usable == 0 {
            0.0
        } else {
            (self.used_gb as f32 / usable as f32).min(1.0)
        }
    }

    /// How many of the ten blue capacity lights are lit.
    pub fn capacity_leds(&self) -> usize {
        if self.used_gb == 0 {
            return 0;
        }
        ((self.used_fraction() * 10.0).ceil() as usize).clamp(1, 10)
    }

    /// Member bays that do not count towards redundancy right now.
    pub fn offline_bays(&self) -> Vec<usize> {
        self.bays
            .iter()
            .filter(|bay| bay.is_member() && !bay.is_online())
            .map(|bay| bay.index)
            .collect()
    }

    /// More drives are gone than the redundancy covers; I/O is suspended.
    pub fn is_offline(&self) -> bool {
        self.offline_bays().len() > self.redundancy as usize
    }

    /// Undetected corrupt blocks across all drives. The UI may show this in
    /// the Lab only: a real pool cannot know it before a scrub.
    pub fn latent_rot_blocks(&self) -> u32 {
        self.bays
            .iter()
            .filter_map(|bay| bay.drive.as_ref())
            .map(|d| d.latent_rot_blocks)
            .sum()
    }

    pub fn is_busy(&self) -> bool {
        self.scrub.is_some()
            || self.relayout.is_some()
            || self
                .bays
                .iter()
                .any(|bay| matches!(bay.state, BayState::Rebuilding { .. }))
    }

    pub fn bay_led(&self, bay: usize) -> Led {
        let Some(bay) = self.bays.get(bay) else {
            return Led::solid(LedColor::Off);
        };
        match bay.state {
            BayState::Empty => {
                // An empty bay asks for a drive as the pool fills up.
                let first_empty = self.bays.iter().find(|b| b.state == BayState::Empty);
                let is_first = first_empty.is_some_and(|b| b.index == bay.index);
                let fill = self.used_fraction();
                if is_first && !self.mode.is_read_only() && fill >= 0.95 {
                    Led::solid(LedColor::Red)
                } else if is_first && !self.mode.is_read_only() && fill >= 0.85 {
                    Led::solid(LedColor::Amber)
                } else {
                    Led::solid(LedColor::Off)
                }
            }
            BayState::Healthy => Led {
                color: LedColor::Green,
                blink: false,
                alternate: LedColor::Off,
                activity: bay.active && !self.is_offline(),
            },
            BayState::Warning => Led::solid(LedColor::Amber),
            BayState::Rebuilding { .. } => Led {
                color: LedColor::Amber,
                blink: true,
                alternate: LedColor::Green,
                activity: false,
            },
            BayState::Failed => Led {
                color: LedColor::Red,
                blink: true,
                alternate: LedColor::Off,
                activity: false,
            },
            BayState::Missing => Led::solid(LedColor::Red),
        }
    }

    pub fn power_led(&self) -> Led {
        if self.is_offline() {
            Led {
                color: LedColor::Amber,
                blink: true,
                alternate: LedColor::Off,
                activity: false,
            }
        } else {
            Led::solid(LedColor::Green)
        }
    }

    /// Survivability with the current what-if selection applied.
    pub fn survivability(&self) -> Survivability {
        self.survivability_with(&self.what_if)
    }

    /// Survivability if `simulated` bays failed on top of what is already offline.
    pub fn survivability_with(&self, simulated: &BTreeSet<usize>) -> Survivability {
        let mut failed: BTreeSet<usize> = self.offline_bays().into_iter().collect();
        let really_failed = failed.len();
        for &bay in simulated {
            if self.bays.get(bay).is_some_and(Bay::is_member) {
                failed.insert(bay);
            }
        }
        let tolerance = self.redundancy;
        let headroom = tolerance as i32 - failed.len() as i32;
        let survives = headroom >= 0;
        let survivor_sizes: Vec<u64> = self
            .bays
            .iter()
            .filter(|bay| bay.is_member() && !failed.contains(&bay.index))
            .map(Bay::size_gb)
            .collect();
        let after = tier_layout(&survivor_sizes, tolerance);
        let verdict = if !survives {
            Verdict::DataLoss
        } else if failed.is_empty() {
            Verdict::FullyProtected
        } else if headroom == 0 {
            Verdict::NoHeadroom
        } else {
            Verdict::Degraded
        };
        Survivability {
            simulated: failed.len() - really_failed,
            failed_bays: failed.into_iter().collect(),
            tolerance,
            survives,
            headroom,
            usable_after_gb: after.usable_gb,
            can_self_heal: survives && after.supported && self.used_gb <= after.usable_gb,
            verdict,
        }
    }

    pub fn stripe_health(&self) -> StripeHealth {
        // One stripe row per 64 MiB of logical data keeps the numbers readable.
        let total = self.used_gb * 16;
        let offline = self.offline_bays();
        if total == 0 || offline.is_empty() {
            return StripeHealth {
                total,
                healthy: total,
                degraded: 0,
                rebuilding: 0,
                unreadable: 0,
            };
        }
        if self.is_offline() {
            return StripeHealth {
                total,
                healthy: 0,
                degraded: 0,
                rebuilding: 0,
                unreadable: total,
            };
        }
        // A stripe is affected when it has a chunk on an offline drive. Small
        // drives only reach the lowest tiers, so weight by size.
        let largest = self.member_sizes_gb().into_iter().max().unwrap_or(1).max(1);
        let mut degraded: u64 = 0;
        let mut rebuilding: u64 = 0;
        for &ix in &offline {
            let bay = &self.bays[ix];
            let share = total * bay.size_gb() / largest;
            match bay.state {
                BayState::Rebuilding { percent, .. } => {
                    rebuilding = rebuilding.max(share * (100 - percent as u64) / 100);
                }
                _ => degraded = degraded.max(share),
            }
        }
        let degraded = degraded.min(total);
        let rebuilding = rebuilding.min(total - degraded);
        StripeHealth {
            total,
            healthy: total - degraded - rebuilding,
            degraded,
            rebuilding,
            unreadable: 0,
        }
    }

    pub fn metadata_stats(&self) -> MetadataStats {
        match self.mode {
            PoolMode::Obr1Compatible => {
                // ~5 bytes of JSON per GB mapped: a 64 KiB slot fills up fast.
                let json_bytes = (2_400 + self.used_gb * 5).min(65_512) as u32;
                MetadataStats::JsonSuperblock {
                    generation: self.generation,
                    json_bytes,
                    slot_limit_bytes: 65_512,
                    active_slot: if self.generation.is_multiple_of(2) {
                        'A'
                    } else {
                        'B'
                    },
                }
            }
            PoolMode::Obr2Native => {
                let nodes = (64 + self.used_gb / 12) as u32;
                let depth = match nodes {
                    0..=256 => 2,
                    257..=4096 => 3,
                    _ => 4,
                };
                MetadataStats::BTree {
                    generation: self.generation,
                    depth,
                    nodes,
                    zlib_ratio_percent: 31,
                }
            }
            PoolMode::LegacyReadOnly => MetadataStats::LegacyTables {
                active_zones: (self.used_gb / 3) as u32,
                lun_count: 1,
            },
        }
    }

    pub fn health(&self) -> HealthSummary {
        let t = self.redundancy;
        let offline = self.offline_bays();
        let real = self.survivability_with(&BTreeSet::new());

        if self.mode.is_read_only() {
            let degraded = if offline.is_empty() {
                "All member disks are present.".to_string()
            } else {
                format!(
                    "{} absent; reads are reconstructed.",
                    count(offline.len(), "member disk")
                )
            };
            return HealthSummary {
                level: HealthLevel::ReadOnly,
                headline: "Read-only recovery pack.".to_string(),
                detail: format!("{degraded} Nothing on these disks can be changed from here."),
                next_label: "Browse & recover files".to_string(),
                next_reason: format!(
                    "{} of {} data is readable on the dead chassis' disks.",
                    format_gb(self.used_gb),
                    self.filesystem
                ),
                next: NextStep::OpenRecoveryBrowser,
            };
        }

        if self.is_offline() {
            let reinsertable = self.bays.iter().find(|bay| {
                bay.state == BayState::Missing && bay.drive.as_ref().is_some_and(|d| !d.dead)
            });
            let (next_label, next) = match reinsertable {
                Some(bay) => (
                    format!("Reinsert the drive in bay {}", bay.index),
                    NextStep::Run(Action::ReinsertBay(bay.index)),
                ),
                None => {
                    let bay = offline[0];
                    let size_gb = self.bays[bay].size_gb();
                    (
                        format!("Replace the drive in bay {bay}"),
                        NextStep::Run(Action::ReplaceDrive { bay, size_gb }),
                    )
                }
            };
            return HealthSummary {
                level: HealthLevel::Offline,
                headline: "Offline. Too many drives are gone.".to_string(),
                detail: format!(
                    "{} drives are out and {} covers {}. I/O is suspended until drives return.",
                    offline.len(),
                    redundancy_name(t),
                    t
                ),
                next_label,
                next_reason: "Bringing a pulled drive back is the only safe move.".to_string(),
                next,
            };
        }

        if let Some(&bay) = offline.first() {
            let state = self.bays[bay].state;
            let headroom = real.headroom;
            let level = if headroom == 0 {
                HealthLevel::Critical
            } else {
                HealthLevel::Warning
            };
            let headline = if headroom == 0 {
                "Degraded. One more failure loses data.".to_string()
            } else {
                format!(
                    "Degraded. Still survives {headroom} more failure{}.",
                    if headroom == 1 { "" } else { "s" }
                )
            };
            let (next_label, next_reason, next) = match state {
                BayState::Missing if self.bays[bay].drive.as_ref().is_some_and(|d| !d.dead) => (
                    format!("Reinsert the drive in bay {bay}"),
                    "The pulled drive only needs a short resync.".to_string(),
                    NextStep::Run(Action::ReinsertBay(bay)),
                ),
                BayState::Missing | BayState::Failed => (
                    format!("Replace the drive in bay {bay}"),
                    "The old drive is dead; a new one rebuilds from parity.".to_string(),
                    NextStep::Run(Action::ReplaceDrive {
                        bay,
                        size_gb: self.bays[bay].size_gb(),
                    }),
                ),
                _ => (
                    "Nothing to do. Rebuild is running".to_string(),
                    format!("Bay {bay}: {}.", self.bays[bay].state_label()),
                    NextStep::Nothing,
                ),
            };
            return HealthSummary {
                level,
                headline,
                detail: format!(
                    "{} of {} member drives are out. {} (t={t}) is carrying the pool.",
                    offline.len(),
                    self.member_bays().len(),
                    redundancy_name(t)
                ),
                next_label,
                next_reason,
                next,
            };
        }

        let protected = format!(
            "Protected against any {t} drive failure{}.",
            if t == 1 { "" } else { "s" }
        );

        if let Some(relayout) = self.relayout {
            return HealthSummary {
                level: HealthLevel::Working,
                headline: protected,
                detail: format!(
                    "Relayout {} to {} is {}% staged. The old layout stays live until it publishes.",
                    redundancy_name(relayout.from),
                    redundancy_name(relayout.to),
                    relayout.percent
                ),
                next_label: "Nothing to do. Relayout is running".to_string(),
                next_reason: "It publishes in one generation when staging completes.".to_string(),
                next: NextStep::Nothing,
            };
        }

        if let Some(scrub) = self.scrub {
            return HealthSummary {
                level: HealthLevel::Working,
                headline: protected,
                detail: format!(
                    "Scrub {}% done: {} bad block{} found, {} healed.",
                    scrub.percent,
                    scrub.found,
                    if scrub.found == 1 { "" } else { "s" },
                    scrub.healed
                ),
                next_label: "Nothing to do. Scrub is running".to_string(),
                next_reason: "Every block is being read back against its CRC32C.".to_string(),
                next: NextStep::Nothing,
            };
        }

        let fill = self.used_fraction();
        let empty = self.bays.iter().find(|bay| bay.state == BayState::Empty);
        if fill >= 0.85 {
            let (next_label, next) = match empty {
                Some(bay) => (
                    format!("Add a drive to bay {}", bay.index),
                    NextStep::Run(Action::AddDrive {
                        bay: Some(bay.index),
                        size_gb: 8000,
                    }),
                ),
                None if self.pending_trim_gb > 0 => (
                    format!("Run TRIM to hand back {}", format_gb(self.pending_trim_gb)),
                    NextStep::Run(Action::Trim),
                ),
                None => (
                    "Swap a small drive for a larger one".to_string(),
                    NextStep::Nothing,
                ),
            };
            return HealthSummary {
                level: HealthLevel::Warning,
                headline: format!("{protected} Running out of room."),
                detail: format!(
                    "{} of {} used ({:.0}%).",
                    format_gb(self.used_gb),
                    format_gb(self.usable_gb()),
                    fill * 100.0
                ),
                next_label,
                next_reason: "Above 85% the pool has little space left to restripe into."
                    .to_string(),
                next,
            };
        }

        if let Some(bay) = self.bays.iter().find(|bay| bay.state == BayState::Warning) {
            return HealthSummary {
                level: HealthLevel::Warning,
                headline: format!("{protected} One drive is wearing out."),
                detail: format!(
                    "Bay {} has needed {} repairs. It still counts towards redundancy.",
                    bay.index,
                    bay.drive.as_ref().map_or(0, |d| d.healed_blocks)
                ),
                next_label: format!("Replace the drive in bay {}", bay.index),
                next_reason: "Swapping it now is cheaper than a rebuild after it dies.".to_string(),
                next: NextStep::Run(Action::ReplaceDrive {
                    bay: bay.index,
                    size_gb: bay.size_gb(),
                }),
            };
        }

        if self.days_since_scrub >= 14 {
            return HealthSummary {
                level: HealthLevel::Good,
                headline: protected,
                detail: format!(
                    "All {} drives healthy. Last scrub was {} days ago.",
                    self.member_bays().len(),
                    self.days_since_scrub
                ),
                next_label: "Run a scrub".to_string(),
                next_reason: "Silent bit-rot only shows up when every block is read back."
                    .to_string(),
                next: NextStep::Run(Action::StartScrub),
            };
        }

        HealthSummary {
            level: HealthLevel::Good,
            headline: protected,
            detail: format!(
                "All {} drives healthy. {} free of {}.",
                self.member_bays().len(),
                format_gb(self.free_gb()),
                format_gb(self.usable_gb())
            ),
            next_label: "Nothing to do".to_string(),
            next_reason: "Scrubbed recently, space to spare, full redundancy.".to_string(),
            next: NextStep::Nothing,
        }
    }
}

// ---------------------------------------------------------------------------
// Whole-prototype state
// ---------------------------------------------------------------------------

/// Everything the three variants render. One instance, in memory, never saved.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct OpenDroboPrototypeState {
    pub pools: Vec<Pool>,
    pub selected: usize,
    /// Seconds since midnight on the mock clock.
    pub clock_secs: u32,
    pub ticks: u64,
    rng: u64,
    next_serial: u32,
}

impl Default for OpenDroboPrototypeState {
    fn default() -> Self {
        Self::demo()
    }
}

impl OpenDroboPrototypeState {
    pub fn pool(&self) -> &Pool {
        &self.pools[self.selected]
    }

    fn pool_mut(&mut self) -> &mut Pool {
        &mut self.pools[self.selected]
    }

    pub fn clock(&self) -> String {
        format_clock(self.clock_secs)
    }

    /// Run an action against the selected pool and log what happened.
    ///
    /// Returns a one-line summary on success. Refusals are logged too, so the
    /// event stream shows every attempt, including guarded ones.
    pub fn apply(&mut self, action: Action) -> Result<String, ActionError> {
        if let Action::SelectPool(ix) = action {
            if ix >= self.pools.len() {
                return Err(ActionError::NoSuchPool(ix));
            }
            self.selected = ix;
            return Ok(format!("Switched to {}", self.pools[ix].name));
        }

        let result = self.apply_to_selected(&action);
        let (level, tag, message) = match &result {
            Ok(message) => (ok_level(&action), tag_for(&action), message.clone()),
            Err(ActionError::LegacyReadOnly { .. }) => (
                EventLevel::Guard,
                "GUARD",
                format!("BLOCKED: {}", result.as_ref().unwrap_err()),
            ),
            Err(err) => (
                EventLevel::Warn,
                tag_for(&action),
                format!("Refused: {err}"),
            ),
        };
        self.log(level, tag, message);
        result
    }

    fn apply_to_selected(&mut self, action: &Action) -> Result<String, ActionError> {
        // The Legacy Read-Only guard sits in front of every write path.
        if self.pool().mode.is_read_only() && action.writes_to_pack() {
            return Err(ActionError::LegacyReadOnly {
                action: action.name(),
            });
        }

        match action.clone() {
            Action::SelectPool(_) => unreachable!("handled by apply"),
            Action::PullBay(bay) => {
                let pool = self.pool_mut();
                let slot = pool.bays.get_mut(bay).ok_or(ActionError::NoSuchBay(bay))?;
                match slot.state {
                    BayState::Empty => Err(ActionError::BayEmpty(bay)),
                    BayState::Missing => Err(ActionError::BayEmpty(bay)),
                    _ => {
                        slot.state = BayState::Missing;
                        slot.active = false;
                        pool.what_if.remove(&bay);
                        let left = pool.redundancy as i32 - pool.offline_bays().len() as i32;
                        Ok(match left {
                            ..0 => format!(
                                "Bay {bay} pulled. Pool OFFLINE: more drives out than t={}",
                                pool.redundancy
                            ),
                            0 => format!("Bay {bay} pulled. Degraded: the next failure loses data"),
                            1 => format!("Bay {bay} pulled. Degraded: survives 1 more failure"),
                            _ => {
                                format!("Bay {bay} pulled. Degraded: survives {left} more failures")
                            }
                        })
                    }
                }
            }
            Action::ReinsertBay(bay) => {
                let pool = self.pool_mut();
                let slot = pool.bays.get_mut(bay).ok_or(ActionError::NoSuchBay(bay))?;
                if slot.state != BayState::Missing {
                    return Err(ActionError::BayNotMissing(bay));
                }
                if slot.drive.as_ref().is_none_or(|drive| drive.dead) {
                    return Err(ActionError::DriveDead(bay));
                }
                slot.state = BayState::Rebuilding {
                    percent: 0,
                    kind: RebuildKind::Resync,
                };
                Ok(format!("Bay {bay} reinserted. Resync started"))
            }
            Action::FailBay(bay) => {
                let pool = self.pool_mut();
                let slot = pool.bays.get_mut(bay).ok_or(ActionError::NoSuchBay(bay))?;
                match slot.state {
                    BayState::Empty | BayState::Missing => Err(ActionError::BayEmpty(bay)),
                    _ => {
                        slot.state = BayState::Failed;
                        slot.active = false;
                        if let Some(drive) = slot.drive.as_mut() {
                            drive.dead = true;
                        }
                        pool.what_if.remove(&bay);
                        Ok(format!(
                            "Bay {bay}: drive stopped responding (simulated hard failure)"
                        ))
                    }
                }
            }
            Action::ReplaceDrive { bay, size_gb } => {
                let serial = self.fresh_serial();
                let pool = self.pool_mut();
                let slot = pool.bays.get_mut(bay).ok_or(ActionError::NoSuchBay(bay))?;
                if !matches!(
                    slot.state,
                    BayState::Failed | BayState::Missing | BayState::Warning
                ) {
                    return Err(ActionError::BayNotReplaceable(bay));
                }
                slot.drive = Some(new_drive(size_gb, serial));
                slot.state = BayState::Rebuilding {
                    percent: 0,
                    kind: RebuildKind::Resync,
                };
                Ok(format!(
                    "Bay {bay}: new {} drive. Rebuild from parity started",
                    format_gb(size_gb)
                ))
            }
            Action::AddDrive { bay, size_gb } => {
                if self.pool().is_offline() {
                    return Err(ActionError::PoolOffline);
                }
                let serial = self.fresh_serial();
                let pool = self.pool_mut();
                let bay = match bay {
                    Some(bay) => bay,
                    None => pool
                        .bays
                        .iter()
                        .find(|slot| slot.state == BayState::Empty)
                        .map(|slot| slot.index)
                        .ok_or(ActionError::NoEmptyBay)?,
                };
                let before = pool.usable_gb();
                let slot = pool.bays.get_mut(bay).ok_or(ActionError::NoSuchBay(bay))?;
                if slot.state != BayState::Empty {
                    return Err(ActionError::BayOccupied(bay));
                }
                slot.drive = Some(new_drive(size_gb, serial));
                slot.state = BayState::Rebuilding {
                    percent: 0,
                    kind: RebuildKind::Expand,
                };
                let after = pool.usable_gb();
                Ok(format!(
                    "Bay {bay}: {} drive added. Usable {} -> {}",
                    format_gb(size_gb),
                    format_gb(before),
                    format_gb(after)
                ))
            }
            Action::InjectBitRot { bay, blocks } => {
                let pick = self.next_random();
                let pool = self.pool_mut();
                let online: Vec<usize> = pool
                    .bays
                    .iter()
                    .filter(|slot| slot.is_online())
                    .map(|slot| slot.index)
                    .collect();
                let bay = match bay {
                    Some(bay) => bay,
                    None if online.is_empty() => return Err(ActionError::NoOnlineDrive),
                    None => online[(pick % online.len() as u64) as usize],
                };
                let slot = pool.bays.get_mut(bay).ok_or(ActionError::NoSuchBay(bay))?;
                let drive = match slot.state {
                    BayState::Empty | BayState::Missing | BayState::Failed => {
                        return Err(ActionError::BayEmpty(bay));
                    }
                    _ => slot.drive.as_mut().ok_or(ActionError::BayEmpty(bay))?,
                };
                drive.latent_rot_blocks += blocks;
                pool.counters.rot_injected += blocks;
                Ok(format!(
                    "Flipped bits in {} on bay {bay}. Silent until a scrub or a read",
                    count(blocks as usize, "block")
                ))
            }
            Action::StartScrub => {
                let pool = self.pool_mut();
                if pool.is_offline() {
                    return Err(ActionError::PoolOffline);
                }
                if pool.scrub.is_some() {
                    return Err(ActionError::Busy("a scrub"));
                }
                pool.scrub = Some(Scrub {
                    percent: 0,
                    found: 0,
                    healed: 0,
                    unrecoverable: 0,
                });
                Ok("Scrub started: reading every block back against its CRC32C".to_string())
            }
            Action::SetRedundancy(t) => {
                let pool = self.pool_mut();
                let max = pool.mode.max_redundancy();
                if t == 0 || t > max {
                    return Err(ActionError::UnsupportedRedundancy { requested: t, max });
                }
                if pool.is_offline() {
                    return Err(ActionError::PoolOffline);
                }
                if pool.relayout.is_some() {
                    return Err(ActionError::Busy("a relayout"));
                }
                if t == pool.redundancy {
                    return Err(ActionError::AlreadyAtRedundancy(t));
                }
                let target = pool.layout_at(t);
                if !target.supported {
                    return Err(ActionError::NotEnoughDrives {
                        requested: t,
                        have: pool.member_bays().len(),
                    });
                }
                if pool.used_gb > target.usable_gb {
                    return Err(ActionError::InsufficientStagingSpace {
                        used_gb: pool.used_gb,
                        usable_gb: target.usable_gb,
                        requested: t,
                    });
                }
                let from = pool.redundancy;
                pool.relayout = Some(Relayout {
                    from,
                    to: t,
                    percent: 0,
                });
                Ok(format!(
                    "Relayout {} -> {} staging in free space. Usable {} -> {}",
                    redundancy_name(from),
                    redundancy_name(t),
                    format_gb(pool.usable_gb()),
                    format_gb(target.usable_gb)
                ))
            }
            Action::Trim => {
                let pool = self.pool_mut();
                if pool.is_offline() {
                    return Err(ActionError::PoolOffline);
                }
                let reclaimed = pool.pending_trim_gb.min(pool.used_gb);
                if reclaimed == 0 {
                    return Ok("TRIM: nothing to reclaim".to_string());
                }
                pool.used_gb -= reclaimed;
                pool.pending_trim_gb = 0;
                pool.counters.trim_reclaimed_gb += reclaimed;
                pool.generation += 1;
                Ok(format!(
                    "TRIM / DISCARD handed back {}",
                    format_gb(reclaimed)
                ))
            }
            Action::ToggleWhatIf(bay) => {
                let pool = self.pool_mut();
                let slot = pool.bays.get(bay).ok_or(ActionError::NoSuchBay(bay))?;
                if !slot.is_member() {
                    return Err(ActionError::BayEmpty(bay));
                }
                if !pool.what_if.remove(&bay) {
                    pool.what_if.insert(bay);
                }
                let outcome = pool.survivability();
                Ok(format!(
                    "What-if: {} down -> {}",
                    count(outcome.failed_bays.len(), "drive"),
                    if outcome.survives {
                        "survives"
                    } else {
                        "DATA LOSS"
                    }
                ))
            }
            Action::ClearWhatIf => {
                self.pool_mut().what_if.clear();
                Ok("What-if cleared".to_string())
            }
            Action::VerifySha256(path) => {
                let pool = self.pool_mut();
                let volume = pool
                    .recovery
                    .as_mut()
                    .ok_or(ActionError::NotARecoveryPack)?;
                let node = volume
                    .find(&path)
                    .ok_or_else(|| ActionError::NoSuchPath(path.clone()))?;
                if node.is_dir {
                    return Err(ActionError::NotAFile(path));
                }
                let size = node.size_bytes;
                volume.verified.insert(path.clone());
                Ok(format!(
                    "SHA-256 {path} ({}): {}",
                    format_bytes(size),
                    &mock_sha256(&path)[..16]
                ))
            }
            Action::RecoverPath(path) => {
                let pool = self.pool_mut();
                let volume = pool
                    .recovery
                    .as_mut()
                    .ok_or(ActionError::NotARecoveryPack)?;
                let node = volume
                    .find(&path)
                    .ok_or_else(|| ActionError::NoSuchPath(path.clone()))?;
                let (files, bytes) = (node.file_count(), node.total_bytes());
                volume.recovered.insert(path.clone());
                Ok(format!(
                    "Recovered {path}: {}, {} (mock: nothing was written)",
                    count(files, "file"),
                    format_bytes(bytes)
                ))
            }
        }
    }

    /// Advance the mock by one step: clock, rebuilds, scrubs, relayouts, I/O.
    pub fn tick(&mut self) {
        self.ticks += 1;
        self.clock_secs = (self.clock_secs + 1) % 86_400;
        let time = self.clock();
        let ticks = self.ticks;
        let mut rng = self.rng;

        for pool in &mut self.pools {
            let mut log: Vec<(EventLevel, &'static str, String)> = Vec::new();

            // Rebuilds and expansions. A returning drive resyncs even while the
            // pool is offline, which is how the pool comes back.
            for slot in &mut pool.bays {
                if let BayState::Rebuilding { percent, kind } = slot.state {
                    let step = if kind == RebuildKind::Expand { 10 } else { 4 };
                    let percent = (percent + step).min(100);
                    if percent == 100 {
                        slot.state = BayState::Healthy;
                        log.push((
                            EventLevel::Ok,
                            "BAY",
                            match kind {
                                RebuildKind::Resync => {
                                    format!(
                                        "Bay {} rebuilt. Redundancy restored on this drive",
                                        slot.index
                                    )
                                }
                                RebuildKind::Expand => {
                                    format!("Bay {} joined the pool", slot.index)
                                }
                            },
                        ));
                    } else {
                        slot.state = BayState::Rebuilding { percent, kind };
                    }
                }
            }

            // Scrub: find latent rot in proportion to progress and heal what parity allows.
            if let Some(mut scrub) = pool.scrub {
                let step: u8 = 10;
                let done_before = scrub.percent;
                scrub.percent = (scrub.percent + step).min(100);
                let remaining_steps = ((100 - done_before) / step).max(1) as u32;
                // A bad block heals when its stripe still has a spare parity column.
                let can_heal = (pool.offline_bays().len() as u8) < pool.redundancy;
                for slot in &mut pool.bays {
                    if !slot.is_online() {
                        continue;
                    }
                    let Some(drive) = slot.drive.as_mut() else {
                        continue;
                    };
                    let found = drive.latent_rot_blocks.div_ceil(remaining_steps);
                    if found == 0 {
                        continue;
                    }
                    drive.latent_rot_blocks -= found;
                    scrub.found += found;
                    pool.counters.rot_detected += found;
                    if can_heal {
                        drive.healed_blocks += found;
                        scrub.healed += found;
                        pool.counters.rot_healed += found;
                        log.push((
                            EventLevel::Ok,
                            "SCRUB",
                            format!(
                                "CRC32C mismatch in {} on bay {}: rewritten from parity",
                                count(found as usize, "block"),
                                slot.index
                            ),
                        ));
                        if drive.healed_blocks >= WARNING_HEALED_BLOCKS
                            && slot.state == BayState::Healthy
                        {
                            slot.state = BayState::Warning;
                            log.push((
                                EventLevel::Warn,
                                "BAY",
                                format!(
                                    "Bay {} has needed {} repairs: flagged as wearing out",
                                    slot.index, drive.healed_blocks
                                ),
                            ));
                        }
                    } else {
                        scrub.unrecoverable += found;
                        pool.counters.rot_unrecoverable += found;
                        log.push((
                            EventLevel::Error,
                            "SCRUB",
                            format!(
                                "{} on bay {} and no spare parity left: NOT healed",
                                count(found as usize, "corrupt block"),
                                slot.index
                            ),
                        ));
                    }
                }
                if scrub.percent == 100 {
                    pool.scrub = None;
                    pool.counters.scrubs_completed += 1;
                    pool.days_since_scrub = 0;
                    log.push((
                        if scrub.unrecoverable > 0 {
                            EventLevel::Error
                        } else {
                            EventLevel::Ok
                        },
                        "SCRUB",
                        format!(
                            "Scrub complete: {} found, {} healed, {} unrecoverable",
                            scrub.found, scrub.healed, scrub.unrecoverable
                        ),
                    ));
                } else {
                    pool.scrub = Some(scrub);
                }
            }

            // Relayout: stage, then publish map and redundancy in one generation.
            if let Some(mut relayout) = pool.relayout {
                relayout.percent = (relayout.percent + 8).min(100);
                if relayout.percent == 100 {
                    pool.redundancy = relayout.to;
                    pool.relayout = None;
                    pool.generation += 1;
                    log.push((
                        EventLevel::Ok,
                        "RELAYOUT",
                        format!(
                            "Published generation {}: pool is now {} (t={})",
                            pool.generation,
                            redundancy_name(relayout.to),
                            relayout.to
                        ),
                    ));
                } else {
                    pool.relayout = Some(relayout);
                }
            }

            // Activity lights and throughput.
            let offline = pool.is_offline();
            let busy = pool.is_busy();
            for slot in &mut pool.bays {
                let roll = splitmix(&mut rng) % 100;
                let chance = if pool.mode.is_read_only() {
                    18
                } else if busy {
                    80
                } else {
                    45
                };
                slot.active = !offline && slot.is_online() && roll < chance;
            }
            let (read_base, write_base, iops_base) = match pool.mode {
                PoolMode::Obr2Native => (1_840, 1_420, 46_000),
                PoolMode::Obr1Compatible => (96, 58, 1_150),
                PoolMode::LegacyReadOnly => (132, 0, 890),
            };
            let jitter = |rng: &mut u64, base: u32| -> u32 {
                if base == 0 {
                    return 0;
                }
                let spread = (base / 8).max(1) as u64;
                base - (base / 16) + (splitmix(rng) % spread) as u32
            };
            pool.telemetry = if offline {
                Telemetry {
                    read_mbps: 0,
                    write_mbps: 0,
                    iops: 0,
                    commit_ms: 0,
                }
            } else {
                let slowdown = if busy { 2 } else { 1 };
                Telemetry {
                    read_mbps: jitter(&mut rng, read_base) / slowdown,
                    write_mbps: jitter(&mut rng, write_base) / slowdown,
                    iops: jitter(&mut rng, iops_base) / slowdown,
                    commit_ms: match pool.mode {
                        PoolMode::Obr2Native => 2 + (splitmix(&mut rng) % 3) as u32,
                        PoolMode::Obr1Compatible => 38 + (splitmix(&mut rng) % 20) as u32,
                        PoolMode::LegacyReadOnly => 0,
                    },
                }
            };

            // Writers commit a new generation now and then; deletes pile up for TRIM.
            if !offline && !pool.mode.is_read_only() {
                if ticks.is_multiple_of(4) {
                    pool.generation += 1;
                }
                if ticks.is_multiple_of(12) && pool.pending_trim_gb + 6 <= pool.used_gb {
                    pool.pending_trim_gb += 6;
                }
            }

            for (level, tag, message) in log {
                push_event(pool, &time, level, tag, message);
            }
        }

        self.rng = rng;
    }

    /// Tick until no scrub, relayout or rebuild is left running (bounded).
    pub fn run_until_idle(&mut self) {
        for _ in 0..200 {
            if !self.pools.iter().any(Pool::is_busy) {
                break;
            }
            self.tick();
        }
    }

    fn log(&mut self, level: EventLevel, tag: &'static str, message: String) {
        let time = self.clock();
        push_event(self.pool_mut(), &time, level, tag, message);
    }

    fn next_random(&mut self) -> u64 {
        splitmix(&mut self.rng)
    }

    fn fresh_serial(&mut self) -> String {
        self.next_serial += 1;
        format!("MOCK-{:04}", self.next_serial)
    }
}

fn push_event(pool: &mut Pool, time: &str, level: EventLevel, tag: &'static str, message: String) {
    pool.events.push(Event {
        time: time.to_string(),
        level,
        tag,
        message,
    });
    if pool.events.len() > MAX_EVENTS {
        let overflow = pool.events.len() - MAX_EVENTS;
        pool.events.drain(..overflow);
    }
}

fn format_clock(secs: u32) -> String {
    format!("{:02}:{:02}:{:02}", secs / 3600, secs / 60 % 60, secs % 60)
}

fn tag_for(action: &Action) -> &'static str {
    match action {
        Action::SelectPool(_) => "POOL",
        Action::PullBay(_)
        | Action::ReinsertBay(_)
        | Action::FailBay(_)
        | Action::ReplaceDrive { .. }
        | Action::AddDrive { .. } => "BAY",
        Action::InjectBitRot { .. } => "ROT",
        Action::StartScrub => "SCRUB",
        Action::SetRedundancy(_) => "RELAYOUT",
        Action::Trim => "TRIM",
        Action::ToggleWhatIf(_) | Action::ClearWhatIf => "WHATIF",
        Action::VerifySha256(_) | Action::RecoverPath(_) => "RECOVERY",
    }
}

fn ok_level(action: &Action) -> EventLevel {
    match action {
        Action::PullBay(_) | Action::FailBay(_) | Action::InjectBitRot { .. } => EventLevel::Warn,
        Action::VerifySha256(_) | Action::RecoverPath(_) | Action::Trim => EventLevel::Ok,
        _ => EventLevel::Info,
    }
}

fn new_drive(size_gb: u64, serial: String) -> Drive {
    Drive {
        size_gb,
        product: product_for(size_gb),
        serial,
        latent_rot_blocks: 0,
        healed_blocks: 0,
        dead: false,
    }
}

fn product_for(size_gb: u64) -> &'static str {
    match size_gb {
        0..=2000 => "WD Red WD20EFRX",
        2001..=4000 => "WD Red WD40EFRX",
        4001..=6000 => "Seagate IronWolf ST6000VN",
        6001..=8000 => "Seagate IronWolf ST8000VN",
        8001..=12000 => "WD Red Plus WD120EFBX",
        12001..=16000 => "Seagate Exos X16",
        _ => "Seagate Exos X18",
    }
}

// ---------------------------------------------------------------------------
// Command bar grammar (Variant B)
// ---------------------------------------------------------------------------

/// One line of help per command the command bar understands.
pub const COMMAND_HELP: &[(&str, &str)] = &[
    ("scrub", "read every block back, heal from parity"),
    ("rot [bay] [blocks]", "inject silent bit-rot"),
    ("pull <bay>", "pull a drive"),
    ("insert <bay>", "reinsert a pulled drive"),
    ("fail <bay>", "simulate a hard drive failure"),
    ("replace <bay> [tb]", "swap a failed or missing drive"),
    ("add [tb] [bay]", "add a drive to an empty bay"),
    ("t <1-4> | sdr ddr tdr qdr", "live relayout"),
    ("trim", "hand deleted space back"),
    ("whatif <bay> | whatif clear", "simulate failures"),
    ("pool <n>", "switch pool"),
];

/// Parse a command-bar line such as `pull 2`, `t 3`, `add 8` or `rot 1 4`.
pub fn parse_command(line: &str) -> Result<Action, String> {
    let lower = line.trim().to_lowercase();
    let mut words = lower.split_whitespace();
    let Some(verb) = words.next() else {
        return Err("type a command, e.g. scrub".to_string());
    };
    let args: Vec<&str> = words.collect();
    let number = |ix: usize, what: &str| -> Result<u64, String> {
        let raw = args
            .get(ix)
            .ok_or_else(|| format!("{verb}: missing {what}"))?;
        raw.trim_end_matches("tb")
            .parse::<u64>()
            .map_err(|_| format!("{verb}: \"{raw}\" is not a number"))
    };
    let bay = |ix: usize| number(ix, "bay number").map(|n| n as usize);

    match verb {
        "scrub" | "heal" => Ok(Action::StartScrub),
        "trim" | "discard" => Ok(Action::Trim),
        "pull" => Ok(Action::PullBay(bay(0)?)),
        "insert" | "reinsert" => Ok(Action::ReinsertBay(bay(0)?)),
        "fail" => Ok(Action::FailBay(bay(0)?)),
        "replace" => Ok(Action::ReplaceDrive {
            bay: bay(0)?,
            size_gb: if args.len() > 1 {
                number(1, "size in TB")? * 1000
            } else {
                8000
            },
        }),
        "add" => Ok(Action::AddDrive {
            size_gb: if args.is_empty() {
                8000
            } else {
                number(0, "size in TB")? * 1000
            },
            bay: if args.len() > 1 { Some(bay(1)?) } else { None },
        }),
        "rot" | "bitrot" => Ok(Action::InjectBitRot {
            bay: if args.is_empty() { None } else { Some(bay(0)?) },
            blocks: if args.len() > 1 {
                number(1, "block count")? as u32
            } else {
                3
            },
        }),
        "t" | "relayout" | "redundancy" => Ok(Action::SetRedundancy(number(0, "t (1-4)")? as u8)),
        "sdr" => Ok(Action::SetRedundancy(1)),
        "ddr" => Ok(Action::SetRedundancy(2)),
        "tdr" => Ok(Action::SetRedundancy(3)),
        "qdr" => Ok(Action::SetRedundancy(4)),
        "pool" => Ok(Action::SelectPool(number(0, "pool number")? as usize)),
        "whatif" | "what-if" => match args.first() {
            Some(&"clear") | None => Ok(Action::ClearWhatIf),
            Some(_) => Ok(Action::ToggleWhatIf(bay(0)?)),
        },
        other => Err(format!("unknown command \"{other}\"")),
    }
}

// ---------------------------------------------------------------------------
// Demo data
// ---------------------------------------------------------------------------

fn drive(size_tb: u64, serial: &str) -> Drive {
    new_drive(size_tb * 1000, serial.to_string())
}

fn bays(count: usize, drives: Vec<(BayState, Option<Drive>)>) -> Vec<Bay> {
    let mut out: Vec<Bay> = drives
        .into_iter()
        .enumerate()
        .map(|(index, (state, drive))| Bay {
            index,
            state,
            drive,
            active: false,
        })
        .collect();
    while out.len() < count {
        out.push(Bay {
            index: out.len(),
            state: BayState::Empty,
            drive: None,
            active: false,
        });
    }
    out
}

fn healthy(size_tb: u64, serial: &str) -> (BayState, Option<Drive>) {
    (BayState::Healthy, Some(drive(size_tb, serial)))
}

fn seed_events(time_base: u32, lines: &[(EventLevel, &'static str, &str)]) -> Vec<Event> {
    lines
        .iter()
        .enumerate()
        .map(|(ix, (level, tag, message))| Event {
            time: format_clock(time_base + ix as u32 * 37),
            level: *level,
            tag,
            message: message.to_string(),
        })
        .collect()
}

fn legacy_volume() -> RecoveryVolume {
    use FsNode as N;
    RecoveryVolume {
        fs_kind: "ext4",
        label: "Drobo5N-Shares",
        block_size: 4096,
        root: N::dir(
            "",
            vec![
                N::dir(
                    "Photos",
                    vec![
                        N::dir(
                            "2019-Iceland",
                            vec![
                                N::file("IMG_0412.CR2", 26_412_880),
                                N::file("IMG_0413.CR2", 25_990_112),
                                N::file("IMG_0431.CR2", 27_101_440),
                                N::file("pano-jokulsarlon.tif", 412_665_300),
                            ],
                        ),
                        N::dir(
                            "2021-Family",
                            vec![
                                N::file("birthday-01.jpg", 6_204_118),
                                N::file("birthday-02.jpg", 5_877_902),
                                N::file("album.lrcat", 188_743_680),
                            ],
                        ),
                    ],
                ),
                N::dir(
                    "Projects",
                    vec![
                        N::dir(
                            "client-archive",
                            vec![
                                N::file("2020-contracts.zip", 84_120_332),
                                N::file("brand-assets.psd", 933_004_288),
                            ],
                        ),
                        N::file("ledger-2018-2022.xlsx", 2_310_144),
                        N::file("thesis-final-FINAL.pdf", 14_887_210),
                    ],
                ),
                N::dir(
                    "TimeMachine",
                    vec![
                        N::file("macbook.sparsebundle.tar", 318_442_110_976),
                        N::file("README.txt", 412),
                    ],
                ),
                N::dir(
                    "Video",
                    vec![
                        N::file("wedding-master.mov", 48_201_337_856),
                        N::file("drone-reel.mp4", 3_904_221_184),
                    ],
                ),
                N::file("drobo-share.conf", 1_204),
            ],
        ),
        verified: BTreeSet::from(["/Projects/ledger-2018-2022.xlsx".to_string()]),
        recovered: BTreeSet::new(),
    }
}

impl OpenDroboPrototypeState {
    /// The pre-populated benches every variant starts from.
    pub fn demo() -> Self {
        use EventLevel::*;
        let telemetry = Telemetry {
            read_mbps: 0,
            write_mbps: 0,
            iops: 0,
            commit_ms: 0,
        };

        // 5-bay OBR2 pool with every drive a different size class.
        let mut studio_bays = bays(
            5,
            vec![
                healthy(2, "WD-WCC4M0KJ7P21"),
                healthy(4, "WD-WCC7K4RL09A3"),
                healthy(4, "WD-WCC7K4RL11F8"),
                healthy(8, "ZA1D9Q4X"),
                healthy(12, "8CH3VT2E"),
            ],
        );
        studio_bays[3].drive.as_mut().unwrap().latent_rot_blocks = 3;
        let studio = Pool {
            name: "Studio",
            chassis: Chassis {
                kind: ChassisKind::FiveBay,
                model: "Drobo 5N2",
                pmu: "TI MSP430F2252",
            },
            mode: PoolMode::Obr2Native,
            redundancy: 2,
            bays: studio_bays,
            used_gb: 5_200,
            filesystem: "ext4",
            pending_trim_gb: 310,
            scrub: None,
            relayout: None,
            what_if: BTreeSet::new(),
            counters: Counters {
                scrubs_completed: 11,
                trim_reclaimed_gb: 1_840,
                ..Counters::default()
            },
            generation: 48_211,
            telemetry,
            days_since_scrub: 16,
            recovery: None,
            events: seed_events(
                50_400,
                &[
                    (
                        Info,
                        "POOL",
                        "Opened OBR2 pool \"Studio\": 5 members, DDR (t=2), B-tree depth 3",
                    ),
                    (Info, "META", "ublk queue depth 128 across 4 queues (mock)"),
                    (Ok, "TRIM", "TRIM / DISCARD handed back 120 GB"),
                    (
                        Info,
                        "POOL",
                        "Mixed sizes 2 + 4 + 4 + 8 + 12 TB: 10.0 TB usable, 12.0 TB beyond reach of DDR",
                    ),
                ],
            ),
        };

        // 8-bay OBR2 pool at TDR with a rebuild in flight and one tired drive.
        let mut vault_bays = bays(
            8,
            vec![
                healthy(16, "ZL2A7H9K"),
                healthy(16, "ZL2A7HB2"),
                healthy(12, "8DG1KX4N"),
                healthy(12, "8DG1KX77"),
                healthy(8, "ZA1FW3M0"),
                (
                    BayState::Rebuilding {
                        percent: 20,
                        kind: RebuildKind::Resync,
                    },
                    Some(drive(8, "ZA1FW3PQ")),
                ),
                healthy(8, "ZA1FW41C"),
                healthy(4, "WD-WCC7K0HH52E1"),
            ],
        );
        vault_bays[2].state = BayState::Warning;
        vault_bays[2].drive.as_mut().unwrap().healed_blocks = 23;
        let vault = Pool {
            name: "Vault",
            chassis: Chassis {
                kind: ChassisKind::EightBay,
                model: "Drobo B810n",
                pmu: "TI MSP430F2252",
            },
            mode: PoolMode::Obr2Native,
            redundancy: 3,
            bays: vault_bays,
            used_gb: 27_400,
            filesystem: "XFS",
            pending_trim_gb: 0,
            scrub: None,
            relayout: None,
            what_if: BTreeSet::new(),
            counters: Counters {
                rot_detected: 23,
                rot_healed: 23,
                scrubs_completed: 40,
                trim_reclaimed_gb: 9_120,
                ..Counters::default()
            },
            generation: 912_004,
            telemetry,
            days_since_scrub: 2,
            recovery: None,
            events: seed_events(
                49_800,
                &[
                    (
                        Info,
                        "POOL",
                        "Opened OBR2 pool \"Vault\": 8 members, TDR (t=3), Cauchy RS 5+3",
                    ),
                    (
                        Warn,
                        "BAY",
                        "Bay 2 has needed 23 repairs: flagged as wearing out",
                    ),
                    (
                        Warn,
                        "BAY",
                        "Bay 5 pulled. Degraded: survives 2 more failures",
                    ),
                    (Info, "BAY", "Bay 5 reinserted. Resync started"),
                ],
            ),
        };

        // Dead Drobo 5N: disks cloned to images, opened strictly read-only.
        let ledger = "/Projects/ledger-2018-2022.xlsx";
        let ledger_line = format!("SHA-256 {ledger} (2.3 MB): {}", &mock_sha256(ledger)[..16]);
        let dead = Pool {
            name: "Dead 5N",
            chassis: Chassis {
                kind: ChassisKind::FiveBay,
                model: "Drobo 5N (dead chassis)",
                pmu: "absent (disks only)",
            },
            mode: PoolMode::LegacyReadOnly,
            redundancy: 2,
            bays: bays(
                5,
                vec![
                    healthy(3, "LD0-clone.img"),
                    healthy(3, "LD1-clone.img"),
                    healthy(4, "LD2-clone.img"),
                    healthy(4, "LD3-clone.img"),
                    healthy(6, "LD4-clone.img"),
                ],
            ),
            used_gb: 6_800,
            filesystem: "ext4",
            pending_trim_gb: 0,
            scrub: None,
            relayout: None,
            what_if: BTreeSet::new(),
            counters: Counters::default(),
            generation: 0,
            telemetry,
            days_since_scrub: 0,
            recovery: Some(legacy_volume()),
            events: seed_events(
                51_000,
                &[
                    (
                        Info,
                        "RECOVERY",
                        "Scanned 5 disk images: one Legacy BeyondRAID pack (5 of 5 LDs)",
                    ),
                    (
                        Guard,
                        "GUARD",
                        "Images opened O_RDONLY. Every write path is disabled for this pack",
                    ),
                    (
                        Info,
                        "RECOVERY",
                        "Zone tables parsed: DRStripe5 + DRStripe4, dual redundancy",
                    ),
                    (
                        Info,
                        "RECOVERY",
                        "Found ext4 volume \"Drobo5N-Shares\" (bs=4096)",
                    ),
                    (Ok, "RECOVERY", &ledger_line),
                ],
            ),
        };

        // 4-bay OBR1 pool, nearly full, with an empty bay asking for a drive.
        let gen3 = Pool {
            name: "Gen3",
            chassis: Chassis {
                kind: ChassisKind::FourBay,
                model: "Drobo (Gen3)",
                pmu: "TI MSP430F2252",
            },
            mode: PoolMode::Obr1Compatible,
            redundancy: 1,
            bays: bays(
                4,
                vec![
                    healthy(4, "WD-WCC7K1PA40D2"),
                    healthy(4, "WD-WCC7K1PA44X9"),
                    healthy(6, "ZAD52E8T"),
                ],
            ),
            used_gb: 6_950,
            filesystem: "NTFS",
            pending_trim_gb: 140,
            scrub: None,
            relayout: None,
            what_if: BTreeSet::new(),
            counters: Counters {
                scrubs_completed: 3,
                ..Counters::default()
            },
            generation: 6_118,
            telemetry,
            days_since_scrub: 5,
            recovery: None,
            events: seed_events(
                50_100,
                &[
                    (
                        Info,
                        "POOL",
                        "Opened OBR1 pool \"Gen3\": 3 members, SDR (t=1), XOR 2+1",
                    ),
                    (
                        Info,
                        "META",
                        "Superblock slot A, generation 6118, 37.2 KB of 64 KiB JSON",
                    ),
                    (
                        Warn,
                        "POOL",
                        "87% full: bay 3 light is amber, add a drive soon",
                    ),
                ],
            ),
        };

        // 12-bay rack unit at QDR with one sled pulled.
        let mut rack_bays = bays(
            12,
            vec![
                healthy(18, "ZR5B1A0C"),
                healthy(18, "ZR5B1A2M"),
                healthy(18, "ZR5B1A7T"),
                healthy(16, "ZL2C4K1D"),
                healthy(16, "ZL2C4K3F"),
                healthy(16, "ZL2C4K8J"),
                healthy(12, "8DH7PQ0W"),
                healthy(12, "8DH7PQ2Y"),
                healthy(12, "8DH7PQ51"),
                healthy(12, "8DH7PQ9B"),
                healthy(8, "ZA1HM6R3"),
                healthy(8, "ZA1HM6T8"),
            ],
        );
        rack_bays[9].state = BayState::Missing;
        let rack = Pool {
            name: "Rack",
            chassis: Chassis {
                kind: ChassisKind::TwelveBay,
                model: "Drobo B1200i",
                pmu: "TI MSP430F2252 x2",
            },
            mode: PoolMode::Obr2Native,
            redundancy: 4,
            bays: rack_bays,
            used_gb: 61_300,
            filesystem: "XFS",
            pending_trim_gb: 2_050,
            scrub: None,
            relayout: None,
            what_if: BTreeSet::new(),
            counters: Counters {
                scrubs_completed: 96,
                trim_reclaimed_gb: 31_400,
                ..Counters::default()
            },
            generation: 4_402_917,
            telemetry,
            days_since_scrub: 1,
            recovery: None,
            events: seed_events(
                49_500,
                &[
                    (
                        Info,
                        "POOL",
                        "Opened OBR2 pool \"Rack\": 12 members, QDR (t=4), Cauchy RS 8+4",
                    ),
                    (
                        Warn,
                        "BAY",
                        "Bay 9 pulled. Degraded: survives 3 more failures",
                    ),
                ],
            ),
        };

        let mut state = OpenDroboPrototypeState {
            pools: vec![studio, vault, dead, gen3, rack],
            selected: 0,
            clock_secs: 51_731,
            ticks: 0,
            rng: 0x0D80_B0D8_0B0D_80B0,
            next_serial: 0,
        };
        // One tick fills in telemetry and activity so the first frame is alive.
        state.tick();
        state
    }
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    const MIXED: [u64; 5] = [2000, 4000, 4000, 8000, 12000];

    fn state_on(pool: &str) -> OpenDroboPrototypeState {
        let mut state = OpenDroboPrototypeState::demo();
        let ix = state
            .pools
            .iter()
            .position(|p| p.name == pool)
            .expect("demo pool");
        state.apply(Action::SelectPool(ix)).unwrap();
        state
    }

    // --- tier capacity math -------------------------------------------------

    #[test]
    fn mixed_five_bay_capacity_for_every_redundancy() {
        // 2 + 4 + 4 + 8 + 12 TB: usable is the total minus the t largest drives.
        let expect = [
            (1, 18_000, 8_000, 4_000),
            (2, 10_000, 8_000, 12_000),
            (3, 6_000, 12_000, 12_000),
            (4, 2_000, 8_000, 20_000),
        ];
        for (t, usable, parity, unprotected) in expect {
            let layout = tier_layout(&MIXED, t);
            assert!(layout.supported, "t={t}");
            assert_eq!(layout.usable_gb, usable, "usable at t={t}");
            assert_eq!(layout.parity_gb, parity, "parity at t={t}");
            assert_eq!(layout.unprotected_gb, unprotected, "unprotected at t={t}");
            assert_eq!(layout.raw_gb, 30_000);
        }
    }

    #[test]
    fn layout_always_accounts_for_every_gigabyte() {
        let packs: [&[u64]; 6] = [
            &MIXED,
            &[4000, 4000, 6000],
            &[16000, 16000, 12000, 12000, 8000, 8000, 8000, 4000],
            &[12000, 2000, 2000, 2000, 2000],
            &[8000],
            &[],
        ];
        for sizes in packs {
            for t in 1..=4 {
                let layout = tier_layout(sizes, t);
                assert_eq!(
                    layout.usable_gb + layout.parity_gb + layout.unprotected_gb,
                    layout.raw_gb,
                    "{sizes:?} t={t}"
                );
                for (share, &size) in layout.per_drive.iter().zip(sizes) {
                    let sum = share.data_gb + share.parity_gb + share.unprotected_gb;
                    assert!(
                        (sum - size as f64).abs() < 1e-6,
                        "{sizes:?} t={t} drive {size}"
                    );
                }
                let data: f64 = layout.per_drive.iter().map(|s| s.data_gb).sum();
                assert!((data - layout.usable_gb as f64).abs() < 1e-6);
            }
        }
    }

    #[test]
    fn usable_equals_total_minus_t_largest_drives() {
        let sizes = [16000, 16000, 12000, 12000, 8000, 8000, 8000, 4000];
        let mut sorted = sizes;
        sorted.sort_unstable_by(|a, b| b.cmp(a));
        for t in 1..=4u8 {
            let expected: u64 = sorted[t as usize..].iter().sum();
            assert_eq!(tier_layout(&sizes, t).usable_gb, expected);
        }
    }

    #[test]
    fn more_redundancy_never_gives_more_space() {
        let mut last = u64::MAX;
        for t in 1..=4 {
            let usable = tier_layout(&MIXED, t).usable_gb;
            assert!(usable <= last);
            last = usable;
        }
    }

    #[test]
    fn too_few_drives_is_unsupported_and_wholly_unprotected() {
        let layout = tier_layout(&[4000, 4000, 6000], 3);
        assert!(!layout.supported);
        assert_eq!(layout.usable_gb, 0);
        assert_eq!(layout.unprotected_gb, 14_000);

        // Exactly t + 1 drives is a (t + 1)-way mirror of the smallest drive.
        let mirror = tier_layout(&[4000, 4000, 6000], 2);
        assert!(mirror.supported);
        assert_eq!(mirror.usable_gb, 4_000);
        assert_eq!(mirror.unprotected_gb, 2_000);
    }

    #[test]
    fn equal_drives_behave_like_classic_raid() {
        let layout = tier_layout(&[4000; 5], 2);
        assert_eq!(layout.tiers.len(), 1);
        assert_eq!(layout.usable_gb, 12_000);
        assert_eq!(layout.unprotected_gb, 0);
    }

    #[test]
    fn tiers_narrow_as_small_drives_run_out() {
        let layout = tier_layout(&MIXED, 1);
        let widths: Vec<usize> = layout.tiers.iter().map(Tier::width).collect();
        assert_eq!(widths, vec![5, 4, 2, 1]);
        assert!(layout.tiers[..3].iter().all(|tier| tier.protected));
        assert!(!layout.tiers[3].protected);
        // The 2 TB drive only ever takes part in the widest tier.
        assert_eq!(layout.tiers[1].members, vec![1, 2, 3, 4]);
    }

    #[test]
    fn geometry_names_follow_the_format() {
        assert_eq!(tier_geometry(PoolMode::Obr1Compatible, 2, 1), "Mirror2");
        assert_eq!(tier_geometry(PoolMode::Obr1Compatible, 3, 2), "Mirror3");
        assert_eq!(tier_geometry(PoolMode::Obr1Compatible, 4, 1), "XOR 3+1");
        assert_eq!(tier_geometry(PoolMode::Obr2Native, 5, 2), "RS P+Q 3+2");
        assert_eq!(tier_geometry(PoolMode::Obr2Native, 8, 3), "Cauchy RS 5+3");
        assert_eq!(tier_geometry(PoolMode::Obr2Native, 12, 4), "Cauchy RS 8+4");
        assert_eq!(tier_geometry(PoolMode::LegacyReadOnly, 5, 1), "HStripe5");
        assert_eq!(tier_geometry(PoolMode::LegacyReadOnly, 5, 2), "DRStripe5");
        assert_eq!(tier_geometry(PoolMode::Obr2Native, 2, 2), "unprotected");
    }

    // --- demo data ----------------------------------------------------------

    #[test]
    fn demo_has_the_expected_benches() {
        let state = OpenDroboPrototypeState::demo();
        let summary: Vec<(&str, usize, PoolMode, u8)> = state
            .pools
            .iter()
            .map(|p| (p.name, p.bay_count(), p.mode, p.redundancy))
            .collect();
        assert_eq!(
            summary,
            vec![
                ("Studio", 5, PoolMode::Obr2Native, 2),
                ("Vault", 8, PoolMode::Obr2Native, 3),
                ("Dead 5N", 5, PoolMode::LegacyReadOnly, 2),
                ("Gen3", 4, PoolMode::Obr1Compatible, 1),
                ("Rack", 12, PoolMode::Obr2Native, 4),
            ]
        );
        for pool in &state.pools {
            assert_eq!(pool.bay_count(), pool.chassis.kind.bay_count());
            let (cols, rows) = pool.chassis.kind.bezel_grid();
            assert_eq!(cols * rows, pool.bay_count());
            assert!(pool.used_gb <= pool.usable_gb(), "{} overfull", pool.name);
            assert!(!pool.is_offline(), "{} starts offline", pool.name);
        }
        assert_eq!(state.pool().usable_gb(), 10_000);
        assert_eq!(state.pools[1].usable_gb(), 40_000);
    }

    #[test]
    fn capacity_leds_track_fill() {
        let state = OpenDroboPrototypeState::demo();
        assert_eq!(state.pools[0].capacity_leds(), 6); // 5.2 of 10.0 TB
        assert_eq!(state.pools[3].capacity_leds(), 9); // 6.95 of 8.0 TB
        let mut empty = state.pools[0].clone();
        empty.used_gb = 0;
        assert_eq!(empty.capacity_leds(), 0);
    }

    // --- pull / reinsert / fail / replace -----------------------------------

    #[test]
    fn pull_degrades_and_reinsert_rebuilds() {
        let mut state = state_on("Studio");
        state.apply(Action::PullBay(1)).unwrap();
        assert_eq!(state.pool().bays[1].state, BayState::Missing);
        assert_eq!(state.pool().bay_led(1).color, LedColor::Red);
        assert_eq!(state.pool().health().level, HealthLevel::Warning);
        assert_eq!(state.pool().survivability().headroom, 1);

        state.apply(Action::ReinsertBay(1)).unwrap();
        assert!(matches!(
            state.pool().bays[1].state,
            BayState::Rebuilding { percent: 0, .. }
        ));
        let led = state.pool().bay_led(1);
        assert!(led.blink && led.color == LedColor::Amber && led.alternate == LedColor::Green);

        state.run_until_idle();
        assert_eq!(state.pool().bays[1].state, BayState::Healthy);
        assert_eq!(state.pool().health().level, HealthLevel::Good);
    }

    #[test]
    fn pulling_more_drives_than_t_takes_the_pool_offline() {
        let mut state = state_on("Studio"); // DDR
        state.apply(Action::PullBay(0)).unwrap();
        state.apply(Action::PullBay(1)).unwrap();
        assert!(!state.pool().is_offline());
        assert_eq!(state.pool().health().level, HealthLevel::Critical);

        state.apply(Action::PullBay(2)).unwrap();
        assert!(state.pool().is_offline());
        assert_eq!(state.pool().health().level, HealthLevel::Offline);
        assert_eq!(state.pool().power_led().color, LedColor::Amber);
        assert_eq!(
            state.apply(Action::StartScrub),
            Err(ActionError::PoolOffline)
        );
        assert_eq!(state.apply(Action::Trim), Err(ActionError::PoolOffline));

        // The offered next step brings it back.
        let NextStep::Run(next) = state.pool().health().next else {
            panic!("expected an action")
        };
        state.apply(next).unwrap();
        state.run_until_idle();
        assert!(!state.pool().is_offline());
    }

    #[test]
    fn pull_and_reinsert_reject_wrong_bays() {
        let mut state = state_on("Gen3");
        assert_eq!(
            state.apply(Action::PullBay(3)),
            Err(ActionError::BayEmpty(3))
        );
        assert_eq!(
            state.apply(Action::PullBay(9)),
            Err(ActionError::NoSuchBay(9))
        );
        assert_eq!(
            state.apply(Action::ReinsertBay(0)),
            Err(ActionError::BayNotMissing(0))
        );
    }

    #[test]
    fn a_dead_drive_must_be_replaced_not_reinserted() {
        let mut state = state_on("Studio");
        state.apply(Action::FailBay(4)).unwrap();
        let led = state.pool().bay_led(4);
        assert!(led.color == LedColor::Red && led.blink);

        state.apply(Action::PullBay(4)).unwrap();
        assert_eq!(
            state.apply(Action::ReinsertBay(4)),
            Err(ActionError::DriveDead(4))
        );

        state
            .apply(Action::ReplaceDrive {
                bay: 4,
                size_gb: 16_000,
            })
            .unwrap();
        state.run_until_idle();
        let bay = &state.pool().bays[4];
        assert_eq!(bay.state, BayState::Healthy);
        assert_eq!(bay.size_gb(), 16_000);
        assert!(!bay.drive.as_ref().unwrap().dead);
        assert_eq!(
            state.apply(Action::ReplaceDrive {
                bay: 4,
                size_gb: 16_000
            }),
            Err(ActionError::BayNotReplaceable(4))
        );
    }

    #[test]
    fn a_worn_out_drive_can_be_swapped_before_it_dies() {
        let mut state = state_on("Vault");
        state.run_until_idle(); // let the seeded rebuild of bay 5 finish
        assert_eq!(state.pool().bays[2].state, BayState::Warning);
        let NextStep::Run(next) = state.pool().health().next else {
            panic!("expected an action")
        };
        assert_eq!(
            next,
            Action::ReplaceDrive {
                bay: 2,
                size_gb: 12_000
            }
        );
        state.apply(next).unwrap();
        assert_eq!(
            state.pool().survivability().headroom,
            2,
            "a swap costs one drive of headroom"
        );
        state.run_until_idle();
        assert_eq!(state.pool().bays[2].state, BayState::Healthy);
        assert_eq!(state.pool().health().level, HealthLevel::Good);
    }

    // --- add drive ----------------------------------------------------------

    #[test]
    fn adding_a_drive_grows_usable_space_without_degrading() {
        let mut state = state_on("Gen3"); // 4 + 4 + 6 TB, SDR: 8 TB usable
        assert_eq!(state.pool().usable_gb(), 8_000);
        assert_eq!(state.pool().bay_led(3).color, LedColor::Amber); // "add a drive soon"

        state
            .apply(Action::AddDrive {
                bay: None,
                size_gb: 8_000,
            })
            .unwrap();
        assert_eq!(state.pool().usable_gb(), 14_000);
        assert!(
            state.pool().offline_bays().is_empty(),
            "expansion must not degrade"
        );
        assert_eq!(
            state.pool().survivability().verdict,
            Verdict::FullyProtected
        );

        state.run_until_idle();
        assert_eq!(state.pool().bays[3].state, BayState::Healthy);
        assert_eq!(
            state.apply(Action::AddDrive {
                bay: None,
                size_gb: 8_000
            }),
            Err(ActionError::NoEmptyBay)
        );
        assert_eq!(
            state.apply(Action::AddDrive {
                bay: Some(0),
                size_gb: 8_000
            }),
            Err(ActionError::BayOccupied(0))
        );
    }

    // --- bit-rot and scrub --------------------------------------------------

    #[test]
    fn bit_rot_is_silent_until_a_scrub_heals_it() {
        let mut state = state_on("Studio");
        let seeded = state.pool().latent_rot_blocks();
        state
            .apply(Action::InjectBitRot {
                bay: Some(0),
                blocks: 4,
            })
            .unwrap();
        assert_eq!(state.pool().latent_rot_blocks(), seeded + 4);
        assert_eq!(state.pool().counters.rot_detected, 0, "nothing notices yet");
        assert_eq!(
            state.pool().bay_led(0).color,
            LedColor::Green,
            "the light stays green"
        );

        state.apply(Action::StartScrub).unwrap();
        assert_eq!(
            state.apply(Action::StartScrub),
            Err(ActionError::Busy("a scrub"))
        );
        state.run_until_idle();

        let pool = state.pool();
        assert_eq!(pool.latent_rot_blocks(), 0);
        assert_eq!(pool.counters.rot_detected, seeded + 4);
        assert_eq!(pool.counters.rot_healed, seeded + 4);
        assert_eq!(pool.counters.rot_unrecoverable, 0);
        assert_eq!(pool.days_since_scrub, 0);
        assert!(pool.scrub.is_none());
    }

    #[test]
    fn scrub_cannot_heal_once_all_parity_is_spent() {
        let mut state = state_on("Gen3"); // SDR
        state
            .apply(Action::InjectBitRot {
                bay: Some(0),
                blocks: 5,
            })
            .unwrap();
        state.apply(Action::PullBay(2)).unwrap(); // the one spare column is gone
        state.apply(Action::StartScrub).unwrap();
        state.run_until_idle();
        let counters = state.pool().counters;
        assert_eq!(counters.rot_detected, 5);
        assert_eq!(counters.rot_healed, 0);
        assert_eq!(counters.rot_unrecoverable, 5);
    }

    #[test]
    fn repeated_repairs_flag_a_drive_as_wearing_out() {
        let mut state = state_on("Studio");
        state
            .apply(Action::InjectBitRot {
                bay: Some(1),
                blocks: 9,
            })
            .unwrap();
        state.apply(Action::StartScrub).unwrap();
        state.run_until_idle();
        assert_eq!(state.pool().bays[1].state, BayState::Warning);
        assert_eq!(state.pool().bay_led(1).color, LedColor::Amber);
        assert!(
            state.pool().bays[1].is_online(),
            "a warned drive still counts"
        );
    }

    // --- relayout -----------------------------------------------------------

    #[test]
    fn relayout_publishes_the_new_redundancy_in_one_step() {
        let mut state = state_on("Studio"); // DDR, 5.2 TB used
        let generation = state.pool().generation;
        state.apply(Action::SetRedundancy(3)).unwrap();
        assert_eq!(
            state.pool().redundancy,
            2,
            "old layout stays live while staging"
        );
        assert_eq!(
            state.apply(Action::SetRedundancy(1)),
            Err(ActionError::Busy("a relayout"))
        );

        state.tick();
        assert_eq!(state.pool().redundancy, 2);
        state.run_until_idle();
        assert_eq!(state.pool().redundancy, 3);
        assert_eq!(state.pool().usable_gb(), 6_000);
        assert!(state.pool().generation > generation);
        assert!(state.pool().relayout.is_none());
    }

    #[test]
    fn relayout_guards() {
        let mut state = state_on("Studio");
        assert_eq!(
            state.apply(Action::SetRedundancy(2)),
            Err(ActionError::AlreadyAtRedundancy(2))
        );
        // QDR leaves 2 TB usable; 5.2 TB is stored.
        assert_eq!(
            state.apply(Action::SetRedundancy(4)),
            Err(ActionError::InsufficientStagingSpace {
                used_gb: 5_200,
                usable_gb: 2_000,
                requested: 4
            })
        );
        assert_eq!(
            state.apply(Action::SetRedundancy(5)),
            Err(ActionError::UnsupportedRedundancy {
                requested: 5,
                max: 4
            })
        );
        assert_eq!(state.pool().redundancy, 2);
        assert!(state.pool().relayout.is_none());

        let mut gen3 = state_on("Gen3"); // OBR1 stops at DDR, and has 3 drives
        assert_eq!(
            gen3.apply(Action::SetRedundancy(3)),
            Err(ActionError::UnsupportedRedundancy {
                requested: 3,
                max: 2
            })
        );
        assert!(matches!(
            gen3.apply(Action::SetRedundancy(2)),
            Err(ActionError::InsufficientStagingSpace { .. })
        ));
    }

    #[test]
    fn relayout_needs_t_plus_one_drives() {
        let mut state = state_on("Gen3");
        state.pools[state.selected].mode = PoolMode::Obr2Native;
        state.pools[state.selected].used_gb = 0;
        assert_eq!(
            state.apply(Action::SetRedundancy(3)),
            Err(ActionError::NotEnoughDrives {
                requested: 3,
                have: 3
            })
        );
    }

    // --- TRIM ---------------------------------------------------------------

    #[test]
    fn trim_hands_back_pending_space_once() {
        let mut state = state_on("Studio");
        let used = state.pool().used_gb;
        let pending = state.pool().pending_trim_gb;
        assert!(pending > 0);
        state.apply(Action::Trim).unwrap();
        assert_eq!(state.pool().used_gb, used - pending);
        assert_eq!(state.pool().pending_trim_gb, 0);
        assert_eq!(
            state.apply(Action::Trim).unwrap(),
            "TRIM: nothing to reclaim"
        );
        assert_eq!(state.pool().used_gb, used - pending);
    }

    // --- what-if failure simulator ------------------------------------------

    #[test]
    fn what_if_walks_from_protected_to_data_loss() {
        let mut state = state_on("Vault"); // TDR, bay 5 mid-rebuild
        assert_eq!(state.pool().survivability().headroom, 2);
        assert_eq!(state.pool().survivability().verdict, Verdict::Degraded);

        state.apply(Action::ToggleWhatIf(0)).unwrap();
        assert_eq!(state.pool().survivability().verdict, Verdict::Degraded);
        state.apply(Action::ToggleWhatIf(1)).unwrap();
        let edge = state.pool().survivability();
        assert_eq!(
            (edge.verdict, edge.headroom, edge.survives),
            (Verdict::NoHeadroom, 0, true)
        );
        assert_eq!(edge.simulated, 2);
        assert_eq!(edge.failed_bays, vec![0, 1, 5]);

        state.apply(Action::ToggleWhatIf(2)).unwrap();
        let lost = state.pool().survivability();
        assert_eq!(
            (lost.verdict, lost.headroom, lost.survives),
            (Verdict::DataLoss, -1, false)
        );

        // Toggling off walks back; none of this touched the pack.
        state.apply(Action::ToggleWhatIf(2)).unwrap();
        assert!(state.pool().survivability().survives);
        state.apply(Action::ClearWhatIf).unwrap();
        assert!(state.pool().what_if.is_empty());
        assert!(matches!(state.pool().bays[0].state, BayState::Healthy));
    }

    #[test]
    fn what_if_reports_whether_survivors_can_restore_redundancy() {
        let mut state = state_on("Studio"); // DDR, 5.2 TB on 2+4+4+8+12
        state.apply(Action::ToggleWhatIf(4)).unwrap(); // lose the 12 TB drive
        let outcome = state.pool().survivability();
        // Survivors 2+4+4+8 at DDR: 18 - 8 - 4 = 6 TB usable, enough for 5.2 TB.
        assert_eq!(outcome.usable_after_gb, 6_000);
        assert!(outcome.can_self_heal);

        state.apply(Action::ToggleWhatIf(3)).unwrap(); // and the 8 TB drive
        let outcome = state.pool().survivability();
        // Survivors 2+4+4 at DDR: a 3-way mirror of 2 TB.
        assert_eq!(outcome.usable_after_gb, 2_000);
        assert!(outcome.survives && !outcome.can_self_heal);
    }

    #[test]
    fn what_if_ignores_empty_bays() {
        let mut state = state_on("Gen3");
        assert_eq!(
            state.apply(Action::ToggleWhatIf(3)),
            Err(ActionError::BayEmpty(3))
        );
        assert!(state.pool().what_if.is_empty());
    }

    // --- Legacy Read-Only guard ---------------------------------------------

    #[test]
    fn legacy_guard_blocks_every_write_and_changes_nothing() {
        let mut state = state_on("Dead 5N");
        let before = state.pool().clone();
        let writes = [
            Action::PullBay(0),
            Action::ReinsertBay(0),
            Action::FailBay(1),
            Action::ReplaceDrive {
                bay: 0,
                size_gb: 8_000,
            },
            Action::AddDrive {
                bay: None,
                size_gb: 8_000,
            },
            Action::InjectBitRot {
                bay: Some(2),
                blocks: 3,
            },
            Action::StartScrub,
            Action::SetRedundancy(1),
            Action::Trim,
        ];
        for action in writes {
            assert!(action.writes_to_pack());
            let name = action.name();
            assert_eq!(
                state.apply(action),
                Err(ActionError::LegacyReadOnly { action: name }),
                "{name} must be guarded"
            );
        }

        let after = state.pool();
        assert_eq!(
            after.events.len(),
            before.events.len() + 9,
            "every attempt is logged"
        );
        assert!(
            after.events[before.events.len()..]
                .iter()
                .all(|e| e.level == EventLevel::Guard)
        );
        let mut comparable = after.clone();
        comparable.events = before.events.clone();
        assert_eq!(comparable, before, "the pack itself is untouched");
    }

    #[test]
    fn legacy_pack_still_allows_read_side_work() {
        let mut state = state_on("Dead 5N");
        assert_eq!(state.pool().health().level, HealthLevel::ReadOnly);
        assert_eq!(state.pool().health().next, NextStep::OpenRecoveryBrowser);

        // Degraded-read simulation, like "Drop LD #n" in the recovery tool.
        state.apply(Action::ToggleWhatIf(4)).unwrap();
        assert!(state.pool().survivability().survives);

        let path = "/Photos/2019-Iceland/IMG_0412.CR2".to_string();
        let summary = state.apply(Action::VerifySha256(path.clone())).unwrap();
        assert!(summary.contains(&mock_sha256(&path)[..16]));
        assert!(
            state
                .pool()
                .recovery
                .as_ref()
                .unwrap()
                .verified
                .contains(&path)
        );

        assert_eq!(
            state.apply(Action::VerifySha256("/Photos".to_string())),
            Err(ActionError::NotAFile("/Photos".to_string()))
        );
        assert!(matches!(
            state.apply(Action::VerifySha256("/nope".to_string())),
            Err(ActionError::NoSuchPath(_))
        ));
        state
            .apply(Action::RecoverPath("/Photos".to_string()))
            .unwrap();
    }

    #[test]
    fn recovery_browser_only_exists_for_legacy_packs() {
        let mut state = state_on("Studio");
        assert_eq!(
            state.apply(Action::VerifySha256("/x".to_string())),
            Err(ActionError::NotARecoveryPack)
        );
    }

    #[test]
    fn recovery_tree_flattens_and_collapses() {
        let state = state_on("Dead 5N");
        let volume = state.pool().recovery.as_ref().unwrap();
        let all = volume.rows(&BTreeSet::new());
        assert_eq!(all[0].path, "/Photos");
        assert_eq!(all[1].path, "/Photos/2019-Iceland");
        assert_eq!(all[1].depth, 1);
        assert_eq!(
            all.iter().filter(|row| !row.node.is_dir).count(),
            volume.root.file_count()
        );

        let collapsed = BTreeSet::from(["/Photos".to_string()]);
        let fewer = volume.rows(&collapsed);
        assert!(fewer.len() < all.len());
        assert!(fewer.iter().all(|row| !row.path.starts_with("/Photos/")));
        assert_eq!(
            volume.find("/Video/drone-reel.mp4").unwrap().size_bytes,
            3_904_221_184
        );
    }

    #[test]
    fn mock_digest_is_stable_and_shaped_like_sha256() {
        let a = mock_sha256("/Video/drone-reel.mp4");
        assert_eq!(a.len(), 64);
        assert!(a.chars().all(|c| c.is_ascii_hexdigit()));
        assert_eq!(a, mock_sha256("/Video/drone-reel.mp4"));
        assert_ne!(a, mock_sha256("/Video/drone-reel.mp5"));
    }

    // --- pool switching, health, telemetry ----------------------------------

    #[test]
    fn switching_pools_is_bounded_and_leaves_pools_alone() {
        let mut state = OpenDroboPrototypeState::demo();
        let pools = state.pools.clone();
        state.apply(Action::SelectPool(4)).unwrap();
        assert_eq!(state.pool().name, "Rack");
        assert_eq!(
            state.apply(Action::SelectPool(5)),
            Err(ActionError::NoSuchPool(5))
        );
        assert_eq!(state.selected, 4);
        assert_eq!(state.pools, pools);
    }

    #[test]
    fn actions_only_touch_the_selected_pool() {
        let mut state = state_on("Studio");
        let others: Vec<Pool> = state.pools[1..].to_vec();
        state.apply(Action::PullBay(0)).unwrap();
        state
            .apply(Action::InjectBitRot {
                bay: Some(1),
                blocks: 2,
            })
            .unwrap();
        assert_eq!(&state.pools[1..], &others[..]);
    }

    #[test]
    fn health_picks_one_next_step_per_situation() {
        let state = OpenDroboPrototypeState::demo();
        // Studio: healthy, scrub overdue.
        assert_eq!(
            state.pools[0].health().next,
            NextStep::Run(Action::StartScrub)
        );
        // Vault: rebuilding, nothing to do but wait.
        assert_eq!(state.pools[1].health().level, HealthLevel::Warning);
        assert_eq!(state.pools[1].health().next, NextStep::Nothing);
        // Gen3: nearly full with an empty bay.
        assert_eq!(
            state.pools[3].health().next,
            NextStep::Run(Action::AddDrive {
                bay: Some(3),
                size_gb: 8_000
            })
        );
        // Rack: a sled is out.
        assert_eq!(
            state.pools[4].health().next,
            NextStep::Run(Action::ReinsertBay(9))
        );
    }

    #[test]
    fn stripe_health_adds_up() {
        let mut state = state_on("Studio");
        let stripes = state.pool().stripe_health();
        assert_eq!(stripes.healthy, stripes.total);
        state.apply(Action::PullBay(4)).unwrap();
        for pool in &state.pools {
            let s = pool.stripe_health();
            assert_eq!(
                s.healthy + s.degraded + s.rebuilding + s.unreadable,
                s.total,
                "{}",
                pool.name
            );
        }
        assert!(state.pool().stripe_health().degraded > 0);
    }

    #[test]
    fn metadata_shape_follows_the_format() {
        let state = OpenDroboPrototypeState::demo();
        assert!(matches!(
            state.pools[0].metadata_stats(),
            MetadataStats::BTree { depth: 3, .. }
        ));
        match state.pools[3].metadata_stats() {
            MetadataStats::JsonSuperblock {
                json_bytes,
                slot_limit_bytes,
                ..
            } => {
                assert_eq!(slot_limit_bytes, 65_512);
                assert!(json_bytes < slot_limit_bytes);
            }
            other => panic!("unexpected {other:?}"),
        }
        assert!(matches!(
            state.pools[2].metadata_stats(),
            MetadataStats::LegacyTables { .. }
        ));
    }

    #[test]
    fn ticking_is_deterministic_and_never_writes_to_a_legacy_pack() {
        let mut a = OpenDroboPrototypeState::demo();
        let mut b = OpenDroboPrototypeState::demo();
        let legacy_before = a.pools[2].clone();
        for _ in 0..50 {
            a.tick();
            b.tick();
        }
        assert_eq!(a, b);
        assert_eq!(a.clock(), "14:23:02");
        let legacy = &a.pools[2];
        assert_eq!(legacy.generation, legacy_before.generation);
        assert_eq!(legacy.used_gb, legacy_before.used_gb);
        assert_eq!(legacy.telemetry.write_mbps, 0);
        assert_eq!(legacy.events, legacy_before.events);
        // The Vault's in-flight rebuild finished on its own.
        assert_eq!(a.pools[1].bays[5].state, BayState::Healthy);
    }

    #[test]
    fn event_log_is_capped() {
        let mut state = state_on("Studio");
        for _ in 0..400 {
            let _ = state.apply(Action::ToggleWhatIf(0));
        }
        assert_eq!(state.pool().events.len(), MAX_EVENTS);
    }

    // --- command bar --------------------------------------------------------

    #[test]
    fn command_bar_grammar() {
        assert_eq!(parse_command("scrub"), Ok(Action::StartScrub));
        assert_eq!(parse_command("  PULL 2 "), Ok(Action::PullBay(2)));
        assert_eq!(parse_command("insert 2"), Ok(Action::ReinsertBay(2)));
        assert_eq!(parse_command("fail 0"), Ok(Action::FailBay(0)));
        assert_eq!(parse_command("t 3"), Ok(Action::SetRedundancy(3)));
        assert_eq!(parse_command("qdr"), Ok(Action::SetRedundancy(4)));
        assert_eq!(
            parse_command("add"),
            Ok(Action::AddDrive {
                bay: None,
                size_gb: 8_000
            })
        );
        assert_eq!(
            parse_command("add 12tb 3"),
            Ok(Action::AddDrive {
                bay: Some(3),
                size_gb: 12_000
            })
        );
        assert_eq!(
            parse_command("replace 4 16"),
            Ok(Action::ReplaceDrive {
                bay: 4,
                size_gb: 16_000
            })
        );
        assert_eq!(
            parse_command("rot"),
            Ok(Action::InjectBitRot {
                bay: None,
                blocks: 3
            })
        );
        assert_eq!(
            parse_command("rot 1 7"),
            Ok(Action::InjectBitRot {
                bay: Some(1),
                blocks: 7
            })
        );
        assert_eq!(parse_command("whatif 3"), Ok(Action::ToggleWhatIf(3)));
        assert_eq!(parse_command("whatif clear"), Ok(Action::ClearWhatIf));
        assert_eq!(parse_command("pool 2"), Ok(Action::SelectPool(2)));
        assert_eq!(parse_command("trim"), Ok(Action::Trim));
        assert!(parse_command("").is_err());
        assert!(parse_command("pull").unwrap_err().contains("missing bay"));
        assert!(
            parse_command("pull two")
                .unwrap_err()
                .contains("not a number")
        );
        assert!(
            parse_command("format c:")
                .unwrap_err()
                .contains("unknown command")
        );
    }

    #[test]
    fn parsed_commands_run_through_the_same_guard() {
        let mut state = state_on("Dead 5N");
        let action = parse_command("t 1").unwrap();
        assert!(matches!(
            state.apply(action),
            Err(ActionError::LegacyReadOnly { .. })
        ));
    }

    #[test]
    fn formatting_helpers() {
        assert_eq!(format_gb(12_000), "12.0 TB");
        assert_eq!(format_gb(310), "310 GB");
        assert_eq!(format_bytes(412), "412 B");
        assert_eq!(format_bytes(2_310_144), "2.3 MB");
        assert_eq!(redundancy_name(3), "TDR");
        assert_eq!(redundancy_long_name(4), "Quad Disk Redundancy");
    }
}
