#!/usr/bin/env python3
"""OpenDrobo Native DroboShare ("Sled") Client & `.tds` OTA Firmware Flasher (Zero Dependencies).

Implements the exact binary `DRINETTM` v1 management protocol reverse-engineered from
DroboShare `v1.1.2` `usr/sbin/sledd` (ARM32 ELF, 100% unstripped):

  1. UDP 5002 Announce (`SledDiscoveryListener::run` @ 0x171cc):
     18 bytes: `DRINETTM` (8 B) + client_ipv4 (>I) + client_port (>H) + flags (>I)
     Setting `flags = 0x00000003` (bit 0 = force reply, bit 1 = standalone DroboShare support)
     instructs `SledNetAgent::run` (0x0d7a4..0x0d83c) to advertise `netesafake#<serial>` even
     when NO USB Drobo DAS is plugged in!
  2. TCP 5000 Notification Channel (`SledNetAgent::run` @ 0x0d56c):
     Creates the `SledSession` for our PC IP and immediately pushes 0x1D83-byte frames
     (16-byte `DRINETTM` header + 7,539-byte `ESAINFO` struct) containing DroboShare's
     virtual ESAID (`netesafake#<serial>`), firmware version, `DS_FEATURE_*` bitmask, and
     any attached USB Drobo DAS.
  3. TCP 5001 Command Channel (`SledCommandThread::run` @ 0x106d0):
     - Login (`type=0x07`, 220-byte `_NetCmdConnLogin` with `esaid` at offset +20) -> `0x87` status 0
     - Sled commands (`type=0x04`):
         * `0x02` `UpdateSledware` -> 4-step `.tds` OTA flash to `/dev/shm/sledware.tds` + auto-reboot!
         * `0x08`/`0x0B` `GetConfig`/`GetConfigV2` -> live IP, NetBIOS name, workgroup, DroboApps flag
         * `0x11` `SetTime` -> sync system clock + hardware RTC (`drclock --systohc`)

Usage:
  py tools/droboshare_client.py info 192.168.0.3
  py tools/droboshare_client.py flash 192.168.0.3 --tds devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/DS-ODP-CF-SSH+UNIVERSAL_DAS.tds --yes
  py tools/droboshare_client.py set-time 192.168.0.3
"""
from __future__ import annotations

import argparse
import ipaddress
import socket
import struct
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

try:
    from . import tds_pack
except ImportError:
    _TOOLS_DIR = Path(__file__).resolve().parent
    if str(_TOOLS_DIR) not in sys.path:
        sys.path.insert(0, str(_TOOLS_DIR))
    import tds_pack  # type: ignore[no-redef]


MAGIC = b"DRINETTM"
HDR_LEN = 16
LOGIN_PAYLOAD_LEN = 220  # 0xDC (_NetCmdConnLogin)
ESAINFO_LEN = 0x1D73  # 7,539 bytes

# _NetTMHeader.type values (verified from PackHeader / SledCommandThread::run)
MSG_ESA_CMD = 0x03
MSG_SLED_CMD = 0x04
MSG_LOGIN = 0x07
MSG_REPLY_ESA = 0x83
MSG_REPLY_SLED = 0x84
MSG_REPLY_LOGIN = 0x87

# NetTMCmds byte opcodes (verified from sledd .rodata @ 0x0009460a..0x0009461c)
CMD_IDENTIFY = 0x00
CMD_FORCE_UPDATE = 0x01
CMD_UPDATE_SLEDWARE = 0x02
CMD_UPDATE_DROBO = 0x03
CMD_STANDBY = 0x04
CMD_FORMAT = 0x05
CMD_RESIZE_FORMAT = 0x06
CMD_SET_CONFIG = 0x07
CMD_GET_CONFIG = 0x08
CMD_GET_DIAGS = 0x09
CMD_SET_CONFIG_V2 = 0x0A
CMD_GET_CONFIG_V2 = 0x0B
CMD_AUTHENTICATE = 0x10
CMD_SET_TIME = 0x11
CMD_RESIZE_FORMAT_LUN = 0x12
CMD_RENAME = 0x13
CMD_SEND_CDB = 0x14
CMD_SET_DROBO_NAME = 0x15
CMD_RESET_DROBO = 0x16

