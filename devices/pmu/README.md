# Drobo Power Management Units (`devices/pmu/`)

Drobo's Power Management Unit (PMU) hardware and firmware are **shared across entire device families** rather than unique to a single model. Static firmware reverse engineering of **all 13 archived Drobo firmware lines** proved that **all 10 modern ARM32 Drobo models** share **two closely related TI MSP430 families** — and **ALL 10 suffer from the exact same `writeInfoC` brownout-death bug** (`0A 12 0A 4C 0C 93 02 20 3C 43 20 3C 3E 40 40 10` calling Failsafe Jump Table `&0x1084` to erase/rewrite Info Segment C at `0x1040` on every power transition)!

---

## Complete TI MSP430 PMU Family Matrix (All Drobo Models)

| Family | PMU Silicon & Flash Map | Stock App & CRC-16/XMODEM | `writeInfoC` Bug Site | Supported Models | Status |
|---|---|---|---|---|---|
| [**Family A — `armada-xp-msp430f2252/`**](armada-xp-msp430f2252/README.md) 🔥 | **TI `MSP430F2252`** (16 KiB `0xC000..0xE7FE`, `hdr=2`) | `App_v122` (`0x007A`, CRC `0x76E9`) → Immortal **`v124`** (`0x007C`, CRC `0x04A4`, guaranteed `stay-off`) | **`0xDD78`** (`S113DD70`) | **Drobo 5N** (`4.2.1`), **Drobo 5N2** (`4.2.2`), **Drobo 5D** (`4.2.3`), **Drobo 5D3** (`4.2.3`, `'Marvin'`) | ✅ **LIVE-PROVEN on 4 boards (`5N`, `5N2 x2`, `5D`) + 100% byte-identical on `5D3`!** |
| **Family A-Mini (`MSP430F2252`)** | **TI `MSP430F2252`** (16 KiB `0xC000..0xE7FE`, `hdr=2`) | `App_v120` (`0x0078`, CRC `0xB003`) → Immortal **`v121`** (`0x19D7`) | **`0xDCCE`** (`S113DCC0`) | **Drobo Mini** (`3.5.5`, `'5D/Mini'`) | ✅ **Tier 1 CPU-PROVEN (`6` → `0` `FCTL3` unlocks, live `1.0.0x3079`)** *(awaiting physical HW test)* |
| [**Family B-4D (`armada-385-msp430f2272/`)**](armada-385-msp430f2272/README.md) 🆕 | **TI `MSP430F2272`** (32 KiB `0x8000..0xDFFE`, `hdr=4`, UART `'V'` fam `0x03`) | `App_v111` (`0x006F`, CRC `0x1AB0`) → Immortal **`v112`** (`0x4692`) | **`0x9D44`** (`S1139D40`) | **Drobo 5C** (`4.2.3`), **Drobo Gen3** (`4.2.3`) *(100% bit-exact `'4D'` firmware!)* | ✅ **Tier 1 CPU-PROVEN (`4` → `0` `FCTL3` unlocks, `3/3` checks)** *(awaiting physical HW test)* |
| [**Family B-8Bay (`armada-385-msp430f2272/`)**](armada-385-msp430f2272/README.md) 🆕 | **TI `MSP430F2272`** (32 KiB `0x8000..0xDFFE`, `hdr=4`, UART `'V'` fam `0x04`) | `App_v111` (`0x006F`, CRC `0x1716`) → Immortal **`v112`** (`0xE25D`) | **`0x9C76`** (`S1139C70`) | **Drobo 8D** (`4.2.3`, `'Gerty'`), **Drobo B810n** (`4.2.2`, `'Kryten'`), **Drobo B810i** (`2.0.1`, `'Heatwave'`) | ✅ **Tier 1 CPU-PROVEN (`4` → `0` `FCTL3` unlocks, `3/3` `R2`/`R3` checks FIXED!)** *(awaiting physical HW test)* |
| [**Legacy 8-Bay / Pro (`MSP430F2132`)**](../drobo-b800fs/pmu/README.md) 🆕 | **TI `MSP430F2132`** (8 KiB `0xE000..0xF4F7`, 28-pin TSSOP `U47`, `2× LM95234` I²C) | `MVT 1.009.00192 [2]` (`0xE000..0xF4F7`, `5,368 B`) → Tier 1 Immortal **`1.009.00193`** | **`0xE876`** (`writeInfoB` → `Info B 0x1080`) | **Drobo B800fs**, **DroboPro FS**, **DroboPro**, **Drobo B800i** | ✅ **LIVE SILICON `Info B` CORRUPTION PROVEN (`65535 Failed cycles` / `7158278h`) + Tier 1 CPU-PROVEN (`2` → `0` `FCTL3` unlocks)** *(do NOT flash silicon until `Failsafe_v2` `0xF600..0xFFFF` CRC is dumped!)* |
| **Other Legacy Models** | Non-MSP430 supervisors | — | — | `Gen1`, `Gen2`, `Drobo S`, `FS`, `B1200i` | ❌ **Do NOT use `MSP430F2252`/`F2272` images on legacy models!** |

