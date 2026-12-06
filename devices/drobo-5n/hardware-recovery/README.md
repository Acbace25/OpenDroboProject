# Drobo 5N ("Shockwave") — Hardware Recovery Hub

Board-level hardware recovery, **TI `MSP430F2252`** Spy-Bi-Wire reflashing, internal eUSB DOM rescue, and `JP3` UART0 / `U-Boot` recovery for the **Drobo 5N**.

---

## 1. `MSP430F2252` PMU Hardware Recovery (`U30`)

Direct continuity probing on our physical Drobo 5N motherboard (`2026-12-06`) confirmed that the Drobo 5N shares the **exact same `U30` `TI MSP430F2252` (38-pin TSSOP) + 1×4 unpopulated Spy-Bi-Wire (`SBW`) header + adjacent 2-pin Blue Isolation Jumper** as the Drobo 5N2 and Drobo 5D!

- ❌ **`J18` (14-pin `2×7`)** is Armada XP JTAG (NOT MSP430).
- ✅ **1×4 `SBW` Header (from board edge inward toward `J6`):**
  - **Pad 1 (Square):** `VCC` (`+2.95–2.97 V`, `U30` Pin 2)
  - **Pad 2:** `SBWTCK` (`U30` Pin 1 `TEST`)
  - **Pad 3:** `SBWTDIO` (`U30` Pin 7 `RST/NMI`)
  - **Pad 4:** `GND` (`U30` Pins 4 & 15)
- ✅ **Adjacent 2-Pin Blue Isolation Jumper:** **MUST BE REMOVED** during Spy-Bi-Wire dumping/flashing (otherwise `RST/SBWTDIO` is clamped to `0.01 V`!) and **REPLACED** to boot normally!
- ✅ **Unified Firmware:** [`../firmware/pmu/PMU_Full_v307a.txt`](../firmware/pmu/PMU_Full_v307a.txt) (`App_v122` + `Failsafe_v3`) — **protect Info Segment A (`0x10C0`–`0x10FF`)!**

### Full Step-by-Step Guides & Tools
- [**Photo-Illustrated `SBW` Pinout, Blue Jumper, `MSP-FET430UIF` Wiring & World-First 5N2 Forensic Revival**](../../drobo-5n2/hardware-recovery/README.md) 🔥 *(Same 1×4 `SBW` header, Blue Jumper, `MSP430F2252` chip, and `PMU_Full_v307a.txt` firmware!)*
- [**Unified PMU Reflash & Troubleshooting Guide (`../pmu-recovery.md`)**](../pmu-recovery.md)
- [**MSP430F2252 Battery Logic & "Dead Drobo" Disassembly Proof (`../pmu-battery-and-death-analysis.md`)**](../pmu-battery-and-death-analysis.md)
- [**Zero-Dependency Read-Only Flash Dumper (`tools/msp430-pmu/`)**](../../../tools/msp430-pmu/README.md)

### Bench Status — Dead Drobo 5N #1 (`2026-12-06`)
- Continuity verified (`Pad 1` = `2.97 V`, `Pad 3` = `2.88 V` with Blue Jumper OFF, `Pad 2` = `0.00 V`).
- Currently returning `err=5 (Unknown device)` on first SBW attempt — queued next for solder-joint inspection on Pads 2/3, JTAG-fuse check, or hot-air `MSP-TS430DA38` socket bench verification!

---

## 2. Serial Console (`JP3`), `U-Boot` & Internal eUSB DOM Recovery

- [**Serial Console & `U-Boot` Guide (`../serial-and-uboot.md`)**](../serial-and-uboot.md) — `JP3` `115200 8N1` wiring, `J3` jumper, headless `ENVY.bin`, and brick traps (`flinfo`, `tdsetup`).
- [**Internal Apacer eUSB DOM (`../dom/README.md`)**](../dom/README.md) — Full `981 MB` FAT16 filesystem layout & live files (`vxWorks`, `runesa.vxe`, `LxImage`, `UBSW.bin`, `hibHdr`, `Crashlogs/`).
- [**MSP430 UART2 ASCII Protocol (`../pmu-msp430-protocol.md`)**](../pmu-msp430-protocol.md) — Live 38400 8N1 diagnostic commands (`V`, `Y`, `a`, `v`, `S`).
