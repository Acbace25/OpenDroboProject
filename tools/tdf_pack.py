#!/usr/bin/env python3
"""Zero-dependency Drobo 5N `.tdf` (TDIH 556-byte header) firmware packer & verifier.

Implements the exact `flashCheckHeader` (0x01289bfc) and `flashCheckSignature`
(0x01289dfc, `imageKey = 0x18812005` @ 0x013b1e24) validation proven from unstripped
Drobo 5N 4.2.1 `vxWorks` and byte-verified 5/5 against official Drobo 5N `.tdf`
releases (`3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, `4.3.1`).

WARNING:
  Never flash an untested custom `.tdf` without first backing up BOTH your internal
  eUSB DOM and onboard NOR flash (`mtd0`..`mtd3`), and never include a modified
  `UBSW` (U-Boot) segment!

Examples:
  # 1. Verify an existing .tdf file (all segment CRCs, payload CRC, header CRC & imageKey sig):
  python tools/tdf_pack.py verify devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf

  # 2. Repack an unpacked directory back into a byte-identical .tdf:
  python tools/tdf_pack.py pack --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
      --from-dir devices/drobo-5n/firmware/4.2.1/unpacked --out rebuilt.tdf

  # 3. Replace ONLY the Linux JFFS2 rootfs (`LXFS`) inside 4.2.1 (e.g., custom SSH/Samba build):
  python tools/tdf_pack.py patch --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
      --replace LXFS=custom_rootfs.jffs2 --out custom_5n_421.tdf
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path

TDIH_V4_HEADER_SIZE = 0x1E4  # 484 bytes (Drobo Gen 1 'RaptorM' & Gen 2 'Drobbie')
TDIH_HEADER_SIZE = 0x22C     # 556 bytes (TDIH v5 — all other 16 Drobo models)
TDIH_MAGIC = b"TDIH"
IMAGE_KEY_5N = 0x18812005    # Verified 18/18 Drobo models (Gen 1 RaptorM through 5D3/B1200i!)

TAG_TO_FILENAME: dict[str, str] = {
    "VXI2": "vxWorks",
    "VXIM": "vxWorks",
    "RTPI": "runesa.vxe",
    "LXKI": "LxImage",
    "LXFS": "rootfs.jffs2",
    "UBSW": "UBSW.bin",
    "UBBB": "UBBB.bin",
    "UBWH": "UBWH.bin",
}

UBOOT_TAGS: frozenset[str] = frozenset({"UBSW", "UBBB", "UBWH"})


def compute_tdih_signature(build_tag: int, payload_size: int, payload_crc: int, image_key: int = IMAGE_KEY_5N) -> int:
    """Compute the 32-bit TDIH+0x138 header signature (`flashCheckSignature` @ 0x01289dfc)."""
    return (image_key ^ payload_crc ^ payload_size ^ build_tag) & 0xFFFFFFFF


def compute_tdih_header_crc(hdr: bytes | bytearray) -> int:
    """Compute the 32-bit TDIH+0x134 header IEEE CRC-32 (`flashCheckHeader` @ 0x01289bfc)."""
    hdr_len = struct.unpack_from(">I", hdr, 0x000)[0]
    if hdr_len not in (TDIH_V4_HEADER_SIZE, TDIH_HEADER_SIZE):
        hdr_len = min(len(hdr), TDIH_HEADER_SIZE)
    buf = bytearray(hdr[:hdr_len])
    buf[0x134:0x138] = b"\x00\x00\x00\x00"
    return zlib.crc32(buf) & 0xFFFFFFFF


def parse_tdf(raw: bytes) -> tuple[bytes, list[tuple[str, int, int, int, int, int]]]:
    if len(raw) < TDIH_V4_HEADER_SIZE:
        raise ValueError(f"File too short for TDIH header ({len(raw)} B)")
    hdr_len, hdr_ver, magic, build_tag = struct.unpack_from(">II4sI", raw, 0x000)
    if hdr_len not in (TDIH_V4_HEADER_SIZE, TDIH_HEADER_SIZE) or magic != TDIH_MAGIC or len(raw) < hdr_len:
        raise ValueError(f"Invalid TDIH header (len=0x{hdr_len:x}, ver={hdr_ver}, magic={magic!r})")
    hdr = raw[:hdr_len]
    if hdr_len == TDIH_V4_HEADER_SIZE:
        pay_sz, pay_crc = struct.unpack_from(">II", hdr, 0x02C)
        return hdr, [("VXIM", 0, pay_sz, 0, build_tag, pay_crc)]
    num_segs, = struct.unpack_from(">I", hdr, 0x168)
    if num_segs > 8:
        raise ValueError(f"Unexpected segment count: {num_segs}")
    segs: list[tuple[str, int, int, int, int, int]] = []
    for i in range(num_segs):
        tag_b, rel_off, size, flags, seg_bt, crc = struct.unpack_from(">4sIIIII", hdr, 0x16C + i * 24)
        segs.append((tag_b.decode("ascii", errors="replace"), rel_off, size, flags, seg_bt, crc))
    return hdr, segs


def verify_tdf_bytes(raw: bytes, image_key: int = IMAGE_KEY_5N) -> tuple[bool, list[str]]:
    lines: list[str] = []
    hdr, segs = parse_tdf(raw)
    payload = raw[len(hdr):]
    build_tag, = struct.unpack_from(">I", hdr, 0x00C)
    model = hdr[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", errors="replace")
    pay_sz, pay_crc = struct.unpack_from(">II", hdr, 0x02C)
    hdr_crc, hdr_sig = struct.unpack_from(">II", hdr, 0x134)

    calc_pay_crc = zlib.crc32(payload) & 0xFFFFFFFF
    calc_hdr_sig = compute_tdih_signature(build_tag, pay_sz, pay_crc, image_key=image_key)
    calc_hdr_crc = compute_tdih_header_crc(hdr)

    ok = True
    ok &= (len(payload) == pay_sz)
    ok &= (calc_pay_crc == pay_crc)
    ok &= (calc_hdr_sig == hdr_sig)
    ok &= (calc_hdr_crc == hdr_crc)

    lines.append(f"Model={model!r} | build_tag=0x{build_tag:08x} | segments={len(segs)}")
    lines.append(
        f"  Payload size : {len(payload):,} B (header={pay_sz:,} B) -> {'OK' if len(payload) == pay_sz else 'MISMATCH'}"
    )
    lines.append(
        f"  Payload CRC32: 0x{calc_pay_crc:08x} (header=0x{pay_crc:08x}) -> {'OK' if calc_pay_crc == pay_crc else 'MISMATCH'}"
    )
    lines.append(
        f"  Header Sig   : 0x{calc_hdr_sig:08x} (header=0x{hdr_sig:08x}, key=0x{image_key:08x}) -> {'OK' if calc_hdr_sig == hdr_sig else 'MISMATCH'}"
    )
    lines.append(
        f"  Header CRC32 : 0x{calc_hdr_crc:08x} (header=0x{hdr_crc:08x}) -> {'OK' if calc_hdr_crc == hdr_crc else 'MISMATCH'}"
    )

    for idx, (tag, rel_off, size, flags, seg_bt, stored_crc) in enumerate(segs):
        seg_data = payload[rel_off : rel_off + size]
        calc_crc = zlib.crc32(seg_data) & 0xFFFFFFFF
        seg_ok = (len(seg_data) == size) and (calc_crc == stored_crc)
        ok &= seg_ok
        lines.append(
            f"  Seg {idx} [{tag}]: off=0x{rel_off:08x} sz={size:10,d} B crc=0x{calc_crc:08x} "
            f"(hdr=0x{stored_crc:08x}) -> {'OK' if seg_ok else 'MISMATCH'}"
        )
    return ok, lines


def rebuild_tdf(
    base_hdr: bytes,
    segments: list[tuple[str, bytes, int, int]],
    *,
    build_tag: int | None = None,
    image_key: int = IMAGE_KEY_5N,
) -> bytes:
    """Build a valid, signed `.tdf` binary from a 556-byte base TDIH header and segment payloads.

    Each tuple in `segments` is `(tag, payload_bytes, flags, seg_build_tag)`.
    """
    hdr = bytearray(base_hdr[:TDIH_HEADER_SIZE])
    bt = build_tag if build_tag is not None else struct.unpack_from(">I", hdr, 0x00C)[0]
    struct.pack_into(">I", hdr, 0x00C, bt)
    struct.pack_into(">I", hdr, 0x168, len(segments))

    # Clear segment table area 0x16C..0x22C before writing entries
    hdr[0x16C:TDIH_HEADER_SIZE] = b"\x00" * (TDIH_HEADER_SIZE - 0x16C)

    payload_parts: list[bytes] = []
    cur_off = 0
    for i, (tag, data, flags, seg_bt) in enumerate(segments):
        tag_b = tag.encode("ascii")[:4].ljust(4, b"\x00")
        seg_crc = zlib.crc32(data) & 0xFFFFFFFF
        use_bt = bt if build_tag is not None else seg_bt
        struct.pack_into(">4sIIIII", hdr, 0x16C + i * 24, tag_b, cur_off, len(data), flags, use_bt, seg_crc)
        payload_parts.append(data)
        cur_off += len(data)

    payload = b"".join(payload_parts)
    pay_crc = zlib.crc32(payload) & 0xFFFFFFFF
    hdr_sig = compute_tdih_signature(bt, len(payload), pay_crc, image_key=image_key)

    struct.pack_into(">II", hdr, 0x02C, len(payload), pay_crc)
    struct.pack_into(">I", hdr, 0x138, hdr_sig)
    # Header CRC-32 at 0x134 MUST be computed LAST (it covers 0x138 as well!)
    hdr_crc = compute_tdih_header_crc(hdr)
    struct.pack_into(">I", hdr, 0x134, hdr_crc)
    return bytes(hdr) + payload


def _cmd_verify(args: argparse.Namespace) -> int:
    raw = Path(args.tdf).read_bytes()
    ok, lines = verify_tdf_bytes(raw)
    print("\n".join(lines))
    return 0 if ok else 1


def _cmd_pack(args: argparse.Namespace) -> int:
    base_raw = Path(args.base).read_bytes()
    base_hdr, base_segs = parse_tdf(base_raw)
    src_dir = Path(args.from_dir)

    new_segs: list[tuple[str, bytes, int, int]] = []
    for tag, _off, _sz, flags, seg_bt, _crc in base_segs:
        fname = TAG_TO_FILENAME.get(tag, f"{tag.lower()}.bin")
        fp = src_dir / fname
        if not fp.exists():
            raise FileNotFoundError(f"Missing unpacked segment file for [{tag}]: {fp}")
        new_segs.append((tag, fp.read_bytes(), flags, seg_bt))

    out_bytes = rebuild_tdf(base_hdr, new_segs, build_tag=args.build_tag)
    ok, lines = verify_tdf_bytes(out_bytes)
    assert ok, "Internal verification failed on newly packed .tdf!"
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_bytes)
    print(f"Packed {len(out_bytes):,} bytes -> {out_path}")
    print("\n".join(lines))
    return 0


def _cmd_patch(args: argparse.Namespace) -> int:
    base_raw = Path(args.base).read_bytes()
    base_hdr, base_segs = parse_tdf(base_raw)
    base_payload = base_raw[TDIH_HEADER_SIZE:]

    replacements: dict[str, Path] = {}
    for spec in args.replace:
        if "=" not in spec:
            raise ValueError(f"Invalid --replace format (expected TAG=PATH): {spec!r}")
        tag, p = spec.split("=", 1)
        tag = tag.strip().upper()
        if tag in UBOOT_TAGS and not args.allow_uboot:
            raise ValueError(f"Refusing to patch {tag} (U-Boot) without --allow-uboot safety override!")
        replacements[tag] = Path(p)

    new_segs: list[tuple[str, bytes, int, int]] = []
    matched_tags: set[str] = set()
    for tag, rel_off, size, flags, seg_bt, _crc in base_segs:
        if tag in replacements:
            data = replacements[tag].read_bytes()
            matched_tags.add(tag)
        else:
            data = base_payload[rel_off : rel_off + size]
        new_segs.append((tag, data, flags, seg_bt))

    unknown = set(replacements) - matched_tags
    if unknown:
        raise ValueError(f"Replacement tag(s) not present in base .tdf: {sorted(unknown)}")

    out_bytes = rebuild_tdf(base_hdr, new_segs, build_tag=args.build_tag)
    ok, lines = verify_tdf_bytes(out_bytes)
    assert ok, "Internal verification failed on newly patched .tdf!"
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_bytes)
    print(f"Patched {sorted(matched_tags)} ({len(out_bytes):,} bytes) -> {out_path}")
    print("\n".join(lines))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Verify, repack, or patch Drobo 5N .tdf (TDIH) firmware images.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pv = sub.add_parser("verify", help="Verify all CRCs and flashCheckSignature on a .tdf file")
    pv.add_argument("tdf", help="Path to .tdf firmware file")
    pv.set_defaults(func=_cmd_verify)

    pp = sub.add_parser("pack", help="Repack unpacked segment binaries into a signed .tdf using a base header")
    pp.add_argument("--base", required=True, help="Reference official .tdf providing the base 556-byte TDIH header")
    pp.add_argument("--from-dir", required=True, help="Directory of unpacked binaries (vxWorks, runesa.vxe, LxImage, rootfs.jffs2)")
    pp.add_argument("--out", required=True, help="Output .tdf file path")
    pp.add_argument("--build-tag", type=lambda x: int(x, 0), default=None, help="Optional override build_tag (hex or int)")
    pp.set_defaults(func=_cmd_pack)

    pt = sub.add_parser("patch", help="Replace one or more segments inside a base .tdf and re-sign")
    pt.add_argument("--base", required=True, help="Reference official .tdf file")
    pt.add_argument("--replace", action="append", required=True, help="Segment replacement TAG=PATH (e.g. LXFS=custom_rootfs.jffs2)")
    pt.add_argument("--out", required=True, help="Output .tdf file path")
    pt.add_argument("--build-tag", type=lambda x: int(x, 0), default=None, help="Optional override build_tag (hex or int)")
    pt.add_argument("--allow-uboot", action="store_true", help="Explicitly allow replacing UBSW (U-Boot) — dangerous!")
    pt.set_defaults(func=_cmd_patch)

    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
