# OpenDrobo "Immortal PMU" Firmware — Brownout-Proof `MSP430F2252` Guide & Builder

> [!WARNING]
> **STATUS: DESIGNED, BYTE-VERIFIED & UNIT-TESTED — LIVE HARDWARE BENCH TORTURE-TEST IN PROGRESS!**
> Every patch address, instruction, and CRC-16 below has been verified by full disassembly of [`PMU_Full_v307a.txt`](PMU_Full_v307a.txt) and automated offline unit tests ([`tools/test_immortal_pmu.py`](../../../../tools/test_immortal_pmu.py)). We are bench-testing it live on Acbace25's revived hardware before recommending it for production units. Provided **AS-IS** under GPL-3.0; always dump your original MSP430 flash first and **NEVER erase Info Segment A (`0x10C0`–`0x10FF`)**!

---

## 1. Why Stock Drobo PMU Firmware Self-Bricks (Proven 3-for-3 Across `5N`, `5N2`, and `5D`!)

1. **Silicon Reality of the `TI MSP430F2252`:**
   - The `MSP430F2252` **does NOT have a programmable `SVS` (`SVSCTL`) brownout supervisor** in hardware — only a fixed ~`1.35 V` `BOR`, which is far below the `2.2 V` minimum voltage required by its internal flash charge pump!
   - On reset, the `MSP430F2252` **hardware-locks its own flash (`FCTL3.LOCK = 1`)**. Flash can **NEVER** be corrupted unless CPU code explicitly writes the unlock password `0xA500` to `FCTL3` (`0x012C`) and fires the flash charge pump (`FCTL1 = 0xA502` Erase / `0xA540` Write).
2. **One Single Culprit in Stock `App_v122`:**
   - Auditing every `FCTL1`/`FCTL2`/`FCTL3` and `&0x1084` syscall reference across all `10,240` bytes of `App_v122` proves that **ONLY ONE function ever erases or writes flash at runtime: `writeInfoC` (`0xDD78`)** (called 7 times: boot init, `POWER_GOOD`, `SHUTDOWN_WAIT`, `batteryPanicShutdown`, UART `'S'`/`'F'`, and `FD`/`LD` PWM defaults).
   - When 12 V AC drops with a degraded or removed 18650 battery (`0 V < 3.20 V`), `App_v122` calls `writeInfoC` (`0xDD78`) on collapsing bulk capacitors — aborting `Info C` mid-write (`2/64` B on dead `5N2 #1`, `14/64` B on dead `5N #1`, `4/64` B on dead `5D #1`, `52/64` B on live `5N2` self-re-corruption!) and spraying `1 → 0` bit corruptions directly into **`Failsafe_v3`** (`0xF32C = 0x0000` on **3/3 dead boards across `5N`, `5N2`, and `5D`** + `0xF12C`/`0xF58A`/`0xF788`/`0xFB02` live on `5N2`!).
3. **The Cure:** If the `MSP430F2252` **never unlocks `FCTL3` at runtime**, it becomes **physically incapable of self-corrupting its own flash** — even with the internal 18650 battery completely removed!

---

## 2. User-Selectable 4-Layer "Immortal PMU" Architecture

Every layer below is **user-configurable** via [`tools/msp430-pmu/build_immortal_pmu.py`](../../../../tools/msp430-pmu/build_immortal_pmu.py) so you can choose the exact protection level and power-on behavior you want:

| Layer | CLI Option | What It Patches | Protection Level | Tradeoff / Bonus |
|---|---|---|---|---|
| **Layer 1: Zero-Flash-Write `App_v122`** ⭐ *(Core Fix — 8 bytes!)* | `--layer app-only` *(also included in `full-lockdown`)* | Replaces `writeInfoC` (`0xDD78`) with `MOV #0, R12 ; ADD #4, 0(SP) ; RET` (`0C 43 A1 52 00 00 30 41`) + recalculates App CRC-16 at `0xE7FE`. | **Eliminates 100% of runtime flash writes!** Booting, shutting down, or yanking 12 V with **no 18650 battery** can never fire the flash charge pump again. | Fan PWM, LED dimming, thermals, power button & Dashboard work 100% normally. Power-cycle counters & custom `FD`/`LD` defaults reset on cold 12 V unplug.<br>**BONUS:** Keeps stock `Failsafe_v3` untouched — compatible with **no-solder Drobo Dashboard `.tdf` software updates** (see Section 4)! |
| **Layer 2: Nuclear-Proof `Failsafe_v3` Lockdown** *(Spy-Bi-Wire Only)* | `--layer full-lockdown` | **Also** replaces `Failsafe_v3` `Syscall 9` (Flash Erase @ `0xF77C`) and `Syscall 10` (Flash Write @ `0xF800`) with `ADD #4, 0(SP) ; RET` (`A1 52 00 00 30 41`) + recalculates Failsafe CRC-16 at `0xFFDE`. | **Literally ZERO instructions anywhere in all `16 KiB` can ever unlock `FCTL3`!** Immune to brownouts, missing batteries, **AND** Trap B (`vxWorks` UART2 `S0` eager-erase bricking)! | Only an external Spy-Bi-Wire programmer (`MSP-FET430UIF`) can ever reflash the chip again — ideal since Drobo is defunct and `v122` is the final PMU firmware ever released. |
| **Layer 3: Battery-Removed Power-On Choice** | `--power-on stay-off` *(recommended)* **or** `--power-on auto` | Sets `initInfoCDefaults` byte 0 (`0xDC98`, used on every cold boot since `Info C` stays blank `0xFF`): `0x0080` = **Stay Off** (wait for rear power button); `0x0000` = **Auto-Boot** when 12 V AC returns. | Predictable, clean behavior when running **without an internal 18650 battery**. | Choose **`stay-off`** if you want the unit to stay powered down after an outage until you press the rear button, or **`auto`** for headless NAS auto-restart on a UPS! |
| **Layer 4: Protecting Your Drives (Outside PMU)** | External hardware | External **UPS** (+ OpenDrobo `v3 Hardened` auto-shutdown on 5N) + healthy 12 V power brick. | Protects **HDDs & BeyondRAID filesystem** when the internal 18650 is removed. | Immortal PMU makes the **motherboard unbrickable**; an external UPS keeps your **data** safe during outages. |

