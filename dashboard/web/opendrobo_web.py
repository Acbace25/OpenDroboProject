#!/usr/bin/env python3
"""OpenDrobo Web Dashboard — Zero-Dependency Self-Hosted Dashboard for Windows, macOS & Linux.

Talks directly to your Drobo 5N (stock firmware, Custom FW v1, or Custom FW v2) over Ethernet
using our verified UDP 5002 + TCP 5000 + TCP 5001 protocol — no Drobo cloud servers, no pip
installs, and no external CDNs!

Quick Start (Windows / macOS / Linux):
    python dashboard/web/opendrobo_web.py
    # Opens http://127.0.0.1:8085 automatically in your browser!

    # Allow phones/tablets on your private home Wi-Fi to access it too:
    python dashboard/web/opendrobo_web.py --lan --port 8085

WARNING: Use strictly on a private trusted home/lab LAN. Provided AS-IS under GPL-3.0 with no warranty.
"""

from __future__ import annotations

import argparse
import html
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_WEB_DIR = Path(__file__).resolve().parent
_DASH_DIR = _WEB_DIR.parent
_REPO_ROOT = _DASH_DIR.parent
_LEDS_DIR = _REPO_ROOT / "tools" / "drobo5n-leds"
_TSAK_DIR = _DASH_DIR / "reference" / "tsak"

