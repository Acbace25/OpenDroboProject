#!/usr/bin/env python3
"""OpenDrobo Emulation Tier 4 Prototype — Marvell Armada XP (`MV78460`) Co-Emulation & QEMU Preservation Kit.

Bridges the gap between Tier 1–3 component emulation and full-system Armada XP
preservation (`U-Boot` / `vxWorks 6.8` / `Linux 3.2.96`) in zero-dependency Python:

  1. **Armada XP (`MV78460`) Virtual MMIO Bus (`ArmadaXpMmioBus`):**
     Models Drobo 5N/5N2/5D internal register windows (`0xD0000000` boot / `0xF1000000`
     remapped Linux & VxWorks) including:
       - `UART0` (`+0x12000`): 16550A debug console (`115200 8N1`) TX/RX capture
       - `UART2` (`+0x12200`): **LIVE DUAL-CPU BRIDGE** straight into Tier 1
         `Msp430F2252Sim`! Writing `'V\\r'` or `'S\\r'` to Armada XP `UART2 THR`
         triggers real TI MSP430F2252 `USCI_A0` interrupts and returns real
         PMU firmware bytes (`1.0.0x307C` / `s`) through 16550A `LSR`/`RBR`!
       - `TWSI0` (`+0x11000`, PCA9555 `0x21`) & `TWSI1` (`+0x11100`, PCA9555 `0x20`):
         decodes real I2C LED expander writes into live 17-LED Drobo front-panel state!
       - `GPIO0`/`GPIO1` (`+0x18100`/`+0x18140`): Activity LED (`GPIO 26`), Power Button
         input (`GPIO 40`, active-low press simulation), and brightness PWM pins.
       - `MPIC` (`+0x20000`), `Global Timers` (`+0x20300`), and `mvSata` (`+0xA0000`)
         virtual port presence registers.
  2. **Real `.tdf` Boot-Kit Extractor (`extract_boot_kit`):**
     Extracts `UBSW` (U-Boot), `VXIM` (VxWorks 6.8 + `runesa.vxe`), `LXKI` (`uImage` +
     stripped `zImage`), and `LXFS` (`rootfs.jffs2`) from any stock or custom Armada XP
     `.tdf`, plus generates a compilable upstream QEMU C board scaffold
     (`hw/arm/drobo_armada_xp.c`), `armada_xp_memory_map.json`, and `run_qemu_probe.sh`.
  3. **Optional Unicorn Engine ARM32-on-MMIO Runner:**
     When `unicorn` (`pip install unicorn`) is installed, maps `ArmadaXpMmioBus` into an
     ARM32 CPU so real ARM32 instructions talk directly to our emulated Armada XP
     peripherals and Tier 1 MSP430 PMU!

Honest Scope Note:
  Upstream QEMU still lacks native `MV78460` MBus / `mvSata` / `SHMQueue` SMP silicon,
  so booting unmodified closed-source `vxWorks 6.8` end-to-end remains a multi-week C
  upstream QEMU project. This Tier 4 prototype delivers the verified hardware map,
  live Dual-CPU ARM32<->MSP430 MMIO co-emulation, `.tdf` boot extractor, and ready-to-build
  QEMU C board scaffold today.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
for _p in (str(_REPO_ROOT), str(_THIS_DIR), str(_REPO_ROOT / "tools"), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from emulation.msp430_sim import Msp430F2252Sim, SR_GIE  # noqa: E402
from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt  # noqa: E402
import tdf_pack  # noqa: E402


# Verified Marvell Armada XP (MV78460) Internal Register Offsets (Drobo 5N / 5N2 / 5D)
ARMADA_XP_BOOT_REGS_BASE = 0xD0000000
ARMADA_XP_LINUX_REGS_BASE = 0xF1000000
ARMADA_XP_REGS_SIZE = 0x00100000  # 1 MiB internal register aperture

OFF_TWSI0 = 0x11000   # I2C0 -> PCA9555 @ 0x21 (5 Bay Red/Green LEDs + Power LED)
OFF_TWSI1 = 0x11100   # I2C1 -> PCA9555 @ 0x20 (10 Blue Capacity Bar LEDs)
OFF_UART0 = 0x12000   # 16550A Debug Console (115200 8N1)
OFF_UART1 = 0x12100   # 16550A Unused / Aux
OFF_UART2 = 0x12200   # 16550A -> TI MSP430F2252 PMU (19200 8N1)
OFF_GPIO0 = 0x18100   # GPIOs 0..31  (GPIO 26 = Activity LED, GPIO 28 = PWM/LED)
OFF_GPIO1 = 0x18140   # GPIOs 32..63 (GPIO 40 = Power Button active-low, GPIO 35 = LED)
OFF_MPIC = 0x20000    # Marvell MPIC Interrupt Controller
OFF_TIMERS = 0x20300  # Marvell Global Timers (25 MHz / fabric tick)
OFF_MVSATA = 0xA0000  # Marvell Integrated SATA / Port Multiplier Controller

# 16550A Register offsets (32-bit aligned on Armada XP: reg_shift = 2)
UART_RBR_THR = 0x00
UART_IER = 0x04
UART_IIR_FCR = 0x08
UART_LCR = 0x0C
UART_MCR = 0x10
UART_LSR = 0x14
UART_MSR = 0x18
UART_SCR = 0x1C

LSR_DR = 0x01      # Data Ready
LSR_THRE = 0x20    # Transmitter Holding Register Empty
LSR_TEMT = 0x40    # Transmitter Empty

# Marvell TWSI (I2C) register offsets
TWSI_SLAVE_ADDR = 0x00
TWSI_DATA = 0x04
TWSI_CONTROL = 0x08
TWSI_STATUS = 0x0C

# GPIO register offsets inside each 32-bit bank
GPIO_DATA_OUT = 0x00
GPIO_OUT_EN = 0x04
GPIO_BLINK_EN = 0x08
GPIO_IN_POL = 0x0C
GPIO_DATA_IN = 0x10

ARMADA_XP_MEMORY_MAP: dict[str, Any] = {
    "soc": "Marvell Armada XP MV78460 (Quad-Core ARMv7 PJ4B-MP)",
    "models": ["Drobo 5N (Shockwave)", "Drobo 5N2 (Shockwave2)", "Drobo 5D (Tinkerbell)", "Drobo 5D3 (Marvin)"],
    "ram": {"base": "0x00000000", "size_bytes": 1024 * 1024 * 1024, "note": "512 MiB (5D) / 1 GiB (5N/5N2); Core 0 VxWorks + Cores 1-3 Linux AMP"},
    "internal_regs_boot_base": hex(ARMADA_XP_BOOT_REGS_BASE),
    "internal_regs_linux_base": hex(ARMADA_XP_LINUX_REGS_BASE),
    "peripherals": {
        "TWSI0_PCA9555_Bays": {"offset": hex(OFF_TWSI0), "i2c_addr": "0x21", "role": "5 drive bay R/G LEDs + Power LED"},
        "TWSI1_PCA9555_Blue": {"offset": hex(OFF_TWSI1), "i2c_addr": "0x20", "role": "10 blue capacity LEDs"},
        "UART0_Console": {"offset": hex(OFF_UART0), "baud": 115200, "role": "U-Boot / VxWorks / Linux serial console (JP3/J3)"},
        "UART2_MSP430_PMU": {"offset": hex(OFF_UART2), "baud": 19200, "role": "TI MSP430F2252 PMU command/status link (V/S/Y/F)"},
        "GPIO0_Low": {"offset": hex(OFF_GPIO0), "pins": {"26": "Activity LED", "28": "LED brightness / misc"}},
        "GPIO1_High": {"offset": hex(OFF_GPIO1), "pins": {"35": "LED ctrl", "40": "Rear Power Button (active-low)"}},
        "MPIC": {"offset": hex(OFF_MPIC), "role": "Marvell Multi-Processor Interrupt Controller"},
        "GlobalTimers": {"offset": hex(OFF_TIMERS), "role": "SoC fabric timers & watchdog"},
        "mvSata": {"offset": hex(OFF_MVSATA), "role": "Integrated SATA ports + PMP bay controller"},
    },
}


@dataclass
class Uart16550Channel:
    """Minimal 16550A register model (32-bit reg-shift=2) with optional live sink."""

    name: str
    rx_fifo: deque[int] = field(default_factory=deque)
    tx_log: bytearray = field(default_factory=bytearray)
    ier: int = 0
    lcr: int = 0x03  # 8N1
    mcr: int = 0
    scr: int = 0
    dll: int = 0x0D
    dlm: int = 0x00
    on_tx_byte: Any = None

    def push_rx(self, data: bytes) -> None:
        for b in data:
            self.rx_fifo.append(b & 0xFF)

    def read(self, reg_off: int) -> int:
        dlab = bool(self.lcr & 0x80)
        if reg_off == UART_RBR_THR:
            if dlab:
                return self.dll
            return self.rx_fifo.popleft() if self.rx_fifo else 0
        if reg_off == UART_IER:
            return self.dlm if dlab else self.ier
        if reg_off == UART_IIR_FCR:
            return 0xC4 if self.rx_fifo else 0xC1
        if reg_off == UART_LCR:
            return self.lcr
        if reg_off == UART_MCR:
            return self.mcr
        if reg_off == UART_LSR:
            return (LSR_DR if self.rx_fifo else 0) | LSR_THRE | LSR_TEMT
        if reg_off == UART_MSR:
            return 0xB0  # CTS + DSR + DCD asserted
        if reg_off == UART_SCR:
            return self.scr
        return 0

    def write(self, reg_off: int, val: int) -> None:
        val &= 0xFF
        dlab = bool(self.lcr & 0x80)
        if reg_off == UART_RBR_THR:
            if dlab:
                self.dll = val
            else:
                self.tx_log.append(val)
                if self.on_tx_byte is not None:
                    self.on_tx_byte(val)
        elif reg_off == UART_IER:
            if dlab:
                self.dlm = val
            else:
                self.ier = val
        elif reg_off == UART_LCR:
            self.lcr = val
        elif reg_off == UART_MCR:
            self.mcr = val
        elif reg_off == UART_SCR:
            self.scr = val


@dataclass
class VirtualPca9555Twsi:
    """Virtual Marvell TWSI controller attached to a 16-bit PCA9555 LED expander."""

    name: str
    expected_i2c_addr: int
    out_port0: int = 0xFF
    out_port1: int = 0xFF
    config0: int = 0x00
    config1: int = 0x00
    _state: str = "idle"
    _active_addr: int = 0
    _reg_ptr: int = 0
    _data_reg: int = 0
    _status: int = 0xF8
    _control: int = 0x00

    @property
    def output_word(self) -> int:
        return (self.out_port1 << 8) | self.out_port0

    def read(self, reg_off: int) -> int:
        if reg_off == TWSI_DATA:
            return self._data_reg
        if reg_off == TWSI_CONTROL:
            return self._control
        if reg_off == TWSI_STATUS:
            return self._status
        return 0

    def write(self, reg_off: int, val: int) -> None:
        val &= 0xFF
        if reg_off == TWSI_DATA:
            self._data_reg = val
        elif reg_off == TWSI_CONTROL:
            self._control = val
            if val & 0x20:  # START
                self._state = "addr"
                self._status = 0x08
            elif val & 0x10:  # STOP
                self._state = "idle"
                self._status = 0xF8
            elif not (val & 0x08):  # IFLG cleared -> advance byte transfer
                if self._state == "addr":
                    self._active_addr = self._data_reg >> 1
                    self._state = "reg"
                    self._status = 0x18 if self._active_addr == self.expected_i2c_addr else 0x20
                elif self._state == "reg":
                    self._reg_ptr = self._data_reg
                    self._state = "data"
                    self._status = 0x28
                elif self._state == "data":
                    if self._active_addr == self.expected_i2c_addr:
                        if self._reg_ptr == 0x02:
                            self.out_port0 = self._data_reg
                        elif self._reg_ptr == 0x03:
                            self.out_port1 = self._data_reg
                        elif self._reg_ptr == 0x06:
                            self.config0 = self._data_reg
                        elif self._reg_ptr == 0x07:
                            self.config1 = self._data_reg
                        self._reg_ptr = (self._reg_ptr + 1) & 0x07
                    self._status = 0x28

    def write_register_direct(self, reg_addr: int, byte_val: int) -> None:
        """Convenience helper mirroring a full START -> addr -> reg -> data -> STOP sequence."""
        self.write(TWSI_CONTROL, 0x20)
        self.write(TWSI_DATA, (self.expected_i2c_addr << 1) | 0)
        self.write(TWSI_CONTROL, 0x00)
        self.write(TWSI_DATA, reg_addr & 0xFF)
        self.write(TWSI_CONTROL, 0x00)
        self.write(TWSI_DATA, byte_val & 0xFF)
        self.write(TWSI_CONTROL, 0x00)
        self.write(TWSI_CONTROL, 0x10)


class ArmadaXpMmioBus:
    """Marvell Armada XP (`MV78460`) MMIO Bus with Live Dual-CPU Tier 1 MSP430 UART2 Bridge."""

    def __init__(
        self,
        *,
        pmu_sim: Msp430F2252Sim | None = None,
        auto_boot_immortal_pmu: bool = True,
        sata_bay_count: int = 5,
    ) -> None:
        self.uart0 = Uart16550Channel("UART0_Console")
        self.uart1 = Uart16550Channel("UART1_Aux")
        self.uart2 = Uart16550Channel("UART2_MSP430_PMU", on_tx_byte=self._on_uart2_tx_byte)
        self.twsi0 = VirtualPca9555Twsi("TWSI0_Bays", expected_i2c_addr=0x21)
        self.twsi1 = VirtualPca9555Twsi("TWSI1_Blue", expected_i2c_addr=0x20)

        self.gpio0_out = 0x00000000
        self.gpio0_oe = 0x00000000
        self.gpio0_in = 0x00000000
        self.gpio1_out = 0x00000000
        self.gpio1_oe = 0x00000000
        self.gpio1_in = 1 << (40 - 32)  # GPIO 40 (power button) HIGH = not pressed

        self.timer_ticks = 0
        self.timer0_val = 0x017D7840  # 25 MHz 1-second reload
        self.sata_bay_count = max(0, min(8, int(sata_bay_count)))
        self.mmio_reads = 0
        self.mmio_writes = 0
        self.unhandled_offsets: list[int] = []

        self.pmu_sim: Msp430F2252Sim | None = pmu_sim
        if self.pmu_sim is None and auto_boot_immortal_pmu and DEFAULT_STOCK_TXT.is_file():
            stock_mem = parse_ti_txt(DEFAULT_STOCK_TXT)
            immortal_mem, _ = build_immortal_memory(stock_mem, layer="app-only", power_on="stay-off", version=124)
            sim = Msp430F2252Sim(immortal_mem)
            sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
            sim.run_until(max_steps=60_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE))
            sim.drain_uart_tx()
            self.pmu_sim = sim

    def _on_uart2_tx_byte(self, byte_val: int) -> None:
        """Live Dual-CPU bridge: deliver Armada XP UART2 TX byte into Tier 1 MSP430 USCI_A0 RX."""
        if self.pmu_sim is None:
            return
        self.pmu_sim.feed_uart(bytes([byte_val]))
        # Step real MSP430F2252 firmware so USCI_A0 RX + TX ISRs process command & emit reply!
        step_budget = 60_000 if byte_val in (0x0D, 0x0A) else 4_000
        self.pmu_sim.run_until(max_steps=step_budget)
        reply = self.pmu_sim.drain_uart_tx()
        if reply:
            self.uart2.push_rx(reply)

    def set_power_button(self, pressed: bool) -> None:
        """Simulate pressing/releasing the physical Drobo rear power button (`GPIO 40`, active-low)."""
        bit = 1 << (40 - 32)
        if pressed:
            self.gpio1_in &= ~bit
        else:
            self.gpio1_in |= bit

    def normalize_offset(self, addr: int) -> int | None:
        """Accept either boot (`0xD0000000`) or remapped Linux/VxWorks (`0xF1000000`) register addresses."""
        if ARMADA_XP_BOOT_REGS_BASE <= addr < ARMADA_XP_BOOT_REGS_BASE + ARMADA_XP_REGS_SIZE:
            return addr - ARMADA_XP_BOOT_REGS_BASE
        if ARMADA_XP_LINUX_REGS_BASE <= addr < ARMADA_XP_LINUX_REGS_BASE + ARMADA_XP_REGS_SIZE:
            return addr - ARMADA_XP_LINUX_REGS_BASE
        if 0 <= addr < ARMADA_XP_REGS_SIZE:
            return addr
        return None

    def read32(self, addr: int) -> int:
        self.mmio_reads += 1
        off = self.normalize_offset(addr)
        if off is None:
            return 0
        if OFF_UART0 <= off < OFF_UART0 + 0x20:
            return self.uart0.read(off - OFF_UART0)
        if OFF_UART1 <= off < OFF_UART1 + 0x20:
            return self.uart1.read(off - OFF_UART1)
        if OFF_UART2 <= off < OFF_UART2 + 0x20:
            return self.uart2.read(off - OFF_UART2)
        if OFF_TWSI0 <= off < OFF_TWSI0 + 0x20:
            return self.twsi0.read(off - OFF_TWSI0)
        if OFF_TWSI1 <= off < OFF_TWSI1 + 0x20:
            return self.twsi1.read(off - OFF_TWSI1)
        if OFF_GPIO0 <= off < OFF_GPIO0 + 0x40:
            sub = off - OFF_GPIO0
            if sub == GPIO_DATA_OUT:
                return self.gpio0_out
            if sub == GPIO_OUT_EN:
                return self.gpio0_oe
            if sub == GPIO_DATA_IN:
                return self.gpio0_in | (self.gpio0_out & ~self.gpio0_oe)
            return 0
        if OFF_GPIO1 <= off < OFF_GPIO1 + 0x40:
            sub = off - OFF_GPIO1
            if sub == GPIO_DATA_OUT:
                return self.gpio1_out
            if sub == GPIO_OUT_EN:
                return self.gpio1_oe
            if sub == GPIO_DATA_IN:
                return self.gpio1_in
            return 0
        if OFF_TIMERS <= off < OFF_TIMERS + 0x40:
            self.timer_ticks = (self.timer_ticks + 1000) & 0xFFFFFFFF
            if off == OFF_TIMERS + 0x14:  # Timer0 current count
                return (self.timer0_val - self.timer_ticks) & 0xFFFFFFFF
            return self.timer_ticks
        if OFF_MVSATA <= off < OFF_MVSATA + 0x4000:
            # SStatus register for virtual attached SATA bays (DET=3 device present, SPD=2 Gen2, IPM=1 active)
            if off == OFF_MVSATA + 0x2300:
                return 0x123 if self.sata_bay_count > 0 else 0x000
            return self.sata_bay_count
        if len(self.unhandled_offsets) < 64:
            self.unhandled_offsets.append(off)
        return 0

    def write32(self, addr: int, val: int) -> None:
        self.mmio_writes += 1
        val &= 0xFFFFFFFF
        off = self.normalize_offset(addr)
        if off is None:
            return
        if OFF_UART0 <= off < OFF_UART0 + 0x20:
            self.uart0.write(off - OFF_UART0, val)
        elif OFF_UART1 <= off < OFF_UART1 + 0x20:
            self.uart1.write(off - OFF_UART1, val)
        elif OFF_UART2 <= off < OFF_UART2 + 0x20:
            self.uart2.write(off - OFF_UART2, val)
        elif OFF_TWSI0 <= off < OFF_TWSI0 + 0x20:
            self.twsi0.write(off - OFF_TWSI0, val)
        elif OFF_TWSI1 <= off < OFF_TWSI1 + 0x20:
            self.twsi1.write(off - OFF_TWSI1, val)
        elif OFF_GPIO0 <= off < OFF_GPIO0 + 0x40:
            sub = off - OFF_GPIO0
            if sub == GPIO_DATA_OUT:
                self.gpio0_out = val
            elif sub == GPIO_OUT_EN:
                self.gpio0_oe = val
        elif OFF_GPIO1 <= off < OFF_GPIO1 + 0x40:
            sub = off - OFF_GPIO1
            if sub == GPIO_DATA_OUT:
                self.gpio1_out = val
            elif sub == GPIO_OUT_EN:
                self.gpio1_oe = val
        elif OFF_TIMERS <= off < OFF_TIMERS + 0x40:
            if off == OFF_TIMERS + 0x10:
                self.timer0_val = val
        else:
            if len(self.unhandled_offsets) < 64:
                self.unhandled_offsets.append(off)

    def uart2_transact(self, cmd: str, *, base: int = ARMADA_XP_LINUX_REGS_BASE) -> bytes:
        """Send an ASCII command via Armada XP `UART2 THR` and read back the live MSP430 reply via `LSR`/`RBR`."""
        for b in cmd.encode("ascii"):
            self.write32(base + OFF_UART2 + UART_RBR_THR, b)
        out = bytearray()
        while self.read32(base + OFF_UART2 + UART_LSR) & LSR_DR:
            out.append(self.read32(base + OFF_UART2 + UART_RBR_THR) & 0xFF)
        return bytes(out)

    def led_panel_snapshot(self) -> dict[str, Any]:
        """Decode current PCA9555 (`TWSI0`/`TWSI1`) + `GPIO 26` state into Drobo 17-LED telemetry."""
        bay_word = self.twsi0.output_word
        blue_word = self.twsi1.output_word
        # Active-low PCA9555 outputs -> invert for lit mask
        blue_lit_mask = (~blue_word) & 0x3FF
        activity_led = bool(self.gpio0_out & (1 << 26))
        power_btn_pressed = not bool(self.gpio1_in & (1 << (40 - 32)))
        return {
            "twsi0_pca9555_raw": f"0x{bay_word:04X}",
            "twsi1_pca9555_raw": f"0x{blue_word:04X}",
            "blue_lit_mask": f"0x{blue_lit_mask:03X}",
            "blue_lit_count": bin(blue_lit_mask).count("1"),
            "activity_led_gpio26": activity_led,
            "power_button_gpio40_pressed": power_btn_pressed,
            "sata_bays_present": self.sata_bay_count,
            "mmio_reads": self.mmio_reads,
            "mmio_writes": self.mmio_writes,
        }


def run_arm32_mmio_smoke(bus: ArmadaXpMmioBus) -> dict[str, Any]:
    """Run a real ARM32 instruction sequence against `ArmadaXpMmioBus` if Unicorn is installed."""
    try:
        from unicorn import UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_ARM, Uc
    except ImportError:
        return {
            "unicorn_available": False,
            "note": "Install `pip install unicorn` to execute live ARM32 code on ArmadaXpMmioBus",
        }

    # Tiny real ARM32 routine: writes 'V' then '\r' to UART2 THR at R0 (0xF1012200), then halts.
    code = struct.pack(
        "<IIII",
        0xE3A01056,  # MOV R1, #'V'
        0xE5801000,  # STR R1, [R0]
        0xE3A0100D,  # MOV R1, #'\r'
        0xE5801000,  # STR R1, [R0]
    )
    code_base = 0x00100000
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(code_base, 0x10000)
    mu.mem_map(ARMADA_XP_LINUX_REGS_BASE, ARMADA_XP_REGS_SIZE)
    mu.mem_write(code_base, code)

    def _on_write(_uc: Any, _access: int, address: int, _size: int, value: int, _ud: Any) -> None:
        bus.write32(address, value)

    def _on_read(_uc: Any, _access: int, address: int, _size: int, _value: int, _ud: Any) -> None:
        bus.read32(address)

    mu.hook_add(UC_HOOK_MEM_WRITE, _on_write, begin=ARMADA_XP_LINUX_REGS_BASE, end=ARMADA_XP_LINUX_REGS_BASE + ARMADA_XP_REGS_SIZE - 1)
    mu.hook_add(UC_HOOK_MEM_READ, _on_read, begin=ARMADA_XP_LINUX_REGS_BASE, end=ARMADA_XP_LINUX_REGS_BASE + ARMADA_XP_REGS_SIZE - 1)
    mu.reg_write(66, ARMADA_XP_LINUX_REGS_BASE + OFF_UART2)  # UC_ARM_REG_R0 = 66
    mu.emu_start(code_base, code_base + len(code))

    out = bytearray()
    while bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_UART2 + UART_LSR) & LSR_DR:
        out.append(bus.read32(ARMADA_XP_LINUX_REGS_BASE + OFF_UART2 + UART_RBR_THR) & 0xFF)
    return {
        "unicorn_available": True,
        "arm32_uart2_msp430_reply": out.rstrip(b"\x00\r\n").decode("ascii", errors="replace"),
    }


QEMU_BOARD_SCAFFOLD_C = r"""/*
 * OpenDroboProject Tier 4 Scaffold: Marvell Armada XP (MV78460) Drobo 5N/5N2/5D Machine
 * Auto-generated by `emulation/tier4_armada_xp.py` (GNU GPL-3.0).
 *
 * Verified Physical Register Map (from stock Drobo 5N 4.2.1 / 5D 4.2.3 UBSW, VXIM, LXKI):
 *   0x00000000 .. 0x3FFFFFFF  DDR3 RAM (1 GiB on 5N/5N2, 512 MiB on 5D)
 *   0xD0000000 / 0xF1000000   Armada XP Internal Register Window (1 MiB)
 *     +0x11000                TWSI0 -> PCA9555 @ 0x21 (5 Bay R/G LEDs + Power LED)
 *     +0x11100                TWSI1 -> PCA9555 @ 0x20 (10 Blue Capacity LEDs)
 *     +0x12000                UART0 (16550A, reg-shift=2, 115200 8N1 Debug Console)
 *     +0x12200                UART2 (16550A, reg-shift=2, 19200 8N1 -> TI MSP430F2252 PMU)
 *     +0x18100 / +0x18140     GPIO0 (GPIO 26 Activity LED) / GPIO1 (GPIO 40 Power Button)
 *     +0x20000 / +0x20300     MPIC Interrupt Controller & Global Timers
 *     +0xA0000                mvSata Integrated SATA Controller
 *
 * Integration target: qemu/hw/arm/drobo_armada_xp.c (register in hw/arm/meson.build).
 */

