# Drobo 5N Front-Panel LED Light-Show Controller, Self-Service Menu & Custom `.tdf` Wiki

Welcome to the complete hardware guide, light-show manual, `.tdf` custom firmware (`v1` & `v2`) walkthrough, and CLI/passthrough reference for **[`drobo5n_leds.py`](./drobo5n_leds.py)** and **[`drobo5n_menu.py`](./drobo5n_menu.py)** — zero-dependency Python 3 controllers built from byte-verified disassembly of the Drobo 5N ("Shockwave") `vxWorks`, `runesa.vxe`, `/sbin/nasd`, and TI MSP430 PMU firmware.

> **Easiest Way to Start — Self-Service Interactive Menu:**
> ```powershell
> python tools/drobo5n-leds/drobo5n_menu.py
> ```
> Prompts for your Drobo 5N IP address, auto-detects `v1` (`CmdID 51`), `v2` (5-Bay LEDs + Admin SSH), and gives you plain-English numbered choices to run the **`apeshit`** show, pick any of the 14 presets, paint custom static lights, view live hardware diagnostics (`PMU`/`SMART`), open an interactive **VxWorks console**, or launch **Linux Admin SSH**!
>
> **Instant Terminal Preview (No Drobo Required!):**
> ```bash
> python tools/drobo5n-leds/drobo5n_leds.py --preview --cycles 1
> ```

---

## Table of Contents

