#!/usr/bin/env python3
r"""Read-only parallel raw disk dumper for Windows (any bay count: 2, 3, 4, 5, 8 bays + cache SSD).

Built for OpenDroboProject (`Acbace25/OpenDroboProject`) so Drobo owners can safely
create full sector-by-sector `.img` clones of their drives BEFORE running
`python -m beyondraid.recovery` against the `.img` copies (never risking original drives).

Requires:
  - Windows + Administrator PowerShell / Command Prompt
  - Python 3.10+ (zero external dependencies)

Examples:
  # 1. Safely scan all attached Windows PhysicalDrives and auto-identify BeyondRAID disks:
  python tools/dump_drobo_disks.py --list

  # 2. Auto-detect all attached BeyondRAID drives and dump them in parallel to D:\DroboDump:
  python tools/dump_drobo_disks.py --auto --dest D:\DroboDump

  # 3. Explicitly dump specific Windows PhysicalDrive numbers (e.g., 4-bay caddy on drives 3..6):
  python tools/dump_drobo_disks.py --drives 3 4 5 6 --dest D:\DroboDump

  # 4. Also compute SHA-256 checksums for every dumped .img file:
  python tools/dump_drobo_disks.py --auto --dest D:\DroboDump --sha256
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

# Allow importing beyondraid.recovery.models when invoked directly as `python tools/dump_drobo_disks.py`
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from beyondraid.recovery.models import SECTOR_BYTES, DisHeader

CHUNK_SIZE = 1024 * 1024  # 1 MiB (512 B and 4096 B sector-aligned)

# Windows API constants for read-only physical disk access
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
FILE_FLAG_SEQUENTIAL_SCAN = 0x08000000
IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C


@dataclass(frozen=True)
class PhysicalDiskInfo:
    index: int
    size_bytes: int
    model: str
    serial: str
    is_beyondraid: bool
    pack_uuid: str = ""
    unit_id: int = 0
    ld: int = -1
    is_cache_ssd: bool = False
    drobo_name: str = ""


def _sanitize_filename(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip()).strip("_")
    return cleaned or "unknown"


def get_disk_length_bytes(device_path: str) -> int:
    """Query exact physical byte length of a Windows `\\\\.\\PhysicalDriveN` device."""
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    invalid_handle = wintypes.HANDLE(-1).value
    handle = kernel32.CreateFileW(
        device_path,
        GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        None,
        OPEN_EXISTING,
        FILE_FLAG_SEQUENTIAL_SCAN,
        None,
    )
    if handle == invalid_handle:
        err = ctypes.get_last_error()
        raise OSError(err, f"Failed to open {device_path} (WinError {err})")

    try:
        length = ctypes.c_int64(0)
        bytes_returned = wintypes.DWORD(0)
        ok = kernel32.DeviceIoControl(
            handle,
            IOCTL_DISK_GET_LENGTH_INFO,
            None,
            0,
            ctypes.byref(length),
            ctypes.sizeof(length),
            ctypes.byref(bytes_returned),
            None,
        )
        if not ok:
            err = ctypes.get_last_error()
            raise OSError(err, f"IOCTL_DISK_GET_LENGTH_INFO failed for {device_path} (WinError {err})")
        return int(length.value)
    finally:
        kernel32.CloseHandle(handle)


def _query_wmi_disk_metadata() -> dict[int, tuple[str, str]]:
    """Return `{disk_number: (model, serial)}` via PowerShell `Get-Disk` (best effort)."""
    meta: dict[int, tuple[str, str]] = {}
    try:
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-Disk | Select-Object Number,Model,SerialNumber | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return meta
        parsed = json.loads(res.stdout)
        if isinstance(parsed, dict):
            parsed = [parsed]
        for row in parsed:
            num = int(row.get("Number", -1))
            if num >= 0:
                model = str(row.get("Model") or "").strip()
                serial = str(row.get("SerialNumber") or "").strip()
                meta[num] = (model, serial)
    except Exception:
        pass
    return meta


def probe_physical_disks(max_index: int = 24) -> list[PhysicalDiskInfo]:
    """Read-only probe of attached Windows PhysicalDrives to detect BeyondRAID disks."""
    wmi_meta = _query_wmi_disk_metadata()
    found: list[PhysicalDiskInfo] = []
    for idx in range(max_index):
        dev = rf"\\.\PhysicalDrive{idx}"
        try:
            size_bytes = get_disk_length_bytes(dev)
        except OSError:
            continue
        model, serial = wmi_meta.get(idx, ("", ""))
        is_br = False
        pack_uuid = ""
        unit_id = 0
        ld = -1
        is_cache = False
        drobo_name = ""
        try:
            with open(dev, "rb", buffering=0) as fh:
                s0 = fh.read(SECTOR_BYTES)
            dis = DisHeader.parse(s0)
            is_br = True
            pack_uuid = dis.pack_uuid.hex()
            unit_id = dis.pack_id
            ld = dis.ld
            is_cache = dis.is_cache_ssd
            drobo_name = dis.model
        except Exception:
            pass
        found.append(
            PhysicalDiskInfo(
                index=idx,
                size_bytes=size_bytes,
                model=model,
                serial=serial,
                is_beyondraid=is_br,
                pack_uuid=pack_uuid,
                unit_id=unit_id,
                ld=ld,
                is_cache_ssd=is_cache,
                drobo_name=drobo_name,
            )
        )
    return found


def dump_single_disk(
    disk_num: int,
    out_dir_str: str,
    filename: str,
    compute_sha256: bool = False,
    log_interval_sec: int = 15,
) -> str:
    """Strictly read-only sequential sector copy of one Windows PhysicalDrive -> `.img`."""
    device_path = rf"\\.\PhysicalDrive{disk_num}"
    out_dir = Path(out_dir_str)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / filename

    total_bytes = get_disk_length_bytes(device_path)
    copied = 0
    start = time.monotonic()
    last_log = start
    hasher = hashlib.sha256() if compute_sha256 else None

    with open(device_path, "rb", buffering=0) as src, open(out_path, "wb", buffering=CHUNK_SIZE) as dst:
        while copied < total_bytes:
            to_read = min(CHUNK_SIZE, total_bytes - copied)
            buf = src.read(to_read)
            if not buf:
                raise IOError(f"Unexpected EOF on {device_path} at {copied}/{total_bytes} bytes")
            dst.write(buf)
            if hasher is not None:
                hasher.update(buf)
            copied += len(buf)

            now = time.monotonic()
            if now - last_log >= log_interval_sec:
                elapsed = max(now - start, 0.001)
                speed_mbs = (copied / (1024 * 1024)) / elapsed
                pct = (copied / total_bytes) * 100.0
                print(
                    f"[PhysicalDrive{disk_num} -> {out_dir.name}] {pct:5.1f}% "
                    f"({copied / (1024**3):.2f}/{total_bytes / (1024**3):.2f} GiB) @ {speed_mbs:.1f} MB/s",
                    flush=True,
                )
                last_log = now

    elapsed = max(time.monotonic() - start, 0.001)
    avg_speed = (copied / (1024 * 1024)) / elapsed
    sha_note = ""
    if hasher is not None:
        digest = hasher.hexdigest()
        (out_path.with_suffix(out_path.suffix + ".sha256")).write_text(
            f"{digest}  {out_path.name}\n", encoding="utf-8"
        )
        sha_note = f" | SHA256={digest}"
    return (
        f"[PhysicalDrive{disk_num} -> {out_dir.name}] Done: {copied:,} B in {elapsed:.1f}s "
        f"(avg {avg_speed:.1f} MB/s){sha_note} -> {out_path}"
    )


def _print_disk_table(disks: list[PhysicalDiskInfo]) -> None:
    print("=== ATTACHED WINDOWS PHYSICAL DRIVES ===")
    if not disks:
        print("  No physical drives readable. Make sure you run PowerShell/CMD as Administrator!")
        return
    for d in disks:
        gb = d.size_bytes / (1024**3)
        if d.is_beyondraid:
            role = "CACHE SSD" if d.is_cache_ssd else "DATA HDD "
            br = f"BEYONDRAID [{role} LD #{d.ld} | PackUUID={d.pack_uuid} | Name={d.drobo_name!r}]"
        else:
            br = "non-BeyondRAID (OS / local drive — DO NOT DUMP unless forced)"
        print(f"  PhysicalDrive{d.index:<2d}  {gb:8.2f} GiB  {d.model or '(unknown)':<24s}  S/N:{d.serial or '?':<18s}  {br}")


def main(argv: list[str] | None = None) -> int:
    if os.name != "nt":
        print(
            "NOTE: dump_drobo_disks.py uses the Windows PhysicalDrive API.\n"
            "On Linux/macOS, use `ddrescue -d -r3 /dev/sdX disk1.img disk1.map` (see docs/guides/data-recovery.md).",
            file=sys.stderr,
        )
        return 1

    ap = argparse.ArgumentParser(
        description="Read-only parallel Windows raw disk dumper for Drobo BeyondRAID drives (any bay count)."
    )
    ap.add_argument("--list", action="store_true", help="List physical drives and highlight BeyondRAID disks (no dump)")
    ap.add_argument("--auto", action="store_true", help="Automatically select all detected BeyondRAID disks")
    ap.add_argument("--drives", type=int, nargs="+", help="Explicit Windows PhysicalDrive numbers (e.g. --drives 3 4 5 6)")
    ap.add_argument("--dest", type=Path, help="Destination root directory for .img files (needs >= total drive capacity!)")
    ap.add_argument("--include-cache", action="store_true", help="Include detected BeyondRAID mSATA cache SSD in --auto")
    ap.add_argument("--force-non-beyondraid", action="store_true", help="Allow dumping drives without a LBA 0 DIS header")
    ap.add_argument("--sha256", action="store_true", help="Compute and save .sha256 checksum alongside each .img")
    ap.add_argument("--yes", action="store_true", help="Skip interactive confirmation prompt")
    args = ap.parse_args(argv)

    disks = probe_physical_disks()
    _print_disk_table(disks)

    if args.list or (not args.auto and not args.drives):
        print("\nNext step: run with `--auto --dest <OUTPUT_DIR>` or `--drives <N...> --dest <OUTPUT_DIR>`.")
        return 0

    if not args.dest:
        print("ERROR: --dest <OUTPUT_DIR> is required when dumping.", file=sys.stderr)
        return 1

    by_idx = {d.index: d for d in disks}
    selected: list[PhysicalDiskInfo] = []
    if args.auto:
        selected = [
            d for d in disks if d.is_beyondraid and (args.include_cache or not d.is_cache_ssd)
        ]
    else:
        for num in args.drives:
            if num not in by_idx:
                print(f"ERROR: PhysicalDrive{num} not found or inaccessible (run as Administrator).", file=sys.stderr)
                return 1
            d = by_idx[num]
            if not d.is_beyondraid and not args.force_non_beyondraid:
                print(
                    f"SAFETY STOP: PhysicalDrive{num} ({d.model}) does NOT have a BeyondRAID LBA 0 DIS header!\n"
                    f"Pass --force-non-beyondraid ONLY if you are certain this is a Drobo drive.",
                    file=sys.stderr,
                )
                return 1
            selected.append(d)

    if not selected:
        print("ERROR: No matching BeyondRAID drives selected.", file=sys.stderr)
        return 1

    # Organize into `Disk 1 of N`, `Disk 2 of N`, ... (plus `Cache ssd` if cache SSD included)
    data_disks = [d for d in selected if not d.is_cache_ssd]
    cache_disks = [d for d in selected if d.is_cache_ssd]
    total_data = len(data_disks)

    jobs: list[tuple[int, Path, str, int]] = []
    for pos, d in enumerate(data_disks, 1):
        sub = args.dest / f"Disk {pos} of {total_data}"
        tag = f"{_sanitize_filename(d.model)}_{_sanitize_filename(d.serial)}"
        fname = f"drobo_disk{pos}_ld{d.ld}_{tag}.img" if d.is_beyondraid else f"drobo_disk{pos}_{tag}.img"
        jobs.append((d.index, sub, fname, d.size_bytes))
    for d in cache_disks:
        sub = args.dest / "Cache ssd"
        tag = f"{_sanitize_filename(d.model)}_{_sanitize_filename(d.serial)}"
        fname = f"drobo_cachessd_ld{d.ld}_{tag}.img"
        jobs.append((d.index, sub, fname, d.size_bytes))

    total_gb = sum(sz for _, _, _, sz in jobs) / (1024**3)
    print(f"\n=== PLANNED READ-ONLY PARALLEL DUMP ({len(jobs)} drive(s), {total_gb:.2f} GiB total) ===")
    for idx, sub, fn, sz in jobs:
        print(f"  PhysicalDrive{idx} ({sz/(1024**3):.2f} GiB)  -->  {sub / fn}")

    if not args.yes:
        ans = input("\nProceed with READ-ONLY dump? [y/N]: ").strip().lower()
        if ans not in ("y", "yes"):
            print("Aborted.")
            return 0

    print(f"\nStarting parallel dump of {len(jobs)} disk(s) to {args.dest}...\n")
    errors = 0
    with ProcessPoolExecutor(max_workers=len(jobs)) as pool:
        futs = [
            pool.submit(dump_single_disk, idx, str(sub), fn, args.sha256)
            for idx, sub, fn, _ in jobs
        ]
        for fut in as_completed(futs):
            try:
                print(fut.result(), flush=True)
            except Exception as exc:
                errors += 1
                print(f"ERROR: {exc}", file=sys.stderr, flush=True)

    if errors == 0:
        print("\nAll dumps completed cleanly! You can now safely disconnect the original drives and run:")
        img_args = " ".join(f'"{sub / fn}"' for _, sub, fn, _ in jobs)
        print(f"  python -m beyondraid.recovery inspect {img_args}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
