# VxWorks 6.8 & Tier 4 Armada XP (`MV78460`) Emulation Guide

Deep technical reference and hands-on guide for **Drobo's Core 0 Wind River VxWorks 6.8 kernel (`VXI2`)**, **`runesa.vxe` Real-Time Process (`RTPI`)**, our **live Dual-CPU ARM32 ↔ TI `MSP430F2252` MMIO Bridge**, and our **live-booting Tier 4 QEMU `9.2.0` 10-Driver Multi-SoC C Suite (`-M drobo-armada-xp`, `-M drobo-armada-xp-amp`, `-M drobo-armada-385`, `-M drobo-kirkwood`)**.

- **VxWorks 6.8 Inspector & Shell:** [`emulation/vxworks_emu.py`](../../emulation/vxworks_emu.py)
- **Tier 4 Armada XP MMIO Bus & `.tdf` Boot-Kit Extractor:** [`emulation/tier4_armada_xp.py`](../../emulation/tier4_armada_xp.py)
- **Live-Booting QEMU `9.2.0` 10-Driver C Suite & Turnkey Launcher:** [`emulation/qemu/README.md`](../../emulation/qemu/README.md) (`drobo_armada_xp.c`, `armada_xp_mbus.c`, `armada_xp_mpic.c`, `armada_xp_timers.c`, `armada_xp_spi.c`, `armada_xp_twsi.c`, `armada_xp_gpio_soc.c`, `armada_xp_pcie_usb3380.c`, `armada_xp_mvxor.c`, `armada_xp_mvsata.c`, `Dockerfile`, `pmu_uart2_bridge.py`, `run_tier4_qemu.py`)
- **Automated Tests:** [`tools/test_vxworks_emu.py`](../../tools/test_vxworks_emu.py) & [`tools/test_tier4_armada_xp.py`](../../tools/test_tier4_armada_xp.py)

---

## 1. Anatomy of Drobo's Dual-OS VxWorks 6.8 Architecture (Verified from Real `5N 4.2.1` `.tdf`)

On Armada XP Drobo NAS units (`5N`, `5N2`, `B810n`), the quad-core Marvell **`MV78460`** runs **Asymmetric Multiprocessing (AMP)**:
- **Core 0:** Runs **Wind River VxWorks 6.8** (`VXI2`, `7,696,633 B` uncompressed ARM32 ELF32, `e_entry = 0x01000000`, `BSP version 2.3.1`, `MV78460 Z1`) hosting the BeyondRAID storage engine RTP **`runesa.vxe`** (`RTPI`, `11,235,408 B` ARM32 ELF32, `10,464` symbols).
- **Cores 1–3:** Run **Linux `3.2.96-3`** (`LXKI.uImage` → `LXKI.zImage`, `3,199,568 B`) + `rootfs.jffs2` (`LXFS`, `31,457,280 B`) hosting `/sbin/nasd`, Samba, Dropbear SSH, and DroboApps.
- **Core 0 ↔ Cores 1–3 IPC:** Shared-memory ring buffer **`SHMQueue`** (`SHMQueueAllocatorInit @ 0x010B66F0`, `SHMQueueSendMsg @ 0x010B849C`, `SHMQueueWaitForLinuxPanic @ 0x010B66A4`).
- **Core 0 ↔ PMU Link:** Armada XP **`UART2`** (`0xD0012200` / `0xF1012200`, 16550A @ `19200 8N1`) wired directly to the **TI `MSP430F2252` / `MSP430F2272`** PMU microcontroller (`sysPmuInit @ 0x010AFA80`, `pmuGate @ 0x010AAB88`, `pmuReadBuff @ 0x010AA9AC`).

### Verified `VXI2` Kernel ELF32 Layout (`Drobo 5N 4.2.1`)

| Segment / Section | Virtual / Physical Address | File Offset | Size | Role |
|---|---:|---:|---:|---|
| `PT_LOAD[0]` / `.text` | `0x01000000` | `0x001000` | `0x39AC80` (`3.60 MiB`) | Entry `sysInit @ 0x01000000`, VxWorks 6.8 kernel & Marvell BSP drivers |
| `PT_LOAD[1]` / `.data` | `0x0139AC80` | `0x39BC80` | `0x14D570` (`1.30 MiB`) | Initialized kernel tables (`mvSataResources`, `uart16500ChrIOTable`) |
| `.bss` | `0x014E8200` | `0x4E91F0` | `0x159930` (`1.35 MiB`) | Uninitialized globals (`uartBase @ 0x014EC9F4`, `PMU_LastResponseTick @ 0x014F4CDC`) |
| `.symtab` + `.strtab` | *(unloaded)* | `0x69E990` | `755 KiB` | **Unstripped symbol table (`27,921` entries / `17,496` unique symbols!)** |

