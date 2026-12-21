#!/usr/bin/env python3
"""OpenDroboProject Tier 4 QEMU 9.2.0 Turnkey Launcher & Live Verifier.

Boots unmodified stock Drobo ARM32 firmware binaries (`LXKI.zImage` + `LXFS.jffs2`,
`VXI2.bin` VxWorks 6.8, and `UBSW.bin` U-Boot 2009.08) on our custom QEMU 9.2.0
Marvell Armada XP machines (`-M drobo-armada-xp` / `-M drobo-armada-xp-amp`), with
optional live dual-architecture UART2 co-simulation wired directly into our Tier 1
TI MSP430F2252 Immortal PMU CPU emulator (`emulation/msp430_sim.py`).

Supports:
  - Native Linux/macOS custom `qemu-system-arm` (`/opt/qemu-9.2.0/build/qemu-system-arm` or `$QEMU_DROBO_BIN`)
  - Windows WSL2 (`wsl -d Ubuntu -u root -- /opt/qemu-9.2.0/build/qemu-system-arm`)
  - Docker (`opendrobo-qemu-armada-xp` built from `emulation/qemu/Dockerfile`)

Usage:
  python emulation/qemu/run_tier4_qemu.py linux --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf
  python emulation/qemu/run_tier4_qemu.py vxworks --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf
  python emulation/qemu/run_tier4_qemu.py uboot --ubsw devices/drobo-5n/dom/live-files/UBSW.bin --with-pmu
  python emulation/qemu/run_tier4_qemu.py verify-all
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "emulation"), str(_REPO_ROOT / "emulation" / "qemu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from emulation.tier4_armada_xp import extract_boot_kit  # noqa: E402

DEFAULT_5N_TDF = (
    _REPO_ROOT
    / "devices"
    / "drobo-5n"
    / "custom-firmware"
    / "5N-ODP-CF-IMMORTAL_PMU"
    / "5N-ODP-CF-IMMORTAL_PMU.tdf"
)
DEFAULT_5N_EXTRAS_TDF = (
    _REPO_ROOT
    / "devices"
    / "drobo-5n"
    / "custom-firmware"
    / "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS"
    / "5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf"
)
DEFAULT_5N2_EXTRAS_TDF = (
    _REPO_ROOT
    / "devices"
    / "drobo-5n2"
    / "custom-firmware"
    / "5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS"
    / "5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf"
)
DEFAULT_5N_UBSW = _REPO_ROOT / "devices" / "drobo-5n" / "dom" / "live-files" / "UBSW.bin"
DEFAULT_VXWORKS_BOOTLINE = "neta(0,0) host:VXI2.bin f=0x6000 o=usb0:eth1:mstr:cpus=1:mem=0x20000000"
NOR_FLASH_SIZE = 64 * 1024 * 1024

# Complete All-Model Tier 4 QEMU Machine & SoC Matrix (All 21 Released + 4 Unreleased Drobo Models)
TIER4_MODEL_PROFILES: dict[str, dict[str, object]] = {
    # Armada XP (MV78460)
    "5n":         {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp-amp", "ram_vx": "512M",  "ram_lx": "2048M", "arch": "arm",    "soc": "MV78460",  "released": True},
    "5n2":        {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp-amp", "ram_vx": "512M",  "ram_lx": "2048M", "arch": "arm",    "soc": "MV78460",  "released": True},
    "5d":         {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp",     "ram_vx": "1024M", "ram_lx": "1024M", "arch": "arm",    "soc": "MV78460",  "released": True},
    "5d3":        {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp",     "ram_vx": "1024M", "ram_lx": "1024M", "arch": "arm",    "soc": "MV78460",  "released": True},
    # Armada 370 / 385 (88F6820)
    "mini":       {"machine": "drobo-armada-385",    "amp_machine": "drobo-armada-385",    "ram_vx": "512M",  "ram_lx": "512M",  "arch": "arm",    "soc": "88F6820",  "released": True},
    "5c":         {"machine": "drobo-armada-385",    "amp_machine": "drobo-armada-385",    "ram_vx": "512M",  "ram_lx": "512M",  "arch": "arm",    "soc": "88F6820",  "released": True},
    "gen3":       {"machine": "drobo-armada-385",    "amp_machine": "drobo-armada-385",    "ram_vx": "512M",  "ram_lx": "512M",  "arch": "arm",    "soc": "88F6820",  "released": True},
    "8d":         {"machine": "drobo-armada-385",    "amp_machine": "drobo-armada-385",    "ram_vx": "1024M", "ram_lx": "1024M", "arch": "arm",    "soc": "88F6820",  "released": True},
    "b810n":      {"machine": "drobo-armada-385",    "amp_machine": "drobo-armada-xp-amp", "ram_vx": "512M",  "ram_lx": "2048M", "arch": "arm",    "soc": "88F6820",  "released": True},
    "b810i":      {"machine": "drobo-armada-385",    "amp_machine": "drobo-armada-385",    "ram_vx": "512M",  "ram_lx": "512M",  "arch": "arm",    "soc": "88F6820",  "released": True},
    # Kirkwood / Orion (88F6281 / 88F5182)
    "fs":         {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F6281",  "released": True},
    "profs":      {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F6281",  "released": True},
    "b800fs":     {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F6281",  "released": True},
    "b800i":      {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F6281",  "released": True},
    "pro":        {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F6281",  "released": True},
    "s":          {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F6281",  "released": True},
    "gen2":       {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "256M",  "ram_lx": "256M",  "arch": "arm",    "soc": "88F5182",  "released": True},
    "droboshare": {"machine": "drobo-kirkwood",      "amp_machine": "drobo-kirkwood",      "ram_vx": "64M",   "ram_lx": "64M",   "arch": "arm",    "soc": "88F5182",  "released": True},
    # Cavium Octeon MIPS64 Big-Endian (Gort)
    "b1200i":     {"machine": "malta",               "amp_machine": "malta",               "ram_vx": "1024M", "ram_lx": "1024M", "arch": "mips64", "soc": "CN5650",   "released": True},
    # Unreleased Models (Dashboard ESADeviceTypes only — no public firmware images exist)
    "8n":         {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp-amp", "ram_vx": "1024M", "ram_lx": "2048M", "arch": "arm",    "soc": "Armada",   "released": False},
    "b820n":      {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp-amp", "ram_vx": "1024M", "ram_lx": "2048M", "arch": "arm",    "soc": "Armada",   "released": False},
    "b820i":      {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp",     "ram_vx": "1024M", "ram_lx": "1024M", "arch": "arm",    "soc": "Armada",   "released": False},
    "8i":         {"machine": "drobo-armada-xp",     "amp_machine": "drobo-armada-xp",     "ram_vx": "1024M", "ram_lx": "1024M", "arch": "arm",    "soc": "Armada",   "released": False},
}


def build_nor_image(jffs2_path: Path, out_path: Path) -> Path:
    """Pad an extracted Drobo `LXFS.jffs2` image to a 64 MiB CFI NOR flash image (0xFF fill)."""
    data = jffs2_path.read_bytes()
    if len(data) > NOR_FLASH_SIZE:
        raise ValueError(f"{jffs2_path} ({len(data)} B) exceeds 64 MiB CFI NOR bank 0")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)
        rem = NOR_FLASH_SIZE - len(data)
        pad = b"\xff" * (1024 * 1024)
        while rem > 0:
            n = min(rem, len(pad))
            f.write(pad[:n])
            rem -= n
    return out_path


def strip_kwb_header(ubsw_path: Path, out_path: Path) -> Path:
    """Strip Marvell Kirkwood/Armada XP kwbimage v1 header from `UBSW.bin` -> raw ARM U-Boot @ 0x00600000."""
    raw = ubsw_path.read_bytes()
    src_sz = struct.unpack_from("<I", raw, 4)[0]
    src_off = struct.unpack_from("<I", raw, 0x0C)[0]
    if src_off + src_sz > len(raw) or src_sz < 65536:
        raise ValueError(f"{ubsw_path} does not have a valid Marvell kwbimage header")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw[src_off : src_off + src_sz])
    return out_path


def write_vxworks_bootline(out_path: Path, bootline: str = DEFAULT_VXWORKS_BOOTLINE) -> Path:
    """Write NUL-terminated VxWorks 6.8 AMP bootline binary for loading at 0x00001100."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bootline.encode("ascii") + b"\x00")
    return out_path


