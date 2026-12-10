#!/usr/bin/env python3
"""Extract exact embedded `CONFIG_IKCONFIG` (`.config`) & vermagic from Drobo NAS `.tdf` (`LXKI`)
and generate a turnkey Docker/Linux cross-compile kit for `fuse.ko`, `ntfs.ko`, and `hfsplus.ko`.

Works on official `Drobo 5N (4.2.1)`, `Drobo 5N2 (4.2.2)`, and `Drobo B810n (4.2.2)` `.tdf`
firmware packages (all share `Linux 3.2.96-3 SMP mod_unload ARMv7 ` with `CONFIG_MODULES=y`,
`CONFIG_FUSE_FS=m`, `CONFIG_NLS_UTF8=y`, and `# CONFIG_MODVERSIONS is not set`).

Usage:
    python tools/extract_nas_kernel_kit.py \
        --tdf devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
        --out-dir build/nas_ntfs_kit

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import re
import sys
import zlib
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import tdf_pack  # noqa: E402


def extract_vmlinux_and_ikconfig(tdf_bytes: bytes) -> dict[str, object]:
    """Unpack `LXKI` from a `.tdf`, decompress `vmlinux`, and extract embedded `IKCFG_ST` `.config`."""
    hdr, segs = tdf_pack.parse_tdf(tdf_bytes)
    model = hdr[0x10:0x2C].split(b"\x00", 1)[0].decode("ascii", "replace")
    payload = tdf_bytes[tdf_pack.TDIH_HEADER_SIZE :]

    lxki = None
    for tag, rel_off, size, *_ in segs:
        if tag == "LXKI":
            lxki = payload[rel_off : rel_off + size]
            break
    if lxki is None:
        raise ValueError("No LXKI Linux kernel segment found in .tdf (DAS models do not run Linux)")

    gz_off = lxki.find(b"\x1f\x8b\x08")
    if gz_off < 0:
        raise ValueError("No gzip-compressed vmlinux stream found inside LXKI")

    vmlinux = zlib.decompress(lxki[gz_off:], 16 + zlib.MAX_WBITS)
    m_ver = re.search(rb"Linux version ([^\x00\n]{10,160})", vmlinux)
    linux_banner = m_ver.group(1).decode("ascii", "replace") if m_ver else "unknown"
    m_vm = re.search(rb"([0-9]+\.[0-9]+\.[0-9]+[^\x00]{0,16} SMP mod_unload ARMv[0-9]+ )", vmlinux)
    vermagic = m_vm.group(1).decode("ascii", "replace") if m_vm else ""

    ik_pos = vmlinux.find(b"IKCFG_ST")
    if ik_pos < 0:
        raise ValueError(f"Kernel ({linux_banner}) does not contain embedded CONFIG_IKCONFIG (IKCFG_ST)")
    ik_end = vmlinux.find(b"IKCFG_ED", ik_pos)
    cfg_gz = vmlinux.find(b"\x1f\x8b\x08", ik_pos, ik_end if ik_end > 0 else len(vmlinux))
    if cfg_gz < 0:
        raise ValueError("Found IKCFG_ST marker but no gzip stream inside it")

    config_text = zlib.decompress(vmlinux[cfg_gz:], 16 + zlib.MAX_WBITS).decode("utf-8", "replace")

    def _cfg_val(key: str) -> str:
        m = re.search(rf"^{re.escape(key)}=(.*)$", config_text, re.MULTILINE)
        return m.group(1).strip() if m else "n"

    return {
        "model": model,
        "lxki_size": len(lxki),
        "vmlinux_size": len(vmlinux),
        "linux_banner": linux_banner,
        "vermagic": vermagic,
        "config_text": config_text,
        "config_lines": len(config_text.splitlines()),
        "flags": {
            "CONFIG_MODULES": _cfg_val("CONFIG_MODULES"),
            "CONFIG_MODVERSIONS": _cfg_val("CONFIG_MODVERSIONS"),
            "CONFIG_FUSE_FS": _cfg_val("CONFIG_FUSE_FS"),
            "CONFIG_BLK_DEV_NBD": _cfg_val("CONFIG_BLK_DEV_NBD"),
            "CONFIG_NLS_UTF8": _cfg_val("CONFIG_NLS_UTF8"),
            "CONFIG_NTFS_FS": _cfg_val("CONFIG_NTFS_FS"),
            "CONFIG_HFSPLUS_FS": _cfg_val("CONFIG_HFSPLUS_FS"),
        },
    }


def write_cross_compile_kit(info: dict[str, object], out_dir: Path) -> list[Path]:
    """Write extracted `.config`, `Dockerfile`, and `build_modules.sh` to `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = out_dir / "drobo_stock.config"
    cfg_path.write_text(str(info["config_text"]), encoding="utf-8")

    # Enable NTFS & HFS+ as loadable modules alongside existing FUSE_FS=m
    mod_cfg = str(info["config_text"])
    mod_cfg = mod_cfg.replace("# CONFIG_NTFS_FS is not set", "CONFIG_NTFS_FS=m")
    mod_cfg = mod_cfg.replace("# CONFIG_HFSPLUS_FS is not set", "CONFIG_HFSPLUS_FS=m")
    mod_cfg_path = out_dir / "drobo_with_ntfs_hfsplus.config"
    mod_cfg_path.write_text(mod_cfg, encoding="utf-8")

    ver_match = re.match(r"(\d+\.\d+\.\d+)(-\S+)?", str(info["linux_banner"]))
    kver = ver_match.group(1) if ver_match else "3.2.96"
    extra = ver_match.group(2) if (ver_match and ver_match.group(2)) else "-3"

    dockerfile = out_dir / "Dockerfile"
    dockerfile.write_text(
        f"""# OpenDrobo ARMv7 Kernel Module Cross-Compile Kit ({info['model']} — Linux {kver}{extra})
FROM debian:stretch-slim

RUN sed -i 's|deb.debian.org|archive.debian.org|g; s|security.debian.org|archive.debian.org|g; /stretch-updates/d' /etc/apt/sources.list && \\
    apt-get update && apt-get install -y --no-install-recommends \\
      bc build-essential ca-certificates curl gcc-arm-linux-gnueabi kmod libncurses5-dev xz-utils && \\
    rm -rf /var/lib/apt/lists/*

WORKDIR /work
COPY drobo_with_ntfs_hfsplus.config /work/.config
COPY build_modules.sh /work/build_modules.sh
RUN chmod +x /work/build_modules.sh
ENTRYPOINT ["/work/build_modules.sh"]
""",
        encoding="utf-8",
    )

    build_sh = out_dir / "build_modules.sh"
    build_sh.write_text(
        f"""#!/usr/bin/env bash
set -euo pipefail
KVER="{kver}"
EXTRA="{extra}"
mkdir -p /out
if [ ! -d "linux-${{KVER}}" ]; then
  curl -fsSL "https://cdn.kernel.org/pub/linux/kernel/v3.x/linux-${{KVER}}.tar.xz" | tar -xJ
fi
cd "linux-${{KVER}}"
cp /work/.config .config
sed -i "s/^EXTRAVERSION =.*/EXTRAVERSION = ${{EXTRA}}/" Makefile
yes "" | make ARCH=arm CROSS_COMPILE=arm-linux-gnueabi- oldconfig
make ARCH=arm CROSS_COMPILE=arm-linux-gnueabi- -j"$(nproc)" modules_prepare
make ARCH=arm CROSS_COMPILE=arm-linux-gnueabi- -j"$(nproc)" M=fs/fuse modules
make ARCH=arm CROSS_COMPILE=arm-linux-gnueabi- -j"$(nproc)" M=fs/ntfs modules
make ARCH=arm CROSS_COMPILE=arm-linux-gnueabi- -j"$(nproc)" M=fs/hfsplus modules
cp fs/fuse/fuse.ko fs/ntfs/ntfs.ko fs/hfsplus/hfsplus.ko /out/
modinfo /out/fuse.ko /out/ntfs.ko /out/hfsplus.ko | grep -E "^(filename|vermagic):"
echo "[OK] Built ARMv7 modules in /out/ (expected vermagic: {info['vermagic']})"
""",
        encoding="utf-8",
    )
    return [cfg_path, mod_cfg_path, dockerfile, build_sh]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Extract embedded IKCONFIG (.config) from Drobo 5N/5N2/B810n .tdf LXKI and generate a fuse.ko/ntfs.ko build kit."
    )
    ap.add_argument("--tdf", required=True, type=Path, help="Official Drobo NAS .tdf file (5N 4.2.1, 5N2 4.2.2, or B810n 4.2.2)")
    ap.add_argument("--out-dir", type=Path, default=None, help="Optional output folder for .config, Dockerfile & build_modules.sh")
    args = ap.parse_args(argv)

    info = extract_vmlinux_and_ikconfig(args.tdf.read_bytes())
    print(f"[OK] Model       : {info['model']}")
    print(f"     Linux Banner: {info['linux_banner']}")
    print(f"     Vermagic    : {info['vermagic']!r}")
    print(f"     vmlinux     : {info['vmlinux_size']:,} B (LXKI={info['lxki_size']:,} B, {info['config_lines']} .config lines)")
    print(f"     Key Flags   : {info['flags']}")
    if args.out_dir is not None:
        written = write_cross_compile_kit(info, args.out_dir)
        print(f"     Kit Written : {[p.name for p in written]} -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
