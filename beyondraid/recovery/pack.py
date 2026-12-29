"""Read-only BeyondRAID disk pack loader, zone mapper, and degraded parity engine."""

from __future__ import annotations

import bisect
import errno
import struct
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Iterable, Mapping

from .crc import crc32_ieee, crc32_zero
from .journal import (
    J2_IDENT_BLOCK_LBA,
    J2_IDENT_BLOCK_SIZE,
    HibDirDiscovery,
    J1ReplayOverlay,
    J1TagsTable,
    J2IdentBlock,
    J2ReplayOverlay,
    discover_hib_dir,
)
from .models import (
    CAT_ENTRIES_PER_SECTOR,
    CAT_ENTRY_BYTES,
    CLT_MAGIC,
    CLUSTER_BYTES,
    REGIONS_PER_DATA_ZONE,
    SECTOR_BYTES,
    Z0IT_MAGIC,
    ZONE_ENTRY_SIZE,
    CatEntry,
    DisHeader,
    LunDescriptor,
    RedundancyType,
    RmmdHeader,
    Z0itEntry,
    ZisReplicaInfo,
    ZoneTable,
    ZoneTableEntry,
    ZoneTableHeader,
)


class BeyondRaidError(RuntimeError):
    """Raised when BeyondRAID metadata is missing, corrupt, or unrecoverable."""


class DiskReadError(BeyondRaidError):
    """Raised when a physical disk read fails (OSError, short read, or bad-sector map)."""


class BadSectorMap:
    """Sorted, merged byte ranges marked unreadable (e.g. from a GNU `ddrescue` mapfile)."""

    def __init__(self, ranges: Iterable[tuple[int, int]] = ()) -> None:
        cleaned = sorted((s, e) for s, e in ranges if e > s)
        merged: list[tuple[int, int]] = []
        for s, e in cleaned:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        self._ranges: list[tuple[int, int]] = merged
        self._starts: list[int] = [s for s, _ in merged]

    @property
    def ranges(self) -> tuple[tuple[int, int], ...]:
        return tuple(self._ranges)

    def __len__(self) -> int:
        return len(self._ranges)

    def add_range(self, start: int, end: int) -> None:
        """Merge a newly discovered bad byte range `[start, end)` in sorted order."""
        if end <= start:
            return
        idx = bisect.bisect_left(self._starts, start)
        if idx > 0 and self._ranges[idx - 1][1] >= start:
            idx -= 1
        new_s, new_e = start, end
        hi = idx
        while hi < len(self._ranges) and self._ranges[hi][0] <= new_e:
            if self._ranges[hi][0] < new_s:
                new_s = self._ranges[hi][0]
            if self._ranges[hi][1] > new_e:
                new_e = self._ranges[hi][1]
            hi += 1
        self._ranges[idx:hi] = [(new_s, new_e)]
        self._starts[idx:hi] = [new_s]

    def intersects(self, start: int, end: int) -> bool:
        """Return True if `[start, end)` overlaps any bad byte range."""
        if not self._starts or end <= start:
            return False
        idx = bisect.bisect_right(self._starts, start) - 1
        if idx >= 0 and self._ranges[idx][1] > start:
            return True
        nxt = idx + 1
        if nxt < len(self._ranges) and self._ranges[nxt][0] < end:
            return True
        return False

    @classmethod
    def from_ddrescue_mapfile(cls, path: str | Path) -> BadSectorMap:
        """Parse a GNU `ddrescue` mapfile/logfile; any non-`+` range is treated as bad."""
        ranges: list[tuple[int, int]] = []
        p = Path(path)
        saw_status_line = False
        for raw_line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line:
                continue
            parts = line.split()
            if not saw_status_line:
                # First non-comment line is `current_pos current_status [current_pass]`
                if len(parts) >= 2 and len(parts[1]) == 1 and not parts[1].isdigit():
                    saw_status_line = True
                    continue
                saw_status_line = True
            if len(parts) < 3:
                continue
            try:
                pos = int(parts[0], 0)
                size = int(parts[1], 0)
            except ValueError:
                continue
            status = parts[2]
            if status != "+" and size > 0:
                ranges.append((pos, pos + size))
        return cls(ranges)


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    """Fast stdlib XOR of two equal-length byte strings using big-integer XOR."""
    n = len(a)
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(n, "little")


def _is_raw_alignment_error(exc: OSError) -> bool:
    """Return True if an OSError indicates a 4Kn raw device rejected a 512 B-aligned read."""
    return exc.errno == errno.EINVAL or getattr(exc, "winerror", None) == 87


