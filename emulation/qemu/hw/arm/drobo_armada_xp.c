/*
 * OpenDroboProject Tier 4 QEMU Machine: `drobo-armada-xp` (Drobo 5N / 5N2 / 5D — MV78460)
 *
 * Wires ALL 5 custom Marvell Armada XP QOM peripheral drivers (`armada_xp_mpic.c`,
 * `armada_xp_timers.c`, `armada_xp_twsi.c`, `armada_xp_gpio_soc.c`, `armada_xp_mvsata.c`)
 * plus 16550A `UART0` (console -> serial0) and `UART2` (TI MSP430 PMU -> serial1,
 * bridged live to `emulation/qemu/pmu_uart2_bridge.py` -> Tier 1 `msp430_sim.py`!).
 *
 * Usage:
 *   qemu-system-arm -M drobo-armada-xp -m 512M -nographic \
 *     -kernel VXI2.bin \
 *     -serial mon:stdio \
 *     -serial tcp:127.0.0.1:4302
 */

#include "qemu/osdep.h"
#include "qapi/error.h"
#include "hw/arm/boot.h"
#include "hw/arm/drobo_armada_xp.h"
#include "hw/boards.h"
#include "hw/char/serial-mm.h"
#include "hw/misc/unimp.h"
#include "hw/qdev-properties.h"
#include "sysemu/sysemu.h"
#include "target/arm/cpu.h"

static struct arm_boot_info drobo_axp_binfo;

static void drobo_armada_xp_init(MachineState *machine)
{
    MemoryRegion *sysmem = get_system_memory();
    Object *cpuobj = object_new(machine->cpu_type);
    ARMCPU *cpu = ARM_CPU(cpuobj);
    qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);

    /* Main DDR3 RAM at 0x00000000 (512 MiB on 5D, 1 GiB on 5N/5N2) */
    memory_region_add_subregion(sysmem, 0x00000000, machine->ram);

    /* 1. Marvell Armada XP MPIC Interrupt Controller + SHMQueue Doorbells */
    DeviceState *mpic = qdev_new(TYPE_ARMADA_XP_MPIC);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mpic), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(mpic), 0, DROBO_AXP_REGS_BASE + DROBO_AXP_MPIC_MAIN_OFF);
    sysbus_mmio_map(SYS_BUS_DEVICE(mpic), 1, DROBO_AXP_REGS_BASE + DROBO_AXP_MPIC_CPU_OFF);
    sysbus_connect_irq(SYS_BUS_DEVICE(mpic), 0, qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_IRQ));

    /* 2. Global (0xD0020300) & Local (0xD0021040) 25 MHz Timers */
    DeviceState *timers = qdev_new(TYPE_ARMADA_XP_TIMERS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(timers), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(timers), 0, DROBO_AXP_REGS_BASE + DROBO_AXP_TIMERS_OFF);
    sysbus_mmio_map(SYS_BUS_DEVICE(timers), 1, DROBO_AXP_REGS_BASE + DROBO_AXP_LOCAL_TMR_OFF);
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TIMER0));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 1, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TIMER1));

    /* 3. TWSI0 (PCA9555 @ 0x21 Bay LEDs) & TWSI1 (PCA9555 @ 0x20 Blue LEDs) */
    DeviceState *twsi0 = qdev_new(TYPE_ARMADA_XP_TWSI);
    qdev_prop_set_uint32(twsi0, "pca-addr", 0x21);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(twsi0), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(twsi0), 0, DROBO_AXP_REGS_BASE + DROBO_AXP_TWSI0_OFF);
    sysbus_connect_irq(SYS_BUS_DEVICE(twsi0), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TWSI0));

    DeviceState *twsi1 = qdev_new(TYPE_ARMADA_XP_TWSI);
    qdev_prop_set_uint32(twsi1, "pca-addr", 0x20);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(twsi1), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(twsi1), 0, DROBO_AXP_REGS_BASE + DROBO_AXP_TWSI1_OFF);
    sysbus_connect_irq(SYS_BUS_DEVICE(twsi1), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TWSI1));

    /* 4. SoC Misc / GPIO0-1 / Sample-at-Reset / MV78460 DevID / DDR3 / CPU Fabric */
    DeviceState *soc = qdev_new(TYPE_ARMADA_XP_GPIO_SOC);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(soc), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(soc), 0, DROBO_AXP_REGS_BASE + DROBO_AXP_SOC_MISC_OFF);
    sysbus_mmio_map(SYS_BUS_DEVICE(soc), 1, DROBO_AXP_REGS_BASE + DROBO_AXP_SDRAM_OFF);
    sysbus_mmio_map(SYS_BUS_DEVICE(soc), 2, DROBO_AXP_REGS_BASE + DROBO_AXP_CPU_FABRIC_OFF);

    /* 5. Marvell Integrated SATA / EDMA (0xD00A0000) */
    DeviceState *sata = qdev_new(TYPE_ARMADA_XP_MVSATA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(sata), &error_fatal);
    sysbus_mmio_map(SYS_BUS_DEVICE(sata), 0, DROBO_AXP_REGS_BASE + DROBO_AXP_MVSATA_OFF);
    sysbus_connect_irq(SYS_BUS_DEVICE(sata), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_MVSATA));

    /* 6. 16550A UART0 (Console -> serial0) & UART2 (MSP430 PMU -> serial1!) */
    serial_mm_init(sysmem, DROBO_AXP_REGS_BASE + DROBO_AXP_UART0_OFF, 2,
                   qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART0),
                   115200, serial_hd(0), DEVICE_LITTLE_ENDIAN);
    serial_mm_init(sysmem, DROBO_AXP_REGS_BASE + DROBO_AXP_UART2_OFF, 2,
                   qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART2),
                   19200, serial_hd(1), DEVICE_LITTLE_ENDIAN);

    /* Track any remaining unmodeled PCIe / USB / GbE accesses cleanly */
    create_unimplemented_device("armada-xp.pcie0", DROBO_AXP_REGS_BASE + 0x40000, 0x2000);
    create_unimplemented_device("armada-xp.gbe",   DROBO_AXP_REGS_BASE + 0x70000, 0x8000);

    /* Boot extracted `VXI2.bin` (VxWorks 6.8 ELF32 @ 0x01000000) or `LXKI.zImage` */
    drobo_axp_binfo.ram_size = machine->ram_size;
    drobo_axp_binfo.board_id = 0x00000BC0; /* Marvell Armada XP DB-78460 */
    drobo_axp_binfo.loader_start = 0x00000000;
    arm_load_kernel(cpu, machine, &drobo_axp_binfo);
}

static void drobo_armada_xp_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo 5N / 5N2 / 5D (Marvell Armada XP MV78460 — OpenDrobo Tier 4)";
    mc->init = drobo_armada_xp_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-axp.ram";
}

DEFINE_MACHINE("drobo-armada-xp", drobo_armada_xp_machine_init)
