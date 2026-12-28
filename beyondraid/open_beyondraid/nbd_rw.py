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

import copy
import errno
import json
import socket
import struct
import threading
from typing import BinaryIO, Callable

from .pool import OpenBeyondRaidPool, SB_SLOT_SIZE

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

NBD_CMD_FLAG_FUA = 1 << 0
NBD_CMD_FLAG_NO_HOLE = 1 << 1

NBD_OK = 0
NBD_EPERM = 1
NBD_EIO = 5
NBD_EINVAL = 22
NBD_ENOSPC = 28

MAX_IO_CHUNK = 16 * 1024 * 1024
MAX_NAME_LEN = 4096
MAX_OPTION_LEN = 4 + MAX_NAME_LEN + 2 + 2 * 65535  # GO/INFO: name and uint16 info IDs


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


def _pool_error(exc: OSError | EOFError | ValueError | RuntimeError) -> int:
    # v1's allocator and fixed-size JSON slot predate errno-based capacity errors.
    if isinstance(exc, ValueError):
        return NBD_ENOSPC if str(exc).startswith("Superblock state exceeds") else NBD_EINVAL
    if isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or str(exc).startswith("Not enough free disks/chunks")):
        return NBD_ENOSPC
    return NBD_EIO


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
        self._lifecycle_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._workers: dict[threading.Thread, socket.socket] = {}
        # Session-scoped in-memory reservation for NO_HOLE CoW overwrite headroom (v1).
        self._no_hole_reserved: set[int] = set()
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
        with self._lifecycle_lock:
            if self._thread is not None:
                raise RuntimeError("NBD server already running")
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                srv.bind((self.host, self.requested_port))
                srv.listen(8)
                srv.settimeout(0.5)
            except Exception:
                srv.close()
                raise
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
        with self._lifecycle_lock:
            if self._thread is None:
                return
            self._stop_event.set()
            assert self._sock is not None
            self._sock.close()
            # Only the accept loop modifies the registry. Stop it before taking ownership.
            self._thread.join()
            self._sock = None
            for conn in self._workers.values():
                try:
                    conn.shutdown(socket.SHUT_RDWR)  # wake blocked makefile reads/writes
                except OSError:
                    pass  # already disconnected
            for worker in self._workers:
                worker.join()
            self._workers.clear()
            self._thread = None
            if not self.read_only:
                with self._lock:
                    self.pool.flush()

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop_event.is_set():
            try:
                conn, _addr = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            self._workers = {t: s for t, s in self._workers.items() if t.is_alive()}
            worker = threading.Thread(target=self._handle_socket, args=(conn,), daemon=True)
            worker.start()
            self._workers[worker] = conn

    def _handle_socket(self, conn: socket.socket) -> None:
        stop_ev = self._stop_event

        class _StoppableReader:
            def __init__(self, inner: BinaryIO) -> None:
                self._inner = inner

            def read(self, n: int = -1) -> bytes:
                while True:
                    try:
                        return self._inner.read(n)
                    except socket.timeout:
                        if stop_ev.is_set():
                            return b""

        try:
            conn.settimeout(0.25)
            with conn, conn.makefile("rb") as rfile, conn.makefile("wb") as wfile:
                self.handle_stream(_StoppableReader(rfile), wfile)  # type: ignore[arg-type]
        except (EOFError, OSError):
            pass

    def handle_stream(self, rfile: BinaryIO, wfile: BinaryIO) -> None:
        """Run complete NBD fixed-newstyle handshake + R/W transmission loop on any pair of binary streams."""
        # 1. Server greeting
        wfile.write(struct.pack(">QQH", NBDMAGIC, IHAVEOPT, NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES))
        wfile.flush()

        # 2. Client flags
        client_flags = struct.unpack(">I", _read_exact(rfile, 4))[0]
        if client_flags & ~(NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES):
            return
        no_zeroes = bool(client_flags & NBD_FLAG_NO_ZEROES)

        # 3. Option haggling loop
        export_bytes = self.export_name.encode("utf-8")
        tflags = self._transmission_flags()
        while not self._stop_event.is_set():
            opt_magic, opt, opt_len = struct.unpack(">QII", _read_exact(rfile, 16))
            if opt_magic != IHAVEOPT:
                return
            if opt_len > MAX_OPTION_LEN:
                if opt != NBD_OPT_EXPORT_NAME:
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                return
            opt_data = _read_exact(rfile, opt_len)
            if opt in (NBD_OPT_LIST, NBD_OPT_ABORT) and opt_data:
                _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                continue

            if opt == NBD_OPT_ABORT:
                _write_opt_reply(wfile, opt, NBD_REP_ACK)
                return
            elif opt == NBD_OPT_LIST:
                _write_opt_reply(wfile, opt, NBD_REP_SERVER, struct.pack(">I", len(export_bytes)) + export_bytes)
                _write_opt_reply(wfile, opt, NBD_REP_ACK)
            elif opt == NBD_OPT_EXPORT_NAME:
                if opt_data not in (b"", export_bytes):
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
                if nlen > MAX_NAME_LEN or 6 + nlen > opt_len:
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                    continue
                count = struct.unpack_from(">H", opt_data, 4 + nlen)[0]
                if opt_len != 6 + nlen + 2 * count:
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                    continue
                try:
                    req_name = opt_data[4 : 4 + nlen].decode("utf-8")
                except UnicodeDecodeError:
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                    continue
                if "\x00" in req_name:
                    _write_opt_reply(wfile, opt, NBD_REP_ERR_INVALID)
                    continue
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
        while not self._stop_event.is_set():
            hdr = _read_exact(rfile, 28)
            magic, flags, cmd, handle, offset, length = struct.unpack(">IHHQQI", hdr)
            if magic != NBD_REQUEST_MAGIC:
                return

            if cmd == NBD_CMD_DISC:
                # Per NBD spec, never send a reply to NBD_CMD_DISC; always flush & close.
                if not self.read_only:
                    try:
                        with self._lock:
                            self.pool.flush()
                    except (OSError, EOFError, ValueError, RuntimeError) as exc:
                        self._log(f"Flush on disconnect failed: {exc}")
                return

            err = self._request_error(cmd, flags, offset, length)
            if err:
                wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, err, handle))
                wfile.flush()
                if cmd == NBD_CMD_WRITE:
                    if length > MAX_IO_CHUNK:
                        return  # don't await an unbounded payload
                    # Preserve framing for the next command without buffering the write.
                    while length:
                        length -= len(_read_exact(rfile, min(length, 65536)))
                continue

            payload = _read_exact(rfile, length) if cmd == NBD_CMD_WRITE else b""
            data = b""
            try:
                with self._lock:
                    if self._stop_event.is_set():
                        return
                    if cmd == NBD_CMD_READ:
                        data = self.pool.read_bytes(offset, length)
                        self.reads += 1
                    elif cmd == NBD_CMD_FLUSH:
                        if not self.read_only:
                            self.pool.flush()
                        self.flushes += 1
                    elif cmd == NBD_CMD_TRIM:
                        self._run_durable_mutation(self.pool.trim_bytes, offset, length)
                        self._release_no_hole_range(offset, length)
                        self.trims += 1
                    elif cmd == NBD_CMD_WRITE:
                        if length > 0 and not self._has_cow_headroom(offset, length, mark_no_hole=False):
                            raise OSError(errno.ENOSPC, "Reserved NO_HOLE CoW headroom exhausted")
                        self._run_durable_mutation(self.pool.write_bytes, offset, payload)
                        self.writes += 1
                    elif cmd == NBD_CMD_WRITE_ZEROES:
                        bs = self.pool.block_size
                        no_hole = bool(flags & NBD_CMD_FLAG_NO_HOLE)
                        if not no_hole and offset % bs == 0 and length % bs == 0:
                            self._run_durable_mutation(self.pool.trim_bytes, offset, length)
                            self._release_no_hole_range(offset, length)
                        else:
                            if length > 0 and not self._has_cow_headroom(offset, length, mark_no_hole=no_hole):
                                raise OSError(errno.ENOSPC, "Insufficient CoW headroom for NO_HOLE write zeroes")
                            self._run_durable_mutation(self.pool.write_bytes, offset, bytes(length))
                            if no_hole and length > 0:
                                start_blk = offset // bs
                                end_blk = (offset + length - 1) // bs + 1
                                self._no_hole_reserved.update(range(start_blk, end_blk))
                        self.writes += 1
            except (OSError, EOFError, ValueError, RuntimeError) as exc:
                err = _pool_error(exc)
            wfile.write(struct.pack(">IIQ", NBD_SIMPLE_REPLY_MAGIC, err, handle) + data)
            wfile.flush()

    def _run_durable_mutation(self, fn: Callable, *args) -> None:
        """Enforce data-before-superblock fsync ordering on writable NBD exports."""
        prev_fsync = self.pool.fsync
        self.pool.fsync = True
        try:
            fn(*args)
        finally:
            self.pool.fsync = prev_fsync

    def _release_no_hole_range(self, offset: int, length: int) -> None:
        if length <= 0 or not self._no_hole_reserved:
            return
        bs = self.pool.block_size
        start_blk = (offset + bs - 1) // bs
        end_blk = (offset + length) // bs
        for blk_idx in range(start_blk, end_blk):
            self._no_hole_reserved.discard(blk_idx)

    def _has_cow_headroom(self, offset: int, length: int, *, mark_no_hole: bool) -> bool:
        """Verify data-chunk AND worst-case JSON metadata capacity for NO_HOLE overwrites."""
        bs = self.pool.block_size
        start_blk = offset // bs
        end_blk = (offset + length - 1) // bs + 1
        touched = set(range(start_blk, end_blk))
        reserved_after = (self._no_hole_reserved | touched) if mark_no_hole else self._no_hole_reserved
        if not reserved_after:
            return True
        copies = self.pool.redundancy + 1
        used = self.pool._used_chunks_per_disk()
        stripes = self.pool.state["stripes"]
        free_counts = {du: disk.total_chunks - len(used.get(du, ())) for du, disk in self.pool.disks.items()}
        if len(free_counts) < copies:
            return False

        def _consume(sim_free: dict[str, int], blocks: int) -> bool:
            for _ in range(blocks):
                cands = [du for du, avail in sim_free.items() if avail > 0]
                if len(cands) < copies:
                    return False
                cands.sort(key=lambda du: sim_free[du], reverse=True)
                for du in cands[:copies]:
                    sim_free[du] -= 1
            return True

        # 1. This write itself must fit while old chunks remain pinned during CoW staging.
        sim = dict(free_counts)
        if not _consume(sim, len(touched)):
            return False
        # 2. Release overwritten chunks from existing stripes, then verify reserved_after can still be overwritten.
        for blk_idx in touched:
            entry = stripes.get(str(blk_idx))
            if entry is not None:
                for col in entry["cols"]:
                    du = col["disk"]
                    if du in sim:
                        sim[du] += 1
        if not _consume(sim, len(reserved_after)):
            return False

        # 3. Verify worst-case serialized JSON superblock size (max 10-digit uint32 CRCs and max chunk IDs)
        #    fits inside the 64 KiB slot even after overwriting every NO_HOLE-reserved block.
        sim_state = copy.deepcopy(self.pool.state)
        worst_disks = sorted(
            self.pool.disks.values(),
            key=lambda d: (len(str(max(0, d.total_chunks - 1))), len(d.disk_uuid)),
            reverse=True,
        )[:copies]
        worst_cols = [
            {"role": "M", "disk": d.disk_uuid, "chunk": max(0, d.total_chunks - 1), "crc": 0xFFFFFFFF}
            for d in worst_disks
        ]
        worst_entry = {"mode": f"Mirror{copies}", "k": 1, "cols": worst_cols}
        for blk_idx in touched | reserved_after:
            sim_state["stripes"][str(blk_idx)] = worst_entry
        payload = json.dumps(sim_state, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return len(payload) <= SB_SLOT_SIZE - 24

    def _request_error(self, cmd: int, flags: int, offset: int, length: int) -> int:
        allowed = NBD_CMD_FLAG_NO_HOLE if cmd == NBD_CMD_WRITE_ZEROES else 0
        if flags & ~allowed:
            return NBD_EINVAL
        if cmd == NBD_CMD_FLUSH:
            return NBD_EINVAL if offset or length else NBD_OK
        if cmd not in (NBD_CMD_READ, NBD_CMD_WRITE, NBD_CMD_TRIM, NBD_CMD_WRITE_ZEROES):
            return NBD_EINVAL
        if cmd != NBD_CMD_TRIM and length > MAX_IO_CHUNK:
            return NBD_EINVAL
        if offset + length > self.pool.virtual_size:
            return NBD_ENOSPC if cmd in (NBD_CMD_WRITE, NBD_CMD_WRITE_ZEROES) else NBD_EINVAL
        if self.read_only and cmd != NBD_CMD_READ:
            return NBD_EPERM
        return NBD_OK
