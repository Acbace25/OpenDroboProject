"""Patch known-good stock Drobo `.tdf` firmware with OpenDrobo's Layer 1
"Immortal PMU" (brownout-proof `writeInfoC` neutralization) across ALL 10
TI MSP430-based Drobo models!

Zero-dependency Python 3 tool that patches ONLY the stock `vxWorks` segment
(`VXI2` / `VXIM`) inside an official `.tdf` container — ZERO ELF size change,
ZERO relocation risk:

  Supported TI MSP430 Families (10 Models, Byte-Verified Against Official `.tdf`s):
    - Family A (`MSP430F2252`, 16 KiB `0xC000..0xE7FE`, `hdr=2`, `v122 -> v124` [also upgrades `v123 -> v124`]):
        * Drobo 5N  (`4.2.1`, `VXI2`, live-proven!)
        * Drobo 5N2 (`4.2.2`, `VXI2`, live-proven!)
        * Drobo 5D  (`4.2.3`, `VXIM`, live-proven!)
        * Drobo 5D3 (`4.2.3`, `VXIM`, `'Marvin'`, byte-identical `App_v122`!)
    - Family A-Mini (`MSP430F2252`, 16 KiB `0xC000..0xE7FE`, `hdr=2`, `v120 -> v121`):
        * Drobo Mini (`3.5.5`, `VXIM`, `'5D/Mini'`, `writeInfoC @ 0xDCCE`)
    - Family B (`MSP430F2272`, 32 KiB `0x8000..0xDFFE`, `hdr=4`, `v111 -> v112`):
        * Drobo 5C / Gen3 (`4.2.3`, `VXIM`, `'4D'`, `writeInfoC @ 0x9D44`)
        * Drobo 8D        (`4.2.3`, `VXIM`, `'Gerty'`, `writeInfoC @ 0x9C76`)
        * Drobo B810n     (`4.2.2`, `VXI2`, `'Kryten'`, `writeInfoC @ 0x9C76`)
        * Drobo B810i     (`2.0.1`, `VXI2`, `'Heatwave'`, `writeInfoC @ 0x9C76`)

How it works:
  1. Permanently blocks pulled/dangerous `4.3.0` and `4.3.1` firmware bases.
  2. Parses the embedded `Pmu_DVT_Firmware` Motorola S1-Record stream directly
     from `VXI2`/`VXIM` and verifies its stock CRC-16/XMODEM checksum first.
  3. Applies Layer 1 (`writeInfoC` -> `MOV #0, R12; ADD #4, 0(SP); RET`),
     Layer 3 (`stay-off` or `auto` in BOTH `initInfoCDefaults` AND the cold-boot
     power-on check `4E93 0438 7ED08000 92D30602` so frozen Flash `Info C` can
     NEVER override the chosen AC plug-in policy!), version bump in BOTH Info D
     (`0x1000`) and UART `'V'` command (`BIS #0xFFVV, R13`, preserving the
     hardware family high byte!), and recalculates App CRC-16/XMODEM.
  4. Replaces ONLY the modified fixed-length `S113...` ASCII lines in-place
     inside `VXI2`/`VXIM` (zero length delta).
  5. Patches `sendPmuVerCmd()` `mov r3, #<old_ver>` -> `mov r3, #<new_ver>` so
     `vxWorks` automatically upgrades the MSP430 once on first reboot and stock
     firmware will never downgrade it back.
  6. Repacks and IEEE CRC-32 / `imageKey = 0x18812005` verifies the output `.tdf`.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import re
import struct
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
TOOLS_DIR = SCRIPT_DIR.parent
for _p in (str(SCRIPT_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from build_immortal_pmu import (  # noqa: E402
    DEFAULT_STOCK_TXT,
    EXPECTED_COLD_BOOT_CHECK,
    PATCH_COLD_BOOT_AUTO_ON,
    PATCH_COLD_BOOT_STAY_OFF,
    PATCH_WRITE_INFO_C_NOP,
    crc16_pmu,
)

IMAGE_KEY = 0x18812005
TDIH_SIZE = 556

SUPPORTED_MODELS = ("5N", "5N2", "5D/Mini", "Marvin", "4D", "Gerty", "Kryten", "Heatwave")

# Verified MSP430 machine-code signatures shared across ALL 10 models (Family A & Family B):
SIG_WRITE_INFO_C = bytes.fromhex("0A120A4C0C9302203C43203C3E404010")
SIG_WRITE_INFO_C_PATCHED = PATCH_WRITE_INFO_C_NOP + bytes.fromhex("3C43203C3E404010")
SIG_COLD_BOOT_CHECK = EXPECTED_COLD_BOOT_CHECK  # 4E93 0438 7ED08000 92D30602
SIG_LAYER3_DEFAULT = bytes.fromhex("FC4080000000CC43")
SIG_LAYER3_DEFAULT_AUTO = bytes.fromhex("FC4000000000CC43")
SIG_UART_V_PREFIX = bytes.fromhex("3DF000F03DD0")  # AND #0xF000, R13; BIS #imm16, R13


def _format_s1_line(addr: int, data: bytes) -> bytes:
    """Format a Motorola S1 record with NUL terminator (identical length to stock)."""
    byte_count = len(data) + 3
    hi = (addr >> 8) & 0xFF
    lo = addr & 0xFF
    cksum = (~(byte_count + hi + lo + sum(data))) & 0xFF
    return f"S1{byte_count:02X}{addr:04X}{data.hex().upper()}{cksum:02X}".encode("ascii") + b"\x00"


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


def _parse_embedded_srecs(vxworks: bytes) -> tuple[dict[int, int], dict[int, tuple[int, bytes, int]]]:
    """Extract all NUL-terminated S1 records from `Pmu_DVT_Firmware`.

    Returns:
        mem: address -> byte value
        lines_by_addr: start_addr -> (file_offset, raw_line_with_nul, data_len)
    """
    mem: dict[int, int] = {}
    lines_by_addr: dict[int, tuple[int, bytes, int]] = {}
    for m in re.finditer(rb"S1[0-9A-F]{8,64}\x00", vxworks):
        raw_line = m.group(0)
        s = raw_line[:-1].decode("ascii")
        cnt = int(s[2:4], 16)
        data_len = cnt - 3
        if len(s) != 4 + cnt * 2:
            continue
        addr = int(s[4:8], 16)
        data = bytes.fromhex(s[8 : 8 + data_len * 2])
        # Verify S-Record checksum
        ck = int(s[-2:], 16)
        exp = (~(cnt + ((addr >> 8) & 0xFF) + (addr & 0xFF) + sum(data))) & 0xFF
        if ck != exp:
            continue
        lines_by_addr[addr] = (m.start(), raw_line, data_len)
        for i, b in enumerate(data):
            mem[addr + i] = b
    if 0x1000 not in mem:
        raise ValueError("No embedded MSP430 Pmu_DVT_Firmware S1 records (Info D @ 0x1000) found in vxWorks")
    return mem, lines_by_addr


def patch_vxworks_immortal_pmu(
    vxworks: bytes,
    *,
    power_on: str = "stay-off",
    version: int | None = None,
    stock_pmu_txt: Path = DEFAULT_STOCK_TXT,  # kept for backward API compatibility
) -> tuple[bytes, dict[str, object]]:
    """Patch `Pmu_DVT_Firmware` + `sendPmuVerCmd()` in-place inside any supported `vxWorks` ELF."""
    del stock_pmu_txt  # dynamically derived from the embedded S-Record image itself!
    if b"4.3.0" in vxworks or b"4.3.1" in vxworks:
        raise ValueError("BLOCKED: Refusing to patch pulled/unsafe Drobo 4.3.0 / 4.3.1 firmware! Use 4.2.x.")
    if power_on not in ("stay-off", "auto"):
        raise ValueError(f"Unsupported power_on mode: {power_on!r}")

    mem, lines_by_addr = _parse_embedded_srecs(vxworks)
    info_d = bytes(mem.get(0x1000 + i, 0xFF) for i in range(64))
    stock_ver, hdr_type, entry, app_start, app_end, crc_ptr = struct.unpack_from("<HHHHHH", info_d, 0)
    if hdr_type not in (2, 4) or app_start >= crc_ptr or crc_ptr > 0xFFFE:
        raise ValueError(
            f"Unexpected MSP430 Info D header: ver={stock_ver}, hdr={hdr_type}, range=0x{app_start:04X}..0x{crc_ptr:04X}"
        )

    app_blob = bytearray(mem.get(a, 0xFF) for a in range(app_start, crc_ptr))
    stored_crc = mem[crc_ptr] | (mem[crc_ptr + 1] << 8)
    computed_crc = crc16_pmu(info_d + bytes(app_blob))
    if stored_crc != computed_crc:
        raise ValueError(
            f"Stock embedded MSP430 App CRC-16 mismatch (stored=0x{stored_crc:04X}, computed=0x{computed_crc:04X})"
        )

    # Default target version:
    # - App_v122 (5N/5N2/5D/5D3) and legacy Immortal v123 both upgrade to v124 (0x7C)
    #   so already-patched v123 boards automatically receive the guaranteed cold-boot fix!
    # - Mini (v120) -> v121, Family B (v111) -> v112.
    if version is None:
        target_ver = 124 if stock_ver in (122, 123) else (stock_ver + 1)
    else:
        target_ver = version
    if not (0 < target_ver <= 0xFF):
        raise ValueError(f"Target PMU version must be in 1..255, got {target_ver}")
    if target_ver <= stock_ver and version is not None and version != stock_ver:
        raise ValueError(f"Target PMU version {target_ver} must be >= stock version {stock_ver}")

    # 1. Locate & patch writeInfoC() (Layer 1: neutralize all runtime Info C flash writes)
    wic_pos = app_blob.find(SIG_WRITE_INFO_C)
    if wic_pos < 0:
        wic_pos = app_blob.find(SIG_WRITE_INFO_C_PATCHED)
    if wic_pos < 0:
        raise ValueError("Could not locate MSP430 writeInfoC() signature inside embedded PMU firmware")
    wic_addr = app_start + wic_pos
    app_blob[wic_pos : wic_pos + len(PATCH_WRITE_INFO_C_NOP)] = PATCH_WRITE_INFO_C_NOP

    # 2a. Locate & patch cold-boot power-on check (Layer 3 deterministic override — works
    #     regardless of whether Flash Info C @ 0x1040 has a frozen pre-update 0x00 byte!)
    cb_pos = app_blob.find(SIG_COLD_BOOT_CHECK)
    if cb_pos < 0:
        cb_pos = app_blob.find(PATCH_COLD_BOOT_STAY_OFF)
    if cb_pos < 0:
        cb_pos = app_blob.find(PATCH_COLD_BOOT_AUTO_ON)
    if cb_pos < 0:
        raise ValueError("Could not locate MSP430 cold-boot power-on check signature inside embedded PMU firmware")
    cb_addr = app_start + cb_pos
    cold_patch = PATCH_COLD_BOOT_STAY_OFF if power_on == "stay-off" else PATCH_COLD_BOOT_AUTO_ON
    app_blob[cb_pos : cb_pos + len(cold_patch)] = cold_patch

    # 2b. Locate & patch Layer 3 default power-on flag (MOV.B #0x0080 -> #0x0080 stay-off or #0x0000 auto)
    l3_pos = app_blob.find(SIG_LAYER3_DEFAULT)
    if l3_pos < 0:
        l3_pos = app_blob.find(SIG_LAYER3_DEFAULT_AUTO)
    if l3_pos < 0:
        raise ValueError("Could not locate MSP430 initInfoCDefaults Layer 3 signature inside embedded PMU firmware")
    l3_imm_addr = app_start + l3_pos + 2
    l3_val = 0x0080 if power_on == "stay-off" else 0x0000
    struct.pack_into("<H", app_blob, l3_pos + 2, l3_val)

    # 3. Locate & patch UART 'V' command version immediate (preserves high family byte e.g. 0x00 / 0x03 / 0x04!)
    uv_pos = app_blob.find(SIG_UART_V_PREFIX)
    if uv_pos < 0:
        raise ValueError("Could not locate MSP430 UART 'V' version reporting instruction (AND #0xF000,R13; BIS #imm,R13)")
    uv_imm_off = uv_pos + len(SIG_UART_V_PREFIX)
    uv_imm_addr = app_start + uv_imm_off
    old_uv_imm = struct.unpack_from("<H", app_blob, uv_imm_off)[0]
    if (old_uv_imm & 0xFF) != (stock_ver & 0xFF):
        raise ValueError(
            f"UART 'V' immediate 0x{old_uv_imm:04X} at 0x{uv_imm_addr:04X} does not match Info D ver 0x{stock_ver:02X}"
        )
    new_uv_imm = (old_uv_imm & 0xFF00) | (target_ver & 0xFF)
    struct.pack_into("<H", app_blob, uv_imm_off, new_uv_imm)

    # 4. Update Info D version at 0x1000 and recalculate App CRC-16/XMODEM at crc_ptr
    new_info_d = bytearray(info_d)
    struct.pack_into("<H", new_info_d, 0, target_ver)
    new_crc = crc16_pmu(bytes(new_info_d) + bytes(app_blob))

    # Write modified bytes back into a fresh address map
    new_mem = dict(mem)
    for i, b in enumerate(new_info_d):
        new_mem[0x1000 + i] = b
    for i, b in enumerate(app_blob):
        new_mem[app_start + i] = b
    new_mem[crc_ptr] = new_crc & 0xFF
    new_mem[crc_ptr + 1] = (new_crc >> 8) & 0xFF

    # 5. Re-encode ONLY the modified S1 lines in-place inside vxWorks (strict 1:1 byte-length match!)
    buf = bytearray(vxworks)
    replaced_srecs: dict[str, int] = {}
    for line_addr, (file_off, old_raw_line, dlen) in sorted(lines_by_addr.items()):
        old_data = bytes(mem[line_addr + i] for i in range(dlen))
        new_data = bytes(new_mem[line_addr + i] for i in range(dlen))
        if new_data != old_data:
            new_raw_line = _format_s1_line(line_addr, new_data)
            if len(new_raw_line) != len(old_raw_line):
                raise AssertionError(
                    f"S1 line length mismatch at 0x{line_addr:04X}: {len(old_raw_line)} vs {len(new_raw_line)}"
                )
            if buf[file_off : file_off + len(old_raw_line)] != old_raw_line:
                raise AssertionError(f"Unexpected S1 line content at file offset 0x{file_off:X}")
            buf[file_off : file_off + len(new_raw_line)] = new_raw_line
            replaced_srecs[f"{line_addr:04X}"] = file_off

    if not replaced_srecs:
        raise RuntimeError("No S1 records were modified — patch failed!")

    # 6. Patch `sendPmuVerCmd()` ARM32 `mov r2/r3, #<stock_ver>` -> `mov r2/r3, #<target_ver>`
    #    (5N/5N2/5D/5D3/Mini/5C/Gen3/8D emit 3x `mov r3, #ver`; B810n 4.2.2 & B810i 2.0.1 emit
    #     1x `mov r3, #0x6F` + 2x `mov r2, #0x6F`! Preserving Rd ensures all 3/3 checks match.)
    fn_off, fn_sz = _find_elf_symbol(vxworks, b"sendPmuVerCmd")
    # On 5N/5N2 4.2.x stock vxWorks compares against 0x78 (120) even though embedded S-Rec is 0x7A (122).
    # On 5D/5D3 it compares against 0x7A (122); Mini against 0x78 (120); 5C/Gen3/8D/B810n/B810i against 0x6F (111).
    match_imm = {stock_ver & 0xFF}
    if stock_ver in (122, 123):
        match_imm.update({0x78, 0x7A, 0x7B})
    patched_movs: list[tuple[int, int]] = []
    for rel in range(0, fn_sz, 4):
        w = struct.unpack_from("<I", buf, fn_off + rel)[0]
        if (w & 0xFFFFFF00) in (0xE3A02000, 0xE3A03000) and (w & 0xFF) in match_imm:
            patched_word = (w & 0xFFFFFF00) | (target_ver & 0xFF)
            buf[fn_off + rel : fn_off + rel + 4] = struct.pack("<I", patched_word)
            patched_movs.append((fn_off + rel, w & 0xFF))

    if not (1 <= len(patched_movs) <= 4):
        raise ValueError(
            f"Expected 1..4 `mov r2/r3, #{sorted(hex(x) for x in match_imm)}` instructions in sendPmuVerCmd, found {len(patched_movs)}"
        )

    assert len(buf) == len(vxworks), "vxWorks size must remain strictly identical"
    family = "MSP430F2252 (16 KiB, hdr=2)" if hdr_type == 2 else "MSP430F2272 (32 KiB, hdr=4)"
    pmu_meta = {
        "family": family,
        "hdr_type": hdr_type,
        "stock_version": stock_ver,
        "version": target_ver,
        "power_on": power_on,
        "write_info_c_addr": wic_addr,
        "cold_boot_addr": cb_addr,
        "layer3_addr": l3_imm_addr,
        "uart_v_addr": uv_imm_addr,
        "uart_v_imm": new_uv_imm,
        "app_crc": new_crc,
        "app_crc_addr": crc_ptr,
        "entry": entry,
        "range": (app_start, app_end),
    }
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
    version: int | None = None,
    stock_pmu_txt: Path = DEFAULT_STOCK_TXT,
) -> dict[str, object]:
    """Patch any supported stock TI-MSP430 Drobo `.tdf` file and write verified output `.tdf`."""
    if re.search(r"4[-.]3[-.][01]", base_tdf.name):
        raise ValueError(f"BLOCKED: Refusing to patch pulled/unsafe 4.3.0/4.3.1 firmware: {base_tdf.name}")

    import tdf_pack  # noqa: E402

    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]
    model = hdr[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", "replace")
    if model not in SUPPORTED_MODELS:
        raise ValueError(f"Unsupported TDIH model {model!r} (supported: {', '.join(SUPPORTED_MODELS)})")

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
        description=(
            "Patch official Drobo .tdf firmware with OpenDrobo Immortal PMU "
            "(supports 5N, 5N2, 5D, 5D3, Mini, 5C, Gen3, 8D, B810n, B810i)."
        )
    )
    ap.add_argument("--base", type=Path, required=True, help="Official stock .tdf file (blocks 4.3.0 / 4.3.1)")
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
        default=None,
        help="Target PMU App version (default: 124 on 5N/5N2/5D/5D3 [upgrades both stock v122 and legacy v123], 121 on Mini, 112 on 5C/Gen3/8D/B810n/B810i)",
    )
    args = ap.parse_args(argv)

    res = patch_tdf_file(args.base, args.out, power_on=args.power_on, version=args.version)
    pmu = res["pmu"]
    print(f"[PASS] Patched {res['model']} ({res['vx_tag']}, {res['vx_size']:,} B) -> {args.out} ({res['out_size']:,} B)")
    print(
        f"  Immortal PMU : {pmu['family']} App_v{pmu['stock_version']} -> App_v{pmu['version']} "
        f"(UART 'V'=0x{pmu['uart_v_imm']:04X}), power_on={pmu['power_on']}, App CRC=0x{pmu['app_crc']:04X}"
    )
    print(f"  writeInfoC   : neutralized @ 0x{pmu['write_info_c_addr']:04X} ({len(res['srec_offsets'])} S1 lines patched)")
    print(f"  coldBootCheck: overridden  @ 0x{pmu['cold_boot_addr']:04X} (power_on={pmu['power_on']}, ignores frozen Flash Info C!)")
    print(f"  sendPmuVerCmd: patched {len(res['patched_movs'])}x mov r3 -> #0x{pmu['version']:02X} at {[hex(o) for o, _ in res['patched_movs']]}")
    print("  TDIH Header  : IEEE CRC-32 + imageKey=0x18812005 VERIFIED OK!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
