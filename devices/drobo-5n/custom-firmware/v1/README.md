# Drobo 5N Custom Firmware `v1` — Surgical 1-Byte `CmdID 51` LAN Console & LED Unlock (`4.2.1`)

Two pre-built `.tdf` choices live in this folder (both built strictly from known-good **Drobo 5N `4.2.1-8.123.114095`** [`release.Drobo5N.4-2-1.tdf`](../../firmware/4.2.1/README.md), `53,589,509 B`):

| Build Variant | Firmware File | SHA-256 | What's Included |
|---|---|---|---|
| **⭐ `v1` + Immortal PMU + SuperCompatible** *(Recommended!)* | [`drobo_5n_421_v1_immortal_supercompat.tdf`](./drobo_5n_421_v1_immortal_supercompat.tdf) | `354003a398e6bd3e16c4b75c53a54fd73c448e66d5d9f06cd7e1310029d68349` | `v1` (`CmdID 51` unlock) + **Immortal PMU `v123`** (`writeInfoC → RET 0`, `stay-off`) + **SuperCompatible `--preserve-dis`** |
| **Classic `v1`** *(Stock PMU)* | [`custom_5n_421_esacommand.tdf`](./custom_5n_421_esacommand.tdf) | `627d59edf2bacecd2ea9701b487be98f2999941dee7758cc439a377c64bf9575` | 1-byte `CmdID 51` LAN console unlock only (stock PMU & stock layout whitelist) |

- **Hardware Status:** ✅ **LIVE-HARDWARE VERIFIED!** Accepted by standard **Drobo Dashboard Manual Update**, validated by `fwDUpgrade::validImageHdr` + `fwDUpgrade::validateImage`, flashed to `/bd0` on a live physical **Drobo 5N**, rebooted cleanly, and executed live `CmdID 51` commands inside `runesa.vxe`'s `ConsoleCommand::ExecuteCommand` over Ethernet TCP `5001`!

---

## 1. What It Does & What It Unlocks

Stock Drobo 5N `4.2.1` Linux daemon (`/sbin/nasd`) **already wires LAN TCP `5001` `CmdID 51` (`eCmdRunESACommand`) straight across intercore to `runesa.vxe`**, with zero password and zero SSH required. On stock firmware, however, `runesa.vxe`'s `HAManager::systemOperation` blocks every command except `"proc uboot"` and `"enableBrickOverride"` unless `InLabMode()` returns non-zero.

**Custom Firmware `v1` removes ONLY that single 1-byte gate**, unlocking **all 276 built-in `runesa.vxe` VxWorks console commands** directly over Ethernet TCP `5001` from Windows, macOS, or Linux:

| Category | Verified Live Commands (`esa-cmd --mode net --host <5N_IP> ...`) |
|---|---|
| **Front-Panel LED Shows & Dimming** | `ledseq capacity loop <N> <hex0> <ms0> ...` (arbitrary 10-bit blue LED bitmasks `0..3ff`!), `ledseq power loop ...`, `ledseq 1000 ...` (`bspSetDim`), `ledtest power <off\|red\|green\|amber>`, `ledLevel <1..64>`, `ledman` (dump `LEDMan` states), `toggleNightMode` |
| **PMU, Battery & Thermal Telemetry** | `showPMUState`, `showBattState`, `showPMUTemps`, `ambientTempHistory`, `cpuTempHistory`, `batVoltHistory`, `temperatureHistory` |
| **Data-Recovery & Safety Controls** | `readonly <on\|off>` (hardware-enforced read-only mode!), `flash [dump\|get\|set\|list]`, `listSlots`, `SmartStatus`, `enableBrickOverride`, `ignoreFirmwarePlatform` |
| **Discovery & Help** | `help` (prints all 276 registered commands), `qa`, `version`, `features`, `labmode` |

---

## 2. Exact Technical Changes (Literally 1 Payload Byte!)

Compared byte-for-byte against official stock [`devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf`](../../firmware/4.2.1/release.Drobo5N.4-2-1.tdf):

| Component | Status | Exact Details |
|---|---|---|
| **U-Boot (`UBSW`)** | ✅ **100% Untouched** | Not present in `4.2.1` `.tdf` — bootloader is never written |
| **TI MSP430 PMU Firmware** | ✅ **100% Untouched** | PMU flash is never modified |
| **`VXI2` (`vxWorks`)** | ✅ **100% Identical** | `7,696,633 B`, CRC-32 `0xecf43ae6` |
| **`LXKI` (`LxImage`)** | ✅ **100% Identical** | `3,199,632 B`, CRC-32 `0xd1ad3771` |
| **`LXFS` (`rootfs.jffs2`)** | ✅ **100% Identical** | `31,457,280 B`, CRC-32 `0x4eef3221` |
| **`RTPI` (`runesa.vxe`)** | 🔧 **1 Byte Changed** | File offset **`0x001255C3`** (`.tdf` offset **`0x0087C8E8`**) inside `HAManager::systemOperation`:<br>Original: `00 00 50 e3  0e 00 00 1a  07 00 a0 e1` (`cmp r0, #0; bne +0x38; mov r0, r7`)<br>Patched : **`00 00 50 e3  0e 00 00 ea  07 00 a0 e1`** (`cmp r0, #0; b +0x38; mov r0, r7`)<br>New `RTPI` CRC-32: `0x27ec90c7` |
| **`TDIH` 556-Byte Header** | 🔧 **16 Bytes Updated** | Standard IEEE CRC-32s & `flashCheckSignature` (`imageKey = 0x18812005`):<br>• Payload CRC-32: `0xd5e7cb93`<br>• Header Signature: `0xce2ce5e0`<br>• Header CRC-32: `0x41c49fa9` |

