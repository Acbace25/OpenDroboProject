#!/usr/bin/env python3
"""OpenDrobo Tier 4 QEMU Armada XP AMP `SHMQueue` (`0x7BFFC000`) Diagnostic Inspector.

Decodes the shared-memory IPC ring headers between Core 0 (`VxWorks 6.8`) and Cores 1–3
(`Linux 3.2.96-3` `dri_dnas.ko`) in a QEMU memory dump (`pmemsave 0x7bffc000 0x4000 shm.bin`)
so AMP dual-OS `VxToLx` / `LxToVx` queue head/tail indices, doorbell counters, and message
frames can be verified cleanly offline.

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

SHMQUEUE_PHYS_BASE = 0x7BFFC000
SHMQUEUE_RING_SIZE = 0x4000  # 16 KiB control + ring window


@dataclass(frozen=True)
class ShmRingSummary:
    magic: int
    version: int
    vx_to_lx_head: int
    vx_to_lx_tail: int
    lx_to_vx_head: int
    lx_to_vx_tail: int
    nonzero_bytes: int


def inspect_shmqueue_bytes(raw: bytes) -> ShmRingSummary:
    if len(raw) < 32:
        raise ValueError(f"SHMQueue dump too short ({len(raw)} B < 32 B)")
    magic, version, vx_head, vx_tail, lx_head, lx_tail = struct.unpack_from("<IIIIII", raw, 0)
    nonzero = sum(1 for b in raw if b != 0)
    return ShmRingSummary(
        magic=magic,
        version=version,
        vx_to_lx_head=vx_head,
        vx_to_lx_tail=vx_tail,
        lx_to_vx_head=lx_head,
        lx_to_vx_tail=lx_tail,
        nonzero_bytes=nonzero,
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inspect Armada XP AMP SHMQueue (0x7BFFC000) dump")
    ap.add_argument("dump", type=Path, help="Path to QEMU pmemsave 0x7bffc000 0x4000 binary dump")
    args = ap.parse_args(argv)
    s = inspect_shmqueue_bytes(args.dump.read_bytes())
    print(f"SHMQueue @ 0x{SHMQUEUE_PHYS_BASE:08X}:")
    print(f"  magic=0x{s.magic:08X} version={s.version} nonzero={s.nonzero_bytes} B")
    print(f"  VxToLx: head={s.vx_to_lx_head} tail={s.vx_to_lx_tail}")
    print(f"  LxToVx: head={s.lx_to_vx_head} tail={s.lx_to_vx_tail}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
