# DroboDR (`drobosync`) — Full Architecture, Scripts, Security Audit & Open-Source Target Guide

Every script, file path, `rsync` module, and C++ class name below was extracted directly from **Drobo 5N2 `4.2.2-13.45.114559`** (`LXFS` + unstripped `/sbin/nasd`) and cross-checked against **Drobo 5N `4.2.1-8.123.114095`**.

---

## 1. How DroboDR Actually Works (Zero Proprietary Wire Protocol!)

Inside `/sbin/nasd`, **`ReplicationManager`** (`ReplicationSchedThread` + `ReplicationWorkerThread` + `ReplicationManagerLog`) manages DroboDR entirely by generating config/secrets files on the disk pack and invoking shell scripts in `/etc/init.d/`:

```text
  [Drobo Dashboard UI]  <-- TCP 5001 XML (eCmdGetDroboSyncSettings / eCmdSetDroboSyncSettings) -->
                                          │
                                          ▼
  [Source Drobo 5N2 / B810n]              │                  [Target Drobo 5N2 / B810n — OR ANY Linux PC!]
  nasd::ReplicationSchedThread            │                  nasd::EnterTargetMode()
    ├── writes droboSync.conf             │                    └── /etc/init.d/start_sync_daemon
    ├── writes targetIP + secrets         │                          └── /sbin/rsync --daemon (TCP 873, root)
    ├── /etc/init.d/update_drobosync_route│                                ├── [FSShares]  -> /mnt/DroboFS/Shares/
    └── /etc/init.d/start_sync  ──────────┼── Plain TCP 873 (rsync://) ───►├── [FSHomeDir] -> /mnt/DroboFS/home/
          (3 sequential rsync passes!)    │                                └── [FSConfig]  -> .../configs/source/
```

---

## 2. Exact On-Disk File & Directory Layout (Stored on the Disk Pack!)

Because DroboDR stores its config and secrets inside `/mnt/DroboFS/System/`, **your DroboDR role (Source/Target), target IP, schedule, and secrets travel with the disk pack!**

Initialized on every boot by `/etc/init.d/rcS.3` → `/etc/init.d/drobosync_dir_init`:

| Path on Disk Pack | Purpose |
|---|---|
| `/mnt/DroboFS/System/DNAS/configs/droboSync.conf` | Master XML DroboDR settings (`SyncMode`, `TargetIP`, schedule/interval, excluded shares) |
| `/mnt/DroboFS/System/DNAS/configs/source/` | Target's staging directory where the Source's `/mnt/DroboFS/System/DNAS/configs/` (users, shares, permissions, `dpid`) are replicated! |
| `/mnt/DroboFS/System/DroboSync/conf/rsync.conf` | Auto-generated `rsyncd.conf` used by Target mode |
| `/mnt/DroboFS/System/DroboSync/conf/targetIP` | Plaintext IPv4 address of the Target Drobo (read by `is_sync_route_needed` & `update_drobosync_route`) |
| `/mnt/DroboFS/System/DroboSync/conf/volumeexclusions` | List of excluded share names passed to `rsync --exclude-from=` |
| `/mnt/DroboFS/System/DroboSync/conf/configexclusions` | Excluded config files (so Source doesn't overwrite Target's own `network.conf` / `droboSync.conf`!) |
| `/mnt/DroboFS/System/DroboSync/security/rsync.secrets` | `rsyncd` authentication secrets file (`username:password` on Target, plaintext password on Source) |
| `/mnt/DroboFS/System/DroboSync/security/rsync.pid` | Active `rsync` daemon or worker PID (used by `ReplicationSchedThread::StopSync` to `SIGTERM`/`SIGKILL`) |
| `/mnt/DroboFS/SystemLogs/DroboSync/logs/rsync.log` | Detailed verbose `rsync` log (auto-rotated at `52,448,800 B` = ~50 MiB!) |
| `/mnt/DroboFS/SystemLogs/DroboSync/logs/sync_summary.log` | Summary XML/text log shown in Dashboard's **DroboDR** tab (`Update Summary Log` / `Save Detailed Logs`) |

---

## 3. Exact Target Mode Daemon (`/etc/init.d/start_sync_daemon`)

When a Drobo 5N2 is placed into **Target Mode**, `nasd` calls:
```sh
/etc/init.d/start_sync_daemon <config_file> <log_file> <username> <secrets_file> <pid_file>
```
which writes `/mnt/DroboFS/System/DroboSync/conf/rsync.conf` verbatim:
```ini
pid file = /mnt/DroboFS/System/DroboSync/security/rsync.pid
uid = root
gid = root

[FSShares]
  path = /mnt/DroboFS/Shares/
  comment = Volume 1 Shares
  read only = no
  auth users = <USERNAME>
  secrets file = /mnt/DroboFS/System/DroboSync/security/rsync.secrets

[FSHomeDir]
  path = /mnt/DroboFS/home/
  comment = Home Directories
  read only = no
  auth users = <USERNAME>
  secrets file = /mnt/DroboFS/System/DroboSync/security/rsync.secrets

[FSConfig]
  path = /mnt/DroboFS/System/DNAS/configs/source/
  comment = B810n Configuration
  read only = no
  auth users = <USERNAME>
  secrets file = /mnt/DroboFS/System/DroboSync/security/rsync.secrets
```
and launches:
```sh
/sbin/rsync -v --config=$CONFIG_FILE_PATH --daemon --log-file=$LOG_FILE_PATH
```
*(Notice Drobo literally kept the comment `B810n Configuration` from when they ported DroboDR from the 8-bay B810n onto the 5N2 — and left `/etc/.default_sync_target_combined.conf` to keep the Target clean of local shares/DroboApps while in Target mode!)*

