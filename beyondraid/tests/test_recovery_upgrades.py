"""Unit tests for Legacy BeyondRAID Recovery 2.0 upgrades:
- B1200i Cavium Octeon GF(2^8) PQStripe4/5/6/8/10 2-disk failure recovery
- Legacy VStripe3/4/5/7 1-disk XOR parity recovery
- NTFS transparent LZNT1 decompression
- macOS HFS+ decmpfs (Type 3 inline & Type 4 resource fork) decompression
- Fast O(1)/extent-seeking read_file_range() & WebDAV Range requests
"""

from __future__ import annotations

import itertools
import struct
import unittest
import zlib

from beyondraid.recovery.hfsplus import decompress_decmpfs_payload
from beyondraid.recovery.models import RedundancyType, ZoneTableEntry
from beyondraid.recovery.ntfs import decompress_lznt1_unit
from beyondraid.recovery.pack import BeyondRaidPack, _xor_bytes


class _FakePack(BeyondRaidPack):
    """Minimal in-memory BeyondRaidPack subclass for deterministic parity unit tests."""

    def __init__(self, slot_data: dict[int, bytes], region_data_bytes: int = 65536) -> None:
        self.region_data_bytes = region_data_bytes
        self.disk_read_errors = 0
        self.unrecoverable_sectors = 0
        self._rdp_cache = {}
        self._rdp_cache_limit = 8
        self._slot_data = slot_data
        self._dropped_slots: set[int] = set()

    def _read_slot(self, z: ZoneTableEntry, slot: int, in_reg: int, length: int) -> bytes | None:
        if slot in self._dropped_slots:
            return None
        buf = self._slot_data.get(slot)
        if buf is None:
            return None
        return buf[in_reg : in_reg + length]


def _make_zone(red: RedundancyType, block_size: int = 4096) -> ZoneTableEntry:
    return ZoneTableEntry(
        zone_num=1,
        redundancy=red,
        logical_disks=tuple(range(72)),
        regions=tuple(1 for _ in range(72)),
        flags=1,
        write_timestamp=0,
        io_count=0,
        block_size=block_size,
    )


