# Stock Drobo Firmware Telemetry, Analytics, Phone-Home & Security Audit

> [!IMPORTANT]
> **Every single claim below was extracted directly from official unpacked stock Drobo firmware (`Drobo 5N 3.1.1 / 4.1.2 / 4.2.1`, `Drobo 5N2 4.2.2`, `Drobo 5D 4.2.3`, and `DroboShare v1.0.1–v1.1.2`).**
> This explains **exact** telemetry payloads, **every** external host a stock Drobo contacts, **why** Drobo Inc. added them, and **why running unhardened stock NAS firmware on an internet-connected LAN is a real security risk in 2026+.**

---

## 1. Cross-Firmware Telemetry & Phone-Home Matrix

| Device / Firmware | Built-In Google Analytics? | Analytics Tracking ID (`/etc/analytics`) | Persistent Tracking UUID | External Drobo Servers Contacted | Hardcoded External DNS / NTP | Unauthenticated LAN Backdoor |
|---|:---:|---|---|---|---|---|
| **DroboShare `v1.0.1`–`v1.1.2`** | ❌ None | — | — | None in runtime scripts (`http://www.drobo.com/` only in `/etc/motd` text) | NTP via `set_clock_from_ntp.sh` | Serial shell `exec /bin/sh` (local UART); empty-password `user` account |
| **Drobo 5N `3.1.1` (2014)** | ❌ None | — | — | `ftp://updates.drobo.com` (DroboApps catalog on demand) | DHCP DNS only | Stock Dropbear SSH hook |
| **Drobo 5N `4.1.2` / `4.2.1`** | ✅ **YES** | **`UA-18066430-6`** | **`/var/uuid`** (`uuidgen`, persists across reboots!) | `ssl.google-analytics.com`, `updates.drobo.com`, `files.drobo.com` | `pool.ntp.org` + fallback **`8.8.8.8` / `8.8.4.4`** | **UDP port `4999` root SSH trigger (`dropbear.sh rcs_start`)** |
| **Drobo 5N2 `4.2.2`** | ✅ **YES** | **`UA-18066430-6`** | **`/var/uuid`** (`uuidgen`, persists across reboots!) | `ssl.google-analytics.com`, `updates.drobo.com`, `files.drobo.com` | `pool.ntp.org` + fallback **`8.8.8.8` / `8.8.4.4`** | **UDP port `4999` root SSH trigger (`dropbear.sh rcs_start`)** |
| **Drobo 5D `4.2.3`** *(all USB/TB DAS)* | ❌ **Physically air-gapped** | — | — | **Zero** from the 5D itself (no NIC / no TCP-IP stack!). All cloud calls (`updates.drobo.com`, `myproducts.drobo.com`, `reg.drobo.com`) come from **Drobo Dashboard (`DDService.exe`)** on the host PC! | Host PC clock sync via SCSI Mode Page `0x3A` `0x05` | None over network (USB/TB local only) |

---

## 2. Exactly What Stock `5N` (`4.1.2`+) & `5N2` (`4.2.2`) Record & Transmit

Starting around the `4.x` firmware era, Drobo Inc. embedded **five telemetry scripts** directly into the NAS JFFS2 rootfs (`LXFS`):

1. **`/usr/local/bin/analytics.sh`** (`2,547 B`) — Core Google Analytics Measurement Protocol v1 emitter.
2. **`/usr/local/bin/analytics_boot.sh`** (`2,008 B`) — Launched automatically at every boot from `/etc/init.d/rcS.2` (`setsid analytics_boot.sh &`).
3. **`/usr/local/bin/dnas_configs_droboapps_99_analytics.sh`** (`2,737 B`) — Triggered automatically **both at boot AND live via `incrond`** (`/etc/incron.d/dnas_configs`) whenever `/mnt/DroboFS/System/DNAS/configs/droboapps.conf` is written!
4. **`/bin/DroboAppsAnalytics.sh`** (`2,528 B`) — Called by `/bin/DroboApps.sh` whenever any DroboApp is downloaded, installed, started, or uninstalled.
5. **`/etc/analytics`** (`14 B`) — Contains the hardcoded Google Analytics Property ID: **`UA-18066430-6`**.

### Exact HTTP POST Payload Sent to `https://ssl.google-analytics.com/collect`

Every telemetry event constructs and `POST`s this exact query string via `wget --post-data=... https://ssl.google-analytics.com/collect`:

