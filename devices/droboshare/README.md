# DroboShare ("Sled") — Hardware, Linux OS & `.tds` Firmware Reverse-Engineering Hub

Network-attached **USB-to-Gigabit-Ethernet "sled"** accessory for USB Drobo DAS units, owned by **Acbace25 (2 physical units acquired for £13 — Unit #1 physically torn down, photographed & silicon-identified!)**.

Everything documented here combines **full static reverse-engineering of official DroboShare firmware packages (`v1.0.1.tds` – `v1.1.2.tds`)** with **complete front-and-back physical teardowns of both units (`Assy 100-000200-001` / `P/N EPB0004450`, Unit #1 `S/N TDA091660649` & Unit #2 `S/N TDA085161630`)**!

> **Quick Links:**
> - 🧠 **[How the DroboShare Actually Works (`how-it-works.md`)](how-it-works.md)** 🆕 — Single-OS Linux `2.6.12.6-arm1` USB-to-GbE bridge (zero VxWorks, zero PMU battery!) + 2-item optional physical bench checklist!
> - 🚨 **Need to recover files from the attached USB Drobo?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md)!
> - [**Complete Step-by-Step Hardware Teardown, Screw Map, Both-Sides Silicon BOM & Universal 5D DAS Guide (`hardware-teardown.md`)**](hardware-teardown.md) *(24 step-by-step 50 MP teardown photos + 6 Unit #1 macro close-ups!)*
> - [**Ready-to-Flash Custom Firmwares (`custom-firmware/README.md`)**](custom-firmware/README.md) — [`DS-ODP-CF-SSH+HARDENED`](custom-firmware/DS-ODP-CF-SSH+HARDENED/README.md) & [`DS-ODP-CF-SSH+UNIVERSAL_DAS`](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md)!
> - [**Static Reverse-Engineering Dossier (`reverse-engineering.md`)**](reverse-engineering.md)

---

## 1. Verified Hardware & Software Profile (From `v1.1.2.tds` Kernel & Rootfs)

| Component | Verified Specification | Source Proof |
|---|---|---|
| **Internal Codename** | **"Sled"** (`SledFS`, `/usr/sbin/sledd`, `/etc/sled/sled.conf`, `v51SledUpgrade.tds`) | `v1.1.2.tds` rootfs & `ReleaseNotes51.txt` |
| **SoC / CPU Core** | **Marvell Orion-2 `88F5182-A2` (`C500`, `500 MHz` ARM926EJ-S, ARMv5TE)** | Physical PCB photo (`04_pcb_silicon_and_labels.jpg`) & `vmlinux` |
| **RAM (`U11` + `U12`)** | **2× Hynix `HY5DU121622DTP-D43` (`128 MiB` total = `2 × 64 MiB`, 32-bit DDR-400 SDRAM!)** | Full PCB removal ([`08b_pcb_underside_ram_phy_eeprom.jpg`](photos/teardown/08b_pcb_underside_ram_phy_eeprom.jpg)) revealed `U12` mirrored directly under `U11`! |
| **Gigabit PHY (`U17`) & EEPROM (`U16`)** | **Marvell Alaska `88E1118-NNC1`** RGMII GbE PHY (`U17`, underside) + **Catalyst `CSI 24C02WI`** `2 Kbit` I²C EEPROM (`U16`, underside) | Physical underside macro photo ([`08b_pcb_underside_ram_phy_eeprom.jpg`](photos/teardown/08b_pcb_underside_ram_phy_eeprom.jpg)) + `vmlinux` (`E1116PhyB`) |
| **Flash (`U14`)** | **Spansion `S29GL128P11TFI01` (`16 MiB` Parallel CFI NOR Flash)** + TI `ALVCH162260` (`U13`) | Physical PCB photo + `usr/sbin/sledd` (`/dev/mtdblock0`) |
| **PMU / Battery** | **NONE!** Zero TI MSP430 PMU & zero 18650 pack (only removable `BT1` **`CR2032`** 3 V RTC coin cell + **NXP `PCF8563T`** `U15` RTC + `Y1` `32.768 kHz`) → **100% immune to 5N/5D PMU brownout bricking!** | Physical PCB teardown ([`hardware-teardown.md`](hardware-teardown.md)) |
| **Debug Headers** | **`CON5` (populated 2×5 3.3 V UART0 male header!)** + **`CON6` (unpopulated 2×10 20-pin ARM JTAG)** + TI `LVC244A` (`U2`) | Physical PCB photo (`05_pcb_headers_bt1_flash.jpg`) |
| **Bootloader** | **Marvell U-Boot `1.1.1`** (Marvell `1.10.8` patch + DRI diag changes) / **U-Boot JPC `1.1.4`** (`JPC 1.12.1.00`) | `ReleaseNotes51.txt` |
| **Operating System** | **Embedded Linux `2.6.12.6-arm1`** (`gcc 3.4.4`, CodeSourcery ARM `2005q3`) with **`CONFIG_LBD=y` (64-bit LBA)** & **`CONFIG_EFI_PARTITION=y` (GPT)**! | `uImage` (`load/entry = 0x00008000`) |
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

## 4. Hardware Bench Status & Next Tests (Acbace25's Two £13 DroboShare Units)

- [x] **Complete step-by-step teardown & both-sides silicon BOM ([`hardware-teardown.md`](hardware-teardown.md), 24 step photos in [`photos/teardown/`](photos/teardown/) + 6 Unit #1 close-ups in [`photos/`](photos/)):** Confirmed **Marvell `88F5182-A2` (`500 MHz`)**, **2× Hynix `HY5DU121622DTP-D43` (`128 MiB` total DDR-400!)**, **Marvell `88E1118-NNC1` GbE PHY (`U17`)**, **`CSI 24C02WI` EEPROM (`U16`)**, **NXP `PCF8563T` RTC (`U15`) + `CR2032` (`BT1`)**, **Spansion `16 MiB` NOR (`S29GL128P11TFI01`)**, **`CON5` populated 2×5 UART0**, **`CON6` 2×10 JTAG**, and **ZERO MSP430 PMU / ZERO 18650 battery** (immune to brownout bricking!).
- [x] **Reverse-engineered BOTH Universal Drobo DAS gates (`usr/sbin/sledd` @ `0x0004E410` + `0x00092BD4`):** Patched the `19b9:4d10` PID check AND case-sensitive `"drobo"` → `"robo"` vendor check; proved kernel `CONFIG_LBD=y` + `CONFIG_EFI_PARTITION=y` + Paragon `ufsd.ko 6.14` are built in!
- [x] **Built zero-dependency [`tools/tds_pack.py`](../../tools/tds_pack.py) + 2 Ready-to-Flash Custom Firmwares ([`custom-firmware/README.md`](custom-firmware/README.md)):** [`DS-ODP-CF-SSH+HARDENED.tds`](custom-firmware/DS-ODP-CF-SSH+HARDENED/README.md) & [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) (100% stock `uImage`, hardened `etc/passwd` & `/etc/hosts`, reliable post-`mdev` Dropbear SSH, automated cross-model unit tests in [`tools/test_tds_pack.py`](../../tools/test_tds_pack.py)).
- [x] **WORLD-FIRST Live Hardware Proof — Drobo 5D (`19b9:3444`, `64 TiB` GPT NTFS) Bridged Over Gigabit Ethernet (`2026-12-28`):** Flashed [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) OTA onto Unit #1 (`192.168.0.15`), verified SSH (`root`/`opendrobo`), auto-detected `netesa#d0b163401701`, auto-skipped GPT MSR `sda1`, mounted `64 TiB` `/dev/sda2` via Paragon `ufsd.ko 6.14` at `/mnt/DroboShares/Drobo1`, and shared via SMB! See the [**11-Model DroboShare Universal DAS Compatibility Matrix**](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md#cross-model-droboshare-universal-das-compatibility-matrix-all-11-drobo-das-models).
- [ ] **Optional bench items (Unit #1, keep Unit #2 stock):** Multimeter-verify `CON5` UART0 pinout → capture U-Boot `printenv` + raw `/dev/mtd*` 16 MiB NOR dump; community bench confirmations for `Drobo S`, `Pro`, `Mini`, `Gen3`, `5C`, and `5D3`!

---

## Folder Contents & Related Links
- [**Complete Step-by-Step Hardware Teardown, Silicon BOM & Universal 5D DAS Guide (`hardware-teardown.md`)**](hardware-teardown.md) — 24 step-by-step teardown photos + 6 Unit #1 macro close-ups, both-sides silicon BOM (`128 MiB` RAM, `88E1118` PHY, `24C02` EEPROM, `PCF8563T`), brick-risk analysis, and Drobo 5D test steps.
- [**DroboShare Custom Firmwares (`custom-firmware/README.md`)**](custom-firmware/README.md) — Ready-to-flash `DS-ODP-CF-SSH+HARDENED.tds` & `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` with SHA-256s and SSH instructions.
- [**DroboShare Static Reverse-Engineering Dossier (`reverse-engineering.md`)**](reverse-engineering.md) — Full ARM32 disassembly of `sledd` (`verifySledUpgradeHeader`, `buildESAID`, `flashKernelFile`, `flashFSFile`, `AuthenticateHost`), `damd`, boot sequence, security audit, and release-to-release SHA diffs!
- [**DroboShare Firmware Archive & `.tds` Inventory (`firmware/README.md`)**](firmware/README.md) — Exact specs, SHA-256s, [`rootfs-manifest.tsv`](firmware/rootfs-manifest.tsv), [`sledd-1.1.2-functions.txt`](firmware/sledd-1.1.2-functions.txt), and [`v1.1.2-unpacked/`](firmware/v1.1.2-unpacked/) configs/scripts.
- [**`tools/tds_pack.py`**](../../tools/tds_pack.py) — Zero-dependency `.tds` (`DSIH` v1) inspector, unpacker, repacker & `--enable-ssh` / `--harden` / `--universal-das` patcher.
- [**17-Model Hardware & Firmware Matrix**](../all-models-hardware-matrix.md) · [**Device Testing Tracker**](../testing-tracker.md)
