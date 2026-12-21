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

    def test_qemu_920_ten_driver_suite_and_turnkey_runner_helpers(self) -> None:
        qemu_dir = REPO_ROOT / "emulation" / "qemu"
        hw_dir = qemu_dir / "hw" / "arm"
        expected_c = [
            "drobo_armada_xp.c",
            "armada_xp_mbus.c",
            "armada_xp_mpic.c",
            "armada_xp_timers.c",
            "armada_xp_twsi.c",
            "armada_xp_gpio_soc.c",
            "armada_xp_mvxor.c",
            "armada_xp_mvsata.c",
            "armada_xp_spi.c",
            "armada_xp_pcie_usb3380.c",
        ]
        self.assertTrue((hw_dir / "drobo_armada_xp.h").is_file())
        dockerfile = (qemu_dir / "Dockerfile").read_text(encoding="utf-8")
        for fname in expected_c:
            self.assertTrue((hw_dir / fname).is_file(), f"Missing QEMU driver: {fname}")
            self.assertIn(fname, dockerfile, f"Dockerfile missing driver registration: {fname}")
        self.assertIn("libfdt-dev", dockerfile)
        self.assertIn("--enable-fdt=system", dockerfile)
        self.assertIn("hcd-ehci.c", dockerfile)

        board_src = (hw_dir / "drobo_armada_xp.c").read_text(encoding="utf-8")
        for mach in ("drobo-armada-xp", "drobo-armada-xp-amp", "drobo-armada-385", "drobo-kirkwood"):
            self.assertIn(f'DEFINE_MACHINE("{mach}"', board_src)
        self.assertIn("marvell_pj4b_cp_reginfo", board_src)
        self.assertIn("0x00030000ULL", board_src)
        self.assertIn("TYPE_TEGRA2_EHCI", board_src)
        self.assertIn("pflash_cfi01_register", board_src)

        mpic_src = (hw_dir / "armada_xp_mpic.c").read_text(encoding="utf-8")
        self.assertIn("0x80000000U | ((group & 3U) << 29) | (1U << bit)", mpic_src)

        # Verify turnkey launcher helpers (`run_tier4_qemu.py`) offline
        from emulation.qemu.run_tier4_qemu import (
            DEFAULT_5N_UBSW,
            NOR_FLASH_SIZE,
            TIER4_MODEL_PROFILES,
            build_linux_args,
            build_nor_image,
            build_uboot_args,
            build_vxworks_args,
            strip_kwb_header,
            write_vxworks_bootline,
        )

        # Verify all 21 released + 4 unreleased Drobo models are mapped in Tier 4
        for m in ("5n", "5n2", "5d", "5d3", "mini", "5c", "gen3", "8d", "b810n", "b810i", "fs", "profs", "b800fs", "b800i", "pro", "s", "gen2", "droboshare", "b1200i", "8n", "b820n", "b820i", "8i"):
            self.assertIn(m, TIER4_MODEL_PROFILES)

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            fake_jffs2 = tmp / "fake.jffs2"
            fake_jffs2.write_bytes(b"\x85\x19" * 64)
            nor = build_nor_image(fake_jffs2, tmp / "nor.bin")
            self.assertEqual(nor.stat().st_size, NOR_FLASH_SIZE)
            bl = write_vxworks_bootline(tmp / "bl.bin")
            self.assertIn(b"mstr:cpus=1:mem=0x20000000\x00", bl.read_bytes())

            lx_args = build_linux_args("native", tmp / "LXKI.zImage", nor)
            self.assertIn("drobo-armada-xp-amp", lx_args)
            self.assertIn("2048M", lx_args)
            self.assertTrue(any("rootfstype=jffs2" in a for a in lx_args))

            vx_args = build_vxworks_args("native", tmp / "VXI2.bin", bl, pmu_port=4302)
            self.assertIn("drobo-armada-xp", vx_args)
            self.assertIn("tcp:127.0.0.1:4302", vx_args)

            ub_args = build_uboot_args("native", tmp / "uboot.bin", pmu_port=4302)
            self.assertTrue(any("addr=0x00600000" in a for a in ub_args))

            if DEFAULT_5N_UBSW.is_file():
                stripped = strip_kwb_header(DEFAULT_5N_UBSW, tmp / "ub_raw.bin")
                self.assertGreater(stripped.stat().st_size, 400_000)


if __name__ == "__main__":
    unittest.main()
