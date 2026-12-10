# `5N-ODP-CF-IMMORTAL_PMU` — Drobo 5N Minimal OpenDrobo Custom Firmware

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5N ONLY** (NEVER flash onto a 5N2 or 5D!) |
| **Base Firmware** | Stock `4.2.1-8.123.114095` |
| **Firmware File** | [`5N-ODP-CF-IMMORTAL_PMU.tdf`](5N-ODP-CF-IMMORTAL_PMU.tdf) (`53,589,509 B`) |
| **SHA-256** | `a682f408a349156b742582bb4061c121903a713a602a40a980449681c13f7f75` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) · JFFS2 EB `239` CRCs verified |

## Included Features
- **Immortal PMU (`v124`):** Permanently disables stock brownout-fatal `Info C` flash writes on the `MSP430F2252` PMU so battery-less power cuts cannot brick the motherboard.
- **Zero Phone-Home Security Hardening (Built In):** Permanently disables `analytics.sh`, `analytics_boot.sh`, and `DroboAppsAnalytics.sh`, null-routes dead `drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` domains in `/etc/hosts`, and removes stock Drobo's unauthenticated UDP port `4999` SSH trigger.
- **Full 17-LED Hardware Control + LAN `ESACommand` Unlock:** Enables `CmdID 51` (`esaRegisterDeviceIoctl` @ `0x0129130c`), `ledtest bays <hex>` (`0x00492d54`), and `HAManager` LAN `ESACommand` (`0x001255c0`) for full front-panel LED control from OpenDrobo Web Dashboard or CLI.
- **60-Second Boot Cylon Light Show (`/usr/local/bin/opendrobo-boot-show.sh`):** Runs automatically on boot right after `nasd` starts to visually confirm OpenDrobo custom firmware loaded cleanly, then automatically restores stock BeyondRAID drive/capacity LEDs!

## Not Included (Optional Upgrades)
- No SuperCompatible cross-chassis disk pack bypass → see [`../5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`](../5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)
- No SSH / `vxsh` / UPS Watchdog / `rc.local` → see [`../5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`](../5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)

## How to Flash
**Drobo Dashboard → Tools → Manual Update** → select `5N-ODP-CF-IMMORTAL_PMU.tdf` → wait ~5 minutes for the update + automatic PMU `v123` reboot.
