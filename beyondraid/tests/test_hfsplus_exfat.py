"""Offline synthetic image unit tests for native zero-dependency HFS+/HFSX and exFAT readers."""

from __future__ import annotations

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path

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


def _build_btree_header_node(node_size: int, first_leaf: int, total_nodes: int, key_cmp: int = 0xCF) -> bytes:
    buf = bytearray(node_size)
    # BTNodeDescriptor: fLink=0, bLink=0, kind=1(header), height=0, numRecords=3, reserved=0
    struct.pack_into(">IIBBHH", buf, 0, 0, 0, 1, 0, 3, 0)
    # BTHeaderRec at +14: depth=1, root=first_leaf, leafRecs=1, firstLeaf, lastLeaf, nodeSize, maxKeyLen=516, totalNodes
    struct.pack_into(">HIIIIHHI", buf, 14, 1, first_leaf, 1, first_leaf, first_leaf, node_size, 516, total_nodes)
    buf[14 + 34] = key_cmp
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
    key_body = struct.pack(">IH", parent_id, len(name)) + u16
    return struct.pack(">H", len(key_body)) + key_body


def _hfs_folder_thread(cnid: int, parent_id: int, name: str) -> bytes:
    key = _hfs_cat_key(cnid, "")
    u16 = name.encode("utf-16-be")
    rec = struct.pack(">HHIH", 0x0003, 0, parent_id, len(name)) + u16
    pad = b"\x00" if (len(key) % 2) else b""
    return key + pad + rec


def _hfs_folder_rec(parent_id: int, name: str, folder_id: int) -> bytes:
    key = _hfs_cat_key(parent_id, name)
    rec = bytearray(88)
    struct.pack_into(">HH", rec, 0, 0x0001, 0)
    struct.pack_into(">I", rec, 8, folder_id)
    struct.pack_into(">H", rec, 48, 0o040755)
    pad = b"\x00" if (len(key) % 2) else b""
    return key + pad + bytes(rec)


def _hfs_file_rec(parent_id: int, name: str, file_id: int, size: int, extents: list[tuple[int, int]]) -> bytes:
    key = _hfs_cat_key(parent_id, name)
    rec = bytearray(248)
    struct.pack_into(">HH", rec, 0, 0x0002, 0)
    struct.pack_into(">I", rec, 8, file_id)
    struct.pack_into(">H", rec, 48, 0o100644)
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
    struct.pack_into(">IIII", img, 1024 + 32, 2, 2, blk_sz, total_blks)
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
    cat_hdr_node = _build_btree_header_node(
        blk_sz, first_leaf=1, total_nodes=2, key_cmp=(0xBC if hfsx_case_sensitive else 0xCF)
    )
    cat_recs = [
        _hfs_folder_thread(2, 1, "MacDrobo5D"),
        _hfs_folder_rec(2, "Photos_2026", 16),
        _hfs_file_rec(2, "hello.txt", 17, len(hello_data), [(10, 1)]),
        _hfs_file_rec(16, "fragmented_10ext.bin", 20, len(frag_data), [(b, 1) for b in frag_blocks[:8]]),
    ]
    cat_leaf_node = _build_btree_leaf_node(blk_sz, cat_recs)
    img[4 * blk_sz : 5 * blk_sz] = cat_hdr_node
    img[5 * blk_sz : 6 * blk_sz] = cat_leaf_node

    return bytes(img), hello_data, frag_data


# =====================================================================
# Synthetic exFAT Image Builder
# =====================================================================


