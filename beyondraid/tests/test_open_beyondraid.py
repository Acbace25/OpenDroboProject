"""Offline unit tests for OpenBeyondRAID v1 (`OBR1`) clean-room CoW storage prototype."""

from __future__ import annotations

import itertools
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from beyondraid.open_beyondraid import OpenBeyondRaidPool, crc32c, rs_encode_pq, rs_recover_pq
from beyondraid.open_beyondraid.pool import DATA_ARENA_OFFSET, SB_SLOT_A_OFFSET, SB_SLOT_B_OFFSET


def _make_mixed_disks(tmp: Path, sizes_kb: list[int]) -> list[Path]:
    paths: list[Path] = []
    for i, kb in enumerate(sizes_kb):
        p = tmp / f"disk_{i}_{kb}k.img"
        p.write_bytes(b"\x00" * (kb * 1024))
        paths.append(p)
    return paths


class TestOpenBeyondRaidV1(unittest.TestCase):
    def test_allocated_partial_overwrites_survive_reopen(self) -> None:
        bs = 4096
        with tempfile.TemporaryDirectory() as td:
            disks = _make_mixed_disks(Path(td), [256, 320, 384])
            with OpenBeyondRaidPool.create(disks, redundancy=1, block_size=bs, fsync=False) as pool:
                expected = bytearray(b"A" * bs + b"B" * bs)
                pool.write_bytes(0, bytes(expected))
                for offset, payload in [(10, b"first"), (12, b"next"), (bs - 3, b"crossing"), (bs, b"!")]:
                    pool.write_bytes(offset, payload)
                    expected[offset:offset + len(payload)] = payload
                    self.assertEqual(pool.read_bytes(0, 2 * bs), expected)
            with OpenBeyondRaidPool.open(disks, fsync=False) as reopened:
                self.assertEqual(reopened.read_bytes(0, 2 * bs), expected)

    def test_byte_io_rejects_multi_block_stripes_without_mutation(self) -> None:
        bs = 4096
        with tempfile.TemporaryDirectory() as td:
            disks = _make_mixed_disks(Path(td), [256, 320, 384])
            with OpenBeyondRaidPool.create(disks, fsync=False) as pool:
                blocks = [b"A" * bs, b"B" * bs]
                pool.write_stripe(1, blocks)
                generation = pool.generation
                for offset, length in [(bs, bs), (bs - 1, 2), (2 * bs, 10), (0, 3 * bs)]:
                    with self.subTest(offset=offset, length=length):
                        with self.assertRaisesRegex(ValueError, "multi-block"):
                            pool.read_bytes(offset, length)
                        with self.assertRaisesRegex(ValueError, "multi-block"):
                            pool.write_bytes(offset, b"X" * length)
                        with self.assertRaisesRegex(ValueError, "multi-block"):
                            pool.trim_bytes(offset, length)
                self.assertEqual(pool.generation, generation)
                self.assertEqual(pool.read_stripe(1)[0], blocks)
                self.assertEqual(pool.read_bytes(0, bs), bytes(bs))

    def test_short_member_reads_reconstruct_scrub_and_rebuild(self) -> None:
        bs = 4096
        for redundancy, width in [(1, 1), (1, 2), (2, 2)]:
            with self.subTest(redundancy=redundancy, width=width), tempfile.TemporaryDirectory() as td:
                disks = _make_mixed_disks(Path(td), [256, 320, 384, 512])
                pool = OpenBeyondRaidPool.create(disks, redundancy=redundancy, fsync=False)
                try:
                    blocks = [bytes([n + 1]) * bs for n in range(width)]
                    entry = pool.write_stripe(0, blocks)
                    for repair in ("scrub", "rebuild"):
                        for col in entry["cols"][:redundancy]:
                            with pool.disks[col["disk"]].path.open("r+b") as f:
                                f.truncate(DATA_ARENA_OFFSET + col["chunk"] * bs + 13)
                        recovered, notes = pool.read_stripe(0)
                        self.assertEqual(recovered, blocks)
                        self.assertEqual(sum("Short chunk read" in n for n in notes), redundancy)
                        self.assertEqual(pool.scrub(repair=False)["read_errors"], redundancy)
                        if repair == "scrub":
                            self.assertEqual(pool.scrub()["healed"], redundancy)
                        else:
                            self.assertEqual(pool.rebuild_degraded()["rebuilt"], 1)
                        pool.close()
                        pool = OpenBeyondRaidPool.open(disks, fsync=False)
                        self.assertEqual(pool.read_stripe(0), (blocks, []))
                        self.assertEqual(pool.scrub(repair=False)["read_errors"], 0)
                finally:
                    pool.close()

    def test_mirror_erasure_exceptions_and_exhaustion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with OpenBeyondRaidPool.create(_make_mixed_disks(Path(td), [256, 320]), fsync=False) as pool:
                data = [b"M" * pool.block_size]
                entry = pool.write_stripe(0, data)
                first, second = [pool.disks[col["disk"]] for col in entry["cols"]]
                for error in (EOFError(), ValueError("short chunk read"), OSError("media failure")):
                    with patch.object(first, "read_chunk", side_effect=error):
                        recovered, notes = pool.read_stripe(0)
                        self.assertEqual(recovered, data)
                        self.assertIn(first.disk_uuid[:8], notes[0])
                        with patch.object(second, "read_chunk", side_effect=error), self.assertRaises(OSError):
                            pool.read_stripe(0)

    def test_crc32c_standard_check_vector(self) -> None:
        # Standard iSCSI / Castagnoli test vector: CRC32C(b"123456789") == 0xE3069283
        self.assertEqual(crc32c(b"123456789"), 0xE3069283)

    def test_rs_pq_all_single_and_double_erasure_combinations(self) -> None:
        blocks = [os.urandom(4096) for _ in range(5)]
        p, q = rs_encode_pq(blocks)
        all_cols = blocks + [p, q]  # 7 columns total (5 data + P + Q)

        # Every 1-column drop (7 combos) + every 2-column drop (21 combos) = 28/28!
        for r in (1, 2):
            for dropped in itertools.combinations(range(len(all_cols)), r):
                d_in = [None if i in dropped else blocks[i] for i in range(5)]
                p_in = None if 5 in dropped else p
                q_in = None if 6 in dropped else q
                rec_d, rec_p, rec_q = rs_recover_pq(d_in, p_in, q_in)
                self.assertEqual(rec_d, blocks)
                self.assertEqual(rec_p, p)
                self.assertEqual(rec_q, q)

    def test_mixed_size_ddr_rs_pq_bay_shuffle_and_double_disk_failures(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 5 unequal mixed-size disks!
            disks = _make_mixed_disks(Path(td), [256, 320, 384, 512, 640])
            pool = OpenBeyondRaidPool.create(disks, redundancy=2, block_size=4096)

            payload_mirror = [os.urandom(4096)]
            payload_rs = [os.urandom(4096) for _ in range(3)]  # 3 data + P + Q across all 5 disks
            e_m = pool.write_stripe(0, payload_mirror)
            e_rs = pool.write_stripe(1, payload_rs)
            self.assertEqual(e_m["mode"], "Mirror3")
            self.assertEqual(e_rs["mode"], "RS_PQ_5")

            # Reopen in reversed bay order & test ALL 10 double-disk failures!
            for dropped in itertools.combinations(range(5), 2):
                survivors = [d for i, d in enumerate(disks) if i not in dropped]
                survivors.reverse()
                reopened = OpenBeyondRaidPool.open(survivors)
                out_m, _ = reopened.read_stripe(0)
                out_rs, _ = reopened.read_stripe(1)
                self.assertEqual(out_m, payload_mirror)
                self.assertEqual(out_rs, payload_rs)
                reopened.close()
            pool.close()

    def test_silent_bit_rot_detection_and_automatic_self_healing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            disks = _make_mixed_disks(Path(td), [256, 320, 384, 512])
            pool = OpenBeyondRaidPool.create(disks, redundancy=2, block_size=4096)
            payload = [os.urandom(4096), os.urandom(4096)]
            entry = pool.write_stripe(10, payload)

            # Silently flip bytes in TWO surviving data chunks on disk (worst-case double bit-rot!)
            for col in entry["cols"][:2]:
                dp = pool.disks[col["disk"]].path
                with dp.open("r+b") as f:
                    f.seek(DATA_ARENA_OFFSET + col["chunk"] * 4096 + 123)
                    orig = f.read(1)[0]
                    f.seek(DATA_ARENA_OFFSET + col["chunk"] * 4096 + 123)
                    f.write(bytes([orig ^ 0xFF]))

            reopened = OpenBeyondRaidPool.open(disks)
            healed, notes = reopened.read_stripe(10)
            self.assertEqual(healed, payload)
            self.assertEqual(sum(1 for n in notes if "BIT-ROT" in n), 2)
            reopened.close()
            pool.close()

    def test_cow_superblock_torn_write_rollback_trim_and_online_add_disk(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            disks = _make_mixed_disks(tmp, [256, 320, 384])
            pool = OpenBeyondRaidPool.create(disks, redundancy=1, block_size=4096)

            v1 = [b"A" * 4096, b"B" * 4096]
            v2 = [b"X" * 4096, b"Y" * 4096]
            pool.write_stripe(7, v1)  # gen 1 (slot B)
            gen_v1 = pool.generation
            pool.write_stripe(7, v2)  # gen 2 (slot A) — CoW leaves gen 1 chunks intact!
            gen_v2 = pool.generation
            self.assertEqual(gen_v2, gen_v1 + 1)

            # Simulate torn power-cut corrupting the newest superblock slot (Slot A = even gen 2) on ALL disks!
            torn_off = SB_SLOT_A_OFFSET if (gen_v2 % 2 == 0) else SB_SLOT_B_OFFSET
            for d in disks:
                with d.open("r+b") as f:
                    f.seek(torn_off + 30)
                    f.write(b"\xFF\x00\xDE\xAD")

            # Must roll back cleanly to gen 1 with intact v1 data!
            rolled = OpenBeyondRaidPool.open(disks)
            self.assertEqual(rolled.generation, gen_v1)
            out_v1, _ = rolled.read_stripe(7)
            self.assertEqual(out_v1, v1)

            # Standard OS TRIM/DISCARD frees the stripe cleanly
            self.assertTrue(rolled.trim_stripe(7))
            with self.assertRaises(KeyError):
                rolled.read_stripe(7)

            # Online mixed-size drive expansion
            new_disk = tmp / "disk_new_512k.img"
            new_disk.write_bytes(b"\x00" * (512 * 1024))
            new_uuid = rolled.add_disk(new_disk)
            self.assertIn(new_uuid, rolled.disks)
            self.assertEqual(len(rolled.disks), 4)
            # Now can write a 4-column XOR4 stripe across all 4 mixed disks!
            e4 = rolled.write_stripe(99, [b"1" * 4096, b"2" * 4096, b"3" * 4096])
            self.assertEqual(e4["mode"], "XOR4")
            rolled.close()
            pool.close()


if __name__ == "__main__":
    unittest.main()
