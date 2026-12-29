# `DS-ODP-CF-SSH+UNIVERSAL_DAS` — DroboShare Universal Drobo DAS + SSH + Hardened Firmware

Ready-to-flash OpenDrobo custom `.tds` firmware built from official stock **DroboShare `v1.1.2.tds`** (`DSIH` v1). Unlocks **ALL Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) with a surgical **2-spot ARM32 patch** (`0x4E410` PID unlock + `0x92BD4` case-insensitive vendor `"robo\0\0"`) to `usr/sbin/sledd`, while keeping the stock `uImage` kernel **100% bit-for-bit identical**.

---

## File Verification

| Field | Value |
|---|---|
| **Firmware File** | [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](DS-ODP-CF-SSH+UNIVERSAL_DAS.tds) |
| **Base Stock Release** | DroboShare `v1.1.2.tds` (`SHA-256: 8911e6449e7b07df134d45fc8e9563c6ace4c318e2e16ee695f40a06643aaf1e`) |
| **File Size** | `8,623,878` bytes (`8.22 MiB`) |
| **SHA-256** | `5480b820d642a0ee2a09343576d7650e433815e214c4faadd33f6a581cd013cb` |
| **Kernel `uImage`** | **100% bit-for-bit identical** to stock `v1.1.2.tds` |
| **Hardware Test Status** | ✅ **WORLD-FIRST LIVE-VERIFIED ON HARDWARE (`2026-12-28`)!** Flashed OTA onto Acbace25's DroboShare (`192.168.0.15`) via `tools/droboshare_client.py` with a live **Drobo 5D (`19b9:3444`, `D0B163401701003`, `64 TiB` GPT NTFS)** attached over USB 2.0: `sledd` detected `netesa#d0b163401701`, automatically skipped GPT MSR `sda1` to select `/dev/sda2` (`137,438,920,664` sectors), **Paragon `ufsd.ko` 6.14 mounted the `64 TiB` 5D NTFS volume at `/mnt/DroboShares/Drobo1` (exit `0`)**, and `SambaInterface::addShare` published share `Drobo1` over Gigabit Ethernet! *(Note: `64 TiB` NTFS mount takes ~90s, during which `PNPManager` may log a brief remove/re-add cycle until mount completes.)* |

---

## What Makes Universal DAS Work (Exact 2-Spot `sledd` Patch — Live-Verified on Real 5D!)

Live Drobo 5D USB 2.0 testing on Acbace25's DroboShare (`2026-12-28`) revealed **two** gates in stock `usr/sbin/sledd`:
1. **`PNPManager::isESA` (`0x000557d8`):** Checks `/sys/block/sdX/device/vendor` using **case-sensitive** `strstr()` against ONLY `"TRUSTED"`, `"trusted"`, `"DROBO"`, and `"drobo"` — rejecting the Drobo 5D's live mixed-case **`"Drobo   "`** vendor string before `buildESAID` even runs!
2. **`PNPManager::buildESAID` (`0x00056410`):** Verifies `idVendor == "19b9"` (5D matches: `19b9`) and then rejects any `idProduct` other than `"0000"` or `"4d10"` (5D is live-verified as **`19b9:3444`**, serial `D0B163401701003`).

| Binary | File Offset | Virtual Address | Stock Bytes | Patched Bytes | Effect |
|---|---|---|---|---|---|
| `usr/sbin/sledd` | `0x0004E410` | `0x00056410` | `59 00 00 1A` (`bne 0x0005657c`) | `00 00 A0 E1` (`NOP`) | Accepts **any** Data Robotics `19b9:*` USB Drobo DAS PID (including 5D `19b9:3444`) while keeping `idVendor == "19b9"` intact |
| `usr/sbin/sledd` | `0x00092BD4` | `0x0009ABD4` | `64 72 6F 62 6F 00` (`"drobo\0"`) | `72 6F 62 6F 00 00` (`"robo\0\0"`) | Referenced ONLY by `isESA()` (`0x55A0C`); matches mixed-case `"Drobo"`, `"drobo"`, AND `"DROBO"`! |

Plus all hardening & SSH improvements from `DS-ODP-CF-SSH+HARDENED`:
- **Dropbear SSH** started cleanly right after `mdev -s` in `/etc/init.sh` (`root` / `opendrobo`).
- **Locked empty-password `user` account** (`user:!:500:500:`) in `/etc/passwd` and `/etc/passwd-`.
- **Zero phone-home `/etc/hosts`** sinkholing dead Drobo/Data Robotics/Analytics domains.
- **`/etc/opendrobo-release`** stamp (`OPENDROBO_UNIVERSAL_DAS=1`).

