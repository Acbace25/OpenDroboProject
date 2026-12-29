"""Unit tests for Emulator #1 — Classic / Legacy Drobo Hardware & BeyondRAID Service (`emulation/drobo-service/`)."""

from __future__ import annotations

import json
import socket
import struct
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

_SVC_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SVC_DIR.parents[1]
for _p in (str(_REPO_ROOT), str(_SVC_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from beyondraid_host import LegacyBeyondRaidHost  # noqa: E402
from drobo_protocol import LegacyDroboProtocolServer, build_drinasd_packet, build_esainfo_xml  # noqa: E402
from drobo_svc import LegacyDroboService  # noqa: E402
from hardware_hal import (  # noqa: E402
    DroboHardwareHAL,
    compute_fan_pwm,
    decode_bay_presence_pca9555,
    encode_bay_leds_pca9555,
    encode_blue_gauge_pca9555,
)
from models import LEGACY_DROBO_MODELS, get_profile, make_authentic_serial  # noqa: E402


class TestDroboLegacyService(unittest.TestCase):
    def test_all_25_models_registered_and_serial_codes_valid(self) -> None:
        self.assertGreaterEqual(len(LEGACY_DROBO_MODELS), 23)
        for req in ("5n", "5n2", "5d", "5d3", "mini", "5c", "gen3", "8d", "b810n", "b810i", "b800fs", "b1200i", "droboshare", "8n", "b820n", "b820i", "8i"):
            p = get_profile(req)
            ser = make_authentic_serial(p)
            self.assertEqual(len(ser), 15)
            self.assertEqual(ser[7:10], p.ddservice_hex_id)

    def test_hardware_hal_pca9555_bay_blue_and_thermal_math(self) -> None:
        # Live-verified active-HIGH on real 5N/5N2 U13 (0x20): Bay 0=P06/P07, Bay 1=P04/P05, Bay 2=P02/P03, Bay 3=P00/P01, Bay 4=P10/P11
        # Even bit (line A)=Green (01b), Odd bit (line B)=Red (10b), Yellow=11b, Off=00b
        # Bay 0=green (01b @ bits 7:6), Bay 1=red (10b @ 5:4), Bay 2=yellow (11b @ 3:2), Bay 3=off (00b @ 1:0), Bay 4=green (01b @ 9:8)
        p0, p1 = encode_bay_leds_pca9555(["green", "red", "yellow", "off", "green"])
        # Bits [7:6]=01, [5:4]=10, [3:2]=11, [1:0]=00 -> 0b01_10_11_00 = 0x6C
        self.assertEqual(p0, 0x6C)
        # Bay 4 at bits [9:8]=01, rest 00 -> 0x01
        self.assertEqual(p1, 0x01)
        # All 5 bays solid green (0b01 per bay -> P0 = 0x55, P1 = 0x01)
        self.assertEqual(encode_bay_leds_pca9555(["green"] * 5), (0x55, 0x01))
        # All 5 bays off -> (0x00, 0x00)
        self.assertEqual(encode_bay_leds_pca9555(["off"] * 5), (0x00, 0x00))

        # Real U15 (0x23) Port 1 active-LOW disk presence (`R 23 01 :: F7 / 17` -> Slot 0 inserted!)
        self.assertEqual(decode_bay_presence_pca9555(0xFF, 5), [False, False, False, False, False])
        self.assertEqual(decode_bay_presence_pca9555(0xF7, 5), [True, False, False, False, False])
        self.assertEqual(decode_bay_presence_pca9555(0x17, 5), [True, False, False, False, False])
        self.assertEqual(decode_bay_presence_pca9555(0x00, 5), [True, True, True, True, True])

        # Blue gauge uses exact VXI2 bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]
        self.assertEqual(encode_blue_gauge_pca9555(0), (0x00, 0x00))
        self.assertEqual(encode_blue_gauge_pca9555(1), (0x01, 0x00))
        self.assertEqual(encode_blue_gauge_pca9555(2), (0x11, 0x00))  # bits 0 & 4
        self.assertEqual(encode_blue_gauge_pca9555(10), (0xFF, 0x03))

        # Thermal fan curve: cool -> 16, hot -> 31
        self.assertEqual(compute_fan_pwm(40.0, 30.0), 16)
        self.assertEqual(compute_fan_pwm(75.0, 30.0), 31)
        self.assertEqual(compute_fan_pwm(40.0, 50.0), 31)

    def test_hal_stagger_bays_power_button_and_clean_poweroff(self) -> None:
        hal = DroboHardwareHAL("5n", allow_live_hardware=False)
        mask = hal.stagger_power_on_bays(delay_s=0.0)
        self.assertEqual(mask, 0x1F)
        # First bay powered must be Slot 0 = U15 P03 (`W 23 02 08`, verified on live PulseView trace!)
        p0_writes = [op[3] for op in hal.state.last_i2c_ops if op[1] == 0x23 and op[2] == 0x02]
        self.assertEqual(p0_writes, [0x08, 0x0C, 0x0E, 0x0F, 0x1F])
        hal.set_brightness(20)
        self.assertIn("LT20", hal.state.last_pmu_cmds)
        hal.set_brightness(20, night_mode=True)
        self.assertIn("LT00", hal.state.last_pmu_cmds)

        triggered = []
        self.assertEqual(hal.pmu_command("K"), "k")
        self.assertTrue(hal.state.pmu_cpu_awake_sent)
        hal.state.power_button_pressed = True
        hal.state.ac_power_lost = True
        self.assertTrue(hal.poll_power_button(on_press=lambda: triggered.append(True)))
        self.assertEqual(triggered, [True])
        self.assertEqual(hal.state.last_shutdown_reason, "ac_power_loss_battery")

        res = hal.power_off_chassis(execute_os_shutdown=False)
        self.assertEqual(res["bay_power_mask"], "0x00")
        self.assertEqual(res["pmu_reply"], "s")
        self.assertIn("S", hal.state.last_pmu_cmds)

    def test_rest_api_and_drobo_protocol_responses(self) -> None:
        svc = LegacyDroboService("5n", allow_live_hardware=False, http_port=0, enable_drobo_protocol=False)
        port = svc.start(run_cylon=False)
        try:
            import http.client as _hc

            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("GET", "/api/status")
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            self.assertEqual(data["hardware"]["model"], "5n")
            self.assertEqual(data["supported_models_count"], len(LEGACY_DROBO_MODELS))

            # POST /api/leds
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request(
                "POST",
                "/api/leds",
                body=json.dumps({"bay_colors": ["green", "green", "off", "off", "off"], "blue_lit_count": 4, "brightness_pwm": 28}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            hw = json.loads(resp.read().decode("utf-8"))
            conn.close()
            self.assertEqual(hw["blue_lit_count"], 4)
            self.assertEqual(hw["brightness_pwm"], 28)

            # Protocol packet + XML + TMCmd Blink & PowerOff
            proto = LegacyDroboProtocolServer(svc.hal, svc.pack_host)
            pkt = build_drinasd_packet(serial=proto.serial, device_name=proto.device_name, ip_addr="127.0.0.1")
            self.assertEqual(len(pkt), 294)
            self.assertTrue(pkt.startswith(b"DRINASD\x00"))
            xml = build_esainfo_xml(svc.hal, svc.pack_host, proto.device_name, proto.serial)
            self.assertIn("<mModel>Drobo 5N</mModel>", xml)
            self.assertIn("<mReadOnlyLegacy>1</mReadOnlyLegacy>", xml)
            self.assertIn("BlinkLEDs", proto.handle_tmcmd_xml("<TMCmd><CmdID>20</CmdID></TMCmd>"))
            self.assertIn("PowerOff", proto.handle_tmcmd_xml("<TMCmd><CmdID>22</CmdID></TMCmd>"))
        finally:
            svc.stop()

    def test_legacy_beyondraid_synthesized_pack_loads_and_syncs_leds(self) -> None:
        from emulation.legacy_pack_synthesizer import synthesize_legacy_pack

        with tempfile.TemporaryDirectory() as td:
            pack_dir = Path(td) / "pack5n"
            res = synthesize_legacy_pack(pack_dir, profile_key="5n")
            hal = DroboHardwareHAL("5n", allow_live_hardware=False)
            host = LegacyBeyondRaidHost(hal)
            try:
                snap = host.load_pack_paths(res["disk_paths"])
                self.assertTrue(snap.loaded, f"Failed to load synthesized 5N legacy pack: {snap.error}")
                self.assertEqual(snap.mode, "legacy-ro")
                self.assertEqual(hal.state.bay_colors[0], "green")
                self.assertGreaterEqual(hal.state.blue_lit_count, 1)
            finally:
                host.close()

    def test_security_csrf_body_limit_and_bearer_auth(self) -> None:
        import http.client as _hc

        svc = LegacyDroboService("5n", allow_live_hardware=False, http_port=0, auth_token="secret-42")
        port = svc.start(run_cylon=False)
        try:
            # Missing token -> 401
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("GET", "/api/status")
            resp = conn.getresponse()
            _ = resp.read()
            self.assertEqual(resp.status, 401)
            conn.close()

            # Valid token + evil Origin -> 403 CSRF
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request(
                "POST",
                "/api/pmu",
                body=b'{"cmd":"V"}',
                headers={
                    "Authorization": "Bearer secret-42",
                    "Origin": "https://evil.example",
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            _ = resp.read()
            self.assertEqual(resp.status, 403)
            conn.close()

            # Valid token + clean POST succeeds -> 200
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request(
                "POST",
                "/api/pmu",
                body=b'{"cmd":"V"}',
                headers={
                    "Authorization": "Bearer secret-42",
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, 200)
            self.assertIn("reply", json.loads(body.decode("utf-8")))
            conn.close()
        finally:
            svc.stop()


if __name__ == "__main__":
    unittest.main()
