"""Stage 4C — Zero-dependency Read/Write NBD (Network Block Device) server for OpenBeyondRAID v1.

Exposes any `OpenBeyondRaidPool` (`OBR1`) as a live, mountable **Read/Write** block device
over localhost TCP using the standard NBD fixed-newstyle protocol (`NBD_OPT_GO`, `NBD_OPT_INFO`,
`NBD_OPT_LIST`, `NBD_OPT_EXPORT_NAME`, `NBD_CMD_READ`, `NBD_CMD_WRITE`, `NBD_CMD_FLUSH`,
`NBD_CMD_TRIM`, `NBD_CMD_WRITE_ZEROES`).

Works out of the box with Linux / WSL2:
    python -m beyondraid.open_beyondraid serve-nbd --port 10810 disk0.img disk1.img disk2.img
    sudo modprobe nbd && sudo nbd-client 127.0.0.1 10810 /dev/nbd0 -N obr1
    sudo mkfs.ext4 /dev/nbd0 && sudo mount /dev/nbd0 /mnt/openbeyondraid
"""

from __future__ import annotations

import socket
import struct
import threading
from typing import BinaryIO, Callable

from .pool import OpenBeyondRaidPool

NBDMAGIC = 0x4E42444D41474943
IHAVEOPT = 0x49484156454F5054
NBD_REP_MAGIC = 0x3E889045565A9
NBD_REQUEST_MAGIC = 0x25609513
NBD_SIMPLE_REPLY_MAGIC = 0x67446698

NBD_FLAG_FIXED_NEWSTYLE = 1 << 0
NBD_FLAG_NO_ZEROES = 1 << 1

NBD_OPT_EXPORT_NAME = 1
NBD_OPT_ABORT = 2
NBD_OPT_LIST = 3
NBD_OPT_INFO = 6
NBD_OPT_GO = 7

NBD_REP_ACK = 1
NBD_REP_SERVER = 2
NBD_REP_INFO = 3
NBD_REP_ERR_UNSUP = (1 << 31) + 1
NBD_REP_ERR_INVALID = (1 << 31) + 3
NBD_REP_ERR_UNKNOWN = (1 << 31) + 6

NBD_INFO_EXPORT = 0
NBD_INFO_NAME = 1
NBD_INFO_BLOCK_SIZE = 3

NBD_FLAG_HAS_FLAGS = 1 << 0
NBD_FLAG_READ_ONLY = 1 << 1
NBD_FLAG_SEND_FLUSH = 1 << 2
NBD_FLAG_SEND_TRIM = 1 << 5
NBD_FLAG_SEND_WRITE_ZEROES = 1 << 6

NBD_CMD_READ = 0
NBD_CMD_WRITE = 1
NBD_CMD_DISC = 2
NBD_CMD_FLUSH = 3
NBD_CMD_TRIM = 4
NBD_CMD_WRITE_ZEROES = 6

NBD_OK = 0
NBD_EPERM = 1
NBD_EIO = 5
NBD_EINVAL = 22
NBD_ENOSPC = 28

MAX_IO_CHUNK = 16 * 1024 * 1024


