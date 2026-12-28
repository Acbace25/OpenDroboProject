"""Strictly read-only Drobo B800fs / ProFS full 64 MiB Spansion CFI NOR flash dumper.

On Drobo B800fs (Marvell MV78200, Linux 2.6.22.18), Linux's stock mtdparts only exposes
the active bank (mtd0=kernel 3M, mtd1=root_fs 21M, mtd2=var 2M), leaving U-Boot 1.1.4,
the U-Boot environment, factory 0xBEEFCAFE tokens, TFFS, and the inactive 2nd firmware
bank unmapped. Meanwhile, 32-bit BusyBox `dd if=/dev/mem` cannot seek past 2 GiB
(0xF8000000 wraps signed 32-bit off_t).

This tool builds a 296-byte zero-dependency static ARMv5TE Linux EABI ELF binary that
opens `/dev/mem` strictly O_RDONLY and calls `mmap2(PROT_READ, MAP_SHARED)` across
0xF8000000..0xFBFFFFFF (all 64 MiB of Spansion S29GL512P11TFI01 CFI NOR) in 1 MiB
chunks, streaming all 67,108,864 bytes to stdout with ZERO flash writes and ZERO reboot.

Works over EITHER:
  1. Zero-teardown Dropbear SSH (devices/drobo-b800fs/access/ by @iGino) — no teardown!
  2. Live J3 UART1 root shell (`#`) + built-in `/usr/bin/nc` (serve mode).

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import socket
import struct
import threading
from pathlib import Path

BASE_VADDR = 0x00010000
EHDR_SIZE = 52
PHDR_SIZE = 32
CODE_OFF = EHDR_SIZE + PHDR_SIZE  # 0x54
CODE_VADDR = BASE_VADDR + CODE_OFF


def build_arm_nor_dumper_elf() -> bytes:
    """Assemble the 296-byte strictly read-only ARMv5TE EABI `/dev/mem` NOR dumper ELF."""
    insns: list[int] = []

    def emit(word: int) -> None:
        insns.append(word)

    idx_adr_path = len(insns); emit(0)            # ADR r0, "/dev/mem"
    emit(0xE3A01000)                              # MOV r1, #0 (O_RDONLY)
    emit(0xE3A02000)                              # MOV r2, #0
    emit(0xE3A07005)                              # MOV r7, #5 (sys_open)
    emit(0xEF000000)                              # SWI #0
    emit(0xE3500000)                              # CMP r0, #0
    idx_blt_open = len(insns); emit(0)            # BLT fail
    emit(0xE1A08000)                              # MOV r8, r0 (fd)

    emit(0xE3A09AF8)                              # MOV r9,  #0x000F8000 (0xF8000000 >> 12)
    emit(0xE3A0AAFC)                              # MOV r10, #0x000FC000 (0xFC000000 >> 12)
    emit(0xE3A0B601)                              # MOV r11, #0x00100000 (1 MiB chunk)

    idx_chunk_loop = len(insns)
    emit(0xE159000A)                              # CMP r9, r10
    idx_bhs_done = len(insns); emit(0)            # BHS done

    emit(0xE3A00000)                              # MOV r0, #0 (addr=NULL)
    emit(0xE1A0100B)                              # MOV r1, r11 (len=1 MiB)
    emit(0xE3A02001)                              # MOV r2, #1 (PROT_READ)
    emit(0xE3A03001)                              # MOV r3, #1 (MAP_SHARED)
    emit(0xE1A04008)                              # MOV r4, r8 (fd)
    emit(0xE1A05009)                              # MOV r5, r9 (pgoff)
    emit(0xE3A070C0)                              # MOV r7, #192 (sys_mmap2)
    emit(0xEF000000)                              # SWI #0
    emit(0xE3700A01)                              # CMN r0, #0x1000 (errno check)
    idx_bhs_mmap = len(insns); emit(0)            # BHS fail

    emit(0xE1A04000)                              # MOV r4, r0 (mapped base)
    emit(0xE1A05000)                              # MOV r5, r0 (write cursor)
    emit(0xE1A0600B)                              # MOV r6, r11 (remaining)

    idx_write_loop = len(insns)
    emit(0xE3560000)                              # CMP r6, #0
    idx_beq_unmap = len(insns); emit(0)           # BEQ do_unmap
    emit(0xE3A00001)                              # MOV r0, #1 (stdout)
    emit(0xE1A01005)                              # MOV r1, r5
    emit(0xE1A02006)                              # MOV r2, r6
    emit(0xE3A07004)                              # MOV r7, #4 (sys_write)
    emit(0xEF000000)                              # SWI #0
    emit(0xE3500000)                              # CMP r0, #0
    idx_ble_fail = len(insns); emit(0)            # BLE fail
    emit(0xE0855000)                              # ADD r5, r5, r0
    emit(0xE0466000)                              # SUB r6, r6, r0
    idx_b_write = len(insns); emit(0)             # B write_loop

    idx_do_unmap = len(insns)
    emit(0xE1A00004)                              # MOV r0, r4
    emit(0xE1A0100B)                              # MOV r1, r11
    emit(0xE3A0705B)                              # MOV r7, #91 (sys_munmap)
    emit(0xEF000000)                              # SWI #0
    emit(0xE2899C01)                              # ADD r9, r9, #0x100 (+1 MiB pages)
    idx_b_chunk = len(insns); emit(0)             # B chunk_loop

    idx_done = len(insns)
    emit(0xE3A00000)                              # MOV r0, #0
    emit(0xE3A07001)                              # MOV r7, #1 (sys_exit)
    emit(0xEF000000)                              # SWI #0

    idx_fail = len(insns)
    emit(0xE3A00001)                              # MOV r0, #1
    emit(0xE3A07001)                              # MOV r7, #1 (sys_exit)
    emit(0xEF000000)                              # SWI #0

    idx_path = len(insns)
    path_bytes = b"/dev/mem\x00\x00\x00\x00"

    def patch_b(src_idx: int, dst_idx: int, cond: int) -> None:
        rel = (dst_idx - src_idx - 2) & 0xFFFFFF
        insns[src_idx] = (cond << 28) | 0x0A000000 | rel

    adr_imm = (idx_path - idx_adr_path - 2) * 4
    insns[idx_adr_path] = 0xE28F0000 | adr_imm
    patch_b(idx_blt_open, idx_fail, 0xB)
    patch_b(idx_bhs_done, idx_done, 0x2)
    patch_b(idx_bhs_mmap, idx_fail, 0x2)
    patch_b(idx_beq_unmap, idx_do_unmap, 0x0)
    patch_b(idx_ble_fail, idx_fail, 0xD)
    patch_b(idx_b_write, idx_write_loop, 0xE)
    patch_b(idx_b_chunk, idx_chunk_loop, 0xE)

    code_blob = b"".join(struct.pack("<I", w) for w in insns) + path_bytes
    total_size = CODE_OFF + len(code_blob)

    ehdr = struct.pack(
        "<16sHHIIIIIHHHHHH",
        b"\x7fELF\x01\x01\x01\x00" + b"\x00" * 8,
        2, 40, 1, CODE_VADDR, EHDR_SIZE, 0, 0x04000002,
        EHDR_SIZE, PHDR_SIZE, 1, 0, 0, 0,
    )
    phdr = struct.pack(
        "<IIIIIIII",
        1, 0, BASE_VADDR, BASE_VADDR, total_size, total_size, 5, 0x1000,
    )
    return ehdr + phdr + code_blob


def verify_nor_image(nor_path: Path) -> None:
    """Inspect a saved 64 MiB B800fs CFI NOR dump and print verified regions."""
    raw = nor_path.read_bytes()
    print(f"\n=== B800fs 64 MiB Spansion CFI NOR Verification ({nor_path.name}) ===")
    print(f"  Size   : {len(raw):,} bytes ({len(raw) / (1024 * 1024):.2f} MiB)")
    print(f"  MD5    : {hashlib.md5(raw).hexdigest()}")
    print(f"  SHA256 : {hashlib.sha256(raw).hexdigest()}")
    if len(raw) != 64 * 1024 * 1024:
        print("  [WARN] Expected exact 67,108,864 bytes (64 MiB)!")
        return

    m1 = raw[0x20010:0x20020].split(b"\x00")[0].decode("ascii", errors="replace")
    m2 = raw[0x40010:0x40020].split(b"\x00")[0].decode("ascii", errors="replace")
    print(f"  0x00020000 (Header 1 TDIH) : {raw[0x20008:0x2000C]!r} model={m1!r}")
    print(f"  0x00040000 (Header 2 TDIH) : {raw[0x40008:0x4000C]!r} model={m2!r}")
    print(f"  0x000A0000 (TDUB Layout)   : {raw[0xA0000:0xA0004]!r} ver=0x{struct.unpack_from('>I', raw, 0xA0004)[0]:X}")

    magic, count, _, hdr_sz = struct.unpack_from("<IIII", raw, 0xC0000)
    print(f"  0x000C0000 (Board Tokens)  : magic=0x{magic:08X}, count={count}")
    if magic == 0xBEEFCAFE and count <= 16:
        pos = 0xC0000 + hdr_sz
        for i in range(count):
            tid, tlen = struct.unpack_from("<II", raw, pos)
            tdata = raw[pos + 8 : pos + 8 + tlen]
            print(f"    Token id=0x{tid:X}: {tdata.decode('ascii', errors='replace')}")
            pos += 8 + tlen

    for label, off in [("Bank #1 LXKI", 0x100000), ("Bank #2 LXKI", 0x1DC0000)]:
        u_magic = raw[off : off + 4].hex()
        u_name = raw[off + 32 : off + 64].split(b"\x00")[0].decode("ascii", errors="replace")
        print(f"  0x{off:07X} ({label:12s}) : magic={u_magic} name={u_name!r}")

    ub_off = raw.find(b"U-Boot 1.1.4")
    if ub_off >= 0:
        print(f"  U-Boot 1.1.4 string        : file+0x{ub_off:07X} (phys 0x{0xF8000000 + ub_off:08X})")


def serve_and_receive(out_path: Path, bin_port: int, recv_port: int) -> int:
    elf = build_arm_nor_dumper_elf()

    def _serve_elf() -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", bin_port))
        s.listen(5)
        print(f"[{bin_port}] Serving 296-byte ARMv5TE dump_nor ELF...")
        while True:
            conn, addr = s.accept()
            print(f"[{bin_port}] Sent helper ({len(elf)} B) to {addr[0]}:{addr[1]}")
            conn.sendall(elf)
            conn.close()

    threading.Thread(target=_serve_elf, daemon=True).start()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", recv_port))
    srv.listen(1)
    print(f"[{recv_port}] Waiting for 64 MiB NOR stream -> {out_path}")
    print("\nRun these 3 lines on the B800fs root shell (`#` via J3 UART or SSH):")
    print(f"  nc <THIS_PC_IP> {bin_port} > /tmp/dump_nor")
    print("  chmod +x /tmp/dump_nor")
    print(f"  /tmp/dump_nor | nc <THIS_PC_IP> {recv_port}\n")

    conn, addr = srv.accept()
    print(f"[{recv_port}] Connected from {addr[0]}:{addr[1]} — streaming 64 MiB...")
    total = 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("wb") as f:
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
            if total % (8 * 1024 * 1024) < 65536:
                print(f"  Received {total / (1024 * 1024):.1f} MiB...", flush=True)
    conn.close()
    srv.close()
    verify_nor_image(out_path)
    return 0 if total == 64 * 1024 * 1024 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Zero-teardown strictly read-only Drobo B800fs 64 MiB CFI NOR flash dumper."
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_emit = sub.add_parser("emit-elf", help="Write the 296-byte ARMv5TE helper ELF to disk (for scp/SSH).")
    p_emit.add_argument("-o", "--out", default="dump_nor_b800fs", help="Output ELF path")

    p_srv = sub.add_parser("serve", help="Serve helper ELF over TCP and receive the 64 MiB NOR stream.")
    p_srv.add_argument("-o", "--out", default="B800fs_full_64MB_NOR.bin", help="Output 64 MiB NOR image path")
    p_srv.add_argument("--bin-port", type=int, default=9998)
    p_srv.add_argument("--recv-port", type=int, default=9999)

    p_ver = sub.add_parser("verify", help="Verify an existing 64 MiB B800fs NOR dump.")
    p_ver.add_argument("image", help="Path to 64 MiB NOR .bin dump")

    args = ap.parse_args(argv)
    if args.cmd == "emit-elf":
        elf = build_arm_nor_dumper_elf()
        out = Path(args.out)
        out.write_bytes(elf)
        print(f"Wrote {out} ({len(elf)} bytes, SHA256={hashlib.sha256(elf).hexdigest()})")
        print(f"Base64: {base64.b64encode(elf).decode()}")
        return 0
    if args.cmd == "serve":
        return serve_and_receive(Path(args.out), args.bin_port, args.recv_port)
    if args.cmd == "verify":
        verify_nor_image(Path(args.image))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