STATUS_NAMES = {
    0x00: "OK",
    0x01: "INTERMEDIATE_READY",
    0x02: "UNIMPLEMENTED_OR_GENERIC_ERR",
    0x04: "INVALID_ARGUMENT",
    0x05: "NO_SUCH_ESA",
    0x06: "OUT_OF_MEMORY",
    0xFF: "INTERNAL_ERROR",
}

DS_FEATURE_NAMES = [
    (0x04000000, "DROBO_NAMING_RESET_DROBO"),
    (0x08000000, "LUN_MGMT_PRIVATE_LUNS"),
    (0x10000000, "DROBOAPPS"),
    (0x20000000, "GEN_COMMAND"),
    (0x40000000, "VOLUME_RENAME"),
    (0x80000000, "SINGLE_LUN_FORMAT"),
]


class DroboShareError(RuntimeError):
    """Raised on DroboShare binary protocol or validation failures."""


def pack_header(msg_type: int, payload_len: int, status: int = 0, version: int = 1) -> bytes:
    """Pack a 16-byte `_NetTMHeader` (verified against `PackHeader` @ 0x6ea64)."""
    return MAGIC + struct.pack(">BBBBI", msg_type & 0xFF, version & 0xFF, status & 0xFF, 0, payload_len)


def unpack_header(raw: bytes) -> tuple[int, int, int, int]:
    """Unpack a 16-byte `_NetTMHeader` -> `(msg_type, version, status, payload_len)`."""
    if len(raw) != HDR_LEN or raw[:8] != MAGIC:
        raise DroboShareError(f"Invalid DRINETTM header: {raw[:16]!r}")
    msg_type, version, status, _pad, payload_len = struct.unpack(">BBBBI", raw[8:16])
    return msg_type, version, status, payload_len


def build_udp_announce(client_ip: str, client_port: int = 5000, flags: int = 0x00000003) -> bytes:
    """Build an 18-byte `_NetClientInfo` UDP 5002 packet (`SledDiscoveryListener::run`).

    `flags=0x03` sets bit 0 (force discovery reply) + bit 1 (standalone `netesafake#` DroboShare).
    """
    ip_int = int(ipaddress.IPv4Address(client_ip))
    return MAGIC + struct.pack(">IHI", ip_int, client_port & 0xFFFF, flags & 0xFFFFFFFF)


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < n:
        part = sock.recv(n - len(chunks))
        if not part:
            raise DroboShareError(f"Connection closed after {len(chunks)}/{n} bytes")
        chunks.extend(part)
    return bytes(chunks)


def _cstr(buf: bytes, offset: int, maxlen: int) -> str:
    if offset >= len(buf):
        return ""
    raw = buf[offset : offset + maxlen].split(b"\x00", 1)[0]
    return raw.decode("ascii", errors="replace").strip()


def _detect_local_ip_for(target_host: str, target_port: int = 5000) -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((target_host, target_port))
            return str(s.getsockname()[0])
    except OSError:
        return "127.0.0.1"


@dataclass
class DroboShareInfo:
    host: str
    esaid: str
    serial: str
    firmware: str
    ds_features: int = 0
    ds_feature_names: list[str] = field(default_factory=list)
    is_standalone: bool = True
    attached_drobos: list[dict[str, str]] = field(default_factory=list)
    config: dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "host": self.host,
            "model": "DroboShare",
            "esaid": self.esaid,
            "serial": self.serial,
            "firmware": self.firmware,
            "ds_features": f"0x{self.ds_features:08x}",
            "ds_feature_names": list(self.ds_feature_names),
            "is_standalone": self.is_standalone,
            "attached_drobos": list(self.attached_drobos),
            "config": dict(self.config),
        }


