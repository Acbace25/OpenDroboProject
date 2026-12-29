//! Strictly read-only Linux `SG_IO` SCSI Mode Page `0x3A` provider for physical Drobo DAS
//! devices (Drobo 5D / 5D3 / Mini / 5C / Gen3 / S).
//!
//! ## Compile-Time Read-Only Safety Guarantee
//! - **Zero write, format, Mode-Select (`0x55`), or Vendor-Unique SysOp (`0xEA`) opcodes exist
//!   anywhere in this module.**
//! - The ONLY SCSI CDBs this module can emit are:
//!   - `0x12` (`INQUIRY` standard & VPD `0x80` serial)
//!   - `0x5A` (`MODE SENSE (10)`, page `0x3A` read-only telemetry subpages)
//! - On Linux, the transport opens `/dev/sg*` strictly `O_RDONLY | O_NONBLOCK` and hardcodes
//!   `dxfer_direction = SG_DXFER_FROM_DEV` (`-3`). It is structurally incapable of writing to a
//!   Drobo or touching mounted filesystems like `/mnt/drobo`.

use std::collections::BTreeMap;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use opendrobo_proto::{
    BaySlot, BayStatus, CapacityBreakdown, ChassisKind, HealthLevel, HealthVerdict, LogEvent,
    LogLevel, PoolMode, PoolSnapshot, PoolSummaryDto, format_bytes, redundancy_name,
};

pub const SCSI_OP_INQUIRY: u8 = 0x12;
pub const SCSI_OP_MODE_SENSE_10: u8 = 0x5A;
pub const DROBO_MODE_PAGE: u8 = 0x3A;
pub const DROBO_MODE_PAGE_SPF: u8 = 0x7A;

const DROBO_VENDOR_MARKERS: [&str; 3] = ["DROBO", "TRUSTED", "DATAROB"];
const CACHE_TTL: Duration = Duration::from_secs(2);

/// Closed set of strictly read-only SCSI commands permitted by this provider.
///
/// By construction, no write, format, Mode Select (`0x55`), or vendor SysOp (`0xEA`) command
/// can be represented or dispatched through [`ScsiReadOnlyTransport`].
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ReadOnlyScsiCmd {
    /// Standard SCSI `INQUIRY` (`0x12`, 96 bytes).
    InquiryStandard,
    /// SCSI `INQUIRY` VPD Page `0x80` Unit Serial Number (`0x12`, 128 bytes).
    InquiryVpdSerial,
    /// SCSI `MODE SENSE (10)` (`0x5A`) on Drobo read-only telemetry page `0x3A`.
    ModeSense3a { subpage: u8, alloc_len: u16 },
}

impl ReadOnlyScsiCmd {
    /// Return `(cdb_buffer, cdb_len, alloc_len)` for this read-only SCSI query.
    pub fn to_cdb_and_len(self) -> ([u8; 10], u8, usize) {
        match self {
            Self::InquiryStandard => ([SCSI_OP_INQUIRY, 0, 0, 0, 96, 0, 0, 0, 0, 0], 6, 96),
            Self::InquiryVpdSerial => {
                ([SCSI_OP_INQUIRY, 0x01, 0x80, 0, 128, 0, 0, 0, 0, 0], 6, 128)
            }
            Self::ModeSense3a { subpage, alloc_len } => {
                let capped = alloc_len.clamp(4, 16_384);
                let [hi, lo] = capped.to_be_bytes();
                (
                    [
                        SCSI_OP_MODE_SENSE_10,
                        0,
                        DROBO_MODE_PAGE,
                        subpage,
                        0,
                        0,
                        0,
                        hi,
                        lo,
                        0,
                    ],
                    10,
                    usize::from(capped),
                )
            }
        }
    }
}

/// Strictly read-only SCSI query transport (no write/data-out method exists on this trait).
pub trait ScsiReadOnlyTransport: Send {
    fn device_label(&self) -> &str;
    /// Issue a typed, read-only SCSI command expecting data strictly `FROM_DEV`.
    fn execute(&self, cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>>;
}

// ---------------------------------------------------------------------------
// Linux `SG_IO` Strictly Read-Only Transport (`O_RDONLY | O_NONBLOCK`, `SG_DXFER_FROM_DEV`)
// ---------------------------------------------------------------------------

#[cfg(target_os = "linux")]
pub struct LinuxSgIoReadOnly {
    path: PathBuf,
    label: String,
    timeout_ms: u32,
}

#[cfg(target_os = "linux")]
impl LinuxSgIoReadOnly {
    pub fn new(path: impl Into<PathBuf>) -> io::Result<Self> {
        use std::os::unix::fs::OpenOptionsExt;
        let path = path.into();
        let label = path.display().to_string();
        // Verify we can open read-only + non-blocking up front so misconfigured permissions
        // surface immediately without blocking on an exclusively held `/dev/sg*` node.
        let _probe = std::fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(&path)?;
        Ok(Self {
            path,
            label,
            timeout_ms: 2_000,
        })
    }
}

#[cfg(target_os = "linux")]
#[repr(C)]
struct SgIoHdr {
    interface_id: libc::c_int,
    dxfer_direction: libc::c_int,
    cmd_len: libc::c_uchar,
    mx_sb_len: libc::c_uchar,
    iovec_count: libc::c_ushort,
    dxfer_len: libc::c_uint,
    dxferp: *mut libc::c_void,
    cmdp: *mut libc::c_uchar,
    sbp: *mut libc::c_uchar,
    timeout: libc::c_uint,
    flags: libc::c_uint,
    pack_id: libc::c_int,
    usr_ptr: *mut libc::c_void,
    status: libc::c_uchar,
    masked_status: libc::c_uchar,
    msg_status: libc::c_uchar,
    sb_len_wr: libc::c_uchar,
    host_status: libc::c_ushort,
    driver_status: libc::c_ushort,
    resid: libc::c_int,
    duration: libc::c_uint,
    info: libc::c_uint,
}

#[cfg(target_os = "linux")]
impl ScsiReadOnlyTransport for LinuxSgIoReadOnly {
    fn device_label(&self) -> &str {
        &self.label
    }