def _exfat_entry_set(name: str, *, is_dir: bool, first_cluster: int, size: int, no_fat_chain: bool) -> bytes:
    u16 = name.encode("utf-16-le")
    n_name_ents = (len(name) + 14) // 15
    sec_count = 1 + n_name_ents

    file_ent = bytearray(32)
    file_ent[0] = 0x85
    file_ent[1] = sec_count
    struct.pack_into("<H", file_ent, 4, 0x0010 if is_dir else 0x0020)

    stream_ent = bytearray(32)
    stream_ent[0] = 0xC0
    stream_ent[1] = 0x03 if no_fat_chain else 0x01
    stream_ent[3] = len(name)
    struct.pack_into("<Q", stream_ent, 8, size)
    struct.pack_into("<IQ", stream_ent, 20, first_cluster, size)

    name_ents = bytearray()
    for i in range(n_name_ents):
        ne = bytearray(32)
        ne[0] = 0xC1
        chunk = u16[i * 30 : (i + 1) * 30]
        ne[2 : 2 + len(chunk)] = chunk
        name_ents.extend(ne)

    return bytes(file_ent) + bytes(stream_ent) + bytes(name_ents)


def _build_synthetic_exfat() -> tuple[bytes, bytes, bytes]:
    """Build a synthetic exFAT volume with volume label, contiguous NoFatChain file, and FAT-chained file."""
    bps_shift = 9  # 512 B
    spc_shift = 3  # 8 sectors = 4096 B cluster
    sec_sz = 1 << bps_shift
    clu_sz = 1 << (bps_shift + spc_shift)
    fat_off_sec = 24
    fat_len_sec = 8
    heap_off_sec = 32
    cluster_cnt = 64

    img = bytearray((heap_off_sec + cluster_cnt * 8) * sec_sz)
    # VBR
    img[0:3] = b"\xeb\x76\x90"
    img[3:11] = b"EXFAT   "
    struct.pack_into("<IIIII", img, 80, fat_off_sec, fat_len_sec, heap_off_sec, cluster_cnt, 2)  # root=cluster 2
    struct.pack_into("<BBB", img, 108, bps_shift, spc_shift, 1)
    img[510:512] = b"\x55\xaa"

    fat_base = fat_off_sec * sec_sz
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
    # Clusters 10 -> 15 -> 12: Fragmented FAT-chained file (10000 B)
    frag_data = bytes((i * 29 + 7) & 0xFF for i in range(10000))
    write_fat(10, 15)
    write_fat(15, 12)
    write_fat(12, 0xFFFFFFFF)
    write_cluster(10, frag_data[:clu_sz])
    write_cluster(15, frag_data[clu_sz : 2 * clu_sz])
    write_cluster(12, frag_data[2 * clu_sz :])

    # Root directory entries: Volume Label (0x83) + "Videos" dir + long-named NoFatChain file
    vol_lbl = bytearray(32)
    vol_lbl[0] = 0x83
    lbl = "DroboExFAT"
    vol_lbl[1] = len(lbl)
    vol_lbl[2 : 2 + len(lbl) * 2] = lbl.encode("utf-16-le")

    root_dir = (
        bytes(vol_lbl)
        + _exfat_entry_set("Videos", is_dir=True, first_cluster=3, size=clu_sz, no_fat_chain=True)
        + _exfat_entry_set(
            "very_long_contiguous_filename_over_15_chars.bin",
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
        no_fat_chain=False,
    )
    write_cluster(3, sub_dir)

    return bytes(img), contig_data, frag_data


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

        # Extract entire tree
        with tempfile.TemporaryDirectory() as td:
            files_n, bytes_n = vol.extract_path("/", Path(td))
            self.assertEqual(files_n, 2)
            self.assertEqual(bytes_n, len(hello_data) + len(frag_data))
            self.assertEqual((Path(td) / "Photos_2026" / "fragmented_10ext.bin").read_bytes(), frag_data)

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

    def test_rejects_invalid_headers(self) -> None:
        blank = _MemPack(b"\x00" * 16384)
        with self.assertRaises(BeyondRaidError):
            HfsPlusVolume(blank, 0)  # type: ignore[arg-type]
        with self.assertRaises(BeyondRaidError):
            ExFatVolume(blank, 0)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
