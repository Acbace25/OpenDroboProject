#!/usr/bin/env python3
"""Inspect, verify, and unpack Drobo 5N .tdf firmware packages (TDIH v5 container).

Verified format (556-byte Big-Endian TDIH header):
  0x000: uint32 header_size  (0x0000022C = 556)
  0x004: uint32 version      (5)
  0x008: char[4] magic       ("TDIH")
  0x00C: uint32 build_tag    (e.g. 0x007BBDAF for 4.2.1; repeated in segment entries)
  0x010: char[16] model      (e.g. "5N")
  0x034: char[...] description ("Data Robotics Firmware")
  0x168: uint32 segment_count (e.g. 4)
  0x16C: segment descriptors (24 bytes each):
         char[4] tag ("VXI2", "VXIM", "RTPI", "LXKI", "LXFS", "UBSW", ...)
         uint32 offset (relative to end of 556-byte TDIH header)
         uint32 size
         uint32 flags / reserved (0)
         uint32 build_tag
         uint32 crc32 (standard IEEE CRC-32 of segment payload)

Usage:
    python tdf_unpack.py info release.Drobo5N.4-2-1.tdf
    python tdf_unpack.py unpack release.Drobo5N.4-2-1.tdf --out unpacked/4-2-1
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import struct
import zlib

TAG_FILENAMES = {
    "VXIM": "vxWorks",
    "VXI2": "vxWorks",
    "RTPI": "runesa.vxe",
    "LXKI": "LxImage",
    "LXFS": "rootfs.jffs2",
    "UBSW": "UBSW.bin",
    "UBBB": "UBBB.bin",
    "UBWH": "UBWH.bin",
}


@dataclass(frozen=True)
class TdfSegment:
    tag: str
    rel_offset: int
    size: int
    flags: int
    build_tag: int
    stored_crc: int

    @property
    def filename(self) -> str:
        return TAG_FILENAMES.get(self.tag, f"{self.tag.lower()}.bin")


@dataclass(frozen=True)
class TdfHeader:
    header_size: int
    version: int
    magic: str
    build_tag: int
    model: str
    description: str
    segments: list[TdfSegment]


def parse_tdf_header(data: bytes) -> TdfHeader:
    if len(data) < 0x1E4:
        raise ValueError(f"File too small ({len(data)} bytes) for TDIH v4/v5 header")
    header_size, version = struct.unpack_from(">II", data, 0x000)
    magic = data[0x008:0x00C].decode("ascii", errors="replace")
    if magic != "TDIH":
        raise ValueError(f"Expected magic 'TDIH' at 0x08, found {magic!r}")
    if header_size not in (0x1E4, 0x22C) or len(data) < header_size:
        raise ValueError(f"Unsupported or truncated TDIH header_size=0x{header_size:x}")
    build_tag = struct.unpack_from(">I", data, 0x00C)[0]
    model = data[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", errors="replace")
    desc = data[0x034:0x074].split(b"\x00", 1)[0].decode("ascii", errors="replace")

    segments: list[TdfSegment] = []
    if header_size == 0x1E4:
        # TDIH v4 (Drobo Gen 1 'RaptorM' & Gen 2 'Drobbie'): single monolithic VXIM uImage payload
        pay_size, pay_crc = struct.unpack_from(">II", data, 0x02C)
        segments.append(TdfSegment("VXIM", 0, pay_size, 0, build_tag, pay_crc))
    else:
        seg_count = struct.unpack_from(">I", data, 0x168)[0]
        for i in range(seg_count):
            off = 0x16C + i * 24
            tag_bytes, rel_off, size, flags, seg_build_tag, crc = struct.unpack_from(">4sIIIII", data, off)
            tag = tag_bytes.decode("ascii", errors="replace")
            segments.append(TdfSegment(tag, rel_off, size, flags, seg_build_tag, crc))

    return TdfHeader(header_size, version, magic, build_tag, model, desc, segments)


def cmd_info(path: Path, verify_crc: bool) -> int:
    raw = path.read_bytes()
    hdr = parse_tdf_header(raw)
    print(f"File:        {path.name} ({len(raw):,} bytes)")
    print(f"Magic/Ver:   {hdr.magic} v{hdr.version} (header_size={hdr.header_size})")
    print(f"Model:       {hdr.model!r}")
    print(f"Description: {hdr.description!r}")
    print(f"Build Tag:   0x{hdr.build_tag:08x}")
    print(f"Segments ({len(hdr.segments)}):")

    total_payload = 0
    bad_crc = 0
    for idx, seg in enumerate(hdr.segments):
        abs_off = hdr.header_size + seg.rel_offset
        end_off = abs_off + seg.size
        total_payload += seg.size
        status = ""
        if verify_crc and end_off <= len(raw):
            calc = zlib.crc32(raw[abs_off:end_off]) & 0xFFFFFFFF
            if calc == seg.stored_crc:
                status = "CRC OK"
            else:
                status = f"CRC MISMATCH (calc=0x{calc:08x})"
                bad_crc += 1
        elif end_off > len(raw):
            status = "HEADER-ONLY"
        print(
            f"  [{idx}] {seg.tag:4s} -> {seg.filename:<14s} "
            f"file_off=0x{abs_off:08x} size={seg.size:10,d} "
            f"tag=0x{seg.build_tag:08x} crc32=0x{seg.stored_crc:08x} {status}"
        )
    if len(raw) > hdr.header_size:
        expected = hdr.header_size + total_payload
        print(f"Total expected size: {expected:,} bytes (diff: {len(raw) - expected:+d})")
    return 1 if bad_crc else 0


def cmd_unpack(path: Path, out_dir: Path) -> int:
    raw = path.read_bytes()
    hdr = parse_tdf_header(raw)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "tdih_header.bin").write_bytes(raw[: hdr.header_size])

    bad_crc = 0
    for seg in hdr.segments:
        abs_off = hdr.header_size + seg.rel_offset
        payload = raw[abs_off : abs_off + seg.size]
        if len(payload) != seg.size:
            raise ValueError(f"Segment {seg.tag} truncated: got {len(payload)} of {seg.size} bytes")
        calc = zlib.crc32(payload) & 0xFFFFFFFF
        crc_ok = calc == seg.stored_crc
        if not crc_ok:
            bad_crc += 1
        out_path = out_dir / seg.filename
        out_path.write_bytes(payload)
        print(
            f"Extracted {seg.tag} -> {out_path} ({len(payload):,} B) "
            f"[CRC32 {'OK' if crc_ok else f'MISMATCH calc=0x{calc:08x} stored=0x{seg.stored_crc:08x}'}]"
        )
    return 1 if bad_crc else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect and unpack Drobo .tdf (TDIH) firmware files.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="Inspect TDIH header and optionally verify CRCs")
    p_info.add_argument("tdf", type=Path, help="Path to .tdf or 556-byte *hdr file")
    p_info.add_argument("--no-crc", action="store_true", help="Skip payload CRC32 calculation")

    p_unpack = sub.add_parser("unpack", help="Unpack all segments from a .tdf file")
    p_unpack.add_argument("tdf", type=Path, help="Path to .tdf file")
    p_unpack.add_argument("--out", required=True, type=Path, help="Output directory")

    args = parser.parse_args()
    if args.cmd == "info":
        return cmd_info(args.tdf, verify_crc=not args.no_crc)
    if args.cmd == "unpack":
        return cmd_unpack(args.tdf, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
