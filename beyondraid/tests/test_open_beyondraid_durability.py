"""Offline durability regressions using only temporary file-backed OBR1 members."""

from __future__ import annotations

import itertools
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from beyondraid.open_beyondraid import OpenBeyondRaidPool as Pool, SimulatedPowerCutError, crc32c, rs_recover_pq
from beyondraid.open_beyondraid.parity import xor_bytes
from beyondraid.open_beyondraid.pool import (
    DATA_ARENA_OFFSET,
    SB_SLOT_A_OFFSET,
    SB_SLOT_B_OFFSET,
    SB_SLOT_SIZE,
    _pack_superblock,
)

BS = 4096


def put_slot(path, offset, raw):
    with path.open("r+b") as f:
        f.seek(offset)
        f.write(raw.ljust(SB_SLOT_SIZE, b"\0"))


def legacy(gen, state):
    payload = json.dumps(state, indent=2).encode()
    return struct.pack("<8sQII", b"OBR1SB00", gen, len(payload), crc32c(payload)) + payload


def cut_after(kind, count):
    def hook(event, disk, index):
        nonlocal count
        if event == kind:
            count -= 1
            if not count:
                raise SimulatedPowerCutError("interrupted")
    return hook


class TestPoolDurability(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.disks = [self.image(str(i)) for i in range(4)]

    def image(self, name):
        p = self.root / name
        p.write_bytes(bytes(DATA_ARENA_OFFSET + 16 * BS))
        return p

    def test_torn_header_every_boundary_preserves_commit(self):
        # G=2 would trim the only stripe, returning to exactly the G=0 map.
        # Even a whole new header must not promote that old map to G=2.
        with Pool.create(self.disks, fsync=False) as pool:
            pool.write_stripe(0, [b"A" * BS])
        for size in range(1, 33):
            with self.subTest(size=size):
                with Pool.open(self.disks, fsync=False, write_hook=lambda *_: size) as pool:
                    with self.assertRaises(SimulatedPowerCutError):
                        pool.trim_stripe(0)
                with Pool.open(self.disks, fsync=False) as reopened:
                    self.assertEqual(reopened.generation, 1)
                    self.assertEqual(reopened.read_bytes(0, BS), b"A" * BS)

    def test_legacy_read_upgrade_and_slot_parity(self):
        with Pool.create(self.disks) as pool:
            pool.write_stripe(1, [b"X" * BS])
            state = pool.state
        for path in self.disks:
            put_slot(path, SB_SLOT_B_OFFSET, legacy(1, state))
            put_slot(path, SB_SLOT_A_OFFSET, legacy(99, state))
        with Pool.open(self.disks) as pool:
            self.assertEqual(pool.generation, 1)
            self.assertEqual(pool.read_stripe(1)[0], [b"X" * BS])
            pool.write_stripe(2, [b"Y" * BS])
        for path in self.disks:
            raw = path.read_bytes()[SB_SLOT_A_OFFSET:SB_SLOT_B_OFFSET]
            magic, gen, size = struct.unpack_from("<8sQI", raw)
            self.assertEqual((magic, gen), (b"OBR1SB01", 2))
            self.assertEqual(struct.unpack_from("<I", raw, 20 + size)[0], crc32c(raw[:20 + size]))
            put_slot(path, SB_SLOT_B_OFFSET, _pack_superblock(100, state))
        with Pool.open(self.disks) as pool:
            self.assertEqual(pool.generation, 2)

    def test_split_brain_is_order_independent_only_at_highest_generation(self):
        with Pool.create(self.disks) as pool:
            pool.write_stripe(0, [b"X" * BS])
            state = pool.state
        put_slot(self.disks[0], SB_SLOT_B_OFFSET, legacy(1, state))
        with Pool.open(self.disks) as pool:  # Different JSON spelling, identical map.
            self.assertEqual(pool.generation, 1)
        other = {**state, "stripes": {}}
        put_slot(self.disks[1], SB_SLOT_B_OFFSET, _pack_superblock(1, other))
        for order in itertools.permutations(self.disks[:3]):
            with self.assertRaisesRegex(ValueError, "split-brain.*generation 1"):
                Pool.open(list(order))
        put_slot(self.disks[3], SB_SLOT_A_OFFSET, _pack_superblock(2, state))
        for order in (self.disks, self.disks[::-1]):
            with Pool.open(order) as pool:
                self.assertEqual(pool.generation, 2)

    def test_partial_publish_fences_before_any_further_chunk_io(self):
        with Pool.create(self.disks) as pool:
            pool.write_stripe(0, [b"A" * BS])
        with Pool.open(self.disks, write_hook=cut_after("superblock", 2)) as pool:
            with self.assertRaises(SimulatedPowerCutError):
                pool.write_stripe(0, [b"B" * BS])
            pool._write_hook = None
            before = [p.read_bytes() for p in self.disks]
            for op in (lambda: pool.write_stripe(0, [b"Z" * BS]), lambda: pool.write_bytes(0, b"Z"),
                       lambda: pool.trim_stripe(0), lambda: pool.relayout_redundancy(2),
                       lambda: pool.add_disk(self.image("extra")), pool.rebalance):
                with self.assertRaisesRegex(RuntimeError, "fenced"):
                    op()
            self.assertEqual([p.read_bytes() for p in self.disks], before)
        with Pool.open(self.disks) as pool:
            self.assertEqual(pool.generation, 2)
            self.assertEqual(pool.read_bytes(0, BS), b"B" * BS)

    def test_interrupted_downgrade_is_one_atomic_generation(self):
        data = [[b"M" * BS], [b"D" * BS, b"P" * BS], [b"N" * BS]]
        with Pool.create(self.disks, redundancy=2) as pool:
            for i, blocks in enumerate(data):
                pool.write_stripe(i, blocks)
            start = pool.generation
        for event, count, expected in (("chunk", 3, 2), ("superblock", 1, 2), ("superblock", 2, 1)):
            with Pool.open(self.disks, write_hook=cut_after(event, count)) as pool:
                with self.assertRaises(SimulatedPowerCutError):
                    pool.relayout_redundancy(1)
                self.assertEqual(pool.generation, start)
                self.assertEqual(pool.summary()["redundancy"], 2)
            with Pool.open(self.disks) as pool:
                self.assertEqual(pool.generation, start + (expected == 1))
                self.assertEqual(pool.redundancy, expected)
                self.assertEqual(pool.summary()["redundancy"], expected)
                for i, blocks in enumerate(data):
                    entry = pool.state["stripes"][str(i)]
                    self.assertEqual(len(entry["cols"]) - entry["k"], expected)
                    self.assertEqual(pool.read_stripe(i)[0], blocks)
        with Pool.open(self.disks) as pool:
            pool.relayout_redundancy(2)
            self.assertEqual(pool.generation, start + 2)
            for i, blocks in enumerate(data):
                self.assertEqual(pool.read_stripe(i)[0], blocks)

    def test_relayout_out_of_space_preserves_every_old_stripe(self):
        for path in self.disks:
            path.write_bytes(bytes(DATA_ARENA_OFFSET + 4 * BS))
        with Pool.create(self.disks, redundancy=2) as pool:
            for i in range(4):
                pool.write_stripe(i, [bytes([i]) * BS])
            with self.assertRaises(OSError):
                pool.relayout_redundancy(1)
        with Pool.open(self.disks) as pool:
            self.assertEqual(pool.generation, 4)
            self.assertEqual(pool.summary()["redundancy"], 2)
            for i in range(4):
                self.assertEqual(pool.read_stripe(i)[0], [bytes([i]) * BS])

    def test_effective_redundancy_legacy_mixed_map_and_degraded(self):
        with Pool.create(self.disks, redundancy=2) as pool:
            pool.write_stripe(0, [b"A" * BS])
            pool.write_stripe(1, [b"B" * BS])
            state = pool.state
            stripe = state["stripes"]["1"]
            stripe["mode"] = "Mirror2"
            stripe["cols"].pop()
            missing = pool.disks[stripe["cols"][0]["disk"]].path
        for path in self.disks:
            put_slot(path, SB_SLOT_A_OFFSET, legacy(2, state))
        with Pool.open(self.disks) as pool:
            self.assertEqual(pool.summary()["configured_redundancy"], 2)
            self.assertEqual(pool.summary()["redundancy"], 1)
        with Pool.open([p for p in self.disks if p.resolve() != missing.resolve()]) as pool:
            self.assertEqual(pool.summary()["redundancy"], 0)

    def check_process_lock(self, paths, *, locked):
        result = subprocess.run([sys.executable, "-W", "error", "-c", """
import sys
from beyondraid.open_beyondraid import OpenBeyondRaidPool
try:
    with OpenBeyondRaidPool.open(sys.argv[1:]):
        pass
except BlockingIOError:
    sys.exit(23)
""", *paths], cwd=Path(__file__).resolve().parents[2], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 23 if locked else 0, result.stderr)

    def test_exclusive_lock_lifetime_and_failed_create(self):
        extra = self.image("extra")
        with Pool.create(self.disks, fsync=False) as pool:
            with self.assertRaises(BlockingIOError):
                Pool.open(self.disks[::-1], fsync=False)
            self.check_process_lock(self.disks[::-1], locked=True)
            with self.assertRaises(BlockingIOError):
                Pool.create([extra, self.disks[0]])
            self.assertFalse(any(extra.read_bytes()))
            pool.add_disk(extra)
            self.check_process_lock([extra], locked=True)
        self.check_process_lock([extra, *self.disks], locked=False)
        pool = Pool.open(self.disks)
        with self.assertRaises(BlockingIOError):
            Pool.open(self.disks)
        pool.close()
        pool.close()
        with self.assertRaises(RuntimeError):
            pool.write_bytes(0, b"x")
        with Pool.open(self.disks):
            pass

    def test_bare_recovery_handles_never_create_two_writers(self):
        original = Pool.create(self.disks, redundancy=2)
        self.addCleanup(original.close)
        original.write_stripe(0, [b"A" * BS])
        inspection = Pool.open(self.disks[:2])
        self.addCleanup(inspection.close)
        self.assertEqual(inspection.read_stripe(0)[0], [b"A" * BS])
        with self.assertRaises(RuntimeError):
            inspection.trim_stripe(0)
        original.write_stripe(1, [b"B" * BS])
        inspection.close()
        with Pool.open(self.disks[:3]) as recovered:
            with self.assertRaises(RuntimeError):
                original.trim_stripe(0)
            self.assertTrue(recovered.trim_stripe(0))
            self.check_process_lock(self.disks[:3], locked=True)

    def test_failed_open_releases_every_lock(self):
        with Pool.create(self.disks):
            pass
        with self.assertRaises(ValueError):
            Pool.open([*self.disks, self.image("invalid")])
        self.check_process_lock(self.disks, locked=False)

    def test_duplicate_add_and_failed_expansion_are_transactional(self):
        alias = self.root / "hardlink"
        dup_paths = [self.disks[0]]
        try:
            os.link(self.disks[0], alias)
            dup_paths.append(alias)
        except OSError:
            pass
        candidate = self.image("candidate")
        with Pool.create(self.disks) as pool:
            before = self.disks[0].read_bytes()
            for path in dup_paths:
                with self.assertRaisesRegex(ValueError, "member"):
                    pool.add_disk(path)
                self.assertEqual(self.disks[0].read_bytes(), before)
            members = dict(pool.disks)
            pool._write_hook = cut_after("superblock", 1)
            with self.assertRaises(SimulatedPowerCutError):
                pool.add_disk(candidate)
            self.assertEqual(pool.disks, members)
            self.assertEqual(set(pool.state["disks"]), set(members))
            self.assertEqual(pool.generation, 0)
            pool._write_hook = None
            new = pool.add_disk(candidate)
        with Pool.open([*self.disks, candidate]) as pool:
            self.assertIn(new, pool.disks)
            self.assertEqual(pool.generation, 1)

    def test_partial_expansion_fences_without_live_membership_change(self):
        candidate = self.image("candidate")
        with Pool.create(self.disks) as pool:
            members = dict(pool.disks)
            pool._write_hook = cut_after("superblock", 2)
            with self.assertRaises(SimulatedPowerCutError):
                pool.add_disk(candidate)
            self.assertEqual(pool.disks, members)
            self.assertEqual(set(pool.state["disks"]), set(members))
            with self.assertRaises(RuntimeError):
                pool.add_disk(candidate)
        # One existing disk published a valid expansion, so recovery adopts it.
        with Pool.open([candidate, *self.disks]) as recovered:
            self.assertEqual(recovered.generation, 1)
            self.assertEqual(set(recovered.state["disks"]), set(recovered.disks))
            self.assertEqual(len(recovered.disks), 5)

    def test_surviving_parity_and_data_lengths_must_agree(self):
        a, b = b"a", b"bb"
        for data, p, q in (([a, b], a, a), ([a], b, a), ([a], a, b),
                           ([None, b], a, None), ([None, None], a, b), ([b""], a, a)):
            with self.assertRaisesRegex(ValueError, "length"):
                rs_recover_pq(data, p, q)
        with self.assertRaisesRegex(ValueError, "length"):
            xor_bytes(a, b)

    def test_in_flight_commit_blocks_same_thread_handoff(self):
        import threading

        entered = threading.Event()
        release = threading.Event()

        def pause_first_sb(kind, _disk_uuid, _gen):
            if kind == "superblock":
                entered.set()
                release.wait(timeout=3.0)
            return None

        pool = Pool.create(self.disks, fsync=False)
        self.addCleanup(pool.close)
        pool.write_stripe(0, [b"A" * BS])
        pool._write_hook = pause_first_sb
        worker_errors = []

        def writer():
            try:
                pool.write_stripe(1, [b"B" * BS])
            except Exception as exc:  # pragma: no cover
                worker_errors.append(exc)

        t = threading.Thread(target=writer)
        t.start()
        self.assertTrue(entered.wait(timeout=3.0))
        try:
            with self.assertRaises(BlockingIOError):
                Pool.open(self.disks[:3], fsync=False)
        finally:
            release.set()
            t.join(timeout=3.0)
        self.assertEqual(worker_errors, [])
        pool.close()
        with Pool.open(self.disks, fsync=False) as reopened:
            self.assertEqual(reopened.read_stripe(0)[0], [b"A" * BS])
            self.assertEqual(reopened.read_stripe(1)[0], [b"B" * BS])

    def test_member_io_uses_locked_fd_across_rename_replace(self):
        if os.name == "nt":
            self.skipTest("Windows prohibits renaming open files")
        replacement = self.image("replacement")
        with Pool.create(self.disks, fsync=False) as pool:
            pool.write_stripe(0, [b"A" * BS])
            orig_path = self.disks[0]
            moved = self.root / "disk0_moved.img"
            os.rename(orig_path, moved)
            os.rename(replacement, orig_path)
            before_replacement = orig_path.read_bytes()
            pool.write_stripe(1, [b"B" * BS])
            # Replacement file at the old pathname must be untouched; writes went to locked fd!
            self.assertEqual(orig_path.read_bytes(), before_replacement)
            self.assertEqual(pool.read_stripe(1)[0], [b"B" * BS])
        with Pool.open([moved, *self.disks[1:]], fsync=False) as reopened:
            self.assertEqual(reopened.read_stripe(1)[0], [b"B" * BS])

    def test_pre_publication_add_disk_crash_recovers_with_candidate_included(self):
        candidate = self.image("candidate")
        with Pool.create(self.disks, fsync=False) as pool:
            pool.write_stripe(0, [b"A" * BS])
            pool._write_hook = cut_after("superblock", 1)
            with self.assertRaises(SimulatedPowerCutError):
                pool.add_disk(candidate)
        # Close and reopen with ALL available disks (including uncommitted candidate).
        with Pool.open([*self.disks, candidate], fsync=False) as recovered:
            self.assertEqual(recovered.generation, 1)
            self.assertEqual(len(recovered.disks), 4)
            self.assertEqual(recovered.read_stripe(0)[0], [b"A" * BS])

    def test_read_only_open_and_unrecoverable_summary_and_fenced_oserror(self):
        with Pool.create(self.disks[:3], redundancy=1, fsync=False) as pool:
            pool.write_stripe(0, [b"A" * BS])
            # Make stripe 0 unrecoverable on disks[:1]
            with self.assertRaises(SimulatedPowerCutError):
                # Trigger fencing via partial superblock commit (cut on 2nd disk after 1st wrote)
                pool._write_hook = cut_after("superblock", 2)
                pool.write_stripe(1, [b"B" * BS])
            # Subsequent write raises PoolFencedError (both OSError and RuntimeError)
            with self.assertRaises(OSError):
                pool.write_stripe(2, [b"C" * BS])
            with self.assertRaises(RuntimeError):
                pool.write_stripe(2, [b"C" * BS])

        # Mode-0444 read-only images open cleanly with read_only=True AND support context manager
        for p in self.disks[:3]:
            os.chmod(p, 0o444)
        try:
            with Pool.open(self.disks[:3], read_only=True) as ro:
                self.assertEqual(ro.read_stripe(0)[0], [b"A" * BS])
                with self.assertRaises(OSError):
                    ro.write_stripe(1, [b"X" * BS])
        finally:
            for p in self.disks[:3]:
                os.chmod(p, 0o644)

        with Pool.create(self.disks[:3], redundancy=1, fsync=False) as pool:
            pool.write_stripe(0, [b"1" * BS, b"2" * BS])  # XOR3: needs 2 of 3 disks
        with Pool.open(self.disks[:1], read_only=True) as ro1:
            s = ro1.summary()
            self.assertEqual(s["redundancy"], -1)
            self.assertIn("FAILED", s["redundancy_name"])

    def test_positional_io_isolates_inspection_reads_and_failed_writes(self):
        import errno
        from unittest.mock import patch

        # 1. Interleaved inspection reads on dup'd fd never corrupt concurrent writer offsets.
        original = Pool.create(self.disks, redundancy=2, fsync=False)
        self.addCleanup(original.close)
        original.write_stripe(0, [b"A" * BS])
        inspection = Pool.open(self.disks[:2], fsync=False)
        self.addCleanup(inspection.close)

        def interleave_read(kind, _du, _arg):
            if kind == "chunk":
                self.assertEqual(inspection.read_stripe(0)[0], [b"A" * BS])
            return None

        original._write_hook = interleave_read
        for i in range(1, 5):
            original.write_stripe(i, [bytes([65 + i]) * BS])
        original._write_hook = None
        inspection.close()
        original.close()
        with Pool.open(self.disks, fsync=False) as verified:
            self.assertEqual(verified.read_stripe(0)[0], [b"A" * BS])
            for i in range(1, 5):
                self.assertEqual(verified.read_stripe(i)[0], [bytes([65 + i]) * BS])

        # 2. Failed chunk write (ENOSPC) leaves zero stale buffered bytes across subsequent read & handoff.
        writer = Pool.create(self.disks[:3], redundancy=1, fsync=False)
        self.addCleanup(writer.close)
        writer.write_stripe(0, [b"Z" * BS])
        if hasattr(os, "pwrite"):
            with patch("os.pwrite", side_effect=OSError(errno.ENOSPC, "disk full")):
                with self.assertRaises(OSError):
                    writer.write_stripe(1, [b"Q" * BS])
        # Reading committed data immediately after ENOSPC must succeed cleanly.
        self.assertEqual(writer.read_stripe(0)[0], [b"Z" * BS])
        # Same-thread handoff to 2 of 3 disks must preserve committed stripe 0 completely.
        with Pool.open(self.disks[:2], fsync=False) as handoff:
            self.assertEqual(handoff.read_stripe(0)[0], [b"Z" * BS])

    def test_short_unbuffered_formatting_writes_loop_to_completion(self):
        from unittest.mock import patch

        if not hasattr(os, "pwrite"):
            self.skipTest("os.pwrite unavailable")
        real_pwrite = os.pwrite

        def choppy_pwrite(fd, buf, off):
            # Force tiny 4096-byte short writes across the 132 KiB header + dual superblock format!
            return real_pwrite(fd, bytes(buf[:4096]), off)

        candidate = self.image("choppy_candidate")
        # Pre-fill candidate superblock area with non-zero garbage to verify all 128 KiB are wiped.
        put_slot(candidate, SB_SLOT_A_OFFSET, b"\xAA" * 64)
        put_slot(candidate, SB_SLOT_B_OFFSET, b"\xBB" * 64)
        with patch("os.pwrite", side_effect=choppy_pwrite):
            with Pool.create(self.disks[:3], redundancy=1, fsync=False) as pool:
                new_du = pool.add_disk(candidate)
        with Pool.open([*self.disks[:3], candidate], fsync=False) as reopened:
            self.assertIn(new_du, reopened.disks)
            self.assertEqual(reopened.generation, 1)
