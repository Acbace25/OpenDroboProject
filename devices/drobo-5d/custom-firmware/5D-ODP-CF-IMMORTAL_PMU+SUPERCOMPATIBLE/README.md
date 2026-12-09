# `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE` — Drobo 5D Immortal PMU + SuperCompatible Firmware ⭐

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5D ONLY** (NEVER flash onto a 5N or 5N2!) |
| **Base Firmware** | Stock `4.2.3-8.130.114174` |
| **Firmware File** | [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`](5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf) (`20,188,476 B`) |
| **SHA-256** | `5f9ab6ca3374ddf277faf150452f08c1bc2d711ddeb2ab1cf275ba5989aca6c5` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) |
| **Live Hardware Status** | ✅ **LIVE-VERIFIED (`2026-12-09`)** on Acbace25's Drobo 5D: booted cleanly, loaded a **Drobo 5N2 (`2/19`)** 3-drive + mSATA pack to 3 solid green bays (`769.81 GB Total`, `64 TB` LUN), and preserved `DIS` non-destructively so the same pack immediately booted back in a Drobo 5N with `Health: Good` + native SMB! |

## Included Features
1. **Immortal PMU (`v123`):** Permanently disables stock brownout-fatal `Info C` flash writes on the `MSP430F2252` PMU so battery-less power cuts cannot brick the 5D motherboard.
2. **SuperCompatible (`--preserve-dis`):** Removes BeyondRAID's artificial `DiskPackManager::understandLayout()` chassis-compatibility lockout while keeping `DIS` metadata untouched (`preserve_dis`), letting this Drobo 5D mount disk packs from **Drobo 5N**, **Drobo 5N2**, and other compatible BeyondRAID units over high-speed USB 3.0 / Thunderbolt!

## Reading a 5N / 5N2 (`ext4`) Pack on Windows via This 5D
1. Power off the 5D, insert the 5N / 5N2 drives, and power on.
2. All populated bays turn **solid GREEN** and Dashboard shows the full `64 TB` LUN.
3. Windows will assign **two drive letters** (Partition 1 = `64 TiB ext4` data, Partition 2 = `4 GB` Linux Swap) — **NEVER click Format!**
4. Browse and copy files safely read-only in Windows Explorer (`R:\`) using an Administrator terminal:
   ```powershell
   py tools\drobo_5n_remote_mount.py mount --das-auto --drive R:
   ```
   See [**SuperCompatible Cross-Model Guide (`docs/guides/supercompatible-cross-model-guide.md`)**](../../../../docs/guides/supercompatible-cross-model-guide.md) for the complete walkthrough!

## Why No Boot Cylon on 5D Yet?
Unlike 5N and 5N2 (which run Linux + `opendrobo-boot-show.sh`), the 5D is VxWorks-only and requires a PC-relative ARM32 code-cave patch verified over `UART0` — see [`../5D-ODP-CF-LED_SHOW_PAUSED/README.md`](../5D-ODP-CF-LED_SHOW_PAUSED/README.md).
