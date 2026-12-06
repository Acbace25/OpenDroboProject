"""Offline unit tests for Phase 2.5 — Partial / Damaged Metadata Resilience & Bad-Sector Recovery.

Covers:
  - Primary/Backup RMMD generation comparison (`RegionManager::ReadRMMD` @ 0x001b51f8),
    CRC fallback, bad-sector fallback, and explicit `--rmmd-source` selection
  - ZoneTable (`ZoneTabl` / ZIS) `--force-zis-seq`, `--backup-zonetable`, mutual-exclusion
    guard, automatic downstream Zone 0 fallback, invalid `num_zones` bounds guard, and
    same-sequence sector-level healing across peer replicas
  - Single-sector read error recovery (`OSError` & GNU `ddrescue` mapfiles) across
    Mirrored3, HStripe3, and DRStripe4 (including dual/triple-disk offset-split bad
    sectors, LBA 0 `OSError` -> LBA 8 `DIS` fallback, and `--tolerate-read-errors`
    minimal 512 B zero-fill + CLI stderr warning summary)
"""

from __future__ import annotations

import contextlib
import errno
import io
import os
import struct
import tempfile
import unittest
from pathlib import Path

from beyondraid.recovery import (
    BadSectorMap,
    BeyondRaidError,
    BeyondRaidPack,
    DisHeader,
    RedundancyType,
    crc32_ieee,
    crc32_zero,
)
from beyondraid.recovery.cli import main as cli_main
from beyondraid.recovery.models import (
    CLT_MAGIC,
    SECTOR_BYTES,
    Z0IT_MAGIC,
    ZIS_MAGIC,
    ZONE_ENTRY_SIZE,
)

try:
    from .test_beyondraid_recovery import (
        _encode_cat_entry,
        _encode_zone_entry,
        _make_dis,
    )
except ImportError:
    from test_beyondraid_recovery import (  # type: ignore[no-redef]
        _encode_cat_entry,
        _encode_zone_entry,
        _make_dis,
    )


def _make_rmmd_seq(
    *,
    sectors_per_region: int,
    padding_sectors: int,
    zm_region_num: int,
    sequence: int,
    corrupt_crc: bool = False,
) -> bytes:
    buf = bytearray(SECTOR_BYTES)
    buf[0:4] = b"RMMD"
    struct.pack_into(">IIIQQ", buf, 0x04, 8, 12, sectors_per_region, sequence, 0x600)
    struct.pack_into(">I", buf, 0x74, 3)
    buf[0x78] = padding_sectors
    struct.pack_into(">I", buf, 0x84, zm_region_num)
    crc = crc32_zero(buf)
    if corrupt_crc:
        crc ^= 0xDEADBEEF
    struct.pack_into(">I", buf, 0x70, crc)
    return bytes(buf)


def _make_zis(
    zt_entries: list[bytes],
    *,
    sequence: int,
    zone_bytes: int,
    zm_lds: tuple[int, int, int] = (0, 1, 2),
    zm_rns: tuple[int, int, int] = (1, 1, 1),
    corrupt_crc: bool = False,
    override_num_zones: int | None = None,
) -> bytes:
    zis = bytearray(0x1000 + len(zt_entries) * ZONE_ENTRY_SIZE)
    zis[0:8] = ZIS_MAGIC
    struct.pack_into("<IIII", zis, 8, 0, 56, 9, sequence)
    struct.pack_into("<3H", zis, 0x1A, *zm_lds)
    struct.pack_into("<3I", zis, 0x20, *zm_rns)
    num_zones = len(zt_entries) if override_num_zones is None else override_num_zones
    struct.pack_into("<III", zis, 0x2C, 0x1000, num_zones, zone_bytes)
    crc = crc32_zero(zis[:56])
    if corrupt_crc:
        crc ^= 0xFFFFFFFF
    struct.pack_into("<I", zis, 8, crc)
    for idx, ze in enumerate(zt_entries):
        zis[0x1000 + idx * ZONE_ENTRY_SIZE : 0x1000 + (idx + 1) * ZONE_ENTRY_SIZE] = ze
    return bytes(zis)


class _FaultyStream(io.BytesIO):
    """In-memory stream that raises OSError(EIO) whenever a read intersects a bad byte range."""

    def __init__(
        self,
        initial: bytes,
        bad_ranges: list[tuple[int, int]],
        *,
        max_chunk: int | None = None,
    ) -> None:
        super().__init__(initial)
        self._bad_ranges = bad_ranges
        self._max_chunk = max_chunk
        self.eio_hits = 0

    def read(self, size: int | None = -1) -> bytes:
        pos = self.tell()
        actual = len(self.getvalue()) - pos if (size is None or size < 0) else size
        if self._max_chunk is not None and actual > self._max_chunk:
            actual = self._max_chunk
            size = actual
        end = pos + actual
        for bs, be in self._bad_ranges:
            if pos < be and end > bs:
                self.eio_hits += 1
                raise OSError(errno.EIO, f"Simulated I/O error at 0x{pos:x}..0x{end:x}")
        return super().read(size)


