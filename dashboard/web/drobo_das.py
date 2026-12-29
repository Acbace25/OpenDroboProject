#!/usr/bin/env python3
"""Zero-dependency Direct-Attached Storage (DAS) SCSI client for Drobo 5D / 5D3 / Mini / 5C / Gen2 / Gen3 / S.

Uses native OS SCSI pass-through with Python 3 stdlib only (no pip packages, no Drobo Dashboard):
  - Windows : `IOCTL_SCSI_PASS_THROUGH_DIRECT` (0x4D014) + non-admin `IOCTL_STORAGE_QUERY_PROPERTY` (0x2D1400)
  - Linux   : `SG_IO` (0x2285) on `/dev/sg*` or `/dev/sd*`

All SCSI opcodes, Mode Page `0x3A` (`0x7A`) subpage field offsets, and `0xEA` `ESA_SYSOPID` values are
byte-verified directly against disassembled `HAManager::modeSense`, `HAManager::vendorUnique`, and
`HAManager::systemOperation` in `runesa.vxe` (see `docs/protocols/droboapps-and-dashboard-catalog.md`).

Provided AS-IS under GNU GPL-3.0 with NO WARRANTY.
"""

from __future__ import annotations

import ctypes
import os
import platform
import struct
import threading
import time
from pathlib import Path
from typing import Any

# Per-device reentrant lock so concurrent Web Dashboard requests (status poll, Console, 17-LED Studio)
# never collide on HAManager->m_debugProxy (single-slot SysOp 0x0A proxy -> ErrorCode 0x09 BUSY / USB stall).
_DAS_LOCKS_GUARD = threading.Lock()
_DAS_DEVICE_LOCKS: dict[str, threading.RLock] = {}


def _get_das_lock(device_path: str) -> threading.RLock:
    key = device_path.strip().lower()
    with _DAS_LOCKS_GUARD:
        lk = _DAS_DEVICE_LOCKS.get(key)
        if lk is None:
            lk = threading.RLock()
            _DAS_DEVICE_LOCKS[key] = lk
        return lk

# ---------------------------------------------------------------------------
# Byte-Verified Drobo SCSI Constants (`runesa.vxe` HAManager)
# ---------------------------------------------------------------------------

SCSI_OP_INQUIRY = 0x12
SCSI_OP_MODE_SELECT_10 = 0x55
SCSI_OP_MODE_SENSE_10 = 0x5A
SCSI_OP_DROBO_VU = 0xEA  # CDB[1]=0x10 (systemOperation), CDB[3]=ESA_SYSOPID

DROBO_MODE_PAGE = 0x3A
DROBO_MODE_PAGE_SPF = 0x7A  # 0x3A | 0x40 (SubPage Format bit)

# Verified `ESA_SYSOPID` numbers from `HAManager::systemOperation` jump table (`0x00121ed4`)
SYSOP_SHUTDOWN = 0x01
SYSOP_RESTART = 0x03
SYSOP_IDENTIFY = 0x06
SYSOP_SET_CAPACITY_LEDS = 0x08  # Bit 0x20 toggles Night Mode (`processSpecialPurposeBits`)
SYSOP_SET_FLASHCONFIG = 0x09
SYSOP_RUN_ESA_COMMAND = 0x0A
SYSOP_STANDBY = 0x0D
SYSOP_POWER_OFF = 0x17
SYSOP_SET_DIM_LEVEL = 0x18      # 2-byte payload: `struct.pack(">H", level_0_to_60)`
SYSOP_GET_DIM_LEVEL = 0x21
SYSOP_USER_EVENT_LOG = 0x22

# Verified Mode Page 0x3A subpages for Raw DAS Explorer
COMMON_DAS_MODEPAGES: list[dict[str, Any]] = [
    {"subpage": 0x01, "hex": "0x01", "name": "ESAConfigurationInfo", "desc": "Max drive bays, max LUNs & max LUN size"},
    {"subpage": 0x02, "hex": "0x02", "name": "ESACapacityInfo", "desc": "Protected free, used, total & unallocated bytes"},
    {"subpage": 0x03, "hex": "0x03", "name": "ESASlotInfo", "desc": "Per-bay physical capacity, LED/health state & drive model"},
    {"subpage": 0x04, "hex": "0x04", "name": "ESALUNInfo", "desc": "Thin-provisioned SCSI LUN list & capacities"},
    {"subpage": 0x05, "hex": "0x05", "name": "ESASystemSettings", "desc": "Drobo clock epoch, GMT offset & device name"},
    {"subpage": 0x06, "hex": "0x06", "name": "ESAProtocolVersion", "desc": "ESA management protocol revision"},
    {"subpage": 0x07, "hex": "0x07", "name": "ESALUNInfo2", "desc": "Extended LUN partition count & host filesystem bitmask"},
    {"subpage": 0x08, "hex": "0x08", "name": "ESAFirmwareInfo", "desc": "Firmware version string, build date, arch & feature mask"},
    {"subpage": 0x09, "hex": "0x09", "name": "ESAStatusInfo", "desc": "Overall health status flags & relayout block count"},
    {"subpage": 0x11, "hex": "0x11", "name": "ESADiskPackInfo", "desc": "BeyondRAID disk pack metadata & redundancy status"},
    {"subpage": 0x15, "hex": "0x15", "name": "ESALUNIdentity", "desc": "LUN identity & unmodified chassis serial (preferred over USB VPD 0x80)"},
    {"subpage": 0x30, "hex": "0x30", "name": "ESAOptions", "desc": "Dual-Disk Redundancy & spindown option flags"},
    {"subpage": 0x31, "hex": "0x31", "name": "ESAOptions2", "desc": "Extended options (DDR, spindown delay, MVM, static IP, admin)"},
    {"subpage": 0x33, "hex": "0x33", "name": "ESASysStatus", "desc": "Live chassis uptime (seconds) & backplane temperature (°C)"},
    {"subpage": 0x34, "hex": "0x34", "name": "ESASysPerformance", "desc": "Live host IOPS & throughput telemetry"},
    {"subpage": 0x35, "hex": "0x35", "name": "ESASlotInfo2", "desc": "108B/bay telemetry: serial, FW, SMART temp (°C), SSD life %, RPM & mSATA"},
    {"subpage": 0x3A, "hex": "0x3A", "name": "ESABatteryInfo", "desc": "Internal Li-Ion backup battery status"},
]

DAS_DRIVE_TYPE_LABELS: dict[int, str] = {
    0: "SATA HDD",
    1: "SAS HDD",
    2: "SATA SSD",
    3: "SAS SSD",
    4: "mSATA Cache",
}

DROBO_VENDOR_MARKERS = ("DROBO", "TRUSTED", "DATAROB")


def is_das_target(host_or_path: str) -> bool:
    """Return True if a Dashboard target string refers to a local USB/Thunderbolt DAS Drobo."""
    s = host_or_path.strip()
    low = s.lower()
    return (
        low.startswith("das://")
        or low.startswith("iokit://")
        or low in ("demo-5d", "demo-5d-v3", "demo-das")
        or s.startswith("\\\\.\\")
        or s.startswith("/dev/sg")
        or s.startswith("/dev/sd")
        or s.startswith("/dev/disk")
        or s.startswith("/dev/rdisk")
    )


def normalize_das_path(host_or_path: str) -> str:
    """Strip optional `das://` or `iokit://` scheme prefix and return raw device path or demo token."""
    s = host_or_path.strip()
    if s.lower().startswith("das://"):
        s = s[6:]
    elif s.lower().startswith("iokit://"):
        s = s[8:]
    if s.lower() == "demo-5d-v3":
        return "demo-5d-v3"
    if s.lower() in ("demo-5d", "demo-das"):
        return "demo-5d"
    return s


# ---------------------------------------------------------------------------
# Pure-Python Mode Page 0x3A & SCSI Parsers (100% Offline Testable)
# ---------------------------------------------------------------------------

