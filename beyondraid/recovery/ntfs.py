"""Zero-dependency read-only NTFS (plus GPT/MBR partition) volume reader over BeyondRaidPack.

Designed for Drobo 5D / 5C / 5D3 / 8D / DroboPro / Gen3 DAS/iSCSI packs formatted as NTFS
(including 64 TiB thin-provisioned volumes with 16/32/64 KiB+ clusters, fragmented `$MFT`,
`$ATTRIBUTE_LIST` extension records, `$INDEX_ROOT` + `$INDEX_ALLOCATION` + `$BITMAP` B-trees,
and sparse data runs).
"""

from __future__ import annotations

import hashlib
import posixpath
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator
from uuid import UUID

from .ext4 import GptPartition, parse_gpt
from .models import SECTOR_BYTES
from .pack import BeyondRaidError, BeyondRaidPack

NTFS_OEM_ID = b"NTFS    "
ATTR_STANDARD_INFO = 0x10
ATTR_ATTRIBUTE_LIST = 0x20
ATTR_FILE_NAME = 0x30
ATTR_VOLUME_NAME = 0x60
ATTR_DATA = 0x80
ATTR_INDEX_ROOT = 0x90
ATTR_INDEX_ALLOCATION = 0xA0
ATTR_BITMAP = 0xB0
ATTR_END = 0xFFFFFFFF

MFT_FLAG_IN_USE = 0x0001
MFT_FLAG_DIRECTORY = 0x0002

# NTFS FILE_NAME namespaces: 0=POSIX, 1=Win32, 2=DOS (8.3), 3=Win32&DOS
NS_PRIORITY = {1: 3, 3: 3, 0: 2, 2: 1}


@dataclass(frozen=True)
class PartitionInfo:
    """Generic partition descriptor returned by `parse_partitions` (GPT or MBR)."""

    index: int
    scheme: str  # "GPT" or "MBR"
    first_lba: int
    last_lba: int
    name: str
    type_desc: str

    @property
    def start_byte(self) -> int:
        return self.first_lba * SECTOR_BYTES

    @property
    def size_bytes(self) -> int:
        return (self.last_lba - self.first_lba + 1) * SECTOR_BYTES


def parse_partitions(pack: BeyondRaidPack, lun_index: int = 0) -> list[PartitionInfo]:
    """Read GPT partitions (preferred) or fall back to MBR primary partitions on a BeyondRAID LUN."""
    try:
        gpt_parts: list[GptPartition] = parse_gpt(pack, lun_index=lun_index)
        if gpt_parts:
            return [
                PartitionInfo(
                    index=p.index,
                    scheme="GPT",
                    first_lba=p.first_lba,
                    last_lba=p.last_lba,
                    name=p.name,
                    type_desc=str(p.type_guid),
                )
                for p in gpt_parts
            ]
    except BeyondRaidError:
        pass

    # Fallback: classic MBR at LBA 0
    mbr = pack.read_lun(0, SECTOR_BYTES, lun_index=lun_index)
    if len(mbr) < SECTOR_BYTES or mbr[510:512] != b"\x55\xaa":
        raise BeyondRaidError("Neither a valid GPT nor MBR partition table was found on LUN")

    parts: list[PartitionInfo] = []
    for i in range(4):
        off = 446 + i * 16
        ptype = mbr[off + 4]
        start_lba, num_sectors = struct.unpack_from("<II", mbr, off + 8)
        if ptype == 0 or ptype == 0xEE or num_sectors == 0:
            continue
        parts.append(
            PartitionInfo(
                index=len(parts),
                scheme="MBR",
                first_lba=start_lba,
                last_lba=start_lba + num_sectors - 1,
                name="",
                type_desc=f"MBR:0x{ptype:02X}",
            )
        )
    if not parts:
        raise BeyondRaidError("MBR present at LBA 0, but contains no usable partitions")
    return parts


