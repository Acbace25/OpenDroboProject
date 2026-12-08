# DroboShare Firmware Archive & `.tds` Binary Inventory (`devices/droboshare/firmware/`)

Verified catalog of all official **DroboShare ("Sled")** firmware packages inspected from our read-only source archive (`DroboShare.zip`).

---

## 1. Official DroboShare `.tds` Releases (`DSIH` v1)

| File | Size | SHA-256 Prefix | `DSIH` Build | Rootfs `.tar.gz` Size | Kernel `uImage` Size | Kernel Version (`load = ep = 0x00008000`) | Notes |
|---|---:|---|---|---|---|---|---|
| `v1.0.1.tds` | `8,034,098 B` | `126fccb37915e5e1` | `0x00022328` | `6,337,126 B` | `1,696,684 B` | `Linux-2.6.12.6-arm1` | Early production release |
| `v1.1.0.tds` | `8,660,049 B` | `eb0833330c880a07` | `0x00022328` | `6,960,261 B` | `1,699,500 B` | `Linux-2.6.12.6-arm1` | Major rootfs expansion (+623 KB) |
| `v1.1.1.tds` | `8,660,266 B` | `0e4adbdc09828048` | `0x00022328` | `6,960,462 B` | `1,699,516 B` | `Linux-2.6.12.6-arm1` | Incremental bugfix release |
| **`v1.1.2.tds`** | **`8,668,752 B`** | **`8911e6449e7b07df`** | `0x00022328` | `6,968,944 B` | `1,699,520 B` | `Linux-2.6.12.6-arm1` | **Final stable DroboShare release (`51.14990`, Oct 30 2008)** — adds Drobo Naming & Clear Disk button; SSH (`dropbear`) shipped but commented out in `/etc/init.sh`. |
| `v51SledUpgrade.tds` | `8,668,752 B` | `8911e6449e7b07df` | `0x00022328` | `6,968,944 B` | `1,699,520 B` | `Linux-2.6.12.6-arm1` | **100% byte-identical** to `v1.1.2.tds` (same SHA-256!) |

### Bundled Companion Archive
- **`v1.253.25784.tdz` (`6,389,211 B`, SHA-256 `44da7b2d3a751037`):** Standard ZIP container (`PK\x03\x04`) holding **`v1.253.25784_rev1.tdf`** (`3,120,888 B`) and **`v1.253.25784_rev2.tdf`** (`3,287,210 B`) — the paired Drobo Gen1/Gen2 USB firmware update shipped alongside DroboShare.

---

## 2. Notable Binaries & Kernel Modules Inside `v1.1.2.tds` (`341` Files, `18.48 MB` Unpacked)

- **Kernel Modules (`/lib/modules/`):**
  - `ufsd.ko` — Paragon Universal File System Driver (native R/W **NTFS** up to 8 TB + **HFS+**!)
  - `rt73.ko` & `rt2870sta.ko` — Ralink USB Wi-Fi drivers (`etc/usb_add.sh` auto-loads for USB PID `1723` and `2870`)
- **Drobo & Storage Binaries:**
  - `/usr/sbin/sledd` (`1,373,398 B`) — Main DroboShare management, USB attachment, formatting & `.tds` upgrade daemon
  - `/usr/sbin/damd` (`146,155 B`) — DroboApps Manager Daemon
  - `/bin/MVSled_Switch` — Hardware reset-switch detector
  - `/sbin/drclock` — Hardware RTC helper
  - `/sbin/mkntfs`, `/sbin/chkntfs`, `/sbin/newfs_hfs`, `/sbin/mke2fs`, `/sbin/e2fsck`, `/sbin/tune2fs`, `/sbin/dosfsck`, `/sbin/fdisk`, `/sbin/pdisk`
- **Admin & Debug Tools Already Shipped:**
  - `/usr/bin/dropbear` (SSH daemon + `/etc/dropbear/dropbear_rsa_host_key`), `/usr/sbin/telnetd`, `/usr/sbin/strace`, `/usr/bin/tftp`, `/usr/bin/wget`, `/usr/bin/hexdump`, `/usr/bin/strings`, `/usr/htdocs/` (legacy Marvell/Rabeeh CGI web UI!).

---

## Related Links
- [**DroboShare Device Hub (`../README.md`)**](../README.md) · [**17-Model Hardware Matrix**](../../all-models-hardware-matrix.md)
