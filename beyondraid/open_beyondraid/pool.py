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
import json
import os
import struct
import uuid
from pathlib import Path
from typing import Any, Callable

from .parity import crc32c, rs_encode_pq, rs_recover_pq

DISK_MAGIC = b"OBR1DISK"
SB_MAGIC = b"OBR1SB00"
FORMAT_VERSION = 1

DISK_HEADER_SIZE = 4096
SB_SLOT_SIZE = 65536
SB_SLOT_A_OFFSET = 0x1000
SB_SLOT_B_OFFSET = SB_SLOT_A_OFFSET + SB_SLOT_SIZE
DATA_ARENA_OFFSET = SB_SLOT_B_OFFSET + SB_SLOT_SIZE  # 0x21000


class SimulatedPowerCutError(OSError):
    """Raised by optional write fault-injection hooks to simulate sudden AC power loss."""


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
    hdr = struct.pack("<8sQII", SB_MAGIC, generation, len(payload), crc32c(payload))
    return (hdr + payload).ljust(SB_SLOT_SIZE, b"\x00")


def _parse_superblock(raw: bytes) -> tuple[int, dict[str, Any]] | None:
    if len(raw) < 24:
        return None
    magic, gen, plen, stored_crc = struct.unpack_from("<8sQII", raw, 0)
    if magic != SB_MAGIC or plen == 0 or 24 + plen > len(raw):
        return None
    payload = raw[24 : 24 + plen]
    if crc32c(payload) != stored_crc:
        return None
    return gen, json.loads(payload.decode("utf-8"))


class _MemberDisk:
    def __init__(self, path: Path, disk_uuid: str, total_chunks: int, block_size: int):
        self.path = path
        self.disk_uuid = disk_uuid
        self.total_chunks = total_chunks
        self.block_size = block_size

    def read_chunk(self, chunk_idx: int) -> bytes:
        with self.path.open("rb") as f:
            f.seek(DATA_ARENA_OFFSET + chunk_idx * self.block_size)
            data = f.read(self.block_size)
        if len(data) != self.block_size:
            raise OSError(f"Short chunk read on {self.path} chunk {chunk_idx}")
        return data

    def write_chunk(self, chunk_idx: int, data: bytes, *, fsync: bool = True) -> None:
        if len(data) != self.block_size:
            raise ValueError(f"Chunk must be exactly {self.block_size} B")
        with self.path.open("r+b") as f:
            f.seek(DATA_ARENA_OFFSET + chunk_idx * self.block_size)
            f.write(data)
            f.flush()
            if fsync:
                os.fsync(f.fileno())

    def write_superblock(self, generation: int, sb_bytes: bytes, *, fsync: bool = True, truncate_len: int | None = None) -> None:
        slot_off = SB_SLOT_A_OFFSET if (generation % 2 == 0) else SB_SLOT_B_OFFSET
        payload = sb_bytes[:truncate_len] if truncate_len is not None else sb_bytes
        with self.path.open("r+b") as f:
            f.seek(slot_off)
            f.write(payload)
            f.flush()
            if fsync:
                os.fsync(f.fileno())


