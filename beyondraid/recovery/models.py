"""BeyondRAID on-disk binary data structures and redundancy geometry models.

Every struct offset, bitfield, and redundancy geometry rule in this module is
verified directly against unstripped Drobo 5N `runesa.vxe` (firmware 4.2.1) and
validated on a live 3 x 500 GB + 250 GB mSATA Drobo 5N disk pack.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import BinaryIO

from .crc import crc32_ieee, crc32_zero

SECTOR_BYTES = 512
CLUSTER_SECTORS = 8
CLUSTER_BYTES = CLUSTER_SECTORS * SECTOR_BYTES  # 4096 bytes
REGIONS_PER_DATA_ZONE = 24
MAX_ZONE_REGIONS = 72
CAT_ENTRY_BYTES = 7
CAT_ENTRIES_PER_SECTOR = 73  # 73 * 7 = 511 B + 1 trailing zero pad byte per 512 B sector

DIS_MAGIC = 0xFEEDBEEF
DIS_SENTINEL = 0xDEADC01D
DIS_EXPUNGE_MAGIC = 0xFACEBEAD
ZIS_MAGIC = b"lbaTenoZ"  # "ZoneTabl" stored as two LE uint32 words
Z0IT_MAGIC = b"InfoTabl"
CLT_MAGIC = b"CATLooku"
RMMD_MAGIC = b"RMMD"

ZONE_ENTRY_SIZE = 456  # Exact on-disk stride of ZoneTable::ZoneTableEntry


class RedundancyType(IntEnum):
    """ZoneTableEntry redundancy modes (exact enum from `zoneTable.go` & `runesa.vxe`)."""

    NONE = 0
    SELF_MIRRORED = 1
    MIRRORED = 2
    VSTRIPE3 = 3
    VSTRIPE4 = 4
    VSTRIPE5 = 5
    VSTRIPE7 = 6
    HSTRIPE3 = 7
    HSTRIPE4 = 8
    HSTRIPE5 = 9
    HSTRIPE7 = 10
    HSTRIPE9 = 11
    MIRRORED3 = 12
    DRSTRIPE4 = 13
    DRSTRIPE5 = 14
    DRSTRIPE6 = 15
    DRSTRIPE8 = 16
    DRSTRIPE10 = 17
    MSTRIPE4 = 18
    MSTRIPE6 = 19
    MSTRIPE8 = 20
    MSTRIPE12 = 21
    M3STRIPE6 = 22
    M3STRIPE9 = 23
    M3STRIPE12 = 24
    PQSTRIPE4 = 25
    PQSTRIPE5 = 26
    PQSTRIPE6 = 27
    PQSTRIPE8 = 28
    PQSTRIPE10 = 29

    @property
    def stripe_width(self) -> int:
        """Total logical columns across the stripe (`ZoneTableEntry::GetStripeWidth`)."""
        return _STRIPE_WIDTH.get(self, 0)

    @property
    def data_width(self) -> int:
        """Number of data columns per stripe (`ZoneTableEntry::GetStripeDataWidth`)."""
        return _DATA_WIDTH.get(self, 0)

    @property
    def regs_per_col(self) -> int:
        """Regions per column (`24 // data_width`)."""
        dw = self.data_width
        return REGIONS_PER_DATA_ZONE // dw if dw else 0

    @property
    def region_count(self) -> int:
        """Total active region slots used in `ZoneTableEntry` (`GetRegionCount`)."""
        if self == RedundancyType.NONE:
            return 24
        if self in (RedundancyType.SELF_MIRRORED, RedundancyType.MIRRORED):
            return 48
        if self == RedundancyType.MIRRORED3:
            return 72
        if self.is_mstripe:
            return 48
        if self.is_m3stripe:
            return 72
        if self.stripe_width and self.data_width:
            return self.stripe_width * (REGIONS_PER_DATA_ZONE // self.data_width)
        return 0

    @property
    def default_block_size(self) -> int:
        """Default stripe chunk size in bytes (`GetDefaultStripeBlockSize`)."""
        if self in (RedundancyType.DRSTRIPE5, RedundancyType.DRSTRIPE6):
            return 0x3000  # 12 KiB
        if self.is_pqstripe:
            return 0x8000  # 32 KiB
        return 0x4000  # 16 KiB

    @property
    def is_mirrored(self) -> bool:
        return self in (
            RedundancyType.SELF_MIRRORED,
            RedundancyType.MIRRORED,
            RedundancyType.MIRRORED3,
        )

    @property
    def is_vstripe(self) -> bool:
        return self in (
            RedundancyType.VSTRIPE3,
            RedundancyType.VSTRIPE4,
            RedundancyType.VSTRIPE5,
            RedundancyType.VSTRIPE7,
        )

    @property
    def is_hstripe(self) -> bool:
        return self in (
            RedundancyType.HSTRIPE3,
            RedundancyType.HSTRIPE4,
            RedundancyType.HSTRIPE5,
            RedundancyType.HSTRIPE7,
            RedundancyType.HSTRIPE9,
        )

    @property
    def is_mstripe(self) -> bool:
        return self in (
            RedundancyType.MSTRIPE4,
            RedundancyType.MSTRIPE6,
            RedundancyType.MSTRIPE8,
            RedundancyType.MSTRIPE12,
        )

    @property
    def is_m3stripe(self) -> bool:
        return self in (
            RedundancyType.M3STRIPE6,
            RedundancyType.M3STRIPE9,
            RedundancyType.M3STRIPE12,
        )

    @property
    def is_drstripe(self) -> bool:
        return self in (
            RedundancyType.DRSTRIPE4,
            RedundancyType.DRSTRIPE5,
            RedundancyType.DRSTRIPE6,
            RedundancyType.DRSTRIPE8,
            RedundancyType.DRSTRIPE10,
        )

    @property
    def rdp_prime(self) -> int:
        """Prime modulus p for DRStripe Row-Diagonal Parity (RDP), or 0 if not DRStripe."""
        return _RDP_PRIME.get(self, 0)

    @property
    def rdp_rows(self) -> int:
        """Stripe rows per DRStripe super-stripe (`p - 1`), or 0 if not DRStripe."""
        p = self.rdp_prime
        return p - 1 if p else 0

    @property
    def rdp_zero_pad_cols(self) -> int:
        """Leading virtual zero-padded data columns in DRStripe (`(p - 1) - data_width`).

        Verified in `ZoneManager::RecoverDRStripeBlockWithData` (`runesa.vxe` 0x004f17a8):
        DRStripe5 pads column 0 with zeros (`W=5->6`, `p=5`);
        DRStripe10 pads columns 0 and 1 with zeros (`W=10->12`, `p=11`).
        """
        rows = self.rdp_rows
        return (rows - self.data_width) if rows else 0

    @property
    def is_pqstripe(self) -> bool:
        return self in (
            RedundancyType.PQSTRIPE4,
            RedundancyType.PQSTRIPE5,
            RedundancyType.PQSTRIPE6,
            RedundancyType.PQSTRIPE8,
            RedundancyType.PQSTRIPE10,
        )

    @property
    def is_dual_redundancy(self) -> bool:
        return (
            self == RedundancyType.MIRRORED3
            or self.is_drstripe
            or self.is_m3stripe
            or self.is_pqstripe
        )


_STRIPE_WIDTH: dict[RedundancyType, int] = {
    RedundancyType.NONE: 1,
    RedundancyType.SELF_MIRRORED: 2,
    RedundancyType.MIRRORED: 2,
    RedundancyType.VSTRIPE3: 3,
    RedundancyType.VSTRIPE4: 4,
    RedundancyType.VSTRIPE5: 5,
    RedundancyType.VSTRIPE7: 7,
    RedundancyType.HSTRIPE3: 3,
    RedundancyType.HSTRIPE4: 4,
    RedundancyType.HSTRIPE5: 5,
    RedundancyType.HSTRIPE7: 7,
    RedundancyType.HSTRIPE9: 9,
    RedundancyType.MIRRORED3: 3,
    RedundancyType.DRSTRIPE4: 4,
    RedundancyType.DRSTRIPE5: 5,
    RedundancyType.DRSTRIPE6: 6,
    RedundancyType.DRSTRIPE8: 8,
    RedundancyType.DRSTRIPE10: 10,
    RedundancyType.MSTRIPE4: 4,
    RedundancyType.MSTRIPE6: 6,
    RedundancyType.MSTRIPE8: 8,
    RedundancyType.MSTRIPE12: 12,
    RedundancyType.M3STRIPE6: 6,
    RedundancyType.M3STRIPE9: 9,
    RedundancyType.M3STRIPE12: 12,
    RedundancyType.PQSTRIPE4: 4,
    RedundancyType.PQSTRIPE5: 5,
    RedundancyType.PQSTRIPE6: 6,
    RedundancyType.PQSTRIPE8: 8,
    RedundancyType.PQSTRIPE10: 10,
}

_DATA_WIDTH: dict[RedundancyType, int] = {
    RedundancyType.NONE: 1,
    RedundancyType.SELF_MIRRORED: 1,
    RedundancyType.MIRRORED: 1,
    RedundancyType.VSTRIPE3: 2,
    RedundancyType.VSTRIPE4: 3,
    RedundancyType.VSTRIPE5: 4,
    RedundancyType.VSTRIPE7: 6,
    RedundancyType.HSTRIPE3: 2,
    RedundancyType.HSTRIPE4: 3,
    RedundancyType.HSTRIPE5: 4,
    RedundancyType.HSTRIPE7: 6,
    RedundancyType.HSTRIPE9: 8,
    RedundancyType.MIRRORED3: 1,
    RedundancyType.DRSTRIPE4: 2,
    RedundancyType.DRSTRIPE5: 3,
    RedundancyType.DRSTRIPE6: 4,
    RedundancyType.DRSTRIPE8: 6,
    RedundancyType.DRSTRIPE10: 8,
    RedundancyType.MSTRIPE4: 2,
    RedundancyType.MSTRIPE6: 3,
    RedundancyType.MSTRIPE8: 4,
    RedundancyType.MSTRIPE12: 6,
    RedundancyType.M3STRIPE6: 2,
    RedundancyType.M3STRIPE9: 3,
    RedundancyType.M3STRIPE12: 4,
    RedundancyType.PQSTRIPE4: 2,
    RedundancyType.PQSTRIPE5: 3,
    RedundancyType.PQSTRIPE6: 4,
    RedundancyType.PQSTRIPE8: 6,
    RedundancyType.PQSTRIPE10: 8,
}

_RDP_PRIME: dict[RedundancyType, int] = {
    RedundancyType.DRSTRIPE4: 3,   # data=2, pad=0, rows=2, super-stripe = 4 * 16 KiB
    RedundancyType.DRSTRIPE5: 5,   # data=3, pad=1, rows=4, super-stripe = 12 * 12 KiB
    RedundancyType.DRSTRIPE6: 5,   # data=4, pad=0, rows=4, super-stripe = 16 * 12 KiB
    RedundancyType.DRSTRIPE8: 7,   # data=6, pad=0, rows=6, super-stripe = 36 * 16 KiB
    RedundancyType.DRSTRIPE10: 11, # data=8, pad=2, rows=10, super-stripe = 80 * 16 KiB
}


@dataclass(frozen=True)
class DisHeader:
    """LBA 0 Disk Info Sector (`DIS`)."""

    section_a_version: int
    pack_id: int
    ld: int
    ld_mask: int
    section_a_crc_ok: bool

    dis_version: int
    global_meta_minor: int
    global_meta_major: int
    pack_uuid: bytes
    max_bays: int
    active_ld_mask: int
    model: str
    zm_replicas: tuple[tuple[int, int], ...]  # tuple of (ld, region_num)
    disk_flags: int
    sequence: int
    primary_rmmd_lba: int
    backup_rmmd_lba: int
    pack_crc_ok: bool
    per_disk_crc_ok: bool
    expunge_crc_ok: bool
    expunge_status: str

    @property
    def is_cache_ssd(self) -> bool:
        """True if disk type flag bit 0x02000000 (mSATA/SSD accelerator cache) is set."""
        return bool(self.disk_flags & 0x02000000)

    @property
    def is_expunged(self) -> bool:
        return self.expunge_status != "NOT EXPUNGED"

    @classmethod
    def parse(cls, sector: bytes) -> DisHeader:
        if len(sector) < SECTOR_BYTES:
            raise ValueError(f"DIS sector too short: {len(sector)} bytes")

        magic_a, ver_a = struct.unpack_from("<II", sector, 0x000)
        if magic_a != DIS_MAGIC:
            raise ValueError(f"Not a BeyondRAID DIS sector (magic=0x{magic_a:08x})")

        pack_id_a, = struct.unpack_from("<I", sector, 0x00C)
        ld_a, ld_mask_a = struct.unpack_from("<II", sector, 0x044)
        sentinel_a, crc_a = struct.unpack_from("<II", sector, 0x05C)
        if sentinel_a != DIS_SENTINEL:
            raise ValueError(f"DIS Section A sentinel mismatch: 0x{sentinel_a:08x}")
        section_a_crc_ok = crc32_zero(sector[0x000:0x060]) == crc_a

        pack_crc_stored, pack_sec_size = struct.unpack_from("<II", sector, 0x064)
        magic_b, dis_ver = struct.unpack_from("<II", sector, 0x06C)
        if magic_b != DIS_MAGIC:
            raise ValueError(f"DIS Section B magic mismatch: 0x{magic_b:08x}")

        meta_minor, meta_major = struct.unpack_from("<HH", sector, 0x074)
        pack_id_b, = struct.unpack_from("<I", sector, 0x078)
        pack_uuid = sector[0x07C:0x084]
        max_bays, active_ld_mask = struct.unpack_from("<II", sector, 0x084)
        model = sector[0x090:0x0A0].split(b"\x00", 1)[0].decode("ascii", errors="replace")

        # 3 ZoneManager replica pointers starting at 0x0B0: (u16 ld, u16 rsvd, u32 region_num)
        zm_list: list[tuple[int, int]] = []
        for idx in range(3):
            zm_ld, _zm_pad, zm_rn = struct.unpack_from("<HHI", sector, 0x0B0 + idx * 8)
            if zm_rn != 0 or zm_ld != 0xFFFF:
                zm_list.append((zm_ld, zm_rn))

        # Section B pack-wide CRC at 0x064 covers 0x068 .. 0x068 + (pack_sec_size - 4)?
        # Verified in runesa.vxe (0x00089b68): GetGPTCRC(dis + 0x68, size - 4) where size is stored at 0x68.
        # Note: in DIS v19, pack_sec_size is 0x64 (100) -> 0x68..0xC8 (or up to 0x134).
        # Check exact stored length safely:
        pack_crc_ok = False
        if 4 < pack_sec_size <= (SECTOR_BYTES - 0x68):
            pack_crc_ok = crc32_ieee(sector[0x068 : 0x068 + pack_sec_size - 4]) == pack_crc_stored

        # Per-disk block at 0x134..0x150 -> CRC at 0x150
        ld_b, = struct.unpack_from("<H", sector, 0x134)
        ld_mask_b, disk_flags, seq, pri_rmmd, bak_rmmd, sentinel_b, crc_b = struct.unpack_from(
            "<7I", sector, 0x138
        )
        per_disk_crc_ok = (
            sentinel_b == DIS_SENTINEL
            and crc32_zero(sector[0x134:0x150]) == crc_b
        )

        # Expunge block at 0x154..0x15C -> CRC at 0x15C
        exp_magic, _exp_flags, exp_crc = struct.unpack_from("<III", sector, 0x154)
        expunge_crc_ok = (
            exp_magic == DIS_EXPUNGE_MAGIC
            and crc32_zero(sector[0x154:0x15C]) == exp_crc
        )
        expunge_status = sector[0x160:0x170].split(b"\x00", 1)[0].decode("ascii", errors="replace")

        return cls(
            section_a_version=ver_a,
            pack_id=pack_id_b or pack_id_a,
            ld=ld_b if dis_ver >= 17 else ld_a,
            ld_mask=ld_mask_b if dis_ver >= 17 else ld_mask_a,
            section_a_crc_ok=section_a_crc_ok,
            dis_version=dis_ver,
            global_meta_minor=meta_minor,
            global_meta_major=meta_major,
            pack_uuid=pack_uuid,
            max_bays=max_bays,
            active_ld_mask=active_ld_mask,
            model=model,
            zm_replicas=tuple(zm_list),
            disk_flags=disk_flags,
            sequence=seq,
            primary_rmmd_lba=pri_rmmd,
            backup_rmmd_lba=bak_rmmd,
            pack_crc_ok=pack_crc_ok,
            per_disk_crc_ok=per_disk_crc_ok,
            expunge_crc_ok=expunge_crc_ok,
            expunge_status=expunge_status,
        )

    @classmethod
    def parse_from_stream(cls, fh: BinaryIO) -> tuple[DisHeader, int]:
        """Parse BeyondRAID `DIS` from LBA 0, falling back to 4K-aligned LBA 8.

        Live Drobo 5D mSATA Accelerator Cache SSDs (`flags=0x02000000`, `padding_sectors=64`)
        store their primary `DIS` at LBA 8 (`0x1000`), leaving any prior MBR/GPT at LBAs 0..2
        untouched. Checking LBA 8 also rescues disks whose LBA 0 was overwritten by an OS
        or suffered a single-sector read error (OSError).
        """
        first_err: Exception | None = None
        checked_lbas: set[int] = set()
        try:
            fh.seek(0)
            head = fh.read(16 * SECTOR_BYTES)  # 8192 B: 4Kn-safe bulk probe covering LBA 0 and LBA 8
        except OSError as exc:
            head = b""
            first_err = exc

        if head:
            for lba in (0, 8):
                off = lba * SECTOR_BYTES
                if len(head) >= off + SECTOR_BYTES:
                    checked_lbas.add(lba)
                    try:
                        return (cls.parse(head[off : off + SECTOR_BYTES]), lba)
                    except ValueError as exc:
                        if first_err is None:
                            first_err = exc

        # If the bulk read hit an I/O error (e.g. bad sector at LBA 1) or returned a short
        # read that did not cover LBA 8, probe unexamined LBAs individually. Try a single
        # 512 B sector first so a neighboring bad sector at LBA 1 does not hide LBA 0,
        # falling back to a 4 KiB-aligned read for 4Kn raw block devices.
        for lba in (0, 8):
            if lba in checked_lbas:
                continue
            for read_len in (SECTOR_BYTES, 4096):
                try:
                    fh.seek(lba * SECTOR_BYTES)
                    sec = fh.read(read_len)
                    if len(sec) >= SECTOR_BYTES:
                        return (cls.parse(sec[:SECTOR_BYTES]), lba)
                except ValueError as exc:
                    if first_err is None:
                        first_err = exc
                    break  # Sector was readable, just not a valid DIS
                except OSError as exc:
                    if first_err is None:
                        first_err = exc

        raise first_err or ValueError(f"Disk image too short to contain DIS ({len(head)} bytes)")


@dataclass(frozen=True)
class RmmdHeader:
    """Region Manager Metadata (`RMMD`, Big-Endian) at LBA 1152 and mid-disk backup."""

    version: int
    header_field_08: int
    sectors_per_region: int
    sequence: int
    field_18: int
    padding_sectors: int
    zm_region_num: int
    crc_ok: bool

    @property
    def region_stride_sectors(self) -> int:
        return self.sectors_per_region + self.padding_sectors

    @property
    def region_data_bytes(self) -> int:
        return self.sectors_per_region * SECTOR_BYTES

    @property
    def region_stride_bytes(self) -> int:
        return self.region_stride_sectors * SECTOR_BYTES

    @classmethod
    def parse(cls, sector: bytes) -> RmmdHeader:
        if len(sector) < SECTOR_BYTES:
            raise ValueError(f"RMMD sector too short: {len(sector)} bytes")
        if sector[0:4] != RMMD_MAGIC:
            raise ValueError(f"Bad RMMD magic: {sector[0:4]!r}")

        version, f08, spr, seq, f18 = struct.unpack_from(">IIIQQ", sector, 0x04)
        crc_stored, = struct.unpack_from(">I", sector, 0x70)
        padding_sectors = sector[0x78]
        zm_region_num, = struct.unpack_from(">I", sector, 0x84)

        buf = bytearray(sector[:SECTOR_BYTES])
        buf[0x70:0x74] = b"\x00\x00\x00\x00"
        crc_ok = crc32_zero(buf) == crc_stored

        return cls(
            version=version,
            header_field_08=f08,
            sectors_per_region=spr,
            sequence=seq,
            field_18=f18,
            padding_sectors=padding_sectors,
            zm_region_num=zm_region_num,
            crc_ok=crc_ok,
        )


@dataclass(frozen=True)
class ZoneTableHeader:
    """ZoneManager `ZoneTabl` (`ZIS`) 56-byte header."""

    crc_ok: bool
    header_size: int
    version: int
    sequence: int
    zm_replicas: tuple[tuple[int, int], ...]
    table_offset: int
    num_zones: int
    zone_bytes: int

    @classmethod
    def parse(cls, data: bytes) -> ZoneTableHeader:
        if len(data) < 56:
            raise ValueError("ZoneTabl header too short")
        if data[0:8] != ZIS_MAGIC:
            raise ValueError(f"Bad ZoneTabl magic: {data[0:8]!r}")

        crc_stored, hdr_size, version, seq = struct.unpack_from("<IIII", data, 0x08)
        if hdr_size < 56 or hdr_size > len(data):
            raise ValueError(f"Invalid ZoneTabl header_size: {hdr_size}")

        buf = bytearray(data[:hdr_size])
        buf[8:12] = b"\x00\x00\x00\x00"
        crc_ok = (crc_stored == 0) or (crc32_zero(buf) == crc_stored)

        zm_lds = struct.unpack_from("<3H", data, 0x1A)
        zm_rns = struct.unpack_from("<3I", data, 0x20)
        table_offset, num_zones, zone_bytes = struct.unpack_from("<III", data, 0x2C)

        return cls(
            crc_ok=crc_ok,
            header_size=hdr_size,
            version=version,
            sequence=seq,
            zm_replicas=tuple(zip(zm_lds, zm_rns)),
            table_offset=table_offset,
            num_zones=num_zones,
            zone_bytes=zone_bytes,
        )


@dataclass(frozen=True)
class ZoneTableEntry:
    """On-disk 456-byte `ZoneTable::ZoneTableEntry`."""

    zone_num: int
    redundancy: RedundancyType
    logical_disks: tuple[int, ...]  # length 72
    regions: tuple[int, ...]        # length 72
    flags: int
    write_timestamp: int
    io_count: int
    block_size: int

    @property
    def is_allocated(self) -> bool:
        return bool(self.flags & 0x00000001) or self.has_regions

    @property
    def has_regions(self) -> bool:
        return any(rn != 0 for rn in self.regions[: self.redundancy.region_count or 24])

    @property
    def stripe_block_size(self) -> int:
        return self.block_size or self.redundancy.default_block_size

    @property
    def used_disks(self) -> set[int]:
        cnt = self.redundancy.region_count
        return {
            self.logical_disks[i]
            for i in range(cnt)
            if self.regions[i] != 0 and self.logical_disks[i] != 0xFFFF
        }

    @classmethod
    def parse(cls, data: bytes, offset: int = 0) -> ZoneTableEntry:
        zone_num, red_raw = struct.unpack_from("<II", data, offset)
        lds = struct.unpack_from("<72H", data, offset + 0x08)
        rns = struct.unpack_from("<72I", data, offset + 0x98)
        flags, write_ts, io_count, block_size = struct.unpack_from("<4I", data, offset + 0x1B8)
        return cls(
            zone_num=zone_num,
            redundancy=RedundancyType(red_raw),
            logical_disks=lds,
            regions=rns,
            flags=flags,
            write_timestamp=write_ts,
            io_count=io_count,
            block_size=block_size,
        )


@dataclass(frozen=True)
class ZoneTable:
    """Complete decoded live ZoneTable."""

    header: ZoneTableHeader
    entries: dict[int, ZoneTableEntry]
    source_ld: int
    source_region: int


@dataclass(frozen=True)
class ZisReplicaInfo:
    """Metadata summary for one discovered ZoneManager (`ZoneTabl` / ZIS) replica."""

    ld: int
    region: int
    sequence: int | None
    crc_ok: bool
    num_zones: int
    is_fallback_location: bool
    status: str  # "ok", "crc_mismatch", "read_error", "parse_error", "missing_disk", "healed"
    detail: str = ""


@dataclass(frozen=True)
class Z0itEntry:
    """Zone 0 Info Table (`InfoTabl`) 24-byte directory entry."""

    index: int
    offset: int
    size: int
    version: int
    tag: str


@dataclass(frozen=True)
class LunDescriptor:
    """Per-LUN descriptor parsed from `CATLooku` (`CLT`)."""

    lun_index: int
    lun_id: int
    num_cat_zones: int
    flags: int
    max_lba: int
    cat_zones: tuple[int, ...]

    @property
    def total_sectors(self) -> int:
        return self.max_lba + 1 if self.max_lba > 0 else 0

    @property
    def size_bytes(self) -> int:
        return self.total_sectors * SECTOR_BYTES

    @property
    def is_backup(self) -> bool:
        return bool(self.flags & 0x02)


@dataclass(frozen=True)
class CatEntry:
    """Decoded 7-byte CAT entry (`CATEntry::Dump` @ 0x003a8768 in `runesa.vxe`).

    Exact 56-bit layout (little-endian bytes b0..b6):
      - zone_num        (18 bits): b0 | ((b1 & 0x3F) << 8) | (((b4 >> 3) & 0x0F) << 14)
      - cluster_in_zone (18 bits): (b1 >> 6) | (b2 << 2) | (b3 << 10)
      - hash_key        (11 bits): (b4 & 0x07) | (b5 << 8)
      - timestamp        (8 bits): b6
    """

    zone_num: int
    cluster_in_zone: int
    hash_key: int
    timestamp: int
    raw_byte4: int

    @property
    def is_allocated(self) -> bool:
        return (self.zone_num != 0) or (self.cluster_in_zone != 0) or (self.raw_byte4 != 0)

    @property
    def zone_byte_offset(self) -> int:
        return self.cluster_in_zone * CLUSTER_BYTES

    @classmethod
    def parse(cls, raw: bytes | memoryview, offset: int = 0) -> CatEntry:
        b0 = raw[offset]
        b1 = raw[offset + 1]
        b2 = raw[offset + 2]
        b3 = raw[offset + 3]
        b4 = raw[offset + 4]
        b5 = raw[offset + 5]
        b6 = raw[offset + 6]
        zone_num = b0 | ((b1 & 0x3F) << 8) | (((b4 >> 3) & 0x0F) << 14)
        cluster = (b1 >> 6) | (b2 << 2) | (b3 << 10)
        hash_key = (b4 & 0x07) | (b5 << 8)
        return cls(
            zone_num=zone_num,
            cluster_in_zone=cluster,
            hash_key=hash_key,
            timestamp=b6,
            raw_byte4=b4,
        )
