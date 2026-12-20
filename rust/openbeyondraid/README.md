# `openbeyondraid` — Rust `OBR1` + `OBR2` Storage Engine

> **Original Author & Creator:** Designed, architected, and built by **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** in [PR #8](https://github.com/Acbace25/OpenDroboProject/pull/8). All future work under `rust/openbeyondraid/` builds upon Rico's original implementation — please retain this credit!

Clean-room native Rust implementation of **OpenBeyondRAID v1 (`OBR1`)** (100% byte-compatible with `beyondraid/open_beyondraid/`) and **OpenBeyondRAID v2 (`OBR2`)**, solving the three ceilings noted in `ROADMAP.md`:

1. **Multi-gigabit throughput:** Hardware `CRC32C` (`SSE4.2` / `ARMv8 CRC`) + runtime-detected x86_64 `SSSE3` (`PSHUFB`) `GF(2^8)` SIMD parity + positional `pread`/`pwrite`.
2. **Compressed CoW metadata (far beyond OBR1's 64 KiB JSON cap):** `OBR2` stores compact binary stripe records compressed with `zstd` inside a 2-level Copy-on-Write replicated metadata tree (`4 KiB Root Superblock` → `Replicated Manifest Chunk` → `Replicated Metadata Chunks`), tolerating up to `t` failed or bit-rotted drives even for metadata. *(Current single-chunk manifest holds ~136 metadata pages at 4 KiB blocks / ~550 KiB compressed map, scaling quadratically with larger block sizes such as 64 KiB; multi-chunk manifests are planned for future multi-terabyte pools.)*
3. **Configurable `t = 1..=4` redundancy (`SDR`, `DDR`, `TDR`, `QDR`):** Systematic `GF(2^8)` Cauchy Reed-Solomon surviving up to 4 simultaneous drive failures, with atomic single-generation `relayout_redundancy(1..=4)`.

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
# Run all unit, Python<->Rust OBR1 interop, OBR2 t=1..=4, 150-cycle chaos, NBD & ublk tests
cargo test --release

# Run the built-in performance & 10,000-stripe scalability benchmark
cargo run --release --bin obr -- bench

# CLI examples (file-backed images only — never point at live production disks!)
cargo run --release --bin obr -- create --format obr2 --redundancy 3 d0.img d1.img d2.img d3.img d4.img d5.img d6.img d7.img
cargo run --release --bin obr -- inspect d0.img d1.img d2.img d3.img d4.img
cargo run --release --bin obr -- serve-nbd --addr 127.0.0.1:10810 --export obr2 d0.img d1.img d2.img d3.img d4.img
```

## Module Map

- `src/parity.rs` — Hardware `CRC32C`, `SSSE3` `PSHUFB` `GF(2^8)` multiply-add, `OBR1` RS `P+Q`, `OBR2` Cauchy RS (`t = 1..=4`).
- `src/disk.rs` — Positional `pread`/`pwrite`, advisory `flock` with explicit `Drop` unlock, `(dev, ino)` deduplication, deterministic `WriteHook` power-cut injection.
- `src/obr1.rs` — Byte-compatible `OBR1` (`OBR1DISK`, `OBR1SB01`/`OBR1SB00`, split-brain detection, fencing, atomic SDR↔DDR relayout).
- `src/obr2.rs` — Scalable `OBR2` (`OBR2DISK`, 4 KiB `OBR2SB01` root superblocks, replicated zstd CoW metadata, `t = 1..=4`, `SlotAllocator`).
- `src/nbd.rs` — Fixed-newstyle R/W NBD server over any `BlockPool`.
- `src/ublk.rs` — Pure-Rust `ublk` geometry & command dispatcher over any `BlockPool` (user-space protocol layer; kernel device io_uring loop is out of scope for this crate).
- **Platform note:** `openbeyondraid` uses Unix positional I/O (`pread`/`pwrite`) and `flock` and currently targets Linux and macOS.
- `src/bin/obr.rs` — CLI & benchmark harness.
- `tests/integration.rs` — Bidirectional Python↔Rust `OBR1` interop, 32 torn-header boundaries, 8-bay TDR (3 failures), 12-bay QDR (4 failures), 5,000-stripe metadata scale, 150-cycle `OBR2` power-cut chaos, and NBD/`ublk` roundtrips.