**Why we patched `0x001255C3` instead of global `InLabMode()` (`0x002AD05C`):**
Global `InLabMode()` has **212 callers** across `J1Replay`, `LockObject`, `Defragmenter`, `ZoneManager`, and `ClusterManager` (Drobo internal QA debug assertions). Flipping ONLY the single branch byte inside `HAManager::systemOperation` gives full remote console & LED control with **zero side effects on BeyondRAID storage or locking**!

---

## 3. Reproducing From Scratch (1 Command)

Anyone can reproduce this exact byte-for-byte file (`SHA-256: 627d59edf2bacecd2ea9701b487be98f2999941dee7758cc439a377c64bf9575`) from stock `4.2.1`:

```bash
python tools/drobo5n-leds/drobo5n_leds.py build-tdf \
    --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
    --out devices/drobo-5n/custom-firmware/v1/custom_5n_421_esacommand.tdf

python tools/tdf_pack.py verify devices/drobo-5n/custom-firmware/v1/custom_5n_421_esacommand.tdf
```

---

## 4. Flashing, Activating Light Shows & Rollback

### Flashing via Drobo Dashboard
1. Keep a backup of your internal removable **eUSB DOM (`/bd0`)** safe on your PC, and eject any irreplaceable data drives before your first flash.
2. Open **Drobo Dashboard → Tools → Manual Update** (or hold `Ctrl` / `Shift` while clicking **Check for Updates**) and select `custom_5n_421_esacommand.tdf`.
3. Wait for the Drobo 5N to finish updating and reboot back onto the network.

### Verifying & Launching Light Shows Over Ethernet (Zero SSH!)
```powershell
# 1. Confirm CmdID 51 is unlocked and live:
python tools/drobo5n-leds/drobo5n_leds.py test-net --host <5N_IP>

# 2. Launch the default 6-act "apeshit" light show over LAN (Ctrl+C restores normal LEDs):
python tools/drobo5n-leds/drobo5n_leds.py --mode net --host <5N_IP> --cycles 0

# 3. Try other presets or live hardware diagnostics:
python tools/drobo5n-leds/drobo5n_leds.py show cylon --mode net --host <5N_IP> --cycles 3
python tools/drobo5n-leds/drobo5n_leds.py show vu-meter --mode net --host <5N_IP> --cycles 3
python tools/drobo5n-leds/drobo5n_leds.py esa-cmd --mode net --host <5N_IP> showPMUState
python tools/drobo5n-leds/drobo5n_leds.py esa-cmd --mode net --host <5N_IP> help

# 4. Restore normal stock LEDs anytime:
python tools/drobo5n-leds/drobo5n_leds.py show restore --mode net --host <5N_IP>
```

> **What LEDs animate in `v1`?** All **10 Blue Capacity-Gauge LEDs** (arbitrary 10-bit hex patterns), the **Power LED** (Green/Amber/Red/Off), and **MSP430 Master PWM Brightness** (smooth breathing across the whole front panel), plus `CmdID 26` Blink Lights and `CmdID 76` Night Mode. The **5 individual Drive Bay LEDs** remain owned by VxWorks `LEDMan` in `v1` (direct 5-bay control is planned for `v2` and already works under Mainline Debian 13 `--mode i2c`).

### Returning to 100% Stock Firmware
- **Over Network (Easiest):** Flash known-good official [`release.Drobo5N.4-2-1.tdf`](../../firmware/4.2.1/release.Drobo5N.4-2-1.tdf) via Drobo Dashboard Manual Update. *(NEVER flash `4.3.0` or `4.3.1` — Drobo pulled both as bad releases!)*
- **Offline Emergency Rollback:** Pull the internal removable eUSB Flash DOM (`/bd0` FAT16) and restore your original backup image (or swap `runesa_prev.vxe` → `runesa.vxe` and `rtphdr_prev` → `rtphdr`). U-Boot and the MSP430 PMU are never modified by `v1`.

---

## Security Notice

Because `v1` unlocks `CmdID 51` over LAN TCP `5001` without authentication on the local network (matching Drobo Dashboard's unauthenticated `CmdID 30/61/77` architecture), **run `v1` only on a trusted private home/lab LAN** — never expose Drobo ports `5000–5002` to the public internet!
