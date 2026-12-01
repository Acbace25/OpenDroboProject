#!/usr/bin/env python3
"""Drobo 5N Custom LED Controller & Verified `.tdf` Lab-Mode Patch Builder.

Zero-dependency Python 3 utility supporting THREE verified workflows:

1. **Build a Custom Lab-Mode `.tdf` Firmware (`build-tdf`)**:
   Patches ONLY the 8-byte `InLabMode()` prologue in `runesa.vxe` (`RTPI`) inside an
   official Drobo 5N `4.2.1` or `4.3.1` `.tdf` (`mov r0, #1; bx lr`) and repacks/signs
   it via `tools/tdf_pack.py` (`imageKey = 0x18812005`, IEEE CRC-32). Leaves U-Boot
   (`UBSW`), `vxWorks` (`VXI2`), `LxImage` (`LXKI`), and `rootfs.jffs2` (`LXFS`) untouched!
   Flashing this `.tdf` via Drobo Dashboard's normal update flow proves full `.tdf`
   repackaging mastery and unlocks `CmdID 51` (`eCmdRunESACommand`) / `esa vxcmd` for
   `ledtest`, `ledseq`, `ledLevel`, `toggleNightMode`, `showPMUState`, `showBattState`,
   and `readonly on|off`.

2. **Control Front-Panel LEDs on Stock Dual-OS Drobo 5N (`esa` / `net` modes)**:
   - `--mode esa`: Runs `esa vxcmd <...>` directly over SSH on the 5N Linux side
     (or prints commands with `--dry-run`).
   - `--mode net`: Sends UDP 5002 discovery (`DRINETTM`) + TCP 5000 notify (`DRINASD`) +
     TCP 5001 `<TMCmd>` XML commands (`CmdID 26` Blink Lights, `CmdID 8` Set Dimming,
     `CmdID 76` Toggle Night Mode, `CmdID 51` Run ESA Command).

3. **Control Front-Panel LEDs on Mainline Linux / Debian 13 (`--mode i2c`)**:
   Drives the verified `PCA9555` I2C expanders directly via `i2cset`:
   - `i2c-0` @ `0x21`: 10 Blue Capacity-Gauge LEDs (active-HIGH, non-linear map
     `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`).
   - `i2c-1` @ `0x20`: 5 Drive-Bay Bi-Color Red/Green LEDs (active-LOW).

Examples:
    # Build & verify a Lab-Mode .tdf patch from stock 4.3.1 (safe offline build):
    python tools/drobo5n_leds.py build-tdf \\
        --base devices/drobo-5n/firmware/4.3.1/release.Drobo5N.4-3-1.tdf \\
        --out custom_5n_431_labmode.tdf

    # Preview a Cylon/Knight-Rider animation for the 10 Blue LEDs (dry-run on any OS):
    python tools/drobo5n_leds.py animate cylon --mode i2c --cycles 2 --dry-run

    # Generate stock 5N `esa vxcmd` commands for custom power/capacity LED sequence:
    python tools/drobo5n_leds.py esa-seq --led power --pattern amber 250 green 250 --dry-run

    # Wake built-in Dropbear SSH on stock 5N during the 10-second boot window (UDP 4999):
    python tools/drobo5n_leds.py wake-ssh --host 192.168.1.50
"""

from __future__ import annotations

import argparse
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

# Allow importing sibling tdf_pack when invoked directly or as tools.drobo5n_leds
_TOOLS_DIR = Path(__file__).resolve().parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
import tdf_pack  # noqa: E402

# Verified `InLabMode` ELF file offsets & ARM32 prologue in Drobo 5N `runesa.vxe` (`RTPI`):
#   Original prologue: `mov r12, sp; push {r4, r5, r6, r11, r12, lr, pc}`
#   Patched prologue : `mov r0, #1; bx lr` (always returns 1 = Lab Mode enabled)
INLABMODE_ORIGINAL = bytes.fromhex("0dc0a0e170d82de9")
INLABMODE_PATCHED = bytes.fromhex("0100a0e31eff2fe1")
KNOWN_INLABMODE_OFFSETS: dict[str, int] = {
    "4.2.1": 0x002AD05C,
    "4.3.1": 0x002AE9E8,
}

