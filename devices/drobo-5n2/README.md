# Drobo 5N2 ("Baymax")

5-Bay Dual-Gigabit Ethernet NAS based on the **Marvell Armada XP** (`1.6 GHz`, Dual-OS VxWorks 6.8 + Linux 3.2.96, `60 MiB` JFFS2 rootfs — 2× Drobo 5N) with an underside mSATA Accelerator Cache slot, removable internal Apacer eUSB DOM, and **Texas Instruments `MSP430F2252`** Power Management Unit (PMU, `U30`).

---

## Current Status & World-First Breakthrough (`2026-12-06`)

- 🔥 **WORLD-FIRST DEAD-BOARD `MSP430F2252` FORENSIC DUMP & LIVE PMU REVIVAL:**
  - See [**`hardware-recovery/README.md`**](hardware-recovery/README.md) for the complete photo-documented guide!
  - Physically traced `U30` (`MSP430F2252`) to the **unpopulated 1×4 Spy-Bi-Wire (`SBW`) header** and discovered the **critical adjacent 2-pin Blue Isolation Jumper** that MUST be removed for Spy-Bi-Wire access (otherwise `RST/SBWTDIO` is clamped to `0.01 V`!) and replaced to boot normally.
  - Dumped our dead Drobo 5N2's `MSP430F2252` flash strictly read-only via **TI `MSP-FET430UIF`** + [`tools/msp430-pmu/msp430_sbw_dump.py`](../../tools/msp430-pmu/msp430_sbw_dump.py) — capturing **two irrefutable forensic smoking guns**:
    1. **`Info C` (`0x1040`–`0x107F`) aborted mid-brownout write** (`00 E0 FF FF ...` — erased and died after only 2 bytes; `0xD36C` magic missing!), AND
    2. **`Failsafe_v3` `validateAppCRC` at `0xF32C` zeroed from `B2 90` to `00 00`** — trapping the chip in permanent Failsafe lockup on every boot forever (impossible to fix with Drobo's in-band updater!).
  - Extracted all `636` S-Records of `Pmu_DVT_Firmware` directly from a genuine Drobo 5N2 DOM's `vxWorks` (`Baymax_VIP`) and proved **`0 / 10,144` byte differences (`100.000%` byte-identical!)** vs. Drobo 5N/5D [`PMU_Full_v307a.txt`](../drobo-5n/firmware/pmu/PMU_Full_v307a.txt)!
  - **Reflashed `PMU_Full_v307a.txt` via TI UniFlash `9.7.2` (protecting Info Segment A `0x10C0`–`0x10FF`) → DEAD DROBO 5N2 WOKE UP ALIVE!** The PMU now passes CRC, brings up main VRM rails, and illuminates all 5 backplane drive bay LEDs + the front power LED (next step: `JP3` UART0 serial trace to diagnose why Armada XP pauses at all-yellow pre-boot LEDs!).
- ⏳ **Next Milestones for Drobo 5N2:**
  1. Connect `JP3` UART0 (`115200 8N1`) to the revived 5N2 #1 board to complete full OS boot (and downgrade the test DOM from `4.3.1` to `4.2.x` before inserting any drives — **never run `4.3.0`/`4.3.1` with real data!**).
  2. Dump and revive our **2nd dead Drobo 5N2 motherboard** (`5N2 #2`) to compare corruption signatures across boards.
  3. Capture live **Drobo 5N2 (`2/19` NAS)** BeyondRAID disk-pack dumps to extend our hardware-verified recovery engine beyond 5N & 5D!

---

## Documentation Map

- [**Hardware Recovery, Spy-Bi-Wire Pinout, Blue Jumper & Dead-5N2 Forensic Revival (`hardware-recovery/README.md`)**](hardware-recovery/README.md) 🔥 — Complete photo-illustrated guide, `MSP-FET430UIF` wiring, `0xF32C`/`0x1040` forensic proof, and live revival walkthrough.
- [**MSP430F2252 PMU Battery & Death Analysis (`../drobo-5n/pmu-battery-and-death-analysis.md`)**](../drobo-5n/pmu-battery-and-death-analysis.md) — Disassembly of `App_v122` + `Failsafe_v3` (`100.000%` shared across 5N, 5N2 & 5D!).
- [**Unified PMU Reflash Guide (`../drobo-5n/pmu-recovery.md`)**](../drobo-5n/pmu-recovery.md) — Cross-model `5N` / `5N2` / `5D` MSP430F2252 recovery reference.
- [**TI `MSP430.dll` Read-Only Dumper (`tools/msp430-pmu/`)**](../../tools/msp430-pmu/README.md) — Dump & inspect any dead Drobo PMU before erasing.
- [**17-Model Hardware Matrix (`../all-models-hardware-matrix.md`)**](../all-models-hardware-matrix.md) — Drobo 5N2 (`Baymax 1.0`) firmware & layout profile.
