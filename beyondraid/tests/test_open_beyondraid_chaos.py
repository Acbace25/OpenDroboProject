"""Stage 4C/4D — 250-Cycle Simulated Power-Cut Chaos Torture Tests + R/W NBD Protocol Suite for OpenBeyondRAID v1."""

from __future__ import annotations

import hashlib
import io
import random
import struct
import tempfile
import unittest
from pathlib import Path

from beyondraid.open_beyondraid import (
    OpenBeyondRaidPool,
    ReadWriteNbdServer,
    SimulatedPowerCutError,
)
from beyondraid.open_beyondraid.__main__ import main as obr_cli_main
from beyondraid.open_beyondraid.nbd_rw import (
    IHAVEOPT,
    NBD_CMD_DISC,
    NBD_CMD_FLUSH,
    NBD_CMD_READ,
    NBD_CMD_TRIM,
    NBD_CMD_WRITE,
    NBD_CMD_WRITE_ZEROES,
    NBD_EPERM,
    NBD_FLAG_NO_ZEROES,
    NBD_OK,
    NBD_OPT_GO,
    NBD_OPT_LIST,
    NBD_REP_ACK,
    NBD_REP_INFO,
    NBD_REP_MAGIC,
    NBD_REP_SERVER,
    NBD_REQUEST_MAGIC,
    NBD_SIMPLE_REPLY_MAGIC,
    NBDMAGIC,
)
from beyondraid.open_beyondraid.pool import DATA_ARENA_OFFSET


def _make_mixed_disks(root: Path, sizes_kb: list[int]) -> list[Path]:
    paths: list[Path] = []
    for i, kb in enumerate(sizes_kb):
        p = root / f"disk{i}_{kb}k.img"
        p.write_bytes(b"\x00" * (kb * 1024))
        paths.append(p)
    return paths


