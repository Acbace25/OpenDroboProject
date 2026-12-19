# `opendrobo-app` — OpenDrobo Hardware Bench (GPUI + Local & Remote `OBR1`/`OBR2`)

Native GPUI (`0.2.2`) desktop application built from the winning **Variant A ("Hardware Bench")** prototype, wired to both local [`openbeyondraid`](../openbeyondraid) pools and remote [`opendrobo-daemon`](../opendrobo-daemon) hosts over Tailscale.

> The original three throwaway UI variants (`A`, `B`, `C`) and prototype switcher remain preserved on branch `prototype/gpui-3-variants`.

## Screenshots

![Physical Drobo 5D strictly read-only telemetry over Tailscale (Catppuccin Mocha)](docs/drobo-5d-readonly-mocha.png)

![8-bay OBR2 Triple-Disk Redundancy pool with theme switcher (Catppuccin Latte)](docs/vault-8bay-obr2-latte-themes.png)

## Modes

### 1. Local Live Sandbox (default)
```bash
cd rust && cargo run -p opendrobo-app
```
Initializes four safe file-backed pools in `~/.local/state/opendrobo-app-bench` (mode `0700`, never touches `/dev/*` or `/mnt/*`): **Studio** (`OBR2` 5-bay DDR with empty Bay 4), **Vault** (`OBR2` 8-bay TDR), **Gen3** (`OBR1` 4-bay SDR), and **Archive RO** (`OBR1` 5-bay Strict Read-Only).

### 2. Remote Host Over Tailscale (`opendrobo-daemon`)
On `basement2` (bound strictly to its Tailscale IP with a bearer token):
```bash
cd rust && cargo run -p opendrobo-daemon -- \
  --bind <basement2-tailscale-ip>:9085 \
  --token "<your-secret-token>"
```
Attach a physical Linux Drobo DAS strictly read-only (`O_RDONLY` + `SG_IO` `INQUIRY` / `MODE SENSE 0x3A` only — zero write/reset SCSI opcodes exist in the binary):
```bash
# Auto-discover Drobo /dev/sg* via sysfs (strictly read-only):
cd rust && cargo run -p opendrobo-daemon -- \
  --bind <basement2-tailscale-ip>:9085 \
  --token "<your-secret-token>" \
  --discover-das

# Or attach an explicit /dev/sgX node (add --no-sandbox to hide simulated pools):
cd rust && cargo run -p opendrobo-daemon -- \
  --bind <basement2-tailscale-ip>:9085 \
  --token "<your-secret-token>" \
  --drobo-sg /dev/sg2 --no-sandbox

# Offline simulated Drobo 5D Mode Page 0x3A responder (touches no hardware):
cd rust && cargo run -p opendrobo-daemon -- --demo-5d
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

### 4. Color Themes & Seamless Titlebar
The window uses a custom theme-matched titlebar (`appears_transparent` on macOS/Windows) with a built-in theme switcher (persisted in `~/.config/opendrobo/theme`). Included themes:
- **Catppuccin:** `catppuccin-mocha`, `catppuccin-macchiato`, `catppuccin-frappe`, `catppuccin-latte`
- **Zed Classics:** `one-dark`, `one-light`, `gruvbox-dark`, `tokyo-night`, `solarized-dark`, `rose-pine`
- **Studio:** `hardware-bench` (default)

Override via CLI (`--theme catppuccin-mocha`, `--list-themes`) or `OPENDROBO_THEME`.

## Testing

```bash
cd rust && cargo test --workspace
```
Runs all `openbeyondraid` engine tests, `opendrobo-daemon` HTTP/auth/action integration tests, and `opendrobo-app` remote store tests without requiring GUI system libraries.
