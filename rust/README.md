# OpenDroboProject Rust Workspace (`rust/`)

> **Original Author & Creator:** This entire Rust workspace (`openbeyondraid`, `opendrobo-proto`, `opendrobo-daemon`, and `opendrobo-app`) was designed, architected, and contributed by **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** in [PR #8](https://github.com/Acbace25/OpenDroboProject/pull/8). All ongoing maintenance, cross-platform builds, and feature work build upon Rico's foundation — please always retain this attribution!

## Workspace Crates

| Crate | Purpose | Docs |
|---|---|---|
| **`openbeyondraid`** | Native Rust byte-compatible `OBR1` + next-gen `OBR2` (`13.8 GB/s` CRC32C, `6.4 GB/s` SIMD `GF(2^8)`, configurable `t = 1..=4` Cauchy RS `SDR`/`DDR`/`TDR`/`QDR`, `zstd` CoW metadata, R/W NBD & `ublk`) | [`rust/openbeyondraid/README.md`](openbeyondraid/README.md) |
| **`opendrobo-proto`** | Shared wire types, health verdicts, bay snapshots & action protocol between daemon and app | `rust/opendrobo-proto/src/` |
| **`opendrobo-daemon`** | Hardened HTTP/JSON daemon (bearer auth, CSRF & slow-drip deadlines) + compile-time strictly read-only Linux `SG_IO` Drobo 5D Mode Page `0x3A`/`0x35` telemetry provider (`O_RDONLY` only) | [`rust/opendrobo-daemon/README.md`](opendrobo-daemon/README.md) |
| **`opendrobo-app`** | Native GPUI (`0.2.2`) Hardware Bench desktop app (11 themes, macOS Keychain Tailscale auth, local `OBR1`/`OBR2` + remote 5D streaming) | [`rust/opendrobo-app/README.md`](opendrobo-app/README.md) |

## Quick Test

```bash
cd rust
cargo test --workspace
```
