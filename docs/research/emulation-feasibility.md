# Drobo Hardware & Firmware Emulation Feasibility Study

Honest engineering assessment of how feasible it is to **emulate** Drobo hardware and firmware in software (for automated PMU regression testing, custom `.tdf` dry-runs, `runesa.vxe` algorithm verification, and long-term digital preservation) without risking physical motherboards.

---

## Summary Matrix — 4 Tiers of Drobo Emulation (+ Software-Defined Virtual Drobo)

| Tier | Target Subsystem | Best Tooling | Status | Engineering Effort | Immediate Value to OpenDroboProject |
|---|---|---|---|---|---|
| **Tier 1** | **TI `MSP430F2252` (Family A, 16 KiB), `MSP430F2272` (Family B, 32 KiB), & `MSP430F2132` (B800fs/DroboPro, 8 KiB + `2× LM95234` I²C) PMU Firmware** (ALL 14 MSP430 Drobo models: `5N`/`5N2`/`5D`/`5D3`/`Mini` + `5C`/`Gen3`/`8D`/`B810n`/`B810i` + **`B800fs`/`ProFS`/`DroboPro`/`B800i`**) | Pure-Python MSP430 ISA + `FCTL`/`USCI_A0`/`USCI_B0` I²C ISR/`ADC10` + TI-TXT & Motorola S-Record simulator ([`emulation/msp430_sim.py`](../../emulation/msp430_sim.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_msp430_sim.py` + `test_b800fs_pmu_and_nor.py` PASS)** | **Done!** | Boots real `PMU_Full_v307a.txt` (`5N`/`5N2`/`5D`), Family B `F2272`, AND authentic **`B800fs_PMU_v1.009.00192.srec` (`MSP430F2132`)**; runs real `USCI_A0`/`USCI_B0` ISRs (`'V'` → `1.0.0x307C` / `1,9,40C0`, `'Y'`/`'D'`/`'C'`/`'S'`); reproduces B800fs's live `65535 Failed cycles` (`0xFFFF`) `Info B` bug; and asserts **ZERO `FCTL3` flash unlocks** on Immortal builds (`v124` & B800fs `1.009.00193`)! |
| **Virtual Appliance** | **All 21 Drobo Models Software-Defined Virtual Drobo** (`5N`, `5N2`, `B810n`, `B800fs`, `FS`, `ProFS`, `8N`, `B820n`, `5D`, `5D3`, `5C`, `Mini`, `Gen3`, `Gen2`, `S`, `8D`, `B810i`, `B800i`, `B1200i`, `Pro`, **`DroboShare`**) + `OBR1` R/W Playground **AND** Strictly Read-Only Legacy BeyondRAID Dead-Chassis Auto-Detect + Desktop GUI + Auto-Hosted Web Dashboard | Pure-Python cross-platform appliance & Tkinter Desktop GUI ([`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py), [`emulation/virtual_drobo_gui.py`](../../emulation/virtual_drobo_gui.py), auto-built `.exe`/`.app`/Linux/Docker!) | ✅ **IMPLEMENTED & LIVE-VERIFIED (`test_virtual_drobo.py` + `test_vxworks_emu.py` PASS)** | **Done!** | **All 21 models use exact `DDService.exe` `0x004cf0e0`-verified 3-digit hex serial product IDs!** All 8 Official Dashboard LAN NAS models (`5N`, `5N2`, `B810n`, `B800fs`, `FS`, `ProFS`, `8N`, `B820n`) show up natively in unmodified Official Drobo Dashboard `3.5.0`, while all 21 models (including USB/TB DAS, iSCSI SAN, and DroboShare) work live in OpenDrobo Web Dashboard (`127.0.0.1:8085`), `droboshare_client.py`, & Android App! |
| **Tier 2** | **Drobo 5N / 5N2 Linux Userland** (`nasd`, Samba, Dropbear SSH, DroboApps from `rootfs.jffs2`) | Pure-Python JFFS2 auditor + turnkey `qemu-arm-static` Docker harness ([`emulation/tier2_rootfs_harness.py`](../../emulation/tier2_rootfs_harness.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_emulation_tiers.py` PASS)** | **Done!** | Parses 30 MiB `LXFS` (`rootfs.jffs2`) from any `5N`/`5N2` `.tdf` in `~40 ms`, verifies Zero Phone-Home `/etc/hosts`, `/etc/opendrobo-release`, and Boot Cylon scripts, and emits a ready-to-run `qemu-arm-static` Docker verification kit with `/bin/esa` mock stub! |
| **Tier 3** | **Individual `runesa.vxe` / `vxWorks` C++ Functions** (`understandLayout`, `InLabMode`, `CATLooku`, `ZoneTabl`) | **Unicorn Engine** ARM32 oracle + zero-dep ELF32 verifier ([`emulation/tier3_unicorn_oracle.py`](../../emulation/tier3_unicorn_oracle.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_emulation_tiers.py` PASS)** | **Done!** | Parses real `11.2 MiB` ARM32 `runesa.vxe` ELFs (`10,464` symbols), verifies `understandLayout` & `InLabMode` prologues zero-dep, and executes unmodified ARM32 BeyondRAID machine code live when `pip install unicorn` is present! |
| **Tier 4** | **Full-System Multi-SoC QEMU `9.2.0` (11 C Drivers + 5 Machines + 2 Upstream Patches) — LIVE REAL-FIRMWARE + SIMULTANEOUS DUAL-OS AMP BOOTS!** (`drobo-armada-xp`, `drobo-armada-xp-amp`, `drobo-armada-385`, **`drobo-mv78200`**, `drobo-kirkwood` + **`mv78200_pic.c` (`+0x20200`)** + 8-ch HW Semaphores + real `mvXor` DMA + `ATAG_MV_UBOOT` + PJ4B CP15 + 4-CPU MPIC + `MX25L12805D` SPI0 + `64 MiB` CFI NOR + 3× EHCI + `PLX USB3380`/`DSL3510L`/`mvneta` + Block-Backed `mvSata` + Live TCP `UART2 ↔ MSP430F2252` + Turnkey `run_tier4_qemu.py`) | Compiled upstream QEMU `9.2.0` 11-driver C suite ([`emulation/qemu/`](../../emulation/qemu/README.md), [`run_tier4_qemu.py`](../../emulation/qemu/run_tier4_qemu.py)) + pure-Python `ArmadaXpMmioBus` ([`emulation/tier4_armada_xp.py`](../../emulation/tier4_armada_xp.py)) | ✅ **LIVE-VERIFIED (`verify-all` `4/4 PASS`!)** *(5N Linux `3.2.96-3` + `LXFS.jffs2` `/ #` shell + live `fuse.ko`/`ntfs.ko`/`hfsplus.ko` `insmod`; 5N U-Boot `2009.08` + live MSP430 `1.0.0x307C`; **Simultaneous Dual-OS AMP `VXI2.bin` + `LXKI.zImage`**; **B800fs `MV78200` full `VxWorks 6.3` `WIND 2.9` banner + `Linux 2.6.22.18`!**)* | **Done!** *(Optional future: live `SHMQueue` storage completions in AMP)* | **Boots real unmodified Drobo binaries across 11 real models + Simultaneous Dual-OS AMP in upstream QEMU `9.2.0`!** Live `/ #` root shell, live ARMv7↔MSP430 `UART2` (`"1.0.0x307C"`), live Wind River `VxWorks 6.8` & `6.3`, and live B800fs `Linux 2.6.22.18`! |

---

## 1. Tier 1 — `MSP430F2252` PMU Emulation (✅ IMPLEMENTED & VERIFIED!)

The `MSP430F2252` is a 16-bit RISC CPU with **27 core instructions**, `512 B` RAM (`0x0200`–`0x03FF`), `256 B` Info Flash (`0x1000`–`0x10FF`), and `16 KiB` Main Flash (`0xC000`–`0xFFFF`) (plus `MSP430F2272` Family B with `32 KiB` Flash & `1 KiB` SRAM). Our pure-Python, zero-dependency simulator ([`emulation/msp430_sim.py`](../../emulation/msp430_sim.py), tested in [`tools/test_msp430_sim.py`](../../tools/test_msp430_sim.py)) models the full MSP430 ISA (including constant generators `R2`/`R3`, MSP430 `PC`-source extension-word timing per TI SLAU144J, and `USCI_A0` RX `0xFFEE` / TX `0xFFEC` interrupt vectors) plus `WDTCTL`, `FCTL1`–`FCTL3` flash-unlock spy, `USCI_A0` UART2, `ADC10`, `TimerA`/`TimerB`, and `P1`–`P4` GPIO:

```bash
# Verify Stock App_v122 (boots -> CRC 0x76E9 OK -> auto-boots on frozen Info C -> 2 FCTL3 unlocks!)
python emulation/msp430_sim.py --image devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt

# Verify Immortal PMU v124 stay-off (boots -> CRC OK -> STAYS OFF -> live UART 'V' = 1.0.0x307C -> ZERO FCTL3 unlocks!)
python emulation/msp430_sim.py --immortal --power-on stay-off

# Run all 7 automated PMU regression & brick-reproduction tests (including dead-board 0xF32C = 0x0000 & Family B F2272!)
python -m unittest tools/test_msp430_sim.py -v
```

### Software-Defined Virtual Drobo Appliance (`emulation/virtual_drobo.py`) — ✅ ALL 21 MODELS LIVE-VERIFIED!

Building directly on Tier 1 (`msp430_sim.py`) and `OpenBeyondRAID v1` (`beyondraid/open_beyondraid/`), [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) (tested end-to-end in [`tools/test_virtual_drobo.py`](../../tools/test_virtual_drobo.py) & [`emulation/all_drobos_disk_experiments.py`](../../emulation/all_drobos_disk_experiments.py)) launches a cross-platform Virtual Drobo across all 21 models speaking real `DRINASD\0` (TCP `5000`), `DRINETTM` `<TMCmd>` (TCP `5001`), `UDP 5002` discovery, native SCSI Mode Page `0x3A` + RFC 3720 iSCSI (`TCP 3260`), and optional Read/Write NBD (`--nbd-port 10810`). See [**Running `OpenBeyondRAID v1` & Virtual Drobo on Modern NAS Platforms & PCs**](../guides/openbeyondraid-nas-and-appliance.md) for usage and PyInstaller `.exe`/`.app`/Linux packaging instructions.

---

## 2. Tier 2 — Drobo 5N / 5N2 Linux Userland (`qemu-arm-static`)

On Dual-OS Drobo NAS models (`5N`, `5N2`, `B810n`), Cores 1–3 run standard **ARMv7 little-endian Linux (`3.2.96`)** out of `rootfs.jffs2`:
- Unpacking `rootfs.jffs2` (`jefferson` / `jffs2dump`) and running `/bin/sh`, `dropbear`, `smbd`, or `/etc/init.d/rcS` helpers under **`qemu-arm-static`** on a Linux host works out of the box.
- Only calls to `/dev/drobo*` (`SHMQueue` IPC to Core 0 VxWorks) require a small `LD_PRELOAD` or mock device stub to emulate `esa vxcmd` / `nasd` responses.
- **Best use case:** Automated CI testing of custom firmware `v3`/`v4` Linux rootfs changes (boot light-show scripts, UPS ping watchdog, Samba config, Dropbear keys) before building `.tdf` files!

---

## 3. Tier 3 — ARM32 Function Emulation (`Unicorn Engine`)

When reverse-engineering complex BeyondRAID routines (such as `DiskPackManager::understandLayout`, `XOR2DWindow` RDP recovery, `WriteRMMD`, or `BFC-rmrh` mSATA cache logic), we do **not** need to boot all of VxWorks:
- **Unicorn Engine** (QEMU's CPU core extracted as a Python library) can load our unpacked `runesa.vxe` ELF directly into flat virtual memory, set `R0`–`R3` + `SP`, and run a single function (e.g., `DiskPackManager::understandLayout` or a parity solver) instruction-by-instruction!
- **Zero peripheral modeling needed** — only stub `malloc`/`free`/`printf` hooks if the target function calls them.

---

## 4. Tier 4 — Full-System Armada XP (`MV78460`) QEMU `9.2.0` Suite — ✅ LIVE-VERIFIED ON REAL UNMODIFIED DROBO FIRMWARE!

### What We Built & Live-Proved (`emulation/qemu/` + `emulation/tier4_armada_xp.py` + `emulation/vxworks_emu.py`)
We have compiled **real upstream QEMU `v9.2.0` (`qemu-system-arm`)** with all **11 modular Marvell C peripheral drivers + 2 upstream patches** ([`emulation/qemu/`](../../emulation/qemu/README.md)) and **booted real, 100% unmodified stock & custom Drobo firmware binaries live across 11 Drobo models — including B800fs `MV78200` Dual-OS AND Simultaneous Armada XP Dual-OS AMP** (`verify-all` `4/4 PASS`, full guide in [`docs/emulation/vxworks-and-tier4-guide.md`](../emulation/vxworks-and-tier4-guide.md), verified in [`tools/test_tier4_armada_xp.py`](../../tools/test_tier4_armada_xp.py) & [`emulation/qemu/run_tier4_qemu.py`](../../emulation/qemu/run_tier4_qemu.py)):

1. **Live-Verified Real Firmware Boot Milestones on Compiled Upstream QEMU `9.2.0`:**
   - **Drobo 5N `LXKI.zImage` (`Linux 3.2.96-3`) + `LXFS.jffs2` (`-M drobo-armada-xp-amp -m 2048M`):** Boots with zero panics and zero oopses, probes our virtual `64 MiB` `cfi_flash_0` NOR flash at `0xD8000000`, initializes `SHARED_MEM` (`0x7BFFC000`) + `dri_dnas_scsi_init`, mounts unmodified stock `LXFS.jffs2`, drops straight into an **interactive `/ #` root shell** (`cat /build.properties` → `nasd_version=114093.10`, `samba_version=4.4.16`, `dropbear_version=2018.76`), AND cleanly `insmod`s our cross-compiled [`fuse.ko`, `ntfs.ko`, and `hfsplus.ko`](../../devices/drobo-5n/kernel-modules/README.md)!
   - **Drobo 5N `UBSW.bin` (`U-Boot 2009.08` `shockwave-uboot-2.18`) + Live Dual-Architecture `UART2` Co-Simulation:** Probes `512 MB` DDR3, `64 MB` CFI NOR, Macronix `MX25L12805D` (`16 MiB` SPI0 NOR), and `USB 0/1/2 EHCI 1.00`, and exchanges live UART commands with our Tier 1 TI `MSP430F2252` Immortal PMU simulator (`pmuCmd: "V" --> "1.0.0x307C"`, `pmuCmd: "Y" --> "0x0180,0:00.00,0,0,0"`, `0` `FCTL3` flash unlocks)!
   - **WORLD-FIRST Simultaneous Dual-OS AMP Boot (`-M drobo-armada-xp-amp -m 2048M -smp 2`, `run_tier4_qemu.py amp`):** Boots unmodified Drobo 5N `VXI2.bin` (`VxWorks 6.8` on Core 0 / `UART0`) AND `LXKI.zImage` (`Linux 3.2.96-3` on Core 1 / `UART1`) **simultaneously inside ONE QEMU instance**!
   - **Drobo B800fs (`DB-MV78200-A-BP` on `-M drobo-mv78200`):** Boots unmodified `Fugitoid.release.bin` all the way through `Boot Flash baseAddr: 0xf8000000, busWidth: 0x2`, `driClearBootCountEarly` (HW semaphore #0 NOR erase!), `PCI auto config. done`, `tffs init!`, `Adding 7108 symbols`, and the full **`Wind River VxWorks 6.3 / KERNEL: WIND version 2.9`** banner — AND boots unmodified `B800fs_LXKI.zImage` (`Linux 2.6.22.18`, `Feroceon-MV78XX0`, `IRQ initialize for core 1`, `JFFS2 2.2`, `ttyS0`, `SHARED_MEM`, `NFTL`)!
   - **Drobo 5N (`Shockwave 1.0`), Drobo 5N2 (`Baymax 1.0`), Drobo 5C (`Bender 1.0`), & Drobo 5D (`Bumblebee 1.0`) `VXI2.bin` (`VxWorks 6.8`):** Real VxWorks `6.8` kernels boot through ARMv7 MMU enable, `esaXORSystemInit`, `VxBus`, `UART2 @ 38.4K`, and `5-Slot I2C PCA9555`, reaching the full **Wind River VxWorks `6.8` (`WIND version 2.13`) ASCII Banner** + `10,603` standalone symbols + Drobo `kCmdInit` / `diskCmdRegister`!
2. **Complete 11-Driver QEMU `9.2.0` Multi-SoC Suite (`emulation/qemu/hw/arm/`):**
   - [`armada_xp_mbus.c`](../../emulation/qemu/hw/arm/armada_xp_mbus.c) — Dynamic `+0x20080` Internal Register Base Address remapping (`0xD0000000 ↔ 0xF1000000`) + `512 MiB` CS0 SDRAM window (`+0x20184`)
   - [`armada_xp_mpic.c`](../../emulation/qemu/hw/arm/armada_xp_mpic.c) — 4-CPU SMP/AMP MPIC (`+0x20A00` Main, `+0x21800` Per-CPU, `+0x21070..+0x210FF` Self-Alias) with exact Marvell SDK `+0x210A0` one-hot group/bitmask encoding (`bit31 | (irq/29)<<29 | 1<<(irq%29)`), VxWorks `+0x218B4` IACK, and `SHMQueue` Doorbell (`+0x21878`/`+0x2187C`)
   - [`mv78200_pic.c`](../../emulation/qemu/hw/arm/mv78200_pic.c) — Marvell MV78200/MV78100 & Kirkwood Dual-Core PIC (`+0x20100..+0x204FF` CPU0 & `+0x24100..+0x244FF` CPU1), Bridge Cause/Mask, Main Err/Low/High Cause, `IRQ_SELECT_CAUSE`, AMP doorbells, and CPU 1 Timer 2/3 → Bridge bit 6 (`0x40`) → Main Low IRQ 10 (`0x400`)
   - [`armada_xp_timers.c`](../../emulation/qemu/hw/arm/armada_xp_timers.c) — `250 MHz`/`25 MHz` Global (`+0x20300`), `25 MHz` Local (`+0x21040`, IRQ `5`), & pulsed MV78200 Timers 0–3 (`+0x20300`/`+0x24300`) `ptimer` blocks
   - [`armada_xp_spi.c`](../../emulation/qemu/hw/arm/armada_xp_spi.c) — Marvell SPI0 (`+0x10600`) + JEDEC Macronix `MX25L12805D` (`16 MiB`) SPI NOR state machine
   - [`armada_xp_twsi.c`](../../emulation/qemu/hw/arm/armada_xp_twsi.c) — Marvell TWSI0/1 I²C + Virtual `PCA9555` (`0x21`/`0x20`) 17-LED state machines
   - [`armada_xp_gpio_soc.c`](../../emulation/qemu/hw/arm/armada_xp_gpio_soc.c) — MPP33 (`0x40`), GPIO0/1 (`GPIO 40` power button), SAR/Clock (`250/600/1200 MHz`), Multi-SoC `dev-id` (`0x7846`/`0x6820`/`0x7820`/`0x6281`), DDR3 (`0xD0001400 = 0x72000000`), CPU Fabric
   - [`armada_xp_pcie_usb3380.c`](../../emulation/qemu/hw/arm/armada_xp_pcie_usb3380.c) — PCIe0 RC (`+0x40000`) + 5D `PLX USB3380` (`10B5:3380`, BAR0 `0xE0000000`) & `Intel DSL3510L` (`8086:1547`) + Dual `mvneta` GbE (`+0x70000`/`+0x74000`, `88E1512` PHY)
   - [`armada_xp_mvxor.c`](../../emulation/qemu/hw/arm/armada_xp_mvxor.c) — Marvell hardware XOR / DMA memcpy / MemInit engine (`+0x60000`, IRQ 51 + MV78200 Unit 0 alias `+0x60800..+0x60BFF`)
   - [`armada_xp_mvsata.c`](../../emulation/qemu/hw/arm/armada_xp_mvsata.c) — Block-backed Marvell `mvSata` (`+0xA0000`) implementing Ghidra-decompiled 32B `CRQB` (`pmPort 0..4`, `cTag`) → 16B `ePRD` → QEMU `BlockBackend` DMA → 8B `CRPB` → MPIC IRQ 55
   - [`drobo_armada_xp.c`](../../emulation/qemu/hw/arm/drobo_armada_xp.c) — Registers 5 machines (`-M drobo-armada-xp`, `-M drobo-armada-xp-amp`, `-M drobo-armada-385`, **`-M drobo-mv78200`**, `-M drobo-kirkwood`), Marvell PJ4B vendor CP15, 8-ch MV78200 HW Semaphores (`+0x20500`), `DEV_BOOCS` x16 Spansion NOR, `32 MiB` PSRAM (`0xFC000000`), `64 MiB` `pflash_cfi01`/`cfi02` NOR, VxWorks BootCS (`0xF4000000`), 3× Marvell EHCI, and 3× 16550A UARTs
   - [`Dockerfile`](../../emulation/qemu/Dockerfile) + [`patches/`](../../emulation/qemu/patches/) + [`pmu_uart2_bridge.py`](../../emulation/qemu/pmu_uart2_bridge.py) + [`run_tier4_qemu.py`](../../emulation/qemu/run_tier4_qemu.py) — Turnkey Debian Bookworm QEMU `v9.2.0` builder (with `pflash_cfi02` Spansion re-unlock, `ATAG_MV_UBOOT`, and `hcd-ehci.c` byte-width fixes), live TCP `UART2 ↔ MSP430F2252` bridge, and 4-stage `verify-all` launcher!
3. **One-Command Turnkey Verification (`run_tier4_qemu.py`):**
   ```bash
   # Build real qemu-system-arm 9.2.0 via Docker:
   docker build -f emulation/qemu/Dockerfile -t opendrobo-qemu-armada-xp .

   # Run automated live verification of ALL 4 stages (5N Linux + VxWorks 6.8 + U-Boot+MSP430 + Simultaneous Dual-OS AMP):
   python emulation/qemu/run_tier4_qemu.py verify-all

   # Boot unmodified Drobo B800fs (MV78200) VxWorks 6.3 or Linux 2.6.22.18:
   python emulation/qemu/run_tier4_qemu.py b800fs --os vxworks --tdf <release.Fugitoid.tdf>
   ```

### Optional Future Extension
All single-OS firmware stages (`U-Boot 2009.08`, `Linux 3.2.96-3` + `LXFS.jffs2`, `VxWorks 6.8`, AND B800fs `VxWorks 6.3` / `Linux 2.6.22.18`) PLUS **Simultaneous Dual-OS AMP** (`5N` Core 0 `VXI2.bin` + Core 1 `LXKI.zImage` in one QEMU instance) now boot live in our compiled QEMU `9.2.0` suite. The sole remaining optional long-term experiment is wiring live `runesa.vxe` RTP startup and `0x7BFFC000` `SHMQueue` storage completions end-to-end between Core 0 and Core 1 in AMP mode. For day-to-day users, combining **Tiers 1–4** with our **21-model Official-Dashboard-compatible Virtual Drobo**, **Classic Drobo Service (`emulation/drobo-service/`)**, and **clean-room `OpenBeyondRAID` (`OBR1`/`OBR2`)** already provides complete hardware-free recovery, firmware verification, and software-defined storage!