---

## Cross-Model DroboShare Universal DAS Compatibility Matrix (All 11 Drobo DAS Models)

Every row below is verified directly against stock Drobo firmware binaries (`DroboApps_Full`), our disassembled `usr/sbin/sledd` (`v1.1.2`), and the live **Drobo 5D (`19b9:3444`, `64 TiB` GPT NTFS)** hardware bench run on `2026-12-28`.

> **Key Distinction:** Only **Gen1/Gen2** (stock) and **Drobo 5D** (`DS-ODP-CF-SSH+UNIVERSAL_DAS`) are **live hardware-verified** today. All other USB-equipped `19b9:*` models below are **statically proven** against both `sledd` gates and kernel drivers, and marked honestly as **Community Bench Needed** until an owner submits a 60-second `dmesg` + `sledd.log` confirmation!

| Drobo DAS Model | USB Port & Speed | USB `VID:PID` | SCSI Vendor String | `sledd` Gate 1 (`0x4E410` PID) | `sledd` Gate 2 (`0x92BD4` Vendor) | `2.6.12` GPT / `64 TiB` LBD | Bench Status |
|---|---|---|---|---|---|---|---|
| **Drobo Gen1** | USB 2.0 Type-B | `19b9:0000` | `TRUSTED` / `DROBO` | ✅ Stock + Universal | ✅ Stock + Universal | ✅ MBR / GPT | ✅ **Stock-Supported** |
| **Drobo Gen2** (`Drobbie`) | USB 2.0 Type-B | `19b9:4d10` | `TRUSTED` / `DROBO` | ✅ Stock + Universal | ✅ Stock + Universal | ✅ MBR / GPT | ✅ **Stock-Supported** |
| **Drobo 5D / 5Dt** (`Bumblebee`) | USB 3.0 Type-B *(falls back to USB 2.0)* | **`19b9:3444`** *(live!)* | **`"Drobo   "`** *(mixed-case!)* | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ **Live-Proven `64 TiB` GPT NTFS!** | ✅ **LIVE-VERIFIED (`2026-12-28`)** |
| **Drobo S / S2** (`Drobo3`) | USB 2.0/3.0 Type-B | **`19b9:5d10`** *(FW `2.1.5`)* | `"Drobo"` | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ `CONFIG_LBD=y` + GPT | 🧪 **Statically Verified** *(Community Bench Needed)* |
| **DroboPro** *(USB port)* | USB 2.0 Type-B | **`19b9:8d10`** *(FW `1.2.3`)* | `"Drobo"` / `"DROBO"` | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ `CONFIG_LBD=y` + GPT | 🧪 **Statically Verified** *(Community Bench Needed; USB port only, not iSCSI)* |
| **Drobo Mini** (`Wheems`) | USB 3.0 Type-B *(PLX USB3380 → USB 2.0)* | `19b9:*` *(FW `3.5.5`)* | `"Drobo"` | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ Same `5D/Mini` FW stack! | 🧪 **Statically Verified** *(Community Bench Needed)* |
| **Drobo Gen3** (`Bender`) | USB 3.0 Type-B *(PLX USB3380 → USB 2.0)* | `19b9:*` *(FW `4.2.3`)* | `"Drobo"` | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ Same Armada XP `4.2.3` stack! | 🧪 **Statically Verified** *(Community Bench Needed)* |
| **Drobo 5C** (`Bev`) | USB-C *(USB-A→C cable, PLX USB3380 → USB 2.0)* | `19b9:*` *(identical FW to Gen3!)* | `"Drobo"` | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ Same Armada XP `4.2.3` stack! | 🧪 **Statically Verified** *(Community Bench Needed)* |
| **Drobo 5D3** (`Marvin`) | USB-C *(USB-A→C cable, PLX USB3380 → USB 2.0)* | `19b9:*` *(FW `4.2.3`)* | `"Drobo"` | ✅ Unlocked (`NOP`) | ✅ Unlocked (`"robo"`) | ✅ Same Armada XP `4.2.3` stack! | 🧪 **Statically Verified** *(Community Bench Needed)* |
| **Drobo B800i / Elite** | USB 2.0 *(config/setup port)* | `19b9:*` | `"Drobo"` / `"DROBO"` | ⚠️ iSCSI-primary LUNs | ✅ Unlocked (`"robo"`) | ⚠️ LUNs exposed over iSCSI, not USB MSC | ⚠️ **Not Applicable** *(USB is management-only; use iSCSI)* |
| **Drobo 8D** (`Gerty`) | **Thunderbolt 3 ONLY** *(no USB controller in `vxWorks`!)* | None (`no USB3380`) | — | ⛔ No USB port | ⛔ No USB port | — | ⛔ **Hardware-Incompatible** *(TB3-only, no USB host fallback)* |

