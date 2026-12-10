"""CLI entry point for OpenBeyondRAID v1 (`python -m beyondraid.open_beyondraid`)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .nbd_rw import ReadWriteNbdServer
from .pool import OpenBeyondRaidPool


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m beyondraid.open_beyondraid",
        description="OpenBeyondRAID v1 (OBR1) — Clean-room Copy-on-Write mixed-size storage pool CLI.",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Format mixed-size disk images/devices into an OBR1 pool")
    p_create.add_argument("--redundancy", type=int, choices=[1, 2], default=1, help="1=SDR, 2=DDR (default: 1)")
    p_create.add_argument("--block-size", type=int, default=4096, help="Chunk block size in bytes (default: 4096)")
    p_create.add_argument("--virtual-size", type=int, default=None, help="Virtual LUN size in bytes (default: usable)")
    p_create.add_argument("disks", nargs="+", type=Path)

    p_insp = sub.add_parser("inspect", help="Inspect an OBR1 pool in any bay order")
    p_insp.add_argument("disks", nargs="+", type=Path)

    p_add = sub.add_parser("add-disk", help="Join a new disk into an existing OBR1 pool")
    p_add.add_argument("--new-disk", required=True, type=Path)
    p_add.add_argument("disks", nargs="+", type=Path)

    p_rel = sub.add_parser("relayout", help="Crash-safe atomic live relayout between SDR (1) and DDR (2)")
    p_rel.add_argument("--redundancy", type=int, choices=[1, 2], required=True)
    p_rel.add_argument("disks", nargs="+", type=Path)

    p_reb = sub.add_parser("rebuild", help="Rebuild degraded or bit-rotted stripes onto surviving disks")
    p_reb.add_argument("disks", nargs="+", type=Path)

    p_scr = sub.add_parser("scrub", help="Verify CRC32C on every chunk and auto-heal bit-rot")
    p_scr.add_argument("--no-repair", action="store_true")
    p_scr.add_argument("disks", nargs="+", type=Path)

    p_nbd = sub.add_parser("serve-nbd", help="Serve the OBR1 pool as a live Read/Write NBD block device")
    p_nbd.add_argument("--host", default="127.0.0.1")
    p_nbd.add_argument("--port", type=int, default=10810)
    p_nbd.add_argument("--export-name", default="obr1")
    p_nbd.add_argument("--read-only", action="store_true")
    p_nbd.add_argument("disks", nargs="+", type=Path)

    args = ap.parse_args(argv)

    if args.cmd == "create":
        pool = OpenBeyondRaidPool.create(
            args.disks,
            redundancy=args.redundancy,
            block_size=args.block_size,
            virtual_size=args.virtual_size,
        )
        print(json.dumps(pool.summary(), indent=2))
        return 0

    pool = OpenBeyondRaidPool.open(args.disks)

    if args.cmd == "inspect":
        print(json.dumps(pool.summary(), indent=2))
        return 0
    if args.cmd == "add-disk":
        du = pool.add_disk(args.new_disk)
        print(f"[OK] Joined new disk {args.new_disk} as UUID {du}")
        print(json.dumps(pool.summary(), indent=2))
        return 0
    if args.cmd == "relayout":
        res = pool.relayout_redundancy(args.redundancy)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "rebuild":
        res = pool.rebuild_degraded()
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "scrub":
        res = pool.scrub(repair=not args.no_repair)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "serve-nbd":
        srv = ReadWriteNbdServer(
            pool,
            host=args.host,
            port=args.port,
            export_name=args.export_name,
            read_only=args.read_only,
            log_cb=print,
        )
        srv.start()
        print("Press Ctrl+C to flush and stop OpenBeyondRAID NBD server...")
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            print("\nStopping NBD server and flushing pool...")
            srv.stop()
            pool.flush()
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
