# Drobo 5N2 — OpenDrobo Custom Firmware (`5N2-ODP-CF-*`)

> [!IMPORTANT]
> **Every Drobo 5N2 OpenDrobo Custom Firmware (`5N2-ODP-CF-*`) is built on known-good stock `4.2.2-13.45.114559` (NEVER `4.3.0`/`4.3.1`!) and ALWAYS includes:**
> 1. **Immortal PMU (`v124`)** — brownout-proof `MSP430F2252` firmware so your 5N2 will never brick on a battery-less power cut!
> 2. **Zero Phone-Home Security Hardening (MANDATORY ON ALL BUILDS)** — permanently disables `analytics.sh` / `analytics_boot.sh` / `DroboAppsAnalytics.sh`, null-routes dead `drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` domains in `/etc/hosts`, and removes stock Drobo's unauthenticated UDP port `4999` SSH backdoor!
> 3. **Full 17-LED Hardware Control + LAN `ESACommand` Unlock** — freshly ported to 5N2 `4.2.2` (`esaRegisterDeviceIoctl` @ `0x012912cc`, `ledTestCommandHandler` @ `0x00492ec0`, `HAManager` @ `0x0012572c`)!
> 4. **60-Second Boot Cylon Light Show** — sweeps the blue capacity bar at boot to visually confirm your custom firmware booted cleanly!
>
> **CRITICAL FIX (`2026-12-09`) — Why Previous `v2` 5N2 SSH Didn't Connect (NOW FIXED!):**
> Stock 5N2 `4.2.2` pads `LXFS` to `60 MiB` (`480` eraseblocks), while all real stock data lives inside the first **`30 MiB` (`EB 0..239`)** — matching `vmlinux`'s `30 MiB` (`0x1e00000`) MTD window! Our earlier `v2` prototype appended SSH into `EB 479` (`60 MiB`), which the 5N2 flasher/MTD ignored. **All `5N2-ODP-CF-*` builds now place every JFFS2 node inside the `42,056 B` free region of `EB 239` (right inside the `30 MiB` active flash window — identical to live-verified Drobo 5N!)**
>
> *(Want **100% pure stock** `4.2.2` with ONLY Immortal PMU and zero LED/custom mods? Use [`../pmu/stock_5N2_422_immortal_pmu_v124.tdf`](../pmu/README.md)!)*

*(Folder & `.tdf` names use `+` instead of `&` for safe command-line usage across Windows PowerShell, `cmd`, Linux, and macOS.)*

---

## Choose Your Drobo 5N2 Build

| Folder / `.tdf` Build | Immortal PMU `v124` | Zero Phone-Home Hardening | 17-LED + 60s Boot Cylon | SuperCompatible (`--preserve-dis`) | **FIXED** SSH + `vxsh` + UPS + `rc.local` | Recommended For |
|---|:---:|:---:|:---:|:---:|:---:|---|
| [**`5N2-ODP-CF-IMMORTAL_PMU/`**](5N2-ODP-CF-IMMORTAL_PMU/README.md) | ✅ | ✅ | ✅ | — | — | Minimal hardened build: Immortal PMU + zero phone-home + LED/Boot Cylon only |
| [**`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`**](5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) | ✅ | ✅ | ✅ | ✅ | — | Hardened cross-chassis disk pack migration (`5N` / `5N2` / `5D`) without SSH |
| [**`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`**](5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐ | ✅ | ✅ | ✅ | ✅ | ✅ | **Recommended Full Build:** Everything including **EB 239-fixed** persistent SSH, `vxsh`, remote mount (`R:\`), UPS auto-shutdown & `rc.local`! |

---

## Quick Flash Instructions (Official Drobo Dashboard)

1. Open **Drobo Dashboard** → **Tools** → **Manual Update**.
2. Select the `.tdf` inside your chosen `5N2-ODP-CF-*` folder above.
3. Wait **~5 minutes** for the 5N2 to flash, auto-upgrade its `MSP430F2252` PMU to **`v123`**, and reboot.
4. Watch for the **60-second Boot Cylon** sweeping the blue capacity LEDs — confirming `5N2-ODP-CF-*` booted cleanly!

> **Safety Rule:** Always back up your internal eUSB DOM before experimenting. Never flash `4.3.0` or `4.3.1`.

## Related
- [**Pure Stock `4.2.2` + Immortal PMU Only (`../pmu/README.md`)**](../pmu/README.md)
- [**SuperCompatible Cross-Model Guide (`docs/guides/supercompatible-cross-model-guide.md`)**](../../../docs/guides/supercompatible-cross-model-guide.md)
- [**Drobo 5N2 Hardware Recovery (`../hardware-recovery/README.md`)**](../hardware-recovery/README.md)
