# OpenBeyondRAID v1 (`OBR1`) — Clean-Room Open Storage Format Specification

**Phase 4, Stage 4B/4C Milestone** — a patent-clean, open-source, Copy-on-Write (CoW) mixed-drive-size storage format inspired by the best ideas of BeyondRAID while eliminating every major reliability flaw uncovered during our reverse-engineering of legacy Drobo hardware.

> **Reference Prototype & Tests:** See [`beyondraid/open_beyondraid/`](../../beyondraid/open_beyondraid/README.md) and [`beyondraid/tests/test_open_beyondraid.py`](../../beyondraid/tests/test_open_beyondraid.py).
> **Status:** Early Stage 4B/4C clean-room reference prototype (file-backed pools + unit tests). **Not yet for production data** until Stage 4D chaos/power-cut torture testing and NBD/`ublk` integration are complete!

---

## 1. Design Goals — Keeping the Magic, Fixing Every Legacy Drobo Flaw

| Capability | Legacy Drobo BeyondRAID | **OpenBeyondRAID v1 (`OBR1`)** |
|---|---|---|
| **Mixed Drive Sizes & Plug-and-Play Bay Order** | ✅ Yes (`DIS` UUIDs + tiered zones) | ✅ **Yes** (`OBR1` per-disk UUID headers + dynamic free-space-weighted stripe allocation across arbitrary unequal drives!) |
| **Single & Dual Disk Redundancy (SDR / DDR)** | ✅ Yes (`Mirrored`/`HStripe`/`DRStripe` RDP) | ✅ **Yes** (`Mirror2`, `Mirror3`, `XOR` single-parity, and clean **`GF(2^8)` Reed-Solomon `P+Q`** dual-parity across ANY stripe width `4..16` — zero prime-width zero-padding quirks!) |
| **Crash Consistency on Power Loss** | ❌ In-place `CAT`/`ZoneTabl` updates + 18650 battery reliance | ✅ **A/B Alternating Copy-on-Write (CoW) Superblocks & Extent Maps** — new data/parity chunks are ALWAYS written to unreferenced free slots before flipping the superblock generation! |
| **Silent Bit-Rot Protection** | ❌ No per-block data checksums | ✅ **End-to-End Per-Block `CRC32C` (Castagnoli)** — corrupt bytes on a surviving drive are caught immediately and auto-healed from mirror or parity! |
| **Thin-Provisioning Reclamation** | ❌ Invasive filesystem-peeking `ClusterScavenger` (risks deleting recoverable data!) | ✅ **Standard OS `TRIM` / `DISCARD` (`unmap`)** — 100% filesystem-agnostic (`ext4`, `NTFS`, `APFS`, `exFAT`, `XFS`, `Btrfs`, `ZFS`)! |
| **Open Source & Hardware-Free** | ❌ Closed proprietary ARMv7 VxWorks appliance | ✅ **100% GPL-3.0 open spec & portable engine** — runs on any Linux, Windows, or macOS PC! |

---

## 2. On-Disk Binary Layout (`OBR1`)

Every member disk begins with a 4K-aligned fixed metadata prologue followed by fixed-size physical chunks. Both the Python API and CLI default to `block_size = 4096` bytes (4 KiB). The 64 KiB superblock slot size is independent of the chunk size.

| Byte Offset | Size | Structure | Description |
|---:|---:|---|---|
| `0x0000` | `4 KiB` | **Disk Header (`OBR1DISK`)** | Magic `b"OBR1DISK"`, format version (`1`), `pool_uuid` (16 B), `disk_uuid` (16 B), `block_size`, `total_chunks`, `redundancy` (`1`=SDR, `2`=DDR), `CRC32C`. |
| `0x1000` | `64 KiB` | **CoW Superblock Slot A (`OBR1SB01`)** | Even generations (`gen = 0, 2, 4, ...`). |
| `0x11000` | `64 KiB` | **CoW Superblock Slot B (`OBR1SB01`)** | Odd generations (`gen = 1, 3, 5, ...`). |
| `0x21000+` | `N × block_size` | **Physical Chunk Arena** | Data, mirror, `P` (XOR), and `Q` (`GF(2^8)` RS) chunks addressed by `(disk_uuid, chunk_index)`. |