#include "qemu/osdep.h"
#include "hw/arm/boot.h"
#include "hw/boards.h"
#include "hw/char/serial-mm.h"
#include "hw/misc/unimp.h"
#include "sysemu/sysemu.h"

#define DROBO_AXP_REGS_BASE  0xF1000000U
#define DROBO_AXP_UART0_OFF  0x00012000U
#define DROBO_AXP_UART2_OFF  0x00012200U
#define DROBO_AXP_TWSI0_OFF  0x00011000U
#define DROBO_AXP_TWSI1_OFF  0x00011100U
#define DROBO_AXP_GPIO0_OFF  0x00018100U
#define DROBO_AXP_MPIC_OFF   0x00020000U
#define DROBO_AXP_MVSATA_OFF 0x000A0000U

static void drobo_armada_xp_init(MachineState *machine)
{
    MemoryRegion *sysmem = get_system_memory();
    memory_region_add_subregion(sysmem, 0x00000000, machine->ram);

    /* UART0 (Console) and UART2 (Bridge to external Tier 1 msp430_sim.py chardev!) */
    serial_mm_init(sysmem, DROBO_AXP_REGS_BASE + DROBO_AXP_UART0_OFF, 2, NULL,
                   115200, serial_hd(0), DEVICE_LITTLE_ENDIAN);
    serial_mm_init(sysmem, DROBO_AXP_REGS_BASE + DROBO_AXP_UART2_OFF, 2, NULL,
                   19200, serial_hd(1), DEVICE_LITTLE_ENDIAN);

    /* Unimplemented MMIO trackers for iterative bring-up of TWSI/GPIO/MPIC/mvSata */
    create_unimplemented_device("armada-xp.twsi0",  DROBO_AXP_REGS_BASE + DROBO_AXP_TWSI0_OFF,  0x100);
    create_unimplemented_device("armada-xp.twsi1",  DROBO_AXP_REGS_BASE + DROBO_AXP_TWSI1_OFF,  0x100);
    create_unimplemented_device("armada-xp.gpio",   DROBO_AXP_REGS_BASE + DROBO_AXP_GPIO0_OFF,  0x100);
    create_unimplemented_device("armada-xp.mpic",   DROBO_AXP_REGS_BASE + DROBO_AXP_MPIC_OFF,   0x2000);
    create_unimplemented_device("armada-xp.timers", DROBO_AXP_REGS_BASE + 0x00020300U,          0x100);
    create_unimplemented_device("armada-xp.mvsata", DROBO_AXP_REGS_BASE + DROBO_AXP_MVSATA_OFF, 0x4000);

    /*
     * Verified Drobo 5N 4.2.1 VxWorks 6.8 Kernel (`VXI2`) ELF32 load parameters:
     *   Entry / PT_LOAD[0] (.text): 0x01000000 (size 0x39AC80, sysInit = 0x01000000)
     *   PT_LOAD[1] (.data + .bss) : 0x0139AC80 (memsz 0x2A6EB0)
     *   Pass `-kernel VXI2.bin` (ELF32) or `-kernel LXKI.zImage` (Linux 3.2.96) to QEMU!
     */
    static struct arm_boot_info drobo_axp_binfo;
    drobo_axp_binfo.ram_size = machine->ram_size;
    drobo_axp_binfo.board_id = 0x00000BC0; /* Marvell Armada XP DB-78460 */
    drobo_axp_binfo.loader_start = 0x00000000;
    arm_load_kernel(ARM_CPU(first_cpu), machine, &drobo_axp_binfo);
}

