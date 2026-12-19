# `opendrobo-app` — OpenDrobo Hardware Bench (GPUI + Live Rust `OBR1`/`OBR2`)

Native GPUI (`0.2.2`) desktop application built from the winning **Variant A ("Hardware Bench")** prototype and wired directly into the live Rust [`openbeyondraid`](../openbeyondraid) storage engine.

> The original three throwaway UI variants (`A`, `B`, `C`) and prototype switcher remain preserved on branch `prototype/gpui-3-variants`.

## What It Runs Live

On startup, `opendrobo-app` initializes four safe, file-backed disk pools in a local sandbox directory (default `/tmp/opendrobo-live-bench`, never touching `/dev/*` or `/mnt/*`):

1. **Studio (`Drobo 5N2`, 5-bay `OBR2` DDR `t=2`)** — 4 filled mixed-size `.img` drives + 1 empty bay (`Bay 4`) ready for live `add_disk()` online expansion.
2. **Vault (`Drobo B810n`, 8-bay `OBR2` TDR `t=3`)** — 8 mixed-size `.img` drives running live 3-drive Cauchy Reed-Solomon; pull up to 3 bays simultaneously and verify every stripe survives.
3. **Gen3 (`Drobo Gen3`, 4-bay `OBR1` SDR `t=1`)** — 100% byte-compatible with Python `beyondraid.open_beyondraid`.
4. **Archive RO (`Drobo 5N`, 5-bay `OBR1` Strict Read-Only)** — opened via `Obr1OpenOptions::read_only()`, rejecting every write both in the UI and inside the storage engine.

Every latch and bench button executes real `Obr1Pool` / `Obr2Pool` I/O on disk: `PULL` / `INSERT` (degraded reopen + parity verify + CoW rebuild), `Bit-rot test` (flips real bytes on disk + live `CRC32C` detection), `Scrub & self-heal`, `Write +4 stripes`, `TRIM`, `Add bay`, and atomic single-generation `Live relayout` (`SDR` / `DDR` / `TDR` / `QDR`).

## Running

```bash
# Run pure-Rust storage & live controller tests (no GUI libs needed)
cd rust && cargo test --workspace

# Run the native GPUI app (macOS compiles directly against Metal)
cd rust && cargo run -p opendrobo-app

# Or open your own OBR1/OBR2 image files directly
cd rust && cargo run -p opendrobo-app -- --open d0.img --open d1.img --open d2.img --read-only
```

On headless Ubuntu/Debian (`basement2`), linking the GPUI binary requires `libxcb1-dev`, `libxkbcommon-dev`, `libxkbcommon-x11-dev` (and `mesa-vulkan-drivers` at runtime). Keep `rust/Cargo.lock` intact (do not `cargo update`) so `gpui 0.2.2`'s `xattr`/`libc` pin stays compatible.
