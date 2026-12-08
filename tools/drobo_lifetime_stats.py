#!/usr/bin/env python3
"""OpenDrobo Lifetime Biography & Heirloom Stats Extractor (100% Read-Only, Zero Dependencies).

Pulls and summarizes the complete lifetime history of a Drobo 5N / 5N2 / 5D (including 100%
unmodified STOCK firmware!) from ANY combination of three strictly read-only sources:

  1. --diag <DroboDiags.zip>   Official Drobo Dashboard -> Help & Support -> Get Diagnostics `.zip`
                               (EASIEST & DEEPEST on 100% stock firmware — zero mods, zero reboot!)
  2. --dom  <folder>           Backed-up internal eUSB DOM folder (`/bd0` files: bootCount, amitLog,
                               eventLog, userEventLog, RebootReason, hibHdr, Crashlogs/*)
  3. --ip   <DROBO_IP>         Live read-only stock LAN snapshot over Ethernet (UDP 5002 + TCP 5000/5001)

What It Extracts:
  - Identity, "Birthday" (first-ever logged boot), calendar age, lifetime bootCount & firmware timeline
  - Cumulative logged Power-On Hours / Days / Years, longest continuous uptime streak & session stats
  - Complete Lifetime Drive Roster (every HDD & mSATA SSD ever inserted: serial, model, capacity, dates)
  - Failed/expunged drives, bad-sector repairs, rebuilds & degraded relayout history
  - Total data scrubbed (zones & estimated TiB), ClusterScavenger & defrag counters
  - Year-by-year capacity growth timeline (peak used TiB, peak pool size, lowest free %)
  - Power cuts, clean shutdowns, OS crashes, AMIT battery preservation stats & PMU battery discharge cycles
  - Live SMART attributes (Power-On Hours, Reallocated/Pending Sectors, Total LBAs Read/Written),
    PMU voltages/temperatures, Linux eth0 RX/TX bytes & PerfLog throughput stats (when in Diagnostics)

Usage Examples:
  # 1. Analyze a 1-click stock Drobo Dashboard Diagnostics .zip (recommended for untouched stock Drobos!):
  python tools/drobo_lifetime_stats.py --diag DRB134201A01182_20261208.zip --out-md my_5n_biography.md

  # 2. Analyze an extracted internal eUSB DOM backup folder:
  python tools/drobo_lifetime_stats.py --dom devices/drobo-5n/dom/live-files --out-md 5n_dom_stats.md

  # 3. Query a stock Drobo 5N/5N2 live over LAN (strictly read-only):
  python tools/drobo_lifetime_stats.py --ip 192.168.1.50

  # 4. Combine ALL sources + save decrypted diagnostic logs & JSON:
  python tools/drobo_lifetime_stats.py --diag diags.zip --dom D:\\5N_DOM --ip 192.168.1.50 ^
      --out-md heirloom_5n.md --out-json heirloom_5n.json --dump-decrypted D:\\5N_decrypted_logs

Provided AS-IS under GNU GPL-3.0 with NO warranty. Strictly read-only — never writes to your Drobo.
"""

from __future__ import annotations

import argparse
import collections
import datetime
import html
import json
import os
import re
import socket
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Allow importing dashboard/reference/tsak/drobo_vitals.py for live stock LAN queries
_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
_TSAK_DIR = _REPO_ROOT / "dashboard" / "reference" / "tsak"
if str(_TSAK_DIR) not in sys.path:
    sys.path.insert(0, str(_TSAK_DIR))

try:
    import drobo_vitals as _vitals  # type: ignore
except ImportError:
    _vitals = None

# ---------------------------------------------------------------------------
# Constants (Verified from Drobo `decrypt.go`, `decodeData.go`, `eventlog.go`, `perfLog.go`)
# ---------------------------------------------------------------------------

V2_ENC_HEADER = b"DataRobotics Encrypted Data File Format: v2\n"
V2_SEED = 0x137B12A4

BINARY_HDR_FMT = ">IIIIII32sI32sIIII"
BINARY_HDR_SIZE = struct.calcsize(BINARY_HDR_FMT)  # 108 bytes (exact decodeData.go BinaryHdr)
EVENTLOG_HDR_SIZE = 72
EVENTLOG_REC_SIZE = 128
EVENTLOG_MAX_ENTRIES = 8000

BIN_TYPE_FLASH_LOG = 0
BIN_TYPE_DISK_LOG = 1
BIN_TYPE_CACHED_LOG = 2
BIN_TYPE_ZONE_TABLE = 3
BIN_TYPE_PERF_LOG = 4

PLATFORM_NAMES: dict[int, str] = {
    0: "Drobo", 1: "Drobie", 2: "DroboPro", 3: "Drobo3", 4: "DroboNAS",
    5: "Gort", 6: "Voltron", 7: "B800i", 8: "B800fs", 9: "Drobo 5D",
    10: "Drobo 5N", 11: "B810n", 12: "B810i", 13: "Bender (5D3)", 14: "Gerty (8D)",
}

# Verified `amitHistoryDisplay` (vxWorks 4.2.1 @ 0x010a96bc) legend
AMIT_LEGEND: dict[str, str] = {
    ".": "AllPass (battery preserved DRAM)",
    "o": "DRAM-Invalid (cold boot / no battery)",
    "_": "NoHdr (initial boot / cleared)",
    "=": "EqualBadHdr",
    "@": "InequalGoodHdr",
    "*": "CorruptHdr",
    "X": "CorruptPattern",
}

# Known Drobo User Event Log (`UELog`) numeric event templates
UELOG_LABELS: dict[int, str] = {
    100: "System booted",
    101: "System shutdown / reboot",
    102: "Power / AC status event",
    103: "Battery / power recovery event",
    106: "System time synchronized",
    125: "Daily capacity & uptime heartbeat",
    200: "Drive inserted into bay",
    201: "Drive removed from bay",
    219: "Data protection / relayout event",
    222: "Drive online in bay",
    223: "Accelerator Cache SSD online",
    225: "Accelerator Cache SSD active",
    521: "Volume mounted",
    610: "Network link up",
    612: "Network IP configured",
    650: "Firmware update started",
    652: "Firmware update completed",
    653: "Firmware version verified",
    670: "Thermal / fan alert",
    671: "Thermal / fan normal",
    1500: "DroboApp installed",
    1501: "DroboApp started",
    1502: "DroboApp stopped",
    1503: "DroboApp status",
}

# Size multipliers in GiB (binary)
_SIZE_UNIT_GIB: dict[str, float] = {
    "b": 1.0 / (1024 ** 3),
    "kb": 1.0 / (1024 ** 2),
    "kib": 1.0 / (1024 ** 2),
    "mb": 1.0 / 1024.0,
    "mib": 1.0 / 1024.0,
    "gb": 1.0,
    "gib": 1.0,
    "tb": 1024.0,
    "tib": 1024.0,
}

# ---------------------------------------------------------------------------
# V2 Decryption & Binary Log Decoders
# ---------------------------------------------------------------------------


def decrypt_v2(raw: bytes) -> str:
    """Decrypt a Drobo v2 encrypted diagnostic/crashlog file (or return plaintext if unencrypted)."""
    if not raw.startswith(V2_ENC_HEADER):
        return raw.decode("latin-1", "replace")
    payload = raw[len(V2_ENC_HEADER):]
    seed = V2_SEED
    out = bytearray(len(payload))
    for i, b in enumerate(payload):
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        xv = (seed >> 24) & 0xFF
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        rv = ((seed >> 24) & 0xFF) % 8
        rot = ((b << rv) | (b >> (8 - rv))) & 0xFF
        out[i] = rot ^ xv
    return out.decode("latin-1", "replace")


@dataclass
class LogRecord:
    ts: int
    msg_id: int
    text: str
    source: str


def _cstr(b: bytes) -> str:
    return b.split(b"\x00", 1)[0].decode("ascii", "replace").strip()


def parse_binary_hdr(data: bytes) -> dict[str, Any] | None:
    """Parse a 112-byte big-endian Drobo Diagnostic `BinaryHdr` if present and plausible."""
    if len(data) < BINARY_HDR_SIZE:
        return None
    fields = struct.unpack(BINARY_HDR_FMT, data[:BINARY_HDR_SIZE])
    (
        hdr_ver, bin_type, fmt_ver, platform, arch, endianness,
        fw_ver, os_id, os_ver, created_ts, _r1, _r2, img_size,
    ) = fields
    if hdr_ver not in (1, 2, 3) or bin_type > 10 or arch > 2 or endianness > 1:
        return None
    if img_size == 0 or img_size > len(data) - BINARY_HDR_SIZE + 1024 * 1024:
        # Allow slightly padded or exact size, reject nonsense headers
        if img_size > 200 * 1024 * 1024:
            return None
    return {
        "header_version": hdr_ver,
        "binary_type": bin_type,
        "format_version": fmt_ver,
        "platform_id": platform,
        "platform": PLATFORM_NAMES.get(platform, f"Platform({platform})"),
        "arch": "MIPS" if arch == 1 else "ARM",
        "endianness": "BE" if endianness else "LE",
        "firmware_version": _cstr(fw_ver),
        "os_version": _cstr(os_ver),
        "creation_ts": created_ts,
        "image_size": img_size,
    }


