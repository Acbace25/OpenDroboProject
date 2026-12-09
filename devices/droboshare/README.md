# DroboShare ("Sled") — Hardware, Linux OS & `.tds` Firmware Reverse-Engineering Hub

Network-attached **USB-to-Gigabit-Ethernet "sled"** accessory for early USB Drobo units (Gen1 / Gen2), owned by **Acbace25 (2 physical units acquired for £13, arriving soon for teardown, serial console capture & flash dumping!)**.

Everything documented below was **reverse-engineered directly from official DroboShare firmware packages (`v1.0.1.tds` – `v1.1.2.tds` / `v51SledUpgrade.tds` + `ReleaseNotes51.txt`)** ahead of live hardware arrival!

---

## 1. Verified Hardware & Software Profile (From `v1.1.2.tds` Kernel & Rootfs)

| Component | Verified Specification | Source Proof |
|---|---|---|
| **Internal Codename** | **"Sled"** (`SledFS`, `/usr/sbin/sledd`, `/etc/sled/sled.conf`, `v51SledUpgrade.tds`) | `v1.1.2.tds` rootfs & `ReleaseNotes51.txt` |
| **SoC / CPU Core** | **Marvell Orion (`ARM926EJ-Sid(wb)`, ARMv5TE)** | Decompressed `uImage` (`3,538,736 B`) |
| **Bootloader** | **Marvell U-Boot `1.1.1`** (Marvell `1.10.8` patch + DRI diag changes) / **U-Boot JPC `1.1.4`** (`JPC 1.12.1.00`) | `ReleaseNotes51.txt` |
| **Operating System** | **Embedded Linux `2.6.12.6-arm1`** (`gcc 3.4.4`, CodeSourcery ARM `2005q3`) | `uImage` (`load/entry = 0x00008000`) |
| **Flash Layout** | MTD NAND/NOR flash (`/dev/mtdblock0` kernel flash target in `sledd`) + `.tar.gz` rootfs (`341` files, `18.48 MB` unpacked) | `usr/sbin/sledd` & `v1.1.2.tds` |
| **Filesystem Support** | **Paragon `ufsd.ko`** (`/lib/modules/ufsd.ko` loaded at boot!) + in-kernel `ext3`, `HFS+`, `vfat`, `NFS`, `JFFS2` — supports **native R/W NTFS (up to 8 TB), HFS+, ext3, and FAT32** (`mkntfs`, `chkntfs`, `newfs_hfs`, `mke2fs`, `e2fsck`, `dosfsck`)! | `/etc/init.sh`, `/lib/modules/`, `/sbin/` |
| **Networking & USB Wi-Fi** | Gigabit Ethernet + **built-in USB Wi-Fi dongle drivers** (`/lib/modules/rt73.ko` PID `1723`, `/lib/modules/rt2870sta.ko` PID `2870` via `/etc/usb_add.sh` & `/usr/local/boot_load_wifi_drivers.sh`)! | `/etc/usb_add.sh`, `/etc/Wireless/` |
| **Network Services & Daemons** | `/usr/sbin/sledd` (`1.37 MB` main management/upgrade daemon), `/usr/sbin/damd` (`146 KB` DroboApps Manager), Samba `smbd`/`nmbd` (`/etc/smb.conf`), `inetd`, `telnetd`, **`/usr/bin/dropbear` SSH**, `httpd` (commented out in `init.sh`, full legacy Marvell/Rabeeh CGI web UI still sitting in `/usr/htdocs/`!), `drclock` RTC | `v1.1.2.tds` rootfs |
| **Reset Switch** | Hardware factory-reset button polled at boot by **`/bin/MVSled_Switch`** (`retVal == 1` wipes `/etc/sled`, rotates logs, resets RTC to `1970-01-01`) | `/etc/init.sh` |

---

## 2. Firmware Container Spec (`.tds` = `DSIH` v1 — 100% Unsigned!)