    fn execute(&self, cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>> {
        use std::os::fd::AsRawFd;
        use std::os::unix::fs::OpenOptionsExt;

        let (mut cdb_buf, cdb_len, alloc_len) = cmd.to_cdb_and_len();
        debug_assert!(cdb_buf[0] == SCSI_OP_INQUIRY || cdb_buf[0] == SCSI_OP_MODE_SENSE_10);

        // Strictly O_RDONLY | O_NONBLOCK — never O_RDWR! File closes automatically on drop.
        let file = std::fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NONBLOCK)
            .open(&self.path)?;

        const SG_IO: libc::c_ulong = 0x2285;
        const SG_DXFER_FROM_DEV: libc::c_int = -3;

        let mut data_buf = vec![0u8; alloc_len];
        let mut sense_buf = [0u8; 32];

        let mut hdr = SgIoHdr {
            interface_id: b'S' as libc::c_int,
            dxfer_direction: SG_DXFER_FROM_DEV,
            cmd_len: cdb_len as libc::c_uchar,
            mx_sb_len: sense_buf.len() as libc::c_uchar,
            iovec_count: 0,
            dxfer_len: data_buf.len() as libc::c_uint,
            dxferp: data_buf.as_mut_ptr().cast(),
            cmdp: cdb_buf.as_mut_ptr(),
            sbp: sense_buf.as_mut_ptr(),
            timeout: self.timeout_ms,
            flags: 0,
            pack_id: 0,
            usr_ptr: std::ptr::null_mut(),
            status: 0,
            masked_status: 0,
            msg_status: 0,
            sb_len_wr: 0,
            host_status: 0,
            driver_status: 0,
            resid: 0,
            duration: 0,
            info: 0,
        };

        // SAFETY: `file` owns a live `/dev/sg*` descriptor opened read-only; all buffers
        // referenced by `hdr` remain live and exclusively owned for the duration of `ioctl`.
        let rc = unsafe { libc::ioctl(file.as_raw_fd(), SG_IO as _, &mut hdr) };
        if rc < 0 {
            return Err(io::Error::last_os_error());
        }
        if hdr.status != 0 || hdr.host_status != 0 || hdr.driver_status != 0 {
            return Err(io::Error::other(format!(
                "SG_IO error status=0x{:02X} host=0x{:04X} driver=0x{:04X} for {cmd:?}",
                hdr.status, hdr.host_status, hdr.driver_status
            )));
        }
        let resid = hdr.resid.max(0) as usize;
        let got = alloc_len.saturating_sub(resid);
        data_buf.truncate(got);
        Ok(data_buf)
    }
}

// ---------------------------------------------------------------------------
// Windows `IOCTL_SCSI_PASS_THROUGH_DIRECT` Strictly Read-Only Transport
// (`GENERIC_READ | GENERIC_WRITE` required by Win32 SPTD IOCTL, hardcoded `SCSI_IOCTL_DATA_IN = 1`,
// and strictly gated to `ReadOnlyScsiCmd` (`0x12` INQUIRY + `0x5A` MODE SENSE 0x3A) ONLY!)
// ---------------------------------------------------------------------------

#[cfg(target_os = "windows")]
pub struct WindowsSptdReadOnly {
    device_path: String,
    timeout_sec: u32,
}

#[cfg(target_os = "windows")]
impl WindowsSptdReadOnly {
    pub fn new(device_path: impl Into<String>) -> Self {
        Self {
            device_path: device_path.into(),
            timeout_sec: 5,
        }
    }
}

#[cfg(target_os = "windows")]
#[repr(C)]
struct ScsiPassThroughDirectWithSense {
    length: u16,
    scsi_status: u8,
    path_id: u8,
    target_id: u8,
    lun: u8,
    cdb_length: u8,
    sense_info_length: u8,
    data_in: u8,
    _pad1: [u8; 3],
    data_transfer_length: u32,
    time_out_value: u32,
    data_buffer: *mut std::ffi::c_void,
    sense_info_offset: u32,
    cdb: [u8; 16],
    sense: [u8; 32],
}

#[cfg(target_os = "windows")]
unsafe extern "system" {
    fn CreateFileW(
        lpFileName: *const u16,
        dwDesiredAccess: u32,
        dwShareMode: u32,
        lpSecurityAttributes: *mut std::ffi::c_void,
        dwCreationDisposition: u32,
        dwFlagsAndAttributes: u32,
        hTemplateFile: *mut std::ffi::c_void,
    ) -> *mut std::ffi::c_void;
    fn DeviceIoControl(
        hDevice: *mut std::ffi::c_void,
        dwIoControlCode: u32,
        lpInBuffer: *mut std::ffi::c_void,
        nInBufferSize: u32,
        lpOutBuffer: *mut std::ffi::c_void,
        nOutBufferSize: u32,
        lpBytesReturned: *mut u32,
        lpOverlapped: *mut std::ffi::c_void,
    ) -> i32;
    fn CloseHandle(hObject: *mut std::ffi::c_void) -> i32;
}

#[cfg(target_os = "windows")]
impl ScsiReadOnlyTransport for WindowsSptdReadOnly {
    fn device_label(&self) -> &str {
        &self.device_path
    }

    fn execute(&self, cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>> {
        use std::os::windows::ffi::OsStrExt;
        const GENERIC_READ: u32 = 0x8000_0000;
        const GENERIC_WRITE: u32 = 0x4000_0000;
        const FILE_SHARE_READ: u32 = 0x0000_0001;
        const FILE_SHARE_WRITE: u32 = 0x0000_0002;
        const OPEN_EXISTING: u32 = 3;
        const IOCTL_SCSI_PASS_THROUGH_DIRECT: u32 = 0x0004_D014;
        const SCSI_IOCTL_DATA_IN: u8 = 1;
        const INVALID_HANDLE_VALUE: *mut std::ffi::c_void = (-1isize) as *mut std::ffi::c_void;

        let (cdb10, cdb_len, alloc_len) = cmd.to_cdb_and_len();
        debug_assert!(cdb10[0] == SCSI_OP_INQUIRY || cdb10[0] == SCSI_OP_MODE_SENSE_10);

        let wide: Vec<u16> = std::ffi::OsStr::new(&self.device_path)
            .encode_wide()
            .chain(std::iter::once(0))
            .collect();
        let handle = unsafe {
            CreateFileW(
                wide.as_ptr(),
                GENERIC_READ | GENERIC_WRITE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                std::ptr::null_mut(),
                OPEN_EXISTING,
                0,
                std::ptr::null_mut(),
            )
        };
        if handle == INVALID_HANDLE_VALUE || handle.is_null() {
            return Err(io::Error::last_os_error());
        }

        let mut data_buf = vec![0u8; alloc_len];
        let mut sptd = ScsiPassThroughDirectWithSense {
            length: (std::mem::size_of::<ScsiPassThroughDirectWithSense>() - 32) as u16,
            scsi_status: 0,
            path_id: 0,
            target_id: 0,
            lun: 0,
            cdb_length: cdb_len,
            sense_info_length: 32,
            data_in: SCSI_IOCTL_DATA_IN,
            _pad1: [0; 3],
            data_transfer_length: data_buf.len() as u32,
            time_out_value: self.timeout_sec,
            data_buffer: data_buf.as_mut_ptr().cast(),
            sense_info_offset: (std::mem::size_of::<ScsiPassThroughDirectWithSense>() - 32) as u32,
            cdb: [0; 16],
            sense: [0; 32],
        };
        sptd.cdb[..10].copy_from_slice(&cdb10);

        let mut bytes_ret = 0u32;
        let ok = unsafe {
            DeviceIoControl(
                handle,
                IOCTL_SCSI_PASS_THROUGH_DIRECT,
                (&mut sptd as *mut ScsiPassThroughDirectWithSense).cast(),
                std::mem::size_of::<ScsiPassThroughDirectWithSense>() as u32,
                (&mut sptd as *mut ScsiPassThroughDirectWithSense).cast(),
                std::mem::size_of::<ScsiPassThroughDirectWithSense>() as u32,
                &mut bytes_ret,
                std::ptr::null_mut(),
            )
        };
        unsafe {
            CloseHandle(handle);
        }
        if ok == 0 {
            return Err(io::Error::last_os_error());
        }
        if sptd.scsi_status != 0 {
            return Err(io::Error::other(format!(
                "Windows SPTD SCSI status=0x{:02X} for {cmd:?}",
                sptd.scsi_status
            )));
        }
        data_buf.truncate((sptd.data_transfer_length as usize).min(alloc_len));
        Ok(data_buf)
    }
}

/// Discovered Drobo SCSI generic (`/dev/sg*`) candidate from read-only sysfs inspection.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DiscoveredDroboSg {
    pub path: PathBuf,
    pub vendor: String,
    pub model: String,
    pub readable: bool,
}

/// Scan `/sys/class/scsi_generic` strictly read-only for Drobo DAS devices.
/// Only returns `/dev/sg*` SCSI generic nodes — never touches `/dev/sd*` block devices.
pub fn discover_linux_drobo_sg() -> Vec<DiscoveredDroboSg> {
    discover_drobo_sg_in(Path::new("/sys/class/scsi_generic"), Path::new("/dev"))
}

pub fn discover_drobo_sg_in(sysfs_root: &Path, dev_root: &Path) -> Vec<DiscoveredDroboSg> {
    let Ok(entries) = fs::read_dir(sysfs_root) else {
        return Vec::new();
    };
    let mut nodes: Vec<PathBuf> = entries.filter_map(|e| e.ok().map(|e| e.path())).collect();
    nodes.sort();

    let mut found = Vec::new();
    for node in nodes {
        let Some(name) = node.file_name().and_then(|s| s.to_str()) else {
            continue;
        };
        let vendor = fs::read_to_string(node.join("device/vendor"))
            .unwrap_or_default()
            .trim()
            .to_string();
        let model = fs::read_to_string(node.join("device/model"))
            .unwrap_or_default()
            .trim()
            .to_string();
        let combined = format!("{vendor} {model}").to_ascii_uppercase();
        if !DROBO_VENDOR_MARKERS.iter().any(|m| combined.contains(m)) {
            continue;
        }
        let dev_path = dev_root.join(name);
        let readable = {
            let mut opts = std::fs::OpenOptions::new();
            opts.read(true);
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                opts.custom_flags(libc::O_NONBLOCK);
            }
            opts.open(&dev_path).is_ok()
        };
        found.push(DiscoveredDroboSg {
            path: dev_path,
            vendor,
            model,
            readable,
        });
    }
    found
}

