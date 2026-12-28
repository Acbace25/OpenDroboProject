/*
 * OpenDroboProject — Multi-SoC Marvell Drobo QEMU Board & Drivers
 *   - `-M drobo-armada-xp`     (MV78460: 5N, 5N2, 5D, 5D3, 8N, B820n)
 *   - `-M drobo-armada-xp-amp` (MV78460 Dual-OS AMP: 1 GiB RAM, 4 CPUs, Core 0 VXI2 + Core 1-3 LXKI + SHMQueue)
 *   - `-M drobo-armada-385`    (88F6820: Mini, 5C, Gen3, 8D, B810n, B810i)
 *   - `-M drobo-kirkwood`      (88F6281/88F5182: FS, ProFS, B800fs, B800i, Pro, S, Gen2, DroboShare)
 *
 * Register bases & offsets reverse-engineered directly from Drobo 5N 4.2.1 `VXI2`
 * (Wind River VxWorks 6.8 ELF32, 27,921 symbols: `sysHwInit`, `vxbArmadaXpIntCtlr*`,
 * `mvCntmr*`, `mvTwsi*`, `mvGpp*`, `mvSata*`, `shmDoorbellISR`, `sysPmuInit`),
 * `UBSW.bin` (`DB-78460-BP` `arch_number = 3036 / 0x0BDC`), and Drobo 5D 4.2.3
 * (`usbPlxTcdCore.c` PLX USB3380 + `78X60PCIeChipsetInterface.c` Intel DSL3510L).
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#ifndef HW_ARM_DROBO_ARMADA_XP_H
#define HW_ARM_DROBO_ARMADA_XP_H

#include "hw/sysbus.h"

#define DROBO_AXP_MAX_CPUS         4

/* Verified internal register bases (dynamic remap supported via +0x20080!) */
#define DROBO_AXP_REGS_BASE        0xD0000000U /* Armada XP / 385 Boot & VxWorks base */
#define DROBO_AXP_LINUX_REGS_BASE  0xF1000000U /* Linux / Kirkwood remapped base */
#define DROBO_AXP_REGS_SIZE        0x00100000U /* 1 MiB internal register container */

/* External MMIO windows */
#define DROBO_AXP_SHM_BASE         0x1F000000U /* 16 MiB mv_sh_mem SHMQueue AMP ring window */
#define DROBO_AXP_SHM_SIZE         0x01000000U
#define DROBO_AXP_PLX_BAR0_BASE    0xE0000000U /* 5D PLX USB3380 PCIe BAR0 MMIO window */
#define DROBO_AXP_PLX_BAR0_SIZE    0x00010000U
#define DROBO_AXP_NOR_BASE         0xD8000000U /* 64 MiB Parallel NOR / MTD flash window (Armada XP/385) */
#define DROBO_MV78200_NOR_BASE     0xF8000000U /* 64 MiB Spansion S29GL512P CFI NOR (MV78200 B800fs/ProFS/Pro/B800i) */
#define DROBO_AXP_NOR_SIZE         0x04000000U

/* Internal register offsets inside the 1 MiB container */
#define DROBO_AXP_SDRAM_OFF        0x00001400U /* DDR3 controller (0x01400..0x015FF) */
#define DROBO_AXP_SPI0_OFF         0x00010600U /* Marvell SPI0 NOR Flash Controller (UBSW/Env) */
#define DROBO_AXP_TWSI0_OFF        0x00011000U /* I2C0 -> PCA9555 @ 0x21 (5 Bay R/G + PWR LED) */
#define DROBO_AXP_TWSI1_OFF        0x00011100U /* I2C1 -> PCA9555 @ 0x20 (10 Blue LEDs) */
#define DROBO_AXP_UART0_OFF        0x00012000U /* 16550A Debug / VxWorks Console (JP3, 115200 8N1) */
#define DROBO_AXP_UART1_OFF        0x00012100U /* 16550A Stock Linux 3.2.96 Console (JP2, 115200 8N1) */
#define DROBO_AXP_UART2_OFF        0x00012200U /* 16550A -> TI MSP430F2252/F2272 PMU (19200/38400 8N1) */
#define DROBO_AXP_SOC_MISC_OFF     0x00018000U /* MPP, GPIO0 (0x100), GPIO1 (0x140), SAR/DevID (0x200) */
#define DROBO_AXP_MBUS_OFF         0x00020000U /* MBus Windows + Dynamic Remap (+0x20080) */
#define DROBO_AXP_CPU_FABRIC_OFF   0x00020200U /* CPU Control / Coherency (0x20200..0x202FF) */
#define DROBO_AXP_TIMERS_OFF       0x00020300U /* Global Timers (mvCntmrRead/Load) */
#define DROBO_AXP_MPIC_MAIN_OFF    0x00020A00U /* MPIC Main Interrupt Controller */
#define DROBO_AXP_LOCAL_TMR_OFF    0x00021040U /* Per-CPU Local Timers (vxCntmrIntCtrlInit) */
#define DROBO_AXP_MPIC_CPU_OFF     0x00021800U /* Per-CPU MPIC + SHMQueue Doorbell (0x70/0x78/0x7C) */
#define DROBO_AXP_PCIE0_OFF        0x00040000U /* PCIe0 Root Complex (5D PLX USB3380 + DSL3510L TB) */
#define DROBO_AXP_USB0_OFF         0x00050100U /* Marvell EHCI0 USB 2.0 Host (Apacer eUSB DOM /bd0) */
#define DROBO_AXP_MVXOR_OFF        0x00060000U /* Marvell Hardware XOR / RAID-5 DMA Engine */
#define DROBO_AXP_GBE0_OFF         0x00070000U /* Marvell mvneta GbE0 (eth0) */
#define DROBO_AXP_GBE1_OFF         0x00074000U /* Marvell mvneta GbE1 (eth1, 5N2 dual-GbE) */
#define DROBO_AXP_MVSATA_OFF       0x000A0000U /* Marvell Integrated SATA / EDMA */