---

### Superblock encoding and compatibility

All integers are little-endian. New writers emit `OBR1SB01`: an 8-byte versioned magic, a 64-bit unsigned generation, a 32-bit unsigned JSON byte length `N`, `N` bytes of UTF-8 JSON, then a 32-bit **CRC32C over bytes `[0, 20 + N)`**. This covers the magic, generation, length and payload together. The checksum follows the payload so a header-only write cannot promote an old map, even when the new map is identical. The remaining slot bytes are zero padding, excluded from the checksum. `1 ≤ N ≤ 65512`.

Readers also accept legacy `OBR1SB00`: the same first 20-byte field layout, then a 32-bit payload-only CRC32C, then the JSON. The magic selects exactly one checksum rule; a failed new checksum is not retried as legacy. In **both** formats, reject slots where `(generation & 1)` differs from the slot index (A = 0, B = 1). Legacy generation fields have no checksum protection. Each new commit upgrades the inactive slot without rewriting the previous one. Do not use legacy-only writers after upgrading: they cannot recognize the latest map.

## 3. Clean-Room Redundancy Geometries & Mixed-Size Allocation

For every logical block write (or stripe group), the allocator selects participating disks from those with the **most free physical chunks** (ensuring larger drives automatically carry deeper tiers, just like mixed-size BeyondRAID!):

- **SDR (`redundancy = 1`, survives any 1 failed disk OR 1 silent bit-rot):**
  - `2` eligible disks → **`Mirror2`** (2 full copies)
  - `3+` eligible disks → **`XOR` Stripe** (`K` data chunks + `1` XOR `P` parity chunk; in single-block v1 prototype, `Mirror2` per logical block or `XOR` across stripe groups!)
- **DDR (`redundancy = 2`, survives any 2 simultaneous failed disks OR 2 silent bit-rots):**
  - `3` eligible disks → **`Mirror3`** (3 full copies)
  - `4+` eligible disks → **`GF(2^8)` Reed-Solomon `P+Q`** (`K` data chunks + `P = sum(D_i)` + `Q = sum(2^i * D_i)` in `GF(256)` with primitive polynomial `x^8 + x^4 + x^3 + x^2 + 1 = 0x11D`). Any 1 or 2 missing/corrupt columns (`D+D`, `D+P`, `D+Q`, `P+Q`) solve cleanly in closed form over `GF(2^8)`!

---

## 4. Crash-Safe Copy-on-Write Commit Protocol

1. **Allocate Fresh Physical Chunks:** Never overwrite any chunk referenced by the currently committed generation `G`.
2. **Compute `CRC32C` & Parity:** Compute `CRC32C` for every data chunk and generate mirror / `P` / `Q` chunks.
3. **Write & `fsync` Data/Parity Chunks First:** If power cuts here, the active superblock at generation `G` is completely untouched!
4. **Write & `fsync` Inactive Superblock Slot (`(G + 1) % 2`):** Write generation `G + 1` with its own `CRC32C` to every available member disk.
5. **Mount Recovery:** Scan both slots on every supplied member. Select the highest valid generation and compare all maps at that generation as canonical JSON. Reject conflicting maps as split-brain, regardless of bay order. If no valid copy of `G + 1` exists, retain `G`. Chunk CRCs are checked on read.

The file-backed writer holds non-blocking exclusive locks on the supplied members until `close()` or context exit. Use `with OpenBeyondRaidPool.open(...)` for strict exclusive ownership, and supply all available members when recovering. For compatibility, a same-thread recovery reopen of an unmanaged handle (e.g. a changed set of surviving members) can transfer ownership, closing the previous writer, or return a fenced inspection handle. It never grants a second write lease. Member locks cannot coordinate two disjoint sets of disks. If publication may have started when a commit fails, the handle is fenced: close and reopen before attempting further writes.

A redundancy change stages all replacement stripes in free space, preserving the committed chunks, then publishes the entire map and target redundancy in one generation. Insufficient staging space leaves the old generation active. `summary()` reports the minimum remaining protection across active stripes based on present columns, separately from the configured redundancy. This is not a substitute for a media scrub.
