# Drobo Power Management Units (`devices/pmu/`)

Drobo's Power Management Unit (PMU) hardware and firmware are **shared across entire device families** rather than unique to a single model. This directory organizes all PMU silicon documentation, forensic post-mortems, Spy-Bi-Wire recovery tools, and OpenDrobo's **"Immortal PMU"** firmware by **hardware family** so owners immediately know which guides and images apply to their unit.

---

## PMU Families Across Drobo Hardware

| Family Folder | PMU Silicon & Firmware | Verified Models | Other Models in Same Family *(Verify IC Markings Before Flashing!)* | Status |
|---|---|---|---|---|
| [**`armada-xp-msp430f2252/`**](armada-xp-msp430f2252/README.md) 🔥 | **Texas Instruments `MSP430F2252`** (38-pin TSSOP `DA`, `U30`), unified `PMU_Full_v307a.txt` (`App_v122` + `Failsafe_v3`) | **Drobo 5N** (`4.2.1`), **Drobo 5N2** (`4.2.2`/`4.3.1`), **Drobo 5D** (`4.2.3`) — all **`100.000%` byte-identical** (`0` diffs!) | **Drobo 5D3** (confirmed by former Drobo eng), plus potentially `5C`, `Gen3`, `8D`, `Mini`, `B810n`, `B810i` *(TBD — check `U30` markings on PCB!)* | ✅ **4-for-4 Clean Sweep (`5N #1`, `5N2 #1`, `5D #1`, `5N2 #2` ALL Revived & Live-Verified on Immortal PMU `v123`!)** |
| **Legacy / Non-Armada-XP Models** *(Not MSP430F2252)* | Various legacy supervisors (non-`Pmu_DVT_Firmware`) | `Gen2`, `Drobo S`, `DroboPro`, `FS`, `B800fs`, `B800i`, `B1200i` | — | ❌ Do **NOT** use `MSP430F2252` firmware on these models! |

---

## Quick Links

- [**Armada XP `MSP430F2252` Family Hub (`5N` / `5N2` / `5D` / `5D3`)**](armada-xp-msp430f2252/README.md) — Unified Spy-Bi-Wire pinout, Blue Isolation Jumper, **4-for-4 forensic proof**, and hands-free flasher!
- [**OEM Internal Battery Pack Reference (`oem-batteries.md`)**](oem-batteries.md) 🔋 — Physical photos, part numbers (`668-00008-001`, `668-00009-001`, `55-002011-01`), cells (`Panasonic CGR18650 CH`, `Samsung INR18650-20Q`, `7500 mAh` 3-cell DroboPro pack), and safe battery-removal notes.
- [**OpenDrobo "Immortal PMU" 4-Layer Firmware & Builder**](armada-xp-msp430f2252/immortal-pmu.md) 🛡️ — User-selectable brownout-proof PMU options (`app-only`, `full-lockdown`, `stay-off`/`auto`).
- [**No-Solder Stock `.tdf` Immortal PMU Software Updater (`5N 4.2.1` / `5N2 4.2.2` / `5D 4.2.3`)**](armada-xp-msp430f2252/tdf-software-updater.md) — Live-verified across **4 physical boards / 3 models** (plus pre-patched DOM auto-patch discovery!).
- [**PMU CLI Tools (`tools/msp430-pmu/`)**](../../tools/msp430-pmu/README.md) — `msp430_sbw_dump.py`, `msp430_sbw_flash.py` (hands-free countdown!), `build_immortal_pmu.py`, and `patch_tdf_immortal_pmu.py`.
