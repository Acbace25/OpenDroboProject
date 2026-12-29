# Firmware Preflight Ship-Gate & Pre-Push Verification Guide

Before any code, documentation, or custom firmware (`.tdf` / `.tds`) is pushed to GitHub or attached to a Release, OpenDroboProject runs a **5-gate automated Firmware Preflight Ship-Gate** plus our full Python, Rust, and link-audit verification suite.

This catches real-world bugs **in software before they ever touch physical silicon** — including accidental kernel edits, MSP430 auto-power-on regressions, flash-unlock bricking paths, CRLF line endings in BusyBox shell scripts, leaked phone-home URLs, and broken SuperCompatible opcodes.

---

## 1. One-Command Local Pre-Push Check

Run this single command from the repository root before every `git push`:

```bash
python tools/run_prepush_checks.py
```

### What `run_prepush_checks.py` Verifies

| Step | Command / Suite | What It Catches |
|---|---|---|
| **1. BeyondRAID & `OBR1` Core** | `python -W error -m unittest discover -s beyondraid/tests` | BeyondRAID RDP parity, `NTFS`/`HFS+`/`exFAT`/`ext4` readers, `J1`/`J2` journals, 250-cycle `OBR1` power-cut chaos & split-brain durability |
| **2. Tools, Emulation & Firmware Ship-Gate** | `python -W error -m unittest discover -s tools` (includes [`tools/test_firmware_preflight.py`](../../tools/test_firmware_preflight.py)) | **All 14 shipped custom firmwares** (`12` `.tdf` + `2` `.tds`), live Tier 1 MSP430 execution, Tier 2 JFFS2 audit, Tier 4 QEMU drivers, Virtual Drobo 47-opcode parity, HDD Sector Healer, DroboShare client |
| **3. OpenDrobo Web Dashboard API** | `python -W error -m unittest discover -s dashboard/web` | Firmware tier detection, HTTP `403` safety gates, DroboShare OTA validation, Virtual Drobo Playground API |
| **4. Repo Hygiene & Link Audit** | `python tools/ci_audit.py` | Broken internal Markdown links (`1,500+` links), GitHub `100 MiB` single-file size limit, accidental `.img` commits |
| **5. Rust Workspace Tests** *(auto when `cargo` installed; enforced in CI)* | `cd rust && cargo test --workspace` | Native Rust `OBR1`/`OBR2` (`SDR`/`DDR`/`TDR`/`QDR`), Python↔Rust interop, strictly read-only 5D `SG_IO` daemon guards, `opendrobo-app` remote store |
| **6. Shell Launcher Syntax** *(Linux/macOS)* | `bash -n ...` | Syntax errors in all `.sh` / `.command` launchers and `rust/opendrobo-app/macos/package.sh` |

### Fast Firmware-Only Preflight (Runs in ~9 Seconds)

If you just rebuilt or tweaked a `.tdf` or `.tds` image and want instant feedback:

```bash
python tools/run_prepush_checks.py --fast-preflight
# or directly:
python -W error tools/test_firmware_preflight.py -v
```

---

## 2. Inside the 5 Automated Firmware Preflight Gates (`tools/test_firmware_preflight.py`)

Every custom firmware under `devices/` (`12` `.tdf` images across `Drobo 5N`, `Drobo 5N2`, `Drobo 5D`, and `Drobo B800fs`, plus `2` `.tds` images for `DroboShare`) is automatically discovered and verified through all 5 gates:

### Gate 1 — Outer & Per-Segment Cryptographic Integrity + Pulled-Firmware Blocklist
- Validates every `.tdf` outer header CRC and every segment CRC (`VXI2`, `RTPI`, `LXKI`, `LXFS`, `VXIM`) via `tdf_pack.verify_tdf_bytes()`.
- Validates every DroboShare `.tds` `DSIH v1` header, kernel `uImage` header CRC + data CRC, and gzipped tar rootfs readability.
- **Permanently fails** if any shipped custom firmware contains the pulled/buggy `4.3.0` / `4.3.1` (`8.126.117497`) signature.

### Gate 2 — Zero-Unintended-Mutation Diff Gate (Stock Kernel Protection)
- **Drobo 5N:** Computes `SHA-256` of `LXKI` (`Linux 3.2.96-3` + `dri_dnas 2.1.0`) in every custom 5N `.tdf` and asserts it is **100% bit-for-bit identical** to stock `4.2.1` (`0` bytes changed!).
- **Drobo 5N2:** Asserts every custom 5N2 `.tdf` shares the exact same untouched stock `4.2.2` `LXKI` `SHA-256`.
- **Drobo 5D:** Asserts every custom 5D `.tdf` matches stock `4.2.3` exact byte size (pure in-place patches).
- **DroboShare:** Asserts both custom `.tds` images share an identical unmodified kernel `uImage`.

