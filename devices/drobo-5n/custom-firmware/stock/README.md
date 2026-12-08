# Drobo 5N Stock `4.2.1` + Immortal PMU (`v123`) + SuperCompatible (`devices/drobo-5n/custom-firmware/stock/`)

Pure **official stock Drobo 5N `4.2.1`** behavior (no SSH, no LED changes, no hardening) — upgraded ONLY with:
1. **Immortal PMU (`App_Immortal_v123`):** Permanently stops runtime `TI MSP430F2252` `writeInfoC` brownout flash writes (`stay-off`, `0xC7C2 = 0x7B`) so a dead or removed 18650 battery can never brick your motherboard.
2. **SuperCompatible (`--preserve-dis`):** Unlocks `DiskPackManager::understandLayout()` (`0x09042C`) to load foreign Drobo disk packs (`5N2`, `B810n`, `FS`, `5D`, etc.) while skipping `updateDis` (`0x08C650`) so foreign `DIS` headers are **never overwritten**.

---

## Pre-Built Image Details

| Field | Value |
|---|---|
| **Firmware File** | [`drobo_5n_421_stock_immortal_supercompat.tdf`](drobo_5n_421_stock_immortal_supercompat.tdf) (`53,589,509 B`) |
| **SHA-256** | `fa9c6ebde434e57a73ee9f6df21657f34907e332441457dddff68fc187a1d364` |
| **Base Official FW** | Known-good **Drobo 5N `4.2.1`** (`build_tag 0x007BBDAF`, NEVER `4.3.0`/`4.3.1`) |
| **Install Method** | **Drobo Dashboard → Tools → Manual Update** (allow ~5 minutes for update reboot; never unplug power during first boot!). |

*(Want Immortal PMU **only** without SuperCompatible? Use [`devices/drobo-5n/pmu/`](../../pmu/README.md). Want SSH, 17-LED Studio, 60s Boot Cylon & Hardening too? Use [`../v3/`](../v3/README.md)!)*

---

## Related Links
- [**Drobo 5N Custom Firmware Hub**](../README.md) · [**`v1/`**](../v1/README.md) · [**`v2/`**](../v2/README.md) · [**`v3/`**](../v3/README.md)
- [**Drobo 5N SuperCompatible Technical Details**](../../supercompatible/README.md) · [**Cross-Chassis Migration Study**](../../../../docs/beyondraid/cross-chassis-and-migration.md)
