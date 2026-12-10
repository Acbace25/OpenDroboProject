# `5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS` — Drobo 5N2 Full Featured OpenDrobo Custom Firmware ⭐

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5N2 ONLY** (NEVER flash onto a 5N or 5D!) |
| **Base Firmware** | Stock `4.2.2-13.45.114559` |
| **Firmware File** | [`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf) (`85,046,701 B`) |
| **SHA-256** | `570291043cefc6ab1343d90df78d54a4fc854d1c2de98cd70bdfe29c225daca8` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) · JFFS2 **EB `239`** (`< 30 MiB`) CRCs verified |

> [!TIP]
> **FIXED (`2026-12-09`) — EB `239` SSH Fix:** Our earlier 5N2 `v2` prototype placed SSH nodes in `EB 479` (near `60 MiB`), which sits outside the `30 MiB` active rootfs window (`EB 0..239`). This build writes ALL patched/added JFFS2 nodes cleanly into the free `42,056 B` tail of **`EB 239`** (`13,192 B` written, `28,864 B` still free — identical to our live-verified Drobo 5N build!) so Dropbear SSH, `vxsh`, and Boot Cylon start immediately on first boot!

## Included Features
1. **Immortal PMU (`v123`):** Permanently eliminates stock brownout `MSP430F2252` self-bricking.
2. **SuperCompatible (`--preserve-dis`):** Loads disk packs from **5N** (native SMB!) and **5D** (browse read-only as `R:\` in Windows Explorer via [`tools/drobo_5n_remote_mount.py`](../../../../tools/drobo_5n_remote_mount.py)!) non-destructively.
3. **Full 17-LED Hardware Control + LAN `ESACommand` Unlock + 60-Second Boot Cylon Light Show** (ported cleanly to 5N2 `4.2.2`: `esaRegisterDeviceIoctl` @ `0x012912cc`, `ledTestCommandHandler` @ `0x00492ec0`, `HAManager` @ `0x0012572c`).
4. **Persistent Dropbear Admin SSH (`root` / `opendrobo`):** Replaces stock unauthenticated UDP `4999` trigger with persistent authenticated SSH on TCP port `22` (supports persistent `/var/dropbear/shadow.override` & `/var/dropbear/authorized_keys`).
5. **Interactive VxWorks Console Bridge (`/usr/local/bin/vxsh`)** for live `listSlots`, `capacity`, `SmartStatus`, `showPMUState`, `ledman`, `ledtest`.
6. **Zero Phone-Home Hardening:** Disables `analytics.sh`, `analytics_boot.sh`, and `DroboAppsAnalytics.sh`, and null-routes dead Drobo/Analytics domains in `/etc/hosts`.
7. **UPS Auto-Shutdown & User Hook:** Includes `/usr/local/bin/drobo-poweroff`, `/usr/local/bin/opendrobo-ups-watchdog.sh`, and `/var/opendrobo/rc.local`.

## How to Flash
**Drobo Dashboard → Tools → Manual Update** → select `5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf` → wait ~5 minutes. Watch for the 60s Boot Cylon, then connect via `ssh root@<5N2_IP>` (default password `opendrobo`).
