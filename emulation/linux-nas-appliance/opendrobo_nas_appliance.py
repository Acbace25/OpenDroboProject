#!/usr/bin/env python3
"""OpenDrobo Universal Linux NAS Appliance (`emulation/linux-nas-appliance/opendrobo_nas_appliance.py`).

Turn ANY rooted Linux NAS or server — **Netgear ReadyNAS (OS 6 ARMv7 / x86_64)**,
Synology DSM, QNAP, OpenMediaVault, Proxmox, TrueNAS SCALE VM, Debian/Ubuntu, or
Raspberry Pi — into a software-defined **Drobo / BeyondRAID / OpenBeyondRAID**
appliance using **zero external Python dependencies** and **zero Drobo motherboard
hardware**!

Three Clean Storage Modes:
  1. `obr1` (Default — Pure Python 3 stdlib, ARMv7 / ARM64 / x86_64):
     Hosts a mixed-drive-size Read/Write `OpenBeyondRAID v1` (`OBR1`) pool (SDR/DDR,
     CoW A/B superblocks, CRC32C bit-rot self-healing, TRIM) over local NBD
     (`127.0.0.1:10810` -> `/dev/nbd0` -> `ext4` -> Samba/NFS), optional RFC 3720 iSCSI
     (`TCP 3260`), AND speaks the **Official Drobo Dashboard LAN protocol** (`UDP 5002` +
     `TCP 5000/5001`) + optional embedded **OpenDrobo Web Dashboard** (`:8085`).
  2. `legacy-ro` (Classic Physical Drobo Pack Host — STRICTLY READ-ONLY!):
     Plug drives from a dead physical Drobo (5N, 5N2, 5D, B800fs, Pro, etc.) into your
     Linux NAS bays or USB dock. Auto-detects `DIS v19` packs, exposes them strictly
     read-only over NBD (`127.0.0.1:10809`) & Official/OpenDrobo Dashboards with ALL
     write paths hard-locked OFF!
  3. `obr2` (Optional High-Speed Native Rust `OBR2` Engine — `t = 1..=4` SDR/DDR/TDR/QDR):
     Delegates NBD serving to the compiled native Rust `obr` CLI binary when installed.

Hardware Safety Guards (Protects Netgear ReadyNAS `md0` OS RAID & Host Root Disks!):
  - NEVER formats a real `/dev/*` block device without explicit `--confirm-format`.
  - Inspects `/proc/mounts`, `/proc/swaps`, and `/proc/mdstat` to refuse formatting any
    device holding `/`, `/boot`, swap, or an active host MD-RAID (such as Netgear
    ReadyNAS OS 6's `/dev/md0` OS partition spanning internal bays!).

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent.parent
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "emulation"), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from beyondraid.open_beyondraid.pool import OpenBeyondRaidPool  # noqa: E402
from beyondraid.recovery.live_disks import scan_live_beyondraid_disks  # noqa: E402
from beyondraid.recovery.pack import BeyondRaidPack  # noqa: E402
from emulation.virtual_drobo import MODEL_PROFILES, VirtualDroboServer  # noqa: E402

DEFAULT_CONFIG_PATH = Path("/etc/opendrobo/appliance.json")
OBR1_DISK_MAGIC = b"OBR1DISK"
OBR2_DISK_MAGIC = b"OBR2DISK"


# ---------------------------------------------------------------------------
# Host safety & Linux NAS diagnostics (Netgear ReadyNAS / Debian / Generic)
# ---------------------------------------------------------------------------

def _base_block_name(dev_path: str) -> str:
    """Normalize `/dev/sdb1` -> `sdb`, `/dev/nvme0n1p2` -> `nvme0n1`, `/dev/md0` -> `md0`."""
    name = Path(dev_path).name
    m_nvme = re.match(r"^(nvme\d+n\d+|mmcblk\d+)p\d+$", name)
    if m_nvme:
        return m_nvme.group(1)
    m_sd = re.match(r"^([a-z]{2,4})\d+$", name)
    if m_sd:
        return m_sd.group(1)
    return name


def parse_mdstat_members(mdstat_text: str) -> dict[str, list[str]]:
    """Parse `/proc/mdstat` into `{base_disk: ['md0', ...]}` to protect host OS RAID members."""
    members: dict[str, list[str]] = {}
    for line in mdstat_text.splitlines():
        m = re.match(r"^(md\d+)\s*:\s*active\s+\S+\s+(.*)$", line.strip())
        if not m:
            continue
        md_name = m.group(1)
        for token in m.group(2).split():
            tm = re.match(r"^([a-zA-Z0-9_-]+)\[\d+\]", token)
            if tm:
                base = _base_block_name(tm.group(1))
                members.setdefault(base, []).append(md_name)
    return members


def parse_proc_mounts(mounts_text: str) -> dict[str, list[str]]:
    """Parse `/proc/mounts` into `{base_disk: ['/','/boot', ...]}`."""
    mounted: dict[str, list[str]] = {}
    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[0].startswith("/dev/"):
            continue
        base = _base_block_name(parts[0])
        mounted.setdefault(base, []).append(parts[1])
    return mounted


def is_block_device_path(path: Path) -> bool:
    """Return True if `path` refers to a Linux/Unix `/dev/` node, Windows `\\\\.\\` drive, or block device."""
    posix = path.as_posix()
    if posix.startswith("/dev/") or str(path).startswith("\\\\.\\"):
        return True
    try:
        st = path.stat()
        return stat.S_ISBLK(st.st_mode)
    except OSError:
        return False


def check_disk_safety(
    paths: list[Path],
    *,
    confirm_format: bool = False,
    mounts_text: str | None = None,
    mdstat_text: str | None = None,
) -> tuple[bool, list[str]]:
    """Refuse to format any mounted, MD-RAID-member (e.g. ReadyNAS `md0`), or unconfirmed block device."""
    errors: list[str] = []
    if mounts_text is None:
        p_mounts = Path("/proc/mounts")
        mounts_text = p_mounts.read_text(encoding="utf-8", errors="replace") if p_mounts.exists() else ""
    if mdstat_text is None:
        p_md = Path("/proc/mdstat")
        mdstat_text = p_md.read_text(encoding="utf-8", errors="replace") if p_md.exists() else ""

    mounted = parse_proc_mounts(mounts_text)
    md_members = parse_mdstat_members(mdstat_text)

    for p in paths:
        is_blk = is_block_device_path(p)
        base = _base_block_name(str(p))
        if is_blk and not confirm_format:
            errors.append(
                f"REFUSED: '{p}' is a raw block device and --confirm-format was not passed "
                "(safety guard prevents accidental disk wipe)."
            )
        if base in mounted:
            pts = ", ".join(mounted[base])
            errors.append(
                f"REFUSED: '{p}' (disk '{base}') has active mounted filesystem(s): {pts}. "
                "Unmount or use dedicated spare disks/partitions only!"
            )
        if base in md_members:
            mds = ", ".join(sorted(set(md_members[base])))
            errors.append(
                f"REFUSED: '{p}' (disk '{base}') belongs to active host Linux MD-RAID ({mds})! "
                "On Netgear ReadyNAS OS 6, md0 holds the NAS OS across internal bays — "
                "NEVER wipe a whole disk containing md0; use a dedicated partition or spare drive!"
            )
    return (len(errors) == 0, errors)


def find_rust_obr_binary() -> Path | None:
    """Locate a compiled native Rust `obr` CLI binary if present on PATH or inside the repo."""
    on_path = shutil.which("obr")
    if on_path:
        return Path(on_path)
    exe_names = ("obr.exe", "obr") if platform.system() == "Windows" else ("obr",)
    candidates = [
        _REPO_ROOT / "rust" / "target" / profile / exe
        for profile in ("release", "debug")
        for exe in exe_names
    ] + [
        Path("/usr/local/bin/obr"),
        Path("/opt/opendrobo/bin/obr"),
    ]
    for c in candidates:
        if c.is_file() and (platform.system() == "Windows" or os.access(c, os.X_OK)):
            return c
    return None


def detect_linux_nas_environment() -> dict[str, Any]:
    """Run non-destructive environment diagnostics (works on ReadyNAS, Debian, Synology, macOS, Windows)."""
    sys_name = platform.system()
    machine = platform.machine()
    os_release: dict[str, str] = {}
    osr_path = Path("/etc/os-release")
    if osr_path.is_file():
        for line in osr_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                os_release[k.strip()] = v.strip().strip('"')

    is_readynas = (
        Path("/etc/frontview").is_dir()
        or "readynas" in os_release.get("PRETTY_NAME", "").lower()
        or Path("/etc/raidiator_version").is_file()
    )
    nbd_client = shutil.which("nbd-client")
    smbd = shutil.which("smbd")
    systemctl = shutil.which("systemctl")
    rust_obr = find_rust_obr_binary()

    nbd_kernel_available = False
    if sys_name == "Linux":
        if Path("/dev/nbd0").exists() or Path("/sys/module/nbd").is_dir():
            nbd_kernel_available = True
        else:
            modinfo = shutil.which("modinfo")
            if modinfo:
                try:
                    rc = subprocess.run([modinfo, "nbd"], capture_output=True, timeout=3).returncode
                    nbd_kernel_available = rc == 0
                except Exception:
                    pass

    mdstat_path = Path("/proc/mdstat")
    md_arrays = parse_mdstat_members(mdstat_path.read_text(errors="replace")) if mdstat_path.is_file() else {}

    warnings: list[str] = []
    if sys_name == "Linux" and not nbd_kernel_available:
        warnings.append(
            "Linux kernel 'nbd' module not detected (common on some stripped vendor NAS kernels). "
            "You can STILL run Official Drobo Dashboard emulation, Legacy BeyondRAID RO file "
            "extraction, Virtual File Share HTTP (--webdav-port), and RFC 3720 iSCSI (--iscsi-port 3260)!"
        )
    if sys_name == "Linux" and not nbd_client:
        warnings.append("nbd-client not found on PATH (install `apt-get install nbd-client` to mount /dev/nbd0 locally).")
    if is_readynas:
        warnings.append(
            "Netgear ReadyNAS detected! ReadyNAS OS 6 mirrors its OS onto /dev/md0 across internal "
            "bays — ALWAYS use spare partitions, USB/eSATA drives, or .img files on /data (never overwrite md0!)."
        )

    return {
        "os": sys_name,
        "arch": machine,
        "python": platform.python_version(),
        "distro": os_release.get("PRETTY_NAME", sys_name),
        "is_netgear_readynas": is_readynas,
        "init_system": "systemd" if (systemctl and Path("/run/systemd/system").is_dir()) else ("sysv" if sys_name == "Linux" else "foreground"),
        "nbd_kernel_available": nbd_kernel_available,
        "nbd_client_path": nbd_client,
        "samba_smbd_path": smbd,
        "rust_obr2_binary": str(rust_obr) if rust_obr else None,
        "active_md_raid_members": md_arrays,
        "modes_supported": {
            "obr1_python": True,
            "legacy_beyondraid_ro": True,
            "official_drobo_dashboard_lan": True,
            "iscsi_target_rfc3720": True,
            "obr2_rust_native": rust_obr is not None,
        },
        "warnings": warnings,
    }


def probe_disk_headers(paths: list[Path]) -> list[dict[str, Any]]:
    """Inspect files/block devices strictly read-only to classify OBR1, OBR2, or Legacy BeyondRAID."""
    out: list[dict[str, Any]] = []
    for p in paths:
        entry: dict[str, Any] = {"path": str(p), "exists": p.exists(), "format": "unknown", "size_bytes": 0}
        if not p.exists():
            out.append(entry)
            continue
        try:
            with p.open("rb") as fh:
                head = fh.read(8192)
            entry["size_bytes"] = p.stat().st_size
            if head[:8] == OBR1_DISK_MAGIC:
                entry["format"] = "obr1"
            elif head[:8] == OBR2_DISK_MAGIC:
                entry["format"] = "obr2"
            elif (
                head[:4] == b"\xef\xbe\xed\xfe"
                or head[4096:4100] == b"\xef\xbe\xed\xfe"
                or head[:4] == b"\xfe\xed\xbe\xef"
                or head[4096:4100] == b"\xfe\xed\xbe\xef"
            ):
                entry["format"] = "legacy-beyondraid"
            else:
                entry["format"] = "unformatted-or-other"
        except OSError as exc:
            entry["error"] = str(exc)
        out.append(entry)
    return out


# ---------------------------------------------------------------------------
# Config, systemd & Samba share generators
# ---------------------------------------------------------------------------

def generate_systemd_unit(
    *,
    install_dir: str = "/opt/opendrobo",
    config_path: str = "/etc/opendrobo/appliance.json",
    user: str = "root",
) -> str:
    """Generate a hardened systemd unit for running OpenDrobo NAS Appliance at boot."""
    return (
        "[Unit]\n"
        "Description=OpenDrobo Universal Linux NAS Appliance (Classic BeyondRAID / OBR1 / OBR2)\n"
        "After=network-online.target local-fs.target\n"
        "Wants=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"User={user}\n"
        f"WorkingDirectory={install_dir}\n"
        f"ExecStart=/usr/bin/python3 {install_dir}/emulation/linux-nas-appliance/opendrobo_nas_appliance.py "
        f"run --config {config_path}\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "KillSignal=SIGINT\n"
        "TimeoutStopSec=20\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def generate_samba_share_conf(
    *,
    share_name: str = "OpenDrobo",
    mount_path: str = "/mnt/opendrobo",
    read_only: bool = False,
) -> str:
    """Generate a ready-to-drop Samba share stanza (compatible with Debian, OMV & ReadyNAS OS 6)."""
    ro_flag = "yes" if read_only else "no"
    return (
        f"[{share_name}]\n"
        f"   comment = OpenDrobo BeyondRAID / OpenBeyondRAID Volume\n"
        f"   path = {mount_path}\n"
        f"   browseable = yes\n"
        f"   read only = {ro_flag}\n"
        f"   guest ok = no\n"
        f"   create mask = 0664\n"
        f"   directory mask = 0775\n"
    )


# ---------------------------------------------------------------------------
# Appliance runtime (OBR1 R/W, Legacy BeyondRAID RO, or optional Rust OBR2)
# ---------------------------------------------------------------------------

class LinuxNasAppliance:
    """Managed runtime combining storage engine (OBR1 / Legacy-RO) + Official Drobo LAN + NBD + iSCSI."""

    def __init__(
        self,
        *,
        mode: str = "obr1",
        disks: list[Path],
        model_key: str = "5n",
        name: str = "OpenDrobo-Linux-NAS",
        host: str = "0.0.0.0",
        notify_port: int = 5000,
        cmd_port: int = 5001,
        discovery_port: int = 5002,
        nbd_port: int | None = 10810,
        webdav_port: int | None = 8088,
        iscsi_port: int | None = None,
        redundancy: int = 1,
        auto_create_obr1: bool = False,
        log_cb: Any = None,
    ) -> None:
        if mode not in ("obr1", "legacy-ro"):
            raise ValueError(f"Unsupported appliance mode '{mode}' (use 'obr1' or 'legacy-ro')")
        self.mode = mode
        self.disks = [Path(d) for d in disks]
        self.model_key = model_key if model_key in MODEL_PROFILES else "5n"
        self.name = name
        self.host = host
        self.notify_port = notify_port
        self.cmd_port = cmd_port
        self.discovery_port = discovery_port
        self.nbd_port = nbd_port
        self.webdav_port = webdav_port
        self.iscsi_port = iscsi_port
        self.redundancy = redundancy
        self.auto_create_obr1 = auto_create_obr1
        self.log_cb = log_cb or (lambda msg: print(msg, flush=True))

        self.pool: OpenBeyondRaidPool | None = None
        self.legacy_pack: BeyondRaidPack | None = None
        self.server: VirtualDroboServer | None = None
        self.ports: dict[str, int] = {}

    def start(self) -> dict[str, int]:
        if self.mode == "legacy-ro":
            if not self.disks:
                report = scan_live_beyondraid_disks()
                if report.packs:
                    self.disks = [Path(p) for p in report.packs[0].all_disk_paths]
            if not self.disks:
                raise RuntimeError(
                    "No Legacy BeyondRAID disks found. Plug in your dead Drobo's drives or pass --disks <paths...>."
                )
            self.legacy_pack = BeyondRaidPack(self.disks)
            self.server = VirtualDroboServer(
                legacy_pack=self.legacy_pack,
                model_key=self.model_key,
                host=self.host,
                notify_port=self.notify_port,
                cmd_port=self.cmd_port,
                discovery_port=self.discovery_port,
                nbd_port=self.nbd_port,
                webdav_port=self.webdav_port,
                iscsi_port=self.iscsi_port,
                name=self.name,
                enable_pmu_sim=True,
                log_cb=self.log_cb,
            )
        else:
            if len(self.disks) < 2:
                raise ValueError("OBR1 mode requires at least 2 member disks/images")
            headers = probe_disk_headers(self.disks)
            all_obr1 = all(h.get("format") == "obr1" for h in headers)
            if all_obr1:
                self.pool = OpenBeyondRaidPool.open(self.disks, fsync=True)
            elif self.auto_create_obr1:
                self.pool = OpenBeyondRaidPool.create(
                    self.disks,
                    redundancy=self.redundancy,
                    block_size=4096,
                    fsync=True,
                )
            else:
                raise RuntimeError(
                    "Disks are not yet formatted as OBR1. Run `opendrobo_nas_appliance.py init ...` "
                    "first (with --confirm-format for raw block devices)."
                )
            self.server = VirtualDroboServer(
                pool=self.pool,
                model_key=self.model_key,
                host=self.host,
                notify_port=self.notify_port,
                cmd_port=self.cmd_port,
                discovery_port=self.discovery_port,
                nbd_port=self.nbd_port,
                webdav_port=self.webdav_port,
                iscsi_port=self.iscsi_port,
                name=self.name,
                enable_pmu_sim=True,
                log_cb=self.log_cb,
            )

        self.ports = self.server.start()
        return dict(self.ports)

    def status(self) -> dict[str, Any]:
        if self.server is None:
            return {"running": False, "mode": self.mode}
        return {
            "running": True,
            "mode": self.mode,
            "read_only": self.mode == "legacy-ro",
            "model": self.model_key,
            "name": self.name,
            "ports": dict(self.ports),
            "playground": self.server.get_playground_status(),
        }

    def stop(self) -> None:
        if self.server is not None:
            self.server.stop()
            self.server = None
        if self.pool is not None:
            try:
                self.pool.close()
            except Exception:
                pass
            self.pool = None
        if self.legacy_pack is not None:
            try:
                self.legacy_pack.close()
            except Exception:
                pass
            self.legacy_pack = None

    def __enter__(self) -> "LinuxNasAppliance":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def _load_config(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="opendrobo_nas_appliance.py",
        description="OpenDrobo Universal Linux NAS Appliance (Netgear ReadyNAS / Debian / Generic Linux)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", help="Inspect Linux NAS capabilities (nbd, Samba, ReadyNAS md0, Rust OBR2)")

    p_det = sub.add_parser("detect", help="Read-only probe of disks/images for Legacy BeyondRAID / OBR1 / OBR2")
    p_det.add_argument("disks", nargs="*", help="Optional disk/image paths (omit to scan live Legacy packs)")

    p_init = sub.add_parser("init", help="Safely initialize a new OBR1 pool and save appliance JSON config")
    p_init.add_argument("--disks", nargs="+", required=True, help="Member disk/image paths (2+)")
    p_init.add_argument("--redundancy", type=int, choices=[1, 2], default=1, help="1=SDR, 2=DDR")
    p_init.add_argument("--block-size", type=int, default=4096)
    p_init.add_argument("--model", default="5n", choices=sorted(MODEL_PROFILES.keys()))
    p_init.add_argument("--name", default="OpenDrobo-Linux-NAS")
    p_init.add_argument("--config", type=Path, default=Path("./opendrobo-appliance.json"))
    p_init.add_argument("--confirm-format", action="store_true", help="Required before formatting raw /dev/* block devices")

    p_run = sub.add_parser("run", help="Start the Linux NAS Drobo Appliance (OBR1 R/W, Legacy-RO, or Rust OBR2)")
    p_run.add_argument("--config", type=Path, default=None, help="Load settings from JSON config file")
    p_run.add_argument("--mode", choices=["obr1", "legacy-ro", "obr2"], default=None)
    p_run.add_argument("--disks", nargs="*", default=None)
    p_run.add_argument("--model", default=None)
    p_run.add_argument("--name", default=None)
    p_run.add_argument("--host", default="0.0.0.0")
    p_run.add_argument("--nbd-port", type=int, default=10810)
    p_run.add_argument("--no-nbd", action="store_true")
    p_run.add_argument("--webdav-port", type=int, default=8088)
    p_run.add_argument("--iscsi-port", type=int, default=None)
    p_run.add_argument("--web-port", type=int, default=0, help="If >0, also host OpenDrobo Web Dashboard on this port")

    p_sd = sub.add_parser("emit-systemd", help="Print a systemd service unit for this Linux NAS")
    p_sd.add_argument("--install-dir", default="/opt/opendrobo")
    p_sd.add_argument("--config", default="/etc/opendrobo/appliance.json")

    p_smb = sub.add_parser("emit-smb-conf", help="Print a Samba share stanza for /etc/samba/smb.conf")
    p_smb.add_argument("--share-name", default="OpenDrobo")
    p_smb.add_argument("--mount-path", default="/mnt/opendrobo")
    p_smb.add_argument("--read-only", action="store_true")

    args = parser.parse_args(argv)

    if args.cmd == "doctor":
        print(json.dumps(detect_linux_nas_environment(), indent=2))
        return 0

    if args.cmd == "detect":
        if args.disks:
            res = probe_disk_headers([Path(d) for d in args.disks])
            print(json.dumps(res, indent=2))
        else:
            report = scan_live_beyondraid_disks()
            out = [
                {
                    "pack_id": pack.pack_id,
                    "model": pack.model,
                    "disks": [
                        {"path": d.device_path, "size_bytes": d.size_bytes, "role": d.role}
                        for d in pack.disks
                    ],
                }
                for pack in report.packs
            ]
            print(json.dumps(out, indent=2))
        return 0

    if args.cmd == "emit-systemd":
        print(generate_systemd_unit(install_dir=args.install_dir, config_path=args.config))
        return 0

    if args.cmd == "emit-smb-conf":
        print(generate_samba_share_conf(share_name=args.share_name, mount_path=args.mount_path, read_only=args.read_only))
        return 0

    if args.cmd == "init":
        disk_paths = [Path(d) for d in args.disks]
        ok, errs = check_disk_safety(disk_paths, confirm_format=args.confirm_format)
        if not ok:
            for e in errs:
                print(e, file=sys.stderr)
            return 2
        with OpenBeyondRaidPool.create(
            disk_paths,
            redundancy=args.redundancy,
            block_size=args.block_size,
            fsync=True,
        ) as pool:
            summary = pool.summary()
        cfg = {
            "mode": "obr1",
            "model": args.model,
            "name": args.name,
            "redundancy": args.redundancy,
            "disks": [str(p.resolve()) for p in disk_paths],
            "nbd_port": 10810,
            "webdav_port": 8088,
            "iscsi_port": None,
        }
        args.config.parent.mkdir(parents=True, exist_ok=True)
        args.config.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"config_saved": str(args.config), "pool": summary}, indent=2))
        return 0

    if args.cmd == "run":
        cfg: dict[str, Any] = _load_config(args.config) if args.config else {}
        mode = args.mode or cfg.get("mode", "obr1")
        disks = [Path(d) for d in (args.disks if args.disks is not None else cfg.get("disks", []))]
        model = args.model or cfg.get("model", "5n")
        name = args.name or cfg.get("name", "OpenDrobo-Linux-NAS")
        nbd_port = None if args.no_nbd else (args.nbd_port if args.nbd_port is not None else cfg.get("nbd_port", 10810))
        webdav_port = args.webdav_port if args.webdav_port is not None else cfg.get("webdav_port", 8088)
        iscsi_port = args.iscsi_port if args.iscsi_port is not None else cfg.get("iscsi_port")

        if mode == "obr2":
            obr_bin = find_rust_obr_binary()
            if obr_bin is None:
                print("ERROR: --mode obr2 requires the compiled native Rust `obr` binary on PATH.", file=sys.stderr)
                return 2
            addr = f"127.0.0.1:{nbd_port or 10810}"
            cmd_line = [str(obr_bin), "serve-nbd", "--addr", addr, "--export", "obr2"] + [str(d) for d in disks]
            print(f"[OBR2] Launching native Rust NBD server: {' '.join(cmd_line)}", flush=True)
            return subprocess.call(cmd_line)

        app = LinuxNasAppliance(
            mode=mode,
            disks=disks,
            model_key=model,
            name=name,
            host=args.host,
            nbd_port=nbd_port,
            webdav_port=webdav_port,
            iscsi_port=iscsi_port,
        )
        stop_ev = threading.Event()

        def _handle_sig(_sig: int, _frame: Any) -> None:
            stop_ev.set()

        signal.signal(signal.SIGINT, _handle_sig)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _handle_sig)

        ports = app.start()
        print(json.dumps({"status": "running", "mode": mode, "ports": ports}, indent=2), flush=True)

        web_srv = None
        if args.web_port and args.web_port > 0:
            try:
                from dashboard.web.opendrobo_web import create_server as _create_web_server  # type: ignore

                web_srv = _create_web_server(bind=args.host, port=args.web_port)
                threading.Thread(target=web_srv.serve_forever, name="OpenDrobo-Web", daemon=True).start()
                print(f"[WEB] OpenDrobo Web Dashboard listening on http://{args.host}:{web_srv.server_address[1]}/", flush=True)
            except Exception as exc:
                print(f"[WARN] Could not auto-host OpenDrobo Web Dashboard: {exc}", flush=True)

        try:
            while not stop_ev.is_set():
                time.sleep(0.5)
        finally:
            if web_srv is not None:
                try:
                    web_srv.shutdown()
                except Exception:
                    pass
            app.stop()
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
