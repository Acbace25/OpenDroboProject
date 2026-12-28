# OpenDrobo Tier 4 — Live-Booting QEMU `9.2.0` Multi-SoC Drobo Driver Suite (`-M drobo-armada-xp` / `drobo-armada-xp-amp` / `drobo-armada-385` / `drobo-mv78200` / `drobo-kirkwood`)

Real, modular QEMU `9.2.0` `SysBusDevice` C drivers for Marvell Drobo SoCs (`MV78460` Armada XP, `88F6820` Armada 370/385, `MV78200` Discovery Innovation, and `88F6281`/`88F5182` Kirkwood/Orion), reverse-engineered directly from the unstripped `27,921`-symbol Drobo 5N `4.2.1` VxWorks 6.8 kernel (`VXI2`), stock `LXKI.zImage` (`Linux 3.2.96-3`), stock `UBSW.bin` (`U-Boot 2009.08`), our live **Drobo B800fs `64 MiB` Spansion NOR dump** (`MV78200`, `VxWorks 6.3 WIND 2.9` + `Linux 2.6.22.18`), and our 18-firmware cross-model sweep.

> **✅ WORLD-FIRST LIVE REAL-FIRMWARE PROOF (Verified on Compiled Upstream QEMU `9.2.0` — `run_tier4_qemu.py verify-all` `4/4 PASS`!):**
> 1. **Unmodified Stock Drobo 5N `LXKI.zImage` (`Linux 3.2.96-3`) + Unmodified Stock `LXFS.jffs2`:** Boots cleanly with **zero panics and zero oopses**, probes our virtual `64 MiB` `cfi_flash_0` NOR (`0xD8000000`), initializes `SHARED_MEM` (`0x7BFFC000`) & `dri_dnas_scsi_init`, mounts `LXFS.jffs2`, and drops straight into a **live interactive `/ #` root shell** running real Drobo 5N BusyBox / `/build.properties` (`nasd_version=114093.10`, `samba_version=4.4.16`) — AND cleanly `insmod`s our cross-compiled [`fuse.ko`, `ntfs.ko`, and `hfsplus.ko`](../../devices/drobo-5n/kernel-modules/README.md)!
> 2. **Unmodified Stock Drobo 5N `UBSW.bin` (`U-Boot 2009.08` `shockwave-uboot-2.18`) + Live Dual-Architecture `UART2` Co-Simulation:** Probes `512 MB` DDR3, `64 MB` CFI NOR, Macronix `MX25L12805D` (`16 MiB` SPI NOR), and `USB 0/1/2 EHCI 1.00`, AND talks live over virtual `UART2` (`0xD0012200`) to our Tier 1 TI `MSP430F2252` Immortal PMU simulator (`pmuCmd: "V" --> "1.0.0x307C"`, `pmuCmd: "Y" --> "0x0180,0:00.00,0,0,0"`, **`0` `FCTL3` flash unlocks**)!
> 3. **WORLD-FIRST Simultaneous Dual-OS AMP Boot (`-M drobo-armada-xp-amp -m 2048M -smp 2`, `run_tier4_qemu.py amp`):** Boots unmodified Drobo 5N **`VXI2.bin` (`VxWorks 6.8` on Core 0 / `UART0`)** AND **`LXKI.zImage` (`Linux 3.2.96-3` on Core 1 / `UART1`)** **simultaneously inside ONE single QEMU instance**!
> 4. **Unmodified Stock & Custom Firmware Across 11 Real Drobo Models (`run_tier4_qemu.py`):**
>    - **Drobo 5N (`4.2.1` + `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`, `Shockwave 1.0`):** ALL 4 stages live (`Linux 3.2.96-3` `/ #` root shell proving `/etc/opendrobo-release` & Zero Phone-Home `/etc/hosts`, `U-Boot 2009.08` + live MSP430 `1.0.0x307C`, `VxWorks 6.8` `WIND 2.13` + `kCmdInit`, and **Simultaneous Dual-OS AMP**!).
>    - **Drobo 5N2 (`4.2.2` + `5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`, `Baymax 1.0`):** Both `Linux 3.2.96-3` `/ #` root shell (custom `ODP-CF` verified!) and `VxWorks 6.8` `WIND 2.13` + `kCmdInit`.
>    - **Drobo 5C / Gen3 (`3.5.4`, `Bender/Bev 1.0`):** Full **Wind River VxWorks `6.8` (`KERNEL: WIND version 2.13`) ASCII Banner** + `5-Slot I2C`!
>    - **Drobo B800fs / ProFS (`FW 2.1.8`, `DB-MV78200-A-BP` on `-M drobo-mv78200`):** Full **Wind River VxWorks `6.3` (`KERNEL: WIND version 2.9`) ASCII Banner** (`Boot Flash baseAddr: 0xf8000000, busWidth: 0x2`, `driClearBootCountEarly` NOR erase via HW semaphore #0, `PCI auto config. done`, `tffs init!`, `Adding 7108 symbols`) **AND** full unmodified **`Linux 2.6.22.18`** (`Machine: Feroceon-MV78XX0`, `IRQ initialize for core 1`, `JFFS2 2.2`, `serial8250.0: ttyS0 at MMIO 0xf1012100 (irq = 13)`, Marvell Ethernet + Bonding, `SHARED_MEM`, `NFTL driver`)!
>    - **Drobo 5D (`4.2.3`, `BumbleBee 1.0`), Drobo 5D3 (`4.2.1`, `Marvin 1.0`, `2GB DRAM`), Drobo 8D (`4.2.3`, `Gerty 1.0`, `2GB DRAM`), Drobo Mini (`3.0.10`, `Wheems`), Drobo B810n (`3.5.6`, `Kryten 1.0`, `Linux 3.2.58-2` + `VXIM`), Drobo B810i (`1.3.1`, `Heatwave 1.0`), and DroboShare (`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`, `Linux 2.6.12.6-arm1` on `-M drobo-kirkwood`):** All live-booted directly inside our compiled upstream QEMU `9.2.0` binary!

---

## Included QEMU `9.2.0` C Drivers (`hw/arm/`) — 11 C Drivers + 2 Upstream Patches + Turnkey Launcher

| File | Emulated Hardware | Verified Symbols & MMIO Bases |
|---|---|---|
| [`drobo_armada_xp.h`](./hw/arm/drobo_armada_xp.h) | Shared SoC map, board IDs (`0x0BDC` = `DB-78460-BP`, `0x210` = `DB-MV78200-A-BP`) & 4-CPU MPIC / MV78200 IRQ tables | `0xD0000000` VxWorks/U-Boot/Linux-AMP base & `0xF1000000` remapped / MV78200 base |
| [`armada_xp_mbus.c`](./hw/arm/armada_xp_mbus.c) | **MBus Windows + Live `+0x20080` Base Remap + CS0 SDRAM Window (`+0x20184`)** | Dynamically moves the entire 1 MiB `internal_regs` container via `memory_region_set_address()` (`0xD0000000 ↔ 0xF1000000`) & exposes `512 MiB` CS0 (`0x1FFFF001`) |
| [`armada_xp_mpic.c`](./hw/arm/armada_xp_mpic.c) | **4-CPU SMP/AMP MPIC + `SHMQueue` Doorbell + Per-CPU `+0x21070..+0x210FF` Self-Alias** | Implements exact Marvell SDK `+0x210A0` one-hot group/bitmask encoding (`bit31 \| (irq/29)<<29 \| 1<<(irq%29)`), `+0x218B4` VxWorks IACK, `+0x210B8`/`+0x210BC` mask/unmask, & `SHMQueue` doorbells (`+0x21878`/`+0x2187C`) |
| [`mv78200_pic.c`](./hw/arm/mv78200_pic.c) | **Marvell MV78200/MV78100 & Kirkwood Dual-Core PIC (`+0x20100..+0x204FF` CPU0 & `+0x24100..+0x244FF` CPU1)** | `BRIDGE_INT_CAUSE/MASK`, `MAIN_ERR/LOW/HIGH_CAUSE`, `IRQ_SELECT_CAUSE`, AMP doorbells, and CPU 1 Timer 2/3 → Bridge bit 6 (`0x40`) → Main Low IRQ 10 (`0x400`) |
| [`armada_xp_timers.c`](./hw/arm/armada_xp_timers.c) | **Global (`+0x20300`, 250 MHz/25 MHz), Per-CPU Local (`+0x21040`, IRQ 5) & MV78200 Timers 0–3 (`+0x20300`/`+0x24300`)** | `mvCntmrLoad`/`Read`, Linux `axp_clocksource`, Local Timer 0 (`IRQ 5`), & pulsed MV78200 Timer 2/3 (`+0x20/+0x24`, `+0x28/+0x2C`) |
| [`armada_xp_spi.c`](./hw/arm/armada_xp_spi.c) | **Marvell SPI0 Controller (`+0x10600`) + Macronix `MX25L12805D` (`16 MiB`) SPI NOR** | Live-verified in stock U-Boot `2009.08` (`SF: Detected MX25L12805D with page size 256, total 16777216 bytes`) |
| [`armada_xp_twsi.c`](./hw/arm/armada_xp_twsi.c) | **TWSI0/1 I²C + Virtual `PCA9555` (`0x21`/`0x20`) 17-LEDs** | `mvTwsiInit`/`Write`/`Read` (`+0x11000`, `+0x11100` — verified `97656Hz` in live `VXI2.bin`) |
| [`armada_xp_gpio_soc.c`](./hw/arm/armada_xp_gpio_soc.c) | **MPP33, GPIO0/1 (`mvGpp`), SAR, Multi-SoC DevID, DDR3 (`0xD0001400`), Fabric** | `0xD0018010 = 0x40`, `0xD0001400 = 0x72000000`, `GPIO 40` power button, SAR clocks (`250/600/1200 MHz`), DevID (`0x7846`/`0x6820`/`0x7820`/`0x6281`) |
| [`armada_xp_pcie_usb3380.c`](./hw/arm/armada_xp_pcie_usb3380.c) | **PCIe0 RC (`+0x40000`) + 5D `PLX USB3380` (`10B5:3380`, BAR0 `0xE0000000`) & `Intel DSL3510L` (`8086:1547`) + Dual `mvneta` GbE (`+0x70000`/`+0x74000`)** | 8 KiB RW PCIe0 config/window backing + virtual 5D USB3/Thunderbolt PCI functions + Marvell `88E1512` SMI PHY |
| [`armada_xp_mvxor.c`](./hw/arm/armada_xp_mvxor.c) | **Marvell Hardware XOR / DMA memcpy / MemInit Engine (`mvXor`)** | Real guest-RAM DMA (`XOR` mode 0, `memcpy` mode 2, `MemInit` mode 4) at `+0x60000` (IRQ 51) + MV78200 Unit 0 alias (`+0x60800..+0x60BFF`, `+0x60930` cause) |
| [`armada_xp_mvsata.c`](./hw/arm/armada_xp_mvsata.c) | **Real Block-Backed `mvSata` EDMA DMA (`CRQB`/`ePRD`/`CRPB`)** | Ghidra `12.2` decompiled `writeEdmaRequestEntry` (`0x01041B70`) & `handleEdmaResponse` (`0x010430C4`): parses 32B CRQBs (`pmPort 0..4` PMP + LBA48/NCQ), runs real `blk_pread`/`blk_pwrite`, writes 8B CRPB completions, raises IRQ 55 |
| [`drobo_armada_xp.c`](./hw/arm/drobo_armada_xp.c) | **5 QEMU Machines + PJ4B CP15 + Feroceon MV78200 `MIDR 0x41159260` + 8-ch HW Semaphores (`+0x20500`) + `DEV_BOOCS` x16 NOR + `32 MiB` PSRAM (`0xFC000000`) + 3× EHCI** | Registers `-M drobo-armada-xp`, `-M drobo-armada-xp-amp`, `-M drobo-armada-385`, **`-M drobo-mv78200`** (`board_id=0x210`, `ATAG_MV_UBOOT` `0x41000403`, `0xF8000000` Spansion `S29GL512P` x16 CFI02 NOR, `200 MHz` TClk), & `-M drobo-kirkwood` |
| [`patches/`](./patches/) | **2 Upstream QEMU `9.2.0` Patches** | [`pflash_cfi02_spansion_reunlock.patch`](./patches/pflash_cfi02_spansion_reunlock.patch) (Spansion `S29GL512P` Autoselect re-unlock) & [`boot_mv78200_atag.patch`](./patches/boot_mv78200_atag.patch) (`ATAG_MV_UBOOT` `0x41000403` for `board_id=0x210`) |
| [`pmu_uart2_bridge.py`](./pmu_uart2_bridge.py) | **Live Dual-CPU TCP Serial Cable (`127.0.0.1:4302`)** | Connects QEMU's `UART2` straight to Tier 1 `Msp430F2252Sim` (`App_Immortal_v124`) |
| [`run_tier4_qemu.py`](./run_tier4_qemu.py) | **Turnkey Cross-Platform Launcher & 4-Stage `verify-all` Suite** | Auto-detects native Linux, WSL2, or Docker QEMU `9.2.0`; boots `linux`, `vxworks`, `uboot`, **`amp`**, **`b800fs`**, `verify-all` (4/4!), or `verify-custom` in one command! |

---

## Quick Start — Build & Boot Real Drobo Firmware in QEMU `9.2.0`

### Option A: Docker (Linux / macOS / Windows Docker Desktop)
```bash
# 1. Build upstream QEMU 9.2.0 with all 11 Drobo Marvell C drivers + 2 upstream patches:
docker build -f emulation/qemu/Dockerfile -t opendrobo-qemu-armada-xp .

# 2. Verify all 5 Drobo QEMU machines are registered:
docker run --rm opendrobo-qemu-armada-xp qemu-system-arm -M help | grep drobo-
#   drobo-armada-385     Drobo Mini / 5C / Gen3 / 8D / B810n / B810i (Marvell Armada 370/385 — OpenDrobo Tier 4)
#   drobo-armada-xp      Drobo 5N / 5N2 / 5D / 5D3 / 8N / B820n (Marvell Armada XP MV78460 — OpenDrobo Tier 4)
#   drobo-armada-xp-amp  Drobo 5N / 5N2 Dual-OS AMP (4-Core MV78460, 1 GiB RAM, Core 0 VxWorks + Core 1-3 Linux + SHMQueue)
#   drobo-mv78200        Drobo B800fs / ProFS / DroboPro / B800i (Marvell MV78200 Dual-Core ARMv5TE — OpenDrobo Tier 4)
#   drobo-kirkwood       Drobo FS / Drobo S / Gen2 / DroboShare (Marvell Kirkwood/Orion)
```

### Option B: Turnkey One-Command Launcher (`run_tier4_qemu.py`)
```bash
# 1. Run automated live smoke-verification of ALL 4 stages (5N Linux + VxWorks 6.8 + U-Boot+MSP430 + Simultaneous Dual-OS AMP):
python emulation/qemu/run_tier4_qemu.py verify-all

# 2. Boot Simultaneous Dual-OS AMP (5N Core 0 VxWorks 6.8 on UART0 + Core 1 Linux 3.2.96-3 on UART1 in ONE QEMU instance!):
python emulation/qemu/run_tier4_qemu.py amp \
  --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf

# 3. Boot Drobo B800fs (MV78200) VxWorks 6.3 (WIND 2.9) OR Linux 2.6.22.18:
python emulation/qemu/run_tier4_qemu.py b800fs --os vxworks --tdf <release.Fugitoid.tdf>
python emulation/qemu/run_tier4_qemu.py b800fs --os linux --tdf <release.Fugitoid.tdf>

# 4. Boot unmodified Drobo 5N Linux 3.2.96-3 (LXKI.zImage) + real LXFS.jffs2 into an interactive / # root shell:
python emulation/qemu/run_tier4_qemu.py linux \
  --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf

# 5. Boot unmodified Drobo 5N / 5N2 / 5D VxWorks 6.8 (VXI2.bin) with live Tier 1 MSP430F2252 PMU on UART2:
python emulation/qemu/run_tier4_qemu.py vxworks --with-pmu \
  --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf

# 6. Boot unmodified Drobo 5N U-Boot 2009.08 (UBSW.bin) talking live to Tier 1 MSP430F2252 ("1.0.0x307C"):
python emulation/qemu/run_tier4_qemu.py uboot --with-pmu \
  --ubsw devices/drobo-5n/dom/live-files/UBSW.bin
```

---

## Verified Live QEMU `9.2.0` Hardware Discoveries (Why Stock QEMU Alone Cannot Boot Drobo Firmware)

Every subtle Marvell Armada XP / Drobo silicon quirk below was uncovered live while bringing up unmodified `UBSW.bin`, `LXKI.zImage`, and `VXI2.bin` inside QEMU `9.2.0`:

1. **Marvell PJ4B Vendor CP15 System Registers (`drobo_armada_xp.c`):** Both `VXI2.bin` and `LXKI.zImage` execute `MRC/MCR` on `cp15, opc1=1, crn=15, crm=1..2, 11..12` (which trap as `UNDEF` on stock QEMU `cortex-a9`). Specifically, `LXKI`'s `check_cpu_mode()` (`0x804874c8`) reads `MRC p15, 1, r3, c15, c12, 0` and checks `((r3 >> 16) & 0xF) == 3` (`ARMv7` mode) — initializing `pj4b_aux_regs[8] = 0x00030000ULL` unlocks `Aurora: Working in ARMv7 mode`!
2. **Armada XP SDK MPIC `+0x210A0` One-Hot Group/Bitmask Encoding (`armada_xp_mpic.c`):** Disassembly of `LXKI`'s `__irq_svc` (`0x804903b0..0x80490404`) proved Marvell's `CPU_INT_CAUSE` (`+0x210A0`) does **not** return a raw IRQ integer — it encodes `bit 31 = valid`, `bits [30:29] = irq / 29`, and `bits [28:0] = 1 << (irq % 29)` (`0x80000020` for Local Timer 0 IRQ `5`). Meanwhile VxWorks `VXI2` reads raw IRQ IDs from `+0x218B4`. Supporting both simultaneously lets both OSes run unmodified!
3. **Marvell ChipIdea/ARC EHCI Layout (`opregbase = 0x140`) & Packed-Struct `LDRB` (`Dockerfile` + `drobo_armada_xp.c`):** Marvell Armada XP USB 0/1/2 place EHCI CAPS at `+0x100` and `USBCMD` at `+0x140` (matching QEMU's `TYPE_TEGRA2_EHCI` layout), and GCC compiled Drobo U-Boot `2009.08`'s packed `ehci_hcor` reads as 1-byte `LDRB` instructions (`0x00683888`), requiring `.valid.min_access_size = 1` + `.impl.min_access_size = 4` on `ehci_mmio_opreg_ops` / `ehci_mmio_port_ops`.
4. **AMP Memory Split (`0x20000000`) & `SHARED_MEM` (`0x7BFFC000`):** Drobo 5N/5N2 `LXKI.zImage` is compiled with `# CONFIG_AUTO_ZRELADDR is not set`, `CONFIG_MV_DRAM_BASE=0x20000000`, `CONFIG_MV_UART_PORT=1` (registered as `ttyS0` at `0xD0012100`, IRQ `42`), and reserves `0x53000000..0x7C000000` (`SHARED_MEM` header at `0x7BFFC000`). Passing `-M drobo-armada-xp-amp -m 2048M` gives Linux clean RAM across the entire AMP map!
5. **VxWorks `6.8` `VXI2.bin` Coherency Barrier (`0xD0021020` Bit 8), BootCS (`0xF4000000`), and `0x00001100` `:mstr` Bootline:** `VXI2.bin`'s `coherencyEnable()` (`0x0106b494`) polls bit 8 (`0x100`) of `0xD0021020`, `mvCpuIfTargetWinSet` probes BootCS at `0xF4000000`, and `mvProcessBootLine` (`0x01069eb0`) parses `BOOT_LINE_ADRS = 0x00001100` for `:mstr:cpus=1:mem=0x20000000` so Core 0 initializes MBus, maps `512 MiB` in its ARMv7 MMU, and boots straight to `VxWorks 6.8` (`WIND version 2.13`)!
