"""Unit tests for BeyondRAID on-disk structures, CRCs, CAT decoding, and RAID reconstruction.

Runs completely offline using synthetic in-memory/temp disk images (no real Drobo
dumps required).
"""

from __future__ import annotations

import os
import struct
import tempfile
import unittest
from pathlib import Path

from beyondraid.recovery import (
    BeyondRaidError,
    BeyondRaidPack,
    CatEntry,
    DisHeader,
    RedundancyType,
    RmmdHeader,
    ZoneTableHeader,
    crc32_ieee,
    crc32_zero,
)
from beyondraid.recovery.models import (
    CAT_ENTRIES_PER_SECTOR,
    CLT_MAGIC,
    CLUSTER_BYTES,
    DIS_EXPUNGE_MAGIC,
    DIS_MAGIC,
    DIS_SENTINEL,
    RMMD_MAGIC,
    SECTOR_BYTES,
    Z0IT_MAGIC,
    ZIS_MAGIC,
    ZONE_ENTRY_SIZE,
)


def _make_dis(
    *,
    pack_id: int,
    ld: int,
    zm_replicas: list[tuple[int, int]],
    primary_rmmd_lba: int = 1152,
    backup_rmmd_lba: int = 0,
    disk_flags: int = 0,
    model: str = "Drobo5N",
    pack_uuid: bytes = bytes.fromhex("04f2282bda842438"),
) -> bytes:
    buf = bytearray(SECTOR_BYTES)
    struct.pack_into("<II", buf, 0x000, DIS_MAGIC, 16)
    struct.pack_into("<I", buf, 0x00C, pack_id)
    struct.pack_into("<II", buf, 0x044, ld, 1 << ld)
    struct.pack_into("<I", buf, 0x05C, DIS_SENTINEL)
    struct.pack_into("<I", buf, 0x060, crc32_zero(buf[0x000:0x060]))

    struct.pack_into("<I", buf, 0x068, 100)
    struct.pack_into("<II", buf, 0x06C, DIS_MAGIC, 19)
    struct.pack_into("<HH", buf, 0x074, 18, 2)
    struct.pack_into("<I", buf, 0x078, pack_id)
    buf[0x07C:0x084] = pack_uuid
    struct.pack_into("<II", buf, 0x084, 5, 0x0F)
    m_bytes = model.encode("ascii")[:15]
    buf[0x090 : 0x090 + len(m_bytes)] = m_bytes
    for i, (zld, zrn) in enumerate(zm_replicas[:3]):
        struct.pack_into("<HHI", buf, 0x0B0 + i * 8, zld, 0, zrn)
    struct.pack_into("<I", buf, 0x064, crc32_ieee(buf[0x068 : 0x068 + 96]))

    struct.pack_into("<H", buf, 0x134, ld)
    struct.pack_into(
        "<6I",
        buf,
        0x138,
        1 << ld,
        disk_flags,
        42,
        primary_rmmd_lba,
        backup_rmmd_lba,
        DIS_SENTINEL,
    )
    struct.pack_into("<I", buf, 0x150, crc32_zero(buf[0x134:0x150]))

    struct.pack_into("<II", buf, 0x154, DIS_EXPUNGE_MAGIC, 0)
    struct.pack_into("<I", buf, 0x15C, crc32_zero(buf[0x154:0x15C]))
    buf[0x160 : 0x160 + 12] = b"NOT EXPUNGED"
    return bytes(buf)


def _make_rmmd(
    *,
    sectors_per_region: int,
    padding_sectors: int,
    zm_region_num: int,
) -> bytes:
    buf = bytearray(SECTOR_BYTES)
    buf[0:4] = RMMD_MAGIC
    struct.pack_into(">IIIQQ", buf, 0x04, 8, 12, sectors_per_region, 1, 0x600)
    struct.pack_into(">I", buf, 0x74, 3)
    buf[0x78] = padding_sectors
    struct.pack_into(">I", buf, 0x84, zm_region_num)
    struct.pack_into(">I", buf, 0x70, crc32_zero(buf))
    return bytes(buf)


