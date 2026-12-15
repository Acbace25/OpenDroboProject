"""Offline unit tests for OpenDrobo macOS native support, launchers, and Docker packaging."""

from __future__ import annotations

import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from beyondraid.recovery import macos_mount

REPO_ROOT = Path(__file__).resolve().parents[2]


class TestMacOsSupport(unittest.TestCase):
    def test_parse_diskutil_physical_list_sorts_and_filters(self) -> None:
        raw = plistlib.dumps(
            {
                "WholeDisks": ["disk10", "disk2", "disk0", "disk3s1", "notadisk"],
                "AllDisks": ["disk0", "disk2", "disk10"],
            }
        )
        self.assertEqual(macos_mount.parse_diskutil_physical_list(raw), ["disk0", "disk2", "disk10"])

    def test_parse_diskutil_info_extracts_model_size_and_virtual_flag(self) -> None:
        raw_phys = plistlib.dumps(
            {
                "DeviceIdentifier": "disk4",
                "TotalSize": 500_107_862_016,
                "MediaName": "Drobo 5D Media",
                "BusProtocol": "USB",
                "Internal": False,
                "VirtualOrPhysical": "Physical",
            }
        )
        meta = macos_mount.parse_diskutil_info(raw_phys)
        self.assertEqual(meta["device_id"], "disk4")
        self.assertEqual(meta["raw_path"], "/dev/rdisk4")
        self.assertEqual(meta["size_bytes"], 500_107_862_016)
        self.assertEqual(meta["model"], "Drobo 5D Media")
        self.assertEqual(meta["protocol"], "USB")
        self.assertFalse(meta["virtual"])

        raw_virt = plistlib.dumps(
            {
                "DeviceIdentifier": "disk3",
                "TotalSize": 1_000_000_000_000,
                "MediaName": "Apple APFS Container",
                "VirtualOrPhysical": "Virtual",
            }
        )
        self.assertTrue(macos_mount.parse_diskutil_info(raw_virt)["virtual"])

    def test_discover_macos_drobo_das_drives_filters_drobo_media(self) -> None:
        fake_disks = [
            ("/dev/rdisk0", 1_000_000_000_000, "APPLE SSD AP1024Q", "Apple Fabric"),
            ("/dev/rdisk4", 64 * (1024**4), "Drobo 5D Media", "Thunderbolt"),
            ("/dev/rdisk5", 4 * (1024**4), "TRUSTED Mass Storage", "USB"),
        ]
        with mock.patch.object(macos_mount, "iter_macos_physical_disks", return_value=fake_disks):
            found = macos_mount.discover_macos_drobo_das_drives()
        self.assertEqual(len(found), 2)
        self.assertEqual(found[0]["device_id"], "/dev/rdisk4")
        self.assertEqual(found[0]["interface"], "Thunderbolt")
        self.assertEqual(found[1]["device_id"], "/dev/rdisk5")

    def test_mount_and_unmount_macos_webdav_mocked_strictly_readonly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mp = str(Path(td) / "OpenDrobo")
            fake_ok = mock.Mock(returncode=0, stdout="", stderr="")
            with (
                mock.patch.object(macos_mount.platform, "system", return_value="Darwin"),
                mock.patch.object(macos_mount.subprocess, "run", return_value=fake_ok) as m_run,
                mock.patch.object(macos_mount.subprocess, "Popen") as m_popen,
            ):
                ok, used_mp, msg = macos_mount.mount_macos_webdav("http://127.0.0.1:8089/", mp, open_finder=True)
                self.assertTrue(ok)
                self.assertEqual(used_mp, mp)
                self.assertIn("Finder", msg)
                # Must pass -o rdonly to mount_webdav!
                cmd = m_run.call_args[0][0]
                self.assertEqual(cmd[:4], ["mount_webdav", "-i", "-o", "rdonly"])
                self.assertEqual(cmd[4], "http://127.0.0.1:8089")
                self.assertEqual(cmd[5], mp)
                m_popen.assert_called_once()

                ok_u, _ = macos_mount.unmount_macos_webdav(mp)
                self.assertTrue(ok_u)
                self.assertFalse(Path(mp).exists())

    def test_macos_launchers_docker_and_ci_workflows_present(self) -> None:
        required_files = [
            REPO_ROOT / "beyondraid/recovery/launchers/recover_macos.sh",
            REPO_ROOT / "beyondraid/recovery/launchers/recover_macos.command",
            REPO_ROOT / "dashboard/web/launch_macos.command",
            REPO_ROOT / "dashboard/web/Dockerfile",
            REPO_ROOT / "dashboard/web/docker-compose.yml",
        ]
        for path in required_files:
            self.assertTrue(path.is_file(), f"Missing expected macOS/Docker file: {path}")
        rel_yml = (REPO_ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("build-macos:", rel_yml)
        self.assertIn("runs-on: macos-", rel_yml)
        self.assertIn("OpenDrobo-Recovery-GUI-macos", rel_yml)
        self.assertIn("OpenDrobo-Emulator-GUI-macos", rel_yml)
        ci_yml = (REPO_ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("macos-", ci_yml)
        dockerfile = (REPO_ROOT / "dashboard/web/Dockerfile").read_text(encoding="utf-8")
        self.assertIn("opendrobo_web.py", dockerfile)
        self.assertIn("HEALTHCHECK", dockerfile)


if __name__ == "__main__":
    unittest.main()
