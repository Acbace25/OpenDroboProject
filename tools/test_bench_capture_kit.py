"""Unit tests for `tools/bench_capture_kit.py`."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import bench_capture_kit as kit  # noqa: E402


class BenchCaptureKitTests(unittest.TestCase):
    def test_generates_all_three_hardware_bench_kits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "kits"
            rc = kit.main(["--target", "all", "--out-dir", str(out), "--ip", "192.168.0.99"])
            self.assertEqual(rc, 0)

            ds_backup = out / "droboshare" / "01_backup_nor_flash.sh"
            ds_5d = out / "droboshare" / "02_verify_universal_5d_usb.sh"
            b800 = out / "b800fs" / "BENCH-CHECKLIST.md"
            ntfs = out / "nas_native_ntfs" / "verify_onbox_ntfs_ro.sh"

            for p in (ds_backup, ds_5d, b800, ntfs):
                self.assertTrue(p.is_file(), f"Missing generated bench file: {p}")

            self.assertIn("192.168.0.99", ds_backup.read_text(encoding="utf-8"))
            self.assertIn("diffie-hellman-group1-sha1", ds_backup.read_text(encoding="utf-8"))
            self.assertIn("PQStripe", b800.read_text(encoding="utf-8"))
            self.assertIn("--legacy-disks", b800.read_text(encoding="utf-8"))
            self.assertIn("mount -t ntfs -o ro", ntfs.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