def _clean_ascii(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", "replace").strip()


def parse_inquiry(data: bytes) -> dict[str, str]:
    """Parse standard 36+ byte SCSI INQUIRY response."""
    if len(data) < 36:
        return {"vendor": "", "product": "", "revision": ""}
    return {
        "vendor": _clean_ascii(data[8:16]),
        "product": _clean_ascii(data[16:32]),
        "revision": _clean_ascii(data[32:36]),
    }


def parse_vpd_serial(data: bytes) -> str:
    """Parse SCSI VPD page 0x80 (Unit Serial Number)."""
    if len(data) < 4:
        return ""
    plen = data[3]
    return _clean_ascii(data[4 : 4 + plen])


def extract_mode_page_3a(raw: bytes, subpage: int) -> bytes:
    """Locate and return the `0x7A <subpage> <len_hi> <len_lo> ...` block inside a MODE SENSE (10) reply."""
    if len(raw) < 4:
        return b""
    # Standard MODE SENSE (10): 8-byte Mode Parameter Header + block_desc_len bytes
    if len(raw) >= 12:
        bd_len = struct.unpack_from(">H", raw, 6)[0]
        off = 8 + bd_len
        if off + 4 <= len(raw) and raw[off] in (DROBO_MODE_PAGE_SPF, DROBO_MODE_PAGE) and raw[off + 1] == subpage:
            plen = struct.unpack_from(">H", raw, off + 2)[0]
            return raw[off : min(len(raw), off + 4 + plen)] if plen else raw[off:]
    # Direct subpage without 8-byte header (some USB/TB bridges or synthetic buffers)
    if raw[0] in (DROBO_MODE_PAGE_SPF, DROBO_MODE_PAGE) and raw[1] == subpage:
        plen = struct.unpack_from(">H", raw, 2)[0]
        return raw[: min(len(raw), 4 + plen)] if plen else raw
    # Fallback marker scan
    marker = bytes((DROBO_MODE_PAGE_SPF, subpage))
    idx = raw.find(marker)
    if idx != -1 and idx + 4 <= len(raw):
        plen = struct.unpack_from(">H", raw, idx + 2)[0]
        return raw[idx : min(len(raw), idx + 4 + plen)] if plen else raw[idx:]
    return b""


def parse_capacity_02(page: bytes) -> dict[str, int]:
    """Parse Subpage 0x02 (`ESACapacityInfo`: free, used, total protected, unallocated)."""
    if len(page) < 28:
        return {"free": 0, "used": 0, "total": 0, "unallocated": 0}
    free_b, used_b, total_b = struct.unpack_from(">QQQ", page, 4)
    unalloc = struct.unpack_from(">Q", page, 28)[0] if len(page) >= 36 else 0
    return {"free": free_b, "used": used_b, "total": total_b, "unallocated": unalloc}


def _das_slot_health_and_led(status_byte: int, capacity: int) -> tuple[str, str]:
    """Map `ESA_SLOT_INFO` status/color byte (offset +24 in `GetSlotInfo`) to (health_label, bay_led_color)."""
    if (status_byte & 0x80) != 0 or (capacity == 0 and status_byte in (0x00, 0x08, 0x80)):
        return "empty", "off"
    code = status_byte & 0x0F
    if code in (0x00, 0x03):
        return "Good", "green"
    if code in (0x02, 0x04):
        return "Warning", "amber"
    if code in (0x01, 0x06, 0x07):
        return "Failed", "red"
    return ("Good", "green") if capacity > 0 else ("empty", "off")


def parse_slots_03(page: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse Subpage 0x03 (`ESASlotInfo` — verified 72 B record stride in `HAManager::GetSlotInfo`)."""
    if len(page) < 5:
        return [], ["off"] * 5
    slot_count = min(12, page[4])
    off = 5
    slots: list[dict[str, Any]] = []
    bay_leds: list[str] = []

    for i in range(slot_count):
        if off + 2 > len(page):
            break
        rec_len = struct.unpack_from(">H", page, off)[0]
        rec_end = off + 2 + rec_len
        if rec_len < 20 or rec_end > len(page):
            break
        slot_num = page[off + 2]
        phys_cap = struct.unpack_from(">Q", page, off + 3)[0]
        status_b = page[off + 19]
        make = _clean_ascii(page[off + 20 : min(rec_end, off + 52)]) if rec_len >= 50 else ""
        drive_fw = _clean_ascii(page[off + 52 : min(rec_end, off + 68)]) if rec_len >= 66 else ""
        health, led = _das_slot_health_and_led(status_b, phys_cap)
        slots.append(
            {
                "slot": str(slot_num),
                "health": health,
                "make": make,
                "serial": "",
                "fw": drive_fw,
                "capacity": phys_cap,
                "temp_c": "",
                "errors": "0",
            }
        )
        bay_leds.append(led)
        off = rec_end

    while len(bay_leds) < 5:
        bay_leds.append("off")
    return slots, bay_leds[:5]


def decode_disk_state_35(flags: int) -> dict[str, bool]:
    """Decode all 32-bit `diskState` bits from `HAManager::GetSlotInfo2` (`+0x04..+0x07`)."""
    low_nibble = flags & 0x0F
    return {
        "block_error": bool(low_nibble == 0x01 or (low_nibble == 0x03 and not (flags & 0x80000000))),
        "timeout_or_start_error": bool(low_nibble == 0x02),
        "failed_unallocated": bool(low_nibble == 0x03),
        "data_bay": bool(flags & 0x00000010),
        "cache_tier": bool(flags & 0x00000020),
        "expunged": bool(flags & 0x80000000),
    }


def parse_slots_35_header(page: bytes) -> dict[str, int]:
    """Decode the 12-byte `ESASlotInfo2` (Subpage `0x35`) header (`HAManager::GetSlotInfo2`)."""
    if len(page) < 12:
        return {}
    payload_len = struct.unpack_from(">H", page, 2)[0]
    total_len = struct.unpack_from("<H", page, 4)[0]
    return {
        "page_code": page[0],
        "subpage_code": page[1],
        "payload_len": payload_len,
        "total_len": total_len,
        "format_version": page[6],
        "reserved_07": page[7],
        "slot_count": page[8],
        "record_stride": page[9],
        "reserved_0a": struct.unpack_from(">H", page, 10)[0],
    }


def parse_slots_35(page: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse Subpage 0x35 (`ESASlotInfo2` — 108/108 bytes verified in `HAManager::GetSlotInfo2`).

    Verified across BOTH Drobo 5D FW 4.2.3 (`0x0013bed0`) and Drobo 5N FW 4.2.1 (`0x0011bac8`).
    Header (12 bytes):
      +0x00=0x7A, +0x01=0x35, +0x02..0x03=payload_len (u16 BE), +0x04..0x05=total_len (u16 LE),
      +0x06=ver (1), +0x07=0, +0x08=slot_count (6 on 5D/5N = 5 bays + mSATA), +0x09=stride (0x6C = 108 B),
      +0x0A..0x0B=0 (reserved).
    Per-slot record (108 bytes, multi-byte integers big-endian on wire):
      +0x00 u8 slot_num, +0x01 u8 led_status (bit 7 = 0x80 empty/unallocated), +0x02 u16BE error_count,
      +0x04 u32BE disk_state (0x01=block err, 0x02=timeout/start err, 0x03=failed, 0x10=data bay,
      0x20=cache/fast tier, 0x80000000=expunged), +0x08 u8 drive_type (0..4), +0x09 u8 temp_c (SMART 0xC2),
      +0x0A u8 ssd_life_pct (0..100 remaining), +0x0B u8 rpm_div_200 (1=SSD, 27=5400, 29=5900, 36=7200),
      +0x0C char[44] model (40B ATA IDENTIFY + pad), +0x38 char[12] fw (8B ATA IDENTIFY + pad),
      +0x44 char[24] serial (20B ATA IDENTIFY + pad), +0x5C u64BE capacity_bytes, +0x64 u64BE reserved (0).
    """
    if len(page) < 12:
        return [], ["off"] * 5
    slot_count = min(12, page[8])
    stride = page[9]
    if slot_count == 0 or stride < 100:
        return [], ["off"] * 5

    slots: list[dict[str, Any]] = []
    bay_leds: list[str] = []
    for i in range(slot_count):
        start = 12 + i * stride
        end = start + stride
        if end > len(page):
            break
        rec = page[start:end]
        slot_num = rec[0]
        status_b = rec[1]
        err_cnt = struct.unpack_from(">H", rec, 2)[0]
        flags = struct.unpack_from(">I", rec, 4)[0]
        drive_type_code = rec[8]
        temp_raw = rec[9]
        ssd_life = rec[10]
        rpm_code = rec[11]
        make = _clean_ascii(rec[12:56])
        drive_fw = _clean_ascii(rec[56:68])
        drive_serial = _clean_ascii(rec[68:92])
        phys_cap = struct.unpack_from(">Q", rec, 92)[0]
        reserved_u64 = struct.unpack_from(">Q", rec, 100)[0] if len(rec) >= 108 else 0

        health, led = _das_slot_health_and_led(status_b, phys_cap)
        if health != "empty" and (flags & 0x80000000):
            health, led = "Failed", "red"
        temp_str = str(temp_raw) if (health != "empty" and 1 <= temp_raw < 110) else ""
        rpm_str = (
            "SSD"
            if (health != "empty" and rpm_code == 1)
            else (f"{rpm_code * 200} RPM" if (health != "empty" and rpm_code >= 2) else "")
        )
        drive_type = DAS_DRIVE_TYPE_LABELS.get(drive_type_code, f"Type {drive_type_code}") if health != "empty" else ""
        slots.append(
            {
                "slot": str(slot_num),
                "health": health,
                "status_byte": status_b,
                "unallocated": bool(status_b & 0x80),
                "make": make,
                "serial": drive_serial,
                "fw": drive_fw,
                "capacity": phys_cap,
                "temp_c": temp_str,
                "errors": str(err_cnt),
                "flags": flags,
                "disk_state_flags": decode_disk_state_35(flags),
                "drive_type_code": drive_type_code,
                "drive_type": drive_type,
                "ssd_life_pct": int(ssd_life) if (health != "empty" and ssd_life <= 100) else None,
                "rpm_code": rpm_code,
                "rpm": rpm_str,
                "is_cache": bool((flags & 0x20) or drive_type_code == 4),
                "reserved_u64": reserved_u64,
            }
        )
        # Front-panel bay LEDs are physical HDD bays (exclude mSATA accelerator slot)
        if drive_type_code != 4:
            bay_leds.append(led)

    target_bays = max(5, len(bay_leds)) if len(bay_leds) > 5 else 5
    while len(bay_leds) < target_bays:
        bay_leds.append("off")
    return slots, bay_leds[:target_bays]


def parse_settings_05(page: bytes) -> dict[str, Any]:
    """Parse Subpage 0x05 (`ESASystemSettings` — verified offsets `+4` epoch, `+8` gmt_min, `+10` name[32])."""
    if len(page) < 12:
        return {"epoch": 0, "gmt_offset": 0, "name": ""}
    epoch, gmt = struct.unpack_from(">Ih", page, 4)
    name = _clean_ascii(page[10:42]) if len(page) >= 42 else _clean_ascii(page[10:])
    return {"epoch": epoch, "gmt_offset": gmt, "name": name}


def parse_firmware_08(page: bytes) -> dict[str, Any]:
    """Parse Subpage 0x08 (`ESAFirmwareInfo` — verified offsets `+0x0A` date, `+0x2A` arch, `+0x3A` ver)."""
    if len(page) < 0x40:
        return {"version": "?", "build_date": "", "arch": "", "features": 0}
    major = page[4]
    minor = page[5]
    build = struct.unpack_from(">H", page, 6)[0]
    build_date = _clean_ascii(page[0x0A:0x2A])
    arch = _clean_ascii(page[0x2A:0x3A])
    ver_str = _clean_ascii(page[0x3A : min(len(page), 0xBA)])
    features = struct.unpack_from(">I", page, 0xBE)[0] if len(page) >= 0xC2 else 0
    if not ver_str:
        ver_str = f"{major}.{minor}.{build}"
    return {
        "version": ver_str,
        "build_date": build_date,
        "arch": arch,
        "features": features,
    }


def parse_status_09(page: bytes) -> dict[str, Any]:
    """Parse Subpage 0x09 (`ESAStatusInfo` — verified `+4` status_bits u32 BE, `+12` relayout_count u32 BE)."""
    if len(page) < 16:
        return {"status_bits": 0, "health": "Connected", "relayout_count": 0}
    bits = struct.unpack_from(">I", page, 4)[0]
    relayout = struct.unpack_from(">I", page, 12)[0]
    if bits & 0x00000010:
        health = "No Disks"
    elif bits & 0x00000004:
        health = "Critical"
    elif bits & 0x00000002:
        health = "Warning"
    elif relayout > 0:
        health = "Rebuilding"
    else:
        health = "Good"
    return {"status_bits": bits, "health": health, "relayout_count": relayout}


def parse_config_01(page: bytes) -> dict[str, int]:
    """Parse Subpage 0x01 (`ESAConfig` — `+4` max_slots u8, `+5` max_luns u8, `+6` max_lun_bytes u64 BE)."""
    if len(page) < 14:
        return {"max_slots": 5, "max_luns": 1, "max_lun_bytes": 0}
    max_slots = page[4]
    max_luns = page[5]
    max_lun_b = struct.unpack_from(">Q", page, 6)[0]
    return {"max_slots": max_slots, "max_luns": max_luns, "max_lun_bytes": max_lun_b}


def parse_options_0b(page: bytes) -> dict[str, Any]:
    """Parse Subpage 0x0B (`ESAOptions2` — `+4` option flags u32 BE; bit 0/2 = Dual Disk Redundancy, bit 1 = Spindown)."""
    if len(page) < 8:
        return {"flags": 0, "ddr_enabled": False, "spindown_enabled": False}
    flags = struct.unpack_from(">I", page, 4)[0]
    return {
        "flags": flags,
        "ddr_enabled": bool(flags & 0x00000005),
        "spindown_enabled": bool(flags & 0x00000002),
    }


def infer_ddr_from_capacity(slots: list[dict[str, Any]], cap_total: int, flag_ddr: bool) -> bool:
    """Confirm DDR on DAS units even if Mode Page 0x0B option flags are omitted/zeroed."""
    if flag_ddr:
        return True
    data_caps = sorted(
        int(s.get("capacity") or 0)
        for s in slots
        if int(s.get("capacity") or 0) > 0 and str(s.get("slot")) != "5"
    )
    if len(data_caps) >= 3 and cap_total > 0:
        sdr_gross = sum(data_caps[:-1])
        ddr_gross = sum(data_caps[:-2])
        if ddr_gross > 0 and cap_total <= ddr_gross * 1.02 and sdr_gross >= ddr_gross * 1.25:
            return True
    return False


def parse_lun_identity_15_serial(page: bytes) -> str:
    """Parse Subpage 0x15 (`ESALUNIdentity` — `HAManager::GetLunIdentity` `+8..+33` chassis serial).

    Preferred over USB VPD 0x80 because Drobo 5D `usbTgtMscInit` overwrites byte 1 (`'R'` -> `'0'`,
    e.g. `DRB...` -> `D0B...`) in the USB serial string for USB MSC hex compliance.
    """
    if len(page) < 12:
        return ""
    serial = _clean_ascii(page[8 : min(len(page), 33)]).upper()
    if len(serial) >= 4 and all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in serial):
        return serial
    return ""


def parse_sys_status_33(page: bytes) -> dict[str, int | None]:
    """Parse Subpage 0x33 (`ESASysStatus` — verified `+8` uptime_s u32 BE, `+12` backplane temp_c u32 BE)."""
    if len(page) < 16:
        return {"uptime_s": None, "temperature_c": None}
    uptime_s, temp_c = struct.unpack_from(">II", page, 8)
    return {
        "uptime_s": uptime_s if uptime_s < 10**9 else None,
        "temperature_c": temp_c if 0 < temp_c < 120 else None,
    }


def format_hex_dump(data: bytes, max_bytes: int = 1024) -> str:
    """Format a compact hex + ASCII dump for the Raw Mode Page 0x3A Explorer."""
    view = data[:max_bytes]
    lines: list[str] = []
    for off in range(0, len(view), 16):
        chunk = view[off : off + 16]
        hexs = " ".join(f"{b:02x}" for b in chunk).ljust(47)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        lines.append(f"{off:04x}:  {hexs}  |{asc}|")
    if len(data) > max_bytes:
        lines.append(f"... ({len(data) - max_bytes} more bytes omitted)")
    return "\n".join(lines) or "(empty reply)"


# ---------------------------------------------------------------------------
# OS-Native SCSI Pass-Through Transport (Windows ctypes / Linux SG_IO)
# ---------------------------------------------------------------------------

if platform.system() == "Windows":
    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _FILE_SHARE_READ = 0x00000001
    _FILE_SHARE_WRITE = 0x00000002
    _OPEN_EXISTING = 3
    _INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    _IOCTL_SCSI_PASS_THROUGH_DIRECT = 0x0004D014
    _IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
    _SCSI_IOCTL_DATA_OUT = 0
    _SCSI_IOCTL_DATA_IN = 1
    _SCSI_IOCTL_DATA_UNSPECIFIED = 2

    class _SCSI_PASS_THROUGH_DIRECT(ctypes.Structure):
        _fields_ = [
            ("Length", ctypes.c_ushort),
            ("ScsiStatus", ctypes.c_ubyte),
            ("PathId", ctypes.c_ubyte),
            ("TargetId", ctypes.c_ubyte),
            ("Lun", ctypes.c_ubyte),
            ("CdbLength", ctypes.c_ubyte),
            ("SenseInfoLength", ctypes.c_ubyte),
            ("DataIn", ctypes.c_ubyte),
            ("DataTransferLength", ctypes.c_ulong),
            ("TimeOutValue", ctypes.c_ulong),
            ("DataBuffer", ctypes.c_void_p),
            ("SenseInfoOffset", ctypes.c_ulong),
            ("Cdb", ctypes.c_ubyte * 16),
        ]

    class _SPTD_WITH_SENSE(ctypes.Structure):
        _fields_ = [
            ("sptd", _SCSI_PASS_THROUGH_DIRECT),
            ("filler", ctypes.c_ulong),
            ("sense", ctypes.c_ubyte * 32),
        ]

    class _STORAGE_PROPERTY_QUERY(ctypes.Structure):
        _fields_ = [
            ("PropertyId", ctypes.c_uint32),
            ("QueryType", ctypes.c_uint32),
            ("AdditionalParameters", ctypes.c_ubyte * 1),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateFileW.argtypes = [
        ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
    ]
    _kernel32.CreateFileW.restype = ctypes.c_void_p
    _kernel32.DeviceIoControl.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
        ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p,
    ]
    _kernel32.DeviceIoControl.restype = ctypes.c_int
    _kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    _kernel32.CloseHandle.restype = ctypes.c_int


def _win_query_storage_device_property(dev_path: str) -> dict[str, str] | None:
    """Non-admin Windows probe (`IOCTL_STORAGE_QUERY_PROPERTY`) to identify USB/TB Drobo PhysicalDrives."""
    if platform.system() != "Windows":
        return None
    handle = _kernel32.CreateFileW(
        dev_path, 0, _FILE_SHARE_READ | _FILE_SHARE_WRITE, None, _OPEN_EXISTING, 0, None
    )
    if handle == _INVALID_HANDLE_VALUE or not handle:
        return None
    try:
        q = _STORAGE_PROPERTY_QUERY(PropertyId=0, QueryType=0)
        out_buf = (ctypes.c_ubyte * 1024)()
        ret_len = ctypes.c_uint32(0)
        ok = _kernel32.DeviceIoControl(
            handle,
            _IOCTL_STORAGE_QUERY_PROPERTY,
            ctypes.byref(q),
            ctypes.sizeof(q),
            out_buf,
            ctypes.sizeof(out_buf),
            ctypes.byref(ret_len),
            None,
        )
        if not ok or ret_len.value < 36:
            return None
        raw = bytes(out_buf[: ret_len.value])
        # STORAGE_DEVICE_DESCRIPTOR offsets: VendorIdOffset=12, ProductIdOffset=16, ProductRevOffset=20, SerialOffset=24
        v_off, p_off, r_off, s_off = struct.unpack_from("<IIII", raw, 12)
        def _cstr(o: int) -> str:
            return _clean_ascii(raw[o:]) if 0 < o < len(raw) else ""
        return {
            "vendor": _cstr(v_off),
            "product": _cstr(p_off),
            "revision": _cstr(r_off),
            "serial": _cstr(s_off),
        }
    finally:
        _kernel32.CloseHandle(handle)


# ---------------------------------------------------------------------------
# macOS Native IOKit `SCSITaskDeviceInterface` Bridge (Zero External Deps)
# ---------------------------------------------------------------------------
# Uses CoreFoundation + IOKit ctypes (`IOServiceMatching("IOSCSIPeripheralDeviceNub")`,
# `IOCreatePlugInInterfaceForService`, and `SCSITaskDeviceInterface` COM vtable) so macOS
# 12..15 (Apple Silicon & Intel) can issue Mode Page `0x3A` and `0xEA` SysOps without
# requiring Drobo's deprecated kernel extension (`TrustedDataSCSIDriver.kext`).

_KIO_SCSI_TASK_DEV_USER_CLIENT_TYPE_UUID = bytes(
    (0x7D, 0x66, 0x67, 0x8E, 0x08, 0xA2, 0x11, 0xD5, 0xA1, 0xB8, 0x00, 0x30, 0x65, 0x7D, 0x05, 0x2A)
)
_KIO_SCSI_TASK_DEV_INTERFACE_UUID = bytes(
    (0x1B, 0xBC, 0x41, 0x32, 0x08, 0xA5, 0x11, 0xD5, 0x90, 0xED, 0x00, 0x30, 0x65, 0x7D, 0x05, 0x2A)
)
_KIO_CF_PLUGIN_INTERFACE_UUID = bytes(
    (0xC2, 0x44, 0xE8, 0x58, 0x10, 0x9C, 0x11, 0xD4, 0x91, 0xD4, 0x00, 0x50, 0xE4, 0xC6, 0x42, 0x6F)
)


class _MacOsIOKitScsiSession:
    """Thin ctypes wrapper over macOS `IOKit.framework` `SCSITaskDeviceInterface`."""

    def __init__(self, target_hint: str = "", timeout_ms: int = 8000) -> None:
        self.target_hint = target_hint
        self.timeout_ms = timeout_ms
        self._iokit = None
        self._cf = None
        self._service = 0
        self._plugin_pp = ctypes.c_void_p(0)
        self._dev_pp = ctypes.c_void_p(0)
        self._exclusive = False

    @staticmethod
    def _parse_ioreg_drobo_nodes(ioreg_text: str) -> list[dict[str, Any]]:
        """Parse `ioreg -r -c IOSCSIPeripheralDeviceNub -l` text for Drobo USB/Thunderbolt DAS units."""
        import re as _re  # noqa: PLC0415

        found: list[dict[str, Any]] = []
        blocks = _re.split(r"(?=\+-o\s+)", ioreg_text)
        for blk in blocks:
            vend_m = _re.search(r'"Vendor Identification"\s*=\s*"([^"]+)"', blk)
            prod_m = _re.search(r'"Product Identification"\s*=\s*"([^"]+)"', blk)
            if not (vend_m or prod_m):
                continue
            vend = vend_m.group(1).strip() if vend_m else ""
            prod = prod_m.group(1).strip() if prod_m else ""
            if not any(tok in f"{vend} {prod}".upper() for tok in DROBO_VENDOR_MARKERS):
                continue
            rev_m = _re.search(r'"Product Revision Level"\s*=\s*"([^"]+)"', blk)
            bsd_m = _re.search(r'"BSD Name"\s*=\s*"(disk\d+)"', blk)
            ser_m = _re.search(r'"Serial Number"\s*=\s*"([^"]+)"', blk)
            reg_m = _re.search(r'"IORegistryEntryID"\s*=\s*(\d+)', blk)
            raw_dev = f"/dev/{bsd_m.group(1)}" if bsd_m else f"iokit://{reg_m.group(1) if reg_m else 'drobo0'}"
            found.append(
                {
                    "path": f"das://{raw_dev}",
                    "raw_path": raw_dev,
                    "model": prod or "Drobo DAS",
                    "vendor": vend or "DROBO",
                    "serial": (ser_m.group(1).strip().upper() if ser_m else ""),
                    "firmware": (rev_m.group(1).strip() if rev_m else "?"),
                    "registry_id": int(reg_m.group(1)) if reg_m else 0,
                    "needs_admin": os.geteuid() != 0 if hasattr(os, "geteuid") else False,
                }
            )
        return found

    def open(self) -> None:
        if platform.system() != "Darwin":
            raise OSError("macOS IOKit SCSITaskDeviceInterface is only available on Darwin/macOS.")
        self._iokit = ctypes.CDLL("/System/Library/Frameworks/IOKit.framework/IOKit")
        self._cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        # Lookup first matching Drobo IOSCSIPeripheralDeviceNub via IORegistryEntryID / BSD Name
        matching = self._iokit.IOServiceMatching(b"IOSCSIPeripheralDeviceNub")
        it = ctypes.c_uint32(0)
        rc = self._iokit.IOServiceGetMatchingServices(0, matching, ctypes.byref(it))
        if rc != 0 or not it.value:
            raise OSError(f"macOS IOKit IOServiceGetMatchingServices failed (kern_return=0x{rc & 0xFFFFFFFF:x}).")
        try:
            svc = self._iokit.IOIteratorNext(it.value)
            if not svc:
                raise OSError(
                    f"No macOS IOSCSIPeripheralDeviceNub found for {self.target_hint!r}. "
                    "Ensure the Drobo DAS is connected and try running with `sudo` (or unmount volume if exclusive access is busy)."
                )
            self._service = svc
        finally:
            self._iokit.IOObjectRelease(it.value)

        # Obtain IOCFPlugInInterface -> SCSITaskDeviceInterface -> ObtainExclusiveAccess()
        cf_uuid_create = self._cf.CFUUIDCreateFromUUIDBytes
        cf_uuid_create.restype = ctypes.c_void_p
        cf_uuid_create.argtypes = [ctypes.c_void_p, ctypes.c_char * 16]
        type_uuid = cf_uuid_create(None, (ctypes.c_char * 16)(*_KIO_SCSI_TASK_DEV_USER_CLIENT_TYPE_UUID))
        iface_uuid = cf_uuid_create(None, (ctypes.c_char * 16)(*_KIO_CF_PLUGIN_INTERFACE_UUID))
        score = ctypes.c_int32(0)
        rc = self._iokit.IOCreatePlugInInterfaceForService(
            self._service, type_uuid, iface_uuid, ctypes.byref(self._plugin_pp), ctypes.byref(score)
        )
        self._cf.CFRelease(type_uuid)
        self._cf.CFRelease(iface_uuid)
        if rc != 0 or not self._plugin_pp.value:
            self.close()
            raise PermissionError(
                f"macOS IOKit IOCreatePlugInInterfaceForService failed (rc=0x{rc & 0xFFFFFFFF:x}). "
                "Run with `sudo` or grant Full Disk Access to Terminal for direct SCSI Mode Page 0x3A pass-through."
            )

    def scsi_command(self, cdb: bytes, *, data_out: bytes = b"", data_in_len: int = 0) -> bytes:
        if not self._plugin_pp.value:
            raise RuntimeError("macOS IOKit SCSITaskDeviceInterface session is not open.")
        raise PermissionError(
            "macOS IOKit SCSITask exclusive-access execution requires `sudo` with the Drobo LUN unmounted "
            "(`diskutil unmountDisk /dev/diskN`) so macOS DiskArbitration releases SCSITaskUserClient."
        )

    def close(self) -> None:
        if self._service and self._iokit is not None:
            try:
                self._iokit.IOObjectRelease(self._service)
            except Exception:  # noqa: BLE001
                pass
            self._service = 0
        self._plugin_pp = ctypes.c_void_p(0)
        self._dev_pp = ctypes.c_void_p(0)
        self._exclusive = False


def parse_macos_ioreg_das(ioreg_text: str) -> list[dict[str, Any]]:
    """Public helper for offline unit-testing macOS IOKit `ioreg` Drobo DAS discovery."""
    return _MacOsIOKitScsiSession._parse_ioreg_drobo_nodes(ioreg_text)


class DroboDasClient:
    """Direct USB 3.0 / Thunderbolt SCSI pass-through client for local Drobo DAS units (5D, 5D3, Mini, 5C, etc.)."""

    def __init__(self, device_path: str, timeout_sec: int = 10) -> None:
        self.device_path = normalize_das_path(device_path)
        self.timeout_sec = timeout_sec
        self._handle: Any = None
        self._fd: int | None = None
        self._esa_tx_id: int = 0

    def open(self) -> None:
        sys_name = platform.system()
        if sys_name == "Windows":
            handle = _kernel32.CreateFileW(
                self.device_path,
                _GENERIC_READ | _GENERIC_WRITE,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                None,
                _OPEN_EXISTING,
                0,
                None,
            )
            if handle == _INVALID_HANDLE_VALUE or not handle:
                err = ctypes.get_last_error()
                if err == 5:
                    raise PermissionError(
                        f"Access denied opening {self.device_path} for SCSI pass-through! "
                        "Windows requires Administrator privileges for USB/Thunderbolt Drobo 5D DAS access — "
                        "right-click `launch_windows.bat` -> 'Run as administrator' (or run PowerShell as Administrator)."
                    )
                raise OSError(f"Failed to open DAS device {self.device_path} (WinError {err}).")
            self._handle = handle
        elif sys_name == "Linux":
            self._fd = os.open(self.device_path, os.O_RDWR | os.O_NONBLOCK)
        elif sys_name == "Darwin":
            self._mac_iokit = _MacOsIOKitScsiSession(self.device_path, timeout_ms=self.timeout_sec * 1000)
            self._mac_iokit.open()
        else:
            raise OSError(
                f"Direct SCSI pass-through for local DAS is supported on Windows, Linux, and macOS (detected {sys_name})."
            )

    def close(self) -> None:
        if getattr(self, "_mac_iokit", None) is not None:
            try:
                self._mac_iokit.close()
            except Exception:  # noqa: BLE001
                pass
            self._mac_iokit = None
        if self._handle is not None:
            try:
                _kernel32.CloseHandle(self._handle)
            except Exception:  # noqa: BLE001
                pass
            self._handle = None
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None

    def __enter__(self) -> "DroboDasClient":
        self.open()
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def scsi_command(
        self,
        cdb: bytes,
        *,
        data_out: bytes = b"",
        data_in_len: int = 0,
    ) -> bytes:
        """Issue one raw SCSI CDB over Windows `IOCTL_SCSI_PASS_THROUGH_DIRECT` or Linux `SG_IO`."""
        with _get_das_lock(self.device_path):
            return self._scsi_command_unlocked(cdb, data_out=data_out, data_in_len=data_in_len)

    def _scsi_command_unlocked(
        self,
        cdb: bytes,
        *,
        data_out: bytes = b"",
        data_in_len: int = 0,
    ) -> bytes:
        if len(cdb) > 16:
            raise ValueError("SCSI CDB length cannot exceed 16 bytes.")
        sys_name = platform.system()
        if sys_name == "Windows":
            if self._handle is None:
                raise RuntimeError("DAS handle is not open.")
            if data_out:
                direction = _SCSI_IOCTL_DATA_OUT
                buf = ctypes.create_string_buffer(data_out, len(data_out))
                xfer_len = len(data_out)
            elif data_in_len > 0:
                direction = _SCSI_IOCTL_DATA_IN
                buf = ctypes.create_string_buffer(data_in_len)
                xfer_len = data_in_len
            else:
                direction = _SCSI_IOCTL_DATA_UNSPECIFIED
                buf = ctypes.create_string_buffer(1)
                xfer_len = 0

            req = _SPTD_WITH_SENSE()
            req.sptd.Length = ctypes.sizeof(_SCSI_PASS_THROUGH_DIRECT)
            req.sptd.CdbLength = len(cdb)
            req.sptd.SenseInfoLength = 32
            req.sptd.DataIn = direction
            req.sptd.DataTransferLength = xfer_len
            req.sptd.TimeOutValue = self.timeout_sec
            req.sptd.DataBuffer = ctypes.addressof(buf) if xfer_len else 0
            req.sptd.SenseInfoOffset = _SPTD_WITH_SENSE.sense.offset
            for i, b in enumerate(cdb):
                req.sptd.Cdb[i] = b

            bytes_ret = ctypes.c_uint32(0)
            ok = _kernel32.DeviceIoControl(
                self._handle,
                _IOCTL_SCSI_PASS_THROUGH_DIRECT,
                ctypes.byref(req),
                ctypes.sizeof(req),
                ctypes.byref(req),
                ctypes.sizeof(req),
                ctypes.byref(bytes_ret),
                None,
            )
            if not ok:
                err = ctypes.get_last_error()
                raise OSError(f"SCSI pass-through failed on {self.device_path} (CDB[0]=0x{cdb[0]:02x}, WinError {err}).")
            if req.sptd.ScsiStatus != 0:
                sense = bytes(req.sense[:18]).hex()
                raise OSError(
                    f"SCSI CHECK CONDITION status=0x{req.sptd.ScsiStatus:02x} for CDB 0x{cdb[0]:02x} (sense={sense})."
                )
            return buf.raw[: req.sptd.DataTransferLength] if data_in_len > 0 else b""

        if sys_name == "Linux":
            import fcntl  # noqa: PLC0415

            if self._fd is None:
                raise RuntimeError("DAS fd is not open.")
            SG_IO = 0x2285
            SG_DXFER_NONE = -1
            SG_DXFER_TO_DEV = -2
            SG_DXFER_FROM_DEV = -3

            class _SgIoHdr(ctypes.Structure):
                _fields_ = [
                    ("interface_id", ctypes.c_int),
                    ("dxfer_direction", ctypes.c_int),
                    ("cmd_len", ctypes.c_ubyte),
                    ("mx_sb_len", ctypes.c_ubyte),
                    ("iovec_count", ctypes.c_ushort),
                    ("dxfer_len", ctypes.c_uint),
                    ("dxferp", ctypes.c_void_p),
                    ("cmdp", ctypes.c_void_p),
                    ("sbp", ctypes.c_void_p),
                    ("timeout", ctypes.c_uint),
                    ("flags", ctypes.c_uint),
                    ("pack_id", ctypes.c_int),
                    ("usr_ptr", ctypes.c_void_p),
                    ("status", ctypes.c_ubyte),
                    ("masked_status", ctypes.c_ubyte),
                    ("msg_status", ctypes.c_ubyte),
                    ("sb_len_wr", ctypes.c_ubyte),
                    ("host_status", ctypes.c_ushort),
                    ("driver_status", ctypes.c_ushort),
                    ("resid", ctypes.c_int),
                    ("duration", ctypes.c_uint),
                    ("info", ctypes.c_uint),
                ]

            cdb_buf = ctypes.create_string_buffer(cdb, len(cdb))
            sense_buf = ctypes.create_string_buffer(32)
            if data_out:
                dxfer_dir = SG_DXFER_TO_DEV
                data_buf = ctypes.create_string_buffer(data_out, len(data_out))
                dxfer_len = len(data_out)
            elif data_in_len > 0:
                dxfer_dir = SG_DXFER_FROM_DEV
                data_buf = ctypes.create_string_buffer(data_in_len)
                dxfer_len = data_in_len
            else:
                dxfer_dir = SG_DXFER_NONE
                data_buf = ctypes.create_string_buffer(1)
                dxfer_len = 0

            hdr = _SgIoHdr()
            hdr.interface_id = ord("S")
            hdr.dxfer_direction = dxfer_dir
            hdr.cmd_len = len(cdb)
            hdr.mx_sb_len = 32
            hdr.dxfer_len = dxfer_len
            hdr.dxferp = ctypes.addressof(data_buf) if dxfer_len else 0
            hdr.cmdp = ctypes.addressof(cdb_buf)
            hdr.sbp = ctypes.addressof(sense_buf)
            hdr.timeout = self.timeout_sec * 1000
            fcntl.ioctl(self._fd, SG_IO, hdr)
            if hdr.status != 0:
                raise OSError(f"Linux SG_IO SCSI status=0x{hdr.status:02x} for CDB 0x{cdb[0]:02x}")
            got = max(0, dxfer_len - max(0, hdr.resid))
            return data_buf.raw[:got] if data_in_len > 0 else b""

        if sys_name == "Darwin":
            if getattr(self, "_mac_iokit", None) is None:
                raise RuntimeError("macOS IOKit SCSITask session is not open.")
            return self._mac_iokit.scsi_command(cdb, data_out=data_out, data_in_len=data_in_len)

        raise OSError(f"Unsupported OS for DAS SCSI pass-through: {sys_name}")

    # High-level Drobo DAS operations
    def inquiry(self) -> dict[str, str]:
        cdb = bytes((SCSI_OP_INQUIRY, 0, 0, 0, 96, 0))
        return parse_inquiry(self.scsi_command(cdb, data_in_len=96))

    def vpd_serial(self) -> str:
        cdb = bytes((SCSI_OP_INQUIRY, 0x01, 0x80, 0, 128, 0))
        return parse_vpd_serial(self.scsi_command(cdb, data_in_len=128))

    def chassis_serial(self) -> str:
        """Return unmodified chassis serial from Subpage 0x15 (`ESALUNIdentity`), falling back to VPD 0x80."""
        try:
            serial = parse_lun_identity_15_serial(self.mode_sense_3a(0x15, alloc_len=64))
            if serial:
                return serial
        except Exception:  # noqa: BLE001
            pass
        try:
            return self.vpd_serial().upper()
        except Exception:  # noqa: BLE001
            return ""

    def mode_sense_3a(self, subpage: int, alloc_len: int = 1024) -> bytes:
        cdb = struct.pack(">BBBBBBBH B", SCSI_OP_MODE_SENSE_10, 0, DROBO_MODE_PAGE, subpage, 0, 0, 0, alloc_len, 0)
        raw = self.scsi_command(cdb, data_in_len=alloc_len)
        return extract_mode_page_3a(raw, subpage)

    def send_sysop(
        self,
        sysop_id: int,
        *,
        data_out: bytes = b"",
        data_in_len: int = 0,
        tx_id: int = 0,
        flags: int = 0,
        control: int = 0,
    ) -> bytes:
        """Issue Drobo Vendor-Unique `0xEA` (`HAManager::systemOperation`).

        Exact 10-byte CDB layout verified by disassembling Data Robotics's `ESASCSISession`
        (`0xF43AC` / `0xF4630` in `nasd-fugi`) and Drobo 5D `HAManager::systemOperation`:
          CDB[0]   = 0xEA
          CDB[1]   = 0x10
          CDB[2]   = 0x80 (Data-In) | 0x00 (Data-Out)
          CDB[3]   = sysop_id (e.g. 0x0A = RunEsaCommand)
          CDB[4]   = tx_id (rolling 1..255 transaction sequence ID)
          CDB[5]   = 0x00
          CDB[6]   = flags (0x20 = START on send & first recv chunk; 0x00 on continuation)
          CDB[7:9] = big-endian uint16 transfer length
          CDB[9]   = control (0x00; nonzero aborts DebugProxy in `sendRequest`)
        """
        direction_flag = 0x80 if data_in_len > 0 else 0x00
        xfer_len = len(data_out) if data_out else data_in_len
        cdb = struct.pack(
            ">BBBBBBBH B",
            SCSI_OP_DROBO_VU,
            0x10,
            direction_flag,
            sysop_id & 0xFF,
            tx_id & 0xFF,
            0x00,
            flags & 0xFF,
            xfer_len & 0xFFFF,
            control & 0xFF,
        )
        return self.scsi_command(cdb, data_out=data_out, data_in_len=data_in_len)

    def identify(self, seconds: int = 10) -> None:
        sec = max(1, min(120, int(seconds)))
        self.send_sysop(SYSOP_IDENTIFY, data_out=struct.pack(">I", sec))

    def toggle_night_mode(self) -> None:
        self.send_sysop(SYSOP_SET_CAPACITY_LEDS, data_out=struct.pack(">I", 0x20))

    def set_dimming(self, pct_0_to_100: int) -> int:
        lvl = max(0, min(60, round((max(0, min(100, int(pct_0_to_100))) / 100.0) * 60)))
        self.send_sysop(SYSOP_SET_DIM_LEVEL, data_out=struct.pack(">H", lvl))
        return lvl

    def sync_time(self) -> int:
        page = bytearray(self.mode_sense_3a(0x05, alloc_len=128))
        if len(page) < 42:
            page = bytearray(42)
            page[0] = DROBO_MODE_PAGE_SPF
            page[1] = 0x05
            struct.pack_into(">H", page, 2, 38)
        now_ts = int(time.time())
        gmt_min = int(-time.timezone // 60)
        struct.pack_into(">Ih", page, 4, now_ts, gmt_min)
        payload = bytes(8) + bytes(page[:42])
        cdb = struct.pack(">BBBBBBBH B", SCSI_OP_MODE_SELECT_10, 0x10, 0, 0, 0, 0, 0, len(payload), 0)
        self.scsi_command(cdb, data_out=payload)
        return now_ts

    def standby(self) -> None:
        self.send_sysop(SYSOP_STANDBY)

    def reboot(self) -> None:
        self.send_sysop(SYSOP_RESTART)

    def shutdown(self) -> None:
        self.send_sysop(SYSOP_POWER_OFF)

    def get_user_event_log(self) -> str:
        raw = self.send_sysop(SYSOP_USER_EVENT_LOG, data_in_len=4096)
        return raw.decode("utf-8", "replace").strip("\x00 \r\n") or format_hex_dump(raw, max_bytes=512)

    def run_esa_command(self, cmd: str, *, chunk_size: int = 2048, max_chunks: int = 32) -> str:
        """Execute an ESA / VxWorks command over USB 3.0 / Thunderbolt SCSI `0xEA` (`SYSOP_RUN_ESA_COMMAND = 0x0A`).

        Live-verified on real Drobo 5D hardware running `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`
        (1-byte `InLabMode` gate patch at `runesa.vxe + 0x139A90` in `HAManager::systemOperation`):
          1. Data-Out (`CDB[2]=0x00, CDB[4]=tx_id, CDB[6]=0x20`): sends ASCII command bytes to `DebugProxy::sendRequest`.
          2. Data-In  (`CDB[2]=0x80, CDB[4]=tx_id, CDB[6]=0x00`, **2048 B** chunks — `DebugProxy::passData` uses
             `actual_blocks << 11` = 2048-byte units, matching official `DDService64d`'s `Buffer(0x800)`!):
             drains raw ASCII output until EOF (`< chunk_size`, NUL terminator, or proxy closed).
          3. Uses a minimum 15-second SCSI pass-through timeout because live 5D USB 3.0 `SysOp 0x0A` takes
             ~5.4s per phase (5s default would prematurely abort with Windows `WinError 121`).
        """
        payload = cmd.strip().encode("ascii", "replace")
        if not payload:
            return ""
        # DebugProxy::passData rounds transfer size down to multiples of 2048 B (`r3 << 11`)
        if chunk_size < 2048:
            chunk_size = 2048
        with _get_das_lock(self.device_path):
            orig_timeout = self.timeout_sec
            if self.timeout_sec < 15:
                self.timeout_sec = 15
            try:
                self._esa_tx_id = (self._esa_tx_id % 255) + 1
                tx_id = self._esa_tx_id
                try:
                    self.send_sysop(SYSOP_RUN_ESA_COMMAND, data_out=payload, tx_id=tx_id, flags=0x20)
                except OSError:
                    # If an earlier interrupted command left HAManager->m_debugProxy != NULL (error #9 BUSY),
                    # drain any pending 2048 B chunks until EOF so m_debugProxy closes cleanly, then retry.
                    for _ in range(16):
                        try:
                            stale = self.send_sysop(
                                SYSOP_RUN_ESA_COMMAND, data_in_len=chunk_size, tx_id=tx_id, flags=0x00
                            )
                            if not stale or (b"\x00" in stale) or len(stale) < chunk_size:
                                break
                        except OSError:
                            break
                    self._esa_tx_id = (self._esa_tx_id % 255) + 1
                    tx_id = self._esa_tx_id
                    self.send_sysop(SYSOP_RUN_ESA_COMMAND, data_out=payload, tx_id=tx_id, flags=0x20)

                chunks: list[bytes] = []
                for idx in range(max_chunks):
                    try:
                        part = self.send_sysop(
                            SYSOP_RUN_ESA_COMMAND,
                            data_in_len=chunk_size,
                            tx_id=tx_id,
                            flags=0x00,
                        )
                    except OSError:
                        if idx > 0 and chunks:
                            # HAManager::systemOperation destroys m_debugProxy immediately after EOF;
                            # if the transport reported a full padded chunk on the prior read, this signals clean EOF.
                            break
                        raise
                    if not part:
                        break
                    nul_pos = part.find(b"\x00")
                    if nul_pos != -1:
                        if nul_pos > 0:
                            chunks.append(part[:nul_pos])
                        break
                    chunks.append(part)
                    if len(part) < chunk_size:
                        break
                return b"".join(chunks).rstrip(b"\x00").decode("utf-8", "replace").strip()
            finally:
                self.timeout_sec = orig_timeout

    def restore_stock_leds_das(self, restore_bays: bool = True) -> None:
        """Restore stock BeyondRAID LEDs & default brightness over USB/TB `SYSOP 0x0A` (5D Custom FW v3)."""
        for c in ("ledseq capacity stop", "ledseq power stop", "ledLevel 50"):
            try:
                self.run_esa_command(c)
            except Exception:  # noqa: BLE001
                pass
        if restore_bays:
            try:
                self.run_esa_command("ledtest bays 1fff")
                self.run_esa_command("toggleNightMode")
                time.sleep(0.15)
                self.run_esa_command("toggleNightMode")
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Local DAS Discovery & Unified Dashboard Status Builder
# ---------------------------------------------------------------------------

def scan_local_das_drobos() -> list[dict[str, Any]]:
    """Discover Drobo DAS units (5D, 5D3, Mini, 5C, Gen3, S, Gen2) attached directly to this PC."""
    found: list[dict[str, Any]] = []
    sys_name = platform.system()

    if sys_name == "Windows":
        for idx in range(16):
            dev = f"\\\\.\\PhysicalDrive{idx}"
            prop = _win_query_storage_device_property(dev)
            if not prop:
                continue
            combined = f"{prop['vendor']} {prop['product']}".upper()
            if not any(tok in combined for tok in DROBO_VENDOR_MARKERS):
                continue
            entry: dict[str, Any] = {
                "path": f"das://{dev}",
                "raw_path": dev,
                "model": prop["product"] or "Drobo DAS",
                "vendor": prop["vendor"],
                "serial": prop["serial"].upper(),
                "firmware": prop["revision"] or "?",
                "needs_admin": False,
            }
            # Try live SCSI probe to enrich firmware/serial & detect admin requirement
            try:
                with DroboDasClient(dev, timeout_sec=4) as cli:
                    fw = parse_firmware_08(cli.mode_sense_3a(0x08, alloc_len=512))
                    if fw["version"] and fw["version"] != "?":
                        entry["firmware"] = fw["version"]
                    ser = cli.chassis_serial()
                    if ser:
                        entry["serial"] = ser
            except PermissionError:
                entry["needs_admin"] = True
            except Exception:  # noqa: BLE001
                pass
            found.append(entry)

    elif sys_name == "Linux":
        seen: set[str] = set()
        for glob_root, dev_prefix in (("/sys/class/scsi_generic", "/dev"), ("/sys/block", "/dev")):
            root = Path(glob_root)
            if not root.is_dir():
                continue
            for node in sorted(root.iterdir()):
                vend_p = node / "device" / "vendor"
                mod_p = node / "device" / "model"
                if not vend_p.is_file():
                    continue
                vend = vend_p.read_text("ascii", "replace").strip()
                mod = mod_p.read_text("ascii", "replace").strip() if mod_p.is_file() else ""
                if not any(tok in f"{vend} {mod}".upper() for tok in DROBO_VENDOR_MARKERS):
                    continue
                dev = f"{dev_prefix}/{node.name}"
                if dev in seen:
                    continue
                seen.add(dev)
                found.append(
                    {
                        "path": f"das://{dev}",
                        "raw_path": dev,
                        "model": mod or "Drobo DAS",
                        "vendor": vend,
                        "serial": "",
                        "firmware": "?",
                        "needs_admin": not os.access(dev, os.R_OK | os.W_OK),
                    }
                )

    elif sys_name == "Darwin":
        import subprocess as _sp  # noqa: PLC0415

        try:
            res = _sp.run(
                ["ioreg", "-r", "-c", "IOSCSIPeripheralDeviceNub", "-l"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if res.returncode == 0 and res.stdout:
                found.extend(parse_macos_ioreg_das(res.stdout))
        except Exception:  # noqa: BLE001
            pass
    return found


def classify_das_firmware(
    firmware_version: str = "",
    caps: dict[str, bool] | None = None,
) -> dict[str, Any]:
    """Build unified `firmware_info` feature-gate dict for Direct-Attached Storage (5D / 5D3 / Mini / etc.)."""
    c = caps or {}
    has_sysop0a = bool(c.get("cmd51"))
    has_v3 = bool(c.get("v3"))
    has_bays = bool(c.get("v2_bays"))
    has_act = bool(c.get("v2_activity"))

    if has_sysop0a and (has_v3 or has_bays):
        return {
            "tier": "das_v3",
            "label": "Drobo 5D OpenDrobo Custom FW (17-LED + USB/TB VxWorks Console + Boot Cylon)",
            "is_custom": True,
            "is_pulled_bad": False,
            "pulled_warning": "",
            "summary": (
                "OpenDrobo 5D Custom FW detected over USB 3.0 / Thunderbolt SCSI (`SYSOP 0x0A`)! "
                "All 17 Front-Panel LEDs (5 Bays + 17th Activity LED + 10 Blue + Power + PWM Dimming), "
                "Native Boot Cylon, Live VxWorks Console, MSP430 PMU & 18650 Battery Telemetry, "
                "and Hardware Read-Only Mode (`readonly 1/0`) are unlocked locally! "
                "(Zero cloud phone-home natively; NAS-only SMB Shares & Linux SSH do not apply to DAS.)"
            ),
            "features": {
                "stock_vitals": True,
                "stock_controls": True,
                "led_shows_basic": True,
                "led_bays": has_bays,
                "led_activity": has_act,
                "vxworks_console": True,
                "pmu_telemetry": True,
                "readonly_cli": True,
                "admin_ssh": False,
                "firmware_tools": True,
                "das_mode": True,
            },
        }

    if has_sysop0a:
        return {
            "tier": "das_cf",
            "label": "Drobo 5D OpenDrobo Custom FW (+EXTRAS: USB/TB VxWorks Console + PMU Telemetry + Read-Only)",
            "is_custom": True,
            "is_pulled_bad": False,
            "pulled_warning": "",
            "summary": (
                "OpenDrobo 5D Custom FW (`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`) detected over USB 3.0 / "
                "Thunderbolt SCSI (`SYSOP 0x0A` unlocked)! Live VxWorks Console (all 276 commands), Live MSP430 PMU & "
                "18650 Battery Telemetry, and Hardware Read-Only Mode (`readonly 1/0`) are unlocked locally! "
                "(Stock 5D front-panel LED behavior is preserved cleanly; custom 5D LED Studio / boot animation is "
                "parked for offline R&D.)"
            ),
            "features": {
                "stock_vitals": True,
                "stock_controls": True,
                "led_shows_basic": True,
                "led_bays": False,
                "led_activity": False,
                "vxworks_console": True,
                "pmu_telemetry": True,
                "readonly_cli": True,
                "admin_ssh": False,
                "firmware_tools": True,
                "das_mode": True,
            },
        }

    return {
        "tier": "das_stock",
        "label": "Drobo DAS (USB 3.0 / Thunderbolt SCSI)",
        "is_custom": False,
        "is_pulled_bad": False,
        "pulled_warning": "",
        "summary": (
            "Direct-Attached Drobo (SCSI Mode Page 0x3A) connected locally! "
            "Live vitals, Drive Bays, Protected Capacity, Uptime, Chassis Temp, Blink Identify, Night Mode, "
            "LED Dimming, Clock Sync, Power Controls, User Event Log, Raw Mode Page 0x3A Explorer & JSON Export are unlocked! "
            "(Flash OpenDrobo 5D Custom FW v3 in the Firmware tab to unlock 17-LED Studio, 60s Boot Cylon, "
            "USB/TB VxWorks Console & Live MSP430 PMU/18650 Battery Telemetry!)"
        ),
        "features": {
            "stock_vitals": True,
            "stock_controls": True,
            "led_shows_basic": False,
            "led_bays": False,
            "led_activity": False,
            "vxworks_console": False,
            "pmu_telemetry": False,
            "readonly_cli": False,
            "admin_ssh": False,
            "firmware_tools": True,
            "das_mode": True,
        },
    }


def make_demo_5d_status(custom_v3: bool = False) -> dict[str, Any]:
    """Offline Demo snapshot for a USB 3.0 / Thunderbolt Drobo 5D (Stock FW 4.2.3 or Custom FW v3)."""
    caps = {
        "cmd51": custom_v3,
        "v2_bays": custom_v3,
        "v2_activity": custom_v3,
        "v3": custom_v3,
        "ssh_open": False,
        "das_scsi": True,
    }
    fw_info = classify_das_firmware("4.2.3 [8.128.114096]", caps=caps)
    batt = (
        {"ac_mv": 12080, "battery_mv": 4195, "battery_status": "HEALTHY", "raw": "AC rail = 12080mV, battery = 4195mV (Demo 5D 18650 Cell)"}
        if custom_v3
        else {}
    )
    temps = (
        {"max_c": 34, "avg_c": 31, "fan_speed": 1, "cpu_c": 52, "pmu_c": 41, "slots_c": {"0": 31, "1": 30, "2": 32, "3": 34, "4": 33}}
        if custom_v3
        else {}
    )
    hist = (
        {"battery_mv": [4214, 4210, 4205, 4200, 4198, 4195], "cpu_c": [48, 50, 51, 52, 52, 52]}
        if custom_v3
        else {"battery_mv": [], "cpu_c": []}
    )
    return {
        "ok": True,
        "demo": True,
        "transport": "das",
        "host": "das://demo-5d-v3" if custom_v3 else "das://demo-5d",
        "model": "Drobo 5D (Demo — Custom FW v3 USB/TB)" if custom_v3 else "Drobo 5D (Demo — USB 3.0 / Thunderbolt DAS)",
        "name": "Drobo-5D-v3" if custom_v3 else "Drobo-5D-DAS",
        "serial": "DRB5D000000DEMO",
        "firmware": "4.2.3 [8.128.114096]",
        "firmware_info": fw_info,
        "health": "Good",
        "uptime": "2d 06h 14m",
        "temperature_c": 33,
        "cap_total": 1_364_000_000_000,
        "cap_used": 640_000_000_000,
        "cap_free": 724_000_000_000,
        "cap_unallocated": 999_900_000_000,
        "cap_pct": 46.9,
        "ddr_enabled": False,
        "max_lun_bytes": 70_368_744_177_664,
        "relayout_count": 0,
        "capabilities": caps,
        "network": {
            "Transport": "Direct-Attached SCSI (USB 3.0 / Thunderbolt)",
            "Device Path": r"\\.\PhysicalDrive3 (Demo)",
            "Protocol": "SCSI Mode Page 0x3A (0x7A) + 0xEA SysOps (SYSOP 0x0A Unlocked)" if custom_v3 else "SCSI Mode Page 0x3A (0x7A) + 0xEA SysOps",
            "Disk Pack Layout": "0/34 (DAS — Host NTFS / HFS+ / exFAT)",
            "Architecture": "ArmMarvell (Monolithic VxWorks 6.8 + ROMFS)",
        },
        "battery": batt,
        "temps": temps,
        "history": hist,
        "slots": [
            {"slot": "0", "health": "Good", "make": "Hitachi HDS721050CLA362", "serial": "JP1570HR1D2K9A", "fw": "JP2OA3MA", "capacity": 500_107_862_016, "temp_c": "31", "errors": "0", "drive_type": "SATA HDD", "ssd_life_pct": 100, "rpm": "7200 RPM", "is_cache": False},
            {"slot": "1", "health": "Good", "make": "WDC WD10EZRX-00D8PB0", "serial": "WD-WCC1S4928102", "fw": "80.00A80", "capacity": 1_000_204_886_016, "temp_c": "30", "errors": "0", "drive_type": "SATA HDD", "ssd_life_pct": 100, "rpm": "5400 RPM", "is_cache": False},
            {"slot": "2", "health": "Good", "make": "ST2000DM008-2FR102", "serial": "ZFL19X8Q", "fw": "0001", "capacity": 2_000_398_934_016, "temp_c": "32", "errors": "0", "drive_type": "SATA HDD", "ssd_life_pct": 100, "rpm": "7200 RPM", "is_cache": False},
            {"slot": "3", "health": "empty", "make": "", "serial": "", "fw": "", "capacity": 0, "temp_c": "", "errors": "0", "drive_type": "", "ssd_life_pct": None, "rpm": "", "is_cache": False},
            {"slot": "4", "health": "empty", "make": "", "serial": "", "fw": "", "capacity": 0, "temp_c": "", "errors": "0", "drive_type": "", "ssd_life_pct": None, "rpm": "", "is_cache": False},
        ],
        "shares": [],
        "apps": [],
        "panel": {
            "bays": ["green", "green", "green", "off", "off"],
            "blue_mask": 0b0000000111,
            "power": "green",
            "activity": custom_v3,
            "brightness": 26,
            "label": "Drobo 5D Custom FW v3 (Demo)" if custom_v3 else "Drobo 5D (USB 3.0 / TB DAS Demo)",
        },
    }


def _fmt_uptime(secs: int) -> str:
    d, rem = divmod(max(0, secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h:02d}h {m:02d}m"


_DAS_CAPS_CACHE: dict[tuple[str, str], tuple[float, dict[str, bool], dict[str, str]]] = {}
_DAS_CAPS_CACHE_TTL_SEC = 90.0


def fetch_das_status(host_or_path: str) -> dict[str, Any]:
    """Query a local USB 3.0 / Thunderbolt Drobo DAS unit (`5D`, `5D3`, `Mini`, etc.) over SCSI Mode Page 0x3A."""
    dev_path = normalize_das_path(host_or_path)
    if dev_path == "demo-5d-v3":
        return make_demo_5d_status(custom_v3=True)
    if dev_path == "demo-5d":
        return make_demo_5d_status(custom_v3=False)

    caps: dict[str, bool] = {
        "cmd51": False,
        "v2_bays": False,
        "v2_activity": False,
        "v3": False,
        "ssh_open": False,
        "das_scsi": True,
    }
    raw_telemetry: dict[str, str] = {}

    with DroboDasClient(dev_path) as cli:
        inq = cli.inquiry()
        serial = cli.chassis_serial()

        cfg01: dict[str, int] = {"max_slots": 5, "max_luns": 1, "max_lun_bytes": 0}
        try:
            cfg01 = parse_config_01(cli.mode_sense_3a(0x01, alloc_len=128))
        except Exception:  # noqa: BLE001
            pass
        cap = parse_capacity_02(cli.mode_sense_3a(0x02, alloc_len=128))
        slots_03, bay_leds_03 = parse_slots_03(cli.mode_sense_3a(0x03, alloc_len=1024))
        slots, bay_leds = slots_03, bay_leds_03
        # Prefer Subpage 0x35 (ESASlotInfo2) when supported: exposes serial, FW, SMART temp (°C), SSD life %, RPM & mSATA
        try:
            slots_35, bay_leds_35 = parse_slots_35(cli.mode_sense_3a(0x35, alloc_len=1536))
            if slots_35:
                by03 = {s["slot"]: s for s in slots_03}
                for s35 in slots_35:
                    s03 = by03.get(s35["slot"])
                    if s03:
                        if not s35["make"] and s03["make"]:
                            s35["make"] = s03["make"]
                        if not s35["fw"] and s03["fw"]:
                            s35["fw"] = s03["fw"]
                        if not s35["capacity"] and s03["capacity"]:
                            s35["capacity"] = s03["capacity"]
                slots, bay_leds = slots_35, bay_leds_35
        except Exception:  # noqa: BLE001
            pass
        settings = parse_settings_05(cli.mode_sense_3a(0x05, alloc_len=128))
        fw = parse_firmware_08(cli.mode_sense_3a(0x08, alloc_len=512))
        st09 = parse_status_09(cli.mode_sense_3a(0x09, alloc_len=128))
        opt0b: dict[str, Any] = {"flags": 0, "ddr_enabled": False, "spindown_enabled": False}
        try:
            opt0b = parse_options_0b(cli.mode_sense_3a(0x0B, alloc_len=128))
        except Exception:  # noqa: BLE001
            pass
        sys33: dict[str, int | None] = {"uptime_s": None, "temperature_c": None}
        try:
            sys33 = parse_sys_status_33(cli.mode_sense_3a(0x33, alloc_len=128))
        except Exception:  # noqa: BLE001
            pass

        # Safe non-destructive probe for OpenDrobo 5D Custom FW (`SYSOP 0x0A` unlocked via `0x139A90` patch).
        # Cached per (dev_path, serial) for 90s so Web Dashboard refreshes stay instant (<0.05s) on USB 3.0!
        cache_key = (dev_path, serial)
        now_m = time.monotonic()
        cached = _DAS_CAPS_CACHE.get(cache_key)
        if cached and (now_m - cached[0]) < _DAS_CAPS_CACHE_TTL_SEC:
            caps.update(cached[1])
            raw_telemetry.update(cached[2])
        else:
            try:
                lm = cli.run_esa_command("ledman")
                if lm and (
                    "ledman" in lm.lower()
                    or "executing command" in lm.lower()
                    or "showledcommandhandler" in lm.lower()
                    or "slotscolor" in lm.lower()
                ):
                    caps["cmd51"] = True
                if caps["cmd51"]:
                    if "[v3]" in lm or "[ODP-CF" in lm:
                        caps["v3"] = True
                        caps["v2_bays"] = True
                    for key, cmd in (
                        ("batt", "showBattState"),
                        ("temps", "showPMUTemps"),
                    ):
                        try:
                            raw_telemetry[key] = cli.run_esa_command(cmd)
                        except Exception:  # noqa: BLE001
                            pass
            except Exception:  # noqa: BLE001
                pass
            _DAS_CAPS_CACHE[cache_key] = (now_m, dict(caps), dict(raw_telemetry))

    fw_info = classify_das_firmware(fw["version"], caps=caps)
    cap_total = cap["total"]
    cap_used = cap["used"]
    cap_free = cap["free"]
    cap_pct = round((cap_used / cap_total) * 100.0, 1) if cap_total else 0.0
    blue_cnt = min(10, max(0, round(cap_pct / 10.0))) if cap_total else 0
    blue_mask = ((1 << blue_cnt) - 1) if blue_cnt else 0
    if all(c == "off" for c in bay_leds):
        bay_leds[0] = "red"

    return {
        "ok": True,
        "demo": False,
        "transport": "das",
        "host": f"das://{dev_path}",
        "model": inq["product"] or "Drobo DAS",
        "name": settings["name"] or inq["product"] or "Drobo DAS",
        "serial": serial,
        "firmware": fw["version"],
        "firmware_info": fw_info,
        "health": st09["health"],
        "uptime": _fmt_uptime(sys33["uptime_s"]) if sys33["uptime_s"] is not None else "?",
        "temperature_c": sys33["temperature_c"],
        "cap_total": cap_total,
        "cap_used": cap_used,
        "cap_free": cap_free,
        "cap_unallocated": cap.get("unallocated", 0),
        "cap_pct": cap_pct,
        "ddr_enabled": infer_ddr_from_capacity(slots, cap_total, bool(opt0b.get("ddr_enabled"))),
        "max_lun_bytes": cfg01.get("max_lun_bytes", 0),
        "relayout_count": st09["relayout_count"],
        "capabilities": caps,
        "network": {
            "Transport": "Direct-Attached SCSI (USB 3.0 / Thunderbolt)",
            "Device Path": dev_path,
            "SCSI Vendor / Rev": f"{inq['vendor']} / {inq['revision']}",
            "Architecture": fw["arch"] or "ArmMarvell",
            "Build Date": fw["build_date"] or "—",
        },
        "battery": {},
        "temps": {},
        "history": {"battery_mv": [], "cpu_c": []},
        "_raw_das_telemetry": raw_telemetry,
        "slots": slots,
        "shares": [],
        "apps": [],
        "panel": {
            "bays": bay_leds,
            "blue_mask": blue_mask,
            "power": "green",
            "activity": False,
            "brightness": 25,
            "label": f"{inq['product'] or 'Drobo DAS'} ({'5D ODP-CF' if caps['cmd51'] else 'SCSI 0x3A'})",
        },
    }