### Key Verified Kernel & RTP Entry Points

| Symbol | Address | Binary | Role |
|---|---:|---|---|
| `sysInit` | `0x01000000` | `VXI2` | ARM32 kernel reset/entry point |
| `sysHwInit0` / `sysHwInit` / `sysHwInit2` | `0x01069728` / `0x01069F70` / `0x0106A840` | `VXI2` | Marvell Armada XP board/MMIO/IRQ initialization |
| `usrInit` / `usrRoot` | `0x010A198C` / `0x010A2028` | `VXI2` | VxWorks root task bring-up (`trustedDataInitGroupUsrRoot`) |
| `sysPmuInit` / `pmuGate` | `0x010AFA80` / `0x010AAB88` | `VXI2` | TI MSP430 PMU UART2 driver & command serializer |
| `mvTwsiInit` / `mvTwsiWrite` | `0x0103833C` / `0x010393FC` | `VXI2` | I²C controllers driving PCA9555 `0x21` (Bays) & `0x20` (Blue LEDs) |
| `mvUartPutc` / `mvUartTstc` | `0x010396BC` / `0x01039770` | `VXI2` | Armada XP 16550A console polling driver |
| `mvSataInitAdapter` | `0x0104BEB8` | `VXI2` | Marvell SATA + Port Multiplier bay controller |
| `SHMQueueSendMsg` | `0x010B849C` | `VXI2` | Core 0 VxWorks ↔ Cores 1–3 Linux IPC |
| `syscallGroupRegister` | `0x0119E6D4` | `VXI2` | Registers Drobo custom RTP `SVC` syscalls (including `0x1a52` `InLabMode`) |
| `DiskPackManager::understandLayout` | `0x00095E7C` | `RTPI` (5D) | 9-layout DAS compatibility gate (patched by SuperCompatible!) |
| `setWatermarksCommandHandler` | `0x000D5B1C` | `RTPI` (5D) | Live Yellow/Red capacity watermarks in basis points (`0..9999`) |
| `InLabMode` | `0x002EA82C` | `RTPI` (5D) | Custom VxWorks RTP syscall `0x1a52` lab-mode gate |
| `scrubZoneCommandHandler` | `0x00582478` | `RTPI` (5D) | On-demand BeyondRAID zone parity scrub |

---

## 2. Inspecting Any `.tdf` VxWorks Kernel & Running the Emulated Shell

```bash
# 1. Inspect real VXI2 VxWorks 6.8 kernel + RTPI runesa.vxe ELF headers & key symbols from any .tdf:
python emulation/vxworks_emu.py inspect devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf

# 2. Launch the interactive emulated VxWorks 6.8 shell (with all 27,921 VXI2 + 10,464 RTPI symbols loaded!):
python emulation/vxworks_emu.py shell --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf

# 3. Or execute single VxWorks commands non-interactively:
python emulation/vxworks_emu.py shell --exec "i"
python emulation/vxworks_emu.py shell --exec "lkup SHMQueue"
python emulation/vxworks_emu.py shell --exec "pmu V"
python emulation/vxworks_emu.py shell --exec "mmio read 0xF1012214"
```

### What Happens When You Run `pmu V` Inside the Emulated VxWorks Shell?
1. `VxWorksShellEngine` writes `'V'` (`0x56`) and `'\r'` (`0x0D`) to **`0xF1012200`** (`ArmadaXpMmioBus` `UART2 THR` 16550A register).
2. `ArmadaXpMmioBus._on_uart2_tx_byte()` injects those bytes straight into our **Tier 1 `Msp430F2252Sim` CPU** (`USCI_A0` RX FIFO) and steps real **`App_Immortal_v124`** machine code through vectors `0xFFEE` (RX ISR) and `0xFFEC` (TX ISR).
3. The real MSP430 firmware emits `b"1.0.0x307C\x00"`, which `ArmadaXpMmioBus` pushes into Armada XP **`UART2 RBR`** (`0xF1012200`) and asserts **`LSR_DR` (`0x01`)** at `0xF1012214`.
4. `VxWorksShellEngine` polls `LSR` (`0xF1012214`) and reads back **`1.0.0x307C`** — verifying **0 `FCTL3` flash unlocks** across both CPUs in real time!

