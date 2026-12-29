"""Zero-dependency read-only Microsoft exFAT volume reader over BeyondRaidPack.

Designed for cross-platform Windows/macOS exFAT-formatted Drobo DAS packs (5D, 5D3, 5C,
8D, Mini, Gen3, Drobo S) — supporting both FAT-chained fragmented files AND contiguous
`NoFatChain` (`GeneralSecondaryFlags & 0x02`) allocations, UTF-16LE filenames up to 255
characters, volume label extraction (`0x83`), and streaming multi-gigabyte reads.
"""

from __future__ import annotations

import hashlib
import posixpath
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

from .pack import BeyondRaidError, BeyondRaidPack

EXFAT_OEM_ID = b"EXFAT   "

ENTRY_EOD = 0x00
ENTRY_VOL_LABEL = 0x83
ENTRY_FILE = 0x85
ENTRY_STREAM_EXT = 0xC0
ENTRY_FILE_NAME = 0xC1

ATTR_DIRECTORY = 0x0010
FLAG_NO_FAT_CHAIN = 0x02


@dataclass(frozen=True)
class ExFatInode:
    ino: int
    name: str
    is_dir: bool
    is_file: bool
    is_symlink: bool
    size: int
    valid_data_length: int
    first_cluster: int
    no_fat_chain: bool
    mode: int


@dataclass(frozen=True)
class ExFatDirEntry:
    ino: int
    name: str
    is_dir: bool


