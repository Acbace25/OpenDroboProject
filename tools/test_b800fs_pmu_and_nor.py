"""Automated unit tests for Drobo B800fs / ProFS (`Fugitoid`) PMU, NOR dumper,
Tier 1 `MSP430F2132` simulation, Tier 4 `drobo-mv78200` profile, and Emulator #1/#2 specs.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
for _p in (
    str(REPO_ROOT),
    str(REPO_ROOT / "tools"),
    str(REPO_ROOT / "emulation"),
    str(REPO_ROOT / "emulation" / "qemu"),
    str(REPO_ROOT / "emulation" / "drobo-service"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import b800fs_dump_nor  # noqa: E402
import msp430_sim  # noqa: E402
import run_tier4_qemu  # noqa: E402
import virtual_drobo  # noqa: E402
import vxworks_emu  # noqa: E402
import models as drobo_service_models  # noqa: E402


class TestB800fsPmuAndNor(unittest.TestCase):
    def test_nor_dumper_elf_is_strictly_readonly_armv5_eabi(self) -> None:
        elf = b800fs_dump_nor.build_arm_nor_dumper_elf()
        self.assertEqual(len(elf), 296)
        self.assertEqual(elf[:4], b"\x7fELF")
        e_type, e_machine = struct.unpack_from("<HH", elf, 16)
        self.assertEqual(e_type, 2)      # ET_EXEC
        self.assertEqual(e_machine, 40)  # EM_ARM
        self.assertIn(b"/dev/mem\x00", elf)
        # Ensure PROT_READ (MOV r2, #1 = 0xE3A02001) and O_RDONLY (MOV r1, #0 = 0xE3A01000)
        self.assertIn(struct.pack("<I", 0xE3A01000), elf)
        self.assertIn(struct.pack("<I", 0xE3A02001), elf)
        # Verify 0xF8000000..0xFC000000 page offsets
        self.assertIn(struct.pack("<I", 0xE3A09AF8), elf)
        self.assertIn(struct.pack("<I", 0xE3A0AAFC), elf)

    def test_b800fs_mvt_srec_parse_and_structure(self) -> None:
        srec_path = msp430_sim.DEFAULT_B800FS_SREC
        self.assertTrue(srec_path.is_file(), f"Missing {srec_path}")
        lines = [l.strip() for l in srec_path.read_text(encoding="ascii").splitlines() if l.strip()]
        self.assertEqual(len(lines), 338)
        self.assertTrue(lines[0].startswith("S0"))
        self.assertTrue(lines[-1].startswith("S91310000109C000915B4CE7"))
        mem = msp430_sim.parse_srec_bytes("\n".join(lines))
        # Info D header from S9: major=1, minor=9, build=192 (0x00C0), entry=0xE74C
        self.assertEqual(mem[0x1000], 1)
        self.assertEqual(mem[0x1001], 9)
        self.assertEqual(mem[0x1002] | (mem[0x1003] << 8), 192)
        self.assertEqual(mem[0x1006] | (mem[0x1007] << 8), 0xE74C)
        # Verify writeInfoB signature at 0xE876
        sig = bytes(mem[0xE876 + i] for i in range(8))
        self.assertEqual(sig, msp430_sim.SIG_F2132_WRITE_INFO_B)

    def test_tier1_f2132_stock_unlocks_flash_and_emits_telemetry(self) -> None:
        mem = msp430_sim.parse_srec_bytes(msp430_sim.DEFAULT_B800FS_SREC.read_text(encoding="ascii"))
        res = msp430_sim.run_f2132_regression_suite(mem, expect_build=192, expect_zero_flash_unlocks=False)
        self.assertTrue(res["passed"], f"Stock MSP430F2132 regression failed: {res}")
        self.assertEqual(res["uart_v_live"], "1,9,40C0")
        self.assertEqual(res["uart_c_live"], "c")
        self.assertEqual(res["uart_s_live"], "s")
        self.assertIn(",FA,", str(res["uart_d_live"]))  # 250 ms LM95234 sampling period
        self.assertEqual(res["c_cmd_fctl3_unlocks"], 2)
        self.assertEqual(res["c_cmd_flash_erases"], 1)
        self.assertGreaterEqual(int(res["c_cmd_flash_writes"]), 16)
        self.assertEqual(res["direct_fctl3_unlocks"], 2)

    def test_tier1_f2132_immortal_zero_flash_unlocks(self) -> None:
        stock = msp430_sim.parse_srec_bytes(msp430_sim.DEFAULT_B800FS_SREC.read_text(encoding="ascii"))
        immortal, meta = msp430_sim.build_b800fs_immortal_f2132(stock, version_build=193)
        self.assertEqual(meta["version"], "1.009.00193")
        res = msp430_sim.run_f2132_regression_suite(immortal, expect_build=193, expect_zero_flash_unlocks=True)
        self.assertTrue(res["passed"], f"Immortal MSP430F2132 regression failed: {res}")
        self.assertEqual(res["uart_v_live"], "1,9,40C1")
        self.assertEqual(res["uart_c_live"], "c")
        self.assertEqual(res["uart_s_live"], "s")
        self.assertEqual(res["c_cmd_fctl3_unlocks"], 0)
        self.assertEqual(res["c_cmd_flash_erases"], 0)
        self.assertEqual(res["c_cmd_flash_writes"], 0)
        self.assertEqual(res["direct_fctl3_unlocks"], 0)

    def test_emulators_and_tier4_reflect_live_b800fs_silicon(self) -> None:
        # Tier 4 QEMU drobo-mv78200 profile
        t4 = run_tier4_qemu.TIER4_MODEL_PROFILES["b800fs"]
        self.assertEqual(t4["machine"], "drobo-mv78200")
        self.assertEqual(t4["soc"], "MV78200")
        self.assertEqual(t4["ram_vx"], "512M")
        # Emulator #1 (drobo-service)
        p1 = drobo_service_models.get_profile("b800fs")
        self.assertEqual(p1.pmu_mcu, "MSP430F2132")
        self.assertIn("MV78200", p1.soc)
        self.assertEqual(p1.ddservice_hex_id, "00C")
        # Emulator #2 (virtual_drobo)
        p2 = virtual_drobo.MODEL_PROFILES["b800fs"]
        self.assertEqual(p2["fw_base"], "2.1.8-7.38.78171")
        self.assertIn("MSP430F2132", p2["pmu_chip"])
        # VxWorks 6.3 live symbols
        sym_map = {name: addr for name, addr, _ in vxworks_emu.BUILTIN_VXWORKS_SYMBOLS}
        self.assertEqual(sym_map["sendPmuVerCmd"], 0x00056F18)
        self.assertEqual(sym_map["sendPmuStateCmd"], 0x000574DC)
        self.assertEqual(sym_map["sendPmuTempCmd"], 0x0005788C)


if __name__ == "__main__":
    unittest.main(verbosity=2)
