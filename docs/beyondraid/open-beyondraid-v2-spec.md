# OpenBeyondRAID v2 (`OBR2`) — Formal On-Disk Format & Architecture Specification

> **Original Author & Creator of the Native Rust `OBR2` Engine:** Designed, architected, and contributed by **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** in [PR #8](https://github.com/Acbace25/OpenDroboProject/pull/8). All ongoing `OBR2` engine, CLI, and specification work builds directly upon Rico's foundation.
>
> **Safety Classification:** `OBR2` read/write paths are labeled **Lab / Research Preview** while multi-terabyte physical-disk soak testing is ongoing. Never point `obr create`, `add-disk`, `evacuate`, or `relayout` at drives containing irreplaceable data without a backup. For strictly read-only rescue of real Drobo hardware packs, see the [**Hardware-Free Data Recovery Handbook**](../guides/data-recovery.md).

---

## 1. Design Philosophy: Solving Every Ceiling of Legacy BeyondRAID & `OBR1`

| Property | Legacy Drobo BeyondRAID | `OBR1` (Python & Rust) | **`OBR2` (Native Rust — This Spec)** |
|---|---|---|---|
| **Max Drive Failures (`t`)** | `t = 1..2` (`HStripe` + `DRStripe` RDP; `PQStripe` on B1200i only) | `t = 1..2` (`GF(2^8)` RS `P+Q`) | **`t = 1..=4` (`SDR`, `DDR`, `TDR`, `QDR`)** via systematic `GF(2^8)` Cauchy Reed-Solomon! |
| **End-to-End Bit-Rot Checksums** | None (relies on HDD ECC) | Per-chunk `CRC32C` | **Hardware-accelerated `CRC32C`** (`13.8 GB/s` SSE4.2 / ARMv8 CRC) on every disk header, superblock, manifest, metadata page, and data/parity chunk! |
| **Metadata Format & Ceiling** | Fixed `ZoneTabl` + `CATLooku` in-place (needs 18650 hold-up battery!) | `64 KiB` JSON A/B superblock (`OBR1SB01`) | **Multi-Level CoW Replicated Binary Metadata Tree (`zstd`-compressed)** — `4 KiB` A/B root superblock (`OBR2SB01`) → single-chunk `OBR2MFST` OR multi-level **`OBR2MDIR`** manifest tree (up to 4 levels / 8 MiB, PR #15 by `@ricotrevisan`) → replicated `OBR2META`/`OBR2MET2` pages (`MAX_OBR2_META_RAW_BYTES = 64 MiB`, scaling cleanly past `>100 TB` pools with **zero battery required!**) |
| **Parity Speed (Single Core)** | Hardware `mvXor` (XOR only) | Python: `3.6 MB/s` · Rust: `6.4 GB/s` | **`3.5 GB/s` TDR (`5+3`) encode · `1.5 GB/s` 3-drive simultaneous recovery** (`SSSE3` `PSHUFB` nibble-split `GF(2^8)` SIMD!) |
| **Online Pool Shrink / Drive Retirement** | Not supported on real Drobos | Not supported | **Graceful CoW `evacuate_disk()` & dead-disk `evacuate_disk_by_uuid()`** — migrates all data + metadata/manifest replicas off a retiring drive with zero degradation! |
| **Cross-Platform Backing I/O** | Embedded VxWorks only | Python `os.pread`/`pwrite` | **Native Linux, macOS, AND Windows** positional I/O (`pread`/`pwrite` + `flock` on Unix; `seek_read`/`seek_write` + Win32 `LockFileEx`/`UnlockFileEx` + `GetFileInformationByHandle` on Windows) |

---

## 2. Per-Disk Physical Layout (Byte-Verified Against `src/obr2.rs`)

Every member disk (raw image or block device) is laid out identically starting at byte `0x0000`, using **explicit little-endian integers** and **zero packed-struct UB**:

```text
Offset       Size           Structure
───────────────────────────────────────────────────────────────────────────────
0x0000       4,096 B        OBR2DISK   Immutable per-disk identity & geometry header
0x1000       4,096 B        OBR2SB01   Superblock Slot A (EVEN generations: gen & 1 == 0)
0x2000       4,096 B        OBR2SB01   Superblock Slot B (ODD  generations: gen & 1 == 1)
0x3000       N × block_size Data Arena (chunk 0 .. total_chunks - 1; stores both data/parity
                            stripe columns AND replicated CoW metadata/manifest chunks!)
```

- **Minimum disk size:** `0x3000 + 8 × block_size` (`total_chunks >= 8`).
- **Valid `block_size`:** Power of two in `4096 ..= 16,777,216` (`4 KiB ..= 16 MiB`).
- **Chunk byte offset formula:** `chunk_offset = 0x3000 + chunk_index * block_size`.

---

## 3. Binary Record Formats

### 3.1 Immutable Disk Header (`OBR2DISK` @ `0x0000`, `4096 B` zero-padded)

| Offset | Size | Type | Field | Notes |
|---:|---:|---|---|---|
| `0x00` | `8` | `[u8; 8]` | `magic` | ASCII `"OBR2DISK"` |
| `0x08` | `4` | `u32 LE` | `version` | `2` (`OBR2_VERSION`) |
| `0x0C` | `16` | `[u8; 16]` | `pool_uuid` | 128-bit RFC 4122 UUID shared by every member of the pool |
| `0x1C` | `16` | `[u8; 16]` | `disk_uuid` | 128-bit unique member UUID (enables bay-order independence!) |
| `0x2C` | `4` | `u32 LE` | `block_size` | Power-of-two chunk size (`4096..=16 MiB`) |
| `0x30` | `8` | `u64 LE` | `total_chunks` | `(disk_bytes - 0x3000) / block_size` |
| `0x38` | `1` | `u8` | `redundancy` | Initial configured redundancy `t` (`1..=4`) |
| `0x39` | `3` | `[u8; 3]` | `reserved` | Zero-filled |
| `0x3C` | `4` | `u32 LE` | `crc32c` | Castagnoli `CRC32C` over bytes `0x00..0x3C` |

---

### 3.2 Alternating 4 KiB Root Superblock (`OBR2SB01` @ `0x1000` / `0x2000`)

Strict slot parity is enforced on open: **Slot A (`0x1000`) MUST have `(generation & 1) == 0`; Slot B (`0x2000`) MUST have `(generation & 1) == 1`.** A torn or mismatched slot is ignored while the opposite slot remains untouched.

| Offset | Size | Type | Field | Notes |
|---:|---:|---|---|---|
| `0x00` | `8` | `[u8; 8]` | `magic` | ASCII `"OBR2SB01"` |
| `0x08` | `8` | `u64 LE` | `generation` | Monotonically increasing transaction generation (`0, 1, 2, ...`) |
| `0x10` | `4` | `u32 LE` | `payload_len` | Byte length `L` of body (`1 ..= 4072`) |
| `0x14` | `L` | bytes | `body` | Binary root superblock payload (see table below) |
| `0x14 + L` | `4` | `u32 LE` | `crc32c` | `CRC32C` over bytes `0x00 .. 0x14 + L` |

#### `OBR2SB01` Payload Body (`body`)

| Field | Type | Description |
|---|---|---|
| `redundancy` | `u8` | Current pool redundancy `t` (`1=SDR`, `2=DDR`, `3=TDR`, `4=QDR`) |
| `flags` | `u8` | Backward-compatible bitflags (`0` on legacy pools): `0x01` = `FROZEN` (maintenance freeze), `0x02` = `PROFILE_PINNED`, `0x04` = `VERIFY_READS` (`VerifyAllShards` read policy), `0x08` = `ENCRYPTED` (fail-closed native AEAD encryption; `open()` refuses without valid key material!) |
| `pinned_profile` | `u8` | Admin-pinned profile when `0x02` is set (`0=None`, `1=MaxSpeed`, `2=Balanced`, `3=MaxProtection`) |
| `reserved` | `u8` | Zero-filled |
| `virtual_size` | `u64 LE` | Thin-provisioned virtual block device size in bytes |
| `stripe_count` | `u64 LE` | Exact number of committed stripes in the `OBR2META` map |
| `meta_raw_bytes` | `u32 LE` | Uncompressed size of `OBR2META` binary stream (`<= 64 MiB`) |
| `meta_compressed_bytes` | `u32 LE` | `zstd`-compressed byte length (`<= 65 MiB`) |
| `meta_crc32c` | `u32 LE` | `CRC32C` over the full `zstd`-compressed metadata stream |
| `disk_count` | `u16 LE` | Number of committed member disks (`D`) |
| `manifest_replica_count` | `u16 LE` | Number of root manifest chunk replicas (`R = min(present, t + 1)`) |
| `disks[D]` | `26 B` each | `{ disk_slot: u16, disk_uuid: [u8; 16], total_chunks: u64 }` |
| `manifest_replicas[R]` | `14 B` each | `ChunkReplica { disk_slot: u16, chunk: u64, crc32c: u32 }` |

---

### 3.3 Replicated Metadata Manifest (`OBR2MFST` Single-Chunk & `OBR2MDIR` Multi-Level Tree)

Because `OBR2SB01` stays fixed at `4 KiB`, the manifest bridges the root superblock to the ordered array of `zstd`-compressed metadata page chunks. Every manifest chunk is replicated across `min(present_disks, t + 1)` distinct drives so metadata survives up to `t` dead or bit-rotted drives!

#### Mode A — Single-Chunk Manifest (`OBR2MFST`, used whenever encoded manifest `<= block_size`)
| Field | Type | Description |
|---|---|---|
| `magic` | `[u8; 8]` | `"OBR2MFST"` |
| `page_count` | `u32 LE` | Number of compressed metadata pages (`ceil(meta_compressed_bytes / block_size)`) |
| `pages[page_count]` | variable | For each page: `rep_count: u16`, followed by `rep_count × ChunkReplica (14 B)` |

#### Mode B — Multi-Level Manifest Directory Tree (`OBR2MDIR`, PR #15 by `@ricotrevisan`, auto-engaged for large `>100 TB` pools!)
When a pool's serialized `OBR2MFST` payload exceeds a single `block_size` chunk, `commit_generation` automatically promotes it to a replicated multi-level **`OBR2MDIR`** tree (up to `MAX_OBR2_MANIFEST_DEPTH = 4` indirection levels, `MAX_OBR2_MANIFEST_BYTES = 8 MiB`) while leaving the 4 KiB `OBR2SB01` root superblock unchanged:

| Field | Type | Description |
|---|---|---|
| `magic` | `[u8; 8]` | `"OBR2MDIR"` |
| `payload_len` | `u32 LE` | Exact byte length of the reassembled child payload (`1..=8 MiB`) |
| `payload_crc` | `u32 LE` | `CRC32C` over the reassembled child payload |
| `chunk_count` | `u32 LE` | Number of child chunks (`ceil(payload_len / block_size)`) |
| `chunks[chunk_count]` | variable | For each child chunk: `rep_count: u16` + `rep_count × ChunkReplica (14 B)` |

`Obr2Pool::open()` detects `"OBR2MFST"` vs. `"OBR2MDIR"` automatically on open — 100% backward-compatible with zero format migration needed!

---

### 3.4 Compressed Extent Map (`OBR2META` / Extended `OBR2MET2`, `zstd` Level 1)

Concatenating all decoded metadata pages (truncated to `meta_compressed_bytes`), checking `meta_crc32c`, and decompressing via `zstd` produces the compact binary stripe map (`~3.7 B/stripe` compressed in benchmarks!):

| Field | Type | Description |
|---|---|---|
| `magic` | `[u8; 8]` | `"OBR2META"` (plain pool) or `"OBR2MET2"` (when snapshots, hot-spares, LUN hints, or persistent audit history are present; 100% backward-compatible!) |
| `stripe_count` | `u64 LE` | Total stripe records (`S`) |
| `stripes[S]` | variable | `{ stripe_id: u64, mode: u8 (1=Mirror, 2=CauchyRs), t: u8 (1..=4), k: u16, col_cnt: u16, cols[col_cnt] }` |
| `col` | `16 B` | `{ shard_idx: u16, disk_slot: u16, chunk: u64, crc32c: u32 }` |
| `ext_len` + `ext_json` | *(only in `OBR2MET2`)* | `u32 LE` byte length + UTF-8 JSON `Obr2ExtMeta` storing zero-copy **CoW Snapshots**, **Hot-Spare slots + reserved free-chunk budget**, **Per-LUN Intent/QoS hints**, **AEAD Encryption Key Wrapping & Per-Block Auth Tags**, **Compression & Dedup Tables** (`zstd` compressed lengths + `SHA-256` dedup/reflink entries), **Optional Cryptographic `SHA-256` Checksums**, **SSD Disk Tiers & Multi-Vdev Groups**, **Independent `Obr2Dataset` Virtual Volumes** (quotas/refquotas/reservations, per-dataset snapshots, writable clones, QoS), **Write-Intent Bitmap (`WIB`) & WriteCachePolicy**, **IoSchedulerConfig & Autonomous Policy**, and **Persistent Op Audit** (`last_scrub_gen`, `last_optimize_gen`, `last_expand_gen`, `last_shrink_gen`, `last_replace_gen`, `recent_events[..32]`). |

- **`Mirror` (`mode = 1`):** `k = 1`, `col_cnt = t + 1` identical copies across `t + 1` distinct disks.
- **`CauchyRs` (`mode = 2`):** `k >= 2`, `col_cnt = k + t` (`shard_idx 0..k` = systematic data blocks; `shard_idx k..k+t` = Cauchy RS parity shards across `k + t` distinct disks).

---

## 4. Parity Mathematics (`GF(2^8)` Cauchy Reed-Solomon, `t = 1..=4`)

- **Field:** `GF(2^8)` with primitive polynomial `x^8 + x^4 + x^3 + x^2 + 1` (`0x11D`).
- **Cauchy Generator Matrix (`t × k`):** `C[r][c] = inv(x_r ⊕ y_c)` where `x_r` and `y_c` are pairwise-distinct nonzero elements of `GF(2^8)`. Every square submatrix of a Cauchy matrix is guaranteed invertible over `GF(2^8)`, allowing exact recovery from **any combination of up to `t` simultaneous missing or bit-rotted data/parity shards** (`t = 1, 2, 3, or 4`) via Gaussian elimination.
- **Fast Read Path:** Healthy `CauchyRs` reads fetch **only the `k` data shards** and verify each `CRC32C` (`0` parity reads!). Only when a data shard is missing, unreadable, or fails `CRC32C` does `read_stripe()` read parity shards and run `cauchy_recover_data()`, then re-verifies every reconstructed data block against its committed `CRC32C`!
- **SIMD Acceleration:** Runtime-detected `x86_64` `SSSE3` (`_mm_shuffle_epi8` / `PSHUFB`) nibble-split `GF(2^8)` multiply-add achieves **`6.4 GB/s`** RS P+Q and **`3.5 GB/s`** Cauchy TDR (`5+3`) on a single core!

---

## 5. Crash-Safety, Quorum, Fencing & Lifecycle Operations

1. **Strict CoW Publish Order (Zero Battery Needed!):**
   1. Stage new data/parity chunks into free slots via free-space-weighted `SlotAllocator` (never overwriting any chunk referenced by the currently committed generation!).
   2. Stage new `zstd` metadata pages (`WriteKind::MetaPage`) replicated across `min(present, t + 1)` drives.
   3. Stage new manifest (`OBR2MFST`, or multi-level `OBR2MDIR` tree bottom-up).
   4. Flip the **opposite** 4 KiB superblock slot (`Slot A` for even gen, `Slot B` for odd gen) across committed members (with `fsync` enabled by default!).
2. **Fencing (`AmbiguousCommit`):** If an I/O error or power cut occurs **after** superblock writing starts, the in-memory `Obr2Pool` immediately marks itself `fenced = true` and rejects all further mutations until reopened cleanly from disk.
3. **Majority Quorum & Split-Brain Prevention:**
   - Writable `open()` refuses pools without a strict majority (`present_disks * 2 > known_disks`) unless `allow_degraded_write = true` is explicitly passed.
   - Equal-generation superblocks with differing contents trigger `ObrError::SplitBrain`.
   - Writable `open()` rolls forward any stale present members to the winning generation **before** returning a writable handle so future CoW allocations can never clobber chunks referenced by an older fallback superblock.
4. **Online Pool Operations:**
   - **Mixed-Size Expansion (`add_disk`):** Writes `OBR2DISK` + zeroed superblock slots, joins the new disk LAST in `commit_generation` (uncommitted candidate disks are cleanly ignored on reopen if power fails!).
   - **Atomic Redundancy Relayout (`relayout_redundancy(1..=4)`):** Single-generation CoW migration between ANY `SDR ↔ DDR ↔ TDR ↔ QDR`.
   - **Live Multi-Disk Expand & Virtual LUN Growth (`expand_plan`, `expand_disks`, `expand_virtual_size`):** Adds 1+ new member disks AND optionally CoW-rebalances existing stripes across the new capacity in **one single generation bump**, plus thin-LUN virtual growth (`expand-virtual`).
   - **Constrained Online Profile Migration & Pinning (`Obr2Profile`, `optimize_plan`, `pin_profile`, `optimize_for_profile_opts`):**
     - **`MaxSpeed` (`speed`):** `t = 1` (SDR), `64 KiB` recommended blocks, wide striping (`k` up to 8) for maximum sequential throughput & usable capacity.
     - **`Balanced` (`balanced`):** `t = 2` (DDR) on 4+ drives (`t = 1` on 2–3 drives), `16 KiB` recommended blocks.
     - **`MaxProtection` (`protection`):** Auto-scales up to **`t = 4` (QDR)** on 6+ drives, **`t = 3` (TDR)** on 5 drives, `t = 2` (DDR) on 3–4 drives, `t = 1` (SDR) on 2 drives!
     - Supports dry-run `optimize_plan()` (bytes to move, free-chunk check, ETA), persistent admin `pin_profile()` (blocks overrides without `--force`), optional `--max-bandwidth-mbps` throttling, and cooperative pause/cancel!
   - **First-Class Failed-Drive Replacement (`replace_disk`):** Rebuilds **only** the stripes (and CoW snapshot stripes!) touching the missing/retiring UUID onto a fresh (or larger!) disk in ONE atomic generation, returning degraded → 100% healthy with progress/vulnerability stats.
   - **Product-Grade Integrity & Bit-Rot Attribution Scrub (`scrub_detailed`) + Read/Write Policies:** Full or partial stripe-range scrub with exact `per_disk_bad_chunks` UUID attribution, silent auto-healing, unrecoverable block counting, optional spinning-rust rate limit, persistent `last_scrub` audit, paranoid `--verify-reads` (`Obr2ReadPolicy::VerifyAllShards` verifies all `k + t` shards on every read), and crash-safe CoW full-stripe / RMW write policies (`Obr2WritePolicy`).
   - **Explicit Scenario Planner (`plan_obr2_scenario`):** Takes drive sizes + desired usable capacity + max simultaneous failures and outputs the recommended profile, worst-case failure-survival table (1–4 dead drives), and `"What if I remove drive #i?"` deltas!
   - **Hot-Spares & Partial-Spare Reserved Headroom (`set_hot_spare`, `set_spare_policy`, `activate_hot_spare`):** Keeps standby drives holding zero primary data (`SlotAllocator` automatically excludes spares) + optional `reserved_free_chunks` budget for emergency rebuild/evacuate!
   - **Zero-Copy CoW Generation Snapshots (`create_snapshot`, `list_snapshots`, `delete_snapshot`, `read_snapshot_bytes`, `clone_snapshot_to_pool`):** Instant generation bookmarks whose referenced chunks are pinned in `SlotAllocator` (and migrated cleanly across shrink/replace!) until deleted, with offline clone-to-new-pool support!
   - **Per-LUN Intent / QoS Hints (`define_lun`, `list_luns`, `remove_lun`):** Named virtual LUN ranges (`SequentialMedia`, `RandomDb`, `General`, `BackupArchive`) over one unified physical RS pool.
   - **Pool Health Model (`health_status`), Maintenance Freeze/Thaw (`freeze`/`thaw`), Emergency Unlocked RO Open (`--read-only-force`), & Portable Membership Maps (`export_membership_map` / `verify_membership_map`).**
   - **Block-Size Policy & Verified Migrations (`migrate_block_size`, `migrate_obr1_to_obr2`):** Pool block size stays clean and fixed per pool; changing block size runs a full byte-verified rewrite onto target disks (`migrate-block-size`), and `migrate-obr1` safely reads any `OBR1` pool strictly read-only, heals bit-rot during transfer, and verifies every stripe byte-for-byte in `OBR2`!
   - **Daemon HTTP API, Prometheus Metrics & Embedded Management Web UI (`opendrobo-daemon`):** Exposes authenticated `/api/v1/obr2/{status,plan,optimize,snapshots,datasets,tiers,services,arc,vdevs,smart,policy/tick,trim,usage,defrag,dedup/sweep,telemetry}` endpoints (fenced against read-only / physical 5D targets), OpenMetrics `GET /metrics`, and a zero-dependency interactive Management Web UI at `GET /`.

### 5.1 ZFS- & Btrfs-Class Platform Extensions (`OBR2MET2` + `OBR2SEND` v1)

1. **Native Pool-Level AEAD Encryption (`src/crypto.rs`):** Supports `AES-256-GCM` and `ChaCha20-Poly1305` (`ring`) with `PBKDF2-HMAC-SHA256` passphrase derivation or 256-bit raw keyfile wrapping a random 256-bit Data Encryption Key (DEK). `OBR2_FLAG_ENCRYPTED = 0x08` enforces fail-closed opening; `rotate_encryption_key()` re-wraps the DEK in O(1); raw ciphertext chunks can be scrubbed/migrated/rebuilt without plaintext exposure; dedup/reflink aliases bind canonical `aad_stripe_id` so CoW overwrites never break AEAD authentication!
2. **Transparent Compression, Inline & Out-of-Band Deduplication (`src/obr2.rs`, `src/btrfs_ops.rs`):** Pre-encryption `zstd` (`zstd-fast` / `zstd-balanced` / `zstd-max`) automatically skips incompressible payloads; opt-in inline `SHA-256` dedup OR zero-overhead out-of-band `dedup_sweep()` (`obr dedup sweep`, like Btrfs `bees`/`duperemove`) collapses identical `k=1` stripes onto shared physical chunks (100% CoW-safe & encryption-safe).
3. **ZFS-Style Independent Datasets & Virtual Volumes (`src/datasets.rs`):** Multiple isolated virtual volumes inside one shared RS pool, each with independent redundancy (`t = 1..=4`), compression, `CRC32C` vs. cryptographic `SHA-256` checksums, `quota` (live + snapshot-pinned) / `refquota` (live only) / `reservation`, per-dataset snapshots & rollback, atomic **recursive snapshots**, **writable zero-copy clones**, QoS priority, and `DatasetBlockPool` iSCSI/NBD export.
4. **Full & Incremental Replication (`OBR2SEND` v1 — `src/replication.rs`, `src/btrfs_ops.rs`):** Self-describing wire stream (`"OBR2SEND"` magic + `u32` version `1` + JSON `ReplicationHeader` with optional `dataset_name` + `REC_WRITE_STRIPE (0x01)` with per-record `CRC32C` + `REC_DELETE_STRIPE (0x02)` + `REC_TRAILER (0xFF)` with whole-stream `SHA-256`). Replicates both pool-level and per-dataset snapshots across completely different disk counts and redundancies (e.g. 3-disk SDR → 5-disk DDR).
5. **Adaptive ARC Read Cache, Write-Intent Bitmap (`WIB`) & SLOG/BBU Policy (`src/cache.rs`):** In-memory Megiddo-Modha ARC (`T1`/`T2`/`B1`/`B2`), offline-disk dirty stripe tracking (`WIB`) enabling `fast_resilver_with_wib()` to rebuild only modified stripes on transient drive return, and explicit `WriteCachePolicy` (`StrictFsync` / `SlogAccelerated` / `BatteryBackedWriteBack`).
6. **Btrfs-Class Maintenance & Space Efficiency (`src/btrfs_ops.rs`):**
   - **CoW Defragmentation + Retroactive Re-Compression + Wide-Stripe Coalescing (`defragment_pool`):** Rewrites fragmented extents contiguously, retroactively applies active `zstd` compression, and optionally coalesces contiguous `k=1` Mirror runs into wide `CauchyRs(k, t)` stripes in ONE atomic generation.
   - **Filtered / Capped Balance (`rebalance_filtered`):** Moves only stripes touching disks above a usage threshold (or matching a redundancy level), capped by `max_stripes` and optional bandwidth pacing.
   - **Server-Side O(1) Reflink (`reflink_copy_range`):** Zero-copy block-range clone within/across datasets or root (`physical_chunks_allocated == 0`) with full CoW & AEAD safety.
   - **Detailed Space & Fragmentation Report (`space_usage_report`):** `btrfs fi usage`-style breakdown of raw, usable, allocated, unallocated, mirror vs. Cauchy data, parity overhead, metadata replicas, snapshot-unique bytes, datasets logical bytes, compression/dedup savings, fragmentation %, and disk skew %.
7. **Multi-Vdev Topologies, Declarative Convergence, SMART Health, Forensic Rescue & HA iSCSI (`src/topology.rs`, `src/policy.rs`, `src/iscsi.rs`):** Named `VdevGroup` tiers, declarative `apply_declarative_spec()` (`obr apply -f spec.json`), host `smartctl` predictive failure analytics, autonomous `run_policy_tick()`, strictly read-only `forensic_rescue_pool()` (`obr rescue`), pure-Rust RFC 3720 iSCSI target with SCSI-3 Persistent Reservations (`PR-IN 0x5E` / `PR-OUT 0x5F`), Linux `fallocate(FALLOC_FL_PUNCH_HOLE)` physical TRIM, and automated chaos/power-fail `run_soak_chaos_suite()`.

---

## 6. `obr` Cross-Platform CLI Reference (Linux · macOS · Windows)

```bash
# 1. Capacity, survival (1-4 dead drives) & "what-if remove" planner
obr plan --sizes 2TB,4TB,8TB,12TB,16TB --desired-usable 12TB --max-failures 2

# 2. Create a pool (plain or native AES-256-GCM / ChaCha20-Poly1305 encrypted) & inspect health/usage
obr create --profile max-protection d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
OBR2_PASSPHRASE="secret" obr create --redundancy 2 --encrypt aes-256-gcm d0.img d1.img d2.img d3.img
obr status d0.img d1.img d2.img d3.img
obr usage d0.img d1.img d2.img d3.img
obr inspect --verbose d0.img d1.img d2.img d3.img

# 3. Constrained profile optimization, admin pinning & filtered balance
obr pin-profile --profile balanced d0.img d1.img d2.img d3.img
obr optimize --profile max-protection --dry-run d0.img d1.img d2.img d3.img
obr rebalance --overloaded-pct 75 --max-stripes 500 --max-bandwidth-mbps 200 d0.img d1.img d2.img d3.img

# 4. Live Expand & Live Shrink (physical multi-disk + thin virtual LUN!)
obr expand-plan --disk d4.img --rebalance d0.img d1.img d2.img d3.img
obr expand --disk d4.img --rebalance d0.img d1.img d2.img d3.img
obr expand-virtual --virtual-size 64TB d0.img d1.img d2.img d3.img d4.img
obr shrink-plan --disk d0.img d0.img d1.img d2.img d3.img d4.img
obr shrink --disk d0.img d0.img d1.img d2.img d3.img d4.img
obr shrink-virtual --virtual-size 16TB d1.img d2.img d3.img d4.img

# 5. Failed-drive replacement, hot-spares, auto-heal, WIB fast re-silver & bit-rot scrub
obr replace --old-uuid <DEAD_UUID> --new-disk replacement.img d1.img d2.img d3.img
obr hot-replace --old-uuid <AGING_UUID> --new-disk fresh.img d1.img d2.img d3.img replacement.img
obr spare auto-heal d1.img d2.img d3.img replacement.img
obr wib-resilver d1.img d2.img d3.img replacement.img
obr scrub --repair --max-bandwidth-mbps 150 d1.img d2.img d3.img replacement.img

# 6. Independent Datasets, Quotas, Recursive Snapshots, Writable Clones, Reflink & Send/Receive
obr dataset create --name db-prod --virtual-size 1TB --redundancy 2 --checksum sha256 --quota 512GB d0.img d1.img d2.img d3.img
obr snapshot-recursive --name nightly-01 d0.img d1.img d2.img d3.img
obr dataset clone --source db-prod --snapshot nightly-01 --dest db-staging d0.img d1.img d2.img d3.img
obr reflink --src-dataset db-prod --src-block 0 --dst-dataset db-staging --dst-block 100 --count 64 d0.img d1.img d2.img d3.img
obr dataset send --dataset db-prod --snapshot nightly-01 --out db-prod.obr2send d0.img d1.img d2.img d3.img
obr dataset receive --in db-prod.obr2send dst0.img dst1.img dst2.img dst3.img

# 7. Compression, Inline & Out-of-Band Dedup Sweep, CoW Defrag + Wide-Stripe Coalescing & Physical TRIM
obr compression --codec zstd-balanced d0.img d1.img d2.img d3.img
obr adaptive --enable d0.img d1.img d2.img d3.img
obr defrag --recompress --coalesce-wide d0.img d1.img d2.img d3.img
obr dedup sweep d0.img d1.img d2.img d3.img
obr trim d0.img d1.img d2.img d3.img

# 8. Multi-Vdev, Declarative Apply, SMART, Autonomous Policy, Forensic Rescue & Chaos Proof Suite
obr apply --file pool-spec.json d0.img d1.img d2.img d3.img
obr smart d0.img d1.img d2.img d3.img
obr policy tick d0.img d1.img d2.img d3.img
obr rescue --out recovered.img d1.img d2.img d3.img
obr soak-test --cycles 10 --markdown

# 9. Serve over RFC 3720 iSCSI (pool or per-dataset LUN!), R/W NBD, Share Configs & Benchmark
obr serve-iscsi --addr 127.0.0.1:3260 --iqn iqn.2026-01.org.opendrobo:db --dataset db-prod d0.img d1.img d2.img d3.img
obr serve-nbd --addr 127.0.0.1:10810 --export obr2 d0.img d1.img d2.img d3.img
obr share-config --protocol nfs --name media --path /mnt/obr2 --network 10.0.0.0/24
obr bench
```

---

## Related Documentation
- [**`OBR2` Hub & 3-Tier Overview (`beyondraid/open_beyondraid/OBR2/README.md`)**](../../beyondraid/open_beyondraid/OBR2/README.md)
- [**Rust `openbeyondraid` Crate (`rust/openbeyondraid/README.md`)**](../../rust/openbeyondraid/README.md)
- [**How Drobo Hardware & BeyondRAID Actually Work (`how-drobo-and-beyondraid-work.md`)**](how-drobo-and-beyondraid-work.md)
- [**`OpenBeyondRAID v1` Specification (`open-beyondraid-v1-spec.md`)**](open-beyondraid-v1-spec.md)
- [**Why Legacy BeyondRAID Capped at 2 Drive Failures (`why-two-drive-redundancy-limit.md`)**](why-two-drive-redundancy-limit.md)
