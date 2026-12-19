# OpenDrobo GPUI prototypes (throwaway)

**PROTOTYPE. Not part of any OpenDrobo release, not wired to any real storage.**

Question being answered: *what should an OpenDrobo desktop app look like?*
Three structurally different answers, written in [GPUI](https://www.gpui.rs/)
(Rust), share one in-memory mock and are switched from a floating pill.

Everything runs against `src/model.rs`, a pure-Rust mock. Nothing here opens a
block device, a mount point, a socket or a file, and nothing is saved.

## Run

```sh
cd rust/gpui-prototypes
cargo run                              # opens Variant A
cargo run -- --variant b               # a | b | c
cargo run -- --variant c --pool 2      # start on a given pool (0-4)
cargo run -- --size 1180x760           # start at the minimum window size
```

On machines that manage Rust with `mise`: `mise x rust@1.100.1 -- cargo run`.

Keep the committed `Cargo.lock` (do not `cargo update`): see
[GPUI version](#gpui-version).

### macOS

GPUI renders with Metal and compiles its shaders at build time, so it needs
full Xcode, not only the command line tools:

```sh
xcode-select --install
sudo xcode-select --switch /Applications/Xcode.app/Contents/Developer
cargo run
```

Not run on macOS yet. See [Status](#status).

### Linux

`cargo check` and `cargo test` need nothing beyond a C compiler. Linking and
running the app needs the X11 / xkbcommon development libraries and a Vulkan
driver (Ubuntu 24.04 names):

```sh
sudo apt install libxcb1-dev libxkbcommon-dev libxkbcommon-x11-dev   # link
sudo apt install mesa-vulkan-drivers                                  # run, if no GPU driver is installed
cargo run
```

## Switching variants

The yellow pill at the bottom centre is the prototype switcher, not part of
any design.

| Input | Effect |
|---|---|
| `←` / `→`, or the pill's arrows | previous / next variant (wraps) |
| `1` / `2` / `3`, or the pill's numbered keys | jump to A / B / C |
| `cmd-q` / `ctrl-q` | quit |

Switcher keys stand down while Variant B's command bar has focus, so digits and
arrows typed there are text. The mock state is shared: pull a drive in A and it
is still out in B and C.

## The three variants

| | A: Hardware Bench | B: Command Deck | C: Storage Flow |
|---|---|---|---|
| File | `src/variant_a.rs` | `src/variant_b.rs` | `src/variant_c.rs` |
| Layout | chassis left, inspector right | sidebar, matrix, telemetry split, status bar | one centred column under a mode rail |
| Look | dark, tactile, skeuomorphic | dark, flat, one monospace face | light, serif headlines, lots of air |
| What is on screen first | the front panel and its lights | where every gigabyte goes | one sentence about health |
| Primary affordance | click a bay, work its latch | command bar (`/`) and single keys | one button: the next step |
| Pool switch | tags above the bench | sidebar, `j` / `k` | links in the rail |
| Density | medium | high | low |

**A: Hardware Bench** tests whether a faithful front panel is the right home
screen. Bezels for 4, 5, 8 and 12 bays, bay lights (green, amber, red, off,
blinking green/amber while rebuilding, pulsing with I/O), ten blue capacity
segments, power light, and a latch on every bay that pulls, reinserts,
replaces or adds a drive. The inspector shows the selected bay and an action
bench: scrub, bit-rot test, TRIM, add bay, relayout, live log.

**B: Command Deck** tests whether engineers want a keyboard-first workspace
with no picture of the hardware at all. The centre is a tier capacity matrix:
rows are tiers, columns are member drives, and each cell splits into used,
free and parity, or is marked beyond reach. Below it: usable space at
`t=1..4`, stripe health, metadata (`OBR1` 64 KiB JSON slot against `OBR2`
B-tree), throughput and the event stream.

| Key | Action | Key | Action |
|---|---|---|---|
| `/`, `ctrl-k` | command bar | `s` | scrub & self-heal |
| `j` `k`, `↓` `↑` | pool down / up | `r` | bit-rot on cursor bay |
| `h` `l` | bay cursor | `f` | fail cursor bay |
| `p` | latch: pull / insert / add | `a` | add an 8 TB drive |
| `w` | what-if on cursor bay | `x` | TRIM |
| `[` `]` | relayout down / up | `ctrl-b` | sidebar |

Command bar: `scrub`, `pull 2`, `insert 2`, `fail 0`, `replace 4 16`,
`add 8 3`, `rot 1 4`, `t 3` (or `sdr` `ddr` `tdr` `qdr`), `trim`, `whatif 0`,
`whatif clear`, `pool 2`. `enter` runs, `esc` leaves. Text that is not a
command filters the event stream.

**C: Storage Flow** tests whether a calm, guided app serves people who do not
want a dashboard. Four screens on a segmented rail:

- **Overview**: a health headline and one primary next action.
- **Capacity & What-If**: click drives to fail them and watch survivability
  and redundancy headroom update; preview the same drives at `t=1..4` before
  committing to a relayout.
- **Recovery Browser**: read-only folder tree of a dead chassis' pack with
  SHA-256 verification badges under a strict read-only banner.
- **Lab**: numbered experiments (silent bit-rot then scrub, pull and reinsert,
  grow / reshape / reclaim).

## Mock data

Five pools, chosen so every state is reachable in one click:

| # | Pool | Chassis | Mode | Starts as |
|---|---|---|---|---|
| 0 | Studio | Drobo 5N2, 5-bay, 2+4+4+8+12 TB | `OBR2` DDR | healthy, 3 hidden bad blocks, scrub overdue |
| 1 | Vault | Drobo B810n, 8-bay | `OBR2` TDR | bay 5 rebuilding, bay 2 wearing out |
| 2 | Dead 5N | Drobo 5N, 5-bay | Legacy BeyondRAID, strict read-only | all disks present, ext4 volume to browse |
| 3 | Gen3 | Drobo (Gen3), 4-bay, one bay empty | `OBR1` SDR | 87% full, empty bay light is amber |
| 4 | Rack | Drobo B1200i, 12-bay | `OBR2` QDR | bay 9 pulled |

The Legacy pack is guarded in the model, not in the views:
`OpenDroboPrototypeState::apply` refuses every action that would write to the
pack before it reaches any state, and logs the attempt. The views add the
padlocks. What-if simulation, SHA-256 verification and browsing stay available.

SHA-256 digests are mock values derived from the path, not real hashes.
"Recover" writes nothing.

## Layout of this folder

| File | Contents |
|---|---|
| `src/model.rs` | mock state, mixed-drive tier math for `t=1..4`, actions, guard, command grammar, 41 unit tests |
| `src/lib.rs` | exposes the model as a library, so its tests need no GPUI |
| `src/main.rs` | window, key bindings, mock clock, variant routing, CLI flags |
| `src/switcher.rs` | the floating switcher pill and its actions |
| `src/variant_a.rs`, `variant_b.rs`, `variant_c.rs` | one variant each; they share no layout code |

## GPUI version

`gpui = "=0.2.2"`, the newest `0.2.x` on crates.io. (`0.3.0` was published on
2026-12-09 and is not used here.)

`Cargo.lock` started from the lockfile published inside the `gpui 0.2.2`
crate. A fresh resolution picks `libc 0.2.191`, and `xattr 0.2.3` (pulled in
through `gpui_http_client`) does not compile against it (`libc::ENOATTR` is
gone). With the committed lockfile (`libc 0.2.177`) everything builds on Rust
1.100.1.

## Status

Checked on `basement2` (Ubuntu 24.04, x86_64, Rust 1.100.1 via `mise`) on
2026-12-19. That box has no `pkg-config` and no X11 / xkbcommon `-dev`
packages.

| Command | Result |
|---|---|
| `mise x rust@1.100.1 -- cargo test --locked` | passes: `41 passed; 0 failed` |
| `mise x rust@1.100.1 -- cargo check --locked` | passes, no warnings from this crate |
| `mise x rust@1.100.1 -- cargo clippy --all-targets` | no warnings from this crate |
| `mise x rust@1.100.1 -- cargo build --locked` | fails at link only, see below |

```text
rust-lld: error: unable to find library -lxcb
rust-lld: error: unable to find library -lxkbcommon
rust-lld: error: unable to find library -lxkbcommon-x11
```

Those three come from `libxcb1-dev`, `libxkbcommon-dev` and
`libxkbcommon-x11-dev`. Nothing was installed on `basement2`.

`cargo test` passes there because the binary is declared `test = false`, so
only the GPUI-free library is linked. The first `cargo test` still compiles
GPUI once (about three minutes) because it is a dependency of the package.

The app was also linked and run on `basement2` without installing anything:
the missing `.so` files and Mesa's software Vulkan driver were unpacked from
their `.deb` files into a scratch directory under `/tmp`, and the binary ran
under `Xvfb`. All three variants were driven with synthetic clicks and key
presses and checked from screenshots at 1440x900 and 1180x820.

Not checked:

- macOS and Wayland: never run.
- A real GPU: only software Vulkan.
- Mouse-wheel scrolling (Variant C's long screens, the logs): `Xvfb` offers no
  scroll device GPUI accepts.

Two GPUI 0.2.2 behaviours worth knowing before building the real thing:

- A `.hover(...)` refinement cannot recolour a string child. Text is laid out
  with the element's base style. Hover states here change fill and border only.
- `TextSystem::all_font_names()` also lists GPUI's fallback families whether
  or not they are installed, and font weights are lost when a missing family
  falls back. `main.rs` resolves each candidate family instead.

## When a variant wins

Fold the decision into the real app and rewrite it properly: this code has no
error handling beyond what keeps it running, and the model is a mock. Keep
this branch as the record of what was compared.
