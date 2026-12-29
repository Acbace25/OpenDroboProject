# `openbeyondraid` — Rust `OBR1` + `OBR2` Storage Platform

> **Original Author & Creator:** Designed, architected, and built by **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** in [PR #8](https://github.com/Acbace25/OpenDroboProject/pull/8) (with `OBR2MDIR` multi-level manifests in [PR #15](https://github.com/Acbace25/OpenDroboProject/pull/15) and native Windows I/O in [PR #16](https://github.com/Acbace25/OpenDroboProject/pull/16)). All ongoing work under `rust/openbeyondraid/` builds upon Rico's foundation — please retain this credit!

Clean-room native Rust implementation of **OpenBeyondRAID v1 (`OBR1`)** (100% byte-compatible with `beyondraid/open_beyondraid/`) and **OpenBeyondRAID v2 (`OBR2`)**, combining BeyondRAID's mixed-drive ergonomics with ZFS/Btrfs-class data management across **Linux, macOS, and Windows**:

1. **Multi-gigabit throughput:** Hardware `CRC32C` (`SSE4.2` / `ARMv8 CRC`) + runtime-detected x86_64 `SSSE3` (`PSHUFB`) `GF(2^8)` SIMD parity + multi-threaded `rayon` Cauchy RS + cross-platform positional I/O (`pread`/`pwrite` on Unix, `seek_read`/`seek_write` on Windows).
2. **Compressed CoW metadata (far beyond OBR1's 64 KiB JSON cap):** `OBR2` stores compact binary stripe records compressed with `zstd` inside a Copy-on-Write replicated metadata tree (`4 KiB Root Superblock` → `OBR2MFST` / multi-level `OBR2MDIR` up to 4 levels & 8 MiB → `OBR2META`/`OBR2MET2` chunks), tolerating up to `t` failed or bit-rotted drives even for metadata.
3. **Configurable `t = 1..=4` redundancy (`SDR`, `DDR`, `TDR`, `QDR`):** Systematic `GF(2^8)` Cauchy Reed-Solomon surviving up to 4 simultaneous drive failures, with atomic single-generation `relayout_redundancy(1..=4)`, live multi-disk `expand` / `shrink`, constrained profile migration, and failed-drive `replace` / hot-spares.
4. **Full ZFS + Btrfs-Class Data Management:** Independent datasets with quotas/refquotas/reservations & writable clones, zero-copy CoW snapshots (rollback, diff, recursive), native `AES-256-GCM` & `ChaCha20-Poly1305` AEAD encryption with O(1) key rotation, full & incremental pool + per-dataset `OBR2SEND` v1 `send`/`receive`, Megiddo-Modha ARC read cache + Write-Intent Bitmap (`WIB`) fast re-silvering, SSD tiering, transparent `zstd` compression, inline + out-of-band `SHA-256` deduplication (`dedup sweep`), CoW defragmentation + live re-compression + adaptive wide-stripe coalescing (`defrag`), filtered/capped balance (`rebalance`), server-side O(1) `reflink`, `btrfs fi usage`-style `usage` reports, multi-vdev topologies, declarative `obr apply`, SMART predictive health, strictly read-only `obr rescue`, R/W NBD, RFC 3720 iSCSI + SCSI-3 Persistent Reservations, and `ublk`.

## Measured Performance (`x86_64`, Single Core, `--release`)

| Operation | Python `OBR1` | Rust `openbeyondraid` | Speedup |
|---|---:|---:|---:|
| **CRC32C** | `6.01 MB/s` | **`13,774 MB/s`** (`13.8 GB/s`) | **2,292×** |
| **OBR1 RS P+Q (4+2)** | `3.58 MB/s` | **`6,427 MB/s`** (`6.4 GB/s`) | **1,795×** |
| **OBR2 Cauchy TDR (5+3, 3-drive parity)** | — | **`3,515 MB/s`** (`3.5 GB/s`) | New |
| **OBR2 TDR 3-drive simultaneous recovery** | — | **`1,492 MB/s`** (`1.5 GB/s`) | New |
| **10,000-stripe CoW commit / reopen** | *(exceeds 64 KiB JSON cap)* | **`54.2 ms` / `2.36 ms`** (`37.1 KiB`, `3.7 B/stripe`) | Scalable |

## Quick Start

```bash
# Run all unit, Python<->Rust OBR1 interop, OBR2 t=1..=4, encryption, send/receive,
# datasets, ARC/WIB, btrfs_ops, 150-cycle chaos, iSCSI, NBD & ublk tests
cargo test --release --locked

# Run the built-in performance & 10,000-stripe scalability benchmark
cargo run --release --bin obr -- bench

# CLI examples (file-backed images only — never point at live production disks!)
cargo run --release --bin obr -- create --format obr2 --redundancy 3 d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
cargo run --release --bin obr -- usage d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
cargo run --release --bin obr -- defrag --recompress --coalesce-wide d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
cargo run --release --bin obr -- dedup sweep d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
cargo run --release --bin obr -- serve-iscsi --addr 127.0.0.1:3260 --iqn iqn.2026-01.org.opendrobo:pool d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
```

## Module Map

- `src/parity.rs` — Hardware `CRC32C`, `SSSE3` `PSHUFB` `GF(2^8)` multiply-add, `OBR1` RS `P+Q`, `OBR2` Cauchy RS (`t = 1..=4`).
- `src/disk.rs` — Cross-platform positional I/O (`pread`/`pwrite` + `flock` on Linux/macOS; `seek_read`/`seek_write` + `LockFileEx` + `GetFileInformationByHandle` on Windows), Linux `fallocate(FALLOC_FL_PUNCH_HOLE)` physical TRIM, and deterministic `WriteHook` power-cut injection.
- `src/obr1.rs` — Byte-compatible `OBR1` (`OBR1DISK`, `OBR1SB01`/`OBR1SB00`, split-brain detection, fencing, atomic SDR↔DDR relayout).
- `src/obr2.rs` — Scalable `OBR2` core (`OBR2DISK`, 4 KiB `OBR2SB01`, `OBR2MFST`/`OBR2MDIR` multi-level manifests, `OBR2META`/`OBR2MET2`, `t = 1..=4`, adaptive wide-stripe coalescing, `SHA-256`/AEAD/compression/dedup pipeline, `SlotAllocator`).
- `src/obr2_ops.rs` — Lifecycle operations: `expand`, `shrink`/`evacuate`, constrained profile migration & pinning, `replace`, hot-spares & auto-heal, `scrub_detailed`, CoW snapshots/rollback/diff/clone, SSD tiers, `freeze`/`thaw`, membership maps, `migrate-obr1`, `migrate-block-size`, ARC/WIB/TRIM/vdev/policy hooks.
- `src/crypto.rs` — Native `AES-256-GCM` & `ChaCha20-Poly1305` AEAD encryption (`ring`), `PBKDF2-HMAC-SHA256` KEK wrapping, fail-closed `OBR2_FLAG_ENCRYPTED`, O(1) key rotation.
- `src/replication.rs` — `OBR2SEND` v1 full & incremental pool snapshot `send`/`receive` with per-record `CRC32C` + whole-stream `SHA-256`.
- `src/datasets.rs` — ZFS-style independent virtual volumes (`Obr2Dataset`): per-dataset redundancy/compression/checksums, `quota`/`refquota`/`reservation`, per-dataset + recursive snapshots, writable clones, QoS priority, `DatasetBlockPool` adapter.
- `src/cache.rs` — Megiddo-Modha adaptive `ArcReadCache` (`T1`/`T2`/`B1`/`B2`), `WriteIntentBitmap` (`WIB`) dirty-only re-silvering, and `WriteCachePolicy` (`StrictFsync` / `SlogAccelerated` / `BatteryBackedWriteBack`).
- `src/topology.rs` — Nested `VdevGroup` topologies, declarative `apply_declarative_spec()`, strictly read-only `forensic_rescue_pool()`, and SCSI-3 Persistent Reservation `ReservationManager` (HA multipath fencing).
- `src/policy.rs` — Autonomous `run_policy_tick()`, host `smartctl` predictive failure analytics, and automated chaos/power-fail `run_soak_chaos_suite()`.
- `src/btrfs_ops.rs` — Btrfs-class operations: per-dataset full/incremental `send`/`receive`, CoW `defragment_pool()` (with retroactive re-compression & wide-stripe coalescing), out-of-band `dedup_sweep()`, filtered/capped `rebalance_filtered()`, server-side O(1) `reflink_copy_range()`, and `btrfs fi usage`-style `space_usage_report()`.
- `src/perf.rs` — Multi-threaded `rayon` Cauchy RS encode/recover, persistent `IoSchedulerConfig`, live IOPS/p50/p95/p99 telemetry, mixed-workload benchmark.
- `src/iscsi.rs` — Pure-Rust RFC 3720 iSCSI target (Login, SendTargets Discovery, SBC-3 READ/WRITE/UNMAP, SCSI-3 Persistent Reservations `PR-IN 0x5E` / `PR-OUT 0x5F`) + NFSv4/SMB3 share config generator.
- `src/nbd.rs` — Fixed-newstyle R/W NBD server over any `BlockPool` (pool or dataset).
- `src/ublk.rs` — Pure-Rust `ublk` geometry & command dispatcher over any `BlockPool`.
- `src/bin/obr.rs` — Full cross-platform JSON CLI & benchmark harness.
- **Platform support:** Fully cross-platform across **Linux, macOS, and Windows** (positional I/O, advisory/Win32 exclusive locking, and unique file identity deduplication on all three OSes; `fallocate` hole-punch TRIM is active on Linux and safely reports `os_supported: false` elsewhere).
- `tests/integration.rs` — Bidirectional Python↔Rust `OBR1` interop, 32 torn-header boundaries, 8-bay TDR, 12-bay QDR, 5,000-stripe metadata scale, 150-cycle power-cut chaos, encryption, replication, datasets, ARC/WIB, multi-vdev/rescue/soak, all 6 `btrfs_ops` features, iSCSI, NBD, and `ublk` end-to-end roundtrips.
