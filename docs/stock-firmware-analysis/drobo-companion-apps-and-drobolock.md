# Complete DroboApps (52 Apps), Companion Apps & `DroboLock.tda` Forensic Audit

Complete static reverse-engineering and security audit of **ALL 52 archived DroboApps `.tgz` packages** (`DroboApps_Full - Dhomas1/DroboApps/DroboApps/`), plus **`DroboLock.tda`** and **`DroboPix.1.0.8.apk`**.

Every version number, dependency, file count, port, `incron` hook, and security finding below was extracted directly from the archived `.tgz` headers, `service.sh` scripts, Apache `.conf` files, and ARM32 ELF binaries.

---

## 1. Standalone Companion Fixtures & Mobile APKs

### `DroboLock.tda` (56 Bytes) — Mystery Solved!
Often mistaken for a disk-encryption or hardware-lock package shipped alongside Drobo Dashboard. Exact raw contents of all `56` bytes:
```text
This is a test of the file being long enough. Whaoooooo.
```
**Verdict:** Plain ASCII developer/QA test fixture — NOT encryption or locking software.

### `DroboPix.1.0.8.apk` (14.29 MiB)
- Companion Android mobile camera-roll auto-uploader targeting the NAS-side `DroboPix.tgz` (`:8090` / `:18090`) and `DroboAccess` endpoints via the defunct `*.mydrobo.com` cloud relay.
- **Modern Replacement:** **Immich**, **PhotoSync (SMB)**, or **FolderSync (SMB/SFTP)** over private Wi-Fi or WireGuard/Tailscale.

---

## 2. DroboApps `v2.1` Framework Architecture & Critical Security Findings

All 51 populated `.tgz` apps target **`framework_version="2.1"`** on ARM32 EABI5 (`Drobo 5N`, `5N2`, `B810n`), extracted under `/mnt/DroboFS/Shares/DroboApps/<AppName>/` and managed via `/etc/service.subr`.

