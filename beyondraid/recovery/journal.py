"""Read-only BeyondRAID hibernation (`hibHdr`) and write-journal (`J1`/`J1TAGS`/`J2`) parsers & overlays.

Every struct offset, magic constant, CRC algorithm, and replay rule in this module is
verified directly by ARM32 disassembly of unstripped Drobo 5N firmware `4.2.1`
(`devices/drobo-5n/dom/live-files/vxWorks` and `runesa.vxe`, cross-checked against
Drobo 5D firmware `4.2.3` `vxWorks` symbols):

- `hibHdr` (`/bd0/hibHdr`, 512 B):
    `hibHdrInitialize` (`0x0107f998`), `hibCopyBack` (`0x0107fbdc..0x0107ffb8`),
    `hibInitialize` (`0x01080198..0x010807f0`), `bspHibernateRecordUpdate` (`0x01080ed8`),
    `getCRC_C` (`0x0107f270`, IEEE CRC-32) in 5N `4.2.1` `vxWorks` (matching 5D `4.2.3`
    `vxWorks`: `hibHdr` `0x030abb5c`, `hibHdrInitialize` `0x0208045c`, `hibCopyBack`
    `0x020806a0`, `hibInitialize` `0x02080c5c`, `hibHdrWrite` `0x02081628`,
    `bspHibernateRecordUpdate` `0x02081a20`, `getCRC_C` `0x0207fd34`).
- `J1` / `J1TAGS` (`/bd0/J1`, `/bd0/J1TAGS` — host-LUN logical write-back journal):
    `J1Replay::Initialize` (`0x0012e420`), `J1Replay::setupTagCache` (`0x00130f0c`),
    `J1Replay::addTagToReplayList` (`0x0012f3c8`), `J1Replay::writeTag` (`0x00133b78`),
    `J1Replay::replay` (`0x00134028`), `J1Replay::allocateTag` (`0x001363e8`),
    `J1Replay::accountForExecutedJ1Space` (`0x0012ede8`), `J1Replay::freeTag` (`0x00130acc`),
    `operator<<(J1ReplayTag&)` (`0x0012f1f0`),
    `BitmapBlockUpdatesMonitor::PartitionsCheckAndAdjust` (`0x0039178c`),
    `CATManager::LockAndWriteData` (`0x003f2a34`) -> `CATManager::UnmapData` (`0x003f24ec`)
    in 5N `4.2.1` `runesa.vxe`.
- `J2` (`/bd0/J2` — physical-disk atomic write journal + on-disk LBA 512 Ident Block):
    `J2Manager::Initialize` (`0x002948c8`, cross-disk forward-repair loop `0x00295f50..0x002965b4`),
    `J2Manager::startSoft` (`0x002935ac`), `J2Manager::commit` (`0x00291c04`),
    `J2Manager::doSpill` (`0x004b2f38`), `J2Manager::Dump` (`0x0028ff34`),
    `J2Manager::readIdentBlock` (`0x0028d7b4`), `operator<<(J2diskHeader const&)` (`0x0028ae90`),
    `operator<<(DiskIdentifier const&)` (`0x00476250`) in 5N `4.2.1` `runesa.vxe`.

All replay overlays operate strictly in memory without mutating any disk image or DOM file.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import BinaryIO, Iterable, Mapping

from .crc import crc32_zero
from .models import CLUSTER_BYTES, SECTOR_BYTES

# ---------------------------------------------------------------------------
# Constants (verified against Drobo 5N FW 4.2.1 vxWorks & runesa.vxe)
# ---------------------------------------------------------------------------

HIB_HDR_SIZE = 512
HIB_VERSION = 2  # Verified in 5N 4.2.1 vxWorks hibInitialize (0x010802e8)
HIB_REGION_SIZE = 52  # 0x34 B per region descriptor
HIB_HEADER_PREFIX_SIZE = 12  # version, flags, num_regions
HIB_CHUNK_SIZE = 256 * 1024  # 0x40000 B streaming chunk in hibCopyBack / bspHibernateRecordUpdate

J1_TAGS_MAGIC = 0x4A315201  # "J1R\x01"
J1_WIPED_MAGICS = (0x00000000, 0x55555555)
J1_TAGS_HEADER_SIZE = 0x14  # 20 bytes
J1_TAG_SIZE = 0x2C  # 44 bytes
J1_MAX_TAGS = 0x1744  # 5,956 tags (verified in J1Replay::setupTagCache @ 0x0013108c)

J2_MAGIC = 0x4A323130  # "J210"
J2_LEGACY_MAGIC = 0x4A323042  # "J20B" (J2upgradeSignature)
J2_VALID_MAGICS = (J2_MAGIC, J2_LEGACY_MAGIC)
J2_WIPED_MAGICS = (0x00000000, 0x4A323000, 0x55555555)
J2_DISK_HEADER_OFFSET = 0x0C
J2_DISK_HEADER_SIZE = 0x68  # 104 bytes
J2_JOURNALETTE_START = 0x400
J2_CTRL_SIZE = 0x4400  # 17,408 B control area per journalette
J2_PAYLOAD_SIZE = 0xD1080  # 856,192 B payload area per journalette
J2_JOURNALETTE_STRIDE = J2_CTRL_SIZE + J2_PAYLOAD_SIZE  # 0xD5480
J2_ATOMIC_SET_MAGIC = 0x4A32  # "J2"
J2_ATOMIC_SET_HEADER_SIZE = 0x10  # 16 bytes
J2_TRAN_SIZE = 0x10  # 16 bytes
J2_TRAN_ERROR_INJECT_MASK = 0x8000

J2_IDENT_BLOCK_LBA = 0x200  # LBA 512 on each physical disk (8 sectors = 4096 B)
J2_IDENT_BLOCK_SIZE = 4096
J2_IDENT_BLOCK_MAGIC = 0x42313043  # "B10C"
DISK_IDENTIFIER_SIZE = 0x44  # 68 bytes: 40 B model + 8 B firmware + 20 B serial


# ---------------------------------------------------------------------------
# /bd0/hibHdr — Battery-backed DRAM hibernation descriptor table
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HibRegion:
    """Single 52-byte (`0x34`) `RegionInfo` entry inside `/bd0/hibHdr`.

    Field offsets verified from Drobo 5N `4.2.1` `vxWorks` DWARF symbols & `hibInitialize`
    (`0x0108060c..0x01080784`): `+0x20` pointer, `+0x24` `regionSize`, `+0x28` `isDirty`,
    `+0x2C` `isComplete`, `+0x30` `crc`.
    """

    index: int
    name: str
    path: str
    dram_addr: int
    size: int
    dirty: int
    complete: int
    crc32: int

    @property
    def is_dirty(self) -> bool:
        return self.dirty != 0

    @property
    def is_complete(self) -> bool:
        return self.complete != 0

    @classmethod
    def parse(cls, data: bytes, offset: int, index: int) -> HibRegion:
        if offset + HIB_REGION_SIZE > len(data):
            raise ValueError(f"hibHdr region {index} truncated at offset 0x{offset:x}")
        name = data[offset : offset + 10].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        path = data[offset + 10 : offset + 32].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        dram_addr, size, dirty, complete, crc = struct.unpack_from("<5I", data, offset + 0x20)
        return cls(
            index=index,
            name=name,
            path=path,
            dram_addr=dram_addr,
            size=size,
            dirty=dirty,
            complete=complete,
            crc32=crc,
        )


@dataclass(frozen=True)
class HibHdr:
    """Decoded 512-byte `/bd0/hibHdr` DRAM hibernation header."""

    version: int
    flags: int
    num_regions: int
    regions: tuple[HibRegion, ...]

    @property
    def is_valid(self) -> bool:
        """True if `hibHdr` matches version 2, has non-zero flags, and declares >= 1 region.

        Verified in Drobo 5N `4.2.1` `vxWorks` `hibInitialize` (`0x01080290`, `0x010802e8`).
        """
        return self.version == HIB_VERSION and self.flags != 0 and self.num_regions > 0

    def get_region(self, name: str) -> HibRegion | None:
        for reg in self.regions:
            if reg.name == name:
                return reg
        return None

    @classmethod
    def parse(cls, data: bytes) -> HibHdr:
        if len(data) != HIB_HDR_SIZE:
            raise ValueError(
                f"hibHdr must be exactly {HIB_HDR_SIZE} bytes (got {len(data)})"
            )
        version, flags, num_regions = struct.unpack_from("<3I", data, 0)
        max_possible = (len(data) - HIB_HEADER_PREFIX_SIZE) // HIB_REGION_SIZE
        if num_regions > max_possible:
            raise ValueError(
                f"hibHdr declares {num_regions} regions, exceeding buffer capacity ({max_possible})"
            )
        regions = tuple(
            HibRegion.parse(data, HIB_HEADER_PREFIX_SIZE + i * HIB_REGION_SIZE, i)
            for i in range(num_regions)
        )
        return cls(version=version, flags=flags, num_regions=num_regions, regions=regions)

    @classmethod
    def from_file(cls, path: str | Path) -> HibHdr:
        return cls.parse(Path(path).read_bytes())


def verify_hib_region_crc(region: HibRegion, source: bytes | Path | str) -> tuple[bool, int]:
    """Compute IEEE 802.3 CRC-32 (`getCRC_C` @ `0x0107f270` in `vxWorks`) for a hibernated region.

    Hashes the declared `[0:region.size)` prefix when `region.size > 0` (matching `hibCopyBack`
    @ `0x0107fddc..0x0107ff78`, which reads exactly `region.size` bytes in `256 KiB` chunks).
    Returns `(crc_matches, computed_crc)`. Note: `hibCopyBack` (`0x0107fef8`) skips the
    CRC comparison when `region.crc32 == 0`; we still return the exact computed CRC and
    mark `crc_matches = True` when `region.crc32 == 0`.
    """
    crc = 0
    limit = region.size if region.size > 0 else None
    if isinstance(source, (bytes, bytearray, memoryview)):
        view = memoryview(source)[:limit] if limit is not None else memoryview(source)
        crc = zlib.crc32(view, 0) & 0xFFFFFFFF
    else:
        with Path(source).open("rb") as fh:
            rem = limit
            while True:
                to_read = HIB_CHUNK_SIZE if rem is None else min(HIB_CHUNK_SIZE, rem)
                if to_read == 0:
                    break
                chunk = fh.read(to_read)
                if not chunk:
                    break
                crc = zlib.crc32(chunk, crc) & 0xFFFFFFFF
                if rem is not None:
                    rem -= len(chunk)
    matches = (region.crc32 == 0) or (crc == region.crc32)
    return matches, crc


# ---------------------------------------------------------------------------
# /bd0/J1TAGS & /bd0/J1 — Host-LUN logical write-back journal
# ---------------------------------------------------------------------------


class J1ReplayTagState(IntEnum):
    """`J1ReplayTag::ReplayTagState` (verified jump table @ `0x0012eb78` in `runesa.vxe`).

    Note: `J1Replay::allocateTag` (`0x001365dc..0x0013675c`) also uses state `5`
    (non-replayed special requests with `ClientRequest.flags & 0x60000`) and transient
    barrier state `6` (`0x0013660c`); `J1Replay::replay` (`0x001346dc..0x001346f8`)
    replays only `PENDING (2)` and `EXECUTED (3)`, silently skips `0, 1, 4, 5, 6`, and
    warns on `state > 6`.
    """

    FREE = 0
    ALLOCATED = 1
    PENDING = 2
    EXECUTED = 3
    FLUSHED = 4


@dataclass(frozen=True)
class J1ReplayTag:
    """Single 44-byte (`0x2C`) `J1ReplayTag` entry inside `/bd0/J1TAGS`."""

    index: int
    state_raw: int
    lba: int  # Host-visible (pre-TI0Z-MA) virtual LUN LBA in 512 B sectors
    lun: int
    start_offset: int  # Byte offset directly into /bd0/J1 buffer (0 for UNMAP tags)
    len_sectors: int  # Length in 512-byte sectors
    order: int
    execute_tick: int
    store_ptr: int
    next_ptr: int
    num_j1_buffers: int  # +0x28: J1 buffer pool slots (0 for UNMAP/non-payload tags; 1 or 2 for writes)

    @property
    def state_name(self) -> str:
        try:
            return J1ReplayTagState(self.state_raw).name
        except ValueError:
            return f"UNKNOWN({self.state_raw})"

    @property
    def is_replayable(self) -> bool:
        """True if `J1Replay::replay` (`0x001346dc`) selects this tag for replay."""
        return self.state_raw in (J1ReplayTagState.PENDING, J1ReplayTagState.EXECUTED) and self.len_sectors > 0

    @property
    def is_unmap(self) -> bool:
        """True if `J1Replay::replay` (`0x001347a0..0x001347b4`) dispatches `writeTag(tag, true)`.

        Verified in `J1Replay::replay` (`0x001347a0..0x00134c78`) -> `J1Replay::writeTag`
        (`0x00133c60..0x00133ccc`) -> `CATManager::LockAndWriteData` (`0x003f2bd8..0x003f2c18`)
        -> `CATManager::UnmapData` (`0x003f24ec`): when `tag->numJ1Buffers == 0` (`+0x28`) AND
        `tag->startOffset == 0` (`+0x10`), firmware replays an UNMAP (which reads back as zeros
        on thin-provisioned BeyondRAID LUNs) without reading `/bd0/J1`.
        """
        return self.num_j1_buffers == 0 and self.start_offset == 0

    @property
    def byte_offset(self) -> int:
        return self.lba * SECTOR_BYTES

    @property
    def byte_length(self) -> int:
        return self.len_sectors * SECTOR_BYTES

    @classmethod
    def parse(cls, data: bytes | memoryview, offset: int, index: int) -> J1ReplayTag:
        (
            state_raw,
            lba,
            lun,
            start_offset,
            len_sectors,
            order,
            execute_tick,
            store_ptr,
            next_ptr,
            num_j1_buffers,
        ) = struct.unpack_from("<IQIIIIIIII", data, offset)
        return cls(
            index=index,
            state_raw=state_raw,
            lba=lba,
            lun=lun,
            start_offset=start_offset,
            len_sectors=len_sectors,
            order=order,
            execute_tick=execute_tick,
            store_ptr=store_ptr,
            next_ptr=next_ptr,
            num_j1_buffers=num_j1_buffers,
        )


@dataclass(frozen=True)
class J1TagsTable:
    """Parsed `/bd0/J1TAGS` header (`0x14` B) and `J1ReplayTag[]` array."""

    magic: int
    unit_id: int
    pack_uuid: bytes
    num_tags: int
    tags: tuple[J1ReplayTag, ...]

    @property
    def is_valid_magic(self) -> bool:
        return self.magic == J1_TAGS_MAGIC

    @property
    def is_wiped(self) -> bool:
        return self.magic in J1_WIPED_MAGICS

    def replayable_tags(self) -> list[J1ReplayTag]:
        """Return replayable (`PENDING`/`EXECUTED`, `len > 0`) tags sorted ascending by `order`."""
        if not self.is_valid_magic:
            return []
        return sorted((t for t in self.tags if t.is_replayable), key=lambda t: (t.order, t.index))

    @classmethod
    def parse(cls, data: bytes) -> J1TagsTable:
        if len(data) < J1_TAGS_HEADER_SIZE:
            raise ValueError(f"J1TAGS buffer too short: {len(data)} bytes")
        magic, unit_id = struct.unpack_from("<II", data, 0x00)
        pack_uuid = bytes(data[0x08:0x10])
        num_tags, = struct.unpack_from("<I", data, 0x10)

        if magic != J1_TAGS_MAGIC:
            return cls(magic=magic, unit_id=unit_id, pack_uuid=pack_uuid, num_tags=num_tags, tags=())

        max_fit = (len(data) - J1_TAGS_HEADER_SIZE) // J1_TAG_SIZE
        if num_tags > max_fit:
            raise ValueError(
                f"J1TAGS truncated: header declares {num_tags} tag(s), "
                f"but buffer ({len(data)} bytes) holds only {max_fit}"
            )
        mv = memoryview(data)
        tags = tuple(
            J1ReplayTag.parse(mv, J1_TAGS_HEADER_SIZE + i * J1_TAG_SIZE, i)
            for i in range(num_tags)
        )
        return cls(magic=magic, unit_id=unit_id, pack_uuid=pack_uuid, num_tags=num_tags, tags=tags)

    @classmethod
    def from_file(cls, path: str | Path, *, max_bytes: int | None = None) -> J1TagsTable:
        if max_bytes is None:
            return cls.parse(Path(path).read_bytes())
        with Path(path).open("rb") as fh:
            return cls.parse(fh.read(max_bytes))


def _intervals_cover_range(intervals: list[tuple[int, int]], start: int, end: int) -> bool:
    """Return True if the union of `[s, e)` intervals completely covers `[start, end)`."""
    if end <= start:
        return True
    clipped = sorted(
        (max(start, s), min(end, e))
        for s, e in intervals
        if e > start and s < end
    )
    if not clipped:
        return False
    covered = start
    for s, e in clipped:
        if s > covered:
            return False
        if e > covered:
            covered = e
            if covered >= end:
                return True
    return covered >= end


class J1ReplayOverlay:
    """Read-only in-memory host-LUN write/UNMAP overlay derived from `/bd0/J1TAGS` + `/bd0/J1`.

    Tags arrive in unadjusted host-visible LUN byte coordinates (`J1Replay::writeTag` @
    `0x00133b78` -> `BitmapBlockUpdatesMonitor::PartitionsCheckAndAdjust` @ `0x0039178c` ->
    `AlignmentManager::GetAdjustedLba` @ `0x00391808..0x00391818`, which adjusts only the
    request's starting LBA and preserves its length), and UNMAP tags are rounded OUT to
    4 KiB CAT-cluster boundaries in adjusted space (`CATManager::LockAndWriteData` @
    `0x003f2ac0..0x003f2b24` and `0x003f2be8..0x003f2c18` -> `CATManager::UnmapData`).
    """

    def __init__(
        self,
        tags_table: J1TagsTable,
        j1_data: bytes | Path | str | None = None,
        *,
        expected_pack_uuid: bytes | None = None,
        alignment_by_lun: Mapping[int, Iterable[tuple[int, int, int]]] | None = None,
        max_j1_bytes: int | None = None,
    ) -> None:
        self.tags_table = tags_table
        self.warnings: list[str] = []
        self._j1_bytes: bytes | None = None
        self._j1_path: Path | None = None
        self._j1_fh: BinaryIO | None = None
        self._j1_size: int = 0

        if j1_data is None:
            pass
        elif isinstance(j1_data, (bytes, bytearray, memoryview)):
            raw_j1 = bytes(j1_data[:max_j1_bytes]) if max_j1_bytes is not None else bytes(j1_data)
            self._j1_bytes = raw_j1
            self._j1_size = len(self._j1_bytes)
        else:
            self._j1_path = Path(j1_data)
            self._j1_fh = self._j1_path.open("rb")
            self._j1_fh.seek(0, 2)
            actual_size = self._j1_fh.tell()
            self._j1_size = min(actual_size, max_j1_bytes) if max_j1_bytes is not None else actual_size

        self.applied_tags: list[J1ReplayTag] = []
        self.applied_write_tags: int = 0
        self.applied_unmap_tags: int = 0
        # Per-LUN ordered list of adjusted-space ops: (adj_start, adj_end, j1_start_offset | None).
        # `j1_start_offset is None` represents an UNMAP (4 KiB cluster-rounded zero-fill).
        self._by_lun: dict[int, list[tuple[int, int, int | None]]] = {}
        self._alignment_by_lun: dict[int, list[tuple[int, int, int]]] = {
            lun_idx: sorted(recs, key=lambda r: r[0])
            for lun_idx, recs in (alignment_by_lun or {}).items()
        }

        if not tags_table.is_valid_magic:
            self.warnings.append(
                f"J1TAGS magic is 0x{tags_table.magic:08x} (expected 0x{J1_TAGS_MAGIC:08x}); "
                f"no J1 entries will be replayed"
            )
            return

        # Unconditional 8-byte Pack UUID check (verified in J1Replay::replay @ 0x001343cc..0x001343e0)
        if expected_pack_uuid is not None and tags_table.pack_uuid != expected_pack_uuid:
            self.close()
            raise ValueError(
                f"J1TAGS pack UUID {tags_table.pack_uuid.hex()} does not match "
                f"pack UUID {expected_pack_uuid.hex()}"
            )

        for tag in tags_table.replayable_tags():
            if not tag.is_unmap:
                if self._j1_bytes is None and self._j1_fh is None:
                    self.close()
                    raise ValueError(
                        f"J1 tag #{tag.index} (order={tag.order}) is a data-write tag "
                        f"(startOffset=0x{tag.start_offset:x}, len={tag.len_sectors}s), "
                        f"but no `/bd0/J1` data buffer was provided"
                    )
                if tag.start_offset + tag.byte_length > self._j1_size:
                    self.warnings.append(
                        f"Skipping J1 tag #{tag.index} (order={tag.order}): "
                        f"J1 slice [0x{tag.start_offset:x}:+0x{tag.byte_length:x}] exceeds J1 size 0x{self._j1_size:x}"
                    )
                    continue
                self.applied_write_tags += 1
            else:
                self.applied_unmap_tags += 1

            self.applied_tags.append(tag)
            host_start = tag.byte_offset
            # Verified in BitmapBlockUpdatesMonitor::PartitionsCheckAndAdjust (0x00391808..0x00391818):
            # firmware adjusts ONLY the request's starting LBA via AlignmentManager::GetAdjustedLba,
            # preserves `len` unchanged, and returns without splitting across TI0Z-MA boundaries.
            adj_bytes = self._adjustment_for_offset(tag.lun, host_start)
            adj_s = host_start + adj_bytes
            adj_e = adj_s + tag.byte_length
            if tag.is_unmap:
                # Round adjusted UNMAP span OUT to 4 KiB CAT-cluster boundaries
                # (CATManager::LockAndWriteData @ 0x003f2ac0..0x003f2b24, 0x003f2be8..0x003f2c18).
                cl_s = (adj_s // CLUSTER_BYTES) * CLUSTER_BYTES
                cl_e = ((adj_e + CLUSTER_BYTES - 1) // CLUSTER_BYTES) * CLUSTER_BYTES
                self._by_lun.setdefault(tag.lun, []).append((cl_s, cl_e, None))
            else:
                self._by_lun.setdefault(tag.lun, []).append((adj_s, adj_e, tag.start_offset))

    def _adjustment_for_offset(self, lun_index: int, byte_offset: int) -> int:
        for r_start, r_end, r_adj in self._alignment_by_lun.get(lun_index, ()):
            if r_start <= byte_offset < r_end:
                return r_adj
            if r_start > byte_offset:
                break
        return 0

    def __enter__(self) -> J1ReplayOverlay:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        if self._j1_fh is not None:
            try:
                self._j1_fh.close()
            except Exception:
                pass
            self._j1_fh = None

    def _read_j1(self, offset: int, length: int) -> bytes:
        if self._j1_bytes is not None:
            chunk = self._j1_bytes[offset : offset + length]
        else:
            if self._j1_fh is None:
                raise RuntimeError("J1 data stream is closed")
            self._j1_fh.seek(offset)
            chunk = self._j1_fh.read(length)
        if len(chunk) != length:
            raise OSError(
                f"Short J1 payload read at offset 0x{offset:x}: "
                f"expected {length} bytes, got {len(chunk)}"
            )
        return chunk

    def read_full_adjusted_range(self, lun_index: int, adj_byte_offset: int, length: int) -> bytes | None:
        """Return replayed bytes directly if J1 ops cover 100% of `[adj_byte_offset, +length)`."""
        entries = self._by_lun.get(lun_index)
        if not entries or length <= 0:
            return None
        req_start = adj_byte_offset
        req_end = adj_byte_offset + length
        intervals = [(t_start, t_end) for t_start, t_end, _ in entries]
        if not _intervals_cover_range(intervals, req_start, req_end):
            return None
        buf = bytearray(length)
        for t_start, t_end, j1_off in entries:
            if t_end <= req_start or t_start >= req_end:
                continue
            ov_start = max(req_start, t_start)
            ov_end = min(req_end, t_end)
            ov_len = ov_end - ov_start
            dst_off = ov_start - req_start
            if j1_off is None:
                buf[dst_off : dst_off + ov_len] = b"\x00" * ov_len
            else:
                buf[dst_off : dst_off + ov_len] = self._read_j1(j1_off + (ov_start - t_start), ov_len)
        return bytes(buf)

    def apply_to_adjusted_read(self, lun_index: int, adj_byte_offset: int, base_data: bytes) -> bytes:
        """Overlay replayed J1 writes and cluster-rounded UNMAPs onto an adjusted-space LUN read."""
        entries = self._by_lun.get(lun_index)
        if not entries or not base_data:
            return base_data
        req_start = adj_byte_offset
        req_end = adj_byte_offset + len(base_data)
        buf: bytearray | None = None
        for t_start, t_end, j1_off in entries:
            if t_end <= req_start or t_start >= req_end:
                continue
            ov_start = max(req_start, t_start)
            ov_end = min(req_end, t_end)
            ov_len = ov_end - ov_start
            if buf is None:
                buf = bytearray(base_data)
            dst_off = ov_start - req_start
            if j1_off is None:
                buf[dst_off : dst_off + ov_len] = b"\x00" * ov_len
            else:
                patch = self._read_j1(j1_off + (ov_start - t_start), ov_len)
                buf[dst_off : dst_off + ov_len] = patch
        return bytes(buf) if buf is not None else base_data


# ---------------------------------------------------------------------------
# /bd0/J2 & LBA 512 Ident Block — Physical-disk atomic write journal
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DiskIdentifier:
    """68-byte (`0x44`) ATA drive identity (`operator==(DiskIdentifier const&, DiskIdentifier const&)` @ `0x00476070`)."""

    model: str
    firmware: str
    serial: str
    raw: bytes = b""

    @property
    def is_empty(self) -> bool:
        if self.raw:
            return all(b in (0, 0x20) for b in self.raw)
        return not (self.model or self.firmware or self.serial)

    @classmethod
    def parse(cls, data: bytes | memoryview, offset: int = 0) -> DiskIdentifier:
        raw = bytes(data[offset : offset + DISK_IDENTIFIER_SIZE])
        if len(raw) < DISK_IDENTIFIER_SIZE:
            raise ValueError(f"DiskIdentifier too short: {len(raw)} bytes")
        model = raw[0x00:0x28].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
        firmware = raw[0x28:0x30].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
        serial = raw[0x30:0x44].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
        return cls(model=model, firmware=firmware, serial=serial, raw=raw)


@dataclass(frozen=True)
class J2IdentBlock:
    """On-disk 4 KiB J2 Ident Block at physical LBA `512` (`J2Manager::readIdentBlock` @ `0x0028d7b4`)."""

    magic: int
    crc_ok: bool
    disk_id: DiskIdentifier

    @classmethod
    def parse(cls, data: bytes) -> J2IdentBlock:
        if len(data) < J2_IDENT_BLOCK_SIZE:
            raise ValueError(f"J2 Ident Block too short: {len(data)} bytes")
        magic, crc_stored = struct.unpack_from("<II", data, 0)
        if magic != J2_IDENT_BLOCK_MAGIC:
            raise ValueError(f"Bad J2 Ident Block magic: 0x{magic:08x}")
        buf = bytearray(data[:J2_IDENT_BLOCK_SIZE])
        buf[4:8] = b"\x00\x00\x00\x00"
        crc_ok = crc32_zero(buf) == crc_stored
        disk_id = DiskIdentifier.parse(data, 0x08)
        return cls(magic=magic, crc_ok=crc_ok, disk_id=disk_id)


@dataclass(frozen=True)
class J2DiskHeader:
    """104-byte (`0x68`) per-drive header inside `/bd0/J2` (`operator<<(J2diskHeader)` @ `0x0028ae90`)."""

    index: int
    magic: int
    disk_id: DiskIdentifier
    disk_num: int
    valid: bool
    clean: tuple[bool, bool]
    active_buf: int
    journalette_offsets: tuple[int, int]  # Relative byte offsets from start of /bd0/J2
    payload_offsets: tuple[int, int]  # Relative byte offsets from start of /bd0/J2

    @property
    def has_valid_magic(self) -> bool:
        """True if `dh->magic` matches `J210` (`0x4A323130`) or `J20B` (`0x4A323042`).

        Verified in `J2Manager::Initialize` (`0x00295b88..0x00295bd4`) and
        `J2Manager::startSoft` (`0x00293780..0x00293798`).
        """
        return self.magic in J2_VALID_MAGICS

    @classmethod
    def parse(cls, data: bytes | memoryview, offset: int, index: int) -> J2DiskHeader:
        if offset + J2_DISK_HEADER_SIZE > len(data):
            raise ValueError(f"J2DiskHeader[{index}] truncated at 0x{offset:x}")
        magic, = struct.unpack_from("<I", data, offset)
        disk_id = DiskIdentifier.parse(data, offset + 0x04)
        disk_num, valid_raw = struct.unpack_from("<HH", data, offset + 0x48)
        clean0, clean1, active_buf, j0, p0, j1, p1 = struct.unpack_from("<7I", data, offset + 0x4C)
        return cls(
            index=index,
            magic=magic,
            disk_id=disk_id,
            disk_num=disk_num,
            valid=(valid_raw == 1),
            clean=(clean0 == 1, clean1 == 1),
            active_buf=active_buf,
            journalette_offsets=(j0, j1),
            payload_offsets=(p0, p1),
        )


@dataclass(frozen=True)
class J2Transaction:
    """Single 16-byte (`0x10`) physical-disk sector write inside a `J2AtomicSet`."""

    index: int
    clid: int
    phys_lba: int
    payload_sector_offset: int  # 512 B sector offset relative to journalette_base
    num_sectors_raw: int
    payload_file_offset: int  # Byte offset inside /bd0/J2

    @property
    def is_error_injected(self) -> bool:
        """Bit 15 (`0x8000`) marks lab error-injection (`J2Manager::doSpill` @ `0x004b312c`)."""
        return bool(self.num_sectors_raw & J2_TRAN_ERROR_INJECT_MASK)

    @property
    def num_sectors(self) -> int:
        return self.num_sectors_raw & ~J2_TRAN_ERROR_INJECT_MASK

    @property
    def phys_byte_offset(self) -> int:
        return self.phys_lba * SECTOR_BYTES

    @property
    def byte_length(self) -> int:
        return self.num_sectors * SECTOR_BYTES


@dataclass(frozen=True)
class J2AtomicSet:
    """Variable-length atomic commit set (`magic == 0x4A32`) in a `J2` journalette.

    `atomic_set_id` is a full 64-bit unsigned integer stored as four unaligned little-endian
    16-bit halfwords at `+0x02..+0x09` (verified in `J2Manager::commit` @ `0x00292f38..0x00292f60`
    and `J2Manager::Initialize` @ `0x002964d8..0x00296594`).
    """

    disk_num: int
    buffer_index: int
    offset_in_j2: int
    atomic_set_id: int
    extra_clids: int
    transactions: tuple[J2Transaction, ...]
    repaired: bool = False  # True if recovered via J2Manager::Initialize forward-repair


def _parse_atomic_set_at(
    mv: memoryview,
    cur: int,
    ctrl_end: int,
    j_base: int,
    disk_num: int,
    buf_idx: int,
    *,
    require_magic: bool = True,
    repaired: bool = False,
) -> tuple[J2AtomicSet | None, int, int | None]:
    """Parse one `J2AtomicSet` at byte offset `cur`.

    Returns `(set_or_None, next_offset, malformed_set_id_or_None)`. When a stamped
    (`0x4A32`) header declares transactions extending past `ctrl_end`, returns
    `(None, cur, set_id)` so callers can distinguish corruption from a normal unstamped
    terminator and reject the affected atomic set across all disks.
    """
    if cur + J2_ATOMIC_SET_HEADER_SIZE > ctrl_end:
        return None, cur, None
    s_magic, id0, id1, id2, id3, num_tran, ec_lo, ec_hi = struct.unpack_from("<8H", mv, cur)
    if require_magic and s_magic != J2_ATOMIC_SET_MAGIC:
        return None, cur, None
    set_id = id0 | (id1 << 16) | (id2 << 32) | (id3 << 48)
    extra_clids = ec_lo | (ec_hi << 16)
    trans_end = cur + J2_ATOMIC_SET_HEADER_SIZE + num_tran * J2_TRAN_SIZE
    if trans_end > ctrl_end:
        return None, cur, set_id
    trans: list[J2Transaction] = []
    for ti in range(num_tran):
        t_off = cur + J2_ATOMIC_SET_HEADER_SIZE + ti * J2_TRAN_SIZE
        c_lo, c_hi, l0, l1, l2, l3, pay_sec, n_sec = struct.unpack_from("<8H", mv, t_off)
        clid = c_lo | (c_hi << 16)
        lba = l0 | (l1 << 16) | (l2 << 32) | (l3 << 48)
        pay_file_off = j_base + pay_sec * SECTOR_BYTES
        trans.append(
            J2Transaction(
                index=ti,
                clid=clid,
                phys_lba=lba,
                payload_sector_offset=pay_sec,
                num_sectors_raw=n_sec,
                payload_file_offset=pay_file_off,
            )
        )
    aset = J2AtomicSet(
        disk_num=disk_num,
        buffer_index=buf_idx,
        offset_in_j2=cur,
        atomic_set_id=set_id,
        extra_clids=extra_clids,
        transactions=tuple(trans),
        repaired=repaired,
    )
    return aset, trans_end, None


@dataclass(frozen=True)
class J2Journal:
    """Parsed `/bd0/J2` physical-disk atomic write journal."""

    magic: int
    num_disks: int
    active_buffer: int
    disk_headers: tuple[J2DiskHeader, ...]
    atomic_sets: tuple[J2AtomicSet, ...]
    duplicate_disk_nums: tuple[int, ...] = ()
    overlapping_journalette_bases: tuple[int, ...] = ()
    corrupt_atomic_set_ids: tuple[int, ...] = ()
    truncated_dirty_slots: bool = False
    parse_warnings: tuple[str, ...] = ()

    @property
    def is_valid_magic(self) -> bool:
        return self.magic in J2_VALID_MAGICS

    @property
    def is_wiped(self) -> bool:
        return self.magic in J2_WIPED_MAGICS

    @property
    def repaired_set_count(self) -> int:
        return sum(1 for s in self.atomic_sets if s.repaired)

    @classmethod
    def parse(
        cls,
        data: bytes,
        *,
        include_clean_buffers: bool = False,
        repair_incomplete_sets: bool = True,
    ) -> J2Journal:
        if len(data) < J2_DISK_HEADER_OFFSET:
            raise ValueError(f"J2 buffer too short: {len(data)} bytes")
        magic, num_disks, active_buffer = struct.unpack_from("<3I", data, 0)
        if magic not in J2_VALID_MAGICS:
            return cls(
                magic=magic,
                num_disks=num_disks,
                active_buffer=active_buffer,
                disk_headers=(),
                atomic_sets=(),
            )

        max_hdrs = max(0, (len(data) - J2_DISK_HEADER_OFFSET) // J2_DISK_HEADER_SIZE)
        if num_disks > max_hdrs:
            raise ValueError(
                f"J2 truncated: header declares {num_disks} disk(s), "
                f"but buffer ({len(data)} bytes) holds only {max_hdrs} disk header(s)"
            )
        hdr_count = num_disks
        mv = memoryview(data)
        headers = tuple(
            J2DiskHeader.parse(mv, J2_DISK_HEADER_OFFSET + i * J2_DISK_HEADER_SIZE, i)
            for i in range(hdr_count)
        )

        # Reject duplicate valid disk_num headers and overlapping journalette control ranges
        # `[j_base, j_base + J2_CTRL_SIZE)` (including equal bases and clean slots) before
        # parsing or forward-repair so two slots can never alias or replay one disk's bytes
        # onto another member.
        valid_disk_num_counts: dict[int, int] = {}
        for hdr in headers:
            if hdr.valid and hdr.has_valid_magic:
                valid_disk_num_counts[hdr.disk_num] = valid_disk_num_counts.get(hdr.disk_num, 0) + 1
        duplicate_disk_nums = tuple(
            sorted(dnum for dnum, cnt in valid_disk_num_counts.items() if cnt > 1)
        )
        duplicate_disk_num_set = frozenset(duplicate_disk_nums)
        min_j_start = max(
            J2_JOURNALETTE_START, J2_DISK_HEADER_OFFSET + hdr_count * J2_DISK_HEADER_SIZE
        )
        valid_j_bases: list[int] = []
        for hdr in headers:
            if hdr.valid and hdr.has_valid_magic:
                for j_off in hdr.journalette_offsets:
                    if min_j_start <= j_off < len(data):
                        valid_j_bases.append(j_off)
        valid_j_bases.sort()
        overlapping_j_base_set: set[int] = set()
        for k in range(len(valid_j_bases) - 1):
            if valid_j_bases[k + 1] < valid_j_bases[k] + J2_CTRL_SIZE:
                overlapping_j_base_set.add(valid_j_bases[k])
                overlapping_j_base_set.add(valid_j_bases[k + 1])
        overlapping_journalette_bases = tuple(sorted(overlapping_j_base_set))
        all_j_starts = sorted(set(valid_j_bases))

        # Parse all 0x4A32-stamped sets per (hdr_index, buf_idx) and record the trailing
        # unstamped cursor `(j_base, cur, ctrl_end)` for J2Manager::Initialize forward-repair.
        sets_by_slot: dict[tuple[int, int], list[J2AtomicSet]] = {}
        tail_by_slot: dict[tuple[int, int], tuple[int, int, int]] = {}
        corrupt_set_ids: set[int] = set()
        parse_warnings: list[str] = []
        truncated_dirty_slots = False

        for hdr in headers:
            if not hdr.valid or not hdr.has_valid_magic or hdr.disk_num in duplicate_disk_num_set:
                continue
            buf_order = [1 - hdr.active_buf, hdr.active_buf] if hdr.active_buf in (0, 1) else [0, 1]
            for buf_idx in buf_order:
                is_clean_buf = hdr.clean[buf_idx]
                if not include_clean_buffers and is_clean_buf:
                    continue
                j_base = hdr.journalette_offsets[buf_idx]
                if j_base in overlapping_j_base_set:
                    continue
                if j_base < min_j_start or j_base >= len(data):
                    if not is_clean_buf:
                        truncated_dirty_slots = True
                        parse_warnings.append(
                            f"J2 disk #{hdr.disk_num} buf {buf_idx} dirty journalette offset "
                            f"0x{j_base:x} is out of bounds for buffer size 0x{len(data):x}; "
                            f"failing closed to prevent partial cross-disk replay"
                        )
                    continue
                next_j = next((o for o in all_j_starts if o > j_base), None)
                ctrl_limit = j_base + J2_CTRL_SIZE if next_j is None else min(j_base + J2_CTRL_SIZE, next_j)
                ctrl_end = min(len(data), ctrl_limit)
                eof_truncated_ctrl = len(data) < ctrl_limit
                cur = j_base
                slot_sets: list[J2AtomicSet] = []
                slot_malformed = False
                reached_clean_terminator = False
                while cur + J2_ATOMIC_SET_HEADER_SIZE <= ctrl_end:
                    aset, nxt, bad_id = _parse_atomic_set_at(
                        mv, cur, ctrl_end, j_base, hdr.disk_num, buf_idx, require_magic=True
                    )
                    if bad_id is not None:
                        corrupt_set_ids.add(bad_id)
                        slot_malformed = True
                        parse_warnings.append(
                            f"J2 disk #{hdr.disk_num} buf {buf_idx} stamped atomic set 0x{bad_id:x} "
                            f"at 0x{cur:x} extends past control area end 0x{ctrl_end:x}; "
                            f"rejecting atomic set 0x{bad_id:x} across all disks"
                        )
                        if not is_clean_buf and eof_truncated_ctrl:
                            truncated_dirty_slots = True
                        break
                    if aset is None:
                        reached_clean_terminator = True
                        break
                    slot_sets.append(aset)
                    cur = nxt

                # Inspect any trailing partial header bytes inside `[cur, ctrl_end)` so a
                # truncated stamped header (`0x4A32`) is never mistaken for a clean terminator.
                if not slot_malformed and not reached_clean_terminator:
                    rem = ctrl_end - cur
                    if rem >= 2:
                        s_magic, = struct.unpack_from("<H", mv, cur)
                        if s_magic == J2_ATOMIC_SET_MAGIC:
                            slot_malformed = True
                            if rem >= 10:
                                id0, id1, id2, id3 = struct.unpack_from("<4H", mv, cur + 2)
                                bad_id = id0 | (id1 << 16) | (id2 << 32) | (id3 << 48)
                                corrupt_set_ids.add(bad_id)
                                parse_warnings.append(
                                    f"J2 disk #{hdr.disk_num} buf {buf_idx} stamped atomic set "
                                    f"0x{bad_id:x} at 0x{cur:x} has truncated header ({rem} B < 16 B); "
                                    f"rejecting atomic set 0x{bad_id:x} across all disks"
                                )
                                if not is_clean_buf and eof_truncated_ctrl:
                                    truncated_dirty_slots = True
                            else:
                                if not is_clean_buf:
                                    truncated_dirty_slots = True
                                parse_warnings.append(
                                    f"J2 disk #{hdr.disk_num} buf {buf_idx} stamped atomic set at "
                                    f"0x{cur:x} truncated before full set ID ({rem} B); failing closed"
                                )
                        elif not is_clean_buf and eof_truncated_ctrl:
                            # Dirty slot ended at EOF with < 16 bytes remaining: cannot distinguish
                            # a clean terminator from a truncated unstamped forward-repair candidate.
                            slot_malformed = True
                            truncated_dirty_slots = True
                            parse_warnings.append(
                                f"J2 disk #{hdr.disk_num} buf {buf_idx} dirty control area truncated "
                                f"at EOF 0x{ctrl_end:x} ({rem} B < 16 B); cannot distinguish "
                                f"terminator from forward-repair candidate, failing closed"
                            )
                        else:
                            reached_clean_terminator = True
                    elif not is_clean_buf and eof_truncated_ctrl:
                        # Hit EOF inside a dirty control area before seeing an unstamped terminator
                        slot_malformed = True
                        truncated_dirty_slots = True
                        parse_warnings.append(
                            f"J2 disk #{hdr.disk_num} buf {buf_idx} dirty control area truncated at "
                            f"EOF 0x{ctrl_end:x} before terminator; failing closed"
                        )

                sets_by_slot[(hdr.index, buf_idx)] = slot_sets
                if not slot_malformed:
                    tail_by_slot[(hdr.index, buf_idx)] = (j_base, cur, ctrl_end)

        # Cross-disk incomplete-commit forward repair, verified directly from
        # `J2Manager::Initialize` (`0x00295f50..0x002965b4`) + `J2Manager::commit`
        # (`0x002926cc..0x002926f0`): commit writes all participating disks' headers &
        # payload before stamping 0x4A32 in ascending disk index order 0..numDisks-1.
        # If power cuts mid-stamp, an earlier disk `i` has `0x4A32` on `target_id` while a
        # later disk `j > i` has `magic != 0x4A32` at its tail slot with matching 64-bit
        # `atomicSetId == target_id`. Initialize repairs disk `j` forward (no rollback).
        if repair_incomplete_sets and magic == J2_MAGIC and hdr_count > 1 and active_buffer in (0, 1):
            for i in range(hdr_count - 1):
                hdr_i = headers[i]
                if not (
                    hdr_i.valid
                    and hdr_i.has_valid_magic
                    and hdr_i.disk_num not in duplicate_disk_num_set
                    and hdr_i.active_buf == active_buffer
                    and not hdr_i.clean[active_buffer]
                ):
                    continue
                i_sets = sets_by_slot.get((i, active_buffer))
                if not i_sets:
                    continue
                target_id = i_sets[-1].atomic_set_id
                if target_id == 0 or target_id in corrupt_set_ids:
                    continue
                for j in range(i + 1, hdr_count):
                    hdr_j = headers[j]
                    if not (
                        hdr_j.valid
                        and hdr_j.has_valid_magic
                        and hdr_j.disk_num not in duplicate_disk_num_set
                        and hdr_j.active_buf == active_buffer
                        and not hdr_j.clean[active_buffer]
                    ):
                        continue
                    tail = tail_by_slot.get((j, active_buffer))
                    if tail is None:
                        continue
                    j_sets = sets_by_slot.setdefault((j, active_buffer), [])
                    if j_sets and j_sets[-1].atomic_set_id >= target_id:
                        continue
                    j_base, cur, ctrl_end = tail
                    if cur + J2_ATOMIC_SET_HEADER_SIZE > ctrl_end:
                        continue
                    s_magic, id0, id1, id2, id3, num_tran = struct.unpack_from("<6H", mv, cur)
                    if s_magic == J2_ATOMIC_SET_MAGIC or num_tran == 0:
                        continue
                    cand_id = id0 | (id1 << 16) | (id2 << 32) | (id3 << 48)
                    if cand_id != target_id:
                        continue
                    repaired_set, nxt, bad_id = _parse_atomic_set_at(
                        mv,
                        cur,
                        ctrl_end,
                        j_base,
                        hdr_j.disk_num,
                        active_buffer,
                        require_magic=False,
                        repaired=True,
                    )
                    if bad_id is not None:
                        corrupt_set_ids.add(bad_id)
                        parse_warnings.append(
                            f"J2 disk #{hdr_j.disk_num} buf {active_buffer} forward-repair candidate "
                            f"0x{bad_id:x} at 0x{cur:x} extends past control area end 0x{ctrl_end:x}; "
                            f"rejecting atomic set 0x{bad_id:x} across all disks"
                        )
                    elif repaired_set is not None:
                        j_sets.append(repaired_set)
                        tail_by_slot[(j, active_buffer)] = (j_base, nxt, ctrl_end)

        # Collect sets in firmware replay order per disk: inactive buffer first, active buffer second,
        # preserving exact stored chain order (`J2Manager::doSpill` @ `0x004b3200..0x004b3218`), and
        # excluding any atomic_set_id found malformed on any disk. If a truncated dirty slot made
        # cross-disk membership unknowable, fail closed with zero replayable sets.
        all_sets: list[J2AtomicSet] = []
        if not truncated_dirty_slots:
            for hdr in headers:
                if not hdr.valid or not hdr.has_valid_magic or hdr.disk_num in duplicate_disk_num_set:
                    continue
                buf_order = [1 - hdr.active_buf, hdr.active_buf] if hdr.active_buf in (0, 1) else [0, 1]
                for buf_idx in buf_order:
                    for aset in sets_by_slot.get((hdr.index, buf_idx), ()):
                        if aset.atomic_set_id not in corrupt_set_ids:
                            all_sets.append(aset)

        return cls(
            magic=magic,
            num_disks=num_disks,
            active_buffer=active_buffer,
            disk_headers=headers,
            atomic_sets=tuple(all_sets),
            duplicate_disk_nums=duplicate_disk_nums,
            overlapping_journalette_bases=overlapping_journalette_bases,
            corrupt_atomic_set_ids=tuple(sorted(corrupt_set_ids)),
            truncated_dirty_slots=truncated_dirty_slots,
            parse_warnings=tuple(parse_warnings),
        )

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        include_clean_buffers: bool = False,
        repair_incomplete_sets: bool = True,
    ) -> J2Journal:
        return cls.parse(
            Path(path).read_bytes(),
            include_clean_buffers=include_clean_buffers,
            repair_incomplete_sets=repair_incomplete_sets,
        )


class J2ReplayOverlay:
    """Read-only in-memory physical-disk sector overlay derived from `/bd0/J2`."""

    def __init__(
        self,
        j2_source: bytes | Path | str,
        *,
        disk_map: Mapping[int, int] | None = None,
        include_clean_buffers: bool = False,
        repair_incomplete_sets: bool = True,
        max_bytes: int | None = None,
    ) -> None:
        if isinstance(j2_source, (bytes, bytearray, memoryview)):
            self._raw = bytes(j2_source[:max_bytes]) if max_bytes is not None else bytes(j2_source)
        elif max_bytes is not None:
            with Path(j2_source).open("rb") as fh:
                self._raw = fh.read(max_bytes)
        else:
            self._raw = Path(j2_source).read_bytes()

        self.journal = J2Journal.parse(
            self._raw,
            include_clean_buffers=include_clean_buffers,
            repair_incomplete_sets=repair_incomplete_sets,
        )
        self.disk_map: dict[int, int] = dict(disk_map) if disk_map else {}
        self.warnings: list[str] = []

        # Keyed by j2 disk_num -> list of (phys_start_byte, phys_end_byte, payload_offset_in_raw)
        self._by_j2_disk: dict[int, list[tuple[int, int, int]]] = {}
        self.applied_transactions: int = 0
        self.skipped_error_injected: int = 0

        if not self.journal.is_valid_magic:
            self.warnings.append(
                f"J2 magic is 0x{self.journal.magic:08x} (expected 0x{J2_MAGIC:08x}); "
                f"no J2 entries will be replayed"
            )
            return

        duplicate_disk_num_set = frozenset(self.journal.duplicate_disk_nums)
        for dnum in self.journal.duplicate_disk_nums:
            self.warnings.append(
                f"J2 has multiple valid disk headers claiming disk_num={dnum}; "
                f"rejecting disk_num={dnum} from replay and binding"
            )
        overlapping_j_base_set = frozenset(self.journal.overlapping_journalette_bases)
        if self.journal.overlapping_journalette_bases:
            bases_str = ", ".join(f"0x{jb:x}" for jb in self.journal.overlapping_journalette_bases)
            self.warnings.append(
                f"J2 has journalette slots with overlapping control areas at base offset(s) "
                f"{bases_str}; rejecting all involved slots from replay"
            )

        self.warnings.extend(self.journal.parse_warnings)

        if self.journal.repaired_set_count:
            self.warnings.append(
                f"J2 forward-repaired {self.journal.repaired_set_count} incomplete cross-disk "
                f"atomic set(s) (matching J2Manager::Initialize @ 0x00296518)"
            )

        # Compute strict per-(disk_num, buf_idx) payload arena bounds `[payload_start, payload_end)`
        # validated against the documented `J2_CTRL_SIZE` (`0x4400`) geometry so malformed headers or
        # transactions cannot read control headers or another journalette's payload.
        min_j_start = max(
            J2_JOURNALETTE_START,
            J2_DISK_HEADER_OFFSET + len(self.journal.disk_headers) * J2_DISK_HEADER_SIZE,
        )
        all_j_starts = sorted(
            {
                j_off
                for h in self.journal.disk_headers
                if h.valid and h.has_valid_magic
                for j_off in h.journalette_offsets
                if min_j_start <= j_off < len(self._raw)
            }
        )
        payload_bounds: dict[tuple[int, int], tuple[int, int]] = {}
        for h in self.journal.disk_headers:
            if not (h.valid and h.has_valid_magic) or h.disk_num in duplicate_disk_num_set:
                continue
            for buf_idx in (0, 1):
                if not include_clean_buffers and h.clean[buf_idx]:
                    continue
                j_base = h.journalette_offsets[buf_idx]
                p_base = h.payload_offsets[buf_idx]
                if j_base < min_j_start or j_base >= len(self._raw) or j_base in overlapping_j_base_set:
                    continue
                min_p_start = j_base + J2_CTRL_SIZE
                next_j = next((o for o in all_j_starts if o > j_base), len(self._raw))
                p_end = min(len(self._raw), j_base + J2_JOURNALETTE_STRIDE, next_j)
                if p_base < min_p_start:
                    self.warnings.append(
                        f"J2 disk #{h.disk_num} buf {buf_idx} has payload_offset 0x{p_base:x} "
                        f"inside control area (< 0x{min_p_start:x}); clamping payload arena start "
                        f"to 0x{min_p_start:x}"
                    )
                    p_start = min_p_start
                else:
                    p_start = p_base
                if p_start >= p_end:
                    self.warnings.append(
                        f"J2 disk #{h.disk_num} buf {buf_idx} has empty/out-of-bounds payload "
                        f"arena [0x{p_start:x}:0x{p_end:x}]; skipping buffer"
                    )
                    continue
                payload_bounds[(h.disk_num, buf_idx)] = (p_start, p_end)

        # Pass 1: validate every atomic set's transactions atomically across all disks so a
        # malformed transaction on one disk never causes partial/torn cross-disk set replay.
        rejected_set_ids: set[int] = set(self.journal.corrupt_atomic_set_ids)
        for aset in self.journal.atomic_sets:
            if aset.atomic_set_id in rejected_set_ids:
                continue
            bounds = payload_bounds.get((aset.disk_num, aset.buffer_index))
            if bounds is None:
                rejected_set_ids.add(aset.atomic_set_id)
                self.warnings.append(
                    f"Rejecting J2 atomic set 0x{aset.atomic_set_id:x} across all disks: "
                    f"disk #{aset.disk_num} buf {aset.buffer_index} has no valid payload arena"
                )
                continue
            p_start, p_end = bounds
            for tr in aset.transactions:
                if tr.is_error_injected or tr.num_sectors == 0:
                    continue
                end_off = tr.payload_file_offset + tr.byte_length
                if tr.payload_file_offset < p_start or end_off > p_end:
                    rejected_set_ids.add(aset.atomic_set_id)
                    self.warnings.append(
                        f"Rejecting J2 atomic set 0x{aset.atomic_set_id:x} across all disks "
                        f"(disk={aset.disk_num}, buf={aset.buffer_index}, tx={tr.index}): payload "
                        f"[0x{tr.payload_file_offset:x}:0x{end_off:x}] outside buffer payload arena "
                        f"[0x{p_start:x}:0x{p_end:x}]"
                    )
                    break

        # Pass 2: replay validated atomic sets per disk in firmware `J2Manager::startSoft`
        # (`0x00293b64..0x00293b88`) + `J2Manager::doSpill` (`0x004b3200..0x004b3218`) order:
        # inactive buffer first, active buffer second, preserving exact stored `offset_in_j2` chain.
        active_by_disk = {
            h.disk_num: h.active_buf
            for h in self.journal.disk_headers
            if h.valid and h.has_valid_magic and h.disk_num not in duplicate_disk_num_set
        }
        ordered_sets = sorted(
            (s for s in self.journal.atomic_sets if s.atomic_set_id not in rejected_set_ids),
            key=lambda s: (
                s.disk_num,
                1 if s.buffer_index == active_by_disk.get(s.disk_num, s.buffer_index) else 0,
                s.offset_in_j2,
            ),
        )
        for aset in ordered_sets:
            for tr in aset.transactions:
                if tr.is_error_injected:
                    self.skipped_error_injected += 1
                    continue
                if tr.num_sectors == 0:
                    continue
                self._by_j2_disk.setdefault(aset.disk_num, []).append(
                    (tr.phys_byte_offset, tr.phys_byte_offset + tr.byte_length, tr.payload_file_offset)
                )
                self.applied_transactions += 1

    def bind_all_disks(self, ident_by_ld: Mapping[int, J2IdentBlock | None]) -> dict[int, int]:
        """Resolve 1-to-1 `ld -> j2_disk_num` bindings across all opened disks (order-independent).

        Matches firmware `J2Manager::startSoft` (`0x00293658..0x002937a8`) &
        `operator==(DiskIdentifier const&, DiskIdentifier const&)` (`0x00476070`):
          1. Explicit `disk_map` (`j2_disk_num -> ld`).
          2. Unique exact 68-byte raw `DiskIdentifier.raw` match against the disk's CRC-valid
             on-disk LBA `512` `B10C` Ident Block.

        Never guesses by `diskNum == ld` when an Ident Block is missing or unreadable (which
        would corrupt a bay-swapped member); warns if any journalette with pending writes
        remains unbound.
        """
        bindings: dict[int, int] = {}
        claimed_j2: set[int] = set()
        duplicate_disk_num_set = frozenset(self.journal.duplicate_disk_nums)
        lds = sorted(ident_by_ld.keys())

        # Pass 1: explicit `disk_map` (`j2_disk_num -> ld`)
        for j2_num, mapped_ld in self.disk_map.items():
            if j2_num in duplicate_disk_num_set:
                self.warnings.append(
                    f"Ignoring explicit --j2-disk-map {j2_num}={mapped_ld}: "
                    f"J2 has duplicate valid headers claiming disk_num={j2_num}"
                )
                continue
            if mapped_ld not in ident_by_ld:
                self.warnings.append(
                    f"Ignoring explicit --j2-disk-map {j2_num}={mapped_ld}: "
                    f"Logical Disk #{mapped_ld} is not open"
                )
                continue
            if mapped_ld in bindings:
                self.warnings.append(
                    f"Ignoring duplicate --j2-disk-map {j2_num}={mapped_ld}: "
                    f"Logical Disk #{mapped_ld} is already bound to J2 disk #{bindings[mapped_ld]}"
                )
                continue
            if j2_num not in claimed_j2:
                bindings[mapped_ld] = j2_num
                claimed_j2.add(j2_num)

        # Pass 2: unique raw 68-byte `DiskIdentifier.raw` matches
        unmapped_hdrs = [
            hdr
            for hdr in self.journal.disk_headers
            if (
                hdr.valid
                and hdr.has_valid_magic
                and hdr.disk_num not in duplicate_disk_num_set
                and hdr.disk_num not in claimed_j2
                and not hdr.disk_id.is_empty
            )
        ]
        hdrs_by_raw: dict[bytes, list[J2DiskHeader]] = {}
        for hdr in unmapped_hdrs:
            hdrs_by_raw.setdefault(hdr.disk_id.raw, []).append(hdr)

        lds_by_raw: dict[bytes, list[int]] = {}
        for ld in lds:
            if ld in bindings:
                continue
            ident = ident_by_ld[ld]
            if ident is None or not ident.crc_ok or ident.disk_id.is_empty:
                continue
            lds_by_raw.setdefault(ident.disk_id.raw, []).append(ld)

        for raw_id, matched_lds in lds_by_raw.items():
            matched_hdrs = hdrs_by_raw.get(raw_id, [])
            if not matched_hdrs:
                continue
            if len(matched_lds) == 1 and len(matched_hdrs) == 1:
                ld = matched_lds[0]
                j2_num = matched_hdrs[0].disk_num
                if j2_num in claimed_j2:
                    self.warnings.append(
                        f"Skipping J2 binding LD #{ld} -> J2 disk #{j2_num}: "
                        f"J2 disk #{j2_num} is already bound"
                    )
                    continue
                bindings[ld] = j2_num
                claimed_j2.add(j2_num)
            else:
                self.warnings.append(
                    f"Ambiguous J2 DiskIdentifier match between LDs {matched_lds} and "
                    f"J2 journalette disk(s) {[h.disk_num for h in matched_hdrs]}; "
                    f"pass --j2-disk-map J2_DISK=LD to bind explicitly"
                )

        # Warn if any journalette with pending writes remains unbound
        for j2_num in sorted(self._by_j2_disk):
            if j2_num not in claimed_j2:
                tx_cnt = len(self._by_j2_disk[j2_num])
                self.warnings.append(
                    f"J2 journalette disk #{j2_num} has {tx_cnt} pending write(s) but could not be "
                    f"bound to any opened member (missing/unreadable LBA 512 B10C Ident Block or "
                    f"no unique 68-byte identity match); pass --j2-disk-map {j2_num}=<LD> to bind explicitly"
                )

        return bindings

    def read_full_disk_range(
        self, j2_disk_num: int, phys_byte_offset: int, length: int
    ) -> bytes | None:
        """Return replayed bytes directly if J2 writes cover 100% of `[phys_byte_offset, +length)`."""
        entries = self._by_j2_disk.get(j2_disk_num)
        if not entries or length <= 0:
            return None
        req_start = phys_byte_offset
        req_end = phys_byte_offset + length
        intervals = [(w_start, w_end) for w_start, w_end, _ in entries]
        if not _intervals_cover_range(intervals, req_start, req_end):
            return None
        buf = bytearray(length)
        for w_start, w_end, raw_off in entries:
            if w_end <= req_start or w_start >= req_end:
                continue
            ov_start = max(req_start, w_start)
            ov_end = min(req_end, w_end)
            ov_len = ov_end - ov_start
            src_off = raw_off + (ov_start - w_start)
            dst_off = ov_start - req_start
            buf[dst_off : dst_off + ov_len] = self._raw[src_off : src_off + ov_len]
        return bytes(buf)

    def apply_to_disk_read(self, j2_disk_num: int, phys_byte_offset: int, base_data: bytes) -> bytes:
        """Overlay replayed J2 physical writes onto a raw disk byte slice."""
        entries = self._by_j2_disk.get(j2_disk_num)
        if not entries or not base_data:
            return base_data
        req_start = phys_byte_offset
        req_end = phys_byte_offset + len(base_data)
        buf: bytearray | None = None
        for w_start, w_end, raw_off in entries:
            if w_end <= req_start or w_start >= req_end:
                continue
            ov_start = max(req_start, w_start)
            ov_end = min(req_end, w_end)
            ov_len = ov_end - ov_start
            if buf is None:
                buf = bytearray(base_data)
            src_off = raw_off + (ov_start - w_start)
            dst_off = ov_start - req_start
            buf[dst_off : dst_off + ov_len] = self._raw[src_off : src_off + ov_len]
        return bytes(buf) if buf is not None else base_data


# ---------------------------------------------------------------------------
# Hibernation directory discovery helper (`/bd0` dump folder)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class HibDirDiscovery:
    """Resolved `/bd0` hibernation dump artifacts from a directory.

    `j1_tags_path`, `j1_data_path`, and `j2_path` list all files present on disk (so
    `inspect-journal` can inspect clean, incomplete, or CRC-failed dumps). The `replay_*`
    paths include ONLY regions that pass `vxWorks` `hibInitialize` & `hibCopyBack`
    eligibility checks (512 B v2 `hibHdr`, `isDirty != 0`, `isComplete != 0`, file size
    `>= region.size`, and IEEE CRC-32 match over `[0:region.size)`).
    """

    hib_dir: Path
    hib_hdr_path: Path | None
    hib_hdr: HibHdr | None
    j1_tags_path: Path | None
    j1_data_path: Path | None
    j2_path: Path | None
    replay_j1_tags_path: Path | None
    replay_j1_data_path: Path | None
    replay_j2_path: Path | None
    warnings: tuple[str, ...]
    replay_j1_tags_size: int | None = None
    replay_j1_data_size: int | None = None
    replay_j2_size: int | None = None


def discover_hib_dir(hib_dir: str | Path) -> HibDirDiscovery:
    """Locate `hibHdr`, `J1TAGS`, `J1`, and `J2` inside an extracted `/bd0` DOM directory.

    Enforces `vxWorks` `hibInitialize` (`0x01080290`, `0x010802e8`, `0x0108060c..0x01080784`)
    and `hibCopyBack` (`0x0107fddc..0x0107fde0`, `0x0107fef8..0x0107ff78`) auto-replay gating:
    a region is replay-eligible only when `hibHdr` is a valid 512-byte v2 header,
    `region.is_dirty`, `region.is_complete`, the file length satisfies `region.size`, and
    IEEE CRC-32 matches (or `crc32 == 0`). All present files remain exposed on the non-`replay_*`
    attributes for inspection even if `hibHdr` is damaged.
    """
    root = Path(hib_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"Hibernation directory not found: {root}")

    # Case-insensitive filename lookup so FAT16 dumps (`HIBHDR` / `hibHdr` / `j2`) all work.
    entries_by_upper: dict[str, Path] = {}
    for child in sorted(root.iterdir()):
        if child.is_file():
            entries_by_upper.setdefault(child.name.upper(), child)

    hib_hdr_path = entries_by_upper.get("HIBHDR")
    j1_tags_path = entries_by_upper.get("J1TAGS")
    j1_data_path = entries_by_upper.get("J1")
    j2_path = entries_by_upper.get("J2")

    warnings: list[str] = []
    hib_hdr: HibHdr | None = None
    replay_eligible: dict[str, Path] = {}
    replay_sizes: dict[str, int] = {}

    if hib_hdr_path is None:
        warnings.append(
            f"No hibHdr found in {root}; skipping automatic journal replay "
            f"(pass --j2 / --j1-tags explicitly to replay without hibHdr gating)"
        )
    else:
        try:
            hib_hdr = HibHdr.from_file(hib_hdr_path)
        except (OSError, ValueError) as exc:
            warnings.append(
                f"Failed to parse hibHdr in {root} ({exc}); skipping automatic journal replay"
            )
        else:
            region_files = {
                "J2": j2_path,
                "J1": j1_data_path,
                "J1TAGS": j1_tags_path,
            }
            if not hib_hdr.is_valid:
                warnings.append(
                    f"hibHdr in {root} is invalid/unsupported "
                    f"(version={hib_hdr.version}, flags={hib_hdr.flags}, regions={hib_hdr.num_regions}); "
                    f"skipping automatic journal replay"
                )
            else:
                for reg in hib_hdr.regions:
                    key = reg.name.upper()
                    if key not in region_files:
                        continue
                    fpath = region_files[key]
                    if not reg.is_dirty:
                        continue
                    if not reg.is_complete:
                        warnings.append(
                            f"hibHdr marks region {reg.name!r} DIRTY but NOT COMPLETE (isComplete=0); "
                            f"skipping automatic replay (matches vxWorks hibInitialize @ 0x0108060c)"
                        )
                        continue
                    if fpath is None:
                        warnings.append(
                            f"hibHdr marks region {reg.name!r} as DIRTY+COMPLETE, but {Path(reg.path).name} "
                            f"was not found in {root}"
                        )
                        continue
                    actual_size = fpath.stat().st_size
                    if reg.size == 0 or actual_size < reg.size:
                        warnings.append(
                            f"hibHdr region {reg.name!r} ({fpath.name}) is truncated/empty "
                            f"({actual_size} B vs declared {reg.size} B); skipping automatic replay "
                            f"(matches vxWorks hibCopyBack @ 0x0107fddc)"
                        )
                        continue
                    ok, calc = verify_hib_region_crc(reg, fpath)
                    if not ok:
                        warnings.append(
                            f"hibHdr CRC mismatch for {reg.name} ({fpath.name}): "
                            f"stored=0x{reg.crc32:08X}, computed=0x{calc:08X}; skipping automatic replay"
                        )
                        continue
                    replay_eligible[key] = fpath
                    replay_sizes[key] = reg.size

    return HibDirDiscovery(
        hib_dir=root,
        hib_hdr_path=hib_hdr_path,
        hib_hdr=hib_hdr,
        j1_tags_path=j1_tags_path,
        j1_data_path=j1_data_path,
        j2_path=j2_path,
        replay_j1_tags_path=replay_eligible.get("J1TAGS"),
        replay_j1_data_path=replay_eligible.get("J1"),
        replay_j2_path=replay_eligible.get("J2"),
        warnings=tuple(warnings),
        replay_j1_tags_size=replay_sizes.get("J1TAGS"),
        replay_j1_data_size=replay_sizes.get("J1"),
        replay_j2_size=replay_sizes.get("J2"),
    )
