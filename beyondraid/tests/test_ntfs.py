"""Offline unit tests for zero-dependency read-only NTFS + GPT/MBR recovery (`beyondraid.recovery.ntfs`)."""

from __future__ import annotations

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path

from beyondraid.recovery.ntfs import (
    ATTR_ATTRIBUTE_LIST,
    ATTR_BITMAP,
    ATTR_DATA,
    ATTR_END,
    ATTR_INDEX_ALLOCATION,
    ATTR_INDEX_ROOT,
    ATTR_VOLUME_NAME,
    MFT_FLAG_DIRECTORY,
    MFT_FLAG_IN_USE,
    NtfsVolume,
    _apply_usa_fixup,
    decode_data_runs,
    parse_partitions,
)


class _MemPack:
    """Minimal in-memory BeyondRaidPack stub implementing `read_lun`."""

    def __init__(self, image: bytearray) -> None:
        self.image = image

    def read_lun(self, byte_offset: int, length: int, *, lun_index: int = 0) -> bytes:
        end = byte_offset + length
        if end <= len(self.image):
            return bytes(self.image[byte_offset:end])
        out = bytearray(self.image[byte_offset:])
        out.extend(b"\x00" * (length - len(out)))
        return bytes(out)


def _encode_run(length: int, lcn_delta: int | None) -> bytes:
    l_bytes = length.to_bytes(max(1, (length.bit_length() + 7) // 8), "little")
    if lcn_delta is None:
        return bytes([len(l_bytes)]) + l_bytes
    n_off = 1
    while True:
        try:
            o_bytes = lcn_delta.to_bytes(n_off, "little", signed=True)
            break
        except OverflowError:
            n_off += 1
    return bytes([(len(o_bytes) << 4) | len(l_bytes)]) + l_bytes + o_bytes


def _make_resident_attr(atype: int, payload: bytes, name: str = "") -> bytes:
    name_b = name.encode("utf-16-le")
    name_off = 24
    val_off = (name_off + len(name_b) + 7) & ~7
    alen = (val_off + len(payload) + 7) & ~7
    buf = bytearray(alen)
    struct.pack_into("<IIBBHHH", buf, 0, atype, alen, 0, len(name), name_off, 0, 0)
    struct.pack_into("<IH", buf, 16, len(payload), val_off)
    buf[name_off : name_off + len(name_b)] = name_b
    buf[val_off : val_off + len(payload)] = payload
    return bytes(buf)


def _make_nonresident_attr(
    atype: int,
    runs_bytes: bytes,
    real_size: int,
    *,
    lowest_vcn: int = 0,
    highest_vcn: int = 0,
    alloc_size: int | None = None,
    name: str = "",
) -> bytes:
    name_b = name.encode("utf-16-le")
    name_off = 64
    runs_off = (name_off + len(name_b) + 7) & ~7
    runs_term = runs_bytes + b"\x00"
    alen = (runs_off + len(runs_term) + 7) & ~7
    buf = bytearray(alen)
    struct.pack_into("<IIBBHHH", buf, 0, atype, alen, 1, len(name), name_off, 0, 0)
    struct.pack_into("<QQHH", buf, 16, lowest_vcn, highest_vcn, runs_off, 0)
    asize = alloc_size if alloc_size is not None else real_size
    struct.pack_into("<QQQ", buf, 40, asize, real_size, real_size)
    buf[name_off : name_off + len(name_b)] = name_b
    buf[runs_off : runs_off + len(runs_term)] = runs_term
    return bytes(buf)


def _stamp_usa(rec: bytearray, magic: bytes, usn: bytes = b"\x34\x12") -> bytes:
    num_secs = len(rec) // 512
    usa_off = 48 if magic == b"FILE" else 40
    struct.pack_into("<4sHH", rec, 0, magic, usa_off, num_secs + 1)
    rec[usa_off : usa_off + 2] = usn
    for s in range(1, num_secs + 1):
        end = s * 512
        rec[usa_off + s * 2 : usa_off + s * 2 + 2] = rec[end - 2 : end]
        rec[end - 2 : end] = usn
    return bytes(rec)


def _make_mft_record(flags: int, attrs: list[bytes]) -> bytes:
    rec = bytearray(1024)
    attr_off = 56
    struct.pack_into("<HH", rec, 20, attr_off, flags)
    pos = attr_off
    for a in attrs:
        rec[pos : pos + len(a)] = a
        pos += len(a)
    struct.pack_into("<I", rec, pos, ATTR_END)
    return _stamp_usa(rec, b"FILE")


def _make_index_entry(child_ino: int, name: str, namespace: int = 1) -> bytes:
    nb = name.encode("utf-16-le")
    key_len = 66 + len(nb)
    ent_len = (16 + key_len + 7) & ~7
    buf = bytearray(ent_len)
    struct.pack_into("<QHHH", buf, 0, child_ino, ent_len, key_len, 0)
    buf[16 + 64] = len(name)
    buf[16 + 65] = namespace
    buf[16 + 66 : 16 + 66 + len(nb)] = nb
    return bytes(buf)


def _make_index_end_entry() -> bytes:
    buf = bytearray(16)
    struct.pack_into("<QHHH", buf, 0, 0, 16, 0, 0x02)
    return bytes(buf)


def _build_synthetic_ntfs(part_offset: int = 0, raw_spc: int = 8) -> tuple[bytearray, dict[str, bytes]]:
    """Build a synthetic NTFS volume (supporting both normal and >64 KiB cluster encodings)."""
    bps = 512
    spc = raw_spc if raw_spc <= 128 else (1 << (256 - raw_spc))
    csz = bps * spc
    total_clusters = 64
    img = bytearray(part_offset + total_clusters * csz)

    # Boot sector
    boot = bytearray(512)
    boot[3:11] = b"NTFS    "
    struct.pack_into("<HB", boot, 0x0B, bps, raw_spc)
    struct.pack_into("<Q", boot, 0x28, total_clusters * spc)
    struct.pack_into("<QQ", boot, 0x30, 4, 8)  # MFT at LCN 4
    struct.pack_into("<b", boot, 0x40, -10)  # 1024 B MFT records
    struct.pack_into("<b", boot, 0x44, -12)  # 4096 B INDX blocks
    struct.pack_into("<Q", boot, 0x48, 0x1122334455667788)
    boot[510:512] = b"\x55\xaa"
    img[part_offset : part_offset + 512] = boot

    # Put MFT records at LCN 4 (40 records fits easily in 1 cluster if csz>=40960, or 10 clusters for 4096)
    mft_clusters = max(1, (48 * 1024 + csz - 1) // csz)
    mft_base = part_offset + 4 * csz

    def put_mft(idx: int, rec: bytes) -> None:
        img[mft_base + idx * 1024 : mft_base + (idx + 1) * 1024] = rec

    # Record 0: $MFT
    mft_runs = _encode_run(mft_clusters, 4)
    put_mft(
        0,
        _make_mft_record(
            MFT_FLAG_IN_USE,
            [_make_nonresident_attr(ATTR_DATA, mft_runs, mft_clusters * csz, highest_vcn=mft_clusters - 1)],
        ),
    )
    # Record 3: $Volume (label = "Drobo5DTest")
    put_mft(3, _make_mft_record(MFT_FLAG_IN_USE, [_make_resident_attr(ATTR_VOLUME_NAME, "Drobo5DTest".encode("utf-16-le"))]))

    # Record 20: Resident small file "hello.txt"
    hello_data = b"Hello Drobo 5D NTFS recovery!\n"
    put_mft(20, _make_mft_record(MFT_FLAG_IN_USE, [_make_resident_attr(ATTR_DATA, hello_data)]))

    # Record 21: Non-resident multi-run + sparse file "video.bin" (2 clusters at LCN 20, 1 sparse cluster, 1 cluster at LCN 18 -> negative delta!)
    c1 = bytes(range(256)) * (csz // 256)
    c2 = bytes((i * 7 + 3) & 0xFF for i in range(256)) * (csz // 256)
    c4 = bytes((i * 13 + 9) & 0xFF for i in range(256)) * (csz // 256)
    img[part_offset + 20 * csz : part_offset + 21 * csz] = c1
    img[part_offset + 21 * csz : part_offset + 22 * csz] = c2
    img[part_offset + 18 * csz : part_offset + 19 * csz] = c4
    video_expected = c1 + c2 + (b"\x00" * csz) + c4[:-137]

    # Split record 21's $DATA across base record (21) and extension record (22) via $ATTRIBUTE_LIST!
    al_entries = bytearray()
    for atype, vcn, ref in ((ATTR_DATA, 0, 21), (ATTR_DATA, 2, 22)):
        ent = bytearray(32)
        struct.pack_into("<IHBBQQ", ent, 0, atype, 32, 0, 0, vcn, ref)
        al_entries.extend(ent)

    run_part1 = _encode_run(2, 20)
    run_part2 = _encode_run(1, None) + _encode_run(1, 18)  # 1 sparse + 1 at LCN 18
    put_mft(
        21,
        _make_mft_record(
            MFT_FLAG_IN_USE,
            [
                _make_resident_attr(ATTR_ATTRIBUTE_LIST, bytes(al_entries)),
                _make_nonresident_attr(
                    ATTR_DATA,
                    run_part1,
                    len(video_expected),
                    lowest_vcn=0,
                    highest_vcn=1,
                    alloc_size=4 * csz,
                ),
            ],
        ),
    )
    put_mft(
        22,
        _make_mft_record(
            MFT_FLAG_IN_USE,
            [
                _make_nonresident_attr(
                    ATTR_DATA,
                    run_part2,
                    0,
                    lowest_vcn=2,
                    highest_vcn=3,
                    alloc_size=0,
                )
            ],
        ),
    )

    # Record 23: Subdirectory "SubDir" using $INDEX_ALLOCATION + $BITMAP (block 0 valid, block 1 freed/stale!)
    ia_lcn = 30
    blk0 = bytearray(4096)
    # INDX header (24 B) + INDEX_HEADER (16 B) + USA at 40..57 -> entries start at 64 (ent_off = 40 rel to 24)
    ent_off = 40
    entries_b = (
        _make_index_entry(21, "VIDEO~1.BIN", namespace=2)  # DOS 8.3 alias (must be superseded by Win32!)
        + _make_index_entry(21, "video.bin", namespace=1)
        + _make_index_end_entry()
    )
    struct.pack_into("<II", blk0, 24, ent_off, ent_off + len(entries_b))
    blk0[64 : 64 + len(entries_b)] = entries_b
    img[part_offset + ia_lcn * csz : part_offset + ia_lcn * csz + 4096] = _stamp_usa(blk0, b"INDX")

    # Block 1 at offset +4096 holds a DELETED ghost file, masked off by $BITMAP = 0b01!
    blk1 = bytearray(4096)
    ghost_b = _make_index_entry(20, "deleted_ghost.txt", namespace=1) + _make_index_end_entry()
    struct.pack_into("<II", blk1, 24, ent_off, ent_off + len(ghost_b))
    blk1[64 : 64 + len(ghost_b)] = ghost_b
    img[part_offset + ia_lcn * csz + 4096 : part_offset + ia_lcn * csz + 8192] = _stamp_usa(blk1, b"INDX")

    ia_clusters = max(1, (8192 + csz - 1) // csz)
    empty_ir = bytearray(32 + 16)
    struct.pack_into("<II", empty_ir, 16, 16, 32)
    empty_ir[32:48] = _make_index_end_entry()
    put_mft(
        23,
        _make_mft_record(
            MFT_FLAG_IN_USE | MFT_FLAG_DIRECTORY,
            [
                _make_resident_attr(ATTR_INDEX_ROOT, bytes(empty_ir), name="$I30"),
                _make_nonresident_attr(
                    ATTR_INDEX_ALLOCATION,
                    _encode_run(ia_clusters, ia_lcn),
                    8192,
                    highest_vcn=ia_clusters - 1,
                    name="$I30",
                ),
                _make_resident_attr(ATTR_BITMAP, b"\x01", name="$I30"),
            ],
        ),
    )

    # Record 5: Root directory "/" with $INDEX_ROOT containing hello.txt & SubDir
    root_ents = (
        _make_index_entry(20, "hello.txt", namespace=3)
        + _make_index_entry(23, "SubDir", namespace=1)
        + _make_index_end_entry()
    )
    ir = bytearray(32 + len(root_ents))
    struct.pack_into("<II", ir, 16, 16, 16 + len(root_ents))
    ir[32 : 32 + len(root_ents)] = root_ents
    put_mft(
        5,
        _make_mft_record(
            MFT_FLAG_IN_USE | MFT_FLAG_DIRECTORY,
            [_make_resident_attr(ATTR_INDEX_ROOT, bytes(ir), name="$I30")],
        ),
    )

    return img, {"/hello.txt": hello_data, "/SubDir/video.bin": video_expected}


class TestNtfsRecovery(unittest.TestCase):
    def test_decode_data_runs_signed_and_sparse(self) -> None:
        raw = _encode_run(5, 100) + _encode_run(3, None) + _encode_run(2, -20) + b"\x00"
        self.assertEqual(decode_data_runs(raw), [(100, 5), (None, 3), (80, 2)])

    def test_usa_fixup_restores_sector_end_bytes(self) -> None:
        raw = bytearray(1024)
        raw[510:512] = b"\xaa\xbb"
        raw[1022:1024] = b"\xcc\xdd"
        stamped = _stamp_usa(raw, b"FILE", usn=b"\x77\x88")
        self.assertEqual(stamped[510:512], b"\x77\x88")
        fixed = _apply_usa_fixup(stamped, b"FILE")
        self.assertEqual(fixed[510:512], b"\xaa\xbb")
        self.assertEqual(fixed[1022:1024], b"\xcc\xdd")

    def test_ntfs_volume_4k_and_64k_and_128k_clusters(self) -> None:
        # 8 = 4 KiB, 128 = 64 KiB (64 TB Drobo 5D!), 0xF8 (-8 -> 256 sectors = 128 KiB)
        for spc, expected_csz in ((8, 4096), (128, 65536), (0xF8, 131072)):
            with self.subTest(raw_spc=spc):
                img, expected = _build_synthetic_ntfs(part_offset=0, raw_spc=spc)
                vol = NtfsVolume(_MemPack(img), 0)  # type: ignore[arg-type]
                self.assertEqual(vol.cluster_size, expected_csz)
                self.assertEqual(vol.volume_label, "Drobo5DTest")

                # Verify walk skips freed INDX block 1 ("deleted_ghost.txt") & deduplicates DOS 8.3 alias
                walked = {p: ino for p, ino in vol.walk("/")}
                self.assertEqual(set(walked.keys()), {"/", "/hello.txt", "/SubDir", "/SubDir/video.bin"})

                # Case-insensitive Windows path lookup
                self.assertEqual(vol.read_file(vol.resolve_path("/subdir/VIDEO.BIN")), expected["/SubDir/video.bin"])

                # Stream SHA-256 and extract check
                for path, want in expected.items():
                    self.assertEqual(vol.sha256_file(vol.resolve_path(path)), hashlib.sha256(want).hexdigest())

                with tempfile.TemporaryDirectory() as td:
                    out_dir = Path(td) / "out"
                    files, nbytes = vol.extract_path("/", out_dir)
                    self.assertEqual(files, 2)
                    self.assertEqual(nbytes, sum(len(v) for v in expected.values()))
                    self.assertEqual((out_dir / "hello.txt").read_bytes(), expected["/hello.txt"])
                    self.assertEqual((out_dir / "SubDir" / "video.bin").read_bytes(), expected["/SubDir/video.bin"])

    def test_mbr_partition_fallback(self) -> None:
        img = bytearray(1024 * 1024)
        # Put a classic MBR at LBA 0 with 1 NTFS partition (0x07) at LBA 64, length 1024
        struct.pack_into("<B3xB3xII", img, 446, 0x80, 0x07, 64, 1024)
        img[510:512] = b"\x55\xaa"
        parts = parse_partitions(_MemPack(img))  # type: ignore[arg-type]
        self.assertEqual(len(parts), 1)
        self.assertEqual(parts[0].scheme, "MBR")
        self.assertEqual(parts[0].first_lba, 64)
        self.assertEqual(parts[0].last_lba, 64 + 1024 - 1)

    def test_alignment_record_boundary_slicing(self) -> None:
        """Verify BeyondRaidPack.read_lun slices cleanly across TI0Z-MA AlignmentManager boundaries."""
        from beyondraid.recovery.pack import AlignmentRecord, BeyondRaidPack

        # Build a minimal pack object without real disks to exercise read_lun's alignment slicer
        pack = BeyondRaidPack.__new__(BeyondRaidPack)
        raw_store = bytearray(64 * 512)
        # Put distinct markers at adjusted LBAs: LBA 0 (+0), LBA 40 (=34+6), LBA 48 (=40+8)
        raw_store[0 : 512] = b"A" * 512
        raw_store[40 * 512 : 41 * 512] = b"B" * 512
        raw_store[48 * 512 : 49 * 512] = b"C" * 512
        pack.alignment_tables = {
            0: [
                AlignmentRecord(start_lba=0, num_blocks=34, adjustment_sectors=0),
                AlignmentRecord(start_lba=34, num_blocks=6, adjustment_sectors=6),
                AlignmentRecord(start_lba=40, num_blocks=100, adjustment_sectors=8),
            ]
        }
        pack._read_lun_raw = lambda off, ln, lun_index=0: bytes(raw_store[off : off + ln])  # type: ignore[method-assign]

        # Read across LBA 34 (host 33..35 -> adj 33, then adj 40!)
        cross1 = pack.read_lun(33 * 512, 2 * 512, lun_index=0)
        self.assertEqual(cross1[512:1024], b"B" * 512)
        # Read at host LBA 40 -> adjusted LBA 48 ('C' * 512)
        self.assertEqual(pack.read_lun(40 * 512, 512, lun_index=0), b"C" * 512)

    def test_gui_discover_image_files(self) -> None:
        """Smoke-test GUI image discovery helper without opening a display window."""
        from beyondraid.recovery.gui import discover_image_files

        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "Disk 1").mkdir()
            (p / "Disk 1" / "a.img").write_bytes(b"x")
            (p / "Disk 2").mkdir()
            (p / "Disk 2" / "b.dd").write_bytes(b"y")
            (p / "notes.txt").write_text("ignore")
            found = discover_image_files(p)
            self.assertEqual([x.name for x in found], ["a.img", "b.dd"])


if __name__ == "__main__":
    unittest.main()