class TestRecoveryUpgrades(unittest.TestCase):
    def test_b1200i_pqstripe_all_5_geometries_exhaustive_dual_failures(self) -> None:
        exp, log = BeyondRaidPack._pq_gf_tables()
        bs = 4096
        for red in (
            RedundancyType.PQSTRIPE4,
            RedundancyType.PQSTRIPE5,
            RedundancyType.PQSTRIPE6,
            RedundancyType.PQSTRIPE8,
            RedundancyType.PQSTRIPE10,
        ):
            k = red.data_width
            rpc = red.regs_per_col
            z = _make_zone(red, block_size=bs)

            # Build distinct deterministic data blocks D_0 .. D_{k-1}
            data_blocks = [
                bytes(((c * 37 + i * 13 + 7) & 0xFF) for i in range(bs))
                for c in range(k)
            ]
            # Compute Cavium Octeon P = XOR(D_i) and Q = XOR(2^i * D_i)
            p_blk = bytes(bs)
            q_blk = bytes(bs)
            for c, db in enumerate(data_blocks):
                p_blk = _xor_bytes(p_blk, db)
                q_blk = _xor_bytes(q_blk, BeyondRaidPack._pq_gf_mul_buf(db, exp[c % 255], exp, log))

            slot_map: dict[int, bytes] = {}
            for c, db in enumerate(data_blocks):
                slot_map[c * rpc] = db
            slot_map[k * rpc] = p_blk
            slot_map[(k + 1) * rpc] = q_blk

            pack = _FakePack(slot_map)

            # Exhaustively test EVERY 2-column failure pair across data cols + P + Q!
            total_cols = k + 2
            for f1, f2 in itertools.combinations(range(total_cols), 2):
                pack._dropped_slots = {f1 * rpc, f2 * rpc}
                for target in range(k):
                    got = pack._read_striped_chunk(z, target * bs, bs, allow_zero_fill=False)
                    self.assertEqual(
                        got,
                        data_blocks[target],
                        f"{red.name}: failed recovering data col {target} when cols ({f1}, {f2}) dropped!",
                    )

    def test_legacy_vstripe_all_4_geometries_single_failure_recovery(self) -> None:
        bs = 4096
        for red in (
            RedundancyType.VSTRIPE3,
            RedundancyType.VSTRIPE4,
            RedundancyType.VSTRIPE5,
            RedundancyType.VSTRIPE7,
        ):
            k = red.data_width
            rpc = red.regs_per_col
            z = _make_zone(red, block_size=bs)
            data_blocks = [
                bytes(((c * 53 + i * 17 + 3) & 0xFF) for i in range(bs))
                for c in range(k)
            ]
            p_blk = bytes(bs)
            for db in data_blocks:
                p_blk = _xor_bytes(p_blk, db)

            slot_map = {c * rpc: db for c, db in enumerate(data_blocks)}
            slot_map[k * rpc] = p_blk
            pack = _FakePack(slot_map)

            for failed in range(k + 1):
                pack._dropped_slots = {failed * rpc}
                for target in range(k):
                    got = pack._read_striped_chunk(z, target * bs, bs, allow_zero_fill=False)
                    self.assertEqual(got, data_blocks[target], f"{red.name}: failed col {failed} -> target {target}")

    def test_ntfs_lznt1_decompression_compressed_and_literal_chunks(self) -> None:
        # 1. Literal uncompressed chunk (flag bit 0x8000 = 0, len = 10 -> hdr = 9)
        raw_chunk = struct.pack("<H", 9) + b"0123456789" + struct.pack("<H", 0)
        self.assertEqual(decompress_lznt1_unit(raw_chunk), b"0123456789")

        # 2. Compressed LZNT1 chunk: emit literal 'A', 'B', then back-ref (off=2 -> 1<<12, len=10 -> 7)
        #    flags = 0b0000_0100 (bit 0 literal 'A', bit 1 literal 'B', bit 2 match token)
        token = ((2 - 1) << 12) | (10 - 3)
        payload = bytes([0x04, ord("A"), ord("B")]) + struct.pack("<H", token)
        comp_hdr = 0x8000 | 0x3000 | (len(payload) - 1)
        unit = struct.pack("<H", comp_hdr) + payload + struct.pack("<H", 0)
        self.assertEqual(decompress_lznt1_unit(unit), b"ABABABABABAB")

    def test_macos_hfsplus_decmpfs_type3_and_type4_decompression(self) -> None:
        orig = b"OpenDrobo macOS HFS+ decmpfs test payload! " * 40
        zbytes = zlib.compress(orig)

        # Type 3 inline zlib
        blob_t3_zlib = b"fpmc" + struct.pack("<IQ", 3, len(orig)) + zbytes
        self.assertEqual(decompress_decmpfs_payload(blob_t3_zlib), orig)

        # Type 3 inline raw (0xFF prefix)
        blob_t3_raw = b"fpmc" + struct.pack("<IQ", 3, len(orig)) + b"\xFF" + orig
        self.assertEqual(decompress_decmpfs_payload(blob_t3_raw), orig)

        # Type 4 resource-fork chunked zlib
        rsrc_data_off = 256
        # table starts at rsrc_data_off + 4: [blk_count=1:u32, off=12:u32, len=len(zbytes):u32, zbytes]
        table = struct.pack("<III", 1, 12, len(zbytes)) + zbytes
        rsrc = struct.pack(">I", rsrc_data_off) + b"\x00" * (rsrc_data_off - 4) + struct.pack(">I", len(table)) + table
        blob_t4 = b"fpmc" + struct.pack("<IQ", 4, len(orig))
        self.assertEqual(decompress_decmpfs_payload(blob_t4, rsrc), orig)


if __name__ == "__main__":
    unittest.main()
