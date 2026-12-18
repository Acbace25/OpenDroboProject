/*
 * OpenDroboProject Tier 4 QEMU Multi-SoC Drobo Boards:
 *   1. `-M drobo-armada-xp`  — Drobo 5N / 5N2 / 5D / 5D3 / 8N / B820n (MV78460, 0xD0000000 <-> 0xF1000000)
 *   2. `-M drobo-armada-385` — Drobo Mini / 5C / Gen3 / 8D / B810n / B810i (88F6820, 0xD0000000 <-> 0xF1000000)
 *   3. `-M drobo-kirkwood`   — Drobo FS / ProFS / B800fs / B800i / Pro / S / Gen2 / DroboShare (88F6281/5182, 0xF1000000)
 *
 * ALL 7 custom Marvell QOM peripheral drivers (`armada_xp_mbus.c`, `armada_xp_mpic.c`,
 * `armada_xp_timers.c`, `armada_xp_twsi.c`, `armada_xp_gpio_soc.c`, `armada_xp_mvxor.c`,
 * `armada_xp_mvsata.c`) + 16550A `UART0`/`UART2` live inside a single parent `internal_regs`
 * container so writing `+0x20080` (`INTER_REGS_BASE`) dynamically remaps the entire 1 MiB
 * MMIO space live between `0xD0000000` (U-Boot / VxWorks) and `0xF1000000` (Linux)!
 *
 * Usage:
 *   qemu-system-arm -M drobo-armada-xp -m 512M -nographic \
 *     -kernel VXI2.bin -serial mon:stdio -serial tcp:127.0.0.1:4302
 */

#include "qemu/osdep.h"
#include "qemu/units.h"
#include "qapi/error.h"
#include "hw/arm/boot.h"
#include "hw/arm/drobo_armada_xp.h"
#include "hw/boards.h"
#include "hw/char/serial-mm.h"
#include "hw/misc/unimp.h"
#include "hw/qdev-properties.h"
#include "sysemu/sysemu.h"
#include "target/arm/cpu.h"

static struct arm_boot_info drobo_binfo;

