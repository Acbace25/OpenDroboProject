# Drobo 5N Custom Firmware `v4` — Immortal PMU (`v123`) + SuperCompatible Bundles (`devices/drobo-5n/custom-firmware/v4/`)

> [!IMPORTANT]
> **READY FOR BENCH TESTING — ALL 4 `.tdf` VARIANTS BUILT & 100% BYTE-VERIFIED ON KNOWN-GOOD `4.2.1`!**
> **`v4`** combines our **world-first live-verified Immortal PMU (`App_Immortal_v123`, Stay Off)** with our **position-independent SuperCompatible universal disk-pack patch (`understandLayout` + `--preserve-dis`)** — packaged across **four ready-to-flash choices** so you can pick the exact feature level you want!
> - **Never touches U-Boot (`UBSW`)** and **permanently blocks `4.3.0`/`4.3.1`**.
> - **100% side-by-side compatible** with official Drobo Dashboard.
> - **Always back up your internal eUSB DOM & data first, and test on non-critical drives!** Provided **AS-IS** under GNU GPL-3.0.

---

## 1. Choose Your Drobo 5N `v4` Firmware Build (4 Ready-to-Flash `.tdf`s)

All 4 builds include **Immortal PMU (`v123`, zero runtime PMU flash writes)** AND **SuperCompatible (`--preserve-dis`, never overwrites foreign `DIS` headers!)**:

| Variant | Ready-to-Flash `.tdf` File (`53,589,509 B`) | SHA-256 | What's Inside | Best For |
|---|---|---|---|---|
| **`v4-Stock`** *(Minimal / No SSH)* | [`opendrobo_5n_421_v4_stock_immortal_supercompat.tdf`](opendrobo_5n_421_v4_stock_immortal_supercompat.tdf) | `fa9c6ebde434e57a73ee9f6df21657f34907e332441457dddff68fc187a1d364` | Pure Stock `4.2.1` + **Immortal PMU `v123`** + **SuperCompatible** *(zero SSH, zero LED mods)* | Cautious users who want stock `4.2.1` behavior + unbrickable PMU + cross-model pack support! |
| **`v4-v1`** *(LAN Console)* | [`opendrobo_5n_421_v4_v1_immortal_supercompat.tdf`](opendrobo_5n_421_v4_v1_immortal_supercompat.tdf) | `354003a398e6bd3e16c4b75c53a54fd73c448e66d5d9f06cd7e1310029d68349` | **`v1`** (`CmdID 51` LAN VxWorks console unlock) + **Immortal PMU `v123`** + **SuperCompatible** | Users who want OpenDrobo Web/Android Dashboard `VxWorks Console` + PMU safety + SuperCompatible without SSH. |
| **`v4-v2`** *(17 LEDs + SSH)* | [`opendrobo_5n_421_v4_v2_immortal_supercompat.tdf`](opendrobo_5n_421_v4_v2_immortal_supercompat.tdf) | `d79ff7127f8956d7a1e825d0e58c0c828a29acc053be7259854a8aa7b144dd59` | **`v2`** (all 17 LEDs + Dropbear Admin SSH + `/usr/local/bin/vxsh`) + **Immortal PMU `v123`** + **SuperCompatible** | Power users who want SSH + 17-LED Studio without the `v3` boot light show. |
| **`v4-v3`** ⭐ *(Full Hardened)* | [`opendrobo_5n_421_v4_v3_immortal_supercompat.tdf`](opendrobo_5n_421_v4_v3_immortal_supercompat.tdf) | `93196db42c9daa70b8182f67ad91d9f0301102c4bf254118210c250f5cee5a6b` | **`v3 Hardened`** (60s Boot Cylon, zero phone-home, UDP `4999` removed, UPS auto-shutdown, `[v3]` tag) + **Immortal PMU `v123`** + **SuperCompatible** | **Recommended all-in-one OpenDrobo 5N firmware!** |

---

## 2. How to Install (Official Drobo Dashboard — No Soldering!)

1. Open **Drobo Dashboard** → **Tools** → **Manual Update** → select your chosen `opendrobo_5n_421_v4_*.tdf`.
2. Let the 5N install and reboot completely (**allow ~5 minutes total** — **do NOT unplug 12 V power during the first reboot while `vxWorks` upgrades the MSP430 PMU to `v123`!**).
3. Once back online in Drobo Dashboard, your 5N is permanently PMU-protected AND SuperCompatible!

---

## 3. Testing Cross-Model Drives in Your SuperCompatible Drobo 5N

- **Strongly recommended before inserting foreign drives:** Put the empty 5N into **Read-Only Mode** via Drobo Dashboard (`Ctrl+Alt+Shift+R`) so neither BeyondRAID nor `ClusterScavenger` can mutate your foreign pack!
- **Inserting a Drobo 5N2 (`2/19`, `ext4`) or Drobo FS / B810n (`2/*`, `ext4`) pack:** Loads natively in `runesa.vxe` AND mounts `ext4` over SMB/AFP automatically! Because `--preserve-dis` is baked in, moving those drives back to a stock 5N2 still works!
- **Inserting a Drobo 5D / Mini / 5D3 / 5C (`0/*`, `NTFS`/`HFS+`) pack into a 5N:**
  - `runesa.vxe` **accepts and loads the 5D BeyondRAID pack** (drive bays go green and Dashboard displays the pack instead of rejecting it!).
  - **Filesystem Note:** Stock 5N Linux (`3.2.96`) only auto-mounts `ext4` for SMB shares (no built-in `NTFS`/`HFS+` auto-mount). **Do NOT click "Format" if prompted** — for instant PC file browsing of `5D`/`Mini`/`5D3` `NTFS` packs, use [**Drobo 5D `v4` SuperCompatible**](../../../drobo-5d/custom-firmware/v4/README.md) or [`beyondraid/recovery`](../../../../beyondraid/recovery/README.md)!

---

## Related Links
- [**Drobo 5N Custom Firmware Hub (`v1` / `v2` / `v3` / `v4`)**](../README.md) · [**Drobo 5N Immortal PMU Only (`pmu/`)**](../../pmu/README.md) · [**Drobo 5N SuperCompatible Details**](../../supercompatible/README.md)
- [**Drobo 5N2 `v4` Firmware**](../../../drobo-5n2/custom-firmware/v4/README.md) · [**Drobo 5D `v4` Firmware**](../../../drobo-5d/custom-firmware/v4/README.md)
- [**Cross-Chassis Migration & Universal Recovery Study**](../../../../docs/beyondraid/cross-chassis-and-migration.md)
