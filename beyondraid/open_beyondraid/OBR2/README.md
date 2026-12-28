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
- [**`rust/openbeyondraid/`**](../../../rust/openbeyondraid/README.md) — Native Rust `OBR1` (100% byte-compatible with Python `OBR1`!) + scalable `OBR2` (`t = 1..=4` `SDR`/`DDR`/`TDR`/`QDR`, `OBR2MDIR` multi-level manifests, Linux/macOS/Windows positional I/O & locking, R/W NBD & `ublk`, `obr` CLI).
- **`rust/opendrobo-proto/`** — Shared protocol & snapshot types.
- **`rust/opendrobo-daemon/`** — Hardened HTTP/JSON daemon + compile-time strictly read-only Linux `SG_IO` Drobo 5D Mode Page `0x3A`/`0x35` telemetry provider.
- [**`rust/opendrobo-app/`**](../../../rust/opendrobo-app/README.md) — Native GPUI Hardware Bench desktop app (11 themes, macOS Apple Silicon/Intel `.app` + Linux `x86_64` builds).

## Related Architecture Reading
- [**`OpenBeyondRAID v2` (`OBR2`) Formal Specification (`docs/beyondraid/open-beyondraid-v2-spec.md`)**](../../../docs/beyondraid/open-beyondraid-v2-spec.md) 🆕 — Byte-exact `OBR2DISK`/`OBR2SB01`/`OBR2MFST`/`OBR2MDIR`/`OBR2META`/`OBR2MET2` binary layouts, Cauchy RS `GF(2^8)` math, CoW publish/quorum/fencing, graceful `evacuate_disk()`, and full `obr` CLI reference!
- [**How Drobo Hardware & BeyondRAID Actually Work (Principle vs. Practice → `OBR1` → `OBR2`)**](../../../docs/beyondraid/how-drobo-and-beyondraid-work.md)
- [**Why Legacy BeyondRAID Capped at 2 Drive Failures (`docs/beyondraid/why-two-drive-redundancy-limit.md`)**](../../../docs/beyondraid/why-two-drive-redundancy-limit.md)
- [**`OpenBeyondRAID v1` Specification (`docs/beyondraid/open-beyondraid-v1-spec.md`)**](../../../docs/beyondraid/open-beyondraid-v1-spec.md)
