# DroboDR (Drobo Disaster Recovery / `drobosync`) — Complete Reverse Engineering (`docs/DroboDR/`)

> [!IMPORTANT]
> **MYTH BUSTED (`2026-12-10` — Proven Directly From Unpacked Drobo 5N2 `4.2.2` & 5N `4.2.1` Firmware!):**
> Drobo's marketing claimed *"DroboDR uses a proprietary replication protocol."*
> **In reality, DroboDR is 100% standard open-source `rsync` (`rsync --daemon` over TCP port `873`) orchestrated by 5 shell scripts in `/etc/init.d/` and `ReplicationManager` inside `/sbin/nasd`!**
>
> **BONUS DISCOVERY:** Even the **Drobo 5N (`4.2.1`)** — where Drobo hid the DroboDR button in Dashboard to upsell the 5N2/B810n — **already has `/bin/rsync` and ALL 6 DroboDR `/etc/init.d/*sync*` scripts pre-installed in its stock firmware!**

---

## Documents in This Folder
- [**Complete DroboDR Architecture, Wire Protocol, Security Audit & Linux/NAS Interoperability Guide (`protocol-and-architecture.md`)**](protocol-and-architecture.md) — Every script, file path, `rsync` flag, `nasd` `ReplicationManager` command, cleartext security warning, and step-by-step recipe to replicate a Drobo 5N2 (or 5N) directly to **any standard Linux / Synology / UnRAID / TrueNAS `rsyncd` server**!

![Drobo 5N2 DroboDR tab in official Drobo Dashboard](../beyondraid/images/drobodr_5n2_dashboard_tab.jpg)

## Quick Architecture Summary

| Component | Exact Verified Path / Value (`5N2 4.2.2` & `5N 4.2.1`) |
|---|---|
| **Transport Engine** | Standard **`/bin/rsync`** (`441,476 B`, symlinked at `/sbin/rsync`) — **TCP port `873`** |
| **Wire Encryption** | ❌ **NONE (CLEARTEXT `rsync://` daemon protocol!)** — **NEVER expose TCP `873` to the open internet without a VPN (WireGuard/Tailscale/SSH tunnel)!** |
| **Daemon Privilege** | `uid = root`, `gid = root` |
| **Three `rsync` Modules** | **`[FSShares]`** (`/mnt/DroboFS/Shares/`), **`[FSHomeDir]`** (`/mnt/DroboFS/home/`), **`[FSConfig]`** (`/mnt/DroboFS/System/DNAS/configs/source/`) |
| **Exact Client Flags** | `/sbin/rsync -axXhh --delete [--sparse] --stats --password-file=... --exclude-from=...` |
| **Dashboard Management Commands (`nasd`)** | `eCmdGetDroboSyncSettings`, `eCmdSetDroboSyncSettings`, `eCmdGetDroboSyncLog`, `eCmdGetDroboSyncSummaryLog`, `eCmdGetDroboSyncDetailedLog` |
| **Dual-NIC Routing (`5N2`/`B810n`)** | `/etc/init.d/is_sync_route_needed` + `/etc/init.d/update_drobosync_route eth1` (defaults to `eth1` or `bond0` when cross-subnet!) |
| **On-Pack Config & Logs** | `/mnt/DroboFS/System/DNAS/configs/droboSync.conf`, `/mnt/DroboFS/System/DroboSync/{conf,security}/`, `/mnt/DroboFS/SystemLogs/DroboSync/logs/{rsync.log,sync_summary.log}` |