def _read_exact(rfile: BinaryIO, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = rfile.read(n - len(buf))
        if not chunk:
            raise EOFError("NBD stream closed")
        buf.extend(chunk)
    return bytes(buf)


def _write_opt_reply(wfile: BinaryIO, opt: int, reply_type: int, payload: bytes = b"") -> None:
    wfile.write(struct.pack(">QIII", NBD_REP_MAGIC, opt, reply_type, len(payload)) + payload)
    wfile.flush()


class ReadWriteNbdServer:
    """Thread-safe Read/Write NBD server backed by a Copy-on-Write `OpenBeyondRaidPool`."""

    def __init__(
        self,
        pool: OpenBeyondRaidPool,
        *,
        host: str = "127.0.0.1",
        port: int = 10810,
        export_name: str = "obr1",
        read_only: bool = False,
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        self.pool = pool
        self.host = host
        self.requested_port = port
        self.export_name = export_name
        self.read_only = read_only
        self.log_cb = log_cb

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.bound_port: int = 0
        self.reads: int = 0
        self.writes: int = 0
        self.trims: int = 0
        self.flushes: int = 0

    def _transmission_flags(self) -> int:
        flags = NBD_FLAG_HAS_FLAGS | NBD_FLAG_SEND_FLUSH
        if self.read_only:
            flags |= NBD_FLAG_READ_ONLY
        else:
            flags |= NBD_FLAG_SEND_TRIM | NBD_FLAG_SEND_WRITE_ZEROES
        return flags

    def _log(self, msg: str) -> None:
        if self.log_cb is not None:
            self.log_cb(msg)

    def start(self) -> int:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((self.host, self.requested_port))
        srv.listen(8)
        srv.settimeout(0.5)
        self._sock = srv
        self.bound_port = int(srv.getsockname()[1])
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._accept_loop, name="OBR1-NBD-RW", daemon=True)
        self._thread.start()
        mode = "READ-ONLY" if self.read_only else "READ/WRITE"
        self._log(
            f"OpenBeyondRAID {mode} NBD listening on {self.host}:{self.bound_port} "
            f"(export={self.export_name!r}, size={self.pool.virtual_size:,} B)"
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
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            t = threading.Thread(target=self._handle_socket, args=(conn,), daemon=True)
            t.start()

    def _handle_socket(self, conn: socket.socket) -> None:
        try:
            with conn:
                rfile = conn.makefile("rb")
                wfile = conn.makefile("wb")
                try:
                    self.handle_stream(rfile, wfile)
                finally:
                    rfile.close()
                    wfile.close()
        except (EOFError, OSError):
            pass

    def handle_stream(self, rfile: BinaryIO, wfile: BinaryIO) -> None:
        """Run complete NBD fixed-newstyle handshake + R/W transmission loop on any pair of binary streams."""
        # 1. Server greeting
        wfile.write(struct.pack(">QQH", NBDMAGIC, IHAVEOPT, NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES))
        wfile.flush()

        # 2. Client flags
        client_flags = struct.unpack(">I", _read_exact(rfile, 4))[0]
        no_zeroes = bool(client_flags & NBD_FLAG_NO_ZEROES)

        # 3. Option haggling loop
        export_bytes = self.export_name.encode("utf-8")
        tflags = self._transmission_flags()
        while True:
            opt_magic, opt, opt_len = struct.unpack(">QII", _read_exact(rfile, 16))
            if opt_magic != IHAVEOPT:
                raise ValueError(f"Bad NBD option magic: 0x{opt_magic:016X}")
            opt_data = _read_exact(rfile, opt_len) if opt_len else b""

            if opt == NBD_OPT_ABORT:
                _write_opt_reply(wfile, opt, NBD_REP_ACK)
                return
            elif opt == NBD_OPT_LIST:
                _write_opt_reply(wfile, opt, NBD_REP_SERVER, struct.pack(">I", len(export_bytes)) + export_bytes)
                _write_opt_reply(wfile, opt, NBD_REP_ACK)
            elif opt == NBD_OPT_EXPORT_NAME:
                req_name = opt_data.decode("utf-8", "replace")
                if req_name not in ("", self.export_name):
                    return
                tail = b"" if no_zeroes else (b"\x00" * 124)
                wfile.write(struct.pack(">QH", self.pool.virtual_size, tflags) + tail)
                wfile.flush()
                break
            elif opt in (NBD_OPT_INFO, NBD_OPT_GO):
                if len(opt_data) < 6:
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                    continue
                nlen = struct.unpack_from(">I", opt_data, 0)[0]
                req_name = opt_data[4 : 4 + nlen].decode("utf-8", "replace")
                if req_name not in ("", self.export_name):
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_UNKNOWN)
                    continue
                _write_opt_reply(wfile, opt, NBD_REP_INFO, struct.pack(">HQH", NBD_INFO_EXPORT, self.pool.virtual_size, tflags))
                _write_opt_reply(wfile, opt, NBD_REP_INFO, struct.pack(">H", NBD_INFO_NAME) + export_bytes)
                bs = self.pool.block_size
                _write_opt_reply(wfile, opt, NBD_REP_INFO, struct.pack(">HIII", NBD_INFO_BLOCK_SIZE, 512, bs, MAX_IO_CHUNK))
                _write_opt_reply(wfile, opt, NBD_REP_ACK)
                if opt == NBD_OPT_GO:
                    break
            else:
                _write_opt_reply(wfile, opt, NBD_REP_ERR_UNSUP)

        # 4. Transmission phase
        while True:
            hdr = _read_exact(rfile, 28)
            magic, _cflags, ctype, handle, offset, length = struct.unpack(">IHHQQI", hdr)
            if magic != NBD_REQUEST_MAGIC:
                raise ValueError(f"Bad NBD request magic: 0x{magic:08X}")

            if ctype == NBD_CMD_DISC:
                with self._lock:
                    self.pool.flush()
                return

            if ctype == NBD_CMD_READ:
                if length > MAX_IO_CHUNK or offset + length > self.pool.virtual_size:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
                    wfile.flush()
                    continue
                try:
                    with self._lock:
                        data = self.pool.read_bytes(offset, length)
                        self.reads += 1
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle) + data)
                except OSError:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EIO, handle))
                wfile.flush()

            elif ctype == NBD_CMD_WRITE:
                payload = _read_exact(rfile, length) if length else b""
                if self.read_only:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, handle))
                    wfile.flush()
                    continue
                if length > MAX_IO_CHUNK or offset + length > self.pool.virtual_size:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
                    wfile.flush()
                    continue
                try:
                    with self._lock:
                        self.pool.write_bytes(offset, payload)
                        self.writes += 1
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle))
                except OSError as exc:
                    err = NBD_ENOSPC if "Not enough free" in str(exc) else NBD_EIO
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, err, handle))
                wfile.flush()

            elif ctype == NBD_CMD_FLUSH:
                try:
                    with self._lock:
                        self.pool.flush()
                        self.flushes += 1
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle))
                except OSError:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EIO, handle))
                wfile.flush()

            elif ctype == NBD_CMD_TRIM:
                if self.read_only:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, handle))
                else:
                    try:
                        with self._lock:
                            self.pool.trim_bytes(offset, length)
                            self.trims += 1
                        wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle))
                    except OSError:
                        wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
                wfile.flush()

            elif ctype == NBD_CMD_WRITE_ZEROES:
                if self.read_only:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, handle))
                elif length > MAX_IO_CHUNK or offset + length > self.pool.virtual_size:
                    wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
                else:
                    try:
                        with self._lock:
                            # Aligned zero writes reclaim chunks via TRIM; unaligned edge writes zero-fill
                            bs = self.pool.block_size
                            if offset % bs == 0 and length % bs == 0:
                                self.pool.trim_bytes(offset, length)
                            else:
                                self.pool.write_bytes(offset, b"\x00" * length)
                            self.writes += 1
                        wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_OK, handle))
                    except OSError:
                        wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EIO, handle))
                wfile.flush()

            else:
                wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, NBD_EINVAL, handle))
                wfile.flush()
