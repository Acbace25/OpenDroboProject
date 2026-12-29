#!/usr/bin/env python3
"""OpenDrobo Virtual Drobo Emulator (`emulation/virtual_drobo.py`).

Emulates a Drobo 5N, Drobo 5N2, or Drobo 5D in pure zero-dependency Python 3,
implementing the **byte-verified `/sbin/nasd` (`SledDiscoveryListener` +
`SledDiscoveryAgent`) wire protocol** so **BOTH Official Drobo Dashboard `3.5.0`
(`DDService.exe`)** AND **OpenDrobo Web Dashboard / Android App** discover and
connect to it live!

Verified Official Drobo Dashboard (`DDService.exe`) Discovery Handshake:
  1. `DDService.exe` broadcasts a 306-byte `DRINETTM` packet to `UDP 5002` with its
     TCP callback port in bytes `[12:14]` (big-endian `uint16`).
  2. Our emulator opens a **TCP callback** to `(client_ip, cb_port)` and sends the
     exact 294-byte `DRINASD\\0` announcement (`flags = 0x0000000C`, `our_ip:5000`,
     `our_ip:5001`, authentic model serial), matching `/sbin/nasd` `0x39794..0x39e00`.
  3. `DDService.exe` immediately opens `TCP 5000` (Notify `DRINASD\\0` `<ESATMUpdate>`)
     and `TCP 5001` (Command `DRINETTM` Login `0x07 -> 0x87` + `<TMCmd>` `0x0A -> 0x8A`)!

Two Strictly Separated Storage Modes:
  - **Mode A (`OBR1` R/W Virtual Appliance & Playground — Default):**
    Backed by a clean-room mixed-size `OpenBeyondRAID v1` (`OBR1`) pool, Tier 1
    `MSP430F2252` Immortal PMU CPU emulator (`1.0.0x307C`, `0` flash unlocks), live
    Playground (`add-bay`, `inject-bitrot`, `scrub`, `pull-bay`, `reinsert-bay`,
    `rebuild`, `relayout 1|2`, `pmu V`), and optional R/W NBD (`--nbd-port 10810`).
  - **Mode B (Dead-Chassis Legacy BeyondRAID Auto-Detect — STRICTLY READ-ONLY):**
    `--legacy-auto` or `--legacy-disks <paths...>` opens real dead-Drobo BeyondRAID
    drives strictly read-only via `beyondraid.recovery`, brings them back into
    Official & OpenDrobo Dashboards, locks all writes OFF, and optionally serves
    strictly Read-Only NBD (`--nbd-port 10809`)!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import html
import json
import re
import socket
import struct
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

# Ensure repo root, emulation/, and tools/msp430-pmu are importable (script OR PyInstaller frozen .exe)
_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
for _p in (str(_REPO_ROOT), str(_THIS_DIR), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from beyondraid.open_beyondraid.nbd_rw import ReadWriteNbdServer  # noqa: E402
from beyondraid.open_beyondraid.pool import DATA_ARENA_OFFSET, OpenBeyondRaidPool  # noqa: E402
from beyondraid.recovery.live_disks import format_live_scan_report, scan_live_beyondraid_disks  # noqa: E402
from beyondraid.recovery.nbd import ReadOnlyNbdServer  # noqa: E402
from beyondraid.recovery.pack import BeyondRaidPack  # noqa: E402
from emulation.tier4_armada_xp import ArmadaXpMmioBus  # noqa: E402
from emulation.vxworks_emu import VxWorksShellEngine  # noqa: E402
from emulation.drobo_scsi_iscsi import DroboIscsiTargetServer, DroboScsiDevice  # noqa: E402

try:
    from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt  # noqa: E402
    from msp430_sim import Msp430F2252Sim, SR_GIE  # noqa: E402
except ImportError:  # pragma: no cover
    DEFAULT_STOCK_TXT = None  # type: ignore[assignment]
    build_immortal_memory = None  # type: ignore[assignment]
    parse_ti_txt = None  # type: ignore[assignment]
    Msp430F2252Sim = None  # type: ignore[assignment]
    SR_GIE = 0x0008

MAGIC_CMD = b"DRINETTM"
MAGIC_NOTIFY = b"DRINASD\x00"
HDR_LEN = 16

# Authentic hardware model profiles — chars [7..9] of the 15-char serial MUST be the
# exact 3-digit hex product ID expected by Official Drobo Dashboard `DDService.exe`
# (`GetModelTypeFromSerial` @ `0x004b0270` -> `DNASAutoDiscoveryThread` @ `0x00548d7c`):
#   01A (0x1A = 26) = Drobo 5N   (accepted by DNASAutoDiscoveryThread!)
#   023 (0x23 = 35) = Drobo 5N2  (accepted by DNASAutoDiscoveryThread!)
#   018 (0x18 = 24) = Drobo 5D   (DAS USB/TB product ID)
# Authentic hardware model profiles covering ALL Drobo models (verified directly from
# `DDService.exe` `0x004cf0e0` switch table & `DNASAutoDiscoveryThread` @ `0x00548d75`!).
# Chars [7..9] of the 15-char serial are parsed via `strtol(serial[7:10], 16)` by `DDService.exe`.
# `official_lan = True` marks the exact 8 NAS models accepted over LAN by Official Drobo Dashboard 3.5.0:
#   007 (FS), 009 (DroboPro FS), 00C (B800fs), 01A (5N), 020 (B810n), 023 (5N2), 024 (8N), 027 (B820n).
MODEL_PROFILES: dict[str, dict[str, Any]] = {
    "5n": {
        "model": "Drobo 5N", "default_name": "OpenDrobo-Virtual-5N",
        "default_serial": "DRB260101A00001", "hex_id": "01A", "official_lan": True,
        "fw_base": "4.2.1-8.123.114095", "release_date": "Jan  6 2020,08:30:01",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114095", "device_type": "11", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2252", "role": "NAS (5-Bay GbE — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "5n2": {
        "model": "Drobo 5N2", "default_name": "OpenDrobo-Virtual-5N2",
        "default_serial": "DRA260102300001", "hex_id": "023", "official_lan": True,
        "fw_base": "4.2.2-13.45.114559", "release_date": "Apr 15 2020,10:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114559", "device_type": "19", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2252", "role": "NAS (5-Bay Dual-GbE + DroboDR — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "b810n": {
        "model": "Drobo B810n", "default_name": "OpenDrobo-Virtual-B810n",
        "default_serial": "DRA260102000001", "hex_id": "020", "official_lan": True,
        "fw_base": "4.2.2-13.45.114559", "release_date": "Apr 15 2020,10:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114559", "device_type": "15", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "NAS (8-Bay Dual-GbE + DroboDR — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "b800fs": {
        "model": "Drobo B800fs", "default_name": "OpenDrobo-Virtual-B800fs",
        "default_serial": "DRB260100C00001", "hex_id": "00C", "official_lan": True,
        "fw_base": "2.1.8-7.38.78171", "release_date": "Nov 19 2015,15:01:32",
        "mj_ver": "2", "mn_ver": "1", "bld_no": "78171", "device_type": "12", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "MSP430F2132 (v1.009.00192 [2])",
        "role": "NAS (8-Bay Dual-GbE MV78200 VxWorks 6.3 + Linux 2.6.22.18 — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "fs": {
        "model": "Drobo FS", "default_name": "OpenDrobo-Virtual-FS",
        "default_serial": "DRB260100700001", "hex_id": "007", "official_lan": True,
        "fw_base": "1.2.7-4.53.60092", "release_date": "May  5 2014,12:00:00",
        "mj_ver": "1", "mn_ver": "2", "bld_no": "60092", "device_type": "10", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "legacy-msp430", "role": "Legacy NAS (5-Bay GbE — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "profs": {
        "model": "DroboPro FS", "default_name": "OpenDrobo-Virtual-ProFS",
        "default_serial": "DRB260100900001", "hex_id": "009", "official_lan": True,
        "fw_base": "1.2.7-4.53.60092", "release_date": "May  5 2014,12:00:00",
        "mj_ver": "1", "mn_ver": "2", "bld_no": "60092", "device_type": "13", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "MSP430F2132", "role": "Legacy NAS (8-Bay Dual-GbE MV78200 — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "8n": {
        "model": "Drobo 8N", "default_name": "OpenDrobo-Virtual-8N",
        "default_serial": "DRA260102400001", "hex_id": "024", "official_lan": True,
        "fw_base": "4.2.2-13.45.114559", "release_date": "Apr 15 2020,10:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114559", "device_type": "21", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "NAS (8-Bay Rare/Unreleased — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "b820n": {
        "model": "Drobo B820n", "default_name": "OpenDrobo-Virtual-B820n",
        "default_serial": "DRA260102700001", "hex_id": "027", "official_lan": True,
        "fw_base": "4.2.2-13.45.114559", "release_date": "Apr 15 2020,10:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114559", "device_type": "22", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "NAS (8-Bay Rack Unreleased — Official Dashboard LAN)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "5d": {
        "model": "Drobo 5D", "default_name": "OpenDrobo-Virtual-5D",
        "default_serial": "DRB260101700001", "hex_id": "017", "official_lan": False,
        "fw_base": "4.2.3-8.125.114320", "release_date": "May  1 2020,09:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114320", "device_type": "5", "connection_type": "2",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2252", "role": "DAS (USB 3.0 / TB1 — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "5d3": {
        "model": "Drobo 5D3", "default_name": "OpenDrobo-Virtual-5D3",
        "default_serial": "DRA260102600001", "hex_id": "026", "official_lan": False,
        "fw_base": "4.2.3-8.125.114320", "release_date": "May  1 2020,09:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114320", "device_type": "20", "connection_type": "2",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2252", "role": "DAS (USB-C / TB3 — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "mini": {
        "model": "Drobo Mini", "default_name": "OpenDrobo-Virtual-Mini",
        "default_serial": "DRB260101900001", "hex_id": "019", "official_lan": False,
        "fw_base": "3.5.5-8.95.85483", "release_date": "Jun 12 2017,08:00:00",
        "mj_ver": "3", "mn_ver": "5", "bld_no": "85483", "device_type": "6", "connection_type": "2",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2252", "role": "DAS (4x2.5in + mSATA — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 4,
    },
    "5c": {
        "model": "Drobo 5C", "default_name": "OpenDrobo-Virtual-5C",
        "default_serial": "DRA260102100001", "hex_id": "021", "official_lan": False,
        "fw_base": "4.2.3-8.125.114320", "release_date": "May  1 2020,09:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114320", "device_type": "17", "connection_type": "2",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "DAS (USB-C — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "gen3": {
        "model": "Drobo Gen3", "default_name": "OpenDrobo-Virtual-Gen3",
        "default_serial": "DRB260101D00001", "hex_id": "01D", "official_lan": False,
        "fw_base": "4.2.3-8.125.114320", "release_date": "May  1 2020,09:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114320", "device_type": "3", "connection_type": "2",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "DAS (4-Bay USB 3.0 — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 4,
    },
    "8d": {
        "model": "Drobo 8D", "default_name": "OpenDrobo-Virtual-8D",
        "default_serial": "DRA260102200001", "hex_id": "022", "official_lan": False,
        "fw_base": "4.2.3-8.125.114320", "release_date": "May  1 2020,09:00:00",
        "mj_ver": "4", "mn_ver": "2", "bld_no": "114320", "device_type": "18", "connection_type": "2",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "DAS (8-Bay TB3 — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "b810i": {
        "model": "Drobo B810i", "default_name": "OpenDrobo-Virtual-B810i",
        "default_serial": "DRA260101C00001", "hex_id": "01C", "official_lan": False,
        "fw_base": "2.0.1-13.10.95027", "release_date": "Aug  2 2018,11:00:00",
        "mj_ver": "2", "mn_ver": "0", "bld_no": "95027", "device_type": "16", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "msp430f2272", "role": "SAN (8-Bay iSCSI — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "b800i": {
        "model": "Drobo B800i", "default_name": "OpenDrobo-Virtual-B800i",
        "default_serial": "DRB260100B00001", "hex_id": "00B", "official_lan": False,
        "fw_base": "2.1.5-7.12.74292", "release_date": "Mar 12 2015,12:00:00",
        "mj_ver": "2", "mn_ver": "1", "bld_no": "74292", "device_type": "8", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "MSP430F2132", "role": "SAN (8-Bay iSCSI MV78200 — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "b1200i": {
        "model": "Drobo B1200i", "default_name": "OpenDrobo-Virtual-B1200i",
        "default_serial": "DRB260101000001", "hex_id": "010", "official_lan": False,
        "fw_base": "1.3.7-5.102.79055", "release_date": "Jul 20 2016,12:00:00",
        "mj_ver": "1", "mn_ver": "3", "bld_no": "79055", "device_type": "14", "connection_type": "7",
        "arch": "MIPS64-Octeon", "pmu_chip": "none", "role": "SAN (12-Bay Cavium Octeon iSCSI — OpenDrobo Web Dashboard)",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 12,
    },
    "pro": {
        "model": "DroboPro", "default_name": "OpenDrobo-Virtual-DroboPro",
        "default_serial": "DRB260100400001", "hex_id": "004", "official_lan": False,
        "fw_base": "1.2.3-11.27.36792", "release_date": "Nov  1 2011,12:00:00",
        "mj_ver": "1", "mn_ver": "2", "bld_no": "36792", "device_type": "7", "connection_type": "7",
        "arch": "ArmMarvell", "pmu_chip": "MSP430F2132", "role": "Legacy 8-Bay USB/FW800/iSCSI MV78200 — OpenDrobo Web Dashboard",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 8,
    },
    "s": {
        "model": "Drobo S", "default_name": "OpenDrobo-Virtual-DroboS",
        "default_serial": "DRB260100500001", "hex_id": "005", "official_lan": False,
        "fw_base": "2.1.5-10.17.56791", "release_date": "Jan 15 2013,12:00:00",
        "mj_ver": "2", "mn_ver": "1", "bld_no": "56791", "device_type": "4", "connection_type": "2",
        "arch": "ArmMarvell-FPGA", "pmu_chip": "MSP430F2132", "role": "Legacy 5-Bay DAS — OpenDrobo Web Dashboard",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 5,
    },
    "gen2": {
        "model": "Drobo Gen2", "default_name": "OpenDrobo-Virtual-Gen2",
        "default_serial": "DRB260100200001", "hex_id": "002", "official_lan": False,
        "fw_base": "1.4.2-1.252.45966", "release_date": "Feb 10 2012,12:00:00",
        "mj_ver": "1", "mn_ver": "4", "bld_no": "45966", "device_type": "2", "connection_type": "2",
        "arch": "ARM-VxWorks5.5", "pmu_chip": "none", "role": "Legacy 4-Bay DAS — OpenDrobo Web Dashboard",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 4,
    },
    "gen1": {
        "model": "Drobo Gen1", "default_name": "OpenDrobo-Virtual-Gen1",
        "default_serial": "DRB260100100001", "hex_id": "001", "official_lan": False,
        "fw_base": "1.253.25784", "release_date": "Oct 15 2009,12:00:00",
        "mj_ver": "1", "mn_ver": "253", "bld_no": "25784", "device_type": "1", "connection_type": "2",
        "arch": "ARM926-Orion-VxWorks", "pmu_chip": "none", "role": "Original 4-Bay USB 2.0 DAS ('RaptorM') — OpenDrobo Web Dashboard",
        "features": "2456813055", "ext_ftr": "2479", "slot_count": 4,
    },
    "droboshare": {
        "model": "DroboShare", "default_name": "OpenDrobo-Virtual-DroboShare",
        "default_serial": "TDA260100001", "hex_id": "TDA", "official_lan": False,
        "fw_base": "1.1.2", "release_date": "Nov  1 2009,00:00:00",
        "mj_ver": "1", "mn_ver": "1", "bld_no": "14990", "device_type": "0", "connection_type": "7",
        "arch": "ARM926-88F5182", "pmu_chip": "none", "role": "USB-to-NAS Sled (native sledd v1.1.2 — droboshare_client & Web Dash)",
        "features": "4093640704", "ext_ftr": "0", "slot_count": 0,
    },
}


def _pack_frame(magic: bytes, cmd: int, body: bytes, *, ver: int = 0x01, sub: int = 0x00) -> bytes:
    return magic + bytes([cmd & 0xFF, ver & 0xFF, sub & 0xFF, 0x00]) + struct.pack(">I", len(body)) + body


def _recv_exact(sock: socket.socket, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except (socket.timeout, OSError):
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _read_frame(sock: socket.socket) -> tuple[bytes, int, int, bytes] | None:
    hdr = _recv_exact(sock, HDR_LEN)
    if hdr is None:
        return None
    magic = hdr[:8]
    cmd = hdr[8]
    sub = hdr[10]
    length = struct.unpack(">I", hdr[12:16])[0]
    if length > 4 * 1024 * 1024:
        return None
    body = _recv_exact(sock, length) if length else b""
    if body is None:
        return None
    return magic, cmd, sub, body


def resolve_local_ip_for(peer_ip: str, fallback: str = "127.0.0.1") -> str:
    """Return the local IPv4 address used to reach `peer_ip` (never `0.0.0.0`)."""
    if peer_ip in ("127.0.0.1", "localhost"):
        return "127.0.0.1"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((peer_ip, 5002))
            ip = s.getsockname()[0]
            if ip and ip != "0.0.0.0":
                return ip
    except OSError:
        pass
    if fallback and fallback != "0.0.0.0":
        return fallback
    return "127.0.0.1"


def build_drinasd_announce_packet(
    serial: str,
    ip_addr: str,
    notify_port: int = 5000,
    cmd_port: int = 5001,
    *,
    flags: int = 0x0000000C,
) -> bytes:
    """Build the byte-exact 294-byte `DRINASD\\0` TCP-callback discovery packet.

    Verified directly against BOTH Drobo 5N `4.2.1` `/sbin/nasd` (`SledDiscoveryAgent::run`
    `0x39794..0x39e00`) AND Official Drobo Dashboard `3.5.0` `DDService.exe`
    (`DRINASD::SwapByteOrder` @ `0x0044f650`, `NetDiscoveryAgent` @ `0x004c9d40`):
      - `[0x000..0x007]`: `b"DRINASD\\x00"` (8 B)
      - `[0x008]`:        `0x01` (protocol version = 1)
      - `[0x009..0x00C]`: `0x00000126` (`294` B packet length, BE32)
      - `[0x00D..0x10C]`: ASCII NUL-terminated ESAID / serial (256 B; chars [7..9] = `01A` for 5N!)
      - `[0x10D..0x110]`: `flags` (BE32, `0x04 | 0x08 = 0x0C`)
      - `[0x111..0x114]`: `0x00000000` (BE32 reserved)
      - `[0x115]`:        `0x02` (number of IP/port tuples = 2)
      - `[0x116..0x119]`: `0x0000000C` (`12` B address list length = 2 × 6 B, BE32)
      - `[0x11A..0x11D]`: IPv4 address 1 (4 B network order)
      - `[0x11E..0x11F]`: Notify TCP port 1 (BE16, default `5000`)
      - `[0x120..0x123]`: IPv4 address 2 (4 B network order)
      - `[0x124..0x125]`: Command TCP port 2 (BE16, default `5001`)
    Total size: `0x126` (`294`) bytes.
    """
    pkt = bytearray(0x126)
    pkt[0:8] = MAGIC_NOTIFY
    pkt[0x08] = 0x01
    struct.pack_into(">I", pkt, 0x09, 0x126)
    s_bytes = serial.encode("ascii", errors="ignore")[:255]
    pkt[0x0D : 0x0D + len(s_bytes)] = s_bytes
    struct.pack_into(">I", pkt, 0x10D, flags & 0xFFFFFFFF)
    pkt[0x115] = 0x02
    struct.pack_into(">I", pkt, 0x116, 0x0000000C)
    ip_bytes = socket.inet_aton(ip_addr)
    pkt[0x11A:0x11E] = ip_bytes
    struct.pack_into(">H", pkt, 0x11E, notify_port & 0xFFFF)
    pkt[0x120:0x124] = ip_bytes
    struct.pack_into(">H", pkt, 0x124, cmd_port & 0xFFFF)
    return bytes(pkt)


def _find_stock_pmu_txt() -> Path | None:
    candidates: list[Path] = []
    if DEFAULT_STOCK_TXT is not None:
        candidates.append(Path(DEFAULT_STOCK_TXT))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "devices" / "drobo-5n" / "firmware" / "pmu" / "PMU_Full_v307a.txt")
    candidates.append(_REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "pmu" / "PMU_Full_v307a.txt")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _boot_emulated_pmu() -> tuple[Any, str, str, int]:
    """Boot real TI MSP430F2252 Immortal PMU v124 firmware if stock image is available."""
    pmu_txt = _find_stock_pmu_txt()
    if Msp430F2252Sim is None or pmu_txt is None:
        return None, "1.0.0x307C (fallback)", "s", 0
    stock_mem = parse_ti_txt(pmu_txt)
    immortal_mem, _ = build_immortal_memory(stock_mem, layer="app-only", power_on="stay-off", version=124)
    sim = Msp430F2252Sim(immortal_mem)
    sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
    sim.run_until(max_steps=60_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE))
    ver_str = sim.query_uart("V").rstrip(b"\x00\r\n").decode("ascii", errors="replace") or "1.0.0x307C"
    state_str = sim.query_uart("S").rstrip(b"\x00\r\n").decode("ascii", errors="replace") or "s"
    unlocks = sum(1 for e in sim.flash_events if e.kind == "fctl3_unlock")
    return sim, ver_str, state_str, unlocks


def prepare_virtual_pool(
    pool_dir: Path,
    *,
    bay_sizes_mib: tuple[int, ...] = (2, 3, 4, 6),
    redundancy: int = 1,
    block_size: int = 4096,
    fsync: bool = True,
) -> tuple[OpenBeyondRaidPool, list[Path]]:
    """Open an existing Virtual Drobo OBR1 pool directory or create a mixed-size one."""
    pool_dir = Path(pool_dir)
    pool_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(pool_dir.glob("bay*.img"))
    if existing:
        pool = OpenBeyondRaidPool.open(existing, fsync=fsync)
        return pool, existing

    paths: list[Path] = []
    for idx, size_mib in enumerate(bay_sizes_mib):
        p = pool_dir / f"bay{idx}.img"
        with p.open("wb") as fh:
            fh.truncate(max(1, int(size_mib)) * 1024 * 1024)
        paths.append(p)

    pool = OpenBeyondRaidPool.create(paths, block_size=block_size, redundancy=redundancy, fsync=fsync)
    for i in range(4):
        banner = (
            f"OpenDrobo Virtual Appliance (OBR1) -- Stripe {i}\n"
            f"Mixed-size CoW storage pool with per-block CRC32C self-healing.\n"
        ).encode("utf-8")
        pool.write_bytes(i * block_size, banner)
    return pool, paths


# Ready-to-run Scenario Presets covering every Drobo family, bay count, redundancy mode,
# firmware tier, and protocol (`--preset <name>` / `--list-presets` / GUI Preset dropdown).
FIRMWARE_TIERS: tuple[str, ...] = ("virtual", "extras", "supercompatible", "immortal", "stock")

SCENARIO_PRESETS: dict[str, dict[str, Any]] = {
    "5n-home-sdr": {
        "title": "Drobo 5N Home NAS (4 Mixed Bays, SDR, Official Dashboard LAN)",
        "model": "5n", "bay_sizes": (2, 3, 4, 6), "redundancy": 1, "firmware_tier": "virtual",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "5n-full-ddr": {
        "title": "Drobo 5N Full 5-Bay DDR (2-Drive Failure + NBD R/W + ODP-CF EXTRAS)",
        "model": "5n", "bay_sizes": (4, 4, 6, 8, 8), "redundancy": 2, "firmware_tier": "extras",
        "webdav_port": 8089, "nbd_port": 10810, "iscsi_port": None, "pmu_sim": True,
    },
    "5n-stock-fw": {
        "title": "Drobo 5N Stock Official 4.2.1 (CmdID 51 Locked — Test Stock Gating)",
        "model": "5n", "bay_sizes": (2, 3, 4, 6), "redundancy": 1, "firmware_tier": "stock",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "5n2-drobodr": {
        "title": "Drobo 5N2 Dual-GbE + DroboDR (5 Mixed Bays, DDR, Official Dashboard LAN)",
        "model": "5n2", "bay_sizes": (3, 4, 4, 6, 8), "redundancy": 2, "firmware_tier": "extras",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "5d-usb-msata": {
        "title": "Drobo 5D USB 3.0 / TB DAS (5 Mixed Bays, DDR, Mode Page 0x3A/0x35 + iSCSI)",
        "model": "5d", "bay_sizes": (2, 4, 4, 6, 8), "redundancy": 2, "firmware_tier": "supercompatible",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": 3260, "pmu_sim": True,
    },
    "5d3-tb3-ddr": {
        "title": "Drobo 5D3 TB3 DAS (5 Bays, DDR, Immortal + SuperCompatible)",
        "model": "5d3", "bay_sizes": (4, 4, 6, 6, 8), "redundancy": 2, "firmware_tier": "supercompatible",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "mini-4bay-ssd": {
        "title": "Drobo Mini 4-Bay 2.5-inch + mSATA (4 Bays, SDR)",
        "model": "mini", "bay_sizes": (2, 2, 4, 4), "redundancy": 1, "firmware_tier": "virtual",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "5c-usbc-sdr": {
        "title": "Drobo 5C Family B (MSP430F2272, 4 Bays, SDR)",
        "model": "5c", "bay_sizes": (2, 3, 4, 4), "redundancy": 1, "firmware_tier": "immortal",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "b800fs-8bay-ddr": {
        "title": "Drobo B800fs 8-Bay MV78200 (8 Mixed Bays, DDR, Official Dashboard LAN)",
        "model": "b800fs", "bay_sizes": (2, 2, 3, 3, 4, 4, 6, 6), "redundancy": 2, "firmware_tier": "extras",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "b810n-8bay-nas": {
        "title": "Drobo B810n 8-Bay Dual-GbE (8 Mixed Bays, DDR, Official Dashboard LAN)",
        "model": "b810n", "bay_sizes": (2, 3, 4, 4, 6, 6, 8, 8), "redundancy": 2, "firmware_tier": "extras",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": True,
    },
    "b810i-8bay-iscsi": {
        "title": "Drobo B810i 8-Bay iSCSI SAN (6 Bays, DDR, RFC 3720 iSCSI TCP 3260)",
        "model": "b810i", "bay_sizes": (2, 3, 4, 4, 6, 6), "redundancy": 2, "firmware_tier": "virtual",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": 3260, "pmu_sim": True,
    },
    "b1200i-12bay-san": {
        "title": "Drobo B1200i 12-Bay MIPS64 SAN (12 Bays, DDR, RFC 3720 iSCSI TCP 3260)",
        "model": "b1200i", "bay_sizes": (2, 2, 2, 3, 3, 3, 4, 4, 4, 6, 6, 6), "redundancy": 2, "firmware_tier": "virtual",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": 3260, "pmu_sim": True,
    },
    "droboshare-sled": {
        "title": "DroboShare 'Sled' Native Binary sledd v1.1.2 (Zero PMU, Universal DAS)",
        "model": "droboshare", "bay_sizes": (2, 3), "redundancy": 1, "firmware_tier": "extras",
        "webdav_port": None, "nbd_port": None, "iscsi_port": None, "pmu_sim": False,
    },
    "gen2-legacy-4bay": {
        "title": "Drobo Gen2 4-Bay Legacy DAS (4 Bays, SDR)",
        "model": "gen2", "bay_sizes": (2, 2, 4, 4), "redundancy": 1, "firmware_tier": "stock",
        "webdav_port": 8089, "nbd_port": None, "iscsi_port": None, "pmu_sim": False,
    },
}


def parse_bay_sizes_spec(raw: str) -> tuple[int, ...]:
    """Parse flexible bay-size specs: `2,3,4,6`, `8x4`, `4x6,2x8`, `2M,4M,8M` -> tuple of MiB ints."""
    vals: list[int] = []
    for tok in raw.split(","):
        t = tok.strip().lower()
        if not t:
            continue
        m_mul = re.fullmatch(r"(\d+)\s*[x\*]\s*(\d+)\s*(?:m|mb|mib)?", t)
        if m_mul:
            cnt, sz = int(m_mul.group(1)), int(m_mul.group(2))
            if cnt < 1 or cnt > 16 or sz < 1:
                raise ValueError(f"Invalid bay-count multiplier token: {tok!r}")
            vals.extend([sz] * cnt)
            continue
        t_num = re.sub(r"(?:mib|mb|m)$", "", t)
        if not t_num.isdigit() or int(t_num) < 1:
            raise ValueError(f"Invalid bay size token: {tok!r} (use MiB integers like 2,3,4,6 or 8x4)")
        vals.append(int(t_num))
    if len(vals) < 2:
        raise ValueError("Provide at least 2 bays (e.g. `2,3,4,6`, `5x4`, or `4x2,4x4`)")
    if len(vals) > 16:
        raise ValueError(f"Too many bays ({len(vals)} > 16)")
    return tuple(vals)


def save_emulator_config(path: Path, cfg: dict[str, Any]) -> Path:
    """Save a Virtual Drobo configuration dictionary cleanly as formatted JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def load_emulator_config(path: Path) -> dict[str, Any]:
    """Load and validate a Virtual Drobo JSON configuration file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Emulator config JSON must be a JSON object")
    if "model" in data and str(data["model"]).lower() not in MODEL_PROFILES:
        raise ValueError(f"Unknown model in config: {data['model']!r}")
    if "firmware_tier" in data and str(data["firmware_tier"]).lower() not in FIRMWARE_TIERS:
        raise ValueError(f"Unknown firmware_tier in config: {data['firmware_tier']!r}")
    if "bay_sizes" in data:
        bs = data["bay_sizes"]
        if isinstance(bs, str):
            data["bay_sizes"] = list(parse_bay_sizes_spec(bs))
        elif isinstance(bs, list):
            data["bay_sizes"] = [int(x) for x in bs]
    return data


class VirtualDroboServer:
    """Official-Dashboard-compatible Virtual Drobo 5N/5N2/5D (OBR1 R/W OR Legacy BeyondRAID RO)."""

    def __init__(
        self,
        pool: OpenBeyondRaidPool | None = None,
        *,
        legacy_pack: BeyondRaidPack | None = None,
        pool_dir: Path | None = None,
        model_key: str = "5n",
        host: str = "0.0.0.0",
        notify_port: int = 5000,
        cmd_port: int = 5001,
        discovery_port: int = 5002,
        nbd_port: int | None = None,
        webdav_port: int | None = None,
        iscsi_port: int | None = None,
        name: str | None = None,
        serial: str | None = None,
        firmware_tier: str = "virtual",
        enable_pmu_sim: bool = True,
        official_dashboard_compat: bool = True,
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        if (pool is None) == (legacy_pack is None):
            raise ValueError("Provide exactly one of `pool` (OBR1 R/W) or `legacy_pack` (Legacy BeyondRAID RO)")

        self.pool = pool
        self.legacy_pack = legacy_pack
        self.is_legacy_ro = legacy_pack is not None
        self.model_key = model_key.lower() if model_key.lower() in MODEL_PROFILES else "5n"
        self.profile = MODEL_PROFILES[self.model_key]
        ft = firmware_tier.lower().strip()
        self.firmware_tier = ft if ft in FIRMWARE_TIERS else "virtual"
        self.pool_dir = Path(pool_dir) if pool_dir else (
            next(iter(pool.disks.values())).path.parent if (pool and pool.disks) else None
        )
        self.host = host
        self.requested_notify_port = notify_port
        self.requested_cmd_port = cmd_port
        self.requested_discovery_port = discovery_port
        self.requested_nbd_port = nbd_port
        self.requested_webdav_port = webdav_port
        self.requested_iscsi_port = iscsi_port
        self.official_dashboard_compat = official_dashboard_compat
        self.log_cb = log_cb
        self.started_at = time.monotonic()

        if self.is_legacy_ro:
            assert legacy_pack is not None
            model_base = legacy_pack.model or self.profile["model"]
            self.name = name or f"{model_base}-Recovery-RO"
            # Preserve valid Drobo 5N hex product ID `01A` at chars [7..9] so Official Drobo Dashboard accepts it!
            self.serial = serial or f"DRB260101A{legacy_pack.pack_uuid.hex()[:5].upper()}"
        else:
            self.name = name or self.profile["default_name"]
            self.serial = serial or self.profile["default_serial"]

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._notify_sock: socket.socket | None = None
        self._cmd_sock: socket.socket | None = None
        self._udp_sock: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self._client_socks: set[socket.socket] = set()
        self._notify_clients: set[socket.socket] = set()
        self._nbd_server: ReadWriteNbdServer | ReadOnlyNbdServer | None = None
        self._webdav_server: Any = None
        self._iscsi_server: DroboIscsiTargetServer | None = None
        self.scsi_device: DroboScsiDevice | None = None

        self.notify_port = 0
        self.cmd_port = 0
        self.discovery_port = 0
        self.nbd_port = 0
        self.webdav_port = 0
        self.iscsi_port = 0

        # Live front-panel LED & mode state
        self.dim_level = 25
        self.night_mode = False
        self.blink_until = 0.0
        self.blue_mask = 0x001
        self.power_led = "green"
        self.bay_override: str | None = None
        self.last_cmd_log: list[str] = []
        self.discovery_callbacks_sent: int = 0
        self.connected_dashboards: int = 0

        # Playground state: simulated pulled bays (slot_idx -> (disk_uuid, Path, MemberDisk))
        self._pulled_bays: dict[int, tuple[str, Path, Any]] = {}
        self._last_bitrot_note: str = ""

        # Stateful virtual hardware subsystems (full DDService64d TMCmd parity)
        self.admin_enabled: bool = False
        self.spindown_delay: int = 15
        self.email_alerts_enabled: bool = False
        self.standby_mode: bool = False
        self.virtual_shares: list[dict[str, Any]] = [
            {"name": "Public", "state": 1, "tm_enabled": 0, "tm_max_gb": 0},
        ]
        self.virtual_users: list[str] = ["Admin"]
        self.virtual_luns: list[dict[str, Any]] = [
            {"id": 0, "name": "DroboLUN0", "size_tb": 64, "formatted": True},
        ]
        self.virtual_drobodr: dict[str, Any] = {
            "enabled": False,
            "role": "Source",
            "target_host": "",
            "schedule_hours": 24,
            "sync_running": False,
            "last_sync": "Never",
            "logs": ["[DroboDR] Virtual DroboDR replication engine ready (rsync TCP 873 protocol)."],
        }
        eng_name = "Legacy-BeyondRAID-RO" if self.is_legacy_ro else "OpenBeyondRAID-OBR1"
        eng_desc = (
            "Strictly read-only dead-chassis BeyondRAID recovery passthrough"
            if self.is_legacy_ro
            else "Clean-room CoW mixed-drive storage engine"
        )
        self.virtual_droboapps: dict[str, dict[str, Any]] = {
            eng_name: {"version": "1.0", "description": eng_desc, "stopped": 0},
            "MSP430F2252-PMU-Sim": {
                "version": "1.0.0x307C",
                "description": "Tier 1 TI MSP430 Immortal PMU simulator",
                "stopped": 0,
            },
            "Dropbear-SSH": {"version": "2024.85", "description": "Hardened OpenDrobo Admin SSH", "stopped": 0},
            "Rsync-DroboDR": {"version": "3.2.7", "description": "DroboDR Disaster Recovery daemon", "stopped": 1},
        }
        self.virtual_events: list[dict[str, str]] = [
            {
                "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                "type": "BOOT",
                "msg": f"Virtual {self.profile['model']} ({self.serial}) booted cleanly.",
            }
        ]

        # Tier 1 MSP430 PMU + Tier 4 Armada XP MMIO Bus + VxWorks 6.8 Shell Engine
        if enable_pmu_sim and self.profile.get("pmu_chip") != "none":
            self.pmu_sim, self.pmu_version, self.pmu_state, self.pmu_fctl3_unlocks = _boot_emulated_pmu()
        else:
            self.pmu_sim = None
            self.pmu_version = "none (DroboShare)" if self.profile.get("pmu_chip") == "none" else "1.0.0x307C (sim disabled)"
            self.pmu_state = "s"
            self.pmu_fctl3_unlocks = 0

        self.axp_bus = ArmadaXpMmioBus(
            pmu_sim=self.pmu_sim,
            auto_boot_immortal_pmu=False,
            sata_bay_count=int(self.profile.get("slot_count", 5)),
        )
        self.vx_shell = VxWorksShellEngine(
            bus=self.axp_bus,
            model_name=str(self.profile["model"]),
            serial=self.serial,
        )

    def _log(self, msg: str) -> None:
        if self.log_cb is not None:
            try:
                self.log_cb(msg)
            except Exception:
                pass

    def __enter__(self) -> "VirtualDroboServer":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def start(self) -> dict[str, int]:
        self._stop_event.clear()

        self._notify_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._notify_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._notify_sock.bind((self.host, self.requested_notify_port))
        self._notify_sock.listen(16)
        self._notify_sock.settimeout(0.25)
        self.notify_port = int(self._notify_sock.getsockname()[1])

        self._cmd_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._cmd_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._cmd_sock.bind((self.host, self.requested_cmd_port))
        self._cmd_sock.listen(16)
        self._cmd_sock.settimeout(0.25)
        self.cmd_port = int(self._cmd_sock.getsockname()[1])

        if self.requested_discovery_port >= 0:
            try:
                udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                udp.bind((self.host, self.requested_discovery_port))
                udp.settimeout(0.25)
                self._udp_sock = udp
                self.discovery_port = int(udp.getsockname()[1])
            except OSError as exc:
                self._udp_sock = None
                self.discovery_port = 0
                self._log(f"[WARN] Could not bind UDP {self.requested_discovery_port}: {exc}")

        if self.requested_nbd_port is not None:
            nbd_bind = "127.0.0.1" if self.host == "0.0.0.0" else self.host
            if self.is_legacy_ro:
                assert self.legacy_pack is not None
                if self.legacy_pack.luns:
                    lun0 = sorted(self.legacy_pack.luns)[0]
                    self._nbd_server = ReadOnlyNbdServer(
                        self.legacy_pack,
                        host=nbd_bind,
                        port=self.requested_nbd_port,
                        lun_index=lun0,
                        export_name="drobo",
                    )
                    self.nbd_port = self._nbd_server.start()
            else:
                assert self.pool is not None
                self._nbd_server = ReadWriteNbdServer(
                    self.pool,
                    host=nbd_bind,
                    port=self.requested_nbd_port,
                    export_name="obr1",
                )
                self.nbd_port = self._nbd_server.start()

        if self.requested_webdav_port is not None:
            self._start_virtual_file_share(self.requested_webdav_port)

        self.scsi_device = self._build_scsi_device()
        if self.requested_iscsi_port is not None:
            try:
                self._iscsi_server = DroboIscsiTargetServer(
                    self.scsi_device,
                    host=self.host,
                    port=self.requested_iscsi_port,
                    logger=self._log,
                )
                self.iscsi_port = self._iscsi_server.start()
                self._log(
                    f"[iSCSI] RFC 3720 Target listening on TCP {self.iscsi_port} "
                    f"(IQN={self.scsi_device.iqn}, Mode Page 0x3A ready!)"
                )
            except OSError as exc:
                self._iscsi_server = None
                self.iscsi_port = 0
                self._log(f"[WARN] Could not bind iSCSI port {self.requested_iscsi_port}: {exc}")

        for target, tname in (
            (self._accept_notify_loop, "VirtualDrobo-Notify5000"),
            (self._accept_cmd_loop, "VirtualDrobo-Cmd5001"),
        ):
            t = threading.Thread(target=target, name=tname, daemon=True)
            t.start()
            self._threads.append(t)

        if self._udp_sock is not None:
            t_udp = threading.Thread(target=self._udp_discovery_loop, name="VirtualDrobo-UDP5002", daemon=True)
            t_udp.start()
            self._threads.append(t_udp)

        self._log(
            f"[READY] {self.name} ({self.profile['model']}, S/N {self.serial}) listening on "
            f"TCP {self.notify_port}/{self.cmd_port}, UDP {self.discovery_port} (Official Dashboard Ready!)"
        )
        return {
            "notify_port": self.notify_port,
            "cmd_port": self.cmd_port,
            "discovery_port": self.discovery_port,
            "nbd_port": self.nbd_port,
            "webdav_port": self.webdav_port,
            "iscsi_port": self.iscsi_port,
        }

    def _build_scsi_device(self) -> DroboScsiDevice:
        """Build a live `DroboScsiDevice` wired directly to this emulator's pool, telemetry & VxWorks shell."""
        pg = self.get_playground_status()
        cap_bytes = max(512 * 64, int(pg.get("usable_capacity", 16 * 1024 * 1024)))

        def _scsi_telemetry() -> dict[str, Any]:
            st = self.get_playground_status()
            slots_out: list[dict[str, Any]] = []
            for b in st.get("bays", []):
                mounted = b.get("state") == "mounted"
                slots_out.append({
                    "slot": int(b.get("slot", 0)),
                    "capacity": int(b.get("size_bytes", 0)) if mounted else 0,
                    "status_byte": 0x03 if mounted else 0x80,
                    "make": f"OBR1 Virtual Bay ({b.get('name', '')})" if mounted else "",
                    "fw": "RO-SAFE" if self.is_legacy_ro else "OBR1-v1",
                })
            return {
                "total": int(st.get("usable_capacity", cap_bytes)),
                "used": int(st.get("used_capacity", 0)),
                "free": int(st.get("free_capacity", 0)),
                "unallocated": 0,
                "ddr": int(st.get("redundancy", 1)) >= 2,
                "spindown": False,
                "status_bits": 0,
                "relayout_count": 0,
                "temp_c": 36,
                "slots": slots_out,
            }

        def _read_blocks(off: int, length: int) -> bytes:
            with self._lock:
                if not self.is_legacy_ro and self.pool is not None:
                    return self.pool.read_bytes(off, length)
                return b"\x00" * length

        def _write_blocks(off: int, data: bytes) -> None:
            with self._lock:
                if not self.is_legacy_ro and self.pool is not None:
                    self.pool.write_bytes(off, data)

        return DroboScsiDevice(
            model_label=str(self.profile["model"]),
            serial=self.serial,
            name=self.name,
            fw_version=str(self.profile["fw_base"]),
            arch=str(self.profile.get("arch", "ArmMarvell")),
            slot_count=int(self.profile.get("slot_count", 5)),
            read_only=self.is_legacy_ro,
            capacity_bytes=cap_bytes,
            get_telemetry=_scsi_telemetry,
            read_blocks=_read_blocks,
            write_blocks=None if self.is_legacy_ro else _write_blocks,
            run_esa_command=self.vx_shell.execute,
        )

    def _start_virtual_file_share(self, port: int) -> None:
        """Start an embedded read-only virtual file share browser (HTTP/WebDAV) for OBR1 or Legacy RO."""
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        parent = self

        class _VirtualShareHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _virtual_files(self) -> dict[str, bytes]:
                pg = parent.get_playground_status()
                files: dict[str, bytes] = {
                    "POOL_STATUS.json": (json.dumps(pg, indent=2) + "\n").encode("utf-8"),
                    "VXWORKS_INFO.txt": (
                        parent.vx_shell.execute("version") + "\n\n" + parent.vx_shell.execute("i") + "\n"
                    ).encode("utf-8"),
                    "ARMADA_XP_MMIO.json": (
                        json.dumps(parent.axp_bus.led_panel_snapshot(), indent=2) + "\n"
                    ).encode("utf-8"),
                }
                if not parent.is_legacy_ro and parent.pool is not None:
                    bs = int(parent.pool.block_size)
                    for sid in sorted(parent.pool.state.get("stripes", {}).keys())[:16]:
                        try:
                            files[f"stripe_{int(sid):04d}.bin"] = parent.pool.read_bytes(int(sid) * bs, bs)
                        except Exception:
                            pass
                return files

            def do_GET(self) -> None:  # noqa: N802
                vfiles = self._virtual_files()
                req = self.path.split("?", 1)[0].lstrip("/")
                if req == "":
                    rows = "".join(
                        f'<li><a href="/{html.escape(k)}">{html.escape(k)}</a> ({len(v):,} B)</li>'
                        for k, v in sorted(vfiles.items())
                    )
                    body = (
                        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(parent.name)} Virtual Share</title></head>"
                        f"<body style='font-family:sans-serif;background:#0b1120;color:#e2e8f0;padding:24px'>"
                        f"<h2>{html.escape(parent.name)} ({html.escape(str(parent.profile['model']))}) — Virtual File Share</h2>"
                        f"<p>Mode: {'Legacy BeyondRAID RO' if parent.is_legacy_ro else 'OpenBeyondRAID v1 (OBR1)'} | Serial: {html.escape(parent.serial)}</p>"
                        f"<ul>{rows}</ul></body></html>"
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if req in vfiles:
                    data = vfiles[req]
                    ctype = "application/json" if req.endswith(".json") else ("text/plain; charset=utf-8" if req.endswith(".txt") else "application/octet-stream")
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self.send_error(404, "Not Found")

        bind = "127.0.0.1" if self.host == "0.0.0.0" else self.host
        try:
            srv = ThreadingHTTPServer((bind, port), _VirtualShareHandler)
            self._webdav_server = srv
            self.webdav_port = int(srv.server_address[1])
            t = threading.Thread(target=srv.serve_forever, name="VirtualDrobo-ShareHTTP", daemon=True)
            t.start()
            self._threads.append(t)
            self._log(f"[SHARE] Virtual File Share ready at http://{bind}:{self.webdav_port}/")
        except OSError as exc:
            self._log(f"[WARN] Could not start Virtual File Share on port {port}: {exc}")

    def stop(self) -> None:
        self._stop_event.set()
        if self._webdav_server is not None:
            try:
                self._webdav_server.shutdown()
                self._webdav_server.server_close()
            except Exception:
                pass
            self._webdav_server = None
            self.webdav_port = 0
        if self._iscsi_server is not None:
            self._iscsi_server.stop()
            self._iscsi_server = None
            self.iscsi_port = 0
        if self._nbd_server is not None:
            self._nbd_server.stop()
            self._nbd_server = None
        for sk in (self._notify_sock, self._cmd_sock, self._udp_sock):
            if sk is not None:
                try:
                    sk.close()
                except OSError:
                    pass
        self._notify_sock = None
        self._cmd_sock = None
        self._udp_sock = None

        with self._lock:
            clients = list(self._client_socks)
        for c in clients:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                c.close()
            except OSError:
                pass

        for t in self._threads:
            t.join(timeout=2.0)
        self._threads.clear()

    def push_status_update_to_all(self) -> None:
        """Broadcast a fresh `<ESATMUpdate>` XML frame to every connected Dashboard TCP 5000 client."""
        frame = _pack_frame(MAGIC_NOTIFY, 0x01, self._build_esaupdate_xml())
        with self._lock:
            targets = list(self._notify_clients)
        for conn in targets:
            try:
                conn.sendall(frame)
            except OSError:
                pass

    # --- Legacy BeyondRAID & OBR1 unified inspection helpers ---

    def _legacy_metrics(self) -> dict[str, Any]:
        assert self.legacy_pack is not None
        pk = self.legacy_pack
        disks_sorted = sorted(pk.disks.values(), key=lambda d: d.ld)
        first_dis = disks_sorted[0].dis if disks_sorted else None
        layout_major = first_dis.global_meta_major if first_dis else 2
        layout_minor = first_dis.global_meta_minor if first_dis else 18
        raw_sizes = [d.size_bytes for d in disks_sorted]
        usable = sum(sorted(raw_sizes)[:-1]) if len(raw_sizes) >= 2 else (raw_sizes[0] if raw_sizes else 0)
        zone_types: Counter[str] = Counter()
        alloc_zones = 0
        for z in getattr(pk.zone_table, "entries", []):
            if getattr(z, "allocated", False) or getattr(z, "red_type_name", "Free") != "Free":
                alloc_zones += 1
                zone_types[getattr(z, "red_type_name", "Unknown")] += 1
        zone_bytes = pk.region_data_bytes or (16 * 1024 * 1024)
        used = min(usable, alloc_zones * zone_bytes)
        free = max(0, usable - used)
        expected_lds = [b for b in range(16) if (first_dis.active_ld_mask & (1 << b))] if first_dis else []
        present_lds = sorted(pk.disks.keys())
        missing_lds = [ld for ld in expected_lds if ld not in present_lds]
        return {
            "layout_major": layout_major,
            "layout_minor": layout_minor,
            "disks": disks_sorted,
            "cache_disks": sorted(pk.cache_disks.values(), key=lambda d: d.ld),
            "usable": usable,
            "used": used,
            "free": free,
            "alloc_zones": alloc_zones,
            "zone_types": dict(zone_types),
            "expected_lds": expected_lds,
            "present_lds": present_lds,
            "missing_lds": missing_lds,
        }

    def get_playground_status(self) -> dict[str, Any]:
        """Return structured JSON telemetry for Desktop GUI & OpenDrobo Web Dashboard."""
        with self._lock:
            if self.is_legacy_ro:
                assert self.legacy_pack is not None
                m = self._legacy_metrics()
                bays = []
                for idx, d in enumerate(m["disks"]):
                    bays.append({
                        "slot": idx,
                        "ld": d.ld,
                        "name": d.path.name,
                        "uuid": f"LD#{d.ld}",
                        "size_bytes": d.size_bytes,
                        "used_chunks": 0,
                        "total_chunks": max(1, d.size_bytes // (1024 * 1024)),
                        "state": "mounted-ro",
                        "rmmd_source": d.rmmd_source,
                    })
                return {
                    "mode": "legacy-ro",
                    "read_only": True,
                    "model": self.legacy_pack.model or self.profile["model"],
                    "layout": f"{m['layout_major']}/{m['layout_minor']}",
                    "pack_uuid": self.legacy_pack.pack_uuid.hex(),
                    "usable_capacity": m["usable"],
                    "used_capacity": m["used"],
                    "free_capacity": m["free"],
                    "missing_lds": m["missing_lds"],
                    "zone_types": m["zone_types"],
                    "bays": bays,
                    "pmu_version": self.pmu_version,
                    "pmu_fctl3_unlocks": self.pmu_fctl3_unlocks,
                    "nbd_port": self.nbd_port,
                    "nbd_mode": "read-only" if self.nbd_port else "disabled",
                    "blinking": time.monotonic() < self.blink_until,
                    "night_mode": self.night_mode,
                    "dim_level": self.dim_level,
                    "connected_dashboards": self.connected_dashboards,
                    "discovery_callbacks_sent": self.discovery_callbacks_sent,
                }

            assert self.pool is not None
            s = self.pool.summary()
            all_paths_by_uuid = {du: d for du, d in self.pool.disks.items()}
            bays = []
            disks_sorted = sorted(all_paths_by_uuid.values(), key=lambda d: d.path.name)
            used_map = s["per_disk_used_chunks"]
            slot_idx = 0
            pulled_by_slot = dict(self._pulled_bays)
            for d in disks_sorted:
                while slot_idx in pulled_by_slot:
                    pdu, ppath, pdisk = pulled_by_slot.pop(slot_idx)
                    bays.append({
                        "slot": slot_idx,
                        "name": ppath.name,
                        "uuid": pdu[:8],
                        "size_bytes": ppath.stat().st_size if ppath.exists() else pdisk.total_chunks * pdisk.block_size,
                        "used_chunks": 0,
                        "total_chunks": pdisk.total_chunks,
                        "state": "pulled",
                    })
                    slot_idx += 1
                bays.append({
                    "slot": slot_idx,
                    "name": d.path.name,
                    "uuid": d.disk_uuid[:8],
                    "size_bytes": d.path.stat().st_size if d.path.exists() else d.total_chunks * d.block_size,
                    "used_chunks": used_map.get(d.disk_uuid[:8], 0),
                    "total_chunks": d.total_chunks,
                    "state": "mounted",
                })
                slot_idx += 1
            for rem_slot in sorted(pulled_by_slot):
                pdu, ppath, pdisk = pulled_by_slot[rem_slot]
                bays.append({
                    "slot": rem_slot,
                    "name": ppath.name,
                    "uuid": pdu[:8],
                    "size_bytes": ppath.stat().st_size if ppath.exists() else pdisk.total_chunks * pdisk.block_size,
                    "used_chunks": 0,
                    "total_chunks": pdisk.total_chunks,
                    "state": "pulled",
                })

            total = int(s["usable_capacity"])
            used = int(s["allocated_stripes"]) * int(s["block_size"])
            return {
                "mode": "obr1",
                "read_only": False,
                "model": self.profile["model"],
                "pool_uuid": s["pool_uuid"],
                "generation": s["generation"],
                "redundancy": s["redundancy"],
                "configured_redundancy": s["configured_redundancy"],
                "redundancy_name": s["redundancy_name"],
                "block_size": s["block_size"],
                "allocated_stripes": s["allocated_stripes"],
                "usable_capacity": total,
                "used_capacity": used,
                "free_capacity": max(0, total - used),
                "bays": bays,
                "pulled_slots": sorted(self._pulled_bays.keys()),
                "last_bitrot_note": self._last_bitrot_note,
                "pmu_version": self.pmu_version,
                "pmu_fctl3_unlocks": self.pmu_fctl3_unlocks,
                "nbd_port": self.nbd_port,
                "nbd_mode": "read-write" if self.nbd_port else "disabled",
                "blinking": time.monotonic() < self.blink_until,
                "night_mode": self.night_mode,
                "dim_level": self.dim_level,
                "connected_dashboards": self.connected_dashboards,
                "discovery_callbacks_sent": self.discovery_callbacks_sent,
            }

    # --- Protocol XML & Binary builders (Official Drobo Dashboard 3.5.0 + OpenDrobo + DroboShare sledd) ---

    def _build_droboshare_esainfo(self) -> bytes:
        """Build authentic 7,539-byte (`0x1D73`) `sledd` v1.1.2 binary `ESAINFO` notify payload for `model_key == 'droboshare'`."""
        esainfo_len = 0x1D73
        buf = bytearray(esainfo_len)
        buf[0:7] = b"ESAINFO"
        struct.pack_into("<IH", buf, 8, 4, esainfo_len)
        esaid = f"netesafake#{self.serial}".encode("ascii", errors="ignore")[:64]
        buf[0x0E : 0x0E + len(esaid)] = esaid
        struct.pack_into("<I", buf, 0x326, 0xF4000000)
        fw_b = str(self.profile["fw_base"]).encode("ascii", errors="ignore")[:32]
        buf[0xEC6 : 0xEC6 + len(fw_b)] = fw_b
        ser_b = self.serial.encode("ascii", errors="ignore")[:32]
        buf[0x12E9 : 0x12E9 + len(ser_b)] = ser_b
        return bytes(buf)

    def _build_esaupdate_xml(self) -> bytes:
        with self._lock:
            slot_xml_parts: list[str] = []
            base_slots = max(4, int(self.profile.get("slot_count", 5)))
            esaid_esc = html.escape(self.serial)
            if self.is_legacy_ro:
                assert self.legacy_pack is not None
                m = self._legacy_metrics()
                total, used, free = m["usable"], m["used"], m["free"]
                model_str = self.legacy_pack.model or self.profile["model"]
                if not self.official_dashboard_compat:
                    model_str = f"{model_str} (Legacy BeyondRAID RO)"
                ver_str = self.profile["fw_base"] if self.official_dashboard_compat else f"{self.profile['fw_base']} ODP-VIRTUAL-LEGACY-RO ({m['layout_major']}/{m['layout_minor']})"
                num_slots = max(base_slots, len(m["disks"]))
                for slot_idx in range(num_slots):
                    if slot_idx < len(m["disks"]):
                        d = m["disks"][slot_idx]
                        slot_xml_parts.append(
                            f"<n{slot_idx}>"
                            f"<mESAID>{esaid_esc}</mESAID>"
                            f"<mSlotNumber>{slot_idx}</mSlotNumber>"
                            f"<mStatus>3</mStatus>"
                            f"<mDiskState>16</mDiskState>"
                            f"<mErrorCount>0</mErrorCount>"
                            f"<mTemperature>{32 + (slot_idx % 5)}</mTemperature>"
                            f"<mMake>Legacy LD#{d.ld} RO ({html.escape(d.path.name)})</mMake>"
                            f"<mDiskFwRev>RO-SAFE</mDiskFwRev>"
                            f"<mSerial>{self.legacy_pack.pack_uuid.hex()[:8].upper()}-LD{d.ld}</mSerial>"
                            f"<mPhysicalCapacity>{d.size_bytes}</mPhysicalCapacity>"
                            f"<mManagedCapacity>{d.size_bytes}</mManagedCapacity>"
                            f"<SSDLifeRemaining>100</SSDLifeRemaining>"
                            f"<mDiskType>0</mDiskType>"
                            f"<RotationalSpeed>7200</RotationalSpeed>"
                            f"</n{slot_idx}>"
                        )
                    else:
                        slot_xml_parts.append(
                            f"<n{slot_idx}><mESAID>{esaid_esc}</mESAID><mSlotNumber>{slot_idx}</mSlotNumber><mStatus>128</mStatus>"
                            f"<mDiskState>0</mDiskState><mErrorCount>0</mErrorCount><mTemperature>0</mTemperature>"
                            f"<mMake/><mDiskFwRev/><mSerial/>"
                            f"<mPhysicalCapacity>0</mPhysicalCapacity><mManagedCapacity>0</mManagedCapacity>"
                            f"<SSDLifeRemaining>0</SSDLifeRemaining><mDiskType>0</mDiskType><RotationalSpeed>0</RotationalSpeed></n{slot_idx}>"
                        )
                if m["cache_disks"]:
                    cd = m["cache_disks"][0]
                    cslot = num_slots
                    slot_xml_parts.append(
                        f"<n{cslot}><mESAID>{esaid_esc}</mESAID><mSlotNumber>{cslot}</mSlotNumber><mStatus>3</mStatus><mDiskState>16</mDiskState>"
                        f"<mErrorCount>0</mErrorCount><mTemperature>35</mTemperature>"
                        f"<mMake>Legacy mSATA Cache RO ({html.escape(cd.path.name)})</mMake>"
                        f"<mDiskFwRev>RO-SAFE</mDiskFwRev><mSerial>MSATA-LD{cd.ld}</mSerial>"
                        f"<mPhysicalCapacity>{cd.size_bytes}</mPhysicalCapacity>"
                        f"<mManagedCapacity>{cd.size_bytes}</mManagedCapacity>"
                        f"<SSDLifeRemaining>100</SSDLifeRemaining><mDiskType>1</mDiskType><RotationalSpeed>0</RotationalSpeed></n{cslot}>"
                    )
            else:
                assert self.pool is not None
                pg = self.get_playground_status()
                total = int(pg["usable_capacity"])
                used = int(pg["used_capacity"])
                free = int(pg["free_capacity"])
                model_str = self.profile["model"]
                ver_str = self.profile["fw_base"]
                bays_by_slot = {b["slot"]: b for b in pg["bays"]}
                num_slots = max(base_slots, len(pg["bays"]))
                for slot_idx in range(num_slots):
                    b = bays_by_slot.get(slot_idx)
                    if b is not None and b["state"] == "mounted":
                        slot_xml_parts.append(
                            f"<n{slot_idx}>"
                            f"<mESAID>{esaid_esc}</mESAID>"
                            f"<mSlotNumber>{slot_idx}</mSlotNumber>"
                            f"<mStatus>3</mStatus>"
                            f"<mDiskState>16</mDiskState>"
                            f"<mErrorCount>0</mErrorCount>"
                            f"<mTemperature>{31 + (slot_idx % 5)}</mTemperature>"
                            f"<mMake>OBR1 Virtual Bay ({html.escape(b['name'])})</mMake>"
                            f"<mDiskFwRev>OBR1-v1</mDiskFwRev>"
                            f"<mSerial>{b['uuid'].upper()}</mSerial>"
                            f"<mPhysicalCapacity>{b['size_bytes']}</mPhysicalCapacity>"
                            f"<mManagedCapacity>{b['size_bytes']}</mManagedCapacity>"
                            f"<SSDLifeRemaining>100</SSDLifeRemaining>"
                            f"<mDiskType>0</mDiskType>"
                            f"<RotationalSpeed>7200</RotationalSpeed>"
                            f"</n{slot_idx}>"
                        )
                    elif b is not None and b["state"] == "pulled":
                        slot_xml_parts.append(
                            f"<n{slot_idx}>"
                            f"<mESAID>{esaid_esc}</mESAID>"
                            f"<mSlotNumber>{slot_idx}</mSlotNumber>"
                            f"<mStatus>1</mStatus>"
                            f"<mDiskState>3</mDiskState>"
                            f"<mErrorCount>1</mErrorCount>"
                            f"<mTemperature>0</mTemperature>"
                            f"<mMake>PULLED ({html.escape(b['name'])})</mMake>"
                            f"<mDiskFwRev>OBR1-v1</mDiskFwRev>"
                            f"<mSerial>{b['uuid'].upper()}</mSerial>"
                            f"<mPhysicalCapacity>{b['size_bytes']}</mPhysicalCapacity>"
                            f"<mManagedCapacity>0</mManagedCapacity>"
                            f"<SSDLifeRemaining>0</SSDLifeRemaining>"
                            f"<mDiskType>0</mDiskType>"
                            f"<RotationalSpeed>0</RotationalSpeed>"
                            f"</n{slot_idx}>"
                        )
                    else:
                        slot_xml_parts.append(
                            f"<n{slot_idx}><mESAID>{esaid_esc}</mESAID><mSlotNumber>{slot_idx}</mSlotNumber><mStatus>128</mStatus>"
                            f"<mDiskState>0</mDiskState><mErrorCount>0</mErrorCount><mTemperature>0</mTemperature>"
                            f"<mMake/><mDiskFwRev/><mSerial/>"
                            f"<mPhysicalCapacity>0</mPhysicalCapacity><mManagedCapacity>0</mManagedCapacity>"
                            f"<SSDLifeRemaining>0</SSDLifeRemaining><mDiskType>0</mDiskType><RotationalSpeed>0</RotationalSpeed></n{slot_idx}>"
                        )

            rel_date = html.escape(str(self.profile.get("release_date", "Jan  6 2020,08:30:01")))
            ext_ftr = html.escape(str(self.profile.get("ext_ftr", "2479")))
            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                "<ESATMUpdate>"
                "<mESAUpdateSignature>ESAINFO</mESAUpdateSignature>"
                "<mESAUpdateVersion>1</mESAUpdateVersion>"
                f"<mESAID>{esaid_esc}</mESAID>"
                f"<mSerial>{esaid_esc}</mSerial>"
                f"<mName>{html.escape(self.name)}</mName>"
                f"<mDroboName>{html.escape(self.name)}</mDroboName>"
                f"<mVersion>{html.escape(ver_str)}</mVersion>"
                f"<MjVer>{self.profile['mj_ver']}</MjVer>"
                f"<MnVer>{self.profile['mn_ver']}</MnVer>"
                f"<BldNo>{self.profile['bld_no']}</BldNo>"
                f"<mReleaseDate>{rel_date}</mReleaseDate>"
                "<mArch>ArmMarvell</mArch>"
                f"<mFirmwareFeatures>{self.profile['features']}</mFirmwareFeatures>"
                f"<extFtr>{ext_ftr}</extFtr>"
                "<mFirmwareTestFeatures>3</mFirmwareTestFeatures>"
                "<mFirmwareTestState>0</mFirmwareTestState>"
                "<mFirmwareTestValue>1</mFirmwareTestValue>"
                "<mStatus>0</mStatus>"
                "<mRelayoutCount>0</mRelayoutCount>"
                "<mDoubleDegradedCnt>0</mDoubleDegradedCnt>"
                "<mLatestUELGenNumber>0</mLatestUELGenNumber>"
                f"<mTotalCapacityProtected>{total}</mTotalCapacityProtected>"
                f"<mUsedCapacityProtected>{used}</mUsedCapacityProtected>"
                f"<mFreeCapacityProtected>{free}</mFreeCapacityProtected>"
                "<mTotalCapacityUnprotected>0</mTotalCapacityUnprotected>"
                f"<mUsedCapacityOS>{used}</mUsedCapacityOS>"
                "<mTotalCapacityPT>0</mTotalCapacityPT>"
                "<mUsedCapacityPT>0</mUsedCapacityPT>"
                "<mYellowThreshold>8500</mYellowThreshold>"
                "<mRedThreshold>9500</mRedThreshold>"
                "<mUseUnprotectedCapacity>0</mUseUnprotectedCapacity>"
                "<mRealTimeIntegrityChecking>0</mRealTimeIntegrityChecking>"
                "<mStoredFirmwareTestState>0</mStoredFirmwareTestState>"
                "<mStoredFirmwareTestValue>1</mStoredFirmwareTestValue>"
                "<mDiskPackID>7248116338812222294</mDiskPackID>"
                f"<mConnectionType>{html.escape(self.profile['connection_type'])}</mConnectionType>"
                f"<mSlotCountExp>{len(slot_xml_parts)}</mSlotCountExp>"
                f"<mSlotsExp>{''.join(slot_xml_parts)}</mSlotsExp>"
                "<mLUNUpdates><n0>"
                "<mLUN>0</mLUN><mUniqueLUNID>1000</mUniqueLUNID><mTargetName/><mLUNName/>"
                "<mMaximumLUNSize>70368744177664</mMaximumLUNSize><mInitiatorNames/>"
                "<ExtraInitatorInfo>0</ExtraInitatorInfo>"
                f"<mUsedCapacityOS>{used}</mUsedCapacityOS>"
                f"<mTotalCapacity>{total}</mTotalCapacity><mUsedCapacity>{used}</mUsedCapacity>"
                "<mFlags>0</mFlags><mPartitionCount>2</mPartitionCount><mPartitionType>3</mPartitionType>"
                "<mPartitionFormat>64</mPartitionFormat><mShareState>0</mShareState>"
                "<mNextAvailableID>1001</mNextAvailableID><mInitiatorCount>0</mInitiatorCount>"
                "<mLoggedInState>2</mLoggedInState>"
                "</n0></mLUNUpdates>"
                "<mFirmwareFeatureStates>6</mFirmwareFeatureStates>"
                "<mLUNCount>1</mLUNCount>"
                "<mMaxLUNs>16</mMaxLUNs>"
                "<mSledName/><mSledVersion/><mSledStatus>0</mSledStatus><mSledSerial/>"
                "<mDiskPackStatus>0</mDiskPackStatus><LoggedinUsername/><mStatusEx>0</mStatusEx>"
                f"<mDeviceType>{self.profile['device_type']}</mDeviceType>"
                f"<mModel>{html.escape(model_str)}</mModel>"
                "<DNASStatus>5</DNASStatus>"
                "<DNASConfigVersion>1</DNASConfigVersion>"
                "<DNASDroboAppsShared>0</DNASDroboAppsShared>"
                "<DNASDiskPackId>7248116338812222294</DNASDiskPackId>"
                "<DNASFeatureTable>23</DNASFeatureTable>"
                "<DNASEmailConfigEnabled>0</DNASEmailConfigEnabled>"
                "<DroboApps><DNASDroboAppsEnabled>1</DNASDroboAppsEnabled></DroboApps>"
                "</ESATMUpdate>\x00"
            )
            return xml.encode("utf-8")

    def _wrap_tm_reply(self, cmd_id: int, details: str, *, result: int = 0, raw_xml: bool = False) -> bytes:
        inner = details if raw_xml else html.escape(details)
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f"<TMCmd><CmdID>{cmd_id}</CmdID><ESAID>{html.escape(self.serial)}</ESAID>"
            f"<Result>{result}</Result><ResultDetails>{inner}</ResultDetails></TMCmd>\x00"
        )
        return xml.encode("utf-8")

    def execute_console_command(self, cmdline: str) -> str:
        """Execute a `CmdID 51` console command against the live pool/pack & MSP430 sim."""
        cmdline = cmdline.strip()
        with self._lock:
            self.last_cmd_log.append(cmdline)
            self.last_cmd_log = self.last_cmd_log[-50:]

        parts = cmdline.split()
        verb = parts[0].lower() if parts else ""

        if verb == "playground-status":
            return json.dumps(self.get_playground_status(), separators=(",", ":"))

        if verb in ("", "help"):
            if self.is_legacy_ro:
                return (
                    "OpenDrobo Virtual Drobo — STRICTLY READ-ONLY Legacy BeyondRAID Mode\n"
                    "Commands:\n"
                    "  listSlots         - Real dead-Drobo member disks & LDs (READ-ONLY)\n"
                    "  capacity          - Real BeyondRAID pack layout, zones & capacity\n"
                    "  partitions        - Virtual LUN geometry & Read-Only NBD export\n"
                    "  playground-status - Structured JSON snapshot for Web Dashboard\n"
                    "  showBattState | showPMUTemps | pmu <V|S> | ledman | ledtest\n"
                )
            return (
                "OpenDrobo Virtual 5N Console (OBR1 + Tier 1 MSP430F2252 PMU Sim)\n"
                "Commands:\n"
                "  listSlots         - Live OpenBeyondRAID v1 bay inventory & health\n"
                "  capacity          - Live OBR1 mixed-drive usable/used/redundancy stats\n"
                "  partitions        - OBR1 virtual block device geometry & NBD status\n"
                "  scrub             - Run live CRC32C bit-rot scrub & self-heal\n"
                "  inject-bitrot [n] - Corrupt 1 byte in stripe n to demo self-healing\n"
                "  add-bay [MiB]     - Online-expand pool with a new virtual bay (default 4 MiB)\n"
                "  pull-bay <slot>   - Simulate pulling a drive from bay <slot>\n"
                "  reinsert-bay <s>  - Reinsert previously pulled bay <s>\n"
                "  rebuild           - Rebuild degraded stripes onto surviving drives\n"
                "  rebalance         - CoW rebalance across all present bays\n"
                "  relayout <1|2>    - Crash-safe live SDR (1) <-> DDR (2) relayout\n"
                "  pmu <V|S>         - Query real emulated TI MSP430F2252 UART live\n"
                "  playground-status - JSON state for Web Dashboard Playground UI\n"
            )

        if verb == "ledman":
            return (
                "showLEDCommandHandler:\n"
                f"LEDMan Virtual Panel: power={self.power_led} blue=0x{self.blue_mask:03x} "
                f"dim={self.dim_level} night={int(self.night_mode)} bays={self.bay_override or 'auto'}"
            )

        if verb == "ledtest":
            if self.is_legacy_ro:
                tag = "[ODP-CF-VIRTUAL-LEGACY-RO]"
            elif self.firmware_tier == "extras":
                tag = "[ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS]"
            elif self.firmware_tier == "supercompatible":
                tag = "[ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE]"
            elif self.firmware_tier == "immortal":
                tag = "[ODP-CF-IMMORTAL_PMU]"
            elif self.firmware_tier == "stock":
                return "ledtest: command unavailable on Stock Official Firmware"
            else:
                tag = "[ODP-CF-VIRTUAL]"
            return (
                f"{tag} OpenDrobo Virtual {self.profile['model']} 17-LED Studio Active\n"
                "Usage: ledtest bays <hex14> | ledseq capacity <0..3ff> | ledseq power <0..3>"
            )

        if verb == "ledseq":
            if len(parts) >= 3:
                tgt = parts[1].lower()
                val = parts[2]
                if tgt == "capacity":
                    try:
                        self.blue_mask = int(val, 16) & 0x3FF
                    except ValueError:
                        pass
                elif tgt == "power":
                    self.power_led = val
                elif tgt in ("dim", "1000"):
                    try:
                        self.dim_level = int(val, 0)
                    except ValueError:
                        pass
            return f"ledseq ok: power={self.power_led} blue=0x{self.blue_mask:03x} dim={self.dim_level}"

        if verb == "showbattstate":
            return (
                f"AC rail = 12145mV, battery = 0mV (Immortal PMU {self.pmu_version}, "
                f"UART S='{self.pmu_state}', FCTL3 unlocks={self.pmu_fctl3_unlocks})"
            )

        if verb == "showpmutemps":
            n_bays = len(self.legacy_pack.disks) if self.is_legacy_ro and self.legacy_pack else (len(self.pool.disks) if self.pool else 0)
            lines = [
                "Maximum temp = 36 C",
                "Average temp = 33 C",
                "Fan speed = 1650",
                "CPU Core Temp = 41 C",
                "PMU Core Temp = 33 C",
            ]
            for i in range(min(5, n_bays)):
                lines.append(f"Slot {i} : {31 + i} C")
            return "\n".join(lines)

        if verb == "batvolthistory":
            return "12140 12145 12142 12148 12145 12144 12145 12145"

        if verb == "cputemphistory":
            return "39 40 41 41 40 41 42 41"

        if verb == "pmu":
            q = parts[1] if len(parts) >= 2 else "V"
            with self._lock:
                if self.pmu_sim is None:
                    return f"PMU sim disabled (cached version={self.pmu_version})"
                raw = self.pmu_sim.query_uart(q)
                txt = raw.rstrip(b"\x00\r\n").decode("ascii", errors="replace")
            return f"MSP430F2252 UART '{q}' -> '{txt}' (raw={raw!r})"

        if verb == "listslots":
            with self._lock:
                if self.is_legacy_ro:
                    assert self.legacy_pack is not None
                    m = self._legacy_metrics()
                    lines = [
                        "listSlotsCommandHandler (LEGACY BEYONDRAID -- STRICTLY READ-ONLY):",
                        f"Model          : {self.legacy_pack.model or 'Drobo'}",
                        f"Layout         : {m['layout_major']}/{m['layout_minor']}",
                        f"Pack UUID      : {self.legacy_pack.pack_uuid.hex()}",
                        f"Present LDs    : {m['present_lds']} | Missing LDs: {m['missing_lds']}",
                    ]
                    for idx, d in enumerate(m["disks"]):
                        lines.append(
                            f"Slot {idx}: MOUNTED (RO)  LD#{d.ld}  {d.path.name}  "
                            f"size={d.size_bytes:,} B  rmmd={d.rmmd_source}"
                        )
                    return "\n".join(lines)

                assert self.pool is not None
                pg = self.get_playground_status()
                lines = [
                    "listSlotsCommandHandler (OpenBeyondRAID v1):",
                    f"Pool UUID      : {pg['pool_uuid']}",
                    f"Generation     : {pg['generation']}",
                    f"Redundancy     : {pg['redundancy_name']}",
                    f"Present Bays   : {len(self.pool.disks)} / {max(5, len(pg['bays']))}",
                ]
                for b in pg["bays"]:
                    tag = "MOUNTED" if b["state"] == "mounted" else "PULLED (DEGRADED)"
                    lines.append(
                        f"Slot {b['slot']}: {tag}  {b['name']}  uuid={b['uuid']}  "
                        f"chunks={b['used_chunks']}/{b['total_chunks']}"
                    )
                return "\n".join(lines)

        if verb == "capacity":
            with self._lock:
                if self.is_legacy_ro:
                    m = self._legacy_metrics()
                    zt = ", ".join(f"{k}={v}" for k, v in sorted(m["zone_types"].items())) or "none"
                    return (
                        f"Legacy BeyondRAID Pack Capacity (STRICTLY READ-ONLY):\n"
                        f"Layout              = {m['layout_major']}/{m['layout_minor']}\n"
                        f"User Capacity Total = {m['usable']:,} B\n"
                        f"User Capacity Used  = {m['used']:,} B ({m['alloc_zones']} allocated zones)\n"
                        f"User Capacity Free  = {m['free']:,} B\n"
                        f"Zone Types          = {zt}"
                    )
                assert self.pool is not None
                s = self.pool.summary()
                total = int(s["usable_capacity"])
                used = int(s["allocated_stripes"]) * int(s["block_size"])
                free = max(0, total - used)
                pct = (used / total * 100.0) if total else 0.0
                return (
                    f"OpenBeyondRAID v1 (OBR1) Pool Capacity:\n"
                    f"User Capacity Total = {total:,} B\n"
                    f"User Capacity Used  = {used:,} B ({pct:.2f}%)\n"
                    f"User Capacity Free  = {free:,} B\n"
                    f"Redundancy Mode     = {s['redundancy_name']}\n"
                    f"Allocated Stripes   = {s['allocated_stripes']} (block={s['block_size']} B)"
                )

        if verb == "partitions":
            with self._lock:
                if self.is_legacy_ro:
                    assert self.legacy_pack is not None
                    nbd_txt = f"tcp://127.0.0.1:{self.nbd_port}/drobo (READ-ONLY)" if self.nbd_port else "disabled"
                    luns_txt = ", ".join(f"LUN#{k}={v.size_bytes:,} B" for k, v in sorted(self.legacy_pack.luns.items()))
                    return (
                        f"Legacy BeyondRAID Virtual LUNs: {luns_txt or 'none'}\n"
                        f"Read-Only NBD Export          : {nbd_txt}\n"
                        f"Safety Gate                   : STRICTLY READ-ONLY (zero writes possible)"
                    )
                assert self.pool is not None
                s = self.pool.summary()
                nbd_txt = f"tcp://127.0.0.1:{self.nbd_port}/obr1" if self.nbd_port else "disabled (pass --nbd-port)"
                return (
                    f"OBR1 Virtual Block Device: {s['virtual_size']:,} B (block_size={s['block_size']} B)\n"
                    f"Read/Write NBD Export    : {nbd_txt}\n"
                    f"PMU Firmware (Tier 1 Sim): {self.pmu_version} (FCTL3 unlocks={self.pmu_fctl3_unlocks})"
                )

        if verb in ("scrub", "inject-bitrot", "add-bay", "pull-bay", "reinsert-bay", "rebuild", "rebalance", "relayout"):
            if self.is_legacy_ro:
                return (
                    f"BLOCKED (READ-ONLY SAFETY): '{verb}' is disabled in Legacy BeyondRAID Dead-Chassis Mode. "
                    "Original BeyondRAID disks are mounted strictly read-only to guarantee zero data modification."
                )
            assert self.pool is not None
            out = self._execute_obr1_playground_cmd(verb, parts[1:])
            self.push_status_update_to_all()
            return out

        if verb in ("i", "lkup", "inlabmode", "setwatermarks", "mmio", "showpmustate", "scrubzone"):
            if verb == "scrubzone":
                if self.is_legacy_ro:
                    return "BLOCKED (READ-ONLY SAFETY): scrubZone disabled in Legacy BeyondRAID RO mode."
                out = self._execute_obr1_playground_cmd("scrub", [])
                self.push_status_update_to_all()
                return f"ZoneManager::ScrubZone -> {out}"
            return self.vx_shell.execute(cmdline)

        if cmdline.lower().startswith("version"):
            mode_tag = "LEGACY-RO" if self.is_legacy_ro else "OBR1"
            return (
                f"OpenDrobo Virtual {self.profile['model']} ({mode_tag}, arch={self.profile.get('arch','ArmMarvell')}) "
                f"| PMU {self.pmu_version} | Serial {self.serial}\n"
                + self.vx_shell.execute("version")
            )

        return f"Unknown command: {cmdline!r} (type 'help' or VxWorks commands: i, lkup, InLabMode, setWatermarks, mmio, pmu)"

    def _execute_obr1_playground_cmd(self, verb: str, args: list[str]) -> str:
        assert self.pool is not None
        with self._lock:
            if verb == "scrub":
                rep = self.pool.scrub(repair=True)
                if rep["healed"] > 0:
                    self._last_bitrot_note = f"Healed {rep['healed']} bit-rotted chunk(s)!"
                return (
                    f"OBR1 Scrub Complete: stripes={rep['stripes_checked']} chunks={rep['chunks_checked']} "
                    f"bitrot={rep['bitrot_detected']} healed={rep['healed']} missing={rep['missing_cols']}"
                )

            if verb == "inject-bitrot":
                stripes = self.pool.state["stripes"]
                if not stripes:
                    return "No allocated stripes yet to inject bit-rot into."
                key = args[0] if (args and args[0] in stripes) else sorted(stripes.keys(), key=int)[0]
                cols = stripes[key]["cols"]
                target_col = next((c for c in cols if c["disk"] in self.pool.disks), None)
                if target_col is None:
                    return f"Stripe {key} has no present disk columns."
                disk = self.pool.disks[target_col["disk"]]
                raw = bytearray(disk.read_chunk(target_col["chunk"]))
                raw[0] ^= 0xFF
                disk._write_at(
                    DATA_ARENA_OFFSET + target_col["chunk"] * self.pool.block_size,
                    bytes(raw),
                    fsync=self.pool.fsync,
                )
                self._last_bitrot_note = f"Injected 1-byte bit-rot in stripe {key} on {disk.path.name} chunk {target_col['chunk']}"
                return f"Bit-rot injected: stripe={key} disk={disk.path.name} chunk={target_col['chunk']} (run 'scrub' to self-heal!)"

            if verb == "add-bay":
                if self.pool_dir is None:
                    return "Cannot add-bay: pool_dir unknown."
                size_mib = int(args[0]) if args and args[0].isdigit() else 4
                size_mib = max(1, min(64, size_mib))
                used_nums = set()
                for p in self.pool_dir.glob("bay*.img"):
                    m = re.match(r"bay(\d+)\.img$", p.name)
                    if m:
                        used_nums.add(int(m.group(1)))
                next_idx = 0
                while next_idx in used_nums:
                    next_idx += 1
                new_path = self.pool_dir / f"bay{next_idx}.img"
                with new_path.open("wb") as fh:
                    fh.truncate(size_mib * 1024 * 1024)
                du = self.pool.add_disk(new_path)
                return (
                    f"Added virtual bay {new_path.name} ({size_mib} MiB, uuid={du[:8]})! "
                    f"New usable capacity = {self.pool.usable_capacity_bytes():,} B"
                )

            if verb == "pull-bay":
                if not args or not args[0].isdigit():
                    return "Usage: pull-bay <slot_index>"
                slot = int(args[0])
                pg = self.get_playground_status()
                match = next((b for b in pg["bays"] if b["slot"] == slot and b["state"] == "mounted"), None)
                if match is None:
                    return f"Slot {slot} is not currently mounted."
                target_du = next((du for du in self.pool.disks if du.startswith(match["uuid"])), None)
                if target_du is None:
                    return f"Could not resolve disk UUID for slot {slot}."
                member = self.pool.disks.pop(target_du)
                self._pulled_bays[slot] = (target_du, member.path, member)
                return (
                    f"Pulled bay {slot} ({member.path.name}, uuid={target_du[:8]})! "
                    f"Pool is now {self.pool.summary()['redundancy_name']}. Run 'rebuild' or 'reinsert-bay {slot}'."
                )

            if verb == "reinsert-bay":
                if not args or not args[0].isdigit():
                    return "Usage: reinsert-bay <slot_index>"
                slot = int(args[0])
                if slot not in self._pulled_bays:
                    return f"Slot {slot} is not in pulled state."
                du, ppath, member = self._pulled_bays.pop(slot)
                self.pool.disks[du] = member
                return f"Reinserted bay {slot} ({ppath.name}, uuid={du[:8]})! Present bays={len(self.pool.disks)}."

            if verb == "rebuild":
                rep = self.pool.rebuild_degraded()
                return f"OBR1 Rebuild Complete: rebuilt={rep['rebuilt']} healthy={rep['healthy']}"

            if verb == "rebalance":
                rep = self.pool.rebalance()
                return f"OBR1 Rebalance Complete: moved={rep['moved']} stripe(s)"

            if verb == "relayout":
                if not args or args[0] not in ("1", "2"):
                    return "Usage: relayout <1|2>  (1=SDR, 2=DDR)"
                target = int(args[0])
                try:
                    rep = self.pool.relayout_redundancy(target)
                except Exception as exc:
                    return f"Relayout failed: {exc}"
                return (
                    f"OBR1 Live Relayout Complete: redundancy={rep['redundancy']} "
                    f"migrated={rep['migrated']} skipped={rep['skipped']}"
                )

            return f"Unhandled playground verb: {verb}"

    def _record_event(self, ev_type: str, msg: str) -> None:
        self.virtual_events.append({
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "type": ev_type,
            "msg": msg,
        })
        if len(self.virtual_events) > 200:
            self.virtual_events = self.virtual_events[-200:]

    def _build_shares_config_xml(self) -> str:
        users_xml = "".join(
            f"<User><Username>{html.escape(u)}</Username></User>"
            for u in self.virtual_users
        )
        shares_xml = "".join(
            "<Share>"
            f"<ShareName>{html.escape(str(s['name']))}</ShareName>"
            f"<ShareState>{int(s.get('state', 1))}</ShareState>"
            f"<TimeMachineEnabled>{int(s.get('tm_enabled', 0))}</TimeMachineEnabled>"
            f"<ShareMaxTMSizeGB>{int(s.get('tm_max_gb', 0))}</ShareMaxTMSizeGB>"
            "<ShareUsers/>"
            "</Share>"
            for s in self.virtual_shares
        )
        return (
            "<DRIShareConfig>"
            "<ConfigVersionBasis>1</ConfigVersionBasis>"
            f"<UserList>{users_xml}</UserList>"
            f"<Shares>{shares_xml}</Shares>"
            "</DRIShareConfig>"
        )

    def _build_network_config_xml(self, local_ip: str) -> str:
        return (
            "<DRINasNetworkConfig>"
            "<Version>20</Version>"
            "<MACAddress>02:0D:B0:50:00:01</MACAddress>"
            f"<NasName>{html.escape(self.name)}</NasName>"
            "<NasWorkgroup>WORKGROUP</NasWorkgroup>"
            "<NasMinimumProtocol/>"
            "<IPConfig><IPConfigType>0</IPConfigType>"
            f"<IP>{html.escape(local_ip)}</IP><Subnet>255.255.255.0</Subnet>"
            f"<Gateway>{html.escape(local_ip)}</Gateway><DNS1>127.0.0.1</DNS1><DNS2>8.8.4.4</DNS2></IPConfig>"
            "<JumboFramesConfig><Enabled>0</Enabled><MTUSize>1500</MTUSize></JumboFramesConfig>"
            "<PortSpeed>1000</PortSpeed><PortDuplex>Full</PortDuplex>"
            "</DRINasNetworkConfig>"
        )

    def _handle_tmcmd(self, payload: bytes, peer_ip: str = "127.0.0.1") -> bytes:
        text = payload.rstrip(b"\x00").decode("utf-8", "replace")
        m_id = re.search(r"<CmdID>\s*(\d+)\s*</CmdID>", text)
        cmd_id = int(m_id.group(1)) if m_id else 0
        local_ip = resolve_local_ip_for(peer_ip, fallback=self.host)
        if cmd_id not in (61, 77, 82):
            self._log(f"[TCP {self.cmd_port}] TMCmd CmdID={cmd_id} from {peer_ip}")

        if cmd_id == 0:  # eCmdSetAdmin
            if "<AdminEnabled>1</AdminEnabled>" in text:
                self.admin_enabled = True
            elif "<AdminEnabled>0</AdminEnabled>" in text:
                self.admin_enabled = False
            self._record_event("ADMIN", f"AdminEnabled={int(self.admin_enabled)}")
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id == 1:  # eCmdGetAdmin
            return self._wrap_tm_reply(
                cmd_id,
                f"<DRINasAdminConfig><Username>Admin</Username><AdminEnabled>{int(self.admin_enabled)}</AdminEnabled></DRINasAdminConfig>",
                raw_xml=True,
            )

        if cmd_id in (2, 60):  # eCmdCreateLUN / eCmdAddVolume
            if self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Strictly Read-Only Legacy BeyondRAID mode (writes blocked)")
            next_id = max((int(l["id"]) for l in self.virtual_luns), default=-1) + 1
            m_ln = re.search(r"<(?:LUNName|VolumeName|Name)>(.*?)</", text)
            lname = html.unescape(m_ln.group(1).strip()) if m_ln and m_ln.group(1).strip() else f"DroboLUN{next_id}"
            self.virtual_luns.append({"id": next_id, "name": lname, "size_tb": 64, "formatted": True})
            self._record_event("LUN", f"Created virtual LUN {next_id} ({lname})")
            self.push_status_update_to_all()
            return self._wrap_tm_reply(cmd_id, f"<LUNID>{next_id}</LUNID>", raw_xml=True)

        if cmd_id == 3:  # eCmdDeleteLUN
            if self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Strictly Read-Only Legacy BeyondRAID mode")
            m_lid = re.search(r"<LUNID>\s*(\d+)\s*</LUNID>", text)
            if m_lid:
                lid = int(m_lid.group(1))
                self.virtual_luns = [l for l in self.virtual_luns if int(l["id"]) != lid]
                self._record_event("LUN", f"Deleted virtual LUN {lid}")
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id == 4:  # eCmdRenameLUN
            if self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Strictly Read-Only Legacy BeyondRAID mode")
            m_lid = re.search(r"<LUNID>\s*(\d+)\s*</LUNID>", text)
            m_nm = re.search(r"<(?:New)?Name>(.*?)</", text)
            if m_lid and m_nm:
                lid = int(m_lid.group(1))
                for l in self.virtual_luns:
                    if int(l["id"]) == lid:
                        l["name"] = html.unescape(m_nm.group(1).strip())
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id == 5:  # eCmdGetNextUniqueLUNID
            next_id = max((int(l["id"]) for l in self.virtual_luns), default=-1) + 1
            return self._wrap_tm_reply(cmd_id, f"<LUNID>{next_id}</LUNID>", raw_xml=True)

        if cmd_id == 15:  # eCmdGetDiskPackId
            pack_id = self.pool.pool_uuid if self.pool is not None else (
                self.legacy_pack.diskpack_id if self.legacy_pack is not None else "00000000"
            )
            return self._wrap_tm_reply(cmd_id, f"<DiskPackID>{html.escape(str(pack_id))}</DiskPackID>", raw_xml=True)

        if cmd_id in (16, 73):  # eCmdRepair / eCmdForceRepair
            if self.is_legacy_ro or self.pool is None:
                return self._wrap_tm_reply(cmd_id, "ERROR: Repair disabled in strictly Read-Only Legacy BeyondRAID mode")
            stats = self.pool.scrub(repair=True)
            self._record_event("REPAIR", f"Scrub/Repair complete: {stats}")
            return self._wrap_tm_reply(cmd_id, f"Virtual Repair/Scrub OK: {stats}")

        if cmd_id in (18, 19):  # eCmdSendTestEmail / eCmdSendDashboardTestEmail
            self._record_event("EMAIL", "Offline test email acknowledged (zero cloud phone-home)")
            return self._wrap_tm_reply(cmd_id, "Test email simulated locally (OpenDrobo zero phone-home)")

        if cmd_id == 61:  # GetSysInfo
            uptime = int(time.monotonic() - self.started_at)
            inner = f'<?xml version="1.0" encoding="UTF-8"?><SysInfo><UpTime>{uptime}</UpTime><Temperature>36</Temperature></SysInfo>'
            return self._wrap_tm_reply(cmd_id, inner)

        if cmd_id == 62:  # eCmdGetPerformance
            return self._wrap_tm_reply(
                cmd_id,
                "<Performance><ReadIOPS>420</ReadIOPS><WriteIOPS>210</WriteIOPS><ReadMBps>114</ReadMBps><WriteMBps>98</WriteMBps></Performance>",
                raw_xml=True,
            )

        if cmd_id == 63:  # eCmdGetFanInfo
            return self._wrap_tm_reply(
                cmd_id,
                "<FanInfo><Fan><ID>0</ID><Status>OK</Status><RPM>1450</RPM><PWM>35</PWM></Fan></FanInfo>",
                raw_xml=True,
            )

        if cmd_id == 64:  # eCmdGetPowerInfo
            return self._wrap_tm_reply(
                cmd_id,
                "<PowerInfo><ACmV>12145</ACmV><Status>Normal</Status><Watts>24</Watts></PowerInfo>",
                raw_xml=True,
            )

        if cmd_id in (65, 66):  # eCmdGetControllerCard / eCmdGetExpanderCard
            tag = "ControllerCard" if cmd_id == 65 else "ExpanderCard"
            return self._wrap_tm_reply(
                cmd_id,
                f"<{tag}><Status>OK</Status><Arch>{html.escape(self.profile['arch'])}</Arch><PMU>{html.escape(self.pmu_version)}</PMU></{tag}>",
                raw_xml=True,
            )

        if cmd_id == 67:  # eCmdCacheBattery
            return self._wrap_tm_reply(
                cmd_id,
                f"<CacheBattery><Status>Good</Status><VoltageMV>4120</VoltageMV><ChargePercent>100</ChargePercent><PMU>{html.escape(self.pmu_version)}</PMU><FCTL3Unlocks>{self.pmu_fctl3_unlocks}</FCTL3Unlocks></CacheBattery>",
                raw_xml=True,
            )

        if cmd_id == 30:  # GetConfig (dispatches Network / Admin / Shares / General / Email / DroboApps / Domain)
            if "<Shares" in text or ">Shares<" in text:
                return self._wrap_tm_reply(cmd_id, self._build_shares_config_xml(), raw_xml=True)
            if "<Admin" in text or ">Admin<" in text:
                return self._wrap_tm_reply(
                    cmd_id,
                    f"<DRINasAdminConfig><Username>Admin</Username><AdminEnabled>{int(self.admin_enabled)}</AdminEnabled></DRINasAdminConfig>",
                    raw_xml=True,
                )
            if "<General" in text or ">General<" in text:
                return self._wrap_tm_reply(
                    cmd_id,
                    f"<DRINASConfig><General><FeatureStates>6</FeatureStates><SpindownDelay>{self.spindown_delay}</SpindownDelay><Dim>{self.dim_level}</Dim></General></DRINASConfig>",
                    raw_xml=True,
                )
            if "<Email" in text or "<Alert" in text:
                return self._wrap_tm_reply(
                    cmd_id,
                    f"<DRINasEmailAlertConfig><Enabled>{int(self.email_alerts_enabled)}</Enabled></DRINasEmailAlertConfig>",
                    raw_xml=True,
                )
            if "<DroboApps" in text:
                return self._wrap_tm_reply(
                    cmd_id,
                    "<DRINasDroboAppsConfig><Enabled>1</Enabled></DRINasDroboAppsConfig>",
                    raw_xml=True,
                )
            if "<Domain" in text:
                return self._wrap_tm_reply(
                    cmd_id,
                    "<DRINasDomainConfig><DomainEnabled>0</DomainEnabled></DRINasDomainConfig>",
                    raw_xml=True,
                )
            return self._wrap_tm_reply(cmd_id, self._build_network_config_xml(local_ip), raw_xml=True)

        if cmd_id == 29:  # eCmdUploadDiags (verified from DDService64d __ZL10TMCmdNames!)
            diag_xml = (
                "<Diagnostics>"
                f"<Model>{html.escape(self.profile['model'])}</Model>"
                f"<Serial>{html.escape(self.serial)}</Serial>"
                f"<PMU>{html.escape(self.pmu_version)}</PMU>"
                f"<Events>{len(self.virtual_events)}</Events>"
                "</Diagnostics>"
            )
            self._record_event("DIAGS", f"Diagnostic bundle requested by {peer_ip}")
            return self._wrap_tm_reply(cmd_id, diag_xml, raw_xml=True)

        if cmd_id == 31:  # eCmdSetConfig (verified from DDService64d __ZL10TMCmdNames!)
            m_name = re.search(r"<NasName>(.*?)</NasName>", text)
            if m_name and m_name.group(1).strip():
                self.name = html.unescape(m_name.group(1).strip())
            m_dim = re.search(r"<Dim>(\d+)</Dim>", text)
            if m_dim:
                self.dim_level = int(m_dim.group(1))
            m_spin = re.search(r"<SpindownDelay>(\d+)</SpindownDelay>", text)
            if m_spin:
                self.spindown_delay = int(m_spin.group(1))
            if "<DRINasEmailAlertConfig>" in text:
                m_em = re.search(r"<Enabled>(\d+)</Enabled>", text)
                if m_em:
                    self.email_alerts_enabled = (m_em.group(1) == "1")
            if "<Shares>" in text and "<ShareName>" in text:
                parsed_shares = []
                for sm in re.finditer(r"<Share>(.*?)</Share>", text, re.DOTALL):
                    body = sm.group(1)
                    sn = re.search(r"<ShareName>(.*?)</ShareName>", body)
                    if sn and sn.group(1).strip():
                        tm = re.search(r"<TimeMachineEnabled>(\d+)</TimeMachineEnabled>", body)
                        tmgb = re.search(r"<ShareMaxTMSizeGB>(\d+)</ShareMaxTMSizeGB>", body)
                        parsed_shares.append({
                            "name": html.unescape(sn.group(1).strip()),
                            "state": 1,
                            "tm_enabled": int(tm.group(1)) if tm else 0,
                            "tm_max_gb": int(tmgb.group(1)) if tmgb else 0,
                        })
                if parsed_shares:
                    self.virtual_shares = parsed_shares
            self._record_event("CONFIG", f"Configuration updated by {peer_ip}")
            self.push_status_update_to_all()
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id in (33, 34):  # eCmdFormatDevice / eCmdFormatLUN
            if self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Format strictly blocked in Read-Only Legacy BeyondRAID mode")
            self._record_event("FORMAT", f"Virtual format requested by {peer_ip} (safe virtual ack)")
            return self._wrap_tm_reply(cmd_id, "Virtual Format OK")

        if cmd_id == 35:  # eCmdGetDroboSyncSettings (DroboDR)
            dr = self.virtual_drobodr
            return self._wrap_tm_reply(
                cmd_id,
                f"<DroboSyncSettings><Enabled>{int(dr['enabled'])}</Enabled><Role>{html.escape(dr['role'])}</Role>"
                f"<TargetHost>{html.escape(dr['target_host'])}</TargetHost><ScheduleHours>{int(dr['schedule_hours'])}</ScheduleHours>"
                f"<LastSync>{html.escape(dr['last_sync'])}</LastSync></DroboSyncSettings>",
                raw_xml=True,
            )

        if cmd_id == 36:  # eCmdSetDroboSyncSettings (DroboDR)
            m_en = re.search(r"<Enabled>(\d+)</Enabled>", text)
            if m_en:
                self.virtual_drobodr["enabled"] = (m_en.group(1) == "1")
            m_role = re.search(r"<Role>(.*?)</Role>", text)
            if m_role:
                self.virtual_drobodr["role"] = html.unescape(m_role.group(1).strip())
            m_tgt = re.search(r"<TargetHost>(.*?)</TargetHost>", text)
            if m_tgt:
                self.virtual_drobodr["target_host"] = html.unescape(m_tgt.group(1).strip())
            m_hr = re.search(r"<ScheduleHours>(\d+)</ScheduleHours>", text)
            if m_hr:
                self.virtual_drobodr["schedule_hours"] = int(m_hr.group(1))
            self._record_event("DROBODR", f"Updated DroboDR settings: enabled={self.virtual_drobodr['enabled']} role={self.virtual_drobodr['role']}")
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id in (37, 38, 39):  # eCmdGetDroboSyncSummaryLog / DetailedLog / Log
            entries = "".join(
                f"<DRIReplicationLogEntry><DRIReplicationLogEntryTime>{time.strftime('%Y-%m-%d %H:%M:%S')}</DRIReplicationLogEntryTime>"
                f"<DRIReplicationLogEntryResult>OK</DRIReplicationLogEntryResult>"
                f"<DRIReplicationLogEntryExtraInfo>{html.escape(line)}</DRIReplicationLogEntryExtraInfo></DRIReplicationLogEntry>"
                for line in self.virtual_drobodr["logs"][-20:]
            )
            return self._wrap_tm_reply(cmd_id, f"<DRIReplicationLog><DRIReplicationLogEntries>{entries}</DRIReplicationLogEntries></DRIReplicationLog>", raw_xml=True)

        if cmd_id == 40:  # eCmdSyncNow (DroboDR)
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            self.virtual_drobodr["sync_running"] = False
            self.virtual_drobodr["last_sync"] = ts
            self.virtual_drobodr["logs"].append(f"[{ts}] Virtual DroboDR incremental sync completed (0 errors).")
            self._record_event("DROBODR", "Manual DroboDR SyncNow completed")
            return self._wrap_tm_reply(cmd_id, "DroboDR SyncNow OK")

        if cmd_id == 41:  # eCmdStopSync (DroboDR)
            self.virtual_drobodr["sync_running"] = False
            self._record_event("DROBODR", "DroboDR sync stopped")
            return self._wrap_tm_reply(cmd_id, "DroboDR StopSync OK")

        if cmd_id == 25:  # Rename
            m_nm = re.search(r"<(?:New)?Name>(.*?)</(?:New)?Name>", text)
            if m_nm and m_nm.group(1).strip():
                self.name = html.unescape(m_nm.group(1).strip())
                self._record_event("RENAME", f"Renamed virtual Drobo to {self.name}")
                self.push_status_update_to_all()
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id in (21, 22, 23, 24):  # Restart / Standby / Shutdown / Reset (exact __ZL10TMCmdNames!)
            names = {21: "Restart", 22: "Standby", 23: "Shutdown", 24: "Reset"}
            action = names[cmd_id]
            if cmd_id == 24 and self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Factory Reset strictly blocked in Read-Only Legacy BeyondRAID mode")
            if cmd_id == 22:
                self.standby_mode = not self.standby_mode
                self.power_led = "amber" if self.standby_mode else "green"
            self._record_event("POWER", f"Virtual {action} acknowledged from {peer_ip}")
            self._log(f"[DASHBOARD] Virtual {action} requested by {peer_ip} (acknowledged safely)")
            self.push_status_update_to_all()
            return self._wrap_tm_reply(cmd_id, f"Virtual {action} OK")

        if cmd_id in (27, 28):  # eCmdInstallFirmware / eCmdRevertFirmware
            action = "InstallFirmware" if cmd_id == 27 else "RevertFirmware"
            self._record_event("FIRMWARE", f"Virtual {action} acknowledged (use emulation/firmware_verifier.py for 4-tier verification)")
            return self._wrap_tm_reply(cmd_id, f"Virtual {action} OK (4-Tier Verifier Ready)")

        if cmd_id == 48:  # eCmdGetUpdate
            self.push_status_update_to_all()
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id == 49:  # eCmdInsertDrive (virtual bay reinsert!)
            if self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Read-Only Legacy BeyondRAID mode")
            m_s = re.search(r"<Slot>\s*(\d+)\s*</Slot>", text)
            slot = int(m_s.group(1)) if m_s else (next(iter(self._pulled_bays.keys()), 0))
            res = self.playground_action("reinsert_bay", slot=slot)
            self._record_event("DISK", f"Inserted virtual bay {slot}: {res.get('message', 'OK')}")
            return self._wrap_tm_reply(cmd_id, str(res.get("message", "OK")))

        if cmd_id == 50:  # eCmdRemoveDrive (virtual bay pull!)
            if self.is_legacy_ro:
                return self._wrap_tm_reply(cmd_id, "ERROR: Read-Only Legacy BeyondRAID mode")
            m_s = re.search(r"<Slot>\s*(\d+)\s*</Slot>", text)
            slot = int(m_s.group(1)) if m_s else 0
            res = self.playground_action("pull_bay", slot=slot)
            self._record_event("DISK", f"Removed virtual bay {slot}: {res.get('message', 'OK')}")
            return self._wrap_tm_reply(cmd_id, str(res.get("message", "OK")))

        if cmd_id == 77:  # eCmdGetDroboAppsStatus -> returns DroboApps AND triggers fresh TCP 5000 ESATMUpdate push!
            self.push_status_update_to_all()
            self.virtual_droboapps["MSP430F2252-PMU-Sim"]["version"] = self.pmu_version
            apps_xml = "<DroboApps>" + "".join(
                f"<App><Name>{html.escape(name)}</Name><Version>{html.escape(str(info['version']))}</Version>"
                f"<Description>{html.escape(str(info['description']))}</Description>"
                f"<Stopped>{int(info['stopped'])}</Stopped></App>"
                for name, info in self.virtual_droboapps.items()
            ) + "</DroboApps>"
            return self._wrap_tm_reply(cmd_id, apps_xml, raw_xml=True)

        if cmd_id == 78:  # eCmdDroboAppsAction (start / stop / install / uninstall)
            m_app = re.search(r"<(?:AppName|Name)>(.*?)</", text)
            m_act = re.search(r"<Action>(.*?)</Action>", text)
            app_name = html.unescape(m_app.group(1).strip()) if m_app else ""
            act = (m_act.group(1).strip().lower() if m_act else "start")
            if app_name:
                if act == "stop" and app_name in self.virtual_droboapps:
                    self.virtual_droboapps[app_name]["stopped"] = 1
                elif act == "start" and app_name in self.virtual_droboapps:
                    self.virtual_droboapps[app_name]["stopped"] = 0
                elif act == "install":
                    self.virtual_droboapps[app_name] = {"version": "1.0", "description": "Virtual DroboApp", "stopped": 0}
                elif act == "uninstall":
                    self.virtual_droboapps.pop(app_name, None)
                self._record_event("DROBOAPPS", f"DroboApp {app_name}: {act}")
            return self._wrap_tm_reply(cmd_id, f"DroboApp {app_name} {act} OK")

        if cmd_id == 79:  # eCmdAuthenticateUser
            return self._wrap_tm_reply(cmd_id, "<Authenticated>1</Authenticated>", raw_xml=True)

        if cmd_id == 80:  # GetAdminConfig
            return self._wrap_tm_reply(
                cmd_id,
                f"<DRINasAdminConfig><Username>Admin</Username><AdminEnabled>{int(self.admin_enabled)}</AdminEnabled></DRINasAdminConfig>",
                raw_xml=True,
            )

        if cmd_id == 81:  # GetSharesConfig
            return self._wrap_tm_reply(cmd_id, self._build_shares_config_xml(), raw_xml=True)

        if cmd_id == 90:  # eCmdGetUserGroupList
            users_xml = "".join(f"<User><Username>{html.escape(u)}</Username></User>" for u in self.virtual_users)
            return self._wrap_tm_reply(cmd_id, f"<DRIUserGroupList>{users_xml}</DRIUserGroupList>", raw_xml=True)

        if cmd_id == 92:  # eCmdUpdateUserGroupList
            found_users = [html.unescape(m.group(1).strip()) for m in re.finditer(r"<Username>(.*?)</Username>", text) if m.group(1).strip()]
            if found_users:
                self.virtual_users = found_users
                self._record_event("USERS", f"Updated virtual user list ({len(self.virtual_users)} users)")
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id == 9:  # GetDimming
            return self._wrap_tm_reply(cmd_id, f"<DimLevel>{self.dim_level}</DimLevel>", raw_xml=True)

        if cmd_id == 32:  # GetFirmwareInfo
            fw_xml = (
                "<FirmwareInfo>"
                f"<mVersion>{html.escape(self.profile['fw_base'])}</mVersion>"
                f"<MjVer>{self.profile['mj_ver']}</MjVer>"
                f"<MnVer>{self.profile['mn_ver']}</MnVer>"
                f"<BldNo>{self.profile['bld_no']}</BldNo>"
                "</FirmwareInfo>"
            )
            return self._wrap_tm_reply(cmd_id, fw_xml, raw_xml=True)

        if cmd_id == 69:  # GetOSInfo
            return self._wrap_tm_reply(cmd_id, "<OSInfo>OpenDrobo Virtual Appliance (Linux/OBR1)</OSInfo>")

        if cmd_id == 26:  # Identify / Blink Lights
            self.blink_until = time.monotonic() + 10.0
            self._record_event("LED", f"Blink Identify triggered by {peer_ip} (10s)")
            self._log(f"[DASHBOARD] Blink Identify triggered by {peer_ip} (10s)!")
            return self._wrap_tm_reply(cmd_id, "Virtual Drobo Identify Blink OK")

        if cmd_id == 8:  # Set Dimming
            m_d = re.search(r"<Dim(?:Level)?>\s*(\d+)\s*</Dim", text)
            if m_d:
                self.dim_level = int(m_d.group(1))
            self._record_event("LED", f"Dim level set to {self.dim_level}")
            self._log(f"[DASHBOARD] Dim level set to {self.dim_level} by {peer_ip}")
            return self._wrap_tm_reply(cmd_id, f"Dim={self.dim_level}")

        if cmd_id == 76:  # Night mode
            self.night_mode = not self.night_mode
            self._record_event("LED", f"Night Mode -> {self.night_mode}")
            self._log(f"[DASHBOARD] Night Mode -> {self.night_mode} by {peer_ip}")
            return self._wrap_tm_reply(cmd_id, f"NightMode={int(self.night_mode)}")

        if cmd_id == 82:  # SetTime
            return self._wrap_tm_reply(cmd_id, "Time synced")

        if cmd_id in (83, 91):  # EventLogs / UserEventLogs
            ev_xml = "".join(
                f"<Event><Time>{html.escape(e['time'])}</Time><Type>{html.escape(e['type'])}</Type>"
                f"<Message>{html.escape(e['msg'])}</Message></Event>"
                for e in self.virtual_events[-50:]
            )
            return self._wrap_tm_reply(cmd_id, f"<EventLogs>{ev_xml}</EventLogs>", raw_xml=True)

        if cmd_id == 99:  # eCmdPostUserEvent
            m_ev = re.search(r"<(?:Event|Message)>(.*?)</", text)
            msg = html.unescape(m_ev.group(1).strip()) if m_ev else "UserEvent"
            self._record_event("USER", msg)
            return self._wrap_tm_reply(cmd_id, "OK")

        if cmd_id == 51:  # RunESACommand
            if self.firmware_tier == "stock":
                return self._wrap_tm_reply(cmd_id, "ERROR: CmdID 51 RunESACommand disabled on Stock Official Firmware")
            m_cmd = re.search(r"<ESACommand>(.*?)</ESACommand>", text, re.DOTALL)
            esa_cmd = html.unescape(m_cmd.group(1)).strip() if m_cmd else ""
            out = self.execute_console_command(esa_cmd)
            return self._wrap_tm_reply(cmd_id, out)

        return self._wrap_tm_reply(cmd_id, "OK")

    # --- Socket accept & Official Drobo Dashboard discovery loops ---

    def _accept_notify_loop(self) -> None:
        while not self._stop_event.is_set():
            srv = self._notify_sock
            if srv is None:
                break
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_notify_client, args=(conn, addr), daemon=True)
            t.start()

    def _handle_notify_client(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        with self._lock:
            self._client_socks.add(conn)
            self._notify_clients.add(conn)
            self.connected_dashboards = len(self._notify_clients)
        self._log(f"[TCP {self.notify_port}] Dashboard notify connected from {addr[0]}:{addr[1]}")
        try:
            conn.settimeout(0.5)
            if self.model_key == "droboshare":
                conn.sendall(_pack_frame(MAGIC_CMD, 0x01, self._build_droboshare_esainfo()))
            else:
                conn.sendall(_pack_frame(MAGIC_NOTIFY, 0x01, self._build_esaupdate_xml()))
            last_push = time.monotonic()
            while not self._stop_event.is_set():
                if time.monotonic() - last_push >= 5.0:
                    if self.model_key == "droboshare":
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x01, self._build_droboshare_esainfo()))
                    else:
                        conn.sendall(_pack_frame(MAGIC_NOTIFY, 0x01, self._build_esaupdate_xml()))
                    last_push = time.monotonic()
                try:
                    data = conn.recv(64)
                    if not data:
                        break
                except socket.timeout:
                    continue
                except OSError:
                    break
        except OSError:
            pass
        finally:
            with self._lock:
                self._client_socks.discard(conn)
                self._notify_clients.discard(conn)
                self.connected_dashboards = len(self._notify_clients)
            try:
                conn.close()
            except OSError:
                pass

    def _accept_cmd_loop(self) -> None:
        while not self._stop_event.is_set():
            srv = self._cmd_sock
            if srv is None:
                break
            try:
                conn, addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_cmd_client, args=(conn, addr), daemon=True)
            t.start()

    def _handle_cmd_client(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        with self._lock:
            self._client_socks.add(conn)
        self._log(f"[TCP {self.cmd_port}] Command session opened by {addr[0]}:{addr[1]}")
        try:
            conn.settimeout(5.0)
            while not self._stop_event.is_set():
                fr = _read_frame(conn)
                if fr is None:
                    break
                _magic, cmd, _sub, body = fr
                if cmd == 0x07:  # Login
                    if self.model_key == "droboshare":
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x87, b"", sub=0x00))
                    else:
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x87, b"\x00\x00\x00\x00"))
                elif cmd == 0x04 and self.model_key == "droboshare" and body:  # DroboShare sledd binary cmd
                    scmd = body[0]
                    local_ip = resolve_local_ip_for(addr[0], fallback=self.host)
                    if scmd in (0x08, 0x0B):  # CMD_GET_CONFIG (0x08) / CMD_GET_CONFIG_V2 (0x0B)
                        ip_oct = [int(x) for x in local_ip.split(".")][:4]
                        cfg = (
                            struct.pack(">IBB4B4B4B", 0, 2, 0, *ip_oct, 255, 255, 255, 0, ip_oct[0], ip_oct[1], ip_oct[2], 1)
                            + b"\x00" + self.name.encode("ascii", "ignore")[:32] + b"\x00WORKGROUP\x00"
                        )
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x83, cfg, sub=0x00))
                    elif scmd == 0x11 and len(body) >= 7:  # CMD_SET_TIME
                        ts, _tz = struct.unpack(">IH", body[1:7])
                        self._log(f"[DROBOSHARE] SetTime ts={ts} from {addr[0]}")
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x83, b"", sub=0x00))
                    elif scmd == 0x02 and len(body) >= 9:  # CMD_UPDATE_SLEDWARE (safe in-memory .tds dry-run!)
                        fsize = struct.unpack(">Q", body[1:9])[0]
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x84, b"", sub=0x01))
                        xfer = _read_frame(conn)
                        if xfer is None or len(xfer[3]) != fsize:
                            conn.sendall(_pack_frame(MAGIC_CMD, 0x83, b"", sub=0x04))
                        else:
                            ok_tds = xfer[3][:4] == b"DSIH"
                            self._log(f"[DROBOSHARE] Virtual .tds OTA dry-run received ({fsize:,} B, DSIH={ok_tds}) — NO disk written")
                            conn.sendall(_pack_frame(MAGIC_CMD, 0x83, b"", sub=0x00 if ok_tds else 0x04))
                    else:
                        conn.sendall(_pack_frame(MAGIC_CMD, 0x84, b"", sub=0x04))
                elif cmd == 0x09:  # Keepalive
                    conn.sendall(_pack_frame(MAGIC_CMD, 0x89, b""))
                elif cmd == 0x0A:  # TMCmd
                    reply = self._handle_tmcmd(body, peer_ip=addr[0])
                    conn.sendall(_pack_frame(MAGIC_CMD, 0x8A, reply))
                else:
                    conn.sendall(_pack_frame(MAGIC_CMD, cmd | 0x80, b""))
        except OSError:
            pass
        finally:
            with self._lock:
                self._client_socks.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _send_drinasd_tcp_callback(self, client_ip: str, cb_port: int) -> None:
        """Execute `SledDiscoveryAgent` TCP callback to Official Drobo Dashboard (`DDService.exe`)."""
        local_ip = resolve_local_ip_for(client_ip, fallback=self.host)
        pkt = build_drinasd_announce_packet(self.serial, local_ip, self.notify_port, self.cmd_port)
        try:
            with socket.create_connection((client_ip, cb_port), timeout=2.0) as cb_sock:
                cb_sock.sendall(pkt)
            with self._lock:
                self.discovery_callbacks_sent += 1
            self._log(
                f"[DISCOVERY] Sent 294B DRINASD\\0 TCP callback -> {client_ip}:{cb_port} "
                f"(advertising {local_ip}:{self.notify_port}/{self.cmd_port})"
            )
        except OSError:
            # Non-Dashboard scanners (like drobo_vitals.py / OpenDrobo Web) pass dummy port 0xC000
            # and connect directly to TCP 5000/5001 without listening on cb_port — that's completely normal!
            pass

    def _udp_discovery_loop(self) -> None:
        while not self._stop_event.is_set():
            udp = self._udp_sock
            if udp is None:
                break
            try:
                data, addr = udp.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if len(data) >= 14 and data.startswith(MAGIC_CMD):
                cb_port = struct.unpack_from(">H", data, 12)[0]
                if cb_port > 0:
                    threading.Thread(
                        target=self._send_drinasd_tcp_callback,
                        args=(addr[0], cb_port),
                        daemon=True,
                    ).start()


