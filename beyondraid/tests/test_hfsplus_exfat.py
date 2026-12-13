"""Offline synthetic image unit tests for native zero-dependency HFS+/HFSX and exFAT readers."""

from __future__ import annotations

import hashlib
import io
import struct
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from beyondraid.recovery import cli
from beyondraid.recovery.exfat import ExFatVolume
from beyondraid.recovery.hfsplus import HfsPlusVolume
from beyondraid.recovery.pack import BeyondRaidError
from beyondraid.recovery.webdav_mount import ReadOnlyWebDavServer


class _MemPack:
    """Minimal in-memory LUN reader matching BeyondRaidPack.read_lun()."""

    def __init__(self, image: bytes) -> None:
        self._buf = image

    def read_lun(self, offset: int, length: int, lun_index: int = 0) -> bytes:
        del lun_index
        if offset >= len(self._buf):
            return b"\x00" * length
        chunk = self._buf[offset : offset + length]
        if len(chunk) < length:
            chunk += b"\x00" * (length - len(chunk))
        return chunk


# =====================================================================
# Synthetic HFS+ / HFSX Image Builder
# =====================================================================


def _build_btree_header_node(
    node_size: int,
    first_leaf: int,
    total_nodes: int,
    key_cmp: int = 0xCF,
    *,
    last_leaf: int | None = None,
    leaf_records: int = 1,
) -> bytes:
    buf = bytearray(node_size)
    # BTNodeDescriptor: fLink=0, bLink=0, kind=1(header), height=0, numRecords=3, reserved=0
    struct.pack_into(">IIBBHH", buf, 0, 0, 0, 1, 0, 3, 0)
    last = first_leaf if last_leaf is None else last_leaf
    # BTHeaderRec at +14: depth=1, root=first_leaf, leafRecs, firstLeaf, lastLeaf, nodeSize, maxKeyLen=516, totalNodes
    struct.pack_into(">HIIIIHHI", buf, 14, 1, first_leaf, leaf_records, first_leaf, last, node_size, 516, total_nodes)
    buf[14 + 37] = key_cmp
    return bytes(buf)


def _build_btree_leaf_node(node_size: int, records: list[bytes], flink: int = 0) -> bytes:
    buf = bytearray(node_size)
    struct.pack_into(">IIBBHH", buf, 0, flink, 0, 0xFF, 1, len(records), 0)
    offsets: list[int] = []
    pos = 14
    for rec in records:
        offsets.append(pos)
        buf[pos : pos + len(rec)] = rec
        pos += len(rec)
    offsets.append(pos)
    for i, off in enumerate(offsets):
        struct.pack_into(">H", buf, node_size - 2 * (i + 1), off)
    return bytes(buf)


