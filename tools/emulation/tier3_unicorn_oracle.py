#!/usr/bin/env python3
"""OpenDrobo Emulation Tier 3 — ARM32 `runesa.vxe` Function Oracle (Unicorn Engine + Pure-Python ELF Verifier).

Loads any unpacked Drobo ARM32 `runesa.vxe` ELF (e.g., `5N 4.2.1` or `5D 4.2.3`), parses
its ELF32 `PT_LOAD` segments and `.symtab` C++ symbols with zero external dependencies,
and inspects or **live-executes** isolated BeyondRAID functions directly on ARM32 machine code!

Primary verification targets:
  - `DiskPackManager::understandLayout(unsigned int major, unsigned int minor)`
    -> Tests `(2, 18)` [5N], `(2, 19)` [5N2], `(0, 34)` [5D], `(0, 37)` [5D3], `(1, 15)` [iSCSI]
    -> Proves Stock siloing vs SuperCompatible universal acceptance (`mov r0, #1; bx lr`)!
  - `InLabMode()` -> Verifies stock gate vs Lab-Mode override!

Execution modes:
  - **Live Unicorn ARM32 Execution** (automatically used if `pip install unicorn` is installed):
    maps all `PT_LOAD` segments + synthetic stack into `UC_ARCH_ARM / UC_MODE_ARM` and
    executes the real unmodified ARM32 instructions!
  - **Pure-Python Zero-Dependency ELF Oracle** (always available everywhere):
    verifies ELF32 geometry, resolves exact virtual addresses & file offsets, decodes the
    ARM32 prologue (`mov r0, #1; bx lr` vs stock branch table), and verifies SuperCompatible
    patch integrity without needing any third-party packages.

Usage:
    python tools/emulation/tier3_unicorn_oracle.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import unicorn as uc  # type: ignore[import-not-found]
    import unicorn.arm_const as uc_arm  # type: ignore[import-not-found]
except ImportError:
    uc = None
    uc_arm = None

# Known SuperCompatible ARM32 universal acceptance prologue: `mov r0, #1; bx lr`
ARM32_RETURN_TRUE = bytes.fromhex("0100a0e31eff2fe1")


@dataclass(frozen=True)
class ElfSegment:
    vaddr: int
    offset: int
    filesz: int
    memsz: int
    flags: int


@dataclass(frozen=True)
class ElfSymbol:
    name: str
    vaddr: int
    size: int


class Arm32ElfImage:
    """Minimal zero-dependency ELF32 little-endian ARM loader & symbol table parser."""

    def __init__(self, raw: bytes) -> None:
        if len(raw) < 52 or raw[:4] != b"\x7fELF":
            raise ValueError("Not a valid ELF binary")
        if raw[4] != 1 or raw[5] != 1:
            raise ValueError("Expected 32-bit little-endian ELF (ELF32 LSB)")
        self.raw = raw
        e_machine, _e_ver, self.entry, e_phoff, e_shoff = struct.unpack_from("<HIIII", raw, 18)
        if e_machine != 40:  # EM_ARM
            raise ValueError(f"Expected EM_ARM (40), got e_machine={e_machine}")
        e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHHHH", raw, 42)

        self.segments: list[ElfSegment] = []
        for i in range(e_phnum):
            off = e_phoff + i * e_phentsize
            p_type, p_off, p_vaddr, _p_paddr, p_filesz, p_memsz, p_flags, _p_align = struct.unpack_from("<IIIIIIII", raw, off)
            if p_type == 1:  # PT_LOAD
                self.segments.append(ElfSegment(p_vaddr, p_off, p_filesz, p_memsz, p_flags))

        self.symbols: dict[str, ElfSymbol] = {}
        shdrs: list[tuple[int, int, int, int, int, int]] = []
        for i in range(e_shnum):
            off = e_shoff + i * e_shentsize
            sh_name, sh_type, _flags, sh_addr, sh_off, sh_size, sh_link, _info, _align, sh_entsize = struct.unpack_from("<IIIIIIIIII", raw, off)
            shdrs.append((sh_type, sh_off, sh_size, sh_link, sh_entsize, sh_addr))

        for sh_type, sh_off, sh_size, sh_link, sh_entsize, _sh_addr in shdrs:
            if sh_type == 2 and sh_entsize >= 16 and 0 <= sh_link < len(shdrs):  # SHT_SYMTAB
                _, str_off, str_size, _, _, _ = shdrs[sh_link]
                strtab = raw[str_off : str_off + str_size]
                count = sh_size // sh_entsize
                for idx in range(count):
                    so = sh_off + idx * sh_entsize
                    st_name, st_value, st_size, _st_info, _st_other, _st_shndx = struct.unpack_from("<IIIBBH", raw, so)
                    if st_name and st_value:
                        end = strtab.find(b"\x00", st_name)
                        name = strtab[st_name : end if end >= 0 else len(strtab)].decode("utf-8", "replace")
                        if name:
                            self.symbols[name] = ElfSymbol(name, st_value, st_size)

    def find_symbol_containing(self, needle: str) -> ElfSymbol | None:
        if needle in self.symbols:
            return self.symbols[needle]
        for name, sym in self.symbols.items():
            if needle in name:
                return sym
        return None

    def vaddr_to_bytes(self, vaddr: int, length: int) -> bytes:
        for seg in self.segments:
            if seg.vaddr <= vaddr < seg.vaddr + seg.filesz:
                rel = vaddr - seg.vaddr
                return self.raw[seg.offset + rel : seg.offset + rel + length]
        raise KeyError(f"Virtual address 0x{vaddr:08X} not in any PT_LOAD segment")


def run_understand_layout_oracle(elf_path: Path, cases: list[tuple[int, int]] | None = None) -> dict[str, Any]:
    """Inspect & (if Unicorn is installed) execute `DiskPackManager::understandLayout` on ARM32."""
    test_cases = cases or [(2, 18), (2, 19), (0, 34), (0, 37), (1, 15)]
    img = Arm32ElfImage(elf_path.read_bytes())
    sym = img.find_symbol_containing("understandLayout")
    if sym is None:
        raise ValueError(f"Symbol containing 'understandLayout' not found in {elf_path.name}")

    prologue = img.vaddr_to_bytes(sym.vaddr, 16)
    is_supercompat_patched = prologue[:8] == ARM32_RETURN_TRUE

    inlab_sym = img.find_symbol_containing("InLabMode")
    inlab_prologue = img.vaddr_to_bytes(inlab_sym.vaddr, 8).hex() if inlab_sym else ""

    unicorn_results: dict[str, int] = {}
    backend = "static-elf"
    if uc is not None and uc_arm is not None:
        backend = "unicorn-arm32"
        mu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
        mapped: set[int] = set()
        for seg in img.segments:
            page_start = seg.vaddr & ~0xFFF
            page_end = (seg.vaddr + max(seg.memsz, seg.filesz) + 0xFFF) & ~0xFFF
            for p in range(page_start, page_end, 0x1000):
                if p not in mapped:
                    mu.mem_map(p, 0x1000)
                    mapped.add(p)
            if seg.filesz:
                mu.mem_write(seg.vaddr, img.raw[seg.offset : seg.offset + seg.filesz])
        stack_base = 0x7F000000
        mu.mem_map(stack_base, 0x10000)
        sentinel_lr = 0x7FFE0000
        mu.mem_map(sentinel_lr, 0x1000)
        dummy_this = 0x7F002000

        for major, minor in test_cases:
            mu.reg_write(uc_arm.UC_ARM_REG_SP, stack_base + 0xE000)
            mu.reg_write(uc_arm.UC_ARM_REG_LR, sentinel_lr)
            # C++ member call: r0 = this, r1 = major, r2 = minor (or static r0=major, r1=minor)
            mu.reg_write(uc_arm.UC_ARM_REG_R0, dummy_this)
            mu.reg_write(uc_arm.UC_ARM_REG_R1, major)
            mu.reg_write(uc_arm.UC_ARM_REG_R2, minor)
            mu.emu_start(sym.vaddr, sentinel_lr, timeout=500_000, count=20_000)
            unicorn_results[f"{major}/{minor}"] = int(mu.reg_read(uc_arm.UC_ARM_REG_R0))

    return {
        "elf": elf_path.name,
        "backend": backend,
        "pt_load_segments": len(img.segments),
        "symbol_count": len(img.symbols),
        "understandLayout_symbol": sym.name,
        "understandLayout_vaddr": f"0x{sym.vaddr:08X}",
        "understandLayout_prologue": prologue[:8].hex(),
        "is_supercompatible_patched": is_supercompat_patched,
        "inLabMode_symbol": inlab_sym.name if inlab_sym else "",
        "inLabMode_prologue": inlab_prologue,
        "unicorn_results": unicorn_results,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Tier 3 ARM32 runesa.vxe Function Oracle (Unicorn + ELF Verifier)")
    ap.add_argument(
        "--elf",
        type=Path,
        default=Path("devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe"),
        help="Path to unpacked ARM32 runesa.vxe ELF",
    )
    args = ap.parse_args(argv)
    res = run_understand_layout_oracle(args.elf)
    print("=== OpenDrobo Tier 3 ARM32 runesa.vxe Function Oracle ===")
    for k, v in res.items():
        print(f"  {k:28s}: {v}")
    if res["backend"] == "static-elf":
        print("\nTip: Run `pip install unicorn` to enable live ARM32 CPU instruction execution in Unicorn Engine.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
