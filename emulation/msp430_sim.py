"""OpenDrobo Tier 1 Emulator: Pure-Python TI MSP430F2252 CPU & Peripheral Simulator.

Executes real Drobo 5N / 5N2 / 5D PMU machine code (`PMU_Full_v307a.txt` and
OpenDrobo Immortal PMU `App_Immortal_v124` builds) instruction-by-instruction
using zero external dependencies.

Simulated MSP430F2252 architecture & peripherals:
  - Full 16-bit MSP430 core ISA (all 27 instructions, constant generators R2/R3,
    word/byte addressing, V/N/Z/C status flags, interrupts & RETI)
  - 512 B SRAM (`0x0200..0x03FF`), 256 B Info Flash (`0x1000..0x10FF` with intact
    TI factory DCO cal at `0x10F8..0x10FF`), 16 KiB Main Flash (`0xC000..0xFFFF`)
  - Flash Controller Monitor (`FCTL1` `0x0128`, `FCTL2` `0x012A`, `FCTL3` `0x012C`):
    records every flash unlock (`LOCK=0` / `0xA500`), erase, and write attempt!
  - Virtual `USCI_A0` UART2 (`IFG2` `0x0003`, `UCA0RXBUF` `0x0066`, `UCA0TXBUF`
    `0x0067`) for feeding ASCII commands (`V\\r`, `Y\\r`, `S\\r`, etc.) and
    capturing verbatim firmware output!
  - Virtual `ADC10` (`0x01AE..0x01BC`), `WDTCTL` (`0x0120`), `TimerA`/`TimerB`,
    and `P1..P4` GPIO registers (configurable AC-present, battery, power switch).

Primary regression use cases (catching PMU bugs in <0.2s before touching silicon):
  1. Boot from reset vector `0xFFFE` through `Failsafe_v3` `validateAppCRC()`.
  2. Prove `App_Immortal_v124` cold AC plug-in STAYS OFF (`RAM[0x0206] & 1 == 0`)
     even when pre-existing Flash Info C (`0x1040`) was frozen at `0x00`.
  3. Prove `App_Immortal_v124` emits `1.0.0x307C` (or `0x307A` for v122) to UART 'V'.
  4. Prove ZERO `FCTL3` flash unlocks ever occur during runtime / writeInfoC calls!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

try:
    from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt
except ImportError:  # pragma: no cover
    import sys

    _repo = Path(__file__).resolve().parent.parent
    for _d in (Path(__file__).resolve().parent, _repo / "tools" / "msp430-pmu"):
        if str(_d) not in sys.path:
            sys.path.insert(0, str(_d))
    from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt


# MSP430 Status Register (R2 / SR) flag bits
SR_C = 0x0001
SR_Z = 0x0002
SR_N = 0x0004
SR_GIE = 0x0008
SR_CPUOFF = 0x0010
SR_OSCOFF = 0x0020
SR_SCG0 = 0x0040
SR_SCG1 = 0x0080
SR_V = 0x0100

# Key MSP430F2252 peripheral SFR addresses
REG_IE2 = 0x0001
REG_IFG2 = 0x0003
REG_P3IN = 0x0018
REG_P3OUT = 0x0019
REG_P4IN = 0x001C
REG_P4OUT = 0x001D
REG_P1IN = 0x0020
REG_P1OUT = 0x0021
REG_P2IN = 0x0028
REG_P2OUT = 0x0029
REG_UCA0CTL1 = 0x0061
REG_UCA0STAT = 0x0065
REG_UCA0RXBUF = 0x0066
REG_UCA0TXBUF = 0x0067
REG_UCB0CTL0 = 0x0068
REG_UCB0CTL1 = 0x0069
REG_UCB0STAT = 0x006D
REG_UCB0RXBUF = 0x006E
REG_UCB0TXBUF = 0x006F
REG_UCB0I2CSA = 0x011A
REG_WDTCTL = 0x0120
REG_FCTL1 = 0x0128
REG_FCTL2 = 0x012A
REG_FCTL3 = 0x012C
REG_TAR = 0x0170
REG_TBR = 0x0190
REG_ADC10CTL0 = 0x01B0
REG_ADC10CTL1 = 0x01B2
REG_ADC10MEM = 0x01B4

# Default realistic TI factory Info A DCO calibration bytes (0x10F8..0x10FF)
DEFAULT_INFO_A_CAL = bytes.fromhex("748F7C8E698DAE86")


@dataclass
class FlashEvent:
    pc: int
    kind: str  # "fctl3_unlock", "fctl1_erase", "fctl1_write", "flash_write", "flash_erase"
    addr: int
    value: int


# Supported TI MSP430 PMU chip families across ALL 14 TI MSP430-based Drobo models
CHIP_PROFILES: dict[str, dict[str, object]] = {
    "msp430f2252": {
        "name": "MSP430F2252",
        "family": "Family A (16 KiB Flash, 512 B SRAM)",
        "sram_end": 0x0400,
        "flash_start": 0xC000,
        "models": ("5N", "5N2", "5D", "5D3", "Mini"),
    },
    "msp430f2272": {
        "name": "MSP430F2272",
        "family": "Family B (32 KiB Flash, 1 KiB SRAM)",
        "sram_end": 0x0600,
        "flash_start": 0x8000,
        "models": ("5C", "Gen3", "8D", "B810n", "B810i"),
    },
    "msp430f2132": {
        "name": "MSP430F2132",
        "family": "Legacy 8-Bay / Pro (8 KiB Flash 0xE000..0xFFFF, 512 B SRAM)",
        "sram_end": 0x0400,
        "flash_start": 0xE000,
        "models": ("B800fs", "ProFS", "DroboPro", "B800i"),
    },
}

DEFAULT_B800FS_SREC = (
    Path(__file__).resolve().parent.parent
    / "devices"
    / "drobo-b800fs"
    / "pmu"
    / "B800fs_PMU_v1.009.00192.srec"
)
B800FS_MVT_ENTRY_ADDR = 0xE74C
B800FS_MVT_WRITE_INFO_B_ADDR = 0xE876
SIG_F2132_WRITE_INFO_B = bytes.fromhex("4E4C3C4080100012")
PATCH_F2132_WRITE_INFO_B_NOP = bytes.fromhex("4C43A15200003041")  # MOV.B #0, R12; ADD #4, 0(SP); RET


def parse_srec_bytes(raw: bytes | str) -> dict[int, int]:
    """Parse Motorola S-Record (`S1`/`S2`/`S3` + Drobo Info D `S9`) into `{addr: byte}` map."""
    text = raw.decode("ascii", errors="ignore") if isinstance(raw, (bytes, bytearray)) else raw
    mem: dict[int, int] = {}
    for line in text.splitlines():
        line = line.strip()
        if len(line) < 10 or line[0] != "S":
            continue
        rec = line[1]
        if rec in ("1", "2", "3"):
            addr_bytes = {"1": 2, "2": 3, "3": 4}[rec]
            byte_count = int(line[2:4], 16)
            addr = int(line[4 : 4 + addr_bytes * 2], 16)
            data_hex = line[4 + addr_bytes * 2 : 4 + (byte_count - 1) * 2]
            for i in range(0, len(data_hex), 2):
                mem[(addr + i // 2) & 0xFFFF] = int(data_hex[i : i + 2], 16)
        elif rec == "9":
            # Drobo MSP430F2132 encodes Info D header (0x1000..) inside the S9 record!
            byte_count = int(line[2:4], 16)
            if byte_count > 3:
                addr = int(line[4:8], 16)
                data_hex = line[8 : 4 + (byte_count - 1) * 2]
                for i in range(0, len(data_hex), 2):
                    mem[(addr + i // 2) & 0xFFFF] = int(data_hex[i : i + 2], 16)
    return mem


def install_f2132_failsafe_shim(mem: dict[int, int], *, failsafe_ver: int = 2) -> dict[int, int]:
    """Install a minimal Failsafe_v2 trampoline shim (`0xF7D2..0xFFFF`) for executing
    extracted Drobo B800fs / DroboPro `MSP430F2132` App S-Records in Tier 1 simulation.

    The B800fs MVT App (`0xE000..0xF4F7`) expects:
      - `0xF7D2`: Drobo PIC helper returning `(failsafe_ver << 13)` in `R12`
      - `0xFFFE`: Reset vector launching App entry (`Info D[6:8]`, `0xE74C`)
      - `0xFFEC` / `0xFFEE`: USCI_A0 TX (`&0x0204`) and RX (`&0x0206`) RAM-trampoline ISRs
    """
    out = dict(mem)
    entry = (out.get(0x1006, 0x4C) | (out.get(0x1007, 0xE7) << 8)) & 0xFFFE

    def put_words(base: int, words: list[int]) -> None:
        for idx, w in enumerate(words):
            out[base + idx * 2] = w & 0xFF
            out[base + idx * 2 + 1] = (w >> 8) & 0xFF

    # 0xF61A..0xF62A: Exact IAR/Drobo shared epilogue ladder + PIC switch jump
    #   0xF61A: POP R6 (5-reg epilogue for hex formatter 0xEEA6)
    #   0xF61C: POP R9; POP R8; POP R11; POP R10; ADD #4,0(SP); RET (4-reg epilogue for 0xE000)
    #   0xF62A: MOV R14, PC (switch-table indirect branch for state machine 0xE32E)
    put_words(0xF61A, [0x4136, 0x4139, 0x4138, 0x413B, 0x413A, 0x52A1, 0x0000, 0x4130, 0x4E00])

    # 0xF7D2: Failsafe version getter -> MOV #(failsafe_ver << 13), R12; ADD #4, 0(SP); RET
    put_words(0xF7D2, [0x403C, (failsafe_ver & 0x7) << 13, 0x52A1, 0x0000, 0x4130])

    # 0xF800: Reset stub -> MOV #0x0400, SP; CALL #entry; JMP $
    put_words(0xF800, [0x4031, 0x0400, 0x12B0, entry, 0x3FFF])

    # 0xF820: USCI_A0 TX ISR -> save R12..R15, PIC-call *0x0204, restore, RETI
    #   PUSH #0xF830 (return target after ADD #4,0(SP) = 0xF834); MOV &0x0204, PC
    put_words(
        0xF820,
        [
            0x120C, 0x120D, 0x120E, 0x120F,  # 0xF820..0xF826: PUSH R12..R15
            0x1230, 0xF830,                  # 0xF828..0xF82A: PUSH #0xF830 (+4 -> 0xF834)
            0x4210, 0x0204,                  # 0xF82C..0xF82E: MOV &0x0204, PC
            0x4303, 0x4303,                  # 0xF830..0xF832: NOP; NOP
            0x413F, 0x413E, 0x413D, 0x413C,  # 0xF834..0xF83A: POP R15..R12
            0x1300,                          # 0xF83C: RETI
        ],
    )

    # 0xF840: USCI_A0 RX ISR -> save R12..R15, PIC-call *0x0206, wake LPM0 if R12!=0, restore, RETI
    put_words(
        0xF840,
        [
            0x120C, 0x120D, 0x120E, 0x120F,  # 0xF840..0xF846: PUSH R12..R15
            0x1230, 0xF850,                  # 0xF848..0xF84A: PUSH #0xF850 (+4 -> 0xF854)
            0x4210, 0x0206,                  # 0xF84C..0xF84E: MOV &0x0206, PC
            0x4303, 0x4303,                  # 0xF850..0xF852: NOP; NOP
            0x413F, 0x413E, 0x413D, 0x413C,  # 0xF854..0xF85A: POP R15..R12
            0xC0B1, 0x0010, 0x0000,          # 0xF85C..0xF860: BIC #CPUOFF, 0(SP) (wake main loop!)
            0x1300,                          # 0xF862: RETI
        ],
    )

    # Interrupt vectors
    put_words(0xFFEC, [0xF820])  # USCI_A0 TX
    put_words(0xFFEE, [0xF840])  # USCI_A0 RX
    put_words(0xFFFE, [0xF800])  # RESET
    return out


def build_b800fs_immortal_f2132(
    image_mem: dict[int, int],
    *,
    version_build: int = 193,
) -> tuple[dict[int, int], dict[str, object]]:
    """Apply OpenDrobo Layer 1 Immortal PMU patch (`writeInfoB` neutralization) to a
    Drobo B800fs `MSP430F2132` (`1.009.00192` MVT) image in-memory.

    Replaces `writeInfoB` entry at `0xE876` with `MOV.B #0, R12; ADD #4, 0(SP); RET`
    so the PMU NEVER unlocks `FCTL3` or erases/rewrites Flash `Info B` (`0x1080..0x10BF`),
    eliminating the brownout-induced `Info B` corruption (`65535 Failed cycles` /
    `7158278h`) observed live on real B800fs hardware.
    """
    out = dict(image_mem)
    cur = bytes(out.get(B800FS_MVT_WRITE_INFO_B_ADDR + i, 0xFF) for i in range(8))
    if cur not in (SIG_F2132_WRITE_INFO_B, PATCH_F2132_WRITE_INFO_B_NOP):
        raise ValueError(
            f"Unexpected bytes at B800fs writeInfoB 0x{B800FS_MVT_WRITE_INFO_B_ADDR:04X}: {cur.hex()}"
        )
    for i, b in enumerate(PATCH_F2132_WRITE_INFO_B_NOP):
        out[B800FS_MVT_WRITE_INFO_B_ADDR + i] = b

    # Bump build number in Info D (`0x1002` + redundant copy at `0x100C`)
    out[0x1002] = version_build & 0xFF
    out[0x1003] = (version_build >> 8) & 0xFF
    if 0x100C in out and 0x100D in out:
        out[0x100C] = version_build & 0xFF
        out[0x100D] = (version_build >> 8) & 0xFF

    meta = {
        "chip": "MSP430F2132",
        "write_info_b_addr": f"0x{B800FS_MVT_WRITE_INFO_B_ADDR:04X}",
        "patch_bytes": PATCH_F2132_WRITE_INFO_B_NOP.hex().upper(),
        "version": f"1.009.{version_build:05d}",
        "build": version_build,
    }
    return out, meta


class Msp430F2252Sim:
    """Cycle-light instruction-accurate TI MSP430F2252 / MSP430F2272 simulator."""

    def __init__(self, image_mem: dict[int, int] | None = None, *, chip: str = "auto") -> None:
        chip_key = chip.lower()
        if chip_key == "auto":
            has_low_flash = bool(image_mem and any(0x8000 <= a < 0xC000 for a in image_mem))
            chip_key = "msp430f2272" if has_low_flash else "msp430f2252"
        if chip_key not in CHIP_PROFILES:
            raise ValueError(f"Unsupported MSP430 chip profile: {chip!r}")
        self.chip = chip_key
        self.chip_profile = CHIP_PROFILES[chip_key]
        self.sram_end = int(self.chip_profile["sram_end"])
        self.flash_start = int(self.chip_profile["flash_start"])

        self.mem = bytearray(b"\xFF" * 0x10000)
        # Clear SFR & SRAM regions (0x0000..0x03FF for F2252, 0x0000..0x05FF for F2272)
        for a in range(0x0000, self.sram_end):
            self.mem[a] = 0x00
        # Populate Info A DCO calibration defaults
        for i, b in enumerate(DEFAULT_INFO_A_CAL):
            self.mem[0x10F8 + i] = b
        # Load flash image
        if image_mem:
            for addr, val in image_mem.items():
                if 0 <= addr <= 0xFFFF:
                    self.mem[addr] = val & 0xFF

        self.r = [0] * 16  # R0=PC, R1=SP, R2=SR, R3=CG2, R4..R15 general
        self.steps = 0
        self.halted = False

        # Peripheral state
        self.uart_rx: deque[int] = deque()
        self.uart_tx = bytearray()
        self.ucb0_ifg = 0  # bit 2 = UCB0RXIFG, bit 3 = UCB0TXIFG (virtual LM95234 I2C)
        self.ucb0_stop_pending = False
        self.fctl1 = 0x9600
        self.fctl2 = 0x9642
        self.fctl3 = 0x9610  # LOCK=1 (bit 4)
        self.flash_events: list[FlashEvent] = []
        self.adc_value = 0x0280  # ~nominal mid-scale ADC10 sample
        self.adc_provider: Callable[[int], int] | None = None
        self.p1_in = 0x00
        self.p2_in = 0x00
        self.p3_in = 0x01  # VRM_PG high by default if queried
        self.p4_in = 0x00
        self.timer_a = 0
        self.timer_b = 0

        self.reset()

    def reset(self) -> None:
        """Load PC from reset vector 0xFFFE and clear CPU registers."""
        self.r = [0] * 16
        self.r[0] = self.read_word(0xFFFE)
        self.r[1] = self.sram_end
        self.r[2] = 0x0000
        self.halted = False

    def load_info_b(self, data: bytes) -> None:
        """Pre-populate Info Segment B (`0x1080..0x10BF`) for MSP430F2132 B800fs/DroboPro tests."""
        for i, b in enumerate(data[:0x40]):
            self.mem[0x1080 + i] = b

    def load_info_c(self, data: bytes) -> None:
        """Pre-populate Info Segment C (`0x1040..0x107F`) to test frozen pre-update flash."""
        for i, b in enumerate(data[:0x40]):
            self.mem[0x1040 + i] = b

    def feed_uart(self, data: bytes | str) -> None:
        """Enqueue bytes into virtual USCI_A0 RX FIFO (as if sent by Armada XP/MV78200 UART)."""
        raw = data.encode("ascii") if isinstance(data, str) else data
        for b in raw:
            self.uart_rx.append(b & 0xFF)
        self.halted = False

    def drain_uart_tx(self) -> bytes:
        out = bytes(self.uart_tx)
        self.uart_tx.clear()
        return out

    # --- Memory & peripheral read/write ---

    def read_byte(self, addr: int) -> int:
        addr &= 0xFFFF
        if addr == REG_IFG2:
            ifg = 0x02  # UCA0TXIFG always ready
            if self.uart_rx:
                ifg |= 0x01  # UCA0RXIFG
            ifg |= self.ucb0_ifg & 0x0C
            return ifg
        if addr == REG_UCA0STAT:
            return 0x00
        if addr == REG_UCA0RXBUF:
            return self.uart_rx.popleft() if self.uart_rx else 0x00
        if addr == REG_UCB0STAT:
            return 0x00
        if addr == REG_UCB0RXBUF:
            if self.ucb0_stop_pending:
                self.ucb0_ifg &= ~0x04
                self.ucb0_stop_pending = False
            return 27  # 27 C realistic virtual LM95234 thermal sensor byte
        if addr == REG_P1IN:
            return self.p1_in & 0xFF
        if addr == REG_P2IN:
            return self.p2_in & 0xFF
        if addr == REG_P3IN:
            return self.p3_in & 0xFF
        if addr == REG_P4IN:
            return self.p4_in & 0xFF
        if addr in (REG_FCTL1, REG_FCTL1 + 1):
            return (self.fctl1 >> (8 * (addr - REG_FCTL1))) & 0xFF
        if addr in (REG_FCTL2, REG_FCTL2 + 1):
            return (self.fctl2 >> (8 * (addr - REG_FCTL2))) & 0xFF
        if addr in (REG_FCTL3, REG_FCTL3 + 1):
            return (self.fctl3 >> (8 * (addr - REG_FCTL3))) & 0xFF
        if addr in (REG_ADC10CTL0, REG_ADC10CTL0 + 1):
            # Present ADC10IFG=1 (bit 2), conversion complete
            val = (self.mem[REG_ADC10CTL0] | (self.mem[REG_ADC10CTL0 + 1] << 8)) | 0x0004
            return (val >> (8 * (addr - REG_ADC10CTL0))) & 0xFF
        if addr in (REG_ADC10CTL1, REG_ADC10CTL1 + 1):
            # Clear ADC10BUSY (bit 0)
            val = (self.mem[REG_ADC10CTL1] | (self.mem[REG_ADC10CTL1 + 1] << 8)) & ~0x0001
            return (val >> (8 * (addr - REG_ADC10CTL1))) & 0xFF
        if addr in (REG_ADC10MEM, REG_ADC10MEM + 1):
            ch = (self.mem[REG_ADC10CTL1 + 1] >> 4) & 0x0F
            val = self.adc_provider(ch) if self.adc_provider else self.adc_value
            return (val >> (8 * (addr - REG_ADC10MEM))) & 0xFF
        if addr in (REG_TAR, REG_TAR + 1):
            return (self.timer_a >> (8 * (addr - REG_TAR))) & 0xFF
        if addr in (REG_TBR, REG_TBR + 1):
            return (self.timer_b >> (8 * (addr - REG_TBR))) & 0xFF
        return self.mem[addr]

    def read_word(self, addr: int) -> int:
        addr &= 0xFFFE
        lo = self.read_byte(addr)
        hi = self.read_byte((addr + 1) & 0xFFFF)
        return lo | (hi << 8)

    def write_byte(self, addr: int, val: int) -> None:
        addr &= 0xFFFF
        val &= 0xFF
        if addr == REG_UCA0TXBUF:
            self.uart_tx.append(val)
            self.mem[addr] = val
            return
        if addr == REG_UCB0CTL1:
            # Hardware USCI_B0 I2C Master START/STOP transitions (LM95234 bus)
            if val & 0x01:  # UCSWRST
                self.ucb0_ifg = 0
                self.ucb0_stop_pending = False
            else:
                if val & 0x02:  # UCTXSTT (START / Repeated-START)
                    self.ucb0_stop_pending = False
                    self.ucb0_ifg = 0x08 if (val & 0x10) else 0x04
                if val & 0x04:  # UCTXSTP (STOP)
                    if val & 0x10:  # TX mode stop completes immediately
                        self.ucb0_ifg = 0
                    else:  # RX mode: one final byte read completes the transfer
                        self.ucb0_stop_pending = True
            self.mem[addr] = val & ~0x06
            return
        if addr == REG_UCB0TXBUF:
            self.mem[addr] = val
            if self.mem[REG_UCB0CTL1] & 0x10:
                self.ucb0_ifg = 0x08
            return
        if addr == REG_IFG2:
            self.mem[addr] = val
            if val == 0:
                self.ucb0_ifg &= ~0x0C
            return
        # Flash region write (Info Flash 0x1000..0x10FF or Main Flash flash_start..0xFFFF)
        if (0x1000 <= addr <= 0x10FF) or (self.flash_start <= addr <= 0xFFFF):
            if not (self.fctl3 & 0x0010):  # LOCK == 0 -> flash unlocked!
                if self.fctl1 & 0x0002:  # ERASE bit
                    seg_base = addr & 0xFFC0 if addr < 0x1100 else addr & 0xFE00
                    seg_len = 0x40 if addr < 0x1100 else 0x200
                    for a in range(seg_base, seg_base + seg_len):
                        self.mem[a] = 0xFF
                    self.flash_events.append(FlashEvent(self.r[0], "flash_erase", seg_base, seg_len))
                elif self.fctl1 & 0x0040:  # WRT bit
                    self.mem[addr] &= val
                    self.flash_events.append(FlashEvent(self.r[0], "flash_write", addr, val))
            return
        self.mem[addr] = val

    def write_word(self, addr: int, val: int) -> None:
        addr &= 0xFFFE
        val &= 0xFFFF
        if addr == REG_FCTL1:
            if (val & 0xFF00) == 0xA500:
                self.fctl1 = 0x9600 | (val & 0x00FF)
                if val & 0x0002:
                    self.flash_events.append(FlashEvent(self.r[0], "fctl1_erase", addr, val))
                elif val & 0x0040:
                    self.flash_events.append(FlashEvent(self.r[0], "fctl1_write", addr, val))
            return
        if addr == REG_FCTL2:
            if (val & 0xFF00) == 0xA500:
                self.fctl2 = 0x9600 | (val & 0x00FF)
            return
        if addr == REG_FCTL3:
            if (val & 0xFF00) == 0xA500:
                # Bit 4 is LOCK; bit 6 is LOCKA (toggles on write-1)
                old_locka = self.fctl3 & 0x0040
                new_locka = old_locka ^ (val & 0x0040)
                self.fctl3 = 0x9600 | (val & 0x00BF) | new_locka
                if not (val & 0x0010):
                    self.flash_events.append(FlashEvent(self.r[0], "fctl3_unlock", addr, val))
            return
        if addr == REG_WDTCTL:
            self.mem[addr] = val & 0xFF
            self.mem[addr + 1] = (val >> 8) & 0xFF
            return
        if (0x1000 <= addr <= 0x10FF) or (self.flash_start <= addr <= 0xFFFF):
            if not (self.fctl3 & 0x0010):
                if self.fctl1 & 0x0002:
                    seg_base = addr & 0xFFC0 if addr < 0x1100 else addr & 0xFE00
                    seg_len = 0x40 if addr < 0x1100 else 0x200
                    for a in range(seg_base, seg_base + seg_len):
                        self.mem[a] = 0xFF
                    self.flash_events.append(FlashEvent(self.r[0], "flash_erase", seg_base, seg_len))
                elif self.fctl1 & 0x0040:
                    self.mem[addr] &= val & 0xFF
                    self.mem[addr + 1] &= (val >> 8) & 0xFF
                    self.flash_events.append(FlashEvent(self.r[0], "flash_write", addr, val))
            return
        self.write_byte(addr, val & 0xFF)
        self.write_byte((addr + 1) & 0xFFFF, (val >> 8) & 0xFF)

    # --- Operand decode helpers ---

    def _fetch_word(self) -> int:
        w = self.read_word(self.r[0])
        self.r[0] = (self.r[0] + 2) & 0xFFFF
        return w

    def _read_src(self, reg: int, as_mode: int, byte_op: bool) -> int:
        # Constant generators R2 (SR) & R3 (CG2)
        if reg == 3:
            if as_mode == 0:
                return 0
            if as_mode == 1:
                return 1
            if as_mode == 2:
                return 2
            return 0xFF if byte_op else 0xFFFF
        if reg == 2:
            if as_mode == 0:
                return self.r[2] & (0xFF if byte_op else 0xFFFF)
            if as_mode == 1:
                addr = self._fetch_word()
                return self.read_byte(addr) if byte_op else self.read_word(addr)
            if as_mode == 2:
                return 4
            return 8

        if as_mode == 0:  # Register direct
            return self.r[reg] & (0xFF if byte_op else 0xFFFF)
        if as_mode == 1:  # Indexed X(Rn)
            offset = self._fetch_word()
            addr = (self.r[reg] + offset) & 0xFFFF
            return self.read_byte(addr) if byte_op else self.read_word(addr)
        if as_mode == 2:  # Indirect @Rn
            addr = self.r[reg] & 0xFFFF
            return self.read_byte(addr) if byte_op else self.read_word(addr)
        # as_mode == 3: Indirect autoincrement @Rn+ (or #imm when reg == 0)
        if reg == 0:
            w = self._fetch_word()
            return w & 0xFF if byte_op else w
        addr = self.r[reg] & 0xFFFF
        inc = 1 if (byte_op and reg != 1) else 2
        self.r[reg] = (self.r[reg] + inc) & 0xFFFF
        return self.read_byte(addr) if byte_op else self.read_word(addr)

    def _resolve_dst(self, reg: int, ad_mode: int, byte_op: bool) -> tuple[bool, int, int]:
        """Returns (is_reg, target_reg_or_addr, current_val)."""
        if ad_mode == 0:
            val = self.r[reg] & (0xFF if byte_op else 0xFFFF)
            return True, reg, val
        offset = self._fetch_word()
        if reg == 2:
            addr = offset & 0xFFFF  # Absolute &ADDR
        else:
            addr = (self.r[reg] + offset) & 0xFFFF
        val = self.read_byte(addr) if byte_op else self.read_word(addr)
        return False, addr, val

    def _write_dst(self, is_reg: bool, target: int, val: int, byte_op: bool) -> None:
        if is_reg:
            if target == 3:
                return
            self.r[target] = (val & 0xFF) if byte_op else (val & 0xFFFF)
            if target == 0:
                self.r[0] &= 0xFFFE
        else:
            if byte_op:
                self.write_byte(target, val & 0xFF)
            else:
                self.write_word(target, val & 0xFFFF)

    def _set_flags(self, *, c: int | None = None, z: int | None = None, n: int | None = None, v: int | None = None) -> None:
        sr = self.r[2]
        if c is not None:
            sr = (sr | SR_C) if c else (sr & ~SR_C)
        if z is not None:
            sr = (sr | SR_Z) if z else (sr & ~SR_Z)
        if n is not None:
            sr = (sr | SR_N) if n else (sr & ~SR_N)
        if v is not None:
            sr = (sr | SR_V) if v else (sr & ~SR_V)
        self.r[2] = sr & 0xFFFF

    def _bcd_add(self, a: int, b: int, carry: int, byte_op: bool) -> tuple[int, int]:
        digits = 2 if byte_op else 4
        res = 0
        c = carry
        for i in range(digits):
            s = ((a >> (4 * i)) & 0xF) + ((b >> (4 * i)) & 0xF) + c
            if s >= 10:
                s -= 10
                c = 1
            else:
                c = 0
            res |= (s & 0xF) << (4 * i)
        return res, c

    # --- Single instruction execution ---

    def _maybe_take_interrupt(self) -> bool:
        """Deliver pending USCI_A0 RX (0xFFEE) or USCI_A0/B0 TX/RX (0xFFEC) interrupt when GIE is set."""
        if not (self.r[2] & SR_GIE):
            return False
        vec_addr = 0
        if (self.mem[REG_IE2] & 0x01) and self.uart_rx:
            vec_addr = 0xFFEE
        elif (self.mem[REG_IE2] & 0x02) or (self.mem[REG_IE2] & self.ucb0_ifg & 0x0C):
            vec_addr = 0xFFEC
        if vec_addr:
            vec = self.read_word(vec_addr)
            if vec not in (0x0000, 0xFFFF):
                self.r[1] = (self.r[1] - 2) & 0xFFFF
                self.write_word(self.r[1], self.r[0])
                self.r[1] = (self.r[1] - 2) & 0xFFFF
                self.write_word(self.r[1], self.r[2])
                self.r[2] &= ~(SR_GIE | SR_CPUOFF | SR_OSCOFF | SR_SCG0 | SR_SCG1)
                self.r[0] = vec & 0xFFFE
                self.halted = False
                return True
        return False

    def step(self) -> int:
        """Execute one MSP430 instruction and return the PC before execution."""
        self._maybe_take_interrupt()
        pc = self.r[0]
        if self.r[2] & SR_CPUOFF:
            self.halted = True
            return pc

        insn = self._fetch_word()
        self.steps += 1
        self.timer_a = (self.timer_a + 4) & 0xFFFF
        self.timer_b = (self.timer_b + 4) & 0xFFFF

        top4 = (insn >> 12) & 0xF

        # Format II: Single-operand (0x1000..0x13FF)
        if top4 == 1:
            op = (insn >> 7) & 0x7
            bw = bool((insn >> 6) & 1)
            as_m = (insn >> 4) & 0x3
            reg = insn & 0xF
            mask = 0xFF if bw else 0xFFFF
            sign_bit = 0x80 if bw else 0x8000

            if op == 6:  # RETI
                self.r[2] = self.read_word(self.r[1])
                self.r[1] = (self.r[1] + 2) & 0xFFFF
                self.r[0] = self.read_word(self.r[1]) & 0xFFFE
                self.r[1] = (self.r[1] + 2) & 0xFFFF
                return pc

            if op == 4:  # PUSH
                val = self._read_src(reg, as_m, bw)
                self.r[1] = (self.r[1] - 2) & 0xFFFF
                self.write_word(self.r[1], val & mask)
                return pc

            if op == 5:  # CALL
                target_pc = self._read_src(reg, as_m, False)
                self.r[1] = (self.r[1] - 2) & 0xFFFF
                self.write_word(self.r[1], self.r[0])
                self.r[0] = target_pc & 0xFFFE
                return pc

            # Read-modify-write single-operand (RRC=0, SWPB=1, RRA=2, SXT=3)
            if as_m == 0:
                is_reg, tgt, val = True, reg, self.r[reg] & mask
            elif as_m == 1:
                off = self._fetch_word()
                addr = off if reg == 2 else (self.r[reg] + off) & 0xFFFF
                is_reg, tgt = False, addr
                val = self.read_byte(addr) if bw else self.read_word(addr)
            elif as_m == 2:
                addr = self.r[reg] & 0xFFFF
                is_reg, tgt = False, addr
                val = self.read_byte(addr) if bw else self.read_word(addr)
            else:
                addr = self.r[reg] & 0xFFFF
                inc = 1 if (bw and reg != 1) else 2
                self.r[reg] = (self.r[reg] + inc) & 0xFFFF
                is_reg, tgt = False, addr
                val = self.read_byte(addr) if bw else self.read_word(addr)

            if op == 0:  # RRC
                old_c = 1 if (self.r[2] & SR_C) else 0
                new_c = val & 1
                res = ((val >> 1) | (old_c * sign_bit)) & mask
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=new_c, z=(res == 0), n=bool(res & sign_bit), v=0)
            elif op == 1:  # SWPB
                res = ((val & 0xFF) << 8) | ((val >> 8) & 0xFF)
                self._write_dst(is_reg, tgt, res, False)
            elif op == 2:  # RRA
                new_c = val & 1
                res = ((val >> 1) | (val & sign_bit)) & mask
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=new_c, z=(res == 0), n=bool(res & sign_bit), v=0)
            elif op == 3:  # SXT
                res = (val | 0xFF00) if (val & 0x80) else (val & 0x00FF)
                self._write_dst(is_reg, tgt, res, False)
                self._set_flags(c=(res != 0), z=(res == 0), n=bool(res & 0x8000), v=0)
            return pc

        # Format III: Conditional Jumps (0x2000..0x3FFF)
        if top4 in (2, 3):
            cond = (insn >> 10) & 0x7
            off10 = insn & 0x3FF
            if off10 & 0x200:
                off10 -= 0x400
            sr = self.r[2]
            c = bool(sr & SR_C)
            z = bool(sr & SR_Z)
            n = bool(sr & SR_N)
            v = bool(sr & SR_V)
            take = (
                (cond == 0 and not z)
                or (cond == 1 and z)
                or (cond == 2 and not c)
                or (cond == 3 and c)
                or (cond == 4 and n)
                or (cond == 5 and (n == v))
                or (cond == 6 and (n != v))
                or (cond == 7)
            )
            if take:
                self.r[0] = (self.r[0] + off10 * 2) & 0xFFFE
            return pc

        # Format I: Two-operand instructions (0x4000..0xFFFF)
        if top4 >= 4:
            src_reg = (insn >> 8) & 0xF
            ad = (insn >> 7) & 1
            bw = bool((insn >> 6) & 1)
            as_m = (insn >> 4) & 0x3
            dst_reg = insn & 0xF
            mask = 0xFF if bw else 0xFFFF
            sign_bit = 0x80 if bw else 0x8000

            src = self._read_src(src_reg, as_m, bw)
            is_reg, tgt, dst = self._resolve_dst(dst_reg, ad, bw)
            # On MSP430 hardware (SLAU144J), direct PC (R0, As=00) as source in an
            # instruction with a destination extension word (Ad=1) reads PC after
            # all instruction words have been fetched (e.g. `ADD PC, 0(SP)`).
            if src_reg == 0 and as_m == 0 and ad == 1:
                src = self.r[0] & (0xFF if bw else 0xFFFF)

            if top4 == 4:  # MOV
                self._write_dst(is_reg, tgt, src, bw)
            elif top4 == 5:  # ADD
                full = dst + src
                res = full & mask
                v = bool((~(dst ^ src) & (dst ^ res)) & sign_bit)
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=(full > mask), z=(res == 0), n=bool(res & sign_bit), v=v)
            elif top4 == 6:  # ADDC
                carry = 1 if (self.r[2] & SR_C) else 0
                full = dst + src + carry
                res = full & mask
                v = bool((~(dst ^ src) & (dst ^ res)) & sign_bit)
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=(full > mask), z=(res == 0), n=bool(res & sign_bit), v=v)
            elif top4 == 7:  # SUBC (dst + ~src + C)
                carry = 1 if (self.r[2] & SR_C) else 0
                inv_src = (~src) & mask
                full = dst + inv_src + carry
                res = full & mask
                v = bool(((dst ^ src) & (dst ^ res)) & sign_bit)
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=(full > mask), z=(res == 0), n=bool(res & sign_bit), v=v)
            elif top4 == 8:  # SUB (dst + ~src + 1)
                inv_src = (~src) & mask
                full = dst + inv_src + 1
                res = full & mask
                v = bool(((dst ^ src) & (dst ^ res)) & sign_bit)
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=(full > mask), z=(res == 0), n=bool(res & sign_bit), v=v)
            elif top4 == 9:  # CMP (dst - src, flags only)
                inv_src = (~src) & mask
                full = dst + inv_src + 1
                res = full & mask
                v = bool(((dst ^ src) & (dst ^ res)) & sign_bit)
                self._set_flags(c=(full > mask), z=(res == 0), n=bool(res & sign_bit), v=v)
            elif top4 == 10:  # DADD
                carry = 1 if (self.r[2] & SR_C) else 0
                res, c_out = self._bcd_add(dst, src, carry, bw)
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=c_out, z=(res == 0), n=bool(res & sign_bit), v=0)
            elif top4 == 11:  # BIT (dst & src, flags only)
                res = (dst & src) & mask
                self._set_flags(c=(res != 0), z=(res == 0), n=bool(res & sign_bit), v=0)
            elif top4 == 12:  # BIC
                res = (dst & ~src) & mask
                self._write_dst(is_reg, tgt, res, bw)
            elif top4 == 13:  # BIS
                res = (dst | src) & mask
                self._write_dst(is_reg, tgt, res, bw)
            elif top4 == 14:  # XOR
                res = (dst ^ src) & mask
                v = bool((dst & src) & sign_bit)
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=(res != 0), z=(res == 0), n=bool(res & sign_bit), v=v)
            elif top4 == 15:  # AND
                res = (dst & src) & mask
                self._write_dst(is_reg, tgt, res, bw)
                self._set_flags(c=(res != 0), z=(res == 0), n=bool(res & sign_bit), v=0)
            return pc

        raise RuntimeError(f"Invalid MSP430 opcode 0x{insn:04X} at PC=0x{pc:04X}")

    def run_until(
        self,
        *,
        max_steps: int = 200_000,
        stop_pcs: set[int] | None = None,
        stop_fn: Callable[["Msp430F2252Sim"], bool] | None = None,
    ) -> int:
        """Step the CPU until a stop condition or max_steps is reached."""
        executed = 0
        while executed < max_steps:
            if stop_pcs and self.r[0] in stop_pcs:
                break
            if stop_fn and stop_fn(self):
                break
            self.step()
            executed += 1
            if self.halted:
                break
        return executed

    def query_uart(self, cmd: str, *, max_steps: int = 30_000, eol: str = "\r") -> bytes:
        """Send an ASCII command (e.g. 'V\\r', 'S\\r') over virtual USCI_A0 and return raw TX bytes."""
        self.drain_uart_tx()
        if eol and not cmd.endswith(eol):
            cmd = cmd + eol
        self.feed_uart(cmd)
        self.run_until(
            max_steps=max_steps,
            stop_fn=lambda m: ((b"\x00" in m.uart_tx or b"\n" in m.uart_tx) and not (m.mem[REG_IE2] & 0x02)),
        )
        return self.drain_uart_tx()

    def call_drobo_pic(self, func_addr: int, r12: int = 0, r13: int = 0, r14: int = 0, r15: int = 0, max_steps: int = 50_000) -> int:
        """Invoke a Drobo PIC-convention function (`ADD #4, 0(SP); RET` adds 4 to pushed return PC)."""
        sentinel = 0xE7FA  # Safe dummy return target: caller_pc + 4 == sentinel + 4
        self.r[1] = 0x03F0
        self.r[12] = r12 & 0xFFFF
        self.r[13] = r13 & 0xFFFF
        self.r[14] = r14 & 0xFFFF
        self.r[15] = r15 & 0xFFFF
        self.r[1] = (self.r[1] - 2) & 0xFFFF
        self.write_word(self.r[1], sentinel)
        self.r[0] = func_addr & 0xFFFE
        self.r[2] &= ~(SR_CPUOFF | SR_GIE)
        self.halted = False
        self.run_until(max_steps=max_steps, stop_pcs={sentinel, (sentinel + 4) & 0xFFFF})
        return self.r[12]


def run_regression_suite(image_mem: dict[int, int], *, expect_version: int, expect_stay_off: bool, expect_zero_flash_unlocks: bool) -> dict[str, object]:
    """Run automated boot, CRC, cold-boot power-on, live UART 'V'/'S', and writeInfoC verification."""
    # 1. Boot from reset vector 0xFFFE -> verify Failsafe_v3 validateAppCRC jumps to App entry 0xE5F0!
    sim = Msp430F2252Sim(image_mem)
    # Pre-seed Info C with frozen pre-update "was running" byte 0 = 0x00 + valid BE magic 0xD3, 0x6C
    frozen_info_c = bytearray(64)
    frozen_info_c[0] = 0x00  # bit 7 == 0 -> stock firmware auto-boots on cold AC!
    frozen_info_c[62] = 0xD3
    frozen_info_c[63] = 0x6C
    sim.load_info_c(bytes(frozen_info_c))

    boot_steps = sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
    reached_app_entry = sim.r[0] == 0xE5F0

    # 2. Continue running from App entry 0xE5F0 past cold-boot power-on check (0xD9D8..0xD9E4)
    app_steps = sim.run_until(max_steps=100_000, stop_pcs={0xD9E4, 0xC1D0})
    power_state_word = sim.read_word(0x0206)
    stayed_off = (power_state_word & 0x0001) == 0

    # 3. Continue until GIE is enabled and query live UART 'V' & 'S' through real RX/TX ISRs!
    uart_v_live = ""
    uart_s_live = ""
    if reached_app_entry:
        sim.run_until(max_steps=60_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE))
        if sim.r[2] & SR_GIE:
            uart_v_live = sim.query_uart("V").rstrip(b"\x00\r\n").decode("ascii", errors="replace")
            uart_s_live = sim.query_uart("S").rstrip(b"\x00\r\n").decode("ascii", errors="replace")

    # 4. Call App writeInfoC (0xDD78) directly with RAM buffer (0x02D2) -> check FCTL3 events!
    sim.flash_events.clear()
    write_rc = sim.call_drobo_pic(0xDD78, r12=0x02D2, max_steps=10_000)
    fctl3_unlocks = [e for e in sim.flash_events if e.kind == "fctl3_unlock"]

    # 5. Verify header version (0x1000), UART 'V' immediate (0xC7C2), and live UART 'V' output
    hdr_ver = sim.read_word(0x1000)
    uart_v_ver = sim.read_word(0xC7C2)
    expected_v_str = f"1.0.0x30{expect_version:02X}"

    passed = (
        reached_app_entry
        and (stayed_off == expect_stay_off)
        and (hdr_ver == expect_version)
        and (uart_v_ver == expect_version)
        and (uart_v_live == expected_v_str)
        and (not expect_zero_flash_unlocks or len(fctl3_unlocks) == 0)
    )
    return {
        "passed": passed,
        "reached_app_entry": reached_app_entry,
        "boot_steps": boot_steps,
        "app_steps": app_steps,
        "power_state_0206": f"0x{power_state_word:04X}",
        "stayed_off_on_cold_ac": stayed_off,
        "write_info_c_rc": write_rc,
        "fctl3_unlock_count": len(fctl3_unlocks),
        "hdr_version": hdr_ver,
        "uart_v_version": uart_v_ver,
        "uart_v_live": uart_v_live,
        "uart_s_live": uart_s_live,
    }


def run_f2132_regression_suite(
    image_mem: dict[int, int],
    *,
    expect_build: int,
    expect_zero_flash_unlocks: bool,
    failsafe_ver: int = 2,
) -> dict[str, object]:
    """Run automated boot, live UART `'V'/'Y'/'D'/'C'/'S'`, and `writeInfoB` (`0xE876`)
    regression verification on Drobo B800fs / DroboPro `MSP430F2132` firmware!"""
    shimmed = install_f2132_failsafe_shim(image_mem, failsafe_ver=failsafe_ver)
    sim = Msp430F2252Sim(shimmed, chip="msp430f2132")

    # Seed realistic Info B with valid 0xD36C magic (plus simulated 0xFFFF failed-cycle corruption!)
    info_b = bytearray(b"\x00" * 64)
    info_b[0x1C] = 0xFF  # simulate corrupted failed-cycles counter (0xFFFF)
    info_b[0x1D] = 0xFF
    info_b[0x3C] = 0x6C  # 0xD36C LE @ 0x10BC
    info_b[0x3D] = 0xD3
    sim.load_info_b(bytes(info_b))

    # 1. Boot from reset vector 0xFFFE -> 0xE74C until GIE enabled and main loop idles in LPM0
    boot_steps = sim.run_until(max_steps=400_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE) and m.halted)
    reached_idle = bool(sim.r[2] & SR_GIE)

    def _q(cmd: str, max_s: int = 120_000) -> str:
        raw = sim.query_uart(cmd, max_steps=max_s, eol="\r")
        sim.run_until(max_steps=5_000, stop_fn=lambda m: m.halted)
        return raw.strip().decode("ascii", errors="replace")

    # 2. Query live UART 'V' (version), 'Y' (state/counters), 'D' (10-sensor thermal + fan)
    uart_v = _q("V")
    uart_y = _q("Y")
    uart_d = _q("D")

    # 3. Send live UART 'C' (Clear Info B counters -> calls writeInfoB @ 0xE876!) and record FCTL3 unlocks
    sim.flash_events.clear()
    uart_c = _q("C")
    c_cmd_unlocks = [e for e in sim.flash_events if e.kind == "fctl3_unlock"]
    c_cmd_erases = [e for e in sim.flash_events if e.kind == "flash_erase"]
    c_cmd_writes = [e for e in sim.flash_events if e.kind == "flash_write"]

    # 4. Send live UART 'S' (Shutdown ack)
    uart_s = _q("S")

    # 5. Direct PIC call to writeInfoB (0xE876)
    sim.flash_events.clear()
    write_rc = sim.call_drobo_pic(B800FS_MVT_WRITE_INFO_B_ADDR, r12=0x01, r13=0x02, max_steps=20_000)
    direct_unlocks = [e for e in sim.flash_events if e.kind == "fctl3_unlock"]

    expected_v_word = ((failsafe_ver & 0x7) << 13) | (expect_build & 0x1FFF)
    expected_v_str = f"1,9,{expected_v_word:X}"
    unlock_ok = (
        (len(c_cmd_unlocks) == 0 and len(direct_unlocks) == 0)
        if expect_zero_flash_unlocks
        else (len(c_cmd_unlocks) > 0 and len(direct_unlocks) > 0)
    )

    passed = (
        reached_idle
        and uart_v == expected_v_str
        and len(uart_y.split(",")) == 13
        and len(uart_d.split(",")) == 14
        and uart_c == "c"
        and uart_s == "s"
        and write_rc == 0
        and unlock_ok
    )
    return {
        "chip": "MSP430F2132",
        "passed": passed,
        "reached_idle": reached_idle,
        "boot_steps": boot_steps,
        "uart_v_live": uart_v,
        "uart_v_expected": expected_v_str,
        "uart_y_live": uart_y,
        "uart_d_live": uart_d,
        "uart_c_live": uart_c,
        "uart_s_live": uart_s,
        "c_cmd_fctl3_unlocks": len(c_cmd_unlocks),
        "c_cmd_flash_erases": len(c_cmd_erases),
        "c_cmd_flash_writes": len(c_cmd_writes),
        "direct_write_info_b_rc": write_rc,
        "direct_fctl3_unlocks": len(direct_unlocks),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Tier 1 MSP430 PMU Emulator & Regression Runner")
    ap.add_argument("--chip", choices=("f2252", "f2132"), default="f2252", help="Target MSP430 PMU family")
    ap.add_argument("--image", type=Path, default=None, help="Path to TI-TXT (f2252) or Motorola S-Record (f2132) image")
    ap.add_argument("--immortal", action="store_true", help="Patch stock image in-memory to Immortal PMU before booting")
    ap.add_argument("--layer", choices=("app-only", "full-lockdown"), default="app-only")
    ap.add_argument("--power-on", choices=("stay-off", "auto"), default="stay-off")
    ap.add_argument("--version", type=int, default=None)
    args = ap.parse_args(argv)

    if args.chip == "f2132":
        img_path = args.image or DEFAULT_B800FS_SREC
        mem = parse_srec_bytes(img_path.read_text(encoding="ascii"))
        if args.immortal:
            ver = args.version if args.version is not None else 193
            mem, _ = build_b800fs_immortal_f2132(mem, version_build=ver)
            res = run_f2132_regression_suite(mem, expect_build=ver, expect_zero_flash_unlocks=True)
        else:
            res = run_f2132_regression_suite(mem, expect_build=192, expect_zero_flash_unlocks=False)
        print("=== OpenDrobo Tier 1 MSP430F2132 (B800fs/DroboPro) PMU Emulator ===")
        for k, v in res.items():
            print(f"  {k:24s}: {v}")
        return 0 if res["passed"] else 1

    img_path = args.image or DEFAULT_STOCK_TXT
    mem = parse_ti_txt(img_path)
    if args.immortal:
        ver = args.version if args.version is not None else 124
        mem, _ = build_immortal_memory(mem, layer=args.layer, power_on=args.power_on, version=ver)
        res = run_regression_suite(
            mem,
            expect_version=ver,
            expect_stay_off=(args.power_on == "stay-off"),
            expect_zero_flash_unlocks=True,
        )
    else:
        res = run_regression_suite(
            mem,
            expect_version=122,
            expect_stay_off=False,
            expect_zero_flash_unlocks=False,
        )

    print("=== OpenDrobo Tier 1 MSP430F2252 PMU Emulator ===")
    for k, v in res.items():
        print(f"  {k:24s}: {v}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
