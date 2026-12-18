# OpenDrobo Tier 4 — Multi-SoC QEMU `9.2.0` Drobo Driver Suite (`-M drobo-armada-xp` / `drobo-armada-385` / `drobo-kirkwood`)

Real, modular QEMU `SysBusDevice` C drivers for Marvell Drobo SoCs (`MV78460` Armada XP, `88F6820` Armada 370/385, and `88F6281`/`88F5182` Kirkwood/Orion), reverse-engineered directly from the unstripped `27,921`-symbol Drobo 5N `4.2.1` VxWorks 6.8 kernel (`VXI2`) and our 18-firmware cross-model sweep.

## Included QEMU `9.2.0` C Drivers (`hw/arm/`) — 8 Drivers + Header

| File | Emulated Hardware | Verified `VXI2` Kernel Symbols & MMIO Bases |
|---|---|---|
| [`drobo_armada_xp.h`](./hw/arm/drobo_armada_xp.h) | Shared SoC map & MPIC IRQ table | `0xD0000000` VxWorks base & `0xF1000000` Linux/Kirkwood base |
| [`armada_xp_mbus.c`](./hw/arm/armada_xp_mbus.c) | **MBus Windows + Live `+0x20080` Base Remap** | Dynamically moves the entire 1 MiB `internal_regs` container via `memory_region_set_address()` (`0xD0000000 ↔ 0xF1000000`)! |
| [`armada_xp_mpic.c`](./hw/arm/armada_xp_mpic.c) | **MPIC Interrupt Controller + `SHMQueue` Doorbell** | `vxbArmadaXpIntCtlr*`, `shmDoorbellISR` (`+0x20A00` / `+0x21800`, doorbell `+0x21878`/`+0x2187C`, IACK `+0x218B4`) |
| [`armada_xp_timers.c`](./hw/arm/armada_xp_timers.c) | **25 MHz Global & Local `ptimer`s** | `mvCntmrLoad`/`Read` (`+0x20300`), `vxCntmrIntCtrlInit` (`+0x21040`) |
| [`armada_xp_twsi.c`](./hw/arm/armada_xp_twsi.c) | **TWSI0/1 I²C + Virtual `PCA9555` (`0x21`/`0x20`) 17-LEDs** | `mvTwsiInit`/`StartBitSet`/`AddrSet`/`Write`/`Read` (`+0x11000`, `+0x11100`) |
| [`armada_xp_gpio_soc.c`](./hw/arm/armada_xp_gpio_soc.c) | **GPIO0/1 (`mvGpp`), SAR, DevID, DDR3, Fabric** | `mvGppInit` (`+0x18100`/`+0x18140`), `mvCtrlEnvInit` (`+0x18204..+0x18238`), DDR3 (`+0x01400`) |
| [`armada_xp_mvxor.c`](./hw/arm/armada_xp_mvxor.c) | **Marvell Hardware XOR / RAID-5 DMA (`mvXor`)** | `+0x60000` (IRQ 51) — RAID parity/memcpy acceleration |
| [`armada_xp_mvsata.c`](./hw/arm/armada_xp_mvsata.c) | **Real Block-Backed `mvSata` EDMA DMA (`CRQB`/`ePRD`/`CRPB`)** | Ghidra `12.2` decompiled `writeEdmaRequestEntry` (`0x01041B70`) & `handleEdmaResponse` (`0x010430C4`): parses 32B CRQBs (`pmPort 0..4` PMP + LBA48/NCQ), runs real `blk_pread`/`blk_pwrite` against `-drive if=none,id=drobo-bay<N>`, writes 8B CRPB completions, raises IRQ 55! |
| [`drobo_armada_xp.c`](./hw/arm/drobo_armada_xp.c) | **3 QEMU Machines:** `-M drobo-armada-xp`, `-M drobo-armada-385`, `-M drobo-kirkwood` | Wires all 7 drivers + 16550A `UART0`/`UART2` inside one remappable 1 MiB container + `arm_load_kernel()` |
| [`pmu_uart2_bridge.py`](./pmu_uart2_bridge.py) | **Live Dual-CPU TCP Serial Cable (`127.0.0.1:4302`)** | Connects QEMU's `UART2` straight to Tier 1 `Msp430F2252Sim` (`App_Immortal_v124`)! |

## Build & Run Inside Docker (Linux / macOS / Windows Docker Desktop)

```bash
# 1. Extract real VXI2.bin (VxWorks 6.8 ELF @ 0x01000000) & LXKI.zImage from a 5N .tdf:
python emulation/tier4_armada_xp.py extract-boot-kit \
  devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf \
  --out-dir ./tier4_boot_kit

# 2. Build upstream QEMU 9.2.0 with all 8 Drobo Marvell C drivers baked in:
docker build -f emulation/qemu/Dockerfile -t opendrobo-qemu-armada-xp .

# 3. Verify all 3 Drobo QEMU machines are registered:
docker run --rm opendrobo-qemu-armada-xp qemu-system-arm -M help | grep drobo-

# 4. Start the live TI MSP430F2252 PMU bridge on TCP 4302 (Terminal 1):
python emulation/qemu/pmu_uart2_bridge.py

# 5. Boot VXI2.bin (or LXKI.zImage) on our custom `drobo-armada-xp` QEMU board (Terminal 2):
docker run --rm -it --network host -v "$PWD/tier4_boot_kit:/boot" opendrobo-qemu-armada-xp \
  qemu-system-arm -M drobo-armada-xp -m 512M -nographic \
  -kernel /boot/VXI2.bin \
  -serial mon:stdio \
  -serial tcp:127.0.0.1:4302 -d unimp,guest_errors
```
