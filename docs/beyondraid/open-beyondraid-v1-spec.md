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

Every member disk begins with a 4K-aligned fixed metadata prologue followed by an array of fixed-size physical chunks (`block_size`, default `64 KiB`):

| Byte Offset | Size | Structure | Description |
|---:|---:|---|---|
| `0x0000` | `4 KiB` | **Disk Header (`OBR1DISK`)** | Magic `b"OBR1DISK"`, format version (`1`), `pool_uuid` (16 B), `disk_uuid` (16 B), `block_size`, `total_chunks`, `redundancy` (`1`=SDR, `2`=DDR), `CRC32C`. |
| `0x1000` | `64 KiB` | **CoW Superblock Slot A (`OBR1SB00`)** | Even generations (`gen = 0, 2, 4, ...`): JSON/binary CoW extent map + generation number + `CRC32C` checksum. |
| `0x11000` | `64 KiB` | **CoW Superblock Slot B (`OBR1SB00`)** | Odd generations (`gen = 1, 3, 5, ...`): alternates with Slot A so an interrupted commit NEVER destroys the last good generation! |
| `0x21000+` | `N × block_size` | **Physical Chunk Arena** | Data, mirror, `P` (XOR), and `Q` (`GF(2^8)` RS) chunks addressed by `(disk_uuid, chunk_index)`. |

---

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
5. **Mount Recovery:** On `open()`, scan both Slot A and Slot B across all surviving disks, validate `CRC32C`, and select the **highest valid generation** whose chunks are readable (falling back cleanly to `G` if `G + 1` was torn mid-write!).
