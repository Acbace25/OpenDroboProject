"""Stage 4A — Zero-dependency strictly Read-Only NBD (Network Block Device) server.

Exposes any BeyondRAID virtual LUN (or a single GPT/MBR partition slice) as a live
read-only block device over localhost TCP using the standard NBD fixed-newstyle protocol
(`NBD_OPT_GO`, `NBD_OPT_INFO`, `NBD_OPT_LIST`, `NBD_OPT_EXPORT_NAME`, `NBD_FLAG_READ_ONLY`).

Works out of the box with:
  * Linux:   `sudo modprobe nbd max_part=16 && sudo nbd-client 127.0.0.1 10809 /dev/nbd0 -r -N drobo`
             then `sudo mount -o ro,noload /dev/nbd0p1 /mnt/drobo` (ext4, NTFS, HFS+, exFAT!)
  * Windows: `wnbd-client map OpenDrobo 127.0.0.1 --port 10809 --read-only` (WNBD driver)
  * Any OS:  `qemu-nbd`, `libnbd`, `nbdfuse`, forensic tools (`TestDisk`, `ddrescue`, `SleuthKit`)

ALL write, trim, and write-zero commands are strictly rejected with `NBD_EPERM` (read-only).
"""

from __future__ import annotations

import socket
import struct
import sys
import threading
from pathlib import Path
from typing import Callable

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    __package__ = "beyondraid.recovery"

from .pack import BeyondRaidError, BeyondRaidPack

# NBD protocol magic numbers & flags (RFC / NBD proto.md)
NBDMAGIC = 0x4E42444D41474943  # "NBDMAGIC"
IHAVEOPT = 0x49484156454F5054  # "IHAVEOPT"
NBD_REP_MAGIC = 0x3E889045565A9
NBD_REQUEST_MAGIC = 0x25609513
NBD_SIMPLE_REPLY_MAGIC = 0x67446698

# Handshake flags
NBD_FLAG_FIXED_NEWSTYLE = 1 << 0
NBD_FLAG_NO_ZEROES = 1 << 1

# Client option codes
NBD_OPT_EXPORT_NAME = 1
NBD_OPT_ABORT = 2
NBD_OPT_LIST = 3
NBD_OPT_INFO = 6
NBD_OPT_GO = 7

# Option reply codes
NBD_REP_ACK = 1
NBD_REP_SERVER = 2
NBD_REP_INFO = 3
NBD_REP_ERR_UNSUP = (1 << 31) + 1
NBD_REP_ERR_INVALID = (1 << 31) + 3
NBD_REP_ERR_UNKNOWN = (1 << 31) + 6

# NBD_INFO subtypes
NBD_INFO_EXPORT = 0
NBD_INFO_NAME = 1
NBD_INFO_BLOCK_SIZE = 3

# Transmission flags (STRICTLY READ-ONLY!)
NBD_FLAG_HAS_FLAGS = 1 << 0
NBD_FLAG_READ_ONLY = 1 << 1
NBD_TRANSMISSION_FLAGS_RO = NBD_FLAG_HAS_FLAGS | NBD_FLAG_READ_ONLY

# Transmission commands
NBD_CMD_READ = 0
NBD_CMD_WRITE = 1
NBD_CMD_DISC = 2
NBD_CMD_FLUSH = 3
NBD_CMD_TRIM = 4
NBD_CMD_WRITE_ZEROES = 6

# Standard NBD error codes
NBD_OK = 0
NBD_EPERM = 1
NBD_EIO = 5
NBD_EINVAL = 22

# Safety cap for single NBD read request (16 MiB)
MAX_READ_CHUNK = 16 * 1024 * 1024


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("NBD client disconnected")
        buf.extend(chunk)
    return bytes(buf)


def _send_opt_reply(sock: socket.socket, opt: int, reply_type: int, payload: bytes = b"") -> None:
    hdr = struct.pack(">QIII", NBD_REP_MAGIC, opt, reply_type, len(payload))
    sock.sendall(hdr + payload)


