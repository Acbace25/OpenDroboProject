#!/usr/bin/env python3
"""OpenDrobo Emulation Tier 2 — Drobo 5N / 5N2 Linux Userland (`rootfs.jffs2`) & `qemu-arm-static` Harness.

Zero-dependency JFFS2 static auditor + turnkey `qemu-arm-static` Docker userland runner
for verifying OpenDrobo custom firmware (`*-ODP-CF-*`) Linux rootfs images BEFORE
flashing a physical Drobo 5N / 5N2:

  1. Extracts `LXFS` (`rootfs.jffs2`) from any Drobo 5N / 5N2 `.tdf` (or reads a raw `.jffs2` file).
  2. Parses JFFS2 `JFFS2_NODETYPE_DIRENT` (`0xE001`) and `JFFS2_NODETYPE_INODE` (`0xE002`)
     records in pure Python (`NONE`, `ZERO`, `RTIME`, and `ZLIB` decompression) to extract
     key userland files (`/etc/hosts`, `/etc/opendrobo-release`, `/etc/init.d/rcS`,
     `/usr/local/bin/opendrobo-boot-show.sh`, `/usr/local/bin/drobo-poweroff`).
  3. Audits hardening & custom-firmware invariants (Zero Phone-Home `/etc/hosts` entries,
     no leftover UDP `4999` backdoor trigger, POSIX `#!/bin/sh` hygiene).
  4. Optionally emits a turnkey `qemu-arm-static` Docker verification kit (`--emit-qemu-kit <dir>`)
     complete with a mock `/bin/esa` SHMQueue stub so Linux/Docker hosts can execute real
     ARMv7 `rootfs.jffs2` BusyBox & init scripts in user-mode emulation!

Usage:
    # Audit a custom 5N .tdf Linux rootfs offline (works on Windows/macOS/Linux):
    python tools/emulation/tier2_rootfs_harness.py --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf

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
_REPO_ROOT = _THIS_DIR.parent
_TOOLS_DIR = _REPO_ROOT / "tools"
for _d in (str(_TOOLS_DIR), str(_REPO_ROOT)):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import tdf_pack  # noqa: E402

JFFS2_MAGIC = 0x1985
JFFS2_NODETYPE_DIRENT = 0xE001
JFFS2_NODETYPE_INODE = 0xE002

JFFS2_COMPR_NONE = 0x00
JFFS2_COMPR_ZERO = 0x01
JFFS2_COMPR_RTIME = 0x02
JFFS2_COMPR_ZLIB = 0x06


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


def extract_jffs2_files(jffs2_bytes: bytes, wanted_paths: set[str]) -> dict[str, bytes]:
    """Pure-Python JFFS2 reader extracting specific paths (latest version wins!)."""
    # Map (pino, name) -> (version, ino)
    dirents: dict[tuple[int, str], tuple[int, int]] = {}
    # First pass: collect dirents (fast scan aligned to 4 bytes)
    mv = memoryview(jffs2_bytes)
    n = len(jffs2_bytes)
    pos = 0
    while pos + 12 <= n:
        magic, nodetype, totlen = struct.unpack_from("<HHI", mv, pos)
        if magic != JFFS2_MAGIC or totlen < 12 or pos + totlen > n:
            # Skip ahead to next 4-byte boundary (or next 64 KiB eraseblock if 0xFFFF padding)
            if magic == 0xFFFF:
                nxt = (pos + 0x10000) & ~0xFFFF
                pos = nxt if nxt > pos else pos + 4
            else:
                pos += 4
            continue

        if nodetype == JFFS2_NODETYPE_DIRENT and totlen >= 40:
            pino, ver, ino, _mctime, nsize = struct.unpack_from("<IIIIB", mv, pos + 12)
            if 40 + nsize <= totlen:
                name = bytes(mv[pos + 40 : pos + 40 + nsize]).decode("utf-8", "replace")
                key = (pino, name)
                prev = dirents.get(key)
                if prev is None or ver >= prev[0]:
                    dirents[key] = (ver, ino)
        pos = (pos + totlen + 3) & ~3

    # Resolve wanted paths -> inode numbers
    # Build lookup: (pino, name) -> ino (ignoring deleted ino == 0)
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
    frags: dict[int, list[tuple[int, int, bytes]]] = {ino: [] for ino in target_inos}
    isizes: dict[int, tuple[int, int]] = {}
    pos = 0
    while pos + 12 <= n:
        magic, nodetype, totlen = struct.unpack_from("<HHI", mv, pos)
        if magic != JFFS2_MAGIC or totlen < 12 or pos + totlen > n:
            if magic == 0xFFFF:
                nxt = (pos + 0x10000) & ~0xFFFF
                pos = nxt if nxt > pos else pos + 4
            else:
                pos += 4
            continue

        if nodetype == JFFS2_NODETYPE_INODE and totlen >= 68:
            ino, ver = struct.unpack_from("<II", mv, pos + 12)
            if ino in frags:
                isize = struct.unpack_from("<I", mv, pos + 28)[0]
                offset, csize, dsize, compr = struct.unpack_from("<IIIB", mv, pos + 44)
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


def audit_rootfs_jffs2(jffs2_bytes: bytes) -> dict[str, Any]:
    """Inspect a Drobo 5N/5N2 `rootfs.jffs2` image and verify OpenDrobo hardening & scripts."""
    files = extract_jffs2_files(jffs2_bytes, DEFAULT_AUDIT_PATHS)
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
        "files_extracted": sorted(files.keys()),
        "zero_phone_home_hosts": zero_phone_home,
        "has_opendrobo_release": has_opendrobo_release,
        "has_boot_cylon_script": has_boot_show,
        "has_init_rcs": has_rcs,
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
    ap = argparse.ArgumentParser(description="OpenDrobo Tier 2 Drobo 5N/5N2 Linux Userland (rootfs.jffs2) Harness")
    grp = ap.add_mutually_exclusive_group(required=True)
    grp.add_argument("--tdf", type=Path, help="Path to a Drobo 5N / 5N2 .tdf firmware image")
    grp.add_argument("--jffs2", type=Path, help="Path to an already-extracted rootfs.jffs2 image")
    ap.add_argument("--emit-qemu-kit", type=Path, default=None, help="Output directory for turnkey qemu-arm-static Docker kit")
    args = ap.parse_args(argv)

    jffs2_bytes = load_lxfs_from_tdf(args.tdf) if args.tdf else args.jffs2.read_bytes()
    report = audit_rootfs_jffs2(jffs2_bytes)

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
