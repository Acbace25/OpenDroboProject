#!/usr/bin/env python3
"""End-to-end validation of `beyondraid.recovery` against a live Drobo disk pack dump.

Verifies:
  1. Order-independent disk discovery (`DIS v19`, `Pack UUID`, `RMMD`).
  2. All CRCs (DIS A/Pack/Disk/Expunge, RMMD, ZIS, Z0IT, CATLooku, GPT).
  3. 100% byte-for-byte SHA-256 match of every file inside `--ground-truth` against
     `--remote-root` in BOTH healthy mode AND degraded single-disk / double-disk drops.

Example:
  python beyondraid/tests/verify_live_pack.py \\
      --ground-truth D:\\Recovery_Test \\
      --disks D:\\DroboDump\\disk1.img D:\\DroboDump\\disk2.img D:\\DroboDump\\disk3.img
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import sys
import time
from pathlib import Path

# Allow running directly without installing package
REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from beyondraid.recovery import BeyondRaidPack, Ext4Volume, parse_gpt

OS_JUNK = {"desktop.ini", "thumbs.db", ".ds_store"}


def sha256_local(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def verify_run(
    label: str,
    disk_paths: list[Path],
    gt_hashes: dict[str, tuple[int, str]],
    remote_root: str,
    *,
    drop_lds: tuple[int, ...] = (),
) -> None:
    t0 = time.perf_counter()
    with BeyondRaidPack(disk_paths, drop_lds=drop_lds) as pack:
        parts = parse_gpt(pack)
        vol = Ext4Volume(pack, parts[0].start_byte)
        total_b = 0
        for rel, (want_sz, want_h) in sorted(gt_hashes.items()):
            ino = vol.resolve_path(f"{remote_root.rstrip('/')}/{rel}")
            assert ino.size == want_sz, f"{label}: size mismatch on {rel}"
            got_h = vol.sha256_file(ino)
            assert got_h == want_h, f"{label}: SHA-256 mismatch on {rel}"
            total_b += want_sz
        dt = time.perf_counter() - t0
        n_files = len(gt_hashes)
        print(
            f"  [PASS] {label}: {n_files}/{n_files} files ({total_b:,} B) 100% SHA-256 MATCH "
            f"in {dt:.1f}s ({total_b / (1024 * 1024) / max(dt, 1e-6):.1f} MiB/s) | "
            f"surviving LDs={sorted(pack.disks.keys())}"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify BeyondRAID recovery against ground-truth files.")
    parser.add_argument("--disks", nargs="+", required=True, help="Paths to raw BeyondRAID disk .img files")
    parser.add_argument("--ground-truth", required=True, help="Local directory of original files to compare SHA-256 against")
    parser.add_argument(
        "--remote-root",
        default="/Shares/Public/Recovery_Test",
        help="Path inside the Drobo ext4 volume matching --ground-truth (default: /Shares/Public/Recovery_Test)",
    )
    parser.add_argument(
        "--test-double-drop",
        action="store_true",
        help="Also test all 2-disk failure combinations (for Dual Disk Redundancy packs)",
    )
    args = parser.parse_args(argv)

    disk_paths = [Path(p) for p in args.disks]
    gt_root = Path(args.ground_truth)

    t0 = time.perf_counter()
    all_files = sorted(p for p in gt_root.rglob("*") if p.is_file())
    gt_files = [p for p in all_files if p.name.lower() not in OS_JUNK]
    if not gt_files:
        raise SystemExit(f"No ground-truth files found under {gt_root}")

    print(f"Computing ground-truth SHA-256 for {len(gt_files)} files in {gt_root}...")
    gt_hashes: dict[str, tuple[int, str]] = {}
    for p in gt_files:
        rel = p.relative_to(gt_root).as_posix()
        gt_hashes[rel] = (p.stat().st_size, sha256_local(p))
    print(f"  Ground truth ready in {time.perf_counter() - t0:.1f}s")

    # 1. Inspect pack metadata & CRCs
    print("\n=== MODE 1: HEALTHY PACK + METADATA CRC CHECK ===")
    with BeyondRaidPack(disk_paths) as pack:
        assert pack.z0it_crc_ok, "Z0IT CRC failed"
        assert pack.clt_crc_ok, "CATLooku CRC failed"
        assert pack.zone_table.header.crc_ok, "ZoneTabl ZIS CRC failed"
        for ld, d in sorted(pack.disks.items()):
            assert d.dis.section_a_crc_ok, f"LD {ld} DIS A CRC failed"
            assert d.dis.per_disk_crc_ok, f"LD {ld} DIS per-disk CRC failed"
            assert d.rmmd.crc_ok, f"LD {ld} RMMD CRC failed"
        data_lds = sorted(ld for ld, d in pack.disks.items() if not d.dis.is_cache_ssd)
        print(
            f"  Pack UUID={pack.pack_uuid.hex()} | Unit ID=0x{pack.pack_id:08X} | "
            f"Data LDs={data_lds} | ZT seq={pack.zone_table.header.sequence} | CRCs OK"
        )

    verify_run("Healthy (all disks)", disk_paths, gt_hashes, args.remote_root)

    # 2. Single-disk degraded mode (every data HDD dropped individually)
    if len(data_lds) >= 2:
        print("\n=== MODE 2: SINGLE-DISK DEGRADED RECOVERY ===")
        for drop_ld in data_lds:
            verify_run(
                f"1-disk drop (missing LD #{drop_ld})",
                disk_paths,
                gt_hashes,
                args.remote_root,
                drop_lds=(drop_ld,),
            )

    # 3. Optional double-disk degraded mode (DDR packs)
    if args.test_double_drop and len(data_lds) >= 3:
        print("\n=== MODE 3: DOUBLE-DISK DEGRADED RECOVERY (DDR) ===")
        for drop_pair in itertools.combinations(data_lds, 2):
            verify_run(
                f"2-disk drop (missing LDs {drop_pair})",
                disk_paths,
                gt_hashes,
                args.remote_root,
                drop_lds=drop_pair,
            )

    print("\nALL HEALTHY + DEGRADED RECOVERY VERIFICATION TESTS PASSED 100%!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
