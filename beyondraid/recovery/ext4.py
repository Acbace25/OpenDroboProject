"""Zero-dependency read-only GPT + ext4 volume reader layered over a BeyondRaidPack."""

from __future__ import annotations

import hashlib
import posixpath
import stat
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator
from uuid import UUID

from .crc import crc32_ieee
from .models import SECTOR_BYTES
from .pack import BeyondRaidError, BeyondRaidPack

GPT_SIGNATURE = b"EFI PART"
EXT4_SUPER_MAGIC = 0xEF53
EXT4_EXTENT_MAGIC = 0xF30A
EXT4_EXTENTS_FL = 0x00080000


@dataclass(frozen=True)
class GptPartition:
    """Single GPT partition entry."""

    index: int
    type_guid: UUID
    unique_guid: UUID
    first_lba: int
    last_lba: int
    attributes: int
    name: str

    @property
    def start_byte(self) -> int:
        return self.first_lba * SECTOR_BYTES

    @property
    def size_bytes(self) -> int:
        return (self.last_lba - self.first_lba + 1) * SECTOR_BYTES


def parse_gpt(pack: BeyondRaidPack, lun_index: int = 0) -> list[GptPartition]:
    """Read and validate the GPT partition table on a BeyondRAID LUN."""
    hdr = pack.read_lun(SECTOR_BYTES, SECTOR_BYTES, lun_index=lun_index)
    if hdr[0:8] != GPT_SIGNATURE:
        raise BeyondRaidError(f"No GPT header at LBA 1 (got {hdr[0:8]!r})")

    hdr_size, hdr_crc = struct.unpack_from("<II", hdr, 12)
    buf = bytearray(hdr[:hdr_size])
    buf[16:20] = b"\x00\x00\x00\x00"
    if crc32_ieee(buf) != hdr_crc:
        raise BeyondRaidError("GPT header CRC-32 mismatch")

    part_lba, num_parts, part_entry_size = struct.unpack_from("<QII", hdr, 72)
    raw_parts = pack.read_lun(
        part_lba * SECTOR_BYTES, num_parts * part_entry_size, lun_index=lun_index
    )

    parts: list[GptPartition] = []
    for i in range(num_parts):
        off = i * part_entry_size
        t_raw = raw_parts[off : off + 16]
        if not any(t_raw):
            continue
        u_raw = raw_parts[off + 16 : off + 32]
        first_lba, last_lba, attrs = struct.unpack_from("<QQQ", raw_parts, off + 32)
        name_raw = raw_parts[off + 56 : off + part_entry_size]
        name = name_raw.decode("utf-16-le", errors="replace").split("\x00", 1)[0]
        parts.append(
            GptPartition(
                index=len(parts),
                type_guid=UUID(bytes_le=t_raw),
                unique_guid=UUID(bytes_le=u_raw),
                first_lba=first_lba,
                last_lba=last_lba,
                attributes=attrs,
                name=name,
            )
        )
    return parts


@dataclass(frozen=True)
class Ext4Inode:
    """Decoded ext4 inode metadata."""

    ino: int
    mode: int
    uid: int
    gid: int
    size: int
    flags: int
    mtime: int
    block_raw: bytes  # 60-byte i_block field (extent tree root or direct/indirect pointers)

    @property
    def is_dir(self) -> bool:
        return stat.S_ISDIR(self.mode)

    @property
    def is_file(self) -> bool:
        return stat.S_ISREG(self.mode)

    @property
    def is_symlink(self) -> bool:
        return stat.S_ISLNK(self.mode)

    @property
    def uses_extents(self) -> bool:
        return bool(self.flags & EXT4_EXTENTS_FL)


@dataclass(frozen=True)
class Ext4DirEntry:
    """Single directory entry inside an ext4 directory."""

    ino: int
    file_type: int
    name: str