class ExFatVolume:
    """Strictly read-only Microsoft exFAT filesystem reader over a BeyondRaidPack LUN."""

    fs_type = "exFAT"

    def __init__(
        self,
        pack: BeyondRaidPack,
        partition_offset_bytes: int,
        lun_index: int = 0,
    ) -> None:
        self.pack = pack
        self.part_off = partition_offset_bytes
        self.lun_index = lun_index

        vbr = self.pack.read_lun(self.part_off, 512, lun_index=self.lun_index)
        if len(vbr) < 512 or vbr[3:11] != EXFAT_OEM_ID:
            raise BeyondRaidError(f"Not an exFAT volume (OEM ID={vbr[3:11]!r})")

        (
            self.fat_offset_sectors,
            self.fat_length_sectors,
            self.cluster_heap_offset_sectors,
            self.cluster_count,
            self.root_cluster,
        ) = struct.unpack_from("<IIIII", vbr, 80)

        serial = struct.unpack_from("<I", vbr, 100)[0]
        self.volume_uuid = f"{serial >> 16:04X}-{serial & 0xFFFF:04X}"
        volume_flags = struct.unpack_from("<H", vbr, 106)[0]
        bps_shift, spc_shift, self.num_fats = struct.unpack_from("<BBB", vbr, 108)
        if not (9 <= bps_shift <= 12) or (bps_shift + spc_shift) > 25:
            raise BeyondRaidError(f"Invalid exFAT shift parameters: bps={bps_shift}, spc={spc_shift}")

        self.sector_size = 1 << bps_shift
        self.sectors_per_cluster = 1 << spc_shift
        self.cluster_size = self.sector_size * self.sectors_per_cluster
        self.block_size = self.cluster_size
        active_fat = (volume_flags & 1) if self.num_fats >= 2 else 0
        fat_sector = self.fat_offset_sectors + active_fat * self.fat_length_sectors
        self.fat_start_byte = self.part_off + fat_sector * self.sector_size
        self.heap_start_byte = self.part_off + self.cluster_heap_offset_sectors * self.sector_size

        if not 2 <= self.root_cluster < 2 + self.cluster_count:
            raise BeyondRaidError(f"Invalid exFAT root cluster: {self.root_cluster}")

        # Deterministic synthetic inode registry (ino 2 = root directory)
        self._next_ino = 3
        self._inodes: dict[int, ExFatInode] = {
            2: ExFatInode(
                ino=2,
                name="",
                is_dir=True,
                is_file=False,
                is_symlink=False,
                size=0,
                valid_data_length=0,
                first_cluster=self.root_cluster,
                no_fat_chain=False,
                mode=0o040755,
            )
        }
        self._dir_cache: dict[int, list[ExFatDirEntry]] = {}
        self._fat_cache: dict[int, bytes] = {}
        self.warnings: list[str] = []
        self.volume_label = ""
        # Prime root directory to extract volume label (0x83)
        self.read_dir(2)

    # ------------------------------------------------------------------
    # FAT & Cluster Chain Helpers
    # ------------------------------------------------------------------

    def _cluster_phys_offset(self, cluster: int) -> int:
        return self.heap_start_byte + (cluster - 2) * self.cluster_size

    def _read_fat_entry(self, cluster: int) -> int:
        byte_off = cluster * 4
        page = byte_off // 4096
        buf = self._fat_cache.get(page)
        if buf is None:
            buf = self.pack.read_lun(self.fat_start_byte + page * 4096, 4096, lun_index=self.lun_index)
            self._fat_cache[page] = buf
        rel = byte_off % 4096
        if rel + 4 > len(buf):
            return 0xFFFFFFFF
        return struct.unpack_from("<I", buf, rel)[0]

    def _iter_clusters(self, first_cluster: int, data_length: int, no_fat_chain: bool) -> Iterator[int]:
        if first_cluster < 2:
            return
        if no_fat_chain:
            n_clusters = (data_length + self.cluster_size - 1) // self.cluster_size if data_length > 0 else 1
            for c in range(first_cluster, first_cluster + n_clusters):
                if c >= self.cluster_count + 2:
                    break
                yield c
            return

        cur = first_cluster
        seen: set[int] = set()
        max_clusters = self.cluster_count + 2
        while 2 <= cur < max_clusters and cur not in seen:
            seen.add(cur)
            yield cur
            nxt = self._read_fat_entry(cur)
            if nxt >= 0xFFFFFFF8 or nxt < 2:
                break
            cur = nxt

    def _read_dir_bytes(self, inode: ExFatInode) -> bytes:
        chunks = [
            self.pack.read_lun(self._cluster_phys_offset(c), self.cluster_size, lun_index=self.lun_index)
            for c in self._iter_clusters(inode.first_cluster, inode.size, inode.no_fat_chain)
        ]
        raw = b"".join(chunks)
        if inode.size > 0 and len(raw) > inode.size:
            return raw[: inode.size]
        return raw

    # ------------------------------------------------------------------
    # Public Volume API (Matches Ext4Volume, NtfsVolume & HfsPlusVolume)
    # ------------------------------------------------------------------

    def read_inode(self, ino_num: int) -> ExFatInode:
        inode = self._inodes.get(ino_num)
        if inode is None:
            raise BeyondRaidError(f"exFAT inode {ino_num} not found")
        return inode

    def read_dir(self, ino_num: int) -> list[ExFatDirEntry]:
        if ino_num in self._dir_cache:
            return list(self._dir_cache[ino_num])
        dir_inode = self.read_inode(ino_num)
        if not dir_inode.is_dir:
            raise BeyondRaidError(f"exFAT inode {ino_num} is not a directory")

        raw = self._read_dir_bytes(dir_inode)
        entries: list[ExFatDirEntry] = []
        idx = 0
        total_slots = len(raw) // 32

        while idx < total_slots:
            rec = raw[idx * 32 : (idx + 1) * 32]
            etype = rec[0]
            if etype == ENTRY_EOD:
                break
            if etype == ENTRY_VOL_LABEL:
                char_cnt = min(rec[1], 11)
                self.volume_label = rec[2 : 2 + char_cnt * 2].decode("utf-16-le", errors="replace")
                idx += 1
                continue
            if etype == ENTRY_FILE:
                sec_count = rec[1]
                file_attrs = struct.unpack_from("<H", rec, 4)[0]
                is_dir = bool(file_attrs & ATTR_DIRECTORY)
                if idx + sec_count >= total_slots or sec_count < 2:
                    idx += 1
                    continue
                stream_rec = raw[(idx + 1) * 32 : (idx + 2) * 32]
                if stream_rec[0] != ENTRY_STREAM_EXT:
                    idx += 1
                    continue
                gen_flags = stream_rec[1]
                name_len = stream_rec[3]
                valid_data_length = struct.unpack_from("<Q", stream_rec, 8)[0]
                first_cluster, data_len = struct.unpack_from("<IQ", stream_rec, 20)
                no_fat_chain = bool(gen_flags & FLAG_NO_FAT_CHAIN)

                name_chunks: list[bytes] = []
                for s_i in range(2, sec_count + 1):
                    fn_rec = raw[(idx + s_i) * 32 : (idx + s_i + 1) * 32]
                    if fn_rec[0] == ENTRY_FILE_NAME:
                        name_chunks.append(fn_rec[2:32])
                # NameLength counts UTF-16 code units, not decoded characters.
                name_bytes = b"".join(name_chunks)[: name_len * 2]
                full_name = name_bytes.decode("utf-16-le", errors="replace")
                idx += sec_count + 1

                if valid_data_length > data_len:
                    self.warnings.append(
                        f"Skipped exFAT entry {full_name!r}: ValidDataLength {valid_data_length} exceeds DataLength {data_len}"
                    )
                    continue

                if not full_name:
                    continue
                new_ino = self._next_ino
                self._next_ino += 1
                child_inode = ExFatInode(
                    ino=new_ino,
                    name=full_name,
                    is_dir=is_dir,
                    is_file=not is_dir,
                    is_symlink=False,
                    size=data_len,
                    valid_data_length=valid_data_length,
                    first_cluster=first_cluster,
                    no_fat_chain=no_fat_chain,
                    mode=0o040755 if is_dir else 0o100644,
                )
                self._inodes[new_ino] = child_inode
                entries.append(ExFatDirEntry(ino=new_ino, name=full_name, is_dir=is_dir))
                continue
            idx += 1

        self._dir_cache[ino_num] = entries
        return list(entries)

    def resolve_path(self, path: str) -> ExFatInode:
        norm = posixpath.normpath("/" + path.strip().replace("\\", "/").lstrip("/"))
        cur_ino = 2
        if norm == "/":
            return self.read_inode(cur_ino)
        for part in [p for p in norm.split("/") if p]:
            entries = self.read_dir(cur_ino)
            match = next((e for e in entries if e.name == part), None)
            if match is None:
                pl = part.lower()
                match = next((e for e in entries if e.name.lower() == pl), None)
            if match is None:
                raise FileNotFoundError(f"Path not found in exFAT volume: {path!r} (missing {part!r})")
            cur_ino = match.ino
        return self.read_inode(cur_ino)

    def iter_file_chunks(
        self,
        inode: ExFatInode,
        chunk_size: int = 1024 * 1024,
    ) -> Iterator[bytes]:
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        remaining = inode.valid_data_length
        buf = bytearray()
        if remaining > 0:
            for cluster in self._iter_clusters(inode.first_cluster, remaining, inode.no_fat_chain):
                if remaining <= 0:
                    break
                take = min(self.cluster_size, remaining)
                data = self.pack.read_lun(self._cluster_phys_offset(cluster), take, lun_index=self.lun_index)
                remaining -= len(data)
                if len(data) >= chunk_size and not buf:
                    for pos in range(0, len(data), chunk_size):
                        yield data[pos : pos + chunk_size]
                else:
                    buf.extend(data)
                    if len(buf) >= chunk_size:
                        yield bytes(buf[:chunk_size])
                        del buf[:chunk_size]
                if remaining <= 0 or len(data) < take:
                    break
        if buf:
            yield bytes(buf)

        # Never read uninitialized allocation past ValidDataLength. Preserve
        # zero padding for any missing clusters in a short chain as well.
        remaining += inode.size - inode.valid_data_length
        while remaining > 0:
            take = min(chunk_size, remaining)
            yield bytes(take)
            remaining -= take

    def read_file_bytes(self, inode: ExFatInode) -> bytes:
        return b"".join(self.iter_file_chunks(inode))

    def read_file_range(self, inode: ExFatInode, start: int, length: int) -> bytes:
        """Read `[start, start + length)` directly (O(1) seek on contiguous files; skips cluster reads before `start`)."""
        if length <= 0 or start >= inode.size:
            return b""
        if start < 0:
            raise ValueError("start must be non-negative")
        want = min(length, inode.size - start)
        end = start + want
        out = bytearray(want)
        valid_end = min(end, inode.valid_data_length)
        if valid_end <= start:
            return bytes(out)

        csz = self.cluster_size
        if inode.no_fat_chain:
            first_idx = start // csz
            last_idx = (valid_end - 1) // csz
            for idx in range(first_idx, last_idx + 1):
                c_start = idx * csz
                c_end = c_start + csz
                ov_start = max(start, c_start)
                ov_end = min(valid_end, c_end)
                phys = self._cluster_phys_offset(inode.first_cluster + idx) + (ov_start - c_start)
                data = self.pack.read_lun(phys, ov_end - ov_start, lun_index=self.lun_index)
                out[ov_start - start : ov_start - start + len(data)] = data
            return bytes(out)

        pos = 0
        for cluster in self._iter_clusters(inode.first_cluster, valid_end, False):
            c_end = pos + csz
            if c_end <= start:
                pos = c_end
                continue
            if pos >= valid_end:
                break
            ov_start = max(start, pos)
            ov_end = min(valid_end, c_end)
            phys = self._cluster_phys_offset(cluster) + (ov_start - pos)
            data = self.pack.read_lun(phys, ov_end - ov_start, lun_index=self.lun_index)
            out[ov_start - start : ov_start - start + len(data)] = data
            pos = c_end
        return bytes(out)

    def walk(self, path: str = "/") -> Iterator[tuple[str, ExFatInode]]:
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
        inode: ExFatInode,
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
            raise BeyondRaidError(f"Unsupported exFAT file type for extraction: {remote_path!r}")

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