---

## 3. Tier 4 Armada XP Hardware Register Map & GCC-Verified QEMU `9.2.0` C Drivers

### Verified Armada XP (`MV78460`) MMIO Aperture (`0xD0000000` Boot / `0xF1000000` Dynamic Remap)

| Offset | Peripheral | Emulated in `ArmadaXpMmioBus` & QEMU `9.2.0` C Drivers | Role on Real Drobo 5N / 5N2 / 5D |
|---:|---|---|---|
| `+0x11000` | `TWSI0` (I²C 0) | ✅ Virtual `PCA9555 @ 0x21` (`armada_xp_twsi.c`) | Drives 5 Drive Bay Red/Green LEDs + Power LED |
| `+0x11100` | `TWSI1` (I²C 1) | ✅ Virtual `PCA9555 @ 0x20` (`armada_xp_twsi.c`) | Drives 10 Blue Capacity Bar LEDs |
| `+0x12000` | `UART0` (16550A) | ✅ Full TX/RX capture (QEMU `serial_mm`) | Debug serial console (`JP3`/`J3`, `115200 8N1`) |
| `+0x12200` | `UART2` (16550A) | ✅ **Live Bridge → Tier 1 MSP430!** (`pmu_uart2_bridge.py`) | TI `MSP430F2252`/`F2272` PMU command/telemetry link (`19200 8N1`) |
| `+0x18100` | `GPIO0` (`0..31`) | ✅ `GPIO 26` Activity LED + Multi-SoC `dev-id` (`armada_xp_gpio_soc.c`) | Activity LED, front-panel PWM & SoC ID (`0x7846`/`0x6820`/`0x6281`) |
| `+0x18140` | `GPIO1` (`32..63`) | ✅ `GPIO 40` Power Button (`armada_xp_gpio_soc.c`) | Rear power button (active-low input) |
| `+0x20000` | `MPIC` | ✅ **Full 116-IRQ MPIC + Doorbell IPIs (`armada_xp_mpic.c`)** | Multi-Processor Interrupt Controller (IRQ 43 UART2, IRQ 55 mvSata, Core 0 ↔ Cores 1–3 IPIs) |
| `+0x20080` | `MBus` | ✅ **Live Dynamic `0xD0000000 ↔ 0xF1000000` Remap (`armada_xp_mbus.c`)** | Internal Register Base Address remapping during U-Boot/VxWorks/Linux boot |
| `+0x20300` | `Global Timers` | ✅ Monotonic counter + Timer0 (`armada_xp_timers.c`) | 25 MHz fabric tick & watchdog |
| `+0x60800` | `mvXor` | ✅ **Hardware XOR DMA + EOC IRQ (`armada_xp_mvxor.c`)** | Offloads pure-XOR `HStripe`/`DRStripe` RDP parity calculations |
| `+0xA0000` | `mvSata` | ✅ **Block-Backed 32B `CRQB` → 16B `ePRD` → 8B `CRPB` DMA (`armada_xp_mvsata.c`)** | Integrated SATA + Port Multiplier bay controller (`pmPort 0..4`, MPIC IRQ 55) |

