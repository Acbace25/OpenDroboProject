#!/usr/bin/env python3
"""OpenDrobo HDD Pending-Sector Healer (Replicating BeyondRAID DataScrubber).

Why drives "self-heal" inside a Drobo:
  When a hard drive hits a weak or marginal magnetic sector (SMART C5 Current
  Pending Sector / C6 Uncorrectable Sector), reading that LBA fails with an
  UNC read error. Hard drive firmware will NOT reallocate or refresh a pending
  sector on a read — it waits until the host WRITES new data to that exact LBA!

  Inside a Drobo, BeyondRAID's background `DataScrubber` catches the read error,
  reconstructs the missing block from parity/mirror redundancy, and issues:
      WriteData(LBA) -> Flush() -> ReadData(LBA)
  That single write forces the HDD firmware to either magnetically refresh the
  weak sector (clearing C5/C6 back to 0 with 05 Reallocated still 0 — as proven
  live on Acbace25's Hitachi HDP725050GLA360!) or transparently remap it to a
  factory spare sector (C5/C6 -> 0, 05 Reallocated +1).

This zero-dependency tool brings that exact `Write -> Flush -> Read-Verify`
healing cycle to any Windows/Linux PC, with strict safety guards:

  1. `scan` (100% READ-ONLY):
       Reads a drive or disk image in fast chunks (default 1 MiB) and bisects
       any unreadable chunk down to exact individual bad LBAs, optionally
       saving a GNU `ddrescue`-compatible mapfile (`--mapfile-out`).

  2. `heal-from-backup` (NON-DESTRUCTIVE REPAIR):
       Reads verified good sectors from a backup/clone (`--source`) and writes
       ONLY the listed bad LBAs (`--lba` or `--mapfile`) to `--target`,
       followed by `fsync()` + read-back byte verification.

  3. `wipe-and-heal` (SPARE/SCRATCH DRIVES ONLY — DESTRUCTIVE!):
       Writes zeros to targeted bad LBAs (or a specified range) + `fsync()` +
       read-back verification to force HDD firmware to clear/reallocate C5/C6
       pending sectors on spare drives before testing or reuse.
       Refuses OS boot drives (`PhysicalDrive0`, `/dev/sda`, `/dev/nvme0n1`)
       and requires explicit `--i-understand-data-will-be-erased`.

WARNING:
  - Always back up important data BEFORE attempting any sector writes.
  - On Windows, raw physical disk access (`\\\\.\\PhysicalDriveN`) requires an
    Administrator terminal, and volumes on the target drive should be offline
    or unmounted so Windows does not block raw sector writes.
  - If a drive's SMART 05 (Reallocated) or C5/C6 keeps climbing after healing,
    retire the drive immediately — physical media degradation is progressing.
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable

DEFAULT_SECTOR_SIZE = 512
DEFAULT_CHUNK_SECTORS = 2048  # 1 MiB for 512-byte sectors

_OS_DRIVE_PATTERNS = (
    re.compile(r"^\\\\\.\\physicaldrive0$", re.IGNORECASE),
    re.compile(r"^/dev/sda$", re.IGNORECASE),
    re.compile(r"^/dev/nvme0n1$", re.IGNORECASE),
    re.compile(r"^/dev/disk0$", re.IGNORECASE),
)


@dataclass(frozen=True)
class SectorRange:
    start_lba: int
    count: int

    @property
    def end_lba(self) -> int:
        return self.start_lba + self.count


def is_protected_os_disk(target: str) -> bool:
    """Return True if *target* looks like the primary OS boot disk."""
    norm = target.strip()
    return any(p.match(norm) for p in _OS_DRIVE_PATTERNS)


def parse_lba_spec(spec: str) -> list[int]:
    """Parse an LBA spec such as '1234', '100-105', or '10,20,30-32'."""
    out: list[int] = []
    for token in spec.split(","):
        tok = token.strip()
        if not tok:
            continue
        if "-" in tok:
            parts = tok.split("-", 1)
            lo = int(parts[0].strip(), 0)
            hi = int(parts[1].strip(), 0)
            if lo < 0 or hi < lo:
                raise ValueError(f"Invalid LBA range: {tok!r}")
            out.extend(range(lo, hi + 1))
        else:
            val = int(tok, 0)
            if val < 0:
                raise ValueError(f"Negative LBA: {tok!r}")
            out.append(val)
    return out


def parse_ddrescue_mapfile(path: Path, sector_size: int = DEFAULT_SECTOR_SIZE) -> list[int]:
    """Parse bad-sector entries (`-` or `/` or `*`) from a GNU ddrescue mapfile.

    Returns a sorted deduplicated list of bad LBAs.
    """
    bad_lbas: set[int] = set()
    started = False
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        cols = line.split()
        if not started:
            # First non-comment line is the ddrescue current_pos / status header.
            started = True
            if len(cols) >= 2 and cols[1] in ("?", "*", "/", "-", "+", "F"):
                continue
        if len(cols) < 3:
            continue
        status = cols[2]
        if status not in ("-", "/", "*"):
            continue
        byte_pos = int(cols[0], 0)
        byte_sz = int(cols[1], 0)
        if byte_sz <= 0:
            continue
        first_lba = byte_pos // sector_size
        last_lba = (byte_pos + byte_sz - 1) // sector_size
        for lba in range(first_lba, last_lba + 1):
            bad_lbas.add(lba)
    return sorted(bad_lbas)


def write_ddrescue_mapfile(
    path: Path,
    total_sectors: int,
    bad_lbas: Iterable[int],
    sector_size: int = DEFAULT_SECTOR_SIZE,
) -> None:
    """Write a GNU ddrescue-compatible mapfile marking good (`+`) and bad (`-`) regions."""
    bad_set = sorted(set(bad_lbas))
    lines = [
        "# OpenDrobo HDD Sector Healer mapfile (GNU ddrescue compatible)",
        f"# sector_size={sector_size}, total_sectors={total_sectors}, bad_sectors={len(bad_set)}",
        "0x00000000     +        1",
        "#      pos        size  status",
    ]
    cur = 0
    for lba in bad_set:
        if lba > cur:
            lines.append(f"0x{cur * sector_size:010X}  0x{(lba - cur) * sector_size:010X}  +")
        lines.append(f"0x{lba * sector_size:010X}  0x{sector_size:010X}  -")
        cur = lba + 1
    if cur < total_sectors:
        lines.append(f"0x{cur * sector_size:010X}  0x{(total_sectors - cur) * sector_size:010X}  +")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _get_stream_size(stream: BinaryIO) -> int:
    cur = stream.tell()
    stream.seek(0, io.SEEK_END)
    end = stream.tell()
    stream.seek(cur, io.SEEK_SET)
    return end


def _read_exact(stream: BinaryIO, offset: int, length: int) -> bytes:
    stream.seek(offset, io.SEEK_SET)
    data = stream.read(length)
    if len(data) != length:
        raise OSError(f"Short read at byte 0x{offset:X}: got {len(data)} / {length} B")
    return data


def _bisect_bad_lbas(
    stream: BinaryIO,
    start_lba: int,
    count: int,
    sector_size: int,
) -> list[int]:
    """Recursively narrow an unreadable chunk down to exact individual bad LBAs."""
    if count <= 0:
        return []
    try:
        _read_exact(stream, start_lba * sector_size, count * sector_size)
        return []
    except OSError:
        if count == 1:
            return [start_lba]
        mid = count // 2
        left = _bisect_bad_lbas(stream, start_lba, mid, sector_size)
        right = _bisect_bad_lbas(stream, start_lba + mid, count - mid, sector_size)
        return left + right


def scan_stream_for_bad_sectors(
    stream: BinaryIO,
    start_lba: int = 0,
    count: int | None = None,
    sector_size: int = DEFAULT_SECTOR_SIZE,
    chunk_sectors: int = DEFAULT_CHUNK_SECTORS,
    progress_cb=None,
) -> tuple[int, list[int]]:
    """Strictly read-only surface scan returning `(scanned_sectors, bad_lbas)`."""
    if count is None:
        total_bytes = _get_stream_size(stream)
        if total_bytes <= 0:
            raise ValueError(
                "Could not auto-detect device size; pass --count <sectors> explicitly."
            )
        total_lbas = total_bytes // sector_size
        count = max(0, total_lbas - start_lba)

    bad_lbas: list[int] = []
    scanned = 0
    cur = start_lba
    end = start_lba + count
    while cur < end:
        step = min(chunk_sectors, end - cur)
        try:
            _read_exact(stream, cur * sector_size, step * sector_size)
        except OSError:
            found = _bisect_bad_lbas(stream, cur, step, sector_size)
            bad_lbas.extend(found)
        cur += step
        scanned += step
        if progress_cb is not None:
            progress_cb(scanned, count, len(bad_lbas))
    return scanned, bad_lbas


@dataclass
class HealResult:
    lba: int
    ok: bool
    message: str


def _flush_stream(stream: BinaryIO) -> None:
    stream.flush()
    try:
        fd = stream.fileno()
    except (AttributeError, io.UnsupportedOperation):
        fd = None
    if fd is not None:
        try:
            os.fsync(fd)
        except OSError:
            # Windows raw device handles may not support POSIX fsync; flush() already ran.
            pass


def heal_lbas(
    target_stream: BinaryIO,
    lbas: Iterable[int],
    sector_size: int = DEFAULT_SECTOR_SIZE,
    source_stream: BinaryIO | None = None,
    fill_byte: int = 0x00,
    dry_run: bool = False,
) -> list[HealResult]:
    """Perform BeyondRAID-style `WriteData -> Flush -> ReadData` verification per LBA.

    If *source_stream* is provided, reads the good replacement sector from the
    same LBA in *source_stream*; otherwise writes `bytes([fill_byte]) * sector_size`.
    """
    results: list[HealResult] = []
    for lba in sorted(set(lbas)):
        off = lba * sector_size
        if source_stream is not None:
            try:
                good_data = _read_exact(source_stream, off, sector_size)
            except OSError as exc:
                results.append(HealResult(lba, False, f"Source read failed: {exc}"))
                continue
        else:
            good_data = bytes([fill_byte]) * sector_size

        if dry_run:
            results.append(HealResult(lba, True, "DRY-RUN (would write + flush + read-verify)"))
            continue

        try:
            target_stream.seek(off, io.SEEK_SET)
            written = target_stream.write(good_data)
            if written != sector_size:
                raise OSError(f"Short write: {written}/{sector_size} B")
            _flush_stream(target_stream)
            verify = _read_exact(target_stream, off, sector_size)
            if verify != good_data:
                results.append(HealResult(lba, False, "Read-back mismatch after write+flush!"))
            else:
                results.append(HealResult(lba, True, "HEALED (write + flush + read-verify OK)"))
        except OSError as exc:
            results.append(HealResult(lba, False, f"Heal failed: {exc}"))
    return results


def _collect_lbas(args: argparse.Namespace) -> list[int]:
    lbas: set[int] = set()
    for spec in args.lba or []:
        lbas.update(parse_lba_spec(spec))
    if getattr(args, "mapfile", None):
        lbas.update(parse_ddrescue_mapfile(Path(args.mapfile), sector_size=args.sector_size))
    return sorted(lbas)


def _cmd_scan(args: argparse.Namespace) -> int:
    print(f"[READ-ONLY SCAN] Target: {args.target}")
    print(f"  sector_size={args.sector_size}, start_lba={args.start_lba}, chunk={args.chunk_sectors} sectors")
    t0 = time.monotonic()

    def _prog(done: int, total: int, nbad: int) -> None:
        if done == total or done % (args.chunk_sectors * 64) == 0:
            pct = (100.0 * done / total) if total else 100.0
            print(f"  progress: {done}/{total} sectors ({pct:5.1f}%) | bad={nbad}")

    with open(args.target, "rb", buffering=0) as f:
        scanned, bad_lbas = scan_stream_for_bad_sectors(
            f,
            start_lba=args.start_lba,
            count=args.count,
            sector_size=args.sector_size,
            chunk_sectors=args.chunk_sectors,
            progress_cb=_prog,
        )
    elapsed = time.monotonic() - t0
    print(f"\nScan complete in {elapsed:.2f}s: scanned {scanned} sectors, found {len(bad_lbas)} bad sector(s).")
    if bad_lbas:
        preview = ", ".join(str(x) for x in bad_lbas[:20])
        suffix = f" ... (+{len(bad_lbas) - 20} more)" if len(bad_lbas) > 20 else ""
        print(f"  Bad LBAs: {preview}{suffix}")
    if args.mapfile_out:
        out_path = Path(args.mapfile_out)
        write_ddrescue_mapfile(out_path, args.start_lba + scanned, bad_lbas, sector_size=args.sector_size)
        print(f"  Saved GNU ddrescue mapfile: {out_path}")
    return 0


def _check_os_disk_guard(target: str, allow_os_disk: bool) -> None:
    if is_protected_os_disk(target) and not allow_os_disk:
        raise SystemExit(
            f"SAFETY REFUSAL: {target!r} looks like the primary OS boot disk! "
            "Refusing to write. Double-check the disk number (use `wmic diskdrive list brief` "
            "or `lsblk`)."
        )


def _cmd_heal_from_backup(args: argparse.Namespace) -> int:
    _check_os_disk_guard(args.target, args.allow_os_disk)
    lbas = _collect_lbas(args)
    if not lbas:
        print("No bad LBAs specified (use --lba or --mapfile). Nothing to do.")
        return 0

    mode = "DRY-RUN" if args.dry_run else "WRITE + FLUSH + VERIFY"
    print(f"[HEAL-FROM-BACKUP ({mode})] target={args.target} <- source={args.source} ({len(lbas)} LBA(s))")
    open_mode = "rb" if args.dry_run else "r+b"
    with open(args.source, "rb", buffering=0) as src, open(args.target, open_mode, buffering=0) as dst:
        results = heal_lbas(
            dst,
            lbas,
            sector_size=args.sector_size,
            source_stream=src,
            dry_run=args.dry_run,
        )
    ok_cnt = sum(1 for r in results if r.ok)
    for r in results:
        tag = "OK  " if r.ok else "FAIL"
        print(f"  [{tag}] LBA {r.lba}: {r.message}")
    print(f"\nSummary: {ok_cnt}/{len(results)} sector(s) succeeded.")
    if ok_cnt == len(results) and not args.dry_run:
        print("TIP: Re-check SMART C5/C6 and 05 in CrystalDiskInfo / smartctl to confirm sector clearing!")
    return 0 if ok_cnt == len(results) else 1


def _cmd_wipe_and_heal(args: argparse.Namespace) -> int:
    _check_os_disk_guard(args.target, args.allow_os_disk)
    if not args.dry_run and not args.i_understand_data_will_be_erased:
        raise SystemExit(
            "SAFETY REFUSAL: `wipe-and-heal` OVERWRITES target sectors with zeros (erasing any data "
            "on those LBAs). Re-run with `--i-understand-data-will-be-erased` (or `--dry-run` to preview)."
        )
    lbas = _collect_lbas(args)
    if not lbas:
        print("No LBAs specified (use --lba <range> or --mapfile <file>). Nothing to do.")
        return 0

    mode = "DRY-RUN" if args.dry_run else "DESTRUCTIVE ZERO-WRITE + FLUSH + VERIFY"
    print(f"[WIPE-AND-HEAL ({mode})] target={args.target} ({len(lbas)} LBA(s))")
    open_mode = "rb" if args.dry_run else "r+b"
    with open(args.target, open_mode, buffering=0) as dst:
        results = heal_lbas(
            dst,
            lbas,
            sector_size=args.sector_size,
            source_stream=None,
            fill_byte=0x00,
            dry_run=args.dry_run,
        )
    ok_cnt = sum(1 for r in results if r.ok)
    for r in results:
        tag = "OK  " if r.ok else "FAIL"
        print(f"  [{tag}] LBA {r.lba}: {r.message}")
    print(f"\nSummary: {ok_cnt}/{len(results)} sector(s) healed.")
    if ok_cnt == len(results) and not args.dry_run:
        print("TIP: Run CrystalDiskInfo / `smartctl -a` now — SMART C5/C6 should drop to 0!")
    return 0 if ok_cnt == len(results) else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hdd_sector_healer.py",
        description="Replicate BeyondRAID DataScrubber's Write->Flush->Read bad-sector healing safely.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Strictly read-only surface scan to locate exact bad LBAs.")
    p_scan.add_argument("target", help="Disk path (e.g. \\\\.\\PhysicalDrive2, /dev/sdb, or disk.img)")
    p_scan.add_argument("--start-lba", type=int, default=0, help="First LBA to scan (default: 0)")
    p_scan.add_argument("--count", type=int, default=None, help="Number of sectors to scan (default: full size)")
    p_scan.add_argument("--sector-size", type=int, default=DEFAULT_SECTOR_SIZE)
    p_scan.add_argument("--chunk-sectors", type=int, default=DEFAULT_CHUNK_SECTORS)
    p_scan.add_argument("--mapfile-out", help="Write GNU ddrescue-compatible mapfile of bad LBAs")
    p_scan.set_defaults(func=_cmd_scan)

    p_bak = sub.add_parser("heal-from-backup", help="Rewrite bad LBAs from a verified good backup/clone + verify.")
    p_bak.add_argument("--target", required=True, help="Target disk or image with pending/bad sectors")
    p_bak.add_argument("--source", required=True, help="Verified good backup/clone image or disk")
    p_bak.add_argument("--lba", action="append", help="Bad LBA or range (e.g. 12345 or 100-104; repeatable)")
    p_bak.add_argument("--mapfile", help="GNU ddrescue / scan mapfile listing bad sectors (`-`)")
    p_bak.add_argument("--sector-size", type=int, default=DEFAULT_SECTOR_SIZE)
    p_bak.add_argument("--dry-run", action="store_true", help="Preview operations without writing")
    p_bak.add_argument("--allow-os-disk", action="store_true", help="Override OS boot-disk refusal (NOT recommended)")
    p_bak.set_defaults(func=_cmd_heal_from_backup)

    p_wipe = sub.add_parser("wipe-and-heal", help="DESTRUCTIVE: zero-write bad LBAs on a spare/scratch drive to clear SMART C5/C6.")
    p_wipe.add_argument("--target", required=True, help="Spare/scratch disk or image")
    p_wipe.add_argument("--lba", action="append", help="Bad LBA or range (e.g. 12345 or 100-104; repeatable)")
    p_wipe.add_argument("--mapfile", help="GNU ddrescue / scan mapfile listing bad sectors (`-`)")
    p_wipe.add_argument("--sector-size", type=int, default=DEFAULT_SECTOR_SIZE)
    p_wipe.add_argument("--dry-run", action="store_true", help="Preview operations without writing")
    p_wipe.add_argument(
        "--i-understand-data-will-be-erased",
        action="store_true",
        help="Required confirmation that overwriting target LBAs will destroy data on those sectors",
    )
    p_wipe.add_argument("--allow-os-disk", action="store_true", help="Override OS boot-disk refusal (NOT recommended)")
    p_wipe.set_defaults(func=_cmd_wipe_and_heal)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