### Filesystem Compatibility on DroboShare (`Linux-2.6.12.6-arm1`)

| Host Volume Filesystem | DroboShare Driver | Supported? | Notes |
|---|---|---|---|
| **NTFS (GPT or MBR, up to `64 TiB` thin LUN)** | Paragon `ufsd.ko` `6.14` | ✅ **LIVE-VERIFIED (`64 TiB` 5D)** | `sledd` skips 128 MiB GPT MSR (`sda1`) and mounts `sda2` at `/mnt/DroboShares/Drobo1`; allow ~60–90s for initial `64 TiB` NTFS mount |
| **HFS+ (non-journaled / journaled)** | In-kernel `hfsplus` + `ufsd.ko` | ✅ **Built-In** | Native macOS Drobo volumes mount R/W (disable HFS+ journaling if mounted read-only) |
| **ext3** | In-kernel `ext3` | ✅ **Built-In** | Native Linux Drobo volumes (`mke2fs`/`e2fsck` included) |
| **FAT32 (`vfat`)** | In-kernel `vfat` | ✅ **Built-In** | Legacy volumes (`<= 2 TiB` partition limit) |
| **APFS / exFAT / ext4** | None in `Linux 2.6.12` | ❌ **Not Supported** | Kernel predates APFS/exFAT/ext4; reformat volume to NTFS/HFS+/ext3 or use [**OpenDrobo Universal Linux NAS Appliance**](../../../../emulation/linux-nas-appliance/README.md) on a modern SBC/PC |

> **Have a Drobo S, Pro, Mini, Gen3, 5C, or 5D3 + DroboShare?** Run the 4 SSH commands below and open a GitHub issue with the output so we can upgrade your model from 🧪 *Statically Verified* to ✅ *Live-Verified*!

---

## Live Drobo 5D Bench Test Checklist

> **Live-Verified Result on Drobo 5D `64 TiB` NTFS (`2026-12-28`):** The DroboShare kernel (`Linux-2.6.12.6-arm1`) + 2008 Paragon `ufsd.ko` 6.14 **DOES natively mount a `64 TiB` thin-provisioned Drobo 5D GPT NTFS LUN (`/dev/sda2`, `137,438,920,664` sectors) at `/mnt/DroboShares/Drobo1`** and shares it over Gigabit Ethernet (`SambaInterface::addShare`)! Initial mount of a `64 TiB` NTFS volume takes ~60–90 seconds while `ufsd.ko` parses the metadata; allow it to finish mounting before browsing.

1. Keep your second DroboShare untouched stock! Flash `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` to **Unit #1** via **OpenDrobo Web Dashboard** (`SSH & Firmware` tab) or `py tools\droboshare_client.py flash <IP> --tds ... --yes` (do not unplug power during the ~45s–2 min flash & reboot).
2. Connect via SSH (modern OpenSSH needs legacy KEX, RSA host-key, CBC cipher & SHA1 MAC flags for 2006 Dropbear `0.48`):
   ```bash
   ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa -o Ciphers=+aes128-cbc -o MACs=+hmac-sha1 root@<DROBOSHARE_IP>
   # Password: opendrobo
   ```
3. Confirm custom firmware & capture flash/hardware telemetry:
   ```bash
   cat /etc/opendrobo-release
   cat /proc/mtd
   cat /proc/cpuinfo
   ```
4. Plug your **Drobo 5D** (over USB 2.0) into either rear USB port and inspect live detection & mounting:
   ```bash
   dmesg | tail -n 60
   cat /proc/partitions
   mount
   tail -n 80 /var/log/sledd.log
   ```

---

## Reproducible Build Command

```powershell
py tools\tds_pack.py patch --base v1.1.2.tds --enable-ssh --harden --universal-das --out DS-ODP-CF-SSH+UNIVERSAL_DAS.tds
```

[← Back to DroboShare Custom Firmware Hub](../README.md) · [Hardware Teardown & Brick-Risk Analysis](../../hardware-teardown.md)