for _p in (str(_LEDS_DIR), str(_TSAK_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import drobo5n_leds as leds  # noqa: E402
import drobo_vitals as vitals  # noqa: E402

STATIC_DIR = _WEB_DIR / "static"


# ---------------------------------------------------------------------------
# Telemetry Parsers & Demo Snapshot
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


def _fmt_uptime(secs: int) -> str:
    d, rem = divmod(max(0, secs), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d}d {h:02d}h {m:02d}m"


def _bay_colors_from_slots(slots: list[dict[str, Any]]) -> list[str]:
    """Map `<mSlotsExp>` health labels onto 5 front-panel LED colors (Bay 0 Top .. Bay 4 Bot)."""
    colors = ["off"] * 5
    for idx, s in enumerate(slots[:5]):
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
        colors[0] = "red"  # Diskless "Add a drive" indicator on Bay 0
    return colors


def make_demo_status() -> dict[str, Any]:
    """Rich offline demo snapshot so anyone can explore the Dashboard UI with zero hardware."""
    return {
        "ok": True,
        "demo": True,
        "host": "demo",
        "model": "Drobo 5N (Demo Simulation)",
        "name": "OpenDrobo-Lab",
        "serial": "DRB134201A0DEMO",
        "firmware": "4.2.1-8.123.114095",
        "health": "Good",
        "uptime": "4d 11h 28m",
        "temperature_c": 34,
        "cap_total": 4_000_000_000_000,
        "cap_used": 1_850_000_000_000,
        "cap_free": 2_150_000_000_000,
        "cap_pct": 46.3,
        "relayout_count": 0,
        "capabilities": {
            "cmd51": True,
            "v2_bays": True,
            "v2_activity": True,
            "ssh_open": True,
        },
        "network": {
            "IP Address": "192.168.0.112 (Demo)",
            "MAC Address": "00:1A:62:DE:MO:5N",
            "Port Speed": "1000 Mbps",
            "Port Duplex": "Full",
        },
        "battery": {
            "ac_mv": 12145,
            "battery_mv": 4120,
            "battery_status": "HEALTHY",
            "raw": "AC rail = 12145mV, battery = 4120mV (Demo)",
        },
        "temps": {
            "max_c": 34,
            "avg_c": 31,
            "fan_speed": 1,
            "cpu_c": 54,
            "pmu_c": 42,
            "slots_c": {"0": 31, "1": 30, "2": 32, "3": 34, "4": 29},
        },
        "slots": [
            {"slot": "0", "health": "Good", "make": "WDC WD20EFRX", "capacity": 2_000_398_934_016, "temp_c": "31", "errors": "0"},
            {"slot": "1", "health": "Good", "make": "ST2000DM008", "capacity": 2_000_398_934_016, "temp_c": "30", "errors": "0"},
            {"slot": "2", "health": "Good", "make": "WDC WD10EZRX", "capacity": 1_000_204_886_016, "temp_c": "32", "errors": "0"},
            {"slot": "3", "health": "Warning", "make": "Hitachi HDS721050", "capacity": 500_107_862_016, "temp_c": "34", "errors": "0"},
            {"slot": "4", "health": "empty", "make": "", "capacity": 0, "temp_c": "", "errors": "0"},
        ],
        "apps": [
            {"name": "OpenDrobo SSH (Dropbear)", "version": "2018.76", "running": True, "description": "Built-in Custom FW v2 persistent Admin SSH + vxsh"},
        ],
        "panel": {
            "bays": ["green", "green", "green", "amber", "off"],
            "blue_mask": 0b0000011111,
            "power": "green",
            "activity": True,
            "brightness": 26,
            "label": "Demo Live Status",
        },
    }


def fetch_full_status(host: str, timeout: float = 6.0) -> dict[str, Any]:
    """Query a real Drobo 5N over UDP 5002 + TCP 5000 + TCP 5001 (+ v1/v2 CmdID 51 & SSH)."""
    host = host.strip()
    if not host:
        raise ValueError("Please enter a Drobo 5N IP address (or 'demo').")
    if host.lower() == "demo":
        return make_demo_status()

    update: dict[str, Any] = {}
    sysinfo: dict[str, Any] = {}
    network: dict[str, str] = {}
    apps: list[dict[str, Any]] = []
    caps = {"cmd51": False, "v2_bays": False, "v2_activity": False, "ssh_open": False}
    battery: dict[str, Any] = {}
    temps: dict[str, Any] = {}

    caps["ssh_open"] = leds.probe_tcp_port(host, 22, timeout=1.2)
    src_ip = leds._local_ip_for(host)
    src_addr = (src_ip, 0) if src_ip else None

    # 1. UDP 5002 announce
    pkt = leds.build_discovery_packet()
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
                except OSError:
                    pass
            time.sleep(0.15)

    # 2. TCP 5000 notify stream (<ESATMUpdate>)
    notify = socket.create_connection((host, 5000), timeout=timeout, source_address=src_addr)
    notify.settimeout(timeout)
    cmd_sock: socket.socket | None = None
    try:
        for _ in range(6):
            fr = vitals.read_frame(notify)
            if fr and b"<ESATMUpdate>" in fr[3]:
                update = vitals.parse_esaupdate(fr[3])
                break
        esaid = update.get("serial", "")

        # 3. TCP 5001 login + stock CmdIDs (61, 30, 77) + v1/v2 CmdID 51!
        cmd_sock = socket.create_connection((host, 5001), timeout=timeout, source_address=src_addr)
        cmd_sock.settimeout(timeout)
        cmd_sock.sendall(leds.build_login_frame(esaid))
        for _ in range(4):
            fr = vitals.read_frame(cmd_sock)
            if fr and fr[1] == 0x87:
                break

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

        b61 = _tmcmd(61)
        if b61:
            sysinfo = vitals.parse_sysinfo(b61)
        b30 = _tmcmd(30, "<Params><Network>Network</Network></Params>")
        if b30:
            network = vitals.parse_networkconfig(b30)
        b77 = _tmcmd(77)
        if b77 and b"<DroboApps" in b77:
            apps = vitals.parse_droboapps(b77)

        # Probe v1 CmdID 51 & v2 LEDs + live Battery/Temps!
        b51 = _tmcmd(51, "<Params><ESACommand>ledman</ESACommand></Params>")
        s51 = b51.decode("utf-8", "replace")
        if "showLEDCommandHandler" in s51 or "LEDMan" in s51 or "<Result>0</Result>" in s51:
            caps["cmd51"] = True
            lt = leds.extract_result_details(
                _tmcmd(51, "<Params><ESACommand>ledtest</ESACommand></Params>").decode("utf-8", "replace")
            )
            if "[v2]" in lt:
                caps["v2_bays"] = True
                caps["v2_activity"] = "hex14" in lt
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
    finally:
        for sk in (cmd_sock, notify):
            if sk is not None:
                try:
                    sk.close()
                except OSError:
                    pass

    cap_total = int(update.get("cap_total", 0) or 0)
    cap_used = int(update.get("cap_used", 0) or 0)
    cap_free = int(update.get("cap_free", 0) or 0)
    cap_pct = round((cap_used / cap_total) * 100.0, 1) if cap_total else 0.0
    blue_count = round(cap_pct / 10.0) if cap_total else 0

    raw_slots = update.get("slots", [])
    clean_slots = [
        {
            "slot": s.get("slot", str(i)),
            "health": vitals.disk_state_label(s.get("disk_state", ""), s.get("status", "")),
            "make": s.get("make", ""),
            "serial": s.get("serial", ""),
            "fw": s.get("fw", ""),
            "capacity": int(s.get("capacity", 0) or 0),
            "temp_c": s.get("temp_c", ""),
            "errors": s.get("errors", "0"),
        }
        for i, s in enumerate(raw_slots)
    ]

    uptime_s = int(sysinfo["uptime_s"]) if sysinfo.get("uptime_s") else None
    return {
        "ok": True,
        "demo": False,
        "host": host,
        "model": update.get("model") or "Drobo 5N",
        "name": update.get("name") or "Drobo",
        "serial": (update.get("serial") or "").upper(),
        "firmware": update.get("firmware") or "?",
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
        "slots": clean_slots,
        "apps": apps,
        "panel": {
            "bays": _bay_colors_from_slots(raw_slots),
            "blue_mask": leds._blue_bar(blue_count),
            "power": "green",
            "activity": False,
            "brightness": 25,
            "label": "Live Hardware Status",
        },
    }


# ---------------------------------------------------------------------------
# Background Light-Show Streamer (Thread-Safe, Clean Restore on Stop!)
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
        if t is not None and t.is_alive():
            t.join(timeout=3.0)
        with self._lock:
            target = restore_host or self.host
            self.active = False
            self.preset = ""
            self._thread = None
        if target and target.lower() != "demo":
            try:
                with leds.DroboNetClient(target, timeout=5.0) as client:
                    use_v2 = leds.detect_v2_bays_net(client)
                    leds.restore_stock_leds_net(client, restore_bays=use_v2)
            except Exception:  # noqa: BLE001
                pass

    def start(self, host: str, preset: str, speed: float = 1.0, cycles: int = 0) -> dict[str, Any]:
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
            is_demo = host.lower() == "demo"
            client: leds.DroboNetClient | None = None
            use_v2 = False
            try:
                if not is_demo:
                    client = leds.DroboNetClient(host, timeout=6.0)
                    client.connect()
                    use_v2 = leds.detect_v2_bays_net(client)

                last_bay: int | None = None
                last_blue: int | None = None
                last_pwr: str | None = None
                last_lvl: int | None = None
                min_s = 0.02 if allow_fast else leds.MIN_SAFE_DELAY_SEC
                cyc = 0
                while not self._stop_ev.is_set() and (cycles == 0 or cyc < cycles):
                    cyc += 1
                    for fr in frames:
                        if self._stop_ev.is_set():
                            break
                        t0 = time.monotonic()
                        self.set_panel(
                            {
                                "bays": list(fr.bays),
                                "blue_mask": fr.blue_mask,
                                "power": fr.power,
                                "activity": fr.activity,
                                "brightness": fr.brightness if fr.brightness is not None else 25,
                                "label": f"{preset} — {fr.label}",
                            }
                        )
                        if client is not None:
                            cmds: list[str] = []
                            if use_v2:
                                bm = leds.encode_bay_leds_vxworks(fr.bays, activity=fr.activity)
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
                                client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")

                        target_s = max(min_s, base_delay * fr.delay_scale)
                        rem = target_s - (time.monotonic() - t0)
                        if rem > 0:
                            self._stop_ev.wait(rem)
            except Exception as exc:  # noqa: BLE001
                with self._lock:
                    self.last_error = str(exc)
            finally:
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
# HTTP Server & JSON API
# ---------------------------------------------------------------------------

def _handle_api_post(path: str, data: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    host = str(data.get("host", "")).strip()

    if path == "/api/status":
        status = fetch_full_status(host)
        if not SHOW_CTRL.active:
            SHOW_CTRL.set_panel(status["panel"])
        return 200, status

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
        SHOW_CTRL.stop()
        bays = [leds._norm_color(str(c)) for c in data.get("bays", ["green"] * 5)]
        blue_mask = int(data.get("blue_mask", 0)) & 0x3FF
        power = leds._norm_color(str(data.get("power", "green")))
        activity = bool(data.get("activity", False))
        brightness = int(data.get("brightness", 25))
        panel = {
            "bays": bays,
            "blue_mask": blue_mask,
            "power": power,
            "activity": activity,
            "brightness": max(0, min(31, brightness)),
            "label": "Custom Static Lights",
        }
        SHOW_CTRL.set_panel(panel)
        if host and host.lower() != "demo":
            with leds.DroboNetClient(host, timeout=6.0) as client:
                use_v2 = leds.detect_v2_bays_net(client)
                cmds = [
                    f"ledseq capacity default {blue_mask:x}",
                    f"ledtest power {power}",
                    f"ledLevel {leds.pmu_to_esa_ledlevel(brightness)}",
                ]
                if use_v2:
                    bm = leds.encode_bay_leds_vxworks(bays, activity=activity)
                    cmds.insert(0, f"ledtest bays {bm:x}")
                for c in cmds:
                    client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
        return 200, {"ok": True, "panel": panel}

    if path == "/api/action":
        action = str(data.get("action", "")).strip().lower()
        val = data.get("value")
        if host.lower() == "demo":
            return 200, {"ok": True, "message": f"[Demo] Executed action '{action}' (value={val})"}
        if action == "restore":
            SHOW_CTRL.stop(restore_host=host)
            return 200, {"ok": True, "message": "Restored stock Drobo LEDs."}
        with leds.DroboNetClient(host, timeout=6.0) as client:
            if action == "identify":
                sec = max(1, min(120, int(val or 10)))
                client.send_tmcmd(26, f"<Params><IdentifyInterval>{sec}</IdentifyInterval></Params>")
                return 200, {"ok": True, "message": f"Blinking Identify LEDs for {sec}s (CmdID 26)."}
            if action == "night_mode":
                client.send_tmcmd(76)
                return 200, {"ok": True, "message": "Toggled Night Mode (CmdID 76)."}
            if action == "dim":
                lvl = max(1, min(64, int(val or 50)))
                client.send_tmcmd(51, f"<Params><ESACommand>ledLevel {lvl}</ESACommand></Params>")
                return 200, {"ok": True, "message": f"Set LED brightness level to {lvl}/64."}
        raise ValueError(f"Unsupported action: {action!r}")

    if path == "/api/vxcmd":
        cmd_str = str(data.get("command", "")).strip()
        if not cmd_str:
            raise ValueError("Enter a VxWorks command (e.g. showBattState, showPMUTemps, help).")
        if host.lower() == "demo":
            demo_out = {
                "showbattstate": "AC rail = 12145mV, battery = 4120mV (Demo Simulation)",
                "showpmutemps": "PMU Maximum temp = 34C, Average temp = 31C, Fan speed = 1\nSlot 0: 31C, Slot 1: 30C, Slot 2: 32C, Slot 3: 34C, Slot 4: 29C\nCPU Core Temp = 54C, PMU Core Temp = 42C",
                "ledtest": "ledtest [v2]: power <col> | bays <hex14>",
                "version": "OpenDrobo Demo Mode — Drobo 5N FW 4.2.1-8.123.114095",
            }.get(cmd_str.lower(), f"[Demo] Simulated output for `{cmd_str}` — enter a real Drobo 5N IP to run live!")
            return 200, {"ok": True, "command": cmd_str, "output": demo_out}

        with leds.DroboNetClient(host, timeout=8.0) as client:
            resp = client.send_tmcmd(51, f"<Params><ESACommand>{html.escape(cmd_str)}</ESACommand></Params>")
            out = leds.extract_result_details(resp)
            if cmd_str.lower() == "showpmustate" and "PMU state" not in out:
                out += "\n(Note: stock `showPMUState` calls printf() -> UART0 JP3 serial only; use `showBattState`, `showPMUTemps`, `batVoltHistory`, or `cpuTempHistory` over LAN!)"
            return 200, {"ok": True, "command": cmd_str, "output": out or "(empty reply)"}

    return 404, {"ok": False, "error": f"Unknown API endpoint: {path}"}


class OpenDroboHandler(BaseHTTPRequestHandler):
    server_version = "OpenDroboWeb/1.2"

    def log_message(self, fmt: str, *args: Any) -> None:  # keep console clean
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

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/info":
            self._send_json(
                200,
                {
                    "ok": True,
                    "app": "OpenDrobo Web Dashboard",
                    "version": "1.2",
                    "presets": [
                        {"id": name, "description": desc}
                        for name, desc in leds.PRESET_DESCRIPTIONS.items()
                    ],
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
            raw = self.rfile.read(length) if length > 0 else b"{}"
            data = json.loads(raw.decode("utf-8")) if raw else {}
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object")
            code, payload = _handle_api_post(parsed.path, data)
            self._send_json(code, payload)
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


def create_server(bind: str = "127.0.0.1", port: int = 8085) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((bind, port), OpenDroboHandler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="opendrobo_web.py",
        description="Zero-dependency self-hosted OpenDrobo Web Dashboard for Windows, macOS & Linux.",
    )
    parser.add_argument("--bind", default="127.0.0.1", help="Bind address (default: 127.0.0.1; use --lan for 0.0.0.0)")
    parser.add_argument("--lan", action="store_true", help="Bind 0.0.0.0 so phones/tablets on your private Wi-Fi can open it")
    parser.add_argument("--port", type=int, default=8085, help="HTTP port (default: 8085)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser on startup")
    args = parser.parse_args(argv)

    bind_addr = "0.0.0.0" if args.lan else args.bind
    srv = create_server(bind=bind_addr, port=args.port)
    actual_port = srv.server_address[1]
    local_url = f"http://127.0.0.1:{actual_port}"
    print("=" * 68)
    print("  OpenDrobo Web Dashboard (v1.2 — Zero-Dependency Local Server)")
    print("=" * 68)
    print(f"  Local URL : {local_url}")
    if bind_addr == "0.0.0.0":
        print(f"  Phone/LAN : http://{_lan_ip_hint()}:{actual_port}  (trusted private Wi-Fi only!)")
    print("  Tip       : Enter your Drobo 5N IP (e.g. 192.168.0.112) or click 'Demo Mode'")
    print("  Stop      : Press Ctrl+C to stop server cleanly")
    print("=" * 68)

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