def _parse_bay_sizes(raw: str) -> tuple[int, ...]:
    try:
        return parse_bay_sizes_spec(raw)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _parse_redundancy(raw: str) -> int:
    s = str(raw).strip().lower()
    if s in ("1", "sdr", "single"):
        return 1
    if s in ("2", "ddr", "dual"):
        return 2
    raise argparse.ArgumentTypeError(f"Redundancy must be 1/sdr or 2/ddr (got {raw!r})")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="OpenDrobo Virtual Drobo Emulator — All 21 Models, 14 Scenario Presets, JSON Configs, Official Dashboard 3.5.0 & OpenDrobo Compatible"
    )
    ap.add_argument("--list-models", action="store_true", help="List all 21 supported Drobo hardware profiles and exit")
    ap.add_argument("--list-presets", action="store_true", help="List all 14 turnkey scenario presets and exit")
    ap.add_argument("--preset", choices=tuple(SCENARIO_PRESETS.keys()), default=None, help="Apply a turnkey scenario preset (overridable by individual flags)")
    ap.add_argument("--config", type=Path, default=None, help="Load emulator settings from a JSON config file")
    ap.add_argument("--save-config", type=Path, default=None, help="Write the resolved emulator settings to a JSON config file")
    mode_grp = ap.add_mutually_exclusive_group()
    mode_grp.add_argument(
        "--legacy-auto",
        action="store_true",
        help="Auto-detect plugged-in physical Legacy BeyondRAID disks strictly READ-ONLY (dead-chassis mode!)",
    )
    mode_grp.add_argument(
        "--legacy-disks",
        nargs="+",
        metavar="DISK",
        help="Open explicit Legacy BeyondRAID .img clones or raw disk paths strictly READ-ONLY",
    )
    ap.add_argument(
        "--model",
        choices=tuple(MODEL_PROFILES.keys()),
        default=None,
        help=f"Emulated Drobo model profile (ALL {len(MODEL_PROFILES)} Drobo models supported; default: 5n)",
    )
    ap.add_argument(
        "--firmware-tier",
        choices=FIRMWARE_TIERS,
        default=None,
        help="Simulated firmware tier: virtual (default), extras, supercompatible, immortal, or stock (locks CmdID 51!)",
    )
    ap.add_argument("--webdav-port", type=int, default=None, help="Optional Virtual File Share HTTP/WebDAV port (e.g. 8089)")
    ap.add_argument("--iscsi-port", type=int, default=None, help="Optional RFC 3720 iSCSI Target TCP port (e.g. 3260 for B810i/B800i/B1200i/Pro)")
    ap.add_argument("--with-web-dashboard", action="store_true", help="Also auto-host OpenDrobo Web Dashboard on http://127.0.0.1:8085")
    ap.add_argument("--dir", type=Path, default=None, help="OBR1 pool directory (default: virtual_drobo_pool)")
    ap.add_argument("--bay-sizes", type=_parse_bay_sizes, default=None, help="Initial OBR1 bay sizes in MiB (e.g. 2,3,4,6 or 8x4 or 4x2,4x4)")
    ap.add_argument("--redundancy", type=_parse_redundancy, default=None, help="Initial OBR1 redundancy: 1/sdr or 2/ddr")
    ap.add_argument("--host", default=None, help="Bind address (default: 0.0.0.0 for Official Drobo Dashboard LAN discovery)")
    ap.add_argument("--notify-port", type=int, default=None, help="Drobo notify TCP port (default: 5000)")
    ap.add_argument("--cmd-port", type=int, default=None, help="Drobo TMCmd TCP port (default: 5001)")
    ap.add_argument("--discovery-port", type=int, default=None, help="UDP discovery port (-1 to disable, default: 5002)")
    ap.add_argument("--nbd-port", type=int, default=None, help="Optional NBD port (R/W for OBR1; STRICTLY RO for Legacy)")
    ap.add_argument("--name", default=None, help="Virtual Drobo display name")
    ap.add_argument("--serial", default=None, help="Virtual Drobo serial / ESAID")
    ap.add_argument("--no-pmu-sim", action="store_true", help="Skip booting the Tier 1 MSP430 PMU emulator")
    args = ap.parse_args(argv)

    if args.list_models:
        print(f"Supported OpenDrobo Virtual Models ({len(MODEL_PROFILES)} total):")
        for key, prof in MODEL_PROFILES.items():
            lan = "Official LAN" if prof.get("official_lan") else "WebDash/SCSI/iSCSI"
            print(f"  {key:11s} | {prof['model']:14s} | hex={prof['hex_id']} | bays={prof['slot_count']:2d} | {lan:18s} | PMU={prof['pmu_chip']}")
        return 0

    if args.list_presets:
        print(f"Turnkey OpenDrobo Emulator Presets ({len(SCENARIO_PRESETS)} total):")
        for key, pre in SCENARIO_PRESETS.items():
            bs = ",".join(str(x) for x in pre["bay_sizes"])
            red = "DDR" if pre["redundancy"] == 2 else "SDR"
            print(f"  {key:18s} | model={pre['model']:10s} | bays=[{bs}] {red} | fw={pre['firmware_tier']:15s} | {pre['title']}")
        return 0

    # Resolve merged configuration: defaults < preset < --config JSON < explicit CLI flags
    cfg: dict[str, Any] = {
        "model": "5n",
        "bay_sizes": [2, 3, 4, 6],
        "redundancy": 1,
        "firmware_tier": "virtual",
        "dir": "virtual_drobo_pool",
        "host": "0.0.0.0",
        "notify_port": 5000,
        "cmd_port": 5001,
        "discovery_port": 5002,
        "nbd_port": None,
        "webdav_port": None,
        "iscsi_port": None,
        "name": None,
        "serial": None,
        "pmu_sim": True,
    }
    if args.preset:
        pre = SCENARIO_PRESETS[args.preset]
        cfg.update({k: list(v) if isinstance(v, tuple) else v for k, v in pre.items() if k != "title"})
        cfg["dir"] = f"virtual_drobo_{args.preset}"
    if args.config:
        cfg.update(load_emulator_config(args.config))

    if args.model is not None:
        cfg["model"] = args.model
    if args.firmware_tier is not None:
        cfg["firmware_tier"] = args.firmware_tier
    if args.bay_sizes is not None:
        cfg["bay_sizes"] = list(args.bay_sizes)
    if args.redundancy is not None:
        cfg["redundancy"] = args.redundancy
    if args.dir is not None:
        cfg["dir"] = str(args.dir)
    if args.host is not None:
        cfg["host"] = args.host
    if args.notify_port is not None:
        cfg["notify_port"] = args.notify_port
    if args.cmd_port is not None:
        cfg["cmd_port"] = args.cmd_port
    if args.discovery_port is not None:
        cfg["discovery_port"] = args.discovery_port
    if args.nbd_port is not None:
        cfg["nbd_port"] = args.nbd_port
    if args.webdav_port is not None:
        cfg["webdav_port"] = args.webdav_port
    if args.iscsi_port is not None:
        cfg["iscsi_port"] = args.iscsi_port
    if args.name is not None:
        cfg["name"] = args.name
    if args.serial is not None:
        cfg["serial"] = args.serial
    if args.no_pmu_sim:
        cfg["pmu_sim"] = False

    if args.save_config is not None:
        save_emulator_config(args.save_config, cfg)
        print(f"Saved emulator configuration -> {args.save_config}")

    pool_dir_path = Path(str(cfg["dir"]))
    pool: OpenBeyondRaidPool | None = None
    legacy_pack: BeyondRaidPack | None = None

    if args.legacy_auto or args.legacy_disks:
        if args.legacy_auto:
            report = scan_live_beyondraid_disks()
            print(format_live_scan_report(report))
            if not report.packs:
                print("\nERROR: No plugged-in BeyondRAID physical disks found.")
                print("Tip: Run as Administrator (Windows) / sudo (Linux/macOS), or pass --legacy-disks <img...>")
                return 2
            disk_paths = report.packs[0].all_disk_paths
        else:
            disk_paths = list(args.legacy_disks)
        legacy_pack = BeyondRaidPack(disk_paths)
    else:
        pool, _paths = prepare_virtual_pool(
            pool_dir_path,
            bay_sizes_mib=tuple(int(x) for x in cfg["bay_sizes"]),
            redundancy=int(cfg["redundancy"]),
        )

    web_srv = None
    if args.with_web_dashboard:
        for p in (_REPO_ROOT / "dashboard" / "web", _REPO_ROOT / "tools", _REPO_ROOT / "tools" / "drobo5n-leds", _REPO_ROOT / "dashboard" / "reference" / "tsak"):
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
        try:
            import opendrobo_web as _web  # noqa: E402
            web_srv = _web.create_server(bind="127.0.0.1", port=8085)
            threading.Thread(target=web_srv.serve_forever, daemon=True).start()
            print(f"  Web Dashboard     : http://127.0.0.1:{web_srv.server_address[1]} (enter 127.0.0.1 -> Connect)")
        except OSError:
            print("  Web Dashboard     : http://127.0.0.1:8085 (already running)")

    try:
        with VirtualDroboServer(
            pool=pool,
            legacy_pack=legacy_pack,
            pool_dir=pool_dir_path if pool is not None else None,
            model_key=str(cfg["model"]),
            host=str(cfg["host"]),
            notify_port=int(cfg["notify_port"]),
            cmd_port=int(cfg["cmd_port"]),
            discovery_port=int(cfg["discovery_port"]),
            nbd_port=cfg["nbd_port"],
            webdav_port=cfg["webdav_port"],
            iscsi_port=cfg["iscsi_port"],
            name=cfg["name"],
            serial=cfg["serial"],
            firmware_tier=str(cfg["firmware_tier"]),
            enable_pmu_sim=bool(cfg["pmu_sim"]),
            log_cb=print,
        ) as srv:
            print("==================================================================")
            if srv.is_legacy_ro:
                print(f"  OpenDrobo Emulator — LEGACY BEYONDRAID DEAD-CHASSIS MODE ({srv.profile['model']})")
                print("  SAFETY: STRICTLY READ-ONLY (zero writes to your Drobo disks!)")
            else:
                red_name = "DDR (2-drive)" if int(cfg["redundancy"]) == 2 else "SDR (1-drive)"
                print(f"  OpenDrobo Emulator — {srv.profile['model']} ({red_name}, fw={srv.firmware_tier})")
            print("==================================================================")
            print(f"  Name / Serial     : {srv.name} ({srv.serial})")
            print(f"  Emulated PMU      : {srv.pmu_version} (UART S='{srv.pmu_state}', FCTL3 unlocks={srv.pmu_fctl3_unlocks})")
            print(f"  Official Dashboard: UDP {srv.discovery_port} -> TCP DRINASD callback -> TCP {srv.notify_port}/{srv.cmd_port}")
            if srv.nbd_port:
                exp = "drobo (READ-ONLY)" if srv.is_legacy_ro else "obr1 (READ/WRITE)"
                print(f"  NBD Export        : tcp://127.0.0.1:{srv.nbd_port}/{exp}")
            if srv.iscsi_port:
                print(f"  iSCSI Target      : tcp://127.0.0.1:{srv.iscsi_port} (RFC 3720 + Mode Page 0x3A/0x35)")
            if srv.webdav_port:
                print(f"  Virtual Share     : http://127.0.0.1:{srv.webdav_port}/")
            print("  Open Official Drobo Dashboard OR OpenDrobo Web Dashboard (127.0.0.1)!")
            print("  Press Ctrl+C to cleanly shut down.")
            print("==================================================================")
            try:
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                print("\nShutting down OpenDrobo Emulator cleanly...")
    finally:
        if web_srv is not None:
            try:
                web_srv.shutdown()
                web_srv.server_close()
            except Exception:
                pass
        if pool is not None:
            pool.close()
        if legacy_pack is not None:
            legacy_pack.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
