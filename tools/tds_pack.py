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
  python tools/tds_pack.py patch  --base v1.1.2.tds --enable-ssh --harden --universal-das --out DS-ODP-CF.tds
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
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

# Verified ARM32 patches in DroboShare v1.1.2 `usr/sbin/sledd`:
#   1. `PNPManager::buildESAID` @ VA 0x00056404..0x00056414 (foff 0x4E404..0x4E414):
#        0x00056404: ebfed238  bl strcmp ("4d10")
#        0x00056408: e1a03000  mov r3, r0
#        0x0005640c: e3530000  cmp r3, #0
#        0x00056410: 1a000059  bne 0x0005657c   <-- REJECTS any 19b9:* PID != 0000/4d10 (e.g. 5D is 19b9:3444!)
#      Patching 0x4E410 -> 0xE1A00000 (NOP) accepts ALL Data Robotics 19b9:* USB Drobo DAS models!
#   2. `PNPManager::isESA` vendor string @ VA 0x0009ABD4 (foff 0x92BD4, referenced ONLY by isESA @ 0x55A0C):
#        Stock checks case-sensitive strstr() against "TRUSTED", "trusted", "DROBO", and "drobo".
#        Live Drobo 5D silicon reports mixed-case `/sys/block/sda/device/vendor` = "Drobo   ", which failed
#        BOTH "DROBO" and "drobo"! Patching "drobo\0" -> "robo\0\0" matches "Drobo", "drobo", AND "DROBO"!
SLEDD_PID_SIG_OFF = 0x4E404
SLEDD_PID_PATCH_OFF = 0x4E410
SLEDD_PID_EXPECTED = struct.pack("<IIII", 0xEBFED238, 0xE1A03000, 0xE3530000, 0x1A000059)
ARM32_NOP = struct.pack("<I", 0xE1A00000)

SLEDD_VENDOR_DROBO_OFF = 0x92BD4
SLEDD_VENDOR_DROBO_ORIG = b"drobo\x00"
SLEDD_VENDOR_DROBO_PATCH = b"robo\x00\x00"

_ITOA64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def md5_crypt(password: str, salt: str = "odp2026a") -> str:
    """Pure-Python glibc/FreeBSD `$1$` MD5-crypt (compatible with DroboShare glibc 2.3.5)."""
    pw = password.encode("utf-8")
    sl = salt.encode("utf-8")[:8]
    ctx = hashlib.md5(pw + b"$1$" + sl)
    alt = hashlib.md5(pw + sl + pw).digest()
    for i in range(len(pw), 0, -16):
        ctx.update(alt[: min(16, i)])
    i = len(pw)
    while i:
        ctx.update(b"\x00" if (i & 1) else pw[:1])
        i >>= 1
    final = ctx.digest()
    for i in range(1000):
        c = hashlib.md5()
        c.update(pw if (i & 1) else final)
        if i % 3:
            c.update(sl)
        if i % 7:
            c.update(pw)
        c.update(final if (i & 1) else pw)
        final = c.digest()

    def _to64(v: int, n: int) -> str:
        return "".join(_ITOA64[(v >> (6 * k)) & 0x3F] for k in range(n))

    encoded = (
        _to64((final[0] << 16) | (final[6] << 8) | final[12], 4)
        + _to64((final[1] << 16) | (final[7] << 8) | final[13], 4)
        + _to64((final[2] << 16) | (final[8] << 8) | final[14], 4)
        + _to64((final[3] << 16) | (final[9] << 8) | final[15], 4)
        + _to64((final[4] << 16) | (final[10] << 8) | final[5], 4)
        + _to64(final[11], 2)
    )
    return f"$1${sl.decode('ascii')}${encoded}"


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
            m2 = tarfile.TarInfo(name)
            m2.mode = 0o644 if name.startswith("etc/") and not name.endswith(".sh") else 0o755
            m2.size = len(data)
            dst.addfile(m2, io.BytesIO(data))
    dst.close()
    return out.getvalue()


def enable_ssh_edits(tar_bytes: bytes) -> dict[str, bytes]:
    tf = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
    init = tf.extractfile("etc/init.sh").read().decode("latin-1")
    if "\n#dropbear" not in init:
        raise TdsError("etc/init.sh has no '#dropbear' line to uncomment")
    # In real DroboShare init.sh, /dev/urandom and /dev/ptmx are populated by udevstart / mdev -s
    # AFTER the stock '#dropbear' comment. Start Dropbear right after 'mdev -s' when present so
    # SSH binds reliably even on a clean first boot; fall back to uncommenting '#dropbear' otherwise.
    if "\nmdev -s\n" in init:
        patched = init.replace(
            "\nmdev -s\n",
            "\nmdev -s\n\n# OpenDrobo: start Dropbear SSH once /dev/urandom & /dev/ptmx exist\n"
            "/usr/bin/dropbear -r /etc/dropbear/dropbear_rsa_host_key\n",
            1,
        )
    else:
        patched = init.replace("\n#dropbear", "\ndropbear", 1)
    return {"etc/init.sh": patched.encode("latin-1")}


