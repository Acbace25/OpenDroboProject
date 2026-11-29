#!/usr/bin/env python3
"""Zero-dependency ARM32 (A32) ELF disassembler & symbol inspector for Drobo firmware.

Allows reproducing every `runesa.vxe` / `vxWorks` reverse-engineering proof in
`docs/beyondraid/reverse-engineering-methodology.md` using only Python stdlib.

Examples:
    python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe \
        --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --search CATEntry

    python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe \
        --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --symbol _ZNK8CATEntry4DumpERSo
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

COND = ["eq", "ne", "cs", "cc", "mi", "pl", "vs", "vc", "hi", "ls", "ge", "lt", "gt", "le", "", "nv"]
REGS = [f"r{i}" for i in range(13)] + ["sp", "lr", "pc"]
DP_OPS = ["and", "eor", "sub", "rsb", "add", "adc", "sbc", "rsc", "tst", "teq", "cmp", "cmn", "orr", "mov", "bic", "mvn"]
SHIFTS = ["lsl", "lsr", "asr", "ror"]


def load_elf_segments(data: bytes) -> list[tuple[int, int, int]]:
    """Return list of `(vaddr_start, vaddr_end, file_offset)` for PT_LOAD segments."""
    if data[:4] != b"\x7fELF" or data[4] != 1 or data[5] != 1:
        raise ValueError("Expected 32-bit little-endian ELF")
    e_phoff, = struct.unpack_from("<I", data, 28)
    e_phentsize, e_phnum = struct.unpack_from("<HH", data, 42)
    segs: list[tuple[int, int, int]] = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        p_type, p_offset, p_vaddr, _p_paddr, p_filesz, _memsz, _flags, _align = struct.unpack_from(
            "<8I", data, off
        )
        if p_type == 1:  # PT_LOAD
            segs.append((p_vaddr, p_vaddr + p_filesz, p_offset))
    return segs


def vaddr_to_off(segs: list[tuple[int, int, int]], va: int) -> int | None:
    for start, end, off in segs:
        if start <= va < end:
            return off + (va - start)
    return None


def read_cstr(data: bytes, segs: list[tuple[int, int, int]], va: int, max_len: int = 120) -> str | None:
    off = vaddr_to_off(segs, va)
    if off is None:
        return None
    end = data.find(b"\x00", off, min(len(data), off + max_len))
    if end == -1:
        end = min(len(data), off + max_len)
    raw = data[off:end]
    if raw and all(32 <= b < 127 or b in (9, 10, 13) for b in raw):
        return raw.decode("ascii")
    return None


def _ror32(val: int, n: int) -> int:
    n &= 31
    return ((val >> n) | (val << (32 - n))) & 0xFFFFFFFF


def disasm_arm32(
    w: int,
    pc: int,
    sym_by_addr: dict[int, str],
    data: bytes,
    segs: list[tuple[int, int, int]],
) -> str:
    """Decode one 32-bit ARM (A32) instruction with symbol and string-literal annotations."""
    cond_i = (w >> 28) & 0xF
    cond = COND[cond_i]
    if cond_i == 0xF:
        return f".word 0x{w:08x}"
    op = (w >> 25) & 7

    # Branch / Branch with Link (B / BL)
    if op == 5:
        link = (w >> 24) & 1
        imm = w & 0xFFFFFF
        if imm & 0x800000:
            imm -= 0x1000000
        target = (pc + 8 + (imm << 2)) & 0xFFFFFFFF
        name = sym_by_addr.get(target, "")
        mn = "bl" if link else "b"
        return f"{mn}{cond} 0x{target:08x}" + (f"  ; {name}" if name else "")

    # BX
    if (w & 0x0FFFFFF0) == 0x012FFF10:
        return f"bx{cond} {REGS[w & 0xF]}"

    # MUL / MLA
    if (w & 0x0FC000F0) == 0x00000090:
        acc = (w >> 21) & 1
        rd = (w >> 16) & 0xF
        rn = (w >> 12) & 0xF
        rs = (w >> 8) & 0xF
        rm = w & 0xF
        if acc:
            return f"mla{cond} {REGS[rd]}, {REGS[rm]}, {REGS[rs]}, {REGS[rn]}"
        return f"mul{cond} {REGS[rd]}, {REGS[rm]}, {REGS[rs]}"

    # Halfword / signed byte / doubleword transfer
    if op == 0 and (w & 0x90) == 0x90 and (w & 0x60) != 0:
        P, U, I, W, L = (w >> 24) & 1, (w >> 23) & 1, (w >> 22) & 1, (w >> 21) & 1, (w >> 20) & 1
        rn, rd, sh = (w >> 16) & 0xF, (w >> 12) & 0xF, (w >> 5) & 3
        mn_map = {(1, 1): "ldrh", (1, 2): "ldrsb", (1, 3): "ldrsh", (0, 1): "strh", (0, 2): "ldrd", (0, 3): "strd"}
        mn = mn_map.get((L, sh), f"hw{L}_{sh}")
        sign = "" if U else "-"
        if I:
            imm = (((w >> 8) & 0xF) << 4) | (w & 0xF)
            addr = f"[{REGS[rn]}, #{sign}0x{imm:x}]" if P else f"[{REGS[rn]}], #{sign}0x{imm:x}"
        else:
            rm = w & 0xF
            addr = f"[{REGS[rn]}, {sign}{REGS[rm]}]" if P else f"[{REGS[rn]}], {sign}{REGS[rm]}"
        if P and W:
            addr += "!"
        return f"{mn}{cond} {REGS[rd]}, {addr}"

    # MOVW / MOVT
    if (w & 0x0FB00000) == 0x03000000:
        is_t = (w >> 22) & 1
        rd = (w >> 12) & 0xF
        imm = (((w >> 16) & 0xF) << 12) | (w & 0xFFF)
        return f"{'movt' if is_t else 'movw'}{cond} {REGS[rd]}, #0x{imm:04x}"

    # Data processing
    if op in (0, 1):
        opcode = (w >> 21) & 0xF
        S = (w >> 20) & 1
        rn, rd = (w >> 16) & 0xF, (w >> 12) & 0xF
        if op == 1:
            imm = _ror32(w & 0xFF, ((w >> 8) & 0xF) * 2)
            op2 = f"#0x{imm:x}"
        else:
            rm = w & 0xF
            stype = (w >> 5) & 3
            if (w >> 4) & 1:
                rs = (w >> 8) & 0xF
                op2 = f"{REGS[rm]}, {SHIFTS[stype]} {REGS[rs]}"
            else:
                sh = (w >> 7) & 0x1F
                if sh == 0 and stype == 0:
                    op2 = REGS[rm]
                elif sh == 0 and stype in (1, 2):
                    op2 = f"{REGS[rm]}, {SHIFTS[stype]} #32"
                elif sh == 0 and stype == 3:
                    op2 = f"{REGS[rm]}, rrx"
                else:
                    op2 = f"{REGS[rm]}, {SHIFTS[stype]} #{sh}"
        mn = DP_OPS[opcode] + ("s" if (S and opcode not in (8, 9, 10, 11)) else "") + cond
        if opcode in (13, 15):
            return f"{mn} {REGS[rd]}, {op2}"
        if opcode in (8, 9, 10, 11):
            return f"{mn} {REGS[rn]}, {op2}"
        return f"{mn} {REGS[rd]}, {REGS[rn]}, {op2}"

    # Single data transfer (LDR/STR/LDRB/STRB)
    if op in (2, 3):
        I, P, U, B, W, L = (
            (w >> 25) & 1, (w >> 24) & 1, (w >> 23) & 1,
            (w >> 22) & 1, (w >> 21) & 1, (w >> 20) & 1,
        )
        rn, rd = (w >> 16) & 0xF, (w >> 12) & 0xF
        mn = ("ldr" if L else "str") + ("b" if B else "") + cond
        sign = "" if U else "-"
        note = ""
        if not I:
            imm = w & 0xFFF
            if rn == 15 and P and L and not B:
                lit_va = pc + 8 + (imm if U else -imm)
                off = vaddr_to_off(segs, lit_va)
                if off is not None and off + 4 <= len(data):
                    val, = struct.unpack_from("<I", data, off)
                    s = read_cstr(data, segs, val)
                    sym = sym_by_addr.get(val)
                    extra = f" -> {sym}" if sym else (f" -> {s!r}" if s else "")
                    note = f"  ; =0x{val:08x}{extra}"
            addr = f"[{REGS[rn]}, #{sign}0x{imm:x}]" if P else f"[{REGS[rn]}], #{sign}0x{imm:x}"
        else:
            rm = w & 0xF
            sh = (w >> 7) & 0x1F
            stype = (w >> 5) & 3
            rm_s = REGS[rm] if (sh == 0 and stype == 0) else f"{REGS[rm]}, {SHIFTS[stype]} #{sh}"
            addr = f"[{REGS[rn]}, {sign}{rm_s}]" if P else f"[{REGS[rn]}], {sign}{rm_s}"
        if P and W:
            addr += "!"
        return f"{mn} {REGS[rd]}, {addr}{note}"

    # Block transfer (LDM/STM/PUSH/POP)
    if op == 4:
        P, U, W, L = (w >> 24) & 1, (w >> 23) & 1, (w >> 21) & 1, (w >> 20) & 1
        rn = (w >> 16) & 0xF
        rlist = [REGS[i] for i in range(16) if (w >> i) & 1]
        mode = {(0, 0): "da", (0, 1): "ia", (1, 0): "db", (1, 1): "ib"}[(P, U)]
        if rn == 13 and W and not L and P and not U:
            return f"push{cond} {{{', '.join(rlist)}}}"
        if rn == 13 and W and L and not P and U:
            return f"pop{cond} {{{', '.join(rlist)}}}"
        return f"{'ldm' if L else 'stm'}{mode}{cond} {REGS[rn]}{'!' if W else ''}, {{{', '.join(rlist)}}}"

    return f".word 0x{w:08x}"


def _load_symbols(sym_path: Path) -> tuple[dict[int, str], dict[str, tuple[int, int]]]:
    raw = json.loads(sym_path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and "symbols" in raw:
        raw = raw["symbols"]
    by_addr: dict[int, str] = {}
    by_name: dict[str, tuple[int, int]] = {}
    for s in raw:
        addr = s.get("value") or s.get("addr") or 0
        if isinstance(addr, str):
            addr = int(addr, 16)
        sz = s.get("size", 0)
        if isinstance(sz, str):
            sz = int(sz, 16)
        name = s.get("name", "")
        if addr and name and addr not in by_addr:
            by_addr[addr] = name
        if name and addr:
            by_name[name] = (addr, sz)
    return by_addr, by_name


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-dependency ARM32 ELF disassembler for Drobo firmware")
    ap.add_argument("--elf", required=True, type=Path, help="Path to ARM32 ELF (e.g. runesa.vxe)")
    ap.add_argument("--symbols", required=True, type=Path, help="Path to symbols JSON from dump_elf_symbols.py")
    ap.add_argument("--search", help="List symbols whose name contains this substring")
    ap.add_argument("--symbol", action="append", default=[], help="Exact symbol name to disassemble (repeatable)")
    ap.add_argument("--addr", type=lambda x: int(x, 0), help="Disassemble starting at raw virtual address")
    ap.add_argument("--bytes", type=lambda x: int(x, 0), default=256, help="Bytes to disassemble for --addr / cap")
    args = ap.parse_args()

    data = args.elf.read_bytes()
    segs = load_elf_segments(data)
    by_addr, by_name = _load_symbols(args.symbols)

    if args.search:
        hits = [(addr, sz, name) for name, (addr, sz) in by_name.items() if args.search in name]
        for addr, sz, name in sorted(hits):
            print(f"  0x{addr:08x} ({sz:5d} B)  {name}")
        print(f"({len(hits)} matching symbols)")

    for name in args.symbol:
        if name not in by_name:
            print(f"[NOT FOUND] {name}")
            continue
        addr, sz = by_name[name]
        lim = sz if sz > 0 else args.bytes
        print(f"\n=== {name} @ 0x{addr:08x} ({lim} B) ===")
        off = vaddr_to_off(segs, addr)
        if off is None:
            print("  (address not in PT_LOAD segment)")
            continue
        for i in range(0, lim, 4):
            w, = struct.unpack_from("<I", data, off + i)
            print(f"  0x{addr + i:08x}: {w:08x}  {disasm_arm32(w, addr + i, by_addr, data, segs)}")

    if args.addr is not None:
        print(f"\n=== 0x{args.addr:08x} ({args.bytes} B) ===")
        off = vaddr_to_off(segs, args.addr)
        if off is not None:
            for i in range(0, args.bytes, 4):
                w, = struct.unpack_from("<I", data, off + i)
                print(f"  0x{args.addr + i:08x}: {w:08x}  {disasm_arm32(w, args.addr + i, by_addr, data, segs)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
