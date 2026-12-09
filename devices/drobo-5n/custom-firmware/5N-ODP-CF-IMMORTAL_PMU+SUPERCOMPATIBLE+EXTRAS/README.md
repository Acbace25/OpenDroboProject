# `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS` — Drobo 5N Full Featured OpenDrobo Custom Firmware ⭐

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5N ONLY** (NEVER flash onto a 5N2 or 5D!) |
| **Base Firmware** | Stock `4.2.1-8.123.114095` |
| **Firmware File** | [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf) (`53,589,509 B`) |
| **SHA-256** | `7d06839cf74ef8f34a59f1f3908ae0adc92be3112f9398c1647fa194b663e538` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) · JFFS2 EB `239` CRCs verified |
| **Live Hardware Status** | ✅ **LIVE-VERIFIED** on Acbace25's Drobo 5N (`DRB144401A00550`): Boot Cylon, SSH + `vxsh`, Immortal PMU `v123`, loading **5D** pack (`R:\` Explorer mount!) AND loading **5N2** pack (`Y: Public` native SMB!). |

## Included Features
1. **Immortal PMU (`v123`):** Permanently eliminates stock brownout `MSP430F2252` self-bricking.
2. **SuperCompatible (`--preserve-dis`):** Loads disk packs from **5N2** (native SMB!) and **5D** (browse read-only in Windows Explorer `R:\` via [`tools/drobo_5n_remote_mount.py`](../../../../tools/drobo_5n_remote_mount.py)!) non-destructively.
3. **Full 17-LED Hardware Control + LAN `ESACommand` Unlock + 60-Second Boot Cylon Light Show** (`/usr/local/bin/opendrobo-boot-show.sh`; configurable persistently via `/var/opendrobo/boot_show.conf`).
4. **Persistent Dropbear Admin SSH (`root` / `opendrobo`):**
   - Replaces stock Drobo's unauthenticated UDP port `4999` trigger with persistent authenticated SSH on TCP port `22`.
   - Change password persistently via `/var/dropbear/shadow.override` and add SSH keys via `/var/dropbear/authorized_keys` (survives reboots!).
5. **Interactive VxWorks Console Bridge (`/usr/local/bin/vxsh`):** Run `vxsh` over SSH for live `listSlots`, `capacity`, `SmartStatus`, `showPMUState`, `ledman`, `ledtest`, etc.
6. **Zero Phone-Home Hardening:** Disables `analytics.sh`, `analytics_boot.sh`, and `DroboAppsAnalytics.sh`, and null-routes dead `drobo.com` / `datarobotics.com` / `google-analytics.com` domains in `/etc/hosts`.
7. **UPS Auto-Shutdown & User Hook:** Includes `/usr/local/bin/drobo-poweroff`, built-in ping watchdog `/usr/local/bin/opendrobo-ups-watchdog.sh` (configure `/var/opendrobo/ups_watchdog.conf`), and `/var/opendrobo/rc.local` startup hook.

## How to Flash
**Drobo Dashboard → Tools → Manual Update** → select `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf` → wait ~5 minutes. Connect via `ssh root@<DROBO_IP>` (default password `opendrobo`, change immediately!).