```text
v=1
&tid=UA-18066430-6                       # Drobo Inc. Google Analytics property ID
&cid=<persistent UUID from /var/uuid>    # Generated once by uuidgen, stored in onboard flash /var/uuid!
&aip=1                                   # Request Google IP anonymization
&t=event                                 # Event hit type
&ec=<event_category>                     # "DroboNAS" or "DroboApps"
&ea=<event_name>                         # e.g. "boot", "droboappsEnabled", "droboappsInstalled", "start", "install", "download", "uninstall"
&el=<event_label>                        # Same as event_name
&ev=<event_value>                        # Numeric result code (0=OK, 1=fail, 2=domain error, or count of installed DroboApps!)
&an=<app_name>                           # "kernel", "nasd", or the exact DroboApp name (e.g. "plex", "dropbear")
&cd1=<device_model>                      # Output of getmodel.sh (e.g. "Drobo5N", "Drobo5N2")
&cd2=<kernel_version>                    # Output of uname -r (e.g. "3.2.96-...")
&cd3=<firmware_version>                  # Output of `esa vxver` (exact firmware build string)
&ua=Drobo <model>/<fw> (Linux <kv> armv7l)
&z=<unix_epoch_seconds>                  # Cache buster timestamp
```

### Every Event Recorded & Reported by Stock NAS Firmware

| Trigger | Script | Category (`ec`) | Event (`ea`) | Value (`ev`) | What It Tells Drobo Inc. |
|---|---|---|---|---|---|
| **Every normal boot** (`DNAS_STATUS` `5`/`6`) | `analytics_boot.sh` | `DroboNAS` | `boot` | `0` | Device booted cleanly, model, kernel, exact firmware version, persistent `/var/uuid` |
| **Failed mount / repair / config error** (`4`/`8`/`10`/`14`) | `analytics_boot.sh` | `DroboNAS` | `boot` | `1` | Device suffered a mount/repair/config boot error |
| **Active Directory / Domain error** (`11`/`12`/`13`) | `analytics_boot.sh` | `DroboNAS` | `boot` | `2` | Domain join / AD error during boot |
| **DroboApps toggle** (at boot & whenever `droboapps.conf` changes) | `dnas_configs_droboapps_99_analytics.sh` | `DroboNAS` | `droboappsEnabled` / `droboappsDisabled` | `0` | Whether DroboApps are turned on |
| **DroboApps count** (when enabled) | `dnas_configs_droboapps_99_analytics.sh` | `DroboNAS` | `droboappsInstalled` | `<N>` | Exact count of installed DroboApps folders |
| **App download / install / start / uninstall** | `DroboApps.sh` → `DroboAppsAnalytics.sh` | `DroboApps` | `download` / `install` / `start` / `uninstall` | `0` (OK) or `1` (fail) | Exact app name (`an`), app `version.txt` (`av`), installer ID `aiid=updates.drobo.com` |

> **Hidden Stock Opt-Out File:** Both `analytics.sh` and `DroboAppsAnalytics.sh` check `if [ -f "/mnt/DroboFS/Shares/DroboApps/.notrack" ]; then exit 1; fi` — Drobo engineers quietly included an undocumented `.notrack` file opt-out, though it was never exposed in Drobo Dashboard!

