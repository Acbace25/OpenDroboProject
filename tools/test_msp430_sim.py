"""Regression tests for the OpenDrobo Tier 1 TI MSP430F2252 PMU Emulator.

Executes real Drobo 5N/5N2/5D MSP430F2252 machine code (`PMU_Full_v307a.txt` and
OpenDrobo Immortal PMU v124 builds) instruction-by-instruction to verify:
  - Hardware reset vector boot (`0xFFFE`) through `Failsafe_v3` `validateAppCRC()`
  - Real 16-bit CRC-16 computation and verification
  - Cold AC power-on behavior (`stay-off` vs `auto`) with frozen Info C (`0x1040=0x00`)
  - Live `USCI_A0` RX/TX interrupt-driven UART `'V'` (`1.0.0x307A` / `1.0.0x307C`) and `'S'`
  - Zero `FCTL3` flash-unlock enforcement on Immortal PMU vs stock flash unlocks
  - Brick / corruption failure modes (flipped App CRC & dead-board `0xF32C=0x0000`)
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

PMU_DIR = Path(__file__).resolve().parent / "msp430-pmu"
if str(PMU_DIR) not in sys.path:
    sys.path.insert(0, str(PMU_DIR))

from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt  # noqa: E402
from msp430_sim import Msp430F2252Sim, run_regression_suite  # noqa: E402


class Msp430F2252SimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not DEFAULT_STOCK_TXT.is_file():
            raise unittest.SkipTest(f"Stock PMU image missing: {DEFAULT_STOCK_TXT}")
        cls.stock_mem = parse_ti_txt(DEFAULT_STOCK_TXT)

    def test_stock_v122_boots_auto_boots_and_unlocks_flash(self) -> None:
        res = run_regression_suite(
            dict(self.stock_mem),
            expect_version=122,
            expect_stay_off=False,
            expect_zero_flash_unlocks=False,
        )
        self.assertTrue(res["passed"], f"Stock v122 failed: {res}")
        self.assertTrue(res["reached_app_entry"])
        self.assertFalse(res["stayed_off_on_cold_ac"])
        self.assertEqual(res["uart_v_live"], "1.0.0x307A")
        self.assertGreaterEqual(int(res["fctl3_unlock_count"]), 1)

    def test_immortal_v124_stay_off_and_zero_flash_unlocks(self) -> None:
        mem, _ = build_immortal_memory(dict(self.stock_mem), layer="app-only", power_on="stay-off", version=124)
        res = run_regression_suite(
            mem,
            expect_version=124,
            expect_stay_off=True,
            expect_zero_flash_unlocks=True,
        )
        self.assertTrue(res["passed"], f"Immortal stay-off failed: {res}")
        self.assertTrue(res["reached_app_entry"])
        self.assertTrue(res["stayed_off_on_cold_ac"])
        self.assertEqual(res["fctl3_unlock_count"], 0)
        self.assertEqual(res["uart_v_live"], "1.0.0x307C")
        self.assertEqual(res["uart_s_live"], "s")

    def test_immortal_v124_auto_power_on_and_zero_flash_unlocks(self) -> None:
        mem, _ = build_immortal_memory(dict(self.stock_mem), layer="app-only", power_on="auto", version=124)
        res = run_regression_suite(
            mem,
            expect_version=124,
            expect_stay_off=False,
            expect_zero_flash_unlocks=True,
        )
        self.assertTrue(res["passed"], f"Immortal auto failed: {res}")
        self.assertFalse(res["stayed_off_on_cold_ac"])
        self.assertEqual(res["fctl3_unlock_count"], 0)
        self.assertEqual(res["uart_v_live"], "1.0.0x307C")

    def test_immortal_v124_full_lockdown_boots_and_stays_off(self) -> None:
        mem, _ = build_immortal_memory(dict(self.stock_mem), layer="full-lockdown", power_on="stay-off", version=124)
        res = run_regression_suite(
            mem,
            expect_version=124,
            expect_stay_off=True,
            expect_zero_flash_unlocks=True,
        )
        self.assertTrue(res["passed"], f"Immortal full-lockdown failed: {res}")
        self.assertEqual(res["fctl3_unlock_count"], 0)
        self.assertEqual(res["uart_v_live"], "1.0.0x307C")

    def test_corrupted_app_crc_trapped_in_failsafe(self) -> None:
        bad = dict(self.stock_mem)
        bad[0xE7FE] ^= 0xFF  # corrupt stored App CRC-16
        sim = Msp430F2252Sim(bad)
        sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
        self.assertNotEqual(sim.r[0], 0xE5F0, "Corrupted App CRC must NEVER pass validateAppCRC")

    def test_dead_board_f32c_zeroed_fails_boot(self) -> None:
        # Simulates the real brownout brick dumped from dead 5D and 5N2 boards (0xF32C = 0x0000)
        bricked = dict(self.stock_mem)
        bricked[0xF32C] = 0x00
        bricked[0xF32D] = 0x00
        sim = Msp430F2252Sim(bricked)
        with self.assertRaises(RuntimeError):
            sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})

    def test_family_b_msp430f2272_32k_flash_1k_sram_and_srec_loader(self) -> None:
        # Verify Family B (MSP430F2272: 5C/Gen3/8D/B810n/B810i) auto-detection, 0x8000 flash protection,
        # 1 KiB SRAM (0x0200..0x05FF), and Motorola S-Record execution!
        from msp430_sim import parse_srec_bytes

        # Tiny valid MSP430F2272 program at 0x8000:
        #   0x8000: MOV.W #0x1234, &0x0500  (writes to upper 512 B SRAM unique to MSP430F2272!)
        #   0x8006: MOV.B #'B', &0x0067     (writes 'B' to UCA0TXBUF)
        #   0x800C: JMP $                   (halt loop)
        #   0xFFFE: 0x8000                  (reset vector)
        prog_8000 = bytes.fromhex("B24034120005F24042006700FF3F")
        vec_fffe = bytes.fromhex("0080")

        def _s1(addr: int, data: bytes) -> str:
            cnt = len(data) + 3
            body = bytes([cnt, (addr >> 8) & 0xFF, addr & 0xFF]) + data
            ck = (~sum(body)) & 0xFF
            return "S1" + body.hex().upper() + f"{ck:02X}"

        srec = "\n".join([_s1(0x8000, prog_8000), _s1(0xFFFE, vec_fffe), "S9030000FC"])
        mem = parse_srec_bytes(srec)
        sim = Msp430F2252Sim(mem)  # chip="auto" -> detects msp430f2272!
        self.assertEqual(sim.chip, "msp430f2272")
        self.assertEqual(sim.sram_end, 0x0600)
        self.assertEqual(sim.flash_start, 0x8000)
        self.assertEqual(sim.r[1], 0x0600)

        sim.run_until(max_steps=100, stop_pcs={0x800C})
        self.assertEqual(sim.read_word(0x0500), 0x1234)
        self.assertEqual(sim.drain_uart_tx(), b"B")
        # Locked flash at 0x8100 must NOT be overwritten when FCTL3 LOCK=1
        sim.write_byte(0x8100, 0x00)
        self.assertEqual(sim.read_byte(0x8100), 0xFF)


if __name__ == "__main__":
    unittest.main()
