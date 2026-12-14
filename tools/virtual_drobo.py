#!/usr/bin/env python3
"""OpenDrobo Virtual Drobo Appliance — Software-Defined Drobo 5N Simulator.

Combines three real OpenDroboProject engines into one cross-platform, zero-dependency,
PyInstaller-packable (`.exe` / `.app` / Linux) Virtual Drobo 5N appliance:

  1. **Storage Layer (`OpenBeyondRAID v1` / `OBR1`)**:
     Backed by real mixed-drive-size Copy-on-Write bay files (or raw disks) via
     `beyondraid.open_beyondraid.OpenBeyondRaidPool` — supporting bay-order independence,
     per-block CRC32C self-healing (`scrub`), live crash-safe `SDR <-> DDR` relayout,
     and optional simultaneous Read/Write NBD export (`--nbd-port 10810`).
  2. **PMU Hardware Layer (Tier 1 `MSP430F2252` CPU Emulator)**:
     Boots real TI `MSP430F2252` machine code (`App_Immortal_v124`) from reset vector
     `0xFFFE` via `tools/msp430-pmu/msp430_sim.py` and serves live UART `'V'` / `'S'`
     responses (`1.0.0x307C`, `FCTL3 unlocks=0`).
  3. **Management Plane (Authentic Drobo 5N LAN Wire Protocol)**:
     Speaks real Drobo 5N TCP `5000` (`DRINASD\\0` `<ESATMUpdate>` XML), TCP `5001`
     (`DRINETTM` `<TMCmd>` API + `CmdID 51` VxWorks-style console), and UDP `5002`
     discovery — so **OpenDrobo Web Dashboard**, **`drobo_vitals.py`**, and the
     **OpenDrobo Android App** connect to it live just like a physical Drobo 5N!

Note on architecture:
  This is a **clean-room `OpenBeyondRAID v1` (`OBR1`) software-defined appliance** with
  real Tier 1 MSP430 PMU silicon emulation. It is NOT a legacy BeyondRAID read/write
  writer (legacy BeyondRAID packs are always handled strictly read-only by
  `python -m beyondraid.recovery`).

Quick Start:
    # Start a Virtual Drobo 5N on localhost (creates a 4-bay mixed-size OBR1 pool):
    python tools/virtual_drobo.py --dir ./my_virtual_drobo

    # Then open OpenDrobo Web Dashboard and connect to 127.0.0.1!
    python dashboard/web/opendrobo_web.py

    # Optional: also expose the live R/W OBR1 pool over NBD (for Linux/WSL2/NAS mounting):
    python tools/virtual_drobo.py --dir ./my_virtual_drobo --nbd-port 10810

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import html
import re
import socket
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Ensure repo root and PMU tools dir are importable whether run as script or frozen .exe
_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
_PMU_DIR = _THIS_DIR / "msp430-pmu"
for _p in (str(_REPO_ROOT), str(_PMU_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from beyondraid.open_beyondraid.nbd_rw import ReadWriteNbdServer  # noqa: E402
from beyondraid.open_beyondraid.pool import OpenBeyondRaidPool  # noqa: E402

try:
    from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt  # noqa: E402
    from msp430_sim import Msp430F2252Sim, SR_GIE  # noqa: E402
except ImportError:  # pragma: no cover
    DEFAULT_STOCK_TXT = None  # type: ignore[assignment]
    build_immortal_memory = None  # type: ignore[assignment]
    parse_ti_txt = None  # type: ignore[assignment]
    Msp430F2252Sim = None  # type: ignore[assignment]
    SR_GIE = 0x0008

MAGIC_CMD = b"DRINETTM"
MAGIC_NOTIFY = b"DRINASD\x00"
HDR_LEN = 16


def _pack_frame(magic: bytes, cmd: int, body: bytes, *, ver: int = 0x01, sub: int = 0x00) -> bytes:
    return magic + bytes([cmd & 0xFF, ver & 0xFF, sub & 0xFF, 0x00]) + struct.pack(">I", len(body)) + body


def _recv_exact(sock: socket.socket, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        try:
            chunk = sock.recv(n - len(buf))
        except (socket.timeout, OSError):
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _read_frame(sock: socket.socket) -> tuple[bytes, int, int, bytes] | None:
    hdr = _recv_exact(sock, HDR_LEN)
    if hdr is None:
        return None
    magic = hdr[:8]
    cmd = hdr[8]
    sub = hdr[10]
    length = struct.unpack(">I", hdr[12:16])[0]
    if length > 4 * 1024 * 1024:
        return None
    body = _recv_exact(sock, length) if length else b""
    if body is None:
        return None
    return magic, cmd, sub, body


def _boot_emulated_pmu() -> tuple[Any, str, str, int]:
    """Boot real TI MSP430F2252 Immortal PMU v124 firmware if stock image is available."""
    if Msp430F2252Sim is None or DEFAULT_STOCK_TXT is None or not Path(DEFAULT_STOCK_TXT).is_file():
        return None, "1.0.0x307C (fallback)", "s", 0
    stock_mem = parse_ti_txt(DEFAULT_STOCK_TXT)
    immortal_mem, _ = build_immortal_memory(stock_mem, layer="app-only", power_on="stay-off", version=124)
    sim = Msp430F2252Sim(immortal_mem)
    sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
    sim.run_until(max_steps=60_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE))
    ver_str = sim.query_uart("V").rstrip(b"\x00\r\n").decode("ascii", errors="replace") or "1.0.0x307C"
    state_str = sim.query_uart("S").rstrip(b"\x00\r\n").decode("ascii", errors="replace") or "s"
    unlocks = sum(1 for e in sim.flash_events if e.kind == "fctl3_unlock")
    return sim, ver_str, state_str, unlocks


def prepare_virtual_pool(
    pool_dir: Path,
    *,
    bay_sizes_mib: tuple[int, ...] = (2, 3, 4, 6),
    redundancy: int = 1,
    block_size: int = 4096,
    fsync: bool = True,
) -> tuple[OpenBeyondRaidPool, list[Path]]:
    """Open an existing Virtual Drobo OBR1 pool directory or create a mixed-size one."""
    pool_dir = Path(pool_dir)
    pool_dir.mkdir(parents=True, exist_ok=True)
    existing = sorted(pool_dir.glob("bay*.img"))
    if existing:
        pool = OpenBeyondRaidPool.open(existing, fsync=fsync)
        return pool, existing

    paths: list[Path] = []
    for idx, size_mib in enumerate(bay_sizes_mib):
        p = pool_dir / f"bay{idx}.img"
        with p.open("wb") as fh:
            fh.truncate(max(1, int(size_mib)) * 1024 * 1024)
        paths.append(p)

    pool = OpenBeyondRaidPool.create(paths, block_size=block_size, redundancy=redundancy, fsync=fsync)
    # Seed a small welcome block so the pool has a live allocated stripe ready for scrub/relayout demos
    banner = (
        b"OpenDrobo Virtual Appliance (OBR1) -- Clean-room mixed-size CoW storage pool.\n"
        b"Edit via NBD (--nbd-port) or test live CRC32C scrub & SDR<->DDR relayout from Dashboard.\n"
    )
    pool.write_bytes(0, banner)
    return pool, paths


class VirtualDroboServer:
    """Software-defined Virtual Drobo 5N appliance backed by OpenBeyondRAID v1 & MSP430 sim."""

    def __init__(
        self,
        pool: OpenBeyondRaidPool,
        *,
        host: str = "127.0.0.1",
        notify_port: int = 5000,
        cmd_port: int = 5001,
        discovery_port: int = 5002,
        nbd_port: int | None = None,
        name: str = "OpenDrobo-Virtual-5N",
        serial: str = "ODV5N0000001",
        enable_pmu_sim: bool = True,
    ) -> None:
        self.pool = pool
        self.host = host
        self.requested_notify_port = notify_port
        self.requested_cmd_port = cmd_port
        self.requested_discovery_port = discovery_port
        self.requested_nbd_port = nbd_port
        self.name = name
        self.serial = serial
        self.started_at = time.monotonic()

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._notify_sock: socket.socket | None = None
        self._cmd_sock: socket.socket | None = None
        self._udp_sock: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self._client_socks: set[socket.socket] = set()
        self._nbd_server: ReadWriteNbdServer | None = None

        self.notify_port = 0
        self.cmd_port = 0
        self.discovery_port = 0
        self.nbd_port = 0

        # Live front-panel LED & mode state
        self.dim_level = 25
        self.night_mode = False
        self.blue_mask = 0x001
        self.power_led = "green"
        self.bay_override: str | None = None
        self.last_cmd_log: list[str] = []

        # Tier 1 MSP430F2252 PMU emulator
        if enable_pmu_sim:
            self.pmu_sim, self.pmu_version, self.pmu_state, self.pmu_fctl3_unlocks = _boot_emulated_pmu()
        else:
            self.pmu_sim = None
            self.pmu_version = "1.0.0x307C (sim disabled)"
            self.pmu_state = "s"
            self.pmu_fctl3_unlocks = 0

    def __enter__(self) -> "VirtualDroboServer":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def start(self) -> dict[str, int]:
        self._stop_event.clear()

        self._notify_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._notify_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._notify_sock.bind((self.host, self.requested_notify_port))
        self._notify_sock.listen(8)
        self._notify_sock.settimeout(0.25)
        self.notify_port = int(self._notify_sock.getsockname()[1])

        self._cmd_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._cmd_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._cmd_sock.bind((self.host, self.requested_cmd_port))
        self._cmd_sock.listen(8)
        self._cmd_sock.settimeout(0.25)
        self.cmd_port = int(self._cmd_sock.getsockname()[1])

        if self.requested_discovery_port >= 0:
            try:
                udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                udp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                udp.bind((self.host, self.requested_discovery_port))
                udp.settimeout(0.25)
                self._udp_sock = udp
                self.discovery_port = int(udp.getsockname()[1])
            except OSError:
                self._udp_sock = None
                self.discovery_port = 0

        if self.requested_nbd_port is not None:
            self._nbd_server = ReadWriteNbdServer(
                self.pool,
                host=self.host,
                port=self.requested_nbd_port,
                export_name="obr1",
            )
            self.nbd_port = self._nbd_server.start()

        for target, tname in (
            (self._accept_notify_loop, "VirtualDrobo-Notify5000"),
            (self._accept_cmd_loop, "VirtualDrobo-Cmd5001"),
        ):
            t = threading.Thread(target=target, name=tname, daemon=True)
            t.start()
            self._threads.append(t)

        if self._udp_sock is not None:
            t_udp = threading.Thread(target=self._udp_discovery_loop, name="VirtualDrobo-UDP5002", daemon=True)
            t_udp.start()
            self._threads.append(t_udp)

        return {
            "notify_port": self.notify_port,
            "cmd_port": self.cmd_port,
            "discovery_port": self.discovery_port,
            "nbd_port": self.nbd_port,
        }

    def stop(self) -> None:
        self._stop_event.set()
        if self._nbd_server is not None:
            self._nbd_server.stop()
            self._nbd_server = None
        for sk in (self._notify_sock, self._cmd_sock, self._udp_sock):
            if sk is not None:
                try:
                    sk.close()
                except OSError:
                    pass
        self._notify_sock = None
        self._cmd_sock = None
        self._udp_sock = None

        with self._lock:
            clients = list(self._client_socks)
        for c in clients:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                c.close()
            except OSError:
                pass

        for t in self._threads:
            t.join(timeout=2.0)
        self._threads.clear()

    # --- Protocol XML builders backed by live OBR1 pool ---

    def _build_esaupdate_xml(self) -> bytes:
        with self._lock:
            s = self.pool.summary()
            total = int(s["usable_capacity"])
            used = int(s["allocated_stripes"]) * int(s["block_size"])
            free = max(0, total - used)

            disks_sorted = sorted(self.pool.disks.values(), key=lambda d: d.path.name)
            slot_xml_parts: list[str] = []
            for slot_idx in range(5):
                if slot_idx < len(disks_sorted):
                    d = disks_sorted[slot_idx]
                    phys_bytes = d.path.stat().st_size if d.path.exists() else d.total_chunks * d.block_size
                    slot_xml_parts.append(
                        f"<n{slot_idx}>"
                        f"<mSlotNumber>{slot_idx}</mSlotNumber>"
                        f"<mStatus>1</mStatus>"
                        f"<mDiskState>16</mDiskState>"
                        f"<mErrorCount>0</mErrorCount>"
                        f"<mTemperature>{31 + slot_idx}</mTemperature>"
                        f"<mMake>OBR1 Virtual Bay ({html.escape(d.path.name)})</mMake>"
                        f"<mDiskFwRev>OBR1-v1</mDiskFwRev>"
                        f"<mSerial>{d.disk_uuid[:12].upper()}</mSerial>"
                        f"<mPhysicalCapacity>{phys_bytes}</mPhysicalCapacity>"
                        f"<SSDLifeRemaining>100</SSDLifeRemaining>"
                        f"<mDiskType>0</mDiskType>"
                        f"<RotationalSpeed>7200</RotationalSpeed>"
                        f"</n{slot_idx}>"
                    )
                else:
                    slot_xml_parts.append(
                        f"<n{slot_idx}>"
                        f"<mSlotNumber>{slot_idx}</mSlotNumber>"
                        f"<mStatus>128</mStatus>"
                        f"<mDiskState>0</mDiskState>"
                        f"<mErrorCount>0</mErrorCount>"
                        f"<mTemperature>0</mTemperature>"
                        f"<mMake></mMake>"
                        f"<mDiskFwRev></mDiskFwRev>"
                        f"<mSerial></mSerial>"
                        f"<mPhysicalCapacity>0</mPhysicalCapacity>"
                        f"<SSDLifeRemaining></SSDLifeRemaining>"
                        f"<mDiskType>0</mDiskType>"
                        f"<RotationalSpeed>0</RotationalSpeed>"
                        f"</n{slot_idx}>"
                    )

            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                "<ESATMUpdate>"
                "<mModel>Drobo 5N (Virtual OBR1)</mModel>"
                f"<mName>{html.escape(self.name)}</mName>"
                f"<mSerial>{html.escape(self.serial)}</mSerial>"
                "<mVersion>4.2.1-ODP-VIRTUAL-OBR1</mVersion>"
                "<mReleaseDate>OpenDroboProject</mReleaseDate>"
                "<mStatus>32768</mStatus>"
                "<DNASStatus>0</DNASStatus>"
                f"<mTotalCapacityProtected>{total}</mTotalCapacityProtected>"
                f"<mUsedCapacityProtected>{used}</mUsedCapacityProtected>"
                f"<mFreeCapacityProtected>{free}</mFreeCapacityProtected>"
                "<mYellowThreshold>8500</mYellowThreshold>"
                "<mRedThreshold>9500</mRedThreshold>"
                "<mRelayoutCount>0</mRelayoutCount>"
                f"<mSlotsExp>{''.join(slot_xml_parts)}</mSlotsExp>"
                "</ESATMUpdate>\x00"
            )
            return xml.encode("utf-8")

    def _wrap_tm_reply(self, cmd_id: int, details: str, *, result: int = 0) -> bytes:
        xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f"<TMCmdReply><CmdID>{cmd_id}</CmdID><Result>{result}</Result>"
            f"<ResultDetails>{html.escape(details)}</ResultDetails></TMCmdReply>\x00"
        )
        return xml.encode("utf-8")

    def execute_console_command(self, cmdline: str) -> str:
        """Execute a `CmdID 51` console command against the live OBR1 pool & MSP430 sim."""
        cmdline = cmdline.strip()
        with self._lock:
            self.last_cmd_log.append(cmdline)
            self.last_cmd_log = self.last_cmd_log[-50:]

        low = cmdline.lower()
        parts = cmdline.split()
        verb = parts[0].lower() if parts else ""

        if verb in ("", "help"):
            return (
                "OpenDrobo Virtual 5N Console (OBR1 + Tier 1 MSP430F2252 PMU Sim)\n"
                "Commands:\n"
                "  listSlots         - Live OpenBeyondRAID v1 bay inventory & health\n"
                "  capacity          - Live OBR1 mixed-drive usable/used/redundancy stats\n"
                "  partitions        - OBR1 virtual block device geometry & NBD status\n"
                "  scrub             - Run live CRC32C bit-rot scrub & self-heal on OBR1 pool\n"
                "  relayout <1|2>    - Run crash-safe live SDR (1) <-> DDR (2) relayout\n"
                "  showBattState     - Live Immortal PMU battery/AC state & FCTL3 lock count\n"
                "  showPMUTemps      - Virtual chassis & drive thermals\n"
                "  pmu <V|S>         - Query real emulated TI MSP430F2252 UART live\n"
                "  ledman | ledtest | ledseq <target> <val>\n"
            )

        if verb == "ledman":
            return (
                "showLEDCommandHandler:\n"
                f"LEDMan Virtual Panel: power={self.power_led} blue=0x{self.blue_mask:03x} "
                f"dim={self.dim_level} night={int(self.night_mode)} bays={self.bay_override or 'auto'}"
            )

        if verb == "ledtest":
            return (
                "[ODP-CF-VIRTUAL] OpenDrobo Virtual 5N 17-LED Studio Active\n"
                "Usage: ledtest bays <hex14> | ledseq capacity <0..3ff> | ledseq power <0..3>"
            )

        if verb == "ledseq":
            if len(parts) >= 3:
                tgt = parts[1].lower()
                val = parts[2]
                if tgt == "capacity":
                    try:
                        self.blue_mask = int(val, 16) & 0x3FF
                    except ValueError:
                        pass
                elif tgt == "power":
                    self.power_led = val
                elif tgt in ("dim", "1000"):
                    try:
                        self.dim_level = int(val, 0)
                    except ValueError:
                        pass
            return f"ledseq ok: power={self.power_led} blue=0x{self.blue_mask:03x} dim={self.dim_level}"

        if verb == "showbattstate":
            return (
                f"AC rail = 12145mV, battery = 0mV (Immortal PMU {self.pmu_version}, "
                f"UART S='{self.pmu_state}', FCTL3 unlocks={self.pmu_fctl3_unlocks})"
            )

        if verb == "showpmutemps":
            lines = [
                "Maximum temp = 36 C",
                "Average temp = 33 C",
                "Fan speed = 1650",
                "CPU Core Temp = 41 C",
                "PMU Core Temp = 33 C",
            ]
            for i in range(len(self.pool.disks)):
                lines.append(f"Slot {i} : {31 + i} C")
            return "\n".join(lines)

        if verb == "batvolthistory":
            return "12140 12145 12142 12148 12145 12144 12145 12145"

        if verb == "cputemphistory":
            return "39 40 41 41 40 41 42 41"

        if verb == "listslots":
            with self._lock:
                s = self.pool.summary()
                disks_sorted = sorted(self.pool.disks.values(), key=lambda d: d.path.name)
                lines = [
                    "listSlotsCommandHandler (OpenBeyondRAID v1):",
                    f"Pool UUID      : {s['pool_uuid']}",
                    f"Generation     : {s['generation']}",
                    f"Redundancy     : {s['redundancy_name']}",
                    f"Present Bays   : {s['present_disks']} / 5",
                ]
                for idx in range(5):
                    if idx < len(disks_sorted):
                        d = disks_sorted[idx]
                        used_c = s["per_disk_used_chunks"].get(d.disk_uuid[:8], 0)
                        lines.append(
                            f"Slot {idx}: MOUNTED  {d.path.name}  uuid={d.disk_uuid[:8]}  "
                            f"chunks={used_c}/{d.total_chunks}"
                        )
                    else:
                        lines.append(f"Slot {idx}: EMPTY")
                return "\n".join(lines)

        if verb == "capacity":
            with self._lock:
                s = self.pool.summary()
                total = int(s["usable_capacity"])
                used = int(s["allocated_stripes"]) * int(s["block_size"])
                free = max(0, total - used)
                pct = (used / total * 100.0) if total else 0.0
                return (
                    f"OpenBeyondRAID v1 (OBR1) Pool Capacity:\n"
                    f"User Capacity Total = {total:,} B\n"
                    f"User Capacity Used  = {used:,} B ({pct:.2f}%)\n"
                    f"User Capacity Free  = {free:,} B\n"
                    f"Redundancy Mode     = {s['redundancy_name']}\n"
                    f"Allocated Stripes   = {s['allocated_stripes']} (block={s['block_size']} B)"
                )

        if verb == "partitions":
            with self._lock:
                s = self.pool.summary()
                nbd_txt = f"tcp://{self.host}:{self.nbd_port}/obr1" if self.nbd_port else "disabled (pass --nbd-port)"
                return (
                    f"OBR1 Virtual Block Device: {s['virtual_size']:,} B (block_size={s['block_size']} B)\n"
                    f"Read/Write NBD Export    : {nbd_txt}\n"
                    f"PMU Firmware (Tier 1 Sim): {self.pmu_version} (FCTL3 unlocks={self.pmu_fctl3_unlocks})"
                )

        if verb == "scrub":
            with self._lock:
                rep = self.pool.scrub(repair=True)
            return (
                f"OBR1 Scrub Complete: stripes={rep['stripes_checked']} chunks={rep['chunks_checked']} "
                f"bitrot={rep['bitrot_detected']} healed={rep['healed']} missing={rep['missing_cols']}"
            )

        if verb == "relayout":
            if len(parts) < 2 or parts[1] not in ("1", "2"):
                return "Usage: relayout <1|2>  (1=SDR, 2=DDR)"
            target = int(parts[1])
            with self._lock:
                try:
                    rep = self.pool.relayout_redundancy(target)
                except Exception as exc:
                    return f"Relayout failed: {exc}"
            return (
                f"OBR1 Live Relayout Complete: redundancy={rep['redundancy']} "
                f"migrated={rep['migrated']} skipped={rep['skipped']}"
            )

        if verb == "pmu":
            q = parts[1] if len(parts) >= 2 else "V"
            with self._lock:
                if self.pmu_sim is None:
                    return f"PMU sim disabled (cached version={self.pmu_version})"
                raw = self.pmu_sim.query_uart(q)
                txt = raw.rstrip(b"\x00\r\n").decode("ascii", errors="replace")
            return f"MSP430F2252 UART '{q}' -> '{txt}' (raw={raw!r})"

        if low.startswith("version"):
            return f"OpenDrobo Virtual 5N (OBR1) | PMU {self.pmu_version} | Serial {self.serial}"

        return f"Unknown command: {cmdline!r} (type 'help' for virtual console commands)"

    def _handle_tmcmd(self, payload: bytes) -> bytes:
        text = payload.rstrip(b"\x00").decode("utf-8", "replace")
        m_id = re.search(r"<CmdID>\s*(\d+)\s*</CmdID>", text)
        cmd_id = int(m_id.group(1)) if m_id else 0

        if cmd_id == 61:  # GetSysInfo
            uptime = int(time.monotonic() - self.started_at)
            inner = f'<?xml version="1.0" encoding="UTF-8"?><SysInfo><UpTime>{uptime}</UpTime><Temperature>36</Temperature></SysInfo>'
            return self._wrap_tm_reply(cmd_id, inner)

        if cmd_id == 30:  # GetConfig (Network)
            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                "<TMCmdReply><CmdID>30</CmdID><Result>0</Result><ResultDetails>"
                "<DRINasNetworkConfig>"
                f"<IPConfig><IP>{html.escape(self.host)}</IP><Subnet>255.255.255.0</Subnet>"
                "<Gateway>127.0.0.1</Gateway><DNS1>127.0.0.1</DNS1></IPConfig>"
                "<MACAddress>02:0D:B0:5N:00:01</MACAddress>"
                "<PortSpeed>1000</PortSpeed><PortDuplex>Full</PortDuplex>"
                "</DRINasNetworkConfig></ResultDetails></TMCmdReply>\x00"
            )
            return xml.encode("utf-8")

        if cmd_id == 77:  # GetUpdate / DroboApps
            xml = (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                "<TMCmdReply><CmdID>77</CmdID><Result>0</Result><ResultDetails>"
                "<DroboApps>"
                "<App><Name>OpenBeyondRAID-OBR1</Name><Version>1.0</Version>"
                "<Description>Clean-room CoW mixed-drive storage engine</Description><Stopped>0</Stopped></App>"
                f"<App><Name>MSP430F2252-PMU-Sim</Name><Version>{html.escape(self.pmu_version)}</Version>"
                "<Description>Tier 1 TI MSP430 Immortal PMU simulator</Description><Stopped>0</Stopped></App>"
                "</DroboApps></ResultDetails></TMCmdReply>\x00"
            )
            return xml.encode("utf-8")

        if cmd_id == 81:  # GetSharesConfig
            inner = (
                "<Shares><Share><ShareName>Public</ShareName><Protocol>OBR1/NBD</Protocol>"
                "<TimeMachineEnabled>0</TimeMachineEnabled><EveryoneAccess>Read/Write</EveryoneAccess></Share></Shares>"
            )
            return self._wrap_tm_reply(cmd_id, inner)

        if cmd_id == 26:  # Identify / Blink
            return self._wrap_tm_reply(cmd_id, "Virtual 5N Identify Blink OK")

        if cmd_id == 8:  # Set Dimming
            m_d = re.search(r"<Dim(?:Level)?>\s*(\d+)\s*</Dim", text)
            if m_d:
                self.dim_level = int(m_d.group(1))
            return self._wrap_tm_reply(cmd_id, f"Dim={self.dim_level}")

        if cmd_id == 76:  # Night mode
            self.night_mode = not self.night_mode
            return self._wrap_tm_reply(cmd_id, f"NightMode={int(self.night_mode)}")

        if cmd_id == 82:  # SetTime
            return self._wrap_tm_reply(cmd_id, "Time synced")

        if cmd_id == 51:  # RunESACommand
            m_cmd = re.search(r"<ESACommand>(.*?)</ESACommand>", text, re.DOTALL)
            esa_cmd = html.unescape(m_cmd.group(1)).strip() if m_cmd else ""
            out = self.execute_console_command(esa_cmd)
            return self._wrap_tm_reply(cmd_id, out)

        return self._wrap_tm_reply(cmd_id, "OK")

    # --- Socket accept & client loops ---

    def _accept_notify_loop(self) -> None:
        while not self._stop_event.is_set():
            srv = self._notify_sock
            if srv is None:
                break
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_notify_client, args=(conn,), daemon=True)
            t.start()

    def _handle_notify_client(self, conn: socket.socket) -> None:
        with self._lock:
            self._client_socks.add(conn)
        try:
            conn.settimeout(0.5)
            # Push immediate ESATMUpdate frame on TCP 5000 (DRINASD\0, cmd=0x01)
            conn.sendall(_pack_frame(MAGIC_NOTIFY, 0x01, self._build_esaupdate_xml()))
            # Keep connection open until peer disconnects or server stops
            while not self._stop_event.is_set():
                try:
                    data = conn.recv(64)
                    if not data:
                        break
                except socket.timeout:
                    continue
                except OSError:
                    break
        except OSError:
            pass
        finally:
            with self._lock:
                self._client_socks.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _accept_cmd_loop(self) -> None:
        while not self._stop_event.is_set():
            srv = self._cmd_sock
            if srv is None:
                break
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_cmd_client, args=(conn,), daemon=True)
            t.start()

    def _handle_cmd_client(self, conn: socket.socket) -> None:
        with self._lock:
            self._client_socks.add(conn)
        try:
            conn.settimeout(2.0)
            while not self._stop_event.is_set():
                fr = _read_frame(conn)
                if fr is None:
                    break
                _magic, cmd, _sub, body = fr
                if cmd == 0x07:  # Login
                    conn.sendall(_pack_frame(MAGIC_CMD, 0x87, b"\x00\x00\x00\x00"))
                elif cmd == 0x09:  # Keepalive
                    conn.sendall(_pack_frame(MAGIC_CMD, 0x89, b""))
                elif cmd == 0x0A:  # TMCmd
                    reply = self._handle_tmcmd(body)
                    conn.sendall(_pack_frame(MAGIC_CMD, 0x8A, reply))
                else:
                    conn.sendall(_pack_frame(MAGIC_CMD, cmd | 0x80, b""))
        except OSError:
            pass
        finally:
            with self._lock:
                self._client_socks.discard(conn)
            try:
                conn.close()
            except OSError:
                pass

    def _udp_discovery_loop(self) -> None:
        while not self._stop_event.is_set():
            udp = self._udp_sock
            if udp is None:
                break
            try:
                data, addr = udp.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if data.startswith(MAGIC_CMD):
                # Echo minimal DRINETTM acknowledgement back to scanner
                try:
                    resp = bytearray(306)
                    resp[0:8] = MAGIC_CMD
                    resp[8:12] = struct.pack(">I", 1)
                    s_bytes = self.serial.encode("ascii")[:16]
                    resp[16 : 16 + len(s_bytes)] = s_bytes
                    udp.sendto(bytes(resp), addr)
                except OSError:
                    pass


def _parse_bay_sizes(raw: str) -> tuple[int, ...]:
    vals = [int(x.strip()) for x in raw.split(",") if x.strip()]
    if len(vals) < 2:
        raise argparse.ArgumentTypeError("Provide at least 2 comma-separated bay sizes in MiB (e.g. 2,3,4,6)")
    return tuple(vals)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="OpenDrobo Virtual Drobo 5N Appliance (OpenBeyondRAID v1 + Tier 1 MSP430 PMU Sim)"
    )
    ap.add_argument("--dir", type=Path, default=Path("virtual_drobo_pool"), help="Directory for OBR1 bay .img files")
    ap.add_argument("--bay-sizes", type=_parse_bay_sizes, default=(2, 3, 4, 6), help="Comma-separated initial bay sizes in MiB (default: 2,3,4,6)")
    ap.add_argument("--redundancy", type=int, choices=(1, 2), default=1, help="Initial redundancy: 1=SDR, 2=DDR")
    ap.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1)")
    ap.add_argument("--notify-port", type=int, default=5000, help="Drobo notify TCP port (default: 5000)")
    ap.add_argument("--cmd-port", type=int, default=5001, help="Drobo TMCmd TCP port (default: 5001)")
    ap.add_argument("--discovery-port", type=int, default=5002, help="UDP discovery port (-1 to disable, default: 5002)")
    ap.add_argument("--nbd-port", type=int, default=None, help="Optional R/W NBD TCP port (e.g. 10810)")
    ap.add_argument("--name", default="OpenDrobo-Virtual-5N", help="Virtual Drobo display name")
    ap.add_argument("--serial", default="ODV5N0000001", help="Virtual Drobo serial / ESAID")
    ap.add_argument("--no-pmu-sim", action="store_true", help="Skip booting the Tier 1 MSP430F2252 PMU emulator")
    args = ap.parse_args(argv)

    pool, paths = prepare_virtual_pool(
        args.dir,
        bay_sizes_mib=args.bay_sizes,
        redundancy=args.redundancy,
    )
    try:
        with VirtualDroboServer(
            pool,
            host=args.host,
            notify_port=args.notify_port,
            cmd_port=args.cmd_port,
            discovery_port=args.discovery_port,
            nbd_port=args.nbd_port,
            name=args.name,
            serial=args.serial,
            enable_pmu_sim=not args.no_pmu_sim,
        ) as srv:
            s = pool.summary()
            print("================================================================")
            print("  OpenDrobo Virtual Drobo 5N Appliance (OBR1 + MSP430 Tier 1)")
            print("================================================================")
            print(f"  Name / Serial : {srv.name} ({srv.serial})")
            print(f"  Pool Dir      : {args.dir.resolve()} ({len(paths)} bays)")
            print(f"  Redundancy    : {s['redundancy_name']} (usable={s['usable_capacity']:,} B)")
            print(f"  Emulated PMU  : {srv.pmu_version} (UART S='{srv.pmu_state}', FCTL3 unlocks={srv.pmu_fctl3_unlocks})")
            print(f"  Drobo LAN API : tcp://{args.host}:{srv.notify_port} (notify) | tcp://{args.host}:{srv.cmd_port} (TMCmd)")
            if srv.nbd_port:
                print(f"  R/W NBD Export: tcp://{args.host}:{srv.nbd_port}/obr1")
            print("  Connect OpenDrobo Web Dashboard to", args.host)
            print("  Press Ctrl+C to cleanly shut down.")
            print("================================================================")
            try:
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                print("\nShutting down Virtual Drobo cleanly...")
    finally:
        pool.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
