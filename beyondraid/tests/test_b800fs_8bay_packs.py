"""Automated 6-, 7-, 8-, and 9-bay Drobo B800fs / ProFS BeyondRAID Pack Recovery Test Suite.

Validates our read-only BeyondRAID engine across EVERY high-bay B800fs / B800i / B810n /
B1200i redundancy geometry:
  - `DRStripe6` (6-bay Dual Disk Redundancy, 4D+P+Q, RDP p=5, 12 KiB blocks):
      verifies healthy + ALL 6 single-disk failures + ALL C(6,2)=15 two-disk failures!
  - `HStripe7`  (7-bay Single Disk Redundancy, 6D+P, 16 KiB blocks):
      verifies healthy + ALL 7 single-disk failures!
  - `DRStripe8` (8-bay Dual Disk Redundancy, 6D+P+Q, RDP p=7, 16 KiB blocks):
      verifies healthy + ALL 8 single-disk failures + ALL C(8,2)=28 two-disk failures!
  - `MStripe8`  (8-bay Mirrored Stripe, 4D+4M, 16 KiB blocks):
      verifies healthy + single-disk & safe dual-disk failures!
  - `HStripe9`  (9-column Single Disk Redundancy, 8D+P, 16 KiB blocks):
      verifies healthy + ALL 9 single-disk failures!
  - Strictly read-only proof: SHA-256 of every raw disk image is unchanged before/after recovery!
"""

from __future__ import annotations

import hashlib
import itertools
import os
import struct
import tempfile
import unittest
from pathlib import Path

from beyondraid.recovery import BeyondRaidError, BeyondRaidPack, RedundancyType, crc32_ieee, crc32_zero
from beyondraid.recovery.models import (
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


def _xor_bytes(blocks: list[bytes]) -> bytes:
    n = len(blocks[0])
    acc = 0
    for b in blocks:
        acc ^= int.from_bytes(b, "little")
    return acc.to_bytes(n, "little")


def _make_dis(pack_id: int, ld: int, zm_replicas: list[tuple[int, int]], num_disks: int) -> bytes:
    buf = bytearray(SECTOR_BYTES)
    struct.pack_into("<II", buf, 0x000, DIS_MAGIC, 16)
    struct.pack_into("<I", buf, 0x00C, pack_id)
    struct.pack_into("<II", buf, 0x044, ld, 1 << ld)
    struct.pack_into("<I", buf, 0x05C, DIS_SENTINEL)
    struct.pack_into("<I", buf, 0x060, crc32_zero(buf[0x000:0x060]))

    struct.pack_into("<I", buf, 0x068, 200)
    struct.pack_into("<II", buf, 0x06C, DIS_MAGIC, 19)
    struct.pack_into("<HH", buf, 0x074, 18, 2)
    struct.pack_into("<I", buf, 0x078, pack_id)
    buf[0x07C:0x084] = bytes.fromhex("b800f500deadbeef")
    struct.pack_into("<II", buf, 0x084, num_disks, (1 << num_disks) - 1)
    model = b"DroboB800fs"
    buf[0x090 : 0x090 + len(model)] = model
    for i, (zld, zrn) in enumerate(zm_replicas[:3]):
        struct.pack_into("<HHI", buf, 0x0B0 + i * 8, zld, 0, zrn)
    struct.pack_into("<I", buf, 0x064, crc32_ieee(buf[0x068 : 0x068 + 96]))

    struct.pack_into("<H", buf, 0x134, ld)
    struct.pack_into("<6I", buf, 0x138, 1 << ld, 0, 77, 10, 12, DIS_SENTINEL)
    struct.pack_into("<I", buf, 0x150, crc32_zero(buf[0x134:0x150]))
    struct.pack_into("<II", buf, 0x154, DIS_EXPUNGE_MAGIC, 0)
    struct.pack_into("<I", buf, 0x15C, crc32_zero(buf[0x154:0x15C]))
    buf[0x160 : 0x160 + 12] = b"NOT EXPUNGED"
    return bytes(buf)


def _make_rmmd(sectors_per_region: int, padding_sectors: int, zm_region_num: int) -> bytes:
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
    block_size: int = 16384,
) -> bytes:
    buf = bytearray(ZONE_ENTRY_SIZE)
    struct.pack_into("<II", buf, 0, zone_num, int(redundancy))
    lds_pad = (lds + [0xFFFF] * 72)[:72]
    rns_pad = (rns + [0] * 72)[:72]
    struct.pack_into("<72H", buf, 0x08, *lds_pad)
    struct.pack_into("<72I", buf, 0x98, *rns_pad)
    struct.pack_into("<4I", buf, 0x1B8, 1, 0, 0, block_size)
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


