# Drobo 5N2 ("Baymax")

> - 🧠 **[How the Drobo 5N2 Actually Works (`how-it-works.md`)](how-it-works.md)** 🆕 — Dual-OS AMP (`1.6 GHz` Armada XP, Dual GbE, `60 MiB` JFFS2, `DroboDR`), `MSP430F2252` PMU & BeyondRAID `2/19`!
> - 🚨 **Dead Drobo 5N2?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md)!

5-Bay Dual-Gigabit Ethernet NAS based on the **Marvell Armada XP** (`1.6 GHz`, Dual-OS VxWorks 6.8 + Linux 3.2.96, `60 MiB` JFFS2 rootfs — 2× Drobo 5N) with an underside mSATA Accelerator Cache slot, removable internal Apacer eUSB DOM, and **Texas Instruments `MSP430F2252`** Power Management Unit (PMU, `U30`).

---

## Current Status & World-First Breakthrough (`2026-12-06`–`2026-12-07`)

- ✅ **WORLD-FIRST DEAD-BOARD `MSP430F2252` FORENSIC DUMP & FULL DEAD-TO-DASHBOARD REVIVAL:**
  - See [**`hardware-recovery/README.md`**](hardware-recovery/README.md) for the complete photo-documented guide!
  - Physically traced `U30` (`MSP430F2252`) to the **unpopulated 1×4 Spy-Bi-Wire (`SBW`) header** and discovered the **critical adjacent 2-pin Blue Isolation Jumper** that MUST be removed for Spy-Bi-Wire access (otherwise `RST/SBWTDIO` is clamped to `0.01 V`!).
  - Dumped our dead Drobo 5N2 (`DRA171802300677`) strictly read-only via **TI `MSP-FET430UIF`** + [`tools/msp430-pmu/msp430_sbw_dump.py`](../../tools/msp430-pmu/msp430_sbw_dump.py) — capturing **two irrefutable forensic smoking guns** (subsequently proven **2-for-2** on a dead Drobo 5N!):
    1. **`Info C` (`0x1040`–`0x107F`) aborted mid-brownout write** (`00 E0 FF FF ...` — erased and died after only 2 bytes; `0xD36C` magic missing!), AND
    2. **`Failsafe_v3` `validateAppCRC` at `0xF32C` zeroed from `B2 90` to `00 00`** — trapping the chip in permanent Failsafe lockup on every boot forever!
  - Extracted all `636` S-Records of `Pmu_DVT_Firmware` directly from a genuine Drobo 5N2 DOM's `vxWorks` (`Baymax_VIP`) and proved **`0 / 10,144` byte differences (`100.000%` byte-identical!)** vs. Drobo 5N/5D [`PMU_Full_v307a.txt`](../drobo-5n/firmware/pmu/PMU_Full_v307a.txt)!
  - **Caught Self-Re-Corruption Live & Achieved Full Dashboard Resurrection (`2026-12-07`):** Caught stock `App_v122` re-corrupting `7` fresh bytes (`0xF12C`, `0xF58A`, `0xF788`, `0xFB02` CRC table + `Info C` aborted at byte 52) after a battery-less power-pull; after a verified clean reflash (`5N2_verify` `OK`) and clean boot, **Drobo 5N2 (`DRA171802300677`) booted 100% into official Drobo Dashboard over Ethernet!**
- ✅ **4-FOR-4 CLEAN SWEEP — BOTH `5N2 #1` (`DRA171802300677`) & `5N2 #2` (`DRA171402300425`) REVIVED & LIVE-VERIFIED ON IMMORTAL PMU `4.2.2` (`2026-12-07`–`2026-12-08`)!**
  - Both dead 5N2 boards proved `0 / 6,110` Failsafe diffs vs. dead `5N #1` (`0xF32C = 0x0000` + aborted `Info C`), were revived cleanly into official Drobo Dashboard, and are now permanently immunized with **`App_Immortal_v124`** on known-good **`4.2.2`**!
- ⏳ **Next Milestone for Drobo 5N2:** Capture live **Drobo 5N2 (`2/19` NAS)** BeyondRAID disk-pack dumps to extend our hardware-verified recovery engine beyond 5N & 5D!

---

## OpenDrobo Custom Firmwares & PMU Protection (Start Here!)

- [**OpenDrobo Custom Firmware Hub (`custom-firmware/`)**](custom-firmware/README.md) ⭐ — Clear comparison of **ALL OpenDrobo 5N2 (`4.2.2`) `.tdf` packages** (never `4.3.0`/`4.3.1`!):
  - **[`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`](custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐** — Ready-to-flash `5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`! Adds persistent Dropbear SSH (EB `239` fix) + `vxsh` + Zero-Delay 60s Boot Cylon + Immortal PMU `v124` + SuperCompatible!
  - **[`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE`](custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)** · **[`5N2-ODP-CF-IMMORTAL_PMU`](custom-firmware/5N2-ODP-CF-IMMORTAL_PMU/README.md)** — Clean hardened tiers with Immortal PMU `v124` (and optional SuperCompatible `--preserve-dis`).
  - **[Complete SuperCompatible Cross-Model & Explorer Bridge Guide](../../docs/guides/supercompatible-cross-model-guide.md) 🔥** — Step-by-step `5N ↔ 5N2 ↔ 5D` guides & live proof!
  - **[`pmu/` Stock `4.2.2` + Immortal PMU `v124`](pmu/README.md) 🛡️** — ✅ **LIVE-VERIFIED ON BOTH 5N2 UNITS!** Pure stock `4.2.2` + Layer 1 `App_Immortal_v124` only.
  - **[`supercompatible/` Technical Guide](supercompatible/README.md) 🧪** — Exact ARM32 patch offsets, compatibility matrix & custom CLI builder flags.

## Hardware Recovery & Technical Docs

- [**Hardware Recovery, Spy-Bi-Wire Pinout, Blue Jumper & Dead-5N2 Forensic Revival (`hardware-recovery/README.md`)**](hardware-recovery/README.md) 🔥 — Complete photo-illustrated guide, `MSP-FET430UIF` wiring, `0xF32C`/`0x1040` forensic proof, and live revival walkthrough.
- [**MSP430F2252 PMU Battery & Death Analysis (`../drobo-5n/pmu-battery-and-death-analysis.md`)**](../drobo-5n/pmu-battery-and-death-analysis.md) — Disassembly of `App_v122` + `Failsafe_v3` (`100.000%` shared across 5N, 5N2 & 5D!).
- [**Unified PMU Reflash Guide (`../drobo-5n/pmu-recovery.md`)**](../drobo-5n/pmu-recovery.md) — Cross-model `5N` / `5N2` / `5D` MSP430F2252 recovery reference.
- [**TI `MSP430.dll` Read-Only Dumper (`tools/msp430-pmu/`)**](../../tools/msp430-pmu/README.md) — Dump & inspect any dead Drobo PMU before erasing.
- [**17-Model Hardware Matrix (`../all-models-hardware-matrix.md`)**](../all-models-hardware-matrix.md) — Drobo 5N2 (`Baymax 1.0`) firmware & layout profile.
