# DroboShare ("Sled") — Physical PCB Teardown, Brick-Risk Analysis & Universal Drobo DAS Guide

> **Hardware Inspected:** Data Robotics DroboShare (`Assy 100-000200-001`, Label P/N `100-00020-001`, S/N `TDA091660649`, MAC `00:1A:62:00:46:86`) — one of two physical units acquired by **Acbace25** for OpenDroboProject reverse engineering.

---

## 1. Quick Answers (TL;DR)

1. **Does DroboShare have a "bricking" problem like the 5N / 5N2 / 5D?**
   - **NO MSP430 PMU brownout self-bricking!** Physical teardown proves there is **zero TI MSP430 PMU** and **zero internal 18650 battery pack** on the DroboShare board. It only has a removable **3V lithium coin cell (`BT1`)** for the wall-clock RTC — when `BT1` dies, the clock resets to `1970-01-01` until NTP syncs; it **cannot brick** the unit.
   - **The only real bricking risk is flash-time power loss during `/dev/mtdblock0` kernel flashing** (about 5 seconds during a `.tds` upgrade, because there is no A/B kernel slot). Even then, U-Boot remains intact in parallel NOR flash (`U14`), and **both a populated 2×5 UART0 header (`CON5`) and a 2×10 JTAG header (`CON6`)** are right on the PCB for serial/JTAG recovery!