def _encode_rdp_superstripe(
    payload: bytes, data_cols: int, prime_p: int, bs: int
) -> tuple[list[list[bytes]], list[bytes], list[bytes]]:
    """Compute exact BeyondRAID RDP horizontal P and diagonal Q parities for prime `prime_p`."""
    m = prime_p - 1
    pad = m - data_cols
    assert len(payload) == m * data_cols * bs

    grid: list[list[bytes]] = [[b"\x00" * bs for _ in range(prime_p)] for _ in range(m)]
    for r in range(m):
        for k in range(data_cols):
            off = (r * data_cols + k) * bs
            grid[r][pad + k] = payload[off : off + bs]
        # Horizontal parity P[r] = XOR of all data columns in row r
        grid[r][m] = _xor_bytes([grid[r][c] for c in range(m)])

    # Diagonal parity Q[d] = XOR_{r=0..m-1} grid[r][(r + d) % p]
    q_blocks: list[bytes] = []
    for d in range(m):
        diag = [grid[r][(r + d) % prime_p] for r in range(m)]
        q_blocks.append(_xor_bytes(diag))

    data_rows = [[grid[r][pad + k] for k in range(data_cols)] for r in range(m)]
    p_blocks = [grid[r][m] for r in range(m)]
    return data_rows, p_blocks, q_blocks


