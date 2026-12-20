# Drobo 5N — OpenDrobo Custom Firmware (`5N-ODP-CF-*`)

> [!IMPORTANT]
> **Every Drobo 5N OpenDrobo Custom Firmware (`5N-ODP-CF-*`) is built on known-good stock `4.2.1-8.123.114095` (NEVER `4.3.0`/`4.3.1`!) and ALWAYS includes:**
> 1. **Immortal PMU (`v124`)** — brownout-proof `MSP430F2252` firmware so your 5N will never brick on a battery-less power cut!
> 2. **Zero Phone-Home Security Hardening (MANDATORY ON ALL BUILDS)** — permanently disables `analytics.sh` / `analytics_boot.sh` / `DroboAppsAnalytics.sh`, null-routes dead `drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` domains in `/etc/hosts`, and removes stock Drobo's unauthenticated UDP port `4999` SSH backdoor!
> 3. **Full 17-LED Hardware Control + LAN `ESACommand` Unlock** — drives all 17 front LEDs (`CmdID 51` + `ledtest bays`) from the OpenDrobo Web Dashboard or CLI!
> 4. **60-Second Boot Cylon Light Show** — sweeps the blue capacity bar at boot so you immediately **see** your custom firmware booted cleanly (zero PC needed; auto-restores stock BeyondRAID LEDs after 60 s!).
>
> *(Want **100% pure stock** `4.2.1` with ONLY Immortal PMU and zero LED/custom mods? Use [`../pmu/stock_5N_421_immortal_pmu_v124.tdf`](../pmu/README.md)!)*

*(Folder & `.tdf` names use `+` instead of `&` for safe command-line usage across Windows PowerShell, `cmd`, Linux, and macOS.)*

---

## Choose Your Drobo 5N Build

| Folder / `.tdf` Build | Immortal PMU `v124` | Zero Phone-Home Hardening | 17-LED + 60s Boot Cylon | SuperCompatible (`--preserve-dis`) | SSH + `vxsh` + UPS + `rc.local` | Recommended For |
|---|:---:|:---:|:---:|:---:|:---:|---|
| [**`5N-ODP-CF-IMMORTAL_PMU/`**](5N-ODP-CF-IMMORTAL_PMU/README.md) | ✅ | ✅ | ✅ | — | — | Minimal hardened build: Immortal PMU + zero phone-home + LED/Boot Cylon only |
| [**`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`**](5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) | ✅ | ✅ | ✅ | ✅ | — | Hardened cross-chassis disk pack migration (`5N` / `5N2` / `5D`) without SSH |
| [**`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`**](5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐ | ✅ | ✅ | ✅ | ✅ | ✅ | **Recommended Full Build:** Everything including persistent SSH, `vxsh`, remote mount (`R:\`), UPS auto-shutdown & `rc.local`! |

---

## Quick Flash Instructions (Official Drobo Dashboard)

1. Open **Drobo Dashboard** → **Tools** → **Manual Update**.
2. Select the `.tdf` inside your chosen `5N-ODP-CF-*` folder above.
3. Wait **~5 minutes** for the 5N to flash `vxWorks`, `runesa.vxe`, `LxFs`, auto-upgrade its `MSP430F2252` PMU to **`v124`** (one clean automatic PMU reboot), and finish booting.
4. When the **60-second Boot Cylon** sweeps the blue capacity LEDs at full brightness, your OpenDrobo Custom Firmware is live!

> **Safety Rule:** Always back up your internal eUSB DOM ([`../dom/README.md`](../dom/README.md)) before experimenting. Never flash `4.3.0` or `4.3.1`.
>
> **Heavy Multi-TB / Multi-Million-File SMB Write Tip (Issue #9):** Because stock Drobo `5N 4.2.1` (and `5N2 4.2.2` / `5N 4.3.1`) runs an unmodified `Linux 3.2.96-3` + `dri_dnas 2.1.0` kernel, sustained multi-million-file macOS SMB (`vfs_fruit`) copies can saturate `dri_dnas`'s block queue or `kswapd0`'s dcache shrinker. See our forensic analysis & reversible `/var/opendrobo/rc.local` tuning recipe: [**`5n-linux-kernel-dri-dnas-panic-analysis.md`**](../../../docs/stock-firmware-analysis/5n-linux-kernel-dri-dnas-panic-analysis.md).

## Related
- [**Pure Stock `4.2.1` + Immortal PMU Only (`../pmu/README.md`)**](../pmu/README.md)
- [**SuperCompatible Cross-Model Guide (`docs/guides/supercompatible-cross-model-guide.md`)**](../../../docs/guides/supercompatible-cross-model-guide.md)
- [**Drobo 5N Modding & Patching Technical Reference (`MODDING-GUIDE.md`)**](MODDING-GUIDE.md)
- [**OpenDrobo 5N LED Controller (`tools/drobo5n-leds/`)**](../../../tools/drobo5n-leds/README.md)
