#!/usr/bin/env python3
"""OpenDrobo B800fs (`FW 2.1.8` / `Fugitoid`) Safe `LXFS`-Only Hardened Custom `.tdf` Builder.

Builds a strictly `LXFS`-only hardened custom firmware image (`B800FS-ODP-CF-SSH+HARDENED.tdf`)
from an unmodified stock Drobo B800fs `2.1.8` `.tdf` or `.tdz` / `.zip` archive:

  - `LXKI` (`Linux 2.6.22.18` kernel)      -> 100% bit-for-bit UNCHANGED from stock `2.1.8`
  - `VXIM` (`VxWorks 6.3` + `MSP430F2132`) -> 100% bit-for-bit UNCHANGED from stock `2.1.8`
    (ZERO risk to the onboard `MSP430F2132` PMU `Failsafe_v2` CRC!)
  - `LXFS` (`21 MiB` JFFS2 rootfs)         -> Appends clean JFFS2 v2 log-structured nodes
    into the trailing 39 empty cleanmarked 128 KiB Spansion eraseblocks (`EB #129..#167`,
    `0x01020000+`), leaving all 620 stock files, `/dev/*` nodes, and permissions untouched!
  - Preserves exact B800fs Spansion NOR flash-aligned segment offsets (`LXKI @ 0x00000000`
    0xFF-padded to `3 MiB`, `LXFS @ 0x00300000` exact `21 MiB`, `VXIM @ 0x01800000`) and
    re-signs the 556-byte `TDIH v5` header (`imageKey = 0x18812005`, IEEE CRC-32).

What `B800FS-ODP-CF-SSH+HARDENED` adds to `LXFS`:
  1. `/etc/opendrobo-release`   — OpenDrobo build provenance & hardening flags
  2. `/etc/hosts`               — Zero Phone-Home sinkhole for defunct `drobo.com` /
     `datarobotics.com` / `droboports.com` telemetry/update endpoints
  3. `/etc/init.d/rcS`          — Automatically launches built-in `/etc/init.d/enable_dropbear &`
     (persistent Dropbear `v0.52` RSA SSH on boot without needing DroboApps!)
  4. `/usr/bin/opendrobo-status`— Zero-dependency POSIX `#!/bin/sh` diagnostics command

Safety:
  - B800fs dual-bank NOR (`Image #1 @ 0xF8100000`, `Image #2 @ 0xF9DC0000`) automatically
    falls back to the stock bank if `bootFailureCount` trips.
  - Zero-dependency pure Python (runs identically on Windows, macOS, and Linux!).

Usage:
  python tools/build_b800fs_custom_tdf.py --base Drobo-B800fs-ProFS-firmware-2.1.8.zip --out B800FS-ODP-CF-SSH+HARDENED.tdf
  python tools/build_b800fs_custom_tdf.py --verify B800FS-ODP-CF-SSH+HARDENED.tdf

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import hashlib
import io
import stat
import struct
import sys
import time
import zipfile
import zlib
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
for _p in (str(_REPO_ROOT), str(_TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import tdf_pack  # noqa: E402
from tools.emulation.tier2_rootfs_harness import (  # noqa: E402
    JFFS2_COMPR_NONE,
    JFFS2_MAGIC,
    JFFS2_NODETYPE_DIRENT,
    JFFS2_NODETYPE_INODE,
    _scan_jffs2_dirents,
    extract_jffs2_files,
)

B800FS_ERASEBLOCK = 0x20000  # 128 KiB Spansion S29GL512P11TFI01
B800FS_LXFS_OFFSET = 0x00300000  # 3 MiB (mtd0 kernel = 3m@1m)
B800FS_LXFS_SIZE = 0x01500000    # 21 MiB (mtd1 root_fs = 21m@4m)
B800FS_VXIM_OFFSET = 0x01800000  # 24 MiB (3m + 21m)
B800FS_CLEANMARKER_LEN = 24      # 0x1985 0x2005 totlen=0x18

MODEL_METADATA: dict[str, dict[str, str]] = {
    "b800fs": {
        "variant": "B800FS-ODP-CF-SSH+HARDENED",
        "model": "Drobo B800fs / ProFS (Fugitoid, MV78200)",
        "firmware": "2.1.8 [7.38.78171]",
        "status_title": "OpenDrobo B800fs Status",
        "daemon_grep": "dropbear|nasd-fugi|smbd",
    },
    "fs": {
        "variant": "FS-ODP-CF-SSH+HARDENED",
        "model": "Drobo FS (DroboNAS, MV78100)",
        "firmware": "1.2.7 [7.2.46]",
        "status_title": "OpenDrobo FS Status",
        "daemon_grep": "dropbear|nasd|smbd",
    },
}


def make_release_content(model: str = "b800fs") -> bytes:
    meta = MODEL_METADATA[model]
    return (
        f"OPENDROBO_VARIANT={meta['variant']}\n"
        f"OPENDROBO_BASE_MODEL={meta['model']}\n"
        f"OPENDROBO_BASE_FIRMWARE={meta['firmware']}\n"
        "OPENDROBO_HARDENED_NO_PHONE_HOME=1\n"
        "OPENDROBO_SSH_PERSISTENT=1\n"
        "OPENDROBO_LXKI_STOCK=1\n"
        "OPENDROBO_VXIM_STOCK=1\n"
        "OPENDROBO_PMU_TOUCHED=0\n"
    ).encode("ascii")


def make_status_sh(model: str = "b800fs") -> bytes:
    meta = MODEL_METADATA[model]
    return (
        "#!/bin/sh\n"
        f"# OpenDroboProject {model.upper()} Status Helper (POSIX BusyBox ash)\n"
        f"echo \"=== {meta['status_title']} ===\"\n"
        "if [ -f /etc/opendrobo-release ]; then cat /etc/opendrobo-release; fi\n"
        "echo \"Kernel : $(uname -a)\"\n"
        "echo \"Uptime : $(uptime)\"\n"
        "echo \"MTD    :\"\n"
        "cat /proc/mtd 2>/dev/null || true\n"
        "echo \"Daemons:\"\n"
        f"ps | grep -E '{meta['daemon_grep']}' | grep -v grep || true\n"
    ).encode("ascii")


OPENDROBO_RELEASE_CONTENT = make_release_content("b800fs")

HARDENED_HOSTS_CONTENT = (
    "127.0.0.1\tlocalhost\n"
    "# OpenDroboProject Zero Phone-Home sinkhole (defunct Drobo telemetry/update domains)\n"
    "127.0.0.1\tdrobo.com www.drobo.com updates.drobo.com\n"
    "127.0.0.1\tanalytics.drobo.com mydrobo.com myproducts.drobo.com\n"
    "127.0.0.1\tdatarobotics.com www.datarobotics.com updates.datarobotics.com\n"
    "127.0.0.1\tdroboports.com droboapps.drobo.com\n"
).encode("ascii")

OPENDROBO_STATUS_SH = make_status_sh("b800fs")

RCS_OPENDROBO_SNIPPET = (
    "\n# --- OpenDroboProject B800FS-ODP-CF-SSH+HARDENED ---\n"
    "# Enable persistent Dropbear v0.52 RSA SSH on every boot\n"
    "if [ -x /etc/init.d/enable_dropbear ]; then\n"
    "  /etc/init.d/enable_dropbear &\n"
    "fi\n"
)


def jffs2_crc32(data: bytes) -> int:
    """Exact Linux kernel JFFS2 CRC-32 (`crc32(0, buf, len)`)."""
    return (zlib.crc32(data, 0xFFFFFFFF) ^ 0xFFFFFFFF) & 0xFFFFFFFF


def _pack_jffs2_dirent(pino: int, version: int, ino: int, name: str, dtype: int, mctime: int) -> bytes:
    nb = name.encode("utf-8")
    nsize = len(nb)
    totlen = 40 + nsize
    hdr8 = struct.pack("<HHI", JFFS2_MAGIC, JFFS2_NODETYPE_DIRENT, totlen)
    hdr_crc = jffs2_crc32(hdr8)
    body = struct.pack("<IIIIB3x", pino, version, ino, mctime, nsize)
    # Patch dtype byte at offset 29 (byte index 17 in body, right after nsize!)
    body = body[:17] + bytes([dtype]) + body[18:]
    node_prefix = hdr8 + struct.pack("<I", hdr_crc) + body
    node_crc = jffs2_crc32(node_prefix)
    name_crc = jffs2_crc32(nb)
    raw = node_prefix + struct.pack("<II", node_crc, name_crc) + nb
    pad = (-len(raw)) & 3
    return raw + (b"\xff" * pad)


def _pack_jffs2_inode(
    ino: int,
    version: int,
    mode: int,
    data: bytes,
    mctime: int,
    offset: int = 0,
    isize: int | None = None,
) -> bytes:
    total_size = len(data) if isize is None else isize
    csize = len(data)
    dsize = len(data)
    totlen = 68 + csize
    hdr8 = struct.pack("<HHI", JFFS2_MAGIC, JFFS2_NODETYPE_INODE, totlen)
    hdr_crc = jffs2_crc32(hdr8)
    # struct jffs2_raw_inode fields after 12-byte common header (48 bytes before data_crc/node_crc):
    # ino(I), version(I), mode(I), uid(H), gid(H), isize(I), atime(I), mtime(I), ctime(I),
    # offset(I), csize(I), dsize(I), compr(B), usercompr(B), flags(H)
    meta = struct.pack(
        "<IIIHHIIIIIIIBBH",
        ino,
        version,
        mode,
        0,
        0,
        total_size,
        mctime,
        mctime,
        mctime,
        offset,
        csize,
        dsize,
        JFFS2_COMPR_NONE,
        0,
        0,
    )
    node_prefix = hdr8 + struct.pack("<I", hdr_crc) + meta
    data_crc = jffs2_crc32(data)
    node_crc = jffs2_crc32(node_prefix)
    raw = node_prefix + struct.pack("<II", data_crc, node_crc) + data
    pad = (-len(raw)) & 3
    return raw + (b"\xff" * pad)


def load_base_b800fs_tdf(path: Path) -> bytes:
    """Load stock B800fs `.tdf`, `.tdz`, or official `.zip` archive without mutating the source."""
    raw = path.read_bytes()
    if raw[:4] == b"PK\x03\x04":
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            for info in zf.infolist():
                low = info.filename.lower()
                if low.endswith(".tdf"):
                    return zf.read(info.filename)
                if low.endswith(".tdz"):
                    inner = zf.read(info.filename)
                    with zipfile.ZipFile(io.BytesIO(inner)) as zf2:
                        for i2 in zf2.infolist():
                            if i2.filename.lower().endswith(".tdf"):
                                return zf2.read(i2.filename)
        raise ValueError(f"No .tdf found inside archive {path}")
    return raw


def _scan_jffs2_max_ino_and_versions(jffs2_bytes: bytes) -> tuple[int, dict[int, int]]:
    """Find highest inode number and highest version per inode in LE JFFS2."""
    mv = memoryview(jffs2_bytes)
    n = len(jffs2_bytes)
    max_ino = 1
    max_ver: dict[int, int] = {}
    pos = 0
    while pos + 12 <= n:
        magic, ntype, totlen = struct.unpack_from("<HHI", mv, pos)
        if magic != JFFS2_MAGIC or totlen < 12 or pos + totlen > n:
            if magic == 0xFFFF:
                nxt = (pos + 0x10000) & ~0xFFFF
                pos = nxt if nxt > pos else pos + 4
            else:
                pos += 4
            continue
        if ntype == JFFS2_NODETYPE_INODE and totlen >= 68:
            ino, ver = struct.unpack_from("<II", mv, pos + 12)
            if ino > max_ino:
                max_ino = ino
            if ver > max_ver.get(ino, 0):
                max_ver[ino] = ver
        elif ntype == JFFS2_NODETYPE_DIRENT and totlen >= 40:
            _pino, _ver, ino = struct.unpack_from("<III", mv, pos + 12)
            if ino > max_ino:
                max_ino = ino
        pos = (pos + totlen + 3) & ~3
    return max_ino, max_ver


def append_files_to_b800fs_jffs2(
    lxfs_bytes: bytes,
    updates: list[tuple[str, bytes, int]],
    *,
    timestamp: int = 1798300000,
) -> bytes:
    """Append new or updated regular files into free cleanmarked eraseblocks of B800fs `LXFS`.

    Each item in `updates` is `(abs_path, file_bytes, unix_mode)` (e.g. `0o100644` or `0o100755`).
    All existing stock eraseblocks remain 100% untouched!
    """
    if len(lxfs_bytes) % B800FS_ERASEBLOCK != 0:
        raise ValueError(f"LXFS size {len(lxfs_bytes)} is not a multiple of 128 KiB eraseblock")

    buf = bytearray(lxfs_bytes)
    dirents = _scan_jffs2_dirents(lxfs_bytes, "<")
    tree: dict[tuple[int, str], tuple[int, int]] = dict(dirents)
    max_ino, max_ver = _scan_jffs2_max_ino_and_versions(lxfs_bytes)

    # Locate trailing empty cleanmarked eraseblocks (12B 0x2003 or 24B 0x2005 cleanmarker, rest all 0xFF)
    free_spans: list[tuple[int, int]] = []
    for i in range(len(buf) // B800FS_ERASEBLOCK):
        eb_start = i * B800FS_ERASEBLOCK
        eb_end = eb_start + B800FS_ERASEBLOCK
        cm_len = 12 if buf[eb_start : eb_start + 4] == b"\x85\x19\x03\x20" else (
            B800FS_CLEANMARKER_LEN if buf[eb_start : eb_start + 4] == b"\x85\x19\x05\x20" else 0
        )
        if cm_len and buf[eb_start + cm_len : eb_end] == b"\xff" * (B800FS_ERASEBLOCK - cm_len):
            free_spans.append((eb_start + cm_len, eb_end))

    # Fallback (e.g. Drobo 5N 30 MiB LXFS where all 240 EBs hold files): harvest trailing 0xFF slack inside EBs!
    if not free_spans:
        for i in range(len(buf) // B800FS_ERASEBLOCK - 1, -1, -1):
            eb_start = i * B800FS_ERASEBLOCK
            eb_end = eb_start + B800FS_ERASEBLOCK
            end_used = eb_end
            while end_used > eb_start and buf[end_used - 1] == 0xFF:
                end_used -= 1
            start_free = (end_used + 3) & ~3
            if eb_end - start_free >= 4096:
                free_spans.append((start_free, eb_end))
        free_spans.reverse()

    if not free_spans:
        raise RuntimeError("No free cleanmarked eraseblocks or trailing 0xFF slack available in LXFS!")

    span_idx = 0
    write_pos, span_end = free_spans[span_idx]

    def _write_node(node: bytes) -> None:
        nonlocal span_idx, write_pos, span_end
        while write_pos + len(node) > span_end:
            span_idx += 1
            if span_idx >= len(free_spans):
                raise RuntimeError("Ran out of free JFFS2 eraseblock space in LXFS!")
            write_pos, span_end = free_spans[span_idx]
        buf[write_pos : write_pos + len(node)] = node
        write_pos += len(node)

    next_ino = max_ino + 1
    for abs_path, content, mode in updates:
        parts = [p for p in abs_path.strip("/").split("/") if p]
        if not parts:
            raise ValueError(f"Invalid path: {abs_path!r}")
        parent = 1
        for dpart in parts[:-1]:
            entry = tree.get((parent, dpart))
            if entry is None or entry[1] == 0:
                raise KeyError(f"Parent directory '/{'/'.join(parts[:-1])}' not found in stock LXFS")
            parent = entry[1]

        fname = parts[-1]
        existing = tree.get((parent, fname))
        if existing is not None and existing[1] != 0:
            # Update existing file in-place via higher-version INODEs (preserves existing dirent!)
            ino = existing[1]
            ver = max_ver.get(ino, 1) + 1
        else:
            # Create new file with fresh inode + new DIRENT in parent directory
            ino = next_ino
            next_ino += 1
            dir_ver = (existing[0] + 1) if existing is not None else 1
            _write_node(_pack_jffs2_dirent(parent, dir_ver, ino, fname, 8, timestamp))  # DT_REG = 8
            tree[(parent, fname)] = (dir_ver, ino)
            ver = 1

        # Split large files into <= 4096-byte JFFS2 page chunks (Linux JFFS2 requirement!)
        chunk_sz = 4096
        if not content:
            _write_node(_pack_jffs2_inode(ino, ver, mode, b"", timestamp, offset=0, isize=0))
            ver += 1
        else:
            for off in range(0, len(content), chunk_sz):
                chunk = content[off : off + chunk_sz]
                _write_node(
                    _pack_jffs2_inode(
                        ino, ver, mode, chunk, timestamp, offset=off, isize=len(content)
                    )
                )
                ver += 1
        max_ver[ino] = ver - 1

    return bytes(buf)


def rebuild_b800fs_tdf_aligned(base_raw: bytes, new_lxfs: bytes) -> bytes:
    """Rebuild B800fs `.tdf` preserving exact Spansion NOR flash-aligned offsets (`0x0`, `0x300000`, `0x1800000`)."""
    hdr, segs = tdf_pack.parse_tdf(base_raw)
    if [s[0] for s in segs] != ["LXKI", "LXFS", "VXIM"]:
        raise ValueError(f"Unexpected B800fs segment layout: {[s[0] for s in segs]}")
    if len(new_lxfs) != B800FS_LXFS_SIZE:
        raise ValueError(f"B800fs LXFS must be exactly {B800FS_LXFS_SIZE:,} B (got {len(new_lxfs):,} B)")

    base_pay = base_raw[tdf_pack.TDIH_HEADER_SIZE :]
    lxki_tag, lxki_off, lxki_sz, lxki_flags, lxki_bt, _ = segs[0]
    lxfs_tag, lxfs_off, _lxfs_sz, lxfs_flags, lxfs_bt, _ = segs[1]
    vxim_tag, vxim_off, vxim_sz, vxim_flags, vxim_bt, _ = segs[2]

    if lxki_off != 0 or lxfs_off != B800FS_LXFS_OFFSET or vxim_off != B800FS_VXIM_OFFSET:
        raise ValueError(f"Unexpected B800fs segment offsets: {lxki_off:#x}, {lxfs_off:#x}, {vxim_off:#x}")

    lxki_data = base_pay[lxki_off : lxki_off + lxki_sz]
    gap_pad = base_pay[lxki_off + lxki_sz : lxfs_off]
    vxim_data = base_pay[vxim_off : vxim_off + vxim_sz]

    new_payload = lxki_data + gap_pad + new_lxfs + vxim_data

    new_hdr = bytearray(hdr)
    build_tag = struct.unpack_from(">I", new_hdr, 0x00C)[0]
    for idx, (tag, rel_off, data, flags, seg_bt) in enumerate(
        [
            (lxki_tag, lxki_off, lxki_data, lxki_flags, lxki_bt),
            (lxfs_tag, lxfs_off, new_lxfs, lxfs_flags, lxfs_bt),
            (vxim_tag, vxim_off, vxim_data, vxim_flags, vxim_bt),
        ]
    ):
        crc = zlib.crc32(data) & 0xFFFFFFFF
        struct.pack_into(
            ">4sIIIII",
            new_hdr,
            0x16C + idx * 24,
            tag.encode("ascii"),
            rel_off,
            len(data),
            flags,
            seg_bt,
            crc,
        )

    pay_crc = zlib.crc32(new_payload) & 0xFFFFFFFF
    hdr_sig = tdf_pack.compute_tdih_signature(build_tag, len(new_payload), pay_crc)
    struct.pack_into(">II", new_hdr, 0x02C, len(new_payload), pay_crc)
    struct.pack_into(">I", new_hdr, 0x138, hdr_sig)
    hdr_crc = tdf_pack.compute_tdih_header_crc(new_hdr)
    struct.pack_into(">I", new_hdr, 0x134, hdr_crc)
    return bytes(new_hdr) + new_payload


def build_b800fs_hardened_tdf(
    base_path: Path,
    out_path: Path,
    *,
    enable_ssh: bool = True,
    model: str = "b800fs",
) -> dict[str, object]:
    """Build and self-verify a hardened `LXFS`-only `.tdf` from stock B800fs `2.1.8` or Drobo FS `1.2.7`."""
    if model not in MODEL_METADATA:
        raise ValueError(f"Unsupported model {model!r} (choose from {sorted(MODEL_METADATA)})")
    release_content = make_release_content(model)
    status_sh = make_status_sh(model)
    base_raw = load_base_b800fs_tdf(base_path)
    ok_base, _ = tdf_pack.verify_tdf_bytes(base_raw)
    if not ok_base:
        raise ValueError(f"Base {model} .tdf failed TDIH CRC/signature check!")

    _hdr, segs = tdf_pack.parse_tdf(base_raw)
    base_pay = base_raw[tdf_pack.TDIH_HEADER_SIZE :]
    orig_lxki = base_pay[segs[0][1] : segs[0][1] + segs[0][2]]
    orig_lxfs = base_pay[segs[1][1] : segs[1][1] + segs[1][2]]
    orig_vxim = base_pay[segs[2][1] : segs[2][1] + segs[2][2]]

    extracted = extract_jffs2_files(orig_lxfs, {"/etc/init.d/rcS", "/etc/hosts"})
    if "/etc/init.d/rcS" not in extracted:
        raise RuntimeError(f"Could not extract /etc/init.d/rcS from stock {model} LXFS")

    orig_rcs = extracted["/etc/init.d/rcS"].decode("utf-8", "replace")
    new_rcs = orig_rcs
    if enable_ssh and "enable_dropbear" not in new_rcs:
        new_rcs = orig_rcs.rstrip() + "\n" + RCS_OPENDROBO_SNIPPET

    updates: list[tuple[str, bytes, int]] = [
        ("/etc/opendrobo-release", release_content, stat.S_IFREG | 0o644),
        ("/etc/hosts", HARDENED_HOSTS_CONTENT, stat.S_IFREG | 0o644),
        ("/usr/bin/opendrobo-status", status_sh, stat.S_IFREG | 0o755),
    ]
    if enable_ssh:
        updates.append(("/etc/init.d/rcS", new_rcs.encode("utf-8"), stat.S_IFREG | 0o755))

    new_lxfs = append_files_to_b800fs_jffs2(orig_lxfs, updates)
    out_raw = rebuild_b800fs_tdf_aligned(base_raw, new_lxfs)

    # Full 5-gate self-verification before writing!
    ok_out, lines = tdf_pack.verify_tdf_bytes(out_raw)
    if not ok_out:
        raise RuntimeError(f"Output {model} .tdf failed TDIH verification:\n" + "\n".join(lines))

    out_pay = out_raw[tdf_pack.TDIH_HEADER_SIZE :]
    assert out_pay[segs[0][1] : segs[0][1] + segs[0][2]] == orig_lxki, "LXKI was modified!"
    assert out_pay[segs[2][1] : segs[2][1] + segs[2][2]] == orig_vxim, "VXIM was modified!"

    check_files = extract_jffs2_files(
        new_lxfs,
        {"/etc/opendrobo-release", "/etc/hosts", "/etc/init.d/rcS", "/usr/bin/opendrobo-status"},
    )
    assert check_files.get("/etc/opendrobo-release") == release_content
    assert b"updates.drobo.com" in check_files.get("/etc/hosts", b"")
    assert MODEL_METADATA[model]["status_title"].encode("ascii") in check_files.get("/usr/bin/opendrobo-status", b"")
    if enable_ssh:
        assert b"/etc/init.d/enable_dropbear" in check_files.get("/etc/init.d/rcS", b"")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out_raw)
    return {
        "model": model,
        "variant": MODEL_METADATA[model]["variant"],
        "out_path": str(out_path),
        "size": len(out_raw),
        "sha256": hashlib.sha256(out_raw).hexdigest(),
        "lxki_sha256": hashlib.sha256(orig_lxki).hexdigest(),
        "vxim_sha256": hashlib.sha256(orig_vxim).hexdigest(),
        "lxfs_sha256": hashlib.sha256(new_lxfs).hexdigest(),
        "files_added_or_updated": [u[0] for u in updates],
    }


def verify_b800fs_tdf(tdf_path: Path) -> tuple[bool, list[str]]:
    raw = tdf_path.read_bytes()
    ok, lines = tdf_pack.verify_tdf_bytes(raw)
    if not ok:
        return False, lines
    _hdr, segs = tdf_pack.parse_tdf(raw)
    pay = raw[tdf_pack.TDIH_HEADER_SIZE :]
    lxfs = pay[segs[1][1] : segs[1][1] + segs[1][2]]
    files = extract_jffs2_files(
        lxfs,
        {"/etc/opendrobo-release", "/etc/hosts", "/etc/init.d/rcS", "/usr/bin/opendrobo-status"},
    )
    rel = files.get("/etc/opendrobo-release", b"").decode("utf-8", "replace")
    hosts = files.get("/etc/hosts", b"").decode("utf-8", "replace")
    rcs = files.get("/etc/init.d/rcS", b"").decode("utf-8", "replace")
    checks = [
        ("opendrobo-release", ("B800FS-ODP-CF-SSH+HARDENED" in rel) or ("FS-ODP-CF-SSH+HARDENED" in rel)),
        ("no-phone-home-hosts", "updates.drobo.com" in hosts),
        ("persistent-dropbear", "enable_dropbear" in rcs),
        ("opendrobo-status", "/usr/bin/opendrobo-status" in files),
    ]
    for label, passed in checks:
        lines.append(f"  LXFS check [{label}]: {'OK' if passed else 'MISSING'}")
        ok &= passed
    return ok, lines


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build/verify B800fs 2.1.8 or Drobo FS 1.2.7 safe LXFS-only hardened custom .tdf")
    ap.add_argument("--model", default="b800fs", choices=sorted(MODEL_METADATA), help="Target legacy MV78xx0 NAS model (b800fs or fs)")
    ap.add_argument("--base", type=Path, help="Stock B800fs 2.1.8 or Drobo FS 1.2.7 .tdf, .tdz, or .zip")
    ap.add_argument("--out", type=Path, help="Output custom .tdf path")
    ap.add_argument("--no-ssh", action="store_true", help="Do not auto-start Dropbear SSH in /etc/init.d/rcS")
    ap.add_argument("--verify", type=Path, help="Verify an existing B800FS-ODP-CF or FS-ODP-CF .tdf")
    args = ap.parse_args(argv)

    if args.verify:
        ok, lines = verify_b800fs_tdf(args.verify)
        print("\n".join(lines))
        return 0 if ok else 1

    if not args.base or not args.out:
        ap.error("Provide --base and --out (or --verify)")

    res = build_b800fs_hardened_tdf(args.base, args.out, enable_ssh=not args.no_ssh, model=args.model)
    print(f"[PASS] Built {res['variant']} -> {res['out_path']} ({res['size']:,} B)")
    print(f"  TDF  SHA-256: {res['sha256']}")
    print(f"  LXKI SHA-256: {res['lxki_sha256']} (100% stock)")
    print(f"  VXIM SHA-256: {res['vxim_sha256']} (100% stock, MSP430F2132 untouched)")
    print(f"  LXFS SHA-256: {res['lxfs_sha256']} (updated: {', '.join(res['files_added_or_updated'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