class OpenBeyondRaidPool:
    """Clean-room Copy-on-Write mixed-drive-size storage pool (`OBR1`)."""

    def __init__(
        self,
        pool_uuid: str,
        block_size: int,
        redundancy: int,
        disks: dict[str, _MemberDisk],
        generation: int,
        state: dict[str, Any],
        *,
        fsync: bool = True,
        write_hook: Callable[[str, str, int], int | None] | None = None,
    ):
        self.pool_uuid = pool_uuid
        self.block_size = block_size
        self.redundancy = int(state.get("redundancy", redundancy))
        self.disks = disks  # disk_uuid -> _MemberDisk (present surviving disks)
        self.generation = generation
        self.state = state  # {"disks": {uuid: total_chunks}, "stripes": {...}, "redundancy": 1|2, "virtual_size": int}
        self.state.setdefault("redundancy", self.redundancy)
        self.fsync = fsync
        # Optional chaos-testing fault hook: write_hook(kind, disk_uuid, generation_or_chunk)
        # May raise SimulatedPowerCutError (or return int truncate_len for torn superblock writes!)
        self._write_hook = write_hook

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

        pool_u = uuid.uuid4()
        disks: dict[str, _MemberDisk] = {}
        disk_meta: dict[str, int] = {}

        for p_in in disk_paths:
            p = Path(p_in)
            sz = p.stat().st_size
            if sz < DATA_ARENA_OFFSET + block_size * 4:
                raise ValueError(f"Disk file too small for OBR1: {p} ({sz} B)")
            total_chunks = (sz - DATA_ARENA_OFFSET) // block_size
            du = uuid.uuid4()
            hdr = _pack_disk_header(pool_u.bytes, du.bytes, block_size, total_chunks, redundancy)
            with p.open("r+b") as f:
                f.seek(0)
                f.write(hdr)
                f.write(b"\x00" * (SB_SLOT_SIZE * 2))
                f.flush()
                if fsync:
                    os.fsync(f.fileno())
            disks[du.hex] = _MemberDisk(p, du.hex, total_chunks, block_size)
            disk_meta[du.hex] = total_chunks

        usable = cls._calc_usable_chunks(list(disk_meta.values()), redundancy) * block_size
        vsize = virtual_size if virtual_size is not None else max(usable, block_size * 16)
        state: dict[str, Any] = {
            "disks": disk_meta,
            "stripes": {},
            "redundancy": redundancy,
            "virtual_size": vsize,
        }
        pool = cls(pool_u.hex, block_size, redundancy, disks, 0, state, fsync=fsync)
        pool._commit_superblock(0)
        return pool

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
        write_hook: Callable[[str, str, int], int | None] | None = None,
    ) -> "OpenBeyondRaidPool":
        """Open pool in ANY bay order (even with 1-2 missing disks) using highest valid A/B CoW generation."""
        pool_uuid: str | None = None
        block_size = 0
        redundancy = 0
        disks: dict[str, _MemberDisk] = {}
        best_gen = -1
        best_state: dict[str, Any] | None = None

        for p_in in disk_paths:
            p = Path(p_in)
            with p.open("rb") as f:
                hdr_raw = f.read(DISK_HEADER_SIZE)
                info = _parse_disk_header(hdr_raw)
                f.seek(SB_SLOT_A_OFFSET)
                sb_a = _parse_superblock(f.read(SB_SLOT_SIZE))
                f.seek(SB_SLOT_B_OFFSET)
                sb_b = _parse_superblock(f.read(SB_SLOT_SIZE))

            if pool_uuid is None:
                pool_uuid = info["pool_uuid"]
                block_size = info["block_size"]
                redundancy = info["redundancy"]
            elif info["pool_uuid"] != pool_uuid:
                raise ValueError(f"Disk {p} belongs to a different OBR1 pool!")

            disks[info["disk_uuid"]] = _MemberDisk(p, info["disk_uuid"], info["total_chunks"], block_size)
            for cand in (sb_a, sb_b):
                if cand is not None and cand[0] > best_gen:
                    best_gen, best_state = cand

        if pool_uuid is None or best_state is None:
            raise ValueError("No valid OBR1 superblock found on provided disks")

        return cls(
            pool_uuid,
            block_size,
            int(best_state.get("redundancy", redundancy)),
            disks,
            best_gen,
            best_state,
            fsync=fsync,
            write_hook=write_hook,
        )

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

    def _commit_superblock(self, new_gen: int, new_state: dict[str, Any] | None = None) -> None:
        """Atomically write alternating A/B superblock; never mutates `self.state` until commit completes."""
        target_state = self.state if new_state is None else new_state
        sb_bytes = _pack_superblock(new_gen, target_state)
        for du, disk in sorted(self.disks.items()):
            trunc: int | None = None
            if self._write_hook is not None:
                trunc = self._write_hook("superblock", du, new_gen)
            disk.write_superblock(new_gen, sb_bytes, fsync=self.fsync, truncate_len=trunc)
            if trunc is not None:
                raise SimulatedPowerCutError(f"Simulated torn superblock write ({trunc} B) on {du[:8]} gen {new_gen}")
        self.state = target_state
        self.redundancy = int(target_state.get("redundancy", self.redundancy))
        self.generation = new_gen

    def add_disk(self, disk_path: Path | str) -> str:
        """Online mixed-size expansion: format and join a brand-new disk into the live pool."""
        p = Path(disk_path)
        sz = p.stat().st_size
        total_chunks = (sz - DATA_ARENA_OFFSET) // self.block_size
        if total_chunks < 4:
            raise ValueError("New disk too small")
        du = uuid.uuid4()
        hdr = _pack_disk_header(
            uuid.UUID(hex=self.pool_uuid).bytes,
            du.bytes,
            self.block_size,
            total_chunks,
            self.redundancy,
        )
        with p.open("r+b") as f:
            f.seek(0)
            f.write(hdr)
            f.write(b"\x00" * (SB_SLOT_SIZE * 2))
            f.flush()
            if self.fsync:
                os.fsync(f.fileno())
        self.disks[du.hex] = _MemberDisk(p, du.hex, total_chunks, self.block_size)
        new_state = copy.deepcopy(self.state)
        new_state["disks"][du.hex] = total_chunks
        self._commit_superblock(self.generation + 1, new_state)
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

        Each stripe is migrated via Copy-on-Write (new chunks written & fsynced BEFORE
        the A/B superblock flips), so a sudden power cut at ANY step leaves every single
        stripe 100% readable (either in its old mode or its new mode) with zero corruption!
        """
        if target_redundancy not in (1, 2):
            raise ValueError("target_redundancy must be 1 (SDR) or 2 (DDR)")
        if len(self.disks) < target_redundancy + 1:
            raise OSError(f"Need at least {target_redundancy + 1} healthy disks for redundancy={target_redundancy}")

        migrated = 0
        skipped = 0
        for key in sorted(self.state["stripes"].keys(), key=int):
            entry = self.state["stripes"][key]
            k = entry["k"]
            want_mode = (
                f"Mirror{target_redundancy + 1}"
                if k == 1
                else (f"XOR{k + 1}" if target_redundancy == 1 else f"RS_PQ_{k + 2}")
            )
            if entry["mode"] == want_mode:
                skipped += 1
                continue
            if len(self.disks) < k + target_redundancy:
                raise OSError(
                    f"Stripe {key} (k={k}) requires at least {k + target_redundancy} healthy disks for redundancy={target_redundancy}"
                )
            data_blocks, _notes = self.read_stripe(int(key))
            new_entry = self._stage_stripe_chunks(data_blocks, redundancy=target_redundancy)
            new_state = copy.deepcopy(self.state)
            new_state["stripes"][key] = new_entry
            self._commit_superblock(self.generation + 1, new_state)
            migrated += 1

        if self.redundancy != target_redundancy:
            new_state = copy.deepcopy(self.state)
            new_state["redundancy"] = target_redundancy
            self._commit_superblock(self.generation + 1, new_state)

        return {"migrated": migrated, "skipped": skipped, "redundancy": self.redundancy}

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
        return {
            "pool_uuid": self.pool_uuid,
            "generation": self.generation,
            "redundancy": self.redundancy,
            "redundancy_name": "DDR (Dual Disk Redundancy)" if self.redundancy == 2 else "SDR (Single Disk Redundancy)",
            "block_size": self.block_size,
            "virtual_size": self.virtual_size,
            "usable_capacity": self.usable_capacity_bytes(),
            "present_disks": len(self.disks),
            "known_disks": len(self.state["disks"]),
            "allocated_stripes": len(self.state["stripes"]),
            "per_disk_used_chunks": {du[:8]: len(used.get(du, set())) for du in sorted(self.disks)},
        }