@dataclass
class DiskHandle:
    """Open read-only handle to one BeyondRAID member disk image or raw device."""

    path: Path
    fh: BinaryIO
    size_bytes: int
    dis: DisHeader
    rmmd: RmmdHeader
    rmmd_source: str  # "primary" or "backup"
    is_raw_device: bool = False
    bad_sectors: BadSectorMap | None = None
    raw_sector_size: int = SECTOR_BYTES
    j2_overlay: J2ReplayOverlay | None = None
    j2_disk_num: int | None = None
    _runtime_bad_map: BadSectorMap = field(default_factory=BadSectorMap, repr=False)

    @property
    def ld(self) -> int:
        return self.dis.ld

    def read_region(self, region_num: int, in_region_offset: int, length: int) -> bytes:
        phys_off = region_num * self.rmmd.region_stride_bytes + in_region_offset
        if phys_off < 0 or phys_off + length > self.size_bytes:
            raise BeyondRaidError(
                f"Out-of-bounds read on LD #{self.ld} ({self.path.name}): "
                f"region={region_num}, off=0x{in_region_offset:x}, len={length} "
                f"(phys=0x{phys_off:x}, disk_size=0x{self.size_bytes:x})"
            )
        if self.j2_overlay is not None and self.j2_disk_num is not None:
            full = self.j2_overlay.read_full_disk_range(self.j2_disk_num, phys_off, length)
            if full is not None:
                return full
        if self.bad_sectors is not None and self.bad_sectors.intersects(phys_off, phys_off + length):
            raise DiskReadError(
                f"Bad-sector map hit on LD #{self.ld} ({self.path.name}): "
                f"region={region_num}, off=0x{in_region_offset:x}, len={length} (phys=0x{phys_off:x})"
            )
        if self._runtime_bad_map.intersects(phys_off, phys_off + length):
            raise DiskReadError(
                f"Cached bad-sector hit on LD #{self.ld} ({self.path.name}): "
                f"region={region_num}, off=0x{in_region_offset:x}, len={length} (phys=0x{phys_off:x})"
            )
        try:
            if self.is_raw_device:
                # Sector-aligned raw read for Windows \\.\PhysicalDriveN / Linux /dev/sd*.
                # Starts at 512 B logical-sector alignment so single-sector retries never widen
                # across adjacent healthy sectors; auto-escalates to 4096 B only if a 4Kn device
                # rejects a 512 B-aligned read with EINVAL / ERROR_INVALID_PARAMETER.
                while True:
                    align = self.raw_sector_size
                    aligned_off = phys_off & ~(align - 1)
                    inner = phys_off - aligned_off
                    aligned_len = (inner + length + align - 1) & ~(align - 1)
                    max_avail = self.size_bytes - aligned_off
                    read_len = min(aligned_len, max_avail)
                    try:
                        self.fh.seek(aligned_off)
                        raw = self.fh.read(read_len)
                        data = raw[inner : inner + length]
                        break
                    except OSError as raw_exc:
                        if align < 4096 and _is_raw_alignment_error(raw_exc):
                            self.raw_sector_size = 4096
                            continue
                        raise
            else:
                self.fh.seek(phys_off)
                data = self.fh.read(length)
        except OSError as exc:
            # Cache confirmed single-logical-sector hardware/stream failures so subsequent retries
            # fail fast instead of repeatedly hammering a dying physical disk.
            if self.is_raw_device:
                align = self.raw_sector_size
                aligned_off = phys_off & ~(align - 1)
                inner = phys_off - aligned_off
                aligned_len = (inner + length + align - 1) & ~(align - 1)
                if aligned_len == align:
                    self._runtime_bad_map.add_range(aligned_off, min(self.size_bytes, aligned_off + align))
            elif length > 0 and (phys_off // SECTOR_BYTES) == ((phys_off + length - 1) // SECTOR_BYTES):
                sec_start = phys_off & ~(SECTOR_BYTES - 1)
                self._runtime_bad_map.add_range(sec_start, sec_start + SECTOR_BYTES)
            raise DiskReadError(
                f"I/O read error on LD #{self.ld} ({self.path.name}): "
                f"region={region_num}, off=0x{in_region_offset:x}, len={length}: {exc}"
            ) from exc
        if len(data) != length:
            raise DiskReadError(
                f"Short read on LD #{self.ld} ({self.path.name}): got {len(data)}/{length} B"
            )
        if self.j2_overlay is not None and self.j2_disk_num is not None:
            data = self.j2_overlay.apply_to_disk_read(self.j2_disk_num, phys_off, data)
        return data

    def close(self) -> None:
        self.fh.close()


@dataclass(frozen=True)
class AlignmentRecord:
    """Single `TI0Z-MA` (`AlignmentManager::OnDiskStore`, `"AM-ODS"` v2) LBA shift entry."""

    start_lba: int
    num_blocks: int
    adjustment_sectors: int

    @property
    def start_byte(self) -> int:
        return self.start_lba * SECTOR_BYTES

    @property
    def end_byte(self) -> int:
        return (self.start_lba + self.num_blocks) * SECTOR_BYTES

    @property
    def adjustment_bytes(self) -> int:
        return self.adjustment_sectors * SECTOR_BYTES


class BeyondRaidPack:
    """Read-only BeyondRAID disk pack reader supporting degraded parity reconstruction."""

    def __init__(
        self,
        disk_paths: Iterable[str | Path],
        *,
        drop_lds: Iterable[int] = (),
        cat_cache_pages: int = 256,
        force_zis_seq: int | None = None,
        backup_zonetable: bool = False,
        rmmd_source: str = "auto",
        tolerate_read_errors: bool = False,
        bad_sector_maps: Mapping[int, str | Path | BadSectorMap] | None = None,
        hib_dir: str | Path | None = None,
        j1_tags: str | Path | bytes | J1TagsTable | None = None,
        j1_data: str | Path | bytes | None = None,
        j2_journal: str | Path | bytes | None = None,
        j2_disk_map: Mapping[int, int] | None = None,
    ) -> None:
        if rmmd_source not in ("auto", "primary", "backup"):
            raise ValueError(f"Invalid rmmd_source {rmmd_source!r} (expected 'auto', 'primary', or 'backup')")
        if force_zis_seq is not None and backup_zonetable:
            raise ValueError("Cannot specify both force_zis_seq and backup_zonetable")

        self.dropped_lds: frozenset[int] = frozenset(drop_lds)
        self.force_zis_seq: int | None = force_zis_seq
        self.backup_zonetable: bool = backup_zonetable
        self.rmmd_source_pref: str = rmmd_source
        self.tolerate_read_errors: bool = tolerate_read_errors
        self._bad_sector_maps: dict[int, BadSectorMap] = {}
        if bad_sector_maps:
            for ld_key, map_val in bad_sector_maps.items():
                if isinstance(map_val, BadSectorMap):
                    self._bad_sector_maps[int(ld_key)] = map_val
                else:
                    self._bad_sector_maps[int(ld_key)] = BadSectorMap.from_ddrescue_mapfile(map_val)

        self.disks: dict[int, DiskHandle] = {}
        self.cache_disks: dict[int, DiskHandle] = {}
        self.warnings: list[str] = []
        self.hib_discovery: HibDirDiscovery | None = None
        self.j1_overlay: J1ReplayOverlay | None = None
        self.j2_overlay: J2ReplayOverlay | None = None
        self.j2_disk_bindings: dict[int, int] = {}
        self._owns_j1_overlay: bool = False
        self.zis_replicas: list[ZisReplicaInfo] = []
        self.disk_read_errors: int = 0
        self.bad_sector_locations: set[tuple[int, int]] = set()
        self.unrecoverable_sectors: int = 0
        self._read_error_warn_limit: int = 32
        self._read_error_warns_emitted: int = 0
        self._read_error_warn_suppressed: bool = False
        self.pack_id: int = 0
        self.pack_uuid: bytes = b""
        self.model: str = ""
        self.region_data_bytes: int = 0
        self.sectors_per_region: int = 0
        self.zone_table: ZoneTable
        self.z0it_entries: dict[str, Z0itEntry] = {}
        self.z0it_crc_ok: bool = False
        self.clt_crc_ok: bool = False
        self.clt_chunks_per_zone: int = 0
        self.luns: dict[int, LunDescriptor] = {}
        self.alignment_tables: dict[int, list[AlignmentRecord]] = {}

        # LRU cache of 64 KiB CAT pages (128 sectors = 9,344 CAT entries per page)
        self._cat_page_sectors = 128
        self._cat_cache_limit = max(8, cat_cache_pages)
        self._cat_cache: OrderedDict[tuple[int, int], bytes] = OrderedDict()
        self._degraded_cat_pages: set[tuple[int, int]] = set()

        # LRU cache of reconstructed DRStripe RDP super-stripes (zone_num, ss_idx) -> solved data blocks
        self._rdp_cache_limit = 16
        self._rdp_cache: OrderedDict[tuple[int, int], list[list[bytes]]] = OrderedDict()

        explicit_j2 = j2_journal is not None
        explicit_j1_tags = j1_tags is not None
        explicit_j1_data = j1_data is not None
        j2_max_bytes: int | None = None
        j1_tags_max_bytes: int | None = None
        j1_data_max_bytes: int | None = None

        if hib_dir is not None:
            self.hib_discovery = discover_hib_dir(hib_dir)
            self.warnings.extend(self.hib_discovery.warnings)
            if j2_journal is None and self.hib_discovery.replay_j2_path is not None:
                j2_journal = self.hib_discovery.replay_j2_path
                j2_max_bytes = self.hib_discovery.replay_j2_size
            if j1_tags is None and self.hib_discovery.replay_j1_tags_path is not None:
                j1_tags = self.hib_discovery.replay_j1_tags_path
                j1_tags_max_bytes = self.hib_discovery.replay_j1_tags_size
            if j1_data is None and self.hib_discovery.replay_j1_data_path is not None:
                j1_data = self.hib_discovery.replay_j1_data_path
                j1_data_max_bytes = self.hib_discovery.replay_j1_data_size

        if j1_data is not None and j1_tags is None:
            if not explicit_j1_data:
                self.warnings.append(
                    "hibHdr: J1 data region is eligible but J1TAGS is unavailable or ineligible; "
                    "skipping automatic J1 replay"
                )
                j1_data = None
            else:
                raise BeyondRaidError("j1_data requires j1_tags (provide both /bd0/J1TAGS and /bd0/J1)")

        if j2_journal is not None:
            try:
                self.j2_overlay = J2ReplayOverlay(
                    j2_journal, disk_map=j2_disk_map, max_bytes=j2_max_bytes
                )
            except (OSError, ValueError) as exc:
                if not explicit_j2:
                    self.warnings.append(
                        f"hibHdr: failed to load eligible J2 ({exc}); skipping automatic J2 replay"
                    )
                else:
                    raise
            else:
                self.warnings.extend(self.j2_overlay.warnings)

        try:
            self._open_disks([Path(p) for p in disk_paths])
            self._bootstrap_zone_metadata()
            if j1_tags is not None:
                tbl: J1TagsTable | None
                try:
                    if isinstance(j1_tags, J1TagsTable):
                        tbl = j1_tags
                    elif isinstance(j1_tags, (bytes, bytearray, memoryview)):
                        tbl = J1TagsTable.parse(bytes(j1_tags))
                    else:
                        tbl = J1TagsTable.from_file(j1_tags, max_bytes=j1_tags_max_bytes)
                except (OSError, ValueError) as exc:
                    if not explicit_j1_tags and not explicit_j1_data:
                        self.warnings.append(
                            f"hibHdr: failed to parse eligible J1TAGS ({exc}); "
                            f"skipping automatic J1 replay"
                        )
                        tbl = None
                    else:
                        raise
                if tbl is not None and j1_data is None and not explicit_j1_tags:
                    if any(not t.is_unmap for t in tbl.replayable_tags()):
                        self.warnings.append(
                            "hibHdr: J1TAGS contains replayable data-write tag(s) but J1 data "
                            "region is unavailable or ineligible; skipping automatic J1 replay"
                        )
                        tbl = None
                if tbl is not None:
                    align_map = {
                        lun_idx: [(r.start_byte, r.end_byte, r.adjustment_bytes) for r in recs]
                        for lun_idx, recs in self.alignment_tables.items()
                    }
                    try:
                        self.j1_overlay = J1ReplayOverlay(
                            tbl,
                            j1_data,
                            expected_pack_uuid=self.pack_uuid,
                            alignment_by_lun=align_map,
                            max_j1_bytes=j1_data_max_bytes,
                        )
                    except (OSError, ValueError) as exc:
                        if not explicit_j1_tags and not explicit_j1_data:
                            self.warnings.append(
                                f"hibHdr: skipping automatic J1 replay ({exc})"
                            )
                        else:
                            raise
                    else:
                        self._owns_j1_overlay = True
                        self.warnings.extend(self.j1_overlay.warnings)
        except Exception:
            self.close()
            raise

    def __enter__(self) -> BeyondRaidPack:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        for d in list(self.disks.values()):
            try:
                d.close()
            except Exception:
                pass
        self.disks.clear()
        self.cache_disks.clear()
        if self.j1_overlay is not None and self._owns_j1_overlay:
            self.j1_overlay.close()
        self.j1_overlay = None
        self._owns_j1_overlay = False
        self._cat_cache.clear()
        self._degraded_cat_pages.clear()
        self._rdp_cache.clear()

    # ------------------------------------------------------------------
    # Discovery & metadata bootstrap
    # ------------------------------------------------------------------

    def _open_disks(self, paths: list[Path]) -> None:
        if not paths:
            raise BeyondRaidError("No disk images provided")

        # Pass 1: open all member streams, validate DIS / pack UUID, and probe LBA 512 J2 Ident Block
        # so global 1-to-1 J2 disk binding is strictly order-independent before reading RMMD.
        staged: list[tuple[Path, BinaryIO, int, DisHeader, bool, BadSectorMap | None]] = []
        ident_by_ld: dict[int, J2IdentBlock | None] = {}
        seen_lds: set[int] = set()
        try:
            for p in paths:
                p_str = str(p)
                is_win_raw = p_str.startswith("\\\\.\\") or p_str.startswith("//./")
                is_raw_dev = is_win_raw or p_str.startswith("/dev/")
                fh = open(p_str, "rb", buffering=0) if is_raw_dev else p.open("rb")
                kept = False
                try:
                    try:
                        if is_win_raw:
                            from .live_disks import _win_disk_length

                            size_bytes = _win_disk_length(p_str)
                        else:
                            fh.seek(0, 2)
                            size_bytes = fh.tell()
                        dis, dis_lba = DisHeader.parse_from_stream(fh)
                    except Exception as exc:
                        raise BeyondRaidError(f"Failed to parse DIS (LBA 0/8) on {p}: {exc}") from exc

                    if dis_lba != 0 and not dis.is_cache_ssd:
                        self.warnings.append(
                            f"LD #{dis.ld} ({p.name}): loaded backup DIS from LBA {dis_lba} (LBA 0 was non-DIS)"
                        )

                    if dis.ld in self.dropped_lds:
                        self.warnings.append(f"Simulating missing disk: dropped LD #{dis.ld} ({p.name})")
                        continue

                    if not dis.section_a_crc_ok:
                        self.warnings.append(f"LD #{dis.ld} ({p.name}): DIS Section A CRC mismatch")
                    if not dis.per_disk_crc_ok:
                        self.warnings.append(f"LD #{dis.ld} ({p.name}): DIS per-disk CRC mismatch")
                    if dis.is_expunged:
                        self.warnings.append(f"LD #{dis.ld} ({p.name}): disk marked {dis.expunge_status!r}")

                    if self.pack_id == 0:
                        self.pack_id = dis.pack_id
                        self.pack_uuid = dis.pack_uuid
                        self.model = dis.model
                    elif dis.pack_uuid != self.pack_uuid or dis.pack_id != self.pack_id:
                        raise BeyondRaidError(
                            f"Disk {p.name} belongs to a different disk pack "
                            f"(Pack UUID {dis.pack_uuid.hex()}, Unit ID 0x{dis.pack_id:08x}, "
                            f"LD #{dis.ld}, name {dis.model!r}); expected Pack UUID {self.pack_uuid.hex()}. "
                            f"Tip: run 'python -m beyondraid.recovery scan <disks...>' to group disks by pack."
                        )

                    if dis.ld in seen_lds:
                        raise BeyondRaidError(f"Duplicate Logical Disk LD #{dis.ld} ({p})")
                    seen_lds.add(dis.ld)

                    bad_map = self._bad_sector_maps.get(dis.ld)
                    if self.j2_overlay is not None:
                        ident_blk: J2IdentBlock | None = None
                        ident_off = J2_IDENT_BLOCK_LBA * SECTOR_BYTES
                        if ident_off + J2_IDENT_BLOCK_SIZE <= size_bytes and (
                            bad_map is None or not bad_map.intersects(ident_off, ident_off + J2_IDENT_BLOCK_SIZE)
                        ):
                            try:
                                fh.seek(ident_off)
                                raw_ident = fh.read(J2_IDENT_BLOCK_SIZE)
                                if len(raw_ident) == J2_IDENT_BLOCK_SIZE:
                                    ident_blk = J2IdentBlock.parse(raw_ident)
                            except (OSError, ValueError):
                                ident_blk = None
                        ident_by_ld[dis.ld] = ident_blk

                    staged.append((p, fh, size_bytes, dis, is_raw_dev, bad_map))
                    kept = True
                finally:
                    if not kept:
                        fh.close()

            if self.j2_overlay is not None:
                warn_before = len(self.j2_overlay.warnings)
                self.j2_disk_bindings = self.j2_overlay.bind_all_disks(ident_by_ld)
                self.warnings.extend(self.j2_overlay.warnings[warn_before:])

            # Pass 2: read RMMD (with J2 overlay applied) and register DiskHandles
            for p, fh, size_bytes, dis, is_raw_dev, bad_map in staged:
                j2_disk_num = self.j2_disk_bindings.get(dis.ld)
                rmmd, src, rmmd_warns, rmmd_err_lbas = self._read_rmmd(
                    fh,
                    size_bytes,
                    dis,
                    p,
                    is_raw_device=is_raw_dev,
                    rmmd_source=self.rmmd_source_pref,
                    bad_sectors=bad_map,
                    j2_overlay=self.j2_overlay,
                    j2_disk_num=j2_disk_num,
                )
                for err_lba in rmmd_err_lbas:
                    self.disk_read_errors += 1
                    self.bad_sector_locations.add((dis.ld, err_lba))
                self.warnings.extend(rmmd_warns)
                if not rmmd.crc_ok:
                    self.warnings.append(f"LD #{dis.ld} ({p.name}): RMMD ({src}) CRC mismatch")

                handle = DiskHandle(
                    path=p,
                    fh=fh,
                    size_bytes=size_bytes,
                    dis=dis,
                    rmmd=rmmd,
                    rmmd_source=src,
                    is_raw_device=is_raw_dev,
                    bad_sectors=bad_map,
                    j2_overlay=self.j2_overlay,
                    j2_disk_num=j2_disk_num,
                )
                self.disks[dis.ld] = handle
                if dis.is_cache_ssd:
                    self.cache_disks[dis.ld] = handle

                if self.sectors_per_region == 0:
                    self.sectors_per_region = rmmd.sectors_per_region
                    self.region_data_bytes = rmmd.region_data_bytes
                elif rmmd.sectors_per_region != self.sectors_per_region:
                    self.warnings.append(
                        f"LD #{dis.ld} sectors_per_region={rmmd.sectors_per_region} "
                        f"differs from pack {self.sectors_per_region}"
                    )
        except Exception:
            for _p, fh, _sz, dis, _raw, _bm in staged:
                if dis.ld not in self.disks:
                    try:
                        fh.close()
                    except Exception:
                        pass
            raise

        if not self.disks:
            raise BeyondRaidError("No usable disks remain after applying drop_lds filter")

        for map_ld in sorted(self._bad_sector_maps):
            if map_ld not in self.disks and map_ld not in self.dropped_lds:
                self.warnings.append(
                    f"--ddrescue-map specified for LD #{map_ld}, which is not present in the opened disk pack"
                )

    @staticmethod
    def _read_rmmd(
        fh: BinaryIO,
        size_bytes: int,
        dis: DisHeader,
        path: Path,
        *,
        is_raw_device: bool = False,
        rmmd_source: str = "auto",
        bad_sectors: BadSectorMap | None = None,
        j2_overlay: J2ReplayOverlay | None = None,
        j2_disk_num: int | None = None,
    ) -> tuple[RmmdHeader, str, list[str], list[int]]:
        """Read Primary and/or Backup RMMD with CRC + generation-number fallback.

        Matches `RegionManager::ReadRMMD` (`0x001b51f8` in Drobo 5N `4.2.1` `runesa.vxe`,
        which logs `"RM::ReadRMMD: Generation number for second metadata is newest -
        making first metadata match"` at `0x001b5c58` and `0x001b5e74`): when
        `rmmd_source == "auto"`, both Primary and Backup RMMD are probed and the
        CRC-valid copy with the highest generation (`sequence`) wins.
        """
        candidates: list[tuple[str, int]] = []
        if dis.primary_rmmd_lba:
            candidates.append(("primary", dis.primary_rmmd_lba))
        if dis.backup_rmmd_lba and dis.backup_rmmd_lba != dis.primary_rmmd_lba:
            candidates.append(("backup", dis.backup_rmmd_lba))
        if not candidates:
            candidates.append(("primary", 1152))
        if rmmd_source in ("primary", "backup"):
            # Probe the explicitly requested RMMD copy first and short-circuit on success
            # so `--rmmd-source primary` never touches a damaged backup RMMD sector.
            candidates.sort(key=lambda item: 0 if item[0] == rmmd_source else 1)

        parsed: dict[str, RmmdHeader] = {}
        errors: dict[str, str] = {}
        read_err_lbas: list[int] = []
        for label, lba in candidates:
            off = lba * SECTOR_BYTES
            if off + SECTOR_BYTES > size_bytes:
                errors[label] = f"LBA {lba} out of bounds"
                continue
            if j2_overlay is not None and j2_disk_num is not None:
                full_sec = j2_overlay.read_full_disk_range(j2_disk_num, off, SECTOR_BYTES)
                if full_sec is not None:
                    try:
                        parsed[label] = RmmdHeader.parse(full_sec)
                        if label == rmmd_source:
                            break
                    except ValueError as exc:
                        errors[label] = str(exc)
                    continue
            if bad_sectors is not None and bad_sectors.intersects(off, off + SECTOR_BYTES):
                errors[label] = f"LBA {lba} marked bad in bad-sector map"
                read_err_lbas.append(lba)
                continue
            try:
                # Read only the single 512 B RMMD sector first; on 4Kn raw devices that reject
                # 512 B alignment with EINVAL / ERROR_INVALID_PARAMETER, fall back to reading
                # only the single containing 4 KiB block (never an overlapping 8 KiB window).
                try:
                    fh.seek(off)
                    sec = fh.read(SECTOR_BYTES)
                except OSError as exc:
                    if not (is_raw_device and _is_raw_alignment_error(exc)):
                        raise
                    aligned_off = off & ~4095
                    inner = off - aligned_off
                    fh.seek(aligned_off)
                    chunk = fh.read(min(4096, size_bytes - aligned_off))
                    sec = chunk[inner : inner + SECTOR_BYTES]
                if len(sec) < SECTOR_BYTES:
                    errors[label] = f"short read ({len(sec)}/{SECTOR_BYTES} B)"
                    read_err_lbas.append(lba)
                    continue
                if j2_overlay is not None and j2_disk_num is not None:
                    sec = j2_overlay.apply_to_disk_read(j2_disk_num, off, sec)
                parsed[label] = RmmdHeader.parse(sec)
                if label == rmmd_source:
                    break
            except OSError as exc:
                errors[label] = str(exc)
                read_err_lbas.append(lba)
            except ValueError as exc:
                errors[label] = str(exc)

        if not parsed:
            err_desc = "; ".join(f"{k}: {v}" for k, v in errors.items()) or "no RMMD candidates"
            raise BeyondRaidError(f"Failed to read RMMD on {path}: {err_desc}")

        warns: list[str] = []
        if rmmd_source in ("primary", "backup"):
            other = "backup" if rmmd_source == "primary" else "primary"
            if rmmd_source in parsed:
                return parsed[rmmd_source], rmmd_source, warns, read_err_lbas
            if other in parsed and parsed[other].crc_ok:
                warns.append(
                    f"LD #{dis.ld} ({path.name}): requested {rmmd_source} RMMD unavailable "
                    f"({errors.get(rmmd_source, 'missing')}); falling back to CRC-valid {other} RMMD"
                )
                return parsed[other], other, warns, read_err_lbas
            raise BeyondRaidError(
                f"LD #{dis.ld} ({path.name}): requested {rmmd_source} RMMD unavailable "
                f"({errors.get(rmmd_source, 'missing')}) and {other} RMMD has invalid CRC. "
                f"Pass --rmmd-source {other} to force-use it or --drop-ld {dis.ld} to recover via parity."
            )

        # Auto mode: prefer CRC-valid copy with highest sequence (tie-break: primary).
        valid = [(lbl, hdr) for lbl, hdr in parsed.items() if hdr.crc_ok]
        if valid:
            best_lbl, best_hdr = max(
                valid,
                key=lambda item: (item[1].sequence, 1 if item[0] == "primary" else 0),
            )
            if best_lbl == "backup":
                pri = parsed.get("primary")
                if pri is None:
                    warns.append(
                        f"LD #{dis.ld} ({path.name}): primary RMMD unreadable "
                        f"({errors.get('primary', 'missing')}); using backup RMMD (seq={best_hdr.sequence})"
                    )
                elif not pri.crc_ok:
                    warns.append(
                        f"LD #{dis.ld} ({path.name}): primary RMMD CRC bad; "
                        f"using backup RMMD (seq={best_hdr.sequence})"
                    )
                elif best_hdr.sequence > pri.sequence:
                    warns.append(
                        f"LD #{dis.ld} ({path.name}): backup RMMD has newer sequence "
                        f"({best_hdr.sequence} > primary {pri.sequence}); using backup RMMD"
                    )
            return best_hdr, best_lbl, warns, read_err_lbas

        # Never silently rank CRC-bad RMMD copies by an untrusted sequence field: a corrupted
        # stride/padding field can misread every region on this disk.
        parsed_desc = ", ".join(f"{lbl} (seq={hdr.sequence}, CRC BAD)" for lbl, hdr in parsed.items())
        err_desc = "; ".join(f"{k}: {v}" for k, v in errors.items())
        extra = f"; other errors: {err_desc}" if err_desc else ""
        raise BeyondRaidError(
            f"LD #{dis.ld} ({path.name}): no CRC-valid RMMD found ({parsed_desc}{extra}). "
            f"Tip: omit this disk or pass --drop-ld {dis.ld} to recover via mirrors/parity, "
            f"or pass --rmmd-source primary|backup to force-use a specific RMMD copy."
        )

    def _read_zis_table_with_healing(
        self,
        disk: DiskHandle,
        rn: int,
        hdr: ZoneTableHeader,
        peers: list[tuple[int, int]],
        *,
        hdr_sig: bytes | None = None,
        conflicting_hdr_sigs: set[bytes] | None = None,
        count_read_errors: bool = True,
    ) -> tuple[bytes, bool]:
        """Read ZoneTable body, healing single-sector read errors from verified same-sequence peers."""
        table_len = hdr.num_zones * ZONE_ENTRY_SIZE
        try:
            return disk.read_region(rn, hdr.table_offset, table_len), False
        except DiskReadError:
            if not peers:
                if count_read_errors:
                    self.disk_read_errors += 1
                raise
            if (
                hdr_sig is not None
                and conflicting_hdr_sigs is not None
                and hdr_sig in conflicting_hdr_sigs
            ):
                raise DiskReadError(
                    f"Refusing to heal ZoneTable seq={hdr.sequence} on LD #{disk.ld} RN {rn}: "
                    f"peer replicas with this header have conflicting table contents"
                )

            # Read every sector-aligned slice from `disk` first so we can verify peer consistency
            # against readable overlapping sectors before accepting any stitched bytes.
            slices: list[tuple[int, int]] = []
            off = 0
            while off < table_len:
                take = min(table_len - off, SECTOR_BYTES - ((hdr.table_offset + off) % SECTOR_BYTES))
                slices.append((off, take))
                off += take

            healed = bytearray(table_len)
            disk_readable: dict[int, bytes] = {}
            missing_slices: list[tuple[int, int]] = []
            for s_off, s_take in slices:
                try:
                    chunk = disk.read_region(rn, hdr.table_offset + s_off, s_take)
                    healed[s_off : s_off + s_take] = chunk
                    disk_readable[s_off] = chunk
                except DiskReadError:
                    if count_read_errors:
                        self.disk_read_errors += 1
                        phys_off = rn * disk.rmmd.region_stride_bytes + hdr.table_offset + s_off
                        self.bad_sector_locations.add((disk.ld, phys_off // SECTOR_BYTES))
                    missing_slices.append((s_off, s_take))

            if not missing_slices:
                if count_read_errors:
                    self.disk_read_errors += 1
                return bytes(healed), False
            if not disk_readable:
                raise DiskReadError(
                    f"ZoneTable body on LD #{disk.ld} RN {rn} (seq={hdr.sequence}) has no readable sectors"
                )

            # Filter peers: require at least one readable overlapping table sector that agrees
            # byte-for-byte with `disk`, and zero overlapping disagreements. Any disagreement
            # taints the entire header group so no stitched replica from it can win over an intact backup.
            verified_peers: list[tuple[int, int]] = []
            for cand_ld, cand_rn in peers:
                cand_disk = self.disks.get(cand_ld)
                if cand_disk is None:
                    continue
                overlap_matches = 0
                for r_off, r_bytes in disk_readable.items():
                    try:
                        p_bytes = cand_disk.read_region(cand_rn, hdr.table_offset + r_off, len(r_bytes))
                    except BeyondRaidError:
                        continue
                    if p_bytes != r_bytes:
                        if hdr_sig is not None and conflicting_hdr_sigs is not None:
                            conflicting_hdr_sigs.add(hdr_sig)
                        self.warnings.append(
                            f"Refusing to heal ZM LD #{disk.ld} RN {rn} from LD #{cand_ld} RN {cand_rn} "
                            f"(seq={hdr.sequence}): overlapping ZoneTable sector at +0x{r_off:x} differs"
                        )
                        raise DiskReadError(
                            f"Conflicting ZoneTable bytes across peer replicas for seq={hdr.sequence} "
                            f"at offset 0x{hdr.table_offset + r_off:x}"
                        )
                    overlap_matches += 1
                if overlap_matches == 0:
                    self.warnings.append(
                        f"Refusing to heal ZM LD #{disk.ld} RN {rn} from LD #{cand_ld} RN {cand_rn} "
                        f"(seq={hdr.sequence}): no readable overlapping ZoneTable sectors in common"
                    )
                    continue
                verified_peers.append((cand_ld, cand_rn))

            for m_off, m_take in missing_slices:
                donor_chunks: list[bytes] = []
                for cand_ld, cand_rn in verified_peers:
                    cand_disk = self.disks.get(cand_ld)
                    if cand_disk is None:
                        continue
                    try:
                        donor_chunks.append(
                            cand_disk.read_region(cand_rn, hdr.table_offset + m_off, m_take)
                        )
                    except DiskReadError:
                        if count_read_errors:
                            self.disk_read_errors += 1
                            phys_off = cand_rn * cand_disk.rmmd.region_stride_bytes + hdr.table_offset + m_off
                            self.bad_sector_locations.add((cand_ld, phys_off // SECTOR_BYTES))
                        continue
                    except BeyondRaidError:
                        continue
                if not donor_chunks:
                    raise DiskReadError(
                        f"Unrecoverable bad sector in ZoneTable seq={hdr.sequence} "
                        f"at offset 0x{hdr.table_offset + m_off:x}"
                    )
                first_bytes = donor_chunks[0]
                if any(c_bytes != first_bytes for c_bytes in donor_chunks[1:]):
                    if hdr_sig is not None and conflicting_hdr_sigs is not None:
                        conflicting_hdr_sigs.add(hdr_sig)
                    self.warnings.append(
                        f"Refusing to heal ZM LD #{disk.ld} RN {rn} (seq={hdr.sequence}): "
                        f"verified peer replicas disagree at ZoneTable offset +0x{m_off:x}"
                    )
                    raise DiskReadError(
                        f"Conflicting ZoneTable bytes across peer replicas for seq={hdr.sequence} "
                        f"at offset 0x{hdr.table_offset + m_off:x}"
                    )
                healed[m_off : m_off + m_take] = first_bytes
            return bytes(healed), True

    def _scan_zone_table_candidates(self) -> list[tuple[ZoneTable, bool, bool, int]]:
        """Discover and parse all readable ZoneManager (`ZoneTabl`) replicas.

        Returns tuples of `(ZoneTable, is_fallback_location, was_healed, discovery_order)`.
        """
        primary_locs: list[tuple[int, int]] = []
        fallback_locs: list[tuple[int, int]] = []
        seen: set[tuple[int, int]] = set()
        for d in self.disks.values():
            for ld, rn in d.dis.zm_replicas:
                if (ld, rn) not in seen and rn > 0:
                    seen.add((ld, rn))
                    primary_locs.append((ld, rn))
        # On 4+ bay packs, non-ZM disks store other metadata at RMMD+0x84 — only probe as fallback!
        for d in self.disks.values():
            if (
                not d.dis.is_cache_ssd
                and d.rmmd.zm_region_num > 0
                and (d.ld, d.rmmd.zm_region_num) not in seen
            ):
                seen.add((d.ld, d.rmmd.zm_region_num))
                fallback_locs.append((d.ld, d.rmmd.zm_region_num))

        all_locs: list[tuple[int, int, bool]] = [
            *((ld, rn, False) for ld, rn in primary_locs),
            *((ld, rn, True) for ld, rn in fallback_locs),
        ]

        # Pass 1: read ZIS headers from all locations so same-sequence peers are known for healing.
        parsed_hdrs: list[tuple[int, int, bool, int, ZoneTableHeader, bytes]] = []
        peers_by_hdr: dict[bytes, list[tuple[int, int]]] = {}
        self.zis_replicas = []

        for idx, (ld, rn, is_fb) in enumerate(all_locs):
            disk = self.disks.get(ld)
            if disk is None:
                self.zis_replicas.append(
                    ZisReplicaInfo(
                        ld=ld,
                        region=rn,
                        sequence=None,
                        crc_ok=False,
                        num_zones=0,
                        is_fallback_location=is_fb,
                        status="missing_disk",
                    )
                )
                continue
            try:
                hdr_bytes = disk.read_region(rn, 0, SECTOR_BYTES)
                hdr = ZoneTableHeader.parse(hdr_bytes)
            except DiskReadError as exc:
                if not is_fb:
                    self.disk_read_errors += 1
                    self.bad_sector_locations.add((ld, (rn * disk.rmmd.region_stride_bytes) // SECTOR_BYTES))
                    self.zis_replicas.append(
                        ZisReplicaInfo(
                            ld=ld,
                            region=rn,
                            sequence=None,
                            crc_ok=False,
                            num_zones=0,
                            is_fallback_location=False,
                            status="read_error",
                            detail=str(exc),
                        )
                    )
                    self.warnings.append(f"Skipping ZM replica LD #{ld} RN {rn}: {exc}")
                continue
            except Exception as exc:
                if not is_fb:
                    self.zis_replicas.append(
                        ZisReplicaInfo(
                            ld=ld,
                            region=rn,
                            sequence=None,
                            crc_ok=False,
                            num_zones=0,
                            is_fallback_location=False,
                            status="parse_error",
                            detail=str(exc),
                        )
                    )
                    self.warnings.append(f"Skipping ZM replica LD #{ld} RN {rn}: {exc}")
                continue

            if not hdr.crc_ok:
                if not is_fb:
                    self.zis_replicas.append(
                        ZisReplicaInfo(
                            ld=ld,
                            region=rn,
                            sequence=hdr.sequence,
                            crc_ok=False,
                            num_zones=hdr.num_zones,
                            is_fallback_location=False,
                            status="crc_mismatch",
                        )
                    )
                    self.warnings.append(
                        f"ZM replica LD #{ld} RN {rn} (seq={hdr.sequence}): ZIS CRC mismatch"
                    )
                continue

            hdr_sig = hdr_bytes[: min(hdr.header_size, SECTOR_BYTES)]
            parsed_hdrs.append((ld, rn, is_fb, idx, hdr, hdr_sig))
            peers_by_hdr.setdefault(hdr_sig, []).append((ld, rn))

        # Pass 2: read ZoneTable bodies (with sector-level peer healing across verified peers).
        raw_candidates: list[tuple[ZoneTable, bool, bool, int, bytes, int]] = []
        conflicting_hdr_sigs: set[bytes] = set()
        for ld, rn, is_fb, idx, hdr, hdr_sig in parsed_hdrs:
            disk = self.disks[ld]
            table_len = hdr.num_zones * ZONE_ENTRY_SIZE
            if hdr.num_zones <= 0 or hdr.table_offset + table_len > disk.rmmd.region_data_bytes:
                detail = (
                    f"invalid ZoneTable bounds (num_zones={hdr.num_zones}, "
                    f"table_offset=0x{hdr.table_offset:x}, region_bytes=0x{disk.rmmd.region_data_bytes:x})"
                )
                if not is_fb:
                    self.zis_replicas.append(
                        ZisReplicaInfo(
                            ld=ld,
                            region=rn,
                            sequence=hdr.sequence,
                            crc_ok=True,
                            num_zones=hdr.num_zones,
                            is_fallback_location=False,
                            status="parse_error",
                            detail=detail,
                        )
                    )
                    self.warnings.append(f"Skipping ZM replica LD #{ld} RN {rn}: {detail}")
                continue
            peers = [(p_ld, p_rn) for p_ld, p_rn in peers_by_hdr.get(hdr_sig, []) if (p_ld, p_rn) != (ld, rn)]
            try:
                raw_table, was_healed = self._read_zis_table_with_healing(
                    disk,
                    rn,
                    hdr,
                    peers,
                    hdr_sig=hdr_sig,
                    conflicting_hdr_sigs=conflicting_hdr_sigs,
                    count_read_errors=not is_fb,
                )
                entries: dict[int, ZoneTableEntry] = {}
                for i in range(hdr.num_zones):
                    ent = ZoneTableEntry.parse(raw_table, i * ZONE_ENTRY_SIZE)
                    entries[ent.zone_num] = ent
                zt = ZoneTable(header=hdr, entries=entries, source_ld=ld, source_region=rn)
                status = "healed" if was_healed else "ok"
                rep_idx = len(self.zis_replicas)
                self.zis_replicas.append(
                    ZisReplicaInfo(
                        ld=ld,
                        region=rn,
                        sequence=hdr.sequence,
                        crc_ok=True,
                        num_zones=hdr.num_zones,
                        is_fallback_location=is_fb,
                        status=status,
                    )
                )
                raw_candidates.append((zt, is_fb, was_healed, idx, hdr_sig, rep_idx))
            except Exception as exc:
                status = "read_error" if isinstance(exc, DiskReadError) else "parse_error"
                if not is_fb:
                    self.zis_replicas.append(
                        ZisReplicaInfo(
                            ld=ld,
                            region=rn,
                            sequence=hdr.sequence,
                            crc_ok=True,
                            num_zones=hdr.num_zones,
                            is_fallback_location=False,
                            status=status,
                            detail=str(exc),
                        )
                    )
                    self.warnings.append(f"Skipping ZM replica LD #{ld} RN {rn}: {exc}")

        # Exclude any healed/stitched candidate from a header group with an established peer conflict.
        candidates: list[tuple[ZoneTable, bool, bool, int]] = []
        for zt, is_fb, was_healed, idx, hdr_sig, rep_idx in raw_candidates:
            if was_healed and hdr_sig in conflicting_hdr_sigs:
                rep = self.zis_replicas[rep_idx]
                detail = (
                    f"excluded healed ZoneTable seq={zt.header.sequence}: "
                    f"peer replicas with this header have conflicting table contents"
                )
                self.zis_replicas[rep_idx] = ZisReplicaInfo(
                    ld=rep.ld,
                    region=rep.region,
                    sequence=rep.sequence,
                    crc_ok=rep.crc_ok,
                    num_zones=rep.num_zones,
                    is_fallback_location=rep.is_fallback_location,
                    status="read_error",
                    detail=detail,
                )
                if not is_fb:
                    self.warnings.append(f"Skipping ZM replica LD #{rep.ld} RN {rep.region}: {detail}")
                continue
            if was_healed:
                self.warnings.append(
                    f"ZM replica LD #{zt.source_ld} RN {zt.source_region} (seq={zt.header.sequence}): "
                    f"healed bad sector(s) in ZoneTable from peer replica"
                )
            candidates.append((zt, is_fb, was_healed, idx))

        return candidates

    def _bootstrap_zone_metadata(self) -> None:
        """Select a ZoneTable replica and load Zone 0 (`InfoTabl`, `CATLooku`, `TI0Z-MA`).

        Supports:
          - `force_zis_seq`: strictly select replica(s) with the requested ZIS sequence number.
          - `backup_zonetable`: prefer an older ZIS sequence (or secondary replica if all share one sequence).
          - Automatic backup fallback: if the newest ZIS fails Zone 0 / CATLooku validation or
            downstream CRC checks, automatically prefer a candidate that passes downstream checks,
            rolling back warnings/counters from rejected candidates.
        """
        candidates = self._scan_zone_table_candidates()
        if not candidates:
            raise BeyondRaidError("Could not load a valid ZoneTable from any present disk")

        # Default ordering: primary ZM locations before RMMD fallback locations, highest sequence
        # first, intact copies before peer-healed copies, then discovery order.
        candidates.sort(
            key=lambda item: (not item[1], item[0].header.sequence, not item[2], -item[3]),
            reverse=True,
        )

        if self.force_zis_seq is not None:
            matched = [c for c in candidates if c[0].header.sequence == self.force_zis_seq]
            if not matched:
                avail = ", ".join(
                    f"LD #{r.ld}:RN {r.region} seq={r.sequence} ({r.status})"
                    for r in self.zis_replicas
                )
                raise BeyondRaidError(
                    f"No valid ZoneTable replica found with sequence {self.force_zis_seq} "
                    f"(discovered replicas: {avail})"
                )
            ordered = matched
        elif self.backup_zonetable:
            first_zt, first_is_fb, _, _ = candidates[0]
            first_tier = (first_is_fb, first_zt.header.sequence)
            others = [c for c in candidates if (c[1], c[0].header.sequence) != first_tier]
            same_tier = [c for c in candidates if (c[1], c[0].header.sequence) == first_tier]
            if others:
                ordered = others + same_tier
                other_seqs = sorted({c[0].header.sequence for c in others}, reverse=True)
                self.warnings.append(
                    f"--backup-zonetable: skipping default ZIS seq={first_zt.header.sequence}; "
                    f"trying backup sequence(s) {other_seqs} first"
                )
            elif len(candidates) >= 2:
                ordered = candidates[1:] + candidates[:1]
                self.warnings.append(
                    f"--backup-zonetable: all replicas share seq={first_zt.header.sequence}; "
                    f"skipping primary replica LD #{first_zt.source_ld} RN {first_zt.source_region}"
                )
            else:
                ordered = candidates
                self.warnings.append(
                    "--backup-zonetable: only one valid ZoneTable replica is available; using it"
                )
        else:
            ordered = candidates

        failures: list[str] = []
        degraded_best: tuple[
            ZoneTable,
            dict[str, Z0itEntry],
            bool,
            bool,
            int,
            dict[int, LunDescriptor],
            dict[int, list[AlignmentRecord]],
            list[str],
            int,
            set[tuple[int, int]],
            int,
            int,
            bool,
        ] | None = None

        for zt, _is_fb, _was_healed, _orig_idx in ordered:
            snap_warns = len(self.warnings)
            snap_errs = self.disk_read_errors
            snap_bad_locs = set(self.bad_sector_locations)
            snap_unrec = self.unrecoverable_sectors
            snap_warn_cnt = self._read_error_warns_emitted
            snap_warn_supp = self._read_error_warn_suppressed

            self.zone_table = zt
            self.z0it_entries = {}
            self.z0it_crc_ok = False
            self.clt_crc_ok = False
            self.clt_chunks_per_zone = 0
            self.luns = {}
            self.alignment_tables = {}
            self._cat_cache.clear()
            self._degraded_cat_pages.clear()
            self._rdp_cache.clear()

            try:
                self._load_z0it()
                self._load_clt()
                self._load_alignment_tables()
            except BeyondRaidError as exc:
                del self.warnings[snap_warns:]
                self.disk_read_errors = snap_errs
                self.bad_sector_locations = snap_bad_locs
                self.unrecoverable_sectors = snap_unrec
                self._read_error_warns_emitted = snap_warn_cnt
                self._read_error_warn_suppressed = snap_warn_supp
                failures.append(
                    f"LD #{zt.source_ld}:RN {zt.source_region} (seq={zt.header.sequence}): {exc}"
                )
                continue

            if self.z0it_crc_ok and self.clt_crc_ok:
                if failures:
                    self.warnings.append(
                        f"ZoneTable fallback succeeded on LD #{zt.source_ld} RN {zt.source_region} "
                        f"(seq={zt.header.sequence}) after earlier candidate(s) failed: {'; '.join(failures)}"
                    )
                return

            # Structurally valid, but Z0IT or CATLooku CRC failed: remember the best degraded
            # candidate and keep probing remaining replicas for a CRC-clean one.
            bad_parts = [
                name
                for name, ok in (("Z0IT", self.z0it_crc_ok), ("CATLooku", self.clt_crc_ok))
                if not ok
            ]
            if degraded_best is None:
                degraded_best = (
                    zt,
                    dict(self.z0it_entries),
                    self.z0it_crc_ok,
                    self.clt_crc_ok,
                    self.clt_chunks_per_zone,
                    dict(self.luns),
                    dict(self.alignment_tables),
                    list(self.warnings[snap_warns:]),
                    self.disk_read_errors,
                    set(self.bad_sector_locations),
                    self.unrecoverable_sectors,
                    self._read_error_warns_emitted,
                    self._read_error_warn_suppressed,
                )
            del self.warnings[snap_warns:]
            self.disk_read_errors = snap_errs
            self.bad_sector_locations = snap_bad_locs
            self.unrecoverable_sectors = snap_unrec
            self._read_error_warns_emitted = snap_warn_cnt
            self._read_error_warn_suppressed = snap_warn_supp
            failures.append(
                f"LD #{zt.source_ld}:RN {zt.source_region} (seq={zt.header.sequence}): "
                f"{'/'.join(bad_parts)} CRC mismatch"
            )

        if degraded_best is not None:
            (
                zt,
                z0it_entries,
                z0it_crc_ok,
                clt_crc_ok,
                clt_chunks_per_zone,
                luns,
                alignment_tables,
                extra_warns,
                errs,
                bad_locs,
                unrec,
                warn_cnt,
                warn_supp,
            ) = degraded_best
            self.zone_table = zt
            self.z0it_entries = z0it_entries
            self.z0it_crc_ok = z0it_crc_ok
            self.clt_crc_ok = clt_crc_ok
            self.clt_chunks_per_zone = clt_chunks_per_zone
            self.luns = luns
            self.alignment_tables = alignment_tables
            self._cat_cache.clear()
            self._degraded_cat_pages.clear()
            self._rdp_cache.clear()
            self.warnings.extend(extra_warns)
            self.disk_read_errors = errs
            self.bad_sector_locations = bad_locs
            self.unrecoverable_sectors = unrec
            self._read_error_warns_emitted = warn_cnt
            self._read_error_warn_suppressed = warn_supp
            if len(ordered) > 1:
                self.warnings.append(
                    f"No ZoneTable candidate passed all Zone 0 / CATLooku CRCs; using best "
                    f"structurally valid candidate LD #{zt.source_ld} RN {zt.source_region} "
                    f"(seq={zt.header.sequence})"
                )
            return

        raise BeyondRaidError(
            f"All ZoneTable candidate(s) failed Zone 0 / CATLooku validation: {'; '.join(failures)}"
        )

    def _load_z0it(self) -> None:
        raw = self.read_zone(0, 0, 4096, allow_zero_fill=False)
        if raw[0:8] != Z0IT_MAGIC:
            raise BeyondRaidError(f"Zone 0 does not start with InfoTabl magic: {raw[0:8]!r}")
        size, crc_stored, _ver, max_entries = struct.unpack_from("<IIII", raw, 8)
        if size < 24 or size > 4096:
            raise BeyondRaidError(f"Unexpected Z0IT size: {size}")
        buf = bytearray(raw[:size])
        buf[12:16] = b"\x00\x00\x00\x00"
        self.z0it_crc_ok = (
            crc_stored == 0
            or crc32_ieee(buf) == crc_stored
            or crc32_zero(buf) == crc_stored
        )
        if not self.z0it_crc_ok:
            self.warnings.append(f"Z0IT (InfoTabl) CRC mismatch (stored=0x{crc_stored:08x})")

        for idx in range(max_entries):
            off = 24 + idx * 24
            if off + 24 > size:
                break
            e_off, e_size, e_ver = struct.unpack_from("<III", raw, off)
            tag_raw = raw[off + 12 : off + 24]
            if e_ver == 0xFFFFFFFF:
                continue
            tag = tag_raw.split(b"\x00", 1)[0].decode("ascii", errors="replace")
            if tag:
                self.z0it_entries[tag] = Z0itEntry(
                    index=idx, offset=e_off, size=e_size, version=e_ver, tag=tag
                )

    def _load_clt(self) -> None:
        clt_entry = self.z0it_entries.get("CATLooku")
        if clt_entry is None:
            raise BeyondRaidError("Zone 0 InfoTabl has no 'CATLooku' entry")

        hdr = self.read_zone(0, clt_entry.offset, SECTOR_BYTES, allow_zero_fill=False)
        if hdr[0:8] != CLT_MAGIC:
            raise BeyondRaidError(f"Bad CATLooku magic: {hdr[0:8]!r}")

        hdr_size, clt_ver, max_luns = struct.unpack_from("<HHI", hdr, 8)
        self.clt_chunks_per_zone = (
            struct.unpack_from("<I", hdr, 0x24)[0]
            if max_luns == 1
            else struct.unpack_from("<I", hdr, 0x114)[0]
        )

        # Verify CLT header CRC (verified in CATLookupTable::Validate @ 0x003b5210)
        crc_off = 0x28 if max_luns == 1 else 0x118
        crc_stored, = struct.unpack_from("<I", hdr, crc_off)
        if hdr_size <= SECTOR_BYTES:
            buf = bytearray(hdr[:hdr_size])
            buf[crc_off : crc_off + 4] = b"\x00\x00\x00\x00"
            self.clt_crc_ok = (crc_stored == 0) or (crc32_zero(buf) == crc_stored)
            if not self.clt_crc_ok:
                self.warnings.append(f"CATLooku header CRC mismatch (stored=0x{crc_stored:08x})")

        # Parse per-LUN descriptors (max_luns up to 16)
        lun_count = min(max_luns, 16)
        # Compute per-LUN section stride inside CATLooku Z0IT blob for multi-LUN packs.
        # LUN 0 always starts at offset +0x200. For multi-LUN packs (LUN > 0),
        # each LUN section holds uint32[max_cat_zones] + chunk_clean_bitmap rounded to 512 B.
        per_lun_stride = ((clt_entry.size - SECTOR_BYTES) // max(lun_count, 1)) & ~(SECTOR_BYTES - 1)

        for lun_idx in range(lun_count):
            base = 0x10 + lun_idx * 16
            num_cat_zones, flags, _idx_field, max_lba_lo = struct.unpack_from("<4I", hdr, base)
            max_lba_hi = (
                struct.unpack_from("<I", hdr, 0x11C + lun_idx * 4)[0] if max_luns > 1 else 0
            )
            lun_id = (
                struct.unpack_from("<H", hdr, 0x15C + lun_idx * 2)[0] if max_luns > 1 else 0
            )
            if num_cat_zones == 0:
                continue
            max_lba = (max_lba_hi << 32) | max_lba_lo
            table_off = clt_entry.offset + SECTOR_BYTES + lun_idx * per_lun_stride
            raw_zones = self.read_zone(0, table_off, num_cat_zones * 4, allow_zero_fill=False)
            cat_zones = struct.unpack(f"<{num_cat_zones}I", raw_zones)
            self.luns[lun_idx] = LunDescriptor(
                lun_index=lun_idx,
                lun_id=lun_id,
                num_cat_zones=num_cat_zones,
                flags=flags,
                max_lba=max_lba,
                cat_zones=cat_zones,
            )

        if not self.luns:
            raise BeyondRaidError("No active LUNs found in CATLooku")

    # ------------------------------------------------------------------
    # Intra-zone reading & parity reconstruction (all redundancy modes)
    # ------------------------------------------------------------------

    def _warn_read_issue(self, msg: str) -> None:
        if self._read_error_warns_emitted < self._read_error_warn_limit:
            self._read_error_warns_emitted += 1
            self.warnings.append(msg)
        elif not self._read_error_warn_suppressed:
            self._read_error_warn_suppressed = True
            self.warnings.append(
                "Further disk read-error warnings suppressed (check pack.disk_read_errors / pack.unrecoverable_sectors)"
            )

    def _read_slot(
        self, z: ZoneTableEntry, slot: int, in_reg_off: int, length: int
    ) -> bytes | None:
        ld = z.logical_disks[slot]
        rn = z.regions[slot]
        if rn == 0 or ld == 0xFFFF:
            return None
        disk = self.disks.get(ld)
        if disk is None:
            return None
        try:
            return disk.read_region(rn, in_reg_off, length)
        except DiskReadError as exc:
            self.disk_read_errors += 1
            phys_off = rn * disk.rmmd.region_stride_bytes + in_reg_off
            if length > 0 and (phys_off // SECTOR_BYTES) == ((phys_off + length - 1) // SECTOR_BYTES):
                self.bad_sector_locations.add((ld, phys_off // SECTOR_BYTES))
            self._warn_read_issue(f"Zone {z.zone_num} slot {slot}: {exc} (trying mirror/parity fallback)")
            return None

    def _read_mirrored_chunk(
        self,
        z: ZoneTableEntry,
        zoff: int,
        length: int,
        copies: int,
        *,
        allow_zero_fill: bool,
    ) -> bytes:
        """Read a contiguous span within a single region of a 1/2/3-way mirrored zone."""
        reg_bytes = self.region_data_bytes
        ri = zoff // reg_bytes
        ir = zoff % reg_bytes
        errs_before = self.disk_read_errors
        for copy_idx in range(copies):
            data = self._read_slot(z, ri + copy_idx * REGIONS_PER_DATA_ZONE, ir, length)
            if data is not None:
                return data

        # Sector-level fallback: if mirror disks hit bad sectors at *different* 512 B offsets
        # within a span crossing a sector boundary, splitting on 512 B boundaries recovers 100%.
        if length > SECTOR_BYTES - (zoff % SECTOR_BYTES) and self.disk_read_errors > errs_before:
            any_present = any(
                z.regions[ri + c * REGIONS_PER_DATA_ZONE] != 0
                and z.logical_disks[ri + c * REGIONS_PER_DATA_ZONE] in self.disks
                for c in range(copies)
            )
            if any_present:
                out = bytearray()
                cur = zoff
                rem = length
                while rem > 0:
                    take = min(rem, SECTOR_BYTES - (cur % SECTOR_BYTES))
                    out.extend(
                        self._read_mirrored_chunk(
                            z, cur, take, copies, allow_zero_fill=allow_zero_fill
                        )
                    )
                    cur += take
                    rem -= take
                return bytes(out)

        if allow_zero_fill:
            start_sec = zoff // SECTOR_BYTES
            end_sec = (zoff + length - 1) // SECTOR_BYTES
            self.unrecoverable_sectors += end_sec - start_sec + 1
            self._warn_read_issue(
                f"Zone {z.zone_num} ({z.redundancy.name}) off=0x{zoff:x} len={length}: "
                f"unrecoverable on all copies; zero-filling (--tolerate-read-errors)"
            )
            return b"\x00" * length

        lds = [z.logical_disks[ri + c * REGIONS_PER_DATA_ZONE] for c in range(copies)]
        raise BeyondRaidError(
            f"Zone {z.zone_num} ({z.redundancy.name}) region {ri} unrecoverable: "
            f"all mirror disks missing or unreadable (LDs {lds})"
        )

    def _recover_drstripe_superstripe(
        self,
        z: ZoneTableEntry,
        ss_idx: int,
        *,
        sub_off: int = 0,
        sub_len: int | None = None,
        target_cell: tuple[int, int] | None = None,
    ) -> list[list[bytes]]:
        """Reconstruct data blocks in a DRStripe super-stripe via RDP (Row-Diagonal Parity).

        When `sub_len` is None (default), solves full `block_size` chunks and caches the
        super-stripe in `_rdp_cache`. When `sub_len` is given (e.g. 512 B during bad-sector
        splitting), solves only `[sub_off : sub_off + sub_len]` within each block — valid
        because RDP XORs independently at identical byte offsets across rows. When
        `target_cell=(row, data_col)` is given, returns as long as that specific cell was
        solved even if an unrelated cell in the super-stripe remains unsolvable.

        Exact geometry verified from `DataWindow::buildXOR2DWindows` (0x0045afac) and
        `ZoneManager::RecoverDRStripeBlockWithData` (0x004f03b0) in Drobo 5N `runesa.vxe`:
          - Prime p in {3, 5, 5, 7, 11}; super-stripe has m = p - 1 rows.
          - Padded columns 0..pad-1 are virtual all-zero blocks (pad=1 for DRStripe5,
            pad=2 for DRStripe10, pad=0 otherwise).
          - Real data column k sits at padded column c = pad + k (k in 0..data_cols-1).
          - Horizontal parity P sits at padded column m (real column data_cols):
              P[r] = XOR_{c=0..m-1} grid[r][c]
          - Diagonal parity Q[d] (d in 0..m-1, stored at row d of real column data_cols + 1):
              Q[d] = XOR_{r=0..m-1} grid[r][(r + d) % p]
            (diagonal d = m = p - 1 is omitted, matching classic Corbett et al. RDP).
        """
        use_cache = sub_len is None and sub_off == 0 and target_cell is None
        cache_key = (z.zone_num, ss_idx)
        if use_cache:
            cached = self._rdp_cache.get(cache_key)
            if cached is not None:
                self._rdp_cache.move_to_end(cache_key)
                return cached

        red = z.redundancy
        p = red.rdp_prime
        m = red.rdp_rows
        pad = red.rdp_zero_pad_cols
        data_cols = red.data_width
        regs_per_col = red.regs_per_col
        bs = z.stripe_block_size
        slice_len = bs if sub_len is None else sub_len
        reg_bytes = self.region_data_bytes

        base_row = ss_idx * m
        grid: list[list[int | None]] = [[None] * p for _ in range(m)]
        q_vals: list[int | None] = [None] * m

        for r in range(m):
            row_off = (base_row + r) * bs
            ric = row_off // reg_bytes
            in_reg = (row_off % reg_bytes) + sub_off

            # Leading virtual zero-padded columns
            for c in range(pad):
                grid[r][c] = 0

            # Real data columns (0..data_cols-1) -> padded columns (pad..m-1)
            for k in range(data_cols):
                chunk = self._read_slot(z, k * regs_per_col + ric, in_reg, slice_len)
                if chunk is not None:
                    grid[r][pad + k] = int.from_bytes(chunk, "little")

            # Horizontal parity P (real column data_cols) -> padded column m
            p_chunk = self._read_slot(z, data_cols * regs_per_col + ric, in_reg, slice_len)
            if p_chunk is not None:
                grid[r][m] = int.from_bytes(p_chunk, "little")

            # Diagonal parity Q (real column data_cols + 1) -> diagonal index d = r
            q_chunk = self._read_slot(z, (data_cols + 1) * regs_per_col + ric, in_reg, slice_len)
            if q_chunk is not None:
                q_vals[r] = int.from_bytes(q_chunk, "little")

        # Iteratively peel single-unknown row (P) and diagonal (Q) equations.
        # Mathematically guaranteed to solve any <= 2 missing columns for prime p.
        progress = True
        while progress:
            progress = False
            # Pass 1: horizontal row parity equations (XOR_{c=0..p-1} grid[r][c] == 0)
            for r in range(m):
                row = grid[r]
                miss_c = -1
                miss_cnt = 0
                acc = 0
                for c in range(p):
                    val = row[c]
                    if val is None:
                        miss_c = c
                        miss_cnt += 1
                        if miss_cnt > 1:
                            break
                    else:
                        acc ^= val
                if miss_cnt == 1:
                    row[miss_c] = acc
                    progress = True

            # Pass 2: diagonal parity equations (XOR_{r=0..m-1} grid[r][(r + d) % p] == Q[d])
            for d in range(m):
                qd = q_vals[d]
                if qd is None:
                    continue
                miss_r = -1
                miss_c = -1
                miss_cnt = 0
                acc = qd
                for r in range(m):
                    c = (r + d) % p
                    val = grid[r][c]
                    if val is None:
                        miss_r = r
                        miss_c = c
                        miss_cnt += 1
                        if miss_cnt > 1:
                            break
                    else:
                        acc ^= val
                if miss_cnt == 1:
                    grid[miss_r][miss_c] = acc
                    progress = True

        if target_cell is not None:
            tr, tc = target_cell
            val = grid[tr][pad + tc]
            if val is None:
                raise BeyondRaidError(
                    f"Zone {z.zone_num} ({red.name}) super-stripe {ss_idx} unrecoverable: "
                    f"more than 2 columns missing (cannot solve row {tr}, data col {tc})"
                )
            solved_partial: list[list[bytes]] = [[b""] * data_cols for _ in range(m)]
            solved_partial[tr][tc] = val.to_bytes(slice_len, "little")
            return solved_partial

        # Extract reconstructed real data blocks
        solved: list[list[bytes]] = []
        for r in range(m):
            row_bytes: list[bytes] = []
            for k in range(data_cols):
                val = grid[r][pad + k]
                if val is None:
                    raise BeyondRaidError(
                        f"Zone {z.zone_num} ({red.name}) super-stripe {ss_idx} unrecoverable: "
                        f"more than 2 columns missing (cannot solve row {r}, data col {k})"
                    )
                row_bytes.append(val.to_bytes(slice_len, "little"))
            solved.append(row_bytes)

        if use_cache:
            self._rdp_cache[cache_key] = solved
            if len(self._rdp_cache) > self._rdp_cache_limit:
                self._rdp_cache.popitem(last=False)
        return solved

    @staticmethod
    def _pq_gf_tables() -> tuple[list[int], list[int]]:
        """GF(2^8) exp/log tables for Cavium Octeon B1200i RAID-6 (`poly = 0x11D`, `g = 0x02`)."""
        cache = getattr(BeyondRaidPack, "_PQ_GF_CACHE", None)
        if cache is not None:
            return cache
        exp = [0] * 512
        log = [0] * 256
        x = 1
        for i in range(255):
            exp[i] = x
            log[x] = i
            x <<= 1
            if x & 0x100:
                x ^= 0x11D
        for i in range(255, 512):
            exp[i] = exp[i - 255]
        BeyondRaidPack._PQ_GF_CACHE = (exp, log)  # type: ignore[attr-defined]
        return (exp, log)

    @staticmethod
    def _pq_gf_mul_buf(buf: bytes, coeff: int, exp: list[int], log: list[int]) -> bytes:
        if coeff == 0:
            return bytes(len(buf))
        if coeff == 1:
            return buf
        lc = log[coeff]
        lut = bytes(0 if b == 0 else exp[lc + log[b]] for b in range(256))
        return buf.translate(lut)

    def _recover_pqstripe_chunk(
        self,
        z: ZoneTableEntry,
        data_cols: int,
        regs_per_col: int,
        reg_in_col: int,
        in_reg: int,
        length: int,
        target_col: int,
    ) -> bytes:
        """Recover `target_col` in a B1200i `PQStripe4..10` zone under 2-disk failure.

        Matches Ghidra 12.2 decompilation of `cvmrc_raid6_recover_2datablocks @ 0xc1895d84`
        (Cavium Octeon GF(2^8) Vandermonde RAID-6: `P = XOR(D_i)`, `Q = XOR(2^i * D_i)`).
        """
        exp, log = self._pq_gf_tables()
        data_bufs: list[bytes | None] = []
        missing_data: list[int] = []
        for c in range(data_cols):
            chunk = self._read_slot(z, c * regs_per_col + reg_in_col, in_reg, length)
            data_bufs.append(chunk)
            if chunk is None:
                missing_data.append(c)

        p_buf = self._read_slot(z, data_cols * regs_per_col + reg_in_col, in_reg, length)
        q_buf = self._read_slot(z, (data_cols + 1) * regs_per_col + reg_in_col, in_reg, length)

        if target_col not in missing_data and data_bufs[target_col] is not None:
            return data_bufs[target_col]  # type: ignore[return-value]

        # Case 1: 1 missing data column `x` + missing `P` (Q survives): D_x = g^(-x) * (Q ^ sum_{i!=x} g^i * D_i)
        if len(missing_data) == 1:
            if q_buf is None:
                raise BeyondRaidError(
                    f"Zone {z.zone_num} ({z.redundancy.name}) unrecoverable: data col {missing_data[0]}, P, and Q all missing"
                )
            x = missing_data[0]
            q_acc = q_buf
            for i in range(data_cols):
                if i == x:
                    continue
                gi = exp[i % 255]
                q_acc = _xor_bytes(q_acc, self._pq_gf_mul_buf(data_bufs[i], gi, exp, log))  # type: ignore[arg-type]
            inv_gx = exp[(255 - (x % 255)) % 255]
            return self._pq_gf_mul_buf(q_acc, inv_gx, exp, log)

        # Case 2: 2 missing data columns `x < y` (both P and Q survive)
        if len(missing_data) == 2 and p_buf is not None and q_buf is not None:
            x, y = missing_data[0], missing_data[1]
            p_xy = p_buf
            q_xy = q_buf
            for i in range(data_cols):
                if i in (x, y):
                    continue
                db = data_bufs[i]
                assert db is not None
                p_xy = _xor_bytes(p_xy, db)
                q_xy = _xor_bytes(q_xy, self._pq_gf_mul_buf(db, exp[i % 255], exp, log))

            # Exact Octeon cvmrc_raid6_recover_2datablocks Vandermonde inverse:
            #   denom = g^(y - x) ^ 1
            #   A = inv(denom)
            #   B = A * g^(-y)
            #   D_y = (g^x * P_xy ^ Q_xy) / (g^y ^ g^x) = g^(-x) * A * Q_xy ^ A * P_xy -> solved cleanly:
            #   Since P_xy = D_x ^ D_y and Q_xy = g^x*D_x ^ g^y*D_y:
            #     g^y * P_xy ^ Q_xy = (g^y ^ g^x) * D_x
            #     => D_x = (g^y / (g^y ^ g^x)) * P_xy ^ (1 / (g^y ^ g^x)) * Q_xy
            #     Notice g^y / (g^y ^ g^x) = 1 / (1 ^ g^(x-y)) = g^(y-x) / (g^(y-x) ^ 1) = (A * g^(y-x))
            #     and 1 / (g^y ^ g^x) = g^(-x) * inv(g^(y-x) ^ 1) = A * g^(-x)!
            denom = exp[(y - x) % 255] ^ 1
            inv_denom = exp[255 - log[denom]]
            c_p = exp[(log[inv_denom] + (y - x)) % 255]
            c_q = exp[(log[inv_denom] + (255 - (x % 255))) % 255]
            dx = _xor_bytes(
                self._pq_gf_mul_buf(p_xy, c_p, exp, log),
                self._pq_gf_mul_buf(q_xy, c_q, exp, log),
            )
            if target_col == x:
                return dx
            return _xor_bytes(p_xy, dx)

        raise BeyondRaidError(
            f"Zone {z.zone_num} ({z.redundancy.name}) unrecoverable: "
            f"missing_data={missing_data}, P={'ok' if p_buf is not None else 'missing'}, "
            f"Q={'ok' if q_buf is not None else 'missing'}"
        )

    def _read_striped_chunk(
        self,
        z: ZoneTableEntry,
        zoff: int,
        length: int,
        *,
        allow_zero_fill: bool,
    ) -> bytes:
        """Read a contiguous span inside ONE stripe block of a striped zone.

        Handles HStripe3/4/5/7/9, MStripe4/6/8/12, M3Stripe6/9/12,
        DRStripe4/5/6/8/10 (normal + 1-disk P XOR + 2-disk RDP Q recovery),
        and PQStripe4/5/6/8/10 (normal + 1-disk P XOR), with automatic 512 B
        sector-level fallback when multiple disks suffer bad sectors at distinct offsets.
        """
        red = z.redundancy
        bs = z.stripe_block_size
        data_cols = red.data_width
        regs_per_col = red.regs_per_col
        reg_bytes = self.region_data_bytes

        stripe_idx = zoff // (data_cols * bs)
        in_stripe = zoff % (data_cols * bs)
        col = in_stripe // bs
        in_chunk = in_stripe % bs
        col_byte_off = stripe_idx * bs + in_chunk
        reg_in_col = col_byte_off // reg_bytes
        in_reg = col_byte_off % reg_bytes

        data_slot = col * regs_per_col + reg_in_col
        errs_before = self.disk_read_errors

        # Fast path: direct read from data column
        direct = self._read_slot(z, data_slot, in_reg, length)
        if direct is not None:
            return direct

        err: BeyondRaidError | None = None

        # Degraded path 1: MStripe (2 copies: data_slot and data_slot + 24)
        if red.is_mstripe:
            alt = self._read_slot(z, data_slot + REGIONS_PER_DATA_ZONE, in_reg, length)
            if alt is not None:
                return alt
            err = BeyondRaidError(
                f"Zone {z.zone_num} ({red.name}) slot {data_slot} unrecoverable: "
                f"both mirror copies missing or unreadable"
            )

        # Degraded path 2: M3Stripe (3 copies: +0, +24, +48)
        elif red.is_m3stripe:
            for copy_idx in (1, 2):
                alt = self._read_slot(
                    z, data_slot + copy_idx * REGIONS_PER_DATA_ZONE, in_reg, length
                )
                if alt is not None:
                    return alt
            err = BeyondRaidError(
                f"Zone {z.zone_num} ({red.name}) slot {data_slot} unrecoverable: "
                f"all 3 mirror copies missing or unreadable"
            )

        # Degraded path 3: HStripe / VStripe / DRStripe / PQStripe single-disk horizontal XOR via P parity
        # Primary parity P is ALWAYS in column `data_cols` (slots 24 .. 24 + regs_per_col - 1).
        elif red.is_hstripe or red.is_vstripe or red.is_drstripe or red.is_pqstripe:
            acc: bytes | None = None
            missing_cols: list[int] = [col]
            for c in range(data_cols + 1):  # data columns 0..data_cols-1 plus P column data_cols
                if c == col:
                    continue
                other_slot = c * regs_per_col + reg_in_col
                chunk = self._read_slot(z, other_slot, in_reg, length)
                if chunk is None:
                    missing_cols.append(c)
                    continue
                acc = chunk if acc is None else _xor_bytes(acc, chunk)

            if len(missing_cols) == 1 and acc is not None:
                return acc

            # Degraded path 4: DRStripe 2-disk failure recovery via RDP diagonal parity Q
            if red.is_drstripe:
                m = red.rdp_rows
                ss_idx = stripe_idx // m
                row_in_ss = stripe_idx % m
                try:
                    if length <= SECTOR_BYTES - (zoff % SECTOR_BYTES):
                        solved = self._recover_drstripe_superstripe(
                            z,
                            ss_idx,
                            sub_off=in_chunk,
                            sub_len=length,
                            target_cell=(row_in_ss, col),
                        )
                        return solved[row_in_ss][col]
                    solved = self._recover_drstripe_superstripe(z, ss_idx)
                    return solved[row_in_ss][col][in_chunk : in_chunk + length]
                except BeyondRaidError as rdp_exc:
                    err = rdp_exc
            elif red.is_pqstripe:
                try:
                    return self._recover_pqstripe_chunk(
                        z, data_cols, regs_per_col, reg_in_col, in_reg, length, col
                    )
                except BeyondRaidError as pq_exc:
                    err = pq_exc
            else:
                err = BeyondRaidError(
                    f"Zone {z.zone_num} ({red.name}) unrecoverable: "
                    f"{len(missing_cols)} columns missing ({missing_cols}) on single-parity zone"
                )
        else:
            raise BeyondRaidError(
                f"Unsupported redundancy type {red.name} ({int(red)}) on Zone {z.zone_num}"
            )

        # Sector-level fallback: if a span crossing a 512 B boundary failed because at least one
        # present disk hit a bad sector, retry sector-by-sector to recover every healthy sector.
        if length > SECTOR_BYTES - (zoff % SECTOR_BYTES) and self.disk_read_errors > errs_before:
            out = bytearray()
            cur = zoff
            rem = length
            while rem > 0:
                take = min(rem, SECTOR_BYTES - (cur % SECTOR_BYTES))
                out.extend(
                    self._read_striped_chunk(z, cur, take, allow_zero_fill=allow_zero_fill)
                )
                cur += take
                rem -= take
            return bytes(out)

        if allow_zero_fill:
            start_sec = zoff // SECTOR_BYTES
            end_sec = (zoff + length - 1) // SECTOR_BYTES
            self.unrecoverable_sectors += end_sec - start_sec + 1
            self._warn_read_issue(
                f"Zone {z.zone_num} ({red.name}) off=0x{zoff:x} len={length}: "
                f"{err}; zero-filling (--tolerate-read-errors)"
            )
            return b"\x00" * length

        if err is None:
            raise BeyondRaidError(
                f"Zone {z.zone_num} ({red.name}) off=0x{zoff:x} len={length} unrecoverable"
            )
        raise err

    def read_zone(
        self,
        zone_num: int,
        byte_offset: int,
        length: int,
        *,
        allow_zero_fill: bool | None = None,
    ) -> bytes:
        """Read an arbitrary logical byte range from a BeyondRAID zone."""
        if length == 0:
            return b""
        z = self.zone_table.entries.get(zone_num)
        if z is None:
            raise BeyondRaidError(f"Zone {zone_num} does not exist in ZoneTable")

        zone_bytes = self.zone_table.header.zone_bytes
        if byte_offset < 0 or byte_offset + length > zone_bytes:
            raise BeyondRaidError(
                f"Zone {zone_num} read out of range: off=0x{byte_offset:x}, len={length}"
            )

        zero_fill = self.tolerate_read_errors if allow_zero_fill is None else allow_zero_fill
        red = z.redundancy
        out = bytearray()
        cur = byte_offset
        rem = length
        reg_bytes = self.region_data_bytes

        if red == RedundancyType.NONE:
            while rem > 0:
                take = min(rem, reg_bytes - (cur % reg_bytes))
                out.extend(
                    self._read_mirrored_chunk(z, cur, take, copies=1, allow_zero_fill=zero_fill)
                )
                cur += take
                rem -= take
            return bytes(out)

        if red in (RedundancyType.SELF_MIRRORED, RedundancyType.MIRRORED):
            while rem > 0:
                take = min(rem, reg_bytes - (cur % reg_bytes))
                out.extend(
                    self._read_mirrored_chunk(z, cur, take, copies=2, allow_zero_fill=zero_fill)
                )
                cur += take
                rem -= take
            return bytes(out)

        if red == RedundancyType.MIRRORED3:
            while rem > 0:
                take = min(rem, reg_bytes - (cur % reg_bytes))
                out.extend(
                    self._read_mirrored_chunk(z, cur, take, copies=3, allow_zero_fill=zero_fill)
                )
                cur += take
                rem -= take
            return bytes(out)

        if red.is_hstripe or red.is_mstripe or red.is_m3stripe or red.is_drstripe or red.is_pqstripe:
            bs = z.stripe_block_size
            while rem > 0:
                # Stay within one stripe block (and therefore within one region too, since bs | reg_bytes)
                take = min(rem, bs - (cur % bs))
                out.extend(
                    self._read_striped_chunk(z, cur, take, allow_zero_fill=zero_fill)
                )
                cur += take
                rem -= take
            return bytes(out)

        raise BeyondRaidError(f"Unsupported redundancy type {red.name} ({int(red)}) on Zone {zone_num}")

    # ------------------------------------------------------------------
    # CAT translation & Virtual LUN reading
    # ------------------------------------------------------------------

    @property
    def clusters_per_cat_zone(self) -> int:
        return REGIONS_PER_DATA_ZONE * self.sectors_per_region * CAT_ENTRIES_PER_SECTOR

    def lookup_cat(self, lun_cluster: int, lun_index: int = 0) -> CatEntry | None:
        """Translate a 4 KiB LUN cluster index to its CatEntry (or None if unallocated).

        Metadata reads are strictly non-zero-filled so an unreadable CAT sector is never
        cached or mistaken for genuinely unallocated sparse space. If a 64 KiB CAT page has
        an unrecoverable sector elsewhere, falls back to reading only the target 512 B sector.
        """
        lun = self.luns.get(lun_index)
        if lun is None:
            raise BeyondRaidError(f"LUN {lun_index} does not exist")

        cpcz = self.clusters_per_cat_zone
        cz_idx = lun_cluster // cpcz
        if cz_idx >= len(lun.cat_zones):
            return None
        cat_zone_num = lun.cat_zones[cz_idx]
        if cat_zone_num == 0:
            return None

        in_cz = lun_cluster % cpcz
        sec = in_cz // CAT_ENTRIES_PER_SECTOR
        ent_idx = in_cz % CAT_ENTRIES_PER_SECTOR

        page_idx = sec // self._cat_page_sectors
        page_key = (cat_zone_num, page_idx)
        if page_key in self._degraded_cat_pages:
            sec_data = self.read_zone(
                cat_zone_num, sec * SECTOR_BYTES, SECTOR_BYTES, allow_zero_fill=False
            )
            entry = CatEntry.parse(sec_data, ent_idx * CAT_ENTRY_BYTES)
            return entry if entry.is_allocated else None

        page_data = self._cat_cache.get(page_key)
        if page_data is None:
            page_off = page_idx * self._cat_page_sectors * SECTOR_BYTES
            page_len = min(
                self._cat_page_sectors * SECTOR_BYTES,
                self.zone_table.header.zone_bytes - page_off,
            )
            try:
                page_data = self.read_zone(cat_zone_num, page_off, page_len, allow_zero_fill=False)
            except BeyondRaidError:
                # Mark page degraded so future lookups in this 64 KiB page go directly to
                # strict 512 B reads without re-probing the whole page on every cluster.
                self._degraded_cat_pages.add(page_key)
                sec_data = self.read_zone(
                    cat_zone_num, sec * SECTOR_BYTES, SECTOR_BYTES, allow_zero_fill=False
                )
                entry = CatEntry.parse(sec_data, ent_idx * CAT_ENTRY_BYTES)
                return entry if entry.is_allocated else None
            self._cat_cache[page_key] = page_data
            if len(self._cat_cache) > self._cat_cache_limit:
                self._cat_cache.popitem(last=False)
        else:
            self._cat_cache.move_to_end(page_key)

        sec_in_page = sec % self._cat_page_sectors
        off = sec_in_page * SECTOR_BYTES + ent_idx * CAT_ENTRY_BYTES
        entry = CatEntry.parse(page_data, off)
        return entry if entry.is_allocated else None

    def _load_alignment_tables(self) -> None:
        """Load optional Zone 0 `TI0Z-MA` (`AlignmentManager::OnDiskStore`, `"AM-ODS"` v2) tables.

        Verified in Drobo 5D `4.2.3` `runesa.vxe` (`TableReaderDefault::ReadIntoCache` @ `0x00318d34`,
        `AlignmentManager::GetAdjustedLba` @ `0x00311934`):
          - Header at `TI0Z-MA + 0x000`: `char sig[8] = "AM-ODS\\0\\0"`, `uint32 version` (`2`).
          - Per-LUN table at `TI0Z-MA + 0x200 + lun_index * 2560` (5 sectors = 128 x 20-byte records):
            `struct { uint64 start_lba; uint64 num_blocks; uint32 adjustment_sectors; }`, terminated
            when `num_blocks == 0`.
        """
        am = self.z0it_entries.get("TI0Z-MA")
        if am is None or am.size < 0x200:
            return
        hdr = self.read_zone(0, am.offset, 16, allow_zero_fill=False)
        sig, ver = struct.unpack_from("<8sI", hdr, 0)
        if sig != b"AM-ODS\x00\x00" or ver != 2:
            return

        for lun_idx in sorted(self.luns):
            tbl_off = 0x200 + lun_idx * 2560
            if tbl_off + 2560 > am.size:
                break
            raw = self.read_zone(0, am.offset + tbl_off, 2560, allow_zero_fill=False)
            recs: list[AlignmentRecord] = []
            for i in range(128):
                start_lba, num_blocks, adj = struct.unpack_from("<QQI", raw, i * 20)
                if num_blocks == 0:
                    break
                recs.append(AlignmentRecord(start_lba=start_lba, num_blocks=num_blocks, adjustment_sectors=adj))
            if recs and any(r.adjustment_sectors != 0 for r in recs):
                recs.sort(key=lambda r: r.start_lba)
                self.alignment_tables[lun_idx] = recs

    def _read_lun_raw(self, byte_offset: int, length: int, lun_index: int = 0) -> bytes:
        """Read an already-alignment-adjusted byte range directly via CAT."""
        if lun_index not in self.luns:
            raise BeyondRaidError(f"LUN {lun_index} does not exist")
        j1 = getattr(self, "j1_overlay", None)
        if j1 is not None:
            full = j1.read_full_adjusted_range(lun_index, byte_offset, length)
            if full is not None:
                return full
        out = bytearray()
        cur = byte_offset
        rem = length

        while rem > 0:
            first_cluster = cur // CLUSTER_BYTES
            in_first = cur % CLUSTER_BYTES
            try:
                entry = self.lookup_cat(first_cluster, lun_index=lun_index)
            except BeyondRaidError as exc:
                if not self.tolerate_read_errors:
                    raise
                run_bytes = min(rem, CLUSTER_BYTES - in_first)
                start_sec = cur // SECTOR_BYTES
                end_sec = (cur + run_bytes - 1) // SECTOR_BYTES
                self.unrecoverable_sectors += end_sec - start_sec + 1
                self._warn_read_issue(
                    f"LUN #{lun_index} cluster {first_cluster} (off=0x{cur:x}, len={run_bytes}): "
                    f"CAT metadata unreadable ({exc}); zero-filling (--tolerate-read-errors)"
                )
                out.extend(b"\x00" * run_bytes)
                cur += run_bytes
                rem -= run_bytes
                continue

            if entry is None:
                # Coalesce consecutive unallocated clusters
                run_bytes = min(rem, CLUSTER_BYTES - in_first)
                cur += run_bytes
                rem -= run_bytes
                out.extend(b"\x00" * run_bytes)
                continue

            # Coalesce contiguous clusters inside the same zone up to 1 MiB per zone read
            run_bytes = min(rem, CLUSTER_BYTES - in_first)
            next_cluster = first_cluster + 1
            expected_zcluster = entry.cluster_in_zone + 1
            max_run = 1024 * 1024

            while run_bytes < rem and run_bytes + CLUSTER_BYTES <= max_run:
                try:
                    nxt = self.lookup_cat(next_cluster, lun_index=lun_index)
                except BeyondRaidError:
                    break
                if (
                    nxt is not None
                    and nxt.zone_num == entry.zone_num
                    and nxt.cluster_in_zone == expected_zcluster
                ):
                    take = min(rem - run_bytes, CLUSTER_BYTES)
                    run_bytes += take
                    next_cluster += 1
                    expected_zcluster += 1
                else:
                    break

            zoff = entry.zone_byte_offset + in_first
            out.extend(self.read_zone(entry.zone_num, zoff, run_bytes))
            cur += run_bytes
            rem -= run_bytes

        result = bytes(out)
        if j1 is not None:
            result = j1.apply_to_adjusted_read(lun_index, byte_offset, result)
        return result

    def read_lun(self, byte_offset: int, length: int, lun_index: int = 0) -> bytes:
        """Read an arbitrary host byte range from a virtual BeyondRAID LUN.

        Applies Zone 0 `TI0Z-MA` (`AlignmentManager`) LBA adjustments automatically when present
        (e.g., Windows GPT + MSR + NTFS volumes on Drobo 5D), coalesces contiguous clusters that
        map into the same zone for high throughput, and returns zeroes for unallocated thin clusters.
        """
        if length <= 0:
            return b""
        if byte_offset < 0:
            raise BeyondRaidError(f"Negative LUN offset: {byte_offset}")

        recs = self.alignment_tables.get(lun_index)
        if not recs:
            return self._read_lun_raw(byte_offset, length, lun_index=lun_index)

        # Slice the read across any AlignmentManager range boundary and apply `+adjustment_bytes`
        out = bytearray()
        cur = byte_offset
        end = byte_offset + length
        while cur < end:
            matched: AlignmentRecord | None = None
            next_boundary = end
            for r in recs:
                if r.start_byte <= cur < r.end_byte:
                    matched = r
                    next_boundary = min(end, r.end_byte)
                    break
                if r.start_byte > cur:
                    next_boundary = min(end, r.start_byte)
                    break
            seg_len = next_boundary - cur
            adj = matched.adjustment_bytes if matched is not None else 0
            out.extend(self._read_lun_raw(cur + adj, seg_len, lun_index=lun_index))
            cur = next_boundary
        return bytes(out)

    # ------------------------------------------------------------------
    # Diagnostics & Parity Verification
    # ------------------------------------------------------------------

    def read_event_log(self, limit: int = 100) -> list[str]:
        """Decode recent EventLog records (`eventLogRecord`: u32 ts, u32 msg_id, char[120])."""
        from datetime import datetime, timezone

        entry = self.z0it_entries.get("EventLog")
        if entry is None:
            return []
        # 4 KiB EventLog header followed by 128-byte records
        raw = self.read_zone(0, entry.offset + 0x1000, max(0, entry.size - 0x1000))
        lines: list[str] = []
        for off in range(0, len(raw) - 127, 128):
            ts, msg_id = struct.unpack_from("<II", raw, off)
            txt = raw[off + 8 : off + 128].split(b"\x00", 1)[0].decode("ascii", errors="replace").strip()
            if not txt:
                continue
            try:
                tstr = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            except (OSError, OverflowError, ValueError):
                tstr = f"ts=0x{ts:08x}"
            lines.append(f"[{tstr} | 0x{msg_id:08X}] {txt}")
        return lines[-limit:] if limit > 0 else lines

    def verify_zone_parity(self, zone_num: int, samples: int = 32) -> tuple[int, int, str]:
        """Verify mirror equality or XOR parity across sampled offsets in a zone.

        Returns `(checked, mismatched, note)`.
        """
        z = self.zone_table.entries.get(zone_num)
        if z is None:
            raise BeyondRaidError(f"Zone {zone_num} not found")
        red = z.redundancy
        if not z.has_regions:
            return (0, 0, "empty")

        reg_bytes = self.region_data_bytes
        if red in (RedundancyType.SELF_MIRRORED, RedundancyType.MIRRORED, RedundancyType.MIRRORED3):
            copies = 3 if red == RedundancyType.MIRRORED3 else 2
            checked = 0
            mismatched = 0
            step = max(1, REGIONS_PER_DATA_ZONE // max(1, min(samples, REGIONS_PER_DATA_ZONE)))
            for ri in range(0, REGIONS_PER_DATA_ZONE, step):
                blocks = [
                    self._read_slot(z, ri + c * REGIONS_PER_DATA_ZONE, 0, CLUSTER_BYTES)
                    for c in range(copies)
                ]
                present = [b for b in blocks if b is not None]
                if len(present) < 2:
                    continue
                checked += 1
                if any(b != present[0] for b in present[1:]):
                    mismatched += 1
            return (checked, mismatched, f"{red.name} mirror check")

        if red.is_drstripe:
            p = red.rdp_prime
            m = red.rdp_rows
            pad = red.rdp_zero_pad_cols
            data_cols = red.data_width
            regs_per_col = red.regs_per_col
            bs = z.stripe_block_size
            total_ss = (regs_per_col * reg_bytes) // (m * bs)
            step = max(1, total_ss // max(1, samples))
            checked = 0
            mismatched = 0
            for ss_idx in range(0, total_ss, step):
                if checked >= samples:
                    break
                base_row = ss_idx * m
                grid_int: list[list[int]] = [[0] * p for _ in range(m)]
                q_int: list[int] = [0] * m
                complete = True
                for r in range(m):
                    row_off = (base_row + r) * bs
                    ric = row_off // reg_bytes
                    in_reg = row_off % reg_bytes
                    for k in range(data_cols):
                        blk = self._read_slot(z, k * regs_per_col + ric, in_reg, CLUSTER_BYTES)
                        if blk is None:
                            complete = False
                            break
                        grid_int[r][pad + k] = int.from_bytes(blk, "little")
                    if not complete:
                        break
                    p_blk = self._read_slot(z, data_cols * regs_per_col + ric, in_reg, CLUSTER_BYTES)
                    q_blk = self._read_slot(z, (data_cols + 1) * regs_per_col + ric, in_reg, CLUSTER_BYTES)
                    if p_blk is None or q_blk is None:
                        complete = False
                        break
                    grid_int[r][m] = int.from_bytes(p_blk, "little")
                    q_int[r] = int.from_bytes(q_blk, "little")
                if not complete:
                    continue
                checked += 1
                bad = False
                for r in range(m):
                    acc = 0
                    for c in range(p):
                        acc ^= grid_int[r][c]
                    if acc != 0:
                        bad = True
                        break
                if not bad:
                    for d in range(m):
                        acc = q_int[d]
                        for r in range(m):
                            acc ^= grid_int[r][(r + d) % p]
                        if acc != 0:
                            bad = True
                            break
                if bad:
                    mismatched += 1
            return (checked, mismatched, f"{red.name} P+Q RDP check")

        if red.is_hstripe or red.is_pqstripe:
            data_cols = red.data_width
            regs_per_col = red.regs_per_col
            bs = z.stripe_block_size
            checked = 0
            mismatched = 0
            per_reg = max(1, samples // max(1, regs_per_col))
            stride_in_reg = max(bs, (reg_bytes // per_reg) // bs * bs)
            for ric in range(regs_per_col):
                for off in range(0, reg_bytes, stride_in_reg):
                    if checked >= samples:
                        break
                    cols = [
                        self._read_slot(z, c * regs_per_col + ric, off, CLUSTER_BYTES)
                        for c in range(data_cols + 1)
                    ]
                    present_cols = [c for c in cols if c is not None]
                    if len(present_cols) != data_cols + 1:
                        continue
                    checked += 1
                    acc = present_cols[0]
                    for nxt in present_cols[1:]:
                        acc = _xor_bytes(acc, nxt)
                    if any(acc):
                        mismatched += 1
            return (checked, mismatched, f"{red.name} horizontal XOR check")

        if red.is_mstripe or red.is_m3stripe:
            copies = 3 if red.is_m3stripe else 2
            checked = 0
            mismatched = 0
            for slot in range(0, REGIONS_PER_DATA_ZONE):
                blocks = [
                    self._read_slot(z, slot + c * REGIONS_PER_DATA_ZONE, 0, CLUSTER_BYTES)
                    for c in range(copies)
                ]
                present = [b for b in blocks if b is not None]
                if len(present) < 2:
                    continue
                checked += 1
                if any(b != present[0] for b in present[1:]):
                    mismatched += 1
            return (checked, mismatched, f"{red.name} mirrored-stripe check")

        return (0, 0, f"{red.name} (no parity)")