class TestOpenBeyondRaidChaosAndNbd(unittest.TestCase):
    def test_250_cycle_power_cut_chaos_with_torn_superblocks_and_relayout(self) -> None:
        """250 deterministic power-cut cycles across writes, overwrites, trims & SDR<->DDR relayouts."""
        rng = random.Random(20261210)
        bs = 4096
        with tempfile.TemporaryDirectory() as td:
            # 4 mixed-size drives (384 KiB, 512 KiB, 640 KiB, 768 KiB)
            disks = _make_mixed_disks(Path(td), [384, 512, 640, 768])
            pool = OpenBeyondRaidPool.create(disks, redundancy=1, block_size=bs, fsync=False)
            # Track last fully committed ground-truth contents per logical block
            committed: dict[int, bytes] = {}
            crashes_injected = 0
            clean_commits = 0

            for cycle in range(250):
                # Inject a sudden power cut on ~45% of cycles (mid-chunk, pre-superblock, or torn superblock!)
                should_crash = (cycle % 9) in (1, 3, 5, 7)
                crash_mode = rng.choice(["mid_chunk", "pre_sb", "torn_sb", "mid_sb_disk2"])
                sb_seen = 0
                chunk_seen = 0

                def chaos_hook(kind: str, _du: str, _arg: int) -> int | None:
                    nonlocal sb_seen, chunk_seen
                    if not should_crash:
                        return None
                    if crash_mode == "mid_chunk" and kind == "chunk":
                        chunk_seen += 1
                        if chunk_seen == 1:
                            raise SimulatedPowerCutError("power lost mid-chunk write")
                    elif crash_mode == "pre_sb" and kind == "superblock":
                        raise SimulatedPowerCutError("power lost before superblock flip")
                    elif crash_mode == "torn_sb" and kind == "superblock":
                        # Write only first 137 bytes (torn sector / corrupted CRC32C!) on disk 0
                        return 137
                    elif crash_mode == "mid_sb_disk2" and kind == "superblock":
                        sb_seen += 1
                        if sb_seen == 2:
                            # Disk 0 already got the new valid superblock, disk 1 loses power mid-write!
                            return 91
                    return None

                # Re-open in shuffled bay order every single cycle!
                shuffled = list(disks)
                rng.shuffle(shuffled)
                pool = OpenBeyondRaidPool.open(shuffled, fsync=False, write_hook=chaos_hook)

                op = rng.choices(["write", "trim", "relayout"], weights=[72, 18, 10])[0]
                blk_id = rng.randrange(0, 12)
                new_payload = rng.randbytes(bs)

                try:
                    if op == "write":
                        pool.write_stripe(blk_id, [new_payload])
                        committed[blk_id] = new_payload
                    elif op == "trim":
                        if pool.trim_stripe(blk_id):
                            committed.pop(blk_id, None)
                    else:
                        target_r = 2 if pool.redundancy == 1 else 1
                        pool.relayout_redundancy(target_r)
                    clean_commits += 1
                except SimulatedPowerCutError:
                    crashes_injected += 1
                    # Note: if `mid_sb_disk2` already wrote a valid higher generation on disk 0,
                    # open() picks that higher gen atomically (all chunks were ALREADY written first!).
                    # So after reboot, every block MUST equal EITHER its pre-op OR post-op SHA-256!
                    reopened = OpenBeyondRaidPool.open(disks, fsync=False)
                    if op == "write":
                        actual = (
                            reopened.read_stripe(blk_id)[0][0]
                            if str(blk_id) in reopened.state["stripes"]
                            else None
                        )
                        prev = committed.get(blk_id)
                        self.assertIn(actual, (prev, new_payload), f"Torn data on cycle {cycle}!")
                        if actual == new_payload:
                            committed[blk_id] = new_payload
                    elif op == "trim":
                        if str(blk_id) not in reopened.state["stripes"]:
                            committed.pop(blk_id, None)
                    reopened.close()

                # Verify 100% SHA-256 integrity of EVERY committed block after reboot!
                verified = OpenBeyondRaidPool.open(disks, fsync=False)
                for bid, expected in committed.items():
                    got, _ = verified.read_stripe(bid)
                    self.assertEqual(
                        hashlib.sha256(got[0]).hexdigest(),
                        hashlib.sha256(expected).hexdigest(),
                        f"Integrity failure on cycle {cycle} block {bid}!",
                    )
                verified.close()

            pool.close()
            self.assertGreater(crashes_injected, 80)
            self.assertGreater(clean_commits, 100)

    def test_relayout_sdr_to_ddr_and_back_plus_scrub_and_rebuild(self) -> None:
        bs = 4096
        with tempfile.TemporaryDirectory() as td:
            disks = _make_mixed_disks(Path(td), [384, 512, 640, 768])
            pool = OpenBeyondRaidPool.create(disks, redundancy=1, block_size=bs, fsync=False)

            b0 = b"A" * bs
            b1 = b"B" * bs
            b2 = b"C" * bs
            pool.write_stripe(0, [b0, b1])  # XOR3 (SDR)
            pool.write_stripe(1, [b2])      # Mirror2 (SDR)

            # Live atomic upgrade SDR -> DDR!
            res_up = pool.relayout_redundancy(2)
            self.assertEqual(res_up["migrated"], 2)
            self.assertEqual(res_up["redundancy"], 2)
            self.assertEqual(pool.state["stripes"]["0"]["mode"], "RS_PQ_4")
            self.assertEqual(pool.state["stripes"]["1"]["mode"], "Mirror3")

            # Survive TWO simultaneous failed drives after SDR -> DDR upgrade!
            degraded2 = OpenBeyondRaidPool.open(disks[:2], fsync=False)
            got0, _ = degraded2.read_stripe(0)
            self.assertEqual(got0, [b0, b1])
            degraded2.close()

            # Inject silent bit-rot onto disk 0's first data chunk of stripe 0, then heal via scrub!
            col0 = pool.state["stripes"]["0"]["cols"][0]
            target_disk = pool.disks[col0["disk"]]
            with target_disk.path.open("r+b") as f:
                f.seek(DATA_ARENA_OFFSET + col0["chunk"] * bs)
                f.write(b"\xFF" * 64)
            scrub_rep = pool.scrub(repair=True)
            self.assertEqual(scrub_rep["bitrot_detected"], 1)
            self.assertEqual(scrub_rep["healed"], 1)
            # Second scrub must report 0 bit-rot!
            self.assertEqual(pool.scrub(repair=False)["bitrot_detected"], 0)

            # Add a 5th larger drive & rebalance + rebuild degraded after removing disk 3!
            disk4 = Path(td) / "disk4_1024k.img"
            disk4.write_bytes(b"\x00" * (1024 * 1024))
            pool.add_disk(disk4)
            self.assertEqual(pool.rebalance()["moved"], 2)

            # Drop disk 3 (4 remaining disks) and rebuild_degraded!
            surviving = [disks[0], disks[1], disks[2], disk4]
            deg = OpenBeyondRaidPool.open(surviving, fsync=False)
            reb = deg.rebuild_degraded()
            self.assertGreaterEqual(reb["rebuilt"] + reb["healthy"], 2)
            # Downgrade DDR -> SDR cleanly
            res_dn = deg.relayout_redundancy(1)
            self.assertEqual(res_dn["redundancy"], 1)
            self.assertEqual(deg.read_stripe(0)[0], [b0, b1])
            self.assertEqual(deg.read_stripe(1)[0], [b2])
            deg.close()
            pool.close()

    def test_nbd_rw_fixed_newstyle_protocol_roundtrip(self) -> None:
        """Full in-memory NBD fixed-newstyle handshake + WRITE + unaligned RMW + READ + FLUSH + TRIM + ZEROES."""
        bs = 4096
        with tempfile.TemporaryDirectory() as td:
            disks = _make_mixed_disks(Path(td), [384, 512, 640])
            pool = OpenBeyondRaidPool.create(disks, redundancy=1, block_size=bs, virtual_size=64 * 1024, fsync=False)
            srv = ReadWriteNbdServer(pool, export_name="obr1")

            # Build complete client wire byte stream for fixed-newstyle handshake + R/W commands!
            c_in = bytearray()
            # Client flags: NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES
            c_in.extend(struct.pack(">I", 1 | NBD_FLAG_NO_ZEROES))
            # NBD_OPT_LIST
            c_in.extend(struct.pack(">QII", IHAVEOPT, NBD_OPT_LIST, 0))
            # NBD_OPT_GO ("obr1", 0 info requests)
            ename = b"obr1"
            go_payload = struct.pack(">I", len(ename)) + ename + struct.pack(">H", 0)
            c_in.extend(struct.pack(">QII", IHAVEOPT, NBD_OPT_GO, len(go_payload)) + go_payload)

            # 1. NBD_CMD_WRITE: 5000 B across block 0..1 starting at offset 512 (unaligned!)
            payload1 = bytes((i * 19 + 3) & 0xFF for i in range(5000))
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_WRITE, 101, 512, len(payload1)) + payload1)
            # 2. NBD_CMD_FLUSH
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_FLUSH, 102, 0, 0))
            # 3. NBD_CMD_READ: read back the exact 5000 B from offset 512
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_READ, 103, 512, len(payload1)))
            # 4. NBD_CMD_TRIM: trim block 0 (0..4096)
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_TRIM, 104, 0, bs))
            # 5. NBD_CMD_READ: verify block 0 now reads as zeros
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_READ, 105, 0, bs))
            # 6. NBD_CMD_WRITE_ZEROES on block 1 (4096..8192)
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_WRITE_ZEROES, 106, bs, bs))
            # 7. NBD_CMD_DISC
            c_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_DISC, 107, 0, 0))

            s_out = io.BytesIO()
            srv.handle_stream(io.BytesIO(bytes(c_in)), s_out)
            out = io.BytesIO(s_out.getvalue())

            # Verify greeting
            m1, m2, hflags = struct.unpack(">QQH", out.read(18))
            self.assertEqual((m1, m2), (NBDMAGIC, IHAVEOPT))
            self.assertTrue(hflags & 1)

            # Verify NBD_OPT_LIST replies (SERVER + ACK)
            rmag, ropt, rtype, rlen = struct.unpack(">QIII", out.read(20))
            self.assertEqual((rmag, ropt, rtype), (NBD_REP_MAGIC, NBD_OPT_LIST, NBD_REP_SERVER))
            out.read(rlen)
            rmag, ropt, rtype, rlen = struct.unpack(">QIII", out.read(20))
            self.assertEqual((rmag, ropt, rtype, rlen), (NBD_REP_MAGIC, NBD_OPT_LIST, NBD_REP_ACK, 0))

            # Verify NBD_OPT_GO replies (3x INFO + ACK)
            for _ in range(3):
                rmag, ropt, rtype, rlen = struct.unpack(">QIII", out.read(20))
                self.assertEqual((rmag, ropt, rtype), (NBD_REP_MAGIC, NBD_OPT_GO, NBD_REP_INFO))
                out.read(rlen)
            rmag, ropt, rtype, rlen = struct.unpack(">QIII", out.read(20))
            self.assertEqual((rmag, ropt, rtype, rlen), (NBD_REP_MAGIC, NBD_OPT_GO, NBD_REP_ACK, 0))

            # Verify transmission replies 101..106!
            # 101: WRITE OK
            self.assertEqual(struct.unpack(">IIQ", out.read(16)), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 101))
            # 102: FLUSH OK
            self.assertEqual(struct.unpack(">IIQ", out.read(16)), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 102))
            # 103: READ OK + exact 5000 B match!
            self.assertEqual(struct.unpack(">IIQ", out.read(16)), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 103))
            self.assertEqual(out.read(len(payload1)), payload1)
            # 104: TRIM OK
            self.assertEqual(struct.unpack(">IIQ", out.read(16)), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 104))
            # 105: READ block 0 == zeros
            self.assertEqual(struct.unpack(">IIQ", out.read(16)), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 105))
            self.assertEqual(out.read(bs), b"\x00" * bs)
            # 106: WRITE_ZEROES OK
            self.assertEqual(struct.unpack(">IIQ", out.read(16)), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 106))
            self.assertEqual(pool.state["stripes"], {})

            # Also verify read-only mode rejects NBD_CMD_WRITE with NBD_EPERM!
            ro_srv = ReadWriteNbdServer(pool, export_name="obr1", read_only=True)
            ro_in = bytearray(struct.pack(">I", 1 | NBD_FLAG_NO_ZEROES))
            ro_in.extend(struct.pack(">QII", IHAVEOPT, NBD_OPT_GO, len(go_payload)) + go_payload)
            ro_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_WRITE, 201, 0, 4) + b"TEST")
            ro_in.extend(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_DISC, 202, 0, 0))
            ro_out = io.BytesIO()
            ro_srv.handle_stream(io.BytesIO(bytes(ro_in)), ro_out)
            # Last 16 bytes must be NBD_EPERM reply for handle 201!
            self.assertEqual(struct.unpack(">IIQ", ro_out.getvalue()[-16:]), (NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, 201))
            pool.close()

    def test_cli_create_inspect_relayout_scrub(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            disks = _make_mixed_disks(Path(td), [384, 512, 640])
            s_disks = [str(p) for p in disks]
            self.assertEqual(obr_cli_main(["create", "--redundancy", "1", *s_disks]), 0)
            self.assertEqual(obr_cli_main(["inspect", *s_disks]), 0)
            self.assertEqual(obr_cli_main(["relayout", "--redundancy", "2", *s_disks]), 0)
            self.assertEqual(obr_cli_main(["scrub", *s_disks]), 0)


if __name__ == "__main__":
    unittest.main()
