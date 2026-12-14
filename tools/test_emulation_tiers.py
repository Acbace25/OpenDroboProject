"""Unit tests for Emulation Tier 2 (`tier2_rootfs_harness.py`) & Tier 3 (`tier3_unicorn_oracle.py`)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EMU_DIR = REPO_ROOT / "tools" / "emulation"
if str(EMU_DIR) not in sys.path:
    sys.path.insert(0, str(EMU_DIR))

import tier2_rootfs_harness as t2  # noqa: E402
import tier3_unicorn_oracle as t3  # noqa: E402


class EmulationTiers2And3Tests(unittest.TestCase):
    def test_tier2_audits_custom_5n_tdf_and_emits_qemu_kit(self) -> None:
        tdf = (
            REPO_ROOT
            / "devices"
            / "drobo-5n"
            / "custom-firmware"
            / "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS"
            / "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf"
        )
        if not tdf.is_file():
            self.skipTest(f"Custom 5N .tdf not present: {tdf}")

        jffs2_bytes = t2.load_lxfs_from_tdf(tdf)
        self.assertGreater(len(jffs2_bytes), 1024 * 1024)

        rep = t2.audit_rootfs_jffs2(jffs2_bytes)
        self.assertTrue(rep["zero_phone_home_hosts"], f"Expected Zero Phone-Home in /etc/hosts: {rep}")
        self.assertTrue(rep["has_opendrobo_release"], f"Expected /etc/opendrobo-release: {rep}")
        self.assertTrue(rep["has_boot_cylon_script"], f"Expected Boot Cylon script: {rep}")
        self.assertIn("OPENDROBO_IMMORTAL_PMU=", rep["opendrobo_release"])

        with tempfile.TemporaryDirectory() as td:
            out = t2.emit_qemu_arm_static_kit(Path(td) / "kit", jffs2_bytes[:4096])
            self.assertTrue(out["dockerfile"].is_file())
            self.assertTrue(out["mock_esa"].is_file())
            self.assertTrue(out["test_script"].is_file())
            self.assertIn("qemu-arm-static", out["dockerfile"].read_text(encoding="utf-8"))

    def test_tier3_oracle_resolves_real_5n_runesa_vxe_symbols(self) -> None:
        elf = REPO_ROOT / "devices" / "drobo-5n" / "firmware" / "4.2.1" / "unpacked" / "runesa.vxe"
        if not elf.is_file():
            self.skipTest(f"Unpacked 5N runesa.vxe not present: {elf}")

        res = t3.run_understand_layout_oracle(elf)
        self.assertGreater(res["pt_load_segments"], 0)
        self.assertGreater(res["symbol_count"], 5000)
        self.assertIn("understandLayout", res["understandLayout_symbol"])
        self.assertFalse(res["is_supercompatible_patched"])
        self.assertEqual(len(res["understandLayout_prologue"]), 16)


if __name__ == "__main__":
    unittest.main()