---

## 3. Exact Verified Byte-Level Patch Map (`PMU_Full_v307a.txt` Base)

| Address | Function / Field | Stock Bytes | Patched Bytes | Purpose |
|---|---|---|---|---|
| `0x1000`–`0x1001` | Info D `App` Download Version | `7A 00` (`122`) | `7A 00` (`122`) or `7B 00` (`123`) | `122` = silent to stock `vxWorks` (SBW); `123` = triggers 1-time auto-upgrade in patched `.tdf` and blocks stock `4.2.x` from ever downgrading it! |
| `0xDC98`–`0xDC99` | `initInfoCDefaults` byte 0 (`&0x02D2`) | `80 00` (`stay-off`) | `80 00` (`stay-off`) or `00 00` (`auto`) | Controls `&0x0206` bit `0` auto-boot flag at `0xD9D8` (`CMP.B #0, R14 ; JL skip`). |
| `0xDD78`–`0xDD7F` | `App_v122` `writeInfoC()` | `0A 12 0A 4C 0C 93 02 20` | **`0C 43 A1 52 00 00 30 41`** | `MOV #0, R12 ; ADD #4, 0(SP) ; RET` — **zero runtime flash writes!** |
| `0xE7FE`–`0xE7FF` | App CRC-16/XMODEM (`poly=0x1021, init=0`) | `E9 76` (`0x76E9`) | Auto-recalculated (`0x0F1D` for `v122` `stay-off`) | Validated by `Failsafe_v3` `validateAppCRC` (`0xF2E2`) on every boot. |
| `0xF77C`–`0xF781` | `Failsafe_v3` `Syscall 9` (Flash Erase) | `32 C2 03 43 92 53` | **`A1 52 00 00 30 41`** *(Layer 2 only)* | `ADD #4, 0(SP) ; RET` — never unlocks `FCTL3` or sets `FCTL1 = 0xA502`. |
| `0xF800`–`0xF805` | `Failsafe_v3` `Syscall 10` (Flash Write) | `32 C2 03 43 92 53` | **`A1 52 00 00 30 41`** *(Layer 2 only)* | `ADD #4, 0(SP) ; RET` — never unlocks `FCTL3` or sets `FCTL1 = 0xA540`. |
| `0xFFDE`–`0xFFDF` | Failsafe CRC-16/XMODEM | `CB D5` (`0xD5CB`) | Auto-recalculated (`0x6D3D` for `full-lockdown`) | Preserves exact Failsafe integrity checksum. |

*(Info Segment A `0x10C0`–`0x10FF` and Info Segment C `0x1040`–`0x107F` are **NEVER emitted** by `build_immortal_pmu.py`!)*

### Building Your Custom Image (`tools/msp430-pmu/build_immortal_pmu.py`)

```powershell
# 1. Nuclear-Proof Full Lockdown (Layer 1 + Layer 2 + Layer 3 Stay Off) — for TI UniFlash / MSP-FET430UIF:
python tools/msp430-pmu/build_immortal_pmu.py `
  --layer full-lockdown --power-on stay-off --version 122 `
  --out-txt PMU_Immortal_Full_v122_StayOff.txt

# 2. Nuclear-Proof Full Lockdown + Auto-Boot on AC Return (for headless NAS on a UPS):
python tools/msp430-pmu/build_immortal_pmu.py `
  --layer full-lockdown --power-on auto --version 122 `
  --out-txt PMU_Immortal_Full_v122_AutoBoot.txt

# 3. Universal App-Only v123 (Layer 1 + Stay Off + S-Record for future no-solder .tdf updater!):
python tools/msp430-pmu/build_immortal_pmu.py `
  --layer app-only --power-on stay-off --version 123 `
  --out-txt PMU_Immortal_App_v123_StayOff.txt `
  --out-srec App_Immortal_v124_StayOff.srec
