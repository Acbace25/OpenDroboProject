# Reconstructed U-Boot Board Specifications & Drobo S Xilinx Virtex-5 (`XC5VLX20T`) FPGA Bitstream Analysis

> **Forensic Source:** Direct binary analysis of unpacked Drobo `kwbimage v1` U-Boot binaries (`UBSW.bin`, `UBBB.bin`, `UBWH.bin`) across `5N 3.1.1–3.5.6`, `5D 3.2.2–4.1.3`, and `Mini 3.0.10–3.5.1`, paired with full SelectMAP Type-1/Type-2 configuration packet decoding of the **`781,400 B` `FPGA` segment** and `VXIM` driver strings inside **`Drobo S` FW `2.1.5`** (`release.Drobo3_rev3.tdf`).
>
> **Why This Matters:** Although U-Boot is GPLv2-licensed, Data Robotics / Drobo Inc. never published U-Boot board source code (`billofmaterials_*.txt` shipped only file manifests). Reconstructing the exact `kwbimage` headers, load/entry addresses, default environment strings, custom `td_*` commands, and FPGA hardware architecture directly from shipped binaries provides a complete open-source hardware reference for preservation and board recovery.

---

## 1. Reconstructed Armada XP U-Boot Board Specifications (`UBSW` / `UBBB` / `UBWH`)

All modern Armada XP (`MV78460` / `MV78260`, `DB-78460-BP` reference design, ARM `arch_number = 3036 / 0x0BDC`) Drobo models boot from **SPI NOR Flash** using a Marvell **`kwbimage v1`** header (`blockid = 0x5A`) executing at **`0x00600000`**:

| Segment Tag | Drobo Model & Internal Codename | Source Firmware(s) | Exact Binary Size | U-Boot Banner & Marvell SDK | `kwbimage v1` Header (`blockid`, `src_sz`, `dest`, `exec`) |
|---|---|---|---|---|---|
| **`UBSW`** | **Drobo 5N** (`shockwave-1.0` / `shockwave-uboot-2.18`) | `5N 3.1.1` – `3.5.6` & live DOM (`devices/drobo-5n/dom/live-files/UBSW.bin`) | `801,356 B` | `U-Boot 2009.08-svn59393 (Dec 20 2012 - 16:49:53) Marvell version: 2.3.4` | `0x5A` (SPI), `hdr_ver=1`, `src_sz=0xB3E6C`, `dest=0x0000FBE0`, `exec=0x00600000` |
| **`UBBB`** | **Drobo 5D** (`bumblebee-uboot-2.48`) | `5D 3.2.2` (`svn61426`, Mar 07 2013) & `5D 4.1.3` (`svn97881`, Feb 08 2018; `devices/drobo-5d/firmware/4.1.3/unpacked/UBBB.bin`) | `799,788 B` | `U-Boot 2009.08-svn97881 (Feb 08 2018 - 08:24:27) Marvell version: 2.3.4` | `0x5A` (SPI), `hdr_ver=1`, `src_sz=0xB384C`, `dest=0x0000FBE0`, `exec=0x00600000` |
| **`UBWH`** | **Drobo Mini** (`wheems-uboot-2.48`) | `Mini 3.0.10` – `3.5.1` (`svn61426`) & `5D 4.1.3` (`svn97881`; `devices/drobo-5d/firmware/4.1.3/unpacked/UBWH.bin`) | `800,076 B` | `U-Boot 2009.08-svn97881 (Feb 08 2018 - 08:30:32) Marvell version: 2.3.4` | `0x5A` (SPI), `hdr_ver=1`, `src_sz=0xB384C`, `dest=0x0000FD00`, `exec=0x00600000` |