Unlike modern Drobo `.tdf` (`TDIH` `imageKey = 0x18812005`) containers, **DroboShare `.tds` (`DSIH` v1) has ZERO signatures and ZERO header checksums** — all 256 bytes from `0x18` to `0x117` are literally `0x00` across every single official release (`v1.0.1` – `v1.1.2`)!

| Offset | Size | Endian | Field | Verified Value (`v1.1.2.tds`) |
|---:|---:|---|---|---|
| `0x000` | `4 B` | BE `u32` | `header_size` | `0x00000118` (`280` bytes) |
| `0x004` | `4 B` | BE `u32` | `version` | `0x00000001` (`1`) |
| `0x008` | `4 B` | ASCII | `magic` | `"DSIH"` (`DroboShare Image Header`) |
| `0x00C` | `4 B` | BE `u32` | `build_or_flags` | `0x00022328` (identical across `v1.0.1`–`v1.1.2`) |
| `0x010` | `4 B` | BE `u32` | `rootfs_size` | `0x006A5670` (`6,968,944 B` — standard `.tar.gz` archive!) |
| `0x014` | `4 B` | BE `u32` | `kernel_size` | `0x0019EEC0` (`1,699,520 B` — U-Boot `uImage` `0x27051956`) |
| `0x018` | `256 B` | — | Reserved / Padding | **All `0x00` bytes** (`0` non-zero words!) |
| `0x118` | `8 B` | — | Inter-header pad | `00 00 00 00 00 00 00 00` |
| `0x120` | `rootfs_size` | gzip | **Rootfs `.tar.gz`** | `1f 8b 08 ...` → unpacks to `18,483,200 B` POSIX `tar` (`341` entries!) |
| `0x120 + rootfs_size` | `kernel_size` | BE | **Linux `uImage`** | `27 05 19 56` (`Linux-2.6.12.6-arm1`, `load = ep = 0x00008000`) |

> **Exact File Size Math (`v1.1.2.tds`):** `280 + 8 + 6,968,944 + 1,699,520 = 8,668,752 B` (exact to the byte!).

### How `sledd` Upgrades Firmware (VERIFIED by ARM32 Disassembly of `usr/sbin/sledd`)
- `SledCommandThread::DownloadUpgradeFile` saves the incoming `.tds` into RAM at **`/dev/shm/sledware.tds`**.
- `SledUpgrade::verifySledUpgradeHeader` (`0x0000f6c8`) checks **only 4 fields**: `version == 1`, `header_size == 0x118` (`280`), `magic == 0x44534948` (`"DSIH"`), and `stat().st_size == header_size + fsSize + kernelSize` — **zero signature, zero CRC, zero hash, zero version rollback check!**
- `SledUpgrade::flashKernelFile` (`0x0000fdac`) runs `/bin/dd if=<kernel> of=/dev/mtdblock0 bs=128k count=16` (`2 MiB`).
- `SledUpgrade::flashFSFile` (`0x00010120`) runs `/bin/tar -xvzf <fs> -C /` directly over the live rootfs!
- *(Note the warning string inside `sledd`: `NOTE:!!!!!!!! DESTRUCTIVE error. Unable to flash the kernel file` — always capture a full serial console + MTD flash backup BEFORE flashing any custom `.tds`!)*

---

## 3. Built-In Root Access, SSH & DroboApps Hooks (Zero Reflash Needed!)

Inspecting `v1.1.2.tds`'s `/etc/init.sh`, `/etc/passwd`, and `/usr/bin/startDroboApps` reveals **three ultra-clean ways** to get a root shell on a stock DroboShare:

1. **Unauthenticated Serial Console Root Shell (`exec /bin/sh`):**
   - The final line of `/etc/init.sh` literally executes **`exec /bin/sh`** directly on the serial console with **no login prompt**!
   - As officially noted in Drobo's own `ReleaseNotes51.txt`:
     > *"SSH is now disabled on the sled with this build. If you need to enable it please do `dropbear` on the serial shell or to permanently enable it uncomment it in `/etc/init.sh` and reboot."*
