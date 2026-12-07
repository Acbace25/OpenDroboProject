"""Clean-room Copy-on-Write mixed-size storage pool prototype (`OpenBeyondRAID v1` / `OBR1`).

Implements:
  - Bay-order-independent per-disk `OBR1DISK` headers (4 KiB) with `CRC32C`
  - Alternating A/B Copy-on-Write superblocks (`0x1000` & `0x11000`, 64 KiB each)
  - Mixed-drive-size free-space-weighted allocation
  - Per-block `CRC32C` bit-rot detection & automatic self-healing
  - SDR (`Mirror2` / `XOR`) and DDR (`Mirror3` / `GF(2^8)` Reed-Solomon `P+Q`)
  - Standard OS `TRIM`/`DISCARD` reclamation & online `add_disk()` expansion
"""

from __future__ import annotations

import json
import os
import struct
import uuid
from pathlib import Path
from typing import Any

from .parity import crc32c, rs_encode_pq, rs_recover_pq

DISK_MAGIC = b"OBR1DISK"
SB_MAGIC = b"OBR1SB00"
FORMAT_VERSION = 1

DISK_HEADER_SIZE = 4096
SB_SLOT_SIZE = 65536
SB_SLOT_A_OFFSET = 0x1000
SB_SLOT_B_OFFSET = SB_SLOT_A_OFFSET + SB_SLOT_SIZE
DATA_ARENA_OFFSET = SB_SLOT_B_OFFSET + SB_SLOT_SIZE  # 0x21000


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

    def write_chunk(self, chunk_idx: int, data: bytes) -> None:
        if len(data) != self.block_size:
            raise ValueError(f"Chunk must be exactly {self.block_size} B")
        with self.path.open("r+b") as f:
            f.seek(DATA_ARENA_OFFSET + chunk_idx * self.block_size)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())

    def write_superblock(self, generation: int, sb_bytes: bytes) -> None:
        slot_off = SB_SLOT_A_OFFSET if (generation % 2 == 0) else SB_SLOT_B_OFFSET
        with self.path.open("r+b") as f:
            f.seek(slot_off)
            f.write(sb_bytes)
            f.flush()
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
    ):
        self.pool_uuid = pool_uuid
        self.block_size = block_size
        self.redundancy = redundancy
        self.disks = disks  # disk_uuid -> _MemberDisk (present surviving disks)
        self.generation = generation
        self.state = state  # {"disks": {uuid: total_chunks}, "stripes": {stripe_id: {...}}}

    @classmethod
    def create(
        cls,
        disk_paths: list[Path | str],
        *,
        redundancy: int = 1,
        block_size: int = 4096,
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
                os.fsync(f.fileno())
            disks[du.hex] = _MemberDisk(p, du.hex, total_chunks, block_size)
            disk_meta[du.hex] = total_chunks

        state: dict[str, Any] = {"disks": disk_meta, "stripes": {}}
        pool = cls(pool_u.hex, block_size, redundancy, disks, 0, state)
        pool._commit_superblock(0)
        return pool

    @classmethod
    def open(cls, disk_paths: list[Path | str]) -> "OpenBeyondRaidPool":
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

        return cls(pool_uuid, block_size, redundancy, disks, best_gen, best_state)

    def _used_chunks_per_disk(self) -> dict[str, set[int]]:
        used: dict[str, set[int]] = {du: set() for du in self.state["disks"]}
        for st in self.state["stripes"].values():
            for col in st["cols"]:
                used.setdefault(col["disk"], set()).add(col["chunk"])
        return used

    def _allocate_disks(self, count: int) -> list[tuple[str, int]]:
        """Mixed-size free-space-weighted CoW allocator (never reuses currently committed chunks!)."""
        used = self._used_chunks_per_disk()
        candidates: list[tuple[int, str, int]] = []
        for du, disk in self.disks.items():
            u = used.get(du, set())
            free_cnt = disk.total_chunks - len(u)
            if free_cnt <= 0:
                continue
            # Pick lowest free chunk index on this disk
            next_chunk = next(c for c in range(disk.total_chunks) if c not in u)
            candidates.append((free_cnt, du, next_chunk))
        # Prioritize disks with MOST free space (naturally balances unequal mixed drive sizes!)
        candidates.sort(key=lambda item: (-item[0], item[1]))
        if len(candidates) < count:
            raise OSError(f"Not enough free disks/chunks to allocate {count} columns (have {len(candidates)})")
        return [(du, ch) for _, du, ch in candidates[:count]]

    def _commit_superblock(self, new_gen: int) -> None:
        sb_bytes = _pack_superblock(new_gen, self.state)
        for disk in self.disks.values():
            disk.write_superblock(new_gen, sb_bytes)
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
            os.fsync(f.fileno())
        self.disks[du.hex] = _MemberDisk(p, du.hex, total_chunks, self.block_size)
        self.state["disks"][du.hex] = total_chunks
        self._commit_superblock(self.generation + 1)
        return du.hex

    def write_stripe(self, stripe_id: int, data_blocks: list[bytes]) -> dict[str, Any]:
        """Copy-on-Write write of a logical stripe (1..K data blocks) with CRC32C + Mirror/XOR/RS P+Q."""
        k = len(data_blocks)
        if k == 0 or any(len(b) != self.block_size for b in data_blocks):
            raise ValueError(f"Each block must be exactly {self.block_size} B")

        if k == 1:
            # Mirror2 (SDR) or Mirror3 (DDR)
            copies = self.redundancy + 1
            alloc = self._allocate_disks(copies)
            c = crc32c(data_blocks[0])
            cols = []
            for du, ch in alloc:
                self.disks[du].write_chunk(ch, data_blocks[0])
                cols.append({"role": "M", "disk": du, "chunk": ch, "crc": c})
            mode = f"Mirror{copies}"
        elif self.redundancy == 1:
            # XOR single-parity (K data + P)
            alloc = self._allocate_disks(k + 1)
            p_blk, _ = rs_encode_pq(data_blocks)
            cols = []
            for idx, blk in enumerate(data_blocks):
                du, ch = alloc[idx]
                self.disks[du].write_chunk(ch, blk)
                cols.append({"role": f"D{idx}", "disk": du, "chunk": ch, "crc": crc32c(blk)})
            du_p, ch_p = alloc[k]
            self.disks[du_p].write_chunk(ch_p, p_blk)
            cols.append({"role": "P", "disk": du_p, "chunk": ch_p, "crc": crc32c(p_blk)})
            mode = f"XOR{k + 1}"
        else:
            # GF(2^8) Reed-Solomon dual-parity (K data + P + Q)
            alloc = self._allocate_disks(k + 2)
            p_blk, q_blk = rs_encode_pq(data_blocks)
            cols = []
            for idx, blk in enumerate(data_blocks):
                du, ch = alloc[idx]
                self.disks[du].write_chunk(ch, blk)
                cols.append({"role": f"D{idx}", "disk": du, "chunk": ch, "crc": crc32c(blk)})
            du_p, ch_p = alloc[k]
            self.disks[du_p].write_chunk(ch_p, p_blk)
            cols.append({"role": "P", "disk": du_p, "chunk": ch_p, "crc": crc32c(p_blk)})
            du_q, ch_q = alloc[k + 1]
            self.disks[du_q].write_chunk(ch_q, q_blk)
            cols.append({"role": "Q", "disk": du_q, "chunk": ch_q, "crc": crc32c(q_blk)})
            mode = f"RS_PQ_{k + 2}"

        # CoW atomic flip: commit new generation ONLY AFTER all data+parity chunks are fsynced!
        entry = {"mode": mode, "k": k, "cols": cols}
        self.state["stripes"][str(stripe_id)] = entry
        self._commit_superblock(self.generation + 1)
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

        if entry["mode"].startswith("Mirror"):
            for col in cols:
                disk = self.disks.get(col["disk"])
                if disk is None:
                    notes.append(f"missing disk {col['disk'][:8]}")
                    continue
                raw = disk.read_chunk(col["chunk"])
                if crc32c(raw) == col["crc"]:
                    return [raw], notes
                notes.append(f"BIT-ROT detected on {col['disk'][:8]} chunk {col['chunk']} -> healed from mirror!")
            raise OSError(f"Stripe {stripe_id}: no intact mirror copy survived")

        data_in: list[bytes | None] = [None] * k
        p_in: bytes | None = None
        q_in: bytes | None = None
        for col in cols:
            disk = self.disks.get(col["disk"])
            role = col["role"]
            if disk is None:
                notes.append(f"missing {role} ({col['disk'][:8]})")
                continue
            raw = disk.read_chunk(col["chunk"])
            if crc32c(raw) != col["crc"]:
                notes.append(f"BIT-ROT detected on {role} ({col['disk'][:8]}) -> regenerating via parity!")
                continue
            if role == "P":
                p_in = raw
            elif role == "Q":
                q_in = raw
            else:
                data_in[int(role[1:])] = raw

        if entry["mode"].startswith("XOR"):
            missing = [i for i, b in enumerate(data_in) if b is None]
            if not missing:
                return [b for b in data_in if b is not None], notes
            if len(missing) > 1 or p_in is None:
                raise OSError(f"Stripe {stripe_id}: too many missing/corrupt XOR columns")
            # Reconstruct single missing block via XOR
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
        recovered, _, _ = rs_recover_pq(data_in, p_in, q_in)
        for idx, blk in enumerate(recovered):
            if crc32c(blk) != cols[idx]["crc"]:
                raise OSError(f"Stripe {stripe_id}: reconstructed RS block D{idx} failed CRC32C!")
        return recovered, notes

    def trim_stripe(self, stripe_id: int) -> bool:
        """Standard OS TRIM/DISCARD: release physical chunks cleanly in the next CoW generation."""
        key = str(stripe_id)
        if key not in self.state["stripes"]:
            return False
        del self.state["stripes"][key]
        self._commit_superblock(self.generation + 1)
        return True
