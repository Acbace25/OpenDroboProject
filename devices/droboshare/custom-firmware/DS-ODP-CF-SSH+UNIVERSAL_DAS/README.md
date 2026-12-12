# `DS-ODP-CF-SSH+UNIVERSAL_DAS` — DroboShare Universal Drobo DAS + SSH + Hardened Firmware

Ready-to-flash OpenDrobo custom `.tds` firmware built from official stock **DroboShare `v1.1.2.tds`** (`DSIH` v1). Unlocks **ALL Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) with a surgical **4-byte ARM32 patch** to `usr/sbin/sledd`, while keeping the stock `uImage` kernel **100% bit-for-bit identical**.

---

## File Verification

| Field | Value |
|---|---|
| **Firmware File** | [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](DS-ODP-CF-SSH+UNIVERSAL_DAS.tds) |
| **Base Stock Release** | DroboShare `v1.1.2.tds` (`SHA-256: 8911e6449e7b07df134d45fc8e9563c6ace4c318e2e16ee695f40a06643aaf1e`) |
| **File Size** | `8,623,866` bytes (`8.22 MiB`) |
| **SHA-256** | `0a0af3b1e68d4a651d8ed62f7382cc65c795c1327f8fe8901b849cdc777bf20a` |
| **Kernel `uImage`** | **100% bit-for-bit identical** to stock `v1.1.2.tds` |
| **Hardware Test Status** | Static-verified (exact 4-byte `sledd` diff + `DSIH` & tar metadata audit); **ready for first live Drobo 5D bench test on Acbace25's Unit #1!** |

---

## What Makes Universal DAS Work (Exact 4-Byte Patch)

Stock `usr/sbin/sledd` (`PNPManager::buildESAID`) verifies `idVendor == "19b9"` (Data Robotics USB VID) and then artificially rejects every USB PID except `"0000"` (Gen1) and `"4d10"` (Gen2):

| Binary | File Offset | Virtual Address | Stock ARM32 Instruction | Patched ARM32 Instruction | Effect |
|---|---|---|---|---|---|
| `usr/sbin/sledd` | `0x0004E410` | `0x00056410` | `59 00 00 1A` (`bne 0x0005657c`) | `00 00 A0 E1` (`mov r0, r0` / `NOP`) | Accepts **any** Data Robotics `19b9:*` USB Drobo DAS while still ignoring all non-Drobo USB devices (`idVendor != "19b9"` check at `0x000563cc` remains intact!) |

Plus all hardening & SSH improvements from `DS-ODP-CF-SSH+HARDENED`:
- **Dropbear SSH** started cleanly right after `mdev -s` in `/etc/init.sh` (`root` / `opendrobo`).
- **Locked empty-password `user` account** (`user:!:500:500:`) in `/etc/passwd` and `/etc/passwd-`.
- **Zero phone-home `/etc/hosts`** sinkholing dead Drobo/Data Robotics/Analytics domains.
- **`/etc/opendrobo-release`** stamp (`OPENDROBO_UNIVERSAL_DAS=1`).

---

## Live Drobo 5D Bench Test Checklist

> **Important Note on Drobo 5D `64 TiB` NTFS:** The DroboShare kernel (`Linux-2.6.12.6-arm1`) ALREADY supports 64-bit LBAs (`CONFIG_LBD=y`), GPT partition tables (`CONFIG_EFI_PARTITION=y`), and automatically skips Windows' 16 MiB MSR (`sda1`) to select the largest data partition (`sda2`). The one unknown that only live hardware can answer is whether DroboShare's 2008 Paragon `ufsd.ko` mounts a modern `64 TiB` thin-provisioned 5D NTFS LUN natively, or whether HFS+/ext3 (or smaller LUNs) work best.

1. Keep your second DroboShare untouched stock! Flash `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` to **Unit #1** via Drobo Dashboard (do not unplug power during the ~30s update reboot).
2. Connect via SSH:
   ```bash
   ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa root@<DROBOSHARE_IP>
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