def parse_esainfo(payload: bytes) -> dict[str, object]:
    """Parse a 7,539-byte (`0x1D73`) binary `ESAINFO` struct pushed by `SledNetAgent::run`.

    Offsets verified directly from `SledNetAgent::initialize` (0x0000d0e4..0x0000d440):
      +0x0000 (8 B)   : magic `"ESAINFO\\0"`
      +0x0008 (4 B)   : struct version (`4`)
      +0x000C (2 B)   : struct size (`0x1D73`)
      +0x000E (200 B) : `esaid` (`"netesafake#<serial>"` for standalone DroboShare, or USB Drobo ESAID)
      +0x0326 (4 B)   : `DS_FEATURE_*` bitmask (e.g., `0xF4000000`)
      +0x0EC6 (21 B)  : DroboShare firmware string (e.g., `"1.1.2"` / `"v51"`)
      +0x12E9 (33 B)  : DroboShare hardware serial (`/serial/serial`, e.g., `"TDA091660649"`)
    """
    if len(payload) < 0x100 or not payload.startswith(b"ESAINFO"):
        raise DroboShareError(f"Unexpected TCP 5000 payload (len={len(payload)}, head={payload[:16]!r})")
    esaid = _cstr(payload, 0x0E, 0xC8)
    ds_features = 0
    if len(payload) >= 0x32A:
        ds_features = struct.unpack_from("<I", payload, 0x326)[0]
        if (ds_features & 0xFF000000) == 0:
            be_val = struct.unpack_from(">I", payload, 0x326)[0]
            if be_val & 0xFF000000:
                ds_features = be_val
    fw_str = _cstr(payload, 0xEC6, 0x15)
    serial = _cstr(payload, 0x12E9, 0x21)
    if not serial and esaid.startswith("netesafake#"):
        serial = esaid.split("#", 1)[1]
    feat_names = [name for bit, name in DS_FEATURE_NAMES if ds_features & bit]
    return {
        "esaid": esaid,
        "serial": serial,
        "firmware": fw_str or "1.1.x",
        "ds_features": ds_features,
        "ds_feature_names": feat_names,
        "is_fake_esa": esaid.startswith("netesafake#"),
    }


def parse_sled_config_response(payload: bytes) -> dict[str, object]:
    """Best-effort decode of `_NetSledRSP_Config` returned by `GetConfig` (0x08) / `GetConfigV2` (0x0B).

    Verified from `SledCommandThread::run` (0x12670..0x12780) & `SledConfigureInterface::getConfig` (0x2f1d0):
      +0..3  : result_code (u32 BE, 0 = OK)
      +4     : config_version (1 or 2)
      +5     : ip_mode (0 = DHCP, 1 = Static)
      +6..9  : ip_addr (4 B IPv4)
      +10..13: netmask (4 B IPv4)
      +14..17: gateway (4 B IPv4)
    Following fixed header are length-prefixed/null-terminated strings (NetBIOS name, workgroup, etc.).
    """
    out: dict[str, object] = {"raw_len": len(payload)}
    if len(payload) < 18:
        return out
    res_code = struct.unpack_from(">I", payload, 0)[0]
    cfg_ver = payload[4]
    ip_mode = payload[5]
    ip_str = ".".join(str(b) for b in payload[6:10])
    mask_str = ".".join(str(b) for b in payload[10:14])
    gw_str = ".".join(str(b) for b in payload[14:18])
    out.update(
        {
            "result_code": res_code,
            "config_version": cfg_ver,
            "ip_mode": "static" if ip_mode == 1 else "dhcp",
            "ip": ip_str,
            "netmask": mask_str,
            "gateway": gw_str,
        }
    )
    # Extract readable ASCII tokens from variable tail (hostname, workgroup, DNS, etc.)
    tail = payload[18:]
    strings: list[str] = []
    cur = bytearray()
    for b in tail:
        if 32 <= b < 127:
            cur.append(b)
        else:
            if len(cur) >= 2:
                s = cur.decode("ascii", errors="ignore").strip()
                if s:
                    strings.append(s)
            cur.clear()
    if len(cur) >= 2:
        s = cur.decode("ascii", errors="ignore").strip()
        if s:
            strings.append(s)
    if strings:
        out["strings"] = strings
        out["netbios_name"] = strings[0]
        if len(strings) >= 2:
            out["workgroup"] = strings[1]
    return out


