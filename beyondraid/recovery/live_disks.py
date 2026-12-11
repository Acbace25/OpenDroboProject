"""Cross-platform strictly read-only live physical disk discovery for BeyondRAID packs.

Detects Drobo drives plugged directly into a Windows, Linux, or macOS PC via an external
USB/eSATA caddy, multi-bay dock, SATA HBA, or mSATA adapter — automatically checking both
LBA 0 (HDD) and 4K-aligned LBA 8 (Drobo 5D mSATA cache SSD) for BeyondRAID `DIS` headers
and grouping discovered drives by `Pack UUID`.

NEVER writes a single byte to any physical device.
"""

from __future__ import annotations

import ctypes
import json
import os
import platform
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    __package__ = "beyondraid.recovery"

from .models import SECTOR_BYTES, DisHeader, RmmdHeader

# Windows IOCTL constants (read-only)
_GENERIC_READ = 0x80000000
_FILE_SHARE_READ = 0x00000001
_FILE_SHARE_WRITE = 0x00000002
_OPEN_EXISTING = 3
_IOCTL_DISK_GET_LENGTH_INFO = 0x0007405C


@dataclass(frozen=True)
class LiveBeyondRaidDisk:
    """One live physical block device identified as a BeyondRAID member disk."""

    device_path: str
    size_bytes: int
    hw_model: str
    hw_serial: str
    dis: DisHeader
    dis_lba: int
    rmmd: RmmdHeader | None

    @property
    def role(self) -> str:
        return "CACHE SSD" if self.dis.is_cache_ssd else "DATA HDD"


@dataclass(frozen=True)
class LivePackGroup:
    """Collection of live physical disks sharing the same BeyondRAID Pack UUID."""

    pack_id: int
    pack_uuid: bytes
    model: str
    layout_major: int
    layout_minor: int
    active_ld_mask: int
    disks: tuple[LiveBeyondRaidDisk, ...]

    @property
    def expected_lds(self) -> list[int]:
        return [bit for bit in range(16) if self.active_ld_mask & (1 << bit)]

    @property
    def present_lds(self) -> list[int]:
        return sorted(d.dis.ld for d in self.disks)

    @property
    def missing_lds(self) -> list[int]:
        present = set(self.present_lds)
        return [ld for ld in self.expected_lds if ld not in present]

    @property
    def data_disk_paths(self) -> list[str]:
        return [d.device_path for d in self.disks if not d.dis.is_cache_ssd]

    @property
    def all_disk_paths(self) -> list[str]:
        return [d.device_path for d in self.disks]


@dataclass(frozen=True)
class LiveScanReport:
    """Result of scanning all attached physical drives on the host OS."""

    os_name: str
    packs: tuple[LivePackGroup, ...]
    scanned_devices: int
    permission_errors: tuple[str, ...]
    notes: tuple[str, ...]


def _win_disk_length(device_path: str) -> int:
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    invalid_handle = wintypes.HANDLE(-1).value
    handle = kernel32.CreateFileW(
        device_path,
        _GENERIC_READ,
        _FILE_SHARE_READ | _FILE_SHARE_WRITE,
        None,
        _OPEN_EXISTING,
        0,
        None,
    )
    if handle == invalid_handle:
        err = ctypes.get_last_error()
        if err == 5:
            raise PermissionError(f"Access denied opening {device_path} (run as Administrator)")
        raise OSError(err, f"Failed to open {device_path} (WinError {err})")
    try:
        length = ctypes.c_int64(0)
        returned = wintypes.DWORD(0)
        ok = kernel32.DeviceIoControl(
            handle,
            _IOCTL_DISK_GET_LENGTH_INFO,
            None,
            0,
            ctypes.byref(length),
            ctypes.sizeof(length),
            ctypes.byref(returned),
            None,
        )
        if not ok:
            err = ctypes.get_last_error()
            raise OSError(err, f"IOCTL_DISK_GET_LENGTH_INFO failed on {device_path} (WinError {err})")
        return int(length.value)
    finally:
        kernel32.CloseHandle(handle)


def _win_wmi_disk_meta() -> dict[int, tuple[str, str]]:
    meta: dict[int, tuple[str, str]] = {}
    try:
        res = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-Disk | Select-Object Number,Model,SerialNumber | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0 or not res.stdout.strip():
            return meta
        parsed = json.loads(res.stdout)
        if isinstance(parsed, dict):
            parsed = [parsed]
        for row in parsed:
            num = int(row.get("Number", -1))
            if num >= 0:
                meta[num] = (
                    str(row.get("Model") or "").strip(),
                    str(row.get("SerialNumber") or "").strip(),
                )
    except Exception:
        pass
    return meta