1. [What the Drobo 5N Front Panel Actually Has (Physical Layout)](#1-what-the-drobo-5n-front-panel-actually-has-physical-layout)
2. [How & Why It Works (Hardware, I²C, GPIO, MSP430 PMU & VxWorks Internals)](#2-how--why-it-works-hardware-i2c-gpio-msp430-pmu--vxworks-internals)
3. [Choosing Your Control Mode (`--mode i2c` vs `--mode esa` vs `--mode net`)](#3-choosing-your-control-mode---mode-i2c-vs---mode-esa-vs---mode-net)
4. [The Light Shows & Default `apeshit` Mode (14 Built-In Presets)](#4-the-light-shows--default-apeshit-mode-14-built-in-presets)
5. [Building & Safely Flashing the Custom 1-Byte `CmdID 51` `.tdf` Firmware](#5-building--safely-flashing-the-custom-1-byte-cmdid-51-tdf-firmware)
6. [Complete CLI Reference (All 12 Subcommands & Every Flag)](#6-complete-cli-reference-all-12-subcommands--every-flag)
7. [Environment Variables (`DROBO_*`)](#7-environment-variables-drobo_)
8. [Complete Passthrough Command Reference (`esa vxcmd`, TCP `5001`, MSP430 UART2 & Linux I²C/GPIO)](#8-complete-passthrough-command-reference-esa-vxcmd-tcp-5001-msp430-uart2--linux-i2cgpio)
9. [Troubleshooting & Restoring Stock LEDs](#9-troubleshooting--restoring-stock-leds)

---

## 1. What the Drobo 5N Front Panel Actually Has (Physical Layout)

Pop the magnetic front bezel off a Drobo 5N and you have **17 individually addressable LEDs** across **four separate hardware paths**, all sharing **one master MSP430 PWM brightness rail**:

```text
  ┌──────────────────────────────────────────────┐
  │                    drobo                     │
  │                                              │
  │                                     [Bay 0]  │  ← Top Drive Bay    (Green / Amber / Red / Off)
  │                                     [Bay 1]  │  ← Drive Bay 1      (Green / Amber / Red / Off)
  │                                     [Bay 2]  │  ← Drive Bay 2      (Green / Amber / Red / Off)
  │                                     [Bay 3]  │  ← Drive Bay 3      (Green / Amber / Red / Off)
  │                                     [Bay 4]  │  ← Bottom Drive Bay (Green / Amber / Red / Off)
  │                                              │
  │  (PWR)   ■ ■ ■ ■ ■ ■ ■ ■ ■ ■   [ACT ⇌]      │
  │   │      0 1 2 3 4 5 6 7 8 9      │          │
  └───┼──────┴─────────────────┴──────┼──────────┘
      │               │               └── Data Activity LED          (SoC GPIO 26, Active-LOW)
      │               └────────────────── 10 Blue Capacity-Gauge LEDs (i2c-0 @ 0x21, Active-HIGH)
      └────────────────────────────────── Power LED (G/A/R/Off)       (SoC GPIO 28 + 35, Active-LOW)

  ALL 17 LEDs share Master PWM Brightness Dimming via TI MSP430F1611 PMU (/dev/ttyS2, 0..31)
```

| Front-Panel Zone | Count | Colors Available | Hardware Controller | Polarity |
|---|---:|---|---|---|
| **Drive Bay LEDs (Bay 0 Top → Bay 4 Bottom)** | 5 | **Green, Amber/Yellow, Red, Off** *(2 LEDs per bay: Green + Red combined = Amber!)* | **PCA9555** I²C expander on `TWSI1` (`i2c-1 @ 0x20`, backplane) | **Active-LOW** (`0 = ON`) |
| **Blue Capacity-Gauge Bar (Left `0` → Right `9`)** | 10 | **Blue, Off** | **PCA9555** I²C expander on `TWSI0` (`i2c-0 @ 0x21`, mainboard) | **Active-HIGH** (`1 = ON`) |
| **Power LED (Bottom-Left)** | 1 | **Green, Amber/Yellow, Red, Off** | Marvell Armada XP SoC **GPIO 28** (`Green_n`) + **GPIO 35** (`Red_n`) | **Active-LOW** (`0 = ON`) |
| **Activity LED (Next to Power)** | 1 | **Green/Amber, Off** | Marvell Armada XP SoC **GPIO 26** | **Active-LOW** (`0 = ON`) |
| **Master Brightness Rail (All 17 LEDs)** | Global | Smooth **32-step PWM** (`00`–`31` on PMU, `1`–`64` in `esa`) | **TI MSP430F1611** PMU over **UART2 (`/dev/ttyS2`, `38400 8N1`)** | `00` = dark, `31` = max, `25` = boot default |

---

## 2. How & Why It Works (Hardware, I²C, GPIO, MSP430 PMU & VxWorks Internals)

Every single register address, bit swap, polarity, and firmware command in `drobo5n_leds.py` was reverse-engineered directly from the unstripped Drobo 5N `4.2.1` `vxWorks` kernel (`27,921` symbols) and `runesa.vxe` RTP (`10,573` symbols) — see [`devices/drobo-5n/leds-and-i2c.md`](../../devices/drobo-5n/leds-and-i2c.md) and [`devices/drobo-5n/pmu-msp430-protocol.md`](../../devices/drobo-5n/pmu-msp430-protocol.md) for the full disassembly proofs.

### A. Why the 10 Blue LEDs Need `bspBlueLedMap` (The Hidden Interleave!)
If you write `0x01, 0x02, 0x04, 0x08...` straight to the PCA9555 at `i2c-0 @ 0x21`, the blue bar jumps around out of order! Why? Because Drobo's PCB routing interleaves the first 8 blue LEDs between the low and high nibbles of Port 0 (`bspBlueLedMap` @ `0x013a1fb8` in `vxWorks`):

```python
BLUE_LED_MAP = (0, 4, 1, 5, 2, 6, 3, 7, 8, 9)
# Logical LED 0 (10%) -> Port 0 bit 0 (0x01)
# Logical LED 1 (20%) -> Port 0 bit 4 (0x10)
# Logical LED 2 (30%) -> Port 0 bit 1 (0x02)
# Logical LED 3 (40%) -> Port 0 bit 5 (0x20)
# Logical LED 4 (50%) -> Port 0 bit 2 (0x04)
# Logical LED 5 (60%) -> Port 0 bit 6 (0x40)
# Logical LED 6 (70%) -> Port 0 bit 3 (0x08)
# Logical LED 7 (80%) -> Port 0 bit 7 (0x80)
# Logical LED 8 (90%) -> Port 1 bit 0 (0x01)
# Logical LED 9 (100%)-> Port 1 bit 1 (0x02)
```
`drobo5n_leds.py` handles this mapping automatically in `encode_blue_leds(logical_mask)` — so you can pass any clean 10-bit left-to-right mask (e.g. `0x3FF`, `0x155`, `50%`) and the right physical LEDs light up in exact visual order!

### B. Why the 5 Drive Bay LEDs Use Active-LOW 2-Bit Pairs (`i2c-1 @ 0x20`)
Each drive bay has a bi-color Red+Green LED wired active-LOW (`0 = ON`, `1 = OFF`) to the backplane PCA9555 (`slotToI2CExpanderTableBumblebee` @ `0x013a304c`):
- **`00` (`0`)** = Red ON + Green ON → **Yellow / Amber**
- **`01` (`1`)** = Red ON + Green OFF → **Red**
- **`10` (`2`)** = Red OFF + Green ON → **Green**
- **`11` (`3`)** = Red OFF + Green OFF → **Off**

Bays 0–3 pack into Port 0 (`reg 0x02`: Bay 0 = bits `7:6`, Bay 1 = bits `5:4`, Bay 2 = bits `3:2`, Bay 3 = bits `1:0`), and Bay 4 sits in Port 1 (`reg 0x03`, bits `1:0`).

### C. How the Stock Dual-OS 5N Hardware Sequencer (`esa vxcmd ledseq`) Works
On stock dual-OS firmware (VxWorks on CPU 0 + Linux 3.2.96 on CPUs 1–3), Linux does **not** directly touch `i2c-0`, `i2c-1`, or `/dev/ttyS2` — VxWorks owns those peripherals exclusively. Instead, `/sbin/nasd` (symlinked as `/bin/esa`) forwards commands across the 1 MiB shared-memory IPC ring (`mv_sh_mem`) to `runesa.vxe` on CPU 0!

Disassembling `ledSeqTestCommandHandler` (`0x00492698` in `runesa.vxe`) and `LEDCtlList` (`0x013a25e0` in `vxWorks`) uncovered **three hidden capabilities** baked right into stock Drobo 5N firmware:
1. **`ledseq capacity` parses arbitrary 10-bit HEX bitmasks (`0`..`3ff`)!** At `0x00492bf4`, when `<led-id>` is `capacity` (`0x10`), `runesa.vxe` calls `_Stoul(arg, 0, 16)` and feeds the raw 10-bit integer straight to `bspSetCapLED(mask)` → `bspSetCapacityLEDs(0x03FF, mask)`! You can pack **up to 4 arbitrary 10-bit blue patterns + millisecond durations** into a single `ledseq capacity loop` command, and VxWorks's real-time `tLedSeq` task plays them smoothly in hardware!
2. **`ledseq power`** drives `bspSetPowerLED` (`id = 0x0001`) through `green` / `amber` / `red` / `off` sequences in hardware!
3. **`ledLevel <1..64>`** (and raw hex ID `1000` → `bspSetDim` in `LEDCtlList`!) smoothly modulates the **TI MSP430 master PWM brightness** across the entire front panel!

---

## 3. Choosing Your Control Mode (`--mode i2c` vs `--mode esa` vs `--mode net`)

| Capability | `--mode i2c` *(Mainline Debian 13)* | `--mode esa` *(Stock 5N via SSH / Local)* | `--mode net` *(Stock 5N over LAN TCP 5001)* |
|---|---|---|---|
| **Runs on Stock Drobo 5N OS?** | ❌ No *(Mainline Linux only)* | ✅ **Yes** *(via SSH or UART1)* | ✅ **Yes** *(from Windows/macOS/Linux PC!)* |
| **Needs Custom `.tdf` Patch?** | ❌ No *(uses Debian 13)* | ⚠️ Needs SSH (`wake-ssh` UDP `4999` or custom `LXFS`) | ✅ **Yes** for `CmdID 51` shows *(Lab-Mode `.tdf`)*; **No** for `CmdID 8/26/76` |
| **10 Blue Capacity LEDs (Arbitrary Patterns)** | ✅ Full (`i2c-0 0x21`) | ✅ Full (`ledseq capacity` hex masks!) | ✅ Full (`CmdID 51` → `ledseq capacity`) |
| **Power LED (Green / Amber / Red / Off)** | ✅ Full (`GPIO 28/35`) | ✅ Full (`ledseq power` / `ledtest power`) | ✅ Full (`CmdID 51` → `ledseq power`) |
| **Master Brightness Dimming (PWM)** | ✅ Full (`/dev/ttyS2` `LT00..LT31`) | ✅ Full (`ledLevel 1..64`) | ✅ Full (`CmdID 8` & `CmdID 51 ledLevel`) |
| **All 5 Drive Bay LEDs (Green / Amber / Red)** | ✅ **100% Independent (`i2c-1 0x20`)** | ✅ **Full with Custom FW `v2`** (`ledtest bays <hex>` via `--bays-v2`); 🔒 Stock/v1 owned by `LEDMan` | ✅ **Full with Custom FW `v2`** (auto-detected `ledtest bays <hex>`!); 🔒 Stock/v1 owned by `LEDMan` (`CmdID 26` blinks all) |
| **Activity LED (`⇌`, GPIO 26)** | ✅ Full (`GPIO 26`) | ✅ **Full with Custom FW `v2`** (`ledtest bays <hex14>` bit 12/13); 🔒 Stock/v1 owned by VxWorks ISR | ✅ **Full with Custom FW `v2`** (auto-synced in `ledtest bays <hex14>`!); 🔒 Stock/v1 owned by VxWorks ISR |
| **Remote PC Control (`--ssh` / `--host`)** | ✅ `--ssh root@<5n-ip>` | ✅ `--ssh root@<5n-ip>` | ✅ `--host <5n-ip>` (no SSH!) |

> **Summary:**
> - On **Mainline Debian 13** (`--mode i2c`), `apeshit` drives **EVERY SINGLE LED on the 5N** (all 5 bi-color Drive Bays + all 10 Blue LEDs + Power LED + Activity LED + MSP430 PWM breathing!).
> - On **Stock Dual-OS 5N with Custom Firmware `v2`** ([`devices/drobo-5n/custom-firmware/v2/`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)), `--mode net` auto-detects `v2` and drives **ALL 5 bi-color Drive Bays (`Green/Amber/Red/Off`) + ALL 10 Blue LEDs + Power LED + MSP430 PWM breathing** in full frame sync over Ethernet TCP `5001` — PLUS persistent Linux Admin SSH (`root` / `opendrobo`) and interactive VxWorks `vxsh`!
> - On **Stock Dual-OS 5N with Custom Firmware `v1`** ([`devices/drobo-5n/custom-firmware/v1/`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/README.md), live-hardware verified!), `--mode net` drives **all 10 Blue LEDs + Power LED + MSP430 PWM brightness waves** while leaving your 5 Drive Bay health LEDs owned by BeyondRAID.

---

## 4. The Light Shows & Default `apeshit` Mode (14 Built-In Presets)

### Comfort & Safety Pacing (Non-Epileptic by Design!)
- Default frame cadence is **`0.16 s` (`160 ms` ≈ `6.25 fps`)** — energetic, fluid, and vivid without harsh high-frequency strobing!
- Built-in safety guardrail clamps any frame delay below **`0.08 s` (`80 ms`)** unless you explicitly pass `--allow-fast`.
- Pressing **`Ctrl+C`** at any time cleanly exits the loop and **automatically restores healthy LED defaults** (or stops stock VxWorks `tLedSeq` sequences).

### What the Default `apeshit` Show Does (62 Frames Across 6 Choreographed Acts)
1. **Act 1 — Comet + Rising Bay Wave (14 frames):** A glowing 3-LED blue comet sweeps smoothly left ↔ right across the 10 bottom Blue LEDs while a rolling `Green → Amber → Red → Amber → Green` color wave climbs up Bays `4 → 0`, Power LED shifts `Green → Amber → Red`, Activity LED pulses on the beat, and PWM brightness swells `22 → 30`.
2. **Act 2 — Center-Out Plasma Burst (10 frames):** Blue LEDs expand symmetrically from the center (`4,5` → `3..6` → `2..7` → `1..8` → all `10`) then hollow out into twin outer rings while the 5 Drive Bays mirror symmetric color bursts (`Green/Amber/Red`).
3. **Act 3 — Stereo VU-Meter Bounce + Vertical Bay Peak Meter (12 frames):** The 10 Blue LEDs bounce like an audio equalizer while the 5 vertical Drive Bays light up as a real stacked vertical level meter (**Green** at the bottom bays, **Amber** in the middle, **Red** at top Bay 0 on peaks!) with dynamic MSP430 brightness (`14 → 31`) tracking peak height!
4. **Act 4 — Marquee & Disco Weave (10 frames):** Interlocking checkerboard (`0x155`/`0x2AA`) and rotating marquee (`0x333`/`0x0CC`) patterns flow across the blue bar while all 5 Drive Bays weave alternating `Green`/`Amber`/`Red` palettes.
5. **Act 5 — MSP430 PWM Breathing Glow (9 frames):** Holds rich full-panel colors while smoothly fading the MSP430 master PWM dimmer down (`31 → 5`) and back up (`5 → 31`).
6. **Act 6 — Pincer Curtain-Call Finale (8 frames):** Twin blue waves close inward from both edges (`0 & 9` → full bar), all 5 bays transition `Red → Amber → Green`, Power settles on healthy **Green**, and brightness returns to stock default **`25`**.

### All 14 Built-In Presets (`list-presets`)

| Preset | Frames | Visual Description |
|---|---:|---|
| **`apeshit`** *(DEFAULT)* | 62 | Full 6-act multi-color, multi-pattern, brightness-modulated master show using every LED |
| **`cylon`** | 18 | Classic 3-LED glowing blue Knight-Rider comet sweeping left ↔ right + tracking bay accent |
| **`vu-meter`** | 16 | Bouncing 10-LED horizontal blue equalizer + stacked vertical Green→Amber→Red bay peak meter |
| **`rainbow-wave`** | 15 | Smooth rolling Green → Amber → Red wave down Bays `0..4` + 4-LED travelling blue wave |
| **`marquee`** | 12 | Rotating 2-on/2-off theater marquee chase on the 10 blue LEDs + alternating bay colors |
| **`center-burst`** | 13 | Expanding/contracting diamond burst from the center of the blue bar + symmetric bays |
| **`cascade`** | 20 | Waterfall raindrop fill & drain across all 5 bays and 10 blue LEDs |
| **`breathe`** | 15 | Relaxed slow MSP430 PWM brightness fade (`5 ↔ 31`) over steady vibrant colors |
| **`traffic`** | 8 | Vertical `Green → Amber → Red` traffic-light waterfall cascading down Bays `0..4` |
| **`disco`** | 12 | Upbeat alternating multi-color bay weave + interlocking blue checkerboard |
| **`heartbeat`** | 7 | Calm double-pulse "lub-dub" green/blue heartbeat with gentle brightness throb |
| **`all-on`** | 1 | Static full lamp test (all 10 blue ON, all 5 bays Amber, Power Green, Activity ON, PWM 28) |
| **`all-off`** | 1 | Complete front-panel blackout |
| **`restore`** | 1 | Restores clean healthy defaults (5 bays Green, Power Green, blue Off, PWM 25; stops `ledseq`) |

### Copy-Paste Show Recipes
```bash
# 1. Watch the default "apeshit" show live in your PC terminal (zero hardware needed!):
python tools/drobo5n-leds/drobo5n_leds.py --preview --cycles 1

# 2. Run "apeshit" indefinitely on Mainline Debian 13 (Ctrl+C restores healthy defaults):
python tools/drobo5n-leds/drobo5n_leds.py --mode i2c --cycles 0

# 3. Run "apeshit" from your Windows/macOS PC against a Debian 13 Drobo 5N over SSH:
python tools/drobo5n-leds/drobo5n_leds.py --mode i2c --ssh root@192.168.1.50 --force-i2c --cycles 3

# 4. Run "apeshit" on Stock Dual-OS 5N over SSH (drives 10 Blue LEDs + Power + PWM dimming!):
python tools/drobo5n-leds/drobo5n_leds.py --mode esa --ssh root@192.168.1.50 --cycles 2

# 5. Run "apeshit" on Stock Dual-OS 5N over LAN TCP 5001 (after flashing Lab-Mode .tdf — zero SSH!):
python tools/drobo5n-leds/drobo5n_leds.py --mode net --host 192.168.1.50 --cycles 2

# 6. Pick a specific show, adjust speed, or lock brightness:
python tools/drobo5n-leds/drobo5n_leds.py show vu-meter --preview --speed 1.25 --cycles 2
python tools/drobo5n-leds/drobo5n_leds.py show rainbow-wave --mode i2c --delay 0.20 --brightness 28
python tools/drobo5n-leds/drobo5n_leds.py show breathe --mode esa --ssh root@192.168.1.50 --cycles 3
python tools/drobo5n-leds/drobo5n_leds.py show restore --mode i2c
```

---

## 5. Building & Safely Flashing the Custom 1-Byte `CmdID 51` `.tdf` Firmware

### Why Build the 1-Byte `CmdID 51` `.tdf` Patch?
Disassembling BOTH stock `/sbin/nasd` (Linux side, `NetTMCmds` @ `0x0002d700` → `ESADevice::processCommand` @ `0x000922d8`) **AND** `runesa.vxe` (VxWorks side, `HAManager::systemOperation` @ `0x001255b8`) proved the entire LAN TCP `5001` wire path:
- Stock `/sbin/nasd` **already accepts `CmdID 51` (`eCmdRunESACommand`) over Ethernet with ZERO password and ZERO `nasd` modifications!** It parses `<Params><ESACommand>...</ESACommand></Params>` and forwards it straight over intercore to `runesa.vxe`!
- Inside `runesa.vxe`, `HAManager::systemOperation` checks `InLabMode()` at ONE single branch instruction before calling `DebugProxy::sendRequest()`:
  - **Stock `4.2.1` (`file+0x001255bc`) / `4.3.1` (`file+0x00126634`):** `cmp r0, #0; bne +0x38` (`00 00 50 e3  0e 00 00 1a`). Because `InLabMode()` returns `0`, stock firmware only allows `"proc uboot"` / `"enableBrickOverride"` and rejects everything else with error `0x10`.
  - **Our Surgical 1-Byte Patch:** Changes **ONLY ONE SINGLE BYTE** (`0x1A` → `0xEA`, turning `bne` into unconditional `b`!) right inside `HAManager::systemOperation`!
  - **Why this is 100× safer than patching global `InLabMode()`:** Global `InLabMode()` has **212 callers** across `J1Replay`, `LockObject`, `Defragmenter`, `ClusterManager`, and `ZoneManager` (QA lab debug assertions). Patching ONLY the 1-byte `RunEsaCommand` branch unlocks **100% of LAN TCP `5001` `CmdID 51` commands** (`ledseq capacity`, `ledseq power`, `ledtest`, `ledLevel`, `toggleNightMode`, `showLED`, `showPMUState`, `showPMUTemps`, `readonly`, etc.) with **ZERO side effects on BeyondRAID storage or locks!** *(Pass `--full-labmode` only if you specifically want global `InLabMode() == 1`.)*

### Step 1 — Use Pre-Built Custom `.tdf` (`v1` or `v2`) OR Build Locally (~1 Second)
> [!CAUTION]
> **NEVER build or flash Drobo `4.3.0` or `4.3.1`!** Drobo pulled both `4.3.0` and `4.3.1` after verified bugs — ALWAYS use known-good **`4.2.1`** (`release.Drobo5N.4-2-1.tdf`). `build-tdf` permanently refuses `4.3.0`/`4.3.1` base images!

Pre-built, verified `4.2.1` custom firmware builds are archived in [`devices/drobo-5n/custom-firmware/`](../../devices/drobo-5n/custom-firmware/README.md) (**[`v1`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/README.md)** live-hardware verified; **[`v2`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)** adds 5-bay `ledtest bays` + Activity LED `⇌` + persistent Admin SSH + `vxsh`). You can reproduce or customize either variant on `4.2.1` locally:

```bash
# Build v2 (CmdID 51 + ALL 17 LEDs + Persistent Dropbear Admin SSH + vxsh — 4.2.1 ONLY):
python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v2 \
    --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
    --root-password "opendrobo" \
    --out devices/drobo-5n/custom-firmware/v2/custom_5n_421_v2_leds_ssh.tdf

# Build v1 (Surgical 1-byte CmdID 51 LAN unlock only — 4.2.1 ONLY):
python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v1 \
    --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
    --out custom_5n_421_esacommand.tdf
```

**What changes inside the 53.6 MB `.tdf`?**
- **File size:** Identical to the byte!
- **U-Boot (`UBSW`):** Not present / **100% untouched**.
- **TI MSP430 PMU firmware:** **100% untouched**.
- **VxWorks kernel (`VXI2`), Linux kernel (`LXKI`), Linux JFFS2 rootfs (`LXFS`):** **100% byte-for-byte identical!** *(in `v1`; `v2` adds 34 B to `VXI2` for the Activity LED and JFFS2 SSH nodes in `EB #239` of `LXFS`)*
- **`runesa.vxe` (`RTPI`):** **Literally 1 single byte** (`0x1A` → `0xEA` at `0x001255C3` in known-good `4.2.1`):
  - Original: `00 00 50 e3  0e 00 00 1a  07 00 a0 e1` (`cmp r0, #0; bne +0x38; mov r0, r7`)
  - Patched : `00 00 50 e3  0e 00 00 ea  07 00 a0 e1` (`cmp r0, #0; b   +0x38; mov r0, r7`)
- **TDIH 556-byte header:** Updated `RTPI` segment CRC-32, overall payload CRC-32, `flashCheckSignature` (`imageKey = 0x18812005`), and header CRC-32 — verified against `fwDUpgrade::validImageHdr` (`0x00252eb8`), `fwDUpgrade::validateImage` (`0x002553cc`, pure `xcrc32` — zero crypto!), and `flashCheckSignature` (`0x01289dfc`).

### Step 2 — Flash & Activate Over Ethernet (Zero SSH / Zero Serial!)
1. **Before flashing (optional sanity check on stock firmware):**
   ```bash
   python tools/drobo5n-leds/drobo5n_leds.py test-net --host <5N_IP>
   ```
   Confirms live UDP `5002` + TCP `5000` + TCP `5001` communication (and shows `CmdID 51` currently blocked by the stock gate).
2. **Flash the `.tdf` via Drobo Dashboard:**
   - Power down, **eject any important data drives** before your first test flash (keep your internal eUSB DOM backup safe!), boot the 5N, open **Drobo Dashboard → Tools → Manual Update** (or hold `Ctrl` / `Shift` while clicking **Check for Updates** to pick a local `.tdf`), select `custom_5n_421_esacommand.tdf`, and let the 5N reboot.
3. **Verify Unlock & Launch the `apeshit` Light Show Over LAN:**
   ```bash
   # Verify CmdID 51 is now UNLOCKED:
   python tools/drobo5n-leds/drobo5n_leds.py test-net --host <5N_IP>

   # Launch the default 6-act "apeshit" light show straight over Ethernet (Ctrl+C stops & restores!):
   python tools/drobo5n-leds/drobo5n_leds.py --mode net --host <5N_IP> --cycles 0
   ```

### Step 3 — Flash Safety & Rollback Guarantee (Read Before Flashing!)

> [!IMPORTANT]
> **Verification Status (100% Transparent):** The `.tdf` patch, TDIH CRCs, `imageKey = 0x18812005` signature, `fwDUpgrade::validImageHdr`, `fwDUpgrade::validateImage`, and `Firmware::installFirmware` have all been **verified byte-for-byte against the disassembled `runesa.vxe` and `vxWorks` machine code**, and proven by automated unit tests (`tools/test_tdf_pack.py`). **Wait to test your first live flash with NO irreplaceable data disk pack inserted** (test diskless or with scratch test drives first!).

**Where `runesa.vxe` lives — Internal eUSB DOM vs. Underside mSATA SSD:**
- On the Drobo 5N, `vxWorks`, `runesa.vxe`, and `LxImage` live on the **internal removable eUSB Flash DOM** (plugged into the internal 10-pin USB motherboard header — mounted as `/bd0` FAT16), **NOT** on the underside mSATA Hot Data Cache SSD!
- During a `.tdf` upgrade, `fwDUpgrade::renameImages` (`0x00256da0`) keeps **`*_prev` A/B fallback copies** on `/bd0` AND never modifies U-Boot or the MSP430 PMU.
- **Pre-Flash Safety Checklist:**
  1. Keep a verified byte-for-byte backup image of your **internal eUSB DOM** safe on your PC.
  2. Power down the 5N and **eject any important data drives** before your first custom `.tdf` test flash.
  3. Boot the 5N, open **Drobo Dashboard → Tools → Manual Update**, and select `custom_5n_431_labmode.tdf`.
  4. **If anything ever goes wrong:** Power off, pull the internal eUSB DOM, plug it into a PC USB header adapter, and restore your original FAT16 DOM backup (or swap `runesa.vxe` back from `*_prev`). U-Boot and the MSP430 PMU are completely untouched!

---

## 6. Complete CLI Reference (All 12 Subcommands & Every Flag)

> **Default Behavior:** Running `python tools/drobo5n-leds/drobo5n_leds.py [show-flags...]` with **no subcommand** automatically runs `show apeshit`! For a guided plain-English interactive menu, run `python tools/drobo5n-leds/drobo5n_menu.py` (or `drobo5n_leds.py menu`).

### Shared Transport & Hardware Options (Accepted by `show`, `set`, `esa-seq`, `esa-cmd`, `net-cmd`, `pmu`)

| Flag | Env Variable | Default | Purpose |
|---|---|---|---|
| `--mode {i2c,esa,net}` | `DROBO_MODE` | `i2c` | Control backend: `i2c` (Mainline Debian 13), `esa` (Stock 5N shell/SSH), `net` (Stock 5N LAN TCP `5001`) |
| `--ssh <USER@HOST>` | `DROBO_SSH` | *(local)* | Run `i2c`/`esa`/`pmu` commands remotely over SSH (e.g. `root@192.168.1.50`) |
| `--host <IP>` | `DROBO_HOST` | *(none)* | Target Drobo 5N IP address for `--mode net` / `net-cmd` |
| `--esaid <SERIAL>` | `DROBO_ESAID` | *(auto)* | Override Drobo `ESAID` serial for TCP `5001` (auto-discovered from TCP `5000` `<ESATMUpdate>` if omitted) |
| `--blue-bus <N>` | `DROBO_I2C_BLUE_BUS` | `0` | Linux I²C bus number for the 10 Blue LEDs PCA9555 (`i2c-0`) |
| `--blue-addr <HEX>` | `DROBO_I2C_BLUE_ADDR` | `0x21` | 7-bit I²C address for the 10 Blue LEDs PCA9555 |
| `--bay-bus <N>` | `DROBO_I2C_BAY_BUS` | `1` | Linux I²C bus number for the 5 Drive Bay LEDs PCA9555 (`i2c-1`) |
| `--bay-addr <HEX>` | `DROBO_I2C_BAY_ADDR` | `0x20` | 7-bit I²C address for the 5 Drive Bay LEDs PCA9555 |
| `--force-i2c` | — | `False` | Pass `-f` to `i2cset` (required on Debian 13 when `gpio-pca953x` kernel driver binds `0x20`/`0x21`) |
| `--gpio-method {gpioset,sysfs,none}` | `DROBO_GPIO_METHOD` | `gpioset` | Linux interface for SoC GPIOs `26` (Activity), `28` (Power Green), `35` (Power Red) |
| `--no-gpio` | — | `False` | Skip Power & Activity SoC GPIO writes in `--mode i2c` |
| `--pmu-dev <PATH>` | `DROBO_PMU_DEV` | `/dev/ttyS2` | MSP430 PMU UART2 serial device path on Mainline Linux |
| `--pmu-baud <INT>` | `DROBO_PMU_BAUD` | `38400` | MSP430 PMU UART2 baud rate (`38400 8N1`) |
| `--dry-run` | — | `False` | Print every exact shell command, I²C write, or XML frame without executing |

### Subcommand-by-Subcommand Breakdown

| Subcommand | Specific Flags | Description & Example |
|---|---|---|
| **`show [preset]`**<br>*(alias: `animate`, also default when omitted!)* | `preset` *(default: `apeshit`)*<br>`--cycles <N>` *(default: `2`; `0` = infinite)*<br>`--delay <SEC>` *(default: `0.16`, env `DROBO_DEFAULT_DELAY`)*<br>`--speed <FLOAT>` *(default: `1.0`)*<br>`--brightness <0..31>` *(locks constant PWM)*<br>`--no-pwm` *(disable PMU dimming writes)*<br>`--bays-v2` / `--no-bays` *(force/disable v2 5-bay LAN/ESA streaming; auto-detected in `--mode net`)*<br>`--allow-fast` *(allow `< 0.08 s` delay)*<br>`--preview` *(live ASCII/ANSI terminal preview)*<br>`--no-color` *(plain ASCII preview)* | Plays any of the 14 choreographed light shows.<br>`python tools/drobo5n-leds/drobo5n_leds.py show apeshit --preview --cycles 1` |
| **`set`** | `--blue <PCT\|MASK>` *(e.g. `50%`, `0x155`, `0x3FF`)*<br>`--bays B0 B1 B2 B3 B4` *(each: `off`/`green`/`amber`/`red`; works in `i2c`, `v2 net`, `v2 esa`!)*<br>`--power <COLOR>` *(default: `green`)*<br>`--activity {on,off}` *(default: `off`)*<br>`--brightness <0..31>`<br>`--preview`, `--no-color` | Sets a static front-panel state across all LEDs.<br>`python tools/drobo5n-leds/drobo5n_leds.py set --mode net --host 192.168.0.112 --blue 50% --bays green green amber red off --power amber --brightness 25` |
| **`build-tdf`** | `--base <STOCK.tdf>` *(required — `4.2.1` ONLY; refuses pulled `4.3.0`/`4.3.1`!)*<br>`--out <CUSTOM.tdf>` *(required)*<br>`--variant {v1,v2}` *(default `v1`: 1-byte CmdID 51; `v2`: +5-bay & Activity LEDs + persistent Dropbear Admin SSH + `vxsh`)*<br>`--root-password <PW>` *(default `opendrobo`, for `v2`)*<br>`--root-salt <SALT>` *(default `OpenDrobo5Nv2`)*<br>`--no-ssh` *(for `v2`: patch LEDs only, leave LXFS untouched)*<br>`--build-tag <HEX\|INT>` *(optional TDIH tag override)*<br>`--full-labmode` *(opt-in: global `InLabMode()`)* | Builds, re-signs (`imageKey = 0x18812005`), and self-verifies `v1` or `v2` custom `.tdf` firmware on known-good `4.2.1` (refuses pulled `4.3.0`/`4.3.1`!).<br>`python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v2 --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --out custom_5n_v2.tdf` |
| **`test-net`** | `--host <IP>` *(required)*<br>`--esaid <SERIAL>` *(optional)*<br>`--dry-run` | Tests live UDP `5002` + TCP `5000` + TCP `5001` connectivity, prints model/serial/firmware, and probes `v1` `CmdID 51`, `v2` 5-Bay LEDs (`ledtest`), and Linux Admin SSH (TCP `22`).<br>`python tools/drobo5n-leds/drobo5n_leds.py test-net --host 192.168.0.112` |
| **`vxsh`** | `--host <IP>` *(required)*<br>`--esaid <SERIAL>` *(optional)* | Opens an interactive `vxworks@<IP>>` console straight to CPU 0 `runesa.vxe` over LAN TCP `5001` (`CmdID 51`, zero SSH needed!).<br>`python tools/drobo5n-leds/drobo5n_leds.py vxsh --host 192.168.0.112` |
| **`menu`** | `--host <IP>` *(optional — prompts interactively if omitted)* | Launches the friendly plain-English self-service menu ([`drobo5n_menu.py`](./drobo5n_menu.py)).<br>`python tools/drobo5n-leds/drobo5n_menu.py` |
| **`esa-seq`** | `--led <ID>` *(`power`, `capacity`, `dim`/`1000`, `sysfault`, `powerwait`, `bladefault`, `expfault`, `fanfault`, or raw hex)*<br>`--loops <N>` *(default: `5`; `-1` = infinite)*<br>`--pattern <VAL MS ...>` *(up to 4 pairs)*<br>`--default <VAL>` *(set static default)*<br>`--stop` *(stop running sequence)* | Direct wrapper for stock 5N `esa vxcmd ledseq` (works via `--mode esa` or `--mode net`).<br>`python tools/drobo5n-leds/drobo5n_leds.py esa-seq --led capacity --loops 5 --pattern 155 200 2aa 200 --dry-run` |
| **`esa-cmd <vxcmd...>`** | Positional `<vxcmd...>` *(any `runesa.vxe` CLI command & args)* | Raw passthrough to `esa vxcmd <...>` locally, via `--ssh`, or over LAN via `--mode net` (`CmdID 51`).<br>`python tools/drobo5n-leds/drobo5n_leds.py esa-cmd --mode net --host 192.168.1.50 showPMUState` |
| **`net-cmd`** | `--identify <SEC>` *(`CmdID 26` Blink Lights)*<br>`--dim <LEVEL>` *(`CmdID 8` Set Dimming)*<br>`--night-mode` *(`CmdID 76` Toggle Night Mode)*<br>`--esa-command "<CMD>"` *(`CmdID 51`)*<br>`--cmd-id <0..103>` *(raw `<CmdID>`)*<br>`--params-xml "<XML>"` *(raw inner XML)* | Sends any verified LAN TCP `5001` `DRINETTM` `<TMCmd>` frame after completing the UDP `5002` + TCP `5000` + Login handshake.<br>`python tools/drobo5n-leds/drobo5n_leds.py net-cmd --host 192.168.1.50 --identify 10` |
| **`pmu`** | `--brightness <0..31>` *(`LTnn` or `LAnn`)*<br>`--immediate` *(use `LA` instead of smooth `LT`)*<br>`--query-version` *(`V`)*<br>`--query-state` *(`Y`)*<br>`--query-temps` *(`D`)*<br>`--send "<ASCII>"` *(raw MSP430 command)* | Direct MSP430 PMU UART2 (`/dev/ttyS2`) passthrough on Mainline Debian 13 (or over `--ssh`).<br>`python tools/drobo5n-leds/drobo5n_leds.py pmu --brightness 25 --dry-run` |
| **`wake-ssh`** | `--host <IP>` *(required)*<br>`--port <N>` *(default: `4999`)*<br>`--count <N>` *(default: `10`)*<br>`--interval <SEC>` *(default: `0.5`)*<br>`--dry-run` | Sends UDP packets during the 10-second stock 5N boot window to trigger built-in `/usr/local/sbin/dropbear.sh start` (no firmware mod needed!).<br>`python tools/drobo5n-leds/drobo5n_leds.py wake-ssh --host 192.168.1.50` |
| **`list-presets`** | *(none)* | Prints all 14 built-in presets, frame counts, and descriptions. |

---

## 7. Environment Variables (`DROBO_*`)

Set these once in your shell so you don't have to retype `--host`, `--ssh`, or `--mode` on every command:

| Variable | Example Value | Equivalent CLI Flag |
|---|---|---|
| `DROBO_MODE` | `i2c` / `esa` / `net` | `--mode` |
| `DROBO_HOST` | `192.168.1.50` | `--host` |
| `DROBO_SSH` | `root@192.168.1.50` | `--ssh` |
| `DROBO_ESAID` | `DRB134201A01182` | `--esaid` |
| `DROBO_DEFAULT_DELAY` | `0.16` | `--delay` |
| `DROBO_PMU_DEV` | `/dev/ttyS2` | `--pmu-dev` |
| `DROBO_PMU_BAUD` | `38400` | `--pmu-baud` |
| `DROBO_I2C_BLUE_BUS` | `0` | `--blue-bus` |
| `DROBO_I2C_BLUE_ADDR` | `0x21` | `--blue-addr` |
| `DROBO_I2C_BAY_BUS` | `1` | `--bay-bus` |
| `DROBO_I2C_BAY_ADDR` | `0x20` | `--bay-addr` |
| `DROBO_GPIO_METHOD` | `gpioset` / `sysfs` / `none` | `--gpio-method` |

---

## 8. Complete Passthrough Command Reference (`esa vxcmd`, TCP `5001`, MSP430 UART2 & Linux I²C/GPIO)

### A. Stock 5N `esa vxcmd` Passthrough Commands (`esa-cmd` / `CmdID 51`)

| Command | Effect & Verified `runesa.vxe` Handler |
|---|---|
| `ledseq capacity loop <N> <hex0> <ms0> [..max 4 pairs]` | Loops up to 4 arbitrary 10-bit blue LED hex masks (`0`..`3ff`) in real-time VxWorks hardware (`ledSeqTestCommandHandler` `0x00492698`, `N = -1` for infinite) |
| `ledseq capacity default <hex>` | Sets a static 10-bit blue LED mask (`0`..`3ff`) |
| `ledseq capacity stop` | Stops active capacity LED sequence and restores normal gauge |
| `ledseq power loop <N> <col0> <ms0> [...]` | Loops Power LED through `off` / `red` / `green` / `amber` / `xpar` |
| `ledseq power stop` | Stops active Power LED sequence |
| `ledseq 1000 loop <N> <val0> <ms0> [...]` | Raw `LEDCtlList` ID `0x1000` → `bspSetDim` (MSP430 brightness sequence!) |
| `ledtest power <off\|red\|green\|amber>` | Immediate static Power LED override (`ledTestCommandHandler` `0x00492d54`) |
| `ledtest bays <hex12>` *(Custom FW `v2`!)* | Immediate override of ALL 5 Drive Bay LEDs (`0=amber, 1=red, 2=green, 3=off`, 2 bits/bay + `0xC00`; e.g. `eaa` = all green, `c00` = all amber, `d55` = all red, `fff` = all off) |
| `ledLevel <1..64>` | Sets master MSP430 PWM front-panel brightness (`LEDLevelCommandHandler` `0x000a2140`; stock default ≈ `50`) |
| `toggleNightMode` | Toggles Night Mode on/off (`toggleNightModeCommandHandler` `0x001db854`) |
| `ledman` | Dumps live `LEDMan` internal LED bitmasks (`showLEDCommandHandler` `0x00492f54`) |
| `showPMUState` | Prints MSP430 PMU state word, uptime, and AC/battery status |
| `showBattState` | Prints Li-ion backup battery voltage, health, and charge state |
| `showPMUTemps` | Prints Disk, CPU, and PMU thermal sensor readings |
| `readonly <on\|off>` / `hreadonly <on\|off>` | Toggles BeyondRAID hardware Read-Only mode |

### B. LAN TCP `5001` `<TMCmd>` Passthrough Commands (`net-cmd`)

| `CmdID` | Enum Name | Inner `<Params>` XML | Lab-Mode `.tdf` Required? |
|---:|---|---|---|
| **`8`** | `eCmdSetDimming` | `<Params><Dim>25</Dim></Params>` | ❌ No (works on stock!) |
| **`9`** | `eCmdGetDimming` | *(none)* | ❌ No |
| **`26`** | `eCmdIdentify` (Blink Lights) | `<Params><IdentifyInterval>10</IdentifyInterval></Params>` | ❌ No (works on stock!) |
| **`30`** | `eCmdGetConfig` | `<Params><Network>Network</Network></Params>` | ❌ No |
| **`51`** | `eCmdRunESACommand` | `<Params><ESACommand>ledseq capacity loop 2 155 200 2aa 200</ESACommand></Params>` | ✅ **Yes (`InLabMode` patch)** |
| **`61`** | `eCmdGetSysInfo` | *(none)* | ❌ No |
| **`76`** | `eCmdToggleNightMode` | *(none)* | ❌ No (works on stock!) |

*(See [`docs/protocols/droboapps-and-dashboard-catalog.md`](../../docs/protocols/droboapps-and-dashboard-catalog.md) for all 104 `<CmdID>` values `0..103`!)*

### C. Raw MSP430 PMU UART2 Passthrough Commands (`pmu` / `/dev/ttyS2`, `38400 8N1`)

| ASCII Command | Reply | Meaning |
|---|---|---|
| `LT00`..`LT31` | `LTnn!` | Smoothly ramp master front-panel LED PWM brightness (`00` = dark, `25` = default, `31` = max) |
| `LA00`..`LA31` | `LAnn!` | Immediately set master LED PWM brightness (no ramp) |
| `LD00`..`LD31` | `LDnn!` | Set default LED PWM brightness |
| `LT.` / `LA.` / `LD.` | `LT25!` | Query current target / actual / default brightness |
| `FT16`..`FT31` | `FTnn!` | Set chassis fan target PWM (`16` floor prevents Sunon MagLev stall; decays ~1/min unless refreshed) |
| `V` / `Y` / `D` | `...!` | Query PMU firmware version (`1.0.0x307A!`), state word, or all thermal sensors |
| **`S`** *(⚠️ DANGER)* | `s` | **Hardware Power-Off!** Cuts mainboard power into standby — **never send while disks are mounted read-write!** |

### D. Raw Mainline Linux `i2cset` / `gpioset` Equivalents
```sh
# 1. Configure both PCA9555 expanders as outputs:
i2cset -y 0 0x21 0x06 0x00 && i2cset -y 0 0x21 0x07 0x00   # 10 Blue LEDs
i2cset -y 1 0x20 0x06 0x00 && i2cset -y 1 0x20 0x07 0x00   # 5 Drive Bay LEDs

# 2. All 10 Blue LEDs ON (active-HIGH):
i2cset -y 0 0x21 0x02 0xFF && i2cset -y 0 0x21 0x03 0x03

# 3. All 5 Drive Bays SOLID GREEN (active-LOW: 0b10 per bay -> 0xAA, 0x02):
i2cset -y 1 0x20 0x02 0xAA && i2cset -y 1 0x20 0x03 0x02

# 4. Power LED GREEN (GPIO 28=0, GPIO 35=1) & Activity LED ON (GPIO 26=0):
gpioset gpiochip0 26=0 28=0 && gpioset gpiochip1 3=1

# 5. Ensure MSP430 Master PWM Brightness is energized (level 25/31):
stty -F /dev/ttyS2 38400 raw -echo && printf 'LT25\n' > /dev/ttyS2
```

---

## 9. Troubleshooting & Restoring Stock LEDs

- **All LEDs appear completely dark under Mainline Debian 13:** The MSP430 master PWM rail is likely at `0` (`LT00`). Run `python tools/drobo5n-leds/drobo5n_leds.py pmu --brightness 25` to energize the LED rail!
- **`i2cset: Error: Could not set address to 0x20: Device or resource busy`:** The Linux kernel `gpio-pca953x` driver owns the expander (`drobo5n-fixups.dtsi`). Pass **`--force-i2c`** (adds `-f` to `i2cset`).
- **`Connection refused` / TCP `RST` on port `5001` (`--mode net`):** Stock `nasd` rejects TCP `5001` until it receives a UDP `5002` `DRINETTM` announce packet from your IP. `drobo5n_leds.py` sends this automatically, but ensure your PC firewall allows outbound UDP `5002` and that your PC is on the same L2 subnet as the 5N.
- **`CmdID 51` returns error / ignored on stock 5N:** Stock unpatched firmware has `InLabMode() == 0`. Either use `--mode esa --ssh root@<ip>` (via `wake-ssh`), or build and flash `custom_5n_431_labmode.tdf` (Section 5).
- **Restore normal front-panel state immediately:**
  ```bash
  # Mainline Debian 13:
  python tools/drobo5n-leds/drobo5n_leds.py show restore --mode i2c
  # Stock Dual-OS 5N (SSH or LAN):
  python tools/drobo5n-leds/drobo5n_leds.py show restore --mode esa --ssh root@192.168.1.50
  python tools/drobo5n-leds/drobo5n_leds.py show restore --mode net --host 192.168.1.50
  ```

---

## Related Documentation

- [**Complete Tools CLI & Passthrough Wiki (`tools/CLI-REFERENCE.md`)**](../CLI-REFERENCE.md)
- [**Drobo 5N Hardware LED, I²C & GPIO Reference (`devices/drobo-5n/leds-and-i2c.md`)**](../../devices/drobo-5n/leds-and-i2c.md)
- [**Drobo 5N MSP430 PMU Protocol (`devices/drobo-5n/pmu-msp430-protocol.md`)**](../../devices/drobo-5n/pmu-msp430-protocol.md)
- [**Drobo 5N Custom Firmware Feasibility & `.tdf` Pipeline (`devices/drobo-5n/custom-firmware-feasibility.md`)**](../../devices/drobo-5n/custom-firmware-feasibility.md)
- [**Drobo Dashboard 104-`<CmdID>` & DroboApps Catalog (`docs/protocols/droboapps-and-dashboard-catalog.md`)**](../../docs/protocols/droboapps-and-dashboard-catalog.md)