class DroboShareClient:
    """Native binary `DRINETTM` v1 client for DroboShare (`sledd`)."""

    def __init__(
        self,
        host: str,
        *,
        notify_port: int = 5000,
        cmd_port: int = 5001,
        udp_port: int = 5002,
        timeout: float = 5.0,
    ) -> None:
        self.host = host.strip()
        self.notify_port = notify_port
        self.cmd_port = cmd_port
        self.udp_port = udp_port
        self.timeout = timeout
        self._notify_sock: socket.socket | None = None
        self._cmd_sock: socket.socket | None = None
        self.info: DroboShareInfo | None = None

    def __enter__(self) -> DroboShareClient:
        self.connect()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        for attr in ("_cmd_sock", "_notify_sock"):
            s = getattr(self, attr, None)
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
                setattr(self, attr, None)

    def send_udp_announce(self, local_ip: str | None = None) -> None:
        """Send 18-byte UDP 5002 announce with `flags=0x03` so standalone DroboShare advertises itself."""
        lip = local_ip or _detect_local_ip_for(self.host, self.notify_port)
        pkt = build_udp_announce(lip, self.notify_port, flags=0x00000003)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.settimeout(1.0)
                udp.sendto(pkt, (self.host, self.udp_port))
        except OSError:
            pass

    def _read_notify_frames(self, sock: socket.socket) -> list[dict[str, object]]:
        frames: list[dict[str, object]] = []
        sock.settimeout(min(self.timeout, 2.5))
        while True:
            try:
                hdr_raw = _recv_exact(sock, HDR_LEN)
            except (TimeoutError, socket.timeout, DroboShareError):
                break
            _mtype, _ver, _status, plen = unpack_header(hdr_raw)
            if plen <= 0 or plen > 65536:
                break
            payload = _recv_exact(sock, plen)
            if payload.startswith(b"ESAINFO"):
                frames.append(parse_esainfo(payload))
            # Subsequent ESAINFO frames (if a USB Drobo is attached) arrive immediately; shorten timeout!
            sock.settimeout(0.35)
        return frames

    def connect(self, fallback_serial: str = "") -> DroboShareInfo:
        """Connect TCP 5000 (receive `ESAINFO` & register `SledSession`), then login on TCP 5001."""
        self.close()
        # 1. Announce with flags=0x03 so `SledNetAgent` includes `netesafake#<serial>` even with no USB Drobo
        self.send_udp_announce()
        time.sleep(0.08)

        # 2. Open TCP 5000 notification channel (must stay open while TCP 5001 is active!)
        nsock = socket.create_connection((self.host, self.notify_port), timeout=self.timeout)
        self._notify_sock = nsock
        esa_list = self._read_notify_frames(nsock)

        fake_entry: dict[str, object] | None = None
        attached: list[dict[str, str]] = []
        for entry in esa_list:
            if entry.get("is_fake_esa"):
                fake_entry = entry
            else:
                attached.append(
                    {
                        "esaid": str(entry.get("esaid", "")),
                        "serial": str(entry.get("serial", "")),
                        "firmware": str(entry.get("firmware", "")),
                    }
                )

        if fake_entry is None and attached:
            primary = attached[0]
            esaid = primary["esaid"]
            serial = primary["serial"]
            fw = primary["firmware"]
            ds_feats = 0
            ds_feat_names: list[str] = []
            standalone = False
        elif fake_entry is not None:
            esaid = str(fake_entry["esaid"])
            serial = str(fake_entry["serial"])
            fw = str(fake_entry["firmware"])
            ds_feats = int(fake_entry.get("ds_features", 0))  # type: ignore[arg-type]
            ds_feat_names = list(fake_entry.get("ds_feature_names", []))  # type: ignore[arg-type]
            standalone = len(attached) == 0
        elif fallback_serial:
            serial = fallback_serial.strip()
            esaid = f"netesafake#{serial}"
            fw = "1.1.x"
            ds_feats = 0
            ds_feat_names = []
            standalone = True
        else:
            self.close()
            raise DroboShareError(
                f"Connected to {self.host}:{self.notify_port}, but no binary ESAINFO frame was received. "
                "Is this a DroboShare (not a 5N/5N2 XML NAS)?"
            )

        # 3. Open TCP 5001 command channel & send `_NetCmdConnLogin` (220 B, esaid at offset +20)
        csock = socket.create_connection((self.host, self.cmd_port), timeout=self.timeout)
        csock.settimeout(self.timeout)
        self._cmd_sock = csock

        login_body = bytearray(LOGIN_PAYLOAD_LEN)
        esaid_bytes = esaid.encode("ascii", errors="ignore")[: LOGIN_PAYLOAD_LEN - 21]
        login_body[20 : 20 + len(esaid_bytes)] = esaid_bytes
        csock.sendall(pack_header(MSG_LOGIN, LOGIN_PAYLOAD_LEN) + bytes(login_body))

        rhdr = _recv_exact(csock, HDR_LEN)
        rtype, _rver, rstatus, rlen = unpack_header(rhdr)
        if rlen > 0:
            _recv_exact(csock, rlen)
        if rtype != MSG_REPLY_LOGIN or rstatus != 0:
            sname = STATUS_NAMES.get(rstatus, f"0x{rstatus:02x}")
            self.close()
            raise DroboShareError(
                f"DroboShare TCP {self.cmd_port} login rejected for ESAID {esaid!r} (type=0x{rtype:02x}, status={sname})"
            )

        self.info = DroboShareInfo(
            host=self.host,
            esaid=esaid,
            serial=serial,
            firmware=fw,
            ds_features=ds_feats,
            ds_feature_names=ds_feat_names,
            is_standalone=standalone,
            attached_drobos=attached,
        )
        try:
            self.info.config = self.get_config()
        except Exception:  # noqa: BLE001
            self.info.config = {}
        return self.info

    def _require_cmd_sock(self) -> socket.socket:
        if self._cmd_sock is None:
            raise DroboShareError("Not connected — call connect() first")
        return self._cmd_sock

    def _send_sled_cmd(self, cmd_byte: int, args: bytes = b"", timeout: float | None = None) -> tuple[int, bytes]:
        sock = self._require_cmd_sock()
        old_to = sock.gettimeout()
        if timeout is not None:
            sock.settimeout(timeout)
        try:
            payload = bytes([cmd_byte & 0xFF]) + args
            sock.sendall(pack_header(MSG_SLED_CMD, len(payload)) + payload)
            rhdr = _recv_exact(sock, HDR_LEN)
            _rtype, _rver, rstatus, rlen = unpack_header(rhdr)
            rdata = _recv_exact(sock, rlen) if rlen > 0 else b""
            return rstatus, rdata
        finally:
            sock.settimeout(old_to)

    def get_config(self) -> dict[str, object]:
        """Fetch live DroboShare configuration via `GetConfigV2` (`0x0B`), falling back to `GetConfig` (`0x08`)."""
        status, data = self._send_sled_cmd(CMD_GET_CONFIG_V2)
        if status != 0:
            status, data = self._send_sled_cmd(CMD_GET_CONFIG)
        if status != 0:
            raise DroboShareError(f"GetConfig failed: status={STATUS_NAMES.get(status, hex(status))}")
        return parse_sled_config_response(data)

    def set_time(self, unix_ts: int | None = None, tz_offset_min: int = 0) -> None:
        """Sync DroboShare clock & hardware RTC via `SetTime` (`0x11`)."""
        ts = int(time.time() if unix_ts is None else unix_ts)
        # `_NetSledCommand_SetTime` expects >= 7 total payload bytes (cmd + u32 BE unix_ts + u16 BE tz)
        status, _ = self._send_sled_cmd(CMD_SET_TIME, struct.pack(">IH", ts & 0xFFFFFFFF, tz_offset_min & 0xFFFF))
        if status != 0:
            raise DroboShareError(f"SetTime failed: status={STATUS_NAMES.get(status, hex(status))}")

    def flash_tds(
        self,
        tds_bytes: bytes,
        *,
        progress_cb: Callable[[int, int, str], None] | None = None,
    ) -> dict[str, object]:
        """Flash a validated `.tds` (`DSIH` v1) firmware image over TCP 5001 (`UpdateSledware` = `0x02`).

        Safety checks run BEFORE a single byte is sent over the network:
          1. `tds_pack.parse_tds()` verifies exact `DSIH` v1 magic, header size `0x118`, and total size.
          2. `tds_pack.uimage_info()` verifies BOTH kernel `uImage` header CRC32 and data CRC32.
          3. `tds_pack.rootfs_tar()` verifies the gzip rootfs decompresses cleanly.
        """
        # Local pre-flight validation (NEVER send a corrupt .tds to single-slot /dev/mtdblock0!)
        parsed = tds_pack.parse_tds(tds_bytes)
        ui = tds_pack.uimage_info(parsed.kernel)
        if not (ui["hcrc_ok"] and ui["dcrc_ok"]):
            raise DroboShareError(f"Refusing to flash: uImage CRC failed (hcrc={ui['hcrc_ok']}, dcrc={ui['dcrc_ok']})")
        _ = tds_pack.rootfs_tar(parsed)

        sock = self._require_cmd_sock()
        total = len(tds_bytes)
        if progress_cb:
            progress_cb(0, total, "Validated DSIH v1 & uImage CRCs; requesting UpdateSledware...")

        old_to = sock.gettimeout()
        sock.settimeout(240.0)
        try:
            # Step 1: Send `UpdateSledware` (`type=0x04`, payload = 0x02 + uint64 BE file_size)
            cmd_payload = bytes([CMD_UPDATE_SLEDWARE]) + struct.pack(">Q", total)
            sock.sendall(pack_header(MSG_SLED_CMD, len(cmd_payload)) + cmd_payload)

            # Step 2: Receive 16-byte intermediate Ready header (`type=0x84`, `status=0x01`)
            rhdr = _recv_exact(sock, HDR_LEN)
            rtype, _rver, rstatus, rlen = unpack_header(rhdr)
            if rlen > 0:
                _recv_exact(sock, rlen)
            if rstatus != 0x01:
                raise DroboShareError(
                    f"DroboShare declined UpdateSledware pre-allocation (type=0x{rtype:02x}, "
                    f"status={STATUS_NAMES.get(rstatus, hex(rstatus))})"
                )

            if progress_cb:
                progress_cb(0, total, "DroboShare ready (/dev/shm/sledware.tds allocated); streaming .tds...")

            # Step 3: Send 16-byte File Xfer header (`type=0x04`, `payload_len=total`) + raw `.tds` bytes
            sock.sendall(pack_header(MSG_SLED_CMD, total))
            sent = 0
            chunk_sz = 16384
            while sent < total:
                chunk = tds_bytes[sent : sent + chunk_sz]
                sock.sendall(chunk)
                sent += len(chunk)
                if progress_cb:
                    progress_cb(sent, total, f"Uploading .tds ({sent:,} / {total:,} B)...")

            if progress_cb:
                progress_cb(
                    total,
                    total,
                    "Upload 100% complete! DroboShare is flashing 16 MiB NOR + rootfs (~2 min — DO NOT UNPLUG POWER)...",
                )

            # Step 4: Wait for final reply (`type=0x83`/`0x84`, `status=0x00` -> 10s reboot!)
            # Note: On real hardware, flashing 16 MiB parallel NOR + extracting rootfs can take ~120-180s
            # and sledd may reboot/close the socket as soon as flashing finishes!
            try:
                fhdr = _recv_exact(sock, HDR_LEN)
                ftype, _fver, fstatus, flen = unpack_header(fhdr)
                if flen > 0:
                    _recv_exact(sock, flen)
                if fstatus != 0x00:
                    raise DroboShareError(
                        f"DroboShare flash failed (type=0x{ftype:02x}, status={STATUS_NAMES.get(fstatus, hex(fstatus))})"
                    )
            except (TimeoutError, socket.timeout, ConnectionResetError, DroboShareError) as exc:
                if isinstance(exc, DroboShareError) and "flash failed" in str(exc):
                    raise
                if progress_cb:
                    progress_cb(
                        total,
                        total,
                        "Upload succeeded and DroboShare closed/timed out while flashing & rebooting — wait ~60s then reconnect!",
                    )
                return {
                    "ok": True,
                    "bytes_flashed": total,
                    "kernel_name": ui["name"],
                    "rebooting": True,
                    "message": (
                        "100% of .tds uploaded and accepted; DroboShare is finishing NOR flash & rebooting "
                        "(connection closed/timed out during reboot, which is normal). Wait ~60s then click Connect!"
                    ),
                }

            if progress_cb:
                progress_cb(total, total, "FLASH SUCCEEDED! DroboShare will reboot cleanly in 10 seconds.")
            return {
                "ok": True,
                "bytes_flashed": total,
                "kernel_name": ui["name"],
                "message": "DroboShare accepted & flashed .tds cleanly; auto-rebooting in ~10 seconds.",
            }
        finally:
            sock.settimeout(old_to)