def _probe_device_read_only(
    dev_path: str, size_bytes: int, hw_model: str, hw_serial: str
) -> LiveBeyondRaidDisk | None:
    """Open one raw device strictly read-only and parse BeyondRAID DIS (LBA 0 or 8) + RMMD."""
    with open(dev_path, "rb", buffering=0) as fh:
        try:
            dis, dis_lba = DisHeader.parse_from_stream(fh)
        except ValueError:
            return None

        rmmd: RmmdHeader | None = None
        for lba in (dis.primary_rmmd_lba, dis.backup_rmmd_lba, 1152):
            if lba and (lba + 8) * SECTOR_BYTES <= size_bytes:
                try:
                    # 4Kn-safe aligned read covering the RMMD sector
                    aligned_off = (lba * SECTOR_BYTES) & ~4095
                    inner_off = (lba * SECTOR_BYTES) - aligned_off
                    fh.seek(aligned_off)
                    chunk = fh.read(8192)
                    if len(chunk) >= inner_off + SECTOR_BYTES:
                        cand = RmmdHeader.parse(chunk[inner_off : inner_off + SECTOR_BYTES])
                        if cand.crc_ok:
                            rmmd = cand
                            break
                except (OSError, ValueError):
                    pass

    return LiveBeyondRaidDisk(
        device_path=dev_path,
        size_bytes=size_bytes,
        hw_model=hw_model,
        hw_serial=hw_serial,
        dis=dis,
        dis_lba=dis_lba,
        rmmd=rmmd,
    )


def _iter_linux_block_devices() -> list[tuple[str, int, str, str]]:
    """Enumerate whole physical block devices on Linux via `/sys/block`."""
    devices: list[tuple[str, int, str, str]] = []
    sys_block = Path("/sys/block")
    if not sys_block.is_dir():
        return devices
    skip_prefixes = ("loop", "ram", "dm-", "md", "zram", "sr", "fd", "nbd")
    for entry in sorted(sys_block.iterdir()):
        name = entry.name
        if name.startswith(skip_prefixes):
            continue
        dev_path = f"/dev/{name}"
        if not Path(dev_path).exists():
            continue
        try:
            sectors = int((entry / "size").read_text("ascii").strip())
        except Exception:
            continue
        if sectors <= 2048:
            continue
        vendor = ""
        model = ""
        serial = ""
        for fname, target in (("vendor", "v"), ("model", "m"), ("serial", "s")):
            p = entry / "device" / fname
            if p.is_file():
                try:
                    val = p.read_text("ascii", errors="replace").strip()
                    if target == "v":
                        vendor = val
                    elif target == "m":
                        model = val
                    else:
                        serial = val
                except Exception:
                    pass
        hw_model = f"{vendor} {model}".strip()
        devices.append((dev_path, sectors * SECTOR_BYTES, hw_model, serial))
    return devices


def scan_live_beyondraid_disks(max_win_drives: int = 32) -> LiveScanReport:
    """Scan all locally attached physical drives read-only for BeyondRAID member disks."""
    os_name = platform.system()
    found: list[LiveBeyondRaidDisk] = []
    perm_errors: list[str] = []
    notes: list[str] = []
    scanned = 0

    if os_name == "Windows":
        wmi_meta = _win_wmi_disk_meta()
        for idx in range(max_win_drives):
            dev = rf"\\.\PhysicalDrive{idx}"
            try:
                sz = _win_disk_length(dev)
            except PermissionError as exc:
                perm_errors.append(str(exc))
                continue
            except OSError:
                continue
            scanned += 1
            hw_model, hw_serial = wmi_meta.get(idx, ("", ""))
            try:
                disk = _probe_device_read_only(dev, sz, hw_model, hw_serial)
                if disk is not None:
                    found.append(disk)
            except PermissionError:
                perm_errors.append(f"Access denied reading {dev} (run as Administrator)")
            except OSError:
                continue
        if perm_errors and not found:
            notes.append(
                "Run PowerShell / Command Prompt / OpenDrobo Launcher as Administrator "
                "to read raw \\\\.\\PhysicalDriveN devices on Windows."
            )

    elif os_name == "Linux":
        for dev, sz, hw_model, hw_serial in _iter_linux_block_devices():
            scanned += 1
            try:
                disk = _probe_device_read_only(dev, sz, hw_model, hw_serial)
                if disk is not None:
                    found.append(disk)
            except PermissionError:
                perm_errors.append(f"Permission denied reading {dev} (run with sudo)")
            except OSError:
                continue
        if perm_errors and not found:
            notes.append("Run with `sudo` (or add user to the `disk` group) to scan raw `/dev/sd*` devices.")

    elif os_name == "Darwin":
        from .macos_mount import iter_macos_physical_disks

        for dev, sz, hw_model, proto in iter_macos_physical_disks():
            scanned += 1
            try:
                disk = _probe_device_read_only(dev, sz, hw_model, proto)
                if disk is not None:
                    found.append(disk)
            except PermissionError:
                perm_errors.append(f"Permission denied reading {dev} (run with sudo or recover_macos.command)")
            except OSError:
                continue
        if perm_errors and not found:
            notes.append(
                "Run with `sudo` (or double-click `recover_macos.command`) to scan raw `/dev/rdisk*` devices. "
                "If macOS reports Resource Busy on an auto-mounted disk, run `diskutil unmountDisk /dev/diskN` (never click Initialize!)."
            )
    else:
        notes.append(f"Live raw disk auto-discovery is not implemented on {os_name}; pass disk paths explicitly.")

    return group_live_disks(os_name, found, scanned, perm_errors, notes)