### Generating the Upstream QEMU C Preservation Kit from Any `.tdf`
```bash
# 1. Demo the live Dual-CPU ARM32 MMIO <-> MSP430F2252 bridge:
python emulation/tier4_armada_xp.py demo-bridge

# 2. Extract VXI2 (VxWorks 6.8 ELF), RTPI (runesa.vxe), LXKI.zImage (Linux 3.2.96),
#    LXFS.jffs2, armada_xp_memory_map.json, and drobo_armada_xp_board.c:
python emulation/tier4_armada_xp.py extract-boot-kit \
  devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf \
  --out-dir ./tier4_boot_kit
```
Inside `./tier4_boot_kit/`:
- **`emulation/qemu/hw/arm/`** contains our full **10-driver QEMU `9.2.0` Multi-SoC suite** (`drobo_armada_xp.c` registering `-M drobo-armada-xp`, `-M drobo-armada-xp-amp`, `-M drobo-armada-385`, and `-M drobo-kirkwood`, plus `armada_xp_mbus.c`, `armada_xp_mpic.c`, `armada_xp_timers.c`, `armada_xp_spi.c`, `armada_xp_twsi.c`, `armada_xp_gpio_soc.c`, `armada_xp_pcie_usb3380.c`, `armada_xp_mvxor.c`, and block-backed `armada_xp_mvsata.c`).
- **`emulation/qemu/run_tier4_qemu.py`** provides a turnkey one-command launcher (`linux`, `vxworks`, `uboot`, `verify-all`) supporting native Linux, WSL2, and Docker builds!
- **`armada_xp_memory_map.json`** provides a machine-readable hardware map ready to import into Ghidra, QEMU, or Unicorn scripts.
- **Optional Live ARM32 `SVC` + MMIO Execution (`pip install unicorn`):** `emulation/vxworks_emu.py`'s `run_vxworks_syscall_smoke()` and `emulation/tier4_armada_xp.py`'s `run_arm32_mmio_smoke()` execute real ARM32 machine code directly on `ArmadaXpMmioBus`, intercepting VxWorks RTP `SVC #0x1a52` (`InLabMode`) and forwarding real ARM32 `STR` stores to `0xF1012200` straight into the emulated TI MSP430F2252 CPU!

---

## 4. Live Upstream QEMU `9.2.0` Real-Firmware Boot Proofs (Verified on Unmodified Stock Binaries)

Compiled directly into upstream QEMU `v9.2.0` (`qemu-system-arm`), our 10-driver suite boots **all three unmodified Drobo firmware stages live**:

| Firmware Stage | Model(s) Live-Verified | QEMU Machine & Flags | Live Milestone Achieved |
|---|---|---|---|
| **Linux `3.2.96-3` (`LXKI.zImage`) + `LXFS.jffs2`** | **Drobo 5N (`4.2.1`)** | `-M drobo-armada-xp-amp -m 2048M -drive if=pflash,format=raw,file=nor64m.bin` | Zero panics/oopses; probes `cfi_flash_0` `64 MiB` NOR (`0xD8000000`), initializes `SHARED_MEM` (`0x7BFFC000`) & `dri_dnas_scsi_init`, mounts stock `LXFS.jffs2`, and drops to **live `/ #` BusyBox root shell** (`nasd_version=114093.10`, `samba_version=4.4.16`)! |
| **U-Boot `2009.08` (`UBSW.bin`, `shockwave-uboot-2.18`) + Live MSP430 PMU** | **Drobo 5N** | `-M drobo-armada-xp -m 512M -serial tcp:127.0.0.1:4302` (`pmu_uart2_bridge.py`) | Probes `512 MB` DDR3, `64 MB` CFI NOR, Macronix `MX25L12805D` (`16 MiB` SPI NOR), `USB 0/1/2 EHCI 1.00`, AND executes **live ARMv7 ↔ TI MSP430F2252 dual-CPU `UART2`**: `pmuCmd: "V" --> "1.0.0x307C"`, `pmuCmd: "Y" --> "0x0180,0:00.00,0,0,0"` (`0` `FCTL3` flash unlocks)! |
| **Wind River VxWorks `6.8` (`VXI2.bin`)** | **Drobo 5N (`Shockwave 1.0`), Drobo 5N2 (`Baymax 1.0`), Drobo 5D (`Bumblebee 1.0`)** | `-M drobo-armada-xp -m 512M` (`1024M` on 5D) + AMP bootline @ `0x00001100` (`:mstr:cpus=1:mem=0x20000000`) | Passes PJ4B CP15, coherency barrier (`0xD0021020` bit 8), ARMv7 MMU enable (`0x1fe70000`), `esaXORSystemInit`, `VxBus`, `UART2 @ 38.4K`, `5-Slot I2C`, `10,603` standalone symbols, full **VxWorks `6.8` (`WIND version 2.13`) ASCII Banner**, and Drobo `kCmdInit` + `diskCmdRegister`! |

Run the entire automated 3-stage verification suite in one command:
```bash
python emulation/qemu/run_tier4_qemu.py verify-all
```