2. **Can DroboShare work with ANY Drobo DAS (including a Drobo 5D)?**
   - **Stock `v1.1.2` artificially blocks newer USB Drobos with ONE single ARM32 branch instruction!**
   - In `usr/sbin/sledd` (`PNPManager::buildESAID` @ VA `0x00056410`, file offset `0x0004E410`), stock firmware checks `idVendor == "19b9"` and then rejects any `idProduct` other than `"0000"` or `"4d10"` (Gen1/Gen2 only) via **`bne 0x0005657c` (`0x1A000059`)**.
   - Patching that **single 4-byte instruction to `NOP` (`0xE1A00000`)** unlocks **all Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) while still ignoring non-Drobo USB devices.
   - Ready-to-flash custom firmware: [**`DS-ODP-CF-SSH+UNIVERSAL_DAS`**](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) (see live 5D test caveats in [Section 5](#5-universal-drobo-das-5d--5d3--5c--gen3--mini--s--pro-analysis--live-5d-test-guide) below!).

---

## 2. Physical Teardown Photo Gallery

All photos taken by **Acbace25** (EXIF-stripped) from Unit #1 (`S/N TDA091660649`, `MAC 00:1A:62:00:46:86`):

### Rear I/O & Full Chassis Layout
![DroboShare rear I/O ports: power/reset jack, Gigabit Ethernet, 2x USB 2.0 Host, 12V DC barrel](photos/01_rear_ports_and_chassis.jpg)
![DroboShare full metal chassis showing PCB footprint and front clear acrylic LED lightpipe](photos/03_full_chassis_and_lightpipe.jpg)

### Motherboard Overview & Silicon Close-Ups
![DroboShare PCB top overview with Data Robotics Assy 100-000200-001 silkscreen](photos/02_pcb_top_overview.jpg)
![DroboShare PCB silicon markings and barcode label](photos/04_pcb_silicon_and_labels.jpg)
![DroboShare PCB headers CON5 UART0, CON6 JTAG, BT1 3V coin cell, U14 NOR flash](photos/05_pcb_headers_bt1_flash.jpg)
![DroboShare Marvell 88F5182-A2 C500 SoC, Hynix 64 MiB DDR, and CON5 header close-up](photos/06_pcb_soc_ram_uart_closeup.jpg)

---

## 3. Verified Hardware Silicon & Component BOM

Every IC part number below was read directly off the high-resolution PCB photographs and cross-verified against `v1.1.2.tds`'s decompressed `vmlinux` (`Linux-2.6.12.6-arm1`):

| Ref / Area | Part Number / Marking | Verified Function & Spec | Notes |
|---|---|---|---|
| **PCB Silkscreen** | `data robotics, inc.` · `ASSY 100-000200-001` | Main DroboShare ("Sled") Logic Board | Barcode label: `P/N 100-00020-001`, `S/N TDA091660649`, `MAC 00:1A:62:00:46:86` (OUI `00:1A:62` = Data Robotics) |
| **Main SoC (Center BGA)** | **Marvell `88F5182-A2` `C500`** (`88F5-BEG1`) | **Orion-2 ARM926EJ-S @ `500 MHz`** (ARMv5TE) | Confirmed in `vmlinux` strings (`88F5182 A2`, `RD-88F5182-NAS-2/3`); integrated GbE MAC, USB 2.0 EHCI, XOR engine, DDR & Flash controllers |
| **`U11` (RAM)** | **Hynix `HY5DU121622DTP`** (`848A`, KOR) | **`64 MiB` (`512 Mbit`, 32M × 16) DDR-400 SDRAM** | Double the `32 MiB` compiled-in dev-board default cmdline (`mem=32M` in `vmlinux` is overridden by U-Boot!) |
| **`U14` (NOR Flash)** | **Spansion `S29GL128P11TFI01`** (`852FB245 A`) | **`16 MiB` (`128 Mbit`) Parallel CFI NOR Flash** | TSOP-56, `110 ns`; stores U-Boot, Linux `uImage` (`/dev/mtdblock0`), JFFS2 rootfs, and `/etc/sled` config |
| **`U13` (Bus Latch)** | **Texas Instruments `ALVCH162260`** (`86E4F3K G4`) | **12-bit to 24-bit Multiplexed D-Type Latch** | Address/data bus interface between `88F5182` Device Bus and `U14` parallel NOR flash |
| **`U2` (JTAG Buffer)** | **Texas Instruments `LVC244A`** (`84G2394`) | **Octal Buffer / Line Driver** | Positioned right next to `CON6` (20-pin JTAG header) |
| **`BT1` + `U15` + `Y1`** | **3V Lithium Coin Cell (`BT1`)** + 8-pin I²C RTC (`U15`) + `32.768 kHz` Crystal (`Y1`) | **Real-Time Clock (RTC) Subsystem** | Read/written by `/sbin/drclock` at boot; removable coin cell holder — dead battery only resets wall clock |
| **`OSC1`** | **`HXO-36B 25.000 MHz`** | **25 MHz System / Ethernet Reference Crystal Oscillator** | Drives `88F5182` PLL and Gigabit Ethernet PHY clock |
| **`CON5` (Populated)** | **2×5 (10-pin) Male Shroudless Header** | **Marvell Orion `UART0` Serial Console (3.3 V TTL)** | Populated right out of the factory! Stock `/etc/init.sh` ends with unauthenticated `exec /bin/sh` directly on this console! |
| **`CON6` (Unpopulated)** | **2×10 (20-pin) Through-Hole Footprint** | **Standard 20-pin ARM JTAG Header** | Located alongside `BT1` and `U2` (`LVC244A`); enables unbricking even if U-Boot in `U14` were erased |
| **`CON2`** | **2-Pin White JST Connector** | **Front Acrylic LED Lightpipe Cable** | Black/white twisted pair running along the chassis edge to the front status LED bar |
| **`SW1` (Unpopulated)** | **2-Pin Tactile Switch Footprint** | **Board-Level Reset/Test Switch** | Unpopulated on retail board; rear recessed reset/power button connects via the left-side white 2-pin wire (`MVSled_Switch`) |
| **Power Delivery** | 12 V DC Barrel Jack + Buck Inductors (`H102`, `2R2` ×3, `4R7` ×2) | **Direct 12 V → 5 V / 3.3 V / 1.8 V / 1.2 V Rails** | **Zero battery charger IC, zero 18650 cells, zero MSP430 PMU!** |
| **Rear I/O** | 1× Gigabit RJ-45, 2× USB 2.0 Type-A Host, 12 V DC, Recessed Button | **External Connectivity** | Both USB 2.0 ports support Drobo DAS units **and** Ralink `rt73`/`rt2870` USB Wi-Fi dongles |

---

## 4. Complete Brick-Risk Analysis (DroboShare vs. Drobo 5N / 5N2 / 5D)

| Risk Factor | Drobo 5N / 5N2 / 5D | **DroboShare ("Sled")** | Verdict |
|---|---|---|---|
| **MSP430 PMU Brownout Self-Bricking** | **CRITICAL** on stock firmware (dead 18650 pack browns out MSP430 `Info C` write → wipes `0xF32C`) | **IMPOSSIBLE** — there is **no MSP430 PMU** and **no 18650 battery pack** on this board! | **100% Immune** |
| **Dead RTC Coin Cell (`BT1`)** | N/A | Only resets RTC to `1970-01-01` until NTP syncs (`set_clock_from_ntp.sh`); zero flash corruption risk | **Harmless** |
| **Stock `.tds` Firmware Upgrade Kernel Flash** | A/B dual-slot on 5N2 / DOM-removable on 5D | **MODERATE** — `SledUpgrade::flashKernelFile` (`0x0000fdac`) runs `dd if=<kernel> of=/dev/mtdblock0 bs=128k count=16` with **no A/B fallback slot**! Power loss during those ~5 seconds (or a bad `uImage`) stops Linux boot. | **Only real brick risk** — mitigated by keeping stock `uImage` untouched & having `CON5` UART! |
| **U-Boot Recovery Safety Net** | Requires soldering/probing SWD/SBW if PMU dies | **BUILT-IN** — U-Boot is NOT touched by `.tds` upgrades, and **`CON5` (populated 2×5 UART0)** + **`CON6` (20-pin JTAG)** allow direct U-Boot `tftpboot`/`loadb` kernel recovery! | **Very Recoverable** |
| **Stock Security Exposure** | Stock analytics phone-home, no SSH | **HIGH on stock if SSH enabled raw** — empty-password `user::500:500:`, shared factory Dropbear RSA key, open guest `force user = root` Samba, unauthenticated UART `exec /bin/sh` | **Fixed by `--harden` in our custom `.tds`** |

### Safe Bench Protocol (Especially Since You Have 2 Units!)
1. **Keep Unit #2 100% untouched stock** as your golden reference unit.
2. **Probe `CON5` with a multimeter first (power off, then power on)** before plugging in a 3.3 V USB-TTL UART adapter:
   - Identify **GND** (continuity to RJ-45 metal shield / mounting screw holes `H1`–`H5`), **3.3 V** (`~3.3 V` steady — **NEVER connect VCC from your USB-TTL!**), **TX** (idles at `~3.3 V`, dips/toggles on boot), and **RX** (`~0 V` or weak pull-up, does not drive).
   - Connect **GND, TX, RX only** at `115200 8N1` (standard Marvell Orion U-Boot & Linux `ttyS0` baud rate) to capture U-Boot `printenv` + full `dmesg` + `/proc/mtd`!
3. **Dump `/dev/mtd0`..`/dev/mtdN` before flashing** (either over `CON5` serial shell or right after flashing via SSH), saving a complete 16 MiB raw NOR backup (`dd if=/dev/mtdblockX ...`) onto a USB stick or over network!
4. **Never cut power** during the ~30-second `.tds` upgrade reboot (all OpenDrobo custom `.tds` images preserve the **100% bit-for-bit identical stock `uImage` kernel**, modifying only the rootfs `.tar.gz`).

---

## 5. Universal Drobo DAS (`5D` / `5D3` / `5C` / `Gen3` / `Mini` / `S` / `Pro`) Analysis & Live 5D Test Guide

### Why Stock DroboShare `v1.1.2` Rejects a Drobo 5D (Exact ARM32 Disassembly Proof)

We traced the complete USB hotplug → SCSI device discovery → partition mount pipeline inside `usr/sbin/sledd` (`1,372,499 B`, unstripped ARM32 ELF) and `vmlinux` (`Linux-2.6.12.6-arm1`):

1. **Step 1 — SCSI Vendor Check (`PNPManager::isESA` @ VA `0x000557d8`): ALREADY PASSES FOR ALL DROBOS!**
   - `isESA()` opens `/sys/block/sdX/device/vendor` and checks only for `"TRUSTED"`, `"trusted"`, `"DROBO"`, or `"drobo"`.
   - Every Drobo DAS (`Gen1`, `Gen2`, `S`, `Pro`, `5D`, `Mini`, `Gen3`, `5C`, `5D3`, `8D`) reports `"DROBO"` / `"TRUSTED"` and **passes**.
2. **Step 2 — USB VID/PID Gate (`PNPManager::buildESAID` @ VA `0x000563cc..0x00056414`, file offset `0x0004E3CC..0x0004E414`): THE ONLY HARDCODED LOCK!**
   ```asm
   ; Read /sys/bus/usb/devices/.../idVendor and idProduct
   0x000563c0: bl   strcmp          ; idVendor == "19b9" (Data Robotics USB VID 0x19B9)
   0x000563cc: bne  0x0005657c      ; reject non-Data-Robotics USB devices (KEPT INTACT!)

   0x000563e4: bl   strcmp          ; idProduct == "0000" (Drobo Gen1)
   0x000563f0: beq  0x00056414      ; accept Gen1

   0x00056404: bl   strcmp          ; idProduct == "4d10" (Drobo Gen2)   [foff 0x4E404]
   0x00056408: mov  r3, r0          ;                                     [foff 0x4E408]
   0x0005640c: cmp  r3, #0          ;                                     [foff 0x4E40C]
   0x00056410: bne  0x0005657c      ; <-- REJECTS 5D/5D3/5C/Gen3/Mini/S!  [foff 0x4E410]
   ```
   - **Patch (`--universal-das` in [`tools/tds_pack.py`](../../tools/tds_pack.py)):** Overwrites **`0x0004E410`** from `1A000059` (`bne 0x0005657c`) → **`E1A00000` (`mov r0, r0` / `NOP`)**!
   - Result: **Every Data Robotics `19b9:*` USB Drobo DAS is now accepted** while random USB flash drives/printers (`idVendor != "19b9"`) are still safely ignored!
3. **Step 3 — `ESA_FEATURE_SUPPORTS_DROBOSHARE` (`0x200`) Audit: NOT BLOCKING!**
   - We audited **every** caller of `getFeatureTable` and every bitmask test for `0x200` / `lsr #9` in `sledd`: `sledd` **never** rejects a Drobo for missing bit 9 (`0x200`). It only inspects bit 10 (`0x400` = `SUPPORTS_NEW_LUNINFO2`) to choose `getLUNInfo2` vs `getLUNInfo`.
4. **Step 4 — Kernel 64-Bit LBA & GPT Partition Support (`vmlinux`): ALREADY COMPILED IN!**
   - `vmlinux` (`Linux-2.6.12.6-arm1`) ALREADY has **`CONFIG_LBD=y`** (64-bit `sector_t` for >2 TiB LUNs) AND **`CONFIG_EFI_PARTITION=y`** (`EFI PART` GPT support)!
   - `LinuxSupportThread::findPartitionPath` automatically scans all partitions on `/dev/sdX` and picks the **largest partition** (`partition Size: %llu`), which automatically skips the 16 MiB Windows MSR partition (`/dev/sda1`) on a Drobo 5D and targets the NTFS data partition (`/dev/sda2`)!

### Honest Live-Test Caveat for Drobo 5D (`64 TiB` Thin-Provisioned NTFS vs. 2008 `ufsd.ko`)
- Drobo 5D exposes a **`64 TiB` thin-provisioned GPT NTFS LUN** (`16 KiB` clusters), whereas DroboShare's 2008 Paragon `ufsd.ko` driver was officially rated up to `8 TB` / `16 TB` NTFS.
- **What we want to observe live when you plug your Drobo 5D into the patched DroboShare over USB 2.0:**
  1. Does `sledd` recognize the 5D in `/var/log/sledd.log` and mount `/dev/sda2` via `ufsd.ko` over SMB?
  2. If `ufsd.ko` rejects a `64 TiB` NTFS volume (check `dmesg`), what exact error does `ufsd` log? (And does a Drobo 5D formatted with **HFS+** or **ext3** via in-kernel Linux drivers mount & share immediately over Gigabit Ethernet?!)

### Step-by-Step Drobo 5D Live Test Commands (Over SSH!)
After flashing [**`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`**](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) to Unit #1:

```bash
# 1. SSH into DroboShare (Dropbear 0.48 needs legacy KEX/host-key flags on modern OpenSSH)
#    Default password: opendrobo
ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa root@<DROBOSHARE_IP>

# 2. Verify custom firmware & MTD layout FIRST
cat /etc/opendrobo-release
cat /proc/mtd
cat /proc/cpuinfo
free

# 3. Plug Drobo 5D into either rear USB 2.0 port and watch live detection + mount!
dmesg | tail -n 60
cat /proc/partitions
mount
tail -n 80 /var/log/sledd.log
```

---

## Related Documentation
- [**DroboShare Device Hub (`README.md`)**](README.md)
- [**DroboShare Custom Firmware Hub (`custom-firmware/README.md`)**](custom-firmware/README.md)
- [**DroboShare Static Reverse-Engineering Dossier (`reverse-engineering.md`)**](reverse-engineering.md)
- [**`tools/tds_pack.py`**](../../tools/tds_pack.py) — Zero-dependency `.tds` unpacker, repacker & patcher
