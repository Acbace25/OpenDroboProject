# `opendrobo-app` — OpenDrobo Hardware Bench (GPUI + Local & Remote `OBR1`/`OBR2`)

Native GPUI (`0.2.2`) desktop application built from the winning **Variant A ("Hardware Bench")** prototype, wired to both local [`openbeyondraid`](../openbeyondraid) pools and remote [`opendrobo-daemon`](../opendrobo-daemon) hosts over Tailscale.

> The original three throwaway UI variants (`A`, `B`, `C`) and prototype switcher remain preserved on branch `prototype/gpui-3-variants`.

## Modes

### 1. Local Live Sandbox (default)
```bash
cd rust && cargo run -p opendrobo-app
```
Initializes four safe file-backed pools in `/tmp/opendrobo-live-bench` (never touches `/dev/*` or `/mnt/*`): **Studio** (`OBR2` 5-bay DDR with empty Bay 4), **Vault** (`OBR2` 8-bay TDR), **Gen3** (`OBR1` 4-bay SDR), and **Archive RO** (`OBR1` 5-bay Strict Read-Only).

### 2. Remote Host Over Tailscale (`opendrobo-daemon`)
On `basement2` (bound strictly to its Tailscale IP with a bearer token):
```bash
cd rust && cargo run -p opendrobo-daemon -- \
  --bind <basement2-tailscale-ip>:9085 \
  --token "<your-secret-token>"
```
On your MacBook / Mac mini:
```bash
cd rust && cargo run -p opendrobo-app -- \
  --remote http://<basement2-tailscale-ip>:9085 \
  --token "<your-secret-token>"
```
(Or set `OPENDROBO_REMOTE` and `OPENDROBO_TOKEN` in your environment.)

### 3. Open Existing Local Disk Images
```bash
cd rust && cargo run -p opendrobo-app -- --open d0.img --open d1.img --open d2.img --read-only
```

## Testing

```bash
cd rust && cargo test --workspace
```
Runs all `openbeyondraid` engine tests, `opendrobo-daemon` HTTP/auth/action integration tests, and `opendrobo-app` remote store tests without requiring GUI system libraries.
