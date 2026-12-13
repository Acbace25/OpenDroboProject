"""Clean-room Copy-on-Write mixed-size storage pool (`OpenBeyondRAID v1` / `OBR1`).

Implements:
  - Bay-order-independent per-disk `OBR1DISK` headers (4 KiB) with `CRC32C`
  - Alternating A/B Copy-on-Write superblocks (`0x1000` & `0x11000`, 64 KiB each)
  - Mixed-drive-size free-space-weighted allocation
  - Per-block `CRC32C` bit-rot detection & automatic self-healing
  - SDR (`Mirror2` / `XOR`) and DDR (`Mirror3` / `GF(2^8)` Reed-Solomon `P+Q`)
  - Standard OS `TRIM`/`DISCARD` reclamation & online `add_disk()` expansion
  - Stage 4C/4D: Byte-addressable virtual block device (`read_bytes`/`write_bytes`/`trim_bytes`),
    crash-safe atomic live `relayout_redundancy()` (`SDR <-> DDR`), `rebuild_degraded()`,
    `rebalance()`, and full-pool `scrub(repair=True)`!
"""

from __future__ import annotations

import copy
import errno
import json
import os
import struct
import threading
import uuid
import weakref
from contextlib import ExitStack
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from .parity import crc32c, rs_encode_pq, rs_recover_pq

DISK_MAGIC = b"OBR1DISK"
SB_MAGIC = b"OBR1SB00"
SB_MAGIC_V1 = b"OBR1SB01"
FORMAT_VERSION = 1

DISK_HEADER_SIZE = 4096
SB_SLOT_SIZE = 65536
SB_SLOT_A_OFFSET = 0x1000
SB_SLOT_B_OFFSET = SB_SLOT_A_OFFSET + SB_SLOT_SIZE
DATA_ARENA_OFFSET = SB_SLOT_B_OFFSET + SB_SLOT_SIZE  # 0x21000


class SimulatedPowerCutError(OSError):
    """Raised by optional write fault-injection hooks to simulate sudden AC power loss."""


class PoolFencedError(OSError, RuntimeError):
    """Raised when writing to a closed or fenced pool (caught by both OSError and RuntimeError handlers)."""


def _pack_disk_header(
    pool_uuid: bytes,
    disk_uuid: bytes,
    block_size: int,
    total_chunks: int,
    redundancy: int,
) -> bytes:
    body = struct.pack(
        "<8sI16s16sIII",
        DISK_MAGIC,
        FORMAT_VERSION,
        pool_uuid,
        disk_uuid,
        block_size,
        total_chunks,
        redundancy,
    )
    crc = crc32c(body)
    hdr = body + struct.pack("<I", crc)
    return hdr.ljust(DISK_HEADER_SIZE, b"\x00")


def _parse_disk_header(raw: bytes) -> dict[str, Any]:
    if len(raw) < 60:
        raise ValueError("Truncated OBR1 disk header")
    magic, ver, pool_u, disk_u, blk_sz, total_chunks, red, stored_crc = struct.unpack_from(
        "<8sI16s16sIIII", raw, 0
    )
    if magic != DISK_MAGIC or ver != FORMAT_VERSION:
        raise ValueError(f"Not an OBR1 v1 disk (magic={magic!r}, ver={ver})")
    calc = crc32c(raw[:56])
    if calc != stored_crc:
        raise ValueError(f"OBR1 disk header CRC32C mismatch (0x{calc:08X} != 0x{stored_crc:08X})")
    return {
        "pool_uuid": uuid.UUID(bytes=pool_u).hex,
        "disk_uuid": uuid.UUID(bytes=disk_u).hex,
        "block_size": blk_sz,
        "total_chunks": total_chunks,
        "redundancy": red,
    }


