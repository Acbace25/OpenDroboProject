# Drobo 5D Stock `4.2.3` + Immortal PMU (`v123`) + SuperCompatible (`devices/drobo-5d/custom-firmware/stock/`)

> [!TIP]
> **THE ULTIMATE UNIVERSAL HARDWARE PACK READER (USB 3.0 & THUNDERBOLT)!**
> Because the Drobo 5D exports BeyondRAID pools as raw USB 3.0 / Thunderbolt block devices, this **Stock `4.2.3` + Immortal PMU + SuperCompatible** build turns your 5D into a **~300 MB/s universal reader** for **Drobo Mini, 5D3, 5C, Gen3, 8D (≤5 drives), AND Drobo 5N / 5N2 (`ext4`) packs** — while keeping your motherboard permanently protected by **Immortal PMU (`App_Immortal_v123`)**!

> [!IMPORTANT]
> **✅ LIVE-FLASHED & BOOTED ON PHYSICAL DROBO 5D HARDWARE (`2026-12-08`) — 100% POSITION-INDEPENDENT (ZERO `0xCF101000` RELOCATION HAZARD!):**
> Unlike our paused `v3` LED experiment (which had un-relocated literal-pool addresses inside `/romfs/runesa.vxe`), **SuperCompatible patches ONLY two single 4-byte position-independent instructions** (`mov r7, #1` and PC-relative `b +0x350`) inside `runesa.vxe` — zero literal pools, zero absolute pointers! Confirmed flashing & booting cleanly on Acbace25's physical Drobo 5D (`4.2.3`) on 2026-12-08!
> - **Always back up your internal eUSB DOM & data first!** Provided **AS-IS** under GNU GPL-3.0.

---

## 1. Ready-to-Flash `.tdf` Package

| Field | Value |
|---|---|
| **Firmware File** | [`drobo_5d_423_stock_immortal_supercompat.tdf`](drobo_5d_423_stock_immortal_supercompat.tdf) (`20,188,476 B`) |
| **SHA-256** | `5f9ab6ca3374ddf277faf150452f08c1bc2d711ddeb2ab1cf275ba5989aca6c5` |
| **Base Official FW** | Known-good **Drobo 5D `4.2.3`** |
| **Included Patches (`VXIM` Only)** | 1. **Immortal PMU (`App_Immortal_v123`):** `writeInfoC → RET 0`, `0xC7C2 = 0x7B`, `stay-off`, `sendPmuVerCmd 0x7A→0x7B`.<br>2. **SuperCompatible (embedded ROMFS `runesa.vxe` @ `+0x303278`):** `understandLayout` (`0x399150`: `13A07000 → E3A07001`) + `--preserve-dis` (`0x3A2674`: `0A0000D2 → EA0000D2`). |

---

## 2. How to Install & Test

1. Open **Drobo Dashboard** → **Tools** → **Manual Update** → select [`drobo_5d_423_stock_immortal_supercompat.tdf`](drobo_5d_423_stock_immortal_supercompat.tdf) *(or unpack `hdr` + `vxWorks` directly onto the 5D eUSB DOM via `python tools/tdf_unpack.py`)*.
2. Allow **~5 minutes** for the update reboot (do NOT unplug power during reboot!).
3. **Testing Foreign Packs (e.g. `5N` / `5N2` Drives in Your `5D`):**
   - **Step A (MANDATORY SAFETY STEP):** With the 5D empty and online in Drobo Dashboard, press **`Ctrl+Alt+Shift+R`** to enable **Hardware Read-Only Mode**!
   - **Step B:** Power off, insert your test **5N / 5N2 (`ext4`)** or **Mini / 5D3 / 5C (`NTFS`/`HFS+`)** drives, and power on.
   - **Step C (CRITICAL WINDOWS WARNING FOR `5N`/`5N2` `ext4` PACKS!):** When Windows sees a `5N`/`5N2` `ext4` LUN over USB, Windows will pop up *"You need to format the disk before you can use it"* — **CLICK CANCEL!**
   - **Step D (Browse `5N`/`5N2` `ext4` Files Right in Windows File Explorer `R:\` — ZERO Linux/WSL Needed!):** Open **PowerShell as Administrator** and run:
     ```powershell
     py tools\drobo_5n_remote_mount.py list-das
     py tools\drobo_5n_remote_mount.py mount --das-auto --drive R:
     ```
     *(Or copy an entire share at USB 3.0 speed: `py tools\drobo_5n_remote_mount.py extract --das-auto /Shares/Public D:\Recovered5N`. See [**Complete SuperCompatible Cross-Model Guide**](../../../../docs/guides/supercompatible-cross-model-guide.md) for all examples!)*
   - Because `--preserve-dis` is baked in, your `5N`/`5N2` drives' `DIS` headers (`2/18`, `2/19`) are **never overwritten**, so they pop straight back into your 5N/5N2 afterward!

---

## Related Links
- [**Drobo 5D Custom Firmware Hub**](../README.md) · [**Drobo 5D Immortal PMU Only (`pmu/`)**](../../pmu/README.md) · [**Drobo 5D SuperCompatible Technical Details**](../../supercompatible/README.md)
- [**Drobo 5N Custom Firmware Hub**](../../../drobo-5n/custom-firmware/README.md) · [**Drobo 5N2 Custom Firmware Hub**](../../../drobo-5n2/custom-firmware/README.md)
- [**Cross-Chassis Migration & Universal Recovery Study**](../../../../docs/beyondraid/cross-chassis-and-migration.md)
