#!/usr/bin/env python3
"""OpenDrobo Native SCSI (Mode Page 0x3A / 0xEA) & RFC 3720 iSCSI Target Emulator.

Completes protocol-level emulation for **all 13 non-LAN Drobo models**:
  - **iSCSI SAN models (`TCP 3260`):** `B810i`, `B800i`, `B1200i`, `DroboPro`
  - **USB / Thunderbolt DAS SCSI protocol (`Mode Page 0x3A` + `0xEA` SYSOP):**
    `5D`, `5D3`, `5C`, `Mini`, `Gen3`, `Gen2`, `S`, `8D`

Implements:
  1. **Byte-Exact Drobo SCSI `HAManager` Target (`DroboScsiDevice`):**
     - `TEST UNIT READY (0x00)`, `REQUEST SENSE (0x03)`, `INQUIRY (0x12)` (standard 36B
       + VPD `0x80` Unit Serial + VPD `0x83` Device ID), `READ CAPACITY(10/16)`,
       `REPORT LUNS (0xA0)`, `READ(10/16)`, `WRITE(10/16)` (rejected cleanly with
       `WRITE_PROTECT` when backing is read-only Legacy BeyondRAID!).
     - **`MODE SENSE(10) (0x5A)` Page `0x3A` (`0x7A` SPF)** subpages `0x01`, `0x02`,
       `0x03`, `0x05`, `0x08`, `0x09`, `0x0B`, `0x33`, **`0x35` (`ESASlotInfo2`)** — 100%
       round-trip verified against `dashboard/web/drobo_das.py`!
     - **`DROBO VENDOR UNIQUE (0xEA)`** `SYSOP_IDENTIFY (0x06)`, `SYSOP_SET_DIM_LEVEL (0x18)`,
       `SYSOP_GET_DIM_LEVEL (0x21)`, and `SYSOP_RUN_ESA_COMMAND (0x0A)`.
  2. **Pure-Python RFC 3720 iSCSI Target Server (`DroboIscsiTargetServer`, default `TCP 3260`):**
     - Supports `Login Request (0x03)` (Discovery & Normal sessions, `AuthMethod=None`),
       `Text Request (0x04)` (`SendTargets=All`), `SCSI Command (0x01)` -> `Data-In (0x25)`
       + `SCSI Response (0x21)`, `NOP-Out (0x00)` -> `NOP-In (0x20)`, and `Logout (0x06)`.

Zero external dependencies (Python 3 stdlib only). License: GNU GPL-3.0.
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from typing import Any, Callable

# SCSI opcodes
SCSI_TEST_UNIT_READY = 0x00
SCSI_REQUEST_SENSE = 0x03
SCSI_INQUIRY = 0x12
SCSI_READ_CAPACITY_10 = 0x25
SCSI_READ_10 = 0x28
SCSI_WRITE_10 = 0x2A
SCSI_SYNCHRONIZE_CACHE_10 = 0x35
SCSI_MODE_SENSE_10 = 0x5A
SCSI_READ_16 = 0x88
SCSI_WRITE_16 = 0x8A
SCSI_SERVICE_ACTION_IN_16 = 0x9E
SCSI_REPORT_LUNS = 0xA0
SCSI_DROBO_VU = 0xEA

# SCSI status codes
SCSI_STATUS_GOOD = 0x00
SCSI_STATUS_CHECK_CONDITION = 0x02

# iSCSI BHS opcodes (RFC 3720 Section 10)
ISCSI_OP_NOP_OUT = 0x00
ISCSI_OP_SCSI_CMD = 0x01
ISCSI_OP_LOGIN_REQ = 0x03
ISCSI_OP_TEXT_REQ = 0x04
ISCSI_OP_LOGOUT_REQ = 0x06

ISCSI_OP_NOP_IN = 0x20
ISCSI_OP_SCSI_RSP = 0x21
ISCSI_OP_LOGIN_RSP = 0x23
ISCSI_OP_TEXT_RSP = 0x24
ISCSI_OP_DATA_IN = 0x25
ISCSI_OP_LOGOUT_RSP = 0x26

SECTOR_SIZE = 512


def _pad_ascii(text: str, length: int, fill: bytes = b"\x00") -> bytes:
    raw = text.encode("ascii", "replace")[:length]
    return raw + fill * (length - len(raw))


class DroboScsiDevice:
    """Byte-verified Drobo SCSI target (`HAManager` Mode Page `0x3A` + `0xEA` + Block I/O)."""

    def __init__(
        self,
        *,
        model_label: str = "Drobo B810i",
        serial: str = "DRA260101C00001",
        name: str = "OpenDrobo-Virtual-B810i",
        fw_version: str = "2.0.1 [11.20.114000]",
        arch: str = "ArmMarvell",
        slot_count: int = 8,
        read_only: bool = False,
        capacity_bytes: int = 16 * 1024 * 1024,
        get_telemetry: Callable[[], dict[str, Any]] | None = None,
        read_blocks: Callable[[int, int], bytes] | None = None,
        write_blocks: Callable[[int, bytes], None] | None = None,
        run_esa_command: Callable[[str], str] | None = None,
    ) -> None:
        self.model_label = model_label
        self.serial = serial
        self.name = name
        self.fw_version = fw_version
        self.arch = arch
        self.slot_count = max(4, min(12, int(slot_count)))
        self.read_only = bool(read_only)
        self.capacity_bytes = max(SECTOR_SIZE * 64, int(capacity_bytes))
        self.get_telemetry = get_telemetry
        self.read_blocks = read_blocks
        self.write_blocks = write_blocks
        self.run_esa_command = run_esa_command

        self.dim_level = 50
        self.identify_count = 0
        self.started_at = time.time()
        self.last_sense = bytes([0x70, 0x00, 0x00, 0, 0, 0, 0, 0x0A, 0, 0, 0, 0, 0x00, 0x00, 0, 0, 0, 0])
        self._mem_backing = bytearray(min(self.capacity_bytes, 4 * 1024 * 1024)) if read_blocks is None else None

    @property
    def iqn(self) -> str:
        slug = "".join(ch.lower() for ch in self.serial if ch.isalnum())
        return f"iqn.2005-06.com.datarobotics:drobo.{slug}"

    def _set_sense(self, sense_key: int, asc: int, ascq: int = 0) -> None:
        s = bytearray(18)
        s[0] = 0x70
        s[2] = sense_key & 0x0F
        s[7] = 0x0A
        s[12] = asc & 0xFF
        s[13] = ascq & 0xFF
        self.last_sense = bytes(s)

    def _snapshot(self) -> dict[str, Any]:
        if self.get_telemetry is not None:
            return self.get_telemetry()
        return {
            "total": self.capacity_bytes,
            "used": 0,
            "free": self.capacity_bytes,
            "unallocated": 0,
            "ddr": False,
            "spindown": False,
            "status_bits": 0,
            "relayout_count": 0,
            "temp_c": 36,
            "slots": [
                {"slot": i, "capacity": 4 * 1024 * 1024, "status_byte": 0x03, "make": "OpenDrobo Virtual Bay", "fw": "OBR1"}
                for i in range(min(4, self.slot_count))
            ],
        }

    def _wrap_mode_sense_10(self, page_body: bytes) -> bytes:
        # 8-byte MODE SENSE(10) parameter header + page body
        mode_data_len = 6 + len(page_body)
        wp_byte = 0x80 if self.read_only else 0x00
        hdr = struct.pack(">HBBHH", mode_data_len, 0x00, wp_byte, 0x0000, 0x0000)
        return hdr + page_body

    def _build_mode_page_3a(self, subpage: int) -> bytes:
        snap = self._snapshot()
        total = int(snap.get("total", self.capacity_bytes))
        used = int(snap.get("used", 0))
        free = int(snap.get("free", max(0, total - used)))
        unalloc = int(snap.get("unallocated", 0))

        if subpage == 0x01:  # ESAConfigurationInfo
            payload = struct.pack(">BBQ", self.slot_count, 16, 64 * (1024 ** 4))
        elif subpage == 0x02:  # ESACapacityInfo
            payload = struct.pack(">QQQQ", free, used, total, unalloc)
        elif subpage == 0x03:  # ESASlotInfo (72-byte records matching HAManager::GetSlotInfo)
            slots = list(snap.get("slots") or [])
            by_idx = {int(s.get("slot", idx)): s for idx, s in enumerate(slots)}
            body = bytearray([self.slot_count])
            for idx in range(self.slot_count):
                s = by_idx.get(idx)
                cap = int(s.get("capacity", 0)) if s else 0
                status_b = int(s.get("status_byte", 0x03 if cap > 0 else 0x80)) if s else 0x80
                make = str(s.get("make", "")) if s else ""
                dfw = str(s.get("fw", "")) if s else ""
                # Record body: 70 bytes (total 72 with 2-byte rec_len prefix)
                rec = bytearray(70)
                rec[0] = idx
                struct.pack_into(">Q", rec, 1, cap)
                rec[17] = status_b
                rec[18:50] = _pad_ascii(make, 32)
                rec[50:66] = _pad_ascii(dfw, 16)
                body.extend(struct.pack(">H", len(rec)))
                body.extend(rec)
            payload = bytes(body)
        elif subpage == 0x05:  # ESASystemSettings
            payload = struct.pack(">Ih", int(time.time()), 0) + _pad_ascii(self.name, 32)
        elif subpage == 0x08:  # ESAFirmwareInfo (matches drobo_das.parse_firmware_08)
            buf = bytearray(0xC2 - 4)
            buf[0] = 4
            buf[1] = 2
            struct.pack_into(">H", buf, 2, 1)
            buf[0x06:0x26] = _pad_ascii("Dec 17 2026", 32)
            buf[0x26:0x36] = _pad_ascii(self.arch, 16)
            buf[0x36:0xB6] = _pad_ascii(self.fw_version, 128)
            struct.pack_into(">I", buf, 0xBA, 0x927000FF)
            payload = bytes(buf)
        elif subpage == 0x09:  # ESAStatusInfo
            bits = int(snap.get("status_bits", 0))
            relayout = int(snap.get("relayout_count", 0))
            payload = struct.pack(">III", bits, 0, relayout)
        elif subpage == 0x0B:  # ESAOptions2
            flags = (0x01 if snap.get("ddr") else 0) | (0x02 if snap.get("spindown") else 0)
            payload = struct.pack(">I", flags)
        elif subpage == 0x15:  # ESALUNIdentity (HAManager::GetLunIdentity: unmodified chassis serial at +8..+33)
            payload = struct.pack(">BBH", 1, 0, 0x03E8) + _pad_ascii(self.serial, 25)
        elif subpage == 0x33:  # ESASysStatus
            uptime_s = int(time.time() - self.started_at)
            temp_c = int(snap.get("temp_c", 36))
            payload = struct.pack(">III", 0, uptime_s, temp_c)
        elif subpage == 0x35:  # ESASlotInfo2 (Ghidra-verified HAManager::GetSlotInfo2 @ 0x13bed0)
            slots = list(snap.get("slots") or [])
            by_idx = {int(s.get("slot", idx)): s for idx, s in enumerate(slots)}
            n_slots = max([self.slot_count, *(k + 1 for k in by_idx.keys())])
            stride = 0x6C  # 108 bytes per slot record
            total_len = 12 + n_slots * stride
            # Payload starts at page+4: [4..5]=total_len (u16 LE), [6]=ver(1), [7]=0, [8]=count, [9]=0x6C, [10..11]=0
            body = bytearray(struct.pack("<HBBBBH", total_len, 1, 0, n_slots, stride, 0))
            for idx in range(n_slots):
                s = by_idx.get(idx)
                cap = int(s.get("capacity", 0)) if s else 0
                status_b = int(s.get("status_byte", 0x03 if cap > 0 else 0x80)) if s else 0x80
                err_cnt = int(s.get("errors", 0)) if s else 0
                flags = int(s.get("flags", 0x10 if cap > 0 else 0)) if s else 0
                drive_type = int(s.get("drive_type_code", 0)) if s else 0
                temp_c = int(s.get("temp_c", 32 if cap > 0 else 0)) if s else 0
                ssd_life = int(s.get("ssd_life_pct", 100 if cap > 0 else 0)) if s else 0
                rpm_val = int(s.get("rpm_val", 7200 if cap > 0 else 0)) if s else 0
                rpm_code = 1 if rpm_val == 1 else (min(255, rpm_val // 200) if rpm_val >= 200 else 0)
                make = str(s.get("make", "")) if s else ""
                dfw = str(s.get("fw", "")) if s else ""
                dser = str(s.get("serial", f"ODP-BAY{idx:02d}" if cap > 0 else "")) if s else ""
                rec = bytearray(stride)
                rec[0] = idx & 0xFF
                rec[1] = status_b & 0xFF
                struct.pack_into(">H", rec, 2, err_cnt & 0xFFFF)
                struct.pack_into(">I", rec, 4, flags & 0xFFFFFFFF)
                rec[8] = drive_type & 0xFF
                rec[9] = temp_c & 0xFF
                rec[10] = ssd_life & 0xFF
                rec[11] = rpm_code & 0xFF
                rec[12:56] = _pad_ascii(make, 44)
                rec[56:68] = _pad_ascii(dfw, 12)
                rec[68:92] = _pad_ascii(dser, 24)
                struct.pack_into(">Q", rec, 92, cap)
                body.extend(rec)
            payload = bytes(body)
        else:
            payload = b"\x00" * 16

        page = struct.pack(">BBH", 0x7A, subpage & 0xFF, len(payload)) + payload
        return self._wrap_mode_sense_10(page)

    def execute_cdb(self, cdb: bytes, data_out: bytes = b"") -> tuple[int, bytes]:
        """Execute a single SCSI CDB and return `(scsi_status, data_in)`."""
        if not cdb:
            self._set_sense(0x05, 0x20, 0x00)
            return SCSI_STATUS_CHECK_CONDITION, b""
        op = cdb[0]

        if op == SCSI_TEST_UNIT_READY or op == SCSI_SYNCHRONIZE_CACHE_10:
            return SCSI_STATUS_GOOD, b""

        if op == SCSI_REQUEST_SENSE:
            alloc = cdb[4] if len(cdb) > 4 else 18
            return SCSI_STATUS_GOOD, self.last_sense[:alloc]

        if op == SCSI_INQUIRY:
            evpd = bool(cdb[1] & 0x01) if len(cdb) > 1 else False
            page_code = cdb[2] if len(cdb) > 2 else 0
            alloc = struct.unpack_from(">H", cdb, 3)[0] if len(cdb) >= 5 else 36
            if evpd:
                if page_code == 0x00:
                    body = bytes([0x00, 0x00, 0x00, 0x03, 0x00, 0x80, 0x83])
                elif page_code == 0x80:
                    ser = self.serial.encode("ascii", "replace")
                    body = bytes([0x00, 0x80, 0x00, len(ser)]) + ser
                elif page_code == 0x83:
                    iqn_b = self.iqn.encode("ascii", "replace")
                    desc = bytes([0x03, 0x08, 0x00, len(iqn_b)]) + iqn_b
                    body = struct.pack(">BBH", 0x00, 0x83, len(desc)) + desc
                else:
                    self._set_sense(0x05, 0x24, 0x00)
                    return SCSI_STATUS_CHECK_CONDITION, b""
                return SCSI_STATUS_GOOD, body[:alloc]
            # Standard 36-byte INQUIRY matching real Drobo DAS/SAN hardware
            inq = bytearray(36)
            inq[0] = 0x00  # Direct-access block device
            inq[2] = 0x05  # SPC-3
            inq[3] = 0x02  # Response data format
            inq[4] = 31    # Additional length
            inq[8:16] = _pad_ascii("TRUSTED", 8, b" ")
            inq[16:32] = _pad_ascii(self.model_label, 16, b" ")
            inq[32:36] = _pad_ascii("1.00", 4, b" ")
            return SCSI_STATUS_GOOD, bytes(inq[:alloc])

        if op == SCSI_REPORT_LUNS:
            # 1 LUN (LUN 0)
            return SCSI_STATUS_GOOD, struct.pack(">IIQ", 8, 0, 0)

        if op == SCSI_READ_CAPACITY_10:
            last_lba = min(0xFFFFFFFF, max(0, (self.capacity_bytes // SECTOR_SIZE) - 1))
            return SCSI_STATUS_GOOD, struct.pack(">II", last_lba, SECTOR_SIZE)

        if op == SCSI_SERVICE_ACTION_IN_16 and len(cdb) >= 2 and (cdb[1] & 0x1F) == 0x10:
            last_lba = max(0, (self.capacity_bytes // SECTOR_SIZE) - 1)
            return SCSI_STATUS_GOOD, struct.pack(">QI20x", last_lba, SECTOR_SIZE)

        if op == SCSI_MODE_SENSE_10 and len(cdb) >= 9:
            page_code = cdb[2] & 0x3F
            subpage = cdb[3]
            alloc = struct.unpack_from(">H", cdb, 7)[0]
            if page_code == 0x3A:
                data = self._build_mode_page_3a(subpage)
                return SCSI_STATUS_GOOD, data[:alloc] if alloc else data
            # Minimal valid header for standard pages (e.g., 0x3F / 0x08)
            return SCSI_STATUS_GOOD, self._wrap_mode_sense_10(b"")[:alloc]

        if op in (SCSI_READ_10, SCSI_READ_16):
            if op == SCSI_READ_10 and len(cdb) >= 9:
                lba = struct.unpack_from(">I", cdb, 2)[0]
                blocks = struct.unpack_from(">H", cdb, 7)[0]
            elif op == SCSI_READ_16 and len(cdb) >= 14:
                lba = struct.unpack_from(">Q", cdb, 2)[0]
                blocks = struct.unpack_from(">I", cdb, 10)[0]
            else:
                self._set_sense(0x05, 0x24, 0x00)
                return SCSI_STATUS_CHECK_CONDITION, b""
            off = lba * SECTOR_SIZE
            length = blocks * SECTOR_SIZE
            if self.read_blocks is not None:
                return SCSI_STATUS_GOOD, self.read_blocks(off, length)
            assert self._mem_backing is not None
            if off + length <= len(self._mem_backing):
                return SCSI_STATUS_GOOD, bytes(self._mem_backing[off : off + length])
            return SCSI_STATUS_GOOD, b"\x00" * length

        if op in (SCSI_WRITE_10, SCSI_WRITE_16):
            if self.read_only:
                # Sense Key 0x07 = DATA PROTECT, ASC 0x27 = Write Protected
                self._set_sense(0x07, 0x27, 0x00)
                return SCSI_STATUS_CHECK_CONDITION, b""
            if op == SCSI_WRITE_10 and len(cdb) >= 9:
                lba = struct.unpack_from(">I", cdb, 2)[0]
            elif op == SCSI_WRITE_16 and len(cdb) >= 14:
                lba = struct.unpack_from(">Q", cdb, 2)[0]
            else:
                self._set_sense(0x05, 0x24, 0x00)
                return SCSI_STATUS_CHECK_CONDITION, b""
            off = lba * SECTOR_SIZE
            if self.write_blocks is not None:
                self.write_blocks(off, data_out)
            elif self._mem_backing is not None and off + len(data_out) <= len(self._mem_backing):
                self._mem_backing[off : off + len(data_out)] = data_out
            return SCSI_STATUS_GOOD, b""

        if op == SCSI_DROBO_VU and len(cdb) >= 4:
            sysop = cdb[3]
            if sysop == 0x06:  # SYSOP_IDENTIFY
                self.identify_count += 1
                return SCSI_STATUS_GOOD, b""
            if sysop == 0x18 and len(data_out) >= 2:  # SYSOP_SET_DIM_LEVEL
                self.dim_level = max(0, min(60, struct.unpack_from(">H", data_out, 0)[0]))
                return SCSI_STATUS_GOOD, b""
            if sysop == 0x21:  # SYSOP_GET_DIM_LEVEL
                return SCSI_STATUS_GOOD, struct.pack(">H", self.dim_level)
            if sysop == 0x0A:  # SYSOP_RUN_ESA_COMMAND
                cmd = data_out.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
                out = self.run_esa_command(cmd) if self.run_esa_command is not None else f"OK: {cmd}"
                return SCSI_STATUS_GOOD, out.encode("utf-8", "replace")
            return SCSI_STATUS_GOOD, b""

        self._set_sense(0x05, 0x20, 0x00)  # ILLEGAL REQUEST / Invalid command
        return SCSI_STATUS_CHECK_CONDITION, b""


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("EOF")
        buf.extend(chunk)
    return bytes(buf)


def _iscsi_pad(data: bytes) -> bytes:
    rem = len(data) % 4
    return data if rem == 0 else data + b"\x00" * (4 - rem)


def _pack_iscsi_pdu(
    opcode: int,
    flags: int,
    data: bytes,
    *,
    itt: int,
    stat_sn: int,
    exp_cmd_sn: int,
    max_cmd_sn: int,
    bhs_extra: bytes = b"\x00" * 16,
    bhs_word2: int = 0,
    lun: bytes = b"\x00" * 8,
) -> bytes:
    dlen = len(data)
    bhs = bytearray(48)
    bhs[0] = opcode & 0x3F
    bhs[1] = flags & 0xFF
    bhs[2] = (bhs_word2 >> 8) & 0xFF
    bhs[3] = bhs_word2 & 0xFF
    # Byte 4 = TotalAHSLength (0), Bytes 5..7 = DataSegmentLength (24-bit BE)
    bhs[5] = (dlen >> 16) & 0xFF
    bhs[6] = (dlen >> 8) & 0xFF
    bhs[7] = dlen & 0xFF
    bhs[8:16] = lun[:8].ljust(8, b"\x00")
    struct.pack_into(">I", bhs, 16, itt)
    struct.pack_into(">III", bhs, 24, stat_sn, exp_cmd_sn, max_cmd_sn)
    if bhs_extra:
        bhs[36:48] = bhs_extra[:12].ljust(12, b"\x00")
    return bytes(bhs) + _iscsi_pad(data)


class DroboIscsiTargetServer:
    """Pure-Python RFC 3720 iSCSI Target (`TCP 3260`) serving `DroboScsiDevice`."""

    def __init__(
        self,
        device: DroboScsiDevice,
        *,
        host: str = "0.0.0.0",
        port: int = 3260,
        logger: Callable[[str], None] | None = None,
    ) -> None:
        self.device = device
        self.host = host
        self.port = int(port)
        self.logger = logger
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sessions_served = 0

    @property
    def bound_port(self) -> int:
        if self._sock is not None:
            return int(self._sock.getsockname()[1])
        return self.port

    def start(self) -> int:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((self.host, self.port))
        s.listen(8)
        s.settimeout(0.25)
        self._sock = s
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self.bound_port

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self.sessions_served += 1
            threading.Thread(target=self._handle_conn, args=(conn, addr), daemon=True).start()

    def _handle_conn(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        stat_sn = 0
        exp_cmd_sn = 0
        try:
            conn.settimeout(10.0)
            local_ip = conn.getsockname()[0]
            local_port = conn.getsockname()[1]
            while not self._stop.is_set():
                bhs = _recv_exact(conn, 48)
                opcode = bhs[0] & 0x3F
                dlen = (bhs[5] << 16) | (bhs[6] << 8) | bhs[7]
                pad_len = (4 - (dlen % 4)) % 4
                payload = _recv_exact(conn, dlen + pad_len)[:dlen] if dlen else b""
                itt = struct.unpack_from(">I", bhs, 16)[0]
                cmd_sn = struct.unpack_from(">I", bhs, 24)[0]
                if cmd_sn >= exp_cmd_sn:
                    exp_cmd_sn = cmd_sn + (0 if (bhs[0] & 0x40) else 1)
                max_cmd_sn = exp_cmd_sn + 32

                if opcode == ISCSI_OP_LOGIN_REQ:
                    csg = (bhs[1] >> 2) & 0x03
                    nsg = bhs[1] & 0x03
                    transit = bool(bhs[1] & 0x80)
                    kvs = [kv for kv in payload.decode("ascii", "replace").split("\x00") if "=" in kv]
                    kv_map = dict(kv.split("=", 1) for kv in kvs)
                    resp_pairs = [
                        f"TargetPortalGroupTag=1",
                        "HeaderDigest=None",
                        "DataDigest=None",
                        "ImmediateData=Yes",
                        "InitialR2T=Yes",
                        "MaxRecvDataSegmentLength=262144",
                    ]
                    if "AuthMethod" in kv_map:
                        resp_pairs.insert(0, "AuthMethod=None")
                    resp_data = ("\x00".join(resp_pairs) + "\x00").encode("ascii")
                    flags = (0x80 if transit else 0x00) | (csg << 2) | nsg
                    isid = bhs[8:14]
                    tsih = struct.pack(">H", 1 if (transit and nsg == 3) else 0)
                    pdu = _pack_iscsi_pdu(
                        ISCSI_OP_LOGIN_RSP,
                        flags,
                        resp_data,
                        itt=itt,
                        stat_sn=stat_sn,
                        exp_cmd_sn=exp_cmd_sn,
                        max_cmd_sn=max_cmd_sn,
                        lun=isid + tsih,
                    )
                    stat_sn += 1
                    conn.sendall(pdu)

                elif opcode == ISCSI_OP_TEXT_REQ:
                    # SendTargets=All -> advertise our Drobo IQN & portal!
                    resp_text = (
                        f"TargetName={self.device.iqn}\x00"
                        f"TargetAddress={local_ip}:{local_port},1\x00"
                    ).encode("ascii")
                    pdu = _pack_iscsi_pdu(
                        ISCSI_OP_TEXT_RSP,
                        0x80,  # Final
                        resp_text,
                        itt=itt,
                        stat_sn=stat_sn,
                        exp_cmd_sn=exp_cmd_sn,
                        max_cmd_sn=max_cmd_sn,
                    )
                    stat_sn += 1
                    conn.sendall(pdu)

                elif opcode == ISCSI_OP_SCSI_CMD:
                    cdb = bhs[32:48]
                    status, data_in = self.device.execute_cdb(cdb, data_out=payload)
                    if data_in:
                        # Data-In PDU with Final + Status bits set when GOOD!
                        din_flags = 0x81 if status == SCSI_STATUS_GOOD else 0x80
                        din = _pack_iscsi_pdu(
                            ISCSI_OP_DATA_IN,
                            din_flags,
                            data_in,
                            itt=itt,
                            stat_sn=stat_sn,
                            exp_cmd_sn=exp_cmd_sn,
                            max_cmd_sn=max_cmd_sn,
                            bhs_word2=status,
                        )
                        stat_sn += 1
                        conn.sendall(din)
                        if status == SCSI_STATUS_GOOD:
                            continue
                    rsp_data = struct.pack(">H", len(self.device.last_sense)) + self.device.last_sense if status != SCSI_STATUS_GOOD else b""
                    rsp = _pack_iscsi_pdu(
                        ISCSI_OP_SCSI_RSP,
                        0x80,
                        rsp_data,
                        itt=itt,
                        stat_sn=stat_sn,
                        exp_cmd_sn=exp_cmd_sn,
                        max_cmd_sn=max_cmd_sn,
                        bhs_word2=status,
                    )
                    stat_sn += 1
                    conn.sendall(rsp)

                elif opcode == ISCSI_OP_NOP_OUT:
                    nop = _pack_iscsi_pdu(
                        ISCSI_OP_NOP_IN,
                        0x80,
                        payload,
                        itt=itt,
                        stat_sn=stat_sn,
                        exp_cmd_sn=exp_cmd_sn,
                        max_cmd_sn=max_cmd_sn,
                    )
                    stat_sn += 1
                    conn.sendall(nop)

                elif opcode == ISCSI_OP_LOGOUT_REQ:
                    lo = _pack_iscsi_pdu(
                        ISCSI_OP_LOGOUT_RSP,
                        0x80,
                        b"",
                        itt=itt,
                        stat_sn=stat_sn,
                        exp_cmd_sn=exp_cmd_sn,
                        max_cmd_sn=max_cmd_sn,
                    )
                    stat_sn += 1
                    conn.sendall(lo)
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
