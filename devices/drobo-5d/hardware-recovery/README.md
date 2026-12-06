# Drobo 5D ("Bumblebee") — Hardware Recovery Hub

Board-level hardware recovery, **TI `MSP430F2252`** Spy-Bi-Wire reflashing, internal Apacer eUSB DOM rescue, and safe disassembly for the **Drobo 5D**.

---

## 1. `MSP430F2252` PMU Hardware Recovery (`U30`)

Direct continuity probing on our physical Drobo 5D (`200-00038-005`) motherboard (`2026-12-06`) confirmed that the Drobo 5D uses the **exact same `U30` `TI MSP430F2252` (38-pin TSSOP), `100.000%` byte-identical `PMU_Full_v307a.txt` firmware (`0 / 10,304` diffs vs. 5N!), 1×4 unpopulated Spy-Bi-Wire (`SBW`) header, and adjacent 2-pin Blue Isolation Jumper** as the Drobo 5N and Drobo 5N2!

- ❌ **Correction on `J18`:** Earlier teardown notes listed the 14-pin (`2×7`) `J18` header as a possible MSP430 JTAG port. Multimeter continuity testing proved **`J18` is Armada XP JTAG** (zero continuity to `U30`).
- ✅ **True 1×4 `SBW` Header (board edge right beside `J6` and the Thunderbolt daughterboard edge, reading from board edge inward):**
  - **Pad 1 (Square):** `VCC` (`+2.95–2.97 V`, `U30` Pin 2)
  - **Pad 2:** `SBWTCK` (`U30` Pin 1 `TEST`) — *note: delicate through-hole pad; use low soldering heat / flux! An accessible shiny test via sits ~2 mm directly above Pad 2 on the same trace if the pad lifts.*
  - **Pad 3:** `SBWTDIO` (`U30` Pin 7 `RST/NMI`)
  - **Pad 4:** `GND` (`U30` Pins 4 & 15)
- ✅ **Adjacent 2-Pin Blue Isolation Jumper:** **MUST BE REMOVED** for Spy-Bi-Wire access (otherwise `RST/SBWTDIO` is clamped to `0.01 V`!) and **REPLACED** to boot normally!
- ✅ **Unified Firmware:** [`../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt`](../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt) (`App_v122` + `Failsafe_v3`) — **ALWAYS keep Info Segment A (`0x10C0`–`0x10FF`) protected in TI UniFlash!**

### Full Step-by-Step Guides & Tools
- [**Photo-Illustrated `SBW` Pinout, Blue Jumper, `MSP-FET430UIF` Wiring & World-First 5N2 Forensic Revival**](../../drobo-5n2/hardware-recovery/README.md) 🔥 *(Exact same 1×4 `SBW` header, Blue Jumper, `MSP430F2252` chip, and `PMU_Full_v307a.txt` image!)*
- [**Unified PMU Reflash & Troubleshooting Guide (`../../drobo-5n/pmu-recovery.md`)**](../../drobo-5n/pmu-recovery.md)
- [**MSP430F2252 Battery Logic & "Dead Drobo" Disassembly Proof (`../../drobo-5n/pmu-battery-and-death-analysis.md`)**](../../drobo-5n/pmu-battery-and-death-analysis.md)
- [**Zero-Dependency Read-Only Flash Dumper (`tools/msp430-pmu/`)**](../../../tools/msp430-pmu/README.md)

### Bench Status — Dead Drobo 5D #1 (`2026-12-06`)
- Entered `MSP430F2252` Failsafe lockup on `2026-12-04` after battery-removed crash-reboots ([post-mortem](../custom-firmware/v3/README.md)).
- Queued next for `MSP-FET430UIF` read-only dump (using the intact test via directly above Pad 2) + `PMU_Full_v307a.txt` revival!

---

## 2. Disassembly, Battery Removal & Internal eUSB DOM Recovery

- [**Complete 34-Photo Teardown & Silicon Guide (`../teardown-guide.md`)**](../teardown-guide.md) — Step-by-step chassis disassembly, safe 18650 battery removal, and full PCB IC map (`U30` `MSP430F2252`, `PLX USB3380`, `Intel DSL3510L`, `1 GB` DDR3).
- [**Internal `982 MiB` Apacer eUSB DOM Backup & Restore (`../dom/README.md`)**](../dom/README.md) — Unencrypted FAT16 Apacer `AP-UM001GR31CG-2MSNRT` (`1005:b155`) layout, USB adapter cloning, and live 46 s 18650 `tHibernate` trace.