def _hfs_cat_key(parent_id: int, name: str) -> bytes:
    u16 = name.encode("utf-16-be")
    key_body = struct.pack(">IH", parent_id, len(u16) // 2) + u16
    return struct.pack(">H", len(key_body)) + key_body


def _hfs_folder_thread(cnid: int, parent_id: int, name: str) -> bytes:
    key = _hfs_cat_key(cnid, "")
    u16 = name.encode("utf-16-be")
    rec = struct.pack(">HHIH", 0x0003, 0, parent_id, len(u16) // 2) + u16
    pad = b"\x00" if (len(key) % 2) else b""
    return key + pad + rec


def _hfs_folder_rec(parent_id: int, name: str, folder_id: int) -> bytes:
    key = _hfs_cat_key(parent_id, name)
    rec = bytearray(88)
    struct.pack_into(">HH", rec, 0, 0x0001, 0)
    struct.pack_into(">I", rec, 8, folder_id)
    struct.pack_into(">H", rec, 42, 0o040750)
    pad = b"\x00" if (len(key) % 2) else b""
    return key + pad + bytes(rec)


def _hfs_file_rec(
    parent_id: int, name: str, file_id: int, size: int, extents: list[tuple[int, int]], *, mode: int = 0o100644
) -> bytes:
    key = _hfs_cat_key(parent_id, name)
    rec = bytearray(248)
    struct.pack_into(">HH", rec, 0, 0x0002, 0)
    struct.pack_into(">I", rec, 8, file_id)
    struct.pack_into(">H", rec, 42, mode)
    # dataFork at +88
    tot_blks = sum(bc for _, bc in extents)
    struct.pack_into(">QII", rec, 88, size, 4096, tot_blks)
    for i, (sb, bc) in enumerate(extents[:8]):
        struct.pack_into(">II", rec, 88 + 16 + i * 8, sb, bc)
    pad = b"\x00" if (len(key) % 2) else b""
    return key + pad + bytes(rec)


def _hfs_overflow_rec(file_id: int, start_block: int, extents: list[tuple[int, int]]) -> bytes:
    key = struct.pack(">HBBII", 10, 0x00, 0x00, file_id, start_block)
    data = bytearray(64)
    for i, (sb, bc) in enumerate(extents[:8]):
        struct.pack_into(">II", data, i * 8, sb, bc)
    return key + bytes(data)


def _build_synthetic_hfsplus(*, hfsx_case_sensitive: bool = False) -> tuple[bytes, bytes, bytes]:
    """Create a 512 KiB synthetic HFS+/HFSX image with nested folder + 10-extent fragmented file!"""
    blk_sz = 4096
    total_blks = 128
    img = bytearray(blk_sz * total_blks)

    # Blocks layout:
    # blk 0: boot + Volume Header at +1024
    # blk 2..3: Extents Overflow B-Tree (2 nodes of 4096 B)
    # blk 4..5: Catalog B-Tree (2 nodes of 4096 B)
    # blk 10: small file ("hello.txt")
    # blk 20..38 (even blocks: 20,22,24,26,28,30,32,34 inline + 36,38 in Extents Overflow!): 10-extent file!
    hello_data = b"Hello from OpenDrobo HFS+ Mac Pack!\n"
    img[10 * blk_sz : 10 * blk_sz + len(hello_data)] = hello_data

    frag_blocks = [20, 22, 24, 26, 28, 30, 32, 34, 36, 38]  # 10 separate extents!
    frag_payload = bytearray()
    for idx, bno in enumerate(frag_blocks):
        chunk = bytes([(idx * 37 + j) & 0xFF for j in range(blk_sz)])
        if idx == len(frag_blocks) - 1:
            chunk = chunk[:1234]  # non-block-aligned tail
        img[bno * blk_sz : bno * blk_sz + len(chunk)] = chunk
        frag_payload.extend(chunk)
    frag_data = bytes(frag_payload)

    # Build Volume Header at +1024
    sig = b"HX" if hfsx_case_sensitive else b"H+"
    ver = 5 if hfsx_case_sensitive else 4
    img[1024:1026] = sig
    struct.pack_into(">HI", img, 1024 + 2, ver, 0)
    struct.pack_into(">IIII", img, 1024 + 32, 3, 2, blk_sz, total_blks)
    struct.pack_into(">Q", img, 1024 + 104, 0x0123456789ABCDEF)  # finderInfo[6..7]
    # Extents Overflow ForkData at +1024+192 (blk 2, 2 blocks = 8192 B)
    struct.pack_into(">QIIII", img, 1024 + 192, 2 * blk_sz, blk_sz, 2, 2, 2)
    # Catalog ForkData at +1024+272 (blk 4, 2 blocks = 8192 B)
    struct.pack_into(">QIIII", img, 1024 + 272, 2 * blk_sz, blk_sz, 2, 4, 2)

    # Extents Overflow B-Tree (header node 0 at blk 2, leaf node 1 at blk 3)
    ext_hdr_node = _build_btree_header_node(blk_sz, first_leaf=1, total_nodes=2)
    ext_leaf_node = _build_btree_leaf_node(
        blk_sz, [_hfs_overflow_rec(file_id=20, start_block=8, extents=[(36, 1), (38, 1)])]
    )
    img[2 * blk_sz : 3 * blk_sz] = ext_hdr_node
    img[3 * blk_sz : 4 * blk_sz] = ext_leaf_node

    # Catalog B-Tree (header node 0 at blk 4, leaf node 1 at blk 5)
    img[11 * blk_sz : 11 * blk_sz + 9] = b"hello.txt"
    cat_recs = [
        _hfs_folder_thread(2, 1, "MacDrobo5D"),
        _hfs_folder_rec(2, "Photos_2026", 16),
        _hfs_file_rec(2, "hello.txt", 17, len(hello_data), [(10, 1)]),
        _hfs_file_rec(2, "📷-link", 18, 9, [(11, 1)], mode=0o120777),
        _hfs_file_rec(16, "fragmented_10ext.bin", 20, len(frag_data), [(b, 1) for b in frag_blocks]),
    ]
    cat_hdr_node = _build_btree_header_node(
        blk_sz,
        first_leaf=1,
        total_nodes=2,
        key_cmp=(0xBC if hfsx_case_sensitive else 0xCF),
        leaf_records=len(cat_recs),
    )
    cat_leaf_node = _build_btree_leaf_node(blk_sz, cat_recs)
    img[4 * blk_sz : 5 * blk_sz] = cat_hdr_node
    img[5 * blk_sz : 6 * blk_sz] = cat_leaf_node

    return bytes(img), hello_data, frag_data


# =====================================================================
# Synthetic exFAT Image Builder
# =====================================================================


def _exfat_entry_set(
    name: str, *, is_dir: bool, first_cluster: int, size: int, no_fat_chain: bool, valid_size: int | None = None
) -> bytes:
    u16 = name.encode("utf-16-le")
    name_units = len(u16) // 2
    n_name_ents = (name_units + 14) // 15
    sec_count = 1 + n_name_ents

    file_ent = bytearray(32)
    file_ent[0] = 0x85
    file_ent[1] = sec_count
    struct.pack_into("<H", file_ent, 4, 0x0010 if is_dir else 0x0020)

    stream_ent = bytearray(32)
    stream_ent[0] = 0xC0
    stream_ent[1] = 0x03 if no_fat_chain else 0x01
    stream_ent[3] = name_units
    struct.pack_into("<Q", stream_ent, 8, size if valid_size is None else valid_size)
    struct.pack_into("<IQ", stream_ent, 20, first_cluster, size)

    name_ents = bytearray()
    for i in range(n_name_ents):
        ne = bytearray(32)
        ne[0] = 0xC1
        chunk = u16[i * 30 : (i + 1) * 30]
        ne[2 : 2 + len(chunk)] = chunk
        name_ents.extend(ne)

    return bytes(file_ent) + bytes(stream_ent) + bytes(name_ents)


def _build_synthetic_exfat(
    *, contig_name: str = "very_long_contiguous_filename_over_15_chars.bin",
    contig_valid: int | None = None, frag_valid: int | None = None, active_second_fat: bool = False,
) -> tuple[bytes, bytes, bytes]:
    """Build a synthetic exFAT volume with volume label, contiguous NoFatChain file, and FAT-chained file."""
    bps_shift = 9  # 512 B
    spc_shift = 3  # 8 sectors = 4096 B cluster
    sec_sz = 1 << bps_shift
    clu_sz = 1 << (bps_shift + spc_shift)
    fat_off_sec = 24
    fat_len_sec = 8
    num_fats = 2 if active_second_fat else 1
    heap_off_sec = fat_off_sec + num_fats * fat_len_sec
    cluster_cnt = 64

    img = bytearray((heap_off_sec + cluster_cnt * 8) * sec_sz)
    # VBR
    img[0:3] = b"\xeb\x76\x90"
    img[3:11] = b"EXFAT   "
    struct.pack_into("<IIIII", img, 80, fat_off_sec, fat_len_sec, heap_off_sec, cluster_cnt, 2)  # root=cluster 2
    struct.pack_into("<I", img, 100, 0xABCD0123)
    struct.pack_into("<H", img, 106, int(active_second_fat))
    struct.pack_into("<BBB", img, 108, bps_shift, spc_shift, num_fats)
    img[510:512] = b"\x55\xaa"

    fat_base = (heap_off_sec - fat_len_sec) * sec_sz  # Leave FAT 0 empty when FAT 1 is active.
    heap_base = heap_off_sec * sec_sz

    def write_fat(c: int, val: int) -> None:
        struct.pack_into("<I", img, fat_base + c * 4, val)

    def write_cluster(c: int, data: bytes) -> None:
        off = heap_base + (c - 2) * clu_sz
        img[off : off + len(data)] = data

    # Cluster 2: Root directory (ends at EOC)
    write_fat(2, 0xFFFFFFFF)
    # Cluster 3: Subdirectory "Videos"
    write_fat(3, 0xFFFFFFFF)
    # Clusters 5, 6: Contiguous NoFatChain file (8000 B, FAT intentionally left zeroed!)
    contig_data = bytes((i * 13) & 0xFF for i in range(8000))
    write_cluster(5, contig_data[:clu_sz])
    write_cluster(6, contig_data[clu_sz:])
    # Clusters 10 -> 15 -> 12: Fragmented FAT-chained file (10000 B, distinct per-cluster bytes)
    frag_data = bytes(((i * 29) ^ (i >> 8) ^ 7) & 0xFF for i in range(10000))
    write_fat(10, 15)
    write_fat(15, 12)
    write_fat(12, 0xFFFFFFFF)
    write_cluster(10, frag_data[:clu_sz])
    write_cluster(15, frag_data[clu_sz : 2 * clu_sz])
    write_cluster(12, frag_data[2 * clu_sz :])

    # Root directory entries: Volume Label (0x83) + "Videos" dir + long-named NoFatChain file
    vol_lbl = bytearray(32)
    vol_lbl[0] = 0x83
    lbl = "DroboExFAT".encode("utf-16-le")
    vol_lbl[1] = len(lbl) // 2
    vol_lbl[2 : 2 + len(lbl)] = lbl

    root_dir = (
        bytes(vol_lbl)
        + _exfat_entry_set("Videos", is_dir=True, first_cluster=3, size=clu_sz, no_fat_chain=True)
        + _exfat_entry_set(
            contig_name,
            valid_size=contig_valid,
            is_dir=False,
            first_cluster=5,
            size=len(contig_data),
            no_fat_chain=True,
        )
    )
    write_cluster(2, root_dir)

    sub_dir = _exfat_entry_set(
        "fragmented_fat_chain.dat",
        is_dir=False,
        first_cluster=10,
        size=len(frag_data),
        valid_size=frag_valid,
        no_fat_chain=False,
    )
    write_cluster(3, sub_dir)

    return bytes(img), contig_data, frag_data


def _cli_pack(image: bytes) -> MagicMock:
    """Mock only the pack metadata, keeping real MBR and filesystem detection."""
    mbr = bytearray(512)
    mbr[510:] = b"\x55\xaa"
    struct.pack_into("<B3xII", mbr, 446 + 4, 0x07, 1, len(image) // 512)
    pack = MagicMock()
    pack.__enter__.return_value = pack
    pack.read_lun = _MemPack(bytes(mbr) + image).read_lun
    pack.pack_id = 1
    pack.disks = {0: MagicMock(size_bytes=len(image))}
    pack.luns = {0: MagicMock(size_bytes=len(image), total_sectors=len(image) // 512)}
    pack.j1_overlay = pack.j2_overlay = None
    pack.disk_read_errors = pack.unrecoverable_sectors = 0
    return pack


class TestHfsPlusAndExFatReaders(unittest.TestCase):
    def test_hfsplus_catalog_overflow_extents_and_extraction(self) -> None:
        img, hello_data, frag_data = _build_synthetic_hfsplus(hfsx_case_sensitive=False)
        vol = HfsPlusVolume(_MemPack(img), 0)  # type: ignore[arg-type]
        self.assertEqual(vol.fs_type, "HFS+")
        self.assertEqual(vol.volume_label, "MacDrobo5D")
        self.assertEqual(vol.block_size, 4096)

        # Case-insensitive resolution on HFS+
        hi = vol.resolve_path("/HELLO.TXT")
        self.assertEqual(vol.read_file_bytes(hi), hello_data)

        # 10-extent fragmented file spanning inline (8 extents) + Extents Overflow B-Tree (2 extents)!
        fi = vol.resolve_path("/Photos_2026/fragmented_10ext.bin")
        self.assertEqual(fi.size, len(frag_data))
        self.assertEqual(vol.read_file_bytes(fi), frag_data)
        self.assertEqual(vol.sha256_file(fi), hashlib.sha256(frag_data).hexdigest())

        # Extract entire tree & verify single-file + recursive extraction reuse validated overflow extents
        # without re-reading the Extents Overflow B-Tree leaf after opening destination files.
        with tempfile.TemporaryDirectory() as td:
            pack_spy = _MemPack(img)
            vol_spy = HfsPlusVolume(pack_spy, 0)  # type: ignore[arg-type]
            with patch.object(pack_spy, "read_lun", wraps=pack_spy.read_lun) as read_spy:
                files_n, bytes_n = vol_spy.extract_path("/", Path(td))
                self.assertEqual(files_n, 2)
                self.assertEqual(bytes_n, len(hello_data) + len(frag_data))
                self.assertEqual((Path(td) / "Photos_2026" / "fragmented_10ext.bin").read_bytes(), frag_data)
                overflow_reads = [c for c in read_spy.call_args_list if c.args[0] == 3 * 4096]
                self.assertEqual(len(overflow_reads), 1)
            with patch.object(pack_spy, "read_lun", wraps=pack_spy.read_lun) as read_spy:
                files_n, bytes_n = vol_spy.extract_path("/Photos_2026/fragmented_10ext.bin", Path(td) / "single")
                self.assertEqual((files_n, bytes_n), (1, len(frag_data)))
                overflow_reads = [c for c in read_spy.call_args_list if c.args[0] == 3 * 4096]
                self.assertEqual(len(overflow_reads), 1)

    def test_hfsplus_file_modes(self) -> None:
        image, _, _ = _build_synthetic_hfsplus()
        vol = HfsPlusVolume(_MemPack(image), 0)  # type: ignore[arg-type]
        link = vol.resolve_path("/📷-link")
        self.assertEqual(link.mode, 0o120777)
        self.assertTrue(link.is_symlink)
        self.assertFalse(link.is_file)
        self.assertTrue(vol.resolve_path("/hello.txt").is_file)
        folder = vol.resolve_path("/Photos_2026")
        self.assertTrue(folder.is_dir)
        self.assertEqual(folder.mode, 0o040750)

    def test_hfsplus_catalog_leaf_in_ninth_extent(self) -> None:
        image, hello, fragmented = _build_synthetic_hfsplus()
        img = bytearray(image)
        block = 4096
        fork = 1024 + 272
        struct.pack_into(">QII", img, fork, 9 * block, block, 9)
        for i, physical in enumerate((4, 40, 42, 44, 46, 48, 50, 52)):
            struct.pack_into(">II", img, fork + 16 + 8 * i, physical, 1)
        img[3 * block : 4 * block] = _build_btree_leaf_node(block, [
            _hfs_overflow_rec(4, 8, [(54, 1)]),
            _hfs_overflow_rec(20, 8, [(36, 1), (38, 1)]),
        ])
        img[4 * block : 5 * block] = _build_btree_header_node(block, first_leaf=8, total_nodes=9, leaf_records=5)
        img[54 * block : 55 * block] = img[5 * block : 6 * block]
        img[5 * block : 6 * block] = bytes(block)
        vol = HfsPlusVolume(_MemPack(bytes(img)), 0)  # type: ignore[arg-type]
        self.assertEqual(vol.read_file_bytes(vol.resolve_path("/hello.txt")), hello)
        self.assertEqual(vol.read_file_bytes(vol.resolve_path("/Photos_2026/fragmented_10ext.bin")), fragmented)

        # Out-of-volume overflow extent (start_block == total_blocks) must be rejected before read_lun.
        oob = bytearray(img)
        oob[3 * block : 4 * block] = _build_btree_leaf_node(block, [
            _hfs_overflow_rec(4, 8, [(128, 1)]),
            _hfs_overflow_rec(20, 8, [(36, 1), (38, 1)]),
        ])
        with self.assertRaisesRegex(BeyondRaidError, "volume bounds"):
            HfsPlusVolume(_MemPack(bytes(oob) + img[54 * block : 55 * block]), 0)  # type: ignore[arg-type]

    def test_hfsplus_btree_header_validation_and_partial_leaf_recovery(self) -> None:
        image, hello, _ = _build_synthetic_hfsplus()
        # Bad B-Tree headers fail closed immediately.
        for fmt, offset, value in (
            (">Q", 1024 + 272, 8191),  # Truncated Catalog fork
            (">I", 4 * 4096 + 14 + 10, 2),  # firstLeaf past end
            (">I", 4 * 4096 + 14 + 10, 0),  # firstLeaf=0 while leafRecords/lastLeaf/root are non-zero
        ):
            with self.subTest(header_offset=offset, value=value):
                img = bytearray(image)
                struct.pack_into(fmt, img, offset, value)
                with self.assertRaises(BeyondRaidError):
                    HfsPlusVolume(_MemPack(bytes(img)), 0)  # type: ignore[arg-type]

        # Damaged leaf/record keeps intact entries recoverable and records warnings.
        for label, fmt, offset, value in (
            ("bad_num_rec", ">H", 5 * 4096 + 10, 65535),
            ("overlap_table", ">H", 6 * 4096 - 4, 4094),
            ("bad_key_len", ">H", 5 * 4096 + 14 + 6, 300),
        ):
            with self.subTest(leaf_case=label):
                img = bytearray(image)
                struct.pack_into(fmt, img, offset, value)
                vol = HfsPlusVolume(_MemPack(bytes(img)), 0)  # type: ignore[arg-type]
                self.assertTrue(vol.warnings)
                if label == "bad_key_len":
                    # Subsequent intact records in the same leaf remain readable!
                    self.assertEqual(vol.read_file_bytes(vol.resolve_path("/hello.txt")), hello)

        # Two-leaf Catalog where leaf 2 is zeroed (e.g. --tolerate-read-errors): leaf 1 survives + warns!
        block = 4096
        two_leaf = bytearray(image)
        struct.pack_into(">QIIII", two_leaf, 1024 + 272, 3 * block, block, 3, 4, 3)
        two_leaf[4 * block : 5 * block] = _build_btree_header_node(
            block, first_leaf=1, last_leaf=2, total_nodes=3, leaf_records=5
        )
        struct.pack_into(">I", two_leaf, 5 * block, 2)  # leaf 1 flink -> node 2
        two_leaf[6 * block : 7 * block] = bytes(block)  # leaf 2 zeroed
        vol2 = HfsPlusVolume(_MemPack(bytes(two_leaf)), 0)  # type: ignore[arg-type]
        self.assertEqual(vol2.read_file_bytes(vol2.resolve_path("/hello.txt")), hello)
        self.assertTrue(any("kind 0" in w or "incomplete" in w for w in vol2.warnings))

        # Corrupt Extents Overflow record: file missing overflow extents must raise (never silently zero-fill
        # and never truncate a pre-existing extracted file!), while /hello.txt stays readable and warns.
        ov = bytearray(image)
        struct.pack_into(">H", ov, 3 * 4096 + 14, 12)
        vol_ov = HfsPlusVolume(_MemPack(bytes(ov)), 0)  # type: ignore[arg-type]
        self.assertEqual(vol_ov.read_file_bytes(vol_ov.resolve_path("/hello.txt")), hello)
        with self.assertRaisesRegex(BeyondRaidError, "Incomplete HFS\\+ extent coverage"):
            vol_ov.read_file_bytes(vol_ov.resolve_path("/Photos_2026/fragmented_10ext.bin"))
        with tempfile.TemporaryDirectory() as td:
            existing = Path(td) / "fragmented_10ext.bin"
            existing.write_bytes(b"PREVIOUS-GOOD-RECOVERY")
            with self.assertRaisesRegex(BeyondRaidError, "Incomplete HFS\\+ extent coverage"):
                vol_ov.extract_path("/Photos_2026/fragmented_10ext.bin", Path(td))
            self.assertEqual(existing.read_bytes(), b"PREVIOUS-GOOD-RECOVERY")
        self.assertTrue(any("Extents Overflow" in w for w in vol_ov.warnings))

        # Strict-mode pack read_lun failure on a Catalog leaf must propagate (not turn into partial catalog).
        class _FailLeafPack(_MemPack):
            def read_lun(self, offset: int, length: int, lun_index: int = 0) -> bytes:
                if offset == 5 * block:
                    raise BeyondRaidError("strict RAID read failure")
                return super().read_lun(offset, length, lun_index)

        with self.assertRaisesRegex(BeyondRaidError, "strict RAID read failure"):
            HfsPlusVolume(_FailLeafPack(image), 0)  # type: ignore[arg-type]

        # Inline file extent pointing past volume total_blocks must fail closed before read_lun.
        oob_inline = bytearray(image)
        # /hello.txt inline extent is in leaf node 1; locate block 10 extent (0,0,0,10, 0,0,0,1)
        needle = struct.pack(">II", 10, 1)
        idx = oob_inline.index(needle, 5 * block, 6 * block)
        struct.pack_into(">II", oob_inline, idx, 128, 1)
        vol_oob = HfsPlusVolume(_MemPack(bytes(oob_inline) + b"NEIGHBOUR-SECRET" * 256), 0)  # type: ignore[arg-type]
        with self.assertRaisesRegex(BeyondRaidError, "volume bounds"):
            vol_oob.read_file_bytes(vol_oob.resolve_path("/hello.txt"))

        # Stale flink past last_leaf must stop at last_leaf (never ingest stale node) and warn.
        stale = bytearray(image)
        struct.pack_into(">QIIII", stale, 1024 + 272, 3 * block, block, 3, 4, 3)
        stale[4 * block : 5 * block] = _build_btree_header_node(
            block, first_leaf=1, last_leaf=1, total_nodes=3, leaf_records=5
        )
        struct.pack_into(">I", stale, 5 * block, 2)  # leaf 1 (== last_leaf) has stale flink -> node 2
        stale[6 * block : 7 * block] = _build_btree_leaf_node(
            block, [_hfs_file_rec(2, "stale_ghost.txt", 99, len(hello), [(10, 1)])]
        )
        vol_stale = HfsPlusVolume(_MemPack(bytes(stale)), 0)  # type: ignore[arg-type]
        with self.assertRaises(FileNotFoundError):
            vol_stale.resolve_path("/stale_ghost.txt")
        self.assertTrue(any("last_leaf" in w for w in vol_stale.warnings))

        # Catalog with a corrupt Extents Overflow record leaving leaf 8 unmapped still opens with earlier leaf 1 intact.
        partial_cat = bytearray(image)
        struct.pack_into(">QII", partial_cat, 1024 + 272, 9 * block, block, 9)
        for i, physical in enumerate((4, 5, 42, 44, 46, 48, 50, 52)):
            struct.pack_into(">II", partial_cat, 1024 + 272 + 16 + 8 * i, physical, 1)
        partial_cat[3 * block : 4 * block] = _build_btree_leaf_node(block, [b"\x00\x0c" + b"\x00" * 74])  # corrupt overflow key_len=12
        partial_cat[4 * block : 5 * block] = _build_btree_header_node(
            block, first_leaf=1, last_leaf=8, total_nodes=9, leaf_records=5
        )
        struct.pack_into(">I", partial_cat, 5 * block, 8)  # leaf 1 points to unmapped node 8
        vol_partial = HfsPlusVolume(_MemPack(bytes(partial_cat)), 0)  # type: ignore[arg-type]
        self.assertEqual(vol_partial.read_file_bytes(vol_partial.resolve_path("/hello.txt")), hello)
        self.assertTrue(any("incomplete" in w.lower() or "unreadable" in w.lower() for w in vol_partial.warnings))

        # CLI ls/extract/inspect surface vol.warnings to stderr!
        ls_args = cli.build_parser().parse_args(["ls", "synthetic.img"])
        with (
            patch.object(cli, "_open_pack", return_value=_cli_pack(bytes(two_leaf))),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as err_buf,
        ):
            self.assertEqual(cli._cmd_ls(ls_args), 0)
            self.assertIn("WARNING:", err_buf.getvalue())

    def test_hfsx_case_sensitivity(self) -> None:
        img, hello_data, _ = _build_synthetic_hfsplus(hfsx_case_sensitive=True)
        vol = HfsPlusVolume(_MemPack(img), 0)  # type: ignore[arg-type]
        self.assertEqual(vol.fs_type, "HFSX")
        self.assertTrue(vol.case_sensitive)
        self.assertEqual(vol.read_file_bytes(vol.resolve_path("/hello.txt")), hello_data)
        with self.assertRaises(FileNotFoundError):
            vol.resolve_path("/HELLO.TXT")

    def test_exfat_nofatchain_and_fragmented_fat_chains_plus_webdav(self) -> None:
        img, contig_data, frag_data = _build_synthetic_exfat()
        vol = ExFatVolume(_MemPack(img), 0)  # type: ignore[arg-type]
        self.assertEqual(vol.fs_type, "exFAT")
        self.assertEqual(vol.volume_label, "DroboExFAT")
        self.assertEqual(vol.cluster_size, 4096)

        # Long filename (>15 chars) + NoFatChain contiguous read
        ci = vol.resolve_path("/very_long_contiguous_filename_over_15_chars.bin")
        self.assertEqual(vol.read_file_bytes(ci), contig_data)

        # Fragmented FAT-chained read inside nested directory (case-insensitive)
        fi = vol.resolve_path("/VIDEOS/fragmented_fat_chain.dat")
        self.assertEqual(vol.read_file_bytes(fi), frag_data)
        self.assertEqual(vol.sha256_file(fi), hashlib.sha256(frag_data).hexdigest())

        # Verify ReadOnlyWebDavServer slice streaming works cleanly with ExFatVolume!
        srv = ReadOnlyWebDavServer(vol, host="127.0.0.1", port=0, volume_label=vol.volume_label)
        self.assertEqual(srv._read_file_slice(fi, 0, len(frag_data) - 1), frag_data)
        self.assertEqual(srv._read_file_slice(fi, 100, 5099), frag_data[100:5100])

        # Verify extraction of entire exFAT directory tree
        with tempfile.TemporaryDirectory() as td:
            files_n, bytes_n = vol.extract_path("/", Path(td))
            self.assertEqual(files_n, 2)
            self.assertEqual(bytes_n, len(contig_data) + len(frag_data))
            self.assertEqual((Path(td) / "Videos" / "fragmented_fat_chain.dat").read_bytes(), frag_data)

    def test_exfat_valid_data_length(self) -> None:
        img, contig, frag = _build_synthetic_exfat(contig_name="a.bin", contig_valid=123, frag_valid=4200)
        pack = _MemPack(img)
        vol = ExFatVolume(pack, 0)  # type: ignore[arg-type]
        srv = ReadOnlyWebDavServer(vol, host="127.0.0.1", port=0, volume_label=vol.volume_label)
        for path, data, valid in (("/a.bin", contig, 123), ("/Videos/fragmented_fat_chain.dat", frag, 4200)):
            with self.subTest(path=path), tempfile.TemporaryDirectory() as td:
                inode = vol.resolve_path(path)
                expected = data[:valid] + bytes(len(data) - valid)
                with patch.object(pack, "read_lun", wraps=pack.read_lun) as read:
                    self.assertEqual(vol.read_file_bytes(inode), expected)
                    heap_reads = [c.args[1] for c in read.call_args_list if c.args[0] >= vol.heap_start_byte]
                    self.assertEqual(sum(heap_reads), valid)
                chunks = list(vol.iter_file_chunks(inode, chunk_size=97))
                self.assertTrue(all(0 < len(c) <= 97 for c in chunks))
                self.assertEqual(b"".join(chunks), expected)
                self.assertEqual(srv._read_file_slice(inode, valid - 5, valid + 4), expected[valid - 5 : valid + 5])
                self.assertEqual(srv._read_file_slice(inode, valid, valid + 9), bytes(10))
                args = cli.build_parser().parse_args(["extract", "--remote-path", path, "-o", td, "synthetic.img"])
                with patch.object(cli, "_open_pack", return_value=_cli_pack(img)), redirect_stdout(io.StringIO()):
                    self.assertEqual(cli._cmd_extract(args), 0)
                self.assertEqual((Path(td) / inode.name).read_bytes(), expected)

    def test_exfat_zero_and_invalid_valid_data_length(self) -> None:
        image, data, frag = _build_synthetic_exfat(contig_name="empty.bin", contig_valid=0)
        pack = _MemPack(image)
        vol = ExFatVolume(pack, 0)  # type: ignore[arg-type]
        with patch.object(pack, "read_lun") as read:
            self.assertEqual(vol.read_file_bytes(vol.resolve_path("/empty.bin")), bytes(len(data)))
            read.assert_not_called()
        # One corrupt ValidDataLength > DataLength entry is skipped with a warning while siblings remain readable.
        bad_img, _, _ = _build_synthetic_exfat(contig_name="corrupt.bin", contig_valid=len(data) + 1)
        bad_vol = ExFatVolume(_MemPack(bad_img), 0)  # type: ignore[arg-type]
        self.assertTrue(any("ValidDataLength" in w for w in bad_vol.warnings))
        with self.assertRaises(FileNotFoundError):
            bad_vol.resolve_path("/corrupt.bin")
        self.assertEqual(bad_vol.read_file_bytes(bad_vol.resolve_path("/Videos/fragmented_fat_chain.dat")), frag)

    def test_exfat_utf16_filenames(self) -> None:
        for name in ("📷.jpg", "a" * 14 + "📷.jpg"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as td:
                img, data, _ = _build_synthetic_exfat(contig_name=name)
                vol = ExFatVolume(_MemPack(img), 0)  # type: ignore[arg-type]
                self.assertEqual(vol.resolve_path(name).name, name)
                vol.extract_path("/", Path(td))
                self.assertEqual((Path(td) / name).read_bytes(), data)

    def test_exfat_active_fat_and_root_bounds(self) -> None:
        img, _, frag = _build_synthetic_exfat(active_second_fat=True)
        vol = ExFatVolume(_MemPack(img), 0)  # type: ignore[arg-type]
        self.assertEqual(vol.read_file_bytes(vol.resolve_path("/Videos/fragmented_fat_chain.dat")), frag)
        # With NumberOfFats == 1, ActiveFat bit in VolumeFlags must be ignored (read FAT 0).
        single_fat, _, frag1 = _build_synthetic_exfat(active_second_fat=False)
        sf_flags = bytearray(single_fat)
        struct.pack_into("<H", sf_flags, 106, 1)
        sf_vol = ExFatVolume(_MemPack(bytes(sf_flags)), 0)  # type: ignore[arg-type]
        self.assertEqual(sf_vol.read_file_bytes(sf_vol.resolve_path("/Videos/fragmented_fat_chain.dat")), frag1)
        for root in (1, 2 + vol.cluster_count):
            bad = bytearray(img)
            struct.pack_into("<I", bad, 96, root)
            with self.subTest(root=root), self.assertRaisesRegex(BeyondRaidError, "root cluster"):
                ExFatVolume(_MemPack(bytes(bad)), 0)  # type: ignore[arg-type]

    def test_cli_inspect(self) -> None:
        args = cli.build_parser().parse_args(["inspect", "synthetic.img"])
        hfs = _build_synthetic_hfsplus()[0]
        no_id = bytearray(hfs)
        no_id[1024 + 104 : 1024 + 112] = bytes(8)
        for image, expected in (
            (hfs, "HFS+ label='MacDrobo5D' id=0123456789ABCDEF"),
            (bytes(no_id), "HFS+ label='MacDrobo5D' id=-"),
            (_build_synthetic_exfat()[0], "exFAT label='DroboExFAT' id=ABCD-0123"),
        ):
            with self.subTest(expected=expected), patch.object(cli, "_open_pack", return_value=_cli_pack(image)):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(cli._cmd_inspect(args), 0)
                self.assertIn(expected, output.getvalue())

    def test_cli_inspect_missing_volume_uuid(self) -> None:
        args = cli.build_parser().parse_args(["inspect", "synthetic.img"])
        image = _build_synthetic_hfsplus()[0]
        vol = HfsPlusVolume(_MemPack(image), 0)  # type: ignore[arg-type]
        del vol.volume_uuid
        with (
            patch.object(cli, "_open_pack", return_value=_cli_pack(image)),
            patch.object(cli, "_try_open_fs", return_value=(vol.fs_type, vol)),
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(cli._cmd_inspect(args), 0)
            self.assertIn("id=- bs=4096", output.getvalue())

    def test_cli_mount_status(self) -> None:
        args = cli.build_parser().parse_args(["mount", "--mode", "webdav", "synthetic.img"])
        for kind, image in (
            ("HFS+", _build_synthetic_hfsplus()[0]),
            ("HFSX", _build_synthetic_hfsplus(hfsx_case_sensitive=True)[0]),
            ("exFAT", _build_synthetic_exfat()[0]),
        ):
            with (
                self.subTest(kind=kind),
                patch.object(cli, "_open_pack", return_value=_cli_pack(image)),
                patch("beyondraid.recovery.webdav_mount.ReadOnlyWebDavServer"),
                patch("time.sleep", side_effect=KeyboardInterrupt),
                redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(cli._cmd_mount(args), 0)
                self.assertIn(f"Volume : {kind} (", output.getvalue())
                self.assertNotIn("ext4", output.getvalue())

    def test_rejects_invalid_headers(self) -> None:
        blank = _MemPack(b"\x00" * 16384)
        with self.assertRaises(BeyondRaidError):
            HfsPlusVolume(blank, 0)  # type: ignore[arg-type]
        with self.assertRaises(BeyondRaidError):
            ExFatVolume(blank, 0)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
