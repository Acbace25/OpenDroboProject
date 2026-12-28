# `DS-ODP-CF-SSH+UNIVERSAL_DAS` — DroboShare Universal Drobo DAS + SSH + Hardened Firmware

Ready-to-flash OpenDrobo custom `.tds` firmware built from official stock **DroboShare `v1.1.2.tds`** (`DSIH` v1). Unlocks **ALL Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) with a surgical **4-byte ARM32 patch** to `usr/sbin/sledd`, while keeping the stock `uImage` kernel **100% bit-for-bit identical**.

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

## Live Drobo 5D Bench Test Checklist

> **Live-Verified Result on Drobo 5D `64 TiB` NTFS (`2026-12-28`):** The DroboShare kernel (`Linux-2.6.12.6-arm1`) + 2008 Paragon `ufsd.ko` 6.14 **DOES natively mount a `64 TiB` thin-provisioned Drobo 5D GPT NTFS LUN (`/dev/sda2`, `137,438,920,664` sectors) at `/mnt/DroboShares/Drobo1`** and shares it over Gigabit Ethernet (`SambaInterface::addShare`)! Initial mount of a `64 TiB` NTFS volume takes ~60–90 seconds while `ufsd.ko` parses the metadata; allow it to finish mounting before browsing.

1. Keep your second DroboShare untouched stock! Flash `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` to **Unit #1** via Drobo Dashboard (do not unplug power during the ~30s update reboot).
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