def _encode_zone_entry(
    zone_num: int,
    redundancy: RedundancyType,
    lds: list[int],
    rns: list[int],
    flags: int = 1,
    block_size: int = 16384,
) -> bytes:
    buf = bytearray(ZONE_ENTRY_SIZE)
    struct.pack_into("<II", buf, 0, zone_num, int(redundancy))
    lds_pad = (lds + [0xFFFF] * 72)[:72]
    rns_pad = (rns + [0] * 72)[:72]
    struct.pack_into("<72H", buf, 0x08, *lds_pad)
    struct.pack_into("<72I", buf, 0x98, *rns_pad)
    struct.pack_into("<4I", buf, 0x1B8, flags, 0, 0, block_size)
    return bytes(buf)


def _encode_cat_entry(zone_num: int, cluster: int, hash_key: int = 0x0101, ts: int = 1) -> bytes:
    b0 = zone_num & 0xFF
    b1 = ((zone_num >> 8) & 0x3F) | ((cluster & 0x03) << 6)
    b2 = (cluster >> 2) & 0xFF
    b3 = (cluster >> 10) & 0xFF
    b4 = (hash_key & 0x07) | (((zone_num >> 14) & 0x0F) << 3)
    b5 = (hash_key >> 8) & 0xFF
    b6 = ts & 0xFF
    return bytes([b0, b1, b2, b3, b4, b5, b6])


class TestModelsAndCrcs(unittest.TestCase):
    def test_cat_entry_18bit_zone_and_cluster(self) -> None:
        # Test high zone numbers > 16383 (uses upper 4 bits in byte 4 bits 3..6)
        for znum, clus, hk, ts in [
            (9, 0x2054, 0x0101, 0x01),
            (132, 0x3FFFF, 0xFF07, 0xFE),
            (0x3ABCD, 0x12345, 0x0503, 0x77),
            ((1 << 18) - 1, (1 << 18) - 1, 0x0707, 0xFF),
        ]:
            raw = _encode_cat_entry(znum, clus, hk, ts)
            ent = CatEntry.parse(raw)
            self.assertEqual(ent.zone_num, znum)
            self.assertEqual(ent.cluster_in_zone, clus)
            self.assertEqual(ent.hash_key, hk)
            self.assertEqual(ent.timestamp, ts)
            self.assertTrue(ent.is_allocated)

        empty = CatEntry.parse(b"\x00" * 7)
        self.assertFalse(empty.is_allocated)

    def test_dis_and_rmmd_roundtrip(self) -> None:
        sec = _make_dis(pack_id=0xCE5B8510, ld=2, zm_replicas=[(0, 10), (1, 11), (2, 12)])
        dis = DisHeader.parse(sec)
        self.assertEqual(dis.pack_id, 0xCE5B8510)
        self.assertEqual(dis.ld, 2)
        self.assertTrue(dis.section_a_crc_ok)
        self.assertTrue(dis.pack_crc_ok)
        self.assertTrue(dis.per_disk_crc_ok)
        self.assertTrue(dis.expunge_crc_ok)
        self.assertEqual(dis.model, "Drobo5N")
        self.assertEqual(dis.zm_replicas, ((0, 10), (1, 11), (2, 12)))

        rmmd_raw = _make_rmmd(sectors_per_region=87360, padding_sectors=64, zm_region_num=0x7C3)
        rmmd = RmmdHeader.parse(rmmd_raw)
        self.assertTrue(rmmd.crc_ok)
        self.assertEqual(rmmd.sectors_per_region, 87360)
        self.assertEqual(rmmd.padding_sectors, 64)
        self.assertEqual(rmmd.region_stride_sectors, 87424)
        self.assertEqual(rmmd.zm_region_num, 0x7C3)

    def test_redundancy_geometry_matches_runesa(self) -> None:
        self.assertEqual(RedundancyType.MIRRORED.region_count, 48)
        self.assertEqual(RedundancyType.MIRRORED3.region_count, 72)
        self.assertEqual(RedundancyType.HSTRIPE3.region_count, 36)
        self.assertEqual(RedundancyType.HSTRIPE4.region_count, 32)
        self.assertEqual(RedundancyType.HSTRIPE5.region_count, 30)
        self.assertEqual(RedundancyType.HSTRIPE7.region_count, 28)
        self.assertEqual(RedundancyType.HSTRIPE9.region_count, 27)
        self.assertEqual(RedundancyType.DRSTRIPE4.region_count, 48)
        self.assertEqual(RedundancyType.DRSTRIPE5.region_count, 40)
        self.assertEqual(RedundancyType.DRSTRIPE6.region_count, 36)
        self.assertEqual(RedundancyType.DRSTRIPE8.region_count, 32)
        self.assertEqual(RedundancyType.DRSTRIPE10.region_count, 30)
        self.assertEqual(RedundancyType.MSTRIPE4.region_count, 48)
        self.assertEqual(RedundancyType.M3STRIPE6.region_count, 72)


