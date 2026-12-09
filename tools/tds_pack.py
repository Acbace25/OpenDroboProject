#!/usr/bin/env python3
"""DroboShare `.tds` (`DSIH` v1) firmware inspector, unpacker and repacker (zero dependencies).

Container layout (verified on v1.0.1 .. v1.1.2, all big-endian, NO signature / NO checksum):
  0x000 u32 header_size (0x118)   0x004 u32 version (1)   0x008 "DSIH"
  0x00C u32 build/flags (0x22328) 0x010 u32 rootfs_size   0x014 u32 kernel_size
  0x018..0x117 reserved (all zero) 0x118..0x11F 8-byte zero pad
  0x120 rootfs (.tar.gz, rootfs_size bytes)  then Linux uImage (kernel_size bytes)

Usage:
  python tools/tds_pack.py info   v1.1.2.tds
  python tools/tds_pack.py unpack v1.1.2.tds --out outdir      (rootfs.tar.gz, rootfs.tar, uImage, kernel.bin)
  python tools/tds_pack.py pack   --rootfs rootfs.tar.gz --kernel uImage --out new.tds [--build 0x22328]
  python tools/tds_pack.py patch  --base v1.1.2.tds --enable-ssh --out ssh.tds
"""
from __future__ import annotations

import argparse
import gzip
import io
import struct
import sys
import tarfile
import zlib
from dataclasses import dataclass
from pathlib import Path

HDR_SIZE = 0x118
PAD = 8
UIMAGE_MAGIC = 0x27051956


class TdsError(Exception):
    pass


@dataclass
class Tds:
    header_size: int
    version: int
    build: int
    rootfs: bytes
    kernel: bytes
    reserved: bytes
    pad: bytes


def parse_tds(raw: bytes) -> Tds:
    if len(raw) < HDR_SIZE + PAD:
        raise TdsError("file too small for DSIH header")
    hsz, ver, magic, build, rsz, ksz = struct.unpack(">II4sIII", raw[:24])
    if magic != b"DSIH":
        raise TdsError(f"bad magic {magic!r} (expected b'DSIH')")
    if hsz != HDR_SIZE:
        raise TdsError(f"unexpected header_size 0x{hsz:x}")
    if HDR_SIZE + PAD + rsz + ksz != len(raw):
        raise TdsError(f"size mismatch: header says {HDR_SIZE + PAD + rsz + ksz}, file is {len(raw)}")
    rootfs = raw[HDR_SIZE + PAD:HDR_SIZE + PAD + rsz]
    kernel = raw[HDR_SIZE + PAD + rsz:]
    if struct.unpack(">I", kernel[:4])[0] != UIMAGE_MAGIC:
        raise TdsError("kernel is not a U-Boot uImage")
    return Tds(hsz, ver, build, rootfs, kernel, raw[24:HDR_SIZE], raw[HDR_SIZE:HDR_SIZE + PAD])


def build_tds(rootfs_gz: bytes, kernel_uimage: bytes, build: int = 0x00022328, version: int = 1) -> bytes:
    hdr = struct.pack(">II4sIII", HDR_SIZE, version, b"DSIH", build, len(rootfs_gz), len(kernel_uimage))
    return hdr + b"\x00" * (HDR_SIZE - len(hdr)) + b"\x00" * PAD + rootfs_gz + kernel_uimage


def uimage_info(k: bytes) -> dict:
    magic, hcrc, ts, size, load, ep, dcrc, os_, arch, typ, comp = struct.unpack(">IIIIIIIBBBB", k[:32])
    name = k[32:64].split(b"\x00", 1)[0].decode("ascii", "replace")
    hdr = bytearray(k[:64]); hdr[4:8] = b"\0\0\0\0"
    return {
        "name": name, "timestamp": ts, "size": size, "load": load, "entry": ep,
        "os": os_, "arch": arch, "type": typ, "comp": comp,
        "hcrc_ok": (zlib.crc32(bytes(hdr)) & 0xFFFFFFFF) == hcrc,
        "dcrc_ok": (zlib.crc32(k[64:64 + size]) & 0xFFFFFFFF) == dcrc,
    }


def fix_uimage_crcs(k: bytes) -> bytes:
    size = struct.unpack(">I", k[12:16])[0]
    body = k[64:64 + size]
    hdr = bytearray(k[:64])
    hdr[24:28] = struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    hdr[4:8] = b"\0\0\0\0"
    hdr[4:8] = struct.pack(">I", zlib.crc32(bytes(hdr)) & 0xFFFFFFFF)
    return bytes(hdr) + k[64:]


