# Drobo 5N2 Custom Firmware `v4` — Stock `4.2.2` + Immortal PMU (`v123`) + SuperCompatible (`devices/drobo-5n2/custom-firmware/v4/`)

> [!IMPORTANT]
> **READY FOR BENCH TESTING — BUILT & 100% BYTE-VERIFIED ON KNOWN-GOOD `4.2.2`!**
> Combines our **live-verified Immortal PMU (`App_Immortal_v123`, Stay Off)** with **SuperCompatible (`understandLayout` + `--preserve-dis`)** so your Drobo 5N2 can safely load **Drobo 5N (`2/18`)**, **FS / B810n**, and other Drobo disk packs **without** permanently rewriting their `DIS` headers!
> - **Always back up your internal eUSB DOM & data first, and test on non-critical drives!** Provided **AS-IS** under GNU GPL-3.0.

---

## 1. Ready-to-Flash `.tdf` Package

| Field | Value |
|---|---|
| **Firmware File** | [`opendrobo_5n2_422_v4_stock_immortal_supercompat.tdf`](opendrobo_5n2_422_v4_stock_immortal_supercompat.tdf) (`85,046,701 B`) |
| **SHA-256** | `8595533ae0075e18fc6071f965c7ac580aa797498e1f98c4eeec7105a5fd3ece` |
| **Base Official FW** | Known-good **Drobo 5N2 `4.2.2`** (**never `4.3.0`/`4.3.1`**) |
| **Included Patches** | 1. **`VXI2` (`vxWorks`):** OpenDrobo Immortal PMU **`App_Immortal_v123`** (`writeInfoC → RET 0`, `0xC7C2 = 0x7B`, `stay-off`, `sendPmuVerCmd 0x78→0x7B`).<br>2. **`RTPI` (`runesa.vxe`):** SuperCompatible **`understandLayout`** (`0x09048C`: `13A07000 → E3A07001`) + **`--preserve-dis`** (`0x08C698`: `0A0000D1 → EA0000D1`). |

---

## 2. How to Install & Test

1. Open **Drobo Dashboard** → **Tools** → **Manual Update** → select [`opendrobo_5n2_422_v4_stock_immortal_supercompat.tdf`](opendrobo_5n2_422_v4_stock_immortal_supercompat.tdf).
2. Allow **~5 minutes** for the update reboot (do NOT unplug power during reboot!).
3. **Testing Cross-Model Drives:**
   - **Recommended:** Enable **Read-Only Mode (`Ctrl+Alt+Shift+R`)** in Drobo Dashboard before inserting foreign drives.
   - **5N (`2/18`, `ext4`) → 5N2:** Mounts `ext4` natively over dual-GbE SMB/AFP, AND thanks to `--preserve-dis`, moving those drives back to a stock **Drobo 5N** still works!
   - **5D (`0/34`, `NTFS`) → 5N2:** `runesa.vxe` loads the 5D BeyondRAID pack cleanly, though stock 5N2 Linux only auto-mounts `ext4` for SMB (**do NOT click Format!** — use [**Drobo 5D `v4`**](../../../drobo-5d/custom-firmware/v4/README.md) for native Windows/Mac NTFS browsing!).

---

## Related Links
- [**Drobo 5N2 Custom Firmware Hub**](../README.md) · [**Drobo 5N2 Immortal PMU Only (`pmu/`)**](../../pmu/README.md) · [**Drobo 5N2 SuperCompatible Technical Details**](../../supercompatible/README.md)
- [**Drobo 5N `v4` Firmware**](../../../drobo-5n/custom-firmware/v4/README.md) · [**Drobo 5D `v4` Firmware**](../../../drobo-5d/custom-firmware/v4/README.md)
- [**Cross-Chassis Migration & Universal Recovery Study**](../../../../docs/beyondraid/cross-chassis-and-migration.md)