def decompress_lznt1_unit(raw: bytes, *, chunk_size: int = 4096) -> bytes:
    """Decompress a single NTFS LZNT1 compression unit (MS-XCA / NTFS `$DATA` format).

    Each unit is a sequence of 16-bit chunk headers (`length = (hdr & 0x0FFF) + 1`,
    flag `0x8000` = LZNT1 compressed, otherwise uncompressed literal chunk) terminated
    by a zero 16-bit header or end-of-buffer.
    """
    out = bytearray()
    pos = 0
    n = len(raw)
    while pos + 2 <= n:
        hdr = struct.unpack_from("<H", raw, pos)[0]
        pos += 2
        if hdr == 0:
            break
        clen = (hdr & 0x0FFF) + 1
        is_comp = bool(hdr & 0x8000)
        end = min(n, pos + clen)
        if not is_comp:
            out.extend(raw[pos:end])
            pos = end
            continue
        chunk_start = len(out)
        while pos < end:
            flags = raw[pos]
            pos += 1
            for bit in range(8):
                if pos >= end:
                    break
                if (flags & (1 << bit)) == 0:
                    out.append(raw[pos])
                    pos += 1
                else:
                    if pos + 2 > end:
                        pos = end
                        break
                    token = struct.unpack_from("<H", raw, pos)[0]
                    pos += 2
                    rel = len(out) - chunk_start
                    # Dynamic split per MS-XCA §2.5.1: l_bits shrinks as rel grows
                    l_shift = 12
                    thresh = 0x10
                    while rel > thresh and l_shift > 4:
                        l_shift -= 1
                        thresh <<= 1
                    len_mask = (1 << l_shift) - 1
                    match_len = (token & len_mask) + 3
                    match_off = (token >> l_shift) + 1
                    if match_off > len(out):
                        raise BeyondRaidError(
                            f"Corrupt NTFS LZNT1 back-reference (offset {match_off} > {len(out)})"
                        )
                    for _ in range(match_len):
                        out.append(out[-match_off])
        # Pad compressed chunk to chunk_size if followed by more chunks
        rem = (len(out) - chunk_start) % chunk_size
        if rem and pos + 2 <= n and struct.unpack_from("<H", raw, pos)[0] != 0:
            out.extend(b"\x00" * (chunk_size - rem))
    return bytes(out)


def _apply_usa_fixup(raw: bytes, expected_magic: bytes) -> bytes:
    """Apply NTFS Update Sequence Array (USA) multi-sector fixup to a FILE or INDX record."""
    if len(raw) < 48 or raw[0:4] != expected_magic:
        raise BeyondRaidError(f"Invalid NTFS record magic: expected {expected_magic!r}, got {raw[0:4]!r}")
    usa_off, usa_count = struct.unpack_from("<HH", raw, 4)
    if usa_count < 2 or usa_off + usa_count * 2 > len(raw):
        return raw
    buf = bytearray(raw)
    usn = raw[usa_off : usa_off + 2]
    for sec_idx in range(1, usa_count):
        end_off = sec_idx * SECTOR_BYTES
        if end_off > len(buf):
            break
        if buf[end_off - 2 : end_off] == usn:
            fix = raw[usa_off + sec_idx * 2 : usa_off + sec_idx * 2 + 2]
            buf[end_off - 2 : end_off] = fix
    return bytes(buf)


def decode_data_runs(raw: bytes) -> list[tuple[int | None, int]]:
    """Decode NTFS mapping pairs into a list of `(lcn_or_None_if_sparse, cluster_count)`."""
    runs: list[tuple[int | None, int]] = []
    pos = 0
    cur_lcn = 0
    n = len(raw)
    while pos < n:
        hdr = raw[pos]
        pos += 1
        if hdr == 0:
            break
        len_sz = hdr & 0x0F
        off_sz = (hdr >> 4) & 0x0F
        if len_sz == 0 or pos + len_sz + off_sz > n:
            break
        run_len = int.from_bytes(raw[pos : pos + len_sz], "little", signed=False)
        pos += len_sz
        if off_sz == 0:
            runs.append((None, run_len))
        else:
            delta = int.from_bytes(raw[pos : pos + off_sz], "little", signed=True)
            pos += off_sz
            cur_lcn += delta
            if cur_lcn < 0:
                raise BeyondRaidError(f"Negative LCN decoded in NTFS data run ({cur_lcn})")
            runs.append((cur_lcn, run_len))
    return runs