class TestSyntheticPackRecovery(unittest.TestCase):
    """Build a compact synthetic 4-disk BeyondRAID pack and verify normal + degraded reads."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        # Compact geometry: 64 data sectors (32 KiB) per region, 8 padding sectors -> 72-sector stride
        # Note: 32 KiB is divisible by 16 KiB stripe block size and 4 KiB cluster size!
        self.spr = 64
        self.pad = 8
        self.stride_bytes = (self.spr + self.pad) * SECTOR_BYTES
        self.reg_bytes = self.spr * SECTOR_BYTES  # 32 KiB
        self.zone_bytes = 24 * self.reg_bytes     # 768 KiB
        self.pack_id = 0x12345678

        # Allocate regions across 4 disks (LD 0..3):
        # Region 1 on LD 0, 1, 2: ZoneManager replicas
        # Zone 0 (Mirrored):   Copy A on LD 0 RN 2..25, Copy B on LD 1 RN 2..25
        # Zone 1 (CAT Zone 0, Mirrored): Copy A on LD 1 RN 26..49, Copy B on LD 2 RN 26..49
        # Zone 2 (HStripe3):   Col 0 on LD 0 RN 50..61, Col 1 on LD 1 RN 50..61, P on LD 2 RN 50..61
        # Zone 3 (MStripe4):   Col 0 on LD 0 RN 62..73, Col 1 on LD 1 RN 62..73,
        #                      Mir 0 on LD 2 RN 62..73, Mir 1 on LD 3 RN 62..73
        # Zone 4 (Mirrored3):  Copy A LD 0 RN 74..97, Copy B LD 1 RN 74..97, Copy C LD 2 RN 74..97
        # Zone 5 (DRStripe4):  Col 0 LD 0 RN 98..109, Col 1 LD 1 RN 98..109,
        #                      P LD 2 RN 98..109, Q LD 3 RN 98..109
        num_regions = 112
        self.disk_bufs = {ld: bytearray(num_regions * self.stride_bytes) for ld in range(4)}

        def write_reg(ld: int, rn: int, off: int, data: bytes) -> None:
            pos = rn * self.stride_bytes + off
            self.disk_bufs[ld][pos : pos + len(data)] = data

        # Write DIS + primary RMMD at LBA 10 (and backup RMMD at LBA 12 on LD 0 to test fallback!)
        zm_reps = [(0, 1), (1, 1), (2, 1)]
        for ld in range(4):
            dis = _make_dis(
                pack_id=self.pack_id,
                ld=ld,
                zm_replicas=zm_reps,
                primary_rmmd_lba=10,
                backup_rmmd_lba=12,
            )
            self.disk_bufs[ld][0:512] = dis
            rmmd = _make_rmmd(sectors_per_region=self.spr, padding_sectors=self.pad, zm_region_num=1)
            self.disk_bufs[ld][10 * 512 : 11 * 512] = rmmd
            self.disk_bufs[ld][12 * 512 : 13 * 512] = rmmd

        # Build ZoneTable (6 zones: 0..5)
        # Zone 0 is MIRRORED3 across LD 0, 1, 2 (just like a Dual-Disk-Redundancy Drobo pack!)
        zt_entries = [
            _encode_zone_entry(
                0, RedundancyType.MIRRORED3,
                [0] * 24 + [1] * 24 + [2] * 24,
                list(range(2, 26)) * 3,
            ),
            _encode_zone_entry(
                1, RedundancyType.MIRRORED,
                [1] * 24 + [2] * 24,
                list(range(26, 50)) + list(range(26, 50)),
            ),
            _encode_zone_entry(
                2, RedundancyType.HSTRIPE3,
                [0] * 12 + [1] * 12 + [2] * 12,
                list(range(50, 62)) * 3,
                block_size=16384,
            ),
            _encode_zone_entry(
                3, RedundancyType.MSTRIPE4,
                [0] * 12 + [1] * 12 + [2] * 12 + [3] * 12,
                list(range(62, 74)) * 4,
                block_size=16384,
            ),
            _encode_zone_entry(
                4, RedundancyType.MIRRORED3,
                [0] * 24 + [1] * 24 + [2] * 24,
                list(range(74, 98)) * 3,
            ),
            _encode_zone_entry(
                5, RedundancyType.DRSTRIPE4,
                [0] * 12 + [1] * 12 + [2] * 12 + [3] * 12,
                list(range(98, 110)) * 4,
                block_size=16384,
            ),
        ]

        zis = bytearray(0x1000 + len(zt_entries) * ZONE_ENTRY_SIZE)
        zis[0:8] = ZIS_MAGIC
        struct.pack_into("<IIII", zis, 8, 0, 56, 9, 77)
        struct.pack_into("<3H", zis, 0x1A, 0, 1, 2)
        struct.pack_into("<3I", zis, 0x20, 1, 1, 1)
        struct.pack_into("<III", zis, 0x2C, 0x1000, len(zt_entries), self.zone_bytes)
        struct.pack_into("<I", zis, 8, crc32_zero(zis[:56]))
        for idx, ze in enumerate(zt_entries):
            zis[0x1000 + idx * ZONE_ENTRY_SIZE : 0x1000 + (idx + 1) * ZONE_ENTRY_SIZE] = ze

        for ld in (0, 1, 2):
            write_reg(ld, 1, 0, bytes(zis))

        # Populate Zone 0: InfoTabl at 0x0000 and CATLooku at 0x2000
        z0 = bytearray(0x4000)
        z0[0:8] = Z0IT_MAGIC
        z0it_sz = 1224
        struct.pack_into("<IIII", z0, 8, z0it_sz, 0, 5, 50)
        # Entry 0: CATLooku at 0x2000, size 0x1000, ver 6
        struct.pack_into("<III", z0, 24, 0x2000, 0x1000, 6)
        z0[36:44] = b"CATLooku"
        for idx in range(1, 50):
            struct.pack_into("<I", z0, 24 + idx * 24 + 8, 0xFFFFFFFF)
        struct.pack_into("<I", z0, 12, crc32_ieee(z0[:z0it_sz]))

        # CATLooku header at 0x2000
        clt = bytearray(0x400)
        clt[0:8] = CLT_MAGIC
        struct.pack_into("<HHI", clt, 8, 0x17E, 6, 16)
        struct.pack_into("<4I", clt, 0x10, 1, 0, 0, 0xFFFFFFFF)  # LUN 0: 1 CAT zone
        struct.pack_into("<I", clt, 0x114, 16)
        struct.pack_into("<I", clt, 0x11C, 0x1F)
        struct.pack_into("<H", clt, 0x15C, 1000)
        struct.pack_into("<I", clt, 0x118, crc32_zero(clt[:0x17E]))
        struct.pack_into("<I", clt, 0x200, 1)  # CAT Zone 0 -> Zone 1
        z0[0x2000 : 0x2400] = clt

        for ld in (0, 1, 2):
            write_reg(ld, 2, 0, bytes(z0))

        # Populate test payloads into Zones 2 (HStripe3), 3 (MStripe4), 4 (Mirrored3), 5 (DRStripe4)
        self.payload_hstripe = os.urandom(65536)   # 4 stripe blocks = 16 clusters across Col0 & Col1
        self.payload_mstripe = os.urandom(65536)
        self.payload_mir3 = os.urandom(16384)
        self.payload_dr = os.urandom(65536)

        # Write HStripe3 (Zone 2): bs=16384, data_cols=2
        for s in range(2):  # 2 stripes of 32 KiB each = 64 KiB
            c0 = self.payload_hstripe[s * 32768 : s * 32768 + 16384]
            c1 = self.payload_hstripe[s * 32768 + 16384 : (s + 1) * 32768]
            p = bytes(a ^ b for a, b in zip(c0, c1))
            write_reg(0, 50, s * 16384, c0)
            write_reg(1, 50, s * 16384, c1)
            write_reg(2, 50, s * 16384, p)

        # Write MStripe4 (Zone 3): bs=16384, data_cols=2, mirrored onto LD 2 & LD 3
        for s in range(2):
            c0 = self.payload_mstripe[s * 32768 : s * 32768 + 16384]
            c1 = self.payload_mstripe[s * 32768 + 16384 : (s + 1) * 32768]
            write_reg(0, 62, s * 16384, c0)
            write_reg(2, 62, s * 16384, c0)
            write_reg(1, 62, s * 16384, c1)
            write_reg(3, 62, s * 16384, c1)

        # Write Mirrored3 (Zone 4)
        for ld in (0, 1, 2):
            write_reg(ld, 74, 0, self.payload_mir3)

        # Write DRStripe4 (Zone 5): bs=16384, data_cols=2, rows=2 (p=3), P on LD 2, RDP Q on LD 3
        # Super-stripe 0 (rows 0, 1):
        #   P[0] = D0[0] ^ D1[0], P[1] = D0[1] ^ D1[1]
        #   Q[0] = D0[0] ^ D1[1], Q[1] = D1[0] ^ P[1]
        d0_0 = self.payload_dr[0:16384]
        d1_0 = self.payload_dr[16384:32768]
        d0_1 = self.payload_dr[32768:49152]
        d1_1 = self.payload_dr[49152:65536]
        p_0 = bytes(a ^ b for a, b in zip(d0_0, d1_0))
        p_1 = bytes(a ^ b for a, b in zip(d0_1, d1_1))
        q_0 = bytes(a ^ b for a, b in zip(d0_0, d1_1))
        q_1 = bytes(a ^ b for a, b in zip(d1_0, p_1))
        write_reg(0, 98, 0, d0_0)
        write_reg(0, 98, 16384, d0_1)
        write_reg(1, 98, 0, d1_0)
        write_reg(1, 98, 16384, d1_1)
        write_reg(2, 98, 0, p_0)
        write_reg(2, 98, 16384, p_1)
        write_reg(3, 98, 0, q_0)
        write_reg(3, 98, 16384, q_1)

        # Populate CAT Zone 1: map LUN clusters:
        #   0..15  -> Zone 2 (HStripe3) clusters 0..15
        #   16..31 -> Zone 3 (MStripe4) clusters 0..15
        #   32..35 -> Zone 4 (Mirrored3) clusters 0..3
        #   36..51 -> Zone 5 (DRStripe4) clusters 0..15
        #   52     -> unallocated (all zeros)
        cat_sec0 = bytearray(SECTOR_BYTES)
        for i in range(16):
            cat_sec0[i * 7 : (i + 1) * 7] = _encode_cat_entry(2, i)
        for i in range(16):
            cat_sec0[(16 + i) * 7 : (17 + i) * 7] = _encode_cat_entry(3, i)
        for i in range(4):
            cat_sec0[(32 + i) * 7 : (33 + i) * 7] = _encode_cat_entry(4, i)
        for i in range(16):
            cat_sec0[(36 + i) * 7 : (37 + i) * 7] = _encode_cat_entry(5, i)
        for ld in (1, 2):
            write_reg(ld, 26, 0, bytes(cat_sec0))

        # Write out disk images in shuffled order!
        self.disk_paths: list[Path] = []
        for ld in (2, 0, 3, 1):
            p = self.root / f"synth_ld{ld}.img"
            p.write_bytes(self.disk_bufs[ld])
            self.disk_paths.append(p)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_healthy_and_single_disk_degraded_all_modes(self) -> None:
        for drop in [(), (0,), (1,), (2,), (3,)]:
            with BeyondRaidPack(self.disk_paths, drop_lds=drop) as pack:
                self.assertEqual(pack.pack_id, self.pack_id)
                self.assertTrue(pack.z0it_crc_ok)
                self.assertTrue(pack.clt_crc_ok)
                self.assertEqual(pack.read_lun(0, 65536), self.payload_hstripe)
                self.assertEqual(pack.read_lun(16 * CLUSTER_BYTES, 65536), self.payload_mstripe)
                self.assertEqual(pack.read_lun(32 * CLUSTER_BYTES, 16384), self.payload_mir3)
                self.assertEqual(pack.read_lun(36 * CLUSTER_BYTES, 65536), self.payload_dr)
                # Unallocated cluster returns zeros
                self.assertEqual(pack.read_lun(52 * CLUSTER_BYTES, CLUSTER_BYTES), b"\x00" * CLUSTER_BYTES)

    def test_mirrored3_survives_two_missing_disks(self) -> None:
        with BeyondRaidPack(self.disk_paths, drop_lds=(0, 1)) as pack:
            # ZoneTable loads from LD 2 replica; Zone 4 (Mirrored3) still recovers from LD 2!
            self.assertEqual(pack.read_zone(4, 0, 16384), self.payload_mir3)

    def test_hstripe3_fails_cleanly_on_two_missing_disks(self) -> None:
        with BeyondRaidPack(self.disk_paths, drop_lds=(0, 1)) as pack:
            with self.assertRaises(BeyondRaidError):
                pack.read_zone(2, 0, 4096)

    def test_parity_verification(self) -> None:
        with BeyondRaidPack(self.disk_paths) as pack:
            for znum in (0, 1, 2, 3, 4, 5):
                chk, bad, _ = pack.verify_zone_parity(znum, samples=16)
                self.assertGreater(chk, 0)
                self.assertEqual(bad, 0)

    def test_drstripe4_survives_all_six_double_disk_failures(self) -> None:
        # All C(4, 2) = 6 pairs of missing disks (including data+data, data+P, data+Q, P+Q).
        # Note: Zone 0 & ZM replicas live on LD 0,1,2 so at least one of LD 0,1,2 always survives!
        import itertools

        for drop_pair in itertools.combinations(range(4), 2):
            with BeyondRaidPack(self.disk_paths, drop_lds=drop_pair) as pack:
                self.assertEqual(
                    pack.read_zone(5, 0, 65536),
                    self.payload_dr,
                    f"DRStripe4 2-disk RDP recovery failed dropping {drop_pair}",
                )
                # Also test unaligned sub-block slices crossing stripe/row boundaries
                self.assertEqual(
                    pack.read_zone(5, 4096, 40960),
                    self.payload_dr[4096 : 4096 + 40960],
                    f"DRStripe4 unaligned slice failed dropping {drop_pair}",
                )

    def test_drstripe4_fails_cleanly_on_three_missing_disks(self) -> None:
        with BeyondRaidPack(self.disk_paths, drop_lds=(0, 1, 3)) as pack:
            with self.assertRaises(BeyondRaidError):
                pack.read_zone(5, 0, 4096)

    def test_drstripe5_6_8_10_rdp_solver_all_widths_and_zero_padding(self) -> None:
        """Verify DRStripe5 (pad=1, 12 KiB), DRStripe6, DRStripe8, and DRStripe10 (pad=2) RDP math."""
        import itertools

        # Test each DRStripe width on a compact synthetic pack with the exact real block size!
        for red in (
            RedundancyType.DRSTRIPE5,
            RedundancyType.DRSTRIPE6,
            RedundancyType.DRSTRIPE8,
            RedundancyType.DRSTRIPE10,
        ):
            p = red.rdp_prime
            m = red.rdp_rows
            pad = red.rdp_zero_pad_cols
            data_cols = red.data_width
            width = red.stripe_width
            rpc = red.regs_per_col
            bs = red.default_block_size  # 12 KiB for DRStripe5/6, 16 KiB for DRStripe8/10
            # Choose region_data_bytes = m * bs (exact 1 super-stripe per region -> tiny fast image!)
            reg_bytes = m * bs
            spr = reg_bytes // SECTOR_BYTES
            pad_sec = 8
            stride_bytes = (spr + pad_sec) * SECTOR_BYTES

            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                # Regions: RN 1 = ZM, RN 2..25 = Zone 0 (Mirrored3), RN 26..25+rpc = Zone 1 (DRStripe*)
                num_regs = 26 + rpc + 2
                bufs = {ld: bytearray(num_regs * stride_bytes) for ld in range(width)}

                def wreg(ld: int, rn: int, off: int, data: bytes) -> None:
                    pos = rn * stride_bytes + off
                    bufs[ld][pos : pos + len(data)] = data

                zm_reps = [(0, 1), (1, 1), (2, 1)]
                for ld in range(width):
                    bufs[ld][0:512] = _make_dis(
                        pack_id=0xCAFEBABE, ld=ld, zm_replicas=zm_reps, primary_rmmd_lba=10
                    )
                    bufs[ld][10 * 512 : 11 * 512] = _make_rmmd(
                        sectors_per_region=spr, padding_sectors=pad_sec, zm_region_num=1
                    )

                z0_ent = _encode_zone_entry(
                    0,
                    RedundancyType.MIRRORED3,
                    [0] * 24 + [1] * 24 + [2] * 24,
                    list(range(2, 26)) * 3,
                )
                dr_lds = [c for c in range(width) for _ in range(rpc)]
                dr_rns = [26 + r for _ in range(width) for r in range(rpc)]
                z1_ent = _encode_zone_entry(1, red, dr_lds, dr_rns, block_size=bs)

                zis = bytearray(0x1000 + 2 * ZONE_ENTRY_SIZE)
                zis[0:8] = ZIS_MAGIC
                struct.pack_into("<IIII", zis, 8, 0, 56, 9, 1)
                struct.pack_into("<3H", zis, 0x1A, 0, 1, 2)
                struct.pack_into("<3I", zis, 0x20, 1, 1, 1)
                struct.pack_into("<III", zis, 0x2C, 0x1000, 2, 24 * reg_bytes)
                struct.pack_into("<I", zis, 8, crc32_zero(zis[:56]))
                zis[0x1000 : 0x1000 + ZONE_ENTRY_SIZE] = z0_ent
                zis[0x1000 + ZONE_ENTRY_SIZE : 0x1000 + 2 * ZONE_ENTRY_SIZE] = z1_ent
                for ld in (0, 1, 2):
                    wreg(ld, 1, 0, bytes(zis))

                # Minimal Zone 0 (InfoTabl + CATLooku with 1 CAT zone pointing to 0)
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
                struct.pack_into("<I", clt, 0x118, crc32_zero(clt[:0x17E]))
                z0[0x2000 : 0x2400] = clt
                for ld in (0, 1, 2):
                    wreg(ld, 2, 0, bytes(z0))

                # Encode 1 full super-stripe of random data using the exact buildXOR2DWindows RDP rule
                payload = os.urandom(m * data_cols * bs)
                grid = [[0] * p for _ in range(m)]
                for r in range(m):
                    p_val = 0
                    for k in range(data_cols):
                        off = (r * data_cols + k) * bs
                        blk = payload[off : off + bs]
                        val = int.from_bytes(blk, "little")
                        grid[r][pad + k] = val
                        p_val ^= val
                        wreg(k, 26, r * bs, blk)
                    grid[r][m] = p_val
                    wreg(data_cols, 26, r * bs, p_val.to_bytes(bs, "little"))
                for d in range(m):
                    q_val = 0
                    for r in range(m):
                        q_val ^= grid[r][(r + d) % p]
                    wreg(data_cols + 1, 26, d * bs, q_val.to_bytes(bs, "little"))

                paths = []
                for ld in range(width):
                    fp = root / f"d{ld}.img"
                    fp.write_bytes(bufs[ld])
                    paths.append(fp)

                # Healthy parity check (both P and Q)
                with BeyondRaidPack(paths) as pack:
                    chk, bad, _ = pack.verify_zone_parity(1, samples=4)
                    self.assertGreater(chk, 0)
                    self.assertEqual(bad, 0)
                    self.assertEqual(pack.read_zone(1, 0, len(payload)), payload)

                # Test EVERY possible 2-disk failure pair (C(width, 2) pairs: 10, 15, 28, 45 pairs!)
                for drop_pair in itertools.combinations(range(width), 2):
                    with BeyondRaidPack(paths, drop_lds=drop_pair) as pack:
                        self.assertEqual(
                            pack.read_zone(1, 0, len(payload)),
                            payload,
                            f"{red.name} 2-disk RDP failed dropping {drop_pair}",
                        )

    def test_mismatched_pack_uuid_same_unit_id_rejected(self) -> None:
        other = self.root / "other_reset_ld0.img"
        buf = bytearray(self.disk_bufs[0])
        buf[0:512] = _make_dis(
            pack_id=self.pack_id,
            ld=0,
            zm_replicas=[(0, 1)],
            primary_rmmd_lba=10,
            pack_uuid=bytes.fromhex("d7b29a528dc4f124"),
            model="Drobo",
        )
        other.write_bytes(buf)
        with self.assertRaisesRegex(BeyondRaidError, "different disk pack"):
            BeyondRaidPack([self.disk_paths[0], other])

    def test_dis_lba8_cache_ssd_fallback(self) -> None:
        """Verify 4K-aligned LBA 8 DIS discovery (observed live on Drobo 5D mSATA cache SSD)."""
        cache_path = self.root / "cache_lba8.img"
        buf = bytearray(self.disk_bufs[0])
        # Overwrite LBA 0..1 with a dummy Windows protective MBR + GPT header
        buf[0:512] = b"\x33\xc0" + b"\x00" * 508 + b"\x55\xaa"
        buf[512:520] = b"EFI PART"
        # Place valid cache-SSD DIS (flags=0x02000000) at LBA 8 (0x1000)
        buf[8 * SECTOR_BYTES : 9 * SECTOR_BYTES] = _make_dis(
            pack_id=self.pack_id,
            ld=4,
            zm_replicas=[(0, 1), (1, 1), (2, 1)],
            primary_rmmd_lba=10,
            disk_flags=0x02000000,
            model="Drobo 5D",
        )
        cache_path.write_bytes(buf)
        with BeyondRaidPack(self.disk_paths + [cache_path]) as pack:
            self.assertIn(4, pack.cache_disks)
            self.assertTrue(pack.cache_disks[4].dis.is_cache_ssd)
            self.assertEqual(pack.warnings, [])


if __name__ == "__main__":
    unittest.main()
