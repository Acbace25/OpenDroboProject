# OpenBeyondRAID v2 (`OBR2` — `beyondraid/open_beyondraid/OBR2/`)

> **Original Author & Creator of the Native Rust Workspace:** Designed, architected, and contributed by **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** in [PR #8](https://github.com/Acbace25/OpenDroboProject/pull/8). All ongoing development under `rust/` builds directly upon Rico's foundation — please always retain this attribution!

## How the 3 BeyondRAID Tiers Fit Together

OpenDroboProject intentionally separates the **three storage specifications** so each one has one clear purpose:

| Tier & Location | What It Is | Target & Safety Label |
|---|---|---|
| **1. Original Legacy BeyondRAID** ([`beyondraid/recovery/`](../../recovery/README.md)) | Clean-room, hardware-free reader for **real physical Drobo disk packs** (`DIS v19`, `RMMD`, `ZoneTabl`, `CATLooku`, `HStripe`, `DRStripe` RDP, `ext4`/`NTFS`/`HFS+`/`exFAT`) | ✅ **Production-Trusted, Strictly Read-Only** (`91/91` live hardware SHA-256 verified) |
| **2. `OpenBeyondRAID v1` (`OBR1`)** ([`beyondraid/open_beyondraid/`](../README.md)) | Our **open-source clean-room answer to classic BeyondRAID** in zero-dependency Python 3 (mixed drive sizes, SDR/DDR `P+Q`, `CRC32C` self-healing, A/B CoW `OBR1SB01` superblocks, R/W NBD) — also byte-compatibly readable & writable by Rust `OBR2`! | 🧪 **Reference Spec & Virtual Drobo Playground** (`250`-cycle crash-tested) |
| **3. `OpenBeyondRAID v2` (`OBR2` — [`rust/`](../../../rust/README.md))** | **Our own next-generation take on how BeyondRAID *should* be built today** — native Rust engine solving every legacy ceiling (`13.8 GB/s` hardware `CRC32C`, `6.4 GB/s` `SSSE3` SIMD `GF(2^8)`, **configurable `t = 1..=4` Cauchy RS surviving up to 4 dead drives**, `zstd`-compressed CoW metadata trees with multi-level **`OBR2MDIR`** manifests scaling past `>100 TB`, Linux/macOS/Windows positional I/O, systemd daemon, R/W NBD + `ublk`, live expand/shrink/replace/scrub/snapshots/profiles, plus the strictly read-only 5D daemon & native GPUI Hardware Bench app!) | 🔬 **High-Performance Native Engine** *(write paths labeled Lab / Research Preview until multi-TB soak testing completes!)* |

---

## What's Inside `rust/`

- [**`rust/README.md`**](../../../rust/README.md) — Workspace overview (`cargo test --workspace`).
- [**`rust/openbeyondraid/`**](../../../rust/openbeyondraid/README.md) — Native Rust `OBR1` (100% byte-compatible with Python `OBR1`!) + scalable `OBR2` (`t = 1..=4` `SDR`/`DDR`/`TDR`/`QDR`, `OBR2MDIR` multi-level manifests, Linux/macOS/Windows positional I/O & locking, R/W NBD, RFC 3720 iSCSI, `ublk`, and `obr` CLI).
- **`rust/opendrobo-proto/`** — Shared protocol & snapshot types.
- **`rust/opendrobo-daemon/`** — Hardened HTTP/JSON daemon + Prometheus `/metrics` + embedded OBR2 Web UI (`GET /`) + compile-time strictly read-only Linux `SG_IO` Drobo 5D Mode Page `0x3A`/`0x35` telemetry provider.
- [**`rust/opendrobo-app/`**](../../../rust/opendrobo-app/README.md) — Native GPUI Hardware Bench desktop app (11 themes, macOS Apple Silicon/Intel `.app` + Linux `x86_64` builds).

## Full `OBR2` Storage Platform Feature Set

| # | Capability | Implementation & `obr` CLI |
|---|---|---|
| 1 | **Native CoW Snapshots, Clones, Rollback & Diff** | Zero-copy `OBR2MET2` bookmarks preserving auth tags & compression metadata (`obr snapshot create\|list\|diff\|rollback\|clone\|delete`). |
| 2 | **Native Pool-Level Encryption at Rest (AEAD)** | Hardware-accelerated `AES-256-GCM` & `ChaCha20-Poly1305` (`ring`), `PBKDF2-HMAC-SHA256` / 256-bit keyfile, fail-closed `OBR2_FLAG_ENCRYPTED`, O(1) KEK rotation (`obr create --encrypt ...`, `obr crypto status\|rotate-key`). |
| 3 | **Native `send` / `receive` Replication** | Self-describing `OBR2SEND` v1 full & incremental snapshot streams with per-record `CRC32C`, whole-stream `SHA-256`, and cross-geometry / cross-redundancy support (`obr send`, `obr receive`). |
| 4 | **Tiered Storage & SSD Caching** | Per-disk `CapacityHdd` / `FastSsd` / `ReadCache` / `WriteLog` tiers, `LunIntent`-aware placement preserving `t`-disk fault isolation, plus live `promote`/`evict` (`obr tier set\|status\|promote\|evict`). |
| 5 | **Transparent Compression & Opt-In Deduplication** | Pre-encryption `zstd` (`zstd-fast` / `zstd-balanced` / `zstd-max`) with automatic incompressible skip + opt-in `SHA-256` CoW deduplication (`obr compression`, `obr dedup`). |
| 6 | **Automated Hot-Spare Auto-Heal & Live Hot-Replace** | Standby auto-promotion across all missing drives (`obr spare auto-heal`) + zero-degradation proactive swap of aging drives (`obr hot-replace`). |
| 7 | **CLI + REST API + Prometheus + Embedded Web UI** | Full `obr` JSON CLI, authenticated `/api/v1/obr2/{status,plan,optimize,snapshots,tiers,services,telemetry}` REST API, OpenMetrics `GET /metrics`, and zero-dependency Management Web UI at `GET /`. |
| 8 | **Multi-Threaded Parity (`rayon`), I/O Tuning & Telemetry** | Multi-core Cauchy RS encode/recover, persistent `IoSchedulerConfig`, live IOPS + p50/p95/p99 latency telemetry, and mixed-workload benchmark (`obr perf stats\|bench\|tune`). |
| 9 | **Standard Network Block & File Interfaces + HA Fencing** | Pure-Rust RFC 3720 **iSCSI Target** (`obr serve-iscsi`, Login/Discovery/SBC-3 READ/WRITE/UNMAP + SCSI-3 **Persistent Reservations `PR-IN`/`PR-OUT`** multipath fencing + per-dataset LUN export), R/W **NBD** (`obr serve-nbd`), Linux `ublk`, plus NFSv4 `/etc/exports` & Samba SMB3 `smb.conf` generator (`obr share-config`). |
| 10 | **ZFS-Style Independent Datasets & Virtual Volumes** | Independent logical namespaces inside one unified pool with per-dataset redundancy (`t=1..4`), compression, checksum mode, **quotas/refquotas/reservations**, per-dataset snapshots, **recursive snapshots**, **writable zero-copy clones**, QoS priority, and `DatasetBlockPool` iSCSI/NBD export (`obr dataset`, `obr snapshot-recursive`). |
| 11 | **Adaptive ARC Read Cache + Write-Intent Bitmap (`WIB`) + SLOG/BBU Policy** | Megiddo-Modha in-memory **ARC** (`T1`/`T2`/`B1`/`B2`), offline-disk **Write-Intent Bitmap** for instant dirty-only re-silvering (`obr wib-resilver`), and explicit `WriteCachePolicy` (`strict-fsync` / `slog-accelerated` / `battery-backed`). |
| 12 | **Adaptive Wide-Stripe Coalescing + `SHA-256` Checksums + Physical TRIM** | Sequential aligned writes auto-coalesce into wide `CauchyRs(k, t)` stripes while random 4 KiB writes stay `k=1` Mirrors (`obr adaptive`), configurable `CRC32C` vs. cryptographic `SHA-256` checksums (`obr checksum`), and `FALLOC_FL_PUNCH_HOLE` physical member TRIM (`obr trim`). |
| 13 | **Multi-Vdev Topologies, Declarative `obr apply`, SMART Predictive Health, Autonomous Policy & Forensic `obr rescue`** | Named `VdevGroup` topologies (`obr vdev`), desired-state convergence (`obr apply -f spec.json`), host SMART predictive failure analytics (`obr smart`), autonomous policy ticks (`obr policy`), strictly read-only partial-pool extractor (`obr rescue`), and automated chaos/power-fail proof runner (`obr soak-test --markdown`). |
| 14 | **Btrfs-Class Operational Suite (`src/btrfs_ops.rs`)** | **Per-dataset full & incremental `send`/`receive`** (`obr dataset send\|receive`), **CoW defragmentation + retroactive live re-compression + wide-stripe coalescing** (`obr defrag --recompress --coalesce-wide`), **out-of-band `SHA-256` deduplication sweep** (`obr dedup sweep` — zero write-path overhead, works on encrypted pools!), **filtered/capped balance** (`obr rebalance --overloaded-pct N --max-stripes M`), **server-side O(1) `reflink`** (`obr reflink` within/across datasets & root), and **`btrfs fi usage`-style space & fragmentation breakdown** (`obr usage`, `/api/v1/obr2/{usage,defrag,dedup/sweep}`, Prometheus `obr2_pool_fragmentation_percent_x10`). |

## How `OBR2` Compares to ZFS & Btrfs Today

| Capability | `OBR2` (Native Rust) | ZFS | Btrfs |
|---|---|---|---|
| **Max Simultaneous Failures (`t`)** | **`t = 1..=4` (`SDR`/`DDR`/`TDR`/`QDR`)** Cauchy RS | RAID-Z1..Z3 (`t = 1..=3`) | RAID 5/6 (`t = 1..=2`, write-hole caveats) |
| **Arbitrary Mixed Drive Sizes** | **Native first-class** (zone/chunk weighted allocator) | Limited (vdev min-disk ceiling) | Good (chunk allocator) |
| **Online Expand, Shrink & Redundancy Relayout** | **All 3 online** (`expand`, `shrink`/`evacuate`, `t = 1↔4` atomic relayout) | Expand yes; shrink/relayout limited | Expand/shrink/balance yes |
| **Native AEAD Encryption at Rest** | **Built-in `AES-256-GCM` & `ChaCha20-Poly1305`** + O(1) key rotation | Built-in (`AES-GCM` / `CCM`) | External (`dm-crypt`/`fscrypt`) |
| **Independent Datasets, Quotas, Clones & Recursive Snapshots** | **Built-in** (`quota`, `refquota`, `reservation`, writable clones, recursive snaps) | Built-in (gold standard) | Subvolumes + qgroups |
| **Full & Incremental `send` / `receive`** | **Pool + Per-Dataset** (`OBR2SEND` v1, cross-geometry/redundancy) | Built-in (`zfs send\|recv`) | Built-in (`btrfs send\|receive`) |
| **Transparent Compression & Dedup** | **`zstd` (fast/balanced/max) + inline OR out-of-band `dedup sweep`** + retroactive `defrag --recompress` | `lz4`/`zstd` + inline dedup | `zlib`/`lzo`/`zstd` + offline `bees`/`duperemove` + `defrag -c` |
| **O(1) Reflink, Filtered Balance & `fi usage`** | **Built-in** (`obr reflink`, `obr rebalance --overloaded-pct`, `obr usage`) | Block cloning (`BRT`) | Native (`cp --reflink`, `balance -dusage`, `fi usage`) |
| **ARC Cache, WIB Fast Re-Silver & SLOG/BBU Policy** | **Built-in** (Megiddo-Modha ARC + WIB + `StrictFsync`/`Slog`/`BBU`) | Built-in (ARC/L2ARC/ZIL) | OS page cache |
| **Cross-Platform Support** | **Linux, macOS & Windows** (single Rust binary + iSCSI/NBD/REST/Web UI) | Linux, FreeBSD, macOS (OpenZFS) | Linux primary |
| **Architecture Layer & Maturity** | **Block/Volume Storage Platform** (*Lab / Research Preview — keep backups!*) | Battle-tested integrated FS | Mature Linux integrated FS |

## Related Architecture Reading
- [**`OpenBeyondRAID v2` (`OBR2`) Formal Specification (`docs/beyondraid/open-beyondraid-v2-spec.md`)**](../../../docs/beyondraid/open-beyondraid-v2-spec.md) 🆕 — Byte-exact `OBR2DISK`/`OBR2SB01`/`OBR2MFST`/`OBR2MDIR`/`OBR2META`/`OBR2MET2` binary layouts, Cauchy RS `GF(2^8)` math, CoW publish/quorum/fencing, graceful `evacuate_disk()`, and full `obr` CLI reference!
- [**How Drobo Hardware & BeyondRAID Actually Work (Principle vs. Practice → `OBR1` → `OBR2`)**](../../../docs/beyondraid/how-drobo-and-beyondraid-work.md)
- [**Why Legacy BeyondRAID Capped at 2 Drive Failures (`docs/beyondraid/why-two-drive-redundancy-limit.md`)**](../../../docs/beyondraid/why-two-drive-redundancy-limit.md)
- [**`OpenBeyondRAID v1` Specification (`docs/beyondraid/open-beyondraid-v1-spec.md`)**](../../../docs/beyondraid/open-beyondraid-v1-spec.md)