/* Standard Armada XP MV78460 MPIC IRQ lines */
#define DROBO_AXP_IRQ_LOCAL_TIMER0 5
#define DROBO_AXP_IRQ_GBE0         8
#define DROBO_AXP_IRQ_GBE1         10
#define DROBO_AXP_IRQ_SPI0         30
#define DROBO_AXP_IRQ_TWSI0        31
#define DROBO_AXP_IRQ_TWSI1        32
#define DROBO_AXP_IRQ_TIMER0       37
#define DROBO_AXP_IRQ_TIMER1       38
#define DROBO_AXP_IRQ_UART0        41
#define DROBO_AXP_IRQ_UART1        42
#define DROBO_AXP_IRQ_UART2        43
#define DROBO_AXP_IRQ_USB0         45
#define DROBO_AXP_IRQ_MVXOR0       51
#define DROBO_AXP_IRQ_MVSATA       55
#define DROBO_AXP_IRQ_PCIE0        58
#define DROBO_AXP_MPIC_NUM_IRQS    116

/* Marvell MV78200 / MV78100 (Discovery Innovation) PIC IRQ lines (verified in B800fs vmlinux & VXIM) */
#define DROBO_MV78200_IRQ_MVXOR0   5
#define DROBO_MV78200_IRQ_UART0    12
#define DROBO_MV78200_IRQ_UART1    13
#define DROBO_MV78200_IRQ_UART2    14
#define DROBO_MV78200_IRQ_USB0     16
#define DROBO_MV78200_IRQ_TWSI0    22
#define DROBO_MV78200_IRQ_TWSI1    23
#define DROBO_MV78200_IRQ_PCIE0    32
#define DROBO_MV78200_IRQ_PCIE1    36
#define DROBO_MV78200_IRQ_GBE0     40
#define DROBO_MV78200_IRQ_GBE1     41
#define DROBO_MV78200_IRQ_MVSATA   54
#define DROBO_MV78200_IRQ_TIMER0   96 /* Bridge Cause bit 1 -> Main Low IRQ 1 */
#define DROBO_MV78200_IRQ_TIMER1   97 /* Bridge Cause bit 2 -> Main Low IRQ 1 */

/* Real board_id values verified from Drobo U-Boot binaries & live bdinfo captures */
#define DROBO_BOARD_ID_ARMADA_XP   0x00000BDCU /* 3036 = Marvell DB-78460-BP (UBSW/UBBB/UBWH) */
#define DROBO_BOARD_ID_ARMADA_385  0x00000C85U
#define DROBO_BOARD_ID_KIRKWOOD    0x00000690U
#define DROBO_BOARD_ID_MV78200     0x00000210U /* 528 = Marvell DB-MV78200-A-BP (live B800fs U-Boot 1.1.4 bdinfo) */

#define TYPE_ARMADA_XP_MBUS        "armada-xp-mbus"
#define TYPE_ARMADA_XP_MPIC        "armada-xp-mpic"
#define TYPE_ARMADA_XP_TIMERS      "armada-xp-timers"
#define TYPE_ARMADA_XP_TWSI        "armada-xp-twsi"
#define TYPE_ARMADA_XP_GPIO_SOC    "armada-xp-gpio-soc"
#define TYPE_ARMADA_XP_MVXOR       "armada-xp-mvxor"
#define TYPE_ARMADA_XP_MVSATA      "armada-xp-mvsata"
#define TYPE_ARMADA_XP_SPI         "armada-xp-spi"
#define TYPE_ARMADA_XP_PCIE_USB3380 "armada-xp-pcie-usb3380"
#define TYPE_ARMADA_XP_MVNETA      "armada-xp-mvneta"
#define TYPE_MV78200_PIC           "mv78200-pic"

void armada_xp_mbus_attach_container(DeviceState *dev, MemoryRegion *container,
                                     hwaddr initial_base);

#endif /* HW_ARM_DROBO_ARMADA_XP_H */
