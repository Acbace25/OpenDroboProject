"""Zero-dependency read-only Apple HFS+ / HFSX volume reader over BeyondRaidPack.

Designed for macOS-formatted Drobo 5D / 5D3 / 5C / 8D / Mini / Gen3 / DroboPro DAS packs
(including HFS+ `H+`, HFSX `HX` case-sensitive/insensitive volumes, HFS-wrapped HFS+
volumes, Catalog B-Tree index/leaf traversal, UTF-16BE filenames, and Extents Overflow
B-Tree lookup for heavily fragmented files exceeding 8 inline extents).
"""

from __future__ import annotations

import hashlib
import posixpath
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from .pack import BeyondRaidError, BeyondRaidPack

import zlib

HFS_PLUS_SIG = b"H+"
HFSX_SIG = b"HX"
HFS_WRAPPER_SIG = b"BD"

CNID_ROOT_PARENT = 1
CNID_ROOT_FOLDER = 2
CNID_EXTENTS_FILE = 3
CNID_CATALOG_FILE = 4

BT_NODE_INDEX = 0x00
BT_NODE_HEADER = 0x01
BT_NODE_MAP = 0x02
BT_NODE_LEAF = 0xFF

CAT_FOLDER_REC = 0x0001
CAT_FILE_REC = 0x0002
CAT_FOLDER_THREAD = 0x0003
CAT_FILE_THREAD = 0x0004


class _MissingForkCoverageError(BeyondRaidError):
    """Internal error for missing logical fork coverage in B-Tree leaf reads."""


@dataclass(frozen=True)
class HfsExtent:
    start_block: int
    block_count: int


@dataclass(frozen=True)
class HfsPlusInode:
    ino: int  # HFS+ CNID
    parent_ino: int
    name: str
    is_dir: bool
    is_file: bool
    is_symlink: bool
    size: int
    mode: int
    inline_extents: tuple[HfsExtent, ...]
    mtime: int = 0


@dataclass(frozen=True)
class HfsPlusDirEntry:
    ino: int
    name: str
    is_dir: bool


def decompress_decmpfs_payload(xattr_blob: bytes, resource_fork: bytes = b"") -> bytes:
    """Decompress a macOS HFS+ `com.apple.decmpfs` compressed file payload (Type 3 inline & Type 4 resource fork).

    Header layout (`16 B` LE): `magic = b"fpmc"` (`0x636D7066`), `comp_type: u32`, `uncompressed_size: u64`.
    """
    if len(xattr_blob) < 16 or xattr_blob[:4] != b"fpmc":
        raise BeyondRaidError(f"Invalid macOS decmpfs header magic: {xattr_blob[:4]!r}")
    comp_type, uncomp_size = struct.unpack_from("<IQ", xattr_blob, 4)
    payload = xattr_blob[16:]
    if comp_type == 3:
        # Inline zlib stream OR literal raw bytes prefixed by 0xFF
        if not payload:
            return b""
        if payload[0] == 0xFF:
            return payload[1 : 1 + uncomp_size]
        return zlib.decompress(payload)[:uncomp_size]
    if comp_type == 4:
        # Resource-fork chunked 64 KiB zlib blocks (standard Apple CMPF block table)
        if len(resource_fork) < 16:
            raise BeyondRaidError("HFS+ decmpfs Type 4 requires resource_fork data")
        rsrc_data_off = struct.unpack_from(">I", resource_fork, 0)[0]
        if rsrc_data_off + 8 > len(resource_fork):
            raise BeyondRaidError("Truncated HFS+ decmpfs Type 4 resource fork header")
        # Resource fork entry starts with 4-byte length, followed by LE table: [blk_count:u32, (off:u32, len:u32)*]
        table_base = rsrc_data_off + 4
        blk_count = struct.unpack_from("<I", resource_fork, table_base)[0]
        out = bytearray()
        for i in range(blk_count):
            off_i, len_i = struct.unpack_from("<II", resource_fork, table_base + 4 + i * 8)
            chunk = resource_fork[table_base + off_i : table_base + off_i + len_i]
            if not chunk:
                continue
            if chunk[0] == 0xFF:
                out.extend(chunk[1:])
            else:
                out.extend(zlib.decompress(chunk))
        return bytes(out[:uncomp_size])
    raise BeyondRaidError(f"Unsupported macOS decmpfs compression type {comp_type}")


