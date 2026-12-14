#!/usr/bin/env python3
"""OpenDrobo Hardware Bench Capture Kit Generator (`DroboShare`, `B800fs`, `5N/5N2 Native NTFS`).

Generates safe, repeatable, zero-guesswork bench capture folders and scripts for the
three remaining physical hardware bench targets on Acbace25's bench:

  1. `droboshare` — Safe `/dev/mtd*` 16 MiB NOR backup script over legacy SSH, `CON5`
     3.3 V UART0 capture guide, and Drobo 5D USB 2.0 + `ufsd.ko` live verification on
     `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` (keeping Unit #2 100% stock!).
  2. `b800fs`     — 6–8 bay BeyondRAID capture checklist (`HStripe7`/`HStripe9`/`DRStripe6`/
     `DRStripe8`/`MStripe8`), automated `PQStripe*` Reed-Solomon Q detector command,
     Stage 4A caddy verification, and teardown photo checklist.
  3. `nas-ntfs`   — Wraps `tools/extract_nas_kernel_kit.py` + on-box `insmod` / strictly
     read-only `mount -t ntfs -o ro` verification script for `5N 4.2.1` & `5N2 4.2.2`.

Usage:
    python tools/bench_capture_kit.py --target all --out-dir build/bench_kits
    python tools/bench_capture_kit.py --target droboshare --ip 192.168.0.3 --out-dir build/bench_ds

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
from pathlib import Path

SSH_LEGACY_OPTS = (
    "-o KexAlgorithms=+diffie-hellman-group1-sha1 "
    "-o HostKeyAlgorithms=+ssh-rsa "
    "-o PubkeyAcceptedAlgorithms=+ssh-rsa"
)


def generate_droboshare_kit(out_dir: Path, *, ip: str = "192.168.0.3") -> list[Path]:
    ds_dir = out_dir / "droboshare"
    ds_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    backup_sh = ds_dir / "01_backup_nor_flash.sh"
    backup_sh.write_text(
        "#!/usr/bin/env bash\n"
        "# OpenDrobo DroboShare Unit #1 — Strictly Read-Only 16 MiB NOR Flash Backup\n"
        "# Run BEFORE flashing DS-ODP-CF-SSH+UNIVERSAL_DAS.tds (keep Unit #2 100% stock!).\n"
        "set -euo pipefail\n"
        f"IP=\"${{1:-{ip}}}\"\n"
        "OUT=\"./droboshare_nor_backup_$(date +%Y%m%d_%H%M%S)\"\n"
        "mkdir -p \"$OUT\"\n"
        f"SSH=\"ssh {SSH_LEGACY_OPTS} root@$IP\"\n"
        "echo \"[1/3] Inspecting /proc/mtd and kernel version on $IP...\"\n"
        "$SSH 'uname -a; cat /proc/mtd; cat /proc/cmdline; cat /etc/opendrobo-release 2>/dev/null || true' | tee \"$OUT/system_info.txt\"\n"
        "echo \"[2/3] Dumping all MTD partitions (mtd0..mtd3) strictly read-only...\"\n"
        "for m in mtd0 mtd1 mtd2 mtd3; do\n"
        "  if $SSH \"test -e /dev/$m\"; then\n"
        "    echo \"  -> Dumping /dev/$m ...\"\n"
        "    $SSH \"dd if=/dev/$m bs=65536 2>/dev/null\" > \"$OUT/${m}.bin\"\n"
        "  fi\n"
        "done\n"
        "echo \"[3/3] Computing SHA-256 checksums...\"\n"
        "sha256sum \"$OUT\"/*.bin | tee \"$OUT/SHA256SUMS.txt\"\n"
        "echo \"[OK] NOR backup complete in $OUT!\"\n",
        encoding="utf-8",
    )
    created.append(backup_sh)

    verify_5d = ds_dir / "02_verify_universal_5d_usb.sh"
    verify_5d.write_text(
        "#!/usr/bin/env bash\n"
        "# Run AFTER flashing DS-ODP-CF-SSH+UNIVERSAL_DAS.tds and plugging Drobo 5D into DroboShare USB!\n"
        "set -euo pipefail\n"
        f"IP=\"${{1:-{ip}}}\"\n"
        f"SSH=\"ssh {SSH_LEGACY_OPTS} root@$IP\"\n"
        "echo '=== DroboShare Universal DAS Live Capture (Drobo 5D USB 2.0) ==='\n"
        "$SSH 'cat /proc/bus/usb/devices 2>/dev/null || true; echo ---; cat /proc/partitions; echo ---; mount; echo ---; dmesg | tail -n 80'\n",
        encoding="utf-8",
    )
    created.append(verify_5d)

    guide = ds_dir / "BENCH-CHECKLIST.md"
    guide.write_text(
        "# DroboShare Unit #1 Hardware Bench Checklist\n\n"
        f"- **Target IP:** `{ip}` (Unit #1; keep Unit #2 100% stock as control!)\n"
        "- **UART0 Header (`CON5`):** 3.3 V TTL only (`115200 8N1`, NEVER 5 V; GND + TX + RX — leave VCC disconnected).\n"
        "- **Step 1 (NOR Backup):** Run `01_backup_nor_flash.sh` over legacy SSH to archive `mtd0..mtd3` + SHA-256.\n"
        "- **Step 2 (Flash Universal DAS):** Flash `devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` via OpenDrobo Web Dashboard (`SSH & Firmware` tab) or `python tools/droboshare_client.py flash`.\n"
        "- **Step 3 (5D USB 2.0 Test):** Plug a test Drobo 5D (scratch drives, NOT irreplaceable data!) into DroboShare USB port, then run `02_verify_universal_5d_usb.sh` and `python tools/droboshare_client.py info " + ip + "`.\n",
        encoding="utf-8",
    )
    created.append(guide)
    return created


def generate_b800fs_kit(out_dir: Path) -> list[Path]:
    b_dir = out_dir / "b800fs"
    b_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    checklist = b_dir / "BENCH-CHECKLIST.md"
    checklist.write_text(
        "# Drobo B800fs / ProFS (8-Bay NAS, FW 2.1.8) Bench Checklist\n\n"
        "## 1. Safe Pre-Teardown & Pack Capture (6–8 Bays)\n"
        "1. Capture official Drobo Dashboard Diagnostics `.zip` before opening chassis.\n"
        "2. Populate **6, 7, and 8 scratch drives** in SDR & DDR modes, copy known-SHA256 test files, and cleanly shut down.\n"
        "3. Clone all bays read-only on Windows:\n"
        "   ```powershell\n"
        "   py tools/dump_drobo_disks.py --list\n"
        "   py tools/dump_drobo_disks.py --auto --dest D:\\B800fsDump\n"
        "   ```\n"
        "4. Inspect zone geometries & check whether real 8-bay hardware emits `PQStripe*` Reed-Solomon Q:\n"
        "   ```powershell\n"
        "   py -m beyondraid.recovery inspect D:\\B800fsDump\\*.img\n"
        "   py tools/virtual_drobo.py --legacy-disks D:\\B800fsDump\\*.img --nbd-port 10809\n"
        "   ```\n\n"
        "## 2. Physical Teardown & Photography Targets\n"
        "- Mainboard top/bottom macro photos (identify SoC, NAND/NOR flash, RAM, SATA controllers, and PMU/MCU chip!).\n"
        "- Internal battery pack label & voltage measurement.\n"
        "- UART0/UART1 headers (measure pin voltages with multimeter before attaching 3.3 V USB-TTL adapter).\n"
        "- Strip all EXIF GPS/device metadata before committing photos to `devices/drobo-b800fs/photos/`.\n",
        encoding="utf-8",
    )
    created.append(checklist)
    return created


def generate_nas_ntfs_kit(out_dir: Path, *, ip: str = "192.168.0.21") -> list[Path]:
    n_dir = out_dir / "nas_native_ntfs"
    n_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []

    test_sh = n_dir / "verify_onbox_ntfs_ro.sh"
    test_sh.write_text(
        "#!/bin/sh\n"
        "# Run on a SuperCompatible Drobo 5N/5N2 (Linux 3.2.96-3) AFTER cross-compiling\n"
        "# fuse.ko / ntfs.ko / hfsplus.ko with `tools/extract_nas_kernel_kit.py`.\n"
        "set -eu\n"
        "MOD_DIR=\"${1:-/tmp/opendrobo_mods}\"\n"
        "echo '[1/4] Checking kernel release (must be 3.2.96-3):'\n"
        "uname -a\n"
        "echo '[2/4] Loading compiled read-only modules...'\n"
        "for ko in fuse.ko ntfs.ko hfsplus.ko; do\n"
        "  if [ -f \"$MOD_DIR/$ko\" ]; then\n"
        "    insmod \"$MOD_DIR/$ko\" && echo \"  [OK] loaded $ko\" || echo \"  [WARN] failed to load $ko (check dmesg)\"\n"
        "  fi\n"
        "done\n"
        "echo '[3/4] Checking /proc/filesystems & /proc/partitions:'\n"
        "cat /proc/filesystems\n"
        "cat /proc/partitions\n"
        "echo '[4/4] Mounting /dev/sda2 STRICTLY READ-ONLY at /mnt/foreign_ro (never rw on first test!):'\n"
        "mkdir -p /mnt/foreign_ro\n"
        "mount -t ntfs -o ro,nls=utf8 /dev/sda2 /mnt/foreign_ro && ls -la /mnt/foreign_ro\n",
        encoding="utf-8",
    )
    created.append(test_sh)

    readme = n_dir / "BENCH-CHECKLIST.md"
    readme.write_text(
        "# Drobo 5N / 5N2 Native On-Box `fuse.ko` / `ntfs.ko` / `hfsplus.ko` Bench Checklist\n\n"
        "1. Generate the exact `Linux 3.2.96-3` kernel cross-compile kit from our repo `.tdf`:\n"
        "   ```bash\n"
        "   python tools/extract_nas_kernel_kit.py \\\n"
        "       --tdf devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \\\n"
        "       --out-dir build/nas_ntfs_kit\n"
        "   ```\n"
        "2. Build `fuse.ko`, `ntfs.ko`, and `hfsplus.ko` inside Docker using the generated `Dockerfile`.\n"
        f"3. Copy the `.ko` files + `verify_onbox_ntfs_ro.sh` to your SuperCompatible 5N/5N2 (`scp ... root@{ip}:/tmp/opendrobo_mods/`).\n"
        "4. Insert a scratch Drobo 5D NTFS disk pack and run `/tmp/opendrobo_mods/verify_onbox_ntfs_ro.sh` (strictly read-only `-o ro`!).\n",
        encoding="utf-8",
    )
    created.append(readme)
    return created


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Hardware Bench Capture Kit Generator")
    ap.add_argument("--target", choices=("all", "droboshare", "b800fs", "nas-ntfs"), default="all")
    ap.add_argument("--out-dir", type=Path, default=Path("build/bench_kits"))
    ap.add_argument("--ip", default="192.168.0.3", help="Target IP for DroboShare / NAS helper scripts")
    args = ap.parse_args(argv)

    files: list[Path] = []
    if args.target in ("all", "droboshare"):
        files.extend(generate_droboshare_kit(args.out_dir, ip=args.ip))
    if args.target in ("all", "b800fs"):
        files.extend(generate_b800fs_kit(args.out_dir))
    if args.target in ("all", "nas-ntfs"):
        files.extend(generate_nas_ntfs_kit(args.out_dir, ip=args.ip))

    print(f"[OK] Generated {len(files)} bench capture files in {args.out_dir.resolve()}:")
    for f in files:
        print(f"  - {f.relative_to(args.out_dir)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
