#!/usr/bin/env python3
"""Offline unit tests for tools/drobo_5n_remote_mount.py (5N SuperCompatible Remote Explorer Bridge)."""

from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
for _p in (str(_TOOLS_DIR), str(_REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import drobo_5n_remote_mount as drm  # noqa: E402
from beyondraid.tests.test_ntfs import _build_synthetic_ntfs  # noqa: E402


class TestDrobo5nRemoteMount(unittest.TestCase):
    def test_remote_block_reader_lru_cache_and_coalescing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            img = Path(td) / "blk.img"
            payload = bytes((i * 37) & 0xFF for i in range(4096 * 6))
            img.write_bytes(payload)

            with drm.RemoteBlockReader(local_file=img, block_size=4096, cache_blocks=4) as r:
                # Cross-block unaligned read -> 1 coalesced fetch
                s1 = r.read_lun(100, 9000)
                self.assertEqual(s1, payload[100:9100])
                self.assertEqual(r.remote_reads, 1)
                # Second read inside cached blocks -> 0 additional fetches
                s2 = r.read_lun(500, 2000)
                self.assertEqual(s2, payload[500:2500])
                self.assertEqual(r.remote_reads, 1)
                self.assertGreaterEqual(r.cache_hits, 1)

    def test_rejects_unsafe_remote_device_path(self) -> None:
        r = drm.RemoteBlockReader(host="192.0.2.1", device="/dev/sda; rm -rf /")
        with self.assertRaises(ValueError):
            r.open()

    def test_auto_detect_direct_ntfs_and_extract(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            ntfs_img = tdp / "sda2.img"
            raw_ntfs, expected_files = _build_synthetic_ntfs(part_offset=0)
            ntfs_img.write_bytes(bytes(raw_ntfs))

            with drm.RemoteBlockReader(local_file=ntfs_img, block_size=4096) as r:
                vol, desc = drm.open_remote_volume(r)
                self.assertIn("NTFS", desc)
                self.assertIn("Drobo5DTest", desc)
                root_inode = vol.resolve_path("/")
                names = {e.name for e in vol.read_dir(root_inode.ino)}
                self.assertIn("hello.txt", names)

                out_dir = tdp / "out"
                fn, bn = drm._extract_recursive(vol, "/", out_dir)
                self.assertGreaterEqual(fn, len(expected_files))
                for rel_path, expected_bytes in expected_files.items():
                    rel = rel_path.lstrip("/")
                    self.assertEqual((out_dir / rel).read_bytes(), expected_bytes)


if __name__ == "__main__":
    unittest.main()