---

## 4. Exact Source Mode 3-Pass Sync (`/etc/init.d/start_sync`)

On schedule (or when you click **Start DroboDR Now**), `ReplicationWorkerThread` runs `/etc/init.d/start_sync`, which executes **three sequential `rsync` passes**:

1. **Pass 1 — Shares (`/mnt/DroboFS/Shares/` → `::FSShares`):**
   ```sh
   /sbin/rsync -axXhh --delete --sparse --stats \
     --password-file=$PASSWD_FILE_PATH \
     --exclude-from=$VOL_EXCLUDE_FILE_PATH \
     /mnt/DroboFS/Shares/ --log-file=$LOG_FILE_PATH \
     $USERNAME@$TARGET_IP::FSShares
   ```
   - `-a`: archive (recursive, symlinks, perms, timestamps, owner/group)
   - `-x`: stay on one filesystem
   - `-X`: preserve extended attributes (Windows/Samba ACLs & SELinux labels!)
   - `-hh`: double human-readable numbers in stats
   - `--delete`: mirror deletions on Target
   - `--sparse`: preserve sparse files (Time Machine bundles, VM images)
2. **Pass 2 — User Home Directories (`/mnt/DroboFS/home/` → `::FSHomeDir`):**
   ```sh
   /sbin/rsync -axXhh --delete --stats \
     --password-file=$PASSWD_FILE_PATH \
     /mnt/DroboFS/home/ --log-file=$LOG_FILE_PATH \
     $USERNAME@$TARGET_IP::FSHomeDir
   ```
3. **Pass 3 — Shares, Users & Permissions Config (`/mnt/DroboFS/System/DNAS/configs/` → `::FSConfig`):**
   ```sh
   /sbin/rsync -axXhh --delete --stats \
     --password-file=$PASSWD_FILE_PATH \
     --exclude-from=$CONFIG_EXCLUDE_FILE_PATH \
     /mnt/DroboFS/System/DNAS/configs/ --log-file=$LOG_FILE_PATH \
     $USERNAME@$TARGET_IP::FSConfig
   ```
   - Prints `RSYNC_RET_VALUES: $RET1 $RET3 $RET4` which `ReplicationWorkerThread` parses to report success/partial failure to `sync_summary.log` and Dashboard!

### Dual-NIC Routing Behavior (`is_sync_route_needed` & `update_drobosync_route`)
On dual-Gigabit units (`5N2` / `B810n`), `nasd` checks whether `targetIP` is on the same subnet as `bond0`, `eth0`, or `eth1`. If `targetIP` is on a **different** subnet, `update_drobosync_route eth1` adds a host route via **`eth1`** (the outer RJ-45 port!) or `bond0` — allowing dedicated replication traffic on Port 2!

---

## 5. CRITICAL Security Warning (Read Before Using DroboDR!)

> [!CAUTION]
> **DroboDR DOES NOT ENCRYPT YOUR DATA IN TRANSIT!**
> `rsync --daemon` (`::Module` over TCP port `873`) only uses an MD4/MD5 challenge-response for the password — **every single file, filename, user config, and share permission is sent in 100% plaintext over TCP `873`**, and the Target daemon runs as **`uid = root`**.
> - **Safe:** Over a trusted private LAN, or across the internet **inside a site-to-site VPN (WireGuard, Tailscale, OpenVPN, IPsec)**!
> - **NEVER SAFE:** Port-forwarding TCP `873` directly on your router to the public internet!

---

## 6. Bonus Unlock — Replicating a Drobo 5N2 (or Drobo 5N!) to ANY Linux PC / Synology / UnRAID / TrueNAS!

Because DroboDR is literally standard `rsyncd` with modules `[FSShares]`, `[FSHomeDir]`, and `[FSConfig]`:
1. **Replicate a Drobo 5N2 → Any Linux Server / NAS (Without Buying a Second 5N2!):**
   - Run standard `rsync --daemon` on your Linux box / UnRAID / Synology / Raspberry Pi with those exact 3 module names (`[FSShares]`, `[FSHomeDir]`, `[FSConfig]`) pointing to `/backup/drobo/{Shares,home,configs}` and matching `auth users` + `secrets file`.
   - Or, on any Drobo 5N / 5N2 running **`+EXTRAS`** (`SSH` enabled), you can even run **encrypted `rsync -axX --delete -e "ssh ..."`** via `/var/opendrobo/rc.local` or cron straight to any modern SSH server!
2. **Drobo 5N Hidden Parity:**
   - Every single DroboDR binary and script (`/bin/rsync`, `/etc/init.d/start_sync`, `/etc/init.d/start_sync_daemon`, `/etc/init.d/drobosync_dir_init`) is **already present on Drobo 5N `4.2.1`**! Only the Dashboard UI feature bit hides the DroboDR tab on 5N — over SSH on `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`, you can invoke `/etc/init.d/start_sync` or `/bin/rsync` directly!
