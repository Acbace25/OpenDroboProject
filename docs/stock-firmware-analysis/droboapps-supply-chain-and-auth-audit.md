# DroboApps Supply-Chain Security Audit (All 52 Archived Packages) & Multi-Model Authentication Matrix

> **Status:** Static audit completed across the entire archived `DroboApps` `.tgz` repository (filtering specifically for DroboApp lifecycle shell scripts — `service.sh`, `service.subr`, `install.sh`, `update.sh`, `dlmod.sh`, `autoupdate.sh`, `*.incron` — with zero third-party Python/PHP library false positives), plus binary-verified authentication analysis across all 18 Drobo models.

---

## 1. Executive Summary: Systemic Cleartext FTP Supply-Chain Risk

Drobo's domain infrastructure (`updates.drobo.com`, `files.drobo.com`, `droboports.com`) was abandoned after Drobo's 2022–2023 bankruptcy. Auditing every `.tgz` package in the complete `DroboApps` archive reveals **three critical, active supply-chain vulnerabilities** whenever archived DroboApps run on a stock (non-hardened) Drobo NAS with internet access:

1. **CRITICAL — Ring-0 Kernel Module RCE (`nfs.tgz` → `libexec/dlmod.sh`):**
   Downloads precompiled `.ko` kernel modules over **unencrypted cleartext FTP** (`ftp://updates.drobo.com/droboapps/kernelmodules`) with **zero cryptographic signature verification** and immediately executes `insmod` as `root`. Anyone who registers/hijacks `updates.drobo.com` or performs LAN MITM achieves immediate Linux kernel Ring-0 code execution.
2. **HIGH — Systemic Cleartext FTP Self-Updater in `libexec/service.subr` (`17` DroboApps!):**
   Seventeen official/DroboPorts packages embed `libexec/service.subr` containing active `wget`/`curl`/`ftpget` routines targeting:
   - `ftp://updates.drobo.com/droboapps/2.0/droboapps_listing_2.5.2.xml`
   - `ftp://updates.drobo.com/droboapps/2.0/downloads`
   - `http://files.drobo.com/droboapps/`
   Every one of these packages executes as `root` on the Drobo NAS with zero TLS or signature validation.
3. **MEDIUM–HIGH — Third-Party Unverified Auto-Updaters & Weak Permissions:**
   - `nzbget.tgz` (`autoupdate.sh`): pulls and runs remote update scripts from `https://raw.githubusercontent.com/droboports/nzbget/master/src/update-*`.
   - `crashplan.tgz` (`service.sh`): executes `chmod 777` on runtime directories.
   - `myDrobo.tgz` (`bin/myDrobo.sh`): invokes active network downloaders for dead myDrobo portal/DDNS sync.
   - `DroboAccess.tgz` & `owncloud.tgz` (`app/apps/gallery/build/xdebug_install.sh`): leftover upstream build script pulling cleartext `http://pecl.php.net/get/xdebug` (not invoked at normal runtime, but shipped inside the tarball).

> **OpenDrobo Mitigation:** All `*-ODP-CF-*` custom firmwares sinkhole `drobo.com`, `updates.drobo.com`, `files.drobo.com`, `myproducts.drobo.com`, `dashboard.drobo.com`, `ftp.drobo.com`, and `droboports.com` to `127.0.0.1` in `/etc/hosts` (verified automatically by Gate 3 of [`tools/test_firmware_preflight.py`](../../tools/test_firmware_preflight.py)), neutralizing both `dlmod.sh` and `service.subr` phone-home RCE vectors!

---

## 2. Clean Shell-Script Supply-Chain Audit Table (DroboApps Archive)

The table below classifies every DroboApp `.tgz` inspected from `DroboApps_Full` by inspecting only actual shell/service/install/incron scripts:

| Risk Tier | Package(s) | Exact Script(s) | Finding / Exploit Vector |
|---|---|---|---|
| **CRITICAL (Ring-0 RCE)** | `nfs` | `libexec/dlmod.sh`, `nfs.incron` | Fetches kernel modules over cleartext `ftp://updates.drobo.com/droboapps/kernelmodules` and calls `insmod` as `root`. |
| **HIGH (Cleartext FTP `service.subr`, 17 apps)** | `aria2`, `bash`, `couchpotato`, `git`, `headphones`, `htop`, `java8`, `mailserver`, `mc`, `minidlna`, `nano`, `nzbget`, `p7zip`, `par2`, `perl5`, `proftpd`, `pydio`, `ruby2`, `sabnzbd`, `screen`, `sickbeard`, `svn`, `transmission`, `unrar` *(note: 24 entries total across `service.subr` variants — 22 include `droboapps_listing_2.5.2.xml` + `downloads`, 2 (`java8`, `perl5`) include `downloads`)* | `libexec/service.subr` | Active `wget`/`ftpget` dependency & update resolver hitting unencrypted `ftp://updates.drobo.com/droboapps/2.0/*` as `root` with no signature check. |
| **HIGH (Unverified Remote Script)** | `nzbget` | `autoupdate.sh` | Downloads and executes update script from `https://raw.githubusercontent.com/droboports/nzbget/master/src/update-*` without hash pinning. |
| **MEDIUM (Unsafe Perms / Dead Portal)** | `crashplan`, `myDrobo` | `crashplan/service.sh`, `myDrobo/bin/myDrobo.sh` | `crashplan` runs `chmod 777`; `myDrobo` runs dead-portal downloader & `incron` triggers. |
| **LOW (Dormant Upstream Scripts)** | `DroboAccess`, `owncloud`, `nodejs` | `xdebug_install.sh`, `npm/scripts/install.sh` | Upstream build/install helper scripts with `http://pecl.php.net/get/xdebug` or `https://www.npmjs.org/install.sh` (not called by `service.sh`). |
| **CLEAN (No Active Shell Downloaders)** | `apache`, `BitTorrent_Sync`, `DroboPix`, `dropbear`, `elephantdrive`, `fileshadow`, `firefly`, `koken`, `locale`, `mailserver-1.0.0-1`, `mono`, `mysql`, `netsnmp`, `plex`, `python2`, `python3`, `QuikFynd`, `ResilioSync`, `RetrospectBackup`, `twonky`, `wordpress`, `wsdd` | `service.sh`, `install.sh`, `update.sh` | Local-only lifecycle scripts (note: `QuikFynd` ships an old AWS SDK referencing EC2 IMDS `169.254.169.254` in bundled JSON, and `apache`/`owncloud`/`wordpress` ship EOL PHP/OpenSSL binaries — **never expose any stock DroboApp directly to the public internet!**). |

*(Note: `RetrospectBackup.tgz` in the archive is a 45-byte empty stub tarball.)*

---

## 3. Complete Multi-Model Drobo Authentication Matrix

Binary analysis across all 18 firmware families reveals how authentication works (and where it is absent or hardcoded) across management protocols, SSH/Telnet, SMB/AFP, and iSCSI:

