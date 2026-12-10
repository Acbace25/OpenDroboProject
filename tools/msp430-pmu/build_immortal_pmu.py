"""OpenDrobo "Immortal PMU" Builder for TI MSP430F2252 (Drobo 5N / 5N2 / 5D).

Generates user-configurable, brownout-proof PMU firmware images from the stock
official `PMU_Full_v307a.txt` (`App_v122` + `Failsafe_v3`):

  - Layer 1 (always on): Neutralizes `writeInfoC` (0xDD78) -> returns 0 without
    ever unlocking `FCTL3` or activating the MSP430 flash charge pump at runtime.
  - Layer 2 (`--layer full-lockdown`): Also neutralizes `Failsafe_v3` Syscall 9
    (Flash Erase @ 0xF77C) and Syscall 10 (Flash Write @ 0xF800) so ZERO
    instructions anywhere in all 16 KiB can ever unlock `FCTL3`! (Spy-Bi-Wire
    only; disables in-band UART2 reflashing / Trap B permanently.)
  - Layer 3 (`--power-on stay-off|auto`): Patches BOTH `initInfoCDefaults` byte 0
    (`0xDC98`) AND the cold-boot power-on check (`0xD9D8..0xD9E3`) so behavior
    is 100% deterministic even when pre-existing Flash `Info C` (`0x1040`) was
    frozen at `0x00` ("was running") before an in-band `.tdf` upgrade:
      * `stay-off` (default): `0xD9DA` `JL` -> `NOP`, `0xD9E0` `BIS #1, &0x0206`
        -> `NOP; NOP` (guarantees Drobo STAYS OFF when 12 V AC is applied until
        the rear power button is pressed, regardless of frozen Flash `Info C`!).
      * `auto`: `0xD9DA` `JL` -> `NOP` (always falls through to `BIS #1, &0x0206`
        so Drobo auto-boots immediately when 12 V AC is applied).
  - Version (`--version 122|124`): `122` (0x007A) matches stock `vxWorks` so
    stock firmware never tries to reprogram it; `124` (0x007C) triggers
    automatic one-time in-band UART2 upgrades from a patched `.tdf` (`sendPmuVerCmd`)
    — upgrading BOTH stock `v122` AND earlier `v123` units — while preventing
    stock `4.2.x` from ever downgrading it (`124 >= 122`).

SAFETY: Never emits Info Segment A (`0x10C0`..`0x10FF`) or Info Segment C
(`0x1040`..`0x107F`) so TI factory DCO calibration (`0x10F8`..`0x10FF`) is
always preserved when flashing with UniFlash's protected Info A setting!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import struct
from pathlib import Path

DEFAULT_STOCK_TXT = (
    Path(__file__).resolve().parents[2]
    / "devices"
    / "drobo-5n"
    / "firmware"
    / "pmu"
    / "PMU_Full_v307a.txt"
)

# Verified machine-code patch sites in PMU_Full_v307a.txt (App_v122 + Failsafe_v3)
ADDR_APP_VERSION = 0x1000         # uint16 LE in Info Segment D (stock = 0x007A = 122)
ADDR_UART_V_VERSION = 0xC7C2      # Immediate operand of `BIS #0x007A, R13` in UART 'V' command!
ADDR_WRITE_INFO_C = 0xDD78        # App_v122 writeInfoC() — ONLY flash-write caller in App!
ADDR_COLD_BOOT_CHECK = 0xD9D8     # Cold-boot power-on check (called once at 0xC1CC on AC plug-in)
ADDR_INFO_C_DEF_BYTE0 = 0xDC98    # Immediate operand of `MOV.B #0x0080, 0x0000(R12)` in initInfoCDefaults
ADDR_APP_CRC = 0xE7FE             # uint16 LE CRC-16/XMODEM(InfoD + 0xC000..0xE7FD)
ADDR_FS_SYSCALL9_ERASE = 0xF77C   # Failsafe_v3 Flash Segment Erase
ADDR_FS_SYSCALL10_WRITE = 0xF800  # Failsafe_v3 Flash Word Write
ADDR_FS_CRC = 0xFFDE              # uint16 LE CRC-16/XMODEM(InfoB + 0xE800..0xFFDD + 0xFFE0..0xFFFF)

# Expected stock bytes before patching (strict sanity guards!)
EXPECTED_UART_V_OP = bytes.fromhex("3DD07A00")                   # BIS #0x007A, R13 at 0xC7C0..0xC7C3
EXPECTED_WRITE_INFO_C = bytes.fromhex("0A120A4C0C930220")        # PUSH R10; MOV R12,R10; CMP #0,R12; JNZ +2
EXPECTED_COLD_BOOT_CHECK = bytes.fromhex("4E9304387ED0800092D30602")  # CMP.B #0,R14; JL +4; BIS.B #0x80,R14; BIS #1,&0x0206
EXPECTED_INFO_C_DEF_OP = bytes.fromhex("FC4080000000")           # MOV.B #0x0080, 0x0000(R12) at 0xDC96..0xDC9B
EXPECTED_FS_ERASE = bytes.fromhex("32C2034392530C02")            # DINT; NOP; INC &0x020C
EXPECTED_FS_WRITE = bytes.fromhex("32C2034392530C02")            # DINT; NOP; INC &0x020C

# Replacement MSP430 machine code (Drobo PIC call convention: ADD #4, 0(SP); RET)
PATCH_WRITE_INFO_C_NOP = bytes.fromhex("0C43A15200003041")       # MOV #0, R12; ADD #4, 0(SP); RET (8 B)
PATCH_FS_VOID_NOP = bytes.fromhex("A15200003041")                # ADD #4, 0(SP); RET (6 B)
# Cold-boot Layer 3 machine-code overrides (100% independent of frozen Flash Info C!):
#   stay-off: CMP.B #0,R14; NOP; BIS.B #0x80,R14; NOP; NOP -> ALWAYS sets stay-off in RAM & NEVER sets &0x0206 |= 1
#   auto:     CMP.B #0,R14; NOP; BIS.B #0x80,R14; BIS #1,&0x0206 -> ALWAYS sets &0x0206 |= 1 on AC plug-in
PATCH_COLD_BOOT_STAY_OFF = bytes.fromhex("4E9303437ED0800003430343")
PATCH_COLD_BOOT_AUTO_ON = bytes.fromhex("4E9303437ED0800092D30602")


def crc16_pmu(buf: bytes) -> int:
    """CRC-16/XMODEM (poly=0x1021, init=0x0000) verified against Drobo Failsafe_v3."""
    crc = 0x0000
    for b in buf:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def parse_ti_txt(path: Path) -> dict[int, int]:
    """Parse a TI-TXT hex file into an address -> byte dict."""
    mem: dict[int, int] = {}
    cur_addr: int | None = None
    for raw in path.read_text(encoding="ascii").splitlines():
        line = raw.strip()
        if not line or line.lower() == "q":
            continue
        if line.startswith("@"):
            cur_addr = int(line[1:], 16)
        else:
            if cur_addr is None:
                raise ValueError(f"Data line before @address in {path}: {line!r}")
            for tok in line.split():
                mem[cur_addr] = int(tok, 16)
                cur_addr += 1
    return mem


def _get_bytes(mem: dict[int, int], start: int, length: int) -> bytes:
    return bytes(mem.get(start + i, 0xFF) for i in range(length))


def _put_bytes(mem: dict[int, int], start: int, data: bytes) -> None:
    for i, b in enumerate(data):
        mem[start + i] = b


def build_immortal_memory(
    stock_mem: dict[int, int],
    *,
    layer: str = "full-lockdown",
    power_on: str = "stay-off",
    version: int = 122,
) -> tuple[dict[int, int], dict[str, object]]:
    """Apply Immortal PMU patches to a copy of stock `PMU_Full_v307a` memory."""
    if layer not in ("app-only", "full-lockdown"):
        raise ValueError(f"Unsupported layer: {layer!r}")
    if power_on not in ("stay-off", "auto"):
        raise ValueError(f"Unsupported power_on: {power_on!r}")
    if not (122 <= version <= 255):
        raise ValueError(f"Version must be 122..255 (got {version})")

    mem = dict(stock_mem)

    # Strict pre-patch sanity checks on stock PMU_Full_v307a.txt
    if _get_bytes(mem, 0xC7C0, 4) != EXPECTED_UART_V_OP:
        raise ValueError("Stock sanity check failed at UART 'V' command (0xC7C0)")
    if _get_bytes(mem, ADDR_WRITE_INFO_C, 8) != EXPECTED_WRITE_INFO_C:
        raise ValueError("Stock sanity check failed at writeInfoC (0xDD78)")
    if _get_bytes(mem, ADDR_COLD_BOOT_CHECK, len(EXPECTED_COLD_BOOT_CHECK)) != EXPECTED_COLD_BOOT_CHECK:
        raise ValueError("Stock sanity check failed at cold-boot power-on check (0xD9D8)")
    if _get_bytes(mem, 0xDC96, 6) != EXPECTED_INFO_C_DEF_OP:
        raise ValueError("Stock sanity check failed at initInfoCDefaults (0xDC96)")
    if _get_bytes(mem, ADDR_FS_SYSCALL9_ERASE, 8) != EXPECTED_FS_ERASE:
        raise ValueError("Stock sanity check failed at Failsafe Syscall 9 (0xF77C)")
    if _get_bytes(mem, ADDR_FS_SYSCALL10_WRITE, 8) != EXPECTED_FS_WRITE:
        raise ValueError("Stock sanity check failed at Failsafe Syscall 10 (0xF800)")

    # Verify stock CRCs before patching
    stock_app_crc = crc16_pmu(_get_bytes(mem, 0x1000, 0x40) + _get_bytes(mem, 0xC000, 0x27FE))
    if stock_app_crc != struct.unpack("<H", _get_bytes(mem, ADDR_APP_CRC, 2))[0]:
        raise ValueError(f"Stock App CRC mismatch before patching (0x{stock_app_crc:04X})")
    stock_fs_crc = crc16_pmu(
        _get_bytes(mem, 0x1080, 0x40) + _get_bytes(mem, 0xE800, 0x17DE) + _get_bytes(mem, 0xFFE0, 0x20)
    )
    if stock_fs_crc != struct.unpack("<H", _get_bytes(mem, ADDR_FS_CRC, 2))[0]:
        raise ValueError(f"Stock Failsafe CRC mismatch before patching (0x{stock_fs_crc:04X})")

    # Layer 1: Neutralize App_v122 writeInfoC (0xDD78) -> MOV #0, R12; ADD #4, 0(SP); RET
    _put_bytes(mem, ADDR_WRITE_INFO_C, PATCH_WRITE_INFO_C_NOP)

    # Layer 3: Deterministic cold-boot power-on behavior on 12 V AC plug-in
    # Patch BOTH initInfoCDefaults (0xDC98) AND the cold-boot check (0xD9D8..0xD9E3)
    # so frozen pre-update Flash Info C (0x1040 = 0x00 "was running") can NEVER
    # override the user's chosen power-on policy!
    def_byte0 = 0x0080 if power_on == "stay-off" else 0x0000
    _put_bytes(mem, ADDR_INFO_C_DEF_BYTE0, struct.pack("<H", def_byte0))
    cold_patch = PATCH_COLD_BOOT_STAY_OFF if power_on == "stay-off" else PATCH_COLD_BOOT_AUTO_ON
    _put_bytes(mem, ADDR_COLD_BOOT_CHECK, cold_patch)

    # Optional App version bump (122 = 0x007A for SBW, 124 = 0x007C for no-solder .tdf auto-upgrade)
    # CRITICAL: Update BOTH Info D (0x1000) AND the hardcoded UART 'V' command immediate at 0xC7C2!
    _put_bytes(mem, ADDR_APP_VERSION, struct.pack("<H", version))
    _put_bytes(mem, ADDR_UART_V_VERSION, struct.pack("<H", version))

    # Recalculate App CRC-16 at 0xE7FE
    new_app_crc = crc16_pmu(_get_bytes(mem, 0x1000, 0x40) + _get_bytes(mem, 0xC000, 0x27FE))
    _put_bytes(mem, ADDR_APP_CRC, struct.pack("<H", new_app_crc))

    # Layer 2 (optional): Neutralize Failsafe_v3 Syscall 9 (Erase) & Syscall 10 (Write)
    if layer == "full-lockdown":
        _put_bytes(mem, ADDR_FS_SYSCALL9_ERASE, PATCH_FS_VOID_NOP)
        _put_bytes(mem, ADDR_FS_SYSCALL10_WRITE, PATCH_FS_VOID_NOP)

    # Recalculate Failsafe CRC-16 at 0xFFDE
    new_fs_crc = crc16_pmu(
        _get_bytes(mem, 0x1080, 0x40) + _get_bytes(mem, 0xE800, 0x17DE) + _get_bytes(mem, 0xFFE0, 0x20)
    )
    _put_bytes(mem, ADDR_FS_CRC, struct.pack("<H", new_fs_crc))

    # Safety assertion: Info A (0x10C0..0x10FF) and Info C (0x1040..0x107F) must NEVER be present
    for forbidden in list(range(0x1040, 0x1080)) + list(range(0x10C0, 0x1100)):
        if forbidden in mem:
            raise AssertionError(f"Refusing to emit forbidden Info Flash address 0x{forbidden:04X}")

    meta = {
        "layer": layer,
        "power_on": power_on,
        "version": version,
        "app_crc": new_app_crc,
        "failsafe_crc": new_fs_crc,
        "stock_app_crc": stock_app_crc,
        "stock_failsafe_crc": stock_fs_crc,
    }
    return mem, meta


def format_ti_txt(mem: dict[int, int], sections: list[tuple[int, int]]) -> str:
    """Emit TI-TXT format with 16 bytes per line, preserving exact section boundaries."""
    lines: list[str] = []
    for start, length in sections:
        lines.append(f"@{start:04X}")
        buf = _get_bytes(mem, start, length)
        for off in range(0, length, 16):
            chunk = buf[off : off + 16]
            lines.append(" ".join(f"{b:02X}" for b in chunk))
    lines.append("q")
    return "\n".join(lines) + "\n"


def _srec_line(rtype: str, addr: int, payload: bytes) -> str:
    count = 2 + len(payload) + 1
    body = bytes([count, (addr >> 8) & 0xFF, addr & 0xFF]) + payload
    cksum = (~sum(body)) & 0xFF
    return f"{rtype}{body.hex().upper()}{cksum:02X}"


def format_app_srec(mem: dict[int, int]) -> str:
    """Emit Motorola S-Record (S0/S1/S9) for App + Info D matching `Pmu_DVT_Firmware`."""
    lines = [_srec_line("S0", 0x0000, b"Comm")]
    # Info D (0x1000..0x103F)
    for addr in range(0x1000, 0x1040, 16):
        lines.append(_srec_line("S1", addr, _get_bytes(mem, addr, 16)))
    # App code (0xC000..0xE7FF), skipping all-0xFF gap lines except final 0xE7F0 CRC line
    for addr in range(0xC000, 0xE800, 16):
        chunk = _get_bytes(mem, addr, 16)
        if addr == 0xE7F0 or any(b != 0xFF for b in chunk):
            lines.append(_srec_line("S1", addr, chunk))
    lines.append(_srec_line("S9", 0xC004, b""))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Build customizable OpenDrobo Immortal PMU firmware (TI-TXT + S-Record) from stock PMU_Full_v307a.txt."
    )
    ap.add_argument("--stock", type=Path, default=DEFAULT_STOCK_TXT, help="Path to stock PMU_Full_v307a.txt")
    ap.add_argument(
        "--layer",
        choices=["app-only", "full-lockdown"],
        default="full-lockdown",
        help="app-only = Layer 1 (zero runtime writes, stock Failsafe); full-lockdown = Layer 1+2 (zero FCTL3 unlock anywhere!)",
    )
    ap.add_argument(
        "--power-on",
        choices=["stay-off", "auto"],
        default="stay-off",
        help="Layer 3 behavior when 12 V AC is applied (stay-off = wait for rear power button; auto = power on immediately)",
    )
    ap.add_argument(
        "--version",
        type=int,
        default=122,
        help="App download version in Info D (122 = stock-silent for SBW; 124 = trigger auto-upgrade in patched .tdf, superseding v123)",
    )
    ap.add_argument("--out-txt", type=Path, required=True, help="Output TI-TXT file path for TI UniFlash")
    ap.add_argument("--out-srec", type=Path, default=None, help="Optional output App-only S-Record (.srec) path")
    args = ap.parse_args(argv)

    stock_mem = parse_ti_txt(args.stock)
    immortal_mem, meta = build_immortal_memory(
        stock_mem,
        layer=args.layer,
        power_on=args.power_on,
        version=args.version,
    )

    if args.layer == "full-lockdown":
        sections = [
            (0x1000, 0x40),
            (0x1080, 0x40),
            (0xC000, 0x2800),
            (0xE800, 0x17E0),
            (0xFFE0, 0x20),
        ]
    else:
        # Still emit full UniFlash-ready image with stock Failsafe intact so dead boards can flash directly!
        sections = [
            (0x1000, 0x40),
            (0x1080, 0x40),
            (0xC000, 0x2800),
            (0xE800, 0x17E0),
            (0xFFE0, 0x20),
        ]

    args.out_txt.parent.mkdir(parents=True, exist_ok=True)
    args.out_txt.write_text(format_ti_txt(immortal_mem, sections), encoding="ascii")
    print(f"Wrote TI-TXT: {args.out_txt}")
    print(
        f"  layer={meta['layer']}, power_on={meta['power_on']}, version={meta['version']} (0x{meta['version']:04X})"
    )
    print(
        f"  App CRC-16 (0xE7FE)     : 0x{meta['app_crc']:04X} (stock was 0x{meta['stock_app_crc']:04X})"
    )
    print(
        f"  Failsafe CRC-16 (0xFFDE): 0x{meta['failsafe_crc']:04X} (stock was 0x{meta['stock_failsafe_crc']:04X})"
    )

    if args.out_srec is not None:
        args.out_srec.parent.mkdir(parents=True, exist_ok=True)
        args.out_srec.write_text(format_app_srec(immortal_mem), encoding="ascii")
        print(f"Wrote App S-Record: {args.out_srec}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