```

---

## 4. Machine-Code Proof: Can Working Drobos Patch the PMU via a Normal Drobo Dashboard `.tdf` Software Update? **YES!**

Disassembling **`sysPmuInit`**, **`sendPmuVerCmd`**, **`pmuVerNeedsUpgrade`**, and **`pmuReprogram`** in unstripped Drobo `vxWorks` (`5N 4.2.1` @ `0x010AECF0`–`0x010AFF98`, `5D 4.2.3` @ `0x020AE8F8`–`0x020AFF88`, and `5N2` @ `0x010AEE98`) proves that **already-working Drobo 5N, 5N2, and 5D units CAN flash Layer 1 (`App_Immortal_v124`) purely through a standard Drobo Dashboard `.tdf` software update — ZERO disassembly, ZERO soldering, ZERO TI programmer!**

### Exact Mechanism Verified in `vxWorks` Disassembly
1. On every boot, `sysPmuInit()` calls **`sendPmuVerCmd()`** (`0x020AEAC4` on 5D `4.2.3`).
2. `sendPmuVerCmd()` reads the MSP430's current version via UART2 (`V` command → `1.0.0x307A`, where download version = `0x7A = 122`) and passes the target version hardcoded at `0x020AEB84`, `0x020AEBD0`, and `0x020AEC1C` (`mov r3, #0x7a`) into **`pmuVerNeedsUpgrade()`** (`0x020AE8F8`).
3. Inside `pmuVerNeedsUpgrade()`:
   ```asm
   cmp current_download_ver, target_download_ver   ; 0x020AE9B4
   bge up_to_date                                  ; 0x020AE9B8 -> "PMU is up to date for this %s board.\n"
   ; Otherwise prints: "PMU needs to be updated to DVT version 1.0.0x007b\n"
   ```
4. If `current < target` (e.g., stock **`122 < 123`**), `sendPmuVerCmd()` verifies DRAM doesn't need protection (`DramValidFlag` safety guard @ `0x020AECAC`), then calls **`pmuReprogram(1)`** (`0x020AFF88`) → **`pmuReprogramImage(Pmu_DVT_Firmware, 1)`** (`0x020AFB90`), which sends `'F'` to enter `Failsafe_v3`, streams all **`636` S-Record lines** of `Pmu_DVT_Firmware` over UART2 (`38400 8N1`), verifies CRC-16, and reboots cleanly!
5. **Why It Never Downgrades Later:** Because `pmuVerNeedsUpgrade()` uses **`bge` (`>=`)**, even if the user later flashes stock official `4.2.1` or `4.2.3` back, stock `vxWorks` evaluates **`123 >= 122` → `"PMU is up to date"`** and **NEVER overwrites `App_Immortal_v124`!**
6. **Exact In-Place `.tdf` Patch Footprint (Zero Size/Relocation Change in `vxWorks`!):**
   - Replace just **3 fixed-length S-Record ASCII strings** inside `Pmu_DVT_Firmware` (`S1131000...` version `122→123`, `S113DD70...` `writeInfoC` → `RET 0`, and `S113E7F0...` recalculated App CRC-16 — plus optional `S113DC90...` if choosing `auto` power-on!).
   - Patch the three `mov r3, #0x7a` instructions in `sendPmuVerCmd()` → `mov r3, #0x7b` (`123`).
   - Repack `vxWorks` into a standard `.tdf` using [`tools/tdf_pack.py`](../../../../tools/tdf_pack.py) (`imageKey = 0x18812005`).

### Honest Safety Caveats for the No-Solder `.tdf` Path
- **Layer 1 Only:** In-band UART2 updates only flash `App` (`0x1000` + `0xC000`–`0xE7FF`). They cannot modify `Failsafe_v3` (**Layer 2** requires `MSP-FET430UIF` over Spy-Bi-Wire). However, Layer 1 alone eliminates 100% of runtime `writeInfoC` brownouts!
- **One-Time 5-Second Flash Window (Trap B):** During the ~5-second UART2 S-Record transfer on first reboot, `Failsafe_v3`'s `S0` handler erases `App` before streaming `S1` lines. Power MUST stay uninterrupted during that reboot (always plug into a solid 12 V brick / UPS, and test on a bench unit with UART0 monitoring first!).
- **Cannot Fix Already-Bricked Boards:** If a board is already dead (`0xF32C = 0x0000` inside `Failsafe_v3`), it must be revived once via Spy-Bi-Wire (`MSP-FET430UIF`) — where you can flash **Layer 1 + Layer 2 (`full-lockdown`)** directly!
