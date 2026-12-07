# Drobo 5N ("Shockwave") — Hardware Recovery Hub

> [!IMPORTANT]
> **FULL DEAD-TO-DASHBOARD RESURRECTION VERIFIED LIVE (`2026-12-07`):**
> On **Acbace25's hardware bench**, a completely bricked **Drobo 5N (`DRA165101A00178`)** was dumped strictly read-only over Spy-Bi-Wire (`MSP-FET430UIF` + [`tools/msp430-pmu/msp430_sbw_dump.py`](../../../tools/msp430-pmu/msp430_sbw_dump.py)), forensically proven to have the **EXACT SAME 2-byte `0xF32C = 0x0000` corruption** as our dead Drobo 5N2 (**1-in-65,536 CRC-16 `0xEB52` proof!**) plus brownout-aborted `Info C`, reflashed with [`PMU_Full_v307a.txt`](../firmware/pmu/PMU_Full_v307a.txt) via TI UniFlash `9.7.2` (protecting Info A), and **booted straight into official Drobo Dashboard (`4.2.1-8.123.114095`) on the very first try!**

---

## 1. `MSP430F2252` PMU Hardware Recovery (`U30`)

Direct continuity probing on physical Drobo 5N, 5N2, and 5D motherboards confirmed that all three share the **exact same `U30` `TI MSP430F2252` (38-pin TSSOP) + 1×4 unpopulated Spy-Bi-Wire (`SBW`) header + adjacent 2-pin Blue Isolation Jumper**:

- ❌ **`J18` (14-pin `2×7`)** is Armada XP JTAG (NOT MSP430).
- ✅ **1×4 `SBW` Header (from board edge inward toward `J6`):**
  - **Pad 1 (Square):** `VCC` (`+2.95–2.97 V`, `U30` Pin 2)
  - **Pad 2:** `SBWTCK` (`U30` Pin 1 `TEST`)
  - **Pad 3:** `SBWTDIO` (`U30` Pin 7 `RST/NMI`)
  - **Pad 4:** `GND` (`U30` Pins 4 & 15)
- ✅ **Adjacent 2-Pin Blue Isolation Jumper:** **MUST BE REMOVED** for Spy-Bi-Wire access (otherwise `RST/SBWTDIO` is clamped to `0.01 V`!). Replace when finished with bench flashing.
- ✅ **Unified Firmware:** [`../firmware/pmu/PMU_Full_v307a.txt`](../firmware/pmu/PMU_Full_v307a.txt) (`App_v122` + `Failsafe_v3`) — **ALWAYS keep Info Segment A (`0x10C0`–`0x10FF`) protected!**

---

## 2. Forensic Post-Mortem of Dead Drobo 5N #1 (`DRA165101A00178`) — 2-for-2 Smoking Gun!

Before erasing a single byte, we dumped `5N #1` strictly read-only (`ext_mV=2972`, `SPYBIWIRE_IF`, `SLOW`):

| Memory Region | Address Range | Actual Dead Drobo 5N #1 Dump | Forensic Verdict |
|---|---|---|---|
| **Info Segment D** | `0x1000`–`0x103F` | `App_v120` (`0x0078`), `entry=0xE604` | ✅ Intact |
| **`App_v120` Main Flash** | `0xC000`–`0xE7FF` | Stored CRC `0xB003` == Computed **`0xB003`** | ✅ Intact |
| **Info Segment A** (Factory DCO Cal) | `0x10F6`–`0x10FF` | `B5 8A 7A 8F 86 8E 75 8D BB 86` | ✅ Intact (backed up!) |
| **🔥 Info Segment C** | **`0x1040`–`0x107F`** | **`02 51 07 53 01 A4 00 08 04 D5 04 DE 00 00 FF FF ...`** (**14 / 64 bytes** written; `0x104E`–`0x107F` blank `0xFF`, magic `0xD36C` missing!) | ❌ **Brownout aborted `writeInfoC` mid-write!** |
| **🔥 `Failsafe_v3` `validateAppCRC`** | **`0xF32C`–`0xF32D`** | **`00 00`** (expected **`B2 90`** = `CMP #0xC000, &0x100A`) | ❌ **EXACT SAME 2-BYTE CORRUPTION AS DEAD 5N2 #1!** |

### 1-in-65,536 Mathematical Proof (2-for-2 Across Independent Boards!)
- Diffing all `16,384` bytes of dead **`5N #1`** Main Flash against dead **`5N2 #1`** Main Flash showed **ONLY 1 BYTE OF DIFFERENCE** (`0xFFFC`: `5N = 0xB8` intact NMI vector `0xFDB8`, `5N2 = 0x28` 2-bit `1→0` glitch).
- On **`5N #1`**, changing **ONLY those 2 bytes (`0xF32C`: `00 00` → `B2 90`)** changes the Failsafe CRC-16 from `0x6C37` to **`0xEB52` — an EXACT 100% match to the factory CRC stored at `0xFFDE` (`0xEB52`)!** Every other byte in all `16,384` bytes of Main Flash was untouched — proving with 1-in-65,536 certainty that **both independent dead boards suffered `0xF32C = 0x0000` corruption + aborted `Info C` write!**

---

## 3. Live Revival Result (`2026-12-07`) — First-Try Boot Into Drobo Dashboard!

After reflashing [`PMU_Full_v307a.txt`](../firmware/pmu/PMU_Full_v307a.txt) via TI UniFlash `9.7.2` (protecting Info A), removing the SBW leads, replacing the Blue Jumper, and connecting a clean 5N DOM + Ethernet:
- **Fan immediately ran at normal quiet speed** (no longer stuck at 100%!).
- **Green power LED + Blue capacity LEDs swept cleanly**, finishing at **Green Power + Top Bay Red ("Add a drive")**.
- **Official Drobo Dashboard immediately discovered and connected to `Drobo 5N` (`DRA165101A00178`, `FW 4.2.1-8.123.114095`) over Ethernet!**

![Revived Drobo 5N sweeping blue capacity LEDs on first boot](photos/revived_5n_blue_leds_boot.jpg)

![Revived Drobo 5N ready at green power LED and bay 1 red](photos/revived_5n_ready_red_bay.jpg)

![Revived Drobo 5N online in official Drobo Dashboard over Ethernet](photos/revived_5n_dashboard_online.jpg)

---

## 4. Related Guides & Tools

- [**Full `SBW` Pinout Photos, Blue Jumper & `MSP-FET430UIF` Wiring (`devices/drobo-5n2/hardware-recovery/`)**](../../drobo-5n2/hardware-recovery/README.md) 🔥
- [**Unified PMU Reflash & Troubleshooting Guide (`../pmu-recovery.md`)**](../pmu-recovery.md)
- [**MSP430F2252 Battery Logic & "Dead Drobo" Disassembly Proof (`../pmu-battery-and-death-analysis.md`)**](../pmu-battery-and-death-analysis.md)
- [**Zero-Dependency Read-Only Flash Dumper (`tools/msp430-pmu/`)**](../../../tools/msp430-pmu/README.md)
- [**Serial Console & `U-Boot` Guide (`../serial-and-uboot.md`)**](../serial-and-uboot.md) · [**Internal Apacer eUSB DOM (`../dom/README.md`)**](../dom/README.md) · [**MSP430 UART2 Protocol (`../pmu-msp430-protocol.md`)**](../pmu-msp430-protocol.md)