static void drobo_armada_xp_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo 5N / 5N2 / 5D (Marvell Armada XP MV78460 Tier 4 Scaffold)";
    mc->init = drobo_armada_xp_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-axp.ram";
}

DEFINE_MACHINE("drobo-armada-xp", drobo_armada_xp_machine_init)
"""


def extract_boot_kit(tdf_path: Path, out_dir: Path) -> dict[str, Any]:
    """Extract Armada XP boot images (`UBSW`, `VXIM`, `LXKI`, `LXFS`) + QEMU Tier 4 preservation kit."""
    tdf_path = Path(tdf_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw = tdf_path.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    model_name = hdr[0x008:0x028].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip() or "Drobo"
    payload_base = tdf_pack.TDIH_HEADER_SIZE

    extracted: dict[str, dict[str, Any]] = {}
    uimage_info: dict[str, Any] = {}

    for tag, off, sz, _flags, _bt, crc in segs:
        data = raw[payload_base + off : payload_base + off + sz]
        fname = f"{tag}.bin"
        if tag == "LXKI":
            fname = "LXKI.uImage"
            if len(data) >= 64 and struct.unpack(">I", data[:4])[0] == 0x27051956:
                ih_size, ih_load, ih_ep = struct.unpack(">III", data[12:24])
                ih_name = data[32:64].split(b"\x00", 1)[0].decode("ascii", errors="replace")
                uimage_info = {
                    "name": ih_name,
                    "load_addr": f"0x{ih_load:08X}",
                    "entry_point": f"0x{ih_ep:08X}",
                    "payload_bytes": ih_size,
                }
                zimg_path = out_dir / "LXKI.zImage"
                zimg_path.write_bytes(data[64 : 64 + ih_size])
                extracted["LXKI_zImage"] = {"file": zimg_path.name, "size": ih_size}
        elif tag == "LXFS":
            fname = "LXFS.jffs2"
        out_file = out_dir / fname
        out_file.write_bytes(data)
        extracted[tag] = {"file": fname, "size": len(data), "crc32": f"0x{crc:08X}"}

    # Emit QEMU C scaffold, hardware memory map JSON, and probe script
    (out_dir / "drobo_armada_xp_board.c").write_text(QEMU_BOARD_SCAFFOLD_C, encoding="utf-8")
    (out_dir / "armada_xp_memory_map.json").write_text(
        json.dumps(
            {
                "source_tdf": tdf_path.name,
                "model": model_name,
                "uimage": uimage_info,
                "segments": extracted,
                "hardware_map": ARMADA_XP_MEMORY_MAP,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    probe_sh = (
        "#!/usr/bin/env bash\n"
        "set -euo pipefail\n"
        "# OpenDrobo Tier 4 QEMU Preservation Probe\n"
        "# Requires a QEMU build including drobo_armada_xp_board.c (or experiment with -M virt for generic ARMv7 kernels).\n"
        'echo "Extracted boot components from ' + tdf_path.name + ':"\n'
        "ls -lh\n"
        'echo "Next: compile QEMU with drobo_armada_xp_board.c and attach UART2 chardev to emulation/msp430_sim.py!"\n'
    )
    (out_dir / "run_qemu_probe.sh").write_text(probe_sh, encoding="utf-8", newline="\n")

    return {
        "source_tdf": str(tdf_path),
        "model": model_name,
        "out_dir": str(out_dir),
        "segments": extracted,
        "uimage": uimage_info,
        "files_generated": sorted(p.name for p in out_dir.iterdir()),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Tier 4 Armada XP (MV78460) Co-Emulator & QEMU Preservation Kit")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("demo-bridge", help="Demonstrate live Dual-CPU Armada XP UART2 <-> Tier 1 MSP430F2252 PMU + PCA9555 LED MMIO bus")

    p_ext = sub.add_parser("extract-boot-kit", help="Extract UBSW/VXIM/LXKI/LXFS + QEMU C board scaffold from a Drobo .tdf")
    p_ext.add_argument("tdf", type=Path, help="Path to Drobo 5N/5N2/5D .tdf firmware image")
    p_ext.add_argument("--out-dir", type=Path, default=Path("tier4_boot_kit"), help="Output directory")

    args = ap.parse_args(argv)
    if args.cmd == "demo-bridge":
        bus = ArmadaXpMmioBus(auto_boot_immortal_pmu=True, sata_bay_count=5)
        ver = bus.uart2_transact("V\r").rstrip(b"\x00\r\n").decode("ascii", errors="replace")
        st = bus.uart2_transact("S\r").rstrip(b"\x00\r\n").decode("ascii", errors="replace")
        # Light 5 blue LEDs (bits 0..4 low on PCA9555 @ 0x20) + Activity LED GPIO 26
        bus.twsi1.write_register_direct(0x02, 0xE0)
        bus.twsi1.write_register_direct(0x03, 0xFF)
        bus.write32(ARMADA_XP_LINUX_REGS_BASE + OFF_GPIO0 + GPIO_DATA_OUT, 1 << 26)
        snap = bus.led_panel_snapshot()
        uni = run_arm32_mmio_smoke(bus)
        print(json.dumps({"uart2_pmu_V": ver, "uart2_pmu_S": st, "panel": snap, "unicorn": uni}, indent=2))
        return 0

    if args.cmd == "extract-boot-kit":
        rep = extract_boot_kit(args.tdf, args.out_dir)
        print(json.dumps(rep, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