def _pack_superblock(generation: int, state: dict[str, Any]) -> bytes:
    payload = json.dumps(state, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(payload) > SB_SLOT_SIZE - 24:
        raise ValueError(f"Superblock state exceeds 64 KiB slot ({len(payload)} B)")
    # Put the checksum AFTER the map: even a rewrite with an identical map
    # cannot advance the generation just by replacing the header.
    body = struct.pack("<8sQI", SB_MAGIC_V1, generation, len(payload)) + payload
    return (body + struct.pack("<I", crc32c(body))).ljust(SB_SLOT_SIZE, b"\x00")


def _parse_superblock(raw: bytes, slot_idx: int) -> tuple[int, dict[str, Any]] | None:
    if len(raw) < 24:
        return None
    magic, gen, plen = struct.unpack_from("<8sQI", raw)
    if (gen & 1) != slot_idx or not plen or 24 + plen > min(len(raw), SB_SLOT_SIZE):
        return None
    if magic == SB_MAGIC_V1:
        payload = raw[20 : 20 + plen]
        checksum = crc32c(raw[: 20 + plen])
        crc_offset = 20 + plen
    elif magic == SB_MAGIC:  # Legacy OBR1SB00: payload-only CRC precedes JSON.
        payload = raw[24 : 24 + plen]
        checksum = crc32c(payload)
        crc_offset = 20
    else:
        return None
    if checksum != struct.unpack_from("<I", raw, crc_offset)[0]:
        return None
    try:
        state = json.loads(payload.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(state, dict) or not all(isinstance(state.get(k), dict) for k in ("disks", "stripes")):
        return None
    return gen, state


def _pread_exact(fd: int, length: int, offset: int) -> bytes:
    out = bytearray()
    pos = offset
    while len(out) < length:
        chunk = os.pread(fd, length - len(out), pos)
        if not chunk:
            break
        out.extend(chunk)
        pos += len(chunk)
    return bytes(out)


def _pwrite_all(fd: int, data: bytes, offset: int) -> None:
    view = memoryview(data)
    written = 0
    while written < len(view):
        n = os.pwrite(fd, view[written:], offset + written)
        if n <= 0:
            raise OSError("Short pwrite on OBR1 member disk")
        written += n


def _write_all_fh(fh: Any, offset: int, data: bytes, *, fsync: bool = True) -> None:
    """Write every byte of `data` at `offset` on an unbuffered handle (handles short writes)."""
    fd = fh.fileno()
    if hasattr(os, "pwrite"):
        _pwrite_all(fd, data, offset)
        if fsync:
            os.fsync(fd)
        return
    fh.seek(offset)
    view = memoryview(data)
    written = 0
    while written < len(view):
        n = fh.write(view[written:])
        if n is None or n <= 0:
            raise OSError("Short write on OBR1 member disk")
        written += n
    if fsync:
        os.fsync(fd)


class _MemberDisk:
    def __init__(
        self,
        path: Path,
        disk_uuid: str,
        total_chunks: int,
        block_size: int,
        fh: Any = None,
        io_lock: threading.Lock | None = None,
    ):
        self.path = path
        self.disk_uuid = disk_uuid
        self.total_chunks = total_chunks
        self.block_size = block_size
        self._fh = fh
        self._io_lock = io_lock if io_lock is not None else threading.Lock()

    def _read_at(self, off: int, length: int) -> bytes:
        if self._fh is None:
            with self.path.open("rb") as f:
                f.seek(off)
                return f.read(length)
        if self._fh.closed:
            raise PoolFencedError(f"Pool closed; member handle {self.path} is no longer open")
        fd = self._fh.fileno()
        if hasattr(os, "pread"):
            return _pread_exact(fd, length, off)
        with self._io_lock:
            self._fh.seek(off)
            return self._fh.read(length)

    def _write_at(self, off: int, data: bytes, *, fsync: bool = True) -> None:
        if self._fh is None:
            with self.path.open("r+b", buffering=0) as f:
                _write_all_fh(f, off, data, fsync=fsync)
            return
        if self._fh.closed:
            raise PoolFencedError(f"Pool closed; member handle {self.path} is no longer open")
        if hasattr(os, "pwrite"):
            _write_all_fh(self._fh, off, data, fsync=fsync)
            return
        with self._io_lock:
            _write_all_fh(self._fh, off, data, fsync=fsync)

    def read_chunk(self, chunk_idx: int) -> bytes:
        off = DATA_ARENA_OFFSET + chunk_idx * self.block_size
        data = self._read_at(off, self.block_size)
        if len(data) != self.block_size:
            raise OSError(f"Short chunk read on {self.path} chunk {chunk_idx}")
        return data

    def write_chunk(self, chunk_idx: int, data: bytes, *, fsync: bool = True) -> None:
        if len(data) != self.block_size:
            raise ValueError(f"Chunk must be exactly {self.block_size} B")
        self._write_at(DATA_ARENA_OFFSET + chunk_idx * self.block_size, data, fsync=fsync)

    def write_superblock(self, generation: int, sb_bytes: bytes, *, fsync: bool = True, truncate_len: int | None = None) -> None:
        slot_off = SB_SLOT_A_OFFSET if (generation % 2 == 0) else SB_SLOT_B_OFFSET
        payload = sb_bytes[:truncate_len] if truncate_len is not None else sb_bytes
        self._write_at(slot_off, payload, fsync=fsync)


class OpenBeyondRaidPool:
    """Clean-room Copy-on-Write mixed-drive-size storage pool (`OBR1`)."""

    _writers: weakref.WeakValueDictionary[tuple[int, int], "OpenBeyondRaidPool"] = weakref.WeakValueDictionary()

    def __init__(
        self,
        *,
        fsync: bool = True,
        write_hook: Callable[[str, str, int], int | None] | None = None,
    ):
        self.fsync = fsync
        self._write_hook = write_hook
        self._fenced = False
        self._read_only = False
        self._managed = False
        self._op_lock = threading.RLock()
        self._owner = (os.getpid(), threading.current_thread())
        self._files: dict[tuple[int, int], Any] = {}
        self._io_locks: dict[tuple[int, int], threading.Lock] = {}
        self._resources = ExitStack()
        self._release = weakref.finalize(self, self._resources.close)
        self.disks: dict[str, _MemberDisk] = {}

        def lock_member(path: Path, *, shared: bool = False):
            # Unbuffered I/O prevents failed writes (e.g. ENOSPC) from leaving stale
            # bytes in a Python user-space buffer that flush on seek()/close().
            f = path.open("rb" if shared else "r+b", buffering=0)
            try:
                if os.name == "nt":
                    if not shared:
                        import msvcrt

                        # Windows byte-range locks are mandatory. Lock beyond the
                        # arena so normal chunk and metadata I/O stays possible.
                        f.seek(1 << 60)
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                        f.seek(0)
                else:
                    import fcntl

                    mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
                    fcntl.flock(f.fileno(), mode | fcntl.LOCK_NB)
            except BaseException as exc:
                f.close()
                if isinstance(exc, OSError) and exc.errno in (
                    errno.EAGAIN,
                    errno.EWOULDBLOCK,
                    errno.EACCES,
                    errno.EDEADLK,
                ):
                    raise BlockingIOError(f"OBR1 member already locked: {path}") from exc
                raise
            return f

        self._lock_member = lock_member
        owner = weakref.ref(self)

        def require_writable() -> None:
            pool = owner()
            if pool is None or not pool._release.alive or pool._owner[0] != os.getpid():
                raise PoolFencedError("Pool closed or inherited by another process; reopen it")
            if pool._fenced:
                raise PoolFencedError("Pool fenced; close and reopen before writing")

        def guarded(method):
            @wraps(method)
            def checked(*args, **kwargs):
                pool = owner()
                if pool is None:
                    raise PoolFencedError("Pool closed; reopen it")
                with pool._op_lock:
                    if method.__name__ != "scrub" or kwargs.get("repair", True):
                        require_writable()
                    return method(pool, *args, **kwargs)
            return checked

        self._require_writable = require_writable
        for name in ("write_stripe", "write_bytes", "trim_stripe", "trim_bytes", "rebalance",
                     "rebuild_degraded", "scrub", "_write_chunk_checked"):
            setattr(self, name, guarded(getattr(type(self), name)))

    def close(self) -> None:
        """Release all member locks, including those acquired by online expansion."""
        with self._op_lock:
            self._fenced = True
            self._release()
            self._files.clear()

    def __enter__(self) -> "OpenBeyondRaidPool":
        if self._read_only:
            if not self._release.alive:
                raise PoolFencedError("Pool closed; reopen it")
            return self
        try:
            self._require_writable()
        except BaseException:
            self.close()
            raise
        self._managed = True
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    @classmethod
    def create(
        cls,
        disk_paths: list[Path | str],
        *,
        redundancy: int = 1,
        block_size: int = 4096,
        virtual_size: int | None = None,
        fsync: bool = True,
    ) -> "OpenBeyondRaidPool":
        if redundancy not in (1, 2):
            raise ValueError("redundancy must be 1 (SDR) or 2 (DDR)")
        if len(disk_paths) < redundancy + 1:
            raise ValueError(f"Need at least {redundancy + 1} disks for redundancy={redundancy}")

        pool = cls(fsync=fsync)
        pool.pool_uuid = uuid.uuid4().hex
        pool.block_size = block_size
        pool.redundancy = redundancy
        disk_meta: dict[str, int] = {}
        try:
            # Acquire and validate the entire set before formatting ANY member.
            for p_in in disk_paths:
                p = Path(p_in).resolve()
                st = p.stat()
                if (st.st_dev, st.st_ino) in pool._files:
                    raise ValueError(f"Duplicate member file: {p}")
                f = pool._resources.enter_context(pool._lock_member(p))
                fst = os.fstat(f.fileno())
                key = (fst.st_dev, fst.st_ino)
                if key in pool._files:
                    raise ValueError(f"Duplicate member file: {p}")
                pool._files[key] = f
                io_lock = threading.Lock()
                pool._io_locks[key] = io_lock
                total = (fst.st_size - DATA_ARENA_OFFSET) // block_size
                if total < 4:
                    raise ValueError(f"Disk file too small for OBR1: {p}")
                du = uuid.uuid4().hex
                disk_meta[du] = total
                pool.disks[du] = _MemberDisk(p, du, total, block_size, fh=f, io_lock=io_lock)

            for f, (du, total) in zip(pool._files.values(), disk_meta.items()):
                hdr = _pack_disk_header(bytes.fromhex(pool.pool_uuid), bytes.fromhex(du), block_size, total, redundancy)
                _write_all_fh(f, 0, hdr + bytes(SB_SLOT_SIZE * 2), fsync=fsync)

            usable = cls._calc_usable_chunks(list(disk_meta.values()), redundancy) * block_size
            pool.state = {
                "disks": disk_meta,
                "stripes": {},
                "redundancy": redundancy,
                "virtual_size": virtual_size if virtual_size is not None else max(usable, block_size * 16),
            }
            pool._commit_superblock(0)
            for key in pool._files:
                cls._writers[key] = pool
            return pool
        except BaseException:
            pool.close()
            raise

    @staticmethod
    def _calc_usable_chunks(chunk_counts: list[int], redundancy: int) -> int:
        """Drobo-style mixed-drive usable capacity: sum of all drives minus `redundancy` largest drives."""
        if len(chunk_counts) <= redundancy:
            return 0
        ordered = sorted(chunk_counts)
        return sum(ordered[: len(ordered) - redundancy])

    @classmethod
    def open(
        cls,
        disk_paths: list[Path | str],
        *,
        fsync: bool = True,
        read_only: bool = False,
        write_hook: Callable[[str, str, int], int | None] | None = None,
    ) -> "OpenBeyondRaidPool":
        """Open pool in ANY bay order (even with 1-2 missing disks) using highest valid A/B CoW generation."""
        pool = cls(fsync=fsync, write_hook=write_hook)
        best_gen = -1
        best_state = None
        best_redundancy = 1
        conflict = False
        previous = None
        previous_locked = False
        had_valid_sb: dict[str, bool] = {}
        disk_keys: dict[str, tuple[int, int]] = {}
        try:
            for p_in in disk_paths:
                p = Path(p_in).resolve()
                if read_only:
                    f = pool._lock_member(p, shared=True)
                    fst = os.fstat(f.fileno())
                    key = (fst.st_dev, fst.st_ino)
                    if key in pool._files:
                        f.close()
                        raise ValueError(f"Duplicate member file: {p}")
                else:
                    st = p.stat()
                    probe_key = (st.st_dev, st.st_ino)
                    owner = cls._writers.get(probe_key)
                    if owner is not None and owner._release.alive and owner._owner == pool._owner:
                        if owner._managed or (previous is not None and previous is not owner):
                            raise BlockingIOError(f"OBR1 member already locked: {p}")
                        if previous is None:
                            # Refuse handoff if ANY worker thread is currently executing a mutation on `owner`.
                            if not owner._op_lock.acquire(blocking=False):
                                raise BlockingIOError(f"OBR1 member busy in active operation: {p}")
                            previous = owner
                            previous_locked = True
                        orig_fh = owner._files.get(probe_key)
                        if orig_fh is None or orig_fh.closed:
                            raise BlockingIOError(f"OBR1 member already closed: {p}")
                        # Duplicate the locked descriptor unbuffered; share per-fd lock on platforms without pread/pwrite.
                        f = os.fdopen(os.dup(orig_fh.fileno()), "r+b", buffering=0)
                        shared_io_lock = owner._io_locks.get(probe_key)
                    else:
                        f = pool._lock_member(p)
                        shared_io_lock = None
                    fst = os.fstat(f.fileno())
                    key = (fst.st_dev, fst.st_ino)
                    if key in pool._files:
                        f.close()
                        raise ValueError(f"Duplicate member file: {p}")
                if read_only:
                    shared_io_lock = None
                io_lock = shared_io_lock if shared_io_lock is not None else threading.Lock()
                pool._resources.enter_context(f)
                pool._files[key] = f
                pool._io_locks[key] = io_lock
                if hasattr(os, "pread"):
                    raw_hdr = _pread_exact(f.fileno(), DISK_HEADER_SIZE, 0)
                else:
                    with io_lock:
                        f.seek(0)
                        raw_hdr = f.read(DISK_HEADER_SIZE)
                info = _parse_disk_header(raw_hdr)
                if not pool.disks:
                    pool.pool_uuid = info["pool_uuid"]
                    pool.block_size = info["block_size"]
                    best_redundancy = info["redundancy"]
                elif info["pool_uuid"] != pool.pool_uuid or info["block_size"] != pool.block_size:
                    raise ValueError(f"Disk {p} belongs to a different OBR1 pool or geometry")
                du = info["disk_uuid"]
                if du in pool.disks:
                    raise ValueError(f"Duplicate disk UUID: {du}")
                pool.disks[du] = _MemberDisk(p, du, info["total_chunks"], pool.block_size, fh=f, io_lock=io_lock)
                disk_keys[du] = key
                disk_has_sb = False
                for idx, off in enumerate((SB_SLOT_A_OFFSET, SB_SLOT_B_OFFSET)):
                    if hasattr(os, "pread"):
                        sb_raw = _pread_exact(f.fileno(), SB_SLOT_SIZE, off)
                    else:
                        with io_lock:
                            f.seek(off)
                            sb_raw = f.read(SB_SLOT_SIZE)
                    candidate = _parse_superblock(sb_raw, idx)
                    if candidate is None:
                        continue
                    disk_has_sb = True
                    gen, state = candidate
                    if gen > best_gen:
                        best_gen, best_state = gen, state
                        best_redundancy = info["redundancy"]
                        conflict = False
                    elif gen == best_gen and json.dumps(state, sort_keys=True) != json.dumps(best_state, sort_keys=True):
                        conflict = True
                had_valid_sb[du] = disk_has_sb

            if best_state is None:
                raise ValueError("No valid OBR1 superblock found on provided disks")
            if conflict:
                raise ValueError(f"OBR1 split-brain: conflicting metadata at generation {best_gen}")

            # Handle uncommitted add_disk() candidates (matching pool_uuid, zero valid superblocks)
            # cleanly so recovery with all available disks succeeds after a pre-publication crash.
            uncommitted = [du for du in list(pool.disks) if du not in best_state["disks"]]
            for du in uncommitted:
                if had_valid_sb.get(du):
                    raise ValueError("Provided disk is not a member of the committed pool")
                pool.disks.pop(du, None)
                ukey = disk_keys.pop(du, None)
                if ukey is not None:
                    ufh = pool._files.pop(ukey, None)
                    if ufh is not None:
                        ufh.close()

            pool.generation = best_gen
            pool.state = best_state
            pool.redundancy = int(best_state.setdefault("redundancy", best_redundancy))

            if read_only:
                pool._read_only = True
                pool._fenced = True
                return pool

            if previous is not None:
                # Legacy bare handles are reopened in the same thread for
                # degraded inspection, external image damage and crash replay.
                # Never allow a second live writer, even during recovery.
                if write_hook is None and (previous._write_hook is not None or len(pool.disks) <= pool.redundancy):
                    pool._fenced = True
                    return pool
                if (write_hook is None and not previous._fenced and best_gen == previous.generation
                        and pool.disks.keys() == previous.disks.keys()):
                    # A damaged image may be inspected but not opened for a
                    # second writer. Never infer ownership from timestamps.
                    if pool.scrub(repair=False)["bitrot_detected"]:
                        pool._fenced = True
                        return pool
                    raise BlockingIOError("OBR1 pool already locked for writing")
                previous.close()
            for key in pool._files:
                cls._writers[key] = pool
            return pool
        except BaseException:
            pool.close()
            raise
        finally:
            if previous_locked and previous is not None:
                previous._op_lock.release()

    @property
    def virtual_size(self) -> int:
        if "virtual_size" in self.state:
            return int(self.state["virtual_size"])
        return max(
            self._calc_usable_chunks(list(self.state["disks"].values()), self.redundancy) * self.block_size,
            self.block_size * 16,
        )

    def usable_capacity_bytes(self) -> int:
        present_counts = [d.total_chunks for d in self.disks.values()]
        return self._calc_usable_chunks(present_counts, self.redundancy) * self.block_size

    def _used_chunks_per_disk(self) -> dict[str, set[int]]:
        used: dict[str, set[int]] = {du: set() for du in self.state["disks"]}
        for st in self.state["stripes"].values():
            for col in st["cols"]:
                used.setdefault(col["disk"], set()).add(col["chunk"])
        return used

    def _allocate_disks(
        self,
        count: int,
        *,
        extra_used: dict[str, set[int]] | None = None,
    ) -> list[tuple[str, int]]:
        """Mixed-size free-space-weighted CoW allocator (never reuses currently committed chunks!)."""
        used = self._used_chunks_per_disk()
        if extra_used:
            for du, s in extra_used.items():
                used.setdefault(du, set()).update(s)
        candidates: list[tuple[int, str, int]] = []
        for du, disk in self.disks.items():
            u = used.get(du, set())
            free_cnt = disk.total_chunks - len(u)
            if free_cnt <= 0:
                continue
            next_chunk = next(c for c in range(disk.total_chunks) if c not in u)
            candidates.append((free_cnt, du, next_chunk))
        candidates.sort(key=lambda item: (-item[0], item[1]))
        if len(candidates) < count:
            raise OSError(f"Not enough free disks/chunks to allocate {count} columns (have {len(candidates)})")
        return [(du, ch) for _, du, ch in candidates[:count]]

    def _write_chunk_checked(self, du: str, chunk: int, data: bytes) -> None:
        if self._write_hook is not None:
            self._write_hook("chunk", du, chunk)
        self.disks[du].write_chunk(chunk, data, fsync=self.fsync)

    def _commit_superblock(
        self, new_gen: int, new_state: dict[str, Any] | None = None, *, joining: _MemberDisk | None = None
    ) -> None:
        """Atomically write alternating A/B superblock; never mutates `self.state` until commit completes."""
        with self._op_lock:
            self._require_writable()
            target_state = self.state if new_state is None else new_state
            sb_bytes = _pack_superblock(new_gen, target_state)
            attempted = False
            try:
                members = sorted(self.disks.items())
                if joining is not None:
                    # Never publish an expansion solely on an unjoined member.
                    members.append((joining.disk_uuid, joining))
                for du, disk in members:
                    trunc = self._write_hook("superblock", du, new_gen) if self._write_hook else None
                    # Even the first write can fail after reaching durable storage.
                    attempted = True
                    disk.write_superblock(new_gen, sb_bytes, fsync=self.fsync, truncate_len=trunc)
                    if trunc is not None:
                        raise SimulatedPowerCutError(f"Simulated torn superblock write ({trunc} B) on {du[:8]} gen {new_gen}")
                self.state = target_state
                self.redundancy = int(target_state.get("redundancy", self.redundancy))
                self.generation = new_gen
            except BaseException:
                if attempted:
                    self._fenced = True
                raise

    def add_disk(self, disk_path: Path | str) -> str:
        """Format a new member and join it only after the expansion commits."""
        with self._op_lock:
            self._require_writable()
            p = Path(disk_path).resolve()
            st = p.stat()
            if (st.st_dev, st.st_ino) in self._files:
                raise ValueError(f"Already a member disk: {p}")
            f = self._lock_member(p)
            try:
                fst = os.fstat(f.fileno())
                key = (fst.st_dev, fst.st_ino)
                if key in self._files:
                    raise ValueError(f"Already a member disk: {p}")
                total = (fst.st_size - DATA_ARENA_OFFSET) // self.block_size
                if total < 4:
                    raise ValueError("New disk too small")
                # A missing member of a degraded pool must not be reformatted either.
                try:
                    info = _parse_disk_header(f.read(DISK_HEADER_SIZE))
                except ValueError:
                    info = None
                if info and info["disk_uuid"] in self.state["disks"]:
                    raise ValueError(f"Already a member disk: {p}")
                du = uuid.uuid4()
                hdr = _pack_disk_header(bytes.fromhex(self.pool_uuid), du.bytes, self.block_size, total, self.redundancy)
                _write_all_fh(f, 0, hdr + bytes(SB_SLOT_SIZE * 2), fsync=self.fsync)
                new_state = copy.deepcopy(self.state)
                new_state["disks"][du.hex] = total
                io_lock = threading.Lock()
                joining = _MemberDisk(p, du.hex, total, self.block_size, fh=f, io_lock=io_lock)
                self._commit_superblock(self.generation + 1, new_state, joining=joining)
            except BaseException:
                f.close()
                raise
            self._resources.enter_context(f)
            self._files[key] = f
            self._io_locks[key] = io_lock
            self._writers[key] = self
            self.disks[du.hex] = joining
            return du.hex

    def _stage_stripe_chunks(
        self,
        data_blocks: list[bytes],
        *,
        redundancy: int | None = None,
    ) -> dict[str, Any]:
        """Write & fsync brand-new CoW data+parity chunks WITHOUT touching the committed superblock."""
        red = self.redundancy if redundancy is None else redundancy
        k = len(data_blocks)
        if k == 0 or any(len(b) != self.block_size for b in data_blocks):
            raise ValueError(f"Each block must be exactly {self.block_size} B")

        if k == 1:
            copies = red + 1
            alloc = self._allocate_disks(copies)
            c = crc32c(data_blocks[0])
            cols = []
            for du, ch in alloc:
                self._write_chunk_checked(du, ch, data_blocks[0])
                cols.append({"role": "M", "disk": du, "chunk": ch, "crc": c})
            mode = f"Mirror{copies}"
        elif red == 1:
            alloc = self._allocate_disks(k + 1)
            p_blk, _ = rs_encode_pq(data_blocks)
            cols = []
            for idx, blk in enumerate(data_blocks):
                du, ch = alloc[idx]
                self._write_chunk_checked(du, ch, blk)
                cols.append({"role": f"D{idx}", "disk": du, "chunk": ch, "crc": crc32c(blk)})
            du_p, ch_p = alloc[k]
            self._write_chunk_checked(du_p, ch_p, p_blk)
            cols.append({"role": "P", "disk": du_p, "chunk": ch_p, "crc": crc32c(p_blk)})
            mode = f"XOR{k + 1}"
        else:
            alloc = self._allocate_disks(k + 2)
            p_blk, q_blk = rs_encode_pq(data_blocks)
            cols = []
            for idx, blk in enumerate(data_blocks):
                du, ch = alloc[idx]
                self._write_chunk_checked(du, ch, blk)
                cols.append({"role": f"D{idx}", "disk": du, "chunk": ch, "crc": crc32c(blk)})
            du_p, ch_p = alloc[k]
            self._write_chunk_checked(du_p, ch_p, p_blk)
            cols.append({"role": "P", "disk": du_p, "chunk": ch_p, "crc": crc32c(p_blk)})
            du_q, ch_q = alloc[k + 1]
            self._write_chunk_checked(du_q, ch_q, q_blk)
            cols.append({"role": "Q", "disk": du_q, "chunk": ch_q, "crc": crc32c(q_blk)})
            mode = f"RS_PQ_{k + 2}"

        return {"mode": mode, "k": k, "cols": cols}

    def write_stripe(self, stripe_id: int, data_blocks: list[bytes]) -> dict[str, Any]:
        """Copy-on-Write write of a logical stripe (1..K data blocks) with CRC32C + Mirror/XOR/RS P+Q."""
        entry = self._stage_stripe_chunks(data_blocks)
        new_state = copy.deepcopy(self.state)
        new_state["stripes"][str(stripe_id)] = entry
        self._commit_superblock(self.generation + 1, new_state)
        return entry

    def read_stripe(self, stripe_id: int) -> tuple[list[bytes], list[str]]:
        """Read logical stripe with end-to-end CRC32C bit-rot detection & parity self-healing."""
        key = str(stripe_id)
        if key not in self.state["stripes"]:
            raise KeyError(f"Stripe {stripe_id} is unallocated / trimmed")
        entry = self.state["stripes"][key]
        k = entry["k"]
        cols = entry["cols"]
        notes: list[str] = []

        data_in: list[bytes | None] = [None] * k
        p_in: bytes | None = None
        q_in: bytes | None = None
        for col in cols:
            disk = self.disks.get(col["disk"])
            role = col["role"]
            if disk is None:
                notes.append(f"missing {role} ({col['disk'][:8]})")
                continue
            try:
                raw = disk.read_chunk(col["chunk"])
            except (OSError, EOFError, ValueError) as exc:
                notes.append(f"read error on {role} ({col['disk'][:8]}) chunk {col['chunk']}: {exc}")
                continue
            if crc32c(raw) != col["crc"]:
                notes.append(f"BIT-ROT detected on {role} ({col['disk'][:8]}) chunk {col['chunk']}")
                continue
            if role == "M":
                return [raw], notes
            if role == "P":
                p_in = raw
            elif role == "Q":
                q_in = raw
            else:
                data_in[int(role[1:])] = raw

        if entry["mode"].startswith("Mirror"):
            raise OSError(f"Stripe {stripe_id}: no intact mirror copy survived")

        if entry["mode"].startswith("XOR"):
            missing = [i for i, b in enumerate(data_in) if b is None]
            if not missing:
                return [b for b in data_in if b is not None], notes
            if len(missing) > 1 or p_in is None:
                raise OSError(f"Stripe {stripe_id}: too many missing/corrupt XOR columns")
            idx = missing[0]
            rec = bytearray(p_in)
            for i, b in enumerate(data_in):
                if i != idx and b is not None:
                    for j in range(self.block_size):
                        rec[j] ^= b[j]
            if crc32c(rec) != cols[idx]["crc"]:
                raise OSError(f"Stripe {stripe_id}: reconstructed XOR block failed CRC32C!")
            data_in[idx] = bytes(rec)
            return [b for b in data_in if b is not None], notes

        # GF(2^8) RS P+Q recovery (survives any 1 or 2 missing/bit-rot columns!)
        try:
            recovered, _, _ = rs_recover_pq(data_in, p_in, q_in)
        except ValueError as exc:
            raise OSError(f"Stripe {stripe_id}: RS recovery failed: {exc}") from exc
        for idx, blk in enumerate(recovered):
            if crc32c(blk) != cols[idx]["crc"]:
                raise OSError(f"Stripe {stripe_id}: reconstructed RS block D{idx} failed CRC32C!")
        return recovered, notes

    def trim_stripe(self, stripe_id: int) -> bool:
        """Standard OS TRIM/DISCARD: release physical chunks cleanly in the next CoW generation."""
        key = str(stripe_id)
        if key not in self.state["stripes"]:
            return False
        new_state = copy.deepcopy(self.state)
        del new_state["stripes"][key]
        self._commit_superblock(self.generation + 1, new_state)
        return True

    # ------------------------------------------------------------------
    # Stage 4C/4D: Byte-Addressable Virtual Block Device (for R/W NBD!)
    # ------------------------------------------------------------------

    def _stripe_width_for_lba(self) -> int:
        """Choose optimal data width K for single-block / NBD block writes (1 = Mirror, or max K)."""
        # Each logical block (`block_size`) maps 1:1 to stripe_id = lba_block_index (k=1 Mirror2/Mirror3)
        # OR multi-block stripes when callers use write_stripe() directly. Using k=1 per logical block
        # gives zero write-amplification for random 4 KiB OS filesystem writes & instant TRIM!
        return 1

    def _check_no_multiblock_overlap(self, offset: int, end: int) -> None:
        bs = self.block_size
        # A request starting inside a wide stripe must not see its tail as a hole.
        for key, entry in self.state["stripes"].items():
            k = entry["k"]
            if k != 1 and int(key) * bs < end and offset < (int(key) + k) * bs:
                raise ValueError(f"Byte I/O cannot address multi-block stripe {key} (k={k})")

    def read_bytes(self, offset: int, length: int) -> bytes:
        """Read arbitrary byte range `[offset, offset+length)` from the virtual block device."""
        if offset < 0 or length < 0:
            raise ValueError("offset and length must be non-negative")
        if length == 0:
            return b""
        if offset + length > self.virtual_size:
            raise OSError(f"Read beyond virtual_size ({offset + length} > {self.virtual_size})")

        out = bytearray()
        bs = self.block_size
        pos = offset
        end = offset + length
        self._check_no_multiblock_overlap(offset, end)
        zero_blk = b"\x00" * bs
        while pos < end:
            blk_idx = pos // bs
            in_blk = pos % bs
            take = min(bs - in_blk, end - pos)
            if str(blk_idx) in self.state["stripes"]:
                blks, _notes = self.read_stripe(blk_idx)
                blk_data = blks[0]
            else:
                blk_data = zero_blk
            out.extend(blk_data[in_blk : in_blk + take])
            pos += take
        return bytes(out)

    def write_bytes(self, offset: int, data: bytes) -> None:
        """Atomically Copy-on-Write an arbitrary byte range `[offset, offset+len(data))`."""
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if not data:
            return
        if offset + len(data) > self.virtual_size:
            raise OSError(f"Write beyond virtual_size ({offset + len(data)} > {self.virtual_size})")

        bs = self.block_size
        pos = offset
        end = offset + len(data)
        self._check_no_multiblock_overlap(offset, end)
        data_pos = 0
        staged: dict[str, dict[str, Any]] = {}
        extra_used: dict[str, set[int]] = {}

        # Stage EVERY touched block onto brand-new CoW chunks first, then commit ONE atomic superblock!
        while pos < end:
            blk_idx = pos // bs
            in_blk = pos % bs
            take = min(bs - in_blk, end - pos)
            piece = data[data_pos : data_pos + take]

            if in_blk == 0 and take == bs:
                full_blk = piece
            else:
                if str(blk_idx) in self.state["stripes"]:
                    blocks, _ = self.read_stripe(blk_idx)
                    cur = bytearray(blocks[0])
                else:
                    cur = bytearray(bs)
                cur[in_blk : in_blk + take] = piece
                full_blk = bytes(cur)

            # Allocate fresh chunks disjoint from both committed AND already-staged chunks in this batch
            copies = self.redundancy + 1
            alloc = self._allocate_disks(copies, extra_used=extra_used)
            c = crc32c(full_blk)
            cols = []
            for du, ch in alloc:
                self._write_chunk_checked(du, ch, full_blk)
                extra_used.setdefault(du, set()).add(ch)
                cols.append({"role": "M", "disk": du, "chunk": ch, "crc": c})
            staged[str(blk_idx)] = {"mode": f"Mirror{copies}", "k": 1, "cols": cols}

            pos += take
            data_pos += take

        new_state = copy.deepcopy(self.state)
        new_state["stripes"].update(staged)
        self._commit_superblock(self.generation + 1, new_state)

    def trim_bytes(self, offset: int, length: int) -> int:
        """TRIM/DISCARD full blocks inside `[offset, offset+length)`; leave partial edges intact."""
        if offset < 0 or length <= 0:
            return 0
        if offset + length > self.virtual_size:
            raise OSError(f"TRIM beyond virtual_size ({offset + length} > {self.virtual_size})")

        bs = self.block_size
        end = offset + length
        self._check_no_multiblock_overlap(offset, end)
        start_blk = (offset + bs - 1) // bs
        end_blk = end // bs
        trimmed = 0
        new_state = copy.deepcopy(self.state)
        for blk_idx in range(start_blk, end_blk):
            k = str(blk_idx)
            if k in new_state["stripes"]:
                del new_state["stripes"][k]
                trimmed += 1
        if trimmed:
            self._commit_superblock(self.generation + 1, new_state)
        return trimmed

    def flush(self) -> None:
        """An explicit durability barrier applies even with per-write fsync disabled."""
        first_error = None
        for disk in self.disks.values():
            try:
                with disk.path.open("r+b") as f:
                    os.fsync(f.fileno())
            except OSError as exc:
                # A failed member must not prevent syncing the surviving copies.
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

    # ------------------------------------------------------------------
    # Stage 4C/4D: Crash-Safe Live Relayout, Rebuild, Rebalance & Scrub
    # ------------------------------------------------------------------

    def relayout_redundancy(self, target_redundancy: int) -> dict[str, int]:
        """Crash-safe atomic live relayout between SDR (`1`) and DDR (`2`).

        All replacement stripes are staged via Copy-on-Write onto fresh chunks first
        and published together with `target_redundancy` in one single atomic A/B
        superblock commit, so a power cut at ANY step leaves either 100% of the old
        layout or 100% of the new layout intact with zero mixed-mode window.
        """
        with self._op_lock:
            self._require_writable()
            if target_redundancy not in (1, 2):
                raise ValueError("target_redundancy must be 1 (SDR) or 2 (DDR)")
            if len(self.disks) < target_redundancy + 1:
                raise OSError(f"Need at least {target_redundancy + 1} healthy disks for redundancy={target_redundancy}")

            # Give the allocator a private view containing BOTH the committed
            # stripes and every staged allocation. ENOSPC leaves the old map live.
            staging = copy.copy(self)
            stripes = self.state["stripes"]
            staging.state = {**self.state, "stripes": dict(stripes)}
            migrated = {}
            for key in sorted(stripes, key=int):
                entry = stripes[key]
                if len(entry["cols"]) - entry["k"] == target_redundancy:
                    continue
                blocks, _ = self.read_stripe(int(key))
                staged = staging._stage_stripe_chunks(blocks, redundancy=target_redundancy)
                staging.state["stripes"][f"staged:{key}"] = staged
                migrated[key] = staged

            if migrated or self.redundancy != target_redundancy:
                new_state = {**self.state, "stripes": {**stripes, **migrated}, "redundancy": target_redundancy}
                self._commit_superblock(self.generation + 1, new_state)
            return {"migrated": len(migrated), "skipped": len(stripes) - len(migrated), "redundancy": self.redundancy}

    def rebuild_degraded(self) -> dict[str, int]:
        """Rebuild all stripes that have missing or bit-rotted columns onto healthy surviving disks (CoW!)."""
        rebuilt = 0
        healthy = 0
        for key in sorted(self.state["stripes"].keys(), key=int):
            entry = self.state["stripes"][key]
            needs_rebuild = False
            for col in entry["cols"]:
                disk = self.disks.get(col["disk"])
                if disk is None:
                    needs_rebuild = True
                    break
                try:
                    raw = disk.read_chunk(col["chunk"])
                except (OSError, EOFError, ValueError):
                    needs_rebuild = True
                    break
                if crc32c(raw) != col["crc"]:
                    needs_rebuild = True
                    break
            if not needs_rebuild:
                healthy += 1
                continue
            data_blocks, _notes = self.read_stripe(int(key))
            new_entry = self._stage_stripe_chunks(data_blocks, redundancy=self.redundancy)
            new_state = copy.deepcopy(self.state)
            new_state["stripes"][key] = new_entry
            self._commit_superblock(self.generation + 1, new_state)
            rebuilt += 1
        return {"rebuilt": rebuilt, "healthy": healthy}

    def rebalance(self) -> dict[str, int]:
        """Crash-safe CoW rebalance across all present disks (e.g., after `add_disk()`)."""
        moved = 0
        for key in sorted(self.state["stripes"].keys(), key=int):
            data_blocks, _notes = self.read_stripe(int(key))
            new_entry = self._stage_stripe_chunks(data_blocks, redundancy=self.redundancy)
            new_state = copy.deepcopy(self.state)
            new_state["stripes"][key] = new_entry
            self._commit_superblock(self.generation + 1, new_state)
            moved += 1
        return {"moved": moved}

    def scrub(self, *, repair: bool = True) -> dict[str, int]:
        """Verify CRC32C of every chunk across every stripe, optionally self-healing any bit-rot."""
        stripes_checked = 0
        chunks_checked = 0
        bitrot_detected = 0
        read_errors = 0
        healed = 0
        missing_cols = 0

        for key in sorted(self.state["stripes"].keys(), key=int):
            stripes_checked += 1
            entry = self.state["stripes"][key]
            corrupt_cols: list[dict[str, Any]] = []
            for col in entry["cols"]:
                chunks_checked += 1
                disk = self.disks.get(col["disk"])
                if disk is None:
                    missing_cols += 1
                    continue
                try:
                    raw = disk.read_chunk(col["chunk"])
                except (OSError, EOFError, ValueError):
                    read_errors += 1
                    corrupt_cols.append(col)
                    continue
                if crc32c(raw) != col["crc"]:
                    bitrot_detected += 1
                    corrupt_cols.append(col)

            if corrupt_cols and repair:
                data_blocks, _notes = self.read_stripe(int(key))
                k = entry["k"]
                p_blk, q_blk = (rs_encode_pq(data_blocks) if k > 1 else (b"", b""))
                for col in corrupt_cols:
                    role = col["role"]
                    if role == "M":
                        good = data_blocks[0]
                    elif role == "P":
                        good = p_blk
                    elif role == "Q":
                        good = q_blk
                    else:
                        good = data_blocks[int(role[1:])]
                    if crc32c(good) != col["crc"]:
                        raise OSError(f"Stripe {key}: reconstructed {role} failed CRC32C!")
                    self._write_chunk_checked(col["disk"], col["chunk"], good)
                    healed += 1

        return {
            "stripes_checked": stripes_checked,
            "chunks_checked": chunks_checked,
            "bitrot_detected": bitrot_detected,
            "read_errors": read_errors,
            "healed": healed,
            "missing_cols": missing_cols,
        }

    def summary(self) -> dict[str, Any]:
        used = self._used_chunks_per_disk()
        # Also report legacy interrupted relayouts and degraded member sets
        # conservatively. This is structural protection, not a media scrub.
        raw_min = min((
            sum(c["disk"] in self.disks for c in entry["cols"]) - entry["k"]
            for entry in self.state["stripes"].values()
        ), default=self.redundancy)
        effective = -1 if raw_min < 0 else raw_min
        names = {
            -1: "FAILED (unrecoverable stripe(s))",
            0: "Degraded (no remaining redundancy)",
            1: "SDR (Single Disk Redundancy)",
            2: "DDR (Dual Disk Redundancy)",
        }
        return {
            "pool_uuid": self.pool_uuid,
            "generation": self.generation,
            "redundancy": effective,
            "configured_redundancy": self.redundancy,
            "redundancy_name": names.get(effective, f"{effective}-Disk Redundancy"),
            "block_size": self.block_size,
            "virtual_size": self.virtual_size,
            "usable_capacity": self.usable_capacity_bytes(),
            "present_disks": len(self.disks),
            "known_disks": len(self.state["disks"]),
            "allocated_stripes": len(self.state["stripes"]),
            "per_disk_used_chunks": {du[:8]: len(used.get(du, set())) for du in sorted(self.disks)},
        }
