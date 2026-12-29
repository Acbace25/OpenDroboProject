#!/usr/bin/env python3
"""OpenDrobo Web Dashboard — Full-Featured Zero-Dependency Control Center (Windows/macOS/Linux/LAN).

Talks directly to your Drobo 5N (Stock Official FW, Custom FW v1, or Custom FW v2) over Ethernet
using our verified UDP 5002 + TCP 5000 + TCP 5001 protocol — no Drobo cloud servers, no pip
installs, and no external CDN scripts!

Key Features:
  - Automatic Firmware Tier Detection (`stock`, `v1`, `v2_bays`, `v2_full`) with strict backend + UI
    feature gating so unsupported features are clearly locked on stock firmware.
  - Live `<ESATMUpdate>` status, capacity bar, drive bays, network (`CmdID 30`), shares (`CmdID 81`),
    DroboApps (`CmdID 77`), event logs (`CmdID 91`), and live AC/battery/thermal telemetry (`v1`/`v2`).
  - Interactive clickable Drobo 5N front panel & 17-LED Light Show Studio (`0.25x–5.0x` turbo).
  - Power/Safety actions (Blink Identify, Night Mode, Sync Clock `CmdID 82`, Stock Dimming `CmdID 8`,
    Standby `CmdID 22`, Reboot `CmdID 21`, Shutdown `CmdID 23`, Read-Only mode `v1`/`v2`, `wake-ssh`).
  - Interactive VxWorks Console (`CmdID 51`), Raw `<TMCmd>` Explorer, Diagnostics JSON export,
    LAN Drobo scanner, and built-in `.tdf` Verifier & Custom `v2` Builder!

Quick Start:
    python dashboard/web/opendrobo_web.py           # Local PC browser (http://127.0.0.1:8085)
    python dashboard/web/opendrobo_web.py --lan     # Also reachable from Android/iOS on private Wi-Fi

WARNING: Use strictly on a private trusted home/lab LAN. Provided AS-IS under GPL-3.0 with no warranty.
"""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
import hmac
import html
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import socket
import struct
import sys
import tempfile
import threading
import time
import webbrowser
import xml.etree.ElementTree as ET
import zipfile
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_WEB_DIR = Path(__file__).resolve().parent
_DASH_DIR = _WEB_DIR.parent
_REPO_ROOT = _DASH_DIR.parent
_TOOLS_DIR = _REPO_ROOT / "tools"
_LEDS_DIR = _TOOLS_DIR / "drobo5n-leds"
_TSAK_DIR = _DASH_DIR / "reference" / "tsak"