@dataclass(frozen=True)
class _NtfsAttr:
    attr_type: int
    name: str
    non_resident: bool
    flags: int
    # Resident payload (when not non_resident)
    resident_data: bytes
    # Non-resident metadata
    lowest_vcn: int
    highest_vcn: int
    real_size: int
    init_size: int
    runs: tuple[tuple[int | None, int], ...]


@dataclass(frozen=True)
class NtfsInode:
    """Decoded NTFS MFT record metadata (compatible with `Ext4Inode` CLI duck-typing)."""

    ino: int  # 48-bit MFT record number
    flags: int
    size: int
    is_compressed: bool
    is_encrypted: bool
    resident_data: bytes | None
    data_runs: tuple[tuple[int | None, int], ...]
    mtime: int = 0

    @property
    def is_dir(self) -> bool:
        return bool(self.flags & MFT_FLAG_DIRECTORY)

    @property
    def is_file(self) -> bool:
        return not self.is_dir and bool(self.flags & MFT_FLAG_IN_USE)

    @property
    def is_symlink(self) -> bool:
        return False


@dataclass(frozen=True)
class NtfsDirEntry:
    """Single directory entry inside an NTFS directory (`$I30` index)."""

    ino: int
    name: str
    namespace: int


def _parse_record_attrs(rec: bytes) -> list[_NtfsAttr]:
    """Parse all attribute headers inside one USA-fixed NTFS MFT `FILE` record."""
    attr_off, = struct.unpack_from("<H", rec, 20)
    attrs: list[_NtfsAttr] = []
    pos = attr_off
    n = len(rec)
    while pos + 8 <= n:
        atype, alen = struct.unpack_from("<II", rec, pos)
        if atype == ATTR_END or alen < 16 or pos + alen > n:
            break
        non_res = rec[pos + 8] != 0
        name_len = rec[pos + 9]
        name_off, flags = struct.unpack_from("<HH", rec, pos + 10)
        name = ""
        if name_len and pos + name_off + name_len * 2 <= pos + alen:
            name = rec[pos + name_off : pos + name_off + name_len * 2].decode("utf-16-le", errors="replace")

        if not non_res:
            val_len, val_off = struct.unpack_from("<IH", rec, pos + 16)
            val = rec[pos + val_off : pos + val_off + val_len]
            attrs.append(
                _NtfsAttr(
                    attr_type=atype,
                    name=name,
                    non_resident=False,
                    flags=flags,
                    resident_data=val,
                    lowest_vcn=0,
                    highest_vcn=0,
                    real_size=len(val),
                    init_size=len(val),
                    runs=(),
                )
            )
        else:
            lowest_vcn, highest_vcn = struct.unpack_from("<QQ", rec, pos + 16)
            runs_off, = struct.unpack_from("<H", rec, pos + 32)
            _alloc_sz, real_sz, init_sz = struct.unpack_from("<QQQ", rec, pos + 40)
            runs = tuple(decode_data_runs(rec[pos + runs_off : pos + alen]))
            attrs.append(
                _NtfsAttr(
                    attr_type=atype,
                    name=name,
                    non_resident=True,
                    flags=flags,
                    resident_data=b"",
                    lowest_vcn=lowest_vcn,
                    highest_vcn=highest_vcn,
                    real_size=real_sz,
                    init_size=init_sz,
                    runs=runs,
                )
            )
        pos += alen
    return attrs


