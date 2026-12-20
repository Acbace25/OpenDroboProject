"""Offline unit tests for OpenDrobo Web Dashboard v2.1 API endpoints & UI."""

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

    def test_index_html_has_v21_fleet_drobodr_issue9_and_dynamic_bays_ui(self) -> None:
        html_txt = (WEB_DIR / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("OpenDrobo Web Dashboard v2.1", html_txt)
        self.assertIn('id="fleet-bar"', html_txt)
        self.assertIn('id="tab-drobodr"', html_txt)
        self.assertIn('id="tab-lifetime"', html_txt)
        self.assertIn('id="droboshare-ota-card"', html_txt)
        self.assertIn('id="tab-playground"', html_txt)
        self.assertIn('id="issue9-mitigation-card"', html_txt)
        self.assertIn("bays-12", html_txt)
        self.assertIn("auditTdf", html_txt)
        self.assertIn("demo-b810n", html_txt)
        self.assertIn("demo-b1200i", html_txt)
        self.assertIn("loadVirtualPlayground", html_txt)
        self.assertIn("emulation/virtual_drobo.py", html_txt)
        self.assertNotIn("tools/virtual_drobo.py", html_txt)

    def test_dynamic_8bay_b810n_and_12bay_b1200i_demos(self) -> None:
        code8, st8 = web._handle_api_post("/api/status", {"host": "demo-b810n"})
        self.assertEqual(code8, 200)
        self.assertEqual(len(st8["panel"]["bays"]), 8)
        self.assertEqual(len(st8["slots"]), 8)
        self.assertIn("2/21", st8["beyondraid"]["layout_version"])

        code12, st12 = web._handle_api_post("/api/status", {"host": "demo-b1200i"})
        self.assertEqual(code12, 200)
        self.assertEqual(len(st12["panel"]["bays"]), 12)
        self.assertEqual(len(st12["slots"]), 12)
        self.assertIn("3/2", st12["beyondraid"]["layout_version"])
        self.assertIn("PQStripe", st12["beyondraid"]["active_raid_modes"])

    def test_firmware_inventory_and_deep_preflight_audit(self) -> None:
        fws = web.list_local_firmwares()
        rel_paths = [x["rel_path"] for x in fws["custom"]]
        self.assertTrue(any("drobo-5n/" in p for p in rel_paths), "Expected 5N custom .tdf in inventory")
        self.assertTrue(any("drobo-5n2/" in p for p in rel_paths), "Expected 5N2 custom .tdf in inventory")
        self.assertTrue(any("drobo-5d/" in p for p in rel_paths), "Expected 5D custom .tdf in inventory")

        target_5n = next(
            p for p in rel_paths
            if "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf" in p
        )
        code, audit = web._handle_api_post("/api/firmware/audit", {"rel_path": target_5n})
        self.assertEqual(code, 200)
        self.assertTrue(audit["ok"])
        self.assertTrue(audit["crc_ok"])
        self.assertFalse(audit["is_pulled_43"])
        self.assertIsNotNone(audit["rootfs_audit"])
        self.assertEqual(audit["rootfs_audit"]["endian"], "little")
        self.assertTrue(audit["rootfs_audit"]["zero_phone_home_hosts"])
        self.assertTrue(audit["rootfs_audit"]["has_opendrobo_release"])
        self.assertTrue(audit["rootfs_audit"]["has_boot_cylon_script"])

    def test_stock_vs_custom_gating_and_export(self) -> None:
        with self.assertRaises(PermissionError):
            web._handle_api_post("/api/vxcmd", {"host": "demo-stock", "command": "showBattState"})

        code_vx, res_vx = web._handle_api_post("/api/vxcmd", {"host": "demo-v3", "command": "showBattState"})
        self.assertEqual(code_vx, 200)
        self.assertTrue(res_vx["ok"])
        self.assertIn("4120mV", res_vx["output"])

        code_ex, res_ex = web._handle_api_post("/api/export", {"host": "demo-v3"})
        self.assertEqual(code_ex, 200)
        self.assertTrue(res_ex["ok"])
        self.assertEqual(res_ex["status"]["host"], "demo-v3")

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