> [!NOTE]
> **Why `5D 4.1.3` Ships BOTH `UBBB` and `UBWH`:** Drobo 5D (`BumbleBee`) and Drobo Mini (`Wheems`) share the same unified DAS `.tdf` codebase (`release.Drobo5D.*`), so the firmware updater bundles both SPI U-Boot images and selects `UBBB` vs `UBWH` at flash time based on board hardware ID. Notice that `UBBB` and `UBWH` carry identical code payloads (`src_sz = 0xB384C`) differing only in their Marvell DDR3 training header (`dest = 0x0000FBE0` vs `0x0000FD00`, `+288 B` extra DRAM initialization registers for the Mini's compact DDR3 layout!).

### 1.1 Custom Data Robotics (`td_*`) U-Boot Commands

All three Armada XP U-Boot builds (`UBSW`, `UBBB`, `UBWH`) compile in the exact same **6 proprietary `td_*` commands** plus hardware helper commands:

| Command | Exact Function & Observed Behavior |
|---|---|
| **`td_usb_start`** | Initializes the internal EHCI host controller attached to the Apacer eUSB DOM (`/bd0`) |
| **`td_eusb_boot`** | Loads and boots VxWorks (`VXI2` / `VXIM`) from the FAT16 eUSB DOM |
| **`td_eusb_boot_lx`** | Loads the Linux kernel (`LXKI` / `LxImage`) into the AMP Group 1 RAM slice (5N/5N2/B810n) |
| **`td_rootfs_select`** | Selects active A/B JFFS2 rootfs partition (`mtdblock2` vs `mtdblock3`) based on boot flags |
| **`td_bootargs_confab`** | Dynamically synthesizes `bootargs` / `bootargs_g0` from board serial (`droboSER`, e.g., `SER-DRB120101700000`), MAC addresses (`ethaddr`/`eth1addr`), and AMP CPU/RAM split (`amp_resources_g%d:cpus=$amp_cpu_count_g%d:mem=$amp_mem_size_g%d`) |
| **`td_debug`** | Unlocks the `"Drobo uboot Debug Command Facility"` using the hardcoded password **`qwer`** |
| **`pmu <cmd>` / `pv <char> [val]`** | Sends raw ASCII commands (`V`, `S`, `F`, etc.) directly to the TI MSP430 PMU over UART2 (`0xD0012200`) |
| **`gpio s\|c\|r <0-66>` / `temp` / `i2c` / `sf`** | SoC GPIO control, Armada XP die temperature, I²C bus probing (`PCA9555 @ 0x20/0x21`), and SPI NOR flash reads |

### 1.2 Reconstructed Default Environment & Boot Flows

Extracted verbatim from `UBSW.bin` (`5N`) and `UBBB.bin` (`5D`):

- **Primary Boot Command:**
  - Dual-OS NAS (`5N` / `5N2` / `B810n`): `bootcmd=amp_boot` (automatically overwritten on every boot whenever `amp_enable=yes`; set `amp_enable=no` to persist custom Linux boot commands!)
  - Monolithic DAS (`5D` / `Mini`): `bootcmd=run eUSB_boot`
- **Default VxWorks Bootline (`bootargs`):**
  ```text
  neta(1,0) f=0x6000 o=SER-DRB120101700000 s=#/romfs/runesa.vxe
  ```
- **Headless Environment Update (`vxEnvUpdateFile=ENVY.bin`):**
  Before autoboot, U-Boot runs `usb start; fatload usb 0 2000000 ENVY.bin` (parser at `0x622E94` in `UBSW.bin`), reading plain-text `set NAME VALUE` lines and auto-saving changed variables to SPI flash.
- **ARM Memory & Boot Constraints (Verified on Real 5N Hardware):**
  - 16-byte UART0 RX FIFO with no flow control → paste commands at ~10–20 ms/char (or use `ENVY.bin`).
  - ATAGs only (no FDT `bootm`), `fatload` (read-only) & `ext2load` (no `ext4load`), and an **8 MiB gzip decompression ceiling** (`inflate() returned -5`).
  - **Known Brick / Crash Traps:** Never run **`flinfo`** (data abort at `0xDD000000` probing nonexistent NOR bank 2 → instant power-off), never run **`tdsetup`** (wipes factory board identity), and avoid **`bubt`** unless intentionally reflashing SPI U-Boot.

### 1.3 Cross-Family Bootloader Summary (Non-Armada XP Models)

| Model Family | SoC / Arch | Boot Media & Flash Layout | Key Verified Boot Facts |
|---|---|---|---|
| **DroboShare** (`1.1.2`) | Marvell Orion (`MV88F5182`, ARM926EJ-S) | `16 MiB` Parallel NOR Flash | U-Boot boots `Linux-2.6.12.6-arm1` (`uImage` inside `.tds` `DSIH` container) + `ext2` rootfs; UART0 header `CON5` (`115200 8N1`). See [`devices/droboshare/`](../../devices/droboshare/README.md). |
| **Drobo FS / B800fs / B800i / Pro** | Marvell Kirkwood (`MV78100`/`MV88F6281`, ARMv5TE) | Parallel NOR / NAND (`TDIH v1` `LXKI` + `LXFS` + `VXIM`) | Dual-OS AMP predecessor; `tdflashimg` warning on FS (observed overwriting both A/B banks). |
| **Drobo B1200i** (`1.3.7`) | Cavium Octeon (`CN5xxx`, **MIPS64 Big-Endian**) | NOR + CompactFlash/DOM (`LXKI` `6.17 MB` + `LXFS` `22.02 MB` BE JFFS2) | Octeon U-Boot loads MIPS64 BE Linux kernel + `OcteonRaid` / iSCSI stack (`TDIH v2`). |

---

## 2. Drobo S (`2.1.5`) Xilinx Virtex-5 LXT (`XC5VLX20T`) FPGA Bitstream Analysis

Unlike every other Drobo model, **Drobo S** (`release.Drobo3_rev3.tdf`, FW `2.1.5`) ships an explicit **`FPGA` segment (`781,400` bytes = `6,251,200` bits)** alongside its `VXIM` (`3,488,183 B`) VxWorks image.

### 2.1 Exact Xilinx SelectMAP Bitstream Packet Decode

Parsing the raw `FPGA` segment byte-for-byte reveals a **complete, unencrypted Xilinx Virtex-5 LXT SelectMAP configuration bitstream** with zero custom wrapper:

| Byte Offset | Raw Hex / Decoded Value | Xilinx UG191 Meaning |
|---|---|---|
| `0x00..0x1F` | `FF FF ... FF` (32 bytes) | Dummy configuration padding |
| `0x20..0x27` | `00 00 00 BB 11 22 00 44` | **Virtex-5 Bus-Width Auto-Detect Sync Pattern** |
| `0x28..0x2F` | `FF FF FF FF FF FF FF FF` | Dummy pad |
| **`0x30..0x33`** | **`AA 99 55 66`** | **Xilinx Configuration Sync Word (`+48`)** |
| Packet 1–5 | `WBSTAR=0x0`, `CMD=NULL`, `CMD=RCRC`, `TIMER=0x0`, `REG19=0x0` | Warm-boot / CRC reset / watchdog init |
| Packet 6–7 | `COR0=0x01003FE5`, `COR1=0x00000000` | Startup clock & configuration option registers |
| **Packet 8 (`IDCODE`)** | **`T1 WRITE REG 12 (IDCODE) = 0x02A56093`** | **Exact Silicon ID: Xilinx Virtex-5 LXT `XC5VLX20T`!** *(UG191 IDCODE `x2A56093`, exact array size `6,251,200` bits = `781,400` bytes!)* |
| Packet 9–14 | `CMD=SWITCH`, `MASK/CTL0=0x00400000`, `FAR=0x0`, `CMD=WCFG` | Prepare Frame Address Register (`FAR`) for write |
| **Packet 15–16 (`FDRI`)** | **`T2 WRITE FDRI: 195,078 words (780,312 bytes)`** | Complete FPGA fabric & RocketIO GTP configuration frames |
| Packet 17 | `T1 WRITE CRC = 0x66AEAEDC` | Primary bitstream configuration CRC |
| Packet 18–21 | `GRESTORE`, `DGHIGH`, `GRESTORE`, `START` | Global register restore & startup sequence |
| Packet 22–26 | `FAR=0x00EF8000`, `MASK/CTL0=0x00400000`, `CRC=0x0C90449E`, `CMD=DESYNC` | Final CRC verification & bus desynchronization |

### 2.2 Why Drobo S Uses a Virtex-5 LXT (`XC5VLX20T`) — Hardware Role & Driver Map

Why put a relatively expensive **Virtex-5 LXT** (rather than a cheap Spartan-3) inside a 5-bay consumer DAS? Because the `LXT` suffix adds **on-die RocketIO GTP 3.125 Gbps multi-gigabit transceivers + integrated PCIe endpoint logic**, allowing Data Robotics to build a **custom PCIe-to-eSATA Target (Device-Mode) FIS & Port-Multiplier bridge** directly in programmable logic!

Cross-referencing all `46` FPGA driver symbols and diagnostic strings extracted from Drobo S `VXIM` maps the entire VxWorks ↔ FPGA hardware interface:

| Subsystem | Verified `VXIM` Symbols / Strings | Hardware Behavior |
|---|---|---|
| **PCIe Discovery & DMA Mapping** | `sysFpgaFindDevices`, `sysFpgaHwInit`, `sysFpgaMapDevice`, `fpgaCpuPciBa`, `fpgaPci2DramBa`, `fpgaNumOfDevice`, `fpgaDeviceInfo` | Enumerates the `XC5VLX20T` PCIe endpoint (`Found an eSata FPGA device (%d, %d, %d)`), maps BAR MMIO (`FPGA ioBase = 0x%08lx, IRQ = %d`), and sets up PCIe-to-DRAM inbound DMA windows (`fpgaPci2DramBa`) |
| **Control / Status Registers** | `FPGA_CTRL_REG`, `FPGA_STATUS_REG`, `dumpFpga`, `eSataFpgaStatusGet`, `eSataFpgaVersion` | Checks bitstream revision (`WARNING: the eSata FPGA version [%x] should be %x for this driver`); supports BIST self-test (`Its a BIST FPGA`, `eSataFpgaBistsStartStop`) |
| **SATA FIS & Port Multiplier Engine** | `eSataFpgaRequest`, `eSataFpgaGetEvent`, `eSataFpgaHandlePmRequest`, `eSataFpgaQueueFlush`, `fpgaDumpQueuedCommand`, `eSataFpgaNumberOfQueuedRequests` | Hardware command queue (`index`, `pointer`, `cmdTag`); processes host SATA FIS frames per port and handles/NACKs Port Multiplier register reads/writes (`Read/Write PM port %d, reg 0x%04x`) |
| **Link / Power / Interrupt Storm Guard** | `fpgaVxInterruptHdler`, `eSataFpgaInterruptControl`, `eSataFpgaLinkSpeedGet`, `eSataFpgaLinkStatusGet`, `eSataFpgaPowerModeGet/Set`, `eSataFpgaReset`, `eSataFpgaRestart` | Auto-resets the FPGA if the eSATA link stays down for 1 second (`FPGA has reported the link has been DOWN for 1 second, so reset the FPGA`) and masks interrupts if an interrupt storm occurs |

> [!TIP]
> **Connection to Package 1 (`ATASCSISession`):**
> Because the Drobo S's eSATA port presents itself to the host PC as a raw SATA disk via this `XC5VLX20T` FIS bridge, host OS AHCI/eSATA drivers cannot pass vendor-unique SCSI `0x5A`/`0xEA` CDBs over eSATA — which is **precisely why** Data Robotics wrote `ATASCSISession` (`ataReadCommandMethod` / `ataWriteCommandMethod` in `TrustedDataSCSIDriver.kext`, documented in [`ata-smart-tunnel-and-mode-page-re.md`](ata-smart-tunnel-and-mode-page-re.md)) to tunnel ESA management packets through raw 512-byte `READ(10)`/`WRITE(10)` LBA mailbox transfers!
