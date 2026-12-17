/*
 * OpenDroboProject — Marvell Armada XP (MV78460) Drobo 5N/5N2/5D QEMU Board & Drivers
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

/* Verified VxWorks 6.8 internal register base (`sysHwInit @ 0x01069f70`) */
#define DROBO_AXP_REGS_BASE        0xD0000000U
#define DROBO_AXP_SDRAM_OFF        0x00001400U /* DDR3 controller (0xD0001400..0xD00015FF) */
#define DROBO_AXP_TWSI0_OFF        0x00011000U /* I2C0 -> PCA9555 @ 0x21 (5 Bay R/G + PWR LED) */
#define DROBO_AXP_TWSI1_OFF        0x00011100U /* I2C1 -> PCA9555 @ 0x20 (10 Blue LEDs) */
#define DROBO_AXP_UART0_OFF        0x00012000U /* 16550A Debug Console (115200 8N1) */
#define DROBO_AXP_UART1_OFF        0x00012100U /* 16550A Aux */
#define DROBO_AXP_UART2_OFF        0x00012200U /* 16550A -> TI MSP430F2252 PMU (19200 8N1) */
#define DROBO_AXP_SOC_MISC_OFF     0x00018000U /* MPP, GPIO0 (0x100), GPIO1 (0x140), SAR/DevID (0x200) */
#define DROBO_AXP_CPU_FABRIC_OFF   0x00020200U /* CPU Control / Coherency (0xD0020200..0xD00202FF) */
#define DROBO_AXP_TIMERS_OFF       0x00020300U /* Global Timers (mvCntmrRead/Load) */
#define DROBO_AXP_MPIC_MAIN_OFF    0x00020A00U /* MPIC Main Interrupt Controller */
#define DROBO_AXP_LOCAL_TMR_OFF    0x00021040U /* Per-CPU Local Timers (vxCntmrIntCtrlInit) */
#define DROBO_AXP_MPIC_CPU_OFF     0x00021800U /* Per-CPU MPIC + SHMQueue Doorbell (0x78/0x7C) */
#define DROBO_AXP_MVSATA_OFF       0x000A0000U /* Marvell Integrated SATA / EDMA */

/* Standard Armada XP MV78460 MPIC IRQ lines */
#define DROBO_AXP_IRQ_TWSI0        31
#define DROBO_AXP_IRQ_TWSI1        32
#define DROBO_AXP_IRQ_TIMER0       37
#define DROBO_AXP_IRQ_TIMER1       38
#define DROBO_AXP_IRQ_UART0        41
#define DROBO_AXP_IRQ_UART1        42
#define DROBO_AXP_IRQ_UART2        43
#define DROBO_AXP_IRQ_MVSATA       55
#define DROBO_AXP_MPIC_NUM_IRQS    116

#define TYPE_ARMADA_XP_MPIC        "armada-xp-mpic"
#define TYPE_ARMADA_XP_TIMERS      "armada-xp-timers"
#define TYPE_ARMADA_XP_TWSI        "armada-xp-twsi"
#define TYPE_ARMADA_XP_GPIO_SOC    "armada-xp-gpio-soc"
#define TYPE_ARMADA_XP_MVSATA      "armada-xp-mvsata"

#endif /* HW_ARM_DROBO_ARMADA_XP_H */