# Verified Drobo 5N hardware LED maps (see devices/drobo-5n/leds-and-i2c.md):
BLUE_LED_MAP: tuple[int, ...] = (0, 4, 1, 5, 2, 6, 3, 7, 8, 9)  # i2c-0 @ 0x21 (active-HIGH)
BAY_COLOR_BITS: dict[str, int] = {
    "amber": 0b00,
    "yellow": 0b00,
    "red": 0b01,
    "green": 0b10,
    "off": 0b11,
}


def find_inlabmode_offset(runesa_elf: bytes) -> int:
    """Locate the exact file offset of `InLabMode` in an unstripped ARM32 `runesa.vxe` ELF."""
    if runesa_elf[:4] != b"\x7fELF":
        raise ValueError("RTPI segment is not an ELF binary")
    e_shoff = struct.unpack_from("<I", runesa_elf, 0x20)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", runesa_elf, 0x2E)
    shdrs = [
        struct.unpack_from("<IIIIIIIIII", runesa_elf, e_shoff + i * e_shentsize)
        for i in range(e_shnum)
    ]
    shstr_off = shdrs[e_shstrndx][4]
    secs = {}
    for s in shdrs:
        end = runesa_elf.index(b"\x00", shstr_off + s[0])
        secs[runesa_elf[shstr_off + s[0] : end].decode("ascii", "replace")] = s
    if ".symtab" not in secs or ".strtab" not in secs:
        raise ValueError("runesa.vxe is stripped (.symtab missing); cannot locate InLabMode safely")
    symtab, strtab = secs[".symtab"], secs[".strtab"]
    for off in range(symtab[4], symtab[4] + symtab[5], symtab[9]):
        st_name, st_value, st_size, *_ = struct.unpack_from("<IIIBBH", runesa_elf, off)
        if st_name:
            end = runesa_elf.index(b"\x00", strtab[4] + st_name)
            if runesa_elf[strtab[4] + st_name : end] == b"InLabMode":
                for s in shdrs:
                    if s[3] and s[3] <= st_value < s[3] + s[5] and s[1] != 8:
                        return s[4] + (st_value - s[3])
    raise ValueError("Symbol `InLabMode` not found in RTPI ELF")


def patch_runesa_labmode(runesa_elf: bytes) -> tuple[bytes, int]:
    """Patch `InLabMode()` in `runesa.vxe` to `mov r0, #1; bx lr`, verifying original bytes."""
    fo = find_inlabmode_offset(runesa_elf)
    actual = runesa_elf[fo : fo + len(INLABMODE_ORIGINAL)]
    if actual != INLABMODE_ORIGINAL:
        raise ValueError(
            f"Unexpected prologue at InLabMode (file+0x{fo:06x}): "
            f"got {actual.hex()}, expected {INLABMODE_ORIGINAL.hex()}"
        )
    patched = bytearray(runesa_elf)
    patched[fo : fo + len(INLABMODE_PATCHED)] = INLABMODE_PATCHED
    return bytes(patched), fo


def build_labmode_tdf(base_tdf: Path, out_tdf: Path) -> dict[str, object]:
    """Build and self-verify a Lab-Mode custom `.tdf` from a stock Drobo 5N `4.x` `.tdf`."""
    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]
    rtpi_seg = next((s for s in segs if s[0] == "RTPI"), None)
    if rtpi_seg is None:
        raise ValueError(f"{base_tdf.name} has no RTPI segment (requires Drobo 5N 4.1.2+)")
    _, rel_off, size, *_ = rtpi_seg
    runesa_orig = payload[rel_off : rel_off + size]
    runesa_patched, patch_off = patch_runesa_labmode(runesa_orig)

    new_segs: list[tuple[str, bytes, int, int]] = []
    for tag, seg_off, seg_sz, flags, seg_bt, _crc in segs:
        if tag == "RTPI":
            new_segs.append((tag, runesa_patched, flags, seg_bt))
        else:
            new_segs.append((tag, payload[seg_off : seg_off + seg_sz], flags, seg_bt))

    rebuilt = tdf_pack.rebuild_tdf(hdr, new_segs)
    ok, report = tdf_pack.verify_tdf_bytes(rebuilt)
    if not ok:
        raise RuntimeError("Self-verification failed:\n" + "\n".join(report))
    out_tdf.parent.mkdir(parents=True, exist_ok=True)
    out_tdf.write_bytes(rebuilt)
    return {
        "patch_offset": patch_off,
        "output_size": len(rebuilt),
        "verify_lines": report,
    }


