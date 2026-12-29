#!/usr/bin/env python3
"""OpenDrobo Classic / Legacy Drobo Service (`emulation/drobo-service/drobo_svc.py`).

Purely dedicated to authentic legacy Drobo hardware and Legacy BeyondRAID disk packs
(Emulator #1 inside `emulation/` — separate from Emulator #2 `OpenBeyondRAID` Virtual Drobo):
  1. Mainline Linux Hardware Daemon (built for `george-debian-drobo-5n` Debian 13 & future
     mainline Linux ports on real Drobo chassis):
       - Drives real I2C `PCA9555` front-panel LEDs (`TWSI1 0x20` 5-bay + `TWSI0 0x21` 10-blue)
       - Staggers drive bay power (`TWSI1 0x23`)
       - Refreshes TI MSP430 PMU fan speed `FT16`..`FT31` every 30s on `/dev/ttyS2`
       - Watches SoC `GPIO 40` power button and triggers clean bay unpower + PMU `S\n` power-off
  2. Cross-Platform Legacy BeyondRAID Pack Host (Linux / Windows / macOS):
       - Strictly read-only detection & inspection of physical Legacy BeyondRAID drives or `.img` packs
       - Syncs real pack fill percentage & bay health directly to the front-panel LEDs
  3. Authentic Drobo LAN Protocol Responder (`UDP 5002` + `TCP 5000`/`5001`) + Local REST API (`127.0.0.1:8095`)

Usage:
  python emulation/drobo-service/drobo_svc.py list-models
  python emulation/drobo-service/drobo_svc.py status --model 5n
  python emulation/drobo-service/drobo_svc.py run --model 5n --http-port 8095 --auto-detect-pack
  python emulation/drobo-service/drobo_svc.py run --model 5n --live-hardware --enable-drobo-protocol  # On Debian 13 5N!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import hmac
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from beyondraid_host import LegacyBeyondRaidHost  # noqa: E402
from drobo_protocol import LegacyDroboProtocolServer  # noqa: E402
from hardware_hal import DroboHardwareHAL  # noqa: E402
from models import LEGACY_DROBO_MODELS  # noqa: E402


_MAX_SVC_BODY_BYTES = 1024 * 1024  # 1 MiB cap for local/LAN JSON control bodies
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def _is_loopback_host(host_hdr: str) -> bool:
    if not host_hdr:
        return False
    h = host_hdr.strip().lower()
    if h.startswith("["):
        end = h.find("]")
        h = h[: end + 1] if end != -1 else h
    elif ":" in h:
        h = h.rsplit(":", 1)[0]
    return h in _LOOPBACK_HOSTS


class LegacyDroboService:
    """Coordinating daemon owning `DroboHardwareHAL`, `LegacyBeyondRaidHost`, HTTP API, & LAN protocol."""

    def __init__(
        self,
        model_key: str = "5n",
        *,
        allow_live_hardware: bool = False,
        http_host: str = "127.0.0.1",
        http_port: int = 8095,
        auth_token: str | None = None,
        enable_drobo_protocol: bool = False,
        fan_interval_s: float = 30.0,
        button_poll_s: float = 1.0,
    ) -> None:
        self.hal = DroboHardwareHAL(model_key, allow_live_hardware=allow_live_hardware)
        self.pack_host = LegacyBeyondRaidHost(self.hal)
        self.http_host = http_host
        self.http_port = http_port
        self.auth_token = auth_token
        self.enable_drobo_protocol = enable_drobo_protocol
        self.fan_interval_s = fan_interval_s
        self.button_poll_s = button_poll_s
        self.protocol: LegacyDroboProtocolServer | None = None
        self._httpd: ThreadingHTTPServer | None = None
        self._stop = threading.Event()
        self._started_at = time.time()

    def status_payload(self) -> dict[str, Any]:
        return {
            "service": "OpenDrobo Legacy Hardware & BeyondRAID Service",
            "version": "1.0.0",
            "uptime_s": round(time.time() - self._started_at, 1),
            "hardware": self.hal.to_dict(),
            "legacy_pack": self.pack_host.to_dict(),
            "drobo_protocol_active": self.protocol is not None,
            "supported_models_count": len(LEGACY_DROBO_MODELS),
        }

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        svc = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send_json(self, code: int, obj: Any) -> None:
                raw = json.dumps(obj, indent=2).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _check_security(self, *, is_post: bool) -> bool:
                # 1. Optional Bearer token authentication (mandatory for non-loopback binds unless --no-auth)
                if svc.auth_token:
                    auth_hdr = self.headers.get("Authorization", "")
                    supplied = auth_hdr[7:].strip() if auth_hdr.startswith("Bearer ") else self.headers.get("X-OpenDrobo-Token", "").strip()
                    if not supplied or not hmac.compare_digest(supplied, svc.auth_token):
                        self._send_json(401, {"error": "Unauthorized: valid Bearer token required"})
                        return False
                elif _is_loopback_host(svc.http_host):
                    # DNS rebinding guard on unauthenticated loopback
                    host_hdr = self.headers.get("Host", "")
                    if host_hdr and not _is_loopback_host(host_hdr):
                        self._send_json(403, {"error": "Forbidden: non-loopback Host header rejected"})
                        return False
                # 2. Cross-origin browser CSRF guard on POST
                if is_post:
                    origin = self.headers.get("Origin", "").strip()
                    if origin:
                        ohost = urlparse(origin).hostname or ""
                        req_host = self.headers.get("Host", "")
                        if not _is_loopback_host(ohost) and (not req_host or ohost.lower() != req_host.split(":", 1)[0].lower()):
                            self._send_json(403, {"error": "Forbidden: cross-origin POST rejected (CSRF guard)"})
                            return False
                return True

            def do_GET(self) -> None:  # noqa: N802
                if not self._check_security(is_post=False):
                    return
                if self.path in ("/", "/api/status"):
                    self._send_json(200, svc.status_payload())
                elif self.path == "/api/models":
                    self._send_json(200, {k: {"name": v.display_name, "bays": v.bays, "soc": v.soc, "pmu": v.pmu_mcu, "released": v.released} for k, v in LEGACY_DROBO_MODELS.items()})
                elif self.path == "/api/pack":
                    self._send_json(200, svc.pack_host.to_dict())
                elif self.path == "/api/hardware":
                    self._send_json(200, svc.hal.to_dict())
                else:
                    self._send_json(404, {"error": f"Unknown endpoint {self.path}"})

            def do_POST(self) -> None:  # noqa: N802
                try:
                    n = int(self.headers.get("Content-Length", "0") or "0")
                except ValueError:
                    self._send_json(400, {"error": "Invalid Content-Length header"})
                    return
                if n < 0 or n > _MAX_SVC_BODY_BYTES:
                    self._send_json(413, {"error": f"Request body exceeds {_MAX_SVC_BODY_BYTES} byte limit"})
                    return
                if not self._check_security(is_post=True):
                    if 0 < n <= 65536:
                        try:
                            _ = self.rfile.read(n)
                        except OSError:
                            pass
                    return
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8")) if n > 0 else {}
                    if not isinstance(body, dict):
                        raise ValueError("JSON body must be an object")
                except Exception as exc:
                    self._send_json(400, {"error": f"Invalid JSON body: {exc}"})
                    return
                if self.path == "/api/leds":
                    if "bay_colors" in body:
                        svc.hal.set_bay_leds(list(body["bay_colors"]))
                    if "blue_lit_count" in body:
                        svc.hal.set_blue_capacity_bar(int(body["blue_lit_count"]))
                    if "brightness_pwm" in body or "night_mode" in body:
                        svc.hal.set_brightness(int(body.get("brightness_pwm", svc.hal.state.brightness_pwm)), night_mode=bool(body.get("night_mode", False)))
                    if body.get("cylon"):
                        svc.hal.run_boot_cylon(cycles=1, step_delay_s=0.0)
                    self._send_json(200, svc.hal.to_dict())
                elif self.path == "/api/fan":
                    pwm = svc.hal.update_fan_from_temps(body.get("soc_temp_c"), body.get("max_disk_temp_c"))
                    self._send_json(200, {"fan_pwm": pwm, "hardware": svc.hal.to_dict()})
                elif self.path == "/api/pmu":
                    cmd = str(body.get("cmd", "V"))
                    rep = svc.hal.pmu_command(cmd)
                    self._send_json(200, {"cmd": cmd, "reply": rep})
                elif self.path == "/api/pack/load":
                    disks = list(body.get("disks", []))
                    snap = svc.pack_host.load_pack_paths(disks)
                    self._send_json(200, svc.pack_host.to_dict())
                elif self.path == "/api/poweroff":
                    res = svc.hal.power_off_chassis(execute_os_shutdown=bool(body.get("execute_os_shutdown", False)))
                    self._send_json(200, res)
                else:
                    self._send_json(404, {"error": f"Unknown endpoint {self.path}"})

        return _Handler

    def _background_hw_loop(self) -> None:
        last_fan = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now - last_fan >= self.fan_interval_s:
                self.hal.update_fan_from_temps()
                last_fan = now
            self.hal.poll_power_button(on_press=lambda: self.hal.power_off_chassis(execute_os_shutdown=self.hal.state.live_hardware))
            self._stop.wait(self.button_poll_s)

    def start(self, *, run_cylon: bool = True) -> int:
        """Start HTTP control API, hardware fan/button watchdog, and optional Drobo LAN protocol."""
        self._stop.clear()
        # Critical on real Drobo 5N/5N2 silicon (live-verified by georgestephanis/drobo-5n):
        # send `K` (`pmuCpuAwake`) at boot so pressing the rear power button raises GPIO 40
        # for clean shutdown instead of cutting 12V rails immediately!
        self.hal.pmu_command("K")
        self.hal.pmu_command("V")
        self.hal.set_power_and_activity_leds("green", activity=False)
        if run_cylon:
            self.hal.run_boot_cylon(cycles=1, step_delay_s=0.01)
        self.hal.update_fan_from_temps()

        self._httpd = ThreadingHTTPServer((self.http_host, self.http_port), self._make_handler())
        actual_port = self._httpd.server_address[1]
        threading.Thread(target=self._httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._background_hw_loop, daemon=True).start()

        if self.enable_drobo_protocol:
            self.protocol = LegacyDroboProtocolServer(self.hal, self.pack_host)
            self.protocol.start()
        return actual_port

    def stop(self) -> None:
        self._stop.set()
        if self.protocol is not None:
            self.protocol.stop()
            self.protocol = None
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        self.pack_host.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Legacy Hardware & BeyondRAID Service (All 25 Drobo Models)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list-models", help="List all 21 released + 4 unreleased Drobo hardware profiles")

    p_st = sub.add_parser("status", help="Inspect hardware profile and optional Legacy BeyondRAID pack")
    p_st.add_argument("--model", default="5n")
    p_st.add_argument("--live-hardware", action="store_true")
    p_st.add_argument("--disks", nargs="*", default=[])
    p_st.add_argument("--auto-detect-pack", action="store_true")

    p_run = sub.add_parser("run", help="Run the persistent Legacy Drobo Hardware & BeyondRAID Service daemon")
    p_run.add_argument("--model", default="5n")
    p_run.add_argument("--live-hardware", action="store_true", help="Enable real Linux I2C/GPIO/UART2 on Drobo silicon (e.g., Debian 13 5N)")
    p_run.add_argument("--stagger-bays", action="store_true", help="Sequentially power on SATA bays via TWSI1 0x23 (4s stagger)")
    p_run.add_argument("--disks", nargs="*", default=[], help="Legacy BeyondRAID disk image or block device paths (strictly RO)")
    p_run.add_argument("--auto-detect-pack", action="store_true", help="Auto-detect physical Legacy BeyondRAID drives strictly RO")
    p_run.add_argument("--http-host", default="127.0.0.1")
    p_run.add_argument("--http-port", type=int, default=8095)
    p_run.add_argument("--token", default=os.environ.get("OPENDROBO_SVC_TOKEN"), help="Bearer token for REST API auth (auto-generated when binding non-loopback unless --no-auth)")
    p_run.add_argument("--no-auth", action="store_true", help="Disable auto-generated Bearer token on non-loopback binds (trusted LAN only)")
    p_run.add_argument("--enable-drobo-protocol", action="store_true", help="Expose UDP 5002 + TCP 5000/5001 for Official & OpenDrobo Dashboards")

    p_pmu = sub.add_parser("pmu", help="Send a direct UART2 command to the TI MSP430 PMU (V, Y, LT25, FT20, S)")
    p_pmu.add_argument("pmu_cmd")
    p_pmu.add_argument("--model", default="5n")
    p_pmu.add_argument("--live-hardware", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "list-models":
        print(f"{'Key':11s} {'Model':28s} {'Bays':4s} {'Iface':6s} {'PMU':12s} {'Layout':6s} {'SoC'}")
        print("-" * 105)
        for k, m in LEGACY_DROBO_MODELS.items():
            tag = "" if m.released else " [UNRELEASED]"
            print(f"{k:11s} {m.display_name + tag:28s} {m.bays:4d} {m.interface:6s} {m.pmu_mcu:12s} M{m.layout_major:<5d} {m.soc}")
        return 0

    if args.cmd == "pmu":
        hal = DroboHardwareHAL(args.model, allow_live_hardware=args.live_hardware)
        print(hal.pmu_command(args.pmu_cmd))
        return 0

    if args.cmd == "status":
        svc = LegacyDroboService(args.model, allow_live_hardware=args.live_hardware)
        if args.disks:
            svc.pack_host.load_pack_paths(args.disks)
        elif args.auto_detect_pack:
            svc.pack_host.auto_detect_physical_pack()
        print(json.dumps(svc.status_payload(), indent=2))
        svc.pack_host.close()
        return 0

    if args.cmd == "run":
        token = args.token
        if not token and not args.no_auth and not _is_loopback_host(args.http_host):
            token = secrets.token_hex(16)
            print(f"[AUTH] Non-loopback bind {args.http_host}: generated Bearer token: {token}", flush=True)
        svc = LegacyDroboService(
            args.model,
            allow_live_hardware=args.live_hardware,
            http_host=args.http_host,
            http_port=args.http_port,
            auth_token=token,
            enable_drobo_protocol=args.enable_drobo_protocol,
        )
        if args.stagger_bays:
            svc.hal.stagger_power_on_bays(delay_s=4.0 if svc.hal.state.live_hardware else 0.0)
        if args.disks:
            svc.pack_host.load_pack_paths(args.disks)
        elif args.auto_detect_pack:
            svc.pack_host.auto_detect_physical_pack()
        port = svc.start()
        print(f"[drobo-svc] Running for {svc.hal.profile.display_name} ({'LIVE HARDWARE' if svc.hal.state.live_hardware else 'Cross-Platform Safe Mode'})")
        print(f"[drobo-svc] REST Control API : http://{args.http_host}:{port}/api/status")
        if args.enable_drobo_protocol:
            print("[drobo-svc] Drobo LAN Proto  : UDP 5002 + TCP 5000/5001 ACTIVE (Official & OpenDrobo Dashboard compatible)")
        print("[drobo-svc] Press Ctrl+C to stop cleanly.")
        try:
            while True:
                time.sleep(1.0)
        except KeyboardInterrupt:
            pass
        finally:
            svc.stop()
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
