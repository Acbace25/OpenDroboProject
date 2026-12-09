#!/usr/bin/env python3
"""Offline unit tests for tools/hdd_sector_healer.py (synthetic bad-sector simulation)."""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

import hdd_sector_healer as hsh


class SimulatedBadSectorDisk:
    """In-memory raw disk that raises OSError on reads hitting `pending_lbas`
    until a full sector write overwrites that LBA (just like real HDD firmware!)."""

    def __init__(self, data: bytearray, pending_lbas: set[int], sector_size: int = 512):
        self.data = data
        self.pending_lbas = set(pending_lbas)
        self.sector_size = sector_size
        self.pos = 0
        self.flushed = 0

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            self.pos = offset
        elif whence == io.SEEK_END:
            self.pos = len(self.data) + offset
        else:
            self.pos += offset
        return self.pos

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = len(self.data) - self.pos
        first = self.pos // self.sector_size
        last = (self.pos + size - 1) // self.sector_size if size > 0 else first - 1
        for lba in range(first, last + 1):
            if lba in self.pending_lbas:
                raise OSError(f"Simulated UNC read error on pending LBA {lba}")
        out = bytes(self.data[self.pos : self.pos + size])
        self.pos += len(out)
        return out

    def write(self, b: bytes) -> int:
        n = len(b)
        self.data[self.pos : self.pos + n] = b
        first = self.pos // self.sector_size
        last = (self.pos + n - 1) // self.sector_size if n > 0 else first - 1
        for lba in range(first, last + 1):
            # Rewriting the pending sector clears C5/C6 in HDD firmware!
            self.pending_lbas.discard(lba)
        self.pos += n
        return n

    def flush(self) -> None:
        self.flushed += 1


class TestHddSectorHealer(unittest.TestCase):
    def test_scan_bisects_exact_pending_lbas(self) -> None:
        raw = bytearray(b"A" * (64 * 512))
        disk = SimulatedBadSectorDisk(raw, pending_lbas={3, 17, 18, 63})
        scanned, bad = hsh.scan_stream_for_bad_sectors(disk, start_lba=0, count=64, chunk_sectors=16)
        self.assertEqual(scanned, 64)
        self.assertEqual(bad, [3, 17, 18, 63])

    def test_heal_from_backup_clears_pending_and_verifies_bytes(self) -> None:
        good = bytearray(512 * 32)
        for lba in range(32):
            good[lba * 512 : (lba + 1) * 512] = bytes([0x30 + lba]) * 512
        damaged = bytearray(good)
        damaged[7 * 512 : 8 * 512] = b"\xFF" * 512
        disk = SimulatedBadSectorDisk(damaged, pending_lbas={7, 22})

        results = hsh.heal_lbas(disk, [7, 22], source_stream=io.BytesIO(good))
        self.assertTrue(all(r.ok for r in results))
        self.assertEqual(disk.pending_lbas, set())
        self.assertEqual(disk.flushed, 2)
        self.assertEqual(bytes(disk.data), bytes(good))

        # Subsequent read-only scan must find 0 bad sectors!
        _, bad_after = hsh.scan_stream_for_bad_sectors(disk, start_lba=0, count=32, chunk_sectors=8)
        self.assertEqual(bad_after, [])

    def test_wipe_and_heal_zeros_lbas_and_clears_pending(self) -> None:
        raw = bytearray(b"\xAA" * (16 * 512))
        disk = SimulatedBadSectorDisk(raw, pending_lbas={5, 11})
        results = hsh.heal_lbas(disk, [5, 11], source_stream=None, fill_byte=0x00)
        self.assertTrue(all(r.ok for r in results))
        self.assertEqual(disk.pending_lbas, set())
        self.assertEqual(bytes(disk.data[5 * 512 : 6 * 512]), b"\x00" * 512)
        self.assertEqual(bytes(disk.data[11 * 512 : 12 * 512]), b"\x00" * 512)
        self.assertEqual(bytes(disk.data[6 * 512 : 7 * 512]), b"\xAA" * 512)

    def test_ddrescue_mapfile_roundtrip_and_lba_spec(self) -> None:
        self.assertEqual(hsh.parse_lba_spec("5, 10-12, 0x10"), [5, 10, 11, 12, 16])
        with tempfile.TemporaryDirectory() as td:
            mp = Path(td) / "bad.map"
            hsh.write_ddrescue_mapfile(mp, total_sectors=100, bad_lbas=[4, 25, 26, 99])
            parsed = hsh.parse_ddrescue_mapfile(mp)
            self.assertEqual(parsed, [4, 25, 26, 99])

    def test_os_disk_and_confirmation_safety_guards(self) -> None:
        self.assertTrue(hsh.is_protected_os_disk(r"\\.\PhysicalDrive0"))
        self.assertTrue(hsh.is_protected_os_disk("/dev/sda"))
        self.assertTrue(hsh.is_protected_os_disk("/dev/nvme0n1"))
        self.assertFalse(hsh.is_protected_os_disk(r"\\.\PhysicalDrive3"))
        self.assertFalse(hsh.is_protected_os_disk("/dev/sdb"))

        with self.assertRaises(SystemExit):
            hsh.main(["wipe-and-heal", "--target", r"\\.\PhysicalDrive0", "--lba", "10", "--i-understand-data-will-be-erased"])
        with self.assertRaises(SystemExit):
            hsh.main(["wipe-and-heal", "--target", "dummy.img", "--lba", "10"])


if __name__ == "__main__":
    unittest.main()