> [!CAUTION]
> **1. CRITICAL RING-0 KERNEL RCE IN `nfs.tgz` (`libexec/dlmod.sh`)!**
> `nfs.tgz` ships `libexec/dlmod.sh`, which constructs `ftp://updates.drobo.com/droboapps/kernelmodules/<MODEL>/<uname -r>/<mod>.ko`, downloads it over **unencrypted cleartext FTP with zero signature or checksum check**, and feeds it straight into **`/sbin/insmod`** as Kernel Ring 0! On any unhardened Drobo where `updates.drobo.com` is hijacked or re-registered, installing/starting `nfs.tgz` grants **instant kernel rootkit execution**. *(This ALSO proved Drobo's official `/mnt/DroboFS/System/modules/<MODEL>/3.2.96-3/*.ko` + `/sbin/insmod` mechanism documented in [`docs/research/nas-native-ntfs-kernel-study.md`](../research/nas-native-ntfs-kernel-study.md)!)*

> [!WARNING]
> **2. Dead Cloud Relays, Built-In Reverse Tunnels & 8–12 Year EOL Web Stacks:**
> - **`myDrobo.tgz` (`1.1.1.121`)** (`pkrunner` + `lerunner`) and **`DroboAccess.tgz`** (`ownCloud 9.1.8`, March 2018) rely on the defunct `*.mydrobo.com` cloud relay (dead since Drobo's 2023 bankruptcy).
> - **`QuikFynd.tgz` (`3.0.6.12`)** embeds a persistent SSH reverse-tunnel (`PipeUserName = pipeuser`, `PortForwardingAddress = 127.0.0.1`) and Google Drive connector.
> - **`apache.tgz` (`2.4.37`, `:8080/`)** acts as the shared Form-Auth reverse proxy (`/tmp/DroboApps/apache/htpasswd`, `SessionCryptoPassphrase`) for web-enabled DroboApps — running 2018-era Apache/PHP/OpenSSL with dozens of public CVEs. **NEVER port-forward any DroboApp to the public internet!**
> - **`dropbear.tgz` (`900 B`, `5` files)** is simply a tiny wrapper script that copies `enable_dropbear` into `/etc/init.d/` and starts the **stock Dropbear SSH binary already built into `LXFS`**! (Superseded cleanly by OpenDrobo `*-ODP-CF-*+EXTRAS` persistent SSH + `vxsh`.)

---

## 3. Complete 52-App Forensic Inventory (`DroboApps_Full - Dhomas1`)

**Archive Summary:** `52` `.tgz` packages (`928.1 MiB` total compressed, `51` active `v2.1` apps + `1` empty `45 B` stub `RetrospectBackup.tgz`).

### 1. Official Drobo Cloud & Mobile Suite (3 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `DroboAccess.tgz` | 32.97 MiB | 12,156 | `9.1.8.127` | `apache locale mysql` | `WebUI` | ❌ Dead Cloud / High Risk | Rebranded EOL **ownCloud 9.1.8** (2018) + `incron` `ocadapter` syncing `admin.conf`/`shares.conf`; dead `*.mydrobo.com` relay. **Replace with:** Nextcloud / WireGuard + SMB |
| `DroboPix.tgz` | 5.22 MiB | 114 | `1.0.3.80` | `apache locale python2 myDrobo` | `WebUI` | ❌ Dead Cloud / High Risk | NAS-side PHP/ARM daemon on ports `8090`/`18090` (`depends=apache locale python2 myDrobo`) for QR-code mobile photo uploads. **Replace with:** Immich / PhotoSync (SMB) |
| `myDrobo.tgz` | 17.10 MiB | 128 | `1.1.1.121` | `python2` | `WebUI` | ❌ Dead Cloud / High Risk | Drobo's `*.mydrobo.com` reverse-proxy tunnel (`pkrunner` + Let's Encrypt `lerunner` + `monit` + `admin.conf` `incron`). Dead since 2023 bankruptcy! **Replace with:** WireGuard / Tailscale VPN |

### 2. Networking, File Sharing & Remote Access (7 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `dropbear.tgz` | 900 B | 5 | `2015.67.2` | `—` | `—` | ⚠️ Superseded by ODP-CF | Tiny `900 B` 5-file wrapper that copies `enable_dropbear` to `/etc/init.d/` and starts stock built-in Dropbear SSH (`2015.67.2`) on TCP `22`. **Replace with:** OpenDrobo `*-EXTRAS` built-in SSH |
| `mailserver-1.0.0-1.tgz` | 26.36 MiB | 9,630 | `1.0.0-1` | `python2` | `:8000/` | ❌ Obsolete / High Risk | Older `1.0.0-1` bundled Postfix/Dovecot/Python2 mail suite (`:8000/`). Massive attack surface. **Replace with:** Hosted / modern Docker mail server |
| `mailserver.tgz` | 38.75 MiB | 9,435 | `1.0.1` | `python2` | `WebUI` | ❌ Obsolete / High Risk | `1.0.1` bundled ARM mail stack (`9,435` files, `38.75 MiB`, `depends=python2`). EOL crypto/TLS. **Replace with:** Hosted / modern Docker mail server |
| `netsnmp.tgz` | 2.00 MiB | 629 | `5.7.3.13` | `—` | `WebUI` | ⚠️ Legacy LAN-Only | SNMP agent (`5.7.3.13`) exposing NAS metrics over UDP `161`. **Replace with:** OpenDrobo Web Dashboard v2.0 |
| `nfs.tgz` | 1.49 MiB | 121 | `1.3.3.10` | `—` | `WebUI` | 🔴 CRITICAL RCE RISK! | **`libexec/dlmod.sh` downloads unsigned `.ko` kernel modules over cleartext `ftp://updates.drobo.com/droboapps/kernelmodules/` and runs `/sbin/insmod` as Ring-0!** Also hooks `shares.conf` via `incron`. **Replace with:** Hardened LAN-only SMB or pre-vetted local `.ko` |
| `proftpd.tgz` | 6.55 MiB | 273 | `1.3.5a-1` | `—` | `WebUI` | ⚠️ Legacy LAN-Only | FTP server (`1.3.5a`, 2015) — multiple historical CVEs (`mod_copy` RCE CVE-2015-3306!). Never expose outside LAN. **Replace with:** SFTP via OpenDrobo SSH / SMB |
| `wsdd.tgz` | 0.02 MiB | 7 | `0.6.4.6` | `python3` | `—` | ✅ Useful on LAN | Lightweight pure-Python `wsdd.py` (`0.6.4.6`, `depends=python3`) advertising Drobo shares to Windows 10/11 Network Discovery without SMBv1! **Replace with:** Keep on private LAN (or map `\\<IP>\Public`) |

### 3. Web Servers, Databases & Language Runtimes (10 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `apache.tgz` | 51.83 MiB | 6,182 | `2.4.37.48` | `—` | `:8080/` | ⚠️ EOL (LAN-Only) | Shared DroboApps WebUI reverse-proxy (`Apache 2.4.37`, port `:8080/`, Form Auth `/tmp/DroboApps/apache/htpasswd`, PHP runtime). Dozens of post-2018 CVEs. **Replace with:** Run web apps on modern Linux/Docker host |
| `java8.tgz` | 33.89 MiB | 147 | `8.33.05` | `—` | `—` | ⚠️ EOL Runtime | Oracle/OpenJDK `8u33` (`33.9 MiB`, ARM EABI5). Dependency for CrashPlan & QuikFynd. **Replace with:** Modern OpenJDK on separate host |
| `locale.tgz` | 3.77 MiB | 528 | `2.11.1.16` | `—` | `—` | ✅ Helper Package | glibc `2.11.1` locale tables (`localedef`/`locale`) required by UTF-8 apps (Apache, DroboAccess, Plex, CrashPlan). **Replace with:** Safe helper library (no daemon) |
| `mono.tgz` | 143.95 MiB | 3,487 | `5.12.0.226.2` | `—` | `—` | ⚠️ Huge EOL Runtime | `.NET / Mono 5.12.0` (`143.95 MiB` — largest DroboApp!). Legacy runtime for Sonarr/Radarr-era C# apps. **Replace with:** .NET 8+ on modern host |
| `mysql.tgz` | 33.50 MiB | 3,909 | `5.6.32.29` | `apache` | `WebUI` | ⚠️ EOL (LAN-Only) | `MySQL 5.6.32` (`33.5 MiB`, `depends=apache`). Required by DroboAccess, WordPress & Koken. EOL since 2021. **Replace with:** MariaDB / Postgres on modern host |
| `nodejs.tgz` | 19.19 MiB | 5,417 | `8.11.2.7` | `—` | `—` | ⚠️ EOL Runtime | `Node.js 8.11.2` (`19.2 MiB`, EOL Dec 2019). Dependency for FileShadow. **Replace with:** Node.js 22 LTS on modern host |
| `perl5.tgz` | 16.09 MiB | 2,555 | `5.20.2` | `—` | `—` | ⚠️ Legacy Runtime | `Perl 5.20.2` (`16.1 MiB`, 2015). **Replace with:** Modern Linux host |
| `python2.tgz` | 36.58 MiB | 8,935 | `2.7.11.7` | `—` | `—` | ⚠️ EOL Runtime | `Python 2.7.11` (`36.6 MiB`, EOL Jan 2020). Dependency for myDrobo, DroboPix, CouchPotato, Headphones, SABnzbd, SickBeard. **Replace with:** Python 3.11+ |
| `python3.tgz` | 38.50 MiB | 8,347 | `3.9.7.2` | `—` | `—` | ✅ Useful Local Runtime | `Python 3.9.7` (`38.5 MiB`, `8,347` files — one of the newest official DroboApps!). Powers `wsdd` and local admin scripts on 5N/5N2. **Replace with:** Python 3.9+ (safe for LAN/offline scripts) |
| `ruby2.tgz` | 6.69 MiB | 1,533 | `2.2.3` | `—` | `—` | ⚠️ EOL Runtime | `Ruby 2.2.3` (`6.7 MiB`, EOL 2018). **Replace with:** Modern Ruby on separate host |

### 4. Media Servers, Galleries & Web CMS (8 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `firefly.tgz` | 0.69 MiB | 58 | `0.2.4.2-3` | `—` | `:3689/` | ⚠️ Legacy DAAP | `Firefly (mt-daapd) 0.2.4.2` (`:3689/`) iTunes DAAP music server (abandoned upstream ~2008). **Replace with:** Navidrome / Jellyfin |
| `koken.tgz` | 14.29 MiB | 1,278 | `0.22.24.35` | `apache mysql` | `WebUI` | ❌ Abandoned / High Risk | `Koken 0.22.24` PHP/MySQL photo portfolio CMS (`depends=apache mysql`). Upstream dead; EOL PHP. **Replace with:** Immich / PhotoPrism |
| `minidlna.tgz` | 7.41 MiB | 178 | `1.1.5` | `—` | `WebUI` | ✅ Simple LAN DLNA | `MiniDLNA 1.1.5` (`7.4 MiB`) lightweight DLNA/UPnP media streamer — still works on isolated LANs for direct-play TVs. **Replace with:** MiniDLNA / Jellyfin on mini-PC |
| `owncloud.tgz` | 29.08 MiB | 11,391 | `8.2.0` | `apache locale` | `WebUI` | ❌ EOL / High Risk | `ownCloud 8.2.0` (`29.1 MiB`, `11,391` files, 2015; predecessor of DroboAccess). Severe unpatched CVEs. **Replace with:** Nextcloud on modern host |
| `plex.tgz` | 94.50 MiB | 2,508 | `1.24.5.5173.39` | `—` | `:32400/web/index.html` | ⚠️ Outdated / LAN-Only | `Plex Media Server 1.24.5.5173` (`94.5 MiB`, `:32400/web/index.html`). Too old for modern Plex relay/auth; weak ARMv7 CPU cannot transcode. **Replace with:** Jellyfin / Plex on mini-PC mounting Drobo SMB |
| `pydio.tgz` | 17.38 MiB | 5,525 | `6.0.8` | `apache locale` | `WebUI` | ❌ EOL / High Risk | `Pydio 6.0.8` PHP web file manager (`17.4 MiB`, `depends=apache locale`). EOL PHP. **Replace with:** FileBrowser / Nextcloud |
| `twonky.tgz` | 4.62 MiB | 777 | `8.4.0.8` | `—` | `WebUI` | ⚠️ Legacy DLNA | `Twonky Server 8.4.0.8` commercial DLNA media server (license servers defunct). **Replace with:** Jellyfin / MiniDLNA on LAN |
| `wordpress.tgz` | 13.37 MiB | 2,192 | `5.3.2.26` | `apache mysql` | `WebUI` | ❌ EOL / High Risk | `WordPress 5.3.2` (`13.4 MiB`, 2019, `depends=apache mysql`). NEVER expose to internet. **Replace with:** Modern WP / static site on maintained host |

### 5. Backup, Sync & Cloud Indexing (7 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `BitTorrent_Sync.tgz` | 5.38 MiB | 52 | `2.3.8.4` | `—` | `WebUI` | ❌ Obsolete | `BitTorrent Sync 2.3.8` (`5.4 MiB`, 2016) — rebranded to Resilio Sync. **Replace with:** Syncthing / rsync |
| `crashplan.tgz` | 46.19 MiB | 197 | `4.7.0.14` | `java8 locale` | `WebUI` | ❌ Dead Service | `CrashPlan 4.7.0.14` (`46.2 MiB`, `depends=java8 locale`). Code42 shut down CrashPlan for Home in 2018 & dropped old clients. **Replace with:** Restic / BorgBackup / Backblaze B2 via host |
| `elephantdrive.tgz` | 4.42 MiB | 27 | `4.4.9.11` | `—` | `WebUI` | ⚠️ Legacy Cloud Agent | `ElephantDrive 4.4.9.11` (`4.4 MiB`, reverse-proxied at `127.0.0.1:17017` via Apache Form Auth). Old TLS stack. **Replace with:** Rclone / Restic on modern host |
| `fileshadow.tgz` | 5.00 MiB | 3,923 | `3006.10` | `nodejs` | `:2928/` | ⚠️ Legacy Cloud Agent | `FileShadow 3006.10` (`5.0 MiB`, `:2928/`, `depends=nodejs` v8). Cloud photo/file vault agent. **Replace with:** Immich / Rclone |
| `QuikFynd.tgz` | 84.59 MiB | 1,712 | `3.0.6.12` | `java8 locale` | `:9003/app/index.html` | ⚠️ Dead Cloud / Tunnel | `QuikFynd 3.0.6.12` (`84.6 MiB`, `:9003/app/index.html`, `depends=java8 locale`). Full-text NAS indexer with built-in SSH reverse-tunnel pipe (`PipeUserName = pipeuser`) & Google Drive connector! **Replace with:** Meilisearch / Paperless-ngx on modern host |
| `ResilioSync.tgz` | 12.16 MiB | 74 | `2.6.3.18` | `—` | `WebUI` | ⚠️ Legacy LAN-Only | `Resilio Sync 2.6.3.18` (`12.2 MiB`, ARM EABI5). Older protocol version. **Replace with:** Syncthing / modern Resilio on host |
| `RetrospectBackup.tgz` | 45 B | 0 | `—` | `—` | `—` | ❌ Empty Stub Archive | **`45 B` empty gzipped tar (`0` files!)** — placeholder archive in the Dhomas1 DroboApps mirror. **Replace with:** Restic / rsync / DroboDR |

### 6. Download, Torrent & Usenet Automation (7 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `aria2.tgz` | 5.30 MiB | 339 | `1.17.1-2` | `—` | `WebUI` | ⚠️ Legacy LAN-Only | `aria2 1.17.1` (`5.3 MiB`) HTTP/FTP/BitTorrent CLI downloader + WebUI. **Replace with:** aria2 / qBittorrent on Docker host |
| `couchpotato.tgz` | 8.40 MiB | 1,593 | `3.0.1` | `python2` | `WebUI` | ❌ Abandoned / Python 2 | `CouchPotato 3.0.1` (`8.4 MiB`, `depends=python2`). Abandoned movie downloader. **Replace with:** Radarr on modern host |
| `headphones.tgz` | 3.08 MiB | 1,506 | `0.5.9` | `python2` | `WebUI` | ⚠️ Legacy / Python 2 | `Headphones 0.5.9` (`3.1 MiB`, `depends=python2`). Music downloader. **Replace with:** Lidarr on modern host |
| `nzbget.tgz` | 5.57 MiB | 2,842 | `15.0-1` | `—` | `WebUI` | ⚠️ Legacy LAN-Only | `NZBGet 15.0` (`5.6 MiB`, 2015) Usenet downloader (old OpenSSL/TLS). **Replace with:** SABnzbd / NZBGet fork on modern host |
| `sabnzbd.tgz` | 5.05 MiB | 1,074 | `0.7.20-1` | `python2` | `WebUI` | ❌ Legacy / Python 2 | `SABnzbd 0.7.20` (`5.1 MiB`, 2014, `depends=python2`). Cannot negotiate modern TLS 1.2/1.3. **Replace with:** Modern SABnzbd on Docker host |
| `sickbeard.tgz` | 3.25 MiB | 871 | `0.507.63-1` | `python2` | `WebUI` | ❌ Abandoned / Python 2 | `SickBeard 0.507.63` (`3.3 MiB`, `depends=python2`). Abandoned TV automation. **Replace with:** Sonarr on modern host |
| `transmission.tgz` | 15.82 MiB | 204 | `2.84-2` | `—` | `WebUI` | ⚠️ Legacy LAN-Only | `Transmission 2.84` (`15.8 MiB`, 2014) BitTorrent daemon + WebUI. Historical DNS-rebinding CVE-2018-5702. **Replace with:** Transmission 4.x / qBittorrent on host |

### 7. CLI, Developer & System Utilities (10 Apps)

| Package | Size | Files | Version | Depends | WebUI / Port | 2026 Status | Forensic RE Notes & Modern Replacement |
|---|---:|---:|---|---|---|---|---|
| `bash.tgz` | 2.11 MiB | 146 | `4.3.42` | `—` | `—` | ✅ Safe Offline CLI | `GNU Bash 4.3.42` (`2.1 MiB`) — replaces minimal BusyBox `ash` for SSH sessions. **Replace with:** Safe local CLI tool |
| `git.tgz` | 9.79 MiB | 425 | `2.6.3` | `—` | `—` | ⚠️ Old TLS (LAN-Only) | `Git 2.6.3` (`9.8 MiB`, 2015) — works for local/SSH repos; outdated OpenSSL for HTTPS. **Replace with:** Safe for local/LAN Git over SSH |
| `htop.tgz` | 0.65 MiB | 2,694 | `1.0.3-1` | `—` | `—` | ✅ Safe Offline CLI | `htop 1.0.3` (`0.65 MiB`) interactive CPU/RAM/process monitor over SSH. **Replace with:** Safe local CLI tool |
| `mc.tgz` | 6.31 MiB | 3,188 | `4.8.14` | `—` | `—` | ✅ Safe Offline CLI | `Midnight Commander 4.8.14` (`6.3 MiB`) dual-pane terminal file manager over SSH. **Replace with:** Safe local CLI tool |
| `nano.tgz` | 1.21 MiB | 2,843 | `2.4.2` | `—` | `—` | ✅ Safe Offline CLI | `GNU nano 2.4.2` (`1.2 MiB`) terminal text editor (much friendlier than stock BusyBox `vi`!). **Replace with:** Safe local CLI tool |
| `p7zip.tgz` | 1.79 MiB | 90 | `9.38.1-1` | `—` | `—` | ✅ Safe Offline CLI | `p7zip 9.38.1` (`1.8 MiB`) 7z/zip/tar archive CLI utility. **Replace with:** Safe local CLI tool |
| `par2.tgz` | 0.09 MiB | 14 | `0.6.14` | `—` | `—` | ✅ Safe Offline CLI | `par2cmdline 0.6.14` (`0.09 MiB`) Reed-Solomon PAR2 parity verification/repair CLI. **Replace with:** Safe local CLI tool |
| `screen.tgz` | 1.06 MiB | 2,714 | `4.3.1` | `—` | `—` | ✅ Safe Offline CLI | `GNU Screen 4.3.1` (`1.06 MiB`) persistent terminal multiplexer for long SSH jobs/rsync. **Replace with:** Safe local CLI tool |
| `svn.tgz` | 4.91 MiB | 268 | `1.9.0` | `—` | `—` | ⚠️ Legacy LAN-Only | `Subversion 1.9.0` (`4.9 MiB`, 2015) SVN server/client. **Replace with:** Git on modern host |
| `unrar.tgz` | 0.12 MiB | 8 | `5.3.2` | `—` | `—` | ✅ Safe Offline CLI | `unrar 5.3.2` (`0.12 MiB`) RAR archive extractor CLI. **Replace with:** Safe local CLI tool |

---

## 4. Safe Recommendations for Drobo 5N / 5N2 / B810n Owners Today

1. **Safe Offline/LAN CLI Apps Still Worth Keeping:** `bash`, `htop`, `mc`, `nano`, `screen`, `p7zip`, `par2`, `unrar`, `python3` (`3.9.7`), and `wsdd` (`0.6.4.6` for Windows 10/11 Network Discovery without SMBv1).
2. **Use OpenDrobo Custom Firmware Instead of `dropbear.tgz`:** Flash [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) or [`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) for hardened persistent SSH + `vxsh` + zero phone-home + Immortal PMU `v124`.
3. **Uninstall / Never Expose Cloud & Web Apps:** Remove `myDrobo`, `DroboAccess`, `DroboPix`, `QuikFynd`, `CrashPlan`, `ownCloud`, `WordPress`, `Koken`, `Pydio`, `mailserver`, `proftpd`, and `nfs` (unless `libexec/dlmod.sh` FTP download is patched out!). Offload media/web apps (Plex, Jellyfin, Immich, Nextcloud, Syncthing) onto a modern low-power mini-PC / Raspberry Pi mounting your Drobo over private LAN SMB!