def parse_eventlog_bytes(data: bytes, source: str) -> tuple[list[LogRecord], dict[str, Any]]:
    """Decode raw DOM `eventLog`/`userEventLog`, `BinaryHdr`-wrapped `.bin`, or plaintext `.txt`."""
    meta: dict[str, Any] = {"source": source, "format": "unknown", "wrapped": False}
    records: list[LogRecord] = []

    # Case 1: BinaryHdr-wrapped EventLog / FlashLog / DiskLog (from Dashboard Diagnostics .zip)
    bhdr = parse_binary_hdr(data)
    if bhdr and bhdr["binary_type"] in (BIN_TYPE_FLASH_LOG, BIN_TYPE_DISK_LOG, BIN_TYPE_CACHED_LOG):
        meta["format"] = "binary_hdr"
        meta["binary_hdr"] = bhdr
        endian = ">" if bhdr["endianness"] == "BE" else "<"
        pos = BINARY_HDR_SIZE
        # eventLogHdr is 72 bytes (NumEntries u32, UnsafeBootCount u32, SoftwareVersion[60], PackVer u32)
        if len(data) >= pos + EVENTLOG_HDR_SIZE:
            num_entries, unsafe_boots, sw_raw, pack_ver = struct.unpack(
                endian + "II60sI", data[pos:pos + EVENTLOG_HDR_SIZE]
            )
            sw_str = _cstr(sw_raw)
            # Some FlashLogs omit the 72-byte eventLogHdr and start directly with 128-byte records
            # or a 4-byte write index; verify sw_str looks printable or PackVer is sensible.
            looks_like_el_hdr = (
                num_entries <= 100000
                and unsafe_boots <= 1000
                and (len(sw_str) == 0 or all(32 <= ord(c) < 127 for c in sw_str))
                and ((len(data) - (pos + EVENTLOG_HDR_SIZE)) % EVENTLOG_REC_SIZE == 0)
            )
            if looks_like_el_hdr:
                meta["created_sw_version"] = sw_str
                meta["created_pack_version"] = f"{pack_ver >> 16}/{pack_ver & 0xFFFF}"
                meta["unsafe_boot_count"] = unsafe_boots
                meta["num_entries_hdr"] = num_entries
                pos += EVENTLOG_HDR_SIZE
            elif (len(data) - (pos + 4)) % EVENTLOG_REC_SIZE == 0:
                write_idx = struct.unpack(endian + "I", data[pos:pos + 4])[0]
                meta["write_idx"] = write_idx
                pos += 4

        n_recs = (len(data) - pos) // EVENTLOG_REC_SIZE
        for i in range(n_recs):
            off = pos + i * EVENTLOG_REC_SIZE
            ts, mid = struct.unpack(endian + "II", data[off:off + 8])
            txt = _cstr(data[off + 8:off + EVENTLOG_REC_SIZE])
            if txt:
                records.append(LogRecord(ts=ts, msg_id=mid, text=txt, source=source))
        return records, meta

    # Case 2: Raw DOM ring buffer (4-byte LE write_idx + 8000 x 128 B = 1,024,004 B)
    if len(data) >= 4 + EVENTLOG_REC_SIZE and (len(data) - 4) % EVENTLOG_REC_SIZE == 0:
        write_idx = struct.unpack("<I", data[:4])[0]
        n_slots = (len(data) - 4) // EVENTLOG_REC_SIZE
        meta["format"] = "raw_dom_ring"
        meta["write_idx"] = write_idx
        meta["capacity_slots"] = n_slots
        # Check if slot at write_idx % n_slots is non-empty -> ring wrapped
        if n_slots > 0 and write_idx >= n_slots:
            meta["wrapped"] = True
        else:
            # Also check if entries exist beyond write_idx (ring wrapped earlier with mod index)
            next_slot = write_idx % n_slots if n_slots else 0
            if n_slots > 0 and write_idx < n_slots:
                off_check = 4 + next_slot * EVENTLOG_REC_SIZE
                ts_c = struct.unpack("<I", data[off_check:off_check + 4])[0]
                if ts_c != 0:
                    meta["wrapped"] = True

        # Read in chronological order when wrapped (start from write_idx % n_slots)
        start_slot = (write_idx % n_slots) if meta["wrapped"] and n_slots else 0
        for step in range(n_slots):
            slot = (start_slot + step) % n_slots
            off = 4 + slot * EVENTLOG_REC_SIZE
            ts, mid = struct.unpack("<II", data[off:off + 8])
            txt = _cstr(data[off + 8:off + EVENTLOG_REC_SIZE])
            if txt:
                records.append(LogRecord(ts=ts, msg_id=mid, text=txt, source=source))
        return records, meta

    # Case 3: Plaintext decoded eventlog `.txt` (`Mon Jan 2 15:04:05 UTC 2006:text`)
    txt_all = data.decode("latin-1", "replace")
    meta["format"] = "plaintext"
    for line in txt_all.splitlines():
        line = line.strip()
        if not line:
            continue
        m_cr = re.match(
            r"EventLog CREATED with s/w version\s*:\s*(.*?)\s+with disk pack version\s*:\s*(\d+\s*/\s*\d+)",
            line,
        )
        if m_cr:
            meta["created_sw_version"] = m_cr.group(1).strip()
            meta["created_pack_version"] = m_cr.group(2).replace(" ", "")
            continue
        m_ub = re.match(r"Unsafe bootcount\s*:\s*(\d+)", line)
        if m_ub:
            meta["unsafe_boot_count"] = int(m_ub.group(1))
            continue
        # UnixDate format: `Wed Dec 25 08:34:40 UTC 2013:ELM: ...`
        m_ts = re.match(
            r"^[A-Z][a-z]{2}\s+([A-Z][a-z]{2}\s+\d{1,2}\s+\d{2}:\d{2}:\d{2})\s+\w+\s+(\d{4}):(.*)$",
            line,
        )
        if m_ts:
            try:
                dt = datetime.datetime.strptime(
                    f"{m_ts.group(1)} {m_ts.group(2)}", "%b %d %H:%M:%S %Y"
                ).replace(tzinfo=datetime.timezone.utc)
                records.append(LogRecord(ts=int(dt.timestamp()), msg_id=0, text=m_ts.group(3).strip(), source=source))
                continue
            except ValueError:
                pass
        records.append(LogRecord(ts=0, msg_id=0, text=line, source=source))
    return records, meta


def parse_perflog_bytes(data: bytes) -> dict[str, Any]:
    """Decode a `BinaryHdr`-wrapped `PerfLog.bin` into per-metric summary stats."""
    bhdr = parse_binary_hdr(data)
    if not bhdr or bhdr["binary_type"] != BIN_TYPE_PERF_LOG:
        return {}
    endian = ">" if bhdr["endianness"] == "BE" else "<"
    pos = BINARY_HDR_SIZE
    num_entries = 900
    # PerfLogHeader: Name[128], PauseReason u64, RecordEntries i32, NextLogIndex i32, EntryTimes[900]
    hdr_prefix_size = 128 + 8 + 4 + 4
    if len(data) < pos + hdr_prefix_size:
        return {}
    name_raw, _pause, rec_entries, next_idx = struct.unpack(
        endian + "128sQii", data[pos:pos + hdr_prefix_size]
    )
    pos += hdr_prefix_size
    # ARM EntryTime = 12 B (u32, u32, u32); MIPS = 16 B (u64, u32, u32)
    et_size = 16 if bhdr["arch"] == "MIPS" else 12
    et_total = num_entries * et_size
    if len(data) < pos + et_total:
        return {}
    pos += et_total

    # Each PerfLogEntry = Name[128] + Desc[128] + LogEntrySize u32 + LogBytes u32 + Log[900] u64
    entry_size = 128 + 128 + 8 + num_entries * 8
    metrics: list[dict[str, Any]] = []
    while pos + entry_size <= len(data):
        ename_raw, edesc_raw, _les, _lb = struct.unpack(endian + "128s128sII", data[pos:pos + 264])
        vals = struct.unpack(endian + f"{num_entries}Q", data[pos + 264:pos + entry_size])
        pos += entry_size
        ename = _cstr(ename_raw)
        edesc = _cstr(edesc_raw)
        nonzero = [v for v in vals if v > 0]
        if ename or nonzero:
            metrics.append({
                "name": ename or "(unnamed)",
                "desc": edesc,
                "nonzero_samples": len(nonzero),
                "max": max(nonzero) if nonzero else 0,
                "avg_nonzero": round(sum(nonzero) / len(nonzero), 2) if nonzero else 0.0,
                "sum": sum(nonzero),
            })
    return {
        "name": _cstr(name_raw),
        "record_entries": rec_entries,
        "next_log_index": next_idx,
        "metrics": metrics,
    }


# ---------------------------------------------------------------------------
# Helpers: Uptime, Size & Date Parsing
# ---------------------------------------------------------------------------


def parse_drobo_duration_secs(text: str) -> int:
    """Parse Drobo uptime strings like `12Days:4Hrs:15Mins:33Secs`, `2Mins:5Secs`, `58Secs`."""
    total = 0
    matched = False
    for val, unit in re.findall(r"(\d+)\s*(Days?|Hrs?|Hours?|Mins?|Minutes?|Secs?|Seconds?)", text, re.IGNORECASE):
        v = int(val)
        u = unit.lower()
        matched = True
        if u.startswith("day"):
            total += v * 86400
        elif u.startswith("hr") or u.startswith("hour"):
            total += v * 3600
        elif u.startswith("min"):
            total += v * 60
        elif u.startswith("sec"):
            total += v
    return total if matched else -1


def parse_size_gib(val_str: str, unit_str: str) -> float:
    return float(val_str) * _SIZE_UNIT_GIB.get(unit_str.lower(), 1.0)


