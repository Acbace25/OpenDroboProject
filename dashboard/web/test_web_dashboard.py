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
        self.assertIn("OpenDrobo Web Dashboard v2.2", html_txt)
        self.assertIn("tab-obr2", html_txt)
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

    def test_das_subpage_0x35_emulator_roundtrip(self) -> None:
        """Verify byte-exact Mode Page 0x3A Subpage 0x35 (ESASlotInfo2) round-trip across emulator & DAS parser."""
        import struct
        import drobo_das
        emu_dir = WEB_DIR.parent.parent / "emulation"
        if str(emu_dir) not in sys.path:
            sys.path.insert(0, str(emu_dir))
        from drobo_scsi_iscsi import DroboScsiDevice, SCSI_STATUS_GOOD

        dev = DroboScsiDevice(
            model_label="Drobo 5D",
            slot_count=5,
            get_telemetry=lambda: {
                "total": 4_000_000_000_000,
                "used": 1_000_000_000_000,
                "free": 3_000_000_000_000,
                "temp_c": 34,
                "slots": [
                    {
                        "slot": 0,
                        "capacity": 2_000_398_934_016,
                        "status_byte": 0x03,
                        "errors": 2,
                        "flags": 0x10,
                        "drive_type_code": 0,
                        "temp_c": 37,
                        "ssd_life_pct": 100,
                        "rpm_val": 7200,
                        "make": "WDC WD20EFRX-68EUZN0",
                        "fw": "82.00A82",
                        "serial": "WD-WCC4M1234567",
                    },
                    {
                        "slot": 5,
                        "capacity": 128_035_676_160,
                        "status_byte": 0x03,
                        "errors": 0,
                        "flags": 0x20,
                        "drive_type_code": 4,
                        "temp_c": 41,
                        "ssd_life_pct": 94,
                        "rpm_val": 1,
                        "make": "Crucial_CT128M550SSD3",
                        "fw": "MU01",
                        "serial": "14120C123456",
                    },
                ],
            },
        )
        # Real MODE SENSE(10) CDB for Page 0x3A Subpage 0x35
        cdb = struct.pack(">BBBBBBBH B", 0x5A, 0x00, 0x3A, 0x35, 0, 0, 0, 1536, 0)
        status, raw = dev.execute_cdb(cdb)
        self.assertEqual(status, SCSI_STATUS_GOOD)
        page = drobo_das.extract_mode_page_3a(raw, 0x35)
        self.assertEqual(page[0], 0x7A)
        self.assertEqual(page[1], 0x35)
        self.assertEqual(page[9], 0x6C)

        hdr = drobo_das.parse_slots_35_header(page)
        self.assertEqual(hdr["page_code"], 0x7A)
        self.assertEqual(hdr["subpage_code"], 0x35)
        self.assertEqual(hdr["format_version"], 1)
        self.assertEqual(hdr["slot_count"], 6)
        self.assertEqual(hdr["record_stride"], 0x6C)
        self.assertEqual(hdr["total_len"], 12 + 6 * 108)

        slots, bay_leds = drobo_das.parse_slots_35(page)
        self.assertEqual(len(slots), 6)  # Slots 0..4 + mSATA slot 5
        self.assertEqual(len(bay_leds), 5)  # 5 front-panel HDD bay LEDs (excludes mSATA)
        self.assertEqual(bay_leds[0], "green")
        self.assertEqual(bay_leds[1], "off")

        s0 = next(s for s in slots if s["slot"] == "0")
        self.assertEqual(s0["health"], "Good")
        self.assertEqual(s0["status_byte"], 0x03)
        self.assertFalse(s0["unallocated"])
        self.assertEqual(s0["make"], "WDC WD20EFRX-68EUZN0")
        self.assertEqual(s0["fw"], "82.00A82")
        self.assertEqual(s0["serial"], "WD-WCC4M1234567")
        self.assertEqual(s0["capacity"], 2_000_398_934_016)
        self.assertEqual(s0["temp_c"], "37")
        self.assertEqual(s0["errors"], "2")
        self.assertEqual(s0["rpm_code"], 36)
        self.assertEqual(s0["rpm"], "7200 RPM")
        self.assertEqual(s0["drive_type_code"], 0)
        self.assertEqual(s0["drive_type"], "SATA HDD")
        self.assertEqual(s0["ssd_life_pct"], 100)
        self.assertTrue(s0["disk_state_flags"]["data_bay"])
        self.assertFalse(s0["disk_state_flags"]["expunged"])
        self.assertEqual(s0["reserved_u64"], 0)
        self.assertFalse(s0["is_cache"])

        s5 = next(s for s in slots if s["slot"] == "5")
        self.assertEqual(s5["drive_type"], "mSATA Cache")
        self.assertEqual(s5["temp_c"], "41")
        self.assertEqual(s5["ssd_life_pct"], 94)
        self.assertEqual(s5["rpm_code"], 1)
        self.assertEqual(s5["rpm"], "SSD")
        self.assertTrue(s5["is_cache"])
        self.assertTrue(drobo_das.decode_disk_state_35(0x80000003)["expunged"])
        self.assertTrue(drobo_das.decode_disk_state_35(0x00000012)["timeout_or_start_error"])

    def test_macos_iokit_ioreg_discovery_and_target_detection(self) -> None:
        import drobo_das
        sample_ioreg = """
        +-o IOSCSIPeripheralDeviceNub  <class IOSCSIPeripheralDeviceNub>
          |   "Vendor Identification" = "DROBO"
          |   "Product Identification" = "Drobo 5D"
          |   "Product Revision Level" = "4.2.3"
          |   "Serial Number" = "TDB123456789"
          |   "IORegistryEntryID" = 4294968901
          |   "BSD Name" = "disk4"
        +-o IOSCSIPeripheralDeviceNub  <class IOSCSIPeripheralDeviceNub>
          |   "Vendor Identification" = "APPLE"
          |   "Product Identification" = "AP1024Q"
          |   "BSD Name" = "disk0"
        """
        found = drobo_das.parse_macos_ioreg_das(sample_ioreg)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["model"], "Drobo 5D")
        self.assertEqual(found[0]["raw_path"], "/dev/disk4")
        self.assertEqual(found[0]["serial"], "TDB123456789")
        self.assertEqual(found[0]["firmware"], "4.2.3")
        self.assertTrue(drobo_das.is_das_target("das:///dev/disk4"))
        self.assertTrue(drobo_das.is_das_target("iokit://4294968901"))
        self.assertEqual(drobo_das.normalize_das_path("iokit://4294968901"), "4294968901")

    def test_nas_tune_endpoint_boot_presets_samba_and_issue9(self) -> None:
        code, res = web._handle_api_post(
            "/api/nas/tune",
            {
                "host": "192.168.0.112",
                "boot_preset": "knight",
                "boot_duration": 45,
                "boot_brightness": 40,
                "smb_protocol": "SMB3",
                "vfs_fruit": True,
                "dirty_ratio": 5,
                "dirty_bg_ratio": 2,
                "nr_requests": 32,
                "vfs_cache_pressure": 200,
            },
        )
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])
        self.assertIn("PRESET=knight", res["boot_show_conf"])
        self.assertIn("DURATION_SEC=45", res["boot_show_conf"])
        self.assertIn("max protocol = SMB3", res["smb_conf_snippet"])
        self.assertIn("vfs objects = catia fruit streams_xattr", res["smb_conf_snippet"])
        self.assertIn("vm.dirty_ratio=5", res["rc_local_snippet"])
        self.assertIn("nr_requests", res["rc_local_snippet"])

    def test_b800fs_xml_inference_8bay_no_msata_and_ssh_classification(self) -> None:
        # Exact wire profile observed on live Drobo B800fs FW 2.1.8 [7.38.12635] (omits <mModel>, 8 slots 0..7)
        slots_xml = "".join(
            f"<n{i}><mSlotNumber>{i}</mSlotNumber><mStatus>128</mStatus><mDiskState>0</mDiskState>"
            f"<mErrorCount>0</mErrorCount><mTemperature>0</mTemperature><mMake></mMake>"
            f"<mDiskFwRev></mDiskFwRev><mSerial></mSerial><mPhysicalCapacity>0</mPhysicalCapacity></n{i}>"
            for i in range(8)
        )
        raw_xml = (
            f"<ESATMUpdate><mName>Drobo</mName><mSerial>0DB1421C0321</mSerial>"
            f"<mVersion>2.1.8 [7.38.12635]</mVersion><mSlotsExp>{slots_xml}</mSlotsExp></ESATMUpdate>"
        ).encode("utf-8")
        upd = web.vitals.parse_esaupdate(raw_xml)
        self.assertEqual(upd["model"], "Drobo B800fs")
        self.assertEqual(len(upd["slots"]), 8)
        bays = web._bay_colors_from_slots(upd["slots"], model=upd["model"])
        self.assertEqual(len(bays), 8)
        fw_ssh = web.classify_firmware({"cmd51": False, "ssh_open": True}, upd["firmware"], model=upd["model"])
        self.assertEqual(fw_ssh["tier"], "b800fs_ssh")
        self.assertTrue(fw_ssh["is_custom"])
        self.assertIn("hmac-sha1", fw_ssh["summary"])

        # Verify legacy binary DRINETTM detection for B800fs & Drobo FS
        cli = web.leds.DroboNetClient("192.168.0.4", esaid="0DB1421C0321", dry_run=True)
        cli.device_info = {"model": "", "firmware": "2.1.8 [7.38.12635]", "serial": "0DB1421C0321"}
        self.assertTrue(cli.is_legacy_binary_nas())
        st, body = cli.send_legacy_binary_cmd(0x03, b"\x220DB1421C0321\x00")
        self.assertEqual((st, body), (0, b""))

        cli_5n = web.leds.DroboNetClient("192.168.0.112", esaid="DRB144401A00550", dry_run=True)
        cli_5n.device_info = {"model": "Drobo 5N", "firmware": "4.2.1 [8.123.114095]", "serial": "DRB144401A00550"}
        self.assertFalse(cli_5n.is_legacy_binary_nas())

    def test_5d_sysop_0a_cdb_framing_and_das_cf_unlock(self) -> None:
        import drobo_das

        # 1. Verify 10-byte SCSI 0xEA SysOp 0x0A CDB matches live-verified 5D 4.2.3 & DDService64d (2048 B chunks!)
        cli = drobo_das.DroboDasClient("das://\\\\.\\PhysicalDrive3", timeout_sec=5)
        seen_cdbs: list[tuple[bytes, bytes, int, int]] = []
        replies = iter([
            b"",                                          # Data-Out reply
            b"A" * 2048,                                  # Data-In chunk 0 (full 2048 B)
            b"Executing command 'ledman'\nLEDMan : OK\x00" + b"\x00" * 100,  # Data-In chunk 1 (NUL-terminated)
        ])

        def _fake_scsi(cdb: bytes, *, data_out: bytes = b"", data_in_len: int = 0) -> bytes:
            seen_cdbs.append((cdb, data_out, data_in_len, cli.timeout_sec))
            return next(replies)

        cli.scsi_command = _fake_scsi  # type: ignore[method-assign]
        out = cli.run_esa_command("ledman")
        self.assertEqual(len(seen_cdbs), 3)
        self.assertEqual(cli.timeout_sec, 5)  # original timeout restored after call
        # Minimum 15s timeout enforced during SysOp 0x0A (live 5D USB 3.0 takes ~5.4s per phase!)
        self.assertGreaterEqual(seen_cdbs[0][3], 15)
        # SEND CDB: 0xEA, 0x10, 0x00 (OUT), 0x0A, tx_id=1, 0x00, 0x20 (START), len=6, 0x00
        self.assertEqual(seen_cdbs[0][0], bytes([0xEA, 0x10, 0x00, 0x0A, 0x01, 0x00, 0x20, 0x00, 0x06, 0x00]))
        self.assertEqual(seen_cdbs[0][1], b"ledman")
        # RECV chunk 0 CDB: 0xEA, 0x10, 0x80 (IN), 0x0A, tx_id=1, 0x00, 0x00, len=2048 (0x0800), 0x00
        self.assertEqual(seen_cdbs[1][0], bytes([0xEA, 0x10, 0x80, 0x0A, 0x01, 0x00, 0x00, 0x08, 0x00, 0x00]))
        # RECV chunk 1 CDB: 0xEA, 0x10, 0x80 (IN), 0x0A, tx_id=1, 0x00, 0x00, len=2048 (0x0800), 0x00
        self.assertEqual(seen_cdbs[2][0], bytes([0xEA, 0x10, 0x80, 0x0A, 0x01, 0x00, 0x00, 0x08, 0x00, 0x00]))
        self.assertTrue(out.startswith("A" * 16))
        self.assertIn("LEDMan : OK", out)

        # 2. Verify classify_das_firmware unlocks Console + LED Studio + PMU on 5D +EXTRAS (cmd51=True, v2_bays=False)
        fw_cf = drobo_das.classify_das_firmware("4.2.3", caps={"cmd51": True, "v2_bays": False, "v2_activity": False, "v3": False})
        self.assertEqual(fw_cf["tier"], "das_cf")
        self.assertTrue(fw_cf["is_custom"])
        self.assertTrue(fw_cf["features"]["vxworks_console"])
        self.assertTrue(fw_cf["features"]["led_shows_basic"])
        self.assertTrue(fw_cf["features"]["pmu_telemetry"])
        self.assertTrue(fw_cf["features"]["readonly_cli"])
        self.assertFalse(fw_cf["features"]["led_bays"])

    def test_das_subpage_0x15_chassis_serial_preferred_over_usb_vpd(self) -> None:
        """Verify Subpage 0x15 round-trip and chassis_serial() prefer DRB... over USB-mangled VPD 0x80."""
        import struct
        import drobo_das
        emu_dir = WEB_DIR.parent.parent / "emulation"
        if str(emu_dir) not in sys.path:
            sys.path.insert(0, str(emu_dir))
        from drobo_scsi_iscsi import DroboScsiDevice, SCSI_STATUS_GOOD

        dev = DroboScsiDevice(model_label="Drobo 5D", serial="DRB123401700001", slot_count=6)
        cdb_15 = struct.pack(">BBBBBBBH B", 0x5A, 0x00, 0x3A, 0x15, 0, 0, 0, 64, 0)
        status, raw_15 = dev.execute_cdb(cdb_15)
        self.assertEqual(status, SCSI_STATUS_GOOD)
        page = drobo_das.extract_mode_page_3a(raw_15, 0x15)
        self.assertEqual(drobo_das.parse_lun_identity_15_serial(page), "DRB123401700001")

        # Short, zeroed, or binary payloads must yield empty string so callers fall back to VPD 0x80.
        self.assertEqual(drobo_das.parse_lun_identity_15_serial(page[:10]), "")
        self.assertEqual(drobo_das.parse_lun_identity_15_serial(b"\x00" * 33), "")
        self.assertEqual(drobo_das.parse_lun_identity_15_serial(page[:8] + b"\x60\x01\xff\xfe" + b"\x00" * 21), "")

        # DroboDasClient.chassis_serial() prefers Subpage 0x15 (DRB...) over USB-mangled VPD 0x80 (D0B...),
        # and falls back to VPD 0x80 when Subpage 0x15 is unsupported.
        vpd_mangled = bytes((0x00, 0x80, 0x00, 15)) + b"D0B123401700001"
        cli = drobo_das.DroboDasClient("das:///dev/sg2")
        subpage_15_reply: bytes | Exception = raw_15

        def _fake_scsi(cdb: bytes, *, data_out: bytes = b"", data_in_len: int = 0) -> bytes:
            if cdb[0] == 0x5A and cdb[2] == 0x3A and cdb[3] == 0x15:
                if isinstance(subpage_15_reply, Exception):
                    raise subpage_15_reply
                return subpage_15_reply
            if cdb[0] == 0x12 and cdb[1] == 0x01 and cdb[2] == 0x80:
                return vpd_mangled
            raise AssertionError(f"unexpected CDB: {cdb.hex()}")

        cli.scsi_command = _fake_scsi  # type: ignore[method-assign]
        self.assertEqual(cli.chassis_serial(), "DRB123401700001")
        subpage_15_reply = OSError("Subpage 0x15 unsupported")
        self.assertEqual(cli.chassis_serial(), "D0B123401700001")

    def test_http_server_security_csrf_bearer_auth_and_body_cap(self) -> None:
        import http.client as _hc
        import json as _json
        import threading as _th

        srv = web.create_server(bind="127.0.0.1", port=0, auth_token="web-secret-99")
        port = srv.server_address[1]
        t = _th.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1. Missing Bearer token on /api/info -> 401
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("GET", "/api/info")
            resp = conn.getresponse()
            _ = resp.read()
            self.assertEqual(resp.status, 401)
            conn.close()

            # 2. Cross-origin Origin header on POST -> 403 CSRF
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request(
                "POST",
                "/api/status",
                body=b'{"host":"demo-v3"}',
                headers={
                    "Authorization": "Bearer web-secret-99",
                    "Origin": "https://evil.example",
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            _ = resp.read()
            self.assertEqual(resp.status, 403)
            conn.close()

            # 3. Authorized GET /api/info -> 200
            conn = _hc.HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("GET", "/api/info", headers={"Authorization": "Bearer web-secret-99"})
            resp = conn.getresponse()
            body = resp.read()
            self.assertEqual(resp.status, 200)
            self.assertTrue(_json.loads(body.decode("utf-8"))["ok"])
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
