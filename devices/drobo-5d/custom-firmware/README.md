# Drobo 5D — OpenDrobo Custom Firmware (`5D-ODP-CF-*`)

> [!IMPORTANT]
> **Built on known-good stock `4.2.3-8.130.114174` (NEVER `4.3.x`!).**
> Because the Drobo 5D is a **USB 3.0 / Thunderbolt DAS** running **VxWorks only** (no Ethernet/Wi-Fi hardware and no Linux `LXFS` rootfs), it is already physically air-gapped from the internet and cannot phone home on its own — custom features patch `vxWorks` (`VXI2`) and `runesa.vxe` (`RTPI`) directly!
>
> *(Want **100% pure stock** `4.2.3` with ONLY Immortal PMU and zero SuperCompatible patch? Use [`../pmu/stock_5D_423_immortal_pmu_v123.tdf`](../pmu/README.md)!)*

*(Folder & `.tdf` names use `+` instead of `&` for safe command-line usage across Windows PowerShell, `cmd`, Linux, and macOS.)*

---

## Choose Your Drobo 5D Build

| Folder / `.tdf` Build | Immortal PMU `v123` | SuperCompatible (`--preserve-dis`) | Boot Cylon / LED Show | Status |
|---|:---:|:---:|:---:|---|
| [**`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`**](5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) ⭐ | ✅ | ✅ | *(pending UART0)* | ✅ **LIVE-VERIFIED** on Acbace25's Drobo 5D (`2026-12-09`) — loaded a **Drobo 5N2 (`2/19`)** pack straight to 3 solid green bays (`769.81 GB`)! |
| [**`5D-ODP-CF-LED_SHOW_PAUSED/`**](5D-ODP-CF-LED_SHOW_PAUSED/README.md) | — | — | ⚠️ Paused | Technical post-mortem & roadmap for PC-relative 5D Boot Cylon LED show (paused pending `UART0` bench capture). |

---

## Quick Flash Instructions (Official Drobo Dashboard)

1. Open **Drobo Dashboard** → **Tools** → **Manual Update**.
2. Select [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`](5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf).
3. Wait for the update + automatic `MSP430F2252` PMU `v123` upgrade reboot to complete.

### Note on Loading Linux NAS Packs (`5N` / `5N2`) Inside a Drobo 5D on Windows
When you insert a **5N** or **5N2** `ext4` disk pack into a SuperCompatible **Drobo 5D** attached to Windows, BeyondRAID loads all bays solid GREEN and exposes the `64 TB` LUN over USB/Thunderbolt. Windows sees both GPT partitions (`sda1` = `64 TiB ext4` data, `sda2` = `4 GB` Linux Swap) and assigns **two unformatted drive letters** (e.g. `E:` and `G:`) — **CLICK CANCEL IF WINDOWS ASKS TO FORMAT THEM!!** Browse the `ext4` partition safely read-only using [`tools/drobo_5n_remote_mount.py --das-auto`](../../../tools/drobo_5n_remote_mount.py) (or WSL2 / Linux `mount -o ro`)!

## Related
- [**Pure Stock `4.2.3` + Immortal PMU Only (`../pmu/README.md`)**](../pmu/README.md)
- [**SuperCompatible Cross-Model Guide (`docs/guides/supercompatible-cross-model-guide.md`)**](../../../docs/guides/supercompatible-cross-model-guide.md)
- [**Drobo 5D Hardware & PMU Recovery (`../hardware-recovery/README.md`)**](../hardware-recovery/README.md)
