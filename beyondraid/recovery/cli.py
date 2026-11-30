"""Command-line interface for Open-Drobo-Project BeyondRAID read-only recovery."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .ext4 import Ext4Volume
from .models import SECTOR_BYTES, DisHeader, RmmdHeader
from .ntfs import NtfsVolume, parse_partitions
from .pack import BeyondRaidError, BeyondRaidPack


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
                fh.seek(0)
                dis = DisHeader.parse(fh.read(SECTOR_BYTES))
                rmmd = None
                for lba in (dis.primary_rmmd_lba, dis.backup_rmmd_lba, 1152):
                    if lba and lba * SECTOR_BYTES + SECTOR_BYTES <= sz:
                        fh.seek(lba * SECTOR_BYTES)
                        try:
                            rmmd = RmmdHeader.parse(fh.read(SECTOR_BYTES))
                            if rmmd.crc_ok:
                                break
                        except ValueError:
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


def _try_open_fs(
    pack: BeyondRaidPack, start_byte: int, lun: int
) -> tuple[str, Ext4Volume | NtfsVolume] | None:
    for kind, cls in (("ext4", Ext4Volume), ("NTFS", NtfsVolume)):
        try:
            return (kind, cls(pack, start_byte, lun_index=lun))
        except BeyondRaidError:
            pass
    return None


def _open_volume(
    pack: BeyondRaidPack, lun: int, part_index: int | None
) -> Ext4Volume | NtfsVolume:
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
                f"is neither ext4 nor NTFS (use `dump-lun` for HFS+/APFS/exFAT)"
            )
        return opened[1]

    # Auto-select first partition with a recognized filesystem (automatically skips Windows MSR Part 0!)
    for p in parts:
        opened = _try_open_fs(pack, p.start_byte, lun)
        if opened is not None:
            return opened[1]
    raise BeyondRaidError(
        f"Found {len(parts)} partition(s) on LUN {lun}, but none contained a recognized ext4 or NTFS filesystem"
    )


def _cmd_inspect(args: argparse.Namespace) -> int:
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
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
                f"RMMD={'OK' if d.rmmd.crc_ok else 'BAD'}"
            )
            print(
                f"  LD #{ld} [{role:9s}] {d.path.name} ({_fmt_size(d.size_bytes)}) | "
                f"stride={d.rmmd.region_stride_sectors} (pad={d.rmmd.padding_sectors}) | "
                f"{crcs} | {d.dis.expunge_status}"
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
                            f"id={vol.volume_uuid} bs={vol.block_size}"
                        )
                    print(
                        f"    Part {p.index} [{p.scheme}]: LBA {p.first_lba}..{p.last_lba} "
                        f"({_fmt_size(p.size_bytes)}) name={p.name!r}{extra}"
                    )
            except BeyondRaidError as exc:
                print(f"    Partitions: {exc}")

        if pack.warnings:
            print("\n=== WARNINGS ===")
            for w in pack.warnings:
                print(f"  ! {w}")
    return 0


def _cmd_zones(args: argparse.Namespace) -> int:
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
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
    return 0


def _cmd_eventlog(args: argparse.Namespace) -> int:
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
        lines = pack.read_event_log(limit=args.limit)
        for line in lines:
            print(line)
        print(f"\n({len(lines)} EventLog records shown)")
    return 0


def _cmd_ls(args: argparse.Namespace) -> int:
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
        vol = _open_volume(pack, args.lun, args.partition)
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
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    dest = Path(args.output)
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
        vol = _open_volume(pack, args.lun, args.partition)

        def _prog(path: str, done: int, total: int) -> None:
            if total >= 16 * 1024 * 1024 and (done == total or done % (64 * 1024 * 1024) == 0):
                pct = (100.0 * done / total) if total else 100.0
                print(f"  ... {path}: {_fmt_size(done)} / {_fmt_size(total)} ({pct:.1f}%)", flush=True)

        files, total_bytes = vol.extract_path(args.remote_path, dest, progress_cb=_prog)
        print(f"Extracted {files} file(s), {total_bytes:,} bytes ({_fmt_size(total_bytes)}) -> {dest}")
    return 0


def _cmd_hash(args: argparse.Namespace) -> int:
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
        vol = _open_volume(pack, args.lun, args.partition)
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
    return 0


def _cmd_dump_lun(args: argparse.Namespace) -> int:
    out_path = Path(args.output)
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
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
    return 0


def _cmd_verify_parity(args: argparse.Namespace) -> int:
    with BeyondRaidPack(args.disks, drop_lds=args.drop_ld) as pack:
        zones = (
            [args.zone]
            if args.zone is not None
            else [znum for znum, z in sorted(pack.zone_table.entries.items()) if z.has_regions]
        )
        total_chk = 0
        total_bad = 0
        for znum in zones:
            chk, bad, note = pack.verify_zone_parity(znum, samples=args.samples)
            total_chk += chk
            total_bad += bad
            status = "PASS" if bad == 0 else "FAIL"
            print(f"  Zone {znum:4d}: [{status}] {chk - bad}/{chk} samples OK  ({note})")
        print(f"\nSummary: {total_chk - total_bad}/{total_chk} parity samples passed ({total_bad} mismatches)")
        if total_bad > 0:
            print(
                "Note: BeyondRAID allocates zones lazily without zeroing unwritten regions, so\n"
                "      partially filled or unused metadata/CAT zones normally report mismatches\n"
                "      on unwritten regions. Full data zones should report 100% PASS."
            )
        return 0 if total_bad == 0 else 2


def _cmd_gui(args: argparse.Namespace) -> int:
    from .gui import launch_gui

    return launch_gui(args.disks)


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
        help="GPT/MBR partition index (default: auto-detect first ext4 or NTFS partition, skipping Windows MSR)",
    )

    parser = argparse.ArgumentParser(
        prog="beyondraid-recover",
        description="Open-Drobo-Project read-only BeyondRAID inspector & data recovery CLI (ext4 & NTFS)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sc = sub.add_parser(
        "scan",
        help="Scan unlabeled disk images and group them by BeyondRAID Pack UUID",
    )
    p_sc.add_argument("disks", nargs="+", help="Raw disk image paths (may mix multiple packs)")
    p_sc.set_defaults(func=_cmd_scan)

    p_ins = sub.add_parser("inspect", parents=[common], help="Inspect pack metadata, disks, LUNs, partitions, and ext4/NTFS")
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

    p_ls = sub.add_parser("ls", parents=[common], help="List files inside an ext4 or NTFS partition")
    p_ls.add_argument("-p", "--path", default="/", help="Directory path inside volume (default: /)")
    p_ls.add_argument("-r", "--recursive", action="store_true", help="List recursively")
    p_ls.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_ls.set_defaults(func=_cmd_ls)

    p_ex = sub.add_parser("extract", parents=[common], help="Extract a file or directory from ext4 or NTFS")
    p_ex.add_argument("--remote-path", required=True, help="File or directory path inside volume")
    p_ex.add_argument("-o", "--output", required=True, help="Local destination directory")
    p_ex.add_argument("disks", nargs="+", help="Raw disk image paths")
    p_ex.set_defaults(func=_cmd_extract)

    p_ha = sub.add_parser("hash", parents=[common], help="Stream-compute SHA-256 of ext4 or NTFS file(s)")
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

    p_gui = sub.add_parser("gui", help="Launch the desktop file-browser recovery GUI (tkinter, zero dependencies)")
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
