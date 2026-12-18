/*
 * OpenDroboProject — Multi-SoC Marvell Drobo QEMU Board & Drivers
 *   - `-M drobo-armada-xp`  (MV78460: 5N, 5N2, 5D, 5D3, 8N, B820n)
 *   - `-M drobo-armada-385` (88F6820: Mini, 5C, Gen3, 8D, B810n, B810i)
 *   - `-M drobo-kirkwood`   (88F6281/88F5182: FS, ProFS, B800fs, B800i, Pro, S, Gen2, DroboShare)
 *
 * Register bases & offsets reverse-engineered directly from Drobo 5N 4.2.1 `VXI2`
 * (Wind River VxWorks 6.8 ELF32, 27,921 symbols: `sysHwInit`, `vxbArmadaXpIntCtlr*`,
 * `mvCntmr*`, `mvTwsi*`, `mvGpp*`, `mvSata*`, `shmDoorbellISR`, `sysPmuInit`).
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#ifndef HW_ARM_DROBO_ARMADA_XP_H
#define HW_ARM_DROBO_ARMADA_XP_H

#include "hw/sysbus.h"

/* Verified internal register bases (dynamic remap supported via +0x20080!) */
#define DROBO_AXP_REGS_BASE        0xD0000000U /* Armada XP / 385 Boot & VxWorks base */
#define DROBO_AXP_LINUX_REGS_BASE  0xF1000000U /* Linux / Kirkwood remapped base */
#define DROBO_AXP_REGS_SIZE        0x00100000U /* 1 MiB internal register container */

#define DROBO_AXP_SDRAM_OFF        0x00001400U /* DDR3 controller (0x01400..0x015FF) */
#define DROBO_AXP_TWSI0_OFF        0x00011000U /* I2C0 -> PCA9555 @ 0x21 (5 Bay R/G + PWR LED) */
#define DROBO_AXP_TWSI1_OFF        0x00011100U /* I2C1 -> PCA9555 @ 0x20 (10 Blue LEDs) */
#define DROBO_AXP_UART0_OFF        0x00012000U /* 16550A Debug Console (115200 8N1) */
#define DROBO_AXP_UART1_OFF        0x00012100U /* 16550A Aux */
#define DROBO_AXP_UART2_OFF        0x00012200U /* 16550A -> TI MSP430F2252/F2272 PMU (19200 8N1) */
#define DROBO_AXP_SOC_MISC_OFF     0x00018000U /* MPP, GPIO0 (0x100), GPIO1 (0x140), SAR/DevID (0x200) */
#define DROBO_AXP_MBUS_OFF         0x00020000U /* MBus Windows + Dynamic Remap (+0x20080) */
#define DROBO_AXP_CPU_FABRIC_OFF   0x00020200U /* CPU Control / Coherency (0x20200..0x202FF) */
#define DROBO_AXP_TIMERS_OFF       0x00020300U /* Global Timers (mvCntmrRead/Load) */
#define DROBO_AXP_MPIC_MAIN_OFF    0x00020A00U /* MPIC Main Interrupt Controller */
#define DROBO_AXP_LOCAL_TMR_OFF    0x00021040U /* Per-CPU Local Timers (vxCntmrIntCtrlInit) */
#define DROBO_AXP_MPIC_CPU_OFF     0x00021800U /* Per-CPU MPIC + SHMQueue Doorbell (0x78/0x7C) */
#define DROBO_AXP_MVXOR_OFF        0x00060000U /* Marvell Hardware XOR / RAID-5 DMA Engine */
#define DROBO_AXP_MVSATA_OFF       0x000A0000U /* Marvell Integrated SATA / EDMA */

/* Standard Armada XP MV78460 MPIC IRQ lines */
#define DROBO_AXP_IRQ_TWSI0        31
#define DROBO_AXP_IRQ_TWSI1        32
#define DROBO_AXP_IRQ_TIMER0       37
#define DROBO_AXP_IRQ_TIMER1       38
#define DROBO_AXP_IRQ_UART0        41
#define DROBO_AXP_IRQ_UART1        42
#define DROBO_AXP_IRQ_UART2        43
#define DROBO_AXP_IRQ_MVXOR0       51
#define DROBO_AXP_IRQ_MVSATA       55
#define DROBO_AXP_MPIC_NUM_IRQS    116

#define TYPE_ARMADA_XP_MBUS        "armada-xp-mbus"
#define TYPE_ARMADA_XP_MPIC        "armada-xp-mpic"
#define TYPE_ARMADA_XP_TIMERS      "armada-xp-timers"
#define TYPE_ARMADA_XP_TWSI        "armada-xp-twsi"
#define TYPE_ARMADA_XP_GPIO_SOC    "armada-xp-gpio-soc"
#define TYPE_ARMADA_XP_MVXOR       "armada-xp-mvxor"
#define TYPE_ARMADA_XP_MVSATA      "armada-xp-mvsata"

void armada_xp_mbus_attach_container(DeviceState *dev, MemoryRegion *container,
                                     hwaddr initial_base);

#endif /* HW_ARM_DROBO_ARMADA_XP_H */
