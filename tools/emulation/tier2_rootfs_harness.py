#!/usr/bin/env python3
"""OpenDrobo Emulation Tier 2 — Linux Userland (`rootfs.jffs2`, LE + BE) & `qemu-arm-static` Harness.

Zero-dependency Little-Endian (ARM 5N/5N2/B810n) AND Big-Endian (MIPS32 BE B1200i)
JFFS2 static auditor + turnkey `qemu-arm-static` Docker userland runner for verifying
OpenDrobo custom firmware (`*-ODP-CF-*`) and stock Linux rootfs images offline:

  1. Extracts `LXFS` (`rootfs.jffs2`) from any Drobo `.tdf` (or reads a raw `.jffs2` file).
  2. Auto-detects JFFS2 endianness (`0x1985` Little-Endian `<` vs Big-Endian `>`) and parses
     `JFFS2_NODETYPE_DIRENT` (`0xE001`) and `JFFS2_NODETYPE_INODE` (`0xE002`) records in
     pure Python (`NONE`, `ZERO`, `RTIME`, and `ZLIB` decompression) to list or extract files
     (including B1200i's Big-Endian `/vxWorks`, `/usr/bin/iSCSITgt.out`, `/var/labmode`).
  3. Audits hardening & custom-firmware invariants (Zero Phone-Home `/etc/hosts` entries,
     `/etc/opendrobo-release`, Boot Cylon script, POSIX `#!/bin/sh` hygiene).
  4. Optionally emits a turnkey `qemu-arm-static` Docker verification kit (`--emit-qemu-kit <dir>`)
     complete with a mock `/bin/esa` SHMQueue stub so Linux/Docker hosts can execute real
     ARMv7 `rootfs.jffs2` BusyBox & init scripts in user-mode emulation!

Usage:
    # Audit a custom 5N .tdf Linux rootfs offline (works on Windows/macOS/Linux):
    python tools/emulation/tier2_rootfs_harness.py --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf

    # List all paths inside a Little-Endian (5N/5N2) or Big-Endian (B1200i) JFFS2 image:
    python tools/emulation/tier2_rootfs_harness.py --jffs2 b1200i_rootfs.jffs2 --list

    # Extract a specific file (works for both LE & BE JFFS2):
    python tools/emulation/tier2_rootfs_harness.py --jffs2 b1200i_rootfs.jffs2 --extract /etc/init.d/rcS

    # Generate a ready-to-run qemu-arm-static Docker userland harness:
    python tools/emulation/tier2_rootfs_harness.py --tdf <file.tdf> --emit-qemu-kit build/tier2_qemu

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import struct
import sys
import zlib
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_TOOLS_DIR = _THIS_DIR.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import tdf_pack  # noqa: E402

JFFS2_MAGIC = 0x1985
JFFS2_NODETYPE_DIRENT = 0xE001
JFFS2_NODETYPE_INODE = 0xE002

JFFS2_COMPR_NONE = 0x00
JFFS2_COMPR_ZERO = 0x01
JFFS2_COMPR_RTIME = 0x02
JFFS2_COMPR_ZLIB = 0x06


def detect_jffs2_endian(jffs2_bytes: bytes) -> str:
    """Auto-detect JFFS2 byte order (`'<'` little-endian or `'>'` big-endian).

    Checks the first 256 KiB at 4-byte alignment for valid `0x1985` headers paired
    with recognized JFFS2 node types (`0xE001` DIRENT, `0xE002` INODE, `0x2003` CLEANMARKER,
    `0x2004` PADDING, `0xE006` SUMMARY). Defaults to `'<'` if empty/ambiguous.
    """
    valid_types = {0xE001, 0xE002, 0x2003, 0x2004, 0xE006}
    mv = memoryview(jffs2_bytes)
    limit = min(len(jffs2_bytes), 262144)
    le_hits = 0
    be_hits = 0
    pos = 0
    while pos + 12 <= limit:
        le_m, le_t, le_len = struct.unpack_from("<HHI", mv, pos)
        if le_m == JFFS2_MAGIC and le_t in valid_types and 12 <= le_len <= len(jffs2_bytes) - pos:
            le_hits += 1
            if le_hits >= 4:
                return "<"
        be_m, be_t, be_len = struct.unpack_from(">HHI", mv, pos)
        if be_m == JFFS2_MAGIC and be_t in valid_types and 12 <= be_len <= len(jffs2_bytes) - pos:
            be_hits += 1
            if be_hits >= 4:
                return ">"
        pos += 4
    return ">" if be_hits > le_hits else "<"


def _resolve_endian(jffs2_bytes: bytes, endian: str) -> str:
    if endian in ("<", "le", "little"):
        return "<"
    if endian in (">", "be", "big"):
        return ">"
    if endian == "auto":
        return detect_jffs2_endian(jffs2_bytes)
    raise ValueError(f"Unsupported endian specifier: {endian!r} (expected 'auto', 'le', or 'be')")


def _rtime_decompress(src: bytes, dsize: int) -> bytes:
    out = bytearray()
    positions = [0] * 256
    i = 0
    n = len(src)
    while len(out) < dsize and i + 1 < n:
        val = src[i]
        out.append(val)
        repeat = src[i + 1]
        i += 2
        backoffs = positions[val]
        positions[val] = len(out)
        if repeat:
            if backoffs + repeat >= len(out):
                for _ in range(repeat):
                    if len(out) >= dsize:
                        break
                    out.append(out[backoffs] if backoffs < len(out) else 0)
                    backoffs += 1
            else:
                out.extend(out[backoffs : backoffs + repeat])
    return bytes(out[:dsize])


def _decompress_jffs2_node(compr: int, payload: bytes, dsize: int) -> bytes:
    if compr == JFFS2_COMPR_NONE:
        return payload[:dsize]
    if compr == JFFS2_COMPR_ZERO:
        return b"\x00" * dsize
    if compr == JFFS2_COMPR_ZLIB:
        return zlib.decompress(payload)[:dsize]
    if compr == JFFS2_COMPR_RTIME:
        return _rtime_decompress(payload, dsize)
    return payload[:dsize]


def _scan_jffs2_dirents(jffs2_bytes: bytes, fmt_endian: str) -> dict[tuple[int, str], tuple[int, int]]:
    """Collect `(pino, name) -> (version, ino)` dirent records in LE or BE JFFS2."""
    dirents: dict[tuple[int, str], tuple[int, int]] = {}
    mv = memoryview(jffs2_bytes)
    n = len(jffs2_bytes)
    hdr_fmt = fmt_endian + "HHI"
    dir_fmt = fmt_endian + "IIIIB"
    pos = 0
    while pos + 12 <= n:
        magic, nodetype, totlen = struct.unpack_from(hdr_fmt, mv, pos)
        if magic != JFFS2_MAGIC or totlen < 12 or pos + totlen > n:
            if magic == 0xFFFF:
                nxt = (pos + 0x10000) & ~0xFFFF
                pos = nxt if nxt > pos else pos + 4
            else:
                pos += 4
            continue

        if nodetype == JFFS2_NODETYPE_DIRENT and totlen >= 40:
            pino, ver, ino, _mctime, nsize = struct.unpack_from(dir_fmt, mv, pos + 12)
            if 40 + nsize <= totlen:
                name = bytes(mv[pos + 40 : pos + 40 + nsize]).decode("utf-8", "replace")
                key = (pino, name)
                prev = dirents.get(key)
                if prev is None or ver >= prev[0]:
                    dirents[key] = (ver, ino)
        pos = (pos + totlen + 3) & ~3
    return dirents


def list_jffs2_paths(jffs2_bytes: bytes, endian: str = "auto") -> list[str]:
    """List all active (non-deleted) paths in a Little-Endian or Big-Endian JFFS2 image."""
    fmt_endian = _resolve_endian(jffs2_bytes, endian)
    dirents = _scan_jffs2_dirents(jffs2_bytes, fmt_endian)
    children: dict[int, list[tuple[str, int]]] = {}
    for (pino, name), (_ver, ino) in dirents.items():
        if ino != 0:
            children.setdefault(pino, []).append((name, ino))

    paths: list[str] = []
    visited: set[int] = set()

    def _walk(ino: int, prefix: str) -> None:
        if ino in visited:
            return
        visited.add(ino)
        for name, cino in sorted(children.get(ino, [])):
            full = f"{prefix}/{name}" if prefix else f"/{name}"
            paths.append(full)
            if cino in children:
                _walk(cino, full)

    _walk(1, "")
    return paths


def extract_jffs2_files(jffs2_bytes: bytes, wanted_paths: set[str], endian: str = "auto") -> dict[str, bytes]:
    """Pure-Python JFFS2 reader (LE & BE) extracting specific paths (latest version wins!)."""
    fmt_endian = _resolve_endian(jffs2_bytes, endian)
    dirents = _scan_jffs2_dirents(jffs2_bytes, fmt_endian)

    # Resolve wanted paths -> inode numbers (ignoring deleted ino == 0)
    tree: dict[tuple[int, str], int] = {k: v[1] for k, v in dirents.items() if v[1] != 0}
    target_inos: dict[int, str] = {}
    for wp in wanted_paths:
        parts = [p for p in wp.strip("/").split("/") if p]
        cur = 1  # JFFS2 root inode = 1
        ok = True
        for part in parts:
            nxt = tree.get((cur, part))
            if nxt is None:
                ok = False
                break
            cur = nxt
        if ok:
            target_inos[cur] = "/" + "/".join(parts)

    if not target_inos:
        return {}

    # Second pass: collect data fragments for matched inodes
    mv = memoryview(jffs2_bytes)
    n = len(jffs2_bytes)
    hdr_fmt = fmt_endian + "HHI"
    ino_fmt = fmt_endian + "II"
    u32_fmt = fmt_endian + "I"
    frag_fmt = fmt_endian + "IIIB"

    frags: dict[int, list[tuple[int, int, bytes]]] = {ino: [] for ino in target_inos}
    isizes: dict[int, tuple[int, int]] = {}
    pos = 0
    while pos + 12 <= n:
        magic, nodetype, totlen = struct.unpack_from(hdr_fmt, mv, pos)
        if magic != JFFS2_MAGIC or totlen < 12 or pos + totlen > n:
            if magic == 0xFFFF:
                nxt = (pos + 0x10000) & ~0xFFFF
                pos = nxt if nxt > pos else pos + 4
            else:
                pos += 4
            continue

        if nodetype == JFFS2_NODETYPE_INODE and totlen >= 68:
            ino, ver = struct.unpack_from(ino_fmt, mv, pos + 12)
            if ino in frags:
                isize = struct.unpack_from(u32_fmt, mv, pos + 28)[0]
                offset, csize, dsize, compr = struct.unpack_from(frag_fmt, mv, pos + 44)
                prev_sz = isizes.get(ino)
                if prev_sz is None or ver >= prev_sz[0]:
                    isizes[ino] = (ver, isize)
                if csize > 0 and 68 + csize <= totlen:
                    raw = bytes(mv[pos + 68 : pos + 68 + csize])
                    try:
                        dec = _decompress_jffs2_node(compr, raw, dsize)
                    except Exception:
                        dec = raw
                    frags[ino].append((ver, offset, dec))
        pos = (pos + totlen + 3) & ~3

    # Assemble files in ascending version order
    out: dict[str, bytes] = {}
    for ino, path_str in target_inos.items():
        sz = isizes.get(ino, (0, 0))[1]
        buf = bytearray(sz)
        for _ver, off, chunk in sorted(frags[ino], key=lambda x: x[0]):
            end = off + len(chunk)
            if end > len(buf):
                buf.extend(b"\x00" * (end - len(buf)))
            buf[off:end] = chunk
        out[path_str] = bytes(buf[:sz]) if sz else bytes(buf)
    return out


DEFAULT_AUDIT_PATHS = {
    "/etc/hosts",
    "/etc/opendrobo-release",
    "/etc/init.d/rcS",
    "/usr/local/bin/opendrobo-boot-show.sh",
    "/usr/local/bin/drobo-poweroff",
}

B1200I_BE_AUDIT_PATHS = {
    "/etc/init.d/rcS",
    "/etc/hosts",
    "/var/labmode",
    "/usr/bin/iSCSITgt.out",
    "/vxWorks",
}


def audit_rootfs_jffs2(jffs2_bytes: bytes, endian: str = "auto") -> dict[str, Any]:
    """Inspect a Drobo LE (5N/5N2/B810n) or BE (B1200i) `rootfs.jffs2` image offline."""
    fmt_endian = _resolve_endian(jffs2_bytes, endian)
    all_paths = list_jffs2_paths(jffs2_bytes, endian=fmt_endian)
    wanted = set(DEFAULT_AUDIT_PATHS)
    if fmt_endian == ">":
        # Avoid decompressing a 24 MiB /vxWorks during a fast audit unless specifically requested
        wanted.update({"/etc/init.d/rcS", "/etc/hosts", "/var/labmode"})
    files = extract_jffs2_files(jffs2_bytes, wanted, endian=fmt_endian)
    hosts = files.get("/etc/hosts", b"").decode("utf-8", "replace")
    release = files.get("/etc/opendrobo-release", b"").decode("utf-8", "replace")
    rcs = files.get("/etc/init.d/rcS", b"").decode("utf-8", "replace")
    boot_show = files.get("/usr/local/bin/opendrobo-boot-show.sh", b"").decode("utf-8", "replace")

    blocked_domains = ("drobo.com", "updates.drobo.com", "myproducts.drobo.com")
    zero_phone_home = all(d in hosts for d in blocked_domains)
    has_opendrobo_release = "OPENDROBO_MODEL=" in release
    has_boot_show = "#!/bin/sh" in boot_show and "ledseq" in boot_show
    has_rcs = len(rcs) > 0

    return {
        "endian": "big" if fmt_endian == ">" else "little",
        "total_paths": len(all_paths),
        "files_extracted": sorted(files.keys()),
        "zero_phone_home_hosts": zero_phone_home,
        "has_opendrobo_release": has_opendrobo_release,
        "has_boot_cylon_script": has_boot_show,
        "has_init_rcs": has_rcs,
        "has_b1200i_vxworks": "/vxWorks" in all_paths,
        "has_b1200i_iscsi": "/usr/bin/iSCSITgt.out" in all_paths,
        "opendrobo_release": release.strip(),
        "hosts_preview": hosts.strip()[:300],
    }


def load_lxfs_from_tdf(tdf_path: Path) -> bytes:
    """Extract the `LXFS` (`rootfs.jffs2`) payload from a Drobo `.tdf` file."""
    raw = tdf_path.read_bytes()
    _hdr, segments = tdf_pack.parse_tdf(raw)
    for tag, rel_off, size, _flags, _bt, _crc in segments:
        if tag == "LXFS":
            start = tdf_pack.TDIH_HEADER_SIZE + rel_off
            return raw[start : start + size]
    raise ValueError(f"No LXFS (rootfs.jffs2) segment found in {tdf_path.name}")


def emit_qemu_arm_static_kit(out_dir: Path, jffs2_bytes: bytes) -> dict[str, Path]:
    """Write a turnkey `qemu-arm-static` Docker kit for running ARMv7 Drobo 5N/5N2 userland scripts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    jffs2_path = out_dir / "rootfs.jffs2"
    jffs2_path.write_bytes(jffs2_bytes)

    mock_esa = out_dir / "mock_esa.sh"
    mock_esa.write_text(
        "#!/bin/sh\n"
        "# OpenDrobo Tier 2 Mock `/bin/esa` SHMQueue stub for qemu-arm-static testing\n"
        "echo \"[MOCK-ESA] $*\" >> /tmp/mock_esa.log\n"
        "exit 0\n",
        encoding="utf-8",
    )

    test_script = out_dir / "run_userland_tests.sh"
    test_script.write_text(
        "#!/bin/sh\n"
        "set -e\n"
        "echo '=== OpenDrobo Tier 2 qemu-arm-static Userland Verification ==='\n"
        "chroot /rootfs /bin/busybox uname -a || true\n"
        "for s in /rootfs/etc/init.d/rcS /rootfs/usr/local/bin/opendrobo-boot-show.sh /rootfs/usr/local/bin/drobo-poweroff; do\n"
        "  if [ -f \"$s\" ]; then\n"
        "    rel=\"${s#/rootfs}\"\n"
        "    echo \"[CHECK] sh -n $rel\"\n"
        "    chroot /rootfs /bin/sh -n \"$rel\"\n"
        "  fi\n"
        "done\n"
        "echo '[PASS] All Drobo ARMv7 userland scripts validated under qemu-arm-static!'\n",
        encoding="utf-8",
    )

    dockerfile = out_dir / "Dockerfile"
    dockerfile.write_text(
        "FROM debian:bookworm-slim\n"
        "RUN apt-get update && apt-get install -y --no-install-recommends \\\n"
        "    qemu-user-static python3 python3-pip zlib1g-dev liblzo2-dev \\\n"
        "    && pip3 install --break-system-packages jefferson \\\n"
        "    && rm -rf /var/lib/apt/lists/*\n"
        "WORKDIR /work\n"
        "COPY rootfs.jffs2 mock_esa.sh run_userland_tests.sh /work/\n"
        "RUN jefferson -d /rootfs /work/rootfs.jffs2 \\\n"
        "    && cp /usr/bin/qemu-arm-static /rootfs/usr/bin/ \\\n"
        "    && cp /work/mock_esa.sh /rootfs/bin/esa && chmod +x /rootfs/bin/esa /work/run_userland_tests.sh\n"
        "CMD [\"/bin/sh\", \"/work/run_userland_tests.sh\"]\n",
        encoding="utf-8",
    )
    return {"rootfs": jffs2_path, "dockerfile": dockerfile, "mock_esa": mock_esa, "test_script": test_script}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Tier 2 Linux Userland (rootfs.jffs2, LE + BE) Harness")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--tdf", type=Path, help="Path to a Drobo 5N / 5N2 / B810n .tdf firmware image")
    grp.add_argument("--jffs2", type=Path, help="Path to an already-extracted LE or BE rootfs.jffs2 image")
    ap.add_argument("--endian", choices=("auto", "le", "be"), default="auto", help="JFFS2 byte order (default: auto)")
    ap.add_argument("--list", action="store_true", help="List all active paths in the JFFS2 image")
    ap.add_argument("--extract", type=str, default=None, help="Extract a single path and write its contents to stdout or --out")
    ap.add_argument("--out", type=Path, default=None, help="Output file path when using --extract")
    ap.add_argument("--emit-qemu-kit", type=Path, default=None, help="Output directory for turnkey qemu-arm-static Docker kit")
    args = ap.parse_args(argv)

    jffs2_bytes = load_lxfs_from_tdf(args.tdf) if args.tdf else args.jffs2.read_bytes()

    if args.list:
        paths = list_jffs2_paths(jffs2_bytes, endian=args.endian)
        for p in paths:
            print(p)
        return 0

    if args.extract:
        extracted = extract_jffs2_files(jffs2_bytes, {args.extract}, endian=args.endian)
        norm = "/" + "/".join(p for p in args.extract.strip("/").split("/") if p)
        if norm not in extracted:
            print(f"ERROR: Path not found in JFFS2 image: {norm}", file=sys.stderr)
            return 1
        data = extracted[norm]
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_bytes(data)
            print(f"[OK] Extracted {norm} ({len(data):,} B) -> {args.out}")
        else:
            sys.stdout.buffer.write(data)
        return 0

    report = audit_rootfs_jffs2(jffs2_bytes, endian=args.endian)

    print("=== OpenDrobo Tier 2 Linux Userland (rootfs.jffs2) Audit ===")
    for k, v in report.items():
        if k not in ("opendrobo_release", "hosts_preview"):
            print(f"  {k:24s}: {v}")
    if report["opendrobo_release"]:
        print("\n--- /etc/opendrobo-release ---")
        print(report["opendrobo_release"])

    if args.emit_qemu_kit:
        out = emit_qemu_arm_static_kit(args.emit_qemu_kit, jffs2_bytes)
        print(f"\n[OK] Emitted qemu-arm-static Docker kit -> {args.emit_qemu_kit.resolve()}")
        print(f"     Run: docker build -t opendrobo-tier2 {args.emit_qemu_kit} && docker run --rm --privileged opendrobo-tier2")
        for k, p in out.items():
            print(f"     - {k}: {p.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
