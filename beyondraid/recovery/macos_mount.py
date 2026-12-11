"""macOS native helpers for OpenDroboProject (100% Python stdlib, zero external deps).

Provides:
  1. `diskutil` plist parsing (`plistlib`) to enumerate physical `/dev/rdiskN`
     drives with exact byte sizes, media names, and bus protocols while skipping
     virtual APFS synthesized containers and disk images.
  2. Zero-driver strictly Read-Only Finder WebDAV mounting via macOS's built-in
     `mount_webdav -i -o rdonly` (works on Apple Silicon M1–M4 and Intel Macs
     with ZERO kernel extensions and ZERO macFUSE!).
  3. Clean `diskutil unmount` / `umount` teardown on Ctrl+C.

Provided AS-IS under GNU GPL-3.0 with NO warranty.
"""

from __future__ import annotations

import os
import plistlib
import platform
import subprocess
from pathlib import Path
from typing import Any


def parse_diskutil_physical_list(plist_bytes: bytes) -> list[str]:
    """Parse `diskutil list -plist physical` output into sorted whole-disk IDs (e.g. ['disk0', 'disk2'])."""
    data = plistlib.loads(plist_bytes)
    raw = data.get("WholeDisks") or []
    out: list[str] = []
    for item in raw:
        name = str(item).strip()
        if name.startswith("disk") and name[4:].isdigit():
            out.append(name)
    out.sort(key=lambda d: int(d[4:]))
    return out


def parse_diskutil_info(plist_bytes: bytes) -> dict[str, Any]:
    """Parse `diskutil info -plist /dev/diskN` into normalized disk metadata."""
    data = plistlib.loads(plist_bytes)
    size = int(data.get("TotalSize") or data.get("Size") or 0)
    media = str(data.get("MediaName") or data.get("IORegistryEntryName") or "").strip()
    proto = str(data.get("BusProtocol") or "").strip()
    is_internal = bool(data.get("Internal", False))
    is_virtual = bool(data.get("VirtualOrPhysical", "").lower() == "virtual")
    dev_id = str(data.get("DeviceIdentifier") or "").strip()
    return {
        "device_id": dev_id,
        "raw_path": f"/dev/r{dev_id}" if dev_id else "",
        "block_path": f"/dev/{dev_id}" if dev_id else "",
        "size_bytes": size,
        "model": media,
        "protocol": proto,
        "internal": is_internal,
        "virtual": is_virtual,
    }


def iter_macos_physical_disks(max_fallback: int = 32) -> list[tuple[str, int, str, str]]:
    """Enumerate physical whole disks on macOS as `(raw_path, size_bytes, hw_model, protocol)`.

    Uses `diskutil list -plist physical` + `diskutil info -plist` so virtual APFS
    synthesized containers are skipped and real drive capacities/models are reported.
    Falls back to probing `/dev/rdisk0..31` if `diskutil` is unavailable.
    """
    if platform.system() != "Darwin":
        return []

    devices: list[tuple[str, int, str, str]] = []
    try:
        res = subprocess.run(
            ["diskutil", "list", "-plist", "physical"],
            capture_output=True,
            timeout=10,
        )
        if res.returncode == 0 and res.stdout:
            whole_disks = parse_diskutil_physical_list(res.stdout)
            for disk_id in whole_disks:
                info_res = subprocess.run(
                    ["diskutil", "info", "-plist", f"/dev/{disk_id}"],
                    capture_output=True,
                    timeout=10,
                )
                if info_res.returncode == 0 and info_res.stdout:
                    meta = parse_diskutil_info(info_res.stdout)
                    if meta["virtual"]:
                        continue
                    size_b = meta["size_bytes"] if meta["size_bytes"] > 0 else (1 << 45)
                    raw_path = meta["raw_path"] or f"/dev/r{disk_id}"
                    devices.append((raw_path, size_b, meta["model"], meta["protocol"]))
                else:
                    devices.append((f"/dev/r{disk_id}", 1 << 45, "", ""))
            return devices
    except Exception:
        pass

    # Fallback: probe /dev/rdisk0..31 directly
    for idx in range(max_fallback):
        dev = f"/dev/rdisk{idx}"
        if Path(dev).exists():
            devices.append((dev, 1 << 45, "", ""))
    return devices


def discover_macos_drobo_das_drives() -> list[dict[str, Any]]:
    """Detect connected Drobo DAS (5D/5D3/Mini/5C/Gen3) USB/Thunderbolt raw disks on macOS."""
    found: list[dict[str, Any]] = []
    for raw_path, size_b, model, proto in iter_macos_physical_disks():
        ml = model.lower()
        if "drobo" in ml or "trusted mass storage" in ml:
            found.append(
                {
                    "device_id": raw_path,
                    "model": model or "Drobo DAS",
                    "interface": proto or "USB/Thunderbolt DAS",
                    "size": size_b,
                }
            )
    return found


def default_macos_mount_point(label: str = "OpenDrobo") -> str:
    """Choose a safe user-writable mount point on macOS (prefers `/Volumes/<label>` or `~/OpenDrobo`)."""
    safe_label = "".join(c if c.isalnum() or c in "-_" else "_" for c in label).strip("_") or "OpenDrobo"
    vol_path = Path("/Volumes") / safe_label
    if os.geteuid() == 0 or os.access("/Volumes", os.W_OK):
        return str(vol_path)
    return str(Path.home() / safe_label)


def mount_macos_webdav(
    url: str,
    mount_point: str | None = None,
    *,
    open_finder: bool = True,
) -> tuple[bool, str, str]:
    """Mount a strictly Read-Only OpenDrobo WebDAV URL natively in macOS Finder via `mount_webdav`.

    Returns `(ok, mount_point_used, message)`.
    """
    if platform.system() != "Darwin":
        return False, "", "mount_webdav is only available on macOS"

    target = mount_point or default_macos_mount_point()
    mp = Path(target)
    try:
        mp.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # Fallback to user home folder if /Volumes is not writable without sudo
        if target.startswith("/Volumes/"):
            fallback = Path.home() / mp.name
            try:
                fallback.mkdir(parents=True, exist_ok=True)
                mp = fallback
                target = str(mp)
            except OSError as exc2:
                return False, target, f"Cannot create mount directory ({exc}; fallback {exc2})"
        else:
            return False, target, f"Cannot create mount directory {target}: {exc}"

    proc = subprocess.run(
        ["mount_webdav", "-i", "-o", "rdonly", url.rstrip("/"), target],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
        return False, target, err

    if open_finder:
        try:
            subprocess.Popen(
                ["open", target],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass

    return True, target, f"Mounted read-only in macOS Finder at {target}"


def unmount_macos_webdav(mount_point: str) -> tuple[bool, str]:
    """Cleanly unmount a macOS WebDAV mount point via `diskutil unmount` (with `umount` fallback)."""
    if not mount_point or platform.system() != "Darwin":
        return True, ""

    for cmd in (["diskutil", "unmount", mount_point], ["umount", mount_point]):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
            if proc.returncode == 0:
                try:
                    p = Path(mount_point)
                    if p.is_dir() and not any(p.iterdir()):
                        p.rmdir()
                except OSError:
                    pass
                return True, f"Unmounted {mount_point}"
        except Exception:
            continue
    return False, f"Could not unmount {mount_point} cleanly (close any open Finder windows and run: diskutil unmount {mount_point})"