> **What Stock Firmware Does *NOT* Send:** The NAS analytics scripts do **not** exfiltrate filenames, user passwords, share contents, or your motherboard serial number (`ESAID`) to Google Analytics — they use a randomly generated `/var/uuid` (`cid`) plus model/firmware/kernel/DroboApp names. *(By contrast, the host PC's **Drobo Dashboard** app DOES send serial numbers when attempting device registration at `reg.drobo.com` / `myproducts.drobo.com`!)*

---

## 3. Every Other External Website & IP Stock Firmware Contacts (And Why)

1. **`ftp://updates.drobo.com/droboapps/2.1/droboapps_listing_2.5.2.xml` & `ftp://updates.drobo.com/droboapps/2.1/downloads/<app>.tgz`** (`/etc/service.subr`, `/bin/DroboApps.sh`):
   - **Why:** DroboApps app catalog and `.tgz` package downloads.
   - **🚨 SEVERE SECURITY RISK TODAY:** Uses **cleartext unauthenticated FTP** (`wget` with **ZERO TLS, ZERO GPG signature, ZERO SHA-256 verification**!), and then **unpacks and executes the downloaded `.tgz` as `root`**! If `updates.drobo.com` is ever hijacked, DNS-spoofed, or bought by a malicious party after Drobo Inc.'s bankruptcy, any stock Drobo clicking "Install DroboApp" would silently achieve **instant remote root code execution**!
2. **`http://files.drobo.com/droboapps/`** (`/etc/service.subr` legacy comment) & **`http://www.drobo.com/docs/`**, **`http://www.drobo.com/migration`** (`/sbin/nasd`):
   - Hardcoded documentation/redirect URLs returned to Drobo Dashboard UI popups.
3. **`pool.ntp.org`** (`/etc/ntp.conf`, `/etc/init.d/ntpd.sh`):
   - **Why:** Keeps the NAS wall clock accurate (needed for SMB timestamps, EventLog dates, and DroboDR schedules). Safe if you want LAN/internet time sync, or redirectable to your own router NTP server.
4. **Hardcoded Google Public DNS Fallback (`8.8.8.8` and `8.8.4.4`)** (`/sbin/networking/update_resolv.sh`):
   - **Why:** If your DHCP server hands out only 1 DNS server (e.g. `192.168.0.1`), `update_resolv.sh` logs `WARN: Using default DNS2 for eth1: '8.8.4.4'` and **automatically appends Google's `8.8.4.4`** (or `8.8.8.8` if no DNS1!) to `/etc/resolv.conf` — bypassing local-only Pi-hole / firewall DNS rules unless blocked at the router!
5. **Host PC Drobo Dashboard (`DDService.exe`):**
   - Repeatedly polls dead `updates.drobo.com`, `myproducts.drobo.com`, `reg.drobo.com`, and `dashboard.drobo.com` (producing the familiar yellow banner *"The Drobo server is not accessible"*). Replacing Drobo Dashboard with our zero-cloud [**OpenDrobo Web Dashboard (`dashboard/web/`)**](../../dashboard/web/README.md) eliminates all PC-side phone-home too!

---

## 4. Stock LAN Security Risks on Aging `Linux 3.2.96` Hardware

Beyond outbound phone-home, stock `5N` / `5N2` firmware carries serious legacy vulnerabilities that make internet exposure dangerous:
- **Unauthenticated UDP Port `4999` Root SSH Backdoor (`/etc/init.d/rcS.2` → `/usr/local/sbin/dropbear.sh rcs_start`):** For 10 seconds on every boot, stock firmware runs `nc -v -l -u -p 4999 -w 10 -e /usr/local/sbin/dropbear.sh start verbose &` — any single UDP packet to port `4999` from anyone on the LAN launches Dropbear SSH with a known factory password!
- **Ancient Kernel & OpenSSL (`Linux 3.2.96`, `OpenSSL 1.0.0`, `Samba 4.4.16`, `Dropbear 2018`):** End-of-life stack with unpatched CVEs — **NEVER port-forward any Drobo NAS port (SMB `445`, Dashboard `5000`/`5001`, SSH `22`, or DroboDR `873`) to the open internet!** Always keep Drobos strictly behind a firewall or private VPN (WireGuard / Tailscale).

---

## 5. How OpenDrobo Custom Firmware (`*-ODP-CF-*`) Hardens EVERY Build Automatically

Starting with our reorganized **`*-ODP-CF-*`** custom firmwares ([Drobo 5N](../../devices/drobo-5n/custom-firmware/README.md) · [Drobo 5N2](../../devices/drobo-5n2/custom-firmware/README.md)), **ALL builds** (including the minimal `IMMORTAL_PMU` tier!) ship with **mandatory Zero Phone-Home Hardening**:
- ✅ `/usr/local/bin/analytics.sh`, `/usr/local/bin/analytics_boot.sh`, and `/bin/DroboAppsAnalytics.sh` are permanently neutered (`exit 0`).
- ✅ `setsid analytics_boot.sh &` is stripped from `/etc/init.d/rcS.2`.
- ✅ `/etc/hosts` permanently null-routes all dead Drobo, DataRobotics, DroboPorts, and Google Analytics domains (`drobo.com`, `updates.drobo.com`, `myproducts.drobo.com`, `reg.drobo.com`, `dashboard.drobo.com`, `ftp.drobo.com`, `droboports.com`, `datarobotics.com`, `ssl.google-analytics.com`, etc.) to `127.0.0.1`.
- ✅ Stock Drobo's unauthenticated UDP port `4999` SSH trigger is **permanently removed** on every build (SSH is completely disabled on `IMMORTAL_PMU` / `+SUPERCOMPATIBLE`, and uses authenticated TCP `22` with persistent key/password overrides on `+EXTRAS`).
- ℹ️ **User-configured Email Alerts (`smtp.gmail.com`, etc.) are intentionally preserved** because `/sbin/nasd` sends them directly to your own SMTP server with zero Drobo cloud relay — see [**Built-In Email Alerts & SMTP Engine (`email-alerts.md`)**](email-alerts.md) for full details and how to disable them.