def probe_droboshare(host: str, timeout: float = 1.2) -> DroboShareInfo | None:
    """Fast non-destructive probe: returns `DroboShareInfo` if `host` is a DroboShare, else `None`."""
    try:
        with DroboShareClient(host, timeout=timeout) as cli:
            return cli.info
    except Exception:  # noqa: BLE001
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="OpenDrobo Native DroboShare ('Sled') Client & .tds OTA Firmware Flasher"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_info = sub.add_parser("info", help="Connect to DroboShare and display live serial, firmware & config")
    p_info.add_argument("host", help="DroboShare IP address (e.g., 192.168.0.3)")

    p_time = sub.add_parser("set-time", help="Sync DroboShare system clock & hardware RTC")
    p_time.add_argument("host", help="DroboShare IP address")

    p_flash = sub.add_parser("flash", help="Validate and OTA-flash a .tds firmware image to DroboShare")
    p_flash.add_argument("host", help="DroboShare IP address")
    p_flash.add_argument("--tds", type=Path, required=True, help="Path to .tds firmware image")
    p_flash.add_argument("--yes", action="store_true", help="Confirm flashing (required safety flag)")

    args = ap.parse_args(argv)
    try:
        if args.cmd == "info":
            with DroboShareClient(args.host) as cli:
                assert cli.info is not None
                inf = cli.info
                print(f"DroboShare @ {inf.host}")
                print(f"  ESAID      : {inf.esaid}")
                print(f"  Serial     : {inf.serial}")
                print(f"  Firmware   : {inf.firmware}")
                print(f"  Features   : 0x{inf.ds_features:08x} ({', '.join(inf.ds_feature_names) or 'none'})")
                print(f"  Standalone : {inf.is_standalone} (attached USB Drobos: {len(inf.attached_drobos)})")
                if inf.config:
                    print(f"  Config     : {inf.config}")
            return 0

        if args.cmd == "set-time":
            with DroboShareClient(args.host) as cli:
                cli.set_time()
                print(f"[OK] Synced DroboShare clock & RTC on {args.host}")
            return 0

        if args.cmd == "flash":
            raw = args.tds.read_bytes()
            parsed = tds_pack.parse_tds(raw)
            ui = tds_pack.uimage_info(parsed.kernel)
            print(f"Validated {args.tds.name}: {len(raw):,} B | uImage={ui['name']} | CRCs OK={ui['hcrc_ok'] and ui['dcrc_ok']}")
            if not args.yes:
                print("Dry validation passed. Re-run with --yes to actually OTA-flash DroboShare (DO NOT UNPLUG POWER!).")
                return 0
            with DroboShareClient(args.host) as cli:
                assert cli.info is not None
                print(f"Connected to DroboShare {cli.info.serial} ({cli.info.firmware}) @ {args.host}")
                res = cli.flash_tds(raw, progress_cb=lambda s, t, msg: print(f"  [{int(100*s/max(1,t)):3d}%] {msg}", flush=True))
                print(f"[OK] {res['message']}")
            return 0
    except (DroboShareError, tds_pack.TdsError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