class TestB800fsHighBayPacks(unittest.TestCase):
    """End-to-end 6-, 7-, 8-, and 9-bay B800fs / ProFS BeyondRAID recovery tests."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory(prefix="b800fs_8bay_")
        self.root = Path(self.tmpdir.name)
        self.pack_id = 0xB800F508
        self.num_disks = 9  # Supports 6-, 7-, 8-, AND 9-column geometries in one pack!
        # Region size = 192 KiB (384 sectors): cleanly divisible by BOTH 12 KiB (DRStripe6) & 16 KiB (DRStripe8/HStripe)!
        self.sectors_per_region = 384
        self.padding_sectors = 8
        self.reg_data_bytes = self.sectors_per_region * SECTOR_BYTES  # 196,608 B
        self.reg_stride = (self.sectors_per_region + self.padding_sectors) * SECTOR_BYTES
        self.zone_bytes = 24 * self.reg_data_bytes

        # 76 regions per disk (RNs 0..75)
        zm_replicas = [(0, 1), (1, 1), (2, 1)]
        disk_size = 76 * self.reg_stride
        self.disk_bufs = {ld: bytearray(disk_size) for ld in range(self.num_disks)}
        for ld in range(self.num_disks):
            self.disk_bufs[ld][0:SECTOR_BYTES] = _make_dis(self.pack_id, ld, zm_replicas, self.num_disks)
            rmmd = _make_rmmd(self.sectors_per_region, self.padding_sectors, 1)
            self.disk_bufs[ld][10 * SECTOR_BYTES : 11 * SECTOR_BYTES] = rmmd
            self.disk_bufs[ld][12 * SECTOR_BYTES : 13 * SECTOR_BYTES] = rmmd

        def write_reg(ld: int, rn: int, off_in_reg: int, data: bytes) -> None:
            pos = rn * self.reg_stride + off_in_reg
            self.disk_bufs[ld][pos : pos + len(data)] = data

        zt_entries = [
            _encode_zone_entry(0, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, list(range(2, 26)) * 3),
            _encode_zone_entry(1, RedundancyType.MIRRORED3, [0] * 24 + [1] * 24 + [2] * 24, list(range(26, 50)) * 3),
            # Zone 2: DRStripe6 (6 bays: LDs 0..5, 4 data + P + Q, regs_per_col=6, bs=12 KiB)
            _encode_zone_entry(
                2, RedundancyType.DRSTRIPE6,
                [ld for ld in range(6) for _ in range(6)],
                list(range(50, 56)) * 6,
                block_size=12288,
            ),
            # Zone 3: HStripe7 (7 bays: LDs 0..6, 6 data + P, regs_per_col=4, bs=16 KiB)
            _encode_zone_entry(
                3, RedundancyType.HSTRIPE7,
                [ld for ld in range(7) for _ in range(4)],
                list(range(56, 60)) * 7,
                block_size=16384,
            ),
            # Zone 4: DRStripe8 (8 bays: LDs 0..7, 6 data + P + Q, regs_per_col=4, bs=16 KiB)
            _encode_zone_entry(
                4, RedundancyType.DRSTRIPE8,
                [ld for ld in range(8) for _ in range(4)],
                list(range(60, 64)) * 8,
                block_size=16384,
            ),
            # Zone 5: MStripe8 (8 bays: LDs 0..3 primary + LDs 4..7 mirror, regs_per_col=6, bs=16 KiB)
            _encode_zone_entry(
                5, RedundancyType.MSTRIPE8,
                [ld for ld in range(8) for _ in range(6)],
                list(range(64, 70)) * 8,
                block_size=16384,
            ),
            # Zone 6: HStripe9 (9 columns: LDs 0..8, 8 data + P, regs_per_col=3, bs=16 KiB)
            _encode_zone_entry(
                6, RedundancyType.HSTRIPE9,
                [ld for ld in range(9) for _ in range(3)],
                list(range(70, 73)) * 9,
                block_size=16384,
            ),
        ]

        # Write ZoneTable (ZIS) onto LDs 0, 1, 2 at RN 1
        zis = bytearray(0x1000 + len(zt_entries) * ZONE_ENTRY_SIZE)
        zis[0:8] = ZIS_MAGIC
        struct.pack_into("<IIII", zis, 8, 0, 56, 9, 101)
        struct.pack_into("<3H", zis, 0x1A, 0, 1, 2)
        struct.pack_into("<3I", zis, 0x20, 1, 1, 1)
        struct.pack_into("<III", zis, 0x2C, 0x1000, len(zt_entries), self.zone_bytes)
        struct.pack_into("<I", zis, 8, crc32_zero(zis[:56]))
        for idx, ze in enumerate(zt_entries):
            zis[0x1000 + idx * ZONE_ENTRY_SIZE : 0x1000 + (idx + 1) * ZONE_ENTRY_SIZE] = ze
        for ld in (0, 1, 2):
            write_reg(ld, 1, 0, bytes(zis))

        # Write Zone 0 (InfoTabl + CATLooku) onto LDs 0, 1, 2 at RN 2
        z0 = bytearray(0x4000)
        z0[0:8] = Z0IT_MAGIC
        z0it_sz = 1224
        struct.pack_into("<IIII", z0, 8, z0it_sz, 0, 5, 50)
        struct.pack_into("<III", z0, 24, 0x2000, 0x1000, 6)
        z0[36:44] = b"CATLooku"
        for idx in range(1, 50):
            struct.pack_into("<I", z0, 24 + idx * 24 + 8, 0xFFFFFFFF)
        struct.pack_into("<I", z0, 12, crc32_ieee(z0[:z0it_sz]))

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
            write_reg(ld, 2, 0, bytes(z0))

        # Deterministic payloads for every B800fs geometry!
        rng = os.urandom
        # 1. DRStripe6: 1 super-stripe = 4 rows * 4 data cols * 12 KiB = 192 KiB (48 clusters)
        self.payload_dr6 = rng(4 * 4 * 12288)
        rows6, p6, q6 = _encode_rdp_superstripe(self.payload_dr6, data_cols=4, prime_p=5, bs=12288)
        for r in range(4):
            for k in range(4):
                write_reg(k, 50, r * 12288, rows6[r][k])
            write_reg(4, 50, r * 12288, p6[r])
            write_reg(5, 50, r * 12288, q6[r])

        # 2. HStripe7: 2 stripes = 2 * 6 data cols * 16 KiB = 192 KiB (48 clusters)
        self.payload_hs7 = rng(2 * 6 * 16384)
        for s in range(2):
            cols = [self.payload_hs7[(s * 6 + k) * 16384 : (s * 6 + k + 1) * 16384] for k in range(6)]
            for k in range(6):
                write_reg(k, 56, s * 16384, cols[k])
            write_reg(6, 56, s * 16384, _xor_bytes(cols))

        # 3. DRStripe8: 1 super-stripe = 6 rows * 6 data cols * 16 KiB = 576 KiB (144 clusters)
        self.payload_dr8 = rng(6 * 6 * 16384)
        rows8, p8, q8 = _encode_rdp_superstripe(self.payload_dr8, data_cols=6, prime_p=7, bs=16384)
        for r in range(6):
            for k in range(6):
                write_reg(k, 60, r * 16384, rows8[r][k])
            write_reg(6, 60, r * 16384, p8[r])
            write_reg(7, 60, r * 16384, q8[r])

        # 4. MStripe8: 2 stripes = 2 * 4 data cols * 16 KiB = 128 KiB (32 clusters), mirrored 0..3 -> 4..7
        self.payload_ms8 = rng(2 * 4 * 16384)
        for s in range(2):
            for k in range(4):
                blk = self.payload_ms8[(s * 4 + k) * 16384 : (s * 4 + k + 1) * 16384]
                write_reg(k, 64, s * 16384, blk)
                write_reg(k + 4, 64, s * 16384, blk)

        # 5. HStripe9: 1 stripe = 8 data cols * 16 KiB = 128 KiB (32 clusters)
        self.payload_hs9 = rng(8 * 16384)
        cols9 = [self.payload_hs9[k * 16384 : (k + 1) * 16384] for k in range(8)]
        for k in range(8):
            write_reg(k, 70, 0, cols9[k])
        write_reg(8, 70, 0, _xor_bytes(cols9))

        # Write CAT Zone 1 mapping clusters 0..47 -> Zone 2 (DRStripe6) for LUN read verification
        cat_sec0 = bytearray(SECTOR_BYTES)
        for i in range(48):
            cat_sec0[i * 7 : (i + 1) * 7] = _encode_cat_entry(2, i)
        for ld in (0, 1, 2):
            write_reg(ld, 26, 0, bytes(cat_sec0))

        # Write disk images in shuffled bay order (bay-order independence!)
        order = [7, 2, 5, 0, 8, 3, 1, 6, 4]
        self.disk_paths: list[Path] = []
        self.orig_hashes: dict[Path, str] = {}
        for ld in order:
            p = self.root / f"b800fs_bay_ld{ld}.img"
            raw = bytes(self.disk_bufs[ld])
            p.write_bytes(raw)
            self.disk_paths.append(p)
            self.orig_hashes[p] = hashlib.sha256(raw).hexdigest()

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_drstripe6_all_6_single_and_all_15_dual_failures(self) -> None:
        """6-bay B800fs DRStripe6 recovers 100% byte-identical data under ANY 0, 1, or 2 missing drives."""
        with BeyondRaidPack(self.disk_paths) as pack:
            self.assertEqual(pack.model, "DroboB800fs")
            self.assertEqual(pack.read_zone(2, 0, len(self.payload_dr6)), self.payload_dr6)
            self.assertEqual(pack.read_lun(0, len(self.payload_dr6)), self.payload_dr6)

        for ld in range(6):
            with BeyondRaidPack(self.disk_paths, drop_lds=(ld,)) as pack:
                self.assertEqual(pack.read_zone(2, 0, len(self.payload_dr6)), self.payload_dr6)

        for pair in itertools.combinations(range(6), 2):
            with BeyondRaidPack(self.disk_paths, drop_lds=pair) as pack:
                self.assertEqual(
                    pack.read_zone(2, 0, len(self.payload_dr6)),
                    self.payload_dr6,
                    f"DRStripe6 failed to recover with dropped pair {pair}",
                )

    def test_hstripe7_all_7_single_failures(self) -> None:
        """7-bay B800fs HStripe7 recovers 100% byte-identical data under ANY 0 or 1 missing drive."""
        with BeyondRaidPack(self.disk_paths) as pack:
            self.assertEqual(pack.read_zone(3, 0, len(self.payload_hs7)), self.payload_hs7)
        for ld in range(7):
            with BeyondRaidPack(self.disk_paths, drop_lds=(ld,)) as pack:
                self.assertEqual(pack.read_zone(3, 0, len(self.payload_hs7)), self.payload_hs7)
        with BeyondRaidPack(self.disk_paths, drop_lds=(3, 4)) as pack:
            with self.assertRaises(BeyondRaidError):
                pack.read_zone(3, 0, len(self.payload_hs7))

    def test_drstripe8_all_8_single_and_all_28_dual_failures(self) -> None:
        """8-bay B800fs DRStripe8 recovers 100% byte-identical data under ANY 0, 1, or 2 missing drives."""
        with BeyondRaidPack(self.disk_paths) as pack:
            self.assertEqual(pack.read_zone(4, 0, len(self.payload_dr8)), self.payload_dr8)

        for ld in range(8):
            with BeyondRaidPack(self.disk_paths, drop_lds=(ld,)) as pack:
                self.assertEqual(pack.read_zone(4, 0, len(self.payload_dr8)), self.payload_dr8)

        for pair in itertools.combinations(range(8), 2):
            with BeyondRaidPack(self.disk_paths, drop_lds=pair) as pack:
                self.assertEqual(
                    pack.read_zone(4, 0, len(self.payload_dr8)),
                    self.payload_dr8,
                    f"DRStripe8 failed to recover with dropped pair {pair}",
                )

    def test_mstripe8_and_hstripe9_recovery_and_zero_write_proof(self) -> None:
        """8-bay MStripe8 & 9-column HStripe9 recover cleanly with zero writes to source disks."""
        for drop in [(), (0,), (4,), (0, 5), (2, 7)]:
            with BeyondRaidPack(self.disk_paths, drop_lds=drop) as pack:
                self.assertEqual(pack.read_zone(5, 0, len(self.payload_ms8)), self.payload_ms8)

        for ld in range(9):
            with BeyondRaidPack(self.disk_paths, drop_lds=(ld,)) as pack:
                self.assertEqual(pack.read_zone(6, 0, len(self.payload_hs9)), self.payload_hs9)

        # Strict read-only proof: every raw disk image hash is bit-for-bit identical!
        for p, expected_hash in self.orig_hashes.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected_hash)


if __name__ == "__main__":
    unittest.main()
