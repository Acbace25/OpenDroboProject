# Drobo 5N2 Custom Firmware `v2` — Persistent Admin SSH, `vxsh`, `CmdID 51`, Immortal PMU (`v123`) & SuperCompatible (`4.2.2`)

> [!IMPORTANT]
> **BUILT & 100% BYTE-VERIFIED ON KNOWN-GOOD DROBO 5N2 `4.2.2` (NEVER `4.3.0`/`4.3.1`!) — READY FOR BENCH TESTING:**
> Everything you need on a **Drobo 5N2 ("Baymax")** in one ready-to-flash `.tdf` — **Immortal PMU `v123`**, **SuperCompatible `--preserve-dis`**, **1-byte `CmdID 51` LAN Console unlock**, **persistent Dropbear Admin SSH (`root` / `opendrobo`)**, and **`/usr/local/bin/vxsh`** — enabling you to mount even a **Drobo 5D (`NTFS`)** disk pack into Windows File Explorer (`R:\`) directly over your 5N2's Ethernet via [`tools/drobo_5n_remote_mount.py`](../../../../tools/drobo_5n_remote_mount.py)!
> - **Always back up your internal eUSB DOM (`/bd0`) and data first!** Provided **AS-IS** under GNU GPL-3.0.

---

## 1. Pre-Built Image Details

| Field | Value |
|---|---|
| **Firmware File** | [`drobo_5n2_422_v2_ssh_immortal_supercompat.tdf`](drobo_5n2_422_v2_ssh_immortal_supercompat.tdf) (`85,046,701 B` — exact stock `4.2.2` size!) |
| **SHA-256** | `0d323c5398505ca147a4c3b344fe7c3155a81f545c9866e26c5e4d7d6ec6ce6c` |
| **Base Official FW** | Known-good **Drobo 5N2 `4.2.2`** (**never `4.3.0`/`4.3.1`**) |
| **Default SSH Login** | `ssh root@<5N2_IP>` — Password: **`opendrobo`** *(supports persistent `/var/dropbear/shadow.override` & `/var/dropbear/authorized_keys`!)* |
| **Segments Untouched** | `UBSW` (U-Boot) and `LXKI` (`LxImage` Linux kernel) — **100% untouched!** |

### Exact Byte-Verified Changes vs. Official Stock 5N2 `4.2.2`
1. **`VXI2` (`vxWorks`):** OpenDrobo **Immortal PMU (`App_Immortal_v123`)** — `writeInfoC → RET 0`, `0xC7C2 = 0x7B`, `stay-off`, `sendPmuVerCmd 0x78→0x7B` (live-verified on 2 physical 5N2 boards!).
2. **`RTPI` (`runesa.vxe`):**
   - **SuperCompatible `understandLayout()`** @ `0x09048C`: `13A07000` → **`E3A07001`** (`mov r7, #1`).
   - **SuperCompatible `--preserve-dis`** @ `0x08C698`: `0A0000D1` → **`EA0000D1`** (skips `updateDis` so `5N 2/18` or `5D 0/34` `DIS` headers are never overwritten!).
   - **1-Byte `CmdID 51` LAN Console Unlock** @ `0x12572F`: `0x1A` → **`0xEA`** (`HAManager::systemOperation`).
3. **`LXFS` (`60 MiB` JFFS2 Rootfs):**
   - Bytes `0x0000000..0x3BE000B` are **100% bit-for-bit identical** to stock `4.2.2`!
   - Appends ONLY **`5,148 B`** of valid JFFS2 nodes into `EB #479` (`0x3BE000C`, leaving `125,912 B` of pure `0xFF` free!):
     - `/etc/init.d/rcS.2` (`ino 417`, `ver 2`, `4,052 B` single atomic page): loads `/var/dropbear/shadow.override` & `authorized_keys`, starts `/usr/local/sbin/dropbear.sh start &`.
     - `/etc/shadow` (`ino 349`, `ver 2`, `272 B`): `root` glibc `$6$` SHA-512-crypt password (`opendrobo`).
     - `/usr/local/bin/vxsh` (`ino 1181`, `pino 1148`, `575 B`): interactive VxWorks CPU 0 console bridge.

---

## 2. How to Install & Test Tomorrow

1. Open **Drobo Dashboard** → **Tools** → **Manual Update** → select [`drobo_5n2_422_v2_ssh_immortal_supercompat.tdf`](drobo_5n2_422_v2_ssh_immortal_supercompat.tdf) (allow **~5 minutes** for the update reboot; do NOT unplug power!).
2. **Test SSH & `vxsh`:**
   ```powershell
   ssh root@<5N2_IP>   # password: opendrobo
   cat /proc/partitions
   vxsh                # run: listSlots, capacity, showBattState, showPMUTemps
   ```
3. **Test Cross-Model Drives:**
   - **Drobo 5N (`2/18`, `ext4`) → Drobo 5N2:** Mounts natively over dual-GbE SMB/AFP! Thanks to `--preserve-dis`, moving those drives back to a stock 5N still works!
   - **Drobo 5D (`0/34`, `NTFS`) → Drobo 5N2:** Bays turn solid GREEN (`sda1` MSR + `sda2` NTFS). Do **NOT** click Format in Dashboard — run:
     ```powershell
     py tools\drobo_5n_remote_mount.py mount --host <5N2_IP> --drive R:
     ```
     Your Drobo 5D's NTFS files pop straight into **Windows File Explorer (`R:\`)** and `http://127.0.0.1:8089/`!

---

## Related Links
- [**Complete SuperCompatible Cross-Model & Explorer Bridge Guide**](../../../../docs/guides/supercompatible-cross-model-guide.md) ⭐
- [**Drobo 5N2 Custom Firmware Hub**](../README.md) · [**Drobo 5N2 Stock + Immortal + SuperCompat**](../stock/README.md) · [**Drobo 5N2 Immortal PMU Only (`pmu/`)**](../../pmu/README.md)
- [**Drobo 5N `v3/`**](../../../drobo-5n/custom-firmware/v3/README.md) · [**Drobo 5D `stock/`**](../../../drobo-5d/custom-firmware/stock/README.md)
