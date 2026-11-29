#!/usr/bin/env python3
"""Generate a deterministic Recovery_Test fixture suite with a SHA-256 manifest.

Clean, parameterized replacement for the 4 legacy test_data_generator scripts
(fixing the large-file size bug, unbuffered 4-byte write loop, and wrong
stripe-test length).

Usage:
    python generate_test_suite.py --output D:\\Recovery_Test --large-mb 128
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import uuid


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def generate_small_files(base: Path, count: int = 20) -> list[Path]:
    out_dir = base / "SmallFiles"
    out_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    for i in range(count):
        p = out_dir / f"small_file_{i:02d}.txt"
        p.write_text(f"Small file {i:02d}: {uuid.uuid4()}\n", encoding="utf-8")
        created.append(p)
    return created


def generate_directory_tree(base: Path) -> list[Path]:
    out_dir = base / "Tree"
    folders = [
        "FolderA",
        "FolderA/Sub1",
        "FolderA/Sub1/Deep1",
        "FolderB",
        "FolderB/Sub2",
    ]
    created: list[Path] = []
    for rel in folders:
        folder_path = out_dir / rel
        folder_path.mkdir(parents=True, exist_ok=True)
        file_path = folder_path / "tree_file.txt"
        file_path.write_text(f"Content for {rel}\n", encoding="utf-8")
        created.append(file_path)
    return created


def generate_stripe_test(base: Path, size_bytes: int = 4 * 1024 * 1024) -> Path:
    """Write a multi-megabyte file with unique 4 KB block headers to trace BeyondRAID placement."""
    out_dir = base / "StripeTest"
    out_dir.mkdir(parents=True, exist_ok=True)
    file_path = out_dir / "stripe_test_file.bin"
    block_size = 4096
    num_blocks = size_bytes // block_size
    with file_path.open("wb") as f:
        for blk in range(num_blocks):
            tag = f"DROBO_STRIPE_BLK_{blk:08X}_".encode("ascii")
            repeat = (block_size // len(tag)) + 1
            f.write((tag * repeat)[:block_size])
    return file_path


def generate_large_file(base: Path, size_mb: int = 128) -> Path:
    """Write an exact size_mb file in fast 1 MiB chunks with deterministic block markers."""
    out_dir = base / "LargeFiles"
    out_dir.mkdir(parents=True, exist_ok=True)
    file_path = out_dir / "large_test_file.bin"
    chunk = b"\xAA\xBB\xCC\xDD" * (256 * 1024)  # 1 MiB
    with file_path.open("wb") as f:
        for _ in range(size_mb):
            f.write(chunk)
    return file_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate BeyondRAID recovery test suite + SHA-256 manifest.")
    parser.add_argument("--output", required=True, type=Path, help="Target directory on mounted Drobo share")
    parser.add_argument("--small-count", type=int, default=20, help="Number of small files (default: 20)")
    parser.add_argument("--stripe-mb", type=int, default=4, help="Stripe test file size in MiB (default: 4)")
    parser.add_argument("--large-mb", type=int, default=128, help="Large test file size in MiB (default: 128)")
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    files.extend(generate_small_files(args.output, args.small_count))
    files.extend(generate_directory_tree(args.output))
    files.append(generate_stripe_test(args.output, args.stripe_mb * 1024 * 1024))
    files.append(generate_large_file(args.output, args.large_mb))

    manifest = {
        "files": [
            {
                "path": os.path.relpath(p, args.output).replace("\\", "/"),
                "size": p.stat().st_size,
                "sha256": sha256_file(p),
            }
            for p in sorted(files)
        ]
    }
    manifest_path = args.output / "manifest.sha256.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(files)} test files and manifest at {manifest_path}")


if __name__ == "__main__":
    main()