// ---------------------------------------------------------------------------
// Pure-Rust Drobo SCSI Mode Page 0x3A Parsers (Byte-Verified against drobo_das.py)
// ---------------------------------------------------------------------------

fn clean_ascii(raw: &[u8]) -> String {
    let end = raw.iter().position(|&b| b == 0).unwrap_or(raw.len());
    String::from_utf8_lossy(&raw[..end]).trim().to_string()
}

fn be_u16(b: &[u8], off: usize) -> u16 {
    u16::from_be_bytes([b[off], b[off + 1]])
}

fn be_u32(b: &[u8], off: usize) -> u32 {
    u32::from_be_bytes([b[off], b[off + 1], b[off + 2], b[off + 3]])
}

fn be_u64(b: &[u8], off: usize) -> u64 {
    u64::from_be_bytes([
        b[off],
        b[off + 1],
        b[off + 2],
        b[off + 3],
        b[off + 4],
        b[off + 5],
        b[off + 6],
        b[off + 7],
    ])
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct InquiryInfo {
    pub vendor: String,
    pub product: String,
    pub revision: String,
}

pub fn parse_inquiry(data: &[u8]) -> InquiryInfo {
    if data.len() < 36 {
        return InquiryInfo::default();
    }
    InquiryInfo {
        vendor: clean_ascii(&data[8..16]),
        product: clean_ascii(&data[16..32]),
        revision: clean_ascii(&data[32..36]),
    }
}

pub fn parse_vpd_serial(data: &[u8]) -> String {
    if data.len() < 4 {
        return String::new();
    }
    let plen = data[3] as usize;
    let end = (4 + plen).min(data.len());
    clean_ascii(&data[4..end])
}

/// Parse Subpage `0x15` (`ESALUNIdentity` — `HAManager::GetLunIdentity` in 5D FW `4.2.3` @ `0x123284`
/// & 5N FW `4.2.1` @ `0x10de3c`): `[0..4]` mode-page header, `[4..8]` flags/LUN/LUN ID, `[8..33]`
/// 25-byte NUL-terminated chassis serial from `HRManager::getSerialNumber()`.
///
/// Preferred over SCSI VPD `0x80` on USB-attached 5D units because `usbTgtMscInit` overwrites byte 1
/// (`'R'` -> `'0'`, e.g. `DRB...` -> `D0B...`) in the USB serial string for USB MSC hex compliance.
pub fn parse_lun_identity_15_serial(page: &[u8]) -> String {
    if page.len() < 12 {
        return String::new();
    }
    let end = page.len().min(33);
    let serial = clean_ascii(&page[8..end]);
    if serial.len() >= 4
        && serial
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
    {
        serial
    } else {
        String::new()
    }
}

pub fn extract_mode_page_3a(raw: &[u8], subpage: u8) -> Vec<u8> {
    if raw.len() < 4 {
        return Vec::new();
    }
    if raw.len() >= 12 {
        let bd_len = be_u16(raw, 6) as usize;
        let off = 8 + bd_len;
        if off + 4 <= raw.len()
            && (raw[off] == DROBO_MODE_PAGE_SPF || raw[off] == DROBO_MODE_PAGE)
            && raw[off + 1] == subpage
        {
            let plen = be_u16(raw, off + 2) as usize;
            let end = if plen > 0 {
                (off + 4 + plen).min(raw.len())
            } else {
                raw.len()
            };
            return raw[off..end].to_vec();
        }
    }
    if (raw[0] == DROBO_MODE_PAGE_SPF || raw[0] == DROBO_MODE_PAGE) && raw[1] == subpage {
        let plen = be_u16(raw, 2) as usize;
        let end = if plen > 0 {
            (4 + plen).min(raw.len())
        } else {
            raw.len()
        };
        return raw[..end].to_vec();
    }
    if let Some(idx) = raw
        .windows(2)
        .position(|w| w[0] == DROBO_MODE_PAGE_SPF && w[1] == subpage)
    {
        if idx + 4 <= raw.len() {
            let plen = be_u16(raw, idx + 2) as usize;
            let end = if plen > 0 {
                (idx + 4 + plen).min(raw.len())
            } else {
                raw.len()
            };
            return raw[idx..end].to_vec();
        }
    }
    Vec::new()
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DasConfig01 {
    pub slot_count: usize,
    pub max_luns: u8,
    pub max_lun_bytes: u64,
}

pub fn parse_config_01(page: &[u8]) -> DasConfig01 {
    if page.len() < 14 {
        return DasConfig01 {
            slot_count: 5,
            max_luns: 1,
            max_lun_bytes: 0,
        };
    }
    let sc = if (1..=12).contains(&page[4]) {
        page[4] as usize
    } else if (1..=12).contains(&page[5]) {
        page[5] as usize
    } else {
        5
    };
    DasConfig01 {
        slot_count: sc,
        max_luns: page[5],
        max_lun_bytes: be_u64(page, 6),
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DasCapacity02 {
    pub free: u64,
    pub used: u64,
    pub total: u64,
    pub unallocated: u64,
}

pub fn parse_capacity_02(page: &[u8]) -> DasCapacity02 {
    if page.len() < 28 {
        return DasCapacity02::default();
    }
    DasCapacity02 {
        free: be_u64(page, 4),
        used: be_u64(page, 12),
        total: be_u64(page, 20),
        unallocated: if page.len() >= 36 { be_u64(page, 28) } else { 0 },
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct DasSlotInfo {
    pub slot_num: usize,
    pub capacity_bytes: u64,
    pub status: BayStatus,
    pub make: String,
    pub drive_fw: String,
    pub drive_serial: String,
    pub drive_temp_c: Option<u8>,
    pub error_count: u16,
    pub disk_state: u32,
    pub drive_type: u8,
    pub ssd_life_pct: Option<u8>,
    pub rpm_code: u8,
}

fn format_vendor_model(vendor_raw: &[u8], model_raw: &[u8]) -> String {
    let v = clean_ascii(vendor_raw);
    let m = clean_ascii(model_raw);
    if v.is_empty() {
        m
    } else if m.is_empty() {
        v
    } else if m.to_ascii_uppercase().starts_with(&v.to_ascii_uppercase()) {
        m
    } else {
        format!("{v} {m}")
    }
}

fn decode_slot_status(status_byte: u8, capacity: u64) -> BayStatus {
    if (status_byte & 0x80) != 0 || (capacity == 0 && matches!(status_byte, 0x00 | 0x08 | 0x80)) {
        return BayStatus::Empty;
    }
    match status_byte & 0x0F {
        0x00 | 0x03 => BayStatus::Healthy,
        0x02 | 0x04 => BayStatus::Warning,
        0x01 | 0x06 | 0x07 => BayStatus::Pulled,
        _ => {
            if capacity > 0 {
                BayStatus::Healthy
            } else {
                BayStatus::Empty
            }
        }
    }
}

pub fn parse_slots_03(page: &[u8]) -> Vec<DasSlotInfo> {
    if page.len() < 5 {
        return Vec::new();
    }
    let count = (page[4] as usize).min(12);
    let mut off = 5usize;
    let mut out = Vec::with_capacity(count);
    for _ in 0..count {
        if off + 2 > page.len() {
            break;
        }
        let rec_len = be_u16(page, off) as usize;
        let rec_end = off + 2 + rec_len;
        if rec_len < 20 || rec_end > page.len() {
            break;
        }
        let rec = &page[off + 2..rec_end];
        let slot_num = rec[0] as usize;
        let phys_cap = be_u64(rec, 1);
        let status_b = rec[17];
        // Verified on real Drobo 5D firmware 4.2.3 (70-byte SlotInfo record):
        //   rec[18..26]  = 8-byte vendor (often blank spaces on Seagate, e.g. "WDC     " on WD)
        //   rec[26..42]  = 16-byte drive model (e.g. "ST4000VN000-1H41")
        //   rec[42..58]  = 16-byte interface string (e.g. "SATA            ")
        //   rec[58..70]  = 12-byte short model echo (not firmware)
        let make = if rec.len() >= 42 {
            let iface = if rec.len() >= 58 {
                clean_ascii(&rec[42..58]).to_ascii_uppercase()
            } else {
                String::new()
            };
            if matches!(iface.as_str(), "SATA" | "SAS" | "MSATA" | "SSD" | "USB") {
                format_vendor_model(&rec[18..26], &rec[26..42])
            } else {
                clean_ascii(&rec[18..rec.len().min(50)])
            }
        } else {
            String::new()
        };
        out.push(DasSlotInfo {
            slot_num,
            capacity_bytes: phys_cap,
            status: decode_slot_status(status_b, phys_cap),
            make,
            drive_fw: String::new(),
            drive_serial: String::new(),
            drive_temp_c: None,
            error_count: 0,
            disk_state: 0,
            drive_type: 0,
            ssd_life_pct: None,
            rpm_code: 0,
        });
        off = rec_end;
    }
    out
}

/// Parse Subpage `0x35` (`ESASlotInfo2` — byte-verified 108/108 bytes from ARM32 disassembly of
/// `HAManager::GetSlotInfo2` in Drobo 5D FW `4.2.3` @ `0x13bed0` & Drobo 5N FW `4.2.1` @ `0x11bac8`).
///
/// Header (12 B): `+0x00=0x7A`, `+0x01=0x35`, `+0x02..0x03=payload_len (u16 BE)`,
/// `+0x04..0x05=total_len (u16 LE)`, `+0x06=ver (1)`, `+0x08=slot_count`, `+0x09=stride (0x6C=108)`.
/// Per-slot record (108 B):
/// - `+0x00` `u8`: slot number (`0..4` SATA bays, `5` mSATA cache)
/// - `+0x01` `u8`: LED/status byte (`bit 7 = 0x80` set when empty or unallocated)
/// - `+0x02..0x03` `u16 BE`: `ErrorPolicy::GetErrorCount`
/// - `+0x04..0x07` `u32 BE`: `diskState` (`0x01`=block err, `0x02`=timeout/start err, `0x03`=failed,
///   `0x10`=data bay, `0x20`=cache/fast tier, `0x80000000`=expunged)
/// - `+0x08` `u8`: `driveType` (`0`=SATA HDD, `1`=SAS HDD, `2`=SATA SSD, `3`=SAS SSD, `4`=mSATA Cache)
/// - `+0x09` `u8`: true SMART `0xC2` temperature in °C (`DiskManager::GetCachedTemperature`)
/// - `+0x0A` `u8`: SSD life remaining `0..100`% (`DiskManager::GetDrivesLifeRemaining`; `100` for HDDs)
/// - `+0x0B` `u8`: spindle speed code (`0`=unknown, `1`=SSD, `>=2` => `code * 200` RPM)
/// - `+0x0C..0x37` `char[44]`: `DiskIdentifier::GetModelString` (40 B ATA IDENTIFY model + NUL pad)
/// - `+0x38..0x43` `char[12]`: `DiskIdentifier::GetRevisionString` (8 B ATA IDENTIFY firmware rev)
/// - `+0x44..0x5B` `char[24]`: `DiskIdentifier::GetSerialNumString` (20 B ATA IDENTIFY serial)
/// - `+0x5C..0x63` `u64 BE`: physical drive capacity in bytes (`GetDriveCapacity << 9`)
/// - `+0x64..0x6B` `u64 BE`: reserved (always zeroed in firmware)
pub fn parse_slots_35(page: &[u8]) -> Vec<DasSlotInfo> {
    if page.len() < 12 {
        return Vec::new();
    }
    let count = (page[8] as usize).min(12);
    let stride = page[9] as usize;
    if stride < 100 {
        return Vec::new();
    }
    let mut out = Vec::with_capacity(count);
    for i in 0..count {
        let start = 12 + i * stride;
        let end = start + stride;
        if end > page.len() {
            break;
        }
        let rec = &page[start..end];
        let slot_num = rec[0] as usize;
        let status_b = rec[1];
        let error_count = be_u16(rec, 2);
        let disk_state = be_u32(rec, 4);
        let drive_type = rec[8];
        let temp_raw = rec[9];
        let ssd_life_raw = rec[10];
        let rpm_code = rec[11];
        let phys_cap = be_u64(rec, 92);
        let mut status = decode_slot_status(status_b, phys_cap);
        if status != BayStatus::Empty && (disk_state & 0x8000_0000) != 0 {
            status = BayStatus::Warning;
        }
        // Handle both 8B-vendor + 16B-model (SAS/legacy) and 40B single-string ATA IDENTIFY models.
        let make = {
            let full = clean_ascii(&rec[12..56]);
            if full.len() > 24 && !full.contains("SAS") && !full.contains("SATA") {
                full
            } else {
                let vm = format_vendor_model(&rec[12..20], &rec[20..36]);
                if vm.is_empty() { full } else { vm }
            }
        };
        let drive_fw = clean_ascii(&rec[56..68]);
        let drive_serial = clean_ascii(&rec[68..92]);
        let drive_temp_c = (status != BayStatus::Empty && (1..110).contains(&temp_raw))
            .then_some(temp_raw);
        let ssd_life_pct = (status != BayStatus::Empty && ssd_life_raw <= 100)
            .then_some(ssd_life_raw);
        out.push(DasSlotInfo {
            slot_num,
            capacity_bytes: phys_cap,
            status,
            make,
            drive_fw,
            drive_serial,
            drive_temp_c,
            error_count,
            disk_state,
            drive_type,
            ssd_life_pct,
            rpm_code,
        });
    }
    out
}

pub fn parse_settings_05_name(page: &[u8]) -> String {
    if page.len() < 12 {
        return String::new();
    }
    let end = page.len().min(42);
    clean_ascii(&page[10..end])
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DasFirmware08 {
    pub version: String,
    pub build_date: String,
    pub arch: String,
}

pub fn parse_firmware_08(page: &[u8]) -> DasFirmware08 {
    if page.len() < 0x40 {
        return DasFirmware08 {
            version: "?".into(),
            ..Default::default()
        };
    }
    let major = page[4];
    let minor = page[5];
    let build = be_u16(page, 6);
    let build_date = clean_ascii(&page[0x0A..0x2A]);
    let arch = clean_ascii(&page[0x2A..0x3A]);
    let mut ver = clean_ascii(&page[0x3A..page.len().min(0xBA)]);
    if ver.is_empty() {
        ver = format!("{major}.{minor}.{build}");
    }
    DasFirmware08 {
        version: ver,
        build_date,
        arch,
    }
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DasStatus09 {
    pub status_bits: u32,
    pub relayout_count: u32,
}

pub fn parse_status_09(page: &[u8]) -> DasStatus09 {
    if page.len() < 16 {
        return DasStatus09::default();
    }
    DasStatus09 {
        status_bits: be_u32(page, 4),
        relayout_count: be_u32(page, 12),
    }
}

pub fn parse_options_0b_ddr(page: &[u8]) -> bool {
    if page.len() < 8 {
        return false;
    }
    (be_u32(page, 4) & 0x0000_0005) != 0
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct DasSysStatus33 {
    pub uptime_s: Option<u32>,
    pub temperature_c: Option<u32>,
}

pub fn parse_sys_status_33(page: &[u8]) -> DasSysStatus33 {
    if page.len() < 16 {
        return DasSysStatus33::default();
    }
    let up = be_u32(page, 8);
    let temp = be_u32(page, 12);
    DasSysStatus33 {
        uptime_s: (up < 1_000_000_000).then_some(up),
        temperature_c: (1..120).contains(&temp).then_some(temp),
    }
}

pub fn infer_ddr(slots: &[DasSlotInfo], cap_total: u64, flag_ddr: bool) -> bool {
    if flag_ddr {
        return true;
    }
    let mut data_caps: Vec<u64> = slots
        .iter()
        .filter(|s| s.capacity_bytes > 0 && s.slot_num != 5)
        .map(|s| s.capacity_bytes)
        .collect();
    data_caps.sort_unstable();
    if data_caps.len() >= 3 && cap_total > 0 {
        let sdr_gross: u64 = data_caps[..data_caps.len() - 1]
            .iter()
            .copied()
            .fold(0u64, u64::saturating_add);
        let ddr_gross: u64 = data_caps[..data_caps.len() - 2]
            .iter()
            .copied()
            .fold(0u64, u64::saturating_add);
        if ddr_gross > 0
            && (cap_total as f64) <= (ddr_gross as f64) * 1.02
            && (sdr_gross as f64) >= (ddr_gross as f64) * 1.25
        {
            return true;
        }
    }
    false
}

// ---------------------------------------------------------------------------
// Live Read-Only Provider Wrapper (Caches polls cleanly for 2s)
// ---------------------------------------------------------------------------

pub struct PhysicalDrobo5dProvider {
    transport: Box<dyn ScsiReadOnlyTransport>,
    cached: Option<(Instant, PoolSnapshot)>,
    events: Vec<LogEvent>,
    poll_count: u64,
}

impl PhysicalDrobo5dProvider {
    pub fn new(transport: Box<dyn ScsiReadOnlyTransport>) -> Self {
        let label = transport.device_label().to_string();
        let mut prov = Self {
            transport,
            cached: None,
            events: Vec::new(),
            poll_count: 0,
        };
        prov.push_event(
            LogLevel::Info,
            "SG_IO",
            format!("Attached physical Drobo DAS ({label}) strictly READ-ONLY (INQUIRY + Mode Sense 0x3A only)."),
        );
        prov
    }

    pub fn display_name(&self) -> String {
        self.cached
            .as_ref()
            .map(|(_, s)| s.name.clone())
            .unwrap_or_else(|| format!("Drobo DAS ({})", self.transport.device_label()))
    }

    fn push_event(&mut self, level: LogLevel, tag: &str, message: impl Into<String>) {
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
        if self.events.len() > 80 {
            let drain = self.events.len() - 80;
            self.events.drain(..drain);
        }
    }

    pub fn log_guard_block(&mut self, action_desc: &str) {
        self.push_event(
            LogLevel::Error,
            "GUARD",
            format!("Blocked {action_desc}: physical Drobo 5D provider is strictly read-only (zero write opcodes)."),
        );
        if let Some((_, ref mut snap)) = self.cached {
            snap.events = self.events.clone();
        }
    }

    fn query_mode_3a(&self, subpage: u8, alloc_len: u16) -> Vec<u8> {
        match self
            .transport
            .execute(ReadOnlyScsiCmd::ModeSense3a { subpage, alloc_len })
        {
            Ok(raw) => extract_mode_page_3a(&raw, subpage),
            Err(_) => Vec::new(),
        }
    }

    /// Return a fresh (or 2s-cached) [`PoolSnapshot`] queried strictly read-only from the Drobo.
    pub fn snapshot(&mut self) -> PoolSnapshot {
        if let Some((at, ref snap)) = self.cached {
            if at.elapsed() < CACHE_TTL {
                return snap.clone();
            }
        }
        let t0 = Instant::now();
        let inq_res = self.transport.execute(ReadOnlyScsiCmd::InquiryStandard);
        let inq_ok = inq_res.is_ok();
        let inq = inq_res.map(|r| parse_inquiry(&r)).unwrap_or_default();
        // Fast-fail if INQUIRY itself errors (avoids waiting through 10+ Mode Sense timeouts on an offline unit).
        let (serial, p01, p02, p03, p35, p05, p08, p09, p0b, p33) = if inq_ok {
            let p15 = self.query_mode_3a(0x15, 64);
            let serial_15 = parse_lun_identity_15_serial(&p15);
            let serial = if !serial_15.is_empty() {
                serial_15
            } else {
                self.transport
                    .execute(ReadOnlyScsiCmd::InquiryVpdSerial)
                    .map(|r| parse_vpd_serial(&r))
                    .unwrap_or_default()
            };
            (
                serial,
                self.query_mode_3a(0x01, 64),
                self.query_mode_3a(0x02, 128),
                self.query_mode_3a(0x03, 1024),
                self.query_mode_3a(0x35, 1024),
                self.query_mode_3a(0x05, 128),
                self.query_mode_3a(0x08, 512),
                self.query_mode_3a(0x09, 64),
                self.query_mode_3a(0x0B, 64),
                self.query_mode_3a(0x33, 64),
            )
        } else {
            (
                String::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
                Vec::new(),
            )
        };
        let any_mode_ok = !p01.is_empty()
            || !p02.is_empty()
            || !p03.is_empty()
            || !p35.is_empty()
            || !p08.is_empty()
            || !p09.is_empty();
        let scsi_unreachable = !inq_ok;
        let telemetry_missing = inq_ok && !any_mode_ok;

        let cfg = parse_config_01(&p01);
        let cap = parse_capacity_02(&p02);
        let mut raw_slots = parse_slots_03(&p03);
        let ext_slots = parse_slots_35(&p35);
        // Enrich SlotInfo (`0x03`) with extended per-drive serial, firmware, and temp (`0x35`).
        if !ext_slots.is_empty() {
            if raw_slots.is_empty() {
                raw_slots = ext_slots;
            } else {
                for ext in ext_slots {
                    if let Some(base) = raw_slots.iter_mut().find(|s| s.slot_num == ext.slot_num) {
                        if !ext.make.is_empty() {
                            base.make = ext.make;
                        }
                        if !ext.drive_fw.is_empty() {
                            base.drive_fw = ext.drive_fw;
                        }
                        if !ext.drive_serial.is_empty() {
                            base.drive_serial = ext.drive_serial;
                        }
                        if ext.drive_temp_c.is_some() {
                            base.drive_temp_c = ext.drive_temp_c;
                        }
                    }
                }
            }
        }
        let dev_name = parse_settings_05_name(&p05);
        let fw = parse_firmware_08(&p08);
        let st09 = parse_status_09(&p09);
        let ddr_flag = parse_options_0b_ddr(&p0b);
        let sys33 = parse_sys_status_33(&p33);
        let elapsed_ms = t0.elapsed().as_secs_f64() * 1000.0;

        let ddr = infer_ddr(&raw_slots, cap.total, ddr_flag);
        let redundancy = if ddr { 2usize } else { 1usize };

        // Drobo 5D / 5D3 / 5N / 5N2 report `slot_count = 6`: 5 front SATA bays (`0..4`) +
        // 1 underside mSATA accelerator slot (`5`). Render 5 front bays and report mSATA separately.
        let prod_upper = inq.product.to_ascii_uppercase();
        let is_five_bay_with_msata = cfg.slot_count == 6
            || prod_upper.starts_with("5D")
            || prod_upper.starts_with("5N")
            || prod_upper.starts_with("5C")
            || prod_upper.contains(" 5D");
        let chassis = if is_five_bay_with_msata {
            ChassisKind::FiveBay
        } else {
            match cfg.slot_count.clamp(4, 12) {
                0..=4 => ChassisKind::FourBay,
                5 => ChassisKind::FiveBay,
                6..=8 => ChassisKind::EightBay,
                _ => ChassisKind::TwelveBay,
            }
        };
        let msata_bytes = if is_five_bay_with_msata {
            raw_slots
                .iter()
                .find(|s| s.slot_num == 5 && s.capacity_bytes > 0)
                .map(|s| s.capacity_bytes)
        } else {
            None
        };

        let mut bays = Vec::with_capacity(chassis.bay_count());
        let mut raw_bytes_sum = 0u64;
        let mut present_disks = 0usize;
        for idx in 0..chassis.bay_count() {
            if let Some(s) = raw_slots.iter().find(|s| s.slot_num == idx) {
                raw_bytes_sum = raw_bytes_sum.saturating_add(s.capacity_bytes);
                if matches!(s.status, BayStatus::Healthy | BayStatus::Warning) {
                    present_disks += 1;
                }
                let model = (!s.make.is_empty()).then(|| s.make.clone());
                let mut detail_parts = Vec::new();
                if !s.drive_serial.is_empty() {
                    detail_parts.push(format!("S/N {}", s.drive_serial));
                }
                if !s.drive_fw.is_empty() {
                    detail_parts.push(format!("FW {}", s.drive_fw));
                }
                if let Some(t) = s.drive_temp_c {
                    detail_parts.push(format!("{t} °C"));
                }
                let drive_detail = (!detail_parts.is_empty()).then(|| detail_parts.join(" · "));
                bays.push(BaySlot {
                    index: idx,
                    disk_uuid: drive_detail,
                    drive_model: model,
                    size_bytes: s.capacity_bytes,
                    total_chunks: 0,
                    used_chunks: 0,
                    status: s.status,
                    bitrot_chunks: 0,
                    healed_chunks: 0,
                });
            } else {
                bays.push(BaySlot {
                    index: idx,
                    disk_uuid: None,
                    drive_model: None,
                    size_bytes: 0,
                    total_chunks: 0,
                    used_chunks: 0,
                    status: BayStatus::Empty,
                    bitrot_chunks: 0,
                    healed_chunks: 0,
                });
            }
        }

        let parity_bytes = raw_bytes_sum
            .saturating_sub(cap.total)
            .saturating_sub(cap.unallocated);
        let capacity = CapacityBreakdown {
            raw_bytes: raw_bytes_sum,
            usable_bytes: cap.total,
            used_bytes: cap.used.min(cap.total),
            free_bytes: cap.free,
            parity_bytes,
            beyond_reach_bytes: cap.unallocated,
            supported: present_disks >= redundancy + 1,
        };
        let capacity_leds = if cap.total == 0 {
            0
        } else {
            let frac = (cap.used as f64 / cap.total as f64).clamp(0.0, 1.0);
            ((frac * 10.0).ceil() as usize).clamp(if cap.used > 0 { 1 } else { 0 }, 10)
        };

        let mut tel_parts = vec![format!("FW {}", fw.version)];
        if !serial.is_empty() {
            tel_parts.push(format!("S/N {serial}"));
        }
        if let Some(temp) = sys33.temperature_c {
            tel_parts.push(format!("{temp} °C"));
        }
        if let Some(up) = sys33.uptime_s {
            let days = up / 86400;
            let hrs = (up % 86400) / 3600;
            tel_parts.push(format!("up {days}d {hrs}h"));
        }
        if let Some(msata) = msata_bytes {
            tel_parts.push(format!("mSATA {}", format_bytes(msata)));
        }
        tel_parts.push(self.transport.device_label().to_string());
        let telemetry_summary = tel_parts.join(" · ");

        let status_page_ok = p09.len() >= 16;
        let (hlevel, headline) = if scsi_unreachable {
            (
                HealthLevel::Critical,
                format!(
                    "Physical Drobo OFFLINE / SCSI read error on {} (check USB/power or permissions).",
                    self.transport.device_label()
                ),
            )
        } else if telemetry_missing {
            (
                HealthLevel::Critical,
                format!(
                    "Physical Drobo telemetry unavailable — Mode Page 0x3A read failed on {} (INQUIRY responded only).",
                    self.transport.device_label()
                ),
            )
        } else if !status_page_ok {
            (
                HealthLevel::Warning,
                format!(
                    "Physical Drobo partial telemetry — status page 0x09 unavailable ({telemetry_summary})."
                ),
            )
        } else if (st09.status_bits & 0x0000_0004) != 0 {
            (
                HealthLevel::Critical,
                format!("Physical Drobo CRITICAL — check bays immediately ({telemetry_summary})."),
            )
        } else if (st09.status_bits & 0x0000_0010) != 0 {
            (
                HealthLevel::Warning,
                format!("Physical Drobo reports no drives seated ({telemetry_summary})."),
            )
        } else if (st09.status_bits & 0x0000_0002) != 0 || st09.relayout_count > 0 {
            (
                HealthLevel::Warning,
                format!(
                    "Physical Drobo warning / relayout active ({} blocks) · read-only monitor.",
                    st09.relayout_count
                ),
            )
        } else {
            (
                HealthLevel::ReadOnly,
                format!(
                    "Live physical Drobo healthy ({} / {}, {}). Strictly read-only telemetry.",
                    format_bytes(cap.used),
                    format_bytes(cap.total),
                    redundancy_name(redundancy)
                ),
            )
        };

        self.poll_count += 1;
        if self.poll_count == 1 {
            self.push_event(
                LogLevel::Ok,
                "5D-RO",
                format!(
                    "Live SCSI Mode Page 0x3A read in {:.1} ms: {present_disks} drive(s), {}, {}.",
                    elapsed_ms,
                    redundancy_name(redundancy),
                    telemetry_summary
                ),
            );
        }

        let model_name = if !inq.product.is_empty() {
            if !inq.vendor.is_empty()
                && !inq
                    .product
                    .to_ascii_uppercase()
                    .starts_with(&inq.vendor.to_ascii_uppercase())
            {
                format!("{} {}", inq.vendor, inq.product)
            } else {
                inq.product
            }
        } else {
            "Drobo 5D (DAS)".to_string()
        };
        let name = if !dev_name.is_empty() {
            if dev_name.eq_ignore_ascii_case("Drobo") && model_name.starts_with("Drobo ") {
                model_name.clone()
            } else {
                dev_name
            }
        } else {
            model_name.clone()
        };

        let snap = PoolSnapshot {
            name,
            model_name,
            pmu_name: format!("SCSI {}", fw.version),
            chassis,
            mode: PoolMode::PhysicalReadOnly,
            allow_demo_actions: false,
            dir_display: self.transport.device_label().to_string(),
            bays,
            summary: PoolSummaryDto {
                pool_uuid: if serial.is_empty() {
                    "physical-das".into()
                } else {
                    serial
                },
                generation: self.poll_count,
                redundancy: redundancy as i32,
                configured_redundancy: redundancy,
                redundancy_name: format!("{} (Physical BeyondRAID)", redundancy_name(redundancy)),
                block_size: 4096,
                virtual_size: cfg.max_lun_bytes.max(cap.total),
                usable_capacity: cap.total,
                present_disks,
                known_disks: present_disks,
                allocated_stripes: 0,
                logical_allocated_bytes: cap.used.min(cap.total),
                metadata_bytes: 0,
                per_disk_used_chunks: BTreeMap::new(),
            },
            capacity,
            relayout_options: vec![(1, capacity), (2, capacity)],
            health: HealthVerdict {
                level: hlevel,
                headline,
            },
            capacity_leds,
            total_rot_detected: 0,
            total_rot_healed: 0,
            last_scrub_chunks: 0,
            last_op_ms: Some(elapsed_ms),
            telemetry_summary: Some(telemetry_summary),
            events: self.events.clone(),
        };
        self.cached = Some((Instant::now(), snap.clone()));
        snap
    }
}

// ---------------------------------------------------------------------------
// Offline Synthetic Drobo 5D Transport (for 100% offline tests & `--demo-5d`)
// ---------------------------------------------------------------------------

/// Authentic byte-for-byte Mode Page `0x3A` synthetic Drobo 5D responder (zero real hardware!).
pub struct MockDrobo5dTransport {
    label: String,
    name: String,
    serial: String,
    fw_version: String,
    temp_c: u32,
    uptime_s: u32,
    ddr: bool,
    slots: Vec<(u8, u64, u8, &'static str, &'static str)>,
    used_bytes: u64,
    total_bytes: u64,
    unallocated_bytes: u64,
}

impl MockDrobo5dTransport {
    pub fn sample_5d() -> Self {
        const TB: u64 = 1_000_000_000_000;
        Self {
            label: "mock:///dev/sg-demo-5d".into(),
            name: "Drobo 5D (Live Sim)".into(),
            serial: "DRB1605A01234".into(),
            fw_version: "4.2.3 [8.133.116022]".into(),
            temp_c: 34,
            uptime_s: 14 * 86400 + 6 * 3600,
            ddr: false,
            slots: vec![
                (0, 4 * TB, 0x03, "WDC WD40EFRX-68WT0N0", "82.00A82"),
                (1, 4 * TB, 0x03, "WDC WD40EFRX-68WT0N0", "82.00A82"),
                (2, 4 * TB, 0x03, "ST4000VN008-2DR166", "SC60"),
                (3, 8 * TB, 0x03, "ST8000VN004-2M2101", "SC60"),
                (4, 0, 0x80, "", ""),
            ],
            used_bytes: 6_400_000_000_000,
            total_bytes: 12_000_000_000_000,
            unallocated_bytes: 4_000_000_000_000,
        }
    }

    fn wrap_mode_sense(subpage: u8, body: &[u8]) -> Vec<u8> {
        let mut out = vec![0u8; 8]; // 8-byte MODE SENSE (10) header (block_desc_len = 0)
        out.push(DROBO_MODE_PAGE_SPF);
        out.push(subpage);
        out.extend_from_slice(&(body.len() as u16).to_be_bytes());
        out.extend_from_slice(body);
        out
    }
}

impl ScsiReadOnlyTransport for MockDrobo5dTransport {
    fn device_label(&self) -> &str {
        &self.label
    }

    fn execute(&self, cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>> {
        match cmd {
            ReadOnlyScsiCmd::InquiryVpdSerial => {
                let s = self.serial.as_bytes();
                let mut out = vec![0x00, 0x80, 0x00, s.len() as u8];
                out.extend_from_slice(s);
                Ok(out)
            }
            ReadOnlyScsiCmd::InquiryStandard => {
                let mut out = vec![0u8; 96];
                out[8..16].copy_from_slice(b"DROBO   ");
                out[16..32].copy_from_slice(b"Drobo 5D        ");
                out[32..36].copy_from_slice(b"4.23");
                Ok(out)
            }
            ReadOnlyScsiCmd::ModeSense3a { subpage: sub, .. } => {
                let body = match sub {
                    0x01 => {
                        let mut b = vec![0u8; 10];
                        b[0] = 6; // 5 front SATA bays + 1 mSATA accelerator slot (matches real Drobo 5D)
                        b[1] = 1;
                        b[2..10].copy_from_slice(&(64u64 << 40).to_be_bytes());
                        b
                    }
                    0x02 => {
                        let free = self.total_bytes.saturating_sub(self.used_bytes);
                        let mut b = Vec::with_capacity(32);
                        b.extend_from_slice(&free.to_be_bytes());
                        b.extend_from_slice(&self.used_bytes.to_be_bytes());
                        b.extend_from_slice(&self.total_bytes.to_be_bytes());
                        b.extend_from_slice(&self.unallocated_bytes.to_be_bytes());
                        b
                    }
                    0x03 => {
                        let mut b = vec![self.slots.len() as u8];
                        for &(slot, cap, st, make, fw) in &self.slots {
                            let mut rec = vec![0u8; 70];
                            rec[0] = slot;
                            rec[1..9].copy_from_slice(&cap.to_be_bytes());
                            rec[17] = st;
                            let mb = make.as_bytes();
                            rec[18..18 + mb.len().min(32)].copy_from_slice(&mb[..mb.len().min(32)]);
                            let fb = fw.as_bytes();
                            rec[50..50 + fb.len().min(16)].copy_from_slice(&fb[..fb.len().min(16)]);
                            b.extend_from_slice(&(rec.len() as u16).to_be_bytes());
                            b.extend_from_slice(&rec);
                        }
                        b
                    }
                    0x05 => {
                        let mut b = vec![0u8; 38];
                        let nb = self.name.as_bytes();
                        b[6..6 + nb.len().min(32)].copy_from_slice(&nb[..nb.len().min(32)]);
                        b
                    }
                    0x08 => {
                        let mut b = vec![0u8; 0xC0];
                        b[0] = 4;
                        b[1] = 2;
                        b[2..4].copy_from_slice(&3u16.to_be_bytes());
                        let vb = self.fw_version.as_bytes();
                        b[0x36..0x36 + vb.len().min(64)].copy_from_slice(&vb[..vb.len().min(64)]);
                        b
                    }
                    0x09 => vec![0u8; 12],
                    0x0B => {
                        let flags: u32 = if self.ddr { 0x01 } else { 0x00 };
                        flags.to_be_bytes().to_vec()
                    }
                    0x33 => {
                        let mut b = vec![0u8; 12];
                        b[4..8].copy_from_slice(&self.uptime_s.to_be_bytes());
                        b[8..12].copy_from_slice(&self.temp_c.to_be_bytes());
                        b
                    }
                    0x35 => {
                        let total_len = (12 + self.slots.len() * 108) as u16;
                        let mut b = vec![0u8; 8 + self.slots.len() * 108];
                        b[0..2].copy_from_slice(&total_len.to_le_bytes());
                        b[2] = 1; // struct format version 1
                        b[4] = self.slots.len() as u8;
                        b[5] = 108;
                        for (idx, &(slot, cap, st, make, fw)) in self.slots.iter().enumerate() {
                            let rec = &mut b[8 + idx * 108..8 + (idx + 1) * 108];
                            rec[0] = slot;
                            rec[1] = st;
                            if cap > 0 {
                                rec[4..8].copy_from_slice(&0x0000_0010u32.to_be_bytes()); // data bay
                                rec[8] = 0; // SATA HDD
                                rec[9] = 29; // SMART 0xC2 temp_c
                                rec[10] = 100; // HDD default life_remaining_pct
                                rec[11] = 27; // 5400 RPM (5400 / 200)
                            }
                            let (vendor, model) = make
                                .split_once(' ')
                                .map(|(v, m)| (v, m))
                                .unwrap_or(("", make));
                            let vb = vendor.as_bytes();
                            rec[12..12 + vb.len().min(8)].copy_from_slice(&vb[..vb.len().min(8)]);
                            let mb = model.as_bytes();
                            rec[20..20 + mb.len().min(16)].copy_from_slice(&mb[..mb.len().min(16)]);
                            let fb = fw.as_bytes();
                            rec[56..56 + fb.len().min(12)].copy_from_slice(&fb[..fb.len().min(12)]);
                            if cap > 0 {
                                let sn = format!("SIM5D000{slot}");
                                rec[68..68 + sn.len()].copy_from_slice(sn.as_bytes());
                            }
                            rec[92..100].copy_from_slice(&cap.to_be_bytes());
                        }
                        b
                    }
                    _ => Vec::new(),
                };
                Ok(Self::wrap_mode_sense(sub, &body))
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mock_5d_parses_all_mode_page_3a_subpages_accurately() {
        let mut provider = PhysicalDrobo5dProvider::new(Box::new(MockDrobo5dTransport::sample_5d()));
        let snap = provider.snapshot();

        assert_eq!(snap.mode, PoolMode::PhysicalReadOnly);
        assert!(snap.mode.is_read_only());
        assert_eq!(snap.name, "Drobo 5D (Live Sim)");
        assert_eq!(snap.chassis, ChassisKind::FiveBay);
        assert_eq!(snap.bays.len(), 5);
        assert_eq!(snap.summary.present_disks, 4);
        assert_eq!(snap.summary.configured_redundancy, 1); // SDR
        assert_eq!(snap.bays[0].status, BayStatus::Healthy);
        assert_eq!(snap.bays[0].drive_model.as_deref(), Some("WDC WD40EFRX-68WT0N0"));
        assert_eq!(snap.bays[3].size_bytes, 8_000_000_000_000);
        assert_eq!(snap.bays[4].status, BayStatus::Empty);
        assert_eq!(snap.capacity.usable_bytes, 12_000_000_000_000);
        assert_eq!(snap.capacity.used_bytes, 6_400_000_000_000);
        assert_eq!(snap.capacity.beyond_reach_bytes, 4_000_000_000_000);
        let tel = snap.telemetry_summary.unwrap();
        assert!(tel.contains("4.2.3"), "{tel}");
        assert!(tel.contains("DRB1605A01234"), "{tel}");
        assert!(tel.contains("34 °C"), "{tel}");
        assert!(tel.contains("up 14d 6h"), "{tel}");
    }

    #[test]
    fn sysfs_discovery_matches_only_drobo_scsi_generic_nodes() {
        let td = tempfile::tempdir().unwrap();
        let sysfs = td.path().join("sysfs");
        let devs = td.path().join("dev");
        fs::create_dir_all(sysfs.join("sg0/device")).unwrap();
        fs::create_dir_all(sysfs.join("sg1/device")).unwrap();
        fs::create_dir_all(&devs).unwrap();
        fs::write(sysfs.join("sg0/device/vendor"), "ATA     \n").unwrap();
        fs::write(sysfs.join("sg0/device/model"), "Samsung SSD 990\n").unwrap();
        fs::write(sysfs.join("sg1/device/vendor"), "TRUSTED \n").unwrap();
        fs::write(sysfs.join("sg1/device/model"), "Mass Storage    \n").unwrap();
        fs::write(devs.join("sg1"), b"").unwrap();

        let found = discover_drobo_sg_in(&sysfs, &devs);
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].path, devs.join("sg1"));
        assert_eq!(found[0].vendor, "TRUSTED");
        assert!(found[0].readable);
    }

    struct FailingTransport;
    impl ScsiReadOnlyTransport for FailingTransport {
        fn device_label(&self) -> &str {
            "/dev/sg-offline"
        }
        fn execute(&self, _cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>> {
            Err(io::Error::new(io::ErrorKind::BrokenPipe, "USB disconnected"))
        }
    }

    #[test]
    fn unreachable_drobo_reports_critical_not_healthy() {
        let mut prov = PhysicalDrobo5dProvider::new(Box::new(FailingTransport));
        let snap = prov.snapshot();
        assert_eq!(snap.health.level, HealthLevel::Critical);
        assert!(snap.health.headline.contains("OFFLINE"), "{}", snap.health.headline);
    }

    struct InquiryOnlyTransport;
    impl ScsiReadOnlyTransport for InquiryOnlyTransport {
        fn device_label(&self) -> &str {
            "/dev/sg-mode-fail"
        }
        fn execute(&self, cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>> {
            match cmd {
                ReadOnlyScsiCmd::InquiryStandard => {
                    let mut out = vec![0u8; 96];
                    out[8..16].copy_from_slice(b"DROBO   ");
                    out[16..32].copy_from_slice(b"Drobo 5D        ");
                    out[32..36].copy_from_slice(b"4.23");
                    Ok(out)
                }
                ReadOnlyScsiCmd::InquiryVpdSerial => Ok(vec![0x00, 0x80, 0x00, 0x04, b'S', b'N', b'0', b'1']),
                ReadOnlyScsiCmd::ModeSense3a { .. } => {
                    Err(io::Error::new(io::ErrorKind::TimedOut, "Mode Page 0x3A unsupported"))
                }
            }
        }
    }

    #[test]
    fn parse_slots_35_decodes_all_108_byte_fields_accurately() {
        let stride = 108usize;
        let total_len = (12 + 2 * stride) as u16;
        let mut page = vec![0u8; total_len as usize];
        page[0] = DROBO_MODE_PAGE_SPF;
        page[1] = 0x35;
        page[2..4].copy_from_slice(&(total_len - 4).to_be_bytes());
        page[4..6].copy_from_slice(&total_len.to_le_bytes());
        page[6] = 1;
        page[8] = 2;
        page[9] = stride as u8;

        // Slot 0: 7200 RPM SATA HDD with 3 errors, block-err + data-bay flags, 33°C SMART temp
        let r0 = &mut page[12..12 + stride];
        r0[0] = 0;
        r0[1] = 0x03;
        r0[2..4].copy_from_slice(&3u16.to_be_bytes());
        r0[4..8].copy_from_slice(&0x0000_0011u32.to_be_bytes());
        r0[8] = 0; // SATA HDD
        r0[9] = 33; // true SMART temp °C
        r0[10] = 100; // HDD default life remaining
        r0[11] = 36; // 7200 / 200
        r0[12..32].copy_from_slice(b"WDC     WD80EFZX-68U");
        r0[56..64].copy_from_slice(b"83.H0A83");
        r0[68..80].copy_from_slice(b"VK1234567890");
        r0[92..100].copy_from_slice(&8_000_000_000_000u64.to_be_bytes());

        // Slot 5: mSATA Accelerator SSD (type 4, cache flag 0x20, 38°C, 94% life, rpm_code=1)
        let r1 = &mut page[12 + stride..12 + 2 * stride];
        r1[0] = 5;
        r1[1] = 0x03;
        r1[4..8].copy_from_slice(&0x0000_0020u32.to_be_bytes());
        r1[8] = 4; // mSATA Cache
        r1[9] = 38;
        r1[10] = 94;
        r1[11] = 1; // SSD
        r1[12..35].copy_from_slice(b"Samsung SSD 860 EVO mSA");
        r1[56..64].copy_from_slice(b"RVT41B6Q");
        r1[68..83].copy_from_slice(b"S41MNB0K123456A");
        r1[92..100].copy_from_slice(&250_059_350_016u64.to_be_bytes());

        let parsed = parse_slots_35(&page);
        assert_eq!(parsed.len(), 2);
        assert_eq!(parsed[0].slot_num, 0);
        assert_eq!(parsed[0].error_count, 3);
        assert_eq!(parsed[0].disk_state, 0x0000_0011);
        assert_eq!(parsed[0].drive_type, 0);
        assert_eq!(parsed[0].drive_temp_c, Some(33));
        assert_eq!(parsed[0].ssd_life_pct, Some(100));
        assert_eq!(parsed[0].rpm_code, 36);
        assert_eq!(parsed[0].drive_fw, "83.H0A83");
        assert_eq!(parsed[0].drive_serial, "VK1234567890");
        assert_eq!(parsed[0].capacity_bytes, 8_000_000_000_000);

        assert_eq!(parsed[1].slot_num, 5);
        assert_eq!(parsed[1].disk_state, 0x0000_0020);
        assert_eq!(parsed[1].drive_type, 4);
        assert_eq!(parsed[1].drive_temp_c, Some(38));
        assert_eq!(parsed[1].ssd_life_pct, Some(94));
        assert_eq!(parsed[1].rpm_code, 1);
    }

    #[test]
    fn parse_lun_identity_15_serial_prefers_unmodified_chassis_serial_over_usb_vpd() {
        // Synthetic payload matching the Drobo 5D FW 4.2.3 Subpage 0x15 layout (33 bytes total)
        let mut page = vec![0u8; 33];
        page[0] = DROBO_MODE_PAGE_SPF;
        page[1] = 0x15;
        page[2..4].copy_from_slice(&29u16.to_be_bytes());
        page[4] = 0x01;
        page[5] = 0x00;
        page[6..8].copy_from_slice(&0x03E8u16.to_be_bytes());
        page[8..23].copy_from_slice(b"DRB123401700001");
        assert_eq!(parse_lun_identity_15_serial(&page), "DRB123401700001");

        // Short, zeroed, or binary payloads must return empty so callers fall back to VPD 0x80.
        assert_eq!(parse_lun_identity_15_serial(&page[..10]), "");
        assert_eq!(parse_lun_identity_15_serial(&vec![0u8; 33]), "");
        let mut bad = page.clone();
        bad[8..12].copy_from_slice(&[0x60, 0x01, 0xFF, 0xFE]);
        assert_eq!(parse_lun_identity_15_serial(&bad), "");

        // Provider prefers Subpage 0x15 (`DRB...`) over USB-mangled VPD 0x80 (`D0B...`).
        struct UsbMangled5dTransport {
            inner: MockDrobo5dTransport,
            chassis_serial: &'static str,
        }
        impl ScsiReadOnlyTransport for UsbMangled5dTransport {
            fn device_label(&self) -> &str {
                self.inner.device_label()
            }
            fn execute(&self, cmd: ReadOnlyScsiCmd) -> io::Result<Vec<u8>> {
                match cmd {
                    ReadOnlyScsiCmd::ModeSense3a { subpage: 0x15, .. } => {
                        let mut body = vec![0u8; 29];
                        body[0] = 0x01;
                        body[2..4].copy_from_slice(&0x03E8u16.to_be_bytes());
                        let sb = self.chassis_serial.as_bytes();
                        body[4..4 + sb.len()].copy_from_slice(sb);
                        Ok(MockDrobo5dTransport::wrap_mode_sense(0x15, &body))
                    }
                    other => self.inner.execute(other),
                }
            }
        }
        let mut inner = MockDrobo5dTransport::sample_5d();
        inner.serial = "D0B123401700001".into();
        let mut prov = PhysicalDrobo5dProvider::new(Box::new(UsbMangled5dTransport {
            inner,
            chassis_serial: "DRB123401700001",
        }));
        let tel = prov.snapshot().telemetry_summary.unwrap();
        assert!(tel.contains("S/N DRB123401700001"), "{tel}");
        assert!(!tel.contains("D0B123401700001"), "{tel}");
    }

    #[test]
    fn mode_sense_failure_after_inquiry_reports_critical_not_healthy() {
        let mut prov = PhysicalDrobo5dProvider::new(Box::new(InquiryOnlyTransport));
        let snap = prov.snapshot();
        assert_eq!(snap.health.level, HealthLevel::Critical);
        assert!(
            snap.health.headline.contains("telemetry unavailable"),
            "{}",
            snap.health.headline
        );
    }
}
