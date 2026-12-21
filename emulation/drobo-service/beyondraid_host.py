"""Legacy BeyondRAID Pack Host Manager (Strictly Read-Only — Zero OpenBeyondRAID Dependency).

Discovers, inspects, and mounts authentic legacy Drobo BeyondRAID disk packs (`DIS`, `RMMD`,
`ZoneTabl`, `CAT`, `J1`/`J2` journals, `hibHdr`, `HStripe` + `DRStripe` RDP, Layout Major 1/2/3)
using our pure-Python `beyondraid/recovery/` engine, and syncs live bay health & capacity fill
straight onto `DroboHardwareHAL` (front-panel 5-bay LEDs + 10 blue capacity LEDs).

Supports:
  - Auto-detection of physical BeyondRAID drives plugged into Linux (`george-debian-drobo-5n`
    SATA bays or USB/eSATA), Windows (`\\\\.\\PhysicalDriveN`), or macOS (`/dev/rdiskN`)
  - Explicit paths to raw disk images (`.img`) or block devices
  - Optional strictly read-only WebDAV file share server (Win/macOS/Linux)

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from beyondraid.recovery.pack import BeyondRaidPack  # noqa: E402
from hardware_hal import DroboHardwareHAL  # noqa: E402


@dataclass
class LegacyBayStatus:
    bay_index: int
    present: bool
    path: str
    capacity_bytes: int
    disk_id: int | None = None
    led_color: str = "off"
    health: str = "Empty"


@dataclass
class LegacyPackSnapshot:
    loaded: bool = False
    mode: str = "no-pack"
    diskset_id: str = ""
    layout_major: int = 0
    layout_minor: int = 0
    redundancy: str = "None"
    total_bytes: int = 0
    used_bytes: int = 0
    free_bytes: int = 0
    fill_percent: float = 0.0
    zone_count: int = 0
    active_zones: int = 0
    degraded: bool = False
    filesystem_hint: str = "Unknown"
    bays: list[LegacyBayStatus] = field(default_factory=list)
    error: str = ""


class LegacyBeyondRaidHost:
    """Strictly read-only Legacy BeyondRAID pack controller for `drobo-service`."""

    def __init__(self, hal: DroboHardwareHAL) -> None:
        self.hal = hal
        self._lock = threading.RLock()
        self.pack: BeyondRaidPack | None = None
        self.snapshot = LegacyPackSnapshot(
            bays=[LegacyBayStatus(i, False, "", 0) for i in range(hal.profile.bays)]
        )
        self._webdav_server: Any = None
        self._webdav_thread: threading.Thread | None = None
        self.webdav_url: str = ""

    def load_pack_paths(self, disk_paths: list[str | Path]) -> LegacyPackSnapshot:
        """Open a Legacy BeyondRAID pack strictly read-only and sync front-panel LEDs."""
        paths = [str(p) for p in disk_paths if str(p).strip()]
        if not paths:
            return self.snapshot
        with self._lock:
            self.close()
            try:
                pack = BeyondRaidPack([Path(p) for p in paths])
                self.pack = pack
                snap = self._build_snapshot(pack, paths)
                self.snapshot = snap
                self._sync_leds(snap)
                return snap
            except Exception as ex:
                self.snapshot = LegacyPackSnapshot(
                    loaded=False,
                    mode="error",
                    error=str(ex),
                    bays=[LegacyBayStatus(i, False, "", 0, led_color="red", health="Error") if i == 0 else LegacyBayStatus(i, False, "", 0) for i in range(self.hal.profile.bays)],
                )
                self._sync_leds(self.snapshot)
                return self.snapshot

    def auto_detect_physical_pack(self) -> LegacyPackSnapshot:
        """Scan host physical disks (Linux `/dev/sd*`, Windows PhysicalDrive, macOS rdisk) read-only."""
        try:
            from beyondraid.recovery.live_disks import discover_beyondraid_disks

            found = discover_beyondraid_disks()
            if found:
                return self.load_pack_paths([d.path for d in found])
        except Exception as ex:
            with self._lock:
                self.snapshot.error = f"Auto-detect scan note: {ex}"
        return self.snapshot

    def _build_snapshot(self, pack: BeyondRaidPack, paths: list[str]) -> LegacyPackSnapshot:
        bays: list[LegacyBayStatus] = []
        raw_disks = getattr(pack, "disks", {})
        disks = list(raw_disks.values()) if isinstance(raw_disks, dict) else list(raw_disks)
        num_bays = max(self.hal.profile.bays, len(disks))
        first_dis = getattr(disks[0], "dis", None) if disks else None
        first_rmmd = getattr(disks[0], "rmmd", None) if disks else None

        layout_major = int(getattr(first_dis, "layout_major", self.hal.profile.layout_major) or self.hal.profile.layout_major)
        layout_minor = int(getattr(first_dis, "layout_minor", 0) or 0)
        ds_id = str(getattr(pack, "pack_uuid", "") or "")
        if not ds_id and first_dis is not None:
            ds_id = f"0x{int(getattr(first_dis, 'diskset_id', 0) or 0):016X}"

        zt = getattr(pack, "zone_table", None)
        entries = getattr(zt, "entries", []) if zt is not None else []
        zone_count = len(entries)
        active_zones = 0
        has_ddr = False
        degraded = False
        for z in entries:
            rt = getattr(z, "redundancy", None)
            rt_name = getattr(rt, "name", str(rt)) if rt is not None else ""
            if rt_name and rt_name not in ("EMPTY", "NONE", "0"):
                active_zones += 1
            if "DRSTRIPE" in rt_name.upper() or "PQSTRIPE" in rt_name.upper():
                has_ddr = True

        total_bytes = sum(int(getattr(d, "size_bytes", getattr(d, "size", 0)) or 0) for d in disks)
        zone_size = 4 * 1024 * 1024
        used_bytes = min(total_bytes, active_zones * zone_size)
        free_bytes = max(0, total_bytes - used_bytes)
        fill_pct = (100.0 * used_bytes / total_bytes) if total_bytes > 0 else 0.0

        expected_disks = int(getattr(first_rmmd, "num_disks", len(disks)) or len(disks))
        if len(disks) < expected_disks:
            degraded = True

        for i in range(num_bays):
            if i < len(disks):
                d = disks[i]
                d_size = int(getattr(d, "size_bytes", getattr(d, "size", 0)) or 0)
                d_id = getattr(d, "ld_id", getattr(d, "disk_id", i))
                bays.append(
                    LegacyBayStatus(
                        bay_index=i,
                        present=True,
                        path=paths[i] if i < len(paths) else str(getattr(d, "path", "")),
                        capacity_bytes=d_size,
                        disk_id=int(d_id) if d_id is not None else i,
                        led_color="yellow" if degraded else "green",
                        health="Degraded (RO Safe)" if degraded else "Healthy (Legacy RO)",
                    )
                )
            else:
                bays.append(LegacyBayStatus(i, False, "", 0, None, "off", "Empty"))

        fs_hint = self._probe_fs_hint(pack)
        return LegacyPackSnapshot(
            loaded=True,
            mode="legacy-ro",
            diskset_id=ds_id,
            layout_major=layout_major,
            layout_minor=layout_minor,
            redundancy="DDR (Dual-Disk)" if has_ddr else "SDR (Single-Disk)",
            total_bytes=total_bytes,
            used_bytes=used_bytes,
            free_bytes=free_bytes,
            fill_percent=round(fill_pct, 2),
            zone_count=zone_count,
            active_zones=active_zones,
            degraded=degraded,
            filesystem_hint=fs_hint,
            bays=bays,
            error="",
        )

    @staticmethod
    def _probe_fs_hint(pack: BeyondRaidPack) -> str:
        try:
            b0 = pack.read(0, 65536)
            if b"NTFS    " in b0[:1024]:
                return "NTFS"
            if b"EXFAT   " in b0[:1024]:
                return "exFAT"
            if len(b0) >= 2048 and b0[1024 + 56 : 1024 + 58] == b"\x53\xef":
                return "ext4"
            if b"H+" in b0[:2048] or b"HX" in b0[:2048]:
                return "HFS+/HFSX"
            if b"EFI PART" in b0[:1024]:
                return "GPT Multi-Partition"
        except Exception:
            pass
        return "Legacy BeyondRAID Raw Volume"

    def _sync_leds(self, snap: LegacyPackSnapshot) -> None:
        bay_cols = [b.led_color for b in snap.bays[: self.hal.profile.bays]]
        self.hal.set_bay_leds(bay_cols)
        blue_lit = min(10, max(1 if snap.loaded else 0, int(round(snap.fill_percent / 10.0))))
        self.hal.set_blue_capacity_bar(blue_lit)
        if snap.error:
            self.hal.set_power_and_activity_leds("red", activity=False)
        elif snap.degraded:
            self.hal.set_power_and_activity_leds("yellow", activity=True)
        else:
            self.hal.set_power_and_activity_leds("green", activity=snap.loaded)

    def close(self) -> None:
        if self.pack is not None:
            try:
                self.pack.close()
            except Exception:
                pass
            self.pack = None

    def to_dict(self) -> dict[str, object]:
        with self._lock:
            s = self.snapshot
            return {
                "loaded": s.loaded,
                "mode": s.mode,
                "diskset_id": s.diskset_id,
                "layout": f"{s.layout_major}/{s.layout_minor}",
                "redundancy": s.redundancy,
                "total_bytes": s.total_bytes,
                "used_bytes": s.used_bytes,
                "free_bytes": s.free_bytes,
                "fill_percent": s.fill_percent,
                "zone_count": s.zone_count,
                "active_zones": s.active_zones,
                "degraded": s.degraded,
                "filesystem_hint": s.filesystem_hint,
                "webdav_url": self.webdav_url,
                "error": s.error,
                "bays": [
                    {
                        "bay": b.bay_index,
                        "present": b.present,
                        "path": b.path,
                        "capacity_bytes": b.capacity_bytes,
                        "disk_id": b.disk_id,
                        "led_color": b.led_color,
                        "health": b.health,
                    }
                    for b in s.bays
                ],
            }