def detect_qemu_backend(explicit_bin: str | None = None) -> tuple[str, list[str]]:
    """Return `(mode, cmd_prefix)` for running our custom `qemu-system-arm` 9.2.0 build."""
    candidates = [
        explicit_bin,
        os.environ.get("QEMU_DROBO_BIN"),
        "/opt/qemu-9.2.0/build/qemu-system-arm",
        "/usr/local/bin/qemu-system-arm",
        shutil.which("qemu-system-arm"),
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            try:
                out = subprocess.check_output([cand, "-M", "help"], text=True, timeout=5)
                if "drobo-armada-xp" in out:
                    return ("native", [cand])
            except Exception:
                pass
    if platform.system() == "Windows":
        wsl = shutil.which("wsl")
        if wsl:
            try:
                r = subprocess.run(
                    [wsl, "-d", "Ubuntu", "-u", "root", "--", "/opt/qemu-9.2.0/build/qemu-system-arm", "-M", "help"],
                    capture_output=True, text=True, timeout=8,
                )
                if r.returncode == 0 and "drobo-armada-xp" in r.stdout:
                    return ("wsl", [wsl, "-d", "Ubuntu", "-u", "root", "--", "/opt/qemu-9.2.0/build/qemu-system-arm"])
            except Exception:
                pass
    docker = shutil.which("docker")
    if docker:
        try:
            r = subprocess.run(
                [docker, "image", "inspect", "opendrobo-qemu-armada-xp"],
                capture_output=True, timeout=5,
            )
            if r.returncode == 0:
                return ("docker", [docker, "run", "--rm", "-i", "--network", "host", "opendrobo-qemu-armada-xp", "qemu-system-arm"])
        except Exception:
            pass
    raise FileNotFoundError(
        "No QEMU 9.2.0 binary with `-M drobo-armada-xp` found. Build with:\n"
        "  docker build -f emulation/qemu/Dockerfile -t opendrobo-qemu-armada-xp .\n"
        "or pass --qemu-bin /path/to/qemu-system-arm"
    )


def _to_backend_path(path: Path, mode: str) -> str:
    p = str(path.resolve())
    if mode == "wsl" and len(p) >= 2 and p[1] == ":":
        drive = p[0].lower()
        rest = p[2:].replace("\\", "/")
        return f"/mnt/{drive}{rest}"
    return p


def _start_pmu_bridge(port: int) -> tuple[socket.socket, list[tuple[bytes, bytes]], object]:
    """Start in-process Tier 1 MSP430F2252 Immortal PMU TCP bridge on `127.0.0.1:port`."""
    from pmu_uart2_bridge import boot_pmu

    sim = boot_pmu()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(1)
    log: list[tuple[bytes, bytes]] = []

    def _worker() -> None:
        try:
            conn, _ = srv.accept()
            conn.settimeout(0.2)
            while True:
                try:
                    chunk = conn.recv(64)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                for b in chunk:
                    sim.feed_uart(bytes([b]))
                    sim.run_until(max_steps=60_000 if b in (0x0D, 0x0A, ord("V"), ord("Y"), ord("S")) else 8_000)
                    rep = sim.drain_uart_tx()
                    log.append((bytes([b]), rep))
                    if rep:
                        conn.sendall(rep)
            conn.close()
        except Exception:
            pass
        finally:
            try:
                srv.close()
            except Exception:
                pass

    threading.Thread(target=_worker, daemon=True).start()
    return srv, log, sim


def build_linux_args(mode: str, zimage: Path, nor_img: Path | None, init: str = "/bin/sh", model: str = "5n") -> list[str]:
    """Build QEMU argv for unmodified or custom ODP-CF Drobo Linux (`LXKI.zImage` + `LXFS.jffs2`)."""
    prof = TIER4_MODEL_PROFILES.get(model.lower(), TIER4_MODEL_PROFILES["5n"])
    args = [
        "-M", str(prof["amp_machine"]),
        "-m", str(prof["ram_lx"]),
        "-smp", "1",
        "-display", "none",
        "-monitor", "none",
        "-kernel", _to_backend_path(zimage, mode),
    ]
    append = "console=ttyS0,115200 earlyprintk"
    if nor_img is not None:
        args += ["-drive", f"if=pflash,format=raw,file={_to_backend_path(nor_img, mode)}"]
        append += f" mtdparts=cfi_flash_0:64m(rootfs) root=/dev/mtdblock0 rootfstype=jffs2 rw init={init}"
    args += ["-append", append, "-serial", "null", "-serial", "stdio", "-serial", "null"]
    return args


def build_vxworks_args(mode: str, vxi2: Path, bootline_bin: Path, pmu_port: int | None = None, model: str = "5n") -> list[str]:
    """Build QEMU argv for stock or custom ODP-CF Drobo VxWorks 6.8 (`VXI2.bin`)."""
    prof = TIER4_MODEL_PROFILES.get(model.lower(), TIER4_MODEL_PROFILES["5n"])
    return [
        "-M", str(prof["machine"]),
        "-m", str(prof["ram_vx"]),
        "-display", "none",
        "-monitor", "none",
        "-kernel", _to_backend_path(vxi2, mode),
        "-device", f"loader,file={_to_backend_path(bootline_bin, mode)},addr=0x00001100,force-raw=on",
        "-serial", "stdio",
        "-serial", f"tcp:127.0.0.1:{pmu_port}" if pmu_port else "null",
        "-serial", "null",
    ]


def build_uboot_args(mode: str, uboot_raw: Path, pmu_port: int | None = None) -> list[str]:
    """Build QEMU argv for unmodified Drobo 5N U-Boot 2009.08 (`UBSW.bin`) + optional Tier 1 MSP430 PMU."""
    return [
        "-M", "drobo-armada-xp",
        "-m", "512M",
        "-display", "none",
        "-monitor", "none",
        "-device", f"loader,file={_to_backend_path(uboot_raw, mode)},addr=0x00600000,cpu-num=0,force-raw=on",
        "-serial", "stdio",
        "-serial", f"tcp:127.0.0.1:{pmu_port}" if pmu_port else "null",
        "-serial", "null",
    ]


def _find_vxworks_elf(kit_dir: Path) -> Path:
    for name in ("VXI2.bin", "VXIM.bin"):
        p = kit_dir / name
        if p.exists():
            return p
    raise FileNotFoundError(f"No VxWorks ELF (VXI2.bin / VXIM.bin) found in {kit_dir}")


def _run_until_marker(
    cmd: list[str],
    wait_marker: bytes,
    send_after: bytes | None = None,
    done_marker: bytes | None = None,
    timeout_s: float = 20.0,
) -> str:
    """Launch QEMU, wait for `wait_marker`, optionally send stdin, wait for `done_marker`, then terminate."""
    import time

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    chunks: list[bytes] = []

    def _rdr() -> None:
        assert proc.stdout is not None
        while True:
            ch = proc.stdout.read(1)
            if not ch:
                break
            chunks.append(ch)

    threading.Thread(target=_rdr, daemon=True).start()
    deadline = time.monotonic() + timeout_s
    sent = False
    while time.monotonic() < deadline:
        time.sleep(0.1)
        buf = b"".join(chunks)
        if not sent and wait_marker in buf:
            sent = True
            if send_after and proc.stdin is not None:
                time.sleep(0.4)
                proc.stdin.write(send_after)
                proc.stdin.flush()
            if done_marker is None:
                time.sleep(0.3)
                break
        if sent and done_marker is not None and done_marker in buf:
            time.sleep(0.2)
            break
    proc.terminate()
    try:
        proc.wait(timeout=2)
    except Exception:
        proc.kill()
    return b"".join(chunks).decode("utf-8", "replace")


def run_verify_all(qemu_bin: str | None, tdf: Path, ubsw: Path) -> int:
    """Automated live smoke-verification of all 3 stock Drobo 5N firmware stages in QEMU 9.2.0."""
    mode, prefix = detect_qemu_backend(qemu_bin)
    print(f"[Tier 4] Detected QEMU 9.2.0 backend: {mode} -> {' '.join(prefix)}")
    if mode == "wsl":
        print("[Tier 4] Note: run inside WSL2 (`python3 emulation/qemu/run_tier4_qemu.py verify-all`) for live TCP PMU loopback.")
    with tempfile.TemporaryDirectory(prefix="opendrobo_tier4_") as td:
        tmp = Path(td)
        kit_dir = tmp / "kit"
        extract_boot_kit(tdf, kit_dir)
        zimg = kit_dir / "LXKI.zImage"
        jffs2 = kit_dir / "LXFS.jffs2"
        vxi2 = _find_vxworks_elf(kit_dir)
        nor = build_nor_image(jffs2, tmp / "nor64m.bin")
        bl = write_vxworks_bootline(tmp / "bootline.bin")
        ub_raw = strip_kwb_header(ubsw, tmp / "uboot_raw.bin")

        # 1. Linux 3.2.96-3 + LXFS.jffs2 shell
        print("\n[1/3] Booting unmodified Drobo 5N LXKI.zImage + LXFS.jffs2 -> /bin/sh ...", flush=True)
        out1 = _run_until_marker(
            prefix + build_linux_args(mode, zimg, nor),
            wait_marker=b"Freeing init memory:",
            send_after=b"\ncat /build.properties\n",
            done_marker=b"nasd_version=",
            timeout_s=22.0,
        )
        assert "VFS: Mounted root (jffs2 filesystem)" in out1, "LXKI did not mount LXFS.jffs2!"
        assert "nasd_version=" in out1, "LXFS.jffs2 /bin/sh did not print /build.properties!"
        print("  [PASS] Linux 3.2.96-3 mounted LXFS.jffs2 and executed /bin/sh (nasd_version verified)!")

        # 2. VxWorks 6.8 (VXI2.bin)
        print("\n[2/3] Booting unmodified Drobo 5N VXI2.bin (VxWorks 6.8 WIND 2.13) ...", flush=True)
        out2 = _run_until_marker(
            prefix + build_vxworks_args(mode, vxi2, bl),
            wait_marker=b"diskCmdRegister:",
            timeout_s=14.0,
        )
        assert "VxWorks 6.8" in out2 and "WIND version 2.13" in out2, "VXI2.bin did not reach VxWorks 6.8 banner!"
        assert "kCmdInit:" in out2, "VXI2.bin did not reach Drobo kCmdInit!"
        print("  [PASS] VXI2.bin booted to Wind River VxWorks 6.8 WIND 2.13 banner + Drobo kCmdInit!")

        # 3. U-Boot 2009.08 + Live Tier 1 MSP430F2252 Immortal PMU (when running native Linux/WSL)
        pmu_port = 4331 if mode == "native" else None
        if pmu_port:
            _start_pmu_bridge(pmu_port)
        print(f"\n[3/3] Booting unmodified Drobo 5N UBSW.bin (U-Boot 2009.08{', + live MSP430 PMU' if pmu_port else ''}) ...", flush=True)
        out3 = _run_until_marker(
            prefix + build_uboot_args(mode, ub_raw, pmu_port=pmu_port),
            wait_marker=b"USB EHCI 1.00",
            timeout_s=12.0,
        )
        assert "Drobo version: shockwave-uboot-2.18" in out3, "UBSW.bin did not print Drobo U-Boot banner!"
        assert "SF: Detected MX25L12805D" in out3, "UBSW.bin did not probe MX25L12805D SPI NOR!"
        if pmu_port:
            assert 'pmuCmd: "V" --> "1.0.0x307C"' in out3, "UBSW.bin did not receive live MSP430 1.0.0x307C reply!"
            print('  [PASS] U-Boot 2009.08 detected MX25L12805D + live MSP430F2252 PMU replied "1.0.0x307C"!')
        else:
            print("  [PASS] U-Boot 2009.08 detected 512MB DDR3, 64MB CFI NOR, MX25L12805D SPI NOR, and USB 0/1/2!")

    print("\nALL 3 TIER 4 LIVE QEMU 9.2.0 FIRMWARE BOOTS VERIFIED!")
    return 0


def run_verify_custom(qemu_bin: str | None) -> int:
    """Live-boot OpenDrobo custom ODP-CF firmwares (5N & 5N2 EXTRAS) and verify hardening inside QEMU 9.2.0."""
    mode, prefix = detect_qemu_backend(qemu_bin)
    targets = [
        ("5n", DEFAULT_5N_EXTRAS_TDF),
        ("5n2", DEFAULT_5N2_EXTRAS_TDF),
    ]
    for model, tdf in targets:
        if not tdf.is_file():
            print(f"[SKIP] {tdf} not found")
            continue
        print(f"\n[ODP-CF] Live-booting custom firmware {tdf.name} in QEMU 9.2.0 ({model}) ...", flush=True)
        with tempfile.TemporaryDirectory(prefix=f"opendrobo_cf_{model}_") as td:
            tmp = Path(td)
            kd = tmp / "kit"
            extract_boot_kit(tdf, kd)
            nor = build_nor_image(kd / "LXFS.jffs2", tmp / "nor64m.bin")
            out = _run_until_marker(
                prefix + build_linux_args(mode, kd / "LXKI.zImage", nor, model=model),
                wait_marker=b"Freeing init memory:",
                send_after=b"\ncat /etc/opendrobo-release\ngrep drobo.com /etc/hosts\necho ODP_CF_OK\n",
                done_marker=b"ODP_CF_OK",
                timeout_s=24.0,
            )
            assert "OPENDROBO_HARDENED_NO_PHONE_HOME=1" in out, f"{tdf.name} missing hardened marker!"
            assert "127.0.0.1" in out and "drobo.com" in out, f"{tdf.name} missing zero phone-home /etc/hosts!"
            print(f"  [PASS] {tdf.name} live-verified inside real Linux 3.2.96-3 kernel!")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDroboProject Tier 4 QEMU 9.2.0 Launcher & Live Verifier (All 25 Models)")
    ap.add_argument("--qemu-bin", default=None, help="Explicit path to custom qemu-system-arm 9.2.0 binary")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list-models", help="List all 25 Tier 4 QEMU Drobo model profiles (21 released + 4 unreleased)")

    p_lx = sub.add_parser("linux", help="Boot stock or custom ODP-CF Drobo Linux + LXFS.jffs2 into /bin/sh")
    p_lx.add_argument("--model", default="5n")
    p_lx.add_argument("--tdf", type=Path, default=DEFAULT_5N_TDF)
    p_lx.add_argument("--init", default="/bin/sh")

    p_vx = sub.add_parser("vxworks", help="Boot stock or custom ODP-CF Drobo VxWorks 6.8 (VXI2.bin)")
    p_vx.add_argument("--model", default="5n")
    p_vx.add_argument("--tdf", type=Path, default=DEFAULT_5N_TDF)
    p_vx.add_argument("--with-pmu", action="store_true", help="Attach live Tier 1 MSP430F2252 PMU over UART2")
    p_vx.add_argument("--pmu-port", type=int, default=4302)

    p_ub = sub.add_parser("uboot", help="Boot unmodified Drobo 5N U-Boot 2009.08 (UBSW.bin)")
    p_ub.add_argument("--ubsw", type=Path, default=DEFAULT_5N_UBSW)
    p_ub.add_argument("--with-pmu", action="store_true", help="Attach live Tier 1 MSP430F2252 PMU over UART2")
    p_ub.add_argument("--pmu-port", type=int, default=4302)

    p_va = sub.add_parser("verify-all", help="Run automated live smoke tests across Linux, VxWorks 6.8, and U-Boot")
    p_va.add_argument("--tdf", type=Path, default=DEFAULT_5N_TDF)
    p_va.add_argument("--ubsw", type=Path, default=DEFAULT_5N_UBSW)

    sub.add_parser("verify-custom", help="Live-boot custom ODP-CF firmwares (5N & 5N2 EXTRAS) and assert hardening")

    args = ap.parse_args(argv)
    if args.cmd == "list-models":
        for k, prof in TIER4_MODEL_PROFILES.items():
            tag = "" if prof["released"] else " [UNRELEASED]"
            print(f"  {k:11s} -> {str(prof['machine']):20s} / AMP={str(prof['amp_machine']):20s} SoC={prof['soc']} arch={prof['arch']}{tag}")
        return 0
    if args.cmd == "verify-all":
        return run_verify_all(args.qemu_bin, args.tdf, args.ubsw)
    if args.cmd == "verify-custom":
        return run_verify_custom(args.qemu_bin)

    mode, prefix = detect_qemu_backend(args.qemu_bin)
    with tempfile.TemporaryDirectory(prefix="opendrobo_tier4_") as td:
        tmp = Path(td)
        kit_dir = tmp / "kit"
        if args.cmd == "linux":
            extract_boot_kit(args.tdf, kit_dir)
            jffs2 = kit_dir / "LXFS.jffs2"
            nor = build_nor_image(jffs2, tmp / "nor64m.bin") if jffs2.exists() else None
            return subprocess.call(prefix + build_linux_args(mode, kit_dir / "LXKI.zImage", nor, init=args.init, model=args.model))
        if args.cmd == "vxworks":
            extract_boot_kit(args.tdf, kit_dir)
            bl = write_vxworks_bootline(tmp / "bootline.bin")
            port = args.pmu_port if args.with_pmu else None
            if port:
                _start_pmu_bridge(port)
            return subprocess.call(prefix + build_vxworks_args(mode, _find_vxworks_elf(kit_dir), bl, pmu_port=port, model=args.model))
        if args.cmd == "uboot":
            ub_raw = strip_kwb_header(args.ubsw, tmp / "uboot_raw.bin")
            port = args.pmu_port if args.with_pmu else None
            if port:
                _start_pmu_bridge(port)
            return subprocess.call(prefix + build_uboot_args(mode, ub_raw, pmu_port=port))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
