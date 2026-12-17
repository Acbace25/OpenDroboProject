# OpenDrobo Tier 4 — Custom QEMU `drobo-armada-xp` (`MV78460`) Driver Suite

Real, modular QEMU `SysBusDevice` C drivers for the **Marvell Armada XP (`MV78460`)** SoC inside Drobo `5N`, `5N2`, and `5D`, reverse-engineered directly from the unstripped `27,921`-symbol Drobo 5N `4.2.1` VxWorks 6.8 kernel (`VXI2`).

## Included QEMU C Drivers (`hw/arm/`)

| File | Emulated Hardware | Verified `VXI2` Kernel Symbols & MMIO Bases |
|---|---|---|
| [`drobo_armada_xp.h`](./hw/arm/drobo_armada_xp.h) | Shared SoC map & MPIC IRQ table | `0xD0000000` VxWorks base (`sysHwInit @ 0x01069F70`) |
| [`armada_xp_mpic.c`](./hw/arm/armada_xp_mpic.c) | **MPIC Interrupt Controller + `SHMQueue` Doorbell** | `vxbArmadaXpIntCtlr*`, `shmDoorbellISR` (`0xD0020A00` / `0xD0021800`, doorbell `0xD0021878`/`0xD002187C`) |
| [`armada_xp_timers.c`](./hw/arm/armada_xp_timers.c) | **25 MHz Global & Local `ptimer`s** | `mvCntmrLoad`/`Read` (`0xD0020300`), `vxCntmrIntCtrlInit` (`0xD0021040`) |
| [`armada_xp_twsi.c`](./hw/arm/armada_xp_twsi.c) | **TWSI0/1 I²C + Virtual `PCA9555` (`0x21`/`0x20`) 17-LEDs** | `mvTwsiInit`/`StartBitSet`/`AddrSet`/`Write`/`Read` (`0xD0011000`, `0xD0011100`) |
| [`armada_xp_gpio_soc.c`](./hw/arm/armada_xp_gpio_soc.c) | **GPIO0/1 (`mvGpp`), SAR, `MV78460` DevID, DDR3, Fabric** | `mvGppInit` (`0xD0018100`/`0xD0018140`), `mvCtrlEnvInit` (`0xD0018204..0xD0018238`), DDR3 (`0xD0001400`) |
| [`armada_xp_mvsata.c`](./hw/arm/armada_xp_mvsata.c) | **Marvell Integrated SATA / EDMA (`mvSata`)** | `mvSataInitAdapter`, `writeEdmaRequestEntry`, `SStatus = 0x123` (`0xD00A0000`) |
| [`drobo_armada_xp.c`](./hw/arm/drobo_armada_xp.c) | **QEMU Machine `-M drobo-armada-xp`** | Wires all 5 drivers + 16550A `UART0` (stdio) + `UART2` (MSP430 PMU chardev) + `arm_load_kernel()` |
| [`pmu_uart2_bridge.py`](./pmu_uart2_bridge.py) | **Live Dual-CPU TCP Serial Cable (`127.0.0.1:4302`)** | Connects QEMU's `UART2` straight to Tier 1 `Msp430F2252Sim` (`App_Immortal_v124`)! |

## Build & Run Inside Docker (Linux / macOS / Windows Docker Desktop)

```bash
# 1. Extract real VXI2.bin (VxWorks 6.8 ELF @ 0x01000000) & LXKI.zImage from a 5N .tdf:
python emulation/tier4_armada_xp.py extract-boot-kit \
  devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf \
  --out-dir ./tier4_boot_kit

# 2. Build upstream QEMU 9.2.0 with our 6 Armada XP C drivers baked in:
docker build -f emulation/qemu/Dockerfile -t opendrobo-qemu-armada-xp .

# 3. Start the live TI MSP430F2252 PMU bridge on TCP 4302 (Terminal 1):
python emulation/qemu/pmu_uart2_bridge.py

# 4. Boot VXI2.bin (or LXKI.zImage) on our custom `drobo-armada-xp` QEMU board (Terminal 2):
docker run --rm -it --network host -v "$PWD/tier4_boot_kit:/boot" opendrobo-qemu-armada-xp \
  qemu-system-arm -M drobo-armada-xp -m 512M -nographic \
  -kernel /boot/VXI2.bin \
  -serial mon:stdio \
  -serial tcp:127.0.0.1:4302 -d unimp,guest_errors
```

> **Bring-Up Note:** Passing `-d unimp,guest_errors` logs any additional Marvell Armada XP MBus / PCIe / `mvSata` EDMA descriptor registers that `VXI2.bin` polls next during bring-up so drivers can be iterated cleanly without risking real hardware!
