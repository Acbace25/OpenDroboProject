"""Patch known-good stock Drobo 5N (4.2.1), 5N2 (4.2.2), or 5D (4.2.3) `.tdf`
firmware with OpenDrobo's Layer 1 "Immortal PMU" (`App_Immortal_v123`).

Zero-dependency Python 3 tool that patches ONLY the stock `vxWorks` segment
(`VXI2` / `VXIM`) inside an official `4.2.x` `.tdf` container — ZERO ELF size
change, ZERO relocation risk:

  1. Permanently blocks pulled/dangerous `4.3.0` and `4.3.1` firmware bases.
  2. Patches 3 (or 4) fixed-length ASCII Motorola S-Record strings inside
     `Pmu_DVT_Firmware` (`App_v122` -> `App_Immortal_v123`):
       - `S1131000...`: bumps App download version `122` (0x7A) -> `123` (0x7B)
       - `S113DC90...`: Layer 3 power-on default (`stay-off` 0x0080 or `auto` 0x0000)
       - `S113DD70...`: neutralizes `writeInfoC` (0xDD78) -> `MOV #0,R12; ADD #4,0(SP); RET`
       - `S113E7F0...`: updates recalculated App CRC-16/XMODEM at `0xE7FE`
  3. Patches the 3 `mov r3, #0x78` (5N / 5N2) or `mov r3, #0x7a` (5D) checks
     inside `sendPmuVerCmd()` -> `mov r3, #0x7b` (`123`) so `vxWorks` upgrades
     the MSP430 automatically on first reboot (and stock `4.2.x` `cmp 123, 122
     -> bge` will NEVER downgrade it back!).
  4. Repacks and IEEE CRC-32 / `imageKey = 0x18812005` verifies the output `.tdf`.

WARNING: Experimental until live-verified on physical bench hardware! Always
back up your internal eUSB DOM and data first, and ensure rock-solid 12 V / UPS
power during the one-time 5-second UART2 S-Record flash on first reboot.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import re
import struct
import sys
import zlib
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
TOOLS_DIR = SCRIPT_DIR.parent
for _p in (str(SCRIPT_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from build_immortal_pmu import (  # noqa: E402
    DEFAULT_STOCK_TXT,
    build_immortal_memory,
    format_app_srec,
    parse_ti_txt,
)

IMAGE_KEY = 0x18812005
TDIH_SIZE = 556

STOCK_SREC_LINES = {
    "1000": b"S11310007A000200F0E500C0FEE7FEE7F0E500002C\x00",
    "C7C0": b"S113C7C03DD07A007C400E002F4800123050B2F960\x00",
    "DC90": b"S113DC902F537E53FB23FC4080000000CC43010043\x00",
    "DD70": b"S113DD706001A152000030410A120A4C0C930220A7\x00",
    "E7F0": b"S113E7F0FFFFFFFFFFFFFFFFFFFFFFFFFFFFE976C4\x00",
}


def _find_elf_symbol(elf: bytes, target_name: bytes) -> tuple[int, int]:
    """Return (file_offset, size) for a named 32-bit LE ELF symbol."""
    if elf[:4] != b"\x7fELF":
        raise ValueError("vxWorks payload is not an ELF binary")
    e_shoff, _, _, _, _, e_shentsize, e_shnum, _ = struct.unpack_from("<IIHHHHHH", elf, 32)
    shdrs = [struct.unpack_from("<IIIIIIIIII", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    for sh in shdrs:
        if sh[1] == 2:  # SHT_SYMTAB
            strtab_sh = shdrs[sh[6]]
            strtab = elf[strtab_sh[4] : strtab_sh[4] + strtab_sh[5]]
            entsize = sh[9] or 16
            for off in range(sh[4], sh[4] + sh[5], entsize):
                st_name, st_value, st_size, _, _, st_shndx = struct.unpack_from("<IIIBBH", elf, off)
                end = strtab.find(b"\x00", st_name)
                if strtab[st_name:end] == target_name:
                    sec = shdrs[st_shndx]
                    foff = sec[4] + (st_value - sec[3])
                    return foff, st_size
    raise ValueError(f"ELF symbol {target_name.decode('ascii', 'replace')!r} not found in vxWorks")


def _extract_srec_map(srec_text: str) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for line in srec_text.splitlines():
        if line.startswith("S113"):
            out[line[4:8]] = line.encode("ascii") + b"\x00"
    return out


def patch_vxworks_immortal_pmu(
    vxworks: bytes,
    *,
    power_on: str = "stay-off",
    version: int = 123,
    stock_pmu_txt: Path = DEFAULT_STOCK_TXT,
) -> tuple[bytes, dict[str, object]]:
    """Patch `Pmu_DVT_Firmware` + `sendPmuVerCmd()` in-place inside a `vxWorks` ELF."""
    if b"4.3.0" in vxworks or b"4.3.1" in vxworks:
        raise ValueError("BLOCKED: Refusing to patch pulled/unsafe Drobo 4.3.0 / 4.3.1 firmware! Use 4.2.x.")

    stock_mem = parse_ti_txt(stock_pmu_txt)
    immortal_mem, pmu_meta = build_immortal_memory(
        stock_mem,
        layer="app-only",
        power_on=power_on,
        version=version,
    )
    new_srec_map = _extract_srec_map(format_app_srec(immortal_mem))

    buf = bytearray(vxworks)
    replaced_srecs: dict[str, int] = {}
    for key, old_line in STOCK_SREC_LINES.items():
        new_line = new_srec_map[key]
        if len(new_line) != len(old_line):
            raise AssertionError(f"S-Record length mismatch for {key}: {len(old_line)} vs {len(new_line)}")
        hits = [m.start() for m in re.finditer(re.escape(old_line), buf)]
        if len(hits) != 1:
            raise ValueError(f"Expected exactly 1 occurrence of stock S113{key} in vxWorks, found {len(hits)}")
        pos = hits[0]
        buf[pos : pos + len(new_line)] = new_line
        replaced_srecs[key] = pos

    # Patch the 3 `mov r3, #0x78` (5N / 5N2) or `mov r3, #0x7a` (5D) in sendPmuVerCmd() -> `mov r3, #<version>`
    fn_off, fn_sz = _find_elf_symbol(vxworks, b"sendPmuVerCmd")
    target_insn = struct.pack("<I", 0xE3A03000 | (version & 0xFF))
    patched_movs: list[tuple[int, int]] = []
    for rel in range(0, fn_sz, 4):
        w = struct.unpack_from("<I", buf, fn_off + rel)[0]
        if w in (0xE3A03078, 0xE3A0307A):
            buf[fn_off + rel : fn_off + rel + 4] = target_insn
            patched_movs.append((fn_off + rel, w & 0xFF))

    if len(patched_movs) != 3:
        raise ValueError(
            f"Expected exactly 3 `mov r3, #0x78/#0x7a` instructions in sendPmuVerCmd, found {len(patched_movs)}"
        )

    assert len(buf) == len(vxworks), "vxWorks size must remain strictly identical"
    info = {
        "pmu": pmu_meta,
        "srec_offsets": replaced_srecs,
        "sendPmuVerCmd_offset": fn_off,
        "patched_movs": patched_movs,
    }
    return bytes(buf), info


def patch_tdf_file(
    base_tdf: Path,
    out_tdf: Path,
    *,
    power_on: str = "stay-off",
    version: int = 123,
    stock_pmu_txt: Path = DEFAULT_STOCK_TXT,
) -> dict[str, object]:
    """Patch a stock 4.2.x Drobo 5N / 5N2 / 5D `.tdf` file and write verified output `.tdf`."""
    if re.search(r"4[-.]3[-.][01]", base_tdf.name):
        raise ValueError(f"BLOCKED: Refusing to patch pulled/unsafe 4.3.0/4.3.1 firmware: {base_tdf.name}")

    import tdf_pack  # noqa: E402

    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]
    model = hdr[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", "replace")
    if model not in ("5N", "5N2", "5D/Mini"):
        raise ValueError(f"Unsupported TDIH model {model!r} (supported: 5N, 5N2, 5D/Mini)")

    vx_tag = ""
    vx_sz = 0
    vx_info: dict[str, object] | None = None
    rebuilt_segs: list[tuple[str, bytes, int, int]] = []
    for tag, rel_off, size, flags, seg_bt, _crc in segs:
        seg_data = payload[rel_off : rel_off + size]
        if tag in ("VXI2", "VXIM") and vx_info is None:
            patched_vx, vx_info = patch_vxworks_immortal_pmu(
                seg_data,
                power_on=power_on,
                version=version,
                stock_pmu_txt=stock_pmu_txt,
            )
            vx_tag = tag
            vx_sz = size
            rebuilt_segs.append((tag, patched_vx, flags, seg_bt))
        else:
            rebuilt_segs.append((tag, seg_data, flags, seg_bt))

    if vx_info is None:
        raise ValueError(f"No VXI2/VXIM vxWorks segment found in {base_tdf}")

    new_tdf = tdf_pack.rebuild_tdf(hdr, rebuilt_segs)
    ok, vlines = tdf_pack.verify_tdf_bytes(new_tdf)
    if not ok:
        raise AssertionError("Post-build .tdf verification failed:\n" + "\n".join(vlines))

    out_tdf.parent.mkdir(parents=True, exist_ok=True)
    out_tdf.write_bytes(new_tdf)

    return {
        "model": model,
        "vx_tag": vx_tag,
        "vx_size": vx_sz,
        "out_size": len(new_tdf),
        **vx_info,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Patch official 4.2.x Drobo 5N / 5N2 / 5D .tdf firmware with OpenDrobo Immortal PMU (v123)."
    )
    ap.add_argument("--base", type=Path, required=True, help="Official stock 4.2.x .tdf file (5N 4.2.1 / 5N2 4.2.2 / 5D 4.2.3)")
    ap.add_argument("--out", type=Path, required=True, help="Output patched .tdf file")
    ap.add_argument(
        "--power-on",
        choices=["stay-off", "auto"],
        default="stay-off",
        help="Layer 3 behavior when 12 V AC returns (default: stay-off)",
    )
    ap.add_argument(
        "--version",
        type=int,
        default=123,
        help="Target PMU App download version (default: 123 = 0x7B so stock 120/122 upgrades once & never downgrades)",
    )
    args = ap.parse_args(argv)

    res = patch_tdf_file(args.base, args.out, power_on=args.power_on, version=args.version)
    pmu = res["pmu"]
    print(f"[PASS] Patched {res['model']} ({res['vx_tag']}, {res['vx_size']:,} B) -> {args.out} ({res['out_size']:,} B)")
    print(f"  Immortal PMU : Layer 1 App_v{pmu['version']} (0x{pmu['version']:04X}), power_on={pmu['power_on']}, App CRC=0x{pmu['app_crc']:04X}")
    print(f"  sendPmuVerCmd: patched 3x mov r3 -> #0x{pmu['version']:02X} at {[hex(o) for o, _ in res['patched_movs']]}")
    print("  TDIH Header  : IEEE CRC-32 + imageKey=0x18812005 VERIFIED OK!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