def universal_das_edits(tar_bytes: bytes) -> dict[str, bytes]:
    """Patch `usr/sbin/sledd` (`buildESAID` @ 0x4E410 + `isESA` vendor @ 0x92BD4) for ANY 19b9:* Drobo DAS!"""
    tf = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
    try:
        sledd_member = tf.extractfile("usr/sbin/sledd")
    except KeyError as exc:
        raise TdsError("usr/sbin/sledd not found inside rootfs.tar") from exc
    assert sledd_member is not None
    sledd = bytearray(sledd_member.read())
    if len(sledd) < SLEDD_VENDOR_DROBO_OFF + len(SLEDD_VENDOR_DROBO_ORIG):
        raise TdsError("usr/sbin/sledd is unexpectedly small")
    if bytes(sledd[SLEDD_PID_SIG_OFF : SLEDD_PID_SIG_OFF + 16]) != SLEDD_PID_EXPECTED:
        raise TdsError(
            "usr/sbin/sledd does not match verified v1.1.2 PNPManager::buildESAID PID-check signature at 0x4E404"
        )
    if bytes(sledd[SLEDD_VENDOR_DROBO_OFF : SLEDD_VENDOR_DROBO_OFF + 6]) != SLEDD_VENDOR_DROBO_ORIG:
        raise TdsError(
            "usr/sbin/sledd does not match verified v1.1.2 PNPManager::isESA 'drobo' string at 0x92BD4"
        )
    sledd[SLEDD_PID_PATCH_OFF : SLEDD_PID_PATCH_OFF + 4] = ARM32_NOP
    sledd[SLEDD_VENDOR_DROBO_OFF : SLEDD_VENDOR_DROBO_OFF + 6] = SLEDD_VENDOR_DROBO_PATCH
    return {"usr/sbin/sledd": bytes(sledd)}


def harden_edits(
    tar_bytes: bytes,
    *,
    root_password: str = "opendrobo",
    ssh_enabled: bool = False,
    universal_das: bool = False,
) -> dict[str, bytes]:
    """Lock empty-password `user` account, set known `root` MD5-crypt password, null-route dead Drobo domains."""
    tf = tarfile.open(fileobj=io.BytesIO(tar_bytes), mode="r:")
    passwd_txt = tf.extractfile("etc/passwd").read().decode("latin-1")
    new_hash = md5_crypt(root_password, "odp2026a")
    out_lines: list[str] = []
    for line in passwd_txt.splitlines():
        if line.startswith("root:"):
            parts = line.split(":")
            parts[1] = new_hash
            out_lines.append(":".join(parts))
        elif line.startswith("user::"):
            out_lines.append(line.replace("user::", "user:!:", 1))
        else:
            out_lines.append(line)
    hosts_bytes = (
        "127.0.0.1       localhost DroboShare\n"
        "127.0.0.1       drobo.com www.drobo.com updates.drobo.com myproducts.drobo.com reg.drobo.com\n"
        "127.0.0.1       dashboard.drobo.com ftp.drobo.com droboports.com www.droboports.com\n"
        "127.0.0.1       datarobotics.com www.datarobotics.com ssl.google-analytics.com www.google-analytics.com\n"
    ).encode("ascii")
    release_bytes = (
        "OPENDROBO_MODEL=DroboShare\n"
        "OPENDROBO_BASE=1.1.2\n"
        f"OPENDROBO_HARDENED_NO_PHONE_HOME=1\n"
        f"OPENDROBO_SSH={1 if ssh_enabled else 0}\n"
        f"OPENDROBO_UNIVERSAL_DAS={1 if universal_das else 0}\n"
    ).encode("ascii")
    pw_bytes = ("\n".join(out_lines) + "\n").encode("latin-1")
    edits = {
        "etc/passwd": pw_bytes,
        "etc/hosts": hosts_bytes,
        "etc/opendrobo-release": release_bytes,
    }
    if "etc/passwd-" in tf.getnames():
        edits["etc/passwd-"] = pw_bytes
    return edits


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
    s.add_argument("--enable-ssh", action="store_true", help="Uncomment Dropbear SSH in /etc/init.sh")
    s.add_argument("--universal-das", action="store_true", help="Patch sledd 0x4E410 to accept ANY 19b9:* Drobo DAS (5D/5D3/5C/Gen3/Mini/8D/S/Pro/Gen2/Gen1)")
    s.add_argument("--harden", action="store_true", help="Lock empty-password 'user', set root password, null-route dead Drobo domains in /etc/hosts")
    s.add_argument("--root-password", default="opendrobo", help="Root password when --harden is set (default: opendrobo)")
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
            edits: dict[str, bytes] = {}
            if a.enable_ssh:
                edits.update(enable_ssh_edits(tar))
            if a.universal_das:
                edits.update(universal_das_edits(tar))
            if a.harden:
                edits.update(
                    harden_edits(
                        tar,
                        root_password=a.root_password,
                        ssh_enabled=a.enable_ssh,
                        universal_das=a.universal_das,
                    )
                )
            if not edits:
                raise TdsError("no patch selected (try --enable-ssh, --universal-das, and/or --harden)")
            new_gz = gzip.compress(patch_tar(tar, edits), 9, mtime=0)
            a.out.parent.mkdir(parents=True, exist_ok=True)
            a.out.write_bytes(build_tds(new_gz, t.kernel, t.build, t.version)); parse_tds(a.out.read_bytes())
            print(f"wrote + re-verified {a.out} (patched {sorted(edits)})"); return 0
    except TdsError as e:
        print(f"ERROR: {e}", file=sys.stderr); return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
