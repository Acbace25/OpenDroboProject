//! Shared wire-protocol types for `opendrobo-daemon` (server) and `opendrobo-app` (GPUI client).
//!
//! Zero UI or storage-driver dependencies — pure `serde` DTOs defining the exact JSON
//! contract exchanged over local or Tailscale HTTP.

use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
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

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum PoolMode {
    Obr2Native,
    Obr1Compatible,
    ReadOnly,
    PhysicalReadOnly,
}

impl PoolMode {
    pub fn label(self) -> &'static str {
        match self {
            Self::Obr2Native => "OBR2 Native R/W Pool",
            Self::Obr1Compatible => "OBR1 Compatible Pool",
            Self::ReadOnly => "OBR1 · STRICT READ-ONLY",
            Self::PhysicalReadOnly => "Physical Drobo DAS · STRICT READ-ONLY",
        }
    }

    pub fn short(self) -> &'static str {
        match self {
            Self::Obr2Native => "OBR2 R/W",
            Self::Obr1Compatible => "OBR1 R/W",
            Self::ReadOnly => "Read-Only",
            Self::PhysicalReadOnly => "Physical RO",
        }
    }

    pub fn is_read_only(self) -> bool {
        matches!(self, Self::ReadOnly | Self::PhysicalReadOnly)
    }

    pub fn max_redundancy(self) -> usize {
        match self {
            Self::Obr2Native => 4,
            Self::Obr1Compatible => 2,
            Self::ReadOnly | Self::PhysicalReadOnly => 0,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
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

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum LedColor {
    Off,
    Green,
    Amber,
    Red,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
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

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum HealthLevel {
    Good,
    Warning,
    Critical,
    ReadOnly,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct HealthVerdict {
    pub level: HealthLevel,
    pub headline: String,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub enum LogLevel {
    Info,
    Ok,
    Warn,
    Error,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct LogEvent {
    pub time: String,
    pub tag: String,
    pub level: LogLevel,
    pub message: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct BaySlot {
    pub index: usize,
    pub disk_uuid: Option<String>,
    #[serde(default)]
    pub drive_model: Option<String>,
    pub size_bytes: u64,
    pub total_chunks: u64,
    pub used_chunks: u64,
    pub status: BayStatus,
    pub bitrot_chunks: usize,
    pub healed_chunks: usize,
}

impl BaySlot {
    pub fn short_uuid(&self) -> String {
        if let Some(ref model) = self.drive_model {
            if !model.is_empty() {
                return model.clone();
            }
        }
        match &self.disk_uuid {
            Some(u) => {
                let short: String = u.chars().take(12).collect();
                format!("UUID {short}")
            }
            None => "empty bay".into(),
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct CapacityBreakdown {
    pub raw_bytes: u64,
    pub usable_bytes: u64,
    pub used_bytes: u64,
    pub free_bytes: u64,
    pub parity_bytes: u64,
    pub beyond_reach_bytes: u64,
    pub supported: bool,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct PoolSummaryDto {
    pub pool_uuid: String,
    pub generation: u64,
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

/// Complete immutable snapshot of one chassis/pool rendered by the GPUI Hardware Bench.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct PoolSnapshot {
    pub name: String,
    pub model_name: String,
    pub pmu_name: String,
    pub chassis: ChassisKind,
    pub mode: PoolMode,
    #[serde(default)]
    pub allow_demo_actions: bool,
    pub dir_display: String,
    pub bays: Vec<BaySlot>,
    pub summary: PoolSummaryDto,
    pub capacity: CapacityBreakdown,
    pub relayout_options: Vec<(usize, CapacityBreakdown)>,
    pub health: HealthVerdict,
    pub capacity_leds: usize,
    pub total_rot_detected: usize,
    pub total_rot_healed: usize,
    pub last_scrub_chunks: usize,
    pub last_op_ms: Option<f64>,
    #[serde(default)]
    pub telemetry_summary: Option<String>,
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

/// Action sent from local or remote UI clients to the storage engine.
#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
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

/// `GET /api/v1/health` response.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct HealthResponse {
    pub status: String,
    pub host: String,
    pub version: String,
    pub pool_count: usize,
}

/// `GET /api/v1/snapshot` response.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct BenchSnapshotResponse {
    pub host: String,
    #[serde(default)]
    pub instance_id: String,
    #[serde(default)]
    pub revision: u64,
    pub selected: usize,
    pub pools: Vec<PoolSnapshot>,
}

/// `POST /api/v1/action` request envelope.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ActionRequest {
    pub pool_index: Option<usize>,
    #[serde(default)]
    pub expected_pool_uuid: Option<String>,
    pub action: BenchAction,
}

/// `POST /api/v1/action` response envelope.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct ActionResponse {
    pub ok: bool,
    pub message: String,
    pub snapshot: BenchSnapshotResponse,
}

// ---------------------------------------------------------------------------
// Unified OBR2 Platform Wire DTOs (shared by opendrobo-daemon & opendrobo-app)
// ---------------------------------------------------------------------------

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2SnapshotRequest {
    pub pool_index: usize,
    pub op: String,
    pub name: String,
    #[serde(default)]
    pub to: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2ServicesRequest {
    pub pool_index: usize,
    #[serde(default)]
    pub compression: Option<String>,
    #[serde(default)]
    pub dedup: Option<bool>,
    #[serde(default)]
    pub queue_depth: Option<u16>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2DatasetRequest {
    pub pool_index: usize,
    pub op: String,
    pub name: String,
    #[serde(default)]
    pub virtual_size: Option<u64>,
    #[serde(default)]
    pub redundancy: Option<usize>,
    #[serde(default)]
    pub quota_bytes: Option<u64>,
    #[serde(default)]
    pub snap: Option<String>,
    #[serde(default)]
    pub source: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2PoolIndexRequest {
    pub pool_index: usize,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2DefragRequest {
    pub pool_index: usize,
    #[serde(default)]
    pub recompress: bool,
    #[serde(default)]
    pub coalesce_wide: bool,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2PlanRequest {
    pub disk_sizes_bytes: Vec<u64>,
    #[serde(default)]
    pub desired_usable_bytes: Option<u64>,
    #[serde(default)]
    pub max_simultaneous_failures: Option<usize>,
    #[serde(default)]
    pub block_size: Option<u32>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2OptimizeRequest {
    pub pool_index: usize,
    pub profile: String,
    #[serde(default)]
    pub dry_run: bool,
    #[serde(default)]
    pub force: bool,
}

/// Lifecycle state of an asynchronous background maintenance job on `opendrobo-daemon`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Obr2JobState {
    Queued,
    Running,
    Completed,
    Failed,
}

/// `POST /api/v1/obr2/jobs` request to run long-running ops (`scrub`, `defrag`, `dedup_sweep`,
/// `policy_tick`, `trim`) asynchronously without hitting HTTP request deadlines.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2JobRequest {
    pub pool_index: usize,
    pub job_kind: String,
    #[serde(default)]
    pub recompress: bool,
    #[serde(default)]
    pub coalesce_wide: bool,
}

/// Live status of an async `OBR2` background job (`GET /api/v1/obr2/jobs/<id>`).
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2JobStatus {
    pub job_id: u64,
    pub pool_index: usize,
    pub job_kind: String,
    pub state: Obr2JobState,
    #[serde(default)]
    pub result_json: Option<String>,
    #[serde(default)]
    pub error: Option<String>,
}

/// `POST /api/v1/obr2/unlock` request to unlock & mount an encrypted `OBR2` pool at runtime.
#[derive(Clone, Serialize, Deserialize)]
pub struct Obr2UnlockRequest {
    pub disks: Vec<String>,
    #[serde(default)]
    pub passphrase: Option<String>,
    #[serde(default)]
    pub key_file: Option<String>,
    #[serde(default)]
    pub name: Option<String>,
    #[serde(default)]
    pub read_only: bool,
}

/// `POST /api/v1/obr2/unlock` response.
#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Obr2UnlockResponse {
    pub ok: bool,
    pub pool_index: usize,
    pub pool_uuid: String,
    pub name: String,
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
