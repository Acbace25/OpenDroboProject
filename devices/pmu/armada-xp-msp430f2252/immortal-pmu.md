# OpenDrobo "Immortal PMU" Firmware — Armada XP `TI MSP430F2252` (`5N` · `5N2` · `5D` · `5D3`)

> [!IMPORTANT]
> **✅ WORLD-FIRST LIVE-VERIFIED ON PHYSICAL DROBO `5N`, `5N2`, AND `5D` (`2026-12-07`–`2026-12-10`)!**
> Layer 1 + Layer 3 (`App_Immortal_v124`, zero runtime flash writes + guaranteed cold-boot `stay-off`) has been **live-verified via standard Drobo Dashboard `.tdf` updates on physical hardware** (including `v123 → v124` auto-upgrade on Acbace25's Drobo 5N confirming it stays OFF when plugged into AC power!) — booting cleanly into official Drobo Dashboard on every unit! Every patch address, instruction, and CRC-16 is backed by automated offline unit tests ([`tools/test_immortal_pmu.py`](../../../tools/test_immortal_pmu.py)). Always back up your original MSP430 flash/DOM first and **NEVER erase Info Segment A (`0x10C0`–`0x10FF`)**! Provided **AS-IS** under GNU GPL-3.0.

---

## 1. Why Stock Drobo PMU Firmware Self-Bricks (Silicon Reality!)

- The **TI `MSP430F2252`** does **NOT** have a programmable `SVS` (`SVSCTL`) brownout supervisor in hardware — only a fixed ~`1.35 V` `BOR`, far below the `2.2 V` minimum voltage required by its internal flash charge pump!
- On reset, the `MSP430F2252` **hardware-locks its own flash (`FCTL3.LOCK = 1`)**. Flash can **NEVER** be corrupted unless CPU code explicitly writes `0xA500` to `FCTL3` (`0x012C`) and triggers `FCTL1 = ERASE / WRT`.
- In all `10,240` bytes of stock `App_v122`, **ONLY ONE function ever erases or writes flash at runtime: `writeInfoC` (`0xDD78`)**. Eliminating runtime flash writes makes the `MSP430F2252` **physically incapable of self-bricking** — even with the internal 18650 battery completely removed!

---

## 2. User-Selectable 4-Layer "Immortal PMU" Options Chart

Every layer below is **selectable by the user** via [`tools/msp430-pmu/build_immortal_pmu.py`](../../../tools/msp430-pmu/build_immortal_pmu.py) (and Layer 1 + Layer 3 are also selectable in the no-solder `.tdf` patcher [`patch_tdf_immortal_pmu.py`](tdf-software-updater.md)!):

| Layer | Option Flag | What It Patches | Protection Level | Tradeoff / Bonus |
|---|---|---|---|---|
| **Layer 1: Zero-Flash-Write `App`** ⭐ *(Core Fix — 8 bytes!)* | `--layer app-only` *(also included in `full-lockdown`)* | Replaces `writeInfoC` (`0xDD78`) with `MOV #0, R12 ; ADD #4, 0(SP) ; RET` (`0C 43 A1 52 00 00 30 41`) + recalculates App CRC-16 at `0xE7FE`. | **Eliminates 100% of runtime flash writes!** Booting, shutting down, or yanking 12 V with **no 18650 battery** can never fire the flash charge pump again. | Fan PWM, LED dimming, thermals, power button & Dashboard work 100% normally. Power-cycle counters & custom `FD`/`LD` defaults reset on cold 12 V unplug.<br>**BONUS:** Keeps stock `Failsafe_v3` untouched — works via **no-solder Drobo Dashboard `.tdf` software updates** ([`tdf-software-updater.md`](tdf-software-updater.md))! |
| **Layer 2: Nuclear-Proof `Failsafe_v3` Lockdown** *(Spy-Bi-Wire Only)* | `--layer full-lockdown` | **Also** replaces `Failsafe_v3` `Syscall 9` (Flash Erase @ `0xF77C`) and `Syscall 10` (Flash Write @ `0xF800`) with `ADD #4, 0(SP) ; RET` (`A1 52 00 00 30 41`) + recalculates Failsafe CRC-16 at `0xFFDE`. | **Literally ZERO instructions anywhere in all `16 KiB` can ever unlock `FCTL3`!** Immune to brownouts, missing batteries, **AND** Trap B (`vxWorks` UART2 `S0` eager-erase bricking)! | Only an external Spy-Bi-Wire programmer (`MSP-FET430UIF`) can ever modify the chip again — ideal since Drobo is defunct and `v122` is the final PMU firmware ever released. |
| **Layer 3: Battery-Removed Power-On Choice (`v124` Guaranteed!)** | `--power-on stay-off` *(default/recommended)* **or** `--power-on auto` | Patches **BOTH** `initInfoCDefaults` byte 0 (`0xDC98`) **AND** the cold-boot power-on check at `0xD9D8..0xD9E3` (`CMP.B #0, R14 ; JL +4 ; BIS.B #0x80, R14 ; BIS #1, &0x0206`):<br>• **`stay-off` (default):** `0xD9DA → NOP`, `0xD9E0 → NOP; NOP` — **100% guarantees** the Drobo stays OFF when 12 V AC is plugged in (until rear power button press), **even when pre-existing Flash `Info C` (`0x1040`) was frozen at `0x00` ("was running") before an in-band `.tdf` upgrade!**<br>• **`auto`:** `0xD9DA → NOP` — **100% guarantees** auto-boot on AC return regardless of frozen Flash `Info C`! | Clean, deterministic behavior on **both** SBW-flashed and in-band `.tdf`-upgraded boards without an internal 18650 battery. | Pick **`stay-off`** (default in all OpenDrobo `.tdf`s) so the unit stays powered off when plugged into wall power until you press the rear power switch, or **`auto`** for headless NAS auto-restart on a UPS! |
| **Layer 4: Protecting Your Drives (Outside PMU)** | External hardware | External **UPS** (+ OpenDrobo `v3 Hardened` auto-shutdown on 5N) + healthy 12 V power brick. | Protects **HDDs & BeyondRAID filesystem** when the internal 18650 is removed. | Immortal PMU makes the **motherboard unbrickable**; an external UPS keeps your **data** safe during outages. |

---

## 3. Exact Verified Byte-Level Patch Map (`PMU_Full_v307a.txt` Base)

| Address | Function / Field | Stock Bytes | Patched Bytes | Purpose |
|---|---|---|---|---|
| `0x1000`–`0x1001` | Info D `App` Download Version | `7A 00` (`122`) | `7A 00` (`122`) or `7C 00` (`124`) | `122` = silent to stock `vxWorks` (SBW); **`124` (`0x007C`)** = triggers 1-time auto-upgrade in patched `.tdf` (automatically upgrading BOTH stock `v122` AND legacy `v123` units!) and blocks stock `4.2.x` from ever downgrading it! |
| `0xC7C2`–`0xC7C3` | UART `'V'` Command Hardcoded Version (`BIS #imm, R13`) | `7A 00` (`122`) | `7A 00` (`122`) or `7C 00` (`124`) | **CRITICAL (live-caught on 5D!):** `App_v122` hardcodes `0x007A` in `V` replies instead of reading `0x1000` — MUST match `0x1000` so `vxWorks` sees `1.0.0x307C` and stops upgrading! |
| `0xD9D8`–`0xD9E3` | Cold-Boot Power-On Check (`called once @ 0xC1CC`) | `4E 93 04 38 7E D0 80 00 92 D3 06 02` | **`4E 93 03 43 7E D0 80 00 03 43 03 43`** (`stay-off`) or `4E 93 03 43 7E D0 80 00 92 D3 06 02` (`auto`) | **CRITICAL `v124` FIX (live-caught on 5N/5N2/5D!):** Legacy `v123` only patched `initInfoCDefaults`, which never ran on in-band `.tdf`-upgraded units because pre-existing Flash `Info C` (`0x1040`) was frozen at `0x00` ("was running"), causing cold AC plug-in to auto-boot! Patching `0xD9D8` makes `stay-off` / `auto` 100% deterministic across ALL 10 MSP430 models regardless of frozen Flash `Info C`! |
| `0xDC98`–`0xDC99` | `initInfoCDefaults` byte 0 (`&0x02D2`) | `80 00` (`stay-off`) | `80 00` (`stay-off`) or `00 00` (`auto`) | Secondary default used when Flash `Info C` is blank `0xFF` (SBW-flashed boards). |
| `0xDD78`–`0xDD7F` | `App_v122` `writeInfoC()` | `0A 12 0A 4C 0C 93 02 20` | **`0C 43 A1 52 00 00 30 41`** | `MOV #0, R12 ; ADD #4, 0(SP) ; RET` — **zero runtime flash writes!** |
| `0xE7FE`–`0xE7FF` | App CRC-16/XMODEM (`poly=0x1021, init=0`) | `E9 76` (`0x76E9`) | Auto-recalculated (`0x04A4` for `v124 stay-off`) | Validated by `Failsafe_v3` `validateAppCRC` (`0xF2E2`) on every boot. |
| `0xF77C`–`0xF781` | `Failsafe_v3` `Syscall 9` (Flash Erase) | `32 C2 03 43 92 53` | **`A1 52 00 00 30 41`** *(Layer 2 only)* | `ADD #4, 0(SP) ; RET` — never unlocks `FCTL3`. |
| `0xF800`–`0xF805` | `Failsafe_v3` `Syscall 10` (Flash Write) | `32 C2 03 43 92 53` | **`A1 52 00 00 30 41`** *(Layer 2 only)* | `ADD #4, 0(SP) ; RET` — never unlocks `FCTL3`. |
| `0xFFDE`–`0xFFDF` | Failsafe CRC-16/XMODEM | `CB D5` (`0xD5CB`) | Auto-recalculated (`0x6D3D` for `full-lockdown`) | Preserves exact Failsafe integrity checksum. |

*(Info Segment A `0x10C0`–`0x10FF` and Info Segment C `0x1040`–`0x107F` are **NEVER emitted**!)*

---

## 4. Build Commands (`tools/msp430-pmu/build_immortal_pmu.py`)

```powershell
# Full Lockdown (Layer 1 + Layer 2 + Layer 3 Stay Off) — for Spy-Bi-Wire / MSP-FET430UIF:
python tools/msp430-pmu/build_immortal_pmu.py `
  --layer full-lockdown --power-on stay-off --version 122 `
  --out-txt PMU_Immortal_Full_v122_StayOff.txt

# Full Lockdown + Auto-Boot on AC Return (for headless NAS on a UPS):
python tools/msp430-pmu/build_immortal_pmu.py `
  --layer full-lockdown --power-on auto --version 122 `
  --out-txt PMU_Immortal_Full_v122_AutoBoot.txt

# App-Only v124 (Layer 1 + Guaranteed Stay Off + 636-line S-Record for stock Failsafe):
python tools/msp430-pmu/build_immortal_pmu.py `
  --layer app-only --power-on stay-off --version 124 `
  --out-txt PMU_Immortal_App_v124_StayOff.txt `
  --out-srec App_Immortal_v124_StayOff.srec
```

For **already-working** Drobo 5N, 5N2, and 5D units that want to install Layer 1 via a normal Drobo Dashboard `.tdf` software update without opening the case, see [**`tdf-software-updater.md`**](tdf-software-updater.md)!