static void drobo_marvell_board_init(MachineState *machine, hwaddr regs_base,
                                     uint32_t board_id, uint32_t soc_dev_id,
                                     bool has_uart2_pmu)
{
    MemoryRegion *sysmem = get_system_memory();
    Object *cpuobj = object_new(machine->cpu_type);
    ARMCPU *cpu = ARM_CPU(cpuobj);
    qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);

    /* Main DDR RAM at 0x00000000 */
    memory_region_add_subregion(sysmem, 0x00000000, machine->ram);

    /* Parent 1 MiB internal-register container (live-remappable via MBus +0x20080!) */
    MemoryRegion *regs = g_new(MemoryRegion, 1);
    memory_region_init(regs, OBJECT(machine), "drobo.internal-regs", DROBO_AXP_REGS_SIZE);
    memory_region_add_subregion(sysmem, regs_base, regs);

    /* 1. Marvell MBus Address Decoding Windows + Dynamic +0x20080 Remap */
    DeviceState *mbus = qdev_new(TYPE_ARMADA_XP_MBUS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mbus), &error_fatal);
    armada_xp_mbus_attach_container(mbus, regs, regs_base);
    memory_region_add_subregion(regs, DROBO_AXP_MBUS_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mbus), 0));

    /* 2. Marvell MPIC Interrupt Controller (+0x20A00 Main, +0x21800 Per-CPU & SHMQueue Doorbell) */
    DeviceState *mpic = qdev_new(TYPE_ARMADA_XP_MPIC);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mpic), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MPIC_MAIN_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mpic), 0));
    memory_region_add_subregion(regs, DROBO_AXP_MPIC_CPU_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mpic), 1));
    sysbus_connect_irq(SYS_BUS_DEVICE(mpic), 0, qdev_get_gpio_in(DEVICE(cpu), ARM_CPU_IRQ));

    /* 3. Global (+0x20300) & Local (+0x21040) 25 MHz Timers */
    DeviceState *timers = qdev_new(TYPE_ARMADA_XP_TIMERS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(timers), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_TIMERS_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(timers), 0));
    memory_region_add_subregion(regs, DROBO_AXP_LOCAL_TMR_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(timers), 1));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TIMER0));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 1, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TIMER1));

    /* 4. TWSI0 (PCA9555 @ 0x21 Bay LEDs) & TWSI1 (PCA9555 @ 0x20 Blue LEDs) */
    DeviceState *twsi0 = qdev_new(TYPE_ARMADA_XP_TWSI);
    qdev_prop_set_uint32(twsi0, "pca-addr", 0x21);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(twsi0), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_TWSI0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(twsi0), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(twsi0), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TWSI0));

    DeviceState *twsi1 = qdev_new(TYPE_ARMADA_XP_TWSI);
    qdev_prop_set_uint32(twsi1, "pca-addr", 0x20);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(twsi1), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_TWSI1_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(twsi1), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(twsi1), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TWSI1));

    /* 5. SoC Misc / GPIO0-1 / Sample-at-Reset / DevID / DDR3 / CPU Fabric */
    DeviceState *soc = qdev_new(TYPE_ARMADA_XP_GPIO_SOC);
    qdev_prop_set_uint32(soc, "dev-id", soc_dev_id);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(soc), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_SOC_MISC_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 0));
    memory_region_add_subregion(regs, DROBO_AXP_SDRAM_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 1));
    memory_region_add_subregion(regs, DROBO_AXP_CPU_FABRIC_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 2));

    /* 6. Marvell Hardware XOR Engine (+0x60000) & Integrated SATA / EDMA (+0xA0000) */
    DeviceState *mvxor = qdev_new(TYPE_ARMADA_XP_MVXOR);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mvxor), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MVXOR_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mvxor), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(mvxor), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_MVXOR0));

    DeviceState *sata = qdev_new(TYPE_ARMADA_XP_MVSATA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(sata), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MVSATA_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(sata), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(sata), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_MVSATA));

    /* 7. 16550A UART0 (Console -> serial0) & UART2 (MSP430 PMU -> serial1!) inside container */
    serial_mm_init(regs, DROBO_AXP_UART0_OFF, 2,
                   qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART0),
                   115200, serial_hd(0), DEVICE_LITTLE_ENDIAN);
    if (has_uart2_pmu) {
        serial_mm_init(regs, DROBO_AXP_UART2_OFF, 2,
                       qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART2),
                       19200, serial_hd(1), DEVICE_LITTLE_ENDIAN);
    }

    /* Boot extracted `VXI2.bin` (VxWorks 6.8 ELF32) or `LXKI.zImage` */
    drobo_binfo.ram_size = machine->ram_size;
    drobo_binfo.board_id = board_id;
    drobo_binfo.loader_start = 0x00000000;
    arm_load_kernel(cpu, machine, &drobo_binfo);
}

static void drobo_armada_xp_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_REGS_BASE, 0x00000BC0, 0x7846, true);
}

static void drobo_armada_385_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_REGS_BASE, 0x00000C85, 0x6820, true);
}

static void drobo_kirkwood_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_LINUX_REGS_BASE, 0x00000690, 0x6281, false);
}

static void drobo_armada_xp_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo 5N / 5N2 / 5D / 5D3 / 8N / B820n (Marvell Armada XP MV78460 — OpenDrobo Tier 4)";
    mc->init = drobo_armada_xp_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-axp.ram";
}

static void drobo_armada_385_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo Mini / 5C / Gen3 / 8D / B810n / B810i (Marvell Armada 370/385 — OpenDrobo Tier 4)";
    mc->init = drobo_armada_385_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-a385.ram";
}

static void drobo_kirkwood_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo FS / ProFS / B800fs / B800i / Pro / S / Gen2 / DroboShare (Marvell Kirkwood/Orion)";
    mc->init = drobo_kirkwood_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("arm926");
    mc->default_ram_size = 256 * MiB;
    mc->default_ram_id = "drobo-kw.ram";
}

DEFINE_MACHINE("drobo-armada-xp", drobo_armada_xp_machine_init)
DEFINE_MACHINE("drobo-armada-385", drobo_armada_385_machine_init)
DEFINE_MACHINE("drobo-kirkwood", drobo_kirkwood_machine_init)
