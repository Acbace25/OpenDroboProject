# Drobo 5D ("Bumblebee") — Hardware Recovery Hub

> [!IMPORTANT]
> **3-FOR-3 FORENSIC PROOF & FULL HANDS-FREE REVIVAL VERIFIED LIVE (`2026-12-07`):**
> Dumped our bricked **Drobo 5D #1** (`MSP430F2252`, `U30`) strictly read-only AND **revived it back to full boot** using our hands-free countdown flasher ([`tools/msp430-pmu/msp430_sbw_flash.py`](../../../tools/msp430-pmu/README.md)) while holding the Spy-Bi-Wire probes directly onto `U30` with both hands! Proved **3-for-3 across ALL THREE Drobo Armada XP models (`5N2`, `5N`, and `5D`)** that the **EXACT SAME 2 bytes at `0xF32C..0xF32D` inside `Failsafe_v3` `validateAppCRC`** were zeroed from `B2 90` → `00 00` during an aborted `Info C` brownout write!

---

## 1. `MSP430F2252` PMU Hardware Recovery (`U30`)

Direct continuity probing on our physical Drobo 5D (`200-00038-005`) motherboard confirmed that the Drobo 5D uses the **exact same `U30` `TI MSP430F2252` (38-pin TSSOP), `100.000%` byte-identical `PMU_Full_v307a.txt` firmware (`0 / 10,304` diffs vs. 5N!), 1×4 unpopulated Spy-Bi-Wire (`SBW`) header, and adjacent 2-pin Blue Isolation Jumper** as the Drobo 5N and Drobo 5N2:

- ❌ **Correction on `J18`:** Multimeter continuity testing proved the 14-pin (`2×7`) **`J18`** header is **Armada XP JTAG** (zero continuity to `U30`).
- ✅ **True 1×4 `SBW` Header (board edge beside `J6` and the Thunderbolt edge, reading from board edge inward):**
  - **Pad 1 (Square):** `VCC` (`+2.95–2.99 V`, `U30` Pin 2)
  - **Pad 2:** `SBWTCK` (`U30` Pin 1 `TEST`) — *delicate through-hole pad; an intact shiny test via sits ~2 mm directly above Pad 2, or you can probe directly onto `U30` Pin 1!*
  - **Pad 3:** `SBWTDIO` (`U30` Pin 7 `RST/NMI`)
  - **Pad 4:** `GND` (`U30` Pins 4 & 15)
- ✅ **Adjacent 2-Pin Blue Isolation Jumper:** **MUST BE REMOVED** for Spy-Bi-Wire access (otherwise `RST/SBWTDIO` is clamped to `0.01 V`!).
- ✅ **Unified Firmware:** [`../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt`](../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt) (stock) or our customizable brownout-proof [**Immortal PMU (`immortal-pmu.md`)**](../../drobo-5n/firmware/pmu/immortal-pmu.md) — **ALWAYS keep Info Segment A (`0x10C0`–`0x10FF`) protected in TI UniFlash!**

---

## 2. Forensic Post-Mortem of Dead Drobo 5D #1 (`2026-12-07`) — 3-for-3 Proof!

Dumped strictly read-only (`ext_mV=2987`, `AUTOMATIC_IF`, `SLOW`) before touching a single byte:

| Memory Region | Address Range | Actual Dead Drobo 5D #1 Dump | Forensic Verdict |
|---|---|---|---|
| **Info Segment D** | `0x1000`–`0x103F` | `App_v122` (`0x007A`), `entry=0xE5F0` | ✅ Intact |
| **`App_v122` Main Flash** | `0xC000`–`0xE7FF` | **`0 / 10,240` diffs** vs. `PMU_Full_v307a.txt` (`CRC 0x76E9 == OK`) | ✅ Intact |
| **Info Segment A** (Factory DCO Cal) | `0x10F8`–`0x10FF` | **`73 8F 7C 8E 6F 8D B7 86`** | ✅ Intact (backed up!) |
| **🔥 Info Segment C** | **`0x1040`–`0x107F`** | **`02 01 14 C4 FF FF ... FF`** (only **4 / 64 bytes** written; `0x1044`–`0x107F` blank `0xFF`, magic `0xD36C` missing!) | ❌ **Brownout aborted `writeInfoC` mid-write!** |
| **🔥 `Failsafe_v3` `validateAppCRC`** | **`0xF32C`–`0xF32D`** | **`00 00`** (expected **`B2 90`** = `CMP #0xC000, &0x100A`) + `0xF39E..0xF39F` (`82 4F` → `00 00`) + `0xED10` (`1D` → `0D`) | ❌ **3-FOR-3 EXACT `0xF32C = 00 00` CORRUPTION!** |