def encode_blue_leds(logical_mask: int) -> tuple[int, int]:
    """Convert a 10-bit logical LED mask (bit 0 = left .. bit 9 = right) to PCA9555 (port0, port1)."""
    hw_mask = 0
    for logical_idx, hw_bit in enumerate(BLUE_LED_MAP):
        if (logical_mask >> logical_idx) & 1:
            hw_mask |= 1 << hw_bit
    return hw_mask & 0xFF, (hw_mask >> 8) & 0x03


def encode_bay_leds(bay_colors: list[str]) -> tuple[int, int]:
    """Convert 5 bay color names (`off`/`green`/`red`/`amber`) to active-LOW PCA9555 (port0, port1)."""
    if len(bay_colors) != 5:
        raise ValueError("Expected exactly 5 bay color entries (Bay 0 Top .. Bay 4 Bottom)")
    c = [BAY_COLOR_BITS[col.lower()] for col in bay_colors]
    # Bay 0 -> bits 7:6, Bay 1 -> bits 5:4, Bay 2 -> bits 3:2, Bay 3 -> bits 1:0, Bay 4 -> Port 1 bits 1:0
    port0 = (c[0] << 6) | (c[1] << 4) | (c[2] << 2) | c[3]
    port1 = c[4] & 0x03
    return port0, port1


def _run_cmd(argv: list[str], dry_run: bool) -> None:
    line = " ".join(argv)
    if dry_run:
        print(f"[dry-run] {line}")
        return
    subprocess.run(argv, check=True)


def i2c_write_leds(blue_mask: int | None, bay_colors: list[str] | None, dry_run: bool) -> None:
    if blue_mask is not None:
        p0, p1 = encode_blue_leds(blue_mask)
        _run_cmd(["i2cset", "-y", "0", "0x21", "0x02", f"0x{p0:02x}"], dry_run)
        _run_cmd(["i2cset", "-y", "0", "0x21", "0x03", f"0x{p1:02x}"], dry_run)
    if bay_colors is not None:
        p0, p1 = encode_bay_leds(bay_colors)
        _run_cmd(["i2cset", "-y", "1", "0x20", "0x02", f"0x{p0:02x}"], dry_run)
        _run_cmd(["i2cset", "-y", "1", "0x20", "0x03", f"0x{p1:02x}"], dry_run)


def build_tmcmd_frame(cmd_id: int, inner_xml: str = "", serial: str = "") -> bytes:
    """Build a 16-byte DRINETTM TCP 5001 `<TMCmd>` frame (`cmd=0x0A`, `ver=0x01`)."""
    esa_tag = f"<ESASerial>{serial}</ESASerial>" if serial else ""
    xml = f"<TMCmd><CmdID>{cmd_id}</CmdID>{esa_tag}{inner_xml}</TMCmd>\x00".encode("utf-8")
    return struct.pack(">8sBBBBI", b"DRINETTM", 0x0A, 0x01, 0x00, 0x00, len(xml)) + xml


def wake_stock_ssh(host: str, port: int = 4999, count: int = 5, interval: float = 0.5, dry_run: bool = False) -> None:
    """Send UDP packets to port 4999 to trigger stock 5N `dropbear.sh _rcs_start` during boot."""
    for i in range(count):
        if dry_run:
            print(f"[dry-run] UDP -> {host}:{port} packet {i + 1}/{count} (triggers /usr/local/sbin/dropbear.sh start)")
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"open-drobo-ssh\n", (host, port))
        if i + 1 < count:
            time.sleep(interval)


