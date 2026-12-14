"""Offline unit tests for OpenDrobo Web Dashboard v2.0 API endpoints."""

from __future__ import annotations

import base64
import io
import sys
import unittest
import zipfile
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
if str(WEB_DIR) not in sys.path:
    sys.path.insert(0, str(WEB_DIR))

import opendrobo_web as web  # noqa: E402


class TestOpenDroboWebV2(unittest.TestCase):
    def test_drobodr_generate_config_all_platforms(self) -> None:
        for plat in ("linux", "unraid", "synology", "truenas"):
            code, res = web._handle_api_post(
                "/api/drobodr/generate-config",
                {
                    "target_os": plat,
                    "target_path": "/mnt/backups/drobo",
                    "username": "syncuser",
                    "password": "Secret123!",
                    "allowed_hosts": "192.168.1.0/24",
                    "port": 873,
                },
            )
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertIn("[FSShares]", res["rsyncd_conf"])
            self.assertIn("[FSHomeDir]", res["rsyncd_conf"])
            self.assertIn("[FSConfig]", res["rsyncd_conf"])
            self.assertIn("path = /mnt/backups/drobo/Shares", res["rsyncd_conf"])
            self.assertEqual(res["secrets_file"], "syncuser:Secret123!")

    def test_drobodr_status_demo_nas_and_das(self) -> None:
        code, res = web._handle_api_post("/api/drobodr/status", {"host": "demo-v3"})
        self.assertEqual(code, 200)
        self.assertTrue(res["supported"])
        self.assertTrue(res["rsync_port_873_open"])

        code_das, res_das = web._handle_api_post("/api/drobodr/status", {"host": "das://demo-5d"})
        self.assertEqual(code_das, 200)
        self.assertFalse(res_das["supported"])

    def test_lifetime_stats_demo_and_synthetic_zip_upload(self) -> None:
        code, res = web._handle_api_post("/api/lifetime-stats", {"demo": True})
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertIn("DRB144401A00550", res["summary_text"])
        self.assertIn("markdown", res)

        # Build a valid synthetic Diagnostics .zip containing text telemetry
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "vxLockedDiags.txt",
                "PMU Version: 123\nTotal = 1:15 in 3 cycles\nCPU Core Temp: 52 C, PMU Core Temp = 39 C\n",
            )
        b64 = "data:application/zip;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        code2, res2 = web._handle_api_post(
            "/api/lifetime-stats",
            {"filename": "DRB_TEST_2026.zip", "zip_b64": b64},
        )
        self.assertEqual(code2, 200)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["stats"]["pmu_battery_cycles"][0]["cycles"], 3)
        self.assertIn("OPENDROBO LIFETIME BIOGRAPHY", res2["summary_text"])

        # Non-ZIP payload must raise ValueError cleanly
        with self.assertRaises(ValueError):
            web._handle_api_post(
                "/api/lifetime-stats",
                {"filename": "bad.txt", "zip_b64": base64.b64encode(b"not a zip").decode("ascii")},
            )

    def test_droboshare_demo_status_and_ota_tds_flash_validation(self) -> None:
        code, st = web._handle_api_post("/api/status", {"host": "demo-droboshare"})
        self.assertEqual(code, 200)
        self.assertEqual(st["transport"], "droboshare")
        self.assertEqual(st["model"], "DroboShare")
        self.assertEqual(st["serial"], "TDA091660649")
        self.assertTrue(st["capabilities"]["droboshare"])

        code_t, res_t = web._handle_api_post("/api/droboshare/set-time", {"host": "demo-droboshare"})
        self.assertEqual(code_t, 200)
        self.assertTrue(res_t["ok"])

        # Missing confirm flag must fail closed!
        with self.assertRaises(ValueError):
            web._handle_api_post(
                "/api/droboshare/flash",
                {
                    "host": "demo-droboshare",
                    "rel_path": "devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/DS-ODP-CF-SSH+UNIVERSAL_DAS.tds",
                },
            )

        # Confirmed flash in demo mode validates real repo .tds DSIH + uImage CRCs!
        code_f, res_f = web._handle_api_post(
            "/api/droboshare/flash",
            {
                "host": "demo-droboshare",
                "confirm": True,
                "rel_path": "devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/DS-ODP-CF-SSH+UNIVERSAL_DAS.tds",
            },
        )
        self.assertEqual(code_f, 200)
        self.assertTrue(res_f["ok"])
        self.assertEqual(res_f["kernel_name"], "Linux-2.6.12.6-arm1")

    def test_index_html_has_v2_fleet_drobodr_and_lifetime_ui(self) -> None:
        html_txt = (WEB_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("OpenDrobo Web Dashboard v2.0", html_txt)
        self.assertIn('id="fleet-bar"', html_txt)
        self.assertIn('id="tab-drobodr"', html_txt)
        self.assertIn('id="tab-lifetime"', html_txt)
        self.assertIn('id="droboshare-ota-card"', html_txt)
        self.assertIn('id="tab-playground"', html_txt)
        self.assertIn("loadVirtualPlayground", html_txt)

    def test_virtual_playground_api_and_firmware_classification(self) -> None:
        fw_obr1 = web.classify_firmware({"cmd51": True}, firmware_version="4.2.1-ODP-VIRTUAL-OBR1")
        self.assertEqual(fw_obr1["tier"], "virtual_obr1")
        fw_ro = web.classify_firmware({"cmd51": True}, firmware_version="4.2.1-ODP-VIRTUAL-LEGACY-RO (2/18)")
        self.assertEqual(fw_ro["tier"], "virtual_legacy_ro")

        code, res = web._handle_api_post("/api/virtual/status", {"host": "demo-virtual"})
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["playground"]["mode"], "obr1")
        self.assertEqual(len(res["playground"]["bays"]), 4)

        code_a, res_a = web._handle_api_post("/api/virtual/action", {"host": "demo-virtual", "action": "scrub"})
        self.assertEqual(code_a, 200)
        self.assertTrue(res_a["ok"])
        self.assertIn("scrub", res_a["command"])

        # Reject unallowlisted actions
        with self.assertRaises(ValueError):
            web._handle_api_post("/api/virtual/action", {"host": "demo-virtual", "action": "rm -rf /"})


if __name__ == "__main__":
    unittest.main()