class NtfsVolume:
    """Read-only NTFS filesystem browser & extractor backed by a BeyondRaidPack."""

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

        boot = self._read_part(0, SECTOR_BYTES)
        if boot[3:11] != NTFS_OEM_ID:
            raise BeyondRaidError(
                f"Not an NTFS partition at offset 0x{partition_start_byte:x} (OEM={boot[3:11]!r})"
            )

        self.bytes_per_sector, = struct.unpack_from("<H", boot, 0x0B)
        raw_spc = boot[0x0D]
        if raw_spc == 0:
            raise BeyondRaidError("Invalid NTFS boot sector: sectors_per_cluster == 0")
        # Values 1..128 are literal counts; 0xF4..0xFF encode 2^(256 - val) for >64 KiB clusters
        self.sectors_per_cluster = raw_spc if raw_spc <= 128 else (1 << (256 - raw_spc))
        self.cluster_size = self.bytes_per_sector * self.sectors_per_cluster
        self.block_size = self.cluster_size

        self.total_sectors, = struct.unpack_from("<Q", boot, 0x28)
        self.mft_lcn, self.mftmirr_lcn = struct.unpack_from("<QQ", boot, 0x30)

        raw_mft_sz = struct.unpack_from("<b", boot, 0x40)[0]
        self.mft_record_size = (1 << (-raw_mft_sz)) if raw_mft_sz < 0 else (raw_mft_sz * self.cluster_size)

        raw_idx_sz = struct.unpack_from("<b", boot, 0x44)[0]
        self.index_block_size = (1 << (-raw_idx_sz)) if raw_idx_sz < 0 else (raw_idx_sz * self.cluster_size)

        self.volume_serial, = struct.unpack_from("<Q", boot, 0x48)
        self.volume_uuid = f"{self.volume_serial:016X}"

        # Bootstrap $MFT (record 0) data runs so any MFT record can be read even if $MFT is fragmented
        mft0_raw = self._read_part(self.mft_lcn * self.cluster_size, self.mft_record_size)
        mft0 = _apply_usa_fixup(mft0_raw, b"FILE")
        mft0_attrs = _parse_record_attrs(mft0)
        mft_data_runs: list[tuple[int, tuple[int | None, int]]] = []
        for a in mft0_attrs:
            if a.attr_type == ATTR_DATA and a.name == "" and a.non_resident:
                vcn = a.lowest_vcn
                for lcn, cnt in a.runs:
                    mft_data_runs.append((vcn, (lcn, cnt)))
                    vcn += cnt
        if not mft_data_runs:
            raise BeyondRaidError("NTFS $MFT record 0 has no non-resident $DATA runs")
        self._mft_runs: list[tuple[int | None, int]] = [r for _, r in sorted(mft_data_runs, key=lambda x: x[0])]

        # If $MFT itself has an $ATTRIBUTE_LIST, expand its runs using the initial runs
        self._expand_mft_runs_if_needed(mft0_attrs)

        # Read volume label from $Volume (MFT record 3)
        self.volume_label = ""
        try:
            vol_attrs = self._collect_all_attrs(3)
            for a in vol_attrs:
                if a.attr_type == ATTR_VOLUME_NAME and not a.non_resident:
                    self.volume_label = a.resident_data.decode("utf-16-le", errors="replace")
                    break
        except BeyondRaidError:
            pass

    def _expand_mft_runs_if_needed(self, mft0_attrs: list[_NtfsAttr]) -> None:
        al_attrs = [a for a in mft0_attrs if a.attr_type == ATTR_ATTRIBUTE_LIST]
        if not al_attrs:
            return
        al_bytes = self._read_attr_bytes(al_attrs[0])
        ext_inos = self._parse_attr_list_ext_records(al_bytes, base_ino=0, filter_type=ATTR_DATA)
        if not ext_inos:
            return
        extents: list[tuple[int, tuple[tuple[int | None, int], ...]]] = []
        for a in mft0_attrs:
            if a.attr_type == ATTR_DATA and a.name == "" and a.non_resident:
                extents.append((a.lowest_vcn, a.runs))
        for ext_ino in ext_inos:
            ext_rec = self._read_mft_record_raw(ext_ino)
            for a in _parse_record_attrs(ext_rec):
                if a.attr_type == ATTR_DATA and a.name == "" and a.non_resident:
                    extents.append((a.lowest_vcn, a.runs))
        extents.sort(key=lambda x: x[0])
        merged: list[tuple[int | None, int]] = []
        for _, rlist in extents:
            merged.extend(rlist)
        if merged:
            self._mft_runs = merged

    def _read_part(self, offset: int, length: int) -> bytes:
        return self.pack.read_lun(self.part_start + offset, length, lun_index=self.lun_index)

    def _read_runs_slice(
        self, runs: list[tuple[int | None, int]] | tuple[tuple[int | None, int], ...], offset: int, length: int
    ) -> bytes:
        """Read an arbitrary byte range `[offset, offset + length)` from an ordered NTFS runlist."""
        if length <= 0:
            return b""
        out = bytearray()
        cur_vbyte = 0
        end_byte = offset + length
        csz = self.cluster_size
        for lcn, cnt in runs:
            run_bytes = cnt * csz
            run_end = cur_vbyte + run_bytes
            if run_end > offset and cur_vbyte < end_byte:
                s = max(offset, cur_vbyte) - cur_vbyte
                e = min(end_byte, run_end) - cur_vbyte
                want = e - s
                if lcn is None:
                    out.extend(b"\x00" * want)
                else:
                    out.extend(self._read_part(lcn * csz + s, want))
            cur_vbyte = run_end
            if cur_vbyte >= end_byte:
                break
        if len(out) < length:
            out.extend(b"\x00" * (length - len(out)))
        return bytes(out)

    def _read_attr_bytes(self, attr: _NtfsAttr) -> bytes:
        if not attr.non_resident:
            return attr.resident_data
        return self._read_runs_slice(attr.runs, 0, attr.real_size)

    def _read_mft_record_raw(self, mft_num: int) -> bytes:
        raw = self._read_runs_slice(self._mft_runs, mft_num * self.mft_record_size, self.mft_record_size)
        return _apply_usa_fixup(raw, b"FILE")

    @staticmethod
    def _parse_attr_list_ext_records(
        al_bytes: bytes, *, base_ino: int, filter_type: int | None = None
    ) -> list[int]:
        ext: list[int] = []
        seen: set[int] = {base_ino}
        pos = 0
        n = len(al_bytes)
        while pos + 26 <= n:
            atype, rec_len = struct.unpack_from("<IH", al_bytes, pos)
            if rec_len < 26 or pos + rec_len > n:
                break
            ref_raw, = struct.unpack_from("<Q", al_bytes, pos + 16)
            ref_ino = ref_raw & 0x0000FFFFFFFFFFFF
            if (filter_type is None or atype == filter_type) and ref_ino not in seen:
                seen.add(ref_ino)
                ext.append(ref_ino)
            pos += rec_len
        return ext

    def _collect_all_attrs(self, mft_num: int) -> list[_NtfsAttr]:
        rec = self._read_mft_record_raw(mft_num)
        attrs = _parse_record_attrs(rec)
        al_attrs = [a for a in attrs if a.attr_type == ATTR_ATTRIBUTE_LIST]
        if al_attrs:
            al_bytes = self._read_attr_bytes(al_attrs[0])
            for ext_ino in self._parse_attr_list_ext_records(al_bytes, base_ino=mft_num):
                ext_rec = self._read_mft_record_raw(ext_ino)
                attrs.extend(_parse_record_attrs(ext_rec))
        return attrs

    def read_inode(self, ino_num: int) -> NtfsInode:
        rec = self._read_mft_record_raw(ino_num)
        flags, = struct.unpack_from("<H", rec, 22)
        attrs = _parse_record_attrs(rec)
        al_attrs = [a for a in attrs if a.attr_type == ATTR_ATTRIBUTE_LIST]
        if al_attrs:
            al_bytes = self._read_attr_bytes(al_attrs[0])
            for ext_ino in self._parse_attr_list_ext_records(al_bytes, base_ino=ino_num, filter_type=ATTR_DATA):
                ext_rec = self._read_mft_record_raw(ext_ino)
                attrs.extend(_parse_record_attrs(ext_rec))

        # Parse modification time from $STANDARD_INFORMATION (0x10) Windows FILETIME -> Unix epoch
        unix_mtime = 0
        si_attr = next((a for a in attrs if a.attr_type == 0x10 and not a.non_resident), None)
        if si_attr is not None and len(si_attr.resident_data) >= 16:
            ft_mtime = struct.unpack_from("<Q", si_attr.resident_data, 8)[0]
            if ft_mtime > 116444736000000000:
                unix_mtime = (ft_mtime - 116444736000000000) // 10_000_000

        data_attrs = [a for a in attrs if a.attr_type == ATTR_DATA and a.name == ""]
        if not data_attrs:
            return NtfsInode(
                ino=ino_num,
                flags=flags,
                size=0,
                is_compressed=False,
                is_encrypted=False,
                resident_data=b"",
                data_runs=(),
                mtime=unix_mtime,
            )

        # Resident default $DATA
        res_attr = next((a for a in data_attrs if not a.non_resident), None)
        if res_attr is not None:
            return NtfsInode(
                ino=ino_num,
                flags=flags,
                size=len(res_attr.resident_data),
                is_compressed=bool(res_attr.flags & 0x0001),
                is_encrypted=bool(res_attr.flags & 0x4000),
                resident_data=res_attr.resident_data,
                data_runs=(),
                mtime=unix_mtime,
            )

        # Non-resident default $DATA (possibly split across multiple VCN extents)
        nr = sorted([a for a in data_attrs if a.non_resident], key=lambda a: a.lowest_vcn)
        real_size = nr[0].real_size
        is_comp = bool(nr[0].flags & 0x0001)
        is_enc = bool(nr[0].flags & 0x4000)
        merged_runs: list[tuple[int | None, int]] = []
        for a in nr:
            merged_runs.extend(a.runs)
        return NtfsInode(
            ino=ino_num,
            flags=flags,
            size=real_size,
            is_compressed=is_comp,
            is_encrypted=is_enc,
            resident_data=None,
            data_runs=tuple(merged_runs),
            mtime=unix_mtime,
        )

    def _read_compressed_file_bytes(self, inode: NtfsInode) -> bytes:
        """Decode an NTFS LZNT1-compressed non-resident `$DATA` stream (default 16-cluster compression units)."""
        if inode.resident_data is not None:
            return inode.resident_data[: inode.size]
        csz = self.cluster_size
        cu_clusters = 16  # Standard NTFS 4 KiB cluster compression unit = 16 clusters (64 KiB)
        cu_bytes = cu_clusters * csz
        out = bytearray()
        # Group runs into compression units: compressed units are < 16 clusters followed by sparse padding!
        unit_runs: list[tuple[int | None, int]] = []
        unit_clusters = 0
        for lcn, cnt in inode.data_runs:
            rem_cnt = cnt
            cur_lcn = lcn
            while rem_cnt > 0 and len(out) < inode.size:
                need = cu_clusters - unit_clusters
                take = min(rem_cnt, need)
                unit_runs.append((cur_lcn, take))
                unit_clusters += take
                if cur_lcn is not None:
                    cur_lcn += take
                rem_cnt -= take
                if unit_clusters == cu_clusters:
                    has_sparse = any(r_lcn is None for r_lcn, _ in unit_runs)
                    has_data = any(r_lcn is not None for r_lcn, _ in unit_runs)
                    if not has_data:
                        out.extend(b"\x00" * cu_bytes)
                    elif not has_sparse:
                        for r_lcn, r_cnt in unit_runs:
                            out.extend(self._read_part(r_lcn * csz, r_cnt * csz))  # type: ignore[operator]
                    else:
                        comp_raw = bytearray()
                        for r_lcn, r_cnt in unit_runs:
                            if r_lcn is not None:
                                comp_raw.extend(self._read_part(r_lcn * csz, r_cnt * csz))
                        dec = decompress_lznt1_unit(bytes(comp_raw))
                        if len(dec) < cu_bytes:
                            dec = dec + b"\x00" * (cu_bytes - len(dec))
                        out.extend(dec[:cu_bytes])
                    unit_runs.clear()
                    unit_clusters = 0
        if unit_runs and len(out) < inode.size:
            has_sparse = any(r_lcn is None for r_lcn, _ in unit_runs)
            has_data = any(r_lcn is not None for r_lcn, _ in unit_runs)
            if not has_data:
                out.extend(b"\x00" * (inode.size - len(out)))
            elif not has_sparse:
                for r_lcn, r_cnt in unit_runs:
                    out.extend(self._read_part(r_lcn * csz, r_cnt * csz))  # type: ignore[operator]
            else:
                comp_raw = bytearray()
                for r_lcn, r_cnt in unit_runs:
                    if r_lcn is not None:
                        comp_raw.extend(self._read_part(r_lcn * csz, r_cnt * csz))
                out.extend(decompress_lznt1_unit(bytes(comp_raw)))
        if len(out) < inode.size:
            out.extend(b"\x00" * (inode.size - len(out)))
        return bytes(out[: inode.size])

    def iter_file_chunks(
        self, inode: NtfsInode, chunk_bytes: int = 1024 * 1024
    ) -> Iterator[bytes]:
        """Stream file contents in chunks (default 1 MiB), supporting sparse holes & NTFS LZNT1 compression."""
        if inode.size == 0:
            return
        if inode.is_encrypted:
            raise BeyondRaidError(
                f"MFT #{inode.ino} uses NTFS EFS encryption (cannot decrypt without Windows EFS private key)"
            )
        if inode.is_compressed:
            decoded = self._read_compressed_file_bytes(inode)
            for pos in range(0, len(decoded), chunk_bytes):
                yield decoded[pos : pos + chunk_bytes]
            return
        if inode.resident_data is not None:
            yield inode.resident_data[: inode.size]
            return

        remaining = inode.size
        csz = self.cluster_size
        max_clusters = max(1, chunk_bytes // csz)
        for lcn, cnt in inode.data_runs:
            if remaining <= 0:
                break
            done = 0
            while done < cnt and remaining > 0:
                take = min(cnt - done, max_clusters)
                want = min(remaining, take * csz)
                if lcn is None:
                    yield b"\x00" * want
                else:
                    data = self._read_part((lcn + done) * csz, take * csz)
                    yield data[:want]
                done += take
                remaining -= want

        while remaining > 0:
            take = min(remaining, chunk_bytes)
            yield b"\x00" * take
            remaining -= take

    def read_file(self, inode: NtfsInode) -> bytes:
        return b"".join(self.iter_file_chunks(inode))

    def read_file_range(self, inode: NtfsInode, start: int, length: int) -> bytes:
        """Read `[start, start + length)` directly via run seeking (zero wasted reads before `start`)."""
        if length <= 0 or start >= inode.size:
            return b""
        if start < 0:
            raise ValueError("start must be non-negative")
        if inode.is_encrypted:
            raise BeyondRaidError(
                f"MFT #{inode.ino} uses NTFS EFS encryption (cannot decrypt without Windows EFS private key)"
            )
        want = min(length, inode.size - start)
        if inode.is_compressed:
            return self._read_compressed_file_bytes(inode)[start : start + want]
        if inode.resident_data is not None:
            return inode.resident_data[start : start + want]
        return self._read_runs_slice(inode.data_runs, start, want)

    @staticmethod
    def _parse_index_entries(
        buf: bytes, start: int, end: int, self_ino: int, out_by_ino: dict[int, NtfsDirEntry]
    ) -> None:
        pos = start
        while pos + 16 <= end:
            file_ref, ent_len, key_len, flags = struct.unpack_from("<QHHH", buf, pos)
            if ent_len < 16 or pos + ent_len > end:
                break
            if flags & 0x02:  # INDEX_ENTRY_END
                break
            child_ino = file_ref & 0x0000FFFFFFFFFFFF
            if key_len >= 66 and pos + 16 + key_len <= end:
                fn_off = pos + 16
                name_len = buf[fn_off + 64]
                ns = buf[fn_off + 65]
                if fn_off + 66 + name_len * 2 <= end:
                    name = buf[fn_off + 66 : fn_off + 66 + name_len * 2].decode("utf-16-le", errors="replace")
                    if child_ino != self_ino and child_ino >= 16 and name not in (".", ".."):
                        prev = out_by_ino.get(child_ino)
                        if prev is None or NS_PRIORITY.get(ns, 0) > NS_PRIORITY.get(prev.namespace, 0):
                            out_by_ino[child_ino] = NtfsDirEntry(ino=child_ino, name=name, namespace=ns)
            pos += ent_len

    def read_dir(self, ino_num: int) -> list[NtfsDirEntry]:
        rec = self._read_mft_record_raw(ino_num)
        flags, = struct.unpack_from("<H", rec, 22)
        if not (flags & MFT_FLAG_DIRECTORY):
            raise BeyondRaidError(f"MFT record {ino_num} is not a directory")

        attrs = self._collect_all_attrs(ino_num)
        by_ino: dict[int, NtfsDirEntry] = {}

        # 1. $INDEX_ROOT ("$I30")
        for a in attrs:
            if a.attr_type == ATTR_INDEX_ROOT and a.name == "$I30" and not a.non_resident:
                data = a.resident_data
                if len(data) >= 32:
                    # 16-byte INDEX_ROOT header followed by INDEX_HEADER at +16
                    ent_off, tot_sz = struct.unpack_from("<II", data, 16)
                    self._parse_index_entries(data, 16 + ent_off, min(len(data), 16 + tot_sz), ino_num, by_ino)

        # 2. $BITMAP ("$I30") to skip unused/freed INDX blocks
        bmp_bytes: bytes | None = None
        for a in attrs:
            if a.attr_type == ATTR_BITMAP and a.name == "$I30":
                bmp_bytes = self._read_attr_bytes(a)
                break

        # 3. $INDEX_ALLOCATION ("$I30")
        ia_attrs = sorted(
            [a for a in attrs if a.attr_type == ATTR_INDEX_ALLOCATION and a.name == "$I30" and a.non_resident],
            key=lambda a: a.lowest_vcn,
        )
        if ia_attrs:
            ia_runs: list[tuple[int | None, int]] = []
            for a in ia_attrs:
                ia_runs.extend(a.runs)
            total_ia_bytes = ia_attrs[0].real_size
            num_blocks = total_ia_bytes // self.index_block_size
            for blk_idx in range(num_blocks):
                if bmp_bytes is not None:
                    b_off = blk_idx // 8
                    if b_off < len(bmp_bytes) and not (bmp_bytes[b_off] & (1 << (blk_idx % 8))):
                        continue
                raw_blk = self._read_runs_slice(
                    ia_runs, blk_idx * self.index_block_size, self.index_block_size
                )
                if raw_blk[0:4] != b"INDX":
                    continue
                blk = _apply_usa_fixup(raw_blk, b"INDX")
                # INDX header is 24 bytes; INDEX_HEADER starts at offset 24
                ent_off, tot_sz = struct.unpack_from("<II", blk, 24)
                self._parse_index_entries(blk, 24 + ent_off, min(len(blk), 24 + tot_sz), ino_num, by_ino)

        return list(by_ino.values())

    def resolve_path(self, path: str) -> NtfsInode:
        norm = posixpath.normpath("/" + path.strip().replace("\\", "/").lstrip("/"))
        cur_ino = 5  # NTFS root directory is always MFT record 5
        if norm == "/":
            return self.read_inode(cur_ino)
        for part in [p for p in norm.split("/") if p]:
            entries = self.read_dir(cur_ino)
            # Exact match first, then case-insensitive fallback (Windows NTFS semantics)
            match = next((e for e in entries if e.name == part), None)
            if match is None:
                pl = part.lower()
                match = next((e for e in entries if e.name.lower() == pl), None)
            if match is None:
                raise FileNotFoundError(f"Path not found in NTFS volume: {path!r} (missing {part!r})")
            cur_ino = match.ino
        return self.read_inode(cur_ino)

    def walk(self, path: str = "/") -> Iterator[tuple[str, NtfsInode]]:
        """Depth-first walk yielding `(posix_path, NtfsInode)`."""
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
        inode: NtfsInode,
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
        """Extract a single file or entire directory tree into `dest_root`."""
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
