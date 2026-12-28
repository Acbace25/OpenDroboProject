# Drobo 5N Custom Firmware Modding & Extending Guide

A practical community handbook for adding your own scripts, programs, SSH keys, Samba tweaks, and custom `.tdf` patches to a **Drobo 5N** running OpenDrobo Custom Firmware (`v2` / `v3`).

> [!IMPORTANT]
> **100% Compatible with Official Drobo Dashboard:** Everything in this guide preserves full compatibility with the official Drobo Dashboard app and stock BeyondRAID storage engine.

> [!WARNING]
> **Never flash pulled/bad firmware `4.3.0` or `4.3.1`**, never touch `UBSW` (U-Boot) or the MSP430 PMU, and always keep a backup of your internal eUSB Flash DOM (`/bd0`) and data! Provided **AS-IS with no warranty** under GNU GPL-3.0.

---

## 1. Where Files Live on Drobo 5N (What Survives a Reboot!)

Understanding the Drobo 5N Linux (CPU 1) filesystems is the #1 key to modding safely:

| Mount / Path | Backing Storage | Survives Reboot? | Survives Firmware Flash? | What Belongs Here |
|---|---|:---:|:---:|---|
| **`/`** (`/etc`, `/bin`, `/usr`, `/sbin`) | `LXFS` JFFS2 (`30 MiB` flash image) | ✅ Yes *(inside current FW)* | ❌ **Overwritten** by `.tdf` flash | Firmware OS files, `/usr/local/bin/vxsh`, `drobo-poweroff`, `opendrobo-boot-show.sh` |
| **`/var`** (`/var/opendrobo`, `/var/dropbear`, `/var/hosts`) | Persistent internal NAND partition | ✅ **Yes!** | ✅ **Yes!** | Small configs: `boot_show.conf`, `ups_watchdog.conf`, `rc.local`, `authorized_keys`, `shadow.override`, custom `hosts` |
| **`/mnt/DroboFS`** (`/mnt/DroboFS/Shares/...`, `/mnt/DroboFS/System/...`) | BeyondRAID HDD Pool (`ext4`) | ✅ **Yes!** | ✅ **Yes!** | Large files, **DroboApps** (`/mnt/DroboFS/Shares/DroboApps/`), custom ARM binaries, Samba `custom.conf`, `.ssh/` |
| **`/tmp`**, **`/proc`**, **`/sys`** | RAM (`tmpfs` / virtual) | ❌ Cleared on reboot | ❌ Cleared | Temporary runtime logs, PID files, scratch scripts |

> **Rule of Thumb:** Put small persistent configs & boot hooks in **`/var/opendrobo/`** (works even diskless!), and put larger programs/binaries in **`/mnt/DroboFS/Shares/DroboApps/`**!

---

## 2. Running Your Own Startup Scripts on Boot (`/var/opendrobo/rc.local`)

On **Custom Firmware `v3`**, `/etc/init.d/rcS.2` automatically checks for an executable `/var/opendrobo/rc.local` at the end of boot and runs it in the background so it can never hang the Drobo:

```sh
ssh root@<DROBO_IP>

mkdir -p /var/opendrobo
cat <<'EOF' > /var/opendrobo/rc.local
#!/bin/sh
# Custom user boot commands (runs on every boot under OpenDrobo ODP-CF)
echo "$(date): rc.local started!" >> /tmp/my_boot.log

# Example: start a custom binary stored on the HDD pool once mounted
if [ -x /mnt/DroboFS/Shares/DroboApps/mytool/mytool ]; then
    setsid /mnt/DroboFS/Shares/DroboApps/mytool/mytool >/tmp/mytool.log 2>&1 &
fi
EOF
chmod +x /var/opendrobo/rc.local
```

---

## 3. Adding Programs & Binaries to Drobo 5N