class _SyntheticPackFixture:
    """Compact 4-disk synthetic pack (Zone 0 Mirrored3, Zone 1 CAT, Zone 2 HStripe3, Zone 3 DRStripe4, Zone 4 Mirrored3)."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.spr = 64  # 32 KiB per region
        self.pad = 8
        self.stride_bytes = (self.spr + self.pad) * SECTOR_BYTES
        self.reg_bytes = self.spr * SECTOR_BYTES
        self.zone_bytes = 24 * self.reg_bytes
        self.pack_id = 0x11223344
        self.pack_uuid = bytes.fromhex("a1b2c3d4e5f60708")

        num_regions = 100
        self.disk_bufs = {ld: bytearray(num_regions * self.stride_bytes) for ld in range(4)}

        self.zm_reps = [(0, 1), (1, 1), (2, 1)]
        for ld in range(4):
            self.disk_bufs[ld][0:512] = _make_dis(
                pack_id=self.pack_id,
                ld=ld,
                zm_replicas=self.zm_reps,
                primary_rmmd_lba=10,
                backup_rmmd_lba=12,
                pack_uuid=self.pack_uuid,
            )
            rmmd = _make_rmmd_seq(
                sectors_per_region=self.spr, padding_sectors=self.pad, zm_region_num=1, sequence=5
            )
            self.disk_bufs[ld][10 * 512 : 11 * 512] = rmmd
            self.disk_bufs[ld][12 * 512 : 13 * 512] = rmmd

        self.zt_entries = [
            _encode_zone_entry(
                0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, list(range(2, 26)) * 3
            ),
            _encode_zone_entry(
                1, RedundancyType.MIRRORED, [1] * 24 + [2] * 24, list(range(26, 50)) * 2
            ),
            _encode_zone_entry(
                2, RedundancyType.HSTRIPE3, [0] * 12 + [1] * 12 + [2] * 12, list(range(50, 62)) * 3,
                block_size=16384,
            ),
            _encode_zone_entry(
                3, RedundancyType.DRSTRIPE4,
                [0] * 12 + [1] * 12 + [2] * 12 + [3] * 12,
                list(range(62, 74)) * 4,
                block_size=16384,
            ),
            _encode_zone_entry(
                4, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, list(range(74, 98)) * 3
            ),
        ]

        zis = _make_zis(self.zt_entries, sequence=77, zone_bytes=self.zone_bytes)
        for ld in (0, 1, 2):
            self.write_reg(ld, 1, 0, zis)

        # Zone 0: InfoTabl + CATLooku
        z0 = bytearray(0x4000)
        z0[0:8] = Z0IT_MAGIC
        struct.pack_into("<IIII", z0, 8, 1224, 0, 5, 50)
        struct.pack_into("<III", z0, 24, 0x2000, 0x1000, 6)
        z0[36:44] = b"CATLooku"
        for idx in range(1, 50):
            struct.pack_into("<I", z0, 24 + idx * 24 + 8, 0xFFFFFFFF)
        struct.pack_into("<I", z0, 12, crc32_ieee(z0[:1224]))

        clt = bytearray(0x400)
        clt[0:8] = CLT_MAGIC
        struct.pack_into("<HHI", clt, 8, 0x17E, 6, 16)
        struct.pack_into("<4I", clt, 0x10, 1, 0, 0, 0xFFFFFFFF)
        struct.pack_into("<I", clt, 0x114, 16)
        struct.pack_into("<I", clt, 0x11C, 0x1F)
        struct.pack_into("<H", clt, 0x15C, 1000)
        struct.pack_into("<I", clt, 0x118, crc32_zero(clt[:0x17E]))
        struct.pack_into("<I", clt, 0x200, 1)
        z0[0x2000 : 0x2400] = clt
        for ld in (0, 1, 2):
            self.write_reg(ld, 2, 0, bytes(z0))

        self.payload_hstripe = os.urandom(65536)
        self.payload_dr = os.urandom(65536)
        self.payload_mir3 = os.urandom(16384)

        for s in range(2):
            c0 = self.payload_hstripe[s * 32768 : s * 32768 + 16384]
            c1 = self.payload_hstripe[s * 32768 + 16384 : (s + 1) * 32768]
            p = bytes(a ^ b for a, b in zip(c0, c1))
            self.write_reg(0, 50, s * 16384, c0)
            self.write_reg(1, 50, s * 16384, c1)
            self.write_reg(2, 50, s * 16384, p)

        d0_0, d1_0 = self.payload_dr[0:16384], self.payload_dr[16384:32768]
        d0_1, d1_1 = self.payload_dr[32768:49152], self.payload_dr[49152:65536]
        p_0 = bytes(a ^ b for a, b in zip(d0_0, d1_0))
        p_1 = bytes(a ^ b for a, b in zip(d0_1, d1_1))
        q_0 = bytes(a ^ b for a, b in zip(d0_0, d1_1))
        q_1 = bytes(a ^ b for a, b in zip(d1_0, p_1))
        self.write_reg(0, 62, 0, d0_0)
        self.write_reg(0, 62, 16384, d0_1)
        self.write_reg(1, 62, 0, d1_0)
        self.write_reg(1, 62, 16384, d1_1)
        self.write_reg(2, 62, 0, p_0)
        self.write_reg(2, 62, 16384, p_1)
        self.write_reg(3, 62, 0, q_0)
        self.write_reg(3, 62, 16384, q_1)

        for ld in (0, 1, 2):
            self.write_reg(ld, 74, 0, self.payload_mir3)

        cat_sec0 = bytearray(SECTOR_BYTES)
        for i in range(16):
            cat_sec0[i * 7 : (i + 1) * 7] = _encode_cat_entry(2, i)
        for i in range(16):
            cat_sec0[(16 + i) * 7 : (17 + i) * 7] = _encode_cat_entry(3, i)
        for i in range(4):
            cat_sec0[(32 + i) * 7 : (33 + i) * 7] = _encode_cat_entry(4, i)
        for ld in (1, 2):
            self.write_reg(ld, 26, 0, bytes(cat_sec0))

    def write_reg(self, ld: int, rn: int, off: int, data: bytes) -> None:
        pos = rn * self.stride_bytes + off
        self.disk_bufs[ld][pos : pos + len(data)] = data

    def phys_off(self, rn: int, off: int = 0) -> int:
        return rn * self.stride_bytes + off

    def write_disks(self) -> list[Path]:
        paths: list[Path] = []
        for ld in range(4):
            p = self.root / f"disk_ld{ld}.img"
            p.write_bytes(self.disk_bufs[ld])
            paths.append(p)
        return paths


class TestMetadataResilience(unittest.TestCase):
    """Test RMMD fallback, ZIS selection/healing, and dying-HDD bad-sector recovery."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.fx = _SyntheticPackFixture(self.root)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_rmmd_backup_fallback_on_corrupt_primary_and_newer_backup_seq(self) -> None:
        self.fx.disk_bufs[0][10 * 512 : 11 * 512] = _make_rmmd_seq(
            sectors_per_region=self.fx.spr,
            padding_sectors=self.fx.pad,
            zm_region_num=1,
            sequence=5,
            corrupt_crc=True,
        )
        self.fx.disk_bufs[1][12 * 512 : 13 * 512] = _make_rmmd_seq(
            sectors_per_region=self.fx.spr,
            padding_sectors=self.fx.pad,
            zm_region_num=1,
            sequence=9,
        )
        paths = self.fx.write_disks()

        with BeyondRaidPack(paths) as pack:
            self.assertEqual(pack.disks[0].rmmd_source, "backup")
            self.assertTrue(pack.disks[0].rmmd.crc_ok)
            self.assertEqual(pack.disks[1].rmmd_source, "backup")
            self.assertEqual(pack.disks[1].rmmd.sequence, 9)
            self.assertEqual(pack.disks[2].rmmd_source, "primary")
            self.assertTrue(any("primary RMMD CRC bad" in w for w in pack.warnings))
            self.assertTrue(any("backup RMMD has newer sequence" in w for w in pack.warnings))
            self.assertEqual(pack.read_lun(0, 65536), self.fx.payload_hstripe)

        with BeyondRaidPack(paths, rmmd_source="primary") as pack:
            self.assertEqual(pack.disks[1].rmmd_source, "primary")
            self.assertEqual(pack.disks[1].rmmd.sequence, 5)

        with BeyondRaidPack(paths, rmmd_source="backup") as pack:
            for ld in range(4):
                self.assertEqual(pack.disks[ld].rmmd_source, "backup")

    def test_force_zis_seq_and_backup_zonetable_selection(self) -> None:
        self.fx.write_reg(
            0, 1, 0, _make_zis(self.fx.zt_entries, sequence=77, zone_bytes=self.fx.zone_bytes)
        )
        self.fx.write_reg(
            1, 1, 0, _make_zis(self.fx.zt_entries, sequence=76, zone_bytes=self.fx.zone_bytes)
        )
        self.fx.write_reg(
            2, 1, 0, _make_zis(self.fx.zt_entries, sequence=75, zone_bytes=self.fx.zone_bytes)
        )
        paths = self.fx.write_disks()

        with BeyondRaidPack(paths) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertEqual(pack.zone_table.source_ld, 0)
            self.assertEqual(len(pack.zis_replicas), 3)

        with BeyondRaidPack(paths, force_zis_seq=76) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 76)
            self.assertEqual(pack.zone_table.source_ld, 1)
            self.assertEqual(pack.read_lun(0, 65536), self.fx.payload_hstripe)

        with BeyondRaidPack(paths, backup_zonetable=True) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 76)
            self.assertEqual(pack.zone_table.source_ld, 1)
            self.assertTrue(any("--backup-zonetable" in w for w in pack.warnings))

        with self.assertRaisesRegex(ValueError, "Cannot specify both force_zis_seq and backup_zonetable"):
            BeyondRaidPack(paths, force_zis_seq=76, backup_zonetable=True)

        with self.assertRaisesRegex(BeyondRaidError, "No valid ZoneTable replica found with sequence 999"):
            BeyondRaidPack(paths, force_zis_seq=999)

    def test_backup_zonetable_same_sequence_skips_primary_and_rejects_bogus_num_zones(self) -> None:
        # Corrupt LD 0's ZIS with an impossible num_zones (0xFFFFFF) that exceeds region_data_bytes
        self.fx.write_reg(
            0,
            1,
            0,
            _make_zis(
                self.fx.zt_entries,
                sequence=99,
                zone_bytes=self.fx.zone_bytes,
                override_num_zones=0xFFFFFF,
            ),
        )
        paths = self.fx.write_disks()

        with BeyondRaidPack(paths) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertEqual(pack.zone_table.source_ld, 1)
            self.assertTrue(any("invalid ZoneTable bounds" in w for w in pack.warnings))

        # All valid remaining replicas share seq=77 (LD 1 and LD 2); --backup-zonetable skips LD 1 -> picks LD 2
        with BeyondRaidPack(paths, backup_zonetable=True) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertEqual(pack.zone_table.source_ld, 2)

    def test_automatic_downstream_zonetable_fallback_when_newest_zis_corrupts_zone0(self) -> None:
        broken_entries = list(self.fx.zt_entries)
        broken_entries[0] = _encode_zone_entry(
            0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, [99] * 72
        )
        self.fx.write_reg(
            0, 1, 0, _make_zis(broken_entries, sequence=78, zone_bytes=self.fx.zone_bytes)
        )
        paths = self.fx.write_disks()

        with BeyondRaidPack(paths) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertIn(pack.zone_table.source_ld, (1, 2))
            self.assertTrue(any("ZoneTable fallback succeeded" in w for w in pack.warnings))
            self.assertEqual(pack.read_lun(0, 65536), self.fx.payload_hstripe)

    def test_same_sequence_zis_sector_level_healing_across_bad_sectors(self) -> None:
        paths = self.fx.write_disks()
        bad0 = BadSectorMap([(self.fx.phys_off(1, 0x1000), self.fx.phys_off(1, 0x1200))])
        bad1 = BadSectorMap([(self.fx.phys_off(1, 0x1400), self.fx.phys_off(1, 0x1600))])

        with BeyondRaidPack(paths, drop_lds=(2,), bad_sector_maps={0: bad0, 1: bad1}) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertTrue(any("healed bad sector" in w for w in pack.warnings))
            self.assertTrue(any(r.status == "healed" for r in pack.zis_replicas))
            self.assertEqual(pack.read_zone(4, 0, 16384), self.fx.payload_mir3)

    def test_ddrescue_mapfile_parsing_and_dual_disk_offset_split_bad_sector_recovery(self) -> None:
        map0 = self.root / "ld0.mapfile"
        map1 = self.root / "ld1.mapfile"

        rmmd0_off = 10 * SECTOR_BYTES
        z2_ld0_bad = self.fx.phys_off(50, 0)
        z4_ld0_bad = self.fx.phys_off(74, 0)
        z2_ld1_bad = self.fx.phys_off(50, 4096)
        z4_ld1_bad = self.fx.phys_off(74, 4096)

        map0.write_text(
            "# GNU ddrescue mapfile\n"
            "0x00000000  +  1\n"
            f"0x{rmmd0_off:08X}  0x00000200  -\n"
            f"0x{z2_ld0_bad:08X}  0x00000200  /\n"
            f"0x{z4_ld0_bad:08X}  0x00000200  *\n",
            encoding="utf-8",
        )
        map1.write_text(
            "# GNU ddrescue mapfile\n"
            "0x00000000  ?\n"
            f"0x{z2_ld1_bad:08X}  0x00000200  -\n"
            f"0x{z4_ld1_bad:08X}  0x00000200  ?\n",
            encoding="utf-8",
        )

        # Zero the bad sectors on disk to prove recovery uses parity/mirrors rather than stale zeros
        self.fx.disk_bufs[0][z2_ld0_bad : z2_ld0_bad + 512] = b"\x00" * 512
        self.fx.disk_bufs[1][z2_ld1_bad : z2_ld1_bad + 512] = b"\x00" * 512
        self.fx.disk_bufs[0][z4_ld0_bad : z4_ld0_bad + 512] = b"\x00" * 512
        self.fx.disk_bufs[1][z4_ld1_bad : z4_ld1_bad + 512] = b"\x00" * 512
        paths = self.fx.write_disks()

        with BeyondRaidPack(paths, bad_sector_maps={0: map0, 1: map1}) as pack:
            self.assertEqual(pack.disks[0].rmmd_source, "backup")
            self.assertEqual(pack.read_zone(2, 0, 65536), self.fx.payload_hstripe)
            self.assertGreater(pack.disk_read_errors, 0)
            self.assertEqual(pack.unrecoverable_sectors, 0)

        with BeyondRaidPack(paths, drop_lds=(2,), bad_sector_maps={0: map0, 1: map1}) as pack:
            self.assertEqual(pack.read_zone(4, 0, 16384), self.fx.payload_mir3)

    def test_drstripe4_ure_during_degraded_and_3disk_offset_split_bad_sectors(self) -> None:
        paths = self.fx.write_disks()

        # LD 0 missing + LD 1 bad sector -> 2-disk RDP P+Q recovers 100%
        bad1 = BadSectorMap([(self.fx.phys_off(62, 512), self.fx.phys_off(62, 1024))])
        with BeyondRaidPack(paths, drop_lds=(0,), bad_sector_maps={1: bad1}) as pack:
            self.assertEqual(pack.read_zone(3, 0, 65536), self.fx.payload_dr)

        # 3 disks with bad sectors at distinct 512 B offsets -> sub-block RDP recovers 100%
        bad0 = BadSectorMap([(self.fx.phys_off(62, 0), self.fx.phys_off(62, 512))])
        bad1_b = BadSectorMap([(self.fx.phys_off(62, 1024), self.fx.phys_off(62, 1536))])
        bad2 = BadSectorMap([(self.fx.phys_off(62, 2048), self.fx.phys_off(62, 2560))])
        with BeyondRaidPack(paths, bad_sector_maps={0: bad0, 1: bad1_b, 2: bad2}) as pack:
            self.assertEqual(pack.read_zone(3, 0, 65536), self.fx.payload_dr)

    def test_tolerate_read_errors_zero_fills_only_unrecoverable_512b_sector(self) -> None:
        paths = self.fx.write_disks()
        bad_off = self.fx.phys_off(50, 1024)
        bad_map = BadSectorMap([(bad_off, bad_off + SECTOR_BYTES)])

        with BeyondRaidPack(paths, bad_sector_maps={0: bad_map, 1: bad_map}) as pack:
            with self.assertRaises(BeyondRaidError):
                pack.read_zone(2, 0, 16384)

        with BeyondRaidPack(
            paths, bad_sector_maps={0: bad_map, 1: bad_map}, tolerate_read_errors=True
        ) as pack:
            got = pack.read_zone(2, 0, 16384)
            expected = bytearray(self.fx.payload_hstripe[:16384])
            expected[1024:1536] = b"\x00" * SECTOR_BYTES
            self.assertEqual(got, bytes(expected))
            self.assertEqual(pack.unrecoverable_sectors, 1)

    def test_live_oserror_injection_on_disk_handle_and_dis_lba0(self) -> None:
        buf = bytearray(16 * SECTOR_BYTES)
        buf[8 * SECTOR_BYTES : 9 * SECTOR_BYTES] = _make_dis(
            pack_id=self.fx.pack_id,
            ld=0,
            zm_replicas=self.fx.zm_reps,
            primary_rmmd_lba=10,
            pack_uuid=self.fx.pack_uuid,
        )
        stream = _FaultyStream(bytes(buf), bad_ranges=[(0, SECTOR_BYTES)])
        dis, lba = DisHeader.parse_from_stream(stream)
        self.assertEqual(lba, 8)
        self.assertEqual(dis.pack_id, self.fx.pack_id)

        paths = self.fx.write_disks()
        with BeyondRaidPack(paths) as pack:
            bad_off = self.fx.phys_off(50, 2048)
            pack.disks[0].fh.close()
            pack.disks[0].fh = _FaultyStream(
                bytes(self.fx.disk_bufs[0]), bad_ranges=[(bad_off, bad_off + SECTOR_BYTES)]
            )
            self.assertEqual(pack.read_zone(2, 0, 65536), self.fx.payload_hstripe)
            self.assertGreaterEqual(pack.disk_read_errors, 1)

    def test_cli_inspect_and_dump_lun_resilience_flags_and_stderr_report(self) -> None:
        paths = self.fx.write_disks()
        bad_off = self.fx.phys_off(50, 1024)
        map_path = self.root / "bad.mapfile"
        map_path.write_text(f"0x0 -\n0x{bad_off:X} 0x200 -\n", encoding="utf-8")
        out_bin = self.root / "lun_slice.bin"

        # 1. `inspect` with --force-zis-seq and --rmmd-source backup
        buf_out = io.StringIO()
        with contextlib.redirect_stdout(buf_out):
            rc = cli_main(
                [
                    "inspect",
                    "--force-zis-seq",
                    "77",
                    "--rmmd-source",
                    "backup",
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc, 0)
        out_txt = buf_out.getvalue()
        self.assertIn("ZONEMANAGER REPLICAS (ZIS)", out_txt)
        self.assertIn("[ACTIVE]", out_txt)
        self.assertIn("RMMD(backup:seq=5)=OK", out_txt)

        # 2. `dump-lun` with unrecoverable sector + --tolerate-read-errors emits stderr warning summary
        buf_out2 = io.StringIO()
        buf_err2 = io.StringIO()
        with contextlib.redirect_stdout(buf_out2), contextlib.redirect_stderr(buf_err2):
            rc2 = cli_main(
                [
                    "dump-lun",
                    "--offset",
                    "0",
                    "--length",
                    "4096",
                    "-o",
                    str(out_bin),
                    "--ddrescue-map",
                    f"0={map_path}",
                    "--ddrescue-map",
                    f"1={map_path}",
                    "--tolerate-read-errors",
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc2, 0)
        self.assertIn("unrecoverable zero-filled sectors: 1", buf_err2.getvalue())
        self.assertEqual(len(out_bin.read_bytes()), 4096)

    def test_unreadable_cat_sector_does_not_zero_neighbors_and_counts_unrecoverable_sectors(self) -> None:
        # Put cluster 73 (CAT sector 1, entry 0) -> Zone 4 cluster 0 in the same 64 KiB CAT page
        cat_sec1 = bytearray(SECTOR_BYTES)
        cat_sec1[0:7] = _encode_cat_entry(4, 0)
        for ld in (1, 2):
            self.fx.write_reg(ld, 26, SECTOR_BYTES, bytes(cat_sec1))
        paths = self.fx.write_disks()

        # Make CAT sector 0 unreadable on BOTH mirrors (LD 1 and LD 2)
        cat_sec0_off = self.fx.phys_off(26, 0)
        bad_cat0 = BadSectorMap([(cat_sec0_off, cat_sec0_off + SECTOR_BYTES)])

        # Strict mode: cluster 0 fails, while neighboring CAT sector 1 (cluster 73) still recovers 100%
        with BeyondRaidPack(paths, bad_sector_maps={1: bad_cat0, 2: bad_cat0}) as pack:
            with self.assertRaises(BeyondRaidError):
                pack.read_lun(0, 4096)
            self.assertEqual(pack.read_lun(73 * 4096, 4096), self.fx.payload_mir3[:4096])

        # Tolerate mode: cluster 0 zero-fills accurately (8 sectors = 4 KiB) without poisoning CAT sector 1
        with BeyondRaidPack(
            paths, bad_sector_maps={1: bad_cat0, 2: bad_cat0}, tolerate_read_errors=True
        ) as pack:
            self.assertEqual(pack.read_lun(0, 4096), b"\x00" * 4096)
            self.assertEqual(pack.unrecoverable_sectors, 8)
            self.assertEqual(pack.read_lun(73 * 4096, 4096), self.fx.payload_mir3[:4096])

    def test_tolerate_read_errors_keeps_zone0_strict_and_falls_back_cleanly(self) -> None:
        # Seq 78 points Zone 0 to region 99 where InfoTabl is valid but CATLooku sector is unreadable
        z0_partial = bytearray(0x4000)
        z0_partial[0:8] = Z0IT_MAGIC
        struct.pack_into("<IIII", z0_partial, 8, 1224, 0, 5, 50)
        struct.pack_into("<III", z0_partial, 24, 0x2000, 0x1000, 6)
        z0_partial[36:44] = b"CATLooku"
        for idx in range(1, 50):
            struct.pack_into("<I", z0_partial, 24 + idx * 24 + 8, 0xFFFFFFFF)
        struct.pack_into("<I", z0_partial, 12, crc32_ieee(z0_partial[:1224]))
        for ld in (0, 1, 2):
            self.fx.write_reg(ld, 99, 0, bytes(z0_partial))

        broken_entries = list(self.fx.zt_entries)
        broken_entries[0] = _encode_zone_entry(
            0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, [99] * 72
        )
        self.fx.write_reg(0, 1, 0, _make_zis(broken_entries, sequence=78, zone_bytes=self.fx.zone_bytes))
        paths = self.fx.write_disks()

        clt_bad_off = self.fx.phys_off(99, 0x2000)
        bad_clt = BadSectorMap([(clt_bad_off, clt_bad_off + SECTOR_BYTES)])

        with BeyondRaidPack(
            paths,
            bad_sector_maps={0: bad_clt, 1: bad_clt, 2: bad_clt},
            tolerate_read_errors=True,
        ) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertEqual(pack.unrecoverable_sectors, 0)
            self.assertEqual(pack.disk_read_errors, 0)
            self.assertTrue(any("ZoneTable fallback succeeded" in w for w in pack.warnings))
            self.assertEqual(pack.read_lun(0, 65536), self.fx.payload_hstripe)

    def test_downstream_catlooku_crc_mismatch_prefers_crc_clean_backup_zis(self) -> None:
        # Seq 78 points Zone 0 to region 99 with structurally parseable CATLooku (empty LUN CAT)
        # whose header CRC is corrupt; seq 77 is CRC-clean and maps the real data.
        z0_bad_clt = bytearray(0x4000)
        z0_bad_clt[0:8] = Z0IT_MAGIC
        struct.pack_into("<IIII", z0_bad_clt, 8, 1224, 0, 5, 50)
        struct.pack_into("<III", z0_bad_clt, 24, 0x2000, 0x1000, 6)
        z0_bad_clt[36:44] = b"CATLooku"
        for idx in range(1, 50):
            struct.pack_into("<I", z0_bad_clt, 24 + idx * 24 + 8, 0xFFFFFFFF)
        struct.pack_into("<I", z0_bad_clt, 12, crc32_ieee(z0_bad_clt[:1224]))

        clt = bytearray(0x400)
        clt[0:8] = CLT_MAGIC
        struct.pack_into("<HHI", clt, 8, 0x17E, 6, 16)
        struct.pack_into("<4I", clt, 0x10, 1, 0, 0, 0xFFFFFFFF)
        struct.pack_into("<I", clt, 0x114, 16)
        struct.pack_into("<I", clt, 0x11C, 0x1F)
        struct.pack_into("<H", clt, 0x15C, 1000)
        struct.pack_into("<I", clt, 0x118, crc32_zero(clt[:0x17E]) ^ 0x12345678)
        struct.pack_into("<I", clt, 0x200, 0)  # points LUN 0 at empty CAT zone 0
        z0_bad_clt[0x2000 : 0x2400] = clt
        for ld in (0, 1, 2):
            self.fx.write_reg(ld, 99, 0, bytes(z0_bad_clt))

        entries78 = list(self.fx.zt_entries)
        entries78[0] = _encode_zone_entry(
            0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, [99] * 72
        )
        self.fx.write_reg(0, 1, 0, _make_zis(entries78, sequence=78, zone_bytes=self.fx.zone_bytes))
        paths = self.fx.write_disks()

        # Default auto selection skips CRC-bad seq 78 and opens CRC-clean seq 77
        with BeyondRaidPack(paths) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertTrue(pack.z0it_crc_ok and pack.clt_crc_ok)
            self.assertTrue(any("CATLooku CRC mismatch" in w for w in pack.warnings))
            self.assertEqual(pack.read_lun(0, 65536), self.fx.payload_hstripe)

        # Explicit --force-zis-seq 78 still allows opening the CRC-bad candidate with warning
        with BeyondRaidPack(paths, force_zis_seq=78) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 78)
            self.assertFalse(pack.clt_crc_ok)
            self.assertTrue(any("CATLooku header CRC mismatch" in w for w in pack.warnings))

    def test_intact_zis_outranks_stitched_zis_and_peer_overlap_rejects_divergent_peer(self) -> None:
        # Part A: LD 0 has a bad sector in seq 77 body, LD 1 is completely intact -> intact LD 1 wins
        paths = self.fx.write_disks()
        bad0 = BadSectorMap([(self.fx.phys_off(1, 0x1000), self.fx.phys_off(1, 0x1200))])
        with BeyondRaidPack(paths, drop_lds=(2,), bad_sector_maps={0: bad0}) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 77)
            self.assertEqual(pack.zone_table.source_ld, 1)

        # Part B: LD 0 and LD 1 share identical seq 77 header, but disagree on overlapping sector 0x1200
        # (entry 1's region map starts at 456 + 160 = 0x268 -> inside sector 0x1200..0x1400);
        # peer healing must refuse to stitch them and fall back cleanly to intact seq 76 on LD 2.
        alt_entries = list(self.fx.zt_entries)
        alt_entries[1] = _encode_zone_entry(
            1, RedundancyType.MIRRORED, [1] * 24 + [2] * 24, list(range(30, 54)) * 2
        )
        self.fx.write_reg(1, 1, 0, _make_zis(alt_entries, sequence=77, zone_bytes=self.fx.zone_bytes))
        self.fx.write_reg(2, 1, 0, _make_zis(self.fx.zt_entries, sequence=76, zone_bytes=self.fx.zone_bytes))
        paths2 = self.fx.write_disks()
        bad1 = BadSectorMap([(self.fx.phys_off(1, 0x1400), self.fx.phys_off(1, 0x1600))])

        with BeyondRaidPack(paths2, bad_sector_maps={0: bad0, 1: bad1}) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 76)
            self.assertEqual(pack.zone_table.source_ld, 2)
            self.assertTrue(any("Refusing to heal" in w for w in pack.warnings))
            self.assertEqual(pack.read_zone(2, 0, 65536), self.fx.payload_hstripe)

    def test_rmmd_all_crc_bad_rejected_in_auto_mode_and_explicit_override_works(self) -> None:
        self.fx.disk_bufs[0][10 * 512 : 11 * 512] = _make_rmmd_seq(
            sectors_per_region=self.fx.spr,
            padding_sectors=self.fx.pad,
            zm_region_num=1,
            sequence=5,
            corrupt_crc=True,
        )
        self.fx.disk_bufs[0][12 * 512 : 13 * 512] = _make_rmmd_seq(
            sectors_per_region=self.fx.spr,
            padding_sectors=self.fx.pad,
            zm_region_num=1,
            sequence=999,
            corrupt_crc=True,
        )
        paths = self.fx.write_disks()

        with self.assertRaisesRegex(BeyondRaidError, r"no CRC-valid RMMD found.*--drop-ld 0"):
            BeyondRaidPack(paths)

        with BeyondRaidPack(paths, rmmd_source="primary") as pack:
            self.assertEqual(pack.disks[0].rmmd_source, "primary")
            self.assertFalse(pack.disks[0].rmmd.crc_ok)
            self.assertTrue(any("RMMD (primary) CRC mismatch" in w for w in pack.warnings))

    def test_unaligned_512b_read_spanning_two_damaged_sectors_recovers_all_bytes(self) -> None:
        paths = self.fx.write_disks()
        bad0_h = BadSectorMap([(self.fx.phys_off(50, 0), self.fx.phys_off(50, 512))])
        bad1_h = BadSectorMap([(self.fx.phys_off(50, 512), self.fx.phys_off(50, 1024))])
        with BeyondRaidPack(paths, bad_sector_maps={0: bad0_h, 1: bad1_h}) as pack:
            self.assertEqual(pack.read_zone(2, 256, 512), self.fx.payload_hstripe[256:768])

        bad0_m = BadSectorMap([(self.fx.phys_off(74, 0), self.fx.phys_off(74, 512))])
        bad1_m = BadSectorMap([(self.fx.phys_off(74, 512), self.fx.phys_off(74, 1024))])
        with BeyondRaidPack(paths, drop_lds=(2,), bad_sector_maps={0: bad0_m, 1: bad1_m}) as pack:
            self.assertEqual(pack.read_zone(4, 256, 512), self.fx.payload_mir3[256:768])

    def test_drstripe4_subblock_rdp_and_partial_cell_return(self) -> None:
        paths = self.fx.write_disks()

        # Part A: 2 disks bad at offset 0 (forces sub_len=512 RDP) + 3rd disk bad at offset 1024
        # (forces full-block 16 KiB RDP to fail and split to 512 B)
        bad0 = BadSectorMap([(self.fx.phys_off(62, 0), self.fx.phys_off(62, 512))])
        bad1 = BadSectorMap([(self.fx.phys_off(62, 0), self.fx.phys_off(62, 512))])
        bad2 = BadSectorMap([(self.fx.phys_off(62, 1024), self.fx.phys_off(62, 1536))])
        with BeyondRaidPack(paths, bad_sector_maps={0: bad0, 1: bad1, 2: bad2}) as pack:
            self.assertEqual(pack.read_zone(3, 0, 65536), self.fx.payload_dr)

        # Part B: Partial-cell RDP return — at sub_off=0, row 0 (d0_0, d1_0) is solvable via Q1 and P0
        # even while row 1 (d0_1, d1_1) cannot be solved because Q0 is also bad!
        bad_ld0 = BadSectorMap([
            (self.fx.phys_off(62, 0), self.fx.phys_off(62, 512)),
            (self.fx.phys_off(62, 16384), self.fx.phys_off(62, 16896)),
        ])
        bad_ld1 = BadSectorMap([
            (self.fx.phys_off(62, 0), self.fx.phys_off(62, 512)),
            (self.fx.phys_off(62, 16384), self.fx.phys_off(62, 16896)),
        ])
        bad_ld3 = BadSectorMap([(self.fx.phys_off(62, 0), self.fx.phys_off(62, 512))])
        with BeyondRaidPack(paths, bad_sector_maps={0: bad_ld0, 1: bad_ld1, 3: bad_ld3}) as pack:
            self.assertEqual(pack.read_zone(3, 0, 512), self.fx.payload_dr[0:512])
            self.assertEqual(pack.read_zone(3, 16384, 512), self.fx.payload_dr[16384:16896])
            with self.assertRaises(BeyondRaidError):
                pack.read_zone(3, 32768, 512)

    def test_dis_lba1_eio_short_bulk_read_and_runtime_bad_block_cache(self) -> None:
        # LBA 0 has valid DIS, LBA 1 raises EIO -> 512 B probe still parses LBA 0
        buf_lba0 = bytearray(16 * SECTOR_BYTES)
        buf_lba0[0:SECTOR_BYTES] = _make_dis(
            pack_id=self.fx.pack_id,
            ld=0,
            zm_replicas=self.fx.zm_reps,
            primary_rmmd_lba=10,
            pack_uuid=self.fx.pack_uuid,
        )
        stream_lba1_bad = _FaultyStream(bytes(buf_lba0), bad_ranges=[(SECTOR_BYTES, 2 * SECTOR_BYTES)])
        dis0, lba0 = DisHeader.parse_from_stream(stream_lba1_bad)
        self.assertEqual(lba0, 0)
        self.assertEqual(dis0.pack_id, self.fx.pack_id)

        # Short-returning stream with valid DIS at LBA 8 still parses LBA 8
        buf_lba8 = bytearray(16 * SECTOR_BYTES)
        buf_lba8[8 * SECTOR_BYTES : 9 * SECTOR_BYTES] = buf_lba0[0:SECTOR_BYTES]
        stream_short = _FaultyStream(bytes(buf_lba8), bad_ranges=[], max_chunk=512)
        dis8, lba8 = DisHeader.parse_from_stream(stream_short)
        self.assertEqual(lba8, 8)
        self.assertEqual(dis8.pack_id, self.fx.pack_id)

        # Runtime bad-block cache prevents re-hitting the same bad 512 B sector on repeated reads
        paths = self.fx.write_disks()
        with BeyondRaidPack(paths) as pack:
            bad_off = self.fx.phys_off(50, 2048)
            faulty = _FaultyStream(
                bytes(self.fx.disk_bufs[0]), bad_ranges=[(bad_off, bad_off + SECTOR_BYTES)]
            )
            pack.disks[0].fh.close()
            pack.disks[0].fh = faulty
            for _ in range(5):
                self.assertEqual(pack.read_zone(2, 2048, 512), self.fx.payload_hstripe[2048:2560])
            self.assertEqual(faulty.eio_hits, 1)
            self.assertEqual(len(pack.bad_sector_locations), 1)

    def test_cli_non_inspect_fallback_warnings_verify_parity_inconclusive_and_arg_guards(self) -> None:
        # Trigger automatic ZoneTable fallback (seq 78 corrupt -> seq 77)
        broken_entries = list(self.fx.zt_entries)
        broken_entries[0] = _encode_zone_entry(
            0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, [99] * 72
        )
        self.fx.write_reg(0, 1, 0, _make_zis(broken_entries, sequence=78, zone_bytes=self.fx.zone_bytes))
        paths = self.fx.write_disks()
        out_bin = self.root / "fallback_lun.bin"

        # 1. Non-inspect command (`dump-lun`) reports ZoneTable fallback warning on stderr
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            rc = cli_main(
                [
                    "dump-lun",
                    "--offset",
                    "0",
                    "--length",
                    "4096",
                    "-o",
                    str(out_bin),
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc, 0)
        self.assertIn("ZoneTable fallback succeeded", buf_err.getvalue())

        # 2. `verify-parity` marks 0-sample degraded zone as [INCONCLUSIVE] and returns exit code 2
        buf_out_vp, buf_err_vp = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out_vp), contextlib.redirect_stderr(buf_err_vp):
            rc_vp = cli_main(
                [
                    "verify-parity",
                    "--zone",
                    "2",
                    "--drop-ld",
                    "0",
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc_vp, 2)
        self.assertIn("[INCONCLUSIVE]", buf_out_vp.getvalue())

        # 3. `--force-zis-seq` + `--backup-zonetable` rejected at argparse level
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                cli_main(["inspect", "--force-zis-seq", "77", "--backup-zonetable", *(str(p) for p in paths)])
            self.assertNotEqual(cm.exception.code, 0)

        # 4. Duplicate `--ddrescue-map` LD rejected cleanly
        map_path = self.root / "empty.map"
        map_path.write_text("0x0 +\n", encoding="utf-8")
        buf_err_dup = io.StringIO()
        with contextlib.redirect_stderr(buf_err_dup):
            rc_dup = cli_main(
                [
                    "inspect",
                    "--ddrescue-map",
                    f"0={map_path}",
                    "--ddrescue-map",
                    f"0={map_path}",
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc_dup, 1)
        self.assertIn("Duplicate --ddrescue-map", buf_err_dup.getvalue())

        # 5. Unmatched `--ddrescue-map` LD emits a clear warning
        with BeyondRaidPack(paths, bad_sector_maps={9: map_path}) as pack:
            self.assertTrue(any("LD #9, which is not present" in w for w in pack.warnings))

    def test_zis_healing_rejects_zero_overlap_disjoint_peers_and_conflicting_donors(self) -> None:
        # Part A: LD 0 and LD 1 share identical seq=77 header, but have ZERO readable sectors
        # in common (LD 0 only readable on sector 0; LD 1 only readable on sectors 1..4).
        # Must refuse unverified stitching and fall back to intact seq=76 on LD 2!
        alt_entries = list(self.fx.zt_entries)
        alt_entries[2] = _encode_zone_entry(
            2, RedundancyType.HSTRIPE3, [0] * 12 + [1] * 12 + [2] * 12, list(range(60, 72)) * 3,
            block_size=16384,
        )
        self.fx.write_reg(1, 1, 0, _make_zis(alt_entries, sequence=77, zone_bytes=self.fx.zone_bytes))
        self.fx.write_reg(2, 1, 0, _make_zis(self.fx.zt_entries, sequence=76, zone_bytes=self.fx.zone_bytes))
        paths = self.fx.write_disks()

        # Table is 5 * 456 = 2280 bytes (5 sectors: 0x1000..0x1A00)
        bad0 = BadSectorMap([(self.fx.phys_off(1, 0x1200), self.fx.phys_off(1, 0x1A00))])
        bad1 = BadSectorMap([(self.fx.phys_off(1, 0x1000), self.fx.phys_off(1, 0x1200))])
        with BeyondRaidPack(paths, bad_sector_maps={0: bad0, 1: bad1}) as pack:
            self.assertEqual(pack.zone_table.header.sequence, 76)
            self.assertEqual(pack.zone_table.source_ld, 2)
            self.assertTrue(any("no readable overlapping ZoneTable sectors in common" in w for w in pack.warnings))
            self.assertEqual(pack.read_zone(2, 0, 65536), self.fx.payload_hstripe)

        # Part B: Conflicting peer group exclusion — LD 0, LD 1, and LD 2 all share identical
        # seq=77 header, with LD 0 missing sector 0x1000 and LD 1/LD 2 missing sector 0x1800,
        # while LD 1 and LD 2 disagree on sector 0x1000 (LD 2 points Zone 1 CAT at an empty region
        # that would silently return zeros). Meanwhile LD 3 holds an intact seq=76 fallback replica.
        # ALL healed seq=77 replicas MUST be excluded once the conflict is established, so recovery
        # falls back to intact seq=76 on LD 3 and returns the exact real LUN payload!
        wrong_cat_entries = list(self.fx.zt_entries)
        # Put the conflicting Zone 0 entry strictly inside LD 0's missing sector 0x1000..0x1200
        # so LD 1 and LD 2 both agree with LD 0 on all overlapping sectors 0x1200..0x1800,
        # and disagree ONLY on LD 0's missing sector 0x1000.
        wrong_cat_entries[0] = _encode_zone_entry(
            0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, [99] * 72
        )
        # Put valid Zone 0 InfoTabl + empty CATLooku in region 99 so even Zone 0 CRCs would pass if LD 2 won
        z0_empty_cat = bytearray(0x4000)
        z0_empty_cat[0:8] = Z0IT_MAGIC
        struct.pack_into("<IIII", z0_empty_cat, 8, 1224, 0, 5, 50)
        struct.pack_into("<III", z0_empty_cat, 24, 0x2000, 0x1000, 6)
        z0_empty_cat[36:44] = b"CATLooku"
        for idx in range(1, 50):
            struct.pack_into("<I", z0_empty_cat, 24 + idx * 24 + 8, 0xFFFFFFFF)
        struct.pack_into("<I", z0_empty_cat, 12, crc32_ieee(z0_empty_cat[:1224]))
        clt_empty = bytearray(0x400)
        clt_empty[0:8] = CLT_MAGIC
        struct.pack_into("<HHI", clt_empty, 8, 0x17E, 6, 16)
        struct.pack_into("<4I", clt_empty, 0x10, 1, 0, 0, 0xFFFFFFFF)
        struct.pack_into("<I", clt_empty, 0x114, 16)
        struct.pack_into("<I", clt_empty, 0x11C, 0x1F)
        struct.pack_into("<H", clt_empty, 0x15C, 1000)
        struct.pack_into("<I", clt_empty, 0x118, crc32_zero(clt_empty[:0x17E]))
        struct.pack_into("<I", clt_empty, 0x200, 0)
        z0_empty_cat[0x2000 : 0x2400] = clt_empty
        for ld in (0, 1, 2):
            self.fx.write_reg(ld, 99, 0, bytes(z0_empty_cat))

        self.fx.write_reg(0, 1, 0, _make_zis(self.fx.zt_entries, sequence=77, zone_bytes=self.fx.zone_bytes))
        self.fx.write_reg(1, 1, 0, _make_zis(self.fx.zt_entries, sequence=77, zone_bytes=self.fx.zone_bytes))
        self.fx.write_reg(2, 1, 0, _make_zis(wrong_cat_entries, sequence=77, zone_bytes=self.fx.zone_bytes))
        # Intact seq=76 fallback on LD 3 (RMMD+0x84 points to RN 1)
        self.fx.write_reg(3, 1, 0, _make_zis(self.fx.zt_entries, sequence=76, zone_bytes=self.fx.zone_bytes))
        paths2 = self.fx.write_disks()

        bad0_b = BadSectorMap([(self.fx.phys_off(1, 0x1000), self.fx.phys_off(1, 0x1200))])
        bad12_b = BadSectorMap([(self.fx.phys_off(1, 0x1800), self.fx.phys_off(1, 0x1A00))])
        with BeyondRaidPack(paths2, bad_sector_maps={0: bad0_b, 1: bad12_b, 2: bad12_b}) as pack2:
            self.assertEqual(pack2.zone_table.header.sequence, 76)
            self.assertEqual(pack2.zone_table.source_ld, 3)
            self.assertEqual(pack2.read_lun(0, 65536), self.fx.payload_hstripe)
            self.assertTrue(any("verified peer replicas disagree" in w for w in pack2.warnings))
            self.assertFalse(any(r.status == "healed" and r.sequence == 77 for r in pack2.zis_replicas))

    def test_raw_device_512b_sector_retries_4kn_escalation_and_isolated_rmmd_probe(self) -> None:
        paths = self.fx.write_disks()

        # Part A: is_raw_device=True with bad 512 B sectors at DIFFERENT offsets inside the SAME
        # 4 KiB block on LD 0 (offset 0..512) and LD 1 (offset 512..1024) -> all 8 sectors recover!
        with BeyondRaidPack(paths, drop_lds=(2,)) as pack:
            off0 = self.fx.phys_off(74, 0)
            off1 = self.fx.phys_off(74, 512)
            pack.disks[0].is_raw_device = True
            pack.disks[1].is_raw_device = True
            pack.disks[0].fh.close()
            pack.disks[1].fh.close()
            pack.disks[0].fh = _FaultyStream(bytes(self.fx.disk_bufs[0]), [(off0, off0 + 512)])
            pack.disks[1].fh = _FaultyStream(bytes(self.fx.disk_bufs[1]), [(off1, off1 + 512)])
            self.assertEqual(pack.read_zone(4, 0, 4096), self.fx.payload_mir3[:4096])
            # Runtime bad map cached ONLY the confirmed 512 B bad sector on LD 0 (not 4 KiB!),
            # and LD 1's 4 KiB read failure did NOT poison its neighboring healthy sectors.
            self.assertEqual(pack.disks[0]._runtime_bad_map.ranges, ((off0, off0 + 512),))
            self.assertEqual(pack.disks[1]._runtime_bad_map.ranges, ())

        # Part B: Genuine 4Kn raw stream (raises EINVAL on non-4096 aligned reads) auto-escalates
        class _Raw4KnStream(io.BytesIO):
            def read(self, size: int | None = -1) -> bytes:
                pos = self.tell()
                if (pos % 4096) != 0 or (size is not None and size >= 0 and (size % 4096) != 0):
                    raise OSError(errno.EINVAL, "4Kn alignment required")
                return super().read(size)

        with BeyondRaidPack(paths) as pack:
            pack.disks[0].is_raw_device = True
            pack.disks[0].fh.close()
            pack.disks[0].fh = _Raw4KnStream(bytes(self.fx.disk_bufs[0]))
            self.assertEqual(pack.disks[0].read_region(74, 512, 512), self.fx.payload_mir3[512:1024])
            self.assertEqual(pack.disks[0].raw_sector_size, 4096)

        # Part C: Raw RMMD probe isolates Primary LBA 10 (off=5120) from Backup LBA 12 (off=6144)
        # even though both sit inside the same 4 KiB block [4096, 8192)!
        dis0 = DisHeader.parse(bytes(self.fx.disk_bufs[0][0:512]))
        rmmd_stream = _FaultyStream(
            bytes(self.fx.disk_bufs[0]), bad_ranges=[(10 * 512, 11 * 512)]
        )
        rmmd, src, warns, err_lbas = BeyondRaidPack._read_rmmd(
            rmmd_stream,
            len(self.fx.disk_bufs[0]),
            dis0,
            Path("/dev/fake0"),
            is_raw_device=True,
            rmmd_source="auto",
        )
        self.assertEqual(src, "backup")
        self.assertTrue(rmmd.crc_ok)
        self.assertEqual(err_lbas, [10])
        self.assertTrue(any("primary RMMD unreadable" in w for w in warns))

        # Part D: Explicit --rmmd-source primary short-circuits and never touches a bad backup RMMD
        bad_backup_rmmd = BadSectorMap([(12 * 512, 13 * 512)])
        with BeyondRaidPack(paths, rmmd_source="primary", bad_sector_maps={0: bad_backup_rmmd}) as pack:
            self.assertEqual(pack.disks[0].rmmd_source, "primary")
            self.assertEqual(pack.disk_read_errors, 0)

    def test_nonexistent_lun_not_masked_by_tolerate_and_verify_parity_read_err_status(self) -> None:
        paths = self.fx.write_disks()

        # Nonexistent LUN 99 must raise even when tolerate_read_errors=True
        with BeyondRaidPack(paths, tolerate_read_errors=True) as pack:
            with self.assertRaisesRegex(BeyondRaidError, "LUN 99 does not exist"):
                pack.read_lun(0, 4096, lun_index=99)

        # BadSectorMap.add_range merges overlapping & adjacent intervals cleanly
        bm = BadSectorMap([(0, 512), (1024, 1536)])
        bm.add_range(512, 1024)
        self.assertEqual(bm.ranges, ((0, 1536),))
        self.assertTrue(bm.intersects(700, 800))

        # verify-parity prints [READ-ERR] (not [PASS]) and exits 2 when a sampled mirror hits a read error
        z4_off = self.fx.phys_off(74, 0)
        map_path = self.root / "z4_bad.map"
        map_path.write_text(f"0x0 -\n0x{z4_off:X} 0x200 -\n", encoding="utf-8")
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            rc = cli_main(
                [
                    "verify-parity",
                    "--zone",
                    "4",
                    "--ddrescue-map",
                    f"0={map_path}",
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc, 2)
        self.assertIn("[READ-ERR]", buf_out.getvalue())
        self.assertNotIn("[PASS]", buf_out.getvalue())


if __name__ == "__main__":
    unittest.main()