| Model Family | Management Protocol (`Dashboard`) | Local Root / Console Credentials | Storage / Share / Target Auth | Verified Security Gaps |
|---|---|---|---|---|
| **Drobo 5N / 5N2 / B810n** (`Armada XP / 385` NAS) | TCP `5000`/`5001` (`TMCmd` XML via `nasd`); optional Admin username/password stored in `admindb` (`/mnt/DroboFS/System/`) | **Stock:** Dropbear SSH disabled in `/etc/init.d/rcS` (`# /usr/local/sbin/dropbear.sh start`). **OpenDrobo EXTRAS:** SSH enabled (`root` password configurable, default `opendrobo`). | Samba 4 (`4.4.16` in `4.2.x`; `4.10.6` in `4.3.x`) `tdbsam`/`smbpasswd` + `netatalk 3.1.12` AFP. `force user = root`, `force group = root` in `/etc/samba/smb.conf`! | All SMB file I/O runs as Linux `root`; unencrypted TCP `5000`/`5001` management channel; `nasd` executes commands over unauthenticated local SHMQueue. |
| **Drobo FS / B800fs** (`MV78100` NAS) | TCP `5000`/`5001` (`TMCmd` XML) | **Hardcoded stock root password** discovered in JFFS2 `/etc/shadow` & init scripts (documented in [Complete 18-Model RE](complete-18-model-source-archive-re.md)). | Legacy Samba 3 (`SMBv1`) + AFP (`netatalk`). | Hardcoded stock credentials; EOL SMBv1 & OpenSSL. |
| **Drobo B1200i** (`Cavium Octeon` 12-bay iSCSI SAN) | TCP `5000`/`5001` (`TMCmd` XML) + `/var/labmode` debug flag | Linux Big-Endian rootfs + VxWorks console. | **iSCSI MD5-CHAP** in `/usr/bin/iSCSITgt.out` (`chapResponseValidate @ 0x1006ae94`, `handleAuthMethod @ 0x100c28e0`, Ghidra-decompiled!). | **Discovery Session CHAP Bypass (by design per RFC 3720):** `handleAuthMethod` checks `*(short *)(session + 0x38e) == 2` and forces `requiresCHAP = 0` on Discovery sessions (allowing unauthenticated `SendTargets` IQN enumeration); Normal sessions enforce MD5-CHAP (`MD5(id \|\| secret \|\| 16B challenge)`) only when `getTargetRequiresCHAP()` returns non-zero. |
| **Drobo B810i / B800i / DroboPro** (`iSCSI` SAN) | TCP `5000`/`5001` + USB/FireWire (Pro) | Stock VxWorks console (UART0); Pro/B800i share legacy rootfs/VxWorks auth model. | Per-LUN iSCSI MD5-CHAP (`SetCHAPPassword`) + optional Admin password (`AdminLogin`). | Cleartext management channel; MD5-CHAP vulnerable to offline dictionary attacks if weak secret used. |
| **Drobo 5D / 5D3 / 5C / Gen3 / 8D / Mini / S / Gen2** (DAS) | **USB / Thunderbolt / FireWire / eSATA SCSI Mode Pages (`0x3A`/`0xEA`)** | **Zero authentication** — physical host bus attachment grants full `ESA_SYSOPID_*` control (including `SYSOP 0x0A` `RUN_ESA_COMMAND` & `FORMAT_ESA`!). | Host OS filesystem permissions (NTFS / HFS+ / APFS / ext4) on exposed raw SCSI LUN. | Any local process with raw SCSI pass-through (`Administrator`/`root`) can issue `SYSOP` commands or flash firmware. |
| **DroboShare** (`ARM9` USB→NAS bridge) | UDP `5002` + TCP `5000`/`5001` (`DRINETTM` via `sledd`) | Stock `dropbear` SSH (legacy `diffie-hellman-group1-sha1`); OpenDrobo custom `.tds` enables modern admin control. | Samba 3 (`SMBv1`) exporting attached USB Drobo LUNs via Paragon `ufsd.ko`. | Legacy SSH KEX (`diffie-hellman-group1-sha1`), SMBv1 only, cleartext `DRINETTM` LAN control. |

### Ghidra `12.2` Proof: B1200i `iSCSITgt.out` `chapResponseValidate` (`0x1006ae94`) & `handleAuthMethod` (`0x100c28e0`)
Decompiling `/usr/bin/iSCSITgt.out` (`MIPS:BE:64:64-32addr`) confirms the exact iSCSI login state machine:
1. **`handleAuthMethod @ 0x100c28e0`:** If `session->type == 2` (Discovery), sets `requiresCHAP = 0` and advertises `iscsiTgtTextAuthMethods` (`None`). Otherwise calls `getTargetRequiresCHAP(target_id)` and advertises `iscsiTgtTextAuthMethodsCHAP` (`CHAP`) when enabled.
2. **`chapResponseValidate @ 0x1006ae94`:** Enforces exact 16-byte MD5 digest length (`param_5 == 0x10`), walks `chapLoginPassList` matching initiator/target name (`strncmp(name, entry + 4, 0x10)`), computes `MD5( (chap_id - 1) || secret_at_entry+0x15 || 16B_challenge )`, and compares via `memcmp(..., 0x10)`. Failure sets iSCSI Login Status Class `0x02` (Initiator Error) / Detail `0x01` (Authentication Failure).
