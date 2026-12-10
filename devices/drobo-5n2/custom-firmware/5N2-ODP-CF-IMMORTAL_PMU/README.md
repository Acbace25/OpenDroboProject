# `5N2-ODP-CF-IMMORTAL_PMU` — Drobo 5N2 Minimal OpenDrobo Custom Firmware

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5N2 ONLY** (NEVER flash onto a 5N or 5D!) |
| **Base Firmware** | Stock `4.2.2-13.45.114559` |
| **Firmware File** | [`5N2-ODP-CF-IMMORTAL_PMU.tdf`](5N2-ODP-CF-IMMORTAL_PMU.tdf) (`85,046,701 B`) |
| **SHA-256** | `216455efcd243573a923895298860570c891e095f0485a29937f71c2dbebedec` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) · JFFS2 **EB `239`** (`< 30 MiB`) CRCs verified |

## Included Features
- **Immortal PMU (`v123`):** Permanently disables stock brownout-fatal `Info C` flash writes on the `MSP430F2252` PMU.
- **Zero Phone-Home Security Hardening (Built In):** Permanently disables `analytics.sh`, `analytics_boot.sh`, and `DroboAppsAnalytics.sh`, null-routes dead `drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` domains in `/etc/hosts`, and removes stock Drobo's unauthenticated UDP port `4999` SSH trigger.
- **Full 17-LED Hardware Control + LAN `ESACommand` Unlock:** Ported directly to 5N2 `4.2.2` (`esaRegisterDeviceIoctl` @ `0x012912cc`, `ledTestCommandHandler` @ `0x00492ec0`, `HAManager` @ `0x0012572c`).
- **60-Second Boot Cylon Light Show (`/usr/local/bin/opendrobo-boot-show.sh`):** Placed cleanly in **EB `239`** (inside the active `30 MiB` rootfs window); visually confirms custom firmware boot, then auto-restores stock BeyondRAID LEDs!

## Optional Upgrades
- Need cross-chassis disk pack migration → [`../5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`](../5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)
- Need SSH, `vxsh`, remote mount (`R:\`), UPS & `rc.local` → [`../5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`](../5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)