class Ext4Volume:
    """Read-only ext4 filesystem browser & extractor backed by a BeyondRaidPack."""

    def __init__(
        self,
        pack: BeyondRaidPack,
        partition_start_byte: int,
        *,
        lun_index: int = 0,
    ) -> None:
        self.pack = pack
        self.lun_index = lun_index
        self.part_start = partition_start_byte

        sb = self._read_part(1024, 1024)
        magic, = struct.unpack_from("<H", sb, 0x38)
        if magic != EXT4_SUPER_MAGIC:
            raise BeyondRaidError(
                f"Not an ext4/ext3/ext2 partition at offset 0x{partition_start_byte:x} "
                f"(magic=0x{magic:04x})"
            )

        log_block_size, = struct.unpack_from("<I", sb, 0x18)
        self.block_size = 1024 << log_block_size
        self.blocks_per_group, = struct.unpack_from("<I", sb, 0x20)
        self.inodes_per_group, = struct.unpack_from("<I", sb, 0x28)
        self.inodes_count, self.blocks_count_lo = struct.unpack_from("<II", sb, 0x00)
        self.blocks_count_hi, = struct.unpack_from("<I", sb, 0x150)
        self.blocks_count = (self.blocks_count_hi << 32) | self.blocks_count_lo
        self.inode_size, = struct.unpack_from("<H", sb, 0x58)
        if self.inode_size == 0:
            self.inode_size = 128
        self.feature_incompat, = struct.unpack_from("<I", sb, 0x60)
        self.desc_size = struct.unpack_from("<H", sb, 0xFE)[0] if (self.feature_incompat & 0x80) else 32
        if self.desc_size < 32:
            self.desc_size = 32
        self.volume_uuid = UUID(bytes=sb[0x68:0x78])
        self.volume_label = sb[0x78:0x88].split(b"\x00", 1)[0].decode("utf-8", errors="replace")

        self._gdt_block_start = 2 if self.block_size == 1024 else 1
        self._bg_inode_tables: dict[int, int] = {}

    def _read_part(self, offset: int, length: int) -> bytes:
        return self.pack.read_lun(self.part_start + offset, length, lun_index=self.lun_index)

    def read_block(self, block_num: int, count: int = 1) -> bytes:
        return self._read_part(block_num * self.block_size, count * self.block_size)

    def _get_inode_table_block(self, group: int) -> int:
        cached = self._bg_inode_tables.get(group)
        if cached is not None:
            return cached
        descs_per_blk = self.block_size // self.desc_size
        gdt_blk = self._gdt_block_start + (group // descs_per_blk)
        off = (group % descs_per_blk) * self.desc_size
        raw = self.read_block(gdt_blk)
        lo, = struct.unpack_from("<I", raw, off + 8)
        hi = struct.unpack_from("<I", raw, off + 40)[0] if self.desc_size >= 64 else 0
        itbl = (hi << 32) | lo
        self._bg_inode_tables[group] = itbl
        return itbl

    def read_inode(self, ino_num: int) -> Ext4Inode:
        if ino_num < 1 or ino_num > self.inodes_count:
            raise BeyondRaidError(f"Inode number out of range: {ino_num}")
        group = (ino_num - 1) // self.inodes_per_group
        idx = (ino_num - 1) % self.inodes_per_group
        itbl = self._get_inode_table_block(group)
        byte_off = idx * self.inode_size
        blk = self.read_block(itbl + byte_off // self.block_size)
        raw = blk[byte_off % self.block_size : byte_off % self.block_size + self.inode_size]

        mode, uid_lo, size_lo = struct.unpack_from("<HHI", raw, 0x00)
        mtime, = struct.unpack_from("<I", raw, 0x10)
        gid_lo, = struct.unpack_from("<H", raw, 0x18)
        flags, = struct.unpack_from("<I", raw, 0x20)
        block_raw = raw[0x28:0x64]
        size_hi, = struct.unpack_from("<I", raw, 0x6C)
        uid_hi, gid_hi = struct.unpack_from("<HH", raw, 0x78)
        size = ((size_hi << 32) | size_lo) if stat.S_ISREG(mode) else size_lo

        return Ext4Inode(
            ino=ino_num,
            mode=mode,
            uid=(uid_hi << 16) | uid_lo,
            gid=(gid_hi << 16) | gid_lo,
            size=size,
            flags=flags,
            mtime=mtime,
            block_raw=block_raw,
        )

    def _iter_extents(self, inode: Ext4Inode) -> list[tuple[int, int, int, bool]]:
        """Return sorted list of `(logical_blk, block_count, phys_blk, is_uninitialized)`."""
        if not inode.uses_extents:
            # Support classic direct + single-indirect ext2/3 block lists
            ptrs = struct.unpack_from("<15I", inode.block_raw, 0)
            out: list[tuple[int, int, int, bool]] = []
            for idx, blk in enumerate(ptrs[:12]):
                if blk:
                    out.append((idx, 1, blk, False))
            if ptrs[12]:
                ind = self.read_block(ptrs[12])
                for j, blk in enumerate(struct.unpack(f"<{self.block_size // 4}I", ind)):
                    if blk:
                        out.append((12 + j, 1, blk, False))
            return out

        def walk(node: bytes) -> list[tuple[int, int, int, bool]]:
            magic, entries, _max, depth = struct.unpack_from("<HHHH", node, 0)
            if magic != EXT4_EXTENT_MAGIC:
                raise BeyondRaidError(f"Invalid ext4 extent magic: 0x{magic:04x}")
            res: list[tuple[int, int, int, bool]] = []
            if depth == 0:
                for e in range(entries):
                    ee_blk, ee_len, ee_hi, ee_lo = struct.unpack_from("<IHHI", node, 12 + e * 12)
                    uninit = ee_len > 32768
                    real_len = ee_len - 32768 if uninit else ee_len
                    res.append((ee_blk, real_len, (ee_hi << 32) | ee_lo, uninit))
            else:
                for e in range(entries):
                    _ei_blk, leaf_lo, leaf_hi = struct.unpack_from("<IIH", node, 12 + e * 12)
                    child = self.read_block((leaf_hi << 32) | leaf_lo)
                    res.extend(walk(child))
            return res

        return sorted(walk(inode.block_raw), key=lambda x: x[0])

    def iter_file_chunks(
        self, inode: Ext4Inode, chunk_blocks: int = 256
    ) -> Iterator[bytes]:
        """Stream file contents in chunks (default 1 MiB for 4 KiB blocks), preserving sparse holes."""
        if inode.size == 0:
            return
        if inode.is_symlink and inode.size <= 60 and not inode.uses_extents:
            yield inode.block_raw[: inode.size]
            return

        remaining = inode.size
        cur_lblk = 0
        for lblk, length, pblk, uninit in self._iter_extents(inode):
            if remaining <= 0:
                break
            # Sparse hole before this extent
            if lblk > cur_lblk:
                hole_bytes = min(remaining, (lblk - cur_lblk) * self.block_size)
                while hole_bytes > 0:
                    zlen = min(hole_bytes, chunk_blocks * self.block_size)
                    yield b"\x00" * zlen
                    hole_bytes -= zlen
                    remaining -= zlen
                cur_lblk = lblk

            if remaining <= 0:
                break

            done = 0
            while done < length and remaining > 0:
                take_blks = min(length - done, chunk_blocks)
                want_bytes = min(remaining, take_blks * self.block_size)
                if uninit:
                    yield b"\x00" * want_bytes
                else:
                    data = self.read_block(pblk + done, take_blks)
                    yield data[:want_bytes]
                done += take_blks
                remaining -= want_bytes
            cur_lblk = lblk + length

        # Trailing sparse hole up to inode.size
        while remaining > 0:
            zlen = min(remaining, chunk_blocks * self.block_size)
            yield b"\x00" * zlen
            remaining -= zlen

    def read_file(self, inode: Ext4Inode) -> bytes:
        return b"".join(self.iter_file_chunks(inode))

    def read_file_range(self, inode: Ext4Inode, start: int, length: int) -> bytes:
        """Read `[start, start + length)` directly via extent seeking (zero wasted reads before `start`)."""
        if length <= 0 or start >= inode.size:
            return b""
        if start < 0:
            raise ValueError("start must be non-negative")
        want = min(length, inode.size - start)
        end = start + want
        if inode.is_symlink and inode.size <= 60 and not inode.uses_extents:
            return inode.block_raw[start:end]

        bs = self.block_size
        out = bytearray(want)
        for lblk, ext_len, pblk, uninit in self._iter_extents(inode):
            ext_start = lblk * bs
            ext_end = (lblk + ext_len) * bs
            if ext_end <= start:
                continue
            if ext_start >= end:
                break
            if uninit:
                continue
            ov_start = max(start, ext_start)
            ov_end = min(end, ext_end)
            first_rel_blk = (ov_start - ext_start) // bs
            last_rel_blk = (ov_end - ext_start - 1) // bs
            blk_cnt = last_rel_blk - first_rel_blk + 1
            raw = self.read_block(pblk + first_rel_blk, blk_cnt)
            in_off = (ov_start - ext_start) - first_rel_blk * bs
            span = ov_end - ov_start
            out[ov_start - start : ov_end - start] = raw[in_off : in_off + span]
        return bytes(out)

    def read_dir(self, ino_num: int) -> list[Ext4DirEntry]:
        inode = self.read_inode(ino_num)
        if not inode.is_dir:
            raise BeyondRaidError(f"Inode {ino_num} is not a directory")
        entries: list[Ext4DirEntry] = []
        for _lblk, length, pblk, uninit in self._iter_extents(inode):
            if uninit:
                continue
            raw = self.read_block(pblk, length)
            for blk_off in range(0, len(raw), self.block_size):
                pos = blk_off
                end = blk_off + self.block_size
                while pos + 8 <= end:
                    d_ino, d_rec, d_nlen, d_ft = struct.unpack_from("<IHBB", raw, pos)
                    if d_rec < 8:
                        break
                    if d_ino != 0 and pos + 8 + d_nlen <= end:
                        name = raw[pos + 8 : pos + 8 + d_nlen].decode("utf-8", errors="replace")
                        if name not in (".", ".."):
                            entries.append(Ext4DirEntry(ino=d_ino, file_type=d_ft, name=name))
                    pos += d_rec
        return entries

    def resolve_path(self, path: str) -> Ext4Inode:
        norm = posixpath.normpath("/" + path.strip().lstrip("/"))
        cur_ino = 2  # ext4 root directory inode
        if norm == "/":
            return self.read_inode(cur_ino)
        for part in [p for p in norm.split("/") if p]:
            entries = self.read_dir(cur_ino)
            match = next((e for e in entries if e.name == part), None)
            if match is None:
                raise FileNotFoundError(f"Path not found in ext4 volume: {path!r} (missing {part!r})")
            cur_ino = match.ino
        return self.read_inode(cur_ino)

    def walk(self, path: str = "/") -> Iterator[tuple[str, Ext4Inode]]:
        """Depth-first walk yielding `(posix_path, Ext4Inode)`."""
        norm = posixpath.normpath("/" + path.strip().lstrip("/"))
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
        inode: Ext4Inode,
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
        """Extract a single file or entire directory tree into `dest_root`.

        Returns `(files_extracted, total_bytes_written)`.
        """
        norm = posixpath.normpath("/" + remote_path.strip().lstrip("/"))
        target = self.resolve_path(norm)
        files_written = 0
        bytes_written = 0

        if target.is_file:
            dest_root.mkdir(parents=True, exist_ok=True)
            out_file = dest_root / posixpath.basename(norm)
            with out_file.open("wb") as f:
                written = 0
                for chunk in self.iter_file_chunks(target):
                    f.write(chunk)
                    written += len(chunk)
                    if progress_cb is not None:
                        progress_cb(norm, written, target.size)
            return (1, target.size)

        if not target.is_dir:
            raise BeyondRaidError(f"Unsupported file type for extraction: {remote_path!r}")

        base_prefix = norm.rstrip("/")
        for cur_path, inode in self.walk(norm):
            rel = cur_path[len(base_prefix) :].lstrip("/")
            out_path = dest_root / Path(*rel.split("/")) if rel else dest_root
            if inode.is_dir:
                out_path.mkdir(parents=True, exist_ok=True)
            elif inode.is_file:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                with out_path.open("wb") as f:
                    written = 0
                    for chunk in self.iter_file_chunks(inode):
                        f.write(chunk)
                        written += len(chunk)
                        if progress_cb is not None:
                            progress_cb(cur_path, written, inode.size)
                files_written += 1
                bytes_written += inode.size
        return (files_written, bytes_written)