### Gate 3 — Live Tier 1 `MSP430F2252` Machine-Code Execution Gate
- Extracts the **actual embedded Motorola S-Record (`S0..S9`)** straight out of every shipped custom `.tdf` (`5N`, `5N2`, `5D`) and boots it from reset vector `0xFFFE` on our instruction-accurate `MSP430F2252` CPU emulator (`tools/msp430-pmu/msp430_sim.py`):
  - Asserts live `UART 'V'` returns **`1.0.0x307C` (`v124`)** (and both Info D `0x1000` and `0xC7C2` match `124` so VxWorks never boot-loops).
  - Asserts **`stayed_off_on_cold_ac == True`** — catches any accidental AC auto-power-on regression!
  - Asserts **`fctl3_unlock_count == 0`** — proves Immortal PMU never unlocks MSP430 flash during boot, state transitions, or power loss!
  - Asserts live `UART 'S'` returns **`'s'`** (safe no-battery mode).

### Gate 4 — Live JFFS2 (`LXFS`) & DroboShare `.tds` Security, Script & Feature-Contract Audit
- Unpacks live files from every NAS JFFS2 (`LXFS`) and DroboShare tar rootfs in pure Python and enforces:
  - **Zero Phone-Home Hardening on ALL variants:** `/etc/hosts` sinkholes `drobo.com`, `updates.drobo.com`, `myproducts.drobo.com`, and `droboports.com`.
  - **Zero Windows `CRLF` (`\r\n`)** in any BusyBox shell script (`rcS.2`, `opendrobo-boot-show.sh`, `opendrobo-ups-watchdog.sh`, `vxsh`, `etc/init.sh`) + valid `#!/bin/sh` shebangs.
  - **Zero active backdoors or telemetry:** Strips comments from `rcS.2` and asserts zero active `4999`, `recoveryServer`, or `analytics_boot.sh` calls.
  - **Strict Variant Contracts:** `/etc/opendrobo-release` `OPENDROBO_FW_NAME` must match the `.tdf` filename stem; non-`+EXTRAS` variants must **not** leak `vxsh` or `opendrobo-ups-watchdog.sh`; `+EXTRAS` variants must default `opendrobo-ups-watchdog.sh` to `ENABLED=0` (zero idle background loops) and wire in `/var/opendrobo/rc.local` (enabling zero-reflash tuning like the [Issue #9 mitigation](../stock-firmware-analysis/5n-linux-kernel-dri-dnas-panic-analysis.md)).
  - **DroboShare `.tds` Contracts:** Confirms `user:!:500:500:` blank-password lock, active `dropbear` in `etc/init.sh`, and both Universal DAS `sledd` spots (`ARM32_NOP` at `0x4E410` + `"robo\0\0"` at `0x92BD4`) on `UNIVERSAL_DAS` (and untouched on `SSH+HARDENED`).

### Gate 5 — SuperCompatible ARM32 Binary Opcode Verification
- Inspects exact ARM32 instruction words in `RTPI` (`5N`/`5N2`) and `VXIM` (`5D`):
  - On `SUPERCOMPATIBLE` variants: confirms `MOV R7, #1` (`0xE3A07001`) at `understandLayout` AND unconditional `B` (`0xEA......`) at `--preserve-dis` (preventing silent on-disk format upgrades!).
  - On non-`SUPERCOMPATIBLE` variants: confirms both addresses retain their **100% unmodified stock ARM32 instructions**.

---

## 3. GitHub Actions CI & Release Enforcement

- **Every Push & Pull Request ([`.github/workflows/ci.yml`](../../.github/workflows/ci.yml)):**
  - Runs the full Python + Firmware Preflight Ship-Gate + `ci_audit.py` matrix across **Ubuntu, Windows, and macOS**.
  - Runs **`cargo test --workspace --locked`** on **Ubuntu, Windows, and macOS** for the `rust/` workspace (`openbeyondraid`, `opendrobo-proto`, `opendrobo-daemon`, `opendrobo-app` core).
- **Every Version Tag Release ([`.github/workflows/release.yml`](../../.github/workflows/release.yml)):**
  - A blocking **`preflight-gate`** job executes `test_firmware_preflight.py` + `ci_audit.py` **before** any Windows, Linux, macOS, Rust, or Android release binary is built or published!

---

## 4. Optional: Install as an Automatic Local `git pre-push` Hook

To prevent yourself from ever pushing a broken firmware or broken link locally, save the following to `.git/hooks/pre-push` (and `chmod +x .git/hooks/pre-push` on Linux/macOS):

```sh
#!/bin/sh
python3 tools/run_prepush_checks.py || python tools/run_prepush_checks.py
```

---

## 5. Honest Scope: What Automated Preflight Cannot Replace

Static + Tier 1–3 emulation catches packaging, CRC, MSP430 flash-lock, auto-power-on, JFFS2 script, hardening, and ARM32 patch regressions in seconds. However, **multi-hour live Linux kernel / SMB / physical HDD soak tests** (such as sustained 5 TB writes exposing stock `Linux 3.2.96-3` + `dri_dnas 2.1.0` writeback pressure — see [Issue #9 Analysis](../stock-firmware-analysis/5n-linux-kernel-dri-dnas-panic-analysis.md)) still require real physical hardware validation before promoting experimental kernel/sysctl tweaks to default `.tdf` builds.
