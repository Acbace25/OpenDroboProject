#!/usr/bin/env python3
"""Zero-dependency ARM32 ELF32 section, symbol, and class-index dumper.

Works cleanly on unstripped Drobo 5N/5N2 binaries (`runesa.vxe` and `vxWorks`)
using only the Python standard library.

Usage:
    python dump_elf_symbols.py runesa.vxe --filter ZoneManager --demangle
    python dump_elf_symbols.py runesa.vxe --export-json devices/drobo-5n/firmware/4.2.1/runesa_symbols.json
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
import struct


STT_NAMES = {
    0: "NOTYPE",
    1: "OBJECT",
    2: "FUNC",
    3: "SECTION",
    4: "FILE",
    5: "COMMON",
    6: "TLS",
}


@dataclass(frozen=True)
class ElfSection:
    index: int
    name: str
    sh_type: int
    sh_flags: int
    sh_addr: int
    sh_offset: int
    sh_size: int
    sh_link: int


@dataclass(frozen=True)
class ElfSymbol:
    name: str
    demangled_hint: str
    value: int
    size: int
    sym_type: str
    shndx: int
    section_name: str
    file_offset: int | None


def read_cstr(buf: bytes, off: int) -> str:
    end = buf.find(b"\x00", off)
    if end == -1:
        end = len(buf)
    return buf[off:end].decode("ascii", errors="replace")


def simple_itanium_hint(mangled: str) -> str:
    """Lightweight, zero-dependency Itanium C++ name hint extractor (Class::Method)."""
    if not mangled.startswith("_Z"):
        return mangled
    # Extract length-prefixed identifiers from _ZN...E or _ZNK...E
    s = mangled[2:]
    if s.startswith("TV"):
        s = s[2:]
        prefix = "vtable for "
    elif s.startswith("TI"):
        s = s[2:]
        prefix = "typeinfo for "
    else:
        prefix = ""

    parts: list[str] = []
    i = 0
    if s.startswith("NK"):
        i = 2
    elif s.startswith("N"):
        i = 1
    while i < len(s):
        m = re.match(r"(\d+)", s[i:])
        if m:
            n = int(m.group(1))
            start = i + len(m.group(1))
            parts.append(s[start : start + n])
            i = start + n
        elif s[i : i + 2] in ("C1", "C2", "C3"):
            parts.append(parts[-1] if parts else "ctor")
            i += 2
            break
        elif s[i : i + 2] in ("D0", "D1", "D2"):
            parts.append("~" + (parts[-1] if parts else "dtor"))
            i += 2
            break
        elif s[i] == "E":
            break
        else:
            break
    if parts:
        return prefix + "::".join(parts)
    return mangled


def parse_elf32(path: Path) -> tuple[list[ElfSection], list[ElfSymbol]]:
    data = path.read_bytes()
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise ValueError(f"{path} is not a 32-bit Little-Endian ELF")

    e_shoff = struct.unpack_from("<I", data, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", data, 46)

    shstr_off = struct.unpack_from("<I", data, e_shoff + e_shstrndx * e_shentsize + 16)[0]
    sections: list[ElfSection] = []
    for idx in range(e_shnum):
        off = e_shoff + idx * e_shentsize
        sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link = struct.unpack_from(
            "<IIIIIII", data, off
        )
        sections.append(
            ElfSection(idx, read_cstr(data, shstr_off + sh_name), sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link)
        )

    symbols: list[ElfSymbol] = []
    for sec in sections:
        if sec.sh_type != 2:  # SHT_SYMTAB
            continue
        strtab = sections[sec.sh_link]
        count = sec.sh_size // 16
        for i in range(count):
            o = sec.sh_offset + i * 16
            st_name, st_value, st_size, st_info, _st_other, st_shndx = struct.unpack_from("<IIIBBH", data, o)
            if st_name == 0:
                continue
            name = read_cstr(data, strtab.sh_offset + st_name)
            sym_type = STT_NAMES.get(st_info & 0xF, str(st_info & 0xF))
            sec_name = sections[st_shndx].name if st_shndx < len(sections) else f"SHN_{st_shndx}"
            file_off: int | None = None
            if st_shndx < len(sections):
                target_sec = sections[st_shndx]
                if target_sec.sh_type != 8 and st_value >= target_sec.sh_addr:
                    file_off = target_sec.sh_offset + (st_value - target_sec.sh_addr)
            symbols.append(
                ElfSymbol(name, simple_itanium_hint(name), st_value, st_size, sym_type, st_shndx, sec_name, file_off)
            )
    return sections, symbols


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect ARM32 ELF sections and symbols (runesa.vxe / vxWorks).")
    parser.add_argument("elf", type=Path, help="Path to ELF binary")
    parser.add_argument("--sections", action="store_true", help="Print ELF section table")
    parser.add_argument("--filter", type=str, default=None, help="Case-insensitive regex filter on symbol name")
    parser.add_argument("--funcs-only", action="store_true", help="Show only FUNC symbols")
    parser.add_argument("--limit", type=int, default=200, help="Max symbols to print (default: 200)")
    parser.add_argument("--export-json", type=Path, default=None, help="Export full symbol table to JSON")
    args = parser.parse_args()

    sections, symbols = parse_elf32(args.elf)
    if args.sections:
        print(f"=== Sections ({len(sections)}) ===")
        for s in sections:
            print(f"  [{s.index:2d}] {s.name:<20s} type={s.sh_type:2d} addr=0x{s.sh_addr:08x} off=0x{s.sh_offset:08x} size={s.sh_size:10,d}")

    if args.export_json:
        args.export_json.parent.mkdir(parents=True, exist_ok=True)
        args.export_json.write_text(
            json.dumps({"sections": [asdict(s) for s in sections], "symbols": [asdict(s) for s in symbols]}, indent=2),
            encoding="utf-8",
        )
        print(f"Exported {len(symbols):,} symbols to {args.export_json}")

    pat = re.compile(args.filter, re.IGNORECASE) if args.filter else None
    matched = [
        s
        for s in symbols
        if (not args.funcs_only or s.sym_type == "FUNC")
        and (pat is None or pat.search(s.name) or pat.search(s.demangled_hint))
    ]
    print(f"Matched {len(matched):,} / {len(symbols):,} symbols:")
    for s in sorted(matched, key=lambda x: x.value)[: args.limit]:
        foff = f"0x{s.file_offset:08x}" if s.file_offset is not None else "    None  "
        print(f"  0x{s.value:08x} (file {foff}) {s.size:6d} {s.sym_type:<6s} {s.section_name:<10s} {s.demangled_hint}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