def _parse_fork_data(buf: bytes, off: int) -> tuple[int, int, tuple[HfsExtent, ...]]:
    """Parse an 80-byte HFSPlusForkData structure -> (logical_size, total_blocks, extents)."""
    logical_size, _clump, total_blocks = struct.unpack_from(">QII", buf, off)
    extents: list[HfsExtent] = []
    pos = off + 16
    for _ in range(8):
        sb, bc = struct.unpack_from(">II", buf, pos)
        pos += 8
        if bc > 0:
            extents.append(HfsExtent(start_block=sb, block_count=bc))
    return logical_size, total_blocks, tuple(extents)


class HfsPlusVolume:
    """Strictly read-only Apple HFS+ / HFSX filesystem reader over a BeyondRaidPack LUN."""

    fs_type = "HFS+"

    def __init__(
        self,
        pack: BeyondRaidPack,
        partition_offset_bytes: int,
        lun_index: int = 0,
    ) -> None:
        self.pack = pack
        self.part_off = partition_offset_bytes
        self.lun_index = lun_index

        hdr = self.pack.read_lun(self.part_off + 1024, 512, lun_index=self.lun_index)
        if len(hdr) < 512:
            raise BeyondRaidError("Partition too small to contain an HFS+ Volume Header")

        sig = hdr[0:2]
        # Unwrap legacy HFS wrapper (`BD`) if it embeds an HFS+ volume
        if sig == HFS_WRAPPER_SIG:
            al_blk_sz, _clump, al_blk_st = struct.unpack_from(">IIH", hdr, 20)
            embed_sig = hdr[124:126]
            embed_start_blk, _embed_cnt = struct.unpack_from(">HH", hdr, 126)
            if embed_sig in (HFS_PLUS_SIG, HFSX_SIG) and al_blk_sz > 0:
                self.part_off += al_blk_st * 512 + embed_start_blk * al_blk_sz
                hdr = self.pack.read_lun(self.part_off + 1024, 512, lun_index=self.lun_index)
                sig = hdr[0:2]

        if sig not in (HFS_PLUS_SIG, HFSX_SIG):
            raise BeyondRaidError(f"Not an HFS+/HFSX volume (signature={sig!r} at +1024)")

        self.is_hfsx = sig == HFSX_SIG
        self.fs_type = "HFSX" if self.is_hfsx else "HFS+"
        self.version, self.attributes = struct.unpack_from(">HI", hdr, 2)
        self.file_count, self.folder_count, self.block_size, self.total_blocks = struct.unpack_from(
            ">IIII", hdr, 32
        )
        if self.block_size == 0 or (self.block_size & (self.block_size - 1)) != 0:
            raise BeyondRaidError(f"Invalid HFS+ block size: {self.block_size}")

        # FinderInfo words 6 and 7 hold the optional 64-bit volume ID.
        volume_id = struct.unpack_from(">Q", hdr, 104)[0]
        self.volume_uuid = f"{volume_id:016X}" if volume_id else None
        self.warnings: list[str] = []
        self.extents_size, self.extents_blocks, self.extents_fork = _parse_fork_data(hdr, 192)
        self.catalog_size, self.catalog_blocks, self.catalog_fork = _parse_fork_data(hdr, 272)

        # The Catalog itself may need extents from the Extents Overflow tree.
        self._ext_hdr = (
            self._parse_btree_header(self.extents_fork, self.extents_size)
            if self.extents_size > 0 and self.extents_fork
            else None
        )
        self.catalog_fork = self._expand_fork(CNID_CATALOG_FILE, self.catalog_fork, self.catalog_size)
        self._cat_hdr = self._parse_btree_header(self.catalog_fork, self.catalog_size)
        # HFSX keyCompareType: 0xCF = case-folding (insensitive), 0xBC = binary (case-sensitive)
        self.case_sensitive = self.is_hfsx and (self._cat_hdr["key_compare_type"] == 0xBC)

        # Lazily cached catalog lookup tables populated from Catalog B-Tree leaf nodes
        self._inodes_by_id: dict[int, HfsPlusInode] = {}
        self._children_by_parent: dict[int, list[HfsPlusDirEntry]] = {}
        self._catalog_loaded = False
        self.volume_label = ""
        self._load_catalog()

    # ------------------------------------------------------------------
    # Fork / B-Tree Low-Level Readers
    # ------------------------------------------------------------------

    def _read_fork_slice(
        self, extents: tuple[HfsExtent, ...], logical_size: int, offset: int, length: int
    ) -> bytes:
        if offset + length > logical_size:
            raise BeyondRaidError("HFS+ B-Tree node exceeds fork size")
        out = bytearray()
        cur_off = 0
        for ext in extents:
            ext_bytes = ext.block_count * self.block_size
            ext_end = cur_off + ext_bytes
            if ext_end <= offset:
                cur_off = ext_end
                continue
            if cur_off >= offset + length:
                break
            rel_start = max(0, offset - cur_off)
            take = min(ext_bytes - rel_start, length - len(out))
            if ext.start_block + ext.block_count > self.total_blocks:
                raise BeyondRaidError(
                    f"HFS+ B-Tree extent ({ext.start_block}+{ext.block_count}) exceeds volume bounds ({self.total_blocks})"
                )
            phys_off = self.part_off + ext.start_block * self.block_size + rel_start
            out.extend(self.pack.read_lun(phys_off, take, lun_index=self.lun_index))
            cur_off = ext_end
            if len(out) == length:
                break
        if len(out) != length:
            raise _MissingForkCoverageError("Truncated HFS+ B-Tree node or missing extent")
        return bytes(out)

    def _parse_btree_header(self, extents: tuple[HfsExtent, ...], logical_size: int) -> dict[str, int]:
        head = self._read_fork_slice(extents, logical_size, 0, 512)
        _flink, _blink, kind, _height, _num_rec, _res = struct.unpack_from(">IIBBHH", head, 0)
        if kind != BT_NODE_HEADER:
            raise BeyondRaidError(f"Expected HFS+ B-Tree header node (kind=1), got {kind}")
        # BTHeaderRec starts at byte 14
        (
            tree_depth,
            root_node,
            leaf_records,
            first_leaf,
            last_leaf,
            node_size,
            max_key_len,
            total_nodes,
        ) = struct.unpack_from(">HIIIIHHI", head, 14)
        key_compare_type = head[14 + 37]
        if node_size < 512 or (node_size & (node_size - 1)) != 0:
            raise BeyondRaidError(f"Invalid HFS+ B-Tree node size: {node_size}")
        if not total_nodes or total_nodes * node_size > logical_size:
            raise BeyondRaidError("Invalid HFS+ B-Tree node count for fork size")
        if first_leaf >= total_nodes or last_leaf >= total_nodes:
            raise BeyondRaidError("Invalid HFS+ B-Tree leaf node bounds")
        if first_leaf == 0:
            if leaf_records != 0 or last_leaf != 0 or root_node != 0:
                raise BeyondRaidError("Inconsistent empty HFS+ B-Tree header")
        elif last_leaf == 0:
            raise BeyondRaidError("Invalid HFS+ B-Tree last_leaf=0 for non-empty tree")
        return {
            "tree_depth": tree_depth,
            "root_node": root_node,
            "leaf_records": leaf_records,
            "first_leaf": first_leaf,
            "last_leaf": last_leaf,
            "node_size": node_size,
            "max_key_len": max_key_len,
            "total_nodes": total_nodes,
            "key_compare_type": key_compare_type,
        }

    def _iter_btree_leaf_records(
        self, extents: tuple[HfsExtent, ...], logical_size: int, hdr: dict[str, int]
    ) -> Iterator[bytes]:
        node_size = hdr["node_size"]
        cur = hdr["first_leaf"]
        last_leaf = hdr["last_leaf"]
        last_seen = 0
        visited: set[int] = set()
        while cur:
            if cur >= hdr["total_nodes"] or cur in visited:
                self.warnings.append(f"HFS+ B-Tree leaf walk stopped at invalid/cyclic node {cur}")
                break
            visited.add(cur)
            try:
                node = self._read_fork_slice(extents, logical_size, cur * node_size, node_size)
            except _MissingForkCoverageError as exc:
                self.warnings.append(f"HFS+ B-Tree leaf walk stopped at unreadable node {cur}: {exc}")
                break
            flink, _blink, kind, _height, num_rec, _res = struct.unpack_from(">IIBBHH", node, 0)
            if kind != BT_NODE_LEAF:
                self.warnings.append(f"Expected HFS+ B-Tree leaf at node {cur}, got kind {kind}")
                break
            # The reverse offset table includes a final free-space offset.
            table_start = node_size - 2 * (num_rec + 1)
            if table_start < 14:
                self.warnings.append(f"Invalid HFS+ B-Tree record count ({num_rec}) at node {cur}")
                break
            last_seen = cur
            start = struct.unpack_from(">H", node, node_size - 2)[0]
            for i in range(num_rec):
                end = struct.unpack_from(">H", node, node_size - 2 * (i + 2))[0]
                if not 14 <= start < end <= table_start:
                    self.warnings.append(f"Invalid HFS+ B-Tree record bounds at node {cur} record {i}")
                    break
                yield node[start:end]
                start = end
            if last_leaf != 0 and cur == last_leaf:
                if flink != 0:
                    self.warnings.append(
                        f"HFS+ B-Tree last_leaf {cur} has non-zero flink {flink}; stopping at last_leaf"
                    )
                break
            cur = flink
        if last_leaf != 0 and last_seen != last_leaf:
            self.warnings.append(
                f"HFS+ B-Tree leaf chain ended at node {last_seen} before header last_leaf {last_leaf}; tree may be incomplete"
            )

    def _load_catalog(self) -> None:
        if self._catalog_loaded:
            return
        self._catalog_loaded = True
        for rec in self._iter_btree_leaf_records(self.catalog_fork, self.catalog_size, self._cat_hdr):
            if len(rec) < 8:
                self.warnings.append("Skipped truncated HFS+ Catalog key")
                continue
            key_len, parent_id, name_chars = struct.unpack_from(">HIH", rec, 0)
            data_off = 2 + key_len
            if key_len != 6 + name_chars * 2 or data_off + 2 > len(rec):
                self.warnings.append("Skipped invalid HFS+ Catalog key length")
                continue
            name = rec[8:data_off].decode("utf-16-be", errors="replace").replace(":", "/")
            rec_type = struct.unpack_from(">H", rec, data_off)[0]

            if rec_type in (CAT_FOLDER_THREAD, CAT_FILE_THREAD):
                if data_off + 10 > len(rec):
                    self.warnings.append("Skipped truncated HFS+ Catalog thread")
                    continue
                t_chars = struct.unpack_from(">H", rec, data_off + 8)[0]
                end = data_off + 10 + t_chars * 2
                if end > len(rec):
                    self.warnings.append("Skipped truncated HFS+ Catalog thread name")
                    continue
                if rec_type == CAT_FOLDER_THREAD and parent_id == CNID_ROOT_FOLDER:
                    self.volume_label = rec[data_off + 10 : end].decode("utf-16-be", errors="replace")
            elif rec_type == CAT_FOLDER_REC:
                if data_off + 88 > len(rec):
                    self.warnings.append("Skipped truncated HFS+ Catalog folder record")
                    continue
                folder_id = struct.unpack_from(">I", rec, data_off + 8)[0]
                file_mode = struct.unpack_from(">H", rec, data_off + 42)[0]
                inode = HfsPlusInode(
                    ino=folder_id,
                    parent_ino=parent_id,
                    name=name,
                    is_dir=True,
                    is_file=False,
                    is_symlink=False,
                    size=0,
                    mode=file_mode or 0o040755,
                    inline_extents=(),
                )
                self._inodes_by_id[folder_id] = inode
                if folder_id != CNID_ROOT_FOLDER and name:
                    self._children_by_parent.setdefault(parent_id, []).append(
                        HfsPlusDirEntry(ino=folder_id, name=name, is_dir=True)
                    )
            elif rec_type == CAT_FILE_REC:
                if data_off + 248 > len(rec):
                    self.warnings.append("Skipped truncated HFS+ Catalog file record")
                    continue
                file_id = struct.unpack_from(">I", rec, data_off + 8)[0]
                raw_mtime = struct.unpack_from(">I", rec, data_off + 16)[0]
                unix_mtime = max(0, raw_mtime - 2082844800) if raw_mtime else 0
                file_mode = struct.unpack_from(">H", rec, data_off + 42)[0]
                is_symlink = (file_mode & 0xF000) == 0xA000
                data_size, _total_blks, inline_exts = _parse_fork_data(rec, data_off + 88)
                inode = HfsPlusInode(
                    ino=file_id,
                    parent_ino=parent_id,
                    name=name,
                    is_dir=False,
                    is_file=not is_symlink,
                    is_symlink=is_symlink,
                    size=data_size,
                    mode=file_mode or 0o100644,
                    inline_extents=inline_exts,
                    mtime=unix_mtime,
                )
                self._inodes_by_id[file_id] = inode
                if name:
                    self._children_by_parent.setdefault(parent_id, []).append(
                        HfsPlusDirEntry(ino=file_id, name=name, is_dir=False)
                    )

        # Ensure root inode always exists even on minimal volumes
        if CNID_ROOT_FOLDER not in self._inodes_by_id:
            self._inodes_by_id[CNID_ROOT_FOLDER] = HfsPlusInode(
                ino=CNID_ROOT_FOLDER,
                parent_ino=CNID_ROOT_PARENT,
                name="",
                is_dir=True,
                is_file=False,
                is_symlink=False,
                size=0,
                mode=0o040755,
                inline_extents=(),
            )

    def _get_overflow_extents(self, file_id: int) -> list[tuple[int, tuple[HfsExtent, ...]]]:
        """Look up any Extents Overflow B-Tree records for `file_id` (data fork = 0x00)."""
        if self._ext_hdr is None:
            return []
        found: list[tuple[int, tuple[HfsExtent, ...]]] = []
        for rec in self._iter_btree_leaf_records(self.extents_fork, self.extents_size, self._ext_hdr):
            if len(rec) < 12 + 64:
                self.warnings.append("Skipped truncated HFS+ Extents Overflow record")
                continue
            key_len, fork_type, _pad, rec_fid, start_blk = struct.unpack_from(">HBBII", rec, 0)
            if key_len != 10:
                self.warnings.append("Skipped invalid HFS+ Extents Overflow key length")
                continue
            if fork_type != 0x00 or rec_fid != file_id:
                continue
            data_off = 2 + key_len
            exts: list[HfsExtent] = []
            for i in range(8):
                sb, bc = struct.unpack_from(">II", rec, data_off + i * 8)
                if bc > 0:
                    if sb + bc > self.total_blocks:
                        raise BeyondRaidError(
                            f"HFS+ overflow extent ({sb}+{bc}) for CNID {file_id} exceeds volume bounds ({self.total_blocks})"
                        )
                    exts.append(HfsExtent(start_block=sb, block_count=bc))
            found.append((start_blk, tuple(exts)))
        found.sort(key=lambda x: x[0])
        return found

    def _expand_fork(
        self, file_id: int, inline: tuple[HfsExtent, ...], logical_size: int
    ) -> tuple[HfsExtent, ...]:
        for ext in inline:
            if ext.start_block + ext.block_count > self.total_blocks:
                raise BeyondRaidError(
                    f"HFS+ extent ({ext.start_block}+{ext.block_count}) for CNID {file_id} exceeds volume bounds ({self.total_blocks})"
                )
        covered = sum(e.block_count for e in inline)
        if covered * self.block_size >= logical_size:
            return inline
        extents = list(inline)
        for start, overflow in self._get_overflow_extents(file_id):
            if start != covered:
                if file_id == CNID_CATALOG_FILE:
                    self.warnings.append(f"Non-contiguous HFS+ Catalog overflow key at block {start} (expected {covered})")
                    break
                raise BeyondRaidError(f"Non-contiguous HFS+ overflow keys for CNID {file_id}")
            extents.extend(overflow)
            covered += sum(e.block_count for e in overflow)
            if covered * self.block_size >= logical_size:
                break
        if covered * self.block_size < logical_size:
            if file_id == CNID_CATALOG_FILE:
                self.warnings.append(
                    f"HFS+ Catalog extent coverage incomplete ({covered * self.block_size} B < {logical_size} B); catalog may be partial"
                )
            else:
                raise BeyondRaidError(
                    f"Incomplete HFS+ extent coverage for CNID {file_id} ({covered * self.block_size} B < {logical_size} B)"
                )
        return tuple(extents)

    # ------------------------------------------------------------------
    # Public Volume API (Matches Ext4Volume & NtfsVolume)
    # ------------------------------------------------------------------

    def read_inode(self, ino_num: int) -> HfsPlusInode:
        inode = self._inodes_by_id.get(ino_num)
        if inode is None:
            raise BeyondRaidError(f"HFS+ CNID {ino_num} not found in catalog")
        return inode

    def read_dir(self, ino_num: int) -> list[HfsPlusDirEntry]:
        inode = self.read_inode(ino_num)
        if not inode.is_dir:
            raise BeyondRaidError(f"HFS+ CNID {ino_num} is not a directory")
        return list(self._children_by_parent.get(ino_num, []))

    def resolve_path(self, path: str) -> HfsPlusInode:
        norm = posixpath.normpath("/" + path.strip().replace("\\", "/").lstrip("/"))
        cur_ino = CNID_ROOT_FOLDER
        if norm == "/":
            return self.read_inode(cur_ino)
        for part in [p for p in norm.split("/") if p]:
            entries = self.read_dir(cur_ino)
            match = next((e for e in entries if e.name == part), None)
            if match is None and not self.case_sensitive:
                pl = part.lower()
                match = next((e for e in entries if e.name.lower() == pl), None)
            if match is None:
                raise FileNotFoundError(f"Path not found in HFS+ volume: {path!r} (missing {part!r})")
            cur_ino = match.ino
        return self.read_inode(cur_ino)

    def iter_file_chunks(
        self,
        inode: HfsPlusInode,
        chunk_size: int = 1024 * 1024,
        *,
        _extents: tuple[HfsExtent, ...] | None = None,
    ) -> Iterator[bytes]:
        if inode.size == 0:
            return
        extents = _extents if _extents is not None else self._expand_fork(inode.ino, inode.inline_extents, inode.size)
        remaining = inode.size
        for ext in extents:
            if remaining <= 0:
                break
            ext_bytes = min(ext.block_count * self.block_size, remaining)
            phys_off = self.part_off + ext.start_block * self.block_size
            pos = 0
            while pos < ext_bytes:
                take = min(chunk_size, ext_bytes - pos)
                yield self.pack.read_lun(phys_off + pos, take, lun_index=self.lun_index)
                pos += take
                remaining -= take
        if remaining > 0:
            # Sparse tail padded with zeros
            while remaining > 0:
                take = min(chunk_size, remaining)
                yield b"\x00" * take
                remaining -= take

    def read_file_bytes(self, inode: HfsPlusInode) -> bytes:
        return b"".join(self.iter_file_chunks(inode))

    def read_file_range(self, inode: HfsPlusInode, start: int, length: int) -> bytes:
        """Read `[start, start + length)` directly via extent seeking (zero wasted reads before `start`)."""
        if length <= 0 or start >= inode.size:
            return b""
        if start < 0:
            raise ValueError("start must be non-negative")
        want = min(length, inode.size - start)
        end = start + want
        extents = self._expand_fork(inode.ino, inode.inline_extents, inode.size)
        out = bytearray(want)
        pos = 0
        for ext in extents:
            ext_bytes = ext.block_count * self.block_size
            ext_end = pos + ext_bytes
            if ext_end <= start:
                pos = ext_end
                continue
            if pos >= end:
                break
            ov_start = max(start, pos)
            ov_end = min(end, ext_end)
            phys_off = self.part_off + ext.start_block * self.block_size + (ov_start - pos)
            data = self.pack.read_lun(phys_off, ov_end - ov_start, lun_index=self.lun_index)
            out[ov_start - start : ov_start - start + len(data)] = data
            pos = ext_end
        return bytes(out)

    def walk(self, path: str = "/") -> Iterator[tuple[str, HfsPlusInode]]:
        norm = posixpath.normpath("/" + path.strip().replace("\\", "/").lstrip("/"))
        root = self.resolve_path(norm)
        yield (norm, root)
        if not root.is_dir:
            return
        stack: list[tuple[str, int]] = [(norm, root.ino)]
        while stack:
            prefix, dir_ino = stack.pop()
            children = sorted(self.read_dir(dir_ino), key=lambda e: e.name)
            sub_dirs: list[tuple[str, int]] = []
            for ent in children:
                child_path = posixpath.join(prefix, ent.name)
                child_inode = self.read_inode(ent.ino)
                yield (child_path, child_inode)
                if child_inode.is_dir:
                    sub_dirs.append((child_path, ent.ino))
            for sd in reversed(sub_dirs):
                stack.append(sd)

    def sha256_file(
        self,
        inode: HfsPlusInode,
        progress_cb: Callable[[int, int], None] | None = None,
    ) -> str:
        h = hashlib.sha256()
        done = 0
        for chunk in self.iter_file_chunks(inode):
            h.update(chunk)
            done += len(chunk)
            if progress_cb is not None:
                progress_cb(done, inode.size)
        return h.hexdigest()

    def extract_path(
        self,
        remote_path: str,
        dest_root: Path,
        *,
        progress_cb: Callable[[str, int, int], None] | None = None,
    ) -> tuple[int, int]:
        norm = posixpath.normpath("/" + remote_path.strip().replace("\\", "/").lstrip("/"))
        target = self.resolve_path(norm)
        files_written = 0
        bytes_written = 0

        if target.is_file:
            extents = self._expand_fork(target.ino, target.inline_extents, target.size) if target.size > 0 else ()
            dest_root.mkdir(parents=True, exist_ok=True)
            out_file = dest_root / posixpath.basename(norm)
            with out_file.open("wb") as f:
                written = 0
                for chunk in self.iter_file_chunks(target, _extents=extents):
                    f.write(chunk)
                    written += len(chunk)
                    if progress_cb is not None:
                        progress_cb(norm, written, target.size)
            return (1, target.size)

        if not target.is_dir:
            raise BeyondRaidError(f"Unsupported HFS+ file type for extraction: {remote_path!r}")

        base_prefix = norm.rstrip("/")
        for cur_path, inode in self.walk(norm):
            rel = cur_path[len(base_prefix) :].lstrip("/")
            out_path = dest_root / Path(*rel.split("/")) if rel else dest_root
            if inode.is_dir:
                out_path.mkdir(parents=True, exist_ok=True)
            elif inode.is_file:
                extents = self._expand_fork(inode.ino, inode.inline_extents, inode.size) if inode.size > 0 else ()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                with out_path.open("wb") as f:
                    written = 0
                    for chunk in self.iter_file_chunks(inode, _extents=extents):
                        f.write(chunk)
                        written += len(chunk)
                        if progress_cb is not None:
                            progress_cb(cur_path, written, inode.size)
                files_written += 1
                bytes_written += inode.size
        return (files_written, bytes_written)
