"""Read-only BeyondRAID disk pack loader, zone mapper, and degraded parity engine."""

from __future__ import annotations

import struct
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Iterable

from .crc import crc32_ieee, crc32_zero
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
    ZoneTable,
    ZoneTableEntry,
    ZoneTableHeader,
)


class BeyondRaidError(RuntimeError):
    """Raised when BeyondRAID metadata is missing, corrupt, or unrecoverable."""


def _xor_bytes(a: bytes, b: bytes) -> bytes:
    """Fast stdlib XOR of two equal-length byte strings using big-integer XOR."""
    n = len(a)
    return (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(n, "little")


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
        if self.is_raw_device:
            # 4Kn-safe sector-aligned raw read for Windows \\.\PhysicalDriveN / Linux /dev/sd*
            aligned_off = phys_off & ~4095
            inner = phys_off - aligned_off
            aligned_len = (inner + length + 4095) & ~4095
            max_avail = self.size_bytes - aligned_off
            read_len = min(aligned_len, max_avail)
            self.fh.seek(aligned_off)
            raw = self.fh.read(read_len)
            data = raw[inner : inner + length]
        else:
            self.fh.seek(phys_off)
            data = self.fh.read(length)
        if len(data) != length:
            raise BeyondRaidError(
                f"Short read on LD #{self.ld} ({self.path.name}): got {len(data)}/{length} B"
            )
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
    ) -> None:
        self.dropped_lds: frozenset[int] = frozenset(drop_lds)
        self.disks: dict[int, DiskHandle] = {}
        self.cache_disks: dict[int, DiskHandle] = {}
        self.warnings: list[str] = []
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

        # LRU cache of reconstructed DRStripe RDP super-stripes (zone_num, ss_idx) -> solved data blocks
        self._rdp_cache_limit = 16
        self._rdp_cache: OrderedDict[tuple[int, int], list[list[bytes]]] = OrderedDict()

        try:
            self._open_disks([Path(p) for p in disk_paths])
            self.zone_table = self._load_zone_table()
            self._load_z0it()
            self._load_clt()
            self._load_alignment_tables()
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
        self._cat_cache.clear()
        self._rdp_cache.clear()

    # ------------------------------------------------------------------
    # Discovery & metadata bootstrap
    # ------------------------------------------------------------------

    def _open_disks(self, paths: list[Path]) -> None:
        if not paths:
            raise BeyondRaidError("No disk images provided")

        for p in paths:
            p_str = str(p)
            is_win_raw = p_str.startswith("\\\\.\\") or p_str.startswith("//./")
            is_raw_dev = is_win_raw or p_str.startswith("/dev/")
            fh = open(p_str, "rb", buffering=0) if is_raw_dev else p.open("rb")
            try:
                if is_win_raw:
                    from .live_disks import _win_disk_length

                    size_bytes = _win_disk_length(p_str)
                else:
                    fh.seek(0, 2)
                    size_bytes = fh.tell()
                dis, dis_lba = DisHeader.parse_from_stream(fh)
            except Exception as exc:
                fh.close()
                raise BeyondRaidError(f"Failed to parse DIS (LBA 0/8) on {p}: {exc}") from exc

            if dis_lba != 0 and not dis.is_cache_ssd:
                self.warnings.append(
                    f"LD #{dis.ld} ({p.name}): loaded backup DIS from LBA {dis_lba} (LBA 0 was non-DIS)"
                )

            if dis.ld in self.dropped_lds:
                fh.close()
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
                fh.close()
                raise BeyondRaidError(
                    f"Disk {p.name} belongs to a different disk pack "
                    f"(Pack UUID {dis.pack_uuid.hex()}, Unit ID 0x{dis.pack_id:08x}, "
                    f"LD #{dis.ld}, name {dis.model!r}); expected Pack UUID {self.pack_uuid.hex()}. "
                    f"Tip: run 'python -m beyondraid.recovery scan <disks...>' to group disks by pack."
                )

            if dis.ld in self.disks:
                fh.close()
                raise BeyondRaidError(f"Duplicate Logical Disk LD #{dis.ld} ({p})")

            rmmd, src = self._read_rmmd(fh, size_bytes, dis, p, is_raw_device=is_raw_dev)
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

        if not self.disks:
            raise BeyondRaidError("No usable disks remain after applying drop_lds filter")

    @staticmethod
    def _read_rmmd(
        fh: BinaryIO,
        size_bytes: int,
        dis: DisHeader,
        path: Path,
        *,
        is_raw_device: bool = False,
    ) -> tuple[RmmdHeader, str]:
        candidates: list[tuple[str, int]] = []
        if dis.primary_rmmd_lba:
            candidates.append(("primary", dis.primary_rmmd_lba))
        if dis.backup_rmmd_lba and dis.backup_rmmd_lba != dis.primary_rmmd_lba:
            candidates.append(("backup", dis.backup_rmmd_lba))
        if not candidates:
            candidates.append(("primary", 1152))

        last_err: Exception | None = None
        fallback: tuple[RmmdHeader, str] | None = None
        for label, lba in candidates:
            off = lba * SECTOR_BYTES
            if off + SECTOR_BYTES > size_bytes:
                continue
            if is_raw_device:
                aligned_off = off & ~4095
                inner = off - aligned_off
                fh.seek(aligned_off)
                chunk = fh.read(min(8192, size_bytes - aligned_off))
                sec = chunk[inner : inner + SECTOR_BYTES]
            else:
                fh.seek(off)
                sec = fh.read(SECTOR_BYTES)
            try:
                hdr = RmmdHeader.parse(sec)
                if hdr.crc_ok:
                    return hdr, label
                if fallback is None:
                    fallback = (hdr, label)
            except Exception as exc:
                last_err = exc

        if fallback is not None:
            return fallback
        raise BeyondRaidError(f"Failed to read RMMD on {path}: {last_err}")

    def _load_zone_table(self) -> ZoneTable:
        """Scan ZoneManager replicas across present disks and pick the newest valid ZIS."""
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

        def _scan(locs: list[tuple[int, int]], warn_on_bad: bool) -> ZoneTable | None:
            best_zt: ZoneTable | None = None
            for ld, rn in locs:
                disk = self.disks.get(ld)
                if disk is None:
                    continue
                try:
                    hdr_bytes = disk.read_region(rn, 0, 512)
                    hdr = ZoneTableHeader.parse(hdr_bytes)
                    if not hdr.crc_ok:
                        if warn_on_bad:
                            self.warnings.append(f"ZM replica LD #{ld} RN {rn}: ZIS CRC mismatch")
                        continue
                    table_bytes_len = hdr.num_zones * ZONE_ENTRY_SIZE
                    raw_table = disk.read_region(rn, hdr.table_offset, table_bytes_len)
                    entries: dict[int, ZoneTableEntry] = {}
                    for i in range(hdr.num_zones):
                        ent = ZoneTableEntry.parse(raw_table, i * ZONE_ENTRY_SIZE)
                        entries[ent.zone_num] = ent
                    zt = ZoneTable(header=hdr, entries=entries, source_ld=ld, source_region=rn)
                    if best_zt is None or hdr.sequence > best_zt.header.sequence:
                        best_zt = zt
                except Exception as exc:
                    if warn_on_bad:
                        self.warnings.append(f"Skipping ZM replica LD #{ld} RN {rn}: {exc}")
            return best_zt

        best = _scan(primary_locs, warn_on_bad=True)
        if best is None:
            best = _scan(fallback_locs, warn_on_bad=False)
        if best is None:
            raise BeyondRaidError("Could not load a valid ZoneTable from any present disk")
        return best

    def _load_z0it(self) -> None:
        raw = self.read_zone(0, 0, 4096)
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

        hdr = self.read_zone(0, clt_entry.offset, SECTOR_BYTES)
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
            raw_zones = self.read_zone(0, table_off, num_cat_zones * 4)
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
        return disk.read_region(rn, in_reg_off, length)

    def _read_mirrored_chunk(
        self, z: ZoneTableEntry, zoff: int, length: int, copies: int
    ) -> bytes:
        """Read a contiguous span within a single region of a 1/2/3-way mirrored zone."""
        reg_bytes = self.region_data_bytes
        ri = zoff // reg_bytes
        ir = zoff % reg_bytes
        for copy_idx in range(copies):
            data = self._read_slot(z, ri + copy_idx * REGIONS_PER_DATA_ZONE, ir, length)
            if data is not None:
                return data
        lds = [z.logical_disks[ri + c * REGIONS_PER_DATA_ZONE] for c in range(copies)]
        raise BeyondRaidError(
            f"Zone {z.zone_num} ({z.redundancy.name}) region {ri} unrecoverable: "
            f"all mirror disks missing (LDs {lds})"
        )

    def _recover_drstripe_superstripe(
        self, z: ZoneTableEntry, ss_idx: int
    ) -> list[list[bytes]]:
        """Reconstruct all data blocks in a DRStripe super-stripe via RDP (Row-Diagonal Parity).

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
        cache_key = (z.zone_num, ss_idx)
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
        reg_bytes = self.region_data_bytes

        base_row = ss_idx * m
        grid: list[list[int | None]] = [[None] * p for _ in range(m)]
        q_vals: list[int | None] = [None] * m

        for r in range(m):
            row_off = (base_row + r) * bs
            ric = row_off // reg_bytes
            in_reg = row_off % reg_bytes

            # Leading virtual zero-padded columns
            for c in range(pad):
                grid[r][c] = 0

            # Real data columns (0..data_cols-1) -> padded columns (pad..m-1)
            for k in range(data_cols):
                chunk = self._read_slot(z, k * regs_per_col + ric, in_reg, bs)
                if chunk is not None:
                    grid[r][pad + k] = int.from_bytes(chunk, "little")

            # Horizontal parity P (real column data_cols) -> padded column m
            p_chunk = self._read_slot(z, data_cols * regs_per_col + ric, in_reg, bs)
            if p_chunk is not None:
                grid[r][m] = int.from_bytes(p_chunk, "little")

            # Diagonal parity Q (real column data_cols + 1) -> diagonal index d = r
            q_chunk = self._read_slot(z, (data_cols + 1) * regs_per_col + ric, in_reg, bs)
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
                row_bytes.append(val.to_bytes(bs, "little"))
            solved.append(row_bytes)

        self._rdp_cache[cache_key] = solved
        if len(self._rdp_cache) > self._rdp_cache_limit:
            self._rdp_cache.popitem(last=False)
        return solved

    def _read_striped_chunk(
        self, z: ZoneTableEntry, zoff: int, length: int
    ) -> bytes:
        """Read a contiguous span inside ONE stripe block of a striped zone.

        Handles HStripe3/4/5/7/9, MStripe4/6/8/12, M3Stripe6/9/12,
        DRStripe4/5/6/8/10 (normal + 1-disk P XOR + 2-disk RDP Q recovery),
        and PQStripe4/5/6/8/10 (normal + 1-disk P XOR).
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

        # Fast path: direct read from data column
        direct = self._read_slot(z, data_slot, in_reg, length)
        if direct is not None:
            return direct

        # Degraded path 1: MStripe (2 copies: data_slot and data_slot + 24)
        if red.is_mstripe:
            alt = self._read_slot(z, data_slot + REGIONS_PER_DATA_ZONE, in_reg, length)
            if alt is not None:
                return alt
            raise BeyondRaidError(
                f"Zone {z.zone_num} ({red.name}) slot {data_slot} unrecoverable: "
                f"both mirror copies missing"
            )

        # Degraded path 2: M3Stripe (3 copies: +0, +24, +48)
        if red.is_m3stripe:
            for copy_idx in (1, 2):
                alt = self._read_slot(
                    z, data_slot + copy_idx * REGIONS_PER_DATA_ZONE, in_reg, length
                )
                if alt is not None:
                    return alt
            raise BeyondRaidError(
                f"Zone {z.zone_num} ({red.name}) slot {data_slot} unrecoverable: "
                f"all 3 mirror copies missing"
            )

        # Degraded path 3: HStripe / DRStripe / PQStripe single-disk horizontal XOR via P parity
        # Primary parity P is ALWAYS in column `data_cols` (slots 24 .. 24 + regs_per_col - 1).
        if red.is_hstripe or red.is_drstripe or red.is_pqstripe:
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
                solved = self._recover_drstripe_superstripe(z, ss_idx)
                return solved[row_in_ss][col][in_chunk : in_chunk + length]

            if red.is_pqstripe:
                raise BeyondRaidError(
                    f"Zone {z.zone_num} ({red.name}) has {len(missing_cols)} missing columns "
                    f"({missing_cols}); PQStripe 2-disk Galois Q parity reconstruction is not yet implemented"
                )
            raise BeyondRaidError(
                f"Zone {z.zone_num} ({red.name}) unrecoverable: "
                f"{len(missing_cols)} columns missing ({missing_cols}) on single-parity zone"
            )

        raise BeyondRaidError(
            f"Unsupported redundancy type {red.name} ({int(red)}) on Zone {z.zone_num}"
        )

    def read_zone(self, zone_num: int, byte_offset: int, length: int) -> bytes:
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

        red = z.redundancy
        out = bytearray()
        cur = byte_offset
        rem = length
        reg_bytes = self.region_data_bytes

        if red == RedundancyType.NONE:
            while rem > 0:
                take = min(rem, reg_bytes - (cur % reg_bytes))
                out.extend(self._read_mirrored_chunk(z, cur, take, copies=1))
                cur += take
                rem -= take
            return bytes(out)

        if red in (RedundancyType.SELF_MIRRORED, RedundancyType.MIRRORED):
            while rem > 0:
                take = min(rem, reg_bytes - (cur % reg_bytes))
                out.extend(self._read_mirrored_chunk(z, cur, take, copies=2))
                cur += take
                rem -= take
            return bytes(out)

        if red == RedundancyType.MIRRORED3:
            while rem > 0:
                take = min(rem, reg_bytes - (cur % reg_bytes))
                out.extend(self._read_mirrored_chunk(z, cur, take, copies=3))
                cur += take
                rem -= take
            return bytes(out)

        if red.is_hstripe or red.is_mstripe or red.is_m3stripe or red.is_drstripe or red.is_pqstripe:
            bs = z.stripe_block_size
            while rem > 0:
                # Stay within one stripe block (and therefore within one region too, since bs | reg_bytes)
                take = min(rem, bs - (cur % bs))
                out.extend(self._read_striped_chunk(z, cur, take))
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
        """Translate a 4 KiB LUN cluster index to its CatEntry (or None if unallocated)."""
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
        page_data = self._cat_cache.get(page_key)
        if page_data is None:
            page_off = page_idx * self._cat_page_sectors * SECTOR_BYTES
            page_len = min(
                self._cat_page_sectors * SECTOR_BYTES,
                self.zone_table.header.zone_bytes - page_off,
            )
            page_data = self.read_zone(cat_zone_num, page_off, page_len)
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
        hdr = self.read_zone(0, am.offset, 16)
        sig, ver = struct.unpack_from("<8sI", hdr, 0)
        if sig != b"AM-ODS\x00\x00" or ver != 2:
            return

        for lun_idx in sorted(self.luns):
            tbl_off = 0x200 + lun_idx * 2560
            if tbl_off + 2560 > am.size:
                break
            raw = self.read_zone(0, am.offset + tbl_off, 2560)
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
        out = bytearray()
        cur = byte_offset
        rem = length

        while rem > 0:
            first_cluster = cur // CLUSTER_BYTES
            in_first = cur % CLUSTER_BYTES
            entry = self.lookup_cat(first_cluster, lun_index=lun_index)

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
                nxt = self.lookup_cat(next_cluster, lun_index=lun_index)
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

        return bytes(out)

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
                    if any(c is None for c in cols):
                        continue
                    checked += 1
                    acc = cols[0]
                    assert acc is not None
                    for nxt in cols[1:]:
                        assert nxt is not None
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
