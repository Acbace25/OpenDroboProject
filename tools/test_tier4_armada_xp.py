"""Tests for OpenDrobo Emulation Tier 4 — Marvell Armada XP (MV78460) Co-Emulator & QEMU Preservation Kit."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from emulation.tier4_armada_xp import (  # noqa: E402
    ARMADA_XP_BOOT_REGS_BASE,
    ARMADA_XP_LINUX_REGS_BASE,
    ArmadaXpMmioBus,
    GPIO_DATA_IN,
    GPIO_DATA_OUT,
    OFF_GPIO0,
    OFF_GPIO1,
    OFF_MVSATA,
    OFF_TIMERS,
    OFF_UART0,
    UART_RBR_THR,
    extract_boot_kit,
)

SAMPLE_5N_TDF = (
    REPO_ROOT
    / "devices"
    / "drobo-5n"
    / "custom-firmware"
    / "5N-ODP-CF-IMMORTAL_PMU"
    / "5N-ODP-CF-IMMORTAL_PMU.tdf"
)


class Tier4ArmadaXpTests(unittest.TestCase):
    def test_dual_cpu_armada_xp_uart2_to_live_msp430f2252_bridge_and_peripherals(self) -> None:
        bus = ArmadaXpMmioBus(auto_boot_immortal_pmu=True, sata_bay_count=5)
        self.assertIsNotNone(bus.pmu_sim)

        # 1. Armada XP Linux base (0xF1012200) -> live MSP430F2252 USCI_A0 ISR -> '1.0.0x307C'
        ver_reply = bus.uart2_transact("V\r", base=ARMADA_XP_LINUX_REGS_BASE)
        self.assertEqual(ver_reply.rstrip(b"\x00\r\n").decode("ascii"), "1.0.0x307C")

        # 2. Armada XP U-Boot boot base (0xD0012200) -> live MSP430F2252 'S\r' -> 's'
        st_reply = bus.uart2_transact("S\r", base=ARMADA_XP_BOOT_REGS_BASE)
        self.assertEqual(st_reply.rstrip(b"\x00\r\n").decode("ascii"), "s")

        # Confirm Immortal PMU v124 performed ZERO FCTL3 flash unlocks!
        assert bus.pmu_sim is not None
        unlocks = [e for e in bus.pmu_sim.flash_events if e.kind == "fctl3_unlock"]
        self.assertEqual(len(unlocks), 0)

        # 3. UART0 debug console capture
        for ch in b"U-Boot Drobo 5N\n":
            bus.write32(ARMADA_XP_BOOT_REGS_BASE + OFF_UART0 + UART_RBR_THR, ch)
        self.assertEqual(bytes(bus.uart0.tx_log), b"U-Boot Drobo 5N\n")

        # 4. TWSI1 PCA9555 (0x20) 10 blue LEDs + GPIO 26 Activity LED + GPIO 40 Power Button
        bus.twsi1.write_register_direct(0x02, 0xE0)  # low 5 bits active-low -> 5 blue LEDs lit
        bus.twsi1.write_register_direct(0x03, 0xFF)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_GPIO0 + GPIO_DATA_OUT, 1 << 26)
        bus.set_power_button(True)
        gpio1_in = bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_GPIO1 + GPIO_DATA_IN)
        self.assertEqual(gpio1_in & (1 << (40 - 32)), 0)

        snap = bus.led_panel_snapshot()
        self.assertEqual(snap["blue_lit_count"], 5)
        self.assertEqual(snap["blue_lit_mask"], "0x01F")
        self.assertTrue(snap["activity_led_gpio26"])
        self.assertTrue(snap["power_button_gpio40_pressed"])

        # 5. Global Timer ticks forward & mvSata reports Gen2 active link (0x123)
        t1 = bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_TIMERS + 0x14)
        t2 = bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_TIMERS + 0x14)
        self.assertNotEqual(t1, t2)
        self.assertEqual(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_MVSATA + 0x2300), 0x123)

    def test_extract_boot_kit_from_real_5n_tdf(self) -> None:
        if not SAMPLE_5N_TDF.is_file():
            self.skipTest(f"Sample 5N TDF not present: {SAMPLE_5N_TDF}")
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "axp_kit"
            rep = extract_boot_kit(SAMPLE_5N_TDF, out_dir)
            self.assertIn("VXI2", rep["segments"])
            self.assertIn("RTPI", rep["segments"])
            self.assertIn("LXKI", rep["segments"])
            self.assertIn("LXFS", rep["segments"])
            self.assertIn("LXKI_zImage", rep["segments"])
            self.assertTrue((out_dir / "drobo_armada_xp_board.c").is_file())
            self.assertTrue((out_dir / "armada_xp_memory_map.json").is_file())
            self.assertTrue((out_dir / "run_qemu_probe.sh").is_file())
            board_c = (out_dir / "drobo_armada_xp_board.c").read_text(encoding="utf-8")
            self.assertIn('DEFINE_MACHINE("drobo-armada-xp"', board_c)
            self.assertIn("DROBO_AXP_UART2_OFF", board_c)
            mmap = json.loads((out_dir / "armada_xp_memory_map.json").read_text(encoding="utf-8"))
            self.assertEqual(mmap["hardware_map"]["internal_regs_linux_base"], "0xf1000000")


if __name__ == "__main__":
    unittest.main()