> [!TIP]
> **One Command Patches ANY of the 10 Modern Models!**
> Download your model's official known-good stock `.tdf` (never `4.3.0` / `4.3.1`!) and run:
> ```bash
> python tools/msp430-pmu/patch_tdf_immortal_pmu.py --base release.Drobo5D3.4-2-3.tdf --out 5D3_immortal_pmu.tdf
> ```
> The patcher automatically detects Family A (`v122→v123`), Family A-Mini (`v120→v121`), or Family B (`v111→v112`), preserves the hardware family ID byte in UART `'V'`, neutralizes `writeInfoC`, recalculates CRC-16/XMODEM, patches `sendPmuVerCmd`, and verifies the output `.tdf` IEEE CRC-32!

---

## Quick Links

- [**Armada XP `MSP430F2252` Family Hub (`5N` / `5N2` / `5D` / `5D3`)**](armada-xp-msp430f2252/README.md) — Unified Spy-Bi-Wire pinout, Blue Isolation Jumper, **4-for-4 forensic proof**, and hands-free flasher!
- [**Armada 385 / XP `MSP430F2272` Family B Hub (`5C` / `Gen3` / `8D` / `B810n` / `B810i`)**](armada-385-msp430f2272/README.md) 🆕 — Live Tier 1 CPU proof (`4` → `0` `FCTL3` flash unlocks) & fixed `3/3` `R2`/`R3` `sendPmuVerCmd` patcher!
- [**Drobo B800fs / ProFS / DroboPro `MSP430F2132` PMU Dossier (`devices/drobo-b800fs/pmu/README.md`)**](../drobo-b800fs/pmu/README.md) 🆕 — Live silicon `Info B` corruption proof (`65535 Failed cycles` / `7158278h`), `MVT 1.009.00192` disassembly (`0xE876` `writeInfoB` + `2× LM95234` @ `0x18`/`0x4E`), and Tier 1 Immortal PMU (`0` `FCTL3` unlocks)!
- [**OEM Internal Battery Pack Reference (`oem-batteries.md`)**](oem-batteries.md) 🔋 — Physical photos, part numbers (`668-00008-001`, `668-00009-001`, `55-002011-01`), cells (`Panasonic CGR18650 CH`, `Samsung INR18650-20Q`, `7500 mAh` 3-cell DroboPro pack), and safe battery-removal notes.
- [**OpenDrobo "Immortal PMU" 4-Layer Firmware & Builder**](armada-xp-msp430f2252/immortal-pmu.md) 🛡️ — User-selectable brownout-proof PMU options (`app-only`, `full-lockdown`, `stay-off`/`auto`).
- [**No-Solder Stock `.tdf` Immortal PMU Software Updater (All 10 MSP430 Models)**](armada-xp-msp430f2252/tdf-software-updater.md) — Live-verified across **4 physical boards / 3 models** (`5N`, `5N2`, `5D`) and static-verified across `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810n`, and `B810i`!
- [**PMU CLI Tools (`tools/msp430-pmu/`)**](../../tools/msp430-pmu/README.md) — `msp430_sbw_dump.py`, `msp430_sbw_flash.py` (hands-free countdown!), `build_immortal_pmu.py`, and `patch_tdf_immortal_pmu.py`.
