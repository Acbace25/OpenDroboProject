# Drobo 5N Custom Firmware `v3` — Hardened, Boot Cylon, UPS Auto-Shutdown & Full 17-LED + SSH

> [!IMPORTANT]
> **100% Compatible with Official Drobo Dashboard:** OpenDrobo Custom Firmware `v3` (and `v1`/`v2`) keeps the stock Drobo network protocol (`UDP 5002`, `TCP 5000/5001`), Samba file sharing, BeyondRAID engine, and firmware update path completely intact. **Both official Drobo Dashboard and OpenDrobo Web Dashboard work cleanly side-by-side!**

> [!WARNING]
> **ALWAYS USE `4.2.1` BASE ONLY — NEVER `4.3.0` OR `4.3.1`:** Drobo pulled `4.3.0` and `4.3.1` after verified stability bugs. Custom Firmware `v3` is built strictly on last known-good **Drobo 5N `4.2.1`** (`build_tag 0x007BBDAF`). Always back up your internal eUSB DOM (`/bd0`) and data before flashing! Provided **AS-IS with no warranty** under GNU GPL-3.0.

---

## Pre-Built Image Details

| Field | Value |
|---|---|
| **File** | [`custom_5n_421_v3_hardened.tdf`](./custom_5n_421_v3_hardened.tdf) |
| **Base Official Firmware** | Drobo 5N `4.2.1` (`release.Drobo5N.4-2-1.tdf`, `build_tag 0x007BBDAF`) |
| **File Size** | `53,589,509` bytes (exact byte-for-byte size match to stock `4.2.1`) |
| **SHA-256** | `3825a564a5f193b74bf0e6ad79660625f0fd6fa085a1a08be4827319c2a96a2f` |
| **Segments Patched** | `VXI2` (`0x1cc02cfd`), `RTPI` (`0x95ad33ee`), `LXFS` (`0xbaf3e3f2`) |
| **Segments Untouched** | `UBSW` (U-Boot), `LXKI` (Linux Kernel `0xd1ad3771`), TI MSP430 PMU — **100% untouched!** |
| **JFFS2 `EB #239` Space Used** | `11,316` bytes appended (`65,300` bytes of `0xFF` free space remaining in eraseblock #239!) |
| **Default SSH Login** | `ssh root@<DROBO_IP>` — Password: **`opendrobo`** (change immediately!) |

---

## What `v3` Adds on Top of `v1` & `v2`

Custom Firmware `v3` includes **everything from [`v1`](../v1/README.md) and [`v2`](../v2/README.md)** (1-byte `CmdID 51` unlock, all **17 front-panel LEDs** including 5 Drive Bays + 17th Activity LED `⇌` (`GPIO 26`) + 10 Blue LEDs + Power LED + PWM dimming, persistent Dropbear Admin SSH on TCP `22`, and `/usr/local/bin/vxsh` CPU 0 bridge) — **PLUS four major upgrades:**

### 1. Standalone 60-Second Boot-Time Speed-5 Cylon Light Show @ Full Brightness (No PC Needed!)
- Right after the Drobo 5N finishes booting, `/usr/local/bin/opendrobo-boot-show.sh` runs natively on Linux CPU 1 (`setsid ... &` — never blocks boot or shares!), sets **full brightness (`ledLevel 64`)**, and plays a fast **Speed-5 Cylon comet sweep** across all 10 Blue LEDs, 5 Drive Bays, and the Activity LED `⇌` for **60 seconds** — with **zero PC or webpage connected!**
- When the 60 seconds finish, it cleanly runs `ledtest bays restore`, `ledseq capacity restore`, `ledtest power restore`, and `ledLevel 52` so normal BeyondRAID drive-health & capacity LEDs return automatically.
- **Customize or disable anytime over SSH (no reflashing required!):**
  ```sh
  # Edit /var/opendrobo/boot_show.conf (persists across reboots on /var NAND!)
  cat <<'EOF' > /var/opendrobo/boot_show.conf
  ENABLED=1
  DURATION=60
  BRIGHTNESS=64
  EOF

  # Run it manually anytime from SSH:
  /usr/local/bin/opendrobo-boot-show.sh
  ```
  Set `ENABLED=0` to turn off the boot show cleanly, or change `DURATION=30` / `DURATION=120` to taste!

### 2. Security Hardening & Zero Dead-Company Phone-Home
Drobo Inc. went bankrupt in 2023, yet stock `4.2.1` firmware still tries to phone home on boot and during DroboApps activity (including pinging and POSTing device UUIDs, firmware versions, and installed apps to **`ssl.google-analytics.com`** under `UA-18066430-6`, and resolving dead `*.drobo.com` subdomains that could be hijacked if expired).

`v3` hardens the stock Linux OS cleanly without breaking local LAN or Official Drobo Dashboard functionality:
- **Loopback-sinkholed dead domains in `/etc/hosts`:** `drobo.com`, `www.drobo.com`, `updates.drobo.com`, `myproducts.drobo.com`, `reg.drobo.com`, `dashboard.drobo.com`, `ftp.drobo.com`, `droboports.com`, `www.droboports.com`, `datarobotics.com`, `www.datarobotics.com`, `updates.datarobotics.com`, `ssl.google-analytics.com`, and `www.google-analytics.com` are all mapped to `127.0.0.1` for immediate local refusal with zero outbound DNS/HTTP leaks (and `/var/hosts` overrides are still merged normally).
- **Neutralized all 3 stock telemetry scripts:** `/usr/local/bin/analytics.sh`, `/usr/local/bin/analytics_boot.sh`, and `/bin/DroboAppsAnalytics.sh` are replaced with clean no-op stubs.
- **Removed stock unauthenticated UDP `4999` debug backdoor:** `/etc/init.d/rcS.2` no longer starts `dropbear.sh rcs_start` (stock 10-second unauthenticated UDP `4999` root trigger). Only authenticated persistent Dropbear SSH on TCP `22` runs.
- **Always change the default `opendrobo` password right after flashing** (see below) and keep your Drobo strictly on a trusted private LAN / VLAN!

### 3. Built-In UPS Auto-Shutdown (Zero Third-Party DroboApps Required!)
Historically, setting up automatic UPS shutdown on a Drobo 5N / 5N2 required manually installing three third-party DroboApps (`OpenSSH`, `sudo`, and `crond` — see community `r/drobo` scripts) and fighting `root` vs `Admin` permissions because `/sbin/poweroff` requires `root` to call `/usr/bin/esa vxshutdown confirm`.

**`v3` solves this out of the box with TWO built-in options:**

#### Option A: Clean 1-Command SSH Shutdown (UnRAID / Synology / Linux NUT / Raspberry Pi)
Because `v3` already ships persistent `root` Dropbear SSH and `/usr/local/bin/drobo-poweroff` (`sync` + `/sbin/poweroff` → clean BeyondRAID `esa vxshutdown confirm`):
1. **Generate an RSA or ECDSA keypair** on your UPS host (UnRAID / NUT / Pi / Windows):
   > **Important Dropbear `v2018.76` Note:** Drobo's built-in Dropbear `2018.76` supports **`ssh-rsa`** and **`ecdsa-sha2-nistp256`** public keys — it predates `ssh-ed25519`! Use `-t rsa -b 4096` or `-t ecdsa -b 256`:
   ```bash
   ssh-keygen -t rsa -b 4096 -f ~/.ssh/drobo5n_ups_rsa -N ""
   ```
2. **Install the public key persistently on your Drobo 5N** (copy the `.pub` line into `/var/dropbear/authorized_keys` — `v3` automatically mirrors it into `/mnt/DroboFS/.ssh/authorized_keys` on every boot!):
   ```bash
   cat ~/.ssh/drobo5n_ups_rsa.pub | ssh root@192.168.0.112 \
     "mkdir -p /var/dropbear /mnt/DroboFS/.ssh && tee -a /var/dropbear/authorized_keys >> /mnt/DroboFS/.ssh/authorized_keys && chmod 700 /mnt/DroboFS/.ssh && chmod 600 /mnt/DroboFS/.ssh/authorized_keys"
   ```
3. **Trigger a clean BeyondRAID shutdown from your UPS script (UnRAID `apcupsd` `doshutdown`, NUT `upssched`, etc.):**
   ```bash
   ssh -i ~/.ssh/drobo5n_ups_rsa -o BatchMode=yes -o ConnectTimeout=5 \
     root@192.168.0.112 /usr/local/bin/drobo-poweroff
   ```

#### Option B: Autonomous Built-In UPS Ping Watchdog (No NUT Server Needed!)
Plug your Drobo 5N into a dumb/unmanaged UPS, leave your home router (or a cheap non-UPS wall-plugged device) on wall power, and enable `v3`'s built-in `/usr/local/bin/opendrobo-ups-watchdog.sh` daemon:
```sh
cat <<'EOF' > /var/opendrobo/ups_watchdog.conf
ENABLED=1
TARGET_IP=192.168.0.1
CHECK_INTERVAL=15
FAIL_THRESHOLD=6
EOF
/usr/local/bin/opendrobo-ups-watchdog.sh &
```
If `TARGET_IP` stops replying to ICMP ping for `CHECK_INTERVAL × FAIL_THRESHOLD` consecutive seconds (e.g., `15s × 6 = 90s` after a wall power cut), the Drobo 5N automatically invokes `/usr/local/bin/drobo-poweroff` for a clean BeyondRAID shutdown! (Disabled by default until you set `ENABLED=1` and a valid `TARGET_IP`.)

### 4. Persistent User Startup Hook (`/var/opendrobo/rc.local`)
Put any custom shell script at `/var/opendrobo/rc.local` and `chmod +x /var/opendrobo/rc.local` — `v3` executes it cleanly on every boot after storage & networking are up! See our full [**Drobo 5N Custom Firmware Modding & Extending Guide**](../MODDING-GUIDE.md) for examples.

---

## Hardware Reality Check: Can We Add Wake-on-LAN (WoL)?

We checked both `LxImage` (Linux kernel), `vxWorks` (CPU 0), and our full TI MSP430 PMU disassembly ([`PMU_Full_v307a`](../../pmu-msp430-protocol.md)):
- **Full Power-Off (`S5`) Wake-on-LAN is physically impossible in hardware on Drobo 5N.** When the Drobo powers off (`S\n` to the MSP430), the TI MSP430 PMU physically disconnects the main `3.3V`, `5V`, and `12V` power rails to the Marvell Armada XP SoC and the Gigabit Ethernet PHY — there is no standby voltage feeding the NIC to listen for WoL magic packets, and zero WoL driver hooks exist in the stock kernel.
- **Two practical alternatives that DO work today:**
  1. **Standby / Drive Spin-Down (`CmdID 22` in OpenDrobo Web Dashboard):** Spins down all 5 HDDs to save power/noise while keeping the Gigabit Ethernet NIC, Dashboard, and SSH awake so accessing a share wakes the drives automatically.
  2. **Smart Plug / UPS AC-Restore Auto-Boot:** Because the Drobo 5N's rear power switch is mechanical (or AC-restore triggers the MSP430 boot sequence when toggled), cycling a Wi-Fi smart plug after a clean `drobo-poweroff` powers the 5N back on remotely!

---

## Flashing, Post-Flash Setup & Safe Rollback

### Flashing via Official Drobo Dashboard
1. Back up your data and internal eUSB DOM (`/bd0`).
2. Open **official Drobo Dashboard** → **Tools** → **Check for Updates** → **Manual Update** → select [`custom_5n_421_v3_hardened.tdf`](./custom_5n_421_v3_hardened.tdf).
3. Wait for the Drobo 5N to write the `.tdf` and reboot (~2–3 minutes). Right after boot completes, you'll see the **60-second Speed-5 Cylon light show at full brightness** confirm `v3` is live!

### First Thing After Boot: Change the Default Root Password!
```sh
ssh root@192.168.0.112   # Default password: opendrobo
passwd
cp /etc/shadow /var/dropbear/shadow.override
```

### Rebuilding `v3` Yourself (100% Reproducible)
```powershell
# Default v3 (with 60s Speed-5 Boot Cylon + Hardened Zero Phone-Home + Admin SSH + UPS tools):
py tools/drobo5n-leds/drobo5n_leds.py build-tdf `
  --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
  --out  devices/drobo-5n/custom-firmware/v3/custom_5n_421_v3_hardened.tdf `
  --variant v3 --password opendrobo --boot-cylon-secs 60

# Optional: build v3 with Boot Cylon disabled by default:
py tools/drobo5n-leds/drobo5n_leds.py build-tdf `
  --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
  --out  custom_5n_421_v3_nocylon.tdf `
  --variant v3 --no-boot-cylon
```
You can also build `v3` directly with one click inside the **OpenDrobo Web Dashboard** (`SSH & Firmware` tab)!

### Rolling Back to Official Stock `4.2.1`
Simply flash the untouched stock [`devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf`](../../firmware/4.2.1/release.Drobo5N.4-2-1.tdf) via official Drobo Dashboard Manual Update. (Optional: delete `/var/opendrobo` and `/var/dropbear` over SSH before rolling back if you want `/var` completely clean.)
