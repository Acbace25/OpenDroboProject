"""Command-line interface for Open-Drobo-Project BeyondRAID read-only recovery."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Support both `python -m beyondraid.recovery` and direct `python beyondraid/recovery/cli.py`
if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    __package__ = "beyondraid.recovery"

from .exfat import ExFatVolume
from .ext4 import Ext4Volume
from .hfsplus import HfsPlusVolume
from .journal import HibHdr, J1TagsTable, J2Journal, discover_hib_dir, verify_hib_region_crc
from .models import SECTOR_BYTES, DisHeader, RmmdHeader
from .ntfs import NtfsVolume, parse_partitions
from .pack import BeyondRaidError, BeyondRaidPack
from .win_mount import (
    get_webclient_file_size_limit_bytes,
    map_windows_drive,
    normalize_drive_letter,
    unmap_windows_drive,
)


def _layout_family_name(major: int) -> str:
    return {0: "DAS", 1: "iSCSI", 2: "NAS"}.get(major, f"Family-{major}")


def _cmd_scan(args: argparse.Namespace) -> int:
    """Scan any collection of raw disk images and group them by BeyondRAID Pack UUID."""
    groups: dict[tuple[int, bytes], list[tuple[Path, int, DisHeader, RmmdHeader | None]]] = {}
    unrecognized: list[tuple[Path, str]] = []

    for raw_p in args.disks:
        p = Path(raw_p)
        try:
            with p.open("rb") as fh:
                fh.seek(0, 2)
                sz = fh.tell()
                dis, _dis_lba = DisHeader.parse_from_stream(fh)
                rmmd = None
                for lba in (dis.primary_rmmd_lba, dis.backup_rmmd_lba, 1152):
                    if lba and lba * SECTOR_BYTES + SECTOR_BYTES <= sz:
                        fh.seek(lba * SECTOR_BYTES)
                        try:
                            rmmd = RmmdHeader.parse(fh.read(SECTOR_BYTES))
                            if rmmd.crc_ok:
                                break
                        except (OSError, ValueError):
                            pass
            groups.setdefault((dis.pack_id, dis.pack_uuid), []).append((p, sz, dis, rmmd))
        except Exception as exc:
            unrecognized.append((p, str(exc)))

    print(f"=== BEYONDRAID DISK SCAN ({len(groups)} pack(s) detected) ===")
    for idx, ((unit_id, pack_uuid), members) in enumerate(groups.items(), 1):
        names = sorted({m[2].model for m in members})
        layouts = sorted(
            {
                f"{m[2].global_meta_major}/{m[2].global_meta_minor} ({_layout_family_name(m[2].global_meta_major)})"
                for m in members
            }
        )
        active_masks = sorted({m[2].active_ld_mask for m in members})
        print(
            f"\nPack #{idx}: Pack UUID={pack_uuid.hex()} | Unit ID=0x{unit_id:08X} | "
            f"Name={'/'.join(names)!r} | Layout={','.join(layouts)} | "
            f"ActiveLDMask={','.join(hex(x) for x in active_masks)}"
        )
        for p, sz, dis, rmmd in sorted(members, key=lambda m: (m[2].ld, m[0].name)):
            role = "CACHE SSD" if dis.is_cache_ssd else "DATA HDD "
            stride = f"stride={rmmd.region_stride_sectors} (pad={rmmd.padding_sectors})" if rmmd else "RMMD=MISSING"
            crcs = (
                f"DIS_A={'OK' if dis.section_a_crc_ok else 'BAD'} "
                f"DIS_D={'OK' if dis.per_disk_crc_ok else 'BAD'} "
                f"RMMD={'OK' if (rmmd and rmmd.crc_ok) else 'BAD'}"
            )
            print(
                f"  LD #{dis.ld} [{role}] {p} ({_fmt_size(sz)}) | {stride} | {crcs} | {dis.expunge_status}"
            )

    if unrecognized:
        print("\n=== UNRECOGNIZED / NON-BEYONDRAID FILES ===")
        for p, err in unrecognized:
            print(f"  ! {p}: {err}")
    return 0


def _fmt_size(n: int) -> str:
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    val = float(n)
    for u in units:
        if val < 1024.0 or u == units[-1]:
            return f"{val:.2f} {u}" if u != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{n} B"


AnyVolume = Ext4Volume | NtfsVolume | HfsPlusVolume | ExFatVolume


def _try_open_fs(
    pack: BeyondRaidPack, start_byte: int, lun: int
) -> tuple[str, AnyVolume] | None:
    for kind, cls in (
        ("ext4", Ext4Volume),
        ("NTFS", NtfsVolume),
        ("HFS+", HfsPlusVolume),
        ("exFAT", ExFatVolume),
    ):
        try:
            vol = cls(pack, start_byte, lun_index=lun)
            label = getattr(vol, "fs_type", kind)
            return (label, vol)
        except BeyondRaidError:
            pass
    return None


def _open_volume(
    pack: BeyondRaidPack, lun: int, part_index: int | None
) -> AnyVolume:
    parts = parse_partitions(pack, lun_index=lun)
    if not parts:
        raise BeyondRaidError(f"No GPT/MBR partitions found on LUN {lun}")

    if part_index is not None:
        if part_index < 0 or part_index >= len(parts):
            raise BeyondRaidError(
                f"Partition index {part_index} out of range (found {len(parts)} partition(s))"
            )
        opened = _try_open_fs(pack, parts[part_index].start_byte, lun)
        if opened is None:
            raise BeyondRaidError(
                f"Partition {part_index} ({parts[part_index].name or parts[part_index].type_desc}) "
                f"is not a recognized ext4, NTFS, HFS+/HFSX, or exFAT volume (use `dump-lun` for APFS)"
            )
        return opened[1]

    # Auto-select first partition with a recognized filesystem (automatically skips Windows MSR Part 0!)
    for p in parts:
        opened = _try_open_fs(pack, p.start_byte, lun)
        if opened is not None:
            return opened[1]
    raise BeyondRaidError(
        f"Found {len(parts)} partition(s) on LUN {lun}, but none contained a recognized ext4, NTFS, HFS+/HFSX, or exFAT filesystem"
    )


def _parse_ddrescue_maps(specs: list[str]) -> dict[int, Path]:
    maps: dict[int, Path] = {}
    for spec in specs:
        if "=" not in spec:
            raise BeyondRaidError(
                f"Invalid --ddrescue-map value {spec!r} (expected format: LD=PATH, e.g. 0=disk0.mapfile)"
            )
        ld_str, path_str = spec.split("=", 1)
        try:
            ld = int(ld_str, 0)
        except ValueError as exc:
            raise BeyondRaidError(f"Invalid Logical Disk ID in --ddrescue-map {spec!r}") from exc
        if ld in maps:
            raise BeyondRaidError(f"Duplicate --ddrescue-map specified for Logical Disk LD #{ld}")
        maps[ld] = Path(path_str)
    return maps


def _parse_j2_disk_maps(specs: list[str]) -> dict[int, int]:
    mapping: dict[int, int] = {}
    used_lds: set[int] = set()
    for spec in specs:
        if "=" not in spec:
            raise BeyondRaidError(
                f"Invalid --j2-disk-map value {spec!r} (expected format: J2_DISK=LD, e.g. 0=1)"
            )
        j2_str, ld_str = spec.split("=", 1)
        try:
            j2_disk = int(j2_str, 0)
            ld = int(ld_str, 0)
        except ValueError as exc:
            raise BeyondRaidError(f"Invalid integer in --j2-disk-map {spec!r}") from exc
        if j2_disk in mapping:
            raise BeyondRaidError(f"Duplicate --j2-disk-map specified for J2 disk #{j2_disk}")
        if ld in used_lds:
            raise BeyondRaidError(f"Duplicate --j2-disk-map target Logical Disk LD #{ld}")
        mapping[j2_disk] = ld
        used_lds.add(ld)
    return mapping


def _open_pack(disks: list[str] | list[Path], args: argparse.Namespace) -> BeyondRaidPack:
    j2_disk_map = _parse_j2_disk_maps(getattr(args, "j2_disk_map", []))
    return BeyondRaidPack(
        disks,
        drop_lds=args.drop_ld,
        force_zis_seq=getattr(args, "force_zis_seq", None),
        backup_zonetable=bool(getattr(args, "backup_zonetable", False)),
        rmmd_source=getattr(args, "rmmd_source", "auto"),
        tolerate_read_errors=bool(getattr(args, "tolerate_read_errors", False)),
        bad_sector_maps=_parse_ddrescue_maps(getattr(args, "ddrescue_map", [])),
        hib_dir=getattr(args, "hib_dir", None),
        j1_tags=getattr(args, "j1_tags", None),
        j1_data=getattr(args, "j1_data", None),
        j2_journal=getattr(args, "j2", None),
        j2_disk_map=j2_disk_map or None,
    )


def _report_pack_warnings(pack: BeyondRaidPack) -> None:
    for w in pack.warnings:
        print(f"WARNING: {w}", file=sys.stderr)


def _report_volume_warnings(vol: AnyVolume | None) -> None:
    if vol is None:
        return
    for w in getattr(vol, "warnings", ()):
        print(f"WARNING: {w}", file=sys.stderr)


def _report_read_errors(pack: BeyondRaidPack) -> None:
    if pack.disk_read_errors == 0 and pack.unrecoverable_sectors == 0:
        return
    loc_part = (
        f" across {len(pack.bad_sector_locations)} confirmed bad sector(s)"
        if pack.bad_sector_locations
        else ""
    )
    print(
        f"WARNING: Encountered {pack.disk_read_errors} physical disk read error(s){loc_part} "
        f"(unrecoverable zero-filled sectors: {pack.unrecoverable_sectors}).",
        file=sys.stderr,
    )


def _cmd_inspect(args: argparse.Namespace) -> int:
    with _open_pack(args.disks, args) as pack:
        first_dis = next(iter(pack.disks.values())).dis
        layout_str = (
            f"{first_dis.global_meta_major}/{first_dis.global_meta_minor} "
            f"({_layout_family_name(first_dis.global_meta_major)})"
        )
        print("=== BEYONDRAID PACK SUMMARY ===")
        print(f"  Model          : {pack.model}")
        print(f"  Pack Layout    : {layout_str} (DIS v{first_dis.dis_version})")
        print(f"  Pack ID        : 0x{pack.pack_id:08X}")
        print(f"  Pack UUID      : {pack.pack_uuid.hex()}")
        print(f"  Region Geometry: {pack.sectors_per_region} data sectors ({_fmt_size(pack.region_data_bytes)})")
        print(
            f"  ZoneTable      : seq={pack.zone_table.header.sequence}, "
            f"zones={pack.zone_table.header.num_zones}, "
            f"source=LD #{pack.zone_table.source_ld} RN {pack.zone_table.source_region}, "
            f"ZIS CRC={'OK' if pack.zone_table.header.crc_ok else 'BAD'}"
        )
        print(
            f"  Zone 0 Metadata: Z0IT CRC={'OK' if pack.z0it_crc_ok else 'BAD'} "
            f"({len(pack.z0it_entries)} entries), "
            f"CATLooku CRC={'OK' if pack.clt_crc_ok else 'BAD'}"
        )

        print("\n=== DISKS ===")
        for ld in sorted(pack.disks):
            d = pack.disks[ld]
            role = "CACHE SSD" if d.dis.is_cache_ssd else "DATA HDD"
            crcs = (
                f"DIS_A={'OK' if d.dis.section_a_crc_ok else 'BAD'} "
                f"DIS_D={'OK' if d.dis.per_disk_crc_ok else 'BAD'} "
                f"RMMD({d.rmmd_source}:seq={d.rmmd.sequence})={'OK' if d.rmmd.crc_ok else 'BAD'}"
            )
            bad_note = f" | bad_ranges={len(d.bad_sectors)}" if d.bad_sectors else ""
            print(
                f"  LD #{ld} [{role:9s}] {d.path.name} ({_fmt_size(d.size_bytes)}) | "
                f"stride={d.rmmd.region_stride_sectors} (pad={d.rmmd.padding_sectors}) | "
                f"{crcs}{bad_note} | {d.dis.expunge_status}"
            )

        if pack.zis_replicas:
            print("\n=== ZONEMANAGER REPLICAS (ZIS) ===")
            for rep in pack.zis_replicas:
                active = (
                    " [ACTIVE]"
                    if (
                        rep.ld == pack.zone_table.source_ld
                        and rep.region == pack.zone_table.source_region
                        and rep.sequence == pack.zone_table.header.sequence
                    )
                    else ""
                )
                loc_tag = "fallback" if rep.is_fallback_location else "primary "
                seq_str = str(rep.sequence) if rep.sequence is not None else "-"
                detail = f" ({rep.detail})" if rep.detail else ""
                print(
                    f"  LD #{rep.ld} RN {rep.region:<6d} [{loc_tag}] seq={seq_str:<6s} "
                    f"zones={rep.num_zones:<4d} CRC={'OK ' if rep.crc_ok else 'BAD'} "
                    f"status={rep.status}{active}{detail}"
                )

        print("\n=== ZONE 0 INFO TABLE (Z0IT) ===")
        for tag, ent in sorted(pack.z0it_entries.items(), key=lambda kv: kv[1].offset):
            print(
                f"  {tag:12s}  off=0x{ent.offset:08X}  size=0x{ent.size:08X}  ver={ent.version}"
            )

        print("\n=== CONFIGURED LUNS ===")
        for lun_idx, lun in sorted(pack.luns.items()):
            print(
                f"  LUN #{lun_idx} (ID {lun.lun_id}): {_fmt_size(lun.size_bytes)} "
                f"({lun.total_sectors:,} sectors), {lun.num_cat_zones} CAT zones"
            )
            am_recs = pack.alignment_tables.get(lun_idx)
            if am_recs:
                am_desc = ", ".join(f"LBA {r.start_lba:,}+->{r.adjustment_sectors:+d}s" for r in am_recs)
                print(f"    Alignment (TI0Z-MA): {am_desc}")
            try:
                parts = parse_partitions(pack, lun_index=lun_idx)
                for p in parts:
                    extra = ""
                    opened = _try_open_fs(pack, p.start_byte, lun_idx)
                    if opened is not None:
                        kind, vol = opened
                        extra = (
                            f" | {kind} label={vol.volume_label!r} "
                            f"id={getattr(vol, 'volume_uuid', None) or '-'} bs={vol.block_size}"
                        )
                        _report_volume_warnings(vol)
                    print(
                        f"    Part {p.index} [{p.scheme}]: LBA {p.first_lba}..{p.last_lba} "
                        f"({_fmt_size(p.size_bytes)}) name={p.name!r}{extra}"
                    )
            except BeyondRaidError as exc:
                print(f"    Partitions: {exc}")

        if pack.j2_overlay is not None or pack.j1_overlay is not None:
            print("\n=== JOURNAL OVERLAYS (READ-ONLY) ===")
            if pack.j2_overlay is not None:
                j2 = pack.j2_overlay.journal
                binds = ", ".join(
                    f"LD #{ld}->J2[{j2_d}]" for ld, j2_d in sorted(pack.j2_disk_bindings.items())
                ) or "none"
                rep_note = f", repaired_sets={j2.repaired_set_count}" if j2.repaired_set_count else ""
                print(
                    f"  J2 (physical)  : magic=0x{j2.magic:08X}, sets={len(j2.atomic_sets)}{rep_note}, "
                    f"tx_applied={pack.j2_overlay.applied_transactions}, "
                    f"err_inj_skipped={pack.j2_overlay.skipped_error_injected}, bindings=[{binds}]"
                )
            if pack.j1_overlay is not None:
                tbl = pack.j1_overlay.tags_table
                print(
                    f"  J1 (host-LUN)  : magic=0x{tbl.magic:08X}, "
                    f"tags_applied={len(pack.j1_overlay.applied_tags)} "
                    f"(writes={pack.j1_overlay.applied_write_tags}, unmaps={pack.j1_overlay.applied_unmap_tags})"
                )

        if pack.warnings:
            print("\n=== WARNINGS ===")
            for w in pack.warnings:
                print(f"  ! {w}")
        _report_read_errors(pack)
    return 0


def _cmd_zones(args: argparse.Namespace) -> int:
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        present = set(pack.disks.keys())
        print(f"{'Zone':>5s}  {'Redundancy':<13s}  {'Flags':>10s}  {'BlockSz':>7s}  {'Disks':<16s}  {'State'}")
        print("-" * 72)
        for znum, z in sorted(pack.zone_table.entries.items()):
            if not args.all and not z.has_regions:
                continue
            used = sorted(z.used_disks)
            missing = sorted(set(used) - present)
            if not z.has_regions:
                state = "UNALLOCATED"
            elif not missing:
                state = "HEALTHY"
            else:
                state = f"DEGRADED (missing LD {missing})"
            print(
                f"{znum:5d}  {z.redundancy.name:<13s}  0x{z.flags:08X}  "
                f"{z.stripe_block_size:7d}  {str(used):<16s}  {state}"
            )
        _report_read_errors(pack)
    return 0


def _cmd_eventlog(args: argparse.Namespace) -> int:
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        lines = pack.read_event_log(limit=args.limit)
        for line in lines:
            print(line)
        print(f"\n({len(lines)} EventLog records shown)")
        _report_read_errors(pack)
    return 0


def _cmd_ls(args: argparse.Namespace) -> int:
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        vol = _open_volume(pack, args.lun, args.partition)
        try:
            if args.recursive:
                for path, ino in vol.walk(args.path):
                    kind = "DIR " if ino.is_dir else ("LINK" if ino.is_symlink else "FILE")
                    print(f"  [{kind}] {ino.size:14,d}  {path}")
            else:
                ino = vol.resolve_path(args.path)
                if ino.is_dir:
                    for ent in sorted(vol.read_dir(ino.ino), key=lambda e: e.name):
                        c = vol.read_inode(ent.ino)
                        kind = "DIR " if c.is_dir else ("LINK" if c.is_symlink else "FILE")
                        print(f"  [{kind}] {c.size:14,d}  {ent.name}")
                else:
                    print(f"  [FILE] {ino.size:14,d}  {args.path}")
        finally:
            _report_volume_warnings(vol)
            _report_read_errors(pack)
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    dest = Path(args.output)
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        vol = _open_volume(pack, args.lun, args.partition)

        def _prog(path: str, done: int, total: int) -> None:
            if total >= 16 * 1024 * 1024 and (done == total or done % (64 * 1024 * 1024) == 0):
                pct = (100.0 * done / total) if total else 100.0
                print(f"  ... {path}: {_fmt_size(done)} / {_fmt_size(total)} ({pct:.1f}%)", flush=True)

        try:
            files, total_bytes = vol.extract_path(args.remote_path, dest, progress_cb=_prog)
            print(f"Extracted {files} file(s), {total_bytes:,} bytes ({_fmt_size(total_bytes)}) -> {dest}")
        finally:
            _report_volume_warnings(vol)
            _report_read_errors(pack)
    return 0


def _cmd_hash(args: argparse.Namespace) -> int:
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        vol = _open_volume(pack, args.lun, args.partition)
        try:
            target = vol.resolve_path(args.remote_path)
            if target.is_file:
                digest = vol.sha256_file(target)
                print(f"{digest}  {target.size:14,d}  {args.remote_path}")
            elif target.is_dir:
                for path, ino in vol.walk(args.remote_path):
                    if ino.is_file:
                        digest = vol.sha256_file(ino)
                        print(f"{digest}  {ino.size:14,d}  {path}")
            else:
                raise BeyondRaidError(f"Unsupported inode type at {args.remote_path!r}")
        finally:
            _report_volume_warnings(vol)
            _report_read_errors(pack)
    return 0


def _check_output_not_input_alias(
    out_path: Path, args: argparse.Namespace, pack: BeyondRaidPack
) -> None:
    """Refuse to overwrite any disk image, bad-sector map, or journal/hibernation input file."""
    protected: list[Path] = [Path(p) for p in getattr(args, "disks", ())]
    for d in pack.disks.values():
        protected.append(d.path)
    for d in pack.cache_disks.values():
        protected.append(d.path)
    for attr in ("j2", "j1_tags", "j1_data"):
        val = getattr(args, attr, None)
        if val:
            protected.append(Path(val))
    if pack.hib_discovery is not None:
        for hp in (
            pack.hib_discovery.hib_hdr_path,
            pack.hib_discovery.j1_tags_path,
            pack.hib_discovery.j1_data_path,
            pack.hib_discovery.j2_path,
        ):
            if hp is not None:
                protected.append(hp)
    raw_maps = getattr(args, "ddrescue_map", None) or []
    if raw_maps:
        protected.extend(_parse_ddrescue_maps(raw_maps).values())

    out_resolved = out_path.resolve()
    out_exists = out_path.exists()
    for inp in protected:
        try:
            if out_exists and inp.exists() and os.path.samefile(out_path, inp):
                raise BeyondRaidError(
                    f"Refusing to overwrite input file with --output: {out_path} aliases {inp}"
                )
        except OSError:
            pass
        try:
            if out_resolved == inp.resolve():
                raise BeyondRaidError(
                    f"Refusing to overwrite input file with --output: {out_path} aliases {inp}"
                )
        except OSError:
            pass


def _cmd_dump_lun(args: argparse.Namespace) -> int:
    out_path = Path(args.output)
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        _check_output_not_input_alias(out_path, args, pack)
        lun = pack.luns.get(args.lun)
        if lun is None:
            raise BeyondRaidError(f"LUN {args.lun} not found")
        length = args.length
        if length is None:
            raise BeyondRaidError(
                "Please specify --length BYTES (Drobo LUNs are thin-provisioned up to 64 TiB)"
            )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        chunk_sz = 1024 * 1024
        rem = length
        cur = args.offset
        with out_path.open("wb") as f:
            while rem > 0:
                take = min(rem, chunk_sz)
                f.write(pack.read_lun(cur, take, lun_index=args.lun))
                cur += take
                rem -= take
        print(f"Dumped {length:,} bytes from LUN #{args.lun} offset 0x{args.offset:x} -> {out_path}")
        _report_read_errors(pack)
    return 0


def _cmd_verify_parity(args: argparse.Namespace) -> int:
    with _open_pack(args.disks, args) as pack:
        _report_pack_warnings(pack)
        zones = (
            [args.zone]
            if args.zone is not None
            else [znum for znum, z in sorted(pack.zone_table.entries.items()) if z.has_regions]
        )
        total_chk = 0
        total_bad = 0
        inconclusive = 0
        zones_with_read_errs = 0
        for znum in zones:
            errs_before = pack.disk_read_errors
            chk, bad, note = pack.verify_zone_parity(znum, samples=args.samples)
            zone_read_errs = pack.disk_read_errors - errs_before
            total_chk += chk
            total_bad += bad
            if chk == 0 and note != "empty" and "(no parity)" not in note:
                status = "INCONCLUSIVE"
                inconclusive += 1
            elif bad > 0:
                status = "FAIL"
            elif zone_read_errs > 0:
                status = "READ-ERR"
                zones_with_read_errs += 1
            else:
                status = "PASS"
            err_note = f", {zone_read_errs} read error(s)" if zone_read_errs else ""
            print(f"  Zone {znum:4d}: [{status}] {chk - bad}/{chk} samples OK  ({note}{err_note})")
        extra_notes: list[str] = []
        if inconclusive:
            extra_notes.append(f"{inconclusive} inconclusive zone(s)")
        if zones_with_read_errs:
            extra_notes.append(f"{zones_with_read_errs} zone(s) with disk read errors")
        extra_str = f", {', '.join(extra_notes)}" if extra_notes else ""
        print(
            f"\nSummary: {total_chk - total_bad}/{total_chk} parity samples passed "
            f"({total_bad} mismatches{extra_str})"
        )
        if total_bad > 0:
            print(
                "Note: BeyondRAID allocates zones lazily without zeroing unwritten regions, so\n"
                "      partially filled or unused metadata/CAT zones normally report mismatches\n"
                "      on unwritten regions. Full data zones should report 100% PASS."
            )
        _report_read_errors(pack)
        return 0 if (total_bad == 0 and inconclusive == 0 and zones_with_read_errs == 0) else 2


def _cmd_live_scan(args: argparse.Namespace) -> int:
    from .live_disks import format_live_scan_report, scan_live_beyondraid_disks

    report = scan_live_beyondraid_disks()
    print(format_live_scan_report(report))
    if report.packs:
        p0 = report.packs[0]
        quoted = " ".join(f'"{p}"' for p in p0.all_disk_paths)
        print("\nNext steps (strictly read-only):")
        print(f"  Browse in Desktop GUI : python -m beyondraid.recovery gui {quoted}")
        print(f"  Mount Virtual Drive   : python -m beyondraid.recovery mount --live-disks")
        print("  Clone Safely First    : python tools/dump_drobo_disks.py --auto --dest <OUTPUT_DIR>")
    return 0


def _cmd_mount(args: argparse.Namespace) -> int:
    import platform
    import time

    from .live_disks import format_live_scan_report, scan_live_beyondraid_disks
    from .macos_mount import mount_macos_webdav, unmount_macos_webdav
    from .nbd import ReadOnlyNbdServer
    from .webdav_mount import ReadOnlyWebDavServer

    disk_paths: list[str] = list(args.disks)
    if getattr(args, "folder", ""):
        folder = Path(args.folder)
        if not folder.is_dir():
            raise BeyondRaidError(f"Folder not found: {folder}")
        exts = {".img", ".dd", ".raw", ".bin"}
        found_imgs = [str(p) for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() in exts]
        if not found_imgs:
            raise BeyondRaidError(f"No .img / .dd / .raw / .bin files found inside: {folder}")
        print(f"Discovered {len(found_imgs)} disk image(s) inside {folder}")
        disk_paths.extend(found_imgs)

    if args.live_disks:
        report = scan_live_beyondraid_disks()
        print(format_live_scan_report(report))
        if not report.packs:
            raise BeyondRaidError(
                "No live BeyondRAID physical drives were detected. "
                "Plug in your Drobo drives via USB/SATA caddy and run as Administrator (Windows) or sudo (Linux)."
            )
        pack_idx = max(0, int(args.pack_index) - 1)
        if pack_idx >= len(report.packs):
            raise BeyondRaidError(f"--pack-index {args.pack_index} out of range (detected {len(report.packs)} pack(s))")
        disk_paths = report.packs[pack_idx].all_disk_paths
        print(f"\nUsing live Pack #{args.pack_index}: {len(disk_paths)} drive(s) (STRICTLY READ-ONLY)")

    if not disk_paths:
        raise BeyondRaidError(
            "Provide disk image paths, --folder <DIR>, OR --live-disks to auto-detect plugged-in drives."
        )

    mode = args.mode
    with _open_pack(disk_paths, args) as pack:
        _report_pack_warnings(pack)
        parts = parse_partitions(pack, lun_index=args.lun)
        vol: AnyVolume | None = None
        fs_kind = ""
        part_slice: tuple[int, int] | None = None
        if args.partition is not None and 0 <= args.partition < len(parts):
            p = parts[args.partition]
            part_slice = (p.start_byte, p.size_bytes)
        try:
            vol = _open_volume(pack, args.lun, args.partition)
            fs_kind = getattr(vol, "fs_type", "NTFS" if isinstance(vol, NtfsVolume) else "ext4")
            _report_volume_warnings(vol)
        except BeyondRaidError:
            vol = None

        want_nbd = mode in ("auto", "nbd", "both")
        want_webdav = mode in ("auto", "webdav", "both") and vol is not None
        if mode == "webdav" and vol is None:
            raise BeyondRaidError(
                "WebDAV virtual drive requires a recognized ext4, NTFS, HFS+/HFSX, or exFAT volume. "
                "Use `--mode nbd` to expose APFS or raw LUNs as a read-only block device!"
            )

        nbd_srv: ReadOnlyNbdServer | None = None
        dav_srv: ReadOnlyWebDavServer | None = None
        mapped_drive = ""
        macos_mount_point = ""

        try:
            if want_nbd:
                sl_off = part_slice[0] if (args.partition_only and part_slice) else 0
                sl_sz = part_slice[1] if (args.partition_only and part_slice) else None
                nbd_srv = ReadOnlyNbdServer(
                    pack,
                    host=args.host,
                    port=args.nbd_port,
                    lun_index=args.lun,
                    export_name="drobo",
                    slice_offset=sl_off,
                    slice_size=sl_sz,
                    log_cb=lambda m: print(f"[NBD] {m}", flush=True),
                )
                nbd_srv.start()

            if want_webdav and vol is not None:
                label = vol.volume_label or f"{pack.model}-{fs_kind}"
                dav_srv = ReadOnlyWebDavServer(
                    vol,
                    host=args.host,
                    port=args.webdav_port,
                    volume_label=label,
                    log_cb=lambda m: print(f"[WebDAV] {m}", flush=True),
                )
                dav_srv.start()

            print("\n=================================================================")
            print("  OpenDrobo Stage 4A — STRICTLY READ-ONLY VIRTUAL DRIVE ACTIVE")
            print("=================================================================")
            print(f"  Pack   : {pack.model} (UUID={pack.pack_uuid.hex()}, LUN #{args.lun})")
            if vol is not None:
                print(f"  Volume : {fs_kind} (label={vol.volume_label!r}, bs={vol.block_size})")
            else:
                print("  Volume : Raw LUN (use NBD block mount below)")
            if args.drop_ld:
                print(f"  Degraded simulation: dropped LD(s) {args.drop_ld}")

            if dav_srv is not None:
                print(f"\n  [Option 1 — Zero-Driver Virtual Drive ({fs_kind} via WebDAV)]")
                print(f"    Browser / WebDAV URL : {dav_srv.url}")
                print(f"    Windows Explorer     : net use R: {dav_srv.url}")
                print(f"    macOS Finder         : mount_webdav -i -o rdonly {dav_srv.url.rstrip('/')} /Volumes/OpenDrobo")
                print(f"    Linux                : gio mount dav://{args.host}:{dav_srv.bound_port}/")

                if platform.system() == "Darwin" and getattr(args, "mount_point", "auto").lower() != "none":
                    req_mp = None if getattr(args, "mount_point", "auto").lower() in ("", "auto") else args.mount_point
                    ok_mac, mp_used, mac_msg = mount_macos_webdav(dav_srv.url, req_mp, open_finder=True)
                    if ok_mac:
                        macos_mount_point = mp_used
                        print(f"\n  [OK] {mac_msg}")
                    else:
                        print(
                            f"\n  [NOTE] macOS auto-mount failed ({mac_msg}).\n"
                            f"         In Finder press Cmd+K and connect to: {dav_srv.url}"
                        )

                if args.drive and platform.system() == "Windows":
                    drv = normalize_drive_letter(args.drive)
                    print(f"\n  Mapping Windows read-only drive {drv} -> {dav_srv.url} ...")
                    ok, err_msg = map_windows_drive(drv, dav_srv.url)
                    if ok:
                        mapped_drive = drv
                        print(f"  [OK] Mounted read-only drive {drv}\\ in Windows File Explorer!")
                        limit_b = get_webclient_file_size_limit_bytes()
                        if limit_b is not None and limit_b <= 100 * 1024 * 1024:
                            print(
                                f"  [TIP] Windows WebClient FileSizeLimitInBytes is currently {limit_b // (1024*1024)} MB.\n"
                                f"        For large files / videos (>50 MB, e.g. MP4 playback), open {dav_srv.url} in your browser\n"
                                "        (zero size limit!) or extract with OpenDrobo Desktop GUI (`gui`) / CLI (`extract`),\n"
                                "        OR raise WebClient limit to 4 GB (Admin): reg add HKLM\\SYSTEM\\CurrentControlSet\\Services\\WebClient\\Parameters /v FileSizeLimitInBytes /t REG_DWORD /d 0xffffffff /f"
                            )
                    else:
                        print(
                            f"  [NOTE] `net use {drv}` failed ({err_msg}).\n"
                            "         Ensure Windows 'WebClient' service is running (`sc start WebClient`),\n"
                            f"         or open {dav_srv.url} directly in your browser / use NBD below."
                        )

            if nbd_srv is not None:
                print(f"\n  [Option 2 — Raw Read-Only Block Device (NBD TCP {args.host}:{nbd_srv.bound_port})]")
                print("    Linux (ext4/NTFS/HFS+/HFSX/exFAT):")
                print("      sudo modprobe nbd max_part=16")
                print(f"      sudo nbd-client {args.host} {nbd_srv.bound_port} /dev/nbd0 -r -N drobo")
                print("      sudo mkdir -p /mnt/drobo && sudo mount -o ro,noload /dev/nbd0p1 /mnt/drobo  # or -o ro if noload is unsupported")
                print("    Windows (with Cloudbase WNBD driver):")
                print(f"      wnbd-client map OpenDrobo {args.host} --port {nbd_srv.bound_port} --read-only")

            print("\n  Press Ctrl+C to unmount and stop cleanly...")
            import urllib.request

            last_health_check = time.monotonic()
            while True:
                time.sleep(0.5)
                if dav_srv is not None and (time.monotonic() - last_health_check) >= 15.0:
                    last_health_check = time.monotonic()
                    try:
                        req = urllib.request.Request(dav_srv.url, method="OPTIONS")
                        with urllib.request.urlopen(req, timeout=2.0):
                            pass
                    except Exception as exc:
                        print(f"[WebDAV][WARN] Local health check failed ({exc}) — use {dav_srv.url} or restart mount.", flush=True)
                    if mapped_drive and platform.system() == "Windows" and not Path(f"{mapped_drive}\\").exists():
                        print(f"[WebDAV][WARN] Windows drive {mapped_drive}\\ went stale; attempting safe read-only remount...", flush=True)
                        ok_re, err_re = map_windows_drive(mapped_drive, dav_srv.url)
                        if ok_re:
                            print(f"[WebDAV][OK] Re-mounted read-only drive {mapped_drive}\\", flush=True)
                        else:
                            print(f"[WebDAV][WARN] Auto-remount failed ({err_re}); browse directly at {dav_srv.url}", flush=True)
        except KeyboardInterrupt:
            print("\nStopping OpenDrobo Read-Only Virtual Drive...")
        finally:
            if mapped_drive:
                unmap_windows_drive(mapped_drive)
            if macos_mount_point:
                unmount_macos_webdav(macos_mount_point)
                print(f"Unmounted Windows drive {mapped_drive}")
            if dav_srv is not None:
                dav_srv.stop()
            if nbd_srv is not None:
                nbd_srv.stop()
            _report_read_errors(pack)
    return 0


def _cmd_gui(args: argparse.Namespace) -> int:
    from .gui import launch_gui

    return launch_gui(args.disks, auto_scan_live=bool(getattr(args, "live_disks", False)))


def _cmd_inspect_journal(args: argparse.Namespace) -> int:
    """Inspect `/bd0/hibHdr`, `/bd0/J1TAGS`, and/or `/bd0/J2` hibernation & journal dumps."""
    hib_hdr_path: Path | None = Path(args.hib_hdr) if args.hib_hdr else None
    j1_tags_path: Path | None = Path(args.j1_tags) if args.j1_tags else None
    j1_data_path: Path | None = Path(args.j1_data) if args.j1_data else None
    j2_path: Path | None = Path(args.j2) if args.j2 else None

    if args.hib_dir:
        disc = discover_hib_dir(args.hib_dir)
        for w in disc.warnings:
            print(f"WARNING: {w}", file=sys.stderr)
        if hib_hdr_path is None:
            hib_hdr_path = disc.hib_hdr_path
        if j1_tags_path is None:
            j1_tags_path = disc.j1_tags_path
        if j1_data_path is None:
            j1_data_path = disc.j1_data_path
        if j2_path is None:
            j2_path = disc.j2_path

    if not (hib_hdr_path or j1_tags_path or j2_path):
        raise BeyondRaidError("Provide --hib-dir or at least one of --hib-hdr, --j1-tags, or --j2")

    if hib_hdr_path is not None:
        hib: HibHdr | None
        try:
            hib = HibHdr.from_file(hib_hdr_path)
        except (OSError, ValueError) as exc:
            if args.hib_dir and not args.hib_hdr:
                print(f"WARNING: Skipping unreadable hibHdr ({hib_hdr_path}): {exc}", file=sys.stderr)
                hib = None
            else:
                raise
        if hib is not None:
            print(f"=== HIBERNATION HEADER ({hib_hdr_path.name}) ===")
            print(
                f"  Version={hib.version}  Flags={hib.flags} ({'VALID' if hib.is_valid else 'CLEARED/INVALID'})  "
                f"Regions={hib.num_regions}"
            )
            explicit_files = {
                "J1": j1_data_path,
                "J1TAGS": j1_tags_path,
                "J2": j2_path,
            }
            for r in hib.regions:
                crc_note = ""
                cand = explicit_files.get(r.name.upper())
                if cand is None:
                    sibling = hib_hdr_path.parent / Path(r.path).name
                    if sibling.is_file():
                        cand = sibling
                if cand is not None and cand.is_file():
                    ok, calc = verify_hib_region_crc(r, cand)
                    crc_note = f" | file={cand.name} CRC={'OK' if ok else f'MISMATCH(calc=0x{calc:08X})'}"
                print(
                    f"  [{r.index}] {r.name:<8s} path={r.path:<12s} dram=0x{r.dram_addr:08X} "
                    f"size={_fmt_size(r.size):<10s} dirty={r.dirty} complete={r.complete} "
                    f"crc=0x{r.crc32:08X}{crc_note}"
                )

    if j1_tags_path is not None:
        tbl: J1TagsTable | None
        try:
            tbl = J1TagsTable.from_file(j1_tags_path)
        except (OSError, ValueError) as exc:
            if args.hib_dir and not args.j1_tags:
                print(f"WARNING: Skipping unreadable J1TAGS ({j1_tags_path}): {exc}", file=sys.stderr)
                tbl = None
            else:
                raise
        if tbl is not None:
            replayable = tbl.replayable_tags()
            n_unmap = sum(1 for t in replayable if t.is_unmap)
            n_write = len(replayable) - n_unmap
            print(f"\n=== J1 WRITE-BACK JOURNAL TAGS ({j1_tags_path.name}) ===")
            print(
                f"  Magic=0x{tbl.magic:08X} ({'VALID' if tbl.is_valid_magic else 'WIPED' if tbl.is_wiped else 'UNKNOWN'})  "
                f"UnitID=0x{tbl.unit_id:08X}  PackUUID={tbl.pack_uuid.hex()}  "
                f"TotalTags={tbl.num_tags}  Replayable={len(replayable)} (writes={n_write}, unmaps={n_unmap})"
            )
            for tag in replayable[: args.limit if args.limit > 0 else len(replayable)]:
                op_desc = "[UNMAP]" if tag.is_unmap else f"j1_off=0x{tag.start_offset:08X} bufs={tag.num_j1_buffers}"
                print(
                    f"  order={tag.order:<8d} tag#{tag.index:<4d} [{tag.state_name:<9s}] "
                    f"LUN={tag.lun} LBA=0x{tag.lba:012X} sectors={tag.len_sectors:<5d} {op_desc}"
                )

    if j2_path is not None:
        j2: J2Journal | None
        try:
            j2 = J2Journal.from_file(j2_path, include_clean_buffers=args.include_clean)
        except (OSError, ValueError) as exc:
            if args.hib_dir and not args.j2:
                print(f"WARNING: Skipping unreadable J2 ({j2_path}): {exc}", file=sys.stderr)
                j2 = None
            else:
                raise
        if j2 is not None:
            for w in j2.parse_warnings:
                print(f"WARNING: {w}", file=sys.stderr)
            print(f"\n=== J2 PHYSICAL-DISK ATOMIC JOURNAL ({j2_path.name}) ===")
            print(
                f"  Magic=0x{j2.magic:08X} ({'VALID' if j2.is_valid_magic else 'WIPED' if j2.is_wiped else 'UNKNOWN'})  "
                f"NumDisks={j2.num_disks}  ActiveBuffer={j2.active_buffer}  "
                f"AtomicSets={len(j2.atomic_sets)}  RepairedSets={j2.repaired_set_count}"
            )
            for dh in j2.disk_headers:
                ident = f"{dh.disk_id.model} / {dh.disk_id.serial}".strip(" /") or "(empty)"
                print(
                    f"  Disk[{dh.disk_num}] magic=0x{dh.magic:08X} valid={int(dh.valid)} "
                    f"clean=({int(dh.clean[0])},{int(dh.clean[1])}) activeBuf={dh.active_buf} "
                    f"j0=0x{dh.journalette_offsets[0]:X} j1=0x{dh.journalette_offsets[1]:X} id={ident}"
                )
            shown = 0
            for aset in j2.atomic_sets:
                if args.limit > 0 and shown >= args.limit:
                    break
                shown += 1
                rep_tag = " [REPAIRED]" if aset.repaired else ""
                print(
                    f"  Set 0x{aset.atomic_set_id:016X} (disk={aset.disk_num}, buf={aset.buffer_index}, "
                    f"tx={len(aset.transactions)}){rep_tag}:"
                )
                for tr in aset.transactions:
                    err_tag = " [ERR-INJ]" if tr.is_error_injected else ""
                    print(
                        f"    tx#{tr.index}: phys_lba=0x{tr.phys_lba:012X} sectors={tr.num_sectors:<5d} "
                        f"pay_sec={tr.payload_sector_offset:<5d} j2_off=0x{tr.payload_file_offset:08X}{err_tag}"
                    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--drop-ld",
        type=int,
        action="append",
        default=[],
        help="Simulate a missing Logical Disk ID (repeatable, for degraded recovery tests)",
    )
    common.add_argument("--lun", type=int, default=0, help="Virtual LUN index (default: 0)")
    common.add_argument(
        "--partition",
        type=int,
        default=None,
        help="GPT/MBR partition index (default: auto-detect first supported partition, skipping Windows MSR)",
    )
    zis_group = common.add_mutually_exclusive_group()
    zis_group.add_argument(
        "--force-zis-seq",
        type=int,
        default=None,
        metavar="SEQ",
        help="Force loading a CRC-valid ZoneTable (`ZoneTabl`/ZIS) replica with this exact sequence number",
    )
    zis_group.add_argument(
        "--backup-zonetable",
        action="store_true",
        help="Skip the newest/primary ZoneTable replica and load an older/secondary backup replica",
    )
    common.add_argument(
        "--rmmd-source",
        choices=("auto", "primary", "backup"),
        default="auto",
        help="RMMD selection policy: auto (newest CRC-valid of primary/backup), primary, or backup",
    )
    common.add_argument(
        "--tolerate-read-errors",
        action="store_true",
        help="Zero-fill unrecoverable 512 B sectors (after mirror/parity fallback) instead of aborting",
    )
    common.add_argument(
        "--ddrescue-map",
        action="append",
        default=[],
        metavar="LD=MAPFILE",
        help="GNU ddrescue mapfile for Logical Disk LD (marks unreadable ranges for mirror/parity recovery; repeatable)",
    )
    common.add_argument(
        "--hib-dir",
        default=None,
        metavar="DIR",
        help="Optional extracted `/bd0` DOM hibernation directory (auto-loads hibHdr, J2, J1TAGS, and J1 read-only)",
    )
    common.add_argument(
        "--j1-tags",
        default=None,
        metavar="FILE",
        help="Optional hibernated `/bd0/J1TAGS` file for read-only in-memory J1 host-LUN write/UNMAP replay",
    )
    common.add_argument(
        "--j1-data",
        default=None,
        metavar="FILE",
        help="Optional hibernated `/bd0/J1` data buffer for read-only in-memory J1 replay (requires --j1-tags)",
    )
    common.add_argument(
        "--j2",
        default=None,
        metavar="FILE",
        help="Optional hibernated `/bd0/J2` buffer for read-only in-memory J2 physical-disk write replay",
    )
    common.add_argument(
        "--j2-disk-map",
        action="append",
        default=[],
        metavar="J2_DISK=LD",
        help="Optional explicit mapping from J2diskHeader.diskNum to Logical Disk LD (overrides LBA 512 Ident Block; repeatable)",
    )

    parser = argparse.ArgumentParser(
        prog="beyondraid-recover",
        description="Open-Drobo-Project read-only BeyondRAID inspector & data recovery CLI (ext4, NTFS, HFS+/HFSX, exFAT)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sc = sub.add_parser(
        "scan",
        help="Scan unlabeled disk images and group them by BeyondRAID Pack UUID",
    )
    p_sc.add_argument("disks", nargs="+", help="Raw disk image paths (may mix multiple packs)")
    p_sc.set_defaults(func=_cmd_scan)

    p_lsc = sub.add_parser(
        "live-scan",
        help="Auto-detect live physical Drobo drives plugged into a Windows/Linux USB or SATA caddy (read-only)",
    )
    p_lsc.set_defaults(func=_cmd_live_scan)

    p_mnt = sub.add_parser(
        "mount",
        parents=[common],
        help="Stage 4A: Expose a BeyondRAID pack as a read-only Virtual Drive (WebDAV drive letter + NBD block device)",
    )
    p_mnt.add_argument(
        "--live-disks",
        action="store_true",
        help="Auto-detect and open plugged-in physical BeyondRAID drives (Windows Admin / Linux sudo)",
    )
    p_mnt.add_argument(
        "--folder",
        default="",
        help="Recursively load all .img / .dd / .raw / .bin disk clones from a folder",
    )
    p_mnt.add_argument(
        "--pack-index",
        type=int,
        default=1,
        help="1-based pack index when --live-disks detects multiple packs (default: 1)",
    )
    p_mnt.add_argument(
        "--mode",
        choices=("auto", "webdav", "nbd", "both"),
        default="auto",
        help="Virtual drive backend: auto (WebDAV+NBD), webdav (zero-driver drive letter), or nbd (raw block device)",
    )
    p_mnt.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    p_mnt.add_argument("--nbd-port", type=int, default=10809, help="NBD TCP port (default: 10809)")
    p_mnt.add_argument("--webdav-port", type=int, default=8089, help="WebDAV HTTP port (default: 8089)")
    p_mnt.add_argument(
        "--drive",
        default="",
        help="Windows only: auto-map read-only drive letter via WebDAV (e.g. --drive R:)",
    )
    p_mnt.add_argument(
        "--mount-point",
        default="auto",
        help="macOS only: auto-mount Finder WebDAV directory (default: auto -> /Volumes/OpenDrobo, or 'none' to disable)",
    )
    p_mnt.add_argument(
        "--partition-only",
        action="store_true",
        help="For NBD: expose only the selected partition slice instead of the whole GPT LUN",
    )
    p_mnt.add_argument("disks", nargs="*", help="Raw disk image paths (omit when using --live-disks)")
    p_mnt.set_defaults(func=_cmd_mount)

    p_ins = sub.add_parser("inspect", parents=[common], help="Inspect pack metadata, disks, LUNs, partitions, and filesystems")
    p_ins.add_argument("disks", nargs="+", help="Raw disk image paths (in any order)")
    p_ins.set_defaults(func=_cmd_inspect)

    p_zn = sub.add_parser("zones", parents=[common], help="List BeyondRAID ZoneTable entries")
    p_zn.add_argument("--all", action="store_true", help="Include unallocated zones")
    p_zn.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_zn.set_defaults(func=_cmd_zones)

    p_ev = sub.add_parser("eventlog", parents=[common], help="Dump Zone 0 EventLog records")
    p_ev.add_argument("--limit", type=int, default=50, help="Number of most recent entries (0 = all)")
    p_ev.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_ev.set_defaults(func=_cmd_eventlog)

    p_ls = sub.add_parser("ls", parents=[common], help="List files inside a supported partition")
    p_ls.add_argument("-p", "--path", default="/", help="Directory path inside volume (default: /)")
    p_ls.add_argument("-r", "--recursive", action="store_true", help="List recursively")
    p_ls.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_ls.set_defaults(func=_cmd_ls)

    p_ex = sub.add_parser("extract", parents=[common], help="Extract a file or directory from a supported partition")
    p_ex.add_argument("--remote-path", required=True, help="File or directory path inside volume")
    p_ex.add_argument("-o", "--output", required=True, help="Local destination directory")
    p_ex.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_ex.set_defaults(func=_cmd_extract)

    p_ha = sub.add_parser("hash", parents=[common], help="Stream-compute SHA-256 of file(s) on a supported partition")
    p_ha.add_argument("--remote-path", required=True, help="File or directory path inside volume")
    p_ha.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_ha.set_defaults(func=_cmd_hash)

    p_dl = sub.add_parser("dump-lun", parents=[common], help="Export a raw byte slice of a virtual LUN")
    p_dl.add_argument("--offset", type=lambda x: int(x, 0), default=0, help="Start byte offset (default: 0)")
    p_dl.add_argument("--length", type=lambda x: int(x, 0), required=True, help="Number of bytes to dump")
    p_dl.add_argument("-o", "--output", required=True, help="Output file path")
    p_dl.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_dl.set_defaults(func=_cmd_dump_lun)

    p_vp = sub.add_parser("verify-parity", parents=[common], help="Verify mirror/XOR parity across zones")
    p_vp.add_argument("--zone", type=int, default=None, help="Verify only one specific zone number")
    p_vp.add_argument("--samples", type=int, default=32, help="Samples per zone (default: 32)")
    p_vp.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_vp.set_defaults(func=_cmd_verify_parity)

    p_ij = sub.add_parser(
        "inspect-journal",
        help="Inspect hibernated `/bd0/hibHdr`, `/bd0/J1TAGS`, and/or `/bd0/J2` DOM files (read-only)",
    )
    p_ij.add_argument("--hib-dir", default=None, metavar="DIR", help="Directory containing extracted `/bd0` files (hibHdr, J1, J1TAGS, J2)")
    p_ij.add_argument("--hib-hdr", default=None, metavar="FILE", help="Path to 512-byte `/bd0/hibHdr` file")
    p_ij.add_argument("--j1-tags", default=None, metavar="FILE", help="Path to `/bd0/J1TAGS` file")
    p_ij.add_argument("--j1-data", default=None, metavar="FILE", help="Path to `/bd0/J1` file (for hibHdr CRC verification)")
    p_ij.add_argument("--j2", default=None, metavar="FILE", help="Path to `/bd0/J2` file")
    p_ij.add_argument(
        "--include-clean",
        action="store_true",
        help="Also scan J2 journalettes marked clean (useful for post-mortem forensics)",
    )
    p_ij.add_argument("--limit", type=int, default=50, help="Max J1 tags / J2 atomic sets to print (0 = all, default: 50)")
    p_ij.set_defaults(func=_cmd_inspect_journal)

    p_gui = sub.add_parser("gui", help="Launch the desktop file-browser recovery GUI (tkinter, zero dependencies)")
    p_gui.add_argument(
        "--live-disks",
        action="store_true",
        help="Automatically scan plugged-in USB/SATA caddy drives on startup",
    )
    p_gui.add_argument("disks", nargs="*", help="Optional initial disk image paths to pre-load")
    p_gui.set_defaults(func=_cmd_gui)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (BeyondRaidError, FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())