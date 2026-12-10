"""Offline unit tests for OpenDrobo SuperCompatible cross-chassis `.tdf` patcher."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLS_DIR = REPO_ROOT / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import patch_supercompatible  # noqa: E402
import tdf_pack  # noqa: E402
import tdf_unpack  # noqa: E402


class TestSuperCompatiblePatcher(unittest.TestCase):
    def test_rejects_pulled_43x_firmware(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "release.Drobo5N.4-3-1.tdf"
            bad.write_bytes(b"TDIH" + b"\x00" * 600)
            out = Path(td) / "out.tdf"
            with self.assertRaises(ValueError):
                patch_supercompatible.patch_supercompatible_tdf(bad, out)

    def test_patch_all_three_models_stacked_on_immortal_pmu(self) -> None:
        cases = [
            (
                "Drobo 5N 4.2.1",
                REPO_ROOT / "devices/drobo-5n/pmu/stock_5N_421_immortal_pmu_v124.tdf",
                "RTPI",
                0x09042C,
                0x08C650,
                0xEA0000D1,
            ),
            (
                "Drobo 5N2 4.2.2",
                REPO_ROOT / "devices/drobo-5n2/pmu/stock_5N2_422_immortal_pmu_v124.tdf",
                "RTPI",
                0x09048C,
                0x08C698,
                0xEA0000D1,
            ),
            (
                "Drobo 5D 4.2.3",
                REPO_ROOT / "devices/drobo-5d/pmu/stock_5D_423_immortal_pmu_v124.tdf",
                "VXIM",
                0x399150,
                0x3A2674,
                0xEA0000D2,
            ),
        ]
        with tempfile.TemporaryDirectory() as td:
            for expected_name, src, seg_tag, u_off, p_off, p_word in cases:
                if not src.exists():
                    continue
                out = Path(td) / f"supercompat_{seg_tag}_{u_off:x}.tdf"
                info = patch_supercompatible.patch_supercompatible_tdf(src, out, preserve_dis=True)
                self.assertEqual(info["target"], expected_name)
                self.assertEqual(info["segment"], seg_tag)
                self.assertTrue(info["preserve_dis"])

                out_bytes = out.read_bytes()
                ok, _ = tdf_pack.verify_tdf_bytes(out_bytes)
                self.assertTrue(ok)

                hdr = tdf_unpack.parse_tdf_header(out_bytes)
                seg = next(s for s in hdr.segments if s.tag == seg_tag)
                blob = out_bytes[556 + seg.rel_offset : 556 + seg.rel_offset + seg.size]
                self.assertEqual(struct.unpack_from("<I", blob, u_off)[0], patch_supercompatible.MOV_R7_1)
                self.assertEqual(struct.unpack_from("<I", blob, p_off)[0], p_word)

                # Confirm Immortal PMU v124 payload survived stacking untouched (16-bit S1 record for Info D 0x1000 ver=0x007C)!
                self.assertTrue(b"S11310007C000200F0E5" in out_bytes)

    def test_allow_migrate_leaves_dis_upgrade_branch_untouched(self) -> None:
        src = REPO_ROOT / "devices/drobo-5d/pmu/stock_5D_423_immortal_pmu_v124.tdf"
        if not src.exists():
            self.skipTest("5D Immortal PMU .tdf not present")
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "5d_migrate.tdf"
            info = patch_supercompatible.patch_supercompatible_tdf(src, out, preserve_dis=False)
            self.assertFalse(info["preserve_dis"])
            out_bytes = out.read_bytes()
            hdr = tdf_unpack.parse_tdf_header(out_bytes)
            seg = next(s for s in hdr.segments if s.tag == "VXIM")
            blob = out_bytes[556 + seg.rel_offset : 556 + seg.rel_offset + seg.size]
            self.assertEqual(struct.unpack_from("<I", blob, 0x399150)[0], patch_supercompatible.MOV_R7_1)
            self.assertEqual(struct.unpack_from("<I", blob, 0x3A2674)[0], 0x0A0000D2)

    def test_all_nine_target_definitions_are_unique_and_well_formed(self) -> None:
        self.assertEqual(len(patch_supercompatible.TARGETS), 9)
        names = [t.name for t in patch_supercompatible.TARGETS]
        self.assertEqual(len(names), len(set(names)))
        for t in patch_supercompatible.TARGETS:
            self.assertIn(t.segment_tag, ("RTPI", "VXIM"))
            self.assertNotEqual(t.understand_orig, t.understand_patched)
            # preserve_dis always turns beq (0x0A......) into unconditional b (0xEA......)
            self.assertEqual(t.preserve_dis_orig >> 24, 0x0A)
            self.assertEqual(t.preserve_dis_patched, (t.preserve_dis_orig & 0x00FFFFFF) | 0xEA000000)


if __name__ == "__main__":
    unittest.main()