class ReadOnlyNbdServer:
    """Thread-safe strictly read-only NBD server exposing a BeyondRAID virtual LUN."""

    def __init__(
        self,
        pack: BeyondRaidPack,
        *,
        host: str = "127.0.0.1",
        port: int = 10809,
        lun_index: int = 0,
        export_name: str = "drobo",
        slice_offset: int = 0,
        slice_size: int | None = None,
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        if lun_index not in pack.luns:
            raise BeyondRaidError(
                f"LUN #{lun_index} not found in pack (available: {sorted(pack.luns)})"
            )
        self.pack = pack
        self.host = host
        self.requested_port = port
        self.lun_index = lun_index
        self.export_name = export_name
        self.slice_offset = max(0, slice_offset)
        lun_total = pack.luns[lun_index].size_bytes
        avail = max(0, lun_total - self.slice_offset)
        self.export_size = min(avail, slice_size) if slice_size is not None else avail
        self.log_cb = log_cb

        self._pack_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._client_threads: list[threading.Thread] = []
        self.bound_port: int = 0
        self.bytes_read: int = 0
        self.read_ops: int = 0

    def _log(self, msg: str) -> None:
        if self.log_cb is not None:
            self.log_cb(msg)

    def start(self) -> int:
        """Bind listening socket and start accepting read-only NBD connections in background."""
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.requested_port))
        srv.listen(8)
        srv.settimeout(0.5)
        self._sock = srv
        self.bound_port = int(srv.getsockname()[1])
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._accept_loop, name="OpenDrobo-NBD", daemon=True)
        self._thread.start()
        self._log(
            f"Read-only NBD server listening on {self.host}:{self.bound_port} "
            f"(export={self.export_name!r}, size={self.export_size:,} B)"
        )
        return self.bound_port

    def stop(self) -> None:
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> ReadOnlyNbdServer:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(
                target=self._handle_client,
                args=(conn, addr),
                name=f"NBD-{addr[0]}:{addr[1]}",
                daemon=True,
            )
            self._client_threads.append(t)
            t.start()

    def _accepts_export(self, requested: str) -> bool:
        return requested in ("", self.export_name, f"lun{self.lun_index}")

    def _handle_client(self, conn: socket.socket, addr: tuple[str, int]) -> None:
        self._log(f"NBD client connected from {addr[0]}:{addr[1]}")
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            # 1. Fixed newstyle handshake
            conn.sendall(struct.pack(">QQH", NBDMAGIC, IHAVEOPT, NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES))
            (client_flags,) = struct.unpack(">I", _recv_exact(conn, 4))
            no_zeroes = bool(client_flags & NBD_FLAG_NO_ZEROES)

            # 2. Option negotiation
            entered_transmission = False
            while not self._stop_event.is_set():
                magic, opt, length = struct.unpack(">QII", _recv_exact(conn, 16))
                if magic != IHAVEOPT or length > 65536:
                    break
                payload = _recv_exact(conn, length) if length else b""

                if opt == NBD_OPT_ABORT:
                    _send_opt_reply(conn, opt, NBD_REP_ACK)
                    return

                if opt == NBD_OPT_LIST:
                    name_b = self.export_name.encode("utf-8")
                    _send_opt_reply(conn, opt, NBD_REP_SERVER, struct.pack(">I", len(name_b)) + name_b)
                    _send_opt_reply(conn, opt, NBD_REP_ACK)
                    continue

                if opt == NBD_OPT_EXPORT_NAME:
                    req_name = payload.decode("utf-8", errors="replace")
                    if not self._accepts_export(req_name):
                        return
                    reply = struct.pack(">QH", self.export_size, NBD_TRANSMISSION_FLAGS_RO)
                    if not no_zeroes:
                        reply += b"\x00" * 124
                    conn.sendall(reply)
                    entered_transmission = True
                    break

                if opt in (NBD_OPT_INFO, NBD_OPT_GO):
                    if len(payload) < 4:
                        _send_opt_reply(conn, opt, NBD_REP_ERR_INVALID)
                        continue
                    (name_len,) = struct.unpack_from(">I", payload, 0)
                    if 4 + name_len + 2 > len(payload):
                        _send_opt_reply(conn, opt, NBD_REP_ERR_INVALID)
                        continue
                    req_name = payload[4 : 4 + name_len].decode("utf-8", errors="replace")
                    if not self._accepts_export(req_name):
                        _send_opt_reply(conn, opt, NBD_REP_ERR_UNKNOWN)
                        continue
                    # Send NBD_INFO_EXPORT, NBD_INFO_NAME, NBD_INFO_BLOCK_SIZE, then ACK
                    _send_opt_reply(
                        conn,
                        opt,
                        NBD_REP_INFO,
                        struct.pack(">HQH", NBD_INFO_EXPORT, self.export_size, NBD_TRANSMISSION_FLAGS_RO),
                    )
                    _send_opt_reply(
                        conn,
                        opt,
                        NBD_REP_INFO,
                        struct.pack(">H", NBD_INFO_NAME) + self.export_name.encode("utf-8"),
                    )
                    _send_opt_reply(
                        conn,
                        opt,
                        NBD_REP_INFO,
                        struct.pack(">HIII", NBD_INFO_BLOCK_SIZE, 512, 4096, MAX_READ_CHUNK),
                    )
                    _send_opt_reply(conn, opt, NBD_REP_ACK)
                    if opt == NBD_OPT_GO:
                        entered_transmission = True
                        break
                    continue

                _send_opt_reply(conn, opt, NBD_REP_ERR_UNSUP)

            if not entered_transmission:
                return

            # 3. Strictly Read-Only Transmission Phase
            while not self._stop_event.is_set():
                req_hdr = _recv_exact(conn, 28)
                magic, _flags, cmd, handle, offset, length = struct.unpack(">IHHQQI", req_hdr)
                if magic != NBD_REQUEST_MAGIC:
                    break

                if cmd == NBD_CMD_DISC:
                    break

                if cmd == NBD_CMD_FLUSH:
                    conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle))
                    continue

                if cmd == NBD_CMD_WRITE:
                    # Drain write payload so socket framing stays intact, then reject with EPERM
                    if length > 0:
                        rem = length
                        while rem > 0:
                            chunk = conn.recv(min(rem, 65536))
                            if not chunk:
                                return
                            rem -= len(chunk)
                    conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, handle))
                    continue

                if cmd in (NBD_CMD_TRIM, NBD_CMD_WRITE_ZEROES):
                    conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, handle))
                    continue

                if cmd == NBD_CMD_READ:
                    if length > MAX_READ_CHUNK or offset + length > self.export_size:
                        conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
                        continue
                    try:
                        with self._pack_lock:
                            data = self.pack.read_lun(
                                self.slice_offset + offset,
                                length,
                                lun_index=self.lun_index,
                            )
                        self.bytes_read += len(data)
                        self.read_ops += 1
                    except Exception as exc:
                        self._log(f"NBD read error @ 0x{offset:x} ({length} B): {exc}")
                        conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EIO, handle))
                        continue
                    conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle) + data)
                    continue

                conn.sendall(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
        except (EOFError, ConnectionResetError, BrokenPipeError, OSError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            self._log(f"NBD client disconnected ({addr[0]}:{addr[1]})")