for _p in (str(_WEB_DIR), str(_TOOLS_DIR), str(_LEDS_DIR), str(_TSAK_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import drobo5n_leds as leds  # noqa: E402
import drobo_das  # noqa: E402
import drobo_vitals as vitals  # noqa: E402
import droboshare_client as ds_client  # noqa: E402
import tdf_pack  # noqa: E402

_MEIPASS = getattr(sys, "_MEIPASS", None)
STATIC_DIR = (Path(_MEIPASS) / "dashboard" / "web" / "static") if _MEIPASS else (_WEB_DIR / "static")
BUILDS_DIR = (Path.cwd() / "opendrobo_builds") if _MEIPASS else (_WEB_DIR / "builds")

# Verified stock/common TCP 5001 <CmdID> reference for Raw <TMCmd> Explorer
COMMON_TMCMDS: list[dict[str, Any]] = [
    {"id": 61, "name": "eCmdGetSysInfo", "params": "", "stock": True, "desc": "Uptime & chassis temperature"},
    {"id": 30, "name": "eCmdGetConfig (Network)", "params": "<Params><Network>Network</Network></Params>", "stock": True, "desc": "IP, MAC, link speed, gateway & DNS"},
    {"id": 77, "name": "eCmdGetDroboAppsStatus", "params": "", "stock": True, "desc": "Installed DroboApps & status"},
    {"id": 81, "name": "eCmdGetSharesConfig", "params": "", "stock": True, "desc": "Configured SMB/AFP shares"},
    {"id": 9, "name": "eCmdGetDimming", "params": "", "stock": True, "desc": "Current LED dimming setting"},
    {"id": 91, "name": "eCmdGetUserEventLog", "params": "", "stock": True, "desc": "Recent user event log entries"},
    {"id": 83, "name": "eCmdGetEventLogs", "params": "", "stock": True, "desc": "System event logs"},
    {"id": 32, "name": "eCmdGetFirmwareInfo", "params": "", "stock": True, "desc": "Firmware info metadata"},
    {"id": 69, "name": "eCmdGetOSInfo", "params": "", "stock": True, "desc": "Embedded OS version info"},
    {"id": 26, "name": "eCmdIdentify (Blink 10s)", "params": "<Params><IdentifyInterval>10</IdentifyInterval></Params>", "stock": True, "desc": "Blink front-panel LEDs for 10s"},
    {"id": 76, "name": "eCmdToggleNightMode", "params": "", "stock": True, "desc": "Toggle front-panel Night Mode"},
    {"id": 51, "name": "eCmdRunESACommand (v1/v2)", "params": "<Params><ESACommand>version</ESACommand></Params>", "stock": False, "desc": "Run VxWorks runesa.vxe CLI command"},
]


# ---------------------------------------------------------------------------
# Firmware Tier Classification & Feature Gating
# ---------------------------------------------------------------------------

def classify_firmware(caps: dict[str, bool], firmware_version: str = "", model: str = "") -> dict[str, Any]:
    """Classify detected Drobo NAS firmware tier, pulled-bad-release status, and exact feature flags."""
    cmd51 = bool(caps.get("cmd51"))
    v2_bays = bool(caps.get("v2_bays"))
    v2_act = bool(caps.get("v2_activity"))
    v3_hardened = bool(caps.get("v3"))
    ssh_open = bool(caps.get("ssh_open"))

    fw_clean = (firmware_version or "").strip()
    model_low = (model or "").strip().lower()
    is_b800fs = ("b800fs" in model_low or "profs" in model_low or "7.38." in fw_clean or "7.32." in fw_clean)
    is_pulled_bad = fw_clean.startswith(("4.3.0", "4.3.1"))
    pulled_warning = (
        f"DANGER: Pulled/bad Drobo firmware {fw_clean} detected! Drobo pulled 4.3.0 and 4.3.1 after verified bugs — "
        "NEVER build on or stay on 4.3.x; downgrade to known-good 4.2.1!"
        if is_pulled_bad
        else ""
    )

    if "ODP-VIRTUAL-LEGACY-RO" in fw_clean or caps.get("virtual_legacy_ro"):
        tier = "virtual_legacy_ro"
        label = "Virtual Drobo — Legacy BeyondRAID (STRICTLY READ-ONLY)"
        summary = (
            "Dead-Chassis Legacy BeyondRAID Passthrough Mode! Plugged-in original Drobo drives are mounted "
            "STRICTLY READ-ONLY via beyondraid.recovery (zero writes possible) with live bay/capacity/zone telemetry."
        )
    elif "ODP-VIRTUAL-OBR1" in fw_clean or caps.get("virtual_obr1"):
        tier = "virtual_obr1"
        label = "OpenDrobo Virtual 5N (OBR1 + Tier 1 MSP430 Sim)"
        summary = (
            "Software-Defined Virtual Drobo 5N backed by a live OpenBeyondRAID v1 (OBR1) mixed-size CoW pool, "
            "Tier 1 MSP430F2252 Immortal PMU CPU emulator, and interactive Virtual Playground tab!"
        )
    elif is_b800fs and ssh_open and not cmd51:
        tier = "b800fs_ssh"
        label = "OpenDrobo B800fs ODP-CF / Persistent SSH (Stock LXKI + VXIM)"
        summary = (
            "Drobo B800fs / ProFS detected with Dropbear v0.52 SSH OPEN on port 22 (B800FS-ODP-CF-SSH+HARDENED or DroboApps SSH)! "
            "Connect via: ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o MACs=+hmac-sha1 root@<IP>. "
            "LXKI (Linux 2.6.22.18) and VXIM (VxWorks 6.3 + MSP430F2132) remain 100% untouched stock."
        )
    elif is_b800fs and not cmd51:
        tier = "stock"
        label = "Drobo B800fs Stock Official Firmware"
        summary = (
            "Stock Drobo B800fs / ProFS firmware detected (8-bay MV78200). Live monitoring, Drive Bays, Shares, Blink Identify, "
            "Clock Sync & Power actions work! Flash B800FS-ODP-CF-SSH+HARDENED.tdf (LXFS-only) to add persistent Dropbear SSH and Zero Phone-Home hardening."
        )
    elif cmd51 and v3_hardened:
        tier = "v3"
        ssh_tag = " + SSH/UPS" if ssh_open else ""
        label = f"OpenDrobo ODP-CF (Immortal PMU + Hardened + 17-LED + Boot Cylon{ssh_tag})"
        summary = (
            "All 17 front-panel LEDs (5 Bays + Activity + 10 Blue + Power + PWM), 60s standalone Boot Cylon, "
            "Immortal PMU v124 (stay-off on cold AC), Hardened Zero Phone-Home (dead Drobo/Analytics blocked & UDP 4999 removed), "
            "VxWorks Console & live PMU/Battery telemetry unlocked!"
        )
    elif cmd51 and v2_bays and v2_act:
        tier = "v2_full"
        label = "OpenDrobo ODP-CF (17-LED + SSH)"
        summary = "All 17 front-panel LEDs (5 Bays + Activity + 10 Blue + Power + PWM), VxWorks Console, live PMU/Battery telemetry & Admin SSH unlocked! Upgrade to the latest *-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS build for Immortal PMU v124, Hardening & 60s Boot Cylon."
    elif cmd51 and v2_bays:
        tier = "v2_bays"
        label = "OpenDrobo ODP-CF (5-Bay LEDs + SSH)"
        summary = "5 Drive Bays + 10 Blue + Power + PWM, VxWorks Console & Admin SSH unlocked. Flash *-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS to add Immortal PMU v124, Activity LED animation, Zero Phone-Home hardening, 60s Boot Cylon & UPS support."
    elif cmd51:
        tier = "v1"
        label = "OpenDrobo ODP-CF (Lab-Mode / CmdID 51)"
        summary = "10 Blue LEDs + Power + PWM, VxWorks Console & live PMU/Battery telemetry unlocked. Upgrade to *-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS for Immortal PMU v124, all 17 LEDs, 60s Boot Cylon, Zero Phone-Home Hardening & persistent Admin SSH."
    else:
        tier = "stock"
        label = "Stock Official Firmware"
        summary = "Stock Drobo firmware detected. Live monitoring, Drive Bays, Shares, DroboApps, Blink Identify, Night Mode, Clock Sync & Power actions work! Flash OpenDrobo Custom FW (*-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS) to unlock Immortal PMU v124, 17-LED Studio, 60s Boot Cylon, Zero Phone-Home Hardening, UPS/SSH & Battery/PMU telemetry."

    features = {
        "stock_vitals": True,
        "stock_controls": True,
        "led_shows_basic": cmd51,
        "led_bays": cmd51 and v2_bays,
        "led_activity": cmd51 and v2_bays and v2_act,
        "v3_hardened": cmd51 and v3_hardened,
        "vxworks_console": cmd51,
        "pmu_telemetry": cmd51,
        "readonly_cli": cmd51,
        "admin_ssh": ssh_open,
        "firmware_tools": True,
    }
    return {
        "tier": tier,
        "label": label,
        "is_custom": cmd51 or (tier == "b800fs_ssh"),
        "is_pulled_bad": is_pulled_bad,
        "pulled_warning": pulled_warning,
        "summary": summary,
        "features": features,
    }


# ---------------------------------------------------------------------------
# Telemetry Parsers & Multi-Tier Demo Snapshots
# ---------------------------------------------------------------------------

def parse_batt_state(text: str) -> dict[str, Any]:
    """Parse `showBattState` output (e.g. `AC rail = 12145mV, battery = 12mV ...`)."""
    out: dict[str, Any] = {"raw": text.strip()}
    m_ac = re.search(r"AC\s+rail\s*=\s*(\d+)\s*mV", text, re.IGNORECASE)
    m_bt = re.search(r"battery\s*=\s*(\d+)\s*mV", text, re.IGNORECASE)
    if m_ac:
        out["ac_mv"] = int(m_ac.group(1))
    if m_bt:
        mv = int(m_bt.group(1))
        out["battery_mv"] = mv
        if mv < 500:
            out["battery_status"] = "DEAD / FLAT"
        elif mv < 3300:
            out["battery_status"] = "LOW"
        else:
            out["battery_status"] = "HEALTHY"
    return out


def parse_pmu_temps(text: str) -> dict[str, Any]:
    """Parse `showPMUTemps` output (CPU/PMU/slot thermistors & fan speed)."""
    out: dict[str, Any] = {"raw": text.strip(), "slots_c": {}}
    for key, pat in (
        ("max_c", r"Maximum\s+temp\s*=\s*(-?\d+)\s*C"),
        ("avg_c", r"Average\s+temp\s*=\s*(-?\d+)\s*C"),
        ("fan_speed", r"Fan\s+speed\s*=\s*(\d+)"),
        ("cpu_c", r"CPU\s+Core\s+Temp\s*=\s*(-?\d+)\s*C"),
        ("pmu_c", r"PMU\s+Core\s+Temp\s*=\s*(-?\d+)\s*C"),
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            out[key] = int(m.group(1))
    for m in re.finditer(r"Slot\s+(\d+)\s*:\s*(-?\d+)\s*C", text, re.IGNORECASE):
        slot_num, temp = int(m.group(1)), int(m.group(2))
        if slot_num < 5:
            out["slots_c"][str(slot_num)] = temp
    return out


def parse_shares_config(body: bytes) -> list[dict[str, Any]]:
    """Parse `CmdID 81` (`eCmdGetSharesConfig`) XML into a clean list of shares."""
    text = html.unescape(body.decode("utf-8", "replace"))
    shares: list[dict[str, Any]] = []
    for m in re.finditer(r"<Share\b[^>]*>(.*?)</Share>", text, re.DOTALL | re.IGNORECASE):
        blk = m.group(1)
        def _t(tag: str) -> str:
            hit = re.search(rf"<{tag}>([^<]*)</{tag}>", blk, re.IGNORECASE)
            return hit.group(1).strip() if hit else ""
        name = _t("ShareName") or _t("Name")
        if name:
            shares.append({
                "name": name,
                "protocol": _t("Protocol") or "SMB/AFP",
                "timemachine": _t("TimeMachineEnabled") in ("1", "true", "True"),
                "everyone": _t("EveryoneAccess") or _t("Access") or "—",
            })
    return shares


def parse_numeric_history(text: str) -> list[float]:
    """Extract numeric samples from `batVoltHistory` / `cpuTempHistory` output for sparklines."""
    vals: list[float] = []
    for tok in re.findall(r"(?<![A-Za-z0-9_:])(-?\d+(?:\.\d+)?)\s*(?:mV|V|C|°C)?", text):
        try:
            v = float(tok)
            if abs(v) < 100000:
                vals.append(v)
        except ValueError:
            pass
    return vals[-30:]


def _fmt_uptime(secs: int) -> str:
    d, rem = divmod(max(0, secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h:02d}h {m:02d}m"


def _bay_colors_from_slots(slots: list[dict[str, Any]], model: str = "") -> list[str]:
    m = (model or "").lower()
    has_msata = len(slots) == 6 and any(k in m for k in ("5n", "5d")) and "b1200" not in m and "b8" not in m
    bay_slots = [s for s in slots if not (has_msata and int(s.get("slot", 0) or 0) == 5)]
    if "b1200" in m:
        bay_count = 12
    elif any(k in m for k in ("b810", "b800", "8d", "pro")):
        bay_count = 8
    elif any(k in m for k in ("mini", "gen2", "gen3")):
        bay_count = 4
    else:
        bay_count = max(5, min(12, len(bay_slots))) if bay_slots else 5
    colors = ["off"] * bay_count
    for idx, s in enumerate(bay_slots[:bay_count]):
        label = vitals.disk_state_label(s.get("disk_state", ""), s.get("status", ""))
        if label in ("Good", "Healed"):
            colors[idx] = "green"
        elif label == "Warning":
            colors[idx] = "amber"
        elif label == "Failed":
            colors[idx] = "red"
        else:
            colors[idx] = "off"
    if all(c == "off" for c in colors):
        colors[0] = "red"
    return colors


# Machine-code-verified BeyondRAID DiskPackManager::understandLayout() & migration profiles
BEYONDRAID_CHASSIS_PROFILES: dict[str, dict[str, Any]] = {
    "5n": {
        "origin_device": "Drobo 5N (NAS — ArmMarvell Shockwave)",
        "silo": "NAS (Layout Major 2)",
        "native_layout": "2/18",
        "accepted_layouts": ["2/3", "2/5", "2/9", "2/11", "2/12", "2/14", "2/15", "2/18"],
        "filesystem": "64 TiB GPT + ext4 (Internal Linux NAS; legacy <3.5.0 = 16 TiB ext3)",
        "alignment": "Standard 4 KiB GPT (no TI0Z-MA shift required)",
        "direct_targets": [
            "Drobo 5N (native 2/18)",
            "Drobo 5N2 (one-way DIS upgrade → 2/19)",
            "Drobo B810n (one-way DIS upgrade → 2/21)",
        ],
        "incompatible": [
            "Drobo 5D / 5D3 / 5C / Gen3 / Mini / 8D (DAS Major 0): blocked by understandLayout() silo; DAS uses host NTFS/HFS+ thin LUNs while 5N stock Linux kernel (LXKI) has ZERO ntfs/hfsplus/exfat/fuse drivers and hardcodes mount -t ext4.",
            "Drobo B810i / B800i / B1200i (iSCSI SAN Major 1): separate iSCSI multi-LUN silo.",
        ],
        "opendrobo_recovery": (
            "100% Hardware-Free PC Recovery verified via `python -m beyondraid.recovery gui` (1–5 bays, SDR & DDR, ext4). "
            "Also readable via Mainline Debian 13 on any 5N, or via USB 3.0 in a future read-only patched 5D."
        ),
    },
    "5n2": {
        "origin_device": "Drobo 5N2 (NAS — ArmMarvell Baymax)",
        "silo": "NAS (Layout Major 2)",
        "native_layout": "2/19",
        "accepted_layouts": ["2/3", "2/5", "2/9", "2/11", "2/12", "2/14", "2/15", "2/16", "2/18", "2/19"],
        "filesystem": "64 TiB GPT + ext4 (Internal Linux NAS)",
        "alignment": "Standard 4 KiB GPT",
        "direct_targets": ["Drobo 5N2 (native 2/19)", "Drobo B810n (one-way → 2/21)"],
        "incompatible": [
            "Drobo 5N (2/18): backward migration blocked after one-way DIS bump to 2/19.",
            "All DAS (Major 0) & iSCSI SAN (Major 1) models: strict 3-silo isolation.",
        ],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui` (same DIS v19 / RMMD v8 / ZoneTabl v9 engine).",
    },
    "5d": {
        "origin_device": "Drobo 5D (DAS — ArmMarvell Bumblebee)",
        "silo": "DAS (Layout Major 0)",
        "native_layout": "0/34",
        "accepted_layouts": ["0/23", "0/26", "0/27", "0/30", "0/31", "0/32", "0/33", "0/34", "0/36"],
        "filesystem": "64 TiB Thin-Provisioned LUN (Host OS: NTFS / HFS+ / exFAT)",
        "alignment": "TI0Z-MA AlignmentManager (+6s MSR / +8s NTFS 4 KiB cluster alignment)",
        "direct_targets": [
            "Drobo 5D (native 0/34)",
            "Drobo 5D3 (one-way DIS upgrade → 0/37)",
            "Drobo 8D (one-way DIS upgrade → 0/38)",
        ],
        "incompatible": [
            "Drobo 5N / 5N2 / B810n (NAS Major 2): stock 5N rejects 0/34 AND stock 5N Linux kernel (LXKI) has NO NTFS/HFS+/exFAT/FUSE driver — exposing a 5D pack to 5N nasd risks triggering an accidental ext4 format wipe!",
            "Drobo Mini (isolated 2.5\" bay geometry) & iSCSI SAN models (Major 1).",
        ],
        "opendrobo_recovery": (
            "100% Hardware-Free PC Recovery LIVE-VERIFIED on mixed-size 5D packs via `python -m beyondraid.recovery gui` (NTFS + TI0Z-MA + SDR/DDR)! "
            "To read a 5D pack inside a 5N chassis safely, boot the 5N from USB into Mainline Debian 13 (raw read-only /dev/sd*, zero writes!)."
        ),
    },
    "5d3": {
        "origin_device": "Drobo 5D3 (DAS — ArmMarvell Marvin)",
        "silo": "DAS (Layout Major 0)",
        "native_layout": "0/37",
        "accepted_layouts": ["0/30", "0/32", "0/34", "0/36", "0/37"],
        "filesystem": "64 TiB Thin-Provisioned LUN (Host NTFS / HFS+ / exFAT)",
        "alignment": "TI0Z-MA AlignmentManager (+8s NTFS alignment)",
        "direct_targets": ["Drobo 5D3 (native 0/37)", "Drobo 8D (one-way → 0/38)"],
        "incompatible": ["Drobo 5D (0/34 — backward blocked)", "All NAS (Major 2) & iSCSI SAN (Major 1) models."],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui` (NTFS + TI0Z-MA).",
    },
    "5c": {
        "origin_device": "Drobo 5C / Gen3 (DAS — ArmMarvell Bender)",
        "silo": "DAS (Layout Major 0)",
        "native_layout": "0/36",
        "accepted_layouts": ["0/23", "0/26", "0/30", "0/32", "0/36"],
        "filesystem": "64 TiB Thin-Provisioned LUN (Host NTFS / HFS+ / exFAT)",
        "alignment": "TI0Z-MA AlignmentManager",
        "direct_targets": ["Drobo 5C / Gen3 (0/36)", "Drobo 5D (0/34 accepts 0/36)", "Drobo 5D3 (one-way → 0/37)", "Drobo 8D (one-way → 0/38)"],
        "incompatible": ["All NAS (Major 2) & iSCSI SAN (Major 1) models."],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui`.",
    },
    "mini": {
        "origin_device": "Drobo Mini (DAS — 4×2.5\" ArmMarvell Wheems)",
        "silo": "DAS (Layout Major 0 — Isolated 2.5\" Chassis)",
        "native_layout": "0/34",
        "accepted_layouts": ["0/34 (Drobo Mini only in official charts)"],
        "filesystem": "64 TiB Thin-Provisioned LUN (Host NTFS / HFS+ / exFAT)",
        "alignment": "TI0Z-MA AlignmentManager",
        "direct_targets": ["Drobo Mini (native 0/34)"],
        "incompatible": ["Official charts isolate Mini to Mini-only (2.5\" bay geometry & -20°C thermal table)."],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui` reads Mini packs identically to 5D!",
    },
    "8d": {
        "origin_device": "Drobo 8D (DAS — 8-Bay ArmMarvell Gerty)",
        "silo": "DAS (Layout Major 0)",
        "native_layout": "0/38",
        "accepted_layouts": ["0/24", "0/30", "0/32", "0/34", "0/35", "0/36", "0/37", "0/38"],
        "filesystem": "64 TiB–128 TiB Thin LUN (Host HFS+ / APFS / NTFS)",
        "alignment": "TI0Z-MA AlignmentManager",
        "direct_targets": ["Drobo 8D (native 0/38)"],
        "incompatible": ["All 5-bay DAS (backward blocked) & all NAS/SAN silos."],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui`.",
    },
    "b800fs": {
        "origin_device": "Drobo B800fs / ProFS (NAS — 8-Bay Marvell 78200)",
        "silo": "NAS (Layout Major 2)",
        "native_layout": "2/12",
        "accepted_layouts": ["2/3", "2/5", "2/9", "2/11", "2/12"],
        "filesystem": "16 TiB GPT + ext3 (Internal Linux NAS; DroboSync TCP 873)",
        "alignment": "Standard 4 KiB GPT",
        "direct_targets": ["Drobo B800fs (native 2/12)", "Drobo B810n (one-way DIS upgrade → 2/21)"],
        "incompatible": ["5-bay NAS if >5 drives populated; all DAS (Major 0) & iSCSI SAN (Major 1/3) silos."],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui` (HStripe3..9 + DRStripe4..8; zero PQStripe in ARM firmware).",
    },
    "b810n": {
        "origin_device": "Drobo B810n (NAS — 8-Bay Armada 385 + MSP430F2272)",
        "silo": "NAS (Layout Major 2)",
        "native_layout": "2/21",
        "accepted_layouts": ["2/3", "2/5", "2/9", "2/11", "2/12", "2/14", "2/15", "2/16", "2/18", "2/19", "2/21"],
        "filesystem": "64 TiB GPT + ext4 (Internal Linux NAS + DroboDR TCP 873)",
        "alignment": "Standard 4 KiB GPT",
        "direct_targets": ["Drobo B810n (native 2/21)"],
        "incompatible": [
            "Drobo 5N (2/18) & 5N2 (2/19): backward migration blocked after one-way DIS bump to 2/21.",
            "All DAS (Major 0) & iSCSI SAN (Major 1 / Major 3) silos.",
        ],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui` (1–8 bays, HStripe3..9 + DRStripe4..8, ext4). Immortal PMU + SuperCompatible patch byte-verified!",
    },
    "b810i": {
        "origin_device": "Drobo B810i (iSCSI SAN — 8-Bay Armada 385 + MSP430F2272)",
        "silo": "iSCSI SAN (Layout Major 1)",
        "native_layout": "1/30",
        "accepted_layouts": ["1/20", "1/24", "1/26", "1/28", "1/30"],
        "filesystem": "Multi-LUN iSCSI Thin Volumes (Host NTFS / VMFS / ext4)",
        "alignment": "TI0Z-MA AlignmentManager (iSCSI Multi-LUN)",
        "direct_targets": ["Drobo B810i (native 1/30)"],
        "incompatible": ["All DAS (Major 0), NAS (Major 2), and B1200i (Major 3) silos."],
        "opendrobo_recovery": "Hardware-free PC Recovery via `python -m beyondraid.recovery gui` (HStripe + DRStripe, multi-LUN). Immortal PMU patch byte-verified!",
    },
    "b1200i": {
        "origin_device": "Drobo B1200i (iSCSI SAN — 12-Bay Cavium Octeon MIPS BE 'Gort')",
        "silo": "iSCSI SAN (Layout Major 3 — Hardware GF(2^8) PQStripe RAID-6)",
        "native_layout": "3/2",
        "accepted_layouts": ["3/1", "3/2"],
        "filesystem": "Multi-LUN iSCSI Thin Volumes (Up to 12 Bays + SSD Tiering)",
        "alignment": "Big-Endian Octeon Multi-LUN Layout Major 3",
        "direct_targets": ["Drobo B1200i (native 3/1 & 3/2 ONLY)"],
        "incompatible": [
            "ALL 16 ARM Drobo models (Major 0/1/2): B1200i is the ONLY Drobo model with Layout Major 3 and hardware GF(2^8) Reed-Solomon PQStripe4..10 (Ghidra-verified in cvmrc_raid6_recover_2datablocks)!",
        ],
        "opendrobo_recovery": "Static Ghidra 12.2 RE complete (`docs/stock-firmware-analysis/b1200i-drobos-gen2-deep-re.md`) + Tier 2 Big-Endian JFFS2 extraction ready; real B1200i disk-pack capture welcomed for live PQStripe validation.",
    },
}


def _match_chassis_key(model: str, transport: str) -> str:
    m = (model or "").lower()
    if "b1200" in m:
        return "b1200i"
    if "b810n" in m:
        return "b810n"
    if "b810i" in m:
        return "b810i"
    if "b800fs" in m or "profs" in m:
        return "b800fs"
    if "5n2" in m:
        return "5n2"
    if "5d3" in m:
        return "5d3"
    if "8d" in m:
        return "8d"
    if "5c" in m or "gen3" in m:
        return "5c"
    if "mini" in m:
        return "mini"
    if "5d" in m or transport == "das":
        return "5d"
    return "5n"


def build_beyondraid_profile(
    status: dict[str, Any],
    live_capacity_raw: str = "",
    live_partitions_raw: str = "",
) -> dict[str, Any]:
    """Compute full BeyondRAID storage array telemetry, tiered capacity math & cross-chassis compatibility."""
    model = str(status.get("model", "Drobo 5N"))
    transport = str(status.get("transport", "nas"))
    key = _match_chassis_key(model, transport)
    prof = BEYONDRAID_CHASSIS_PROFILES.get(key, BEYONDRAID_CHASSIS_PROFILES["5n"])

    slots = status.get("slots") or []
    is_5bay = key in ("5n", "5n2", "5d", "5d3", "5c")
    data_drives: list[dict[str, Any]] = []
    msata_drive: dict[str, Any] | None = None
    for s in slots:
        slot_idx = int(s.get("slot", 0) or 0)
        hl = str(s.get("health", "empty")).lower()
        cap_b = int(s.get("capacity", 0) or 0)
        if is_5bay and slot_idx == 5:
            if hl != "empty" or cap_b > 0:
                msata_drive = s
            continue
        if hl != "empty" and cap_b > 0:
            data_drives.append(s)

    n = len(data_drives)
    caps_sorted = sorted(int(d["capacity"]) for d in data_drives)
    raw_total = sum(caps_sorted)
    ddr = bool(status.get("ddr_enabled", False))

    # Exact BeyondRAID mixed-drive tiered capacity math (docs/beyondraid/algorithms-and-math.md)
    if n == 0:
        pack_state = "Diskless (No Data Drives Inserted)"
        redundancy = "None (Diskless Chassis)"
        active_modes = "No active BeyondRAID disk pack"
        est_usable = 0
        est_reserved = 0
        est_protection = 0
        tier_lines = ["Insert 2+ drives to form a protected BeyondRAID disk pack."]
    elif n == 1:
        pack_state = "Single Drive (1 Bay — Unprotected / SelfMirrored)"
        redundancy = "Unprotected (Add a 2nd drive for SDR)"
        active_modes = "SelfMirrored / None"
        est_usable = caps_sorted[0] // 2
        est_reserved = caps_sorted[0] // 2
        est_protection = 0
        tier_lines = [f"1 drive ({caps_sorted[0] / 1e9:.0f} GB): insufficient for multi-disk fault tolerance."]
    elif ddr and n >= 3:
        pack_state = f"Active BeyondRAID Pack ({n} Data Drives)"
        redundancy = "Dual Disk Redundancy (DDR — survives ANY 2 simultaneous drive failures)"
        est_usable = sum(caps_sorted[:-2])
        est_reserved = max(0, caps_sorted[-1] - caps_sorted[-3]) if n >= 3 else 0
        est_protection = max(0, raw_total - est_usable - est_reserved)
        if n == 3:
            active_modes = "Mirrored3 (3-way mirror across all 3 bays)"
        elif key == "b1200i":
            w = min(n, 10)
            active_modes = f"Mirrored3 (metadata) + PQStripe{w} ({w - 2}D+P+Q Hardware Cavium GF(2^8) Reed-Solomon RAID-6)"
        elif n == 4:
            active_modes = "Mirrored3 (metadata) + DRStripe4 (2D+P+Q Row-Diagonal Parity, 16 KiB)"
        else:
            w = min(n, 8)
            active_modes = f"Mirrored3 (metadata) + DRStripe{w} ({w - 2}D+P+Q Row-Diagonal Parity)"
        tier_lines = [f"{n} drives in DDR: sum of smallest {n - 2} drive(s) protected; tolerates any 2 failures."]
    else:
        pack_state = f"Active BeyondRAID Pack ({n} Data Drives)"
        redundancy = "Single Disk Redundancy (SDR — survives 1 drive failure)"
        est_usable = sum(caps_sorted[:-1])
        est_reserved = max(0, caps_sorted[-1] - caps_sorted[-2])
        est_protection = max(0, raw_total - est_usable - est_reserved)
        if n == 2:
            active_modes = "Mirrored (2-way mirror across both bays)"
        elif n == 3:
            active_modes = "Mirrored (upper tier) + HStripe3 (2D+P XOR across 3 bays)"
        elif n == 4:
            active_modes = "Mirrored / MStripe4 + HStripe4 (3D+P XOR across 4 bays)"
        else:
            w = min(n, 9)
            active_modes = f"Mirrored / MStripe4 + HStripe{w} ({w - 1}D+P XOR across {w} bays)"
        # Build per-tier human breakdown matching BeyondRAID's exact slice algebra
        tier_lines = []
        prev = 0
        for idx, c in enumerate(caps_sorted):
            if c > prev:
                width = n - idx
                slice_b = c - prev
                if width >= 3:
                    tier_lines.append(f"Tier {len(tier_lines) + 1} ({width} drives): HStripe{width} ({width - 1}D+P XOR) — {(width - 1) * slice_b / 1e9:.0f} GB data + {slice_b / 1e9:.0f} GB parity")
                elif width == 2:
                    tier_lines.append(f"Tier {len(tier_lines) + 1} (2 drives): Mirrored (2-way) — {slice_b / 1e9:.0f} GB data + {slice_b / 1e9:.0f} GB mirror")
                else:
                    tier_lines.append(f"Top Unpartnered Slice (1 drive): {slice_b / 1e9:.0f} GB Reserved for Expansion (add ≥{c / 1e9:.0f} GB drive to unlock)")
                prev = c

    # Prefer live reported reserved/unallocated bytes if DAS Subpage 0x02 provided it
    live_unalloc = int(status.get("cap_unallocated", 0) or 0)
    if live_unalloc > 0:
        est_reserved = live_unalloc

    # Detect filesystem hints from live `partitions` VxWorks reply on 5N v1–v3 if available
    fs_display = prof["filesystem"]
    if live_partitions_raw:
        low_p = live_partitions_raw.lower()
        if "ext4" in low_p:
            fs_display = "Live Detected: GPT + ext4 (Internal NAS)"
        elif "ext3" in low_p or "ext2" in low_p:
            fs_display = "Live Detected: Legacy 16 TiB ext3/ext2 (FS / pre-3.5.0 5N pack!)"
        elif "ntfs" in low_p:
            fs_display = "Live Detected: NTFS Partition"

    msata_status = (
        f"Installed & Active — {msata_drive.get('make') or 'mSATA SSD'} ({int(msata_drive.get('capacity', 0)) / 1e9:.0f} GB Hot Data Cache)"
        if msata_drive is not None
        else "Not Installed (underside mSATA slot empty)"
    )

    return {
        "pack_state": pack_state,
        "origin_device": prof["origin_device"],
        "silo": prof["silo"],
        "layout_version": f"{prof['native_layout']} ({prof['silo']})",
        "filesystem": fs_display,
        "alignment": prof["alignment"],
        "redundancy_mode": redundancy,
        "ddr_enabled": ddr,
        "active_raid_modes": active_modes,
        "data_drive_count": n,
        "msata_status": msata_status,
        "raw_total_bytes": raw_total,
        "protected_usable_bytes": int(status.get("cap_total", 0) or 0) or est_usable,
        "protection_bytes": est_protection,
        "reserved_expansion_bytes": est_reserved,
        "max_lun_bytes": int(status.get("max_lun_bytes", 0) or 0) or (64 * (1024**4)),
        "tier_lines": tier_lines,
        "accepted_source_layouts": prof["accepted_layouts"],
        "direct_hardware_targets": prof["direct_targets"],
        "incompatible_hardware": prof["incompatible"],
        "opendrobo_recovery": prof["opendrobo_recovery"],
        "live_capacity_raw": live_capacity_raw.strip(),
        "live_partitions_raw": live_partitions_raw.strip(),
    }


def make_demo_status(mode: str = "demo") -> dict[str, Any]:
    """Rich offline demo snapshots for Stock, ODP-CF (5N), 8-Bay B810n, and 12-Bay B1200i."""
    m = mode.strip().lower()
    if m == "demo-b810n":
        caps = {"cmd51": True, "v2_bays": True, "v2_activity": True, "v3": True, "ssh_open": True}
        fw_info = classify_firmware(caps, firmware_version="4.2.2-ODP-CF-IMMORTAL")
        slots = [
            {"slot": str(i), "health": "Good" if i < 6 else "empty",
             "make": f"WDC WD40EFAX-8BAY" if i < 6 else "",
             "serial": f"WD-B810N0{i+1}" if i < 6 else "",
             "fw": "82.00A82" if i < 6 else "",
             "capacity": (4_000_787_030_016 if i < 4 else 2_000_398_934_016) if i < 6 else 0,
             "temp_c": str(30 + i) if i < 6 else "", "errors": "0"}
            for i in range(8)
        ]
        demo_st = {
            "ok": True, "demo": True, "transport": "nas", "host": m,
            "model": "Drobo B810n (Demo — 8-Bay ODP-CF)",
            "name": "OpenDrobo-B810n", "serial": "DRB172201A0810N",
            "firmware": "4.2.2-13.45.114559", "firmware_info": fw_info,
            "health": "Good", "uptime": "19d 04h 12m", "temperature_c": 35,
            "cap_total": 16_000_000_000_000, "cap_used": 6_400_000_000_000,
            "cap_free": 9_600_000_000_000, "cap_pct": 40.0, "relayout_count": 0,
            "ddr_enabled": True, "capabilities": caps,
            "network": {"IP Address": "192.168.0.81 (Demo)", "Port Speed": "2×1000 Mbps (Dual GbE)", "Subnet Mask": "255.255.255.0"},
            "battery": {"ac_mv": 12110, "battery_mv": 4145, "battery_status": "HEALTHY", "raw": "MSP430F2272 Family B Immortal PMU (Demo)"},
            "temps": {"max_c": 35, "avg_c": 32, "fan_speed": 2, "cpu_c": 52, "pmu_c": 39},
            "history": {"battery_mv": [4120, 4130, 4135, 4140, 4145], "cpu_c": [50, 51, 52, 52, 52]},
            "slots": slots,
            "shares": [{"name": "Public", "protocol": "SMB / AFP", "timemachine": False, "everyone": "Read/Write"}],
            "apps": [{"name": "DroboDR Sync (rsyncd)", "version": "3.1.2", "running": True, "description": "TCP 873 replication target/source"}],
            "panel": {"bays": ["green"] * 6 + ["off", "off"], "blue_mask": 0b0000001111, "power": "green", "activity": True, "brightness": 26, "label": fw_info["label"]},
        }
        demo_st["beyondraid"] = build_beyondraid_profile(demo_st)
        return demo_st

    if m == "demo-b1200i":
        caps = {"cmd51": True, "v2_bays": False, "v2_activity": False, "v3": False, "ssh_open": False}
        fw_info = classify_firmware(caps, firmware_version="1.3.7-Gort-MIPS-BE")
        slots = [
            {"slot": str(i), "health": "Good" if i < 10 else "empty",
             "make": ("HGST HUS726060ALE610" if i < 8 else "Intel SSD DC S3700 (Tier)") if i < 10 else "",
             "serial": f"B1200I-BAY{i+1:02d}" if i < 10 else "",
             "fw": "A7J0" if i < 10 else "",
             "capacity": (6_001_175_126_016 if i < 8 else 800_166_076_416) if i < 10 else 0,
             "temp_c": str(29 + (i % 6)) if i < 10 else "", "errors": "0"}
            for i in range(12)
        ]
        demo_st = {
            "ok": True, "demo": True, "transport": "nas", "host": m,
            "model": "Drobo B1200i (Demo — 12-Bay SAN PQStripe)",
            "name": "OpenDrobo-B1200i", "serial": "DRB124801A1200I",
            "firmware": "1.3.7-21.11.49102", "firmware_info": fw_info,
            "health": "Good", "uptime": "64d 18h 05m", "temperature_c": 34,
            "cap_total": 36_000_000_000_000, "cap_used": 14_400_000_000_000,
            "cap_free": 21_600_000_000_000, "cap_pct": 40.0, "relayout_count": 0,
            "ddr_enabled": True, "capabilities": caps,
            "network": {"Management IP": "192.168.0.120 (Demo)", "iSCSI Ports": "3×1000 Mbps (TCP 3260)", "SoC": "Cavium Octeon MIPS64 BE"},
            "battery": {"ac_mv": 12080, "battery_mv": 4110, "battery_status": "HEALTHY", "raw": "Dual Redundant PSU + BBU (Demo)"},
            "temps": {"max_c": 34, "avg_c": 31, "fan_speed": 2, "cpu_c": 56, "pmu_c": 41},
            "history": {"battery_mv": [4105, 4108, 4110, 4110, 4110], "cpu_c": [54, 55, 56, 55, 56]},
            "slots": slots,
            "shares": [{"name": "iSCSI LUN 0 (VMFS)", "protocol": "iSCSI TCP 3260", "timemachine": False, "everyone": "MD5-CHAP"}],
            "apps": [],
            "panel": {"bays": ["green"] * 10 + ["off", "off"], "blue_mask": 0b0000001111, "power": "green", "activity": False, "brightness": 26, "label": "B1200i 12-Bay SAN (Layout 3/2 PQStripe)"},
        }
        demo_st["beyondraid"] = build_beyondraid_profile(demo_st)
        return demo_st

    if m == "demo-stock":
        caps = {"cmd51": False, "v2_bays": False, "v2_activity": False, "v3": False, "ssh_open": False}
        model = "Drobo 5N (Demo — Stock FW)"
        batt: dict[str, Any] = {}
        temps: dict[str, Any] = {}
        batt_hist: list[float] = []
        cpu_hist: list[float] = []
    elif m == "demo-v1":
        caps = {"cmd51": True, "v2_bays": False, "v2_activity": False, "v3": False, "ssh_open": False}
        model = "Drobo 5N (Demo — Custom v1)"
        batt = {"ac_mv": 12145, "battery_mv": 12, "battery_status": "DEAD / FLAT", "raw": "AC rail = 12145mV, battery = 12mV (Demo Dead Cell)"}
        temps = {"max_c": 34, "avg_c": 31, "fan_speed": 1, "cpu_c": 55, "pmu_c": 43, "slots_c": {"0": 31, "1": 30, "2": 32, "3": 34, "4": 29}}
        batt_hist = [14, 13, 12, 12, 12, 12, 12, 12]
        cpu_hist = [51, 52, 53, 54, 55, 54, 55, 55]
    elif m == "demo-v3":
        caps = {"cmd51": True, "v2_bays": True, "v2_activity": True, "v3": True, "ssh_open": True}
        model = "Drobo 5N (Demo — Custom v3 Hardened)"
        batt = {"ac_mv": 12145, "battery_mv": 4120, "battery_status": "HEALTHY", "raw": "AC rail = 12145mV, battery = 4120mV (Demo)"}
        temps = {"max_c": 34, "avg_c": 31, "fan_speed": 1, "cpu_c": 54, "pmu_c": 42, "slots_c": {"0": 31, "1": 30, "2": 32, "3": 34, "4": 29}}
        batt_hist = [4095, 4102, 4110, 4115, 4118, 4120, 4120, 4120]
        cpu_hist = [49, 51, 53, 55, 54, 53, 54, 54]
    else:
        caps = {"cmd51": True, "v2_bays": True, "v2_activity": True, "v3": False, "ssh_open": True}
        model = "Drobo 5N (Demo — Custom v2 Full)"
        batt = {"ac_mv": 12145, "battery_mv": 4120, "battery_status": "HEALTHY", "raw": "AC rail = 12145mV, battery = 4120mV (Demo)"}
        temps = {"max_c": 34, "avg_c": 31, "fan_speed": 1, "cpu_c": 54, "pmu_c": 42, "slots_c": {"0": 31, "1": 30, "2": 32, "3": 34, "4": 29}}
        batt_hist = [4095, 4102, 4110, 4115, 4118, 4120, 4120, 4120]
        cpu_hist = [49, 51, 53, 55, 54, 53, 54, 54]

    fw_info = classify_firmware(caps)
    demo_st: dict[str, Any] = {
        "ok": True,
        "demo": True,
        "transport": "nas",
        "host": m,
        "model": model,
        "name": "OpenDrobo-Lab",
        "serial": "DRB134201A0DEMO",
        "firmware": "4.2.1-8.123.114095",
        "firmware_info": fw_info,
        "health": "Good",
        "uptime": "4d 11h 28m",
        "temperature_c": 34,
        "cap_total": 4_000_000_000_000,
        "cap_used": 1_850_000_000_000,
        "cap_free": 2_150_000_000_000,
        "cap_pct": 46.3,
        "relayout_count": 0,
        "capabilities": caps,
        "network": {
            "IP Address": "192.168.0.112 (Demo)",
            "MAC Address": "00:1A:62:DE:MO:5N",
            "Port Speed": "1000 Mbps",
            "Port Duplex": "Full",
            "Subnet Mask": "255.255.255.0",
            "Default Gateway": "192.168.0.1",
        },
        "battery": batt,
        "temps": temps,
        "history": {"battery_mv": batt_hist, "cpu_c": cpu_hist},
        "slots": [
            {"slot": "0", "health": "Good", "make": "WDC WD20EFRX", "serial": "WD-DEMO001", "fw": "82.00A82", "capacity": 2_000_398_934_016, "temp_c": "31", "errors": "0"},
            {"slot": "1", "health": "Good", "make": "ST2000DM008", "serial": "ST-DEMO002", "fw": "0001", "capacity": 2_000_398_934_016, "temp_c": "30", "errors": "0"},
            {"slot": "2", "health": "Good", "make": "WDC WD10EZRX", "serial": "WD-DEMO003", "fw": "01.01A01", "capacity": 1_000_204_886_016, "temp_c": "32", "errors": "0"},
            {"slot": "3", "health": "Warning", "make": "Hitachi HDS721050", "serial": "HT-DEMO004", "fw": "JP2OA3MA", "capacity": 500_107_862_016, "temp_c": "34", "errors": "0"},
            {"slot": "4", "health": "empty", "make": "", "serial": "", "fw": "", "capacity": 0, "temp_c": "", "errors": "0"},
            {"slot": "5", "health": "Good", "make": "Samsung SSD 860 EVO mSATA", "serial": "S41M-DEMO", "fw": "RVT41B6Q", "capacity": 250_059_350_016, "temp_c": "36", "errors": "0"},
        ],
        "shares": [
            {"name": "Public", "protocol": "SMB / AFP", "timemachine": False, "everyone": "Read/Write"},
            {"name": "Backups", "protocol": "SMB / AFP", "timemachine": True, "everyone": "Admin Only"},
        ],
        "apps": [
            {"name": "OpenDrobo SSH (Dropbear)", "version": "2018.76", "running": caps["ssh_open"], "description": "Built-in Custom FW v2/v3 persistent Admin SSH + vxsh"},
            {"name": "Samba File Sharing", "version": "4.4.16", "running": True, "description": "Built-in SMB/CIFS file server"},
        ],
        "panel": {
            "bays": ["green", "green", "green", "amber", "off"],
            "blue_mask": 0b0000011111,
            "power": "green",
            "activity": caps["v2_activity"],
            "brightness": 26,
            "label": f"{fw_info['label']}",
        },
    }
    demo_st["beyondraid"] = build_beyondraid_profile(demo_st)
    return demo_st


# Cache last known firmware capabilities per host so backend gating works cleanly!
_HOST_CAPS_LOCK = threading.Lock()
_HOST_CAPS: dict[str, dict[str, bool]] = {}


def _cache_caps(host: str, caps: dict[str, bool]) -> None:
    with _HOST_CAPS_LOCK:
        _HOST_CAPS[host.lower()] = dict(caps)


def _get_caps_for_host(host: str) -> dict[str, bool]:
    key = host.strip().lower()
    if drobo_das.is_das_target(host):
        norm = drobo_das.normalize_das_path(host)
        if norm == "demo-5d-v3":
            return drobo_das.make_demo_5d_status(custom_v3=True)["capabilities"]
        if norm == "demo-5d":
            return drobo_das.make_demo_5d_status(custom_v3=False)["capabilities"]
        with _HOST_CAPS_LOCK:
            if key in _HOST_CAPS:
                return dict(_HOST_CAPS[key])
            das_key = f"das://{norm.lower()}"
            if das_key in _HOST_CAPS:
                return dict(_HOST_CAPS[das_key])
        st = fetch_full_status(host)
        return st["capabilities"]
    if key.startswith("demo"):
        return make_demo_status(key)["capabilities"]
    with _HOST_CAPS_LOCK:
        if key in _HOST_CAPS:
            return dict(_HOST_CAPS[key])
    # Live probe if not yet cached
    st = fetch_full_status(host)
    return st["capabilities"]


def fetch_full_status(host: str, timeout: float = 6.0) -> dict[str, Any]:
    """Query a real Drobo 5N (LAN) OR Drobo 5D / DAS (local USB 3.0 / Thunderbolt SCSI)."""
    host = host.strip()
    if not host:
        raise ValueError("Please enter a Drobo 5N IP address, a DAS path (das://\\\\.\\PhysicalDriveN), or pick a Demo mode.")
    if drobo_das.is_das_target(host):
        st = drobo_das.fetch_das_status(host)
        raw_tel = st.pop("_raw_das_telemetry", {}) or {}
        if raw_tel.get("batt"):
            st["battery"] = parse_batt_state(raw_tel["batt"])
        if raw_tel.get("temps"):
            st["temps"] = parse_pmu_temps(raw_tel["temps"])
            if st["temperature_c"] is None and st["temps"].get("max_c") is not None:
                st["temperature_c"] = st["temps"]["max_c"]
        if raw_tel.get("batt_hist"):
            st["history"]["battery_mv"] = parse_numeric_history(raw_tel["batt_hist"])
        if raw_tel.get("cpu_hist"):
            st["history"]["cpu_c"] = parse_numeric_history(raw_tel["cpu_hist"])
        st["beyondraid"] = build_beyondraid_profile(
            st,
            live_capacity_raw=raw_tel.get("capacity", ""),
            live_partitions_raw=raw_tel.get("partitions", ""),
        )
        _cache_caps(host, st["capabilities"])
        _cache_caps(st["host"], st["capabilities"])
        return st
    if host.lower() in ("demo", "demo-stock", "demo-v1", "demo-v2", "demo-v3", "demo-b810n", "demo-b1200i"):
        demo = make_demo_status(host)
        _cache_caps(host, demo["capabilities"])
        return demo
    if host.lower() in ("demo-droboshare", "demo-sled"):
        demo_ds = make_demo_droboshare_status()
        _cache_caps(host, demo_ds["capabilities"])
        return demo_ds

    update: dict[str, Any] = {}
    sysinfo: dict[str, Any] = {}
    network: dict[str, str] = {}
    shares: list[dict[str, Any]] = []
    apps: list[dict[str, Any]] = []
    caps = {"cmd51": False, "v2_bays": False, "v2_activity": False, "v3": False, "ssh_open": False}
    battery: dict[str, Any] = {}
    temps: dict[str, Any] = {}
    history: dict[str, list[float]] = {"battery_mv": [], "cpu_c": []}
    live_cap_raw = ""
    live_part_raw = ""

    caps["ssh_open"] = leds.probe_tcp_port(host, 22, timeout=1.2)
    src_ip = leds._local_ip_for(host)
    src_addr = (src_ip, 0) if src_ip else None

    pkt = leds.build_discovery_packet()
    ds_pkt = ds_client.build_udp_announce(src_ip or "127.0.0.1", 5000, flags=0x00000003)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
        udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if src_ip:
            try:
                udp.bind((src_ip, 0))
            except OSError:
                pass
        subnet_bcast = src_ip.rsplit(".", 1)[0] + ".255" if src_ip else "192.168.1.255"
        for _ in range(3):
            for dst in ("255.255.255.255", subnet_bcast, host):
                try:
                    udp.sendto(pkt, (dst, 5002))
                    udp.sendto(ds_pkt, (dst, 5002))
                except OSError:
                    pass
            time.sleep(0.12)

    notify = socket.create_connection((host, 5000), timeout=timeout, source_address=src_addr)
    notify.settimeout(timeout)
    cmd_sock: socket.socket | None = None
    saw_binary_esainfo = False
    try:
        for _ in range(6):
            fr = vitals.read_frame(notify)
            if fr and fr[3].startswith(b"ESAINFO"):
                saw_binary_esainfo = True
                break
            if fr and b"<ESATMUpdate>" in fr[3]:
                update = vitals.parse_esaupdate(fr[3])
                break
        if saw_binary_esainfo or not update:
            notify.close()
            notify = None  # type: ignore[assignment]
            ds_st = fetch_droboshare_status(host, timeout=timeout, ssh_open=caps["ssh_open"])
            if ds_st is not None:
                _cache_caps(host, ds_st["capabilities"])
                return ds_st
            if saw_binary_esainfo:
                raise RuntimeError(f"DroboShare binary ESAINFO detected on {host}, but TCP 5001 session failed.")
            # Re-open notify if non-DroboShare device simply timed out on XML
            notify = socket.create_connection((host, 5000), timeout=timeout, source_address=src_addr)
            notify.settimeout(timeout)
        esaid = update.get("serial", "")

        cmd_sock = socket.create_connection((host, 5001), timeout=timeout, source_address=src_addr)
        cmd_sock.settimeout(timeout)
        cmd_sock.sendall(leds.build_login_frame(esaid))
        for _ in range(4):
            fr = vitals.read_frame(cmd_sock)
            if fr and fr[1] == 0x87:
                break

        def _bin_cmd(msg_type: int, payload: bytes) -> bytes:
            assert cmd_sock is not None
            frame = b"DRINETTM" + bytes([msg_type & 0xFF, 0x01, 0x00, 0x00]) + struct.pack(">I", len(payload)) + payload
            cmd_sock.sendall(frame)
            want = (msg_type | 0x80) & 0xFF
            for _ in range(6):
                fr2 = vitals.read_frame(cmd_sock)
                if fr2 is None:
                    return b""
                if fr2[1] == want:
                    return fr2[3]
            return b""

        def _tmcmd(cmd_id: int, inner: str = "", want: bytes | None = None) -> bytes:
            assert cmd_sock is not None
            cmd_sock.sendall(leds.build_tmcmd_frame(cmd_id, inner_xml=inner, esaid=esaid))
            for _ in range(6):
                fr2 = vitals.read_frame(cmd_sock)
                if fr2 is None:
                    return b""
                if fr2[1] == 0x8A and fr2[3]:
                    if want is None or want in fr2[3]:
                        return fr2[3]
            return b""

        upd_model_low = (update.get("model") or "").lower()
        upd_fw = (update.get("firmware") or "").strip()
        is_legacy_bin_nas = (
            "b800fs" in upd_model_low
            or "profs" in upd_model_low
            or "drobo fs" in upd_model_low
            or any(tag in upd_fw for tag in ("7.38.", "7.32.", "7.29."))
            or upd_fw.startswith(("2.1.", "1.2."))
        )

        if is_legacy_bin_nas:
            # Drobo B800fs (nasd-fugi 2.1.8) & Drobo FS (nasd 1.2.7) speak binary DRINETTM
            # SledCommandThread opcodes (msg_type=0x03) on TCP 5001 instead of XML <TMCmd> (0x0A)!
            b_net = _bin_cmd(0x03, b"\x18")
            if b_net:
                network = vitals.parse_networkconfig(b_net)
            b_apps = _bin_cmd(0x03, b"\x21")
            if b_apps and b"<DroboApps" in b_apps:
                apps = vitals.parse_droboapps(b_apps)
            b_sh = _bin_cmd(0x03, b"\x19")
            if b_sh:
                shares = parse_shares_config(b_sh)
        else:
            b61 = _tmcmd(61)
            if b61:
                sysinfo = vitals.parse_sysinfo(b61)
            b30 = _tmcmd(30, "<Params><Network>Network</Network></Params>")
            if b30:
                network = vitals.parse_networkconfig(b30)
            b77 = _tmcmd(77)
            if b77 and b"<DroboApps" in b77:
                apps = vitals.parse_droboapps(b77)
            b81 = _tmcmd(81)
            if b81:
                shares = parse_shares_config(b81)

            # Probe OpenDrobo Custom FW v1 / v2 / v3 capabilities
            b51 = _tmcmd(51, "<Params><ESACommand>ledman</ESACommand></Params>")
            s51 = b51.decode("utf-8", "replace")
            if "showLEDCommandHandler" in s51 or "LEDMan" in s51 or "<Result>0</Result>" in s51:
                caps["cmd51"] = True
                lt = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>ledtest</ESACommand></Params>").decode("utf-8", "replace")
                )
                if "[ODP-CF-VIRTUAL-LEGACY-RO]" in lt:
                    caps["virtual_legacy_ro"] = True
                    caps["v3"] = True
                    caps["v2_bays"] = True
                    caps["v2_activity"] = True
                elif "[ODP-CF-VIRTUAL]" in lt:
                    caps["virtual_obr1"] = True
                    caps["v3"] = True
                    caps["v2_bays"] = True
                    caps["v2_activity"] = True
                elif "[ODP-CF" in lt:
                    caps["v3"] = True
                    caps["v2_bays"] = True
                    caps["v2_activity"] = True
                elif "[v3]" in lt:
                    caps["v3"] = True
                    caps["v2_bays"] = True
                    caps["v2_activity"] = ("hex14" in lt) or ("bays <hex" in lt)
                elif "[v2]" in lt or "bays <hex" in lt:
                    caps["v2_bays"] = True
                    caps["v2_activity"] = ("hex14" in lt) or ("bays <hex" in lt)

                batt_txt = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>showBattState</ESACommand></Params>").decode("utf-8", "replace")
                )
                if batt_txt:
                    battery = parse_batt_state(batt_txt)

                temp_txt = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>showPMUTemps</ESACommand></Params>").decode("utf-8", "replace")
                )
                if temp_txt:
                    temps = parse_pmu_temps(temp_txt)

                bh_txt = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>batVoltHistory</ESACommand></Params>").decode("utf-8", "replace")
                )
                if bh_txt:
                    history["battery_mv"] = parse_numeric_history(bh_txt)

                ch_txt = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>cpuTempHistory</ESACommand></Params>").decode("utf-8", "replace")
                )
                if ch_txt:
                    history["cpu_c"] = parse_numeric_history(ch_txt)

                live_cap_raw = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>capacity</ESACommand></Params>").decode("utf-8", "replace")
                )
                live_part_raw = leds.extract_result_details(
                    _tmcmd(51, "<Params><ESACommand>partitions</ESACommand></Params>").decode("utf-8", "replace")
                )
    finally:
        for sk in (cmd_sock, notify):
            if sk is not None:
                try:
                    sk.close()
                except OSError:
                    pass

    _cache_caps(host, caps)
    raw_slots = update.get("slots", [])
    detected_model = update.get("model") or ("Drobo B800fs" if len(raw_slots) == 8 else "Drobo 5N")
    fw_info = classify_firmware(caps, firmware_version=update.get("firmware") or "", model=detected_model)

    cap_total = int(update.get("cap_total", 0) or 0)
    cap_used = int(update.get("cap_used", 0) or 0)
    cap_free = int(update.get("cap_free", 0) or 0)
    cap_pct = round((cap_used / cap_total) * 100.0, 1) if cap_total else 0.0
    blue_count = round(cap_pct / 10.0) if cap_total else 0

    clean_slots = [
        {
            "slot": s.get("slot", str(i)),
            "health": vitals.disk_state_label(s.get("disk_state", ""), s.get("status", "")),
            "make": s.get("make", ""),
            "serial": s.get("serial", ""),
            "fw": s.get("fw", ""),
            "capacity": int(s.get("capacity", 0) or 0),
            "temp_c": s.get("temp_C") or s.get("temp_c", ""),
            "errors": s.get("errors", "0"),
            "ssd_life": s.get("ssd_life", ""),
            "disk_type": s.get("disk_type", ""),
        }
        for i, s in enumerate(raw_slots)
    ]

    uptime_s = int(sysinfo["uptime_s"]) if sysinfo.get("uptime_s") else None
    result_st: dict[str, Any] = {
        "ok": True,
        "demo": False,
        "transport": "nas",
        "host": host,
        "model": detected_model,
        "name": update.get("name") or "Drobo",
        "serial": (update.get("serial") or "").upper(),
        "firmware": update.get("firmware") or "?",
        "firmware_info": fw_info,
        "health": vitals.overall_health(update) if update else "Connected",
        "uptime": _fmt_uptime(uptime_s) if uptime_s is not None else "?",
        "temperature_c": int(sysinfo["temperature_C"]) if sysinfo.get("temperature_C") else temps.get("max_c"),
        "cap_total": cap_total,
        "cap_used": cap_used,
        "cap_free": cap_free,
        "cap_pct": cap_pct,
        "relayout_count": int(update.get("relayout_count", 0) or 0),
        "capabilities": caps,
        "network": network or {"IP Address": host},
        "battery": battery,
        "temps": temps,
        "history": history,
        "slots": clean_slots,
        "shares": shares,
        "apps": apps,
        "panel": {
            "bays": _bay_colors_from_slots(raw_slots, model=detected_model),
            "blue_mask": leds._blue_bar(blue_count),
            "power": "green",
            "activity": False,
            "brightness": 25,
            "label": fw_info["label"],
        },
    }
    result_st["beyondraid"] = build_beyondraid_profile(
        result_st,
        live_capacity_raw=live_cap_raw,
        live_partitions_raw=live_part_raw,
    )
    return result_st


def _list_droboshare_tds_images() -> list[dict[str, Any]]:
    """Discover ready-to-flash OpenDrobo custom `.tds` images in `devices/droboshare/custom-firmware/`."""
    out: list[dict[str, Any]] = []
    base_dir = _REPO_ROOT / "devices" / "droboshare" / "custom-firmware"
    if not base_dir.is_dir():
        return out
    for p in sorted(base_dir.rglob("*.tds"), key=lambda x: (0 if "UNIVERSAL_DAS" in x.name.upper() else 1, x.name)):
        rel = str(p.relative_to(_REPO_ROOT)).replace("\\", "/")
        is_univ = "UNIVERSAL_DAS" in p.name.upper()
        out.append(
            {
                "name": p.name,
                "rel_path": rel,
                "size": p.stat().st_size,
                "universal_das": is_univ,
                "desc": (
                    "Universal Drobo DAS (5D/5D3/5C/Gen3/Mini/S/Pro/Gen2/Gen1) + Persistent SSH + Hardened"
                    if is_univ
                    else "Stock sledd + Persistent SSH + Hardened (locked empty user + zero phone-home)"
                ),
            }
        )
    return out


def _build_droboshare_status_dict(
    info: ds_client.DroboShareInfo,
    *,
    ssh_open: bool = False,
    demo: bool = False,
) -> dict[str, Any]:
    cfg = info.config or {}
    net_map: dict[str, str] = {"IP Address": str(cfg.get("ip") or info.host)}
    if cfg.get("ip_mode"):
        net_map["IP Mode"] = str(cfg["ip_mode"]).upper()
    if cfg.get("netmask"):
        net_map["Subnet Mask"] = str(cfg["netmask"])
    if cfg.get("gateway"):
        net_map["Gateway"] = str(cfg["gateway"])
    if cfg.get("netbios_name"):
        net_map["NetBIOS Name"] = str(cfg["netbios_name"])
    if cfg.get("workgroup"):
        net_map["Workgroup"] = str(cfg["workgroup"])
    net_map["Protocol"] = "Binary DRINETTM v1 (TCP 5000/5001 + UDP 5002)"
    net_map["SoC / RAM / Flash"] = "Marvell 88F5182-A2 500MHz • 128 MiB DDR (2×64 MiB) • 16 MiB NOR"

    fw_label = (
        "OpenDrobo DroboShare Custom FW (SSH Open)"
        if ssh_open
        else f"DroboShare Stock v{info.firmware} (Binary Sled)"
    )
    fw_info = {
        "tier": "droboshare_custom" if ssh_open else "droboshare_stock",
        "label": fw_label,
        "short_badge": "DS-SSH" if ssh_open else "SLED",
        "is_custom": bool(ssh_open),
        "firmware_version": info.firmware,
        "summary": (
            f"DroboShare ('Sled') detected natively via binary DRINETTM protocol (ESAID {info.esaid})! "
            + (
                "Persistent Dropbear SSH (TCP 22) is OPEN! You can also OTA-flash .tds firmware straight from the SSH & Firmware tab."
                if ssh_open
                else "No old Drobo Dashboard 1.6.8 needed! Open the SSH & Firmware tab to 1-click OTA flash DS-ODP-CF-SSH+UNIVERSAL_DAS.tds (adds SSH + unlocks Drobo 5D/Mini/Gen3/5C/5D3/S/Pro!)."
            )
        ),
        "features": {
            "led_shows_basic": False,
            "led_bays": False,
            "led_activity": False,
            "v3_hardened": bool(ssh_open),
            "pmu_telemetry": False,
            "vxworks_console": False,
            "readonly_cli": False,
            "admin_ssh": bool(ssh_open),
            "droboshare_ota": True,
            "droboshare_universal_das": bool(ssh_open),
        },
    }
    caps = {
        "cmd51": False,
        "v2_bays": False,
        "v2_activity": False,
        "v3": False,
        "ssh_open": bool(ssh_open),
        "droboshare": True,
    }
    return {
        "ok": True,
        "demo": demo,
        "transport": "droboshare",
        "host": info.host,
        "model": "DroboShare",
        "name": str(cfg.get("netbios_name") or "DroboShare"),
        "serial": info.serial or info.esaid,
        "firmware": info.firmware,
        "firmware_info": fw_info,
        "health": (
            f"DroboShare Online ({len(info.attached_drobos)} USB Drobo attached)"
            if info.attached_drobos
            else "DroboShare Online (Standalone — Ready for USB Drobo)"
        ),
        "uptime": "Marvell Orion-2 Linux 2.6.12.6",
        "temperature_c": None,
        "cap_total": 0,
        "cap_used": 0,
        "cap_free": 0,
        "cap_pct": 0.0,
        "relayout_count": 0,
        "capabilities": caps,
        "network": net_map,
        "battery": {},
        "temps": {},
        "history": {"battery_mv": [], "cpu_c": []},
        "slots": [],
        "shares": [],
        "apps": [],
        "droboshare": {
            **info.to_dict(),
            "ssh_open": bool(ssh_open),
            "ssh_cmd": (
                f"ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 "
                f"-o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa root@{info.host}"
            ),
            "tds_images": _list_droboshare_tds_images(),
        },
        "panel": {
            "bays": ["off"] * 5,
            "blue_mask": 0x001 if info.attached_drobos else 0x000,
            "power": "green",
            "activity": False,
            "brightness": 25,
            "label": fw_label,
        },
        "beyondraid": {
            "layout_version": "DroboShare Sled (USB -> 1GbE)",
            "silo": "USB 2.0 Host Bridge (Marvell 88F5182-A2 • 128 MiB DDR • 16 MiB NOR)",
            "origin_device": "DroboShare ('Sled') — Zero MSP430 PMU / Zero 18650 Battery (Brownout-Immune!)",
            "pack_state": "Standalone Sled" if info.is_standalone else f"{len(info.attached_drobos)} USB Drobo(s) Attached",
            "redundancy_mode": "Provided by attached USB Drobo DAS",
            "raw_total_bytes": 0,
            "protected_usable_bytes": 0,
            "reserved_expansion_bytes": 0,
            "msata_status": "Not applicable (DroboShare uses 16 MiB Spansion S29GL128P Parallel NOR Flash)",
            "active_raid_modes": "USB DAS Pass-Through (NTFS via Paragon ufsd.ko / HFS+ / ext3 / FAT32)",
            "filesystem": "NTFS (ufsd.ko) / HFS+ / ext3 / FAT32",
            "alignment": "Linux 2.6.12.6 CONFIG_LBD=y (64-bit LBA) + CONFIG_EFI_PARTITION=y (GPT)",
            "max_lun_bytes": 16 * (1024 ** 4),
            "protection_bytes": 0,
            "direct_hardware_targets": [
                "Stock v1.1.2: Drobo Gen1 (19b9:0000) & Drobo Gen2 (19b9:4d10)",
                "DS-ODP-CF-SSH+UNIVERSAL_DAS.tds: ALL 19b9:* Drobo DAS (5D, 5D3, 5C, Gen3, Mini, 8D, S, Pro, Gen2, Gen1)!",
            ],
            "opendrobo_recovery": "Open SSH & Firmware tab to 1-click OTA flash DS-ODP-CF-SSH+UNIVERSAL_DAS.tds straight over LAN (no official Dashboard 1.6.8 needed!).",
            "incompatible_hardware": [
                "Official Drobo Dashboard 3.x dropped binary DRINETTM v1 Sled support — OpenDrobo Web Dashboard replaces it natively!",
                "Single-slot /dev/mtdblock0 kernel flash: never unplug power during the ~30s .tds OTA update reboot.",
            ],
            "accepted_source_layouts": ["19b9:0000 (Gen1)", "19b9:4d10 (Gen2)", "19b9:* (Universal DAS CF)"],
            "tier_lines": [],
        },
    }


def make_demo_droboshare_status() -> dict[str, Any]:
    info = ds_client.DroboShareInfo(
        host="demo-droboshare",
        esaid="netesafake#TDA091660649",
        serial="TDA091660649",
        firmware="1.1.2",
        ds_features=0xF4000000,
        ds_feature_names=["DROBO_NAMING_RESET_DROBO", "DROBOAPPS", "GEN_COMMAND", "VOLUME_RENAME", "SINGLE_LUN_FORMAT"],
        is_standalone=True,
        attached_drobos=[],
        config={"ip": "192.168.0.3", "ip_mode": "dhcp", "netmask": "255.255.255.0", "gateway": "192.168.0.1", "netbios_name": "DroboShare", "workgroup": "WORKGROUP"},
    )
    return _build_droboshare_status_dict(info, ssh_open=False, demo=True)


def fetch_droboshare_status(host: str, *, timeout: float = 4.0, ssh_open: bool | None = None) -> dict[str, Any] | None:
    """Connect to a DroboShare via native binary `DRINETTM` v1 protocol and return Web Dashboard status."""
    try:
        with ds_client.DroboShareClient(host, timeout=timeout) as cli:
            assert cli.info is not None
            is_ssh = leds.probe_tcp_port(host, 22, timeout=1.0) if ssh_open is None else ssh_open
            return _build_droboshare_status_dict(cli.info, ssh_open=is_ssh, demo=False)
    except Exception:  # noqa: BLE001
        return None


def _local_private_ipv4s() -> list[str]:
    """Return all unique local private LAN IPv4 addresses (so Windows WSL/Hyper-V NICs don't hide real LAN)."""
    ips: list[str] = []
    hint = _lan_ip_hint()
    if hint and hint != "127.0.0.1":
        ips.append(hint)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip_s = str(info[4][0])
            try:
                addr = ipaddress.IPv4Address(ip_s)
            except ValueError:
                continue
            if addr.is_private and not addr.is_loopback and not addr.is_link_local and ip_s not in ips:
                ips.append(ip_s)
    except OSError:
        pass
    return ips or ["192.168.1.1"]


def scan_lan_for_drobos(subnet_hint: str = "", timeout: float = 0.65) -> list[dict[str, str]]:
    """Fast parallel TCP port 5000 probe across local /24 subnet(s) to discover Drobo NAS & DroboShare units."""
    seed_ips = [subnet_hint.strip()] if subnet_hint.strip() else _local_private_ipv4s()
    nets: list[tuple[str, ipaddress.IPv4Network]] = []
    seen_nets: set[str] = set()
    for base_ip in seed_ips:
        try:
            net = ipaddress.ip_network(f"{base_ip}/24", strict=False)
        except ValueError:
            continue
        k = str(net)
        if k not in seen_nets:
            seen_nets.add(k)
            nets.append((base_ip, net))
    if not nets:
        return []

    # Send BOTH 5N/5N2/B800fs XML discovery AND DroboShare flags=0x03 UDP 5002 discovery bursts on each subnet!
    for base_ip, net in nets:
        try:
            pkt = leds.build_discovery_packet()
            ds_pkt = ds_client.build_udp_announce(base_ip, 5000, flags=0x00000003)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                try:
                    udp.bind((base_ip, 0))
                except OSError:
                    pass
                for p in (pkt, ds_pkt):
                    udp.sendto(p, ("255.255.255.255", 5002))
                    udp.sendto(p, (str(net.broadcast_address), 5002))
        except OSError:
            pass

    found: list[dict[str, str]] = []
    seen_found: set[str] = set()

    def _check(ip_str: str) -> dict[str, str] | None:
        try:
            with socket.create_connection((ip_str, 5000), timeout=timeout) as s:
                s.settimeout(1.8)
                for _ in range(4):
                    fr = vitals.read_frame(s)
                    if fr is None:
                        break
                    if fr[3].startswith(b"ESAINFO"):
                        esa = ds_client.parse_esainfo(fr[3])
                        return {
                            "ip": ip_str,
                            "model": "DroboShare",
                            "name": "DroboShare",
                            "serial": str(esa.get("serial") or "").upper(),
                            "firmware": str(esa.get("firmware") or "1.1.2"),
                        }
                    if b"<ESATMUpdate>" in fr[3]:
                        upd = vitals.parse_esaupdate(fr[3])
                        return {
                            "ip": ip_str,
                            "model": upd.get("model") or "Drobo NAS",
                            "name": upd.get("name") or "Drobo",
                            "serial": (upd.get("serial") or "").upper(),
                            "firmware": upd.get("firmware") or "?",
                        }
        except Exception:  # noqa: BLE001
            return None
        return None

    hosts = [str(ip) for _, net in nets[:3] for ip in net.hosts()]
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as ex:
        for res in ex.map(_check, hosts):
            if res is not None and res["ip"] not in seen_found:
                seen_found.add(res["ip"])
                found.append(res)
    return found


# ---------------------------------------------------------------------------
# Full 17-Model Firmware Catalog, Verifier & Custom v1/v2/v3 Builder (Never Auto-Flashes!)
# ---------------------------------------------------------------------------

def _discover_archive_root() -> Path | None:
    """Locate optional read-only local firmware archive via OPENDROBO_ARCHIVE_DIR or sibling DroboApps_Full dir."""
    env_dir = os.environ.get("OPENDROBO_ARCHIVE_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        if p.is_dir():
            return p
    for cand in (
        _REPO_ROOT.parent / "DroboApps_Full",
        *_REPO_ROOT.parent.glob("*/Software and firmware/DroboApps_Full*"),
        *_REPO_ROOT.parent.glob("DroboApps_Full*"),
    ):
        if cand.is_dir():
            return cand
    return None


_ARCHIVE_ROOT: Path | None = _discover_archive_root()

# All 17 Drobo device categories mapped to repo dirs & optional read-only DroboApps_Full archive dirs
DROBO_DEVICE_SPECS: list[dict[str, Any]] = [
    {"id": "5n", "name": "Drobo 5N", "family": "NAS", "bays": 5, "custom_build": True, "repo_dir": "devices/drobo-5n/firmware", "archive_dir": "5NFirmware", "known_versions": ["4.2.1", "4.1.2", "3.5.13", "3.5.7", "3.5.6", "3.3.0", "3.2.3", "3.2.2", "3.2.1", "3.2.0", "3.1.1"], "pulled_versions": ["4.3.0", "4.3.1"]},
    {"id": "5d", "name": "Drobo 5D", "family": "DAS", "bays": 5, "custom_build": False, "repo_dir": "devices/drobo-5d/firmware", "archive_dir": "5DFirmware", "known_versions": ["4.2.3", "4.2.1", "4.1.3", "3.5.4", "3.5.3", "3.2.2"], "pulled_versions": []},
    {"id": "5n2", "name": "Drobo 5N2", "family": "NAS", "bays": 5, "custom_build": False, "repo_dir": "", "archive_dir": "5N2Firmware", "known_versions": ["4.2.2", "4.0.2"], "pulled_versions": ["4.3.0", "4.3.1"]},
    {"id": "5d3", "name": "Drobo 5D3", "family": "DAS", "bays": 5, "custom_build": False, "repo_dir": "", "archive_dir": "5D3Firmware", "known_versions": ["4.2.3", "4.2.1"], "pulled_versions": []},
    {"id": "5c", "name": "Drobo 5C", "family": "DAS", "bays": 5, "custom_build": False, "repo_dir": "", "archive_dir": "5CFirmware", "known_versions": ["4.2.3", "4.2.1", "4.1.4", "4.1.2", "3.5.5", "3.5.4"], "pulled_versions": []},
    {"id": "mini", "name": "Drobo Mini", "family": "DAS", "bays": 4, "custom_build": False, "repo_dir": "", "archive_dir": "MiniFirmware", "known_versions": ["3.5.5", "3.5.4", "3.5.2", "3.5.1", "3.5.0", "3.2.2", "3.2.1", "3.2.0", "3.1.1", "3.0.10"], "pulled_versions": []},
    {"id": "gen3", "name": "Drobo Gen3 (4-Bay)", "family": "DAS", "bays": 4, "custom_build": False, "repo_dir": "", "archive_dir": "Gen3Firmware", "known_versions": ["4.2.3", "4.2.1", "4.1.4", "4.1.2", "4.1.1", "3.5.5", "3.2.2", "3.2.1", "3.2.0", "3.1.1", "3.1.0"], "pulled_versions": []},
    {"id": "8d", "name": "Drobo 8D", "family": "DAS", "bays": 8, "custom_build": False, "repo_dir": "", "archive_dir": "8DFirmware", "known_versions": ["4.2.3"], "pulled_versions": []},
    {"id": "b810n", "name": "Drobo B810n", "family": "NAS", "bays": 8, "custom_build": False, "repo_dir": "", "archive_dir": "B810NFirmware", "known_versions": ["4.2.2", "3.5.6"], "pulled_versions": ["4.3.0", "4.3.1"]},
    {"id": "b810i", "name": "Drobo B810i", "family": "SAN", "bays": 8, "custom_build": False, "repo_dir": "", "archive_dir": "B810iFirmware", "known_versions": ["2.0.1", "2.0.0", "1.3.5", "1.3.3", "1.3.1"], "pulled_versions": []},
    {"id": "b1200i", "name": "Drobo B1200i", "family": "SAN", "bays": 12, "custom_build": False, "repo_dir": "", "archive_dir": "B1200iFirmware", "known_versions": ["1.3.7", "1.2.0"], "pulled_versions": []},
    {"id": "fs", "name": "Drobo FS", "family": "NAS", "bays": 5, "custom_build": False, "repo_dir": "", "archive_dir": "DroboFSFirmware", "known_versions": ["1.2.7"], "pulled_versions": []},
    {"id": "b800fs", "name": "Drobo B800fs / ProFS", "family": "NAS", "bays": 8, "custom_build": False, "repo_dir": "", "archive_dir": "B800FS-ProFSFirmware", "known_versions": ["2.1.8", "2.1.6"], "pulled_versions": []},
    {"id": "b800i", "name": "Drobo B800i / Elite", "family": "SAN", "bays": 8, "custom_build": False, "repo_dir": "", "archive_dir": "B800i-EliteFirmware", "known_versions": ["2.0.6", "2.0.5"], "pulled_versions": []},
    {"id": "pro", "name": "DroboPro", "family": "DAS/SAN", "bays": 8, "custom_build": False, "repo_dir": "", "archive_dir": "DroboProFirmware", "known_versions": ["1.2.3"], "pulled_versions": []},
    {"id": "s", "name": "Drobo S", "family": "DAS", "bays": 5, "custom_build": False, "repo_dir": "", "archive_dir": "DroboSFirmware", "known_versions": ["2.1.5"], "pulled_versions": []},
    {"id": "gen2", "name": "Drobo Gen2", "family": "DAS", "bays": 4, "custom_build": False, "repo_dir": "", "archive_dir": "Gen2Firmware", "known_versions": ["1.4.2"], "pulled_versions": []},
]


def _extract_ver_from_name(name: str) -> str:
    m = re.search(r"(\d+)[.-](\d+)[.-](\d+)", name)
    return f"{m.group(1)}.{m.group(2)}.{m.group(3)}" if m else name


def build_device_firmware_catalog() -> list[dict[str, Any]]:
    """Return all 17 Drobo device categories & their discovered local/archive official firmwares (blocking 4.3.x)."""
    catalog: list[dict[str, Any]] = []
    for spec in DROBO_DEVICE_SPECS:
        pulled = set(spec["pulled_versions"])
        fw_by_ver: dict[str, dict[str, Any]] = {}

        # 1. Scan repository devices/<model>/firmware/ first (preferred local .tdf files)
        if spec["repo_dir"]:
            rdir = _REPO_ROOT / spec["repo_dir"]
            if rdir.is_dir():
                for p in sorted(rdir.rglob("*.tdf")):
                    ver = p.parent.name if re.match(r"^\d+\.\d+\.\d+$", p.parent.name) else _extract_ver_from_name(p.name)
                    is_bad = ver in pulled
                    fw_by_ver[ver] = {
                        "version": ver,
                        "name": p.name,
                        "rel_path": str(p.relative_to(_REPO_ROOT)).replace("\\", "/"),
                        "source": "repo",
                        "size": p.stat().st_size,
                        "pulled_bad": is_bad,
                        "buildable": bool(
                            spec["custom_build"]
                            and not is_bad
                            and ((spec["id"] == "5n" and ver == "4.2.1") or (spec["id"] == "5d" and ver == "4.2.3"))
                        ),
                        "verifiable": True,
                    }

        # 2. Also scan optional read-only sibling DroboApps_Full archive (.zip / .tdf) if present!
        if spec["archive_dir"] and _ARCHIVE_ROOT is not None and _ARCHIVE_ROOT.is_dir():
            adir = _ARCHIVE_ROOT / spec["archive_dir"]
            if adir.is_dir():
                for zp in sorted(adir.glob("*.zip")):
                    ver = _extract_ver_from_name(zp.name)
                    if ver in fw_by_ver:
                        continue
                    is_bad = ver in pulled
                    member = ""
                    try:
                        with zipfile.ZipFile(zp) as zf:
                            tdfs = [n for n in zf.namelist() if n.lower().endswith(".tdf")]
                            if tdfs:
                                member = tdfs[0]
                    except Exception:  # noqa: BLE001
                        pass
                    fw_by_ver[ver] = {
                        "version": ver,
                        "name": Path(member).name if member else zp.name,
                        "rel_path": f"archive::{spec['archive_dir']}/{zp.name}::{member}" if member else "",
                        "source": "archive_zip",
                        "size": zp.stat().st_size,
                        "pulled_bad": is_bad,
                        "buildable": False,
                        "verifiable": bool(member),
                    }

        # 3. Ensure every known release version is represented in the catalog even on clean GitHub clones
        for ver in spec["known_versions"] + spec["pulled_versions"]:
            if ver not in fw_by_ver:
                is_bad = ver in pulled
                fw_by_ver[ver] = {
                    "version": ver,
                    "name": f"Official {spec['name']} {ver}",
                    "rel_path": "",
                    "source": "catalog",
                    "size": 0,
                    "pulled_bad": is_bad,
                    "buildable": False,
                    "verifiable": False,
                }

        def _vkey(item: dict[str, Any]) -> tuple[int, tuple[int, ...]]:
            parts = tuple(int(x) for x in re.findall(r"\d+", item["version"]))
            return (0 if not item["pulled_bad"] else 1, tuple(-x for x in parts))

        catalog.append(
            {
                "id": spec["id"],
                "name": spec["name"],
                "family": spec["family"],
                "bays": spec["bays"],
                "custom_build": spec["custom_build"],
                "firmwares": sorted(fw_by_ver.values(), key=_vkey),
            }
        )
    return catalog


def list_local_firmwares() -> dict[str, list[dict[str, Any]]]:
    """List recommended known-good official 5N stock .tdf (`4.2.1` ONLY — 4.3.0/4.3.1 pulled!) and custom builds."""
    stocks: list[dict[str, Any]] = []
    customs: list[dict[str, Any]] = []
    fw_root = _REPO_ROOT / "devices" / "drobo-5n" / "firmware"
    # ONLY offer known-good 4.2.1! Never recommend or offer pulled/bad 4.3.0 / 4.3.1.
    for ver in ("4.2.1",):
        p = fw_root / ver / f"release.Drobo5N.{ver.replace('.', '-')}.tdf"
        if p.is_file():
            stocks.append({"version": ver, "name": p.name, "rel_path": str(p.relative_to(_REPO_ROOT)).replace("\\", "/"), "size": p.stat().st_size})
    for cfw_root in (
        _REPO_ROOT / "devices" / "drobo-5n" / "custom-firmware",
        _REPO_ROOT / "devices" / "drobo-5n2" / "custom-firmware",
        _REPO_ROOT / "devices" / "drobo-5d" / "custom-firmware",
        _REPO_ROOT / "devices" / "drobo-b800fs" / "custom-firmware",
        _REPO_ROOT / "devices" / "drobo-5n" / "pmu",
        _REPO_ROOT / "devices" / "drobo-5n2" / "pmu",
        _REPO_ROOT / "devices" / "drobo-5d" / "pmu",
    ):
        if cfw_root.is_dir():
            for p in sorted(cfw_root.rglob("*.tdf")):
                customs.append({"name": p.name, "rel_path": str(p.relative_to(_REPO_ROOT)).replace("\\", "/"), "size": p.stat().st_size})
    if BUILDS_DIR.is_dir():
        for p in sorted(BUILDS_DIR.glob("*.tdf")):
            customs.append({"name": p.name, "rel_path": str(p.relative_to(_REPO_ROOT)).replace("\\", "/"), "size": p.stat().st_size})
    das_stocks: list[dict[str, Any]] = []
    fw_5d = _REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.2.3" / "release.Drobo5D.4-2-3.tdf"
    if fw_5d.is_file():
        das_stocks.append({"version": "4.2.3", "model": "Drobo 5D", "name": fw_5d.name, "rel_path": str(fw_5d.relative_to(_REPO_ROOT)).replace("\\", "/"), "size": fw_5d.stat().st_size})
    return {"stock": stocks, "custom": customs, "das_stock": das_stocks}


def _load_tdf_bytes(rel_path: str) -> tuple[bytes, str]:
    """Read raw `.tdf` bytes from the repository or read-only sibling `DroboApps_Full` archive."""
    if rel_path.startswith("archive::"):
        if _ARCHIVE_ROOT is None:
            raise ValueError("No local firmware archive directory configured.")
        parts = rel_path.split("::", 2)
        if len(parts) != 3 or not parts[2].lower().endswith(".tdf"):
            raise ValueError("Invalid archive .tdf specifier.")
        zpath = (_ARCHIVE_ROOT / parts[1]).resolve()
        if not str(zpath).startswith(str(_ARCHIVE_ROOT.resolve())) or not zpath.is_file():
            raise ValueError("Archive .zip not found.")
        with zipfile.ZipFile(zpath) as zf:
            return zf.read(parts[2]), f"{parts[1]} -> {parts[2]}"

    target = (_REPO_ROOT / rel_path).resolve()
    if not str(target).startswith(str(_REPO_ROOT.resolve())) or not target.is_file() or target.suffix.lower() != ".tdf":
        raise ValueError("Invalid .tdf path inside repository.")
    return target.read_bytes(), rel_path


def verify_local_tdf(rel_path: str) -> dict[str, Any]:
    """Verify a `.tdf` inside the repo OR read-only inside a sibling `DroboApps_Full` `.zip` archive."""
    raw, label = _load_tdf_bytes(rel_path)
    ok, lines = tdf_pack.verify_tdf_bytes(raw)
    return {"ok": ok, "path": label, "size": len(raw), "report": lines}


def audit_local_tdf(rel_path: str) -> dict[str, Any]:
    """Run deep preflight audit on a `.tdf` (CRCs, 4.3.x blocklist, Tier 2 LE/BE JFFS2 hardening & PMU markers)."""
    raw, label = _load_tdf_bytes(rel_path)
    crc_ok, crc_lines = tdf_pack.verify_tdf_bytes(raw)
    hdr, segments = tdf_pack.parse_tdf(raw)
    seg_names = [tag for tag, *_ in segments]
    is_pulled_43 = bool(re.search(r"4[.-]3[.-][01]", label))

    lxfs_audit: dict[str, Any] | None = None
    lxfs_bytes: bytes | None = None
    for tag, rel_off, size, _flags, _bt, _crc in segments:
        if tag == "LXFS":
            start = tdf_pack.TDIH_HEADER_SIZE + rel_off
            lxfs_bytes = raw[start : start + size]
            break

    if lxfs_bytes:
        emul_dir = _REPO_ROOT / "tools" / "emulation"
        if str(emul_dir) not in sys.path:
            sys.path.insert(0, str(emul_dir))
        import tier2_rootfs_harness as t2  # noqa: E402

        lxfs_audit = t2.audit_rootfs_jffs2(lxfs_bytes)

    tdih_ver = int.from_bytes(hdr[4:8], "little") if isinstance(hdr, (bytes, bytearray)) and len(hdr) >= 8 else "?"
    checks = [
        f"Container & Segment CRCs : {'PASS' if crc_ok else 'FAIL'} ({len(segments)} segments: {', '.join(seg_names)})",
        f"Pulled 4.3.0/4.3.1 Guard : {'BLOCKED (PULLED BAD FIRMWARE!)' if is_pulled_43 else 'PASS (Not pulled 4.3.x)'}",
        f"Image Size               : {len(raw):,} bytes (TDIH v{tdih_ver})",
    ]
    if lxfs_audit is not None:
        checks.extend([
            f"Tier 2 JFFS2 Endianness  : {lxfs_audit['endian'].upper()}-ENDIAN ({lxfs_audit['total_paths']} paths)",
            f"Zero Phone-Home /etc/hosts: {'PASS (Drobo cloud domains sinkholed)' if lxfs_audit['zero_phone_home_hosts'] else 'Stock (not hardened)'}",
            f"/etc/opendrobo-release   : {'PRESENT' if lxfs_audit['has_opendrobo_release'] else 'Absent (stock rootfs)'}",
            f"Boot Cylon Script        : {'PRESENT (POSIX /bin/sh OK)' if lxfs_audit['has_boot_cylon_script'] else 'Absent'}",
        ])
        if lxfs_audit.get("has_b1200i_vxworks"):
            checks.append(f"B1200i MIPS BE Payload   : /vxWorks present | iSCSITgt.out={'present' if lxfs_audit.get('has_b1200i_iscsi') else 'absent'}")
        if lxfs_audit.get("opendrobo_release"):
            checks.append("--- /etc/opendrobo-release ---")
            checks.extend(lxfs_audit["opendrobo_release"].splitlines())
    else:
        checks.append("Linux Rootfs (LXFS)      : None (monolithic VxWorks DAS/SAN image — e.g. 5D / 5D3 / 5C / Mini / 8D)")

    return {
        "ok": bool(crc_ok and not is_pulled_43),
        "path": label,
        "size": len(raw),
        "crc_ok": crc_ok,
        "is_pulled_43": is_pulled_43,
        "segments": seg_names,
        "rootfs_audit": lxfs_audit,
        "summary_lines": checks,
        "crc_report": crc_lines,
    }


def build_custom_tdf_from_ui(
    base_version: str,
    variant: str = "v3",
    root_password: str = "opendrobo",
    enable_ssh: bool = True,
    device_id: str = "5n",
    boot_cylon: bool = True,
    boot_cylon_secs: int = 60,
    boot_delay_secs: int = 40,
) -> dict[str, Any]:
    dev = (device_id or "5n").strip().lower()
    if dev == "5d":
        raise ValueError(
            "NOTE: Prebuilt Drobo 5D `5D-ODP-CF-IMMORTAL_PMU` and `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE` .tdf images "
            "are live-verified and ready in `devices/drobo-5d/custom-firmware/`! Only the experimental 5D 17-LED RTP show "
            "builder remains paused for UART0 testing (see `devices/drobo-5d/custom-firmware/5D-ODP-CF-LED_SHOW_PAUSED/README.md`)."
        )
    if dev != "5n":
        raise ValueError(
            f"Custom .tdf building for device '{dev}' is not yet enabled (waiting on safe DOM backup & live UART verification). "
            "Currently Drobo 5N (4.2.1) is live-hardware verified for v1, v2 & v3 custom builds; use 'Verify Selected Firmware' for other models!"
        )
    if base_version != "4.2.1":
        raise ValueError(
            f"REFUSED: Base version '{base_version}' is not allowed! "
            "Drobo 4.3.0 and 4.3.1 were pulled by Drobo as verified bad releases — ONLY known-good Drobo 5N 4.2.1 is supported."
        )
    base_p = _REPO_ROOT / "devices" / "drobo-5n" / "firmware" / base_version / f"release.Drobo5N.{base_version.replace('.', '-')}.tdf"
    if not base_p.is_file():
        raise FileNotFoundError(f"Official stock base firmware not found: {base_p.name}")
    BUILDS_DIR.mkdir(parents=True, exist_ok=True)
    vtag = base_version.replace(".", "")
    if variant == "v1":
        out_p = BUILDS_DIR / f"custom_5n_{vtag}_v1_cmd51.tdf"
        info = leds.build_labmode_tdf(base_p, out_p)
    elif variant == "v3":
        if not root_password:
            raise ValueError("Root password cannot be empty for v3 (Hardened + Admin SSH).")
        suffix = "v3_hardened_cylon" if boot_cylon else "v3_hardened_nocylon"
        out_p = BUILDS_DIR / f"custom_5n_{vtag}_{suffix}.tdf"
        info = leds.build_v3_tdf(
            base_p,
            out_p,
            root_password=root_password,
            boot_cylon=bool(boot_cylon),
            boot_cylon_secs=max(5, min(600, int(boot_cylon_secs))),
        )
    else:
        if enable_ssh and not root_password:
            raise ValueError("Root password cannot be empty when SSH is enabled.")
        suffix = "v2_full_ssh" if enable_ssh else "v2_leds_only"
        out_p = BUILDS_DIR / f"custom_5n_{vtag}_{suffix}.tdf"
        info = leds.build_v2_tdf(base_p, out_p, root_password=root_password, enable_ssh=enable_ssh)
    return {
        "ok": True,
        "output_path": str(out_p),
        "rel_path": str(out_p.relative_to(_REPO_ROOT)).replace("\\", "/"),
        "size": out_p.stat().st_size,
        "sha256": info.get("sha256", ""),
        "verify_lines": info.get("verify_lines", []),
    }


# ---------------------------------------------------------------------------
# Background Light-Show Streamer (Thread-Safe, Feature-Gated, Clean Restore!)
# ---------------------------------------------------------------------------

class ShowController:
    """Manages an active live or demo LED light show in a background thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_ev = threading.Event()
        self._thread: threading.Thread | None = None
        self.active: bool = False
        self.host: str = ""
        self.preset: str = ""
        self.speed: float = 1.0
        self.last_error: str = ""
        self.panel: dict[str, Any] = {
            "bays": ["green", "green", "green", "green", "green"],
            "blue_mask": 0,
            "power": "green",
            "activity": False,
            "brightness": 25,
            "label": "Idle",
        }

    def state_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active": self.active,
                "host": self.host,
                "preset": self.preset,
                "speed": self.speed,
                "last_error": self.last_error,
                "panel": dict(self.panel),
            }

    def set_panel(self, panel: dict[str, Any]) -> None:
        with self._lock:
            self.panel = dict(panel)

    def stop(self, restore_host: str = "") -> None:
        self._stop_ev.set()
        t = self._thread
        was_running = bool(t is not None and t.is_alive())
        if was_running and t is not None:
            t.join(timeout=15.0)
        with self._lock:
            target = restore_host or (self.host if was_running else "")
            self.active = False
            self.preset = ""
            self._thread = None
        if target and not target.lower().startswith("demo") and drobo_das.normalize_das_path(target) not in ("demo-5d", "demo-5d-v3"):
            try:
                caps = _HOST_CAPS.get(target.lower(), {})
                if caps.get("cmd51", True):
                    if drobo_das.is_das_target(target):
                        with drobo_das.DroboDasClient(target) as das_cli:
                            das_cli.restore_stock_leds_das(restore_bays=bool(caps.get("v2_bays", False)))
                    else:
                        with leds.DroboNetClient(target, timeout=5.0) as client:
                            use_v2 = leds.detect_v2_bays_net(client)
                            leds.restore_stock_leds_net(client, restore_bays=use_v2)
            except Exception:  # noqa: BLE001
                pass

    def start(self, host: str, preset: str, speed: float = 1.0, cycles: int = 0) -> dict[str, Any]:
        caps = _get_caps_for_host(host)
        if not caps.get("cmd51"):
            raise PermissionError(
                "LED Light Show Studio is locked on Stock Official Firmware (requires OpenDrobo Custom FW v1/v2/v3 on 5N or Custom FW v3 on 5D). "
                "Use Blink Identify, Night Mode, or build Custom FW v3 in the Firmware tab!"
            )

        frames = leds.build_preset_frames(preset)
        speed = max(0.25, min(5.0, float(speed)))
        allow_fast = speed > 2.0
        base_delay = max(0.02 if allow_fast else leds.MIN_SAFE_DELAY_SEC, leds.DEFAULT_DELAY_SEC / speed)

        self.stop()
        self._stop_ev.clear()
        with self._lock:
            self.active = True
            self.host = host
            self.preset = preset
            self.speed = speed
            self.last_error = ""

        def _worker() -> None:
            is_das = drobo_das.is_das_target(host)
            is_demo = host.lower().startswith("demo") or (is_das and drobo_das.normalize_das_path(host) in ("demo-5d", "demo-5d-v3"))
            client: leds.DroboNetClient | None = None
            das_cli: drobo_das.DroboDasClient | None = None
            use_v2 = bool(caps.get("v2_bays"))
            use_act = bool(caps.get("v2_activity"))
            try:
                if not is_demo:
                    if is_das:
                        das_cli = drobo_das.DroboDasClient(host)
                        das_cli.open()
                        use_v2 = bool(caps.get("v2_bays"))
                        use_act = bool(caps.get("v2_activity"))
                    else:
                        client = leds.DroboNetClient(host, timeout=6.0)
                        client.connect()
                        use_v2 = leds.detect_v2_bays_net(client)

                last_bay: int | None = None
                last_blue: int | None = None
                last_pwr: str | None = None
                last_lvl: int | None = None
                min_s = 0.02 if allow_fast else leds.MIN_SAFE_DELAY_SEC
                if is_das:
                    min_s = max(min_s, 0.25)
                cyc = 0
                while not self._stop_ev.is_set() and (cycles == 0 or cyc < cycles):
                    cyc += 1
                    for fr in frames:
                        if self._stop_ev.is_set():
                            break
                        t0 = time.monotonic()
                        self.set_panel(
                            {
                                "bays": list(fr.bays) if use_v2 else ["green"] * 5,
                                "blue_mask": fr.blue_mask,
                                "power": fr.power,
                                "activity": fr.activity if use_act else False,
                                "brightness": fr.brightness if fr.brightness is not None else 25,
                                "label": f"{preset} — {fr.label}",
                            }
                        )
                        if client is not None or das_cli is not None:
                            cmds: list[str] = []
                            if use_v2:
                                bm = leds.encode_bay_leds_vxworks(fr.bays, activity=fr.activity if use_act else None)
                                if bm != last_bay:
                                    cmds.append(f"ledtest bays {bm:x}")
                                    last_bay = bm
                            if fr.blue_mask != last_blue:
                                cmds.append(f"ledseq capacity default {fr.blue_mask:x}")
                                last_blue = fr.blue_mask
                            if fr.power != last_pwr:
                                cmds.append(f"ledtest power {fr.power}")
                                last_pwr = fr.power
                            if fr.brightness is not None:
                                lvl = leds.pmu_to_esa_ledlevel(fr.brightness)
                                if lvl != last_lvl:
                                    cmds.append(f"ledLevel {lvl}")
                                    last_lvl = lvl
                            for c in cmds:
                                if self._stop_ev.is_set():
                                    break
                                if das_cli is not None:
                                    das_cli.run_esa_command(c)
                                    time.sleep(0.08)
                                elif client is not None:
                                    client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")

                        target_s = max(min_s, base_delay * fr.delay_scale)
                        rem = target_s - (time.monotonic() - t0)
                        if rem > 0:
                            self._stop_ev.wait(rem)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self.last_error = str(exc)
            finally:
                if das_cli is not None:
                    try:
                        if preset not in ("all-on", "all-off"):
                            das_cli.restore_stock_leds_das(restore_bays=use_v2)
                    except Exception:  # noqa: BLE001
                        pass
                    das_cli.close()
                if client is not None:
                    try:
                        if preset not in ("all-on", "all-off"):
                            leds.restore_stock_leds_net(client, restore_bays=use_v2)
                    except Exception:  # noqa: BLE001
                        pass
                    client.close()
                with self._lock:
                    self.active = False

        t = threading.Thread(target=_worker, name="opendrobo-led-show", daemon=True)
        self._thread = t
        t.start()
        return self.state_dict()


SHOW_CTRL = ShowController()


# ---------------------------------------------------------------------------
# HTTP Server & Full REST JSON API
# ---------------------------------------------------------------------------

def _handle_api_post(path: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    host = str(data.get("host", "")).strip()
    is_das = drobo_das.is_das_target(host)
    is_demo = host.lower().startswith("demo") or (is_das and drobo_das.normalize_das_path(host) in ("demo-5d", "demo-5d-v3"))

    if path == "/api/status":
        status = fetch_full_status(host)
        if not SHOW_CTRL.active:
            SHOW_CTRL.set_panel(status["panel"])
        return 200, status

    if path == "/api/discover":
        subnet_hint = str(data.get("subnet_hint", "")).strip()
        devices = scan_lan_for_drobos(subnet_hint=subnet_hint)
        return 200, {"ok": True, "devices": devices}

    if path == "/api/discover-das":
        devices = drobo_das.scan_local_das_drobos()
        return 200, {"ok": True, "devices": devices}

    if path == "/api/das/modepage":
        if not is_das:
            raise ValueError("Raw SCSI Mode Page 0x3A Explorer is for USB/Thunderbolt DAS devices (e.g. Drobo 5D).")
        sp = int(data.get("subpage", 0x08))
        if not (0 <= sp <= 0xFF):
            raise ValueError("Subpage must be between 0x00 and 0xFF.")
        if is_demo:
            demo_raw = bytes([0x7A, sp, 0x00, 0x20]) + f"Drobo 5D Demo Mode Page 0x3A subpage 0x{sp:02X}".encode("ascii")[:32].ljust(32, b"\x00")
            return 200, {"ok": True, "subpage": sp, "length": len(demo_raw), "hex": drobo_das.format_hex_dump(demo_raw)}
        with drobo_das.DroboDasClient(host) as cli:
            raw_mp = cli.mode_sense_3a(sp, alloc_len=1024)
            return 200, {"ok": True, "subpage": sp, "length": len(raw_mp), "hex": drobo_das.format_hex_dump(raw_mp)}

    if path == "/api/show/start":
        preset = str(data.get("preset", "apeshit")).strip().lower()
        speed = float(data.get("speed", 1.0))
        cycles = int(data.get("cycles", 0))
        state = SHOW_CTRL.start(host or "demo", preset, speed=speed, cycles=cycles)
        return 200, {"ok": True, **state}

    if path == "/api/show/stop":
        SHOW_CTRL.stop(restore_host=host)
        return 200, {"ok": True, **SHOW_CTRL.state_dict()}

    if path == "/api/leds/set":
        caps = _get_caps_for_host(host or "demo")
        if not caps.get("cmd51"):
            raise PermissionError("Custom LED Painting requires OpenDrobo Custom FW v1 or v2 (blocked on Stock FW).")
        SHOW_CTRL.stop()
        bays = [leds._norm_color(str(c)) for c in data.get("bays", ["green"] * 5)]
        blue_mask = int(data.get("blue_mask", 0)) & 0x3FF
        power = leds._norm_color(str(data.get("power", "green")))
        activity = bool(data.get("activity", False)) if caps.get("v2_activity") else False
        brightness = int(data.get("brightness", 25))
        panel = {
            "bays": bays if caps.get("v2_bays") else ["green"] * 5,
            "blue_mask": blue_mask,
            "power": power,
            "activity": activity,
            "brightness": max(0, min(31, brightness)),
            "label": "Custom Static Lights",
        }
        SHOW_CTRL.set_panel(panel)
        if host and not is_demo:
            cmds = [
                f"ledseq capacity default {blue_mask:x}",
                f"ledtest power {power}",
                f"ledLevel {leds.pmu_to_esa_ledlevel(brightness)}",
            ]
            if caps.get("v2_bays"):
                bm = leds.encode_bay_leds_vxworks(bays, activity=activity if caps.get("v2_activity") else None)
                cmds.insert(0, f"ledtest bays {bm:x}")
            if is_das:
                with drobo_das.DroboDasClient(host) as das_cli:
                    for c in cmds:
                        das_cli.run_esa_command(c)
            else:
                with leds.DroboNetClient(host, timeout=6.0) as client:
                    for c in cmds:
                        client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
        return 200, {"ok": True, "panel": panel}

    if path == "/api/action":
        action = str(data.get("action", "")).strip().lower()
        val = data.get("value")
        caps = _get_caps_for_host(host or "demo")

        if is_das:
            if action == "wake_ssh":
                raise PermissionError("Action 'wake_ssh' is NAS-only (Drobo 5D has no Ethernet/Linux SSH).")
            if action in ("readonly_on", "readonly_off"):
                if not caps.get("cmd51"):
                    raise PermissionError(
                        f"Action '{action}' requires OpenDrobo 5D Custom FW (+EXTRAS / SYSOP 0x0A) — on Stock 5D FW, use Drobo Dashboard Ctrl+Alt+Shift+R."
                    )
                mode_arg = "1" if action == "readonly_on" else "0"
                if is_demo:
                    return 200, {"ok": True, "message": f"[Demo 5D ODP-CF] Executed `readonly {mode_arg}` over USB/TB SYSOP 0x0A."}
                with drobo_das.DroboDasClient(host) as cli:
                    out = cli.run_esa_command(f"readonly {mode_arg}")
                    return 200, {"ok": True, "message": out or f"Sent `readonly {mode_arg}` to Drobo 5D (SYSOP 0x0A)."}
            if is_demo:
                if action == "restore":
                    SHOW_CTRL.stop()
                return 200, {"ok": True, "message": f"[Demo 5D DAS] Executed SCSI 0xEA / ModeSelect action '{action}' (value={val})."}
            if action == "restore":
                SHOW_CTRL.stop(restore_host=host)
                if caps.get("cmd51"):
                    return 200, {"ok": True, "message": "Restored normal stock Drobo 5D BeyondRAID LEDs (SYSOP 0x0A)."}
                return 200, {"ok": True, "message": "Drobo DAS LEDs are managed natively by BeyondRAID."}
            with drobo_das.DroboDasClient(host) as cli:
                if action == "identify":
                    sec = max(1, min(120, int(val or 10)))
                    cli.identify(sec)
                    return 200, {"ok": True, "message": f"Blinking Drobo 5D / DAS Identify LEDs for {sec}s (SCSI 0xEA SysOp 0x06)."}
                if action == "night_mode":
                    cli.toggle_night_mode()
                    return 200, {"ok": True, "message": "Toggled Drobo 5D / DAS Night Mode (SCSI 0xEA SysOp 0x08)."}
                if action in ("stock_dim", "dim"):
                    if action == "dim" and caps.get("cmd51"):
                        lvl = max(1, min(64, int(val or 50)))
                        cli.run_esa_command(f"ledLevel {lvl}")
                        return 200, {"ok": True, "message": f"Set Drobo 5D MSP430 LED brightness to {lvl}/64 (SYSOP 0x0A ledLevel)."}
                    pct = max(0, min(100, int(val or 100))) if action == "stock_dim" else max(0, min(100, round((int(val or 50) / 64.0) * 100)))
                    lvl = cli.set_dimming(pct)
                    return 200, {"ok": True, "message": f"Set Drobo 5D / DAS LED Dimming to {pct}% (level {lvl}/60, SCSI 0xEA SysOp 0x18)."}
                if action == "sync_time":
                    ts = cli.sync_time()
                    return 200, {"ok": True, "message": f"Synced Drobo 5D / DAS clock to PC epoch {ts} (SCSI MODE SELECT Subpage 0x05)."}
                if action == "standby":
                    cli.standby()
                    return 200, {"ok": True, "message": "Sent Standby / Spin-Down to Drobo 5D / DAS (SCSI 0xEA SysOp 0x0D)."}
                if action == "reboot":
                    cli.reboot()
                    return 200, {"ok": True, "message": "Sent Safe Restart to Drobo 5D / DAS (SCSI 0xEA SysOp 0x03)!"}
                if action == "shutdown":
                    cli.shutdown()
                    return 200, {"ok": True, "message": "Sent Safe Shutdown to Drobo 5D / DAS (SCSI 0xEA SysOp 0x17)!"}
            raise ValueError(f"Unsupported DAS action: {action!r}")

        if action == "wake_ssh":
            if is_demo:
                return 200, {"ok": True, "message": "[Demo] Sent UDP 4999 wake-ssh burst."}
            leds.wake_stock_ssh(host, port=4999, count=6, interval=0.35)
            return 200, {"ok": True, "message": f"Sent 6x UDP 4999 wake-ssh packets to {host} (triggers stock Dropbear during 10s boot window)."}

        if action in ("readonly_on", "readonly_off"):
            if not caps.get("cmd51"):
                raise PermissionError("CLI Read-Only toggle requires OpenDrobo Custom FW v1 or v2 (on Stock FW, use Drobo Dashboard Ctrl+Alt+Shift+R).")
            mode_arg = "on" if action == "readonly_on" else "off"
            if is_demo:
                return 200, {"ok": True, "message": f"[Demo] Executed `readonly {mode_arg}`."}
            with leds.DroboNetClient(host, timeout=6.0) as client:
                resp = client.send_tmcmd(51, f"<Params><ESACommand>readonly {mode_arg}</ESACommand></Params>")
                return 200, {"ok": True, "message": leds.extract_result_details(resp) or f"Sent `readonly {mode_arg}`."}

        if is_demo:
            return 200, {"ok": True, "message": f"[Demo] Executed action '{action}' (value={val})."}

        if action == "restore":
            SHOW_CTRL.stop(restore_host=host)
            return 200, {"ok": True, "message": "Restored normal stock Drobo LEDs."}

        with leds.DroboNetClient(host, timeout=6.0) as client:
            if client.is_legacy_binary_nas():
                # Drobo B800fs (nasd-fugi 2.1.8) & Drobo FS (nasd 1.2.7) binary DRINETTM v1 TCP 5001 commands!
                esaid_cstr = (client.esaid or "").encode("ascii", "ignore") + b"\x00"
                esaid_200 = (client.esaid or "").encode("ascii", "ignore")[:199].ljust(200, b"\x00")
                if action == "identify":
                    client.send_legacy_binary_cmd(0x03, b"\x00" + esaid_cstr, reply_timeout=5.0)
                    return 200, {"ok": True, "message": "Sent Blink Identify to B800fs / Drobo FS (Binary DRINETTM 0x03 / Op 0x00)."}
                if action in ("stock_dim", "dim"):
                    lvl = max(0, min(100, int(val or 100)))
                    if action == "dim":
                        lvl = max(0, min(100, round((max(1, min(64, int(val or 50))) / 64.0) * 100)))
                    # nasd-fugi Op 0x26: [0x26] + 200B ESAID + 2B BE dim level (len >= 202)
                    client.send_legacy_binary_cmd(0x03, b"\x26" + esaid_200 + struct.pack(">H", lvl), reply_timeout=5.0)
                    return 200, {"ok": True, "message": f"Set B800fs / Drobo FS LED Dimming to {lvl}% (Binary Op 0x26)."}
                if action == "sync_time":
                    now_ts = int(time.time())
                    # nasd-fugi msg_type=0x04 Op 0x11: [0x11] + 4B BE epoch + 1B flag (len >= 6)
                    client.send_legacy_binary_cmd(0x04, b"\x11" + struct.pack(">I", now_ts) + b"\x00", reply_timeout=5.0)
                    return 200, {"ok": True, "message": f"Synced B800fs / Drobo FS clock to epoch {now_ts} (Binary 0x04 / Op 0x11)."}
                if action == "standby":
                    try:
                        client.send_legacy_binary_cmd(0x03, b"\x04" + esaid_cstr, reply_timeout=10.0)
                    except (ConnectionError, OSError, TimeoutError):
                        pass
                    return 200, {"ok": True, "message": "Sent Standby / Spin-Down to B800fs / Drobo FS (Binary Op 0x04)!"}
                if action == "reboot":
                    try:
                        client.send_legacy_binary_cmd(0x03, b"\x23" + esaid_cstr, reply_timeout=6.0)
                    except (ConnectionError, OSError, TimeoutError):
                        pass
                    return 200, {"ok": True, "message": "Sent Safe Restart to B800fs / Drobo FS (Binary Op 0x23) — unit is rebooting!"}
                if action == "shutdown":
                    try:
                        client.send_legacy_binary_cmd(0x03, b"\x22" + esaid_cstr, reply_timeout=10.0)
                    except (ConnectionError, OSError, TimeoutError):
                        pass
                    return 200, {"ok": True, "message": "Sent Safe Shutdown to B800fs / Drobo FS (Binary Op 0x22) — unit is powering off!"}
                if action == "night_mode":
                    raise ValueError("Drobo B800fs / Drobo FS (FW 2.1.8 / 1.2.7) does not support Night Mode — use LED Dimming instead.")
                raise ValueError(f"Unsupported B800fs / Drobo FS action: {action!r}")

            if action == "identify":
                sec = max(1, min(120, int(val or 10)))
                client.send_tmcmd(26, f"<Params><IdentifyInterval>{sec}</IdentifyInterval></Params>")
                return 200, {"ok": True, "message": f"Blinking Identify LEDs for {sec}s (CmdID 26)."}
            if action == "night_mode":
                client.send_tmcmd(76)
                return 200, {"ok": True, "message": "Toggled Night Mode (CmdID 76)."}
            if action == "stock_dim":
                lvl = max(0, min(100, int(val or 100)))
                client.send_tmcmd(8, f"<Params><Dim>{lvl}</Dim></Params>")
                return 200, {"ok": True, "message": f"Set Stock LED Dimming to {lvl} (CmdID 8)."}
            if action == "dim":
                lvl = max(1, min(64, int(val or 50)))
                if caps.get("cmd51"):
                    client.send_tmcmd(51, f"<Params><ESACommand>ledLevel {lvl}</ESACommand></Params>")
                    return 200, {"ok": True, "message": f"Set MSP430 LED brightness to {lvl}/64 (ledLevel)."}
                stock_lvl = max(0, min(100, round((lvl / 64.0) * 100)))
                client.send_tmcmd(8, f"<Params><Dim>{stock_lvl}</Dim></Params>")
                return 200, {"ok": True, "message": f"Set Stock LED Dimming to {stock_lvl}% (CmdID 8)."}
            if action == "sync_time":
                now_ts = int(time.time())
                gmt_min = int(-time.timezone // 60)
                client.send_tmcmd(82, f"<Params><Time>{now_ts}</Time><GMTOffset>{gmt_min}</GMTOffset></Params>")
                return 200, {"ok": True, "message": f"Synced Drobo clock to PC epoch {now_ts} (CmdID 82)."}
            if action == "standby":
                client.send_tmcmd(22)
                return 200, {"ok": True, "message": "Sent Standby / Spin-Down command (CmdID 22)."}
            if action == "reboot":
                client.send_tmcmd(21)
                return 200, {"ok": True, "message": "Sent Safe Restart command (CmdID 21) — Drobo is rebooting!"}
            if action == "shutdown":
                client.send_tmcmd(23)
                return 200, {"ok": True, "message": "Sent Safe Shutdown command (CmdID 23) — Drobo is powering off!"}
        raise ValueError(f"Unsupported action: {action!r}")

    if path == "/api/vxcmd":
        caps = _get_caps_for_host(host or "demo")
        if not caps.get("cmd51"):
            raise PermissionError("VxWorks Console (CmdID 51) is blocked on Stock Official Firmware — flash Custom FW v1 or v2 to unlock!")
        cmd_str = str(data.get("command", "")).strip()
        if not cmd_str:
            raise ValueError("Enter a VxWorks command (e.g. showBattState, showPMUTemps, help).")
        if is_demo:
            demo_out = {
                "showbattstate": "AC rail = 12145mV, battery = 4120mV (Demo Simulation)\nBattery charger: trickle/healthy | Li-Ion backup pack READY",
                "showpmutemps": "PMU Maximum temp = 34C, Average temp = 31C, Fan speed = 1\nSlot 0: 31C, Slot 1: 30C, Slot 2: 32C, Slot 3: 34C, Slot 4: 29C\nCPU Core Temp = 54C, PMU Core Temp = 42C",
                "batvolthistory": "Battery Voltage History (mV): 4095 4102 4110 4115 4118 4120",
                "cputemphistory": "CPU Core Temp History (C): 49 51 53 55 54 53 54",
                "listslots": "Slot 0: WDC WD20EFRX (2000 GB) ONLINE\nSlot 1: ST2000DM008 (2000 GB) ONLINE\nSlot 2: WDC WD10EZRX (1000 GB) ONLINE\nSlot 3: Hitachi HDS721050 (500 GB) WARNING\nSlot 4: EMPTY",
                "ledman": "showLEDCommandHandler:\nLEDMan : SlotLEDs=[G, G, G, A, OFF] CapacityMask=0x01F Power=GREEN Brightness=26",
                "ledtest": "ledtest [v2]: power <col> | bays <hex14>" if caps.get("v2_activity") else "ledtest requires 2 arguments: <led-name> <color>",
                "version": "OpenDrobo Demo Mode — Drobo 5N FW 4.2.1-8.123.114095 (BeyondRAID VxWorks 6.9)",
                "smartstatus": "Slot 0: PASSED (31C, Realloc=0) | Slot 1: PASSED (30C, Realloc=0) | Slot 2: PASSED (32C, Realloc=0) | Slot 3: WARNING (34C, Pending=2) | Slot 4: EMPTY",
                "help": "Available VxWorks ESA commands (276 total): showBattState, showPMUTemps, batVoltHistory, cpuTempHistory, listSlots, SmartStatus, ledman, ledtest, ledseq, ledLevel, readonly, version, ...",
            }.get(cmd_str.lower(), f"[Demo] Simulated output for `{cmd_str}` — connect to a real Drobo 5N to run live!")
            return 200, {"ok": True, "command": cmd_str, "output": demo_out}

        if is_das:
            with drobo_das.DroboDasClient(host) as cli:
                out = cli.run_esa_command(cmd_str)
                if cmd_str.lower() == "showpmustate" and "PMU state" not in out:
                    out += "\n(Note: stock `showPMUState` calls printf() -> UART0 serial only; use `showBattState`, `showPMUTemps`, `batVoltHistory`, or `cpuTempHistory` over USB/TB!)"
                return 200, {"ok": True, "command": cmd_str, "output": out or "(empty reply)"}

        try:
            with leds.DroboNetClient(host, timeout=12.0) as client:
                resp = client.send_tmcmd(51, f"<Params><ESACommand>{html.escape(cmd_str)}</ESACommand></Params>")
                out = leds.extract_result_details(resp)
                if cmd_str.lower() == "showpmustate" and "PMU state" not in out:
                    out += "\n(Note: stock `showPMUState` calls printf() -> UART0 JP3 serial only; use `showBattState`, `showPMUTemps`, `batVoltHistory`, or `cpuTempHistory` over LAN!)"
                return 200, {"ok": True, "command": cmd_str, "output": out or "(empty reply)"}
        except (TimeoutError, socket.timeout):
            raise TimeoutError(
                "Timed out waiting for Drobo 5N reply. Tip: if official Drobo Dashboard (DDService) is open on this PC, "
                "close it first — Drobo 5N only allows one TCP 5000/5001 control session per client IP!"
            )

    if path == "/api/tmcmd":
        cmd_id = int(data.get("cmd_id", 61))
        params_xml = str(data.get("params_xml", "")).strip()
        if not (0 <= cmd_id <= 103):
            raise ValueError("CmdID must be between 0 and 103.")
        if is_das:
            if cmd_id == 91:
                if is_demo:
                    return 200, {"ok": True, "cmd_id": 91, "raw": "[Demo 5D DAS — SCSI 0xEA SysOp 0x22 User Event Log]\n[2026-12-01 10:02:14] INFO: Drobo 5D mounted over USB 3.0 (FW 4.2.3)\n[2026-12-01 10:02:22] INFO: 3 drives healthy (2.0 TB protected, layout 0/34)"}
                with drobo_das.DroboDasClient(host) as cli:
                    return 200, {"ok": True, "cmd_id": 91, "raw": cli.get_user_event_log()}
            if cmd_id == 32:
                if is_demo:
                    return 200, {"ok": True, "cmd_id": 32, "raw": "Drobo 5D (Demo) — Mode Page 0x3A Subpage 0x08:\nVersion: 4.2.3 [8.124.115726]\nArch: ArmMarvell (Monolithic VxWorks 6.8 + ROMFS)"}
                with drobo_das.DroboDasClient(host) as cli:
                    fw = drobo_das.parse_firmware_08(cli.mode_sense_3a(0x08, alloc_len=512))
                    return 200, {"ok": True, "cmd_id": 32, "raw": json.dumps(fw, indent=2)}
            raise ValueError("XML <TMCmd> is for LAN NAS models (5N/5N2). On Drobo 5D / DAS, use the Raw SCSI Mode Page 0x3A Explorer in Console & Explorer!")
        if cmd_id == 51 and not _get_caps_for_host(host or "demo").get("cmd51"):
            raise PermissionError("CmdID 51 is blocked by Stock Official Firmware (requires OpenDrobo Custom FW v1 or v2).")
        if is_demo:
            demo_tm = {
                91: "<TMCmd><CmdID>91</CmdID><Result>0</Result><UserEventLog>\n  [2026-12-01 09:12:04] INFO: Drobo 5N started normally (FW 4.2.1-8.123.114095)\n  [2026-12-01 09:12:18] INFO: BeyondRAID volume mounted cleanly (4.0 TB protected)\n  [2026-12-01 09:44:02] WARN: Bay 4 (Hitachi HDS721050) nearing capacity threshold\n</UserEventLog></TMCmd>",
                83: "<TMCmd><CmdID>83</CmdID><Result>0</Result><EventLogs>\n  [SYS] Link UP eth0 1000Mbps Full-Duplex\n  [SYS] Samba 4.4.16 serving shares: Public, Backups\n  [SYS] Thermal loop nominal (CPU 54C, Drives max 34C, Fan speed 1)\n</EventLogs></TMCmd>",
                61: "<TMCmd><CmdID>61</CmdID><Result>0</Result><SysInfo><UpTime>386880</UpTime><Temperature>34</Temperature></SysInfo></TMCmd>",
            }.get(
                cmd_id,
                f"<!-- [Demo] Simulated <TMCmd> reply for CmdID={cmd_id} -->\n<TMCmd><CmdID>{cmd_id}</CmdID><Result>0</Result><ResultDetails>Demo OK</ResultDetails></TMCmd>",
            )
            return 200, {"ok": True, "cmd_id": cmd_id, "raw": demo_tm}
        tm_timeout = 18.0 if cmd_id in (83, 91) else 10.0
        try:
            with leds.DroboNetClient(host, timeout=tm_timeout) as client:
                resp = client.send_tmcmd(cmd_id, params_xml)
                return 200, {"ok": True, "cmd_id": cmd_id, "raw": resp or "(empty reply)"}
        except (TimeoutError, socket.timeout):
            raise TimeoutError(
                f"CmdID {cmd_id} timed out after {int(tm_timeout)}s. Tip: close official Drobo Dashboard (DDService) if it is "
                "running on this same PC (Drobo 5N allows only one TCP 5000/5001 session per IP), and note that CmdID 83/91 "
                "log queries can also stall while a foreign volume is in Mount Failed state."
            )

    if path == "/api/export":
        st = fetch_full_status(host or "demo")
        extras: dict[str, str] = {}
        if st["capabilities"].get("cmd51") and not is_demo:
            if is_das:
                with drobo_das.DroboDasClient(host) as cli:
                    for cmd in ("showBattState", "showPMUTemps", "listSlots", "SmartStatus", "ledman", "version"):
                        extras[cmd] = cli.run_esa_command(cmd)
            else:
                with leds.DroboNetClient(host, timeout=8.0) as client:
                    for cmd in ("showBattState", "showPMUTemps", "listSlots", "SmartStatus", "ledman", "version"):
                        r = client.send_tmcmd(51, f"<Params><ESACommand>{cmd}</ESACommand></Params>")
                        extras[cmd] = leds.extract_result_details(r)
        return 200, {"ok": True, "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "status": st, "vxworks_diags": extras}

    if path == "/api/firmware/verify":
        return 200, verify_local_tdf(str(data.get("rel_path", "")))

    if path == "/api/firmware/audit":
        return 200, audit_local_tdf(str(data.get("rel_path", "")))

    if path == "/api/firmware/build":
        res = build_custom_tdf_from_ui(
            base_version=str(data.get("base_version", "4.2.1")),
            variant=str(data.get("variant", "v3")),
            root_password=str(data.get("root_password", "opendrobo")),
            enable_ssh=bool(data.get("enable_ssh", True)),
            device_id=str(data.get("device_id", "5n")),
            boot_cylon=bool(data.get("boot_cylon", True)),
            boot_cylon_secs=int(data.get("boot_cylon_secs", 60)),
            boot_delay_secs=int(data.get("boot_delay_secs", 40)),
        )
        return 200, res

    if path == "/api/droboshare/set-time":
        if host.lower() in ("demo-droboshare", "demo-sled"):
            return 200, {"ok": True, "message": "[Demo] Synced DroboShare clock & RTC via SetTime (0x11)."}
        with ds_client.DroboShareClient(host, timeout=6.0) as cli:
            cli.set_time()
            return 200, {"ok": True, "message": f"Synced DroboShare clock & hardware RTC on {host} (SetTime 0x11)!"}

    if path == "/api/droboshare/flash":
        if not data.get("confirm"):
            raise ValueError("Explicit confirmation required (`confirm: true`) before flashing DroboShare NOR flash.")
        rel_path = str(data.get("rel_path", "")).strip()
        tds_b64 = str(data.get("tds_b64", "")).strip()
        filename = str(data.get("filename", "")).strip()
        if tds_b64:
            if "," in tds_b64[:80]:
                tds_b64 = tds_b64.split(",", 1)[1]
            tds_bytes = base64.b64decode(tds_b64)
            label = Path(filename).name or "uploaded.tds"
        elif rel_path:
            cand = (_REPO_ROOT / rel_path).resolve()
            if not str(cand).startswith(str(_REPO_ROOT.resolve())) or not cand.is_file() or cand.suffix.lower() != ".tds":
                raise ValueError(f"Invalid repo .tds path: {rel_path!r}")
            tds_bytes = cand.read_bytes()
            label = cand.name
        else:
            raise ValueError("Specify a repo `.tds` image (`rel_path`) or upload a `.tds` file (`tds_b64`).")

        # Validate DSIH v1 + uImage CRCs even in demo mode!
        import tds_pack  # noqa: E402

        parsed_tds = tds_pack.parse_tds(tds_bytes)
        ui = tds_pack.uimage_info(parsed_tds.kernel)
        if not (ui["hcrc_ok"] and ui["dcrc_ok"]):
            raise ValueError("Refusing to flash: .tds kernel uImage CRC verification failed!")
        if host.lower() in ("demo-droboshare", "demo-sled"):
            return 200, {
                "ok": True,
                "demo": True,
                "filename": label,
                "bytes_flashed": len(tds_bytes),
                "kernel_name": ui["name"],
                "message": f"[Demo] Validated {label} ({len(tds_bytes):,} B, uImage {ui['name']} CRCs OK) — ready to OTA flash real DroboShare!",
            }
        log_lines: list[str] = []
        with ds_client.DroboShareClient(host, timeout=10.0) as cli:
            res = cli.flash_tds(
                tds_bytes,
                progress_cb=lambda s, t, m: log_lines.append(f"[{int(100*s/max(1,t)):3d}%] {m}") if (s in (0, t) or len(log_lines) < 3) else None,
            )
        return 200, {**res, "filename": label, "log": log_lines}

    if path == "/api/drobodr/generate-config":
        return 200, generate_drobodr_config(
            target_path=str(data.get("target_path", "/srv/drobo-backup")),
            username=str(data.get("username", "drobodr")),
            password=str(data.get("password", "ChangeMeStrongPass!")),
            allowed_hosts=str(data.get("allowed_hosts", "192.168.0.0/24")),
            port=int(data.get("port", 873)),
            target_os=str(data.get("target_os", "linux")),
        )

    if path == "/api/drobodr/status":
        return 200, probe_drobodr_status(host or "demo")

    if path == "/api/lifetime-stats":
        if data.get("demo"):
            return 200, make_demo_lifetime_stats()
        return 200, analyze_lifetime_zip_b64(
            filename=str(data.get("filename", "diagnostics.zip")),
            zip_b64=str(data.get("zip_b64", "")),
        )

    if path == "/api/virtual/status":
        return 200, fetch_virtual_playground_status(host or "demo-virtual")

    if path == "/api/virtual/action":
        return 200, run_virtual_playground_action(
            host=host or "demo-virtual",
            action=str(data.get("action", "")).strip(),
            arg=str(data.get("arg", "")).strip(),
        )

    if path == "/api/obr2/proxy":
        return proxy_obr2_daemon_request(
            daemon_url=str(data.get("daemon_url", "http://127.0.0.1:9085")).strip(),
            endpoint=str(data.get("endpoint", "/api/v1/obr2/status")).strip(),
            method=str(data.get("method", "GET")).strip().upper(),
            token=str(data.get("token", "")).strip(),
            payload=data.get("payload"),
        )

    if path == "/api/nas/tune":
        return 200, build_nas_tuning_plan(
            host=host or "demo",
            boot_preset=str(data.get("boot_preset", "cylon")).strip().lower(),
            boot_duration=int(data.get("boot_duration", 60)),
            boot_brightness=int(data.get("boot_brightness", 50)),
            smb_protocol=str(data.get("smb_protocol", "SMB2")).strip().upper(),
            vfs_fruit=bool(data.get("vfs_fruit", True)),
            dirty_ratio=int(data.get("dirty_ratio", 5)),
            dirty_bg_ratio=int(data.get("dirty_bg_ratio", 2)),
            nr_requests=int(data.get("nr_requests", 32)),
            vfs_cache_pressure=int(data.get("vfs_cache_pressure", 200)),
        )

    return 404, {"ok": False, "error": f"Unknown API endpoint: {path}"}


_ALLOWED_OBR2_PREFIXES = (
    "/api/v1/health",
    "/api/v1/obr2/",
)


def proxy_obr2_daemon_request(
    *,
    daemon_url: str,
    endpoint: str,
    method: str = "GET",
    token: str = "",
    payload: object = None,
) -> tuple[int, dict[str, object]]:
    """Safe, allow-listed HTTP proxy from Web Dashboard to local/Tailscale `opendrobo-daemon`."""
    import http.client
    from urllib.parse import urlparse

    if not endpoint.startswith(_ALLOWED_OBR2_PREFIXES) or ".." in endpoint or "\r" in endpoint or "\n" in endpoint:
        return 400, {"ok": False, "error": f"Disallowed OBR2 daemon endpoint: {endpoint!r}"}
    if method not in ("GET", "POST"):
        return 405, {"ok": False, "error": f"Unsupported method {method}"}
    parsed = urlparse(daemon_url if "://" in daemon_url else f"http://{daemon_url}")
    if parsed.scheme != "http" or not parsed.hostname:
        return 400, {"ok": False, "error": "Invalid opendrobo-daemon URL (expected http://host:port)"}
    port = parsed.port or 9085
    headers: dict[str, str] = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body_bytes = b""
    if method == "POST":
        body_bytes = json.dumps(payload if payload is not None else {}).encode("utf-8")
        headers["Content-Type"] = "application/json"
    conn = http.client.HTTPConnection(parsed.hostname, port, timeout=6)
    try:
        conn.request(method, endpoint, body=body_bytes if method == "POST" else None, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(2 * 1024 * 1024)
        try:
            parsed_json = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:
            parsed_json = {"raw": raw.decode("utf-8", errors="replace")}
        return (200 if resp.status < 400 else resp.status), {
            "ok": resp.status < 400,
            "daemon_status": resp.status,
            "data": parsed_json,
        }
    except OSError as exc:
        return 502, {"ok": False, "error": f"Cannot reach opendrobo-daemon at {parsed.hostname}:{port}: {exc}"}
    finally:
        conn.close()


_ALLOWED_BOOT_PRESETS = frozenset({"cylon", "knight", "pulse", "solid", "off"})
_ALLOWED_SMB_PROTOCOLS = frozenset({"NT1", "SMB2", "SMB3"})


def build_nas_tuning_plan(
    *,
    host: str = "demo",
    boot_preset: str = "cylon",
    boot_duration: int = 60,
    boot_brightness: int = 50,
    smb_protocol: str = "SMB2",
    vfs_fruit: bool = True,
    dirty_ratio: int = 5,
    dirty_bg_ratio: int = 2,
    nr_requests: int = 32,
    vfs_cache_pressure: int = 200,
) -> dict[str, Any]:
    """Generate safe, persistent 5N/5N2 NAS tuning snippets (Boot LED presets, Samba, Issue #9 VM/Queue)."""
    preset = boot_preset if boot_preset in _ALLOWED_BOOT_PRESETS else "cylon"
    dur = max(0, min(600, int(boot_duration)))
    bright = max(1, min(64, int(boot_brightness)))
    proto = smb_protocol if smb_protocol in _ALLOWED_SMB_PROTOCOLS else "SMB2"
    dr = max(1, min(20, int(dirty_ratio)))
    dbr = max(1, min(dr, int(dirty_bg_ratio)))
    nrq = max(8, min(128, int(nr_requests)))
    vcp = max(50, min(500, int(vfs_cache_pressure)))

    boot_conf = f"PRESET={preset}\nDURATION_SEC={dur}\nBRIGHTNESS={bright}\n"
    smb_lines = [
        "# OpenDrobo Samba Tuning Block (append under [global] in /mnt/DroboFS/System/samba/etc/smb.conf)",
        f"max protocol = {proto}",
        "socket options = TCP_NODELAY IPTOS_LOWDELAY",
        "min receivefile size = 16384",
    ]
    if vfs_fruit:
        smb_lines.append("vfs objects = catia fruit streams_xattr")
        smb_lines.append("fruit:metadata = stream")
    smb_block = "\n".join(smb_lines) + "\n"

    # Issue #9 Linux 3.2.96-3 dri_dnas / prune_dcache_sb mitigation commands
    sysctl_cmds = [
        f"sysctl -w vm.dirty_ratio={dr}",
        f"sysctl -w vm.dirty_background_ratio={dbr}",
        f"sysctl -w vm.vfs_cache_pressure={vcp}",
        f"echo {nrq} > /sys/block/sda/queue/nr_requests 2>/dev/null || true",
    ]
    rc_local_snippet = (
        "#!/bin/sh\n"
        "# OpenDrobo Issue #9 (Linux 3.2.96 dri_dnas queue & dcache stability) + Boot Show Tuning\n"
        + "\n".join(sysctl_cmds)
        + "\n"
    )
    ssh_one_liner = (
        f"ssh root@{host} \"mkdir -p /var/opendrobo && "
        f"printf 'PRESET={preset}\\nDURATION_SEC={dur}\\nBRIGHTNESS={bright}\\n' > /var/opendrobo/boot_show.conf && "
        + " && ".join(sysctl_cmds)
        + "\""
    )
    return {
        "ok": True,
        "host": host,
        "boot_show_conf": boot_conf,
        "smb_conf_snippet": smb_block,
        "rc_local_snippet": rc_local_snippet,
        "ssh_command": ssh_one_liner,
        "settings": {
            "boot_preset": preset,
            "boot_duration": dur,
            "boot_brightness": bright,
            "smb_protocol": proto,
            "vfs_fruit": bool(vfs_fruit),
            "dirty_ratio": dr,
            "dirty_bg_ratio": dbr,
            "nr_requests": nrq,
            "vfs_cache_pressure": vcp,
        },
    }


_ALLOWED_VIRTUAL_ACTIONS = frozenset({
    "scrub",
    "inject-bitrot",
    "add-bay",
    "pull-bay",
    "reinsert-bay",
    "rebuild",
    "rebalance",
    "relayout",
    "pmu",
    "listSlots",
    "capacity",
    "partitions",
})


def _demo_virtual_playground_state() -> dict[str, Any]:
    return {
        "mode": "obr1",
        "read_only": False,
        "demo": True,
        "pool_uuid": "demo-obr1-virtual-5n",
        "generation": 4,
        "redundancy": 1,
        "configured_redundancy": 1,
        "redundancy_name": "SDR (Single Disk Redundancy)",
        "block_size": 4096,
        "allocated_stripes": 4,
        "usable_capacity": 9 * 1024 * 1024,
        "used_capacity": 16384,
        "free_capacity": 9 * 1024 * 1024 - 16384,
        "bays": [
            {"slot": 0, "name": "bay0.img", "uuid": "DEMO0000", "size_bytes": 2 * 1024 * 1024, "used_chunks": 2, "total_chunks": 479, "state": "mounted"},
            {"slot": 1, "name": "bay1.img", "uuid": "DEMO0001", "size_bytes": 3 * 1024 * 1024, "used_chunks": 2, "total_chunks": 735, "state": "mounted"},
            {"slot": 2, "name": "bay2.img", "uuid": "DEMO0002", "size_bytes": 4 * 1024 * 1024, "used_chunks": 2, "total_chunks": 991, "state": "mounted"},
            {"slot": 3, "name": "bay3.img", "uuid": "DEMO0003", "size_bytes": 6 * 1024 * 1024, "used_chunks": 2, "total_chunks": 1503, "state": "mounted"},
        ],
        "pulled_slots": [],
        "last_bitrot_note": "Demo preview — launch `python emulation/virtual_drobo.py` and connect to 127.0.0.1 for live execution!",
        "pmu_version": "1.0.0x307C",
        "pmu_fctl3_unlocks": 0,
        "nbd_port": 10810,
        "nbd_mode": "read-write",
    }


def fetch_virtual_playground_status(host: str) -> dict[str, Any]:
    """Query `playground-status` JSON from a live Virtual Drobo (or return demo state)."""
    if not host or host.lower().startswith("demo"):
        return {"ok": True, "playground": _demo_virtual_playground_state()}
    with leds.DroboNetClient(host, timeout=6.0) as client:
        r = client.send_tmcmd(51, "<Params><ESACommand>playground-status</ESACommand></Params>")
        raw = leds.extract_result_details(r).strip()
    try:
        pg = json.loads(raw)
    except Exception as exc:
        raise ValueError(
            f"Host {host} is not running OpenDrobo Virtual Drobo (`playground-status` returned non-JSON)."
        ) from exc
    return {"ok": True, "playground": pg}


def run_virtual_playground_action(*, host: str, action: str, arg: str = "") -> dict[str, Any]:
    """Execute one allowlisted Virtual Playground action over CmdID 51 and return updated state."""
    if action not in _ALLOWED_VIRTUAL_ACTIONS:
        raise ValueError(f"Unsupported virtual playground action: {action!r}")
    if arg and not re.fullmatch(r"[A-Za-z0-9._-]{1,16}", arg):
        raise ValueError(f"Invalid virtual playground argument: {arg!r}")
    cmdline = f"{action} {arg}".strip() if arg else action
    if not host or host.lower().startswith("demo"):
        return {
            "ok": True,
            "demo": True,
            "command": cmdline,
            "output": f"[Demo] Simulated `{cmdline}` — start `python emulation/virtual_drobo.py` and connect to 127.0.0.1 to run this live on a real OBR1 pool!",
            "playground": _demo_virtual_playground_state(),
        }
    with leds.DroboNetClient(host, timeout=15.0) as client:
        r = client.send_tmcmd(51, f"<Params><ESACommand>{html.escape(cmdline)}</ESACommand></Params>")
        out = leds.extract_result_details(r)
        r_st = client.send_tmcmd(51, "<Params><ESACommand>playground-status</ESACommand></Params>")
        raw_st = leds.extract_result_details(r_st).strip()
    pg = None
    try:
        pg = json.loads(raw_st)
    except Exception:
        pg = None
    return {"ok": True, "command": cmdline, "output": out, "playground": pg}


def generate_drobodr_config(
    *,
    target_path: str = "/srv/drobo-backup",
    username: str = "drobodr",
    password: str = "ChangeMeStrongPass!",
    allowed_hosts: str = "192.168.0.0/24",
    port: int = 873,
    target_os: str = "linux",
) -> dict[str, Any]:
    """Generate a 100% protocol-compatible DroboDR (`rsync --daemon` TCP 873) target configuration."""
    clean_base = target_path.strip().rstrip("/") or "/srv/drobo-backup"
    clean_user = re.sub(r"[^A-Za-z0-9._-]", "", username.strip()) or "drobodr"
    clean_hosts = allowed_hosts.strip() or "192.168.0.0/24"
    port = max(1, min(65535, int(port)))

    rsyncd_conf = "\n".join([
        f"# OpenDrobo DroboDR-Compatible rsyncd.conf ({target_os.upper()} Target)",
        "# Protocol: Standard unencrypted rsync daemon (TCP 873) — USE ONLY ON PRIVATE LAN / WIREGUARD VPN!",
        f"port = {port}",
        "uid = root",
        "gid = root",
        "use chroot = no",
        "read only = no",
        "list = no",
        "secrets file = /etc/rsyncd.secrets",
        f"hosts allow = {clean_hosts}",
        "hosts deny = *",
        "log file = /var/log/drobodr-rsyncd.log",
        "",
        "[FSShares]",
        f"    path = {clean_base}/Shares",
        "    comment = DroboDR Shares Mirror",
        f"    auth users = {clean_user}",
        "",
        "[FSHomeDir]",
        f"    path = {clean_base}/Home",
        "    comment = DroboDR Home Directories",
        f"    auth users = {clean_user}",
        "",
        "[FSConfig]",
        f"    path = {clean_base}/Config",
        "    comment = DroboDR Share/User XML Config",
        f"    auth users = {clean_user}",
        "",
    ])
    secrets_line = f"{clean_user}:{password}"
    setup_cmds = {
        "linux": (
            f"sudo mkdir -p {clean_base}/Shares {clean_base}/Home {clean_base}/Config\n"
            f"printf '%s\\n' '{secrets_line}' | sudo tee /etc/rsyncd.secrets >/dev/null && sudo chmod 600 /etc/rsyncd.secrets\n"
            f"sudo rsync --daemon --config=/etc/rsyncd.conf --no-detach"
        ),
        "unraid": (
            f"mkdir -p {clean_base}/Shares {clean_base}/Home {clean_base}/Config\n"
            f"printf '%s\\n' '{secrets_line}' > /boot/config/drobodr.secrets && chmod 600 /boot/config/drobodr.secrets\n"
            f"rsync --daemon --config=/boot/config/drobodr-rsyncd.conf"
        ),
        "synology": (
            f"# On Synology DSM: Control Panel -> File Services -> rsync -> Enable rsync service (port {port})\n"
            f"# Create shared folder '{clean_base}' and point DroboDR / manual rsync pull at it:\n"
            f"rsync -avh --progress {clean_user}@<DROBO_IP>::FSShares {clean_base}/Shares/"
        ),
        "truenas": (
            f"# On TrueNAS SCALE: Apps -> Install rsyncd app (or System -> Services -> Rsync) exposing\n"
            f"# modules FSShares, FSHomeDir, FSConfig mapped to {clean_base}/{{Shares,Home,Config}}"
        ),
    }.get(target_os.lower(), "")

    return {
        "ok": True,
        "target_os": target_os,
        "port": port,
        "rsyncd_conf": rsyncd_conf,
        "secrets_file": secrets_line,
        "setup_commands": setup_cmds,
        "manual_pull_cmd": f"rsync -axXhh --delete --stats {clean_user}@<DROBO_IP>::FSShares {clean_base}/Shares/",
        "security_note": (
            "DroboDR runs cleartext rsyncd over TCP 873 with NO TLS/SSH encryption. "
            "Never expose TCP 873 to the public internet — always wrap remote replication inside WireGuard or Tailscale!"
        ),
    }


def probe_drobodr_status(host: str) -> dict[str, Any]:
    """Probe DroboDR TCP 873 (rsync daemon) & SSH availability on a Drobo NAS."""
    h = host.strip()
    if h.lower().startswith("demo") or drobo_das.is_das_target(h):
        is_das_t = drobo_das.is_das_target(h)
        return {
            "ok": True,
            "host": h,
            "supported": not is_das_t,
            "rsync_port_873_open": False if is_das_t else True,
            "ssh_port_22_open": False if is_das_t else True,
            "note": (
                "DroboDR is a NAS-only feature (5N2, B810n, B800fs DroboSync, plus hidden 5N parity via SSH)."
                if is_das_t
                else "[Demo] TCP 873 (rsyncd) and TCP 22 (OpenDrobo SSH) active! Works on 5N2, B810n, and even hidden on 5N!"
            ),
            "ssh_commands": [
                "ps | grep rsync",
                "cat /mnt/DroboFS/System/DroboDR/conf/rsync.conf",
                "tail -n 40 /mnt/DroboFS/System/DroboDR/logs/rsync.log",
            ],
        }
    rsync_open = leds.probe_tcp_port(h, 873, timeout=1.5)
    ssh_open = leds.probe_tcp_port(h, 22, timeout=1.5)
    return {
        "ok": True,
        "host": h,
        "supported": True,
        "rsync_port_873_open": rsync_open,
        "ssh_port_22_open": ssh_open,
        "note": (
            f"DroboDR rsync daemon (TCP 873) is {'LISTENING (Target Mode active!)' if rsync_open else 'not listening (Disabled or Source-only mode)'}; "
            f"SSH (TCP 22) is {'OPEN' if ssh_open else 'closed'}."
        ),
        "ssh_commands": [
            f"ssh root@{h} \"ps | grep rsync\"",
            f"ssh root@{h} \"cat /mnt/DroboFS/System/DroboDR/conf/rsync.conf\"",
            f"ssh root@{h} \"tail -n 40 /mnt/DroboFS/System/DroboDR/logs/rsync.log\"",
        ],
    }


def analyze_lifetime_zip_b64(*, filename: str, zip_b64: str) -> dict[str, Any]:
    """Run `tools/drobo_lifetime_stats.py` on an uploaded stock Drobo Dashboard Diagnostics `.zip`."""
    if not zip_b64:
        raise ValueError("No Diagnostics .zip data provided.")
    # Strip optional data URL prefix
    if "," in zip_b64[:80]:
        zip_b64 = zip_b64.split(",", 1)[1]
    raw = base64.b64decode(zip_b64)
    if len(raw) > 60 * 1024 * 1024:
        raise ValueError("Diagnostics .zip exceeds 60 MiB upload limit.")
    if raw[:2] != b"PK":
        raise ValueError("Uploaded file is not a valid .zip archive (expected Drobo Dashboard Diagnostics .zip).")

    import drobo_lifetime_stats as dls  # noqa: E402

    with tempfile.TemporaryDirectory() as td:
        zp = Path(td) / (Path(filename).name or "diagnostics.zip")
        zp.write_bytes(raw)
        diag_data = dls.collect_from_diag_zip(zp)
        stats = dls.analyze_lifetime_stats(diag_data=diag_data)
        summary_txt = dls.render_terminal_summary(stats)
        md_txt = dls.render_markdown_report(stats)

    return {
        "ok": True,
        "filename": filename,
        "stats": stats,
        "summary_text": summary_txt,
        "markdown": md_txt,
    }


def make_demo_lifetime_stats() -> dict[str, Any]:
    """Offline demo preview for the Lifetime Biography & Heirloom Stats tab."""
    demo_stats = {
        "identity": {
            "model": "Drobo 5N (Demo Heirloom)",
            "serial": "DRB144401A00550",
            "current_firmware": "4.2.1-8.123.114095",
        },
        "timeline": {
            "first_ts": 1441446000,
            "last_ts": 1796740800,
            "calendar_days": 4112.2,
            "dom_boot_count": 207,
            "logged_boots": 207,
            "firmware_history": [
                {"version": "3.1.1"},
                {"version": "3.2.3"},
                {"version": "3.5.14"},
                {"version": "4.2.1"},
            ],
        },
        "uptime": {
            "total_logged_secs": 42173.7 * 3600,
            "duty_cycle_pct": 42.7,
            "sessions_tracked": 210,
            "longest_session_secs": 5424.0 * 3600,
            "longest_session_end_ts": 1751846400,
        },
        "drives": [f"Drive-{i}" for i in range(8)],
        "failures_and_rebuilds": {
            "rebuilds_completed": 10,
            "expunged_or_failed_events": [1, 2, 3, 4],
            "logical_disks_removed": list(range(9)),
        },
        "maintenance": {
            "scrub_runs_completed": 121,
            "total_userdata_zones_scrubbed": 157323,
            "peak_scrub_mibs": 489.0,
        },
        "capacity": {
            "peak_used_gib": 9.41 * 1024,
            "peak_total_gib": 10.85 * 1024,
            "lowest_free_pct": 0.0,
        },
        "power_and_crashes": {
            "clean_shutdowns": 199,
            "unexpected_reboots": 2,
            "crashlog_files": [],
        },
    }
    summary = (
        "========================================================================\n"
        "  OPENDROBO LIFETIME BIOGRAPHY & STATS -- Drobo 5N (DRB144401A00550)\n"
        "========================================================================\n"
        "  Birthday (1st Log): 2015-09-05 -> 2026-12-08 (11.26 yrs)\n"
        "  Lifetime Boots    : 207\n"
        "  Logged Power-On   : 42,173.7 hrs (1,757d 05h 39m, ~4.81 yrs)\n"
        "  Longest Streak    : 5,424.0 hrs (226d 00h 00m, ~0.62 yrs)\n"
        "  Rebuilds / Scrubs : 10 rebuilds, 121 scrubs (157,323 zones, peak 489 MiB/s)\n"
        "========================================================================"
    )
    return {
        "ok": True,
        "filename": "demo_heirloom_5n.zip",
        "stats": demo_stats,
        "summary_text": summary,
        "markdown": f"# OpenDrobo Demo Lifetime Biography\n\n```\n{summary}\n```\n",
    }


_WEB_MAX_BODY_BYTES = 16 * 1024 * 1024       # 16 MiB default JSON cap
_WEB_MAX_UPLOAD_BYTES = 128 * 1024 * 1024    # 128 MiB cap for lifetime-stats ZIP uploads
_WEB_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _is_loopback_host(host_hdr: str) -> bool:
    if not host_hdr:
        return False
    h = host_hdr.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        h = h[: end + 1] if end != -1 else h
    elif ":" in h:
        h = h.rsplit(":", 1)[0]
    return h in _WEB_LOOPBACK_HOSTS


class OpenDroboHandler(BaseHTTPRequestHandler):
    server_version = "OpenDroboWeb/2.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("OPENDROBO_WEB_VERBOSE"):
            super().log_message(fmt, *args)

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _check_security(self, *, is_post: bool, is_api: bool) -> bool:
        auth_token: str | None = getattr(self.server, "auth_token", None)
        bind_addr: str = getattr(self.server, "bind_addr", "127.0.0.1")

        # 1. DNS rebinding guard on unauthenticated loopback
        if not auth_token and _is_loopback_host(bind_addr):
            host_hdr = self.headers.get("Host", "")
            if host_hdr and not _is_loopback_host(host_hdr):
                self._send_json(403, {"ok": False, "error": "Forbidden: non-loopback Host header rejected"})
                return False

        # 2. Optional Bearer token guard for API routes (auto-enabled on --lan unless --no-auth)
        if auth_token and is_api:
            auth_hdr = self.headers.get("Authorization", "")
            supplied = (
                auth_hdr[7:].strip()
                if auth_hdr.startswith("Bearer ")
                else self.headers.get("X-OpenDrobo-Token", "").strip()
            )
            if not supplied or not hmac.compare_digest(supplied, auth_token):
                self._send_json(401, {"ok": False, "error": "Unauthorized: valid Bearer token required"})
                return False

        # 3. Cross-origin browser CSRF guard on POST
        if is_post:
            origin = self.headers.get("Origin", "").strip()
            if origin:
                ohost = urlparse(origin).hostname or ""
                req_host = self.headers.get("Host", "")
                req_hostname = req_host.split(":", 1)[0].lower() if req_host else ""
                if not _is_loopback_host(ohost) and (not req_hostname or ohost.lower() != req_hostname):
                    self._send_json(403, {"ok": False, "error": "Forbidden: cross-origin POST rejected (CSRF guard)"})
                    return False
        return True

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        is_api = parsed.path.startswith("/api/")
        if not self._check_security(is_post=False, is_api=is_api):
            return
        if parsed.path == "/api/info":
            self._send_json(
                200,
                {
                    "ok": True,
                    "app": "OpenDrobo Web Dashboard",
                    "version": "2.1",
                    "presets": [
                        {"id": name, "description": desc}
                        for name, desc in leds.PRESET_DESCRIPTIONS.items()
                    ],
                    "common_tmcmds": COMMON_TMCMDS,
                    "das_modepages": drobo_das.COMMON_DAS_MODEPAGES,
                    "device_catalog": build_device_firmware_catalog(),
                    "firmwares": list_local_firmwares(),
                    "show": SHOW_CTRL.state_dict(),
                },
            )
            return

        rel = "index.html" if parsed.path in ("/", "") else parsed.path.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        body = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        self.send_response(200)
        self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"ok": False, "error": "Invalid Content-Length header"})
            return
        max_len = _WEB_MAX_UPLOAD_BYTES if parsed.path == "/api/lifetime-stats" else _WEB_MAX_BODY_BYTES
        if length < 0 or length > max_len:
            self._send_json(413, {"ok": False, "error": f"Request body exceeds {max_len} byte limit"})
            return
        if not self._check_security(is_post=True, is_api=True):
            if 0 < length <= 65536:
                try:
                    _ = self.rfile.read(length)
                except OSError:
                    pass
            return
        try:
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            code, payload = _handle_api_post(parsed.path, data)
            self._send_json(code, payload)
        except PermissionError as exc:
            self._send_json(403, {"ok": False, "locked": True, "error": str(exc)})
        except Exception as exc:  # noqa: BLE001
            self._send_json(400, {"ok": False, "error": str(exc)})


def _lan_ip_hint() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))
        return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def create_server(
    bind: str = "127.0.0.1",
    port: int = 8085,
    *,
    auth_token: str | None = None,
) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer((bind, port), OpenDroboHandler)
    srv.bind_addr = bind  # type: ignore[attr-defined]
    srv.auth_token = auth_token  # type: ignore[attr-defined]
    return srv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="opendrobo_web.py",
        description="Zero-dependency self-hosted OpenDrobo Web Dashboard for Windows, macOS & Linux.",
    )
    parser.add_argument("--bind", default="127.0.0.1", help="Bind address (default: 127.0.0.1; use --lan for 0.0.0.0)")
    parser.add_argument("--lan", action="store_true", help="Bind 0.0.0.0 so phones/tablets on your private Wi-Fi can open it")
    parser.add_argument("--port", type=int, default=8085, help="HTTP port (default: 8085)")
    parser.add_argument("--token", default=os.environ.get("OPENDROBO_WEB_TOKEN"), help="Bearer token for /api/* auth (auto-generated with --lan unless --no-auth)")
    parser.add_argument("--no-auth", action="store_true", help="Disable automatic Bearer token on --lan (trusted private LAN only)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser on startup")
    args = parser.parse_args(argv)

    bind_addr = "0.0.0.0" if args.lan else args.bind
    auth_token = args.token
    if not auth_token and not args.no_auth and not _is_loopback_host(bind_addr):
        auth_token = secrets.token_hex(16)
    srv = create_server(bind=bind_addr, port=args.port, auth_token=auth_token)
    actual_port = srv.server_address[1]
    local_url = f"http://127.0.0.1:{actual_port}"
    print("=" * 70)
    print("  OpenDrobo Web Dashboard (v2.2 — Dynamic 4/5/8/12-Bay, OBR2 Pools, Deep FW Audit & DroboDR)")
    print("=" * 70)
    print(f"  Local URL : {local_url}")
    if bind_addr == "0.0.0.0":
        print(f"  Phone/LAN : http://{_lan_ip_hint()}:{actual_port}  (trusted private Wi-Fi only!)")
    if auth_token:
        print(f"  API Token : {auth_token}  (pass via Authorization: Bearer <token> or X-OpenDrobo-Token)")
    print("  Tip       : Click 'Scan LAN', enter your 5N IP, or test Demo Stock/v1/v2!")
    print("  Stop      : Press Ctrl+C to stop server cleanly")
    print("=" * 70)

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(local_url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down OpenDrobo Web Dashboard...")
    finally:
        SHOW_CTRL.stop()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
