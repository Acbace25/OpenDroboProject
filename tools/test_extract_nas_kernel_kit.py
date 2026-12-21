"""Offline unit tests for `tools/extract_nas_kernel_kit.py`."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import extract_nas_kernel_kit as kit  # noqa: E402


class TestExtractNasKernelKit(unittest.TestCase):
    def test_extracts_5n_421_ikconfig_and_generates_build_kit(self) -> None:
        tdf_5n = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "release.Drobo5N.4-2-1.tdf"
        if not tdf_5n.is_file():
            self.skipTest("Archived 5N 4.2.1 .tdf not present")

        info = kit.extract_vmlinux_and_ikconfig(tdf_5n.read_bytes())
        self.assertEqual(info["model"], "5N")
        self.assertIn("3.2.96-3", str(info["linux_banner"]))
        self.assertEqual(info["vermagic"], "3.2.96-3 SMP mod_unload ARMv7 ")
        flags = info["flags"]
        self.assertEqual(flags["CONFIG_MODULES"], "y")
        self.assertEqual(flags["CONFIG_MODVERSIONS"], "n")
        self.assertEqual(flags["CONFIG_FUSE_FS"], "m")
        self.assertEqual(flags["CONFIG_NLS_UTF8"], "y")

        with tempfile.TemporaryDirectory() as td:
            files = kit.write_cross_compile_kit(info, Path(td))
            self.assertEqual(len(files), 8)
            mod_cfg = (Path(td) / "drobo_with_ntfs_hfsplus.config").read_text(encoding="utf-8")
            self.assertIn("CONFIG_NTFS_FS=m", mod_cfg)
            self.assertIn("CONFIG_HFSPLUS_FS=m", mod_cfg)
            self.assertIn("CONFIG_FUSE_FS=m", mod_cfg)
            self.assertIn("M=fs/fuse modules", (Path(td) / "build_modules.sh").read_text(encoding="utf-8"))
            self.assertIn("verify_vermagic.py", (Path(td) / "run_docker_build.sh").read_text(encoding="utf-8"))
            self.assertIn("verify_vermagic.py", (Path(td) / "run_docker_build.ps1").read_text(encoding="utf-8"))
            self.assertIn("mount -t ntfs -o ro,nls=utf8", (Path(td) / "mount_foreign_pack_ro.sh").read_text(encoding="utf-8"))

    def test_verify_ko_vermagic_accepts_arm_match_and_rejects_mismatch(self) -> None:
        vm = "3.2.96-3 SMP mod_unload ARMv7 "
        hdr = bytearray(52)
        hdr[0:4] = b"\x7fELF"
        hdr[4] = 1  # ELFCLASS32
        hdr[5] = 1  # ELFDATA2LSB
        hdr[18:20] = (40).to_bytes(2, "little")  # EM_ARM
        valid_ko = bytes(hdr) + b"\x00vermagic=" + vm.encode("ascii") + b"\x00"
        ok, msg = kit.verify_ko_vermagic(valid_ko, vm)
        self.assertTrue(ok, msg)
        self.assertEqual(msg, vm)

        bad_vm = bytes(hdr) + b"\x00vermagic=3.2.96 SMP mod_unload ARMv7 \x00"
        ok2, _ = kit.verify_ko_vermagic(bad_vm, vm)
        self.assertFalse(ok2)

        wrong_arch = bytearray(hdr)
        wrong_arch[18:20] = (62).to_bytes(2, "little")  # EM_X86_64
        ok3, _ = kit.verify_ko_vermagic(bytes(wrong_arch) + b"\x00vermagic=" + vm.encode("ascii") + b"\x00", vm)
        self.assertFalse(ok3)

    def test_rejects_das_tdf_without_lxki(self) -> None:
        tdf_5d = REPO_ROOT / "devices" / "drobo-5d" / "firmware" / "4.2.3" / "release.Drobo5D.4-2-3.tdf"
        if not tdf_5d.is_file():
            self.skipTest("Archived 5D 4.2.3 .tdf not present")
        with self.assertRaises(ValueError):
            kit.extract_vmlinux_and_ikconfig(tdf_5d.read_bytes())


if __name__ == "__main__":
    unittest.main()