### CPU Architecture & Toolchain Target
The Drobo 5N Linux CPU (CPU 1) is a **Marvell Armada XP (ARMv7-A, little-endian, soft-float EABI `arm-linux-gnueabi`, Linux `3.2.x`, glibc `2.11`)**.
- **Best approach for custom binaries:** Cross-compile **statically linked** (`-static`) ARMv7 soft-float (`arm-linux-gnueabi-gcc -march=armv7-a -mfloat-abi=soft -static`) or Go (`GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build`) binaries! Static Go / C binaries have **zero** glibc version headaches and run straight out of `/mnt/DroboFS/Shares/DroboApps/mybin/`!
- **Shell & Built-In Tools:** BusyBox (`/bin/sh`, `awk`, `sed`, `grep`, `ping`, `nc`, `wget`, `tar`, `gzip`), `dropbear` SSH/SCP, `esa` (VxWorks CLI bridge), and `vxsh` are already built in!

### Copying Files onto Your Drobo 5N
- **Option 1 — Over SMB Share:** Copy files right into `\\<DROBO_IP>\DroboApps\` (or `Public`) from Windows Explorer / macOS Finder, then `chmod +x` over SSH!
- **Option 2 — Over SSH / SCP (`v2`/`v3`):**
  ```powershell
  # Copy a file from your PC directly to /var/opendrobo/ or /mnt/DroboFS/
  scp -O myscript.sh root@192.168.0.112:/var/opendrobo/myscript.sh
  ```
  *(Note: on modern OpenSSH 9+, pass `-O` so `scp` uses legacy SCP protocol supported by Dropbear `v2018.76`!)*

### Packaging a Standard DroboApp (`service.sh`)
Stock Drobo 5N automatically manages apps in `/mnt/DroboFS/Shares/DroboApps/<AppName>/` if they contain a standard executable `service.sh` (`start`, `stop`, `status`, `restart`):
```sh
/mnt/DroboFS/Shares/DroboApps/myapp/
├── service.sh      # Executable init script (start/stop/status)
└── bin/
    └── myapp       # Static ARMv7 binary (or shell script)
```
You can also install historic community DroboApps (`.tgz` archives from the `DroboApps` ecosystem) by dropping the `.tgz` into `/mnt/DroboFS/Shares/DroboApps/` and rebooting (or running `/usr/bin/DroboApps.sh install`).

---

## 4. Persistent SSH Keys, Passwords, Custom Hosts & Samba Tweaks

### Persistent Password Change (`v2` / `v3`)
```sh
passwd
cp /etc/shadow /var/dropbear/shadow.override
```

### Persistent Key-Based SSH Auth (`v2` / `v3`)
> **Use RSA (`-t rsa -b 4096`) or ECDSA (`-t ecdsa -b 256`) keys** — Dropbear `v2018.76` does NOT support `ssh-ed25519`.
```sh
mkdir -p /var/dropbear /mnt/DroboFS/.ssh
echo "ssh-rsa AAAA... user@pc" >> /var/dropbear/authorized_keys
cp /var/dropbear/authorized_keys /mnt/DroboFS/.ssh/authorized_keys
chmod 700 /mnt/DroboFS/.ssh && chmod 600 /mnt/DroboFS/.ssh/authorized_keys
```

### Custom Local DNS / Hostname Blocking (`/var/hosts`)
Stock `/sbin/networking/update_hosts.sh` automatically appends `/var/hosts` onto `/etc/hosts`. Add any extra entries you want to `/var/hosts`:
```sh
echo "192.168.0.10   unraid.lan" >> /var/hosts
```

### Custom Boot LED Show Presets (`/var/opendrobo/boot_show.conf`)
Install or edit `/var/opendrobo/boot_show.conf` (consumed by [`opendrobo-boot-show.sh`](./opendrobo-boot-show.sh) on boot — exits cleanly after `DURATION_SEC` and restores stock BeyondRAID LEDs with zero resident RAM usage):

```sh
mkdir -p /var/opendrobo
cat <<'EOF' > /var/opendrobo/boot_show.conf
# Supported presets: cylon | knight | pulse | solid | off
PRESET=cylon
DURATION_SEC=60
BRIGHTNESS=50
EOF
```

You can also change presets live (alongside Samba `smb.conf` & Linux `3.2.96` Issue #9 `vm.dirty_ratio` / `nr_requests` stability tuning) directly from OpenDrobo Web Dashboard (`POST /api/nas/tune`)!

### Custom Samba Tuning (Without Reflashing)
Stock Samba reads `/mnt/DroboFS/System/samba/etc/smb.conf` (and supports custom options). Always back up `smb.conf` before editing and restart Samba via `/etc/init.d/samba restart`!

---

## 5. Talking to CPU 0 (VxWorks / BeyondRAID) from Linux Scripts

Any script running on Linux CPU 1 can invoke **all 276 built-in `runesa.vxe` VxWorks commands** on CPU 0 via `/usr/bin/esa`:
```sh
/usr/bin/esa version
/usr/bin/esa showBattState
/usr/bin/esa showPMUTemps
/usr/bin/esa listSlots
/usr/bin/esa ledLevel 64          # Set full PWM brightness (1..64)
/usr/bin/esa ledtest bays 155     # Custom 5-bay LED pattern (v2/v3)
/usr/bin/esa ledtest bays restore # Restore normal drive-health LEDs
```
Or jump into an interactive session anytime with:
```sh
vxsh
```

---

## 6. Packing Your Own Custom `.tdf` Firmware (`tools/tdf_pack.py`)

Drobo 5N firmware `.tdf` containers use **no RSA/ECDSA cryptographic signature** — only IEEE CRC-32 + XOR with hardcoded `imageKey = 0x18812005` (proven across all 17 Drobo models in [`tools/tdf_pack.py`](../../../tools/tdf_pack.py)).

```powershell
# 1. Inspect and verify any official or custom .tdf:
py tools/tdf_pack.py verify devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf

# 2. Unpack all segments (UBSW, VXI2, RTPI, LXKI, LXFS) to inspect them:
py tools/tdf_pack.py unpack devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf -o unpacked_421

# 3. Build a customized v3 .tdf with your own password & Boot Cylon settings:
py tools/drobo5n-leds/drobo5n_leds.py build-tdf `
  --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
  --out  my_custom_5n_v3.tdf `
  --variant v3 --root-password MySecretPass --boot-cylon-secs 60
```

- **How `LXFS` (JFFS2) patching works without needing Linux `mkfs.jffs2`:** `tools/drobo5n-leds/drobo5n_leds.py` appends valid little-endian JFFS2 `INODE` + `DIRENT` nodes with higher version numbers directly into the `76,616` bytes of free `0xFF` space at the end of eraseblock `#239` (`EB #239`), keeping the image byte-for-byte the exact stock size (`31,457,280` B). On `v3`, `65,300` bytes of free space still remain in `EB #239` for future mods!
- **Safety Guard:** `tools/tdf_pack.py` **refuses** to touch `UBSW` (U-Boot) unless `--allow-uboot` is explicitly passed, and `drobo5n_leds.py` **refuses** pulled/bad `4.3.0` and `4.3.1` base images.

---

## Related Guides

- [**Custom Firmware `v3` (Hardened + 60s Boot Cylon + UPS/SSH)**](./5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)
- [**Custom Firmware `v2` (All 17 LEDs + Persistent Admin SSH)**](./5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)
- [**Custom Firmware `v1` (1-Byte `CmdID 51` Unlock)**](./5N-ODP-CF-IMMORTAL_PMU/README.md)
- [**Drobo 5N Custom Firmware Feasibility & Architecture**](../custom-firmware-feasibility.md)
- [**Drobo 5N Front-Panel LED, I²C & GPIO Map**](../leds-and-i2c.md)
- [**Drobo 5N Internal eUSB DOM Backup & Rollback**](../dom/README.md)