def fmt_ts(ts: int) -> str:
    if ts <= 0:
        return "unknown"
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def fmt_date(ts: int) -> str:
    if ts <= 0:
        return "unknown"
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d")


def fmt_duration_long(secs: int) -> str:
    if secs <= 0:
        return "0s"
    hours_total = secs / 3600.0
    days_total = secs / 86400.0
    years_total = days_total / 365.25
    d, rem = divmod(int(secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    parts = [f"{hours_total:,.1f} hrs ({d:,}d {h:02d}h {m:02d}m"]
    if years_total >= 0.1:
        parts.append(f", ~{years_total:.2f} yrs)")
    else:
        parts.append(")")
    return "".join(parts)


def fmt_bytes(n: int) -> str:
    if n < 0:
        return "0 B"
    f = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if f < 1024.0 or unit == "PiB":
            return f"{f:,.2f} {unit}" if unit != "B" else f"{int(f):,} B"
        f /= 1024.0
    return f"{n} B"


# ---------------------------------------------------------------------------
# Text Telemetry Parsers (vxLockedDiags, Crashlogs, LxSystemInfo)
# ---------------------------------------------------------------------------


def extract_text_telemetry(text: str, source_name: str, stats: dict[str, Any]) -> None:
    """Extract PMU battery cycle totals, voltages, temps, SMART tables & Linux eth0 RX/TX from text logs."""
    # 1. PMU 'A' battery discharge cycle total: `PMUCmd: "A" --> "a"\n Total = 3:36 in 7 cycles`
    for m in re.finditer(r"Total\s*=\s*(\d+:\d+(?::\d+)?)\s+in\s+(\d+)\s+cycles?", text, re.IGNORECASE):
        stats["pmu_battery_cycles"].append({
            "source": source_name,
            "total_discharge_time": m.group(1),
            "cycles": int(m.group(2)),
        })

    # 2. PMU version lines
    for m in re.finditer(r"PMU Version:\s*([^\r\n]+)", text):
        v = m.group(1).strip()
        if v not in stats["pmu_versions"]:
            stats["pmu_versions"].append(v)

    # 3. PMU voltages
    for m in re.finditer(
        r"PMU Reports Voltages:\s*\(AC\s*==\s*([0-9.]+)V\)\s*\(Batt\s*==\s*([^)]+)\)",
        text,
    ):
        stats["pmu_voltages"].append({
            "source": source_name,
            "ac_v": float(m.group(1)),
            "batt_raw": m.group(2).strip(),
        })

    # 4. CPU / PMU Core Temp
    for m in re.finditer(r"CPU Core Temp:\s*(-?\d+)\s*C,\s*PMU Core Temp\s*=\s*(-?\d+)\s*C", text):
        stats["pmu_temps"].append({
            "source": source_name,
            "cpu_c": int(m.group(1)),
            "pmu_c": int(m.group(2)),
        })

    # 5. Linux `ifconfig` RX/TX bytes (from LxSystemInfo.txt)
    for m in re.finditer(r"RX bytes:(\d+)\s*\(([^)]+)\)\s*TX bytes:(\d+)\s*\(([^)]+)\)", text):
        rx_b, tx_b = int(m.group(1)), int(m.group(3))
        if rx_b > 0 or tx_b > 0:
            stats["linux_net_counters"].append({
                "source": source_name,
                "rx_bytes": rx_b,
                "rx_human": m.group(2).strip(),
                "tx_bytes": tx_b,
                "tx_human": m.group(4).strip(),
            })

    # 6. Linux `uptime` line (from LxSystemInfo.txt)
    for m in re.finditer(r"load average:\s*([0-9.]+,\s*[0-9.]+,\s*[0-9.]+)", text):
        line_start = text.rfind("\n", 0, m.start()) + 1
        line_end = text.find("\n", m.end())
        if line_end < 0:
            line_end = len(text)
        up_line = text[line_start:line_end].strip()
        if "up " in up_line and up_line not in stats["linux_uptimes"]:
            stats["linux_uptimes"].append(up_line)

    # 7. SMART attribute parsing (handles both `smartctl`-style & VxWorks `SmartStatus` tables)
    # Track current drive context as we scan lines
    cur_slot: str | None = None
    cur_serial: str | None = None
    smart_map: dict[str, dict[str, Any]] = stats["smart_drives"]

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_ctx_slot = re.search(r"(?:Slot|Bay|Disk)\s*#?\s*(\d+)\b.*?(?:Serial|S/N|WWN)[:=>\s]+([A-Za-z0-9_-]{5,})", line, re.IGNORECASE)
        if m_ctx_slot:
            cur_slot = m_ctx_slot.group(1)
            cur_serial = m_ctx_slot.group(2).strip()
            smart_map.setdefault(cur_serial, {"serial": cur_serial, "slot": cur_slot, "attrs": {}})
            continue
        m_ser_only = re.match(r"Serial\s+Number\s*:\s*([A-Za-z0-9_-]{5,})", line, re.IGNORECASE)
        if m_ser_only:
            cur_serial = m_ser_only.group(1).strip()
            smart_map.setdefault(cur_serial, {"serial": cur_serial, "slot": cur_slot or "?", "attrs": {}})
            continue

        # Standard SMART table row: `  9 Power_On_Hours          0x0032   088   088   000    Old_age   Always       -       104436`
        # or compact VxWorks SMART row: `  9 (0x09) Power_On_Hours ... raw=104436`
        m_smart = re.match(
            r"^\s*(\d{1,3})\s+([A-Za-z0-9_/-]+)\s+0x[0-9a-fA-F]{4}\s+\d+\s+\d+\s+\d+\s+\S+\s+\S+\s+\S+\s+(\d+)",
            raw_line,
        )
        if m_smart:
            attr_id = int(m_smart.group(1))
            attr_name = m_smart.group(2)
            raw_val = int(m_smart.group(3))
            key = cur_serial or f"slot_{cur_slot or 'unknown'}"
            entry = smart_map.setdefault(key, {"serial": cur_serial or key, "slot": cur_slot or "?", "attrs": {}})
            if attr_id in (5, 9, 12, 193, 194, 196, 197, 198, 199, 241, 242):
                entry["attrs"][f"{attr_id}:{attr_name}"] = raw_val


# ---------------------------------------------------------------------------
# Live Read-Only Stock LAN Snapshot (100% Stock 5N / 5N2)
# ---------------------------------------------------------------------------


def fetch_live_lan_stats(ip: str, timeout: float = 5.0) -> dict[str, Any]:
    """Connect strictly read-only to a stock Drobo 5N/5N2 over Ethernet and collect live stats."""
    if _vitals is None:
        raise RuntimeError("drobo_vitals.py not found in dashboard/reference/tsak/")

    out: dict[str, Any] = {"ip": ip, "ok": False, "errors": []}
    # Step 1: UDP 5002 cold-start announce
    try:
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        pkt = b"DRINETTM" + b"\x00" * (_vitals.DISCOVERY_LEN - 8)
        for _ in range(3):
            udp.sendto(pkt, (ip, _vitals.PORT_DISCOVERY))
        udp.close()
    except OSError as exc:
        out["errors"].append(f"UDP 5002 announce warning: {exc}")

    # Step 2: Keep TCP 5000 notify channel open while querying TCP 5001
    s_not = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s_cmd = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s_not.settimeout(timeout)
    s_cmd.settimeout(timeout)
    try:
        s_not.connect((ip, _vitals.PORT_NOTIFY))
        s_cmd.connect((ip, _vitals.PORT_CMD))

        # Wait briefly for initial <ESATMUpdate> push on TCP 5000 to get ESAID
        esa_update: dict[str, Any] = {}
        for _ in range(3):
            fr = _vitals.read_frame(s_not)
            if fr and b"<ESATMUpdate>" in fr[3]:
                esa_update = _vitals.parse_esaupdate(fr[3])
                break
        esaid = esa_update.get("serial") or "DRB000000000000"
        out["esa_update"] = esa_update

        # Login frame (cmd 0x07, 220-byte body)
        id_b = esaid.encode("ascii", "ignore")[:20].ljust(20, b"\x00")
        login_body = (id_b + id_b).ljust(220, b"\x00")
        login_hdr = _vitals.MAGIC_CMD + bytes([_vitals.CMD_LOGIN, 0x01, 0x00, 0x00]) + struct.pack(">I", len(login_body))
        s_cmd.sendall(login_hdr + login_body)
        _vitals.read_frame(s_cmd)

        def _query(cmd_id: int, params: str = "") -> str:
            try:
                s_cmd.sendall(_vitals.pack_tmcmd(cmd_id, esaid, params))
                fr = _vitals.read_frame(s_cmd)
                if fr:
                    return fr[3].rstrip(b"\x00").decode("utf-8", "replace")
            except OSError as exc:
                out["errors"].append(f"CmdID {cmd_id}: {exc}")
            return ""

        out["sysinfo_xml"] = _query(61)
        out["config_net_xml"] = _query(30, "<Params><Network>Network</Network></Params>")
        out["firmware_xml"] = _query(32)
        out["osinfo_xml"] = _query(69)
        out["apps_xml"] = _query(77)
        out["shares_xml"] = _query(81)
        out["perf_xml"] = _query(62)
        out["fan_xml"] = _query(63)
        out["power_xml"] = _query(64)
        out["battery_xml"] = _query(67)
        out["user_eventlog_xml"] = _query(91)
        out["eventlogs_xml"] = _query(83)
        out["ok"] = True
    finally:
        for sock in (s_cmd, s_not):
            try:
                sock.close()
            except OSError:
                pass
    return out


# ---------------------------------------------------------------------------
# Main Lifetime Aggregator
# ---------------------------------------------------------------------------


def collect_from_dom(dom_dir: Path, dump_dir: Path | None = None) -> dict[str, Any]:
    """Read all lifetime telemetry files from an extracted Drobo eUSB DOM folder."""
    res: dict[str, Any] = {
        "dom_path": str(dom_dir),
        "records": [],
        "uelog_records": [],
        "log_metas": [],
        "text_blobs": [],
        "boot_count": None,
        "amit_raw": "",
        "amit_counts": {},
        "reboot_reason": "",
        "hib_hdr": None,
        "crashlog_files": [],
    }
    if not dom_dir.is_dir():
        raise FileNotFoundError(f"DOM directory not found: {dom_dir}")

    bc_path = dom_dir / "bootCount"
    if bc_path.is_file() and bc_path.stat().st_size >= 4:
        res["boot_count"] = struct.unpack("<I", bc_path.read_bytes()[:4])[0]

    amit_path = dom_dir / "amitLog"
    if amit_path.is_file():
        amit = amit_path.read_bytes().decode("ascii", "replace")
        res["amit_raw"] = amit
        res["amit_counts"] = dict(collections.Counter(amit))

    rr_path = dom_dir / "RebootReason"
    if rr_path.is_file():
        res["reboot_reason"] = _cstr(rr_path.read_bytes())

    hib_path = dom_dir / "hibHdr"
    if hib_path.is_file() and hib_path.stat().st_size >= 12:
        hb = hib_path.read_bytes()
        ver, flags, nreg = struct.unpack("<III", hb[:12])
        res["hib_hdr"] = {"version": ver, "flags": flags, "num_regions": nreg}

    el_path = dom_dir / "eventLog"
    if el_path.is_file():
        recs, meta = parse_eventlog_bytes(el_path.read_bytes(), "DOM/eventLog")
        res["records"].extend(recs)
        res["log_metas"].append(meta)

    uel_path = dom_dir / "userEventLog"
    if uel_path.is_file():
        recs, meta = parse_eventlog_bytes(uel_path.read_bytes(), "DOM/userEventLog")
        res["uelog_records"].extend(recs)
        res["log_metas"].append(meta)

    cl_dir = dom_dir / "Crashlogs"
    if cl_dir.is_dir():
        for cf in sorted(cl_dir.iterdir()):
            if not cf.is_file():
                continue
            res["crashlog_files"].append(cf.name)
            dec = decrypt_v2(cf.read_bytes())
            res["text_blobs"].append((f"DOM/Crashlogs/{cf.name}", dec))
            if dump_dir is not None:
                out_f = dump_dir / "DOM_Crashlogs" / f"{cf.name}.txt"
                out_f.parent.mkdir(parents=True, exist_ok=True)
                out_f.write_text(dec, encoding="utf-8", errors="replace")

    return res


def collect_from_diag_zip(diag_zip: Path, dump_dir: Path | None = None) -> dict[str, Any]:
    """Extract, decrypt & decode every relevant telemetry file inside a Drobo Dashboard Diagnostics .zip."""
    res: dict[str, Any] = {
        "diag_path": str(diag_zip),
        "files_seen": [],
        "records": [],
        "uelog_records": [],
        "log_metas": [],
        "text_blobs": [],
        "perflogs": [],
    }
    if not diag_zip.is_file():
        raise FileNotFoundError(f"Diagnostics zip not found: {diag_zip}")

    with zipfile.ZipFile(diag_zip, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            base = Path(name).name
            upper = base.upper()
            res["files_seen"].append(name)
            raw = zf.read(info)

            if upper.startswith(("EVENTLOG", "FLASHLOG", "DISKLOG")):
                recs, meta = parse_eventlog_bytes(raw, f"DIAG/{base}")
                res["records"].extend(recs)
                res["log_metas"].append(meta)
                if dump_dir is not None and recs:
                    out_f = dump_dir / f"{base}.decoded.txt"
                    out_f.parent.mkdir(parents=True, exist_ok=True)
                    out_f.write_text(
                        "\n".join(f"{fmt_ts(r.ts)} | {r.text}" for r in recs),
                        encoding="utf-8",
                    )
            elif upper.startswith("UELOG"):
                recs, meta = parse_eventlog_bytes(raw, f"DIAG/{base}")
                res["uelog_records"].extend(recs)
                res["log_metas"].append(meta)
                if dump_dir is not None and recs:
                    out_f = dump_dir / f"{base}.decoded.txt"
                    out_f.parent.mkdir(parents=True, exist_ok=True)
                    out_f.write_text(
                        "\n".join(f"{fmt_ts(r.ts)} | {r.text}" for r in recs),
                        encoding="utf-8",
                    )
            elif upper.startswith("PERFLOG") and not upper.endswith(".TXT"):
                pl = parse_perflog_bytes(raw)
                if pl:
                    res["perflogs"].append({"file": base, **pl})
            elif (
                upper.startswith(("VX", "LXDMESG", "DROBODIAG_", "LXSYSTEMINFO", "NASD"))
                or raw.startswith(V2_ENC_HEADER)
                or upper.endswith((".TXT", ".LOG", ".INFO"))
            ):
                dec = decrypt_v2(raw)
                res["text_blobs"].append((f"DIAG/{base}", dec))
                if dump_dir is not None:
                    out_f = dump_dir / f"{base}.txt"
                    out_f.parent.mkdir(parents=True, exist_ok=True)
                    out_f.write_text(dec, encoding="utf-8", errors="replace")

    return res


def analyze_lifetime_stats(
    dom_data: dict[str, Any] | None = None,
    diag_data: dict[str, Any] | None = None,
    lan_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge all sources into one comprehensive, deduplicated Drobo Lifetime Biography."""
    all_records: list[LogRecord] = []
    all_uelogs: list[LogRecord] = []
    all_texts: list[tuple[str, str]] = []
    log_metas: list[dict[str, Any]] = []

    if dom_data:
        all_records.extend(dom_data["records"])
        all_uelogs.extend(dom_data["uelog_records"])
        all_texts.extend(dom_data["text_blobs"])
        log_metas.extend(dom_data["log_metas"])
    if diag_data:
        all_records.extend(diag_data["records"])
        all_uelogs.extend(diag_data["uelog_records"])
        all_texts.extend(diag_data["text_blobs"])
        log_metas.extend(diag_data["log_metas"])

    # Deduplicate (ts, text) while keeping chronological order
    seen_ev: set[tuple[int, str]] = set()
    dedup_records: list[LogRecord] = []
    for r in all_records:
        key = (r.ts, r.text)
        if key not in seen_ev:
            seen_ev.add(key)
            dedup_records.append(r)
    dedup_records.sort(key=lambda r: (r.ts if 946684800 <= r.ts <= 2208988800 else 0))

    seen_ue: set[tuple[int, str]] = set()
    dedup_uelogs: list[LogRecord] = []
    for r in all_uelogs:
        key = (r.ts, r.text)
        if key not in seen_ue:
            seen_ue.add(key)
            dedup_uelogs.append(r)
    dedup_uelogs.sort(key=lambda r: (r.ts if 946684800 <= r.ts <= 2208988800 else 0))

    stats: dict[str, Any] = {
        "identity": {
            "model": "",
            "serial": "",
            "name": "",
            "pack_uuids": [],
            "created_sw_version": "",
            "created_pack_version": "",
            "current_firmware": "",
        },
        "sources": {
            "dom": dom_data["dom_path"] if dom_data else None,
            "diag": diag_data["diag_path"] if diag_data else None,
            "lan_ip": lan_data["ip"] if lan_data else None,
            "total_event_records": len(dedup_records),
            "total_uelog_records": len(dedup_uelogs),
            "any_ring_wrapped": any(m.get("wrapped") for m in log_metas),
            "log_metas": log_metas,
        },
        "timeline": {
            "first_ts": 0,
            "last_ts": 0,
            "calendar_days": 0.0,
            "dom_boot_count": dom_data["boot_count"] if dom_data else None,
            "logged_boots": 0,
            "firmware_history": [],
        },
        "uptime": {
            "total_logged_secs": 0,
            "total_logged_hours": 0.0,
            "total_logged_days": 0.0,
            "total_logged_years": 0.0,
            "duty_cycle_pct": 0.0,
            "sessions_tracked": 0,
            "longest_session_secs": 0,
            "longest_session_end_ts": 0,
            "avg_session_secs": 0,
        },
        "drives": {},
        "failures_and_rebuilds": {
            "expunged_or_failed_events": [],
            "logical_disks_removed": [],
            "critical_missing_events": 0,
            "scrubber_repair_failures": [],
            "j2_power_cycles": [],
            "rebuilds_started": 0,
            "rebuilds_completed": 0,
            "rebuild_durations": [],
            "relayouts_initiated": 0,
            "degraded_relayouts_finished": 0,
        },
        "maintenance": {
            "scrub_runs_started": 0,
            "scrub_runs_completed": 0,
            "total_userdata_zones_scrubbed": 0,
            "total_meta_zones_scrubbed": 0,
            "peak_scrub_mibs": 0.0,
            "defrag_events": 0,
            "scavenger_events": 0,
        },
        "capacity": {
            "first_snapshot": None,
            "latest_snapshot": None,
            "peak_used_gib": 0.0,
            "peak_used_ts": 0,
            "peak_total_gib": 0.0,
            "peak_total_ts": 0,
            "lowest_free_pct": 100.0,
            "lowest_free_ts": 0,
            "by_year": {},
        },
        "power_and_crashes": {
            "clean_shutdowns": 0,
            "power_switch_shutdowns": 0,
            "unexpected_reboots": 0,
            "crashdump_notices": 0,
            "crashlog_files": dom_data["crashlog_files"] if dom_data else [],
            "last_reboot_reason": dom_data["reboot_reason"] if dom_data else "",
            "reboot_reason_counts": {},
            "amit_counts": dom_data["amit_counts"] if dom_data else {},
            "amit_total_boots": len(dom_data["amit_raw"]) if dom_data else 0,
            "hib_hdr": dom_data["hib_hdr"] if dom_data else None,
            "j1_replays": 0,
            "j2_dirty_replays": 0,
        },
        "pmu_battery_cycles": [],
        "pmu_versions": [],
        "pmu_voltages": [],
        "pmu_temps": [],
        "smart_drives": {},
        "linux_net_counters": [],
        "linux_uptimes": [],
        "perflogs": diag_data["perflogs"] if diag_data else [],
        "uelog_summary": {},
        "live_lan": None,
    }

    # Check created_sw_version from BinaryHdr metadata
    for m in log_metas:
        if m.get("created_sw_version") and not stats["identity"]["created_sw_version"]:
            stats["identity"]["created_sw_version"] = m["created_sw_version"]
        if m.get("created_pack_version") and not stats["identity"]["created_pack_version"]:
            stats["identity"]["created_pack_version"] = m["created_pack_version"]

    # Track valid timestamps across all logs
    valid_ts = [
        r.ts for r in (dedup_records + dedup_uelogs)
        if 946684800 <= r.ts <= 2208988800  # 2000-01-01 .. 2040-01-01
    ]
    if valid_ts:
        stats["timeline"]["first_ts"] = min(valid_ts)
        stats["timeline"]["last_ts"] = max(valid_ts)
        stats["timeline"]["calendar_days"] = round((max(valid_ts) - min(valid_ts)) / 86400.0, 2)

    # Parse eventLog / FlashLog / DiskLog records
    fw_seen: dict[str, dict[str, Any]] = {}
    drives: dict[str, dict[str, Any]] = stats["drives"]
    rb_counts: collections.Counter[str] = collections.Counter()

    # Uptime session accumulator
    cur_session_peak = 0
    cur_session_end_ts = 0
    sessions: list[tuple[int, int]] = []

    def _close_session() -> None:
        nonlocal cur_session_peak, cur_session_end_ts
        if cur_session_peak > 0:
            sessions.append((cur_session_peak, cur_session_end_ts))
            cur_session_peak = 0
            cur_session_end_ts = 0

    def _valid_ts(t: int) -> int:
        return t if 946684800 <= t <= 2208988800 else 0

    def _record_drive(
        serial: str,
        model: str = "",
        fw: str = "",
        cap: str = "",
        slot: str = "",
        ts: int = 0,
        is_cache: bool = False,
    ) -> None:
        ser = serial.strip()
        if not ser:
            return
        vts = _valid_ts(ts)
        d = drives.setdefault(ser, {
            "serial": ser,
            "model": model.strip(),
            "firmware": fw.strip(),
            "capacity": cap.strip(),
            "type": "mSATA Cache SSD" if is_cache else "HDD",
            "slots": [],
            "first_ts": vts,
            "last_ts": vts,
            "sightings": 0,
        })
        if model.strip() and not d["model"]:
            d["model"] = model.strip()
        if fw.strip() and not d["firmware"]:
            d["firmware"] = fw.strip()
        if cap.strip() and not d["capacity"]:
            d["capacity"] = cap.strip()
        if is_cache:
            d["type"] = "mSATA Cache SSD"
        if slot and slot not in d["slots"]:
            d["slots"].append(slot)
        if vts > 0:
            if d["first_ts"] == 0 or vts < d["first_ts"]:
                d["first_ts"] = vts
            if vts > d["last_ts"]:
                d["last_ts"] = vts
        d["sightings"] += 1

    def _record_capacity(ts: int, free_gib: float, free_pct: float, used_gib: float, used_pct: float) -> None:
        vts = _valid_ts(ts)
        total_gib = free_gib + used_gib
        snap = {
            "ts": vts,
            "date": fmt_date(vts),
            "used_gib": round(used_gib, 2),
            "free_gib": round(free_gib, 2),
            "total_gib": round(total_gib, 2),
            "used_pct": round(used_pct, 2),
            "free_pct": round(free_pct, 2),
        }
        cap = stats["capacity"]
        if cap["first_snapshot"] is None:
            cap["first_snapshot"] = snap
        cap["latest_snapshot"] = snap
        if used_gib > cap["peak_used_gib"]:
            cap["peak_used_gib"] = round(used_gib, 2)
            cap["peak_used_ts"] = vts
        if total_gib > cap["peak_total_gib"]:
            cap["peak_total_gib"] = round(total_gib, 2)
            cap["peak_total_ts"] = vts
        if free_pct < cap["lowest_free_pct"] and total_gib > 1.0:
            cap["lowest_free_pct"] = round(free_pct, 2)
            cap["lowest_free_ts"] = vts
        if vts > 0:
            yr = str(datetime.datetime.fromtimestamp(vts, datetime.timezone.utc).year)
            yrec = cap["by_year"].setdefault(yr, {
                "samples": 0, "max_used_gib": 0.0, "max_total_gib": 0.0, "min_free_pct": 100.0
            })
            yrec["samples"] += 1
            yrec["max_used_gib"] = round(max(yrec["max_used_gib"], used_gib), 2)
            yrec["max_total_gib"] = round(max(yrec["max_total_gib"], total_gib), 2)
            yrec["min_free_pct"] = round(min(yrec["min_free_pct"], free_pct), 2)

    for rec in dedup_records:
        txt = rec.text
        ts = _valid_ts(rec.ts)

        # Boot banner: `ELM: Boot 5N DRB134201A01182 Flags: 0xc0, ..., ver: 8.30.62261(3.1.0) ...`
        m_boot = re.search(r"ELM:\s*Boot\s+(\S+)\s+([A-Z0-9]{8,}).*?ver:\s*([^\s,]+)", txt)
        if m_boot:
            _close_session()
            stats["timeline"]["logged_boots"] += 1
            model, serial, ver = m_boot.group(1), m_boot.group(2), m_boot.group(3)
            if not stats["identity"]["model"]:
                stats["identity"]["model"] = model
            if not stats["identity"]["serial"]:
                stats["identity"]["serial"] = serial
            stats["identity"]["current_firmware"] = ver
            fw_rec = fw_seen.setdefault(ver, {"version": ver, "boots": 0, "first_ts": ts, "last_ts": ts})
            fw_rec["boots"] += 1
            if ts > 0:
                if fw_rec["first_ts"] == 0 or ts < fw_rec["first_ts"]:
                    fw_rec["first_ts"] = ts
                if ts > fw_rec["last_ts"]:
                    fw_rec["last_ts"] = ts
            continue

        if txt.startswith("SYSTEM BOOTING"):
            _close_session()
            continue

        # Pack UUID: `COMMITTING TO LOAD disk pack 0x3e5472553e5472c9/5`
        m_pack = re.search(r"disk pack\s+(0x[0-9a-fA-F]+(?:/\d+)?)", txt)
        if m_pack:
            pu = m_pack.group(1)
            if pu not in stats["identity"]["pack_uuids"]:
                stats["identity"]["pack_uuids"].append(pu)

        # Drive sightings: `DPM: slot 4 contains LD #0 (1.81TiB) WWN=>S2F0D0V5 ST2000DM001-1CH1SATA CC27`
        m_drv = re.search(
            r"DPM:\s*slot\s+(\d+)\s+contains\s+LD\s+#(\d+)\s*\(([^)]+)\)\s*WWN=>(\S+)\s*(.*)",
            txt,
        )
        if m_drv:
            slot_s, _ld_s, cap_s, serial_s, rest = m_drv.groups()
            parts = rest.strip().split()
            model_s = parts[0] if parts else ""
            fw_s = parts[-1] if len(parts) >= 2 else ""
            _record_drive(
                serial=serial_s,
                model=model_s,
                fw=fw_s,
                cap=cap_s,
                slot=slot_s,
                ts=ts,
                is_cache=(slot_s == "5"),
            )
            continue

        # DUD daily uptime + capacity heartbeat:
        # `DUD: Array uptime is 9Days:3Secs, Capacity: Free=8.31TiB(76.67%), Used=2.53TiB(23.33%)`
        if txt.startswith("DUD: Array uptime is"):
            m_up = re.search(r"Array uptime is\s+([^,]+)", txt)
            if m_up:
                dur = parse_drobo_duration_secs(m_up.group(1))
                if dur >= 0:
                    if dur < cur_session_peak:
                        _close_session()
                    cur_session_peak = max(cur_session_peak, dur)
                    cur_session_end_ts = ts
            m_cap = re.search(
                r"Free=([0-9.]+)(B|KiB|MiB|GiB|TiB|KB|MB|GB|TB)\(([0-9.]+)%\),\s*"
                r"Used=([0-9.]+)(B|KiB|MiB|GiB|TiB|KB|MB|GB|TB)\(([0-9.]+)%\)",
                txt,
                re.IGNORECASE,
            )
            if m_cap:
                _record_capacity(
                    ts,
                    parse_size_gib(m_cap.group(1), m_cap.group(2)),
                    float(m_cap.group(3)),
                    parse_size_gib(m_cap.group(4), m_cap.group(5)),
                    float(m_cap.group(6)),
                )
            continue

        # Failures, removals, repairs & rebuilds
        fr = stats["failures_and_rebuilds"]
        if "probably failed" in txt or "probably expunged" in txt:
            fr["expunged_or_failed_events"].append({"ts": ts, "date": fmt_ts(ts), "text": txt})
        elif "DPM::deleteLogicalDisk:" in txt:
            fr["logical_disks_removed"].append({"ts": ts, "date": fmt_ts(ts), "text": txt})
        elif "missing disk" in txt and "CRITICAL" in txt:
            fr["critical_missing_events"] += 1
        elif "SCRUBBER: region repair failed" in txt:
            fr["scrubber_repair_failures"].append({"ts": ts, "date": fmt_ts(ts), "text": txt})
        elif "power cycling slot" in txt:
            fr["j2_power_cycles"].append({"ts": ts, "date": fmt_ts(ts), "text": txt})
        elif "LM: rebuild initiated" in txt:
            fr["rebuilds_started"] += 1
        elif "LM: rebuild completed" in txt:
            fr["rebuilds_completed"] += 1
            fr["rebuild_durations"].append({"ts": ts, "date": fmt_ts(ts), "text": txt})
        elif "LM: Relayout initiated" in txt:
            fr["relayouts_initiated"] += 1
        elif "LM: Degraded relayout finished" in txt:
            fr["degraded_relayouts_finished"] += 1

        # Maintenance: Scrubbing, Defrag, Scavenger
        mt = stats["maintenance"]
        if "SCRUB:: STARTING" in txt:
            mt["scrub_runs_started"] += 1
        elif "SCRUB::scrub finished" in txt:
            mt["scrub_runs_completed"] += 1
            m_sc = re.search(r"Scrubbed\s+(\d+)\s+(userdata|metadata|meta)\s+Zones.*?~([0-9.]+)\s*MiB/s", txt, re.IGNORECASE)
            if m_sc:
                zcnt = int(m_sc.group(1))
                kind = m_sc.group(2).lower()
                rate = float(m_sc.group(3))
                if kind == "userdata":
                    mt["total_userdata_zones_scrubbed"] += zcnt
                else:
                    mt["total_meta_zones_scrubbed"] += zcnt
                if rate > mt["peak_scrub_mibs"]:
                    mt["peak_scrub_mibs"] = rate
            else:
                m_sc2 = re.search(r"Scrubbed\s+(\d+)\s+(userdata|metadata|meta)", txt, re.IGNORECASE)
                if m_sc2:
                    if m_sc2.group(2).lower() == "userdata":
                        mt["total_userdata_zones_scrubbed"] += int(m_sc2.group(1))
                    else:
                        mt["total_meta_zones_scrubbed"] += int(m_sc2.group(1))
        elif txt.startswith("Defrag"):
            mt["defrag_events"] += 1
        elif txt.startswith("CS:"):
            mt["scavenger_events"] += 1

        # Power, RebootReason, Crashes & Journal Replays
        pc = stats["power_and_crashes"]
        if txt.startswith("RebootReason:"):
            reason_body = re.sub(r"^RebootReason:\s*\d{8}\s+\d{2}:\d{2}\s*", "", txt).strip()
            rb_counts[reason_body] += 1
            low = reason_body.lower()
            if any(w in low for w in ("unexpected", "crash", "watchdog", "panic", "assert", "power fail")):
                pc["unexpected_reboots"] += 1
            elif any(w in low for w in ("shutdown", "safe reboot", "standby", "restart")):
                pc["clean_shutdowns"] += 1
        elif txt.startswith("Power switch shutdown"):
            pc["power_switch_shutdowns"] += 1
        elif "Crashdump flash file exists" in txt:
            pc["crashdump_notices"] += 1
        elif "J1R:replay" in txt and "replayed" in txt and "replayed 0 " not in txt:
            pc["j1_replays"] += 1
        elif "J2::hotPlug: added disk was DIRTY" in txt or "DIRTY, replaying" in txt:
            pc["j2_dirty_replays"] += 1

    _close_session()

    # Process User Event Log (`userEventLog` / `UELog`) — adds extra drive serials & event counts
    ue_counts: collections.Counter[int] = collections.Counter()
    for rec in dedup_uelogs:
        m_ue = re.match(r"^(\d+):(.*)$", rec.text)
        if not m_ue:
            continue
        eid = int(m_ue.group(1))
        body = m_ue.group(2)
        ue_counts[eid] += 1
        kv = dict(re.findall(r'([A-Z0-9_]+)="([^"]*)"', body))
        if eid in (222, 223, 225) and "SERIAL_NUMBER" in kv:
            _record_drive(
                serial=kv["SERIAL_NUMBER"],
                cap=kv.get("CAPACITY", ""),
                slot=kv.get("SLOT_NUMBER", ""),
                ts=rec.ts,
                is_cache=(eid == 225 or kv.get("SLOT_NUMBER") == "5"),
            )

    stats["uelog_summary"] = {
        f"{eid} ({UELOG_LABELS.get(eid, 'Event')})": cnt
        for eid, cnt in ue_counts.most_common(25)
    }

    # Finalize uptime metrics
    if sessions:
        total_secs = sum(s[0] for s in sessions)
        longest_secs, longest_ts = max(sessions, key=lambda s: s[0])
        up = stats["uptime"]
        up["total_logged_secs"] = total_secs
        up["total_logged_hours"] = round(total_secs / 3600.0, 2)
        up["total_logged_days"] = round(total_secs / 86400.0, 2)
        up["total_logged_years"] = round(total_secs / (86400.0 * 365.25), 3)
        up["sessions_tracked"] = len(sessions)
        up["longest_session_secs"] = longest_secs
        up["longest_session_end_ts"] = longest_ts
        up["avg_session_secs"] = total_secs // len(sessions)
        if stats["timeline"]["calendar_days"] > 0:
            up["duty_cycle_pct"] = round(
                min(100.0, (up["total_logged_days"] / stats["timeline"]["calendar_days"]) * 100.0), 1
            )

    # Sort firmware history chronologically
    stats["timeline"]["firmware_history"] = sorted(
        fw_seen.values(), key=lambda x: (x["first_ts"], x["version"])
    )
    stats["power_and_crashes"]["reboot_reason_counts"] = dict(rb_counts.most_common(15))

    # Extract deep text telemetry from Crashlogs, vxLockedDiags, LxSystemInfo
    for src_name, blob in all_texts:
        extract_text_telemetry(blob, src_name, stats)

    # Merge live LAN snapshot if provided
    if lan_data and lan_data.get("ok"):
        upd = lan_data.get("esa_update") or {}
        if upd.get("model") and not stats["identity"]["model"]:
            stats["identity"]["model"] = upd["model"]
        if upd.get("serial") and not stats["identity"]["serial"]:
            stats["identity"]["serial"] = upd["serial"]
        if upd.get("name"):
            stats["identity"]["name"] = upd["name"]
        if upd.get("firmware"):
            stats["identity"]["current_firmware"] = upd["firmware"]
        for sl in upd.get("slots", []):
            if sl.get("serial"):
                cap_gib = sl.get("capacity", 0) / (1024 ** 3)
                cap_str = f"{cap_gib / 1024:.2f}TiB" if cap_gib >= 1024 else f"{cap_gib:.1f}GiB"
                _record_drive(
                    serial=sl["serial"],
                    model=sl.get("make", ""),
                    fw=sl.get("fw", ""),
                    cap=cap_str if cap_gib > 0 else "",
                    slot=str(sl.get("slot", "")),
                    is_cache=(sl.get("disk_type") not in ("", "0", None) or str(sl.get("slot")) == "5"),
                )
        sys_uptime = 0
        sys_temp = ""
        m_su = re.search(r"<UpTime>(\d+)</UpTime>", lan_data.get("sysinfo_xml", ""))
        if m_su:
            sys_uptime = int(m_su.group(1))
        m_st = re.search(r"<Temperature>([^<]+)</Temperature>", lan_data.get("sysinfo_xml", ""))
        if m_st:
            sys_temp = m_st.group(1).strip()
        stats["live_lan"] = {
            "ip": lan_data["ip"],
            "name": upd.get("name", ""),
            "model": upd.get("model", ""),
            "serial": upd.get("serial", ""),
            "firmware": upd.get("firmware", ""),
            "current_uptime_secs": sys_uptime,
            "temperature_c": sys_temp,
            "cap_total_bytes": upd.get("cap_total", 0),
            "cap_used_bytes": upd.get("cap_used", 0),
            "cap_free_bytes": upd.get("cap_free", 0),
            "relayout_count": upd.get("relayout_count", 0),
            "slots": upd.get("slots", []),
            "errors": lan_data.get("errors", []),
        }

    return stats


# ---------------------------------------------------------------------------
# Report Formatters (cp1252-safe Terminal + Keepsake Markdown)
# ---------------------------------------------------------------------------


def render_markdown_report(stats: dict[str, Any]) -> str:
    """Render a keepsake Markdown 'Drobo Lifetime Biography & Stats' report."""
    ident = stats["identity"]
    tl = stats["timeline"]
    up = stats["uptime"]
    fr = stats["failures_and_rebuilds"]
    mt = stats["maintenance"]
    cap = stats["capacity"]
    pc = stats["power_and_crashes"]
    src = stats["sources"]

    title_id = f"{ident['model'] or 'Drobo'} ({ident['serial'] or 'Unknown Serial'})"
    lines: list[str] = [
        f"# Drobo Lifetime Biography & Stats — {title_id}",
        "",
        f"*Generated strictly read-only by `tools/drobo_lifetime_stats.py` on {datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}.*",
        "",
        "---",
        "",
        "## 1. Identity & Lifetime Odometer",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| **Model / Name** | {ident['model'] or 'Unknown'}{(' (' + ident['name'] + ')') if ident['name'] else ''} |",
        f"| **Serial Number** | `{ident['serial'] or 'Unknown'}` |",
        f"| **Current / Latest Firmware** | `{ident['current_firmware'] or 'Unknown'}` |",
    ]
    if ident["created_sw_version"]:
        lines.append(f"| **Pack Created On Firmware / Layout** | `{ident['created_sw_version']}` (`{ident['created_pack_version']}`) |")
    if ident["pack_uuids"]:
        lines.append(f"| **Disk Pack UUID(s) Seen** | {', '.join(f'`{u}`' for u in ident['pack_uuids'])} |")
    if tl["first_ts"]:
        lines.append(f"| **First Logged Boot (\"Birthday\")** | **{fmt_ts(tl['first_ts'])}** |")
        lines.append(f"| **Latest Logged Event** | {fmt_ts(tl['last_ts'])} ({tl['calendar_days']:,.1f} calendar days / ~{tl['calendar_days']/365.25:.2f} years) |")
    if tl["dom_boot_count"] is not None:
        lines.append(f"| **Exact Lifetime Boot Count (`/bd0/bootCount`)** | **{tl['dom_boot_count']:,} boots** (logged in ring: {tl['logged_boots']:,}) |")
    else:
        lines.append(f"| **Logged Boots (in event log)** | **{tl['logged_boots']:,} boots** *(back up `/bd0/bootCount` for exact lifetime total)* |")
    if up["total_logged_secs"] > 0:
        wrap_note = " *(ring wrapped — minimum lower bound!)*" if src["any_ring_wrapped"] else ""
        lines.append(f"| **Cumulative Logged Power-On Time** | **{fmt_duration_long(up['total_logged_secs'])}**{wrap_note} |")
        lines.append(f"| **Estimated Duty Cycle** | **{up['duty_cycle_pct']:.1f}%** of logged calendar span ({up['sessions_tracked']:,} sessions, avg {fmt_duration_long(up['avg_session_secs'])}) |")
        lines.append(f"| **Longest Continuous Uptime Streak** | **{fmt_duration_long(up['longest_session_secs'])}** (ended {fmt_date(up['longest_session_end_ts'])}) |")
    if stats["live_lan"]:
        ll = stats["live_lan"]
        lines.append(f"| **Live Current Session Uptime (`{ll['ip']}`)** | {fmt_duration_long(ll['current_uptime_secs'])} (Chassis Temp: {ll['temperature_c'] or '?'} C) |")
    lines.append(f"| **Total Log Records Analyzed** | {src['total_event_records']:,} system events + {src['total_uelog_records']:,} user events |")

    # 2. Firmware Version Timeline
    if tl["firmware_history"]:
        lines += [
            "",
            "---",
            "",
            "## 2. Firmware Version History",
            "",
            "| Firmware Version | First Booted | Last Booted | Logged Boots |",
            "|---|---|---|---:|",
        ]
        for fw in tl["firmware_history"]:
            lines.append(f"| `{fw['version']}` | {fmt_date(fw['first_ts'])} | {fmt_date(fw['last_ts'])} | {fw['boots']:,} |")

    # 3. Complete Lifetime Drive Roster
    drives_sorted = sorted(stats["drives"].values(), key=lambda d: (d["first_ts"] or 9999999999, d["serial"]))
    lines += [
        "",
        "---",
        "",
        f"## 3. Complete Lifetime Drive Roster ({len(drives_sorted)} Unique Drives Seen)",
        "",
    ]
    if drives_sorted:
        lines += [
            "| Serial Number | Model | FW | Capacity | Role | Bay(s) | First Seen | Last Seen | Sightings |",
            "|---|---|---|---|---|---|---|---|---:|",
        ]
        for d in drives_sorted:
            slots_str = ", ".join(sorted(d["slots"])) or "-"
            lines.append(
                f"| `{d['serial']}` | {d['model'] or '-'} | {d['firmware'] or '-'} | {d['capacity'] or '-'} "
                f"| {d['type']} | {slots_str} | {fmt_date(d['first_ts'])} | {fmt_date(d['last_ts'])} | {d['sightings']:,} |"
            )
    else:
        lines.append("*No drive sightings found in provided inputs.*")

    # 4. SMART Drive Odometers (from vxLockedDiags — only render drives with parsed SMART attributes)
    populated_smart = [sd for sd in stats["smart_drives"].values() if sd.get("attrs")]
    if populated_smart:
        lines += [
            "",
            "---",
            "",
            "## 4. Drive SMART Health & Hardware Odometers (From Diagnostics)",
            "",
            "| Drive Serial / Slot | Power-On Hours | Power Cycles | Reallocated (05) | Pending (C5) | Uncorrectable (C6) | Temp (C) | Total LBAs Written / Read |",
            "|---|---:|---:|---:|---:|---:|---:|---|",
        ]
        for sd in populated_smart:
            a = sd["attrs"]
            def _a(aid: int) -> str:
                for k, v in a.items():
                    if k.startswith(f"{aid}:"):
                        return f"{v:,}"
                return "-"
            lba_w = _a(241)
            lba_r = _a(242)
            lba_str = f"W: {lba_w} / R: {lba_r}" if (lba_w != "-" or lba_r != "-") else "-"
            lines.append(
                f"| `{sd['serial']}` (Bay {sd['slot']}) | {_a(9)} | {_a(12)} | {_a(5)} | {_a(197)} | {_a(198)} | {_a(194)} | {lba_str} |"
            )

    # 5. Failed Drives, Bad Sectors, Rebuilds & Scrubbing
    # Each userdata zone on 5N is ~256 MiB..~1 GiB; estimate conservatively at 256 MiB/zone minimum
    est_scrub_tib = (mt["total_userdata_zones_scrubbed"] * 256.0) / (1024.0 * 1024.0)
    lines += [
        "",
        "---",
        "",
        "## 5. Failed Drives, Rebuilds, Self-Healing & Maintenance",
        "",
        "| Event Category | Lifetime Count | Notes |",
        "|---|---:|---|",
        f"| **Failed / Expunged Drive Events** | {len(fr['expunged_or_failed_events']):,} | Drives ejected or marked failed by BeyondRAID |",
        f"| **Logical Disks Removed (`deleteLogicalDisk`)** | {len(fr['logical_disks_removed']):,} | Permanent drive removals / replacements |",
        f"| **Critical Missing-Disk Alerts** | {fr['critical_missing_events']:,} | Pack temporarily missing a critical member |",
        f"| **Scrubber Region Repair Failures** | {len(fr['scrubber_repair_failures']):,} | Bad-sector repair errors caught by `DataScrubber` |",
        f"| **J2 Flush-Failure Bay Power Cycles** | {len(fr['j2_power_cycles']):,} | Unresponsive bay reset by `J2::doSpill` |",
        f"| **Rebuilds Initiated / Completed** | {fr['rebuilds_started']:,} / {fr['rebuilds_completed']:,} | Automatic BeyondRAID data protection rebuilds |",
        f"| **Relayouts Initiated / Degraded Finished** | {fr['relayouts_initiated']:,} / {fr['degraded_relayouts_finished']:,} | Background stripe & mirror relayouts |",
        f"| **Data Scrub Runs (Started / Completed)** | {mt['scrub_runs_started']:,} / {mt['scrub_runs_completed']:,} | Peak scrub speed: **{mt['peak_scrub_mibs']:.1f} MiB/s** |",
        f"| **Total Userdata Zones Scrubbed** | {mt['total_userdata_zones_scrubbed']:,} | Minimum ~**{est_scrub_tib:,.1f} TiB** scrubbed (at >=256 MiB/zone) |",
        f"| **ClusterScavenger / Defrag Events** | {mt['scavenger_events']:,} / {mt['defrag_events']:,} | Thin-provisioning reclamation & defragmentation |",
    ]
    if fr["expunged_or_failed_events"] or fr["logical_disks_removed"] or fr["scrubber_repair_failures"]:
        lines += ["", "### Notable Drive Failure / Removal / Rebuild Log Highlights", ""]
        notable = (
            fr["scrubber_repair_failures"]
            + fr["j2_power_cycles"]
            + fr["expunged_or_failed_events"]
            + fr["logical_disks_removed"]
            + fr["rebuild_durations"]
        )
        notable.sort(key=lambda x: x["ts"])
        for item in notable[:30]:
            lines.append(f"- `{item['date']}` — {item['text']}")
        if len(notable) > 30:
            lines.append(f"- *...and {len(notable) - 30:,} more events (see JSON export for full list).*")

    # 6. Capacity Growth History
    lines += [
        "",
        "---",
        "",
        "## 6. Storage Capacity Growth Over Time",
        "",
    ]
    if cap["first_snapshot"]:
        fs = cap["first_snapshot"]
        ls = cap["latest_snapshot"]
        lines += [
            f"- **First Recorded Pool State ({fs['date']}):** {fs['used_gib']/1024:.2f} TiB used / {fs['total_gib']/1024:.2f} TiB total ({fs['used_pct']:.1f}% full)",
            f"- **Latest Recorded Pool State ({ls['date']}):** {ls['used_gib']/1024:.2f} TiB used / {ls['total_gib']/1024:.2f} TiB total ({ls['used_pct']:.1f}% full)",
            f"- **All-Time Peak Used Storage:** **{cap['peak_used_gib']/1024:.2f} TiB** ({fmt_date(cap['peak_used_ts'])})",
            f"- **All-Time Peak Protected Capacity:** **{cap['peak_total_gib']/1024:.2f} TiB** ({fmt_date(cap['peak_total_ts'])})",
            f"- **Tightest Free Space Ever Hit:** **{cap['lowest_free_pct']:.2f}% free** ({fmt_date(cap['lowest_free_ts'])})",
            "",
            "| Year | Daily Samples | Peak Used (TiB) | Peak Pool Size (TiB) | Lowest Free % |",
            "|---|---:|---:|---:|---:|",
        ]
        for yr in sorted(cap["by_year"].keys()):
            y = cap["by_year"][yr]
            lines.append(
                f"| {yr} | {y['samples']:,} | {y['max_used_gib']/1024:.2f} | {y['max_total_gib']/1024:.2f} | {y['min_free_pct']:.1f}% |"
            )
    else:
        lines.append("*No capacity snapshots found in provided inputs.*")

    # 7. Power Outages, Crashes & Battery Health
    lines += [
        "",
        "---",
        "",
        "## 7. Power Outages, Crashes & Internal Battery Health",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| **Clean Shutdowns / Safe Reboots** | {pc['clean_shutdowns']:,} (Power-button shutdowns: {pc['power_switch_shutdowns']:,}) |",
        f"| **Unexpected Reboots / Crashes / Power Cuts** | {pc['unexpected_reboots']:,} (Crashdump notices: {pc['crashdump_notices']:,}, Crashlog files: {len(pc['crashlog_files']):,}) |",
        f"| **Dirty Journal Replays (`J1` / `J2`)** | {pc['j1_replays']:,} / {pc['j2_dirty_replays']:,} |",
    ]
    if pc["last_reboot_reason"]:
        lines.append(f"| **Last Recorded Reboot Reason** | `{pc['last_reboot_reason']}` |")
    if pc["amit_total_boots"]:
        amit_parts = [f"`{k}` ({AMIT_LEGEND.get(k, 'BitFade')}): {v:,}" for k, v in sorted(pc["amit_counts"].items(), key=lambda kv: -kv[1])]
        lines.append(f"| **AMIT Battery-Preserved DRAM History ({pc['amit_total_boots']:,} boots)** | {', '.join(amit_parts)} |")
    if stats["pmu_battery_cycles"]:
        latest_cyc = stats["pmu_battery_cycles"][-1]
        lines.append(
            f"| **MSP430 PMU Lifetime Battery Discharge Total (`PMUCmd \"A\"`)** | "
            f"**{latest_cyc['total_discharge_time']} across {latest_cyc['cycles']:,} power-loss cycles** (from `{latest_cyc['source']}`) |"
        )
    if stats["pmu_voltages"]:
        lv = stats["pmu_voltages"][-1]
        lines.append(f"| **Latest PMU Voltages** | AC = `{lv['ac_v']:.3f} V`, Battery = `{lv['batt_raw']}` |")
    if stats["pmu_temps"]:
        lt = stats["pmu_temps"][-1]
        lines.append(f"| **Latest Thermals** | CPU = `{lt['cpu_c']} C`, PMU = `{lt['pmu_c']} C` |")

    # 8. I/O, Network & PerfLog Counters
    if stats["linux_net_counters"] or stats["perflogs"]:
        lines += [
            "",
            "---",
            "",
            "## 8. Network & I/O Counters (Since Last Boot / PerfLog)",
            "",
        ]
        for nc in stats["linux_net_counters"]:
            lines.append(f"- **Linux NIC (`{nc['source']}`):** RX `{nc['rx_human']}` ({fmt_bytes(nc['rx_bytes'])}) | TX `{nc['tx_human']}` ({fmt_bytes(nc['tx_bytes'])})")
        for pl in stats["perflogs"]:
            lines.append(f"- **PerfLog `{pl['file']}` (`{pl['name']}`):** {len(pl['metrics'])} counters decoded")
            for m in pl["metrics"][:12]:
                lines.append(f"  - `{m['name']}` ({m['desc']}): max={m['max']:,}, avg={m['avg_nonzero']:,.1f}, samples={m['nonzero_samples']}")

    lines.append("")
    return "\n".join(lines)


def render_terminal_summary(stats: dict[str, Any]) -> str:
    """Render a crisp, Windows cp1252-safe terminal summary."""
    ident = stats["identity"]
    tl = stats["timeline"]
    up = stats["uptime"]
    fr = stats["failures_and_rebuilds"]
    mt = stats["maintenance"]
    cap = stats["capacity"]
    pc = stats["power_and_crashes"]

    bar = "=" * 72
    out = [
        bar,
        f"  OPENDROBO LIFETIME BIOGRAPHY & STATS -- {ident['model'] or 'Drobo'} ({ident['serial'] or 'Unknown'})",
        bar,
        f"  Firmware (Latest) : {ident['current_firmware'] or 'Unknown'}  "
        f"(History: {', '.join(f['version'] for f in tl['firmware_history']) or 'n/a'})",
        f"  Birthday (1st Log): {fmt_ts(tl['first_ts'])} -> {fmt_ts(tl['last_ts'])} ({tl['calendar_days']/365.25:.2f} yrs)",
        f"  Lifetime Boots    : {tl['dom_boot_count'] if tl['dom_boot_count'] is not None else tl['logged_boots']:,} "
        f"({'exact /bd0/bootCount' if tl['dom_boot_count'] is not None else 'logged in eventLog'})",
        f"  Logged Power-On   : {fmt_duration_long(up['total_logged_secs'])}  "
        f"[Duty Cycle ~{up['duty_cycle_pct']:.1f}% across {up['sessions_tracked']} sessions]",
        f"  Longest Streak    : {fmt_duration_long(up['longest_session_secs'])} (ended {fmt_date(up['longest_session_end_ts'])})",
        f"  Unique Drives Seen: {len(stats['drives'])} drives  "
        f"(Failed/Expunged events: {len(fr['expunged_or_failed_events'])}, LDs Removed: {len(fr['logical_disks_removed'])})",
        f"  Rebuilds / Scrubs : {fr['rebuilds_completed']} rebuilds completed, {mt['scrub_runs_completed']} scrubs "
        f"({mt['total_userdata_zones_scrubbed']:,} userdata zones, peak {mt['peak_scrub_mibs']:.0f} MiB/s)",
    ]
    if cap["first_snapshot"]:
        out.append(
            f"  Capacity Journey  : {cap['first_snapshot']['used_gib']/1024:.2f} TiB -> "
            f"Peak {cap['peak_used_gib']/1024:.2f} TiB used / {cap['peak_total_gib']/1024:.2f} TiB pool "
            f"(tightest: {cap['lowest_free_pct']:.1f}% free)"
        )
    out.append(
        f"  Power & Crashes   : {pc['clean_shutdowns']} clean shutdowns, {pc['unexpected_reboots']} unexpected reboots, "
        f"{len(pc['crashlog_files'])} crashlogs"
    )
    if stats["pmu_battery_cycles"]:
        lc = stats["pmu_battery_cycles"][-1]
        out.append(f"  PMU Batt Cycles   : Total = {lc['total_discharge_time']} in {lc['cycles']} power-loss cycles")
    populated_smart_cnt = sum(1 for sd in stats["smart_drives"].values() if sd.get("attrs"))
    if populated_smart_cnt:
        out.append(f"  SMART Odometers   : {populated_smart_cnt} drives extracted from diagnostics")
    out.append(bar)
    return "\n".join(out)


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="OpenDrobo Lifetime Biography & Heirloom Stats Extractor (100% Read-Only)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--diag", type=Path, help="Path to Drobo Dashboard Diagnostics .zip (100% stock!)")
    parser.add_argument("--dom", type=Path, help="Path to extracted internal eUSB DOM folder (/bd0)")
    parser.add_argument("--ip", type=str, help="IP address of a live stock Drobo 5N/5N2 for read-only LAN snapshot")
    parser.add_argument("--out-md", type=Path, help="Write full Markdown Lifetime Biography report to this file")
    parser.add_argument("--out-json", type=Path, help="Write full machine-readable JSON stats to this file")
    parser.add_argument("--dump-decrypted", type=Path, help="Optional folder to save all decrypted/decoded text logs")
    parser.add_argument("--timeout", type=float, default=5.0, help="LAN socket timeout in seconds (default: 5.0)")
    args = parser.parse_args(argv)

    if not args.diag and not args.dom and not args.ip:
        parser.error("Provide at least one input source: --diag <file.zip>, --dom <folder>, or --ip <DROBO_IP>")

    dom_data = collect_from_dom(args.dom, args.dump_decrypted) if args.dom else None
    diag_data = collect_from_diag_zip(args.diag, args.dump_decrypted) if args.diag else None
    lan_data = fetch_live_lan_stats(args.ip, timeout=args.timeout) if args.ip else None

    stats = analyze_lifetime_stats(dom_data=dom_data, diag_data=diag_data, lan_data=lan_data)

    print(render_terminal_summary(stats))

    if args.out_md:
        args.out_md.parent.mkdir(parents=True, exist_ok=True)
        args.out_md.write_text(render_markdown_report(stats), encoding="utf-8")
        print(f"Saved Markdown Lifetime Biography: {args.out_md}")

    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(stats, indent=2), encoding="utf-8")
        print(f"Saved JSON Stats: {args.out_json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