def group_live_disks(
    os_name: str,
    disks: list[LiveBeyondRaidDisk],
    scanned_devices: int = 0,
    permission_errors: list[str] | None = None,
    notes: list[str] | None = None,
) -> LiveScanReport:
    """Group discovered `LiveBeyondRaidDisk` entries into packs by `(pack_id, pack_uuid)`."""
    by_pack: dict[tuple[int, bytes], list[LiveBeyondRaidDisk]] = {}
    for d in disks:
        by_pack.setdefault((d.dis.pack_id, d.dis.pack_uuid), []).append(d)

    groups: list[LivePackGroup] = []
    for (pack_id, pack_uuid), members in by_pack.items():
        members_sorted = tuple(sorted(members, key=lambda m: (m.dis.ld, m.device_path)))
        first = members_sorted[0].dis
        mask = 0
        for m in members_sorted:
            mask |= m.dis.active_ld_mask
        groups.append(
            LivePackGroup(
                pack_id=pack_id,
                pack_uuid=pack_uuid,
                model=first.model or "Drobo",
                layout_major=first.global_meta_major,
                layout_minor=first.global_meta_minor,
                active_ld_mask=mask,
                disks=members_sorted,
            )
        )

    groups.sort(key=lambda g: (-len(g.disks), g.pack_uuid.hex()))
    return LiveScanReport(
        os_name=os_name,
        packs=tuple(groups),
        scanned_devices=scanned_devices,
        permission_errors=tuple(permission_errors or ()),
        notes=tuple(notes or ()),
    )


def format_live_scan_report(report: LiveScanReport) -> str:
    """Render a clean human-readable terminal summary of live plugged-in BeyondRAID drives."""
    lines = [
        f"=== LIVE PHYSICAL BEYONDRAID SCAN ({report.os_name} — {report.scanned_devices} drive(s) probed) ==="
    ]
    if not report.packs:
        lines.append("  No live BeyondRAID physical drives detected.")
    for idx, grp in enumerate(report.packs, 1):
        fam = {0: "DAS", 1: "iSCSI", 2: "NAS"}.get(grp.layout_major, f"Family-{grp.layout_major}")
        miss = (
            f" | MISSING LD(s): {grp.missing_lds} (degraded reconstruction active!)"
            if grp.missing_lds
            else " | ALL active LDs present"
        )
        lines.append(
            f"\nPack #{idx}: {grp.model!r} | Layout={grp.layout_major}/{grp.layout_minor} ({fam}) "
            f"| UUID={grp.pack_uuid.hex()} | UnitID=0x{grp.pack_id:08X}{miss}"
        )
        for d in grp.disks:
            gib = d.size_bytes / (1024**3)
            lba_tag = f"DIS@LBA{d.dis_lba}" if d.dis_lba else "DIS@LBA0"
            hw = f" [{d.hw_model}]" if d.hw_model else ""
            lines.append(
                f"  LD #{d.dis.ld} [{d.role:9s}] {d.device_path:<22s} ({gib:7.2f} GiB) "
                f"| {lba_tag} | RMMD={'OK' if (d.rmmd and d.rmmd.crc_ok) else 'BAD'}{hw}"
            )
    if report.permission_errors:
        lines.append(f"\nPermission warnings ({len(report.permission_errors)} device(s) skipped):")
        for err in report.permission_errors[:4]:
            lines.append(f"  ! {err}")
    for note in report.notes:
        lines.append(f"\nTip: {note}")
    return "\n".join(lines)


if __name__ == "__main__":
    print(format_live_scan_report(scan_live_beyondraid_disks()))
