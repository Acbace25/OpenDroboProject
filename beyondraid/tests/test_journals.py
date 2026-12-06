"""Offline unit tests for Phase 2.5 PR #2 — `hibHdr`, `J1`/`J1TAGS`, and `J2` Write Journals.

Covers:
  - Live repo `devices/drobo-5n/dom/live-files/hibHdr` parsing & IEEE CRC-32 (`getCRC_C`) verification
  - Synthetic dirty `J2` physical-disk replay:
      * LBA 512 `B10C` Ident Block matching (bay-swap / `[CLONED]` drive support) & explicit `j2_disk_map`
      * Recovering updated `RMMD`, `ZoneTabl` (`ZIS`), and zone sectors over stale disk images
      * Ping-pong buffer ordering (`activeBuf ^ 1` first, `activeBuf` second)
      * Lab error-injection bit (`0x8000`) skipping
      * Full 64-bit `atomicSetId` (`+0x02..+0x09`) & `J2Manager::Initialize` cross-disk forward-repair
  - Synthetic dirty `J1` + `J1TAGS` host-LUN replay:
      * Ascending `order` sorting and `ReplayTagState` filtering (`PENDING`/`EXECUTED` only)
      * Proven UNMAP / zero-write semantics (`num_j1_buffers == 0 and start_offset == 0`)
      * Interaction with Zone 0 `TI0Z-MA` (`AlignmentManager`) host-LBA coordinate space
      * Pack UUID mismatch enforcement and wiped-magic handling
  - Combined `J2` (physical) + `J1` (logical) + `--hib-dir` end-to-end replay, strict read-only
    SHA-256 immutability proof on every disk image & DOM file, and `inspect-journal` CLI smoke tests
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import os
import struct
import tempfile
import typing
import unittest
import zlib
from pathlib import Path

from beyondraid.recovery import (
    BadSectorMap,
    BeyondRaidError,
    BeyondRaidPack,
    HibHdr,
    J1ReplayOverlay,
    J1ReplayTagState,
    J1TagsTable,
    J2IdentBlock,
    J2Journal,
    J2ReplayOverlay,
    crc32_ieee,
    crc32_zero,
    discover_hib_dir,
    verify_hib_region_crc,
)
from beyondraid.recovery.cli import main as cli_main
from beyondraid.recovery.journal import (
    J1_TAG_SIZE,
    J1_TAGS_HEADER_SIZE,
    J1_TAGS_MAGIC,
    J2_ATOMIC_SET_HEADER_SIZE,
    J2_ATOMIC_SET_MAGIC,
    J2_CTRL_SIZE,
    J2_DISK_HEADER_OFFSET,
    J2_DISK_HEADER_SIZE,
    J2_IDENT_BLOCK_LBA,
    J2_IDENT_BLOCK_MAGIC,
    J2_IDENT_BLOCK_SIZE,
    J2_JOURNALETTE_START,
    J2_MAGIC,
    J2_TRAN_ERROR_INJECT_MASK,
    J2_TRAN_SIZE,
)
from beyondraid.recovery.models import CLT_MAGIC, SECTOR_BYTES, Z0IT_MAGIC

try:
    from .test_metadata_resilience import _SyntheticPackFixture, _make_rmmd_seq, _make_zis
except ImportError:
    from test_metadata_resilience import (  # type: ignore[no-redef]
        _SyntheticPackFixture,
        _make_rmmd_seq,
        _make_zis,
    )

REPO_ROOT = Path(__file__).resolve().parents[2]
LIVE_5N_HIB_HDR = REPO_ROOT / "devices" / "drobo-5n" / "dom" / "live-files" / "hibHdr"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_j1_tags(
    *,
    unit_id: int,
    pack_uuid: bytes,
    tags: list[tuple[int, int, int, int, int, int, int]],
    magic: int = J1_TAGS_MAGIC,
) -> bytes:
    """Build a synthetic `/bd0/J1TAGS` buffer.

    Each tuple in `tags` is:
      `(state, lba, lun, start_offset, len_sectors, order, num_j1_buffers)`
    """
    buf = bytearray(J1_TAGS_HEADER_SIZE + len(tags) * J1_TAG_SIZE)
    struct.pack_into("<II", buf, 0x00, magic, unit_id)
    buf[0x08:0x10] = pack_uuid[:8].ljust(8, b"\x00")
    struct.pack_into("<I", buf, 0x10, len(tags))
    for i, (state, lba, lun, start_off, nsec, order, num_bufs) in enumerate(tags):
        off = J1_TAGS_HEADER_SIZE + i * J1_TAG_SIZE
        struct.pack_into(
            "<IQIIIIIIII",
            buf,
            off,
            state,
            lba,
            lun,
            start_off,
            nsec,
            order,
            1000 + i,
            0,
            0,
            num_bufs,
        )
    return bytes(buf)


def _make_j2_ident_block(model: str, firmware: str, serial: str, *, corrupt_crc: bool = False) -> bytes:
    """Build a 4 KiB LBA 512 J2 Ident Block (`magic = "B10C"`)."""
    buf = bytearray(J2_IDENT_BLOCK_SIZE)
    struct.pack_into("<I", buf, 0x00, J2_IDENT_BLOCK_MAGIC)
    buf[0x08 : 0x08 + 40] = model.encode("ascii")[:40].ljust(40, b"\x00")
    buf[0x30 : 0x30 + 8] = firmware.encode("ascii")[:8].ljust(8, b"\x00")
    buf[0x38 : 0x38 + 20] = serial.encode("ascii")[:20].ljust(20, b"\x00")
    crc = crc32_zero(buf)
    if corrupt_crc:
        crc ^= 0x12345678
    struct.pack_into("<I", buf, 0x04, crc)
    return bytes(buf)


def _make_j2_journal(
    *,
    num_disks: int,
    disk_specs: list[dict],
    active_buffer: int = 0,
    magic: int = J2_MAGIC,
    payload_area_size: int = 0x8000,
) -> bytes:
    """Build a compact synthetic `/bd0/J2` buffer following exact 5N 4.2.1 offsets.

    Each atomic set tuple in `spec["buffers"][buf_idx]` may be:
      - `(atomic_set_id, [(phys_lba, data_bytes, err_inj), ...])` (stamped with `0x4A32`), or
      - `(atomic_set_id, [(phys_lba, data_bytes, err_inj), ...], set_magic)` (custom magic, e.g. `0x0000`
        for simulating an interrupted cross-disk `J2Manager::commit`!).
    """
    stride = J2_CTRL_SIZE + payload_area_size
    total_size = J2_JOURNALETTE_START + num_disks * 2 * stride
    buf = bytearray(total_size)
    struct.pack_into("<3I", buf, 0x00, magic, num_disks, active_buffer)

    for idx, spec in enumerate(disk_specs):
        dh_off = J2_DISK_HEADER_OFFSET + idx * J2_DISK_HEADER_SIZE
        j0 = J2_JOURNALETTE_START + (idx * 2) * stride
        p0 = j0 + J2_CTRL_SIZE
        j1 = j0 + stride
        p1 = j1 + J2_CTRL_SIZE

        dh_magic = spec.get("magic", J2_MAGIC)
        struct.pack_into("<I", buf, dh_off + 0x00, dh_magic)
        buf[dh_off + 0x04 : dh_off + 0x2C] = spec.get("model", "").encode("ascii")[:40].ljust(40, b"\x00")
        buf[dh_off + 0x2C : dh_off + 0x34] = spec.get("firmware", "").encode("ascii")[:8].ljust(8, b"\x00")
        buf[dh_off + 0x34 : dh_off + 0x48] = spec.get("serial", "").encode("ascii")[:20].ljust(20, b"\x00")

        disk_num = spec.get("disk_num", idx)
        valid = 1 if spec.get("valid", True) else 0
        c0, c1 = spec.get("clean", (True, True))
        abuf = spec.get("active_buf", active_buffer)
        struct.pack_into("<HH", buf, dh_off + 0x48, disk_num, valid)
        struct.pack_into("<7I", buf, dh_off + 0x4C, int(c0), int(c1), abuf, j0, p0, j1, p1)

        for buf_idx, sets in spec.get("buffers", {}).items():
            j_base = j0 if buf_idx == 0 else j1
            p_base = p0 if buf_idx == 0 else p1
            ctrl_cur = j_base
            pay_cur = p_base
            for entry in sets:
                if len(entry) == 3:
                    set_id, txs, s_magic = entry
                else:
                    set_id, txs = entry
                    s_magic = J2_ATOMIC_SET_MAGIC
                struct.pack_into(
                    "<8H",
                    buf,
                    ctrl_cur,
                    s_magic,
                    set_id & 0xFFFF,
                    (set_id >> 16) & 0xFFFF,
                    (set_id >> 32) & 0xFFFF,
                    (set_id >> 48) & 0xFFFF,
                    len(txs),
                    0,
                    0,
                )
                ctrl_cur += J2_ATOMIC_SET_HEADER_SIZE
                for phys_lba, data_bytes, err_inj in txs:
                    assert len(data_bytes) % SECTOR_BYTES == 0
                    nsec = len(data_bytes) // SECTOR_BYTES
                    pay_sec = (pay_cur - j_base) // SECTOR_BYTES
                    buf[pay_cur : pay_cur + len(data_bytes)] = data_bytes
                    pay_cur += len(data_bytes)
                    nsec_raw = nsec | (J2_TRAN_ERROR_INJECT_MASK if err_inj else 0)
                    struct.pack_into(
                        "<8H",
                        buf,
                        ctrl_cur,
                        0,
                        0,
                        phys_lba & 0xFFFF,
                        (phys_lba >> 16) & 0xFFFF,
                        (phys_lba >> 32) & 0xFFFF,
                        (phys_lba >> 48) & 0xFFFF,
                        pay_sec,
                        nsec_raw,
                    )
                    ctrl_cur += J2_TRAN_SIZE
    return bytes(buf)


def _make_hib_hdr(
    regions: list[tuple[str, str, int, int, int, int, int]],
    *,
    flags: int = 1,
) -> bytes:
    """Build a 512-byte `/bd0/hibHdr` buffer.

    Each region tuple is `(name, path, dram_addr, size, is_dirty, is_complete, crc32)`.
    """
    buf = bytearray(512)
    struct.pack_into("<3I", buf, 0, 2, flags, len(regions))
    for i, (name, path, dram_addr, size, dirty, complete, crc32) in enumerate(regions):
        off = 12 + i * 52
        buf[off : off + 10] = name.encode("ascii")[:9].ljust(10, b"\x00")
        buf[off + 10 : off + 32] = path.encode("ascii")[:21].ljust(22, b"\x00")
        struct.pack_into("<5I", buf, off + 0x20, dram_addr, size, dirty, complete, crc32)
    return bytes(buf)


def _attach_ti0z_ma(fx: _SyntheticPackFixture, records: list[tuple[int, int, int]]) -> None:
    """Inject a Zone 0 `TI0Z-MA` (`AM-ODS` v2) AlignmentManager table into the synthetic fixture."""
    z0 = bytearray(0x4000)
    z0[0:8] = Z0IT_MAGIC
    struct.pack_into("<IIII", z0, 8, 1224, 0, 5, 50)
    # Entry 0: CATLooku @ 0x2000
    struct.pack_into("<III", z0, 24, 0x2000, 0x1000, 6)
    z0[36:44] = b"CATLooku"
    # Entry 1: TI0Z-MA @ 0x3000 (size 0x1000 = 0x200 header + 2560 B LUN 0 table)
    struct.pack_into("<III", z0, 48, 0x3000, 0x1000, 2)
    z0[60:67] = b"TI0Z-MA"
    for idx in range(2, 50):
        struct.pack_into("<I", z0, 24 + idx * 24 + 8, 0xFFFFFFFF)
    struct.pack_into("<I", z0, 12, crc32_ieee(z0[:1224]))

    # Preserve existing CATLooku from LD 0 RN 2 + 0x2000
    clt_off = fx.phys_off(2, 0x2000)
    z0[0x2000:0x2400] = fx.disk_bufs[0][clt_off : clt_off + 0x400]

    # Write AM-ODS v2 header + LUN 0 alignment records
    z0[0x3000:0x3008] = b"AM-ODS\x00\x00"
    struct.pack_into("<I", z0, 0x3008, 2)
    for i, (start_lba, num_blocks, adj_sectors) in enumerate(records):
        struct.pack_into("<QQI", z0, 0x3200 + i * 20, start_lba, num_blocks, adj_sectors)

    for ld in (0, 1, 2):
        fx.write_reg(ld, 2, 0, bytes(z0))


class TestHibHdrAndJournals(unittest.TestCase):
    """Offline tests for `hibHdr`, `J1`/`J1TAGS`, `J2`, and end-to-end read-only replay."""

    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmpdir.name)
        self.fx = _SyntheticPackFixture(self.root)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_parse_real_live_5n_hib_hdr_and_verify_crc(self) -> None:
        self.assertTrue(LIVE_5N_HIB_HDR.is_file(), f"Missing live hibHdr sample: {LIVE_5N_HIB_HDR}")
        hib = HibHdr.from_file(LIVE_5N_HIB_HDR)
        self.assertEqual(hib.version, 2)
        self.assertEqual(hib.flags, 1)
        self.assertTrue(hib.is_valid)
        self.assertEqual(hib.num_regions, 4)

        by_name = {r.name: r for r in hib.regions}
        self.assertEqual(set(by_name.keys()), {"J2", "J1", "J1TAGS", "AMIT"})
        self.assertEqual(by_name["J2"].dram_addr, 0xD0100000)
        self.assertEqual(by_name["J2"].size, 10 * 1024 * 1024)
        self.assertEqual(by_name["J1"].dram_addr, 0xB6000000)
        self.assertEqual(by_name["J1"].size, 206 * 1024 * 1024)
        self.assertEqual(by_name["J1TAGS"].dram_addr, 0xF410A000)
        self.assertEqual(by_name["J1TAGS"].size, 1 * 1024 * 1024)
        self.assertEqual(by_name["AMIT"].dram_addr, 0xFE700000)
        self.assertEqual(by_name["AMIT"].size, 8 * 1024 * 1024)

        # Multi-chunk (>256 KiB) IEEE CRC-32 verification matching vxWorks getCRC_C (0x0107f270)
        payload = os.urandom(300_000)
        expected_crc = zlib.crc32(payload) & 0xFFFFFFFF
        synth_hib = _make_hib_hdr(
            [
                ("J1", "/bd0/J1", 0xB6000000, len(payload), 1, 1, expected_crc),
                ("J2", "/bd0/J2", 0xD0100000, 1024, 0, 0, 0),  # crc32 == 0 skips check in hibCopyBack
            ]
        )
        parsed = HibHdr.parse(synth_hib)
        reg = parsed.regions[0]
        self.assertTrue(reg.is_dirty)
        self.assertTrue(reg.is_complete)

        p_file = self.root / "J1"
        p_file.write_bytes(payload)
        ok, calc = verify_hib_region_crc(reg, p_file)
        self.assertTrue(ok)
        self.assertEqual(calc, expected_crc)

        # Zero stored CRC passes (matching hibCopyBack @ 0x0107fef8)
        ok_zero, _ = verify_hib_region_crc(parsed.regions[1], b"anything")
        self.assertTrue(ok_zero)

        # Corrupted byte fails CRC
        bad_payload = bytearray(payload)
        bad_payload[12345] ^= 0xFF
        ok_bad, _ = verify_hib_region_crc(reg, bytes(bad_payload))
        self.assertFalse(ok_bad)

    def test_j2_replay_recovers_rmmd_zonetabl_and_zone_sectors_with_ident_binding(self) -> None:
        # Place J2 Ident Block (magic "B10C" at LBA 512) on LD 0 mapping to J2 disk_num=3
        # (different from LD 0 to prove DiskIdentifier binding regardless of bay order / cloning!).
        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
        ident_raw = _make_j2_ident_block("WDC WD5000AAKX", "15.01H15", "WD-TESTSERIAL0001")
        parsed_ident = J2IdentBlock.parse(ident_raw)
        self.assertTrue(parsed_ident.crc_ok)
        self.assertEqual(parsed_ident.disk_id.serial, "WD-TESTSERIAL0001")
        self.fx.disk_bufs[0][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = ident_raw

        # Verify corrupt Ident Block CRC is detected
        self.assertFalse(J2IdentBlock.parse(_make_j2_ident_block("X", "1", "S", corrupt_crc=True)).crc_ok)

        paths = self.fx.write_disks()
        orig_hashes = [(_sha256_file(p), p) for p in paths]

        # Prepare uncommitted J2 writes on LD 0:
        #   1. Updated RMMD at LBA 10 with sequence=42
        #   2. Updated ZoneTabl (ZIS) header at RN 1 offset 0 with sequence=78 (on top of stale seq=77!)
        #   3. Updated Zone 4 (Mirrored3, RN 74) first 2 sectors across inactive buf 0 and active buf 1,
        #      plus an error-injected tx (bit 0x8000) that MUST be skipped.
        updated_rmmd = _make_rmmd_seq(
            sectors_per_region=self.fx.spr, padding_sectors=self.fx.pad, zm_region_num=1, sequence=42
        )
        updated_zis_hdr = _make_zis(
            self.fx.zt_entries, sequence=78, zone_bytes=self.fx.zone_bytes
        )[:SECTOR_BYTES]
        zis_lba = self.fx.phys_off(1, 0) // SECTOR_BYTES
        target_lba = self.fx.phys_off(74, 0) // SECTOR_BYTES

        older_patch = b"1" * 1024
        newer_patch = b"2" * 512
        err_inj_patch = b"E" * 512

        j2_bytes = _make_j2_journal(
            num_disks=4,
            active_buffer=1,
            disk_specs=[
                {"disk_num": 0, "valid": False},
                {"disk_num": 1, "valid": False},
                {"disk_num": 2, "valid": False},
                {
                    "disk_num": 3,
                    "valid": True,
                    "model": "WDC WD5000AAKX",
                    "firmware": "15.01H15",
                    "serial": "WD-TESTSERIAL0001",
                    "clean": (False, False),  # Both buffers dirty
                    "active_buf": 1,
                    "buffers": {
                        # Inactive buffer 0 replayed first
                        0: [(100, [(target_lba, older_patch, False)])],
                        # Active buffer 1 replayed second (overwrites target_lba, updates RMMD & ZIS)
                        1: [
                            (
                                101,
                                [
                                    (target_lba, newer_patch, False),
                                    (10, updated_rmmd, False),
                                    (zis_lba, updated_zis_hdr, False),
                                    (target_lba + 1, err_inj_patch, True),  # 0x8000 -> skipped!
                                ],
                            )
                        ],
                    },
                },
            ],
        )

        with BeyondRaidPack(list(reversed(paths)), j2_journal=j2_bytes) as pack:
            self.assertEqual(pack.disks[0].j2_disk_num, 3)
            self.assertIsNone(pack.disks[3].j2_disk_num)
            self.assertEqual(pack.j2_disk_bindings, {0: 3})
            self.assertEqual(pack.disks[0].rmmd.sequence, 42)
            # ZoneTable seq=78 from J2 beats stale on-disk seq=77!
            self.assertEqual(pack.zone_table.header.sequence, 78)
            self.assertEqual(pack.zone_table.source_ld, 0)
            assert pack.j2_overlay is not None
            self.assertEqual(pack.j2_overlay.skipped_error_injected, 1)
            got = pack.read_zone(4, 0, 2048)
            self.assertEqual(got[:512], newer_patch)
            self.assertEqual(got[512:1024], older_patch[512:1024])
            self.assertEqual(got[1024:2048], self.fx.payload_mir3[1024:2048])

        # Explicit j2_disk_map override (mapping J2 disk 3 -> LD 1 instead of LD 0)
        with BeyondRaidPack(paths, j2_journal=j2_bytes, j2_disk_map={3: 1}) as pack:
            self.assertEqual(pack.disks[1].j2_disk_num, 3)
            self.assertIsNone(pack.disks[0].j2_disk_num)
            self.assertEqual(pack.disks[1].rmmd.sequence, 42)
            self.assertEqual(pack.disks[0].rmmd.sequence, 5)

        # Strictly read-only: zero bytes modified on any disk image
        for orig_sha, p in orig_hashes:
            self.assertEqual(_sha256_file(p), orig_sha)

    def test_j2_64bit_atomic_set_id_and_cross_disk_forward_repair(self) -> None:
        # Simulate an AC power cut right in the middle of J2Manager::commit's Phase 2
        # magic-stamping loop (`0x002926d8..0x002926f0`):
        #   - Set 1 (64-bit ID 0x0000_0002_0000_0008): stamped (0x4A32) on both disk 0 and disk 1
        #   - Set 2 (64-bit ID 0x0000_0002_0000_0009): stamped (0x4A32) on disk 0, UNSTAMPED (0x0000)
        #     at disk 1's tail slot -> J2Manager::Initialize (0x00295f50..0x002965b4) MUST repair forward!
        #   - Disk 2 has an UNSTAMPED slot with an unrelated set ID (0x0000_0002_0000_0099) -> MUST NOT
        #     be repaired!
        # Attach LBA 512 Ident Blocks for LD 0, 1, 2 (J2 never guesses by disk_num == ld!)
        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
        for ld_i in (0, 1, 2):
            self.fx.disk_bufs[ld_i][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = _make_j2_ident_block(
                f"MODEL-{ld_i}", "FW1", f"SER-{ld_i}"
            )
        paths = self.fx.write_disks()
        set_id_prev = 0x0000_0002_0000_0008
        set_id_split = 0x0000_0002_0000_0009
        set_id_orphan = 0x0000_0002_0000_0099

        # Write a modified HStripe3 stripe (Zone 2, RN 50) across LD 0 (col0), LD 1 (col1), LD 2 (parity)
        lba_z2 = self.fx.phys_off(50, 0) // SECTOR_BYTES
        d0_new = b"D" * 512
        d1_new = b"E" * 512
        d1_old = b"O" * 512
        d2_orphan = b"X" * 512

        j2_bytes = _make_j2_journal(
            num_disks=3,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "MODEL-0",
                    "firmware": "FW1",
                    "serial": "SER-0",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {
                        0: [
                            (set_id_prev, [(lba_z2 + 1, b"P" * 512, False)], J2_ATOMIC_SET_MAGIC),
                            (set_id_split, [(lba_z2, d0_new, False)], J2_ATOMIC_SET_MAGIC),
                        ]
                    },
                },
                {
                    "disk_num": 1,
                    "valid": True,
                    "model": "MODEL-1",
                    "firmware": "FW1",
                    "serial": "SER-1",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {
                        0: [
                            (set_id_prev, [(lba_z2, d1_old, False)], J2_ATOMIC_SET_MAGIC),
                            # Power cut before 0x4A32 was stamped on disk 1!
                            (set_id_split, [(lba_z2, d1_new, False)], 0x0000),
                        ]
                    },
                },
                {
                    "disk_num": 2,
                    "valid": True,
                    "model": "MODEL-2",
                    "firmware": "FW1",
                    "serial": "SER-2",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {
                        0: [
                            # Unrelated unstamped set ID must NOT be repaired
                            (set_id_orphan, [(lba_z2, d2_orphan, False)], 0x0000),
                        ]
                    },
                },
            ],
        )

        j2 = J2Journal.parse(j2_bytes)
        self.assertEqual(j2.repaired_set_count, 1)
        repaired_sets = [s for s in j2.atomic_sets if s.repaired]
        self.assertEqual(len(repaired_sets), 1)
        self.assertEqual(repaired_sets[0].disk_num, 1)
        self.assertEqual(repaired_sets[0].atomic_set_id, set_id_split)
        # Disk 2's orphan unstamped set was NOT recovered
        self.assertFalse(any(s.disk_num == 2 for s in j2.atomic_sets))

        # Apply overlay to pack: LD 0 sees d0_new, LD 1 sees forward-repaired d1_new (overriding d1_old),
        # and LD 2 does NOT see d2_orphan!
        with BeyondRaidPack(paths, j2_journal=j2_bytes) as pack:
            self.assertTrue(any("forward-repaired 1" in w for w in pack.warnings))
            # Zone 2 HStripe3 block_size=16384: col0=[0:16384] on LD 0, col1=[16384:32768] on LD 1
            self.assertEqual(pack.read_zone(2, 0, 512), d0_new)
            self.assertEqual(pack.read_zone(2, 16384, 512), d1_new)
            # LD 2 sector at lba_z2 remains original parity (not d2_orphan)
            self.assertNotEqual(pack.disks[2].read_region(50, 0, 512), d2_orphan)

    def test_j1_replay_ordering_states_unmap_and_uuid_check(self) -> None:
        paths = self.fx.write_disks()

        # Build a /bd0/J1 buffer with write payloads:
        #   - order=10 (PENDING,  num_bufs=1): LUN 0 LBA 0..7 (4 KiB) -> b"A"*4096
        #   - order=20 (EXECUTED, num_bufs=1): LUN 0 LBA 4..11 (4 KiB, overlaps LBA 4..7) -> b"B"*4096
        #   - order=25 (PENDING,  UNMAP: start_off=0, num_bufs=0): LUN 0 LBA 6..9 (2 KiB) -> ZEROED!
        #   - order=28 (PENDING,  num_bufs=1): LUN 0 LBA 8..9 (1 KiB, re-writes half of UNMAP!) -> b"C"*1024
        #   - order=30 (FLUSHED,  num_bufs=1): ignored
        #   - order=40 (FREE,     num_bufs=1): ignored
        #   - order=50 (state=5,  num_bufs=0): ignored (allocateTag flags & 0x60000)
        #   - order=60 (state=6,  num_bufs=1): ignored (transient barrier)
        chunk_old = b"A" * 4096
        chunk_new = b"B" * 4096
        chunk_rewrite = b"C" * 1024
        chunk_ignored = b"X" * 2048
        j1_buf = chunk_old + chunk_new + chunk_rewrite + chunk_ignored

        j1_tags = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[
                (int(J1ReplayTagState.FLUSHED), 0, 0, 9216, 4, 30, 1),
                (int(J1ReplayTagState.PENDING), 8, 0, 8192, 2, 28, 1),
                (int(J1ReplayTagState.EXECUTED), 4, 0, 4096, 8, 20, 1),
                (int(J1ReplayTagState.FREE), 0, 0, 9216, 4, 40, 1),
                (5, 0, 0, 0, 4, 50, 0),
                (6, 0, 0, 9216, 4, 60, 1),
                (int(J1ReplayTagState.PENDING), 6, 0, 0, 4, 25, 0),  # UNMAP!
                (int(J1ReplayTagState.PENDING), 0, 0, 0, 8, 10, 1),
            ],
        )

        with BeyondRaidPack(paths, j1_tags=j1_tags, j1_data=j1_buf) as pack:
            assert pack.j1_overlay is not None
            self.assertEqual([t.order for t in pack.j1_overlay.applied_tags], [10, 20, 25, 28])
            self.assertEqual(pack.j1_overlay.applied_write_tags, 3)
            self.assertEqual(pack.j1_overlay.applied_unmap_tags, 1)

            # order=25 UNMAP at LBA 6..9 (bytes 3072..5120) spans 4 KiB CAT clusters 0 and 1,
            # so CATManager::LockAndWriteData (0x003f2ac0..0x003f2c18) rounds it OUT to [0:8192)
            # (zeroing earlier order=10/20 writes), then order=28 writes b"C"*1024 at [4096:5120]!
            got = pack.read_lun(0, 12288)
            expected = bytearray(self.fx.payload_hstripe[:12288])
            expected[0:8192] = b"\x00" * 8192
            expected[4096:5120] = b"C" * 1024
            self.assertEqual(got, bytes(expected))

        # Pure-UNMAP J1TAGS works even WITHOUT a /bd0/J1 data file, and rounds OUT to 4 KiB cluster!
        unmap_only = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 0, 0, 0, 4, 1, 0)],
        )
        with BeyondRaidPack(paths, j1_tags=unmap_only) as pack:
            got = pack.read_lun(0, 8192)
            self.assertEqual(got[:4096], b"\x00" * 4096)
            self.assertEqual(got[4096:8192], self.fx.payload_hstripe[4096:8192])

        # Data-write J1TAGS without j1_data raises ValueError
        write_only = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 0, 0, 0, 4, 1, 1)],
        )
        with self.assertRaisesRegex(ValueError, "no `/bd0/J1` data buffer"):
            BeyondRaidPack(paths, j1_tags=write_only)

        # Mismatched pack_uuid (including all-zero UUID!) is rejected unconditionally (0x001343cc)
        for bad_uuid in (b"\xff" * 8, b"\x00" * 8):
            wrong_tags = _make_j1_tags(
                unit_id=self.fx.pack_id,
                pack_uuid=bad_uuid,
                tags=[(int(J1ReplayTagState.PENDING), 0, 0, 0, 8, 1, 1)],
            )
            with self.assertRaisesRegex(ValueError, "does not match"):
                BeyondRaidPack(paths, j1_tags=wrong_tags, j1_data=j1_buf)

        # Wiped J1TAGS (0x55555555) parses cleanly with zero replayable tags
        wiped = _make_j1_tags(unit_id=0, pack_uuid=b"\x00" * 8, tags=[], magic=0x55555555)
        tbl = J1TagsTable.parse(wiped)
        self.assertTrue(tbl.is_wiped)
        self.assertEqual(tbl.replayable_tags(), [])

    def test_j1_overlay_respects_ti0z_ma_pre_adjustment_host_lba_space(self) -> None:
        # Install TI0Z-MA alignment table shifting host LBA 16..+64 by +8 sectors (+4096 B).
        # Therefore:
        #   - host offset 0x2000 (LBA 16) maps via TI0Z-MA to CAT offset 0x3000 (payload_hstripe[0x3000:0x4000])
        #   - host offset 0x3000 (LBA 24) maps via TI0Z-MA to CAT offset 0x4000 (payload_hstripe[0x4000:0x5000])
        # Verified in J1Replay::writeTag (0x00133cb8) -> PartitionsCheckAndAdjust (0x0039178c):
        # J1ReplayTag.lba is in UNADJUSTED host LBA space, so a J1 tag at LBA=16 MUST overlay
        # host offset 0x2000 (NOT 0x3000)!
        _attach_ti0z_ma(self.fx, [(0, 16, 0), (16, 64, 8)])
        paths = self.fx.write_disks()

        # First confirm TI0Z-MA shift works without J1
        with BeyondRaidPack(paths) as base_pack:
            self.assertIn(0, base_pack.alignment_tables)
            self.assertEqual(base_pack.read_lun(0x2000, 4096), self.fx.payload_hstripe[0x3000:0x4000])
            self.assertEqual(base_pack.read_lun(0x3000, 4096), self.fx.payload_hstripe[0x4000:0x5000])

        # Now apply J1 write at host LBA 16 (len 4 sectors = 2048 B)
        j1_patch = b"T" * 2048
        j1_tags = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 16, 0, 0, 4, 1, 1)],
        )
        with BeyondRaidPack(paths, j1_tags=j1_tags, j1_data=j1_patch) as pack:
            got_host_16 = pack.read_lun(0x2000, 4096)
            self.assertEqual(got_host_16[:2048], j1_patch)
            self.assertEqual(got_host_16[2048:4096], self.fx.payload_hstripe[0x3800:0x4000])
            # Host offset 0x3000 (LBA 24) MUST remain unaffected by J1 tag at LBA 16!
            self.assertEqual(pack.read_lun(0x3000, 4096), self.fx.payload_hstripe[0x4000:0x5000])

        # Also verify unaligned UNMAP with a nonzero sub-cluster TI0Z-MA shift (+2 sectors = +1024 B):
        #   - TI0Z-MA shifts host LBA 8..+64 by +2 sectors (+1024 B).
        #   - Host UNMAP at LBA 9 (host [4608:5120]) -> adjusted [5632:6144] -> rounds OUT to
        #     adjusted CAT cluster [4096:8192], which maps to host [4096:7168] (3072 B zeroed),
        #     leaving host [7168:8192] (adjusted [8192:9216], next cluster!) untouched!
        #   - Then a later write tag at host LBA 9 writes b"W"*512 on top of the unmapped cluster.
        _attach_ti0z_ma(self.fx, [(0, 8, 0), (8, 64, 2)])
        paths_unaligned = self.fx.write_disks()
        tags_ti_unmap = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[
                (int(J1ReplayTagState.PENDING), 9, 0, 0, 1, 10, 0),  # UNMAP 512 B @ host LBA 9
                (int(J1ReplayTagState.PENDING), 9, 0, 0, 1, 20, 1),  # re-write 512 B @ host LBA 9
            ],
        )
        with BeyondRaidPack(paths_unaligned, j1_tags=tags_ti_unmap, j1_data=b"W" * 512) as pack:
            got_host = pack.read_lun(4096, 4096)
            expected_host = (
                (b"\x00" * 512)  # host [4096:4608] -> adj [5120:5632] (inside unmapped adj [4096:8192])
                + (b"W" * 512)   # host [4608:5120] -> adj [5632:6144] (re-written by order=20)
                + (b"\x00" * 2048)  # host [5120:7168] -> adj [6144:8192] (inside unmapped adj [4096:8192])
                + self.fx.payload_hstripe[8192:9216]  # host [7168:8192] -> adj [8192:9216] (next cluster!)
            )
            self.assertEqual(got_host, expected_host)

        # Verify boundary-crossing J1 write & UNMAP tags match 5N ARM32 PartitionsCheckAndAdjust
        # (`0x00391808..0x00391818`): firmware adjusts ONLY the starting LBA and preserves length
        # without splitting across TI0Z-MA boundaries.
        _attach_ti0z_ma(self.fx, [(0, 16, 0), (16, 64, 8)])  # host >= 8192 shifts by +4096
        paths_cross = self.fx.write_disks()
        cross_write = (b"M" * 4096) + (b"N" * 4096)
        tags_cross_write = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 8, 0, 0, 16, 1, 1)],  # host [4096:12288), start adj=0
        )
        with BeyondRaidPack(paths_cross, j1_tags=tags_cross_write, j1_data=cross_write) as pack:
            # Start LBA 8 has adj=0 -> writes adjusted [4096:12288) contiguously!
            self.assertEqual(pack.read_lun(4096, 4096), b"M" * 4096)
            self.assertEqual(pack._read_lun_raw(8192, 4096), b"N" * 4096)
            # Host [8192:12288) maps to adjusted [12288:16384), which MUST remain untouched!
            self.assertEqual(pack.read_lun(8192, 4096), self.fx.payload_hstripe[12288:16384])

        # Boundary-crossing UNMAP starting at host LBA 12 (6144, adj=0, len=8s=4096 -> adj [6144:10240))
        # rounds OUT to adj [4096:12288) only; adj [12288:16384) (host [8192:12288)) MUST NOT be zeroed!
        tags_cross_unmap = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 12, 0, 0, 8, 1, 0)],
        )
        with BeyondRaidPack(paths_cross, j1_tags=tags_cross_unmap) as pack:
            self.assertEqual(pack.read_lun(4096, 4096), b"\x00" * 4096)
            self.assertEqual(pack._read_lun_raw(8192, 4096), b"\x00" * 4096)
            self.assertEqual(pack.read_lun(8192, 4096), self.fx.payload_hstripe[12288:16384])

        # Ensure type annotations on J1ReplayOverlay.__init__ resolve cleanly at runtime
        hints = typing.get_type_hints(J1ReplayOverlay.__init__)
        self.assertIn("alignment_by_lun", hints)

    def test_council_hardening_hib_validation_j2_atomicity_short_j1_and_dump_lun_alias_guard(self) -> None:
        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
        for ld_i in (0, 1):
            self.fx.disk_bufs[ld_i][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = _make_j2_ident_block(
                f"M-{ld_i}", "FW1", f"S-{ld_i}"
            )
        paths = self.fx.write_disks()
        z2_lba = self.fx.phys_off(50, 0) // SECTOR_BYTES

        # 1. hibHdr enforces 512 B length, version == 2, and region file size >= declared size (even when crc32==0!)
        with self.assertRaisesRegex(ValueError, "must be exactly 512 bytes"):
            HibHdr.parse(b"\x02\x00\x00\x00" + b"\x00" * 60)

        bad_ver_hib = bytearray(_make_hib_hdr([("J2", "/bd0/J2", 0xD0100000, 1024, 1, 1, 0)]))
        struct.pack_into("<I", bad_ver_hib, 0, 99)  # version 99 != 2
        self.assertFalse(HibHdr.parse(bytes(bad_ver_hib)).is_valid)

        d_bad_ver = self.root / "hib_bad_ver"
        d_bad_ver.mkdir()
        (d_bad_ver / "hibHdr").write_bytes(bytes(bad_ver_hib))
        (d_bad_ver / "J2").write_bytes(b"\x00" * 1024)
        disc_v = discover_hib_dir(d_bad_ver)
        self.assertIsNone(disc_v.replay_j2_path)
        self.assertTrue(any("version=99" in w for w in disc_v.warnings))

        # Short region file (< declared region.size) rejected even with crc32 == 0
        d_short_reg = self.root / "hib_short_reg"
        d_short_reg.mkdir()
        (d_short_reg / "J2").write_bytes(b"\x00" * 1024)
        (d_short_reg / "hibHdr").write_bytes(
            _make_hib_hdr([("J2", "/bd0/J2", 0xD0100000, 10 * 1024 * 1024, 1, 1, 0)])
        )
        disc_sr = discover_hib_dir(d_short_reg)
        self.assertIsNone(disc_sr.replay_j2_path)
        self.assertTrue(any("truncated/empty" in w for w in disc_sr.warnings))

        # Corrupt hibHdr (num_regions=0xFFFF) does NOT crash discover_hib_dir or inspect-journal --hib-dir
        d_corrupt_hib = self.root / "hib_corrupt_hdr"
        d_corrupt_hib.mkdir()
        bad_hib_bytes = bytearray(512)
        struct.pack_into("<3I", bad_hib_bytes, 0, 2, 1, 0xFFFF)
        (d_corrupt_hib / "hibHdr").write_bytes(bytes(bad_hib_bytes))
        wiped_j1_tags = _make_j1_tags(unit_id=0, pack_uuid=b"\x00" * 8, tags=[], magic=0x55555555)
        (d_corrupt_hib / "J1TAGS").write_bytes(wiped_j1_tags)
        disc_ch = discover_hib_dir(d_corrupt_hib)
        self.assertIsNone(disc_ch.hib_hdr)
        self.assertEqual(disc_ch.j1_tags_path, d_corrupt_hib / "J1TAGS")
        self.assertTrue(any("Failed to parse hibHdr" in w for w in disc_ch.warnings))
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            rc_ch = cli_main(["inspect-journal", "--hib-dir", str(d_corrupt_hib)])
        self.assertEqual(rc_ch, 0)
        self.assertIn("J1 WRITE-BACK JOURNAL TAGS", buf_out.getvalue())
        self.assertIn("WARNING:", buf_err.getvalue())

        # 2. Auto-mode --hib-dir J1TAGS UUID mismatch warns & skips J1 while retaining valid J2 replay!
        j2_good = _make_j2_journal(
            num_disks=2,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "M-0",
                    "firmware": "FW1",
                    "serial": "S-0",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(10, [(z2_lba, b"G" * 512, False)])]},
                },
                {"disk_num": 1, "valid": False},
            ],
        )
        wrong_uuid_tags = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=b"\xaa" * 8,
            tags=[(int(J1ReplayTagState.PENDING), 0, 0, 0, 1, 1, 1)],
        )
        d_wrong_uuid = self.root / "hib_wrong_uuid"
        d_wrong_uuid.mkdir()
        (d_wrong_uuid / "J2").write_bytes(j2_good)
        (d_wrong_uuid / "J1").write_bytes(b"X" * 512)
        (d_wrong_uuid / "J1TAGS").write_bytes(wrong_uuid_tags)
        (d_wrong_uuid / "hibHdr").write_bytes(
            _make_hib_hdr(
                [
                    ("J2", "/bd0/J2", 0xD0100000, len(j2_good), 1, 1, zlib.crc32(j2_good) & 0xFFFFFFFF),
                    ("J1", "/bd0/J1", 0xB6000000, 512, 1, 1, zlib.crc32(b"X" * 512) & 0xFFFFFFFF),
                    ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(wrong_uuid_tags), 1, 1, zlib.crc32(wrong_uuid_tags) & 0xFFFFFFFF),
                ]
            )
        )
        with BeyondRaidPack(paths, hib_dir=d_wrong_uuid) as pack_wu:
            self.assertIsNotNone(pack_wu.j2_overlay)
            self.assertIsNone(pack_wu.j1_overlay)
            self.assertTrue(any("does not match" in w for w in pack_wu.warnings))
            self.assertEqual(pack_wu.read_zone(2, 0, 512), b"G" * 512)

        # 3. J2 cross-disk atomic set rejection:
        #    3a. Out-of-bounds tx on disk 0 rejects the ENTIRE atomic set across BOTH disk 0 and disk 1!
        j2_partial_tx = bytearray(
            _make_j2_journal(
                num_disks=2,
                active_buffer=0,
                disk_specs=[
                    {
                        "disk_num": 0,
                        "valid": True,
                        "model": "M-0",
                        "firmware": "FW1",
                        "serial": "S-0",
                        "clean": (False, True),
                        "active_buf": 0,
                        "buffers": {
                            0: [
                                (
                                    700,
                                    [
                                        (z2_lba, b"1" * 512, False),
                                        (z2_lba + 1, b"2" * 512, False),
                                    ],
                                )
                            ]
                        },
                    },
                    {
                        "disk_num": 1,
                        "valid": True,
                        "model": "M-1",
                        "firmware": "FW1",
                        "serial": "S-1",
                        "clean": (False, True),
                        "active_buf": 0,
                        "buffers": {0: [(700, [(z2_lba, b"3" * 512, False)])]},
                    },
                ],
            )
        )
        # Corrupt disk 0 tx #1 payload_sector_offset to 0 (inside control area!)
        tx1_off = J2_JOURNALETTE_START + J2_ATOMIC_SET_HEADER_SIZE + J2_TRAN_SIZE
        struct.pack_into("<H", j2_partial_tx, tx1_off + 0x0C, 0)
        with BeyondRaidPack(paths, j2_journal=bytes(j2_partial_tx)) as pack_pt:
            self.assertEqual(pack_pt.j2_overlay.applied_transactions, 0)
            self.assertTrue(any("Rejecting J2 atomic set 0x2bc across all disks" in w for w in pack_pt.warnings))
            self.assertEqual(pack_pt.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])
            self.assertEqual(pack_pt.read_zone(2, 16384, 512), self.fx.payload_hstripe[16384 : 16384 + 512])

        #    3b. Stamped set on disk 0 whose numTran extends past ctrl_end rejects that set on disk 1 too!
        j2_bad_ntran = bytearray(
            _make_j2_journal(
                num_disks=2,
                active_buffer=0,
                disk_specs=[
                    {
                        "disk_num": 0,
                        "valid": True,
                        "model": "M-0",
                        "firmware": "FW1",
                        "serial": "S-0",
                        "clean": (False, True),
                        "active_buf": 0,
                        "buffers": {0: [(701, [(z2_lba, b"1" * 512, False)])]},
                    },
                    {
                        "disk_num": 1,
                        "valid": True,
                        "model": "M-1",
                        "firmware": "FW1",
                        "serial": "S-1",
                        "clean": (False, True),
                        "active_buf": 0,
                        "buffers": {0: [(701, [(z2_lba, b"3" * 512, False)])]},
                    },
                ],
            )
        )
        # Inflate disk 0 set 701 numTran to 5000 (past 0x4400 control end!)
        struct.pack_into("<H", j2_bad_ntran, J2_JOURNALETTE_START + 0x0A, 5000)
        parsed_bn = J2Journal.parse(bytes(j2_bad_ntran))
        self.assertEqual(parsed_bn.corrupt_atomic_set_ids, (701,))
        self.assertEqual(parsed_bn.atomic_sets, ())
        with BeyondRaidPack(paths, j2_journal=bytes(j2_bad_ntran)) as pack_bn:
            self.assertEqual(pack_bn.j2_overlay.applied_transactions, 0)
            self.assertTrue(any("extends past control area end" in w for w in pack_bn.warnings))
            self.assertEqual(pack_bn.read_zone(2, 16384, 512), self.fx.payload_hstripe[16384 : 16384 + 512])

        #    3c. J2 preserves stored chain order (matching doSpill @ 0x004b3200), even if IDs are non-monotonic!
        j2_chain = _make_j2_journal(
            num_disks=1,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "M-0",
                    "firmware": "FW1",
                    "serial": "S-0",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {
                        0: [
                            (9, [(z2_lba, b"9" * 512, False)]),
                            (8, [(z2_lba, b"8" * 512, False)]),  # stored later -> wins in doSpill!
                        ]
                    },
                }
            ],
        )
        with BeyondRaidPack(paths, j2_journal=j2_chain) as pack_ch:
            self.assertEqual(pack_ch.read_zone(2, 0, 512), b"8" * 512)

        #    3d. Legacy J20B, wiped J20\x00, truncated J2 header table, and dead --j2-disk-map warning
        j2_legacy = _make_j2_journal(
            num_disks=1,
            active_buffer=0,
            magic=0x4A323042,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "magic": 0x4A323042,
                    "model": "M-0",
                    "firmware": "FW1",
                    "serial": "S-0",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(1, [(z2_lba, b"L" * 512, False)])]},
                }
            ],
        )
        with BeyondRaidPack(paths, j2_journal=j2_legacy, j2_disk_map={0: 99}) as pack_leg:
            self.assertTrue(any("Logical Disk #99 is not open" in w for w in pack_leg.warnings))
            # Dead disk_map entry does NOT suppress valid Ident Block auto-binding!
            self.assertEqual(pack_leg.j2_disk_bindings, {0: 0})
            self.assertEqual(pack_leg.read_zone(2, 0, 512), b"L" * 512)

        wiped_j2 = struct.pack("<3I", 0x4A323000, 0, 0)
        self.assertTrue(J2Journal.parse(wiped_j2).is_wiped)
        with self.assertRaisesRegex(ValueError, "J2 truncated"):
            J2Journal.parse(struct.pack("<3I", J2_MAGIC, 4, 0))

        # 4. Short J1 payload read raises OSError instead of silently shrinking output buffer!
        j1_shrink_path = self.root / "J1_shrink"
        j1_shrink_path.write_bytes(b"Z" * 512)
        j1_shrink_tags = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 0, 0, 0, 1, 1, 1)],
        )
        with J1ReplayOverlay(J1TagsTable.parse(j1_shrink_tags), j1_shrink_path) as ov_sh:
            j1_shrink_path.write_bytes(b"Z" * 256)  # External truncation after open!
            with self.assertRaisesRegex(OSError, "Short J1 payload read"):
                ov_sh.read_full_adjusted_range(0, 0, 512)
            with self.assertRaisesRegex(OSError, "Short J1 payload read"):
                ov_sh.apply_to_adjusted_read(0, 0, b"\x00" * 1024)

        # 5. CLI dump-lun refuses to overwrite any journal/disk input (including via symlink!)
        j1_file = self.root / "protected_j1.bin"
        j1_file.write_bytes(b"K" * 512)
        j1_tags_file = self.root / "protected_j1tags.bin"
        j1_tags_file.write_bytes(j1_shrink_tags)
        j1_symlink = self.root / "link_to_j1.bin"
        if hasattr(os, "symlink"):
            try:
                os.symlink(j1_file, j1_symlink)
            except OSError:
                j1_symlink = j1_file
        else:
            j1_symlink = j1_file

        err_alias = io.StringIO()
        with contextlib.redirect_stderr(err_alias):
            rc_alias = cli_main(
                [
                    "dump-lun",
                    "--j1-tags",
                    str(j1_tags_file),
                    "--j1-data",
                    str(j1_file),
                    "--offset",
                    "0",
                    "--length",
                    "512",
                    "-o",
                    str(j1_symlink),
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc_alias, 1)
        self.assertIn("Refusing to overwrite input file", err_alias.getvalue())
        self.assertEqual(j1_file.read_bytes(), b"K" * 512)

    def test_council_r2_truncated_j2_slot_region_bounds_and_ddrescue_whitespace_alias(self) -> None:
        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
        for ld_i in (0, 1):
            self.fx.disk_bufs[ld_i][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = _make_j2_ident_block(
                f"R2M-{ld_i}", "FW1", f"R2S-{ld_i}"
            )
        paths = self.fx.write_disks()
        z2_lba = self.fx.phys_off(50, 0) // SECTOR_BYTES

        # 1. Truncating disk 1's stamped J2 header after byte 10 (magic + full 64-bit set ID readable)
        #    MUST reject the matching set ID and fail closed so disk 0's half does NOT replay!
        j2_two_disk = _make_j2_journal(
            num_disks=2,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "R2M-0",
                    "firmware": "FW1",
                    "serial": "R2S-0",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(702, [(z2_lba, b"A" * 512, False)])]},
                },
                {
                    "disk_num": 1,
                    "valid": True,
                    "model": "R2M-1",
                    "firmware": "FW1",
                    "serial": "R2S-1",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(702, [(z2_lba, b"B" * 512, False)])]},
                },
            ],
        )
        full_j2 = J2Journal.parse(j2_two_disk)
        d1_j0 = full_j2.disk_headers[1].journalette_offsets[0]
        # Truncate right after byte 10 of disk 1's stamped header
        trunc_at_10 = j2_two_disk[: d1_j0 + 10]
        parsed_t10 = J2Journal.parse(trunc_at_10)
        self.assertIn(702, parsed_t10.corrupt_atomic_set_ids)
        self.assertTrue(parsed_t10.truncated_dirty_slots)
        self.assertEqual(parsed_t10.atomic_sets, ())
        with BeyondRaidPack(paths, j2_journal=trunc_at_10) as pack_t10:
            self.assertEqual(pack_t10.j2_overlay.applied_transactions, 0)
            self.assertEqual(pack_t10.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])

        # Also truncating disk 1's UNSTAMPED forward-repair header after byte 10 MUST fail closed
        # (cannot distinguish terminator from forward-repair candidate -> disk 0 MUST NOT replay alone!)
        j2_unstamped_d1 = bytearray(j2_two_disk)
        struct.pack_into("<H", j2_unstamped_d1, d1_j0, 0x0000)  # unstamped forward-repair candidate
        trunc_unstamped_10 = bytes(j2_unstamped_d1[: d1_j0 + 10])
        parsed_tu10 = J2Journal.parse(trunc_unstamped_10)
        self.assertTrue(parsed_tu10.truncated_dirty_slots)
        self.assertEqual(parsed_tu10.atomic_sets, ())
        with BeyondRaidPack(paths, j2_journal=trunc_unstamped_10) as pack_tu10:
            self.assertEqual(pack_tu10.j2_overlay.applied_transactions, 0)
            self.assertEqual(pack_tu10.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])

        # Also truncating before disk 1's dirty journalette starts (missing dirty slot -> unknowable membership)
        trunc_missing_slot = j2_two_disk[: d1_j0 - 64]
        parsed_ms = J2Journal.parse(trunc_missing_slot)
        self.assertTrue(parsed_ms.truncated_dirty_slots)
        self.assertEqual(parsed_ms.atomic_sets, ())

        # 2. Declared hibHdr region.size bounds BOTH CRC verification and automatic replay:
        #    2a. Trailing padding after valid J2 passes declared-region CRC and replays cleanly!
        d_padded = self.root / "hib_padded_j2"
        d_padded.mkdir()
        decl_crc = zlib.crc32(j2_two_disk) & 0xFFFFFFFF
        (d_padded / "J2").write_bytes(j2_two_disk + (b"\xee" * 4096))
        (d_padded / "hibHdr").write_bytes(
            _make_hib_hdr([("J2", "/bd0/J2", 0xD0100000, len(j2_two_disk), 1, 1, decl_crc)])
        )
        disc_pad = discover_hib_dir(d_padded)
        self.assertEqual(disc_pad.warnings, ())
        self.assertEqual(disc_pad.replay_j2_size, len(j2_two_disk))
        with BeyondRaidPack(paths, hib_dir=d_padded) as pack_pad:
            self.assertEqual(pack_pad.read_zone(2, 0, 512), b"A" * 512)

        #    2b. Even with crc32 == 0, a J2 transaction residing beyond declared region.size MUST NOT replay!
        d_bounded = self.root / "hib_bounded_j2"
        d_bounded.mkdir()
        (d_bounded / "J2").write_bytes(j2_two_disk)
        # Declare region.size ending before disk 0's payload (and before disk 1's journalette)
        small_decl_size = J2_JOURNALETTE_START + J2_CTRL_SIZE
        (d_bounded / "hibHdr").write_bytes(
            _make_hib_hdr([("J2", "/bd0/J2", 0xD0100000, small_decl_size, 1, 1, 0)])
        )
        with BeyondRaidPack(paths, hib_dir=d_bounded) as pack_bnd:
            self.assertEqual(pack_bnd.j2_overlay.applied_transactions, 0)
            self.assertEqual(pack_bnd.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])

        # 3. CLI dump-lun refuses to overwrite a --ddrescue-map file whose name ends in whitespace!
        if os.name != "nt":
            ws_map = self.root / "source.map "
            ws_map.write_text("# mapfile\n0x0 0x1000 +\n", encoding="utf-8")
            err_ws = io.StringIO()
            with contextlib.redirect_stderr(err_ws):
                rc_ws = cli_main(
                    [
                        "dump-lun",
                        "--ddrescue-map",
                        f"0={ws_map}",
                        "--offset",
                        "0",
                        "--length",
                        "512",
                        "-o",
                        str(ws_map),
                        *(str(p) for p in paths),
                    ]
                )
            self.assertEqual(rc_ws, 1)
            self.assertIn("Refusing to overwrite input file", err_ws.getvalue())
            self.assertEqual(ws_map.read_text(encoding="utf-8"), "# mapfile\n0x0 0x1000 +\n")

    def test_combined_j2_and_j1_end_to_end_via_hib_dir_strictly_read_only_and_cli(self) -> None:
        # Set up LBA 512 Ident Block on LD 0
        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
        self.fx.disk_bufs[0][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = _make_j2_ident_block(
            "ST4000VN008", "SC60", "ZGY00001"
        )
        paths = self.fx.write_disks()

        # Create an extracted `/bd0` hibernation directory with:
        #   - J2: modifies physical Zone 2 (HStripe3 col0 on LD 0, LUN byte 0..4096) to b"J" * 4096
        #   - J1: overlays host LUN LBA 2..5 (byte 1024..3072) with b"K" * 2048 AND UNMAPs LBA 8..9
        #         (cluster 1: bytes 4096..8192 zeroed)
        #   - hibHdr: isDirty=1, isComplete=1, valid IEEE CRC-32s for J2, J1, and J1TAGS
        hib_dir = self.root / "bd0_dump"
        hib_dir.mkdir()

        z2_lba = self.fx.phys_off(50, 0) // SECTOR_BYTES
        j2_bytes = _make_j2_journal(
            num_disks=2,
            active_buffer=0,
            disk_specs=[
                {"disk_num": 0, "valid": False},
                {
                    "disk_num": 1,
                    "valid": True,
                    "model": "ST4000VN008",
                    "firmware": "SC60",
                    "serial": "ZGY00001",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(500, [(z2_lba, b"J" * 4096, False)])]},
                },
            ],
        )
        j1_data_bytes = b"K" * 2048
        j1_tags_bytes = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[
                (int(J1ReplayTagState.PENDING), 2, 0, 0, 4, 10, 1),  # writes bytes [1024:3072]
                (int(J1ReplayTagState.EXECUTED), 8, 0, 0, 2, 20, 0),  # UNMAPs cluster 1 [4096:8192]
            ],
        )
        hib_hdr_bytes = _make_hib_hdr(
            [
                ("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, zlib.crc32(j2_bytes) & 0xFFFFFFFF),
                ("J1", "/bd0/J1", 0xB6000000, len(j1_data_bytes), 1, 1, zlib.crc32(j1_data_bytes) & 0xFFFFFFFF),
                ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(j1_tags_bytes), 1, 1, zlib.crc32(j1_tags_bytes) & 0xFFFFFFFF),
            ]
        )

        hib_hdr_p = hib_dir / "hibHdr"
        j2_p = hib_dir / "J2"
        j1_p = hib_dir / "J1"
        j1_tags_p = hib_dir / "J1TAGS"
        hib_hdr_p.write_bytes(hib_hdr_bytes)
        j2_p.write_bytes(j2_bytes)
        j1_p.write_bytes(j1_data_bytes)
        j1_tags_p.write_bytes(j1_tags_bytes)

        all_tracked = [*paths, hib_hdr_p, j2_p, j1_p, j1_tags_p]
        before_hashes = {p: _sha256_file(p) for p in all_tracked}

        # Verify discover_hib_dir marks all 3 dirty+complete+CRC-OK regions replay-eligible
        disc = discover_hib_dir(hib_dir)
        self.assertEqual(disc.warnings, ())
        self.assertEqual(disc.replay_j2_path, j2_p)
        self.assertEqual(disc.replay_j1_tags_path, j1_tags_p)
        self.assertEqual(disc.replay_j1_data_path, j1_p)

        # End-to-end combined J2 (physical) + J1 (logical) replay via hib_dir
        expected_first_4k = (b"J" * 1024) + (b"K" * 2048) + (b"J" * 1024)
        with BeyondRaidPack(paths, hib_dir=hib_dir) as pack:
            self.assertEqual(pack.warnings, [])
            self.assertEqual(pack.read_lun(0, 4096), expected_first_4k)
            # Cluster 1 (4096..8192) was unmapped by J1 order=20; cluster 2 stays intact
            self.assertEqual(pack.read_lun(4096, 4096), b"\x00" * 4096)
            self.assertEqual(pack.read_lun(8192, 4096), self.fx.payload_hstripe[8192:12288])

        # CLI `dump-lun --hib-dir` produces the exact combined J2+J1 bytes
        dumped_lun = self.root / "lun_out.bin"
        buf_dl = io.StringIO()
        with contextlib.redirect_stdout(buf_dl):
            rc_dl = cli_main(
                [
                    "dump-lun",
                    "--hib-dir",
                    str(hib_dir),
                    "--offset",
                    "0",
                    "--length",
                    "4096",
                    "-o",
                    str(dumped_lun),
                    *(str(p) for p in paths),
                ]
            )
        self.assertEqual(rc_dl, 0)
        self.assertEqual(dumped_lun.read_bytes(), expected_first_4k)

        # CLI `inspect --hib-dir` prints JOURNAL OVERLAYS summary
        buf_ins = io.StringIO()
        with contextlib.redirect_stdout(buf_ins):
            rc_ins = cli_main(["inspect", "--hib-dir", str(hib_dir), *(str(p) for p in paths)])
        self.assertEqual(rc_ins, 0)
        ins_txt = buf_ins.getvalue()
        self.assertIn("JOURNAL OVERLAYS (READ-ONLY)", ins_txt)
        self.assertIn("LD #0->J2[1]", ins_txt)
        self.assertIn("writes=1, unmaps=1", ins_txt)

        # CLI `inspect-journal --hib-dir` smoke test (verifies hibHdr CRCs, J1 writes+UNMAP, J2 sets)
        buf_ij = io.StringIO()
        with contextlib.redirect_stdout(buf_ij):
            rc_ij = cli_main(["inspect-journal", "--hib-dir", str(hib_dir)])
        self.assertEqual(rc_ij, 0)
        ij_txt = buf_ij.getvalue()
        self.assertIn("HIBERNATION HEADER", ij_txt)
        self.assertIn("CRC=OK", ij_txt)
        self.assertIn("Replayable=2 (writes=1, unmaps=1)", ij_txt)
        self.assertIn("[UNMAP]", ij_txt)
        self.assertIn("AtomicSets=1", ij_txt)

        # CLI `inspect-journal --hib-hdr` on live repo 5N hibHdr
        buf_live = io.StringIO()
        with contextlib.redirect_stdout(buf_live):
            rc_live = cli_main(["inspect-journal", "--hib-hdr", str(LIVE_5N_HIB_HDR)])
        self.assertEqual(rc_live, 0)
        self.assertIn("Version=2  Flags=1 (VALID)  Regions=4", buf_live.getvalue())

        # STRICT READ-ONLY PROOF: zero bytes mutated on ANY disk image or DOM file!
        for p, expected_sha in before_hashes.items():
            self.assertEqual(_sha256_file(p), expected_sha, f"File was modified during replay: {p}")

        # Negative CLI & hibHdr gating checks (clean, incomplete, and CRC-failed are NOT auto-replayed!)
        bad_hib_dir = self.root / "bad_hib"
        bad_hib_dir.mkdir()
        (bad_hib_dir / "J2").write_bytes(j2_bytes)
        (bad_hib_dir / "hibHdr").write_bytes(
            _make_hib_hdr([("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, 0xDEADBEEF)])
        )
        bad_disc = discover_hib_dir(bad_hib_dir)
        self.assertTrue(any("hibHdr CRC mismatch for J2" in w for w in bad_disc.warnings))
        self.assertEqual(bad_disc.j2_path, bad_hib_dir / "J2")  # Still inspectable!
        self.assertIsNone(bad_disc.replay_j2_path)  # NOT auto-replayed!
        with BeyondRaidPack(paths, hib_dir=bad_hib_dir) as pack_crc_bad:
            self.assertIsNone(pack_crc_bad.j2_overlay)
            self.assertEqual(pack_crc_bad.read_lun(0, 4096), self.fx.payload_hstripe[:4096])

        # Incomplete (dirty=1, complete=0) & clean (dirty=0, complete=1) regions are NOT auto-replayed
        for label, dirty_v, comp_v in (("incomplete", 1, 0), ("clean", 0, 1)):
            d = self.root / f"hib_{label}"
            d.mkdir()
            (d / "J2").write_bytes(j2_bytes)
            (d / "hibHdr").write_bytes(
                _make_hib_hdr(
                    [("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), dirty_v, comp_v, zlib.crc32(j2_bytes) & 0xFFFFFFFF)]
                )
            )
            disc_x = discover_hib_dir(d)
            self.assertEqual(disc_x.j2_path, d / "J2")
            self.assertIsNone(disc_x.replay_j2_path)
            with BeyondRaidPack(paths, hib_dir=d) as pack_x:
                self.assertIsNone(pack_x.j2_overlay)
                self.assertEqual(pack_x.read_lun(0, 4096), self.fx.payload_hstripe[:4096])

        # Half-eligible J1/J1TAGS pairs MUST warn and skip auto J1 replay instead of aborting pack open,
        # allowing base recovery and any valid J2 replay to proceed cleanly!
        # Case A: J1TAGS eligible (with data-write tags), J1 incomplete -> skip J1, keep J2!
        d_half_a = self.root / "hib_half_j1_incomplete"
        d_half_a.mkdir()
        (d_half_a / "J2").write_bytes(j2_bytes)
        (d_half_a / "J1").write_bytes(j1_data_bytes)
        (d_half_a / "J1TAGS").write_bytes(j1_tags_bytes)
        (d_half_a / "hibHdr").write_bytes(
            _make_hib_hdr(
                [
                    ("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, zlib.crc32(j2_bytes) & 0xFFFFFFFF),
                    ("J1", "/bd0/J1", 0xB6000000, len(j1_data_bytes), 1, 0, zlib.crc32(j1_data_bytes) & 0xFFFFFFFF),
                    ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(j1_tags_bytes), 1, 1, zlib.crc32(j1_tags_bytes) & 0xFFFFFFFF),
                ]
            )
        )
        with BeyondRaidPack(paths, hib_dir=d_half_a) as pack_ha:
            self.assertIsNotNone(pack_ha.j2_overlay)
            self.assertIsNone(pack_ha.j1_overlay)
            self.assertTrue(any("skipping automatic J1 replay" in w for w in pack_ha.warnings))
            # J2 replay still succeeded!
            self.assertEqual(pack_ha.read_lun(0, 4096), b"J" * 4096)

        # Single-file override direction 1: explicit j1_data combines with eligible auto-discovered J1TAGS!
        with BeyondRaidPack(paths, hib_dir=d_half_a, j1_data=j1_data_bytes) as pack_ha_ov:
            self.assertIsNotNone(pack_ha_ov.j2_overlay)
            self.assertIsNotNone(pack_ha_ov.j1_overlay)
            self.assertEqual(pack_ha_ov.read_lun(0, 4096), expected_first_4k)
            self.assertEqual(pack_ha_ov.read_lun(4096, 4096), b"\x00" * 4096)

        # Case B: J1 eligible, J1TAGS incomplete -> skip J1 (no `j1_data requires j1_tags` error!), keep J2!
        d_half_b = self.root / "hib_half_j1tags_incomplete"
        d_half_b.mkdir()
        (d_half_b / "J2").write_bytes(j2_bytes)
        (d_half_b / "J1").write_bytes(j1_data_bytes)
        (d_half_b / "J1TAGS").write_bytes(j1_tags_bytes)
        (d_half_b / "hibHdr").write_bytes(
            _make_hib_hdr(
                [
                    ("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, zlib.crc32(j2_bytes) & 0xFFFFFFFF),
                    ("J1", "/bd0/J1", 0xB6000000, len(j1_data_bytes), 1, 1, zlib.crc32(j1_data_bytes) & 0xFFFFFFFF),
                    ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(j1_tags_bytes), 1, 0, zlib.crc32(j1_tags_bytes) & 0xFFFFFFFF),
                ]
            )
        )
        with BeyondRaidPack(paths, hib_dir=d_half_b) as pack_hb:
            self.assertIsNotNone(pack_hb.j2_overlay)
            self.assertIsNone(pack_hb.j1_overlay)
            self.assertTrue(any("skipping automatic J1 replay" in w for w in pack_hb.warnings))
            self.assertEqual(pack_hb.read_lun(0, 4096), b"J" * 4096)

        # Single-file override direction 2: explicit j1_tags combines with eligible auto-discovered J1 data!
        with BeyondRaidPack(paths, hib_dir=d_half_b, j1_tags=j1_tags_bytes) as pack_hb_ov:
            self.assertIsNotNone(pack_hb_ov.j2_overlay)
            self.assertIsNotNone(pack_hb_ov.j1_overlay)
            self.assertEqual(pack_hb_ov.read_lun(0, 4096), expected_first_4k)
            self.assertEqual(pack_hb_ov.read_lun(4096, 4096), b"\x00" * 4096)

        # Mixed-input parse error: CRC-matching but truncated auto-discovered J1TAGS with explicit
        # j1_data MUST propagate ValueError (never silently skip J1 and ignore explicit j1_data),
        # while pure auto-discovery (no explicit J1 input) warns and skips J1 cleanly!
        trunc_tags = b"\x01\x52\x31\x4a"  # 4 bytes (< 20 B J1TAGS header)
        d_trunc = self.root / "hib_trunc_j1tags"
        d_trunc.mkdir()
        (d_trunc / "J2").write_bytes(j2_bytes)
        (d_trunc / "J1TAGS").write_bytes(trunc_tags)
        (d_trunc / "hibHdr").write_bytes(
            _make_hib_hdr(
                [
                    ("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, zlib.crc32(j2_bytes) & 0xFFFFFFFF),
                    ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(trunc_tags), 1, 1, zlib.crc32(trunc_tags) & 0xFFFFFFFF),
                ]
            )
        )
        with self.assertRaisesRegex(ValueError, "J1TAGS buffer too short"):
            BeyondRaidPack(paths, hib_dir=d_trunc, j1_data=j1_data_bytes)
        with BeyondRaidPack(paths, hib_dir=d_trunc) as pack_trunc_auto:
            self.assertIsNotNone(pack_trunc_auto.j2_overlay)
            self.assertIsNone(pack_trunc_auto.j1_overlay)
            self.assertTrue(any("failed to parse eligible J1TAGS" in w for w in pack_trunc_auto.warnings))
            self.assertEqual(pack_trunc_auto.read_lun(0, 4096), b"J" * 4096)

        # Intact J1TAGS header whose tag array is truncated (missing final UNMAP tag) MUST raise
        # ValueError instead of silently replaying the write prefix: propagates for explicit inputs,
        # warns and skips J1 (retaining J2) for pure auto-discovery!
        trunc_array_tags = j1_tags_bytes[:-J1_TAG_SIZE]
        with self.assertRaisesRegex(ValueError, "J1TAGS truncated"):
            J1TagsTable.parse(trunc_array_tags)
        with self.assertRaisesRegex(ValueError, "J1TAGS truncated"):
            BeyondRaidPack(paths, j1_tags=trunc_array_tags, j1_data=j1_data_bytes)
        d_trunc_arr = self.root / "hib_trunc_j1tags_array"
        d_trunc_arr.mkdir()
        (d_trunc_arr / "J2").write_bytes(j2_bytes)
        (d_trunc_arr / "J1").write_bytes(j1_data_bytes)
        (d_trunc_arr / "J1TAGS").write_bytes(trunc_array_tags)
        (d_trunc_arr / "hibHdr").write_bytes(
            _make_hib_hdr(
                [
                    ("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, zlib.crc32(j2_bytes) & 0xFFFFFFFF),
                    ("J1", "/bd0/J1", 0xB6000000, len(j1_data_bytes), 1, 1, zlib.crc32(j1_data_bytes) & 0xFFFFFFFF),
                    ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(trunc_array_tags), 1, 1, zlib.crc32(trunc_array_tags) & 0xFFFFFFFF),
                ]
            )
        )
        with self.assertRaisesRegex(ValueError, "J1TAGS truncated"):
            BeyondRaidPack(paths, hib_dir=d_trunc_arr, j1_data=j1_data_bytes)
        with BeyondRaidPack(paths, hib_dir=d_trunc_arr) as pack_trunc_arr:
            self.assertIsNotNone(pack_trunc_arr.j2_overlay)
            self.assertIsNone(pack_trunc_arr.j1_overlay)
            self.assertTrue(any("J1TAGS truncated" in w for w in pack_trunc_arr.warnings))
            self.assertEqual(pack_trunc_arr.read_lun(0, 4096), b"J" * 4096)

        # Case C: Pure-UNMAP J1TAGS eligible, J1 incomplete -> BOTH J2 and pure-UNMAP J1TAGS replay cleanly!
        pure_unmap_tags = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.EXECUTED), 8, 0, 0, 2, 20, 0)],
        )
        d_half_c = self.root / "hib_half_unmap_only"
        d_half_c.mkdir()
        (d_half_c / "J2").write_bytes(j2_bytes)
        (d_half_c / "J1").write_bytes(j1_data_bytes)
        (d_half_c / "J1TAGS").write_bytes(pure_unmap_tags)
        (d_half_c / "hibHdr").write_bytes(
            _make_hib_hdr(
                [
                    ("J2", "/bd0/J2", 0xD0100000, len(j2_bytes), 1, 1, zlib.crc32(j2_bytes) & 0xFFFFFFFF),
                    ("J1", "/bd0/J1", 0xB6000000, len(j1_data_bytes), 1, 0, zlib.crc32(j1_data_bytes) & 0xFFFFFFFF),
                    ("J1TAGS", "/bd0/J1TAGS", 0xF410A000, len(pure_unmap_tags), 1, 1, zlib.crc32(pure_unmap_tags) & 0xFFFFFFFF),
                ]
            )
        )
        with BeyondRaidPack(paths, hib_dir=d_half_c) as pack_hc:
            self.assertIsNotNone(pack_hc.j2_overlay)
            self.assertIsNotNone(pack_hc.j1_overlay)
            self.assertEqual(pack_hc.read_lun(0, 4096), b"J" * 4096)
            self.assertEqual(pack_hc.read_lun(4096, 4096), b"\x00" * 4096)

        err_buf = io.StringIO()
        with contextlib.redirect_stderr(err_buf):
            rc_bad_map = cli_main(
                ["inspect", "--j2-disk-map", "0=1", "--j2-disk-map", "2=1", *(str(p) for p in paths)]
            )
        self.assertEqual(rc_bad_map, 1)
        self.assertIn("Duplicate --j2-disk-map target Logical Disk", err_buf.getvalue())

        err_buf2 = io.StringIO()
        with contextlib.redirect_stderr(err_buf2):
            rc_j1_only = cli_main(["inspect", "--j1-data", str(j1_p), *(str(p) for p in paths)])
        self.assertEqual(rc_j1_only, 1)
        self.assertIn("j1_data requires j1_tags", err_buf2.getvalue())

    def test_j2_binding_safety_payload_arena_bounds_and_journal_recovery_over_ddrescue_bad_sectors(self) -> None:
        # 1. Missing LBA 512 Ident Block MUST NOT guess by diskNum == ld, and must warn!
        paths_no_ident = self.fx.write_disks()
        z2_lba = self.fx.phys_off(50, 0) // SECTOR_BYTES
        j2_unbound = _make_j2_journal(
            num_disks=1,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "WDC WD10",
                    "firmware": "1.0",
                    "serial": "SER-UNBOUND",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(1, [(z2_lba, b"Z" * 512, False)])]},
                }
            ],
        )
        with BeyondRaidPack(paths_no_ident, j2_journal=j2_unbound) as pack:
            self.assertEqual(pack.j2_disk_bindings, {})
            self.assertEqual(pack.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])
            self.assertTrue(any("could not be bound" in w for w in pack.warnings))

        # 2. Raw 68-byte DiskIdentifier comparison (trailing byte mismatch is NOT equal)
        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
        ident_raw_a = bytearray(_make_j2_ident_block("WDC WD10", "1.0", "SER-UNBOUND"))
        ident_raw_a[0x08 + 39] = 0x20  # trailing space after NUL differs in raw 68 bytes!
        ident_raw_a[4:8] = b"\x00\x00\x00\x00"
        struct.pack_into("<I", ident_raw_a, 4, crc32_zero(ident_raw_a))
        self.fx.disk_bufs[0][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = ident_raw_a
        paths_raw_diff = self.fx.write_disks()
        with BeyondRaidPack(paths_raw_diff, j2_journal=j2_unbound) as pack:
            self.assertEqual(pack.j2_disk_bindings, {})

        # 3. Malformed J2 payload offset pointing into control area or corrupt header p_base < j_base + 0x4400
        bad_j2 = bytearray(j2_unbound)
        # Tx #0 payload_sector_offset is at j0 + 0x10 + 0x0C; set to 0 (control area!) -> rejected
        struct.pack_into("<H", bad_j2, J2_JOURNALETTE_START + 0x10 + 0x0C, 0)
        ov_bad = J2ReplayOverlay(bytes(bad_j2))
        self.assertEqual(ov_bad.applied_transactions, 0)
        self.assertTrue(any("outside buffer payload arena" in w for w in ov_bad.warnings))

        # Corrupt header payload_offset[0] = j0 + 512 (inside fixed 0x4400-byte control area)
        # with Tx #0 pointing to payload_sector_offset = 1 (j0 + 512) MUST warn and refuse to replay control bytes!
        bad_pbase_j2 = bytearray(j2_unbound)
        struct.pack_into("<I", bad_pbase_j2, J2_DISK_HEADER_OFFSET + 0x5C, J2_JOURNALETTE_START + 512)
        struct.pack_into("<H", bad_pbase_j2, J2_JOURNALETTE_START + 0x10 + 0x0C, 1)
        ov_bad_pbase = J2ReplayOverlay(bytes(bad_pbase_j2))
        self.assertEqual(ov_bad_pbase.applied_transactions, 0)
        self.assertTrue(any("inside control area" in w for w in ov_bad_pbase.warnings))
        self.assertTrue(any("outside buffer payload arena" in w for w in ov_bad_pbase.warnings))

        # 3b. Duplicate valid disk_num headers with distinct identities MUST be rejected before building replay state!
        for ld_i, ser in ((0, "SER-DUP-0"), (1, "SER-DUP-1"), (2, "SER-OK-2")):
            self.fx.disk_bufs[ld_i][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = _make_j2_ident_block(
                f"DUP-MODEL-{ld_i}", "1.0", ser
            )
        paths_dup = self.fx.write_disks()
        j2_dup = _make_j2_journal(
            num_disks=3,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "DUP-MODEL-0",
                    "firmware": "1.0",
                    "serial": "SER-DUP-0",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(1, [(z2_lba, b"1" * 512, False)])]},
                },
                {
                    "disk_num": 0,  # Duplicate valid disk_num=0 with distinct identity!
                    "valid": True,
                    "model": "DUP-MODEL-1",
                    "firmware": "1.0",
                    "serial": "SER-DUP-1",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(2, [(z2_lba, b"2" * 512, False)])]},
                },
                {
                    "disk_num": 2,
                    "valid": True,
                    "model": "DUP-MODEL-2",
                    "firmware": "1.0",
                    "serial": "SER-OK-2",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {0: [(3, [(z2_lba, b"3" * 512, False)])]},
                },
            ],
        )
        parsed_dup = J2Journal.parse(j2_dup)
        self.assertEqual(parsed_dup.duplicate_disk_nums, (0,))
        self.assertEqual([s.disk_num for s in parsed_dup.atomic_sets], [2])
        with BeyondRaidPack(paths_dup, j2_journal=j2_dup) as pack_dup:
            # Only non-colliding disk_num=2 binds; disk_num=0 MUST NOT bind to LD 0 or LD 1!
            self.assertEqual(pack_dup.j2_disk_bindings, {2: 2})
            self.assertTrue(any("claiming disk_num=0" in w for w in pack_dup.warnings))
            self.assertEqual(pack_dup.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])
            self.assertEqual(pack_dup.read_zone(2, 16384, 512), self.fx.payload_hstripe[16384 : 16384 + 512])
        # Even explicit --j2-disk-map refuses a rejected duplicate disk_num!
        with BeyondRaidPack(paths_dup, j2_journal=j2_dup, j2_disk_map={0: 0}) as pack_dup_map:
            self.assertEqual(pack_dup_map.j2_disk_bindings, {2: 2})
            self.assertTrue(any("Ignoring explicit --j2-disk-map 0=0" in w for w in pack_dup_map.warnings))

        # 3c. Distinct disk headers (distinct disk_nums & identities) with equal OR shifted overlapping
        #     journalette control areas (both dirty/dirty AND dirty/clean!) MUST be rejected with a warning
        #     before parsing or forward-repair!
        for shift, expected_bases in (
            (0, (J2_JOURNALETTE_START,)),
            (0x20, (J2_JOURNALETTE_START, J2_JOURNALETTE_START + 0x20)),
        ):
            for d1_clean in ((False, True), (True, True)):
                j2_shared_base = bytearray(
                    _make_j2_journal(
                        num_disks=3,
                        active_buffer=0,
                        disk_specs=[
                            {
                                "disk_num": 0,
                                "valid": True,
                                "model": "DUP-MODEL-0",
                                "firmware": "1.0",
                                "serial": "SER-DUP-0",
                                "clean": (False, True),
                                "active_buf": 0,
                                "buffers": {
                                    0: [
                                        (1, [(z2_lba, b"A" * 512, False)]),
                                        (2, [(z2_lba, b"B" * 512, False)]),  # starts at +0x20!
                                    ]
                                },
                            },
                            {
                                "disk_num": 1,
                                "valid": True,
                                "model": "DUP-MODEL-1",
                                "firmware": "1.0",
                                "serial": "SER-DUP-1",
                                "clean": d1_clean,
                                "active_buf": 0,
                                "buffers": {},
                            },
                            {
                                "disk_num": 2,
                                "valid": True,
                                "model": "DUP-MODEL-2",
                                "firmware": "1.0",
                                "serial": "SER-OK-2",
                                "clean": (False, True),
                                "active_buf": 0,
                                "buffers": {0: [(3, [(z2_lba, b"C" * 512, False)])]},
                            },
                        ],
                    )
                )
                # Point disk 1's journalette[0] at disk 0's base (+0 or +0x20, overlapping control area!)
                dh1_off = J2_DISK_HEADER_OFFSET + 1 * J2_DISK_HEADER_SIZE
                shifted_j = J2_JOURNALETTE_START + shift
                struct.pack_into("<II", j2_shared_base, dh1_off + 0x58, shifted_j, shifted_j + J2_CTRL_SIZE)
                parsed_sb = J2Journal.parse(bytes(j2_shared_base))
                self.assertEqual(parsed_sb.overlapping_journalette_bases, expected_bases)
                self.assertEqual([s.disk_num for s in parsed_sb.atomic_sets], [2])
                with BeyondRaidPack(paths_dup, j2_journal=bytes(j2_shared_base)) as pack_sb:
                    self.assertTrue(any("overlapping control areas" in w for w in pack_sb.warnings))
                    # Neither LD 0 nor LD 1 replays disk 0's colliding bytes!
                    self.assertEqual(pack_sb.read_zone(2, 0, 512), self.fx.payload_hstripe[:512])
                    self.assertEqual(pack_sb.read_zone(2, 16384, 512), self.fx.payload_hstripe[16384 : 16384 + 512])
                    # Non-colliding disk 2 still replays cleanly!
                    self.assertEqual(pack_sb.disks[2].read_region(50, 0, 512), b"C" * 512)

        # 4. Fully-covered J2 RMMD + zone sector & fully-covered J1 LUN cluster recover over ddrescue bad sectors!
        self.fx.disk_bufs[0][ident_off : ident_off + J2_IDENT_BLOCK_SIZE] = _make_j2_ident_block(
            "WDC WD10", "1.0", "SER-RECOVER"
        )
        paths_rec = self.fx.write_disks()
        good_rmmd = _make_rmmd_seq(
            sectors_per_region=self.fx.spr, padding_sectors=self.fx.pad, zm_region_num=1, sequence=99
        )
        j2_rec = _make_j2_journal(
            num_disks=1,
            active_buffer=0,
            disk_specs=[
                {
                    "disk_num": 0,
                    "valid": True,
                    "model": "WDC WD10",
                    "firmware": "1.0",
                    "serial": "SER-RECOVER",
                    "clean": (False, True),
                    "active_buf": 0,
                    "buffers": {
                        0: [
                            (
                                10,
                                [
                                    (10, good_rmmd, False),
                                    (z2_lba, b"R" * 512, False),
                                ],
                            )
                        ]
                    },
                }
            ],
        )
        # Mark BOTH primary RMMD (LBA 10) AND Zone 2 col 0 sector 0 as bad on LD 0, AND mark
        # Zone 2 col 1 sector 0 bad on LD 1 (so base parity would fail without J2!), plus mark
        # LUN cluster 0's CAT sector bad on BOTH mirrors (so base read_lun would fail without J1!).
        cat0_off = self.fx.phys_off(26, 0)
        bad_ld0 = BadSectorMap([
            (10 * SECTOR_BYTES, 11 * SECTOR_BYTES),
            (self.fx.phys_off(50, 0), self.fx.phys_off(50, 512)),
        ])
        bad_ld1 = BadSectorMap([
            (self.fx.phys_off(50, 0), self.fx.phys_off(50, 512)),
            (cat0_off, cat0_off + SECTOR_BYTES),
        ])
        bad_ld2 = BadSectorMap([(cat0_off, cat0_off + SECTOR_BYTES)])
        j1_full_cluster = b"Q" * 4096
        j1_tags_full = _make_j1_tags(
            unit_id=self.fx.pack_id,
            pack_uuid=self.fx.pack_uuid,
            tags=[(int(J1ReplayTagState.PENDING), 0, 0, 0, 8, 1, 1)],
        )
        with BeyondRaidPack(
            paths_rec,
            rmmd_source="primary",
            bad_sector_maps={0: bad_ld0, 1: bad_ld1, 2: bad_ld2},
            j2_journal=j2_rec,
            j1_tags=j1_tags_full,
            j1_data=j1_full_cluster,
        ) as pack:
            self.assertEqual(pack.disks[0].rmmd_source, "primary")
            self.assertEqual(pack.disks[0].rmmd.sequence, 99)
            self.assertEqual(pack.read_zone(2, 0, 512), b"R" * 512)
            self.assertEqual(pack.read_lun(0, 4096), j1_full_cluster)


if __name__ == "__main__":
    unittest.main()