2. **Stock `DroboApps` Root Execution Hook (`/usr/bin/startDroboApps`):**
   - When any USB volume is mounted at `/mnt/DroboShares/<volname>`, `sledd` automatically runs `/usr/bin/startDroboApps` which unpacks and executes any `.tgz` package inside `/mnt/DroboShares/<volname>/DroboApps/` as **`root`** — letting you launch `/usr/bin/dropbear` or dump `/dev/mtd*` without even opening the case or reflashing `.tds`!
3. **Custom `.tds` With `#dropbear` Uncommented (1-Byte Edit in `/etc/init.sh`!):**
   - Because `.tds` (`DSIH` v1) is just a 280-byte unsigned header + standard `.tar.gz` + `uImage`, uncommenting `#dropbear` in `etc/init.sh` (and setting a clean root password in `etc/passwd`) creates a 100% stock `v1.1.2` + permanent SSH `.tds`!
   - *(Stock `/etc/passwd` ships `root:$1$$J8Ji9LlFpF1EaoKKlkeGO/:0:0:root:/root:/bin/sh` — MD5-crypt with empty salt — and `user::500:500:...` with an empty password!)*

---

## 4. Arrival Checklist for Acbace25's Two £13 DroboShare Units

When the two physical DroboShares arrive:
- [ ] **Non-destructive inspection & teardown photos (`photos/`):** Identify exact Marvell Orion SoC part number (`MV88F5182`?), RAM, flash chip, USB host controller, power supply rating, and internal **3.3 V UART serial header** pinout!
- [ ] **Boot-time serial capture & full `/dev/mtd*` flash backup:** Capture U-Boot `printenv` + full `dmesg` + raw dumps of every MTD partition (U-Boot, kernel, rootfs, config).
- [ ] **Test live `DroboApps` SSH activation & `ufsd.ko` NTFS/HFS+ sharing** (curious bonus test: does DroboShare's USB 2.0 host + `ufsd.ko` share a modern USB Drobo 5D or standard USB drive over Gigabit Ethernet?!).
- [x] **Built zero-dependency [`tools/tds_pack.py`](../../tools/tds_pack.py)** (`info`, `unpack`, `pack`, `patch --enable-ssh` + `4/4` unit tests in [`tools/test_tds_pack.py`](../../tools/test_tds_pack.py)) and **disassembled `SledUpgrade::verifySledUpgradeHeader` (`0x0000f6c8`)** confirming 100% unsigned `DSIH` v1 validation!

---

## Folder Contents & Related Links
- [**DroboShare Static Reverse-Engineering Dossier (`reverse-engineering.md`)**](reverse-engineering.md) — Full ARM32 disassembly of `sledd` (`verifySledUpgradeHeader`, `flashKernelFile`, `flashFSFile`, `AuthenticateHost`), `damd`, boot sequence, security audit, and release-to-release SHA diffs!
- [**DroboShare Firmware Archive & `.tds` Inventory (`firmware/README.md`)**](firmware/README.md) — Exact specs, SHA-256s, [`rootfs-manifest.tsv`](firmware/rootfs-manifest.tsv), [`sledd-1.1.2-functions.txt`](firmware/sledd-1.1.2-functions.txt), and [`v1.1.2-unpacked/`](firmware/v1.1.2-unpacked/) configs/scripts.
- [**`tools/tds_pack.py`**](../../tools/tds_pack.py) — Zero-dependency `.tds` (`DSIH` v1) inspector, unpacker, repacker & `--enable-ssh` patcher.
- [**17-Model Hardware & Firmware Matrix**](../all-models-hardware-matrix.md) · [**Device Testing Tracker**](../testing-tracker.md)