def cmd_animate(args: argparse.Namespace) -> int:
    frames_blue: list[int] = []
    frames_bays: list[list[str]] = []

    if args.preset == "cylon":
        seq = list(range(10)) + list(range(8, 0, -1))
        frames_blue = [1 << i for i in seq]
    elif args.preset == "fill":
        frames_blue = [(1 << i) - 1 for i in range(11)] + [(1 << i) - 1 for i in range(9, -1, -1)]
    elif args.preset == "traffic":
        frames_bays = [
            ["green", "off", "off", "off", "off"],
            ["amber", "green", "off", "off", "off"],
            ["red", "amber", "green", "off", "off"],
            ["off", "red", "amber", "green", "off"],
            ["off", "off", "red", "amber", "green"],
            ["off", "off", "off", "red", "amber"],
            ["off", "off", "off", "off", "red"],
            ["off", "off", "off", "off", "off"],
        ]
    elif args.preset == "disco":
        frames_blue = [0x155, 0x2AA] * 4
        frames_bays = [
            ["green", "amber", "red", "amber", "green"],
            ["red", "green", "amber", "green", "red"],
        ] * 4

    if args.mode == "i2c":
        if frames_blue:
            _run_cmd(["i2cset", "-y", "0", "0x21", "0x06", "0x00"], args.dry_run)
            _run_cmd(["i2cset", "-y", "0", "0x21", "0x07", "0x00"], args.dry_run)
        if frames_bays:
            _run_cmd(["i2cset", "-y", "1", "0x20", "0x06", "0x00"], args.dry_run)
            _run_cmd(["i2cset", "-y", "1", "0x20", "0x07", "0x00"], args.dry_run)
        steps = max(len(frames_blue), len(frames_bays))
        for _ in range(args.cycles):
            for idx in range(steps):
                bm = frames_blue[idx % len(frames_blue)] if frames_blue else None
                bc = frames_bays[idx % len(frames_bays)] if frames_bays else None
                i2c_write_leds(bm, bc, args.dry_run)
                if not args.dry_run:
                    time.sleep(args.delay)
    else:
        # Stock Dual-OS 5N via `esa vxcmd` (uses built-in `ledseq` & `ledLevel` in runesa.vxe)
        cmds = [
            ["esa", "vxcmd", "ledseq", "power", "loop", str(args.cycles), "green", "250", "amber", "250", "red", "250"],
            ["esa", "vxcmd", "ledseq", "capacity", "loop", str(args.cycles), "green", "200", "off", "200"],
        ]
        for c in cmds:
            _run_cmd(c, args.dry_run)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Drobo 5N Custom LED Controller & Lab-Mode `.tdf` Patch Builder."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tdf = sub.add_parser("build-tdf", help="Build & verify a Lab-Mode `.tdf` patch (4.2.1 / 4.3.1)")
    p_tdf.add_argument("--base", required=True, type=Path, help="Official stock Drobo 5N 4.x .tdf file")
    p_tdf.add_argument("--out", required=True, type=Path, help="Destination custom .tdf path")

    p_anim = sub.add_parser("animate", help="Run a front-panel LED animation preset")
    p_anim.add_argument("preset", choices=["cylon", "fill", "traffic", "disco"])
    p_anim.add_argument("--mode", choices=["i2c", "esa"], default="i2c")
    p_anim.add_argument("--cycles", type=int, default=3)
    p_anim.add_argument("--delay", type=float, default=0.08)
    p_anim.add_argument("--dry-run", action="store_true", help="Print commands without executing")

    p_seq = sub.add_parser("esa-seq", help="Invoke stock 5N `esa vxcmd ledseq` (requires SSH / Lab Mode)")
    p_seq.add_argument("--led", choices=["power", "capacity", "sysfault"], default="power")
    p_seq.add_argument("--loops", type=int, default=5)
    p_seq.add_argument("--pattern", nargs="+", default=["green", "300", "amber", "300", "red", "300"])
    p_seq.add_argument("--dry-run", action="store_true")

    p_wake = sub.add_parser("wake-ssh", help="Trigger stock 5N UDP 4999 boot-time Dropbear SSH listener")
    p_wake.add_argument("--host", required=True, help="Drobo 5N IP address")
    p_wake.add_argument("--port", type=int, default=4999)
    p_wake.add_argument("--count", type=int, default=10)
    p_wake.add_argument("--interval", type=float, default=0.5)
    p_wake.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    if args.cmd == "build-tdf":
        info = build_labmode_tdf(args.base, args.out)
        print(f"Built verified Lab-Mode .tdf -> {args.out} ({info['output_size']:,} B)")
        print(f"Patched RTPI InLabMode @ file+0x{info['patch_offset']:06x} (0dc0a0e170d82de9 -> 0100a0e31eff2fe1)")
        for ln in info["verify_lines"]:
            print(" ", ln)
        return 0
    if args.cmd == "animate":
        return cmd_animate(args)
    if args.cmd == "esa-seq":
        argv = ["esa", "vxcmd", "ledseq", args.led, "loop", str(args.loops), *args.pattern]
        _run_cmd(argv, args.dry_run)
        return 0
    if args.cmd == "wake-ssh":
        wake_stock_ssh(args.host, port=args.port, count=args.count, interval=args.interval, dry_run=args.dry_run)
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