### Exact CRC-16 Proof Across All 3 Bricked Drobo Models
Restoring ONLY those corrupted `1 → 0` bytes (`0xF32C`, `0xF39E`, `0xED10`) turns our dead 5D's Failsafe CRC-16 from `0x476B` back into the **EXACT factory CRC stored at `0xFFDE` (`0xEB52`)!**

| Dead Board | Original App | `Info C` (`0x1040`) Written Before Brownout | `0xF32C` (`validateAppCRC`) | Other `1 → 0` Corruptions in Failsafe | Status |
|---|---|---|---|---|---|
| **Drobo 5N2 #1** (`DRA171802300677`) | `App_v120` (intact) | **2 / 64 B** (`00 E0 FF...`) | **`00 00`** (was `B2 90`) | `0xFFFC` (`B8→28`) | ✅ **100% REVIVED (Online in Dashboard!)** |
| **Drobo 5N #1** (`DRA165101A00178`) | `App_v120` (intact) | **14 / 64 B** (`02 51 ... 00 00 FF...`) | **`00 00`** (was `B2 90`) | None (exact `0xEB52`!) | ✅ **100% REVIVED (Online in Dashboard!)** |
| **Drobo 5D #1** *(this board)* | **`App_v122`** (intact!) | **4 / 64 B** (`02 01 14 C4 FF...`) | **`00 00`** (was `B2 90`) | `0xF39E` (`82 4F→00 00`), `0xED10` (`1D→0D`) | ✅ **100% REVIVED (Hands-Free Probe Flash → Green Power + Bay 1 Red!)** |

### Live Revival Result (`2026-12-07`) — Revived Hands-Free With `msp430_sbw_flash.py`!

Using our 10-second countdown flasher (`msp430_sbw_flash.py`) while manually holding probes onto `U30` (bypassing the lifted Pad 2 through-hole!), the dead **Drobo 5D #1** flashed cleanly with `Info A` (`73 8F 7C 8E 6F 8D B7 86`) 100% preserved and **booted cleanly straight back to Green Power LED + Top Drive Bay Red ("Add a drive")!**

![Revived Drobo 5D motherboard booted cleanly with bright green power LED and bay 1 red](photos/revived_5d_ready_red_bay.jpg)

---

## 3. Related Guides & Tools

- [**Stock `4.2.3` + Immortal PMU `.tdf` Software Updater (`../pmu/README.md`)**](../pmu/README.md) 🛡️ — Pre-built `stock_5D_423_immortal_pmu_v123.tdf` + plain-English tradeoffs & walkthrough!
- [**Shared Armada XP `MSP430F2252` PMU Hub (`devices/pmu/armada-xp-msp430f2252/`)**](../../pmu/armada-xp-msp430f2252/README.md) · [**4-Layer Immortal PMU Options**](../../pmu/armada-xp-msp430f2252/immortal-pmu.md)
- [**Photo-Illustrated `SBW` Pinout, Blue Jumper & `MSP-FET430UIF` Wiring (`devices/drobo-5n2/hardware-recovery/`)**](../../drobo-5n2/hardware-recovery/README.md) 🔥
- [**Unified PMU Reflash Guide (`../../drobo-5n/pmu-recovery.md`)**](../../drobo-5n/pmu-recovery.md) · [**MSP430 Death Analysis (`../../drobo-5n/pmu-battery-and-death-analysis.md`)**](../../drobo-5n/pmu-battery-and-death-analysis.md)
- [**Zero-Dependency Read-Only Dumper & Immortal Builder (`tools/msp430-pmu/`)**](../../../tools/msp430-pmu/README.md)
- [**Complete 34-Photo Teardown & Silicon Guide (`../teardown-guide.md`)**](../teardown-guide.md) · [**Internal `982 MiB` Apacer eUSB DOM (`../dom/README.md`)**](../dom/README.md)