def rootfs_tar(t: Tds) -> bytes:
    return gzip.decompress(t.rootfs)


def kernel_image(t: Tds) -> bytes:
    k = t.kernel
    gz = k.find(b"\x1f\x8b\x08", 64)
    if gz < 0:
        return k[64:]
    return zlib.decompress(k[gz:], 16 + zlib.MAX_WBITS)


def patch_tar(tar_bytes: bytes, edits: dict[str, bytes]) -> bytes:
    """Replace/insert files in a POSIX tar (preserves all other members byte-for-byte semantics)."""
    src = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
    out = io.BytesIO()
    dst = tarfile.open(fileobj=out, mode="w", format=tarfile.GNU_FORMAT)
    seen = set()
    for m in src.getmembers():
        if m.name in edits:
            data = edits[m.name]
            m2 = tarfile.TarInfo(m.name)
            m2.mode, m2.uid, m2.gid, m2.mtime, m2.size = m.mode, m.uid, m.gid, m.mtime, len(data)
            dst.addfile(m2, io.BytesIO(data)); seen.add(m.name)
        else:
            dst.addfile(m, src.extractfile(m) if m.isreg() else None)
    for name, data in edits.items():
        if name not in seen:
            m2 = tarfile.TarInfo(name); m2.mode = 0o755; m2.size = len(data)
            dst.addfile(m2, io.BytesIO(data))
    dst.close()
    return out.getvalue()


def enable_ssh_edits(tar_bytes: bytes) -> dict[str, bytes]:
    tf = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
    init = tf.extractfile("etc/init.sh").read().decode("latin-1")
    if "\n#dropbear" not in init:
        raise TdsError("etc/init.sh has no '#dropbear' line to uncomment")
    return {"etc/init.sh": init.replace("\n#dropbear", "\ndropbear", 1).encode("latin-1")}


def _info(path: Path) -> int:
    t = parse_tds(path.read_bytes())
    print(f"{path.name}: DSIH v{t.version} build=0x{t.build:08x} rootfs={len(t.rootfs):,} kernel={len(t.kernel):,}")
    print(f"  reserved header bytes all zero: {not any(t.reserved)}  pad zero: {not any(t.pad)}")
    ui = uimage_info(t.kernel)
    print(f"  uImage: {ui['name']} load=0x{ui['load']:08x} ep=0x{ui['entry']:08x} hcrc_ok={ui['hcrc_ok']} dcrc_ok={ui['dcrc_ok']}")
    tar = rootfs_tar(t)
    print(f"  rootfs.tar: {len(tar):,} B, {len(tarfile.open(fileobj=io.BytesIO(tar)).getnames())} entries")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("info"); s.add_argument("tds", type=Path)
    s = sub.add_parser("unpack"); s.add_argument("tds", type=Path); s.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("pack"); s.add_argument("--rootfs", type=Path, required=True); s.add_argument("--kernel", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True); s.add_argument("--build", type=lambda x: int(x, 0), default=0x22328)
    s = sub.add_parser("patch"); s.add_argument("--base", type=Path, required=True); s.add_argument("--out", type=Path, required=True)
    s.add_argument("--enable-ssh", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "info":
            return _info(a.tds)
        if a.cmd == "unpack":
            t = parse_tds(a.tds.read_bytes()); a.out.mkdir(parents=True, exist_ok=True)
            (a.out / "rootfs.tar.gz").write_bytes(t.rootfs); (a.out / "rootfs.tar").write_bytes(rootfs_tar(t))
            (a.out / "uImage").write_bytes(t.kernel); (a.out / "kernel.bin").write_bytes(kernel_image(t))
            print(f"unpacked to {a.out}"); return 0
        if a.cmd == "pack":
            a.out.write_bytes(build_tds(a.rootfs.read_bytes(), a.kernel.read_bytes(), a.build)); print(f"wrote {a.out}"); return 0
        if a.cmd == "patch":
            t = parse_tds(a.base.read_bytes()); tar = rootfs_tar(t)
            edits = enable_ssh_edits(tar) if a.enable_ssh else {}
            if not edits:
                raise TdsError("no patch selected (try --enable-ssh)")
            new_gz = gzip.compress(patch_tar(tar, edits), 9, mtime=0)
            a.out.write_bytes(build_tds(new_gz, t.kernel, t.build, t.version)); parse_tds(a.out.read_bytes())
            print(f"wrote + re-verified {a.out}"); return 0
    except TdsError as e:
        print(f"ERROR: {e}", file=sys.stderr); return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
