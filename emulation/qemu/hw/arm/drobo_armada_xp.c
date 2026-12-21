/*
 * OpenDroboProject Tier 4 QEMU Multi-SoC Drobo Boards:
 *   1. `-M drobo-armada-xp`     — Drobo 5N / 5N2 / 5D / 5D3 (MV78460, 0xD0000000 <-> 0xF1000000, -smp 1..4)
 *   2. `-M drobo-armada-xp-amp` — Drobo 5N / 5N2 Dual-OS AMP (1 GiB RAM, 4 CPUs, Core 0 VXI2 + Core 1-3 LXKI + SHMQueue)
 *   3. `-M drobo-armada-385`    — Drobo Mini / 5C / Gen3 / 8D / B810n / B810i (88F6820, 0xD0000000 <-> 0xF1000000)
 *   4. `-M drobo-kirkwood`      — Drobo FS / ProFS / B800fs / B800i / Pro / S / Gen2 / DroboShare (88F6281/5182, 0xF1000000)
 *
 * ALL 9 custom Marvell QOM peripheral drivers + 3x 16550A UARTs (`UART0` VxWorks/U-Boot,
 * `UART1` Linux, `UART2` TI MSP430 PMU) + Marvell EHCI0 USB 2.0 Host (Apacer eUSB DOM `/bd0`)
 * live inside a single parent `internal_regs` container so writing `+0x20080` (`INTER_REGS_BASE`)
 * dynamically remaps the entire 1 MiB MMIO space live between `0xD0000000` and `0xF1000000`!
 * Also attaches optional `CFI pflash01` NOR flash (`0xF8000000`, `64 MiB`) via `-drive if=pflash`.
 */

#include "qemu/osdep.h"
#include "qemu/units.h"
#include "qapi/error.h"
#include "hw/arm/boot.h"
#include "hw/arm/drobo_armada_xp.h"
#include "hw/block/flash.h"
#include "hw/boards.h"
#include "hw/char/serial-mm.h"
#include "hw/misc/unimp.h"
#include "hw/qdev-properties.h"
#include "hw/usb/hcd-ehci.h"
#include "sysemu/blockdev.h"
#include "sysemu/sysemu.h"
#include "target/arm/cpu.h"
#include "target/arm/cpregs.h"

/*
 * Marvell PJ4B (Sheeva ARMv7, MV78460 / Armada XP) vendor CP15 system registers!
 * Both Drobo 5N `VXI2.bin` (VxWorks 6.8) and `LXKI.zImage` (Linux 3.2.96-3) execute
 * MRC/MCR on `cp15, opc1=1, crn=15, crm=1..2` during early CPU/coherency init.
 * QEMU's stock `cortex-a9` lacks these Marvell-specific registers and traps with UNDEF
 * unless registered here.
 */
static uint64_t pj4b_aux_regs[16] = {
    [8] = 0x00030000ULL, /* PJ4B cp15,1,c15,c12,0 bits[19:16]=3 -> ARMv7 mode (checked by LXKI 3.2.96) */
};

static uint64_t pj4b_cp_read(CPUARMState *env, const ARMCPRegInfo *ri)
{
    return pj4b_aux_regs[ri->opaque ? (uintptr_t)ri->opaque & 15 : 0];
}

static void pj4b_cp_write(CPUARMState *env, const ARMCPRegInfo *ri, uint64_t val)
{
    pj4b_aux_regs[ri->opaque ? (uintptr_t)ri->opaque & 15 : 0] = val;
}

static const ARMCPRegInfo marvell_pj4b_cp_reginfo[] = {
    /* cp15, opc1=1, crn=15, crm=1, opc2=0..2: PJ4B Aux Control / Debug 0..1 */
    { .name = "PJ4B_AUX_CTL0", .cp = 15, .opc1 = 1, .crn = 15, .crm = 1, .opc2 = 0,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)0 },
    { .name = "PJ4B_AUX_DBG0", .cp = 15, .opc1 = 1, .crn = 15, .crm = 1, .opc2 = 1,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)1 },
    { .name = "PJ4B_AUX_DBG1", .cp = 15, .opc1 = 1, .crn = 15, .crm = 1, .opc2 = 2,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)2 },
    { .name = "PJ4B_AUX_DBG2", .cp = 15, .opc1 = 1, .crn = 15, .crm = 1, .opc2 = 3,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)3 },
    /* cp15, opc1=1, crn=15, crm=2, opc2=0..2: PJ4B Aux Function Modes Control 0..2 (SMP/Coherency) */
    { .name = "PJ4B_AUX_FUNC0", .cp = 15, .opc1 = 1, .crn = 15, .crm = 2, .opc2 = 0,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)4 },
    { .name = "PJ4B_AUX_FUNC1", .cp = 15, .opc1 = 1, .crn = 15, .crm = 2, .opc2 = 1,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)5 },
    { .name = "PJ4B_AUX_FUNC2", .cp = 15, .opc1 = 1, .crn = 15, .crm = 2, .opc2 = 2,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)6 },
    /* cp15, opc1=1, crn=15, crm=11..12: PJ4B L2/Cache Aux */
    { .name = "PJ4B_L2_AUX0", .cp = 15, .opc1 = 1, .crn = 15, .crm = 11, .opc2 = 0,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)7 },
    { .name = "PJ4B_L2_AUX1", .cp = 15, .opc1 = 1, .crn = 15, .crm = 12, .opc2 = 0,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)8 },
    /* cp15, opc1=0, crn=15, crm=15, opc2=0: PJ4B Clock/Power Control */
    { .name = "PJ4B_CLK_CTL", .cp = 15, .opc1 = 0, .crn = 15, .crm = 15, .opc2 = 0,
      .access = PL1_RW, .readfn = pj4b_cp_read, .writefn = pj4b_cp_write, .opaque = (void *)9 },
};

static struct arm_boot_info drobo_binfo;

/*
 * Stateful 1 MiB background scratchpad for Marvell Armada XP internal registers not
 * explicitly intercepted by our 9 specialized drivers (e.g. Aurora L2 +0x08000,
 * Device Bus +0x10400, PMSU/Per-CPU Coherency +0x20800/+0x21020, RTC +0x10300).
 * Prevents spurious ARM Data Aborts while keeping writes readable back by U-Boot/VxWorks/Linux!
 */
typedef struct {
    uint32_t *words;
} DroboRegsBgState;

static uint64_t drobo_regs_bg_read(void *opaque, hwaddr offset, unsigned size)
{
    DroboRegsBgState *s = opaque;
    if (offset == 0x20200) {
        return 0x0000000FU; /* Coherency fabric 4-CPU mask */
    }
    if (offset == 0x21020) {
        return s->words[offset >> 2] | 0x00000100U; /* Coherency barrier done (bit 8) for VxWorks coherencyEnable() */
    }
    if ((offset >> 2) < (DROBO_AXP_REGS_SIZE >> 2)) {
        return s->words[offset >> 2];
    }
    return 0;
}

static void drobo_regs_bg_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    DroboRegsBgState *s = opaque;
    if ((offset >> 2) < (DROBO_AXP_REGS_SIZE >> 2)) {
        s->words[offset >> 2] = (uint32_t)val;
    }
}

static const MemoryRegionOps drobo_regs_bg_ops = {
    .read = drobo_regs_bg_read,
    .write = drobo_regs_bg_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static void drobo_marvell_board_init(MachineState *machine, hwaddr regs_base,
                                     uint32_t board_id, uint32_t soc_dev_id,
                                     bool has_uart2_pmu, bool is_amp_dual_os)
{
    MemoryRegion *sysmem = get_system_memory();
    unsigned int smp_cpus = machine->smp.cpus;
    if (smp_cpus < 1) {
        smp_cpus = 1;
    }
    if (smp_cpus > DROBO_AXP_MAX_CPUS) {
        smp_cpus = DROBO_AXP_MAX_CPUS;
    }

    ARMCPU *cpus[DROBO_AXP_MAX_CPUS] = { NULL };
    for (unsigned int i = 0; i < smp_cpus; i++) {
        Object *cpuobj = object_new(machine->cpu_type);
        cpus[i] = ARM_CPU(cpuobj);
        qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);
        if (soc_dev_id == 0x7846 || soc_dev_id == 0x6820) {
            define_arm_cp_regs(cpus[i], marvell_pj4b_cp_reginfo);
        }
    }

    /* Main DDR3 RAM at 0x00000000 (512 MiB single-OS or 1 GiB Dual-OS AMP with SHMQueue @ 0x1F000000) */
    memory_region_add_subregion(sysmem, 0x00000000, machine->ram);

    /* 64 MiB Parallel NOR Flash Bank 0 at 0xD8000000 (backed by `-drive if=pflash` or empty CFI NOR!) */
    DriveInfo *pflash_di = drive_get(IF_PFLASH, 0, 0);
    pflash_cfi01_register(DROBO_AXP_NOR_BASE, "drobo.nor-flash",
                          DROBO_AXP_NOR_SIZE,
                          pflash_di ? blk_by_legacy_dinfo(pflash_di) : NULL,
                          128 * KiB, 2, 0x0001, 0x227E, 0x2223, 0x2201, 0);

    /* Unpopulated NOR Bank 1 window at 0xDC000000 (32 MiB) + VxWorks BootCS alias at 0xF4000000 (64 MiB) */
    create_unimplemented_device("drobo.nor-bank1-empty", 0xDC000000U, 32 * MiB);
    create_unimplemented_device("drobo.vxworks-bootcs", 0xF4000000U, 64 * MiB);

    /* Parent 1 MiB internal-register container (live-remappable via MBus +0x20080!) */
    MemoryRegion *regs = g_new(MemoryRegion, 1);
    memory_region_init(regs, OBJECT(machine), "drobo.internal-regs", DROBO_AXP_REGS_SIZE);
    memory_region_add_subregion(sysmem, regs_base, regs);

    /* Low-priority stateful background so aux SoC regs (L2, PMSU, DevBus) never Data-Abort */
    DroboRegsBgState *bg_state = g_new0(DroboRegsBgState, 1);
    bg_state->words = g_new0(uint32_t, DROBO_AXP_REGS_SIZE >> 2);
    MemoryRegion *regs_bg = g_new(MemoryRegion, 1);
    memory_region_init_io(regs_bg, OBJECT(machine), &drobo_regs_bg_ops, bg_state,
                          "drobo.internal-regs-bg", DROBO_AXP_REGS_SIZE);
    memory_region_add_subregion_overlap(regs, 0, regs_bg, -1);

    /* 1. Marvell MBus Address Decoding Windows + Dynamic +0x20080 Remap */
    DeviceState *mbus = qdev_new(TYPE_ARMADA_XP_MBUS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mbus), &error_fatal);
    armada_xp_mbus_attach_container(mbus, regs, regs_base);
    memory_region_add_subregion(regs, DROBO_AXP_MBUS_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mbus), 0));

    /* 2. Marvell 4-CPU SMP/AMP MPIC (+0x20A00 Main, +0x21800 Per-CPU & SHMQueue Doorbell) */
    DeviceState *mpic = qdev_new(TYPE_ARMADA_XP_MPIC);
    qdev_prop_set_uint32(mpic, "num-cpus", smp_cpus);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mpic), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MPIC_MAIN_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mpic), 0));
    memory_region_add_subregion(regs, DROBO_AXP_MPIC_CPU_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mpic), 1));
    memory_region_add_subregion(regs, 0x00021070U,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mpic), 2));
    for (unsigned int i = 0; i < smp_cpus; i++) {
        sysbus_connect_irq(SYS_BUS_DEVICE(mpic), i, qdev_get_gpio_in(DEVICE(cpus[i]), ARM_CPU_IRQ));
    }

    /* 3. Global (+0x20300) & Local (+0x21040, IRQ 5) 25 MHz Timers */
    DeviceState *timers = qdev_new(TYPE_ARMADA_XP_TIMERS);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(timers), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_TIMERS_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(timers), 0));
    memory_region_add_subregion(regs, DROBO_AXP_LOCAL_TMR_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(timers), 1));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TIMER0));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 1, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_TIMER1));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 2, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_LOCAL_TIMER0));

    /* 4. Marvell SPI0 NOR Flash Controller (+0x10600, Macronix MX25L12805D 16 MiB) */
    DeviceState *spi0 = qdev_new(TYPE_ARMADA_XP_SPI);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(spi0), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_SPI0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(spi0), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(spi0), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_SPI0));

    /* 5. TWSI0 (PCA9555 @ 0x21 Bay LEDs) & TWSI1 (PCA9555 @ 0x20 Blue LEDs) */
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

    /* 6. SoC Misc / GPIO0-1 / Sample-at-Reset / DevID / DDR3 / CPU Fabric */
    DeviceState *soc = qdev_new(TYPE_ARMADA_XP_GPIO_SOC);
    qdev_prop_set_uint32(soc, "dev-id", soc_dev_id);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(soc), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_SOC_MISC_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 0));
    memory_region_add_subregion(regs, DROBO_AXP_SDRAM_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 1));
    memory_region_add_subregion(regs, DROBO_AXP_CPU_FABRIC_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 2));

    /* 7. PCIe0 Root Complex (+0x40000) + 5D PLX USB3380 (BAR0 @ 0xE0000000) & Intel DSL3510L TB */
    DeviceState *pcie = qdev_new(TYPE_ARMADA_XP_PCIE_USB3380);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(pcie), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_PCIE0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(pcie), 0));
    memory_region_add_subregion(sysmem, DROBO_AXP_PLX_BAR0_BASE,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(pcie), 1));
    sysbus_connect_irq(SYS_BUS_DEVICE(pcie), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_PCIE0));

    /* 8. Marvell EHCI0/1/2 USB 2.0 Hosts (+0x50000/+0x51000/+0x52000: caps +0x100, USBCMD +0x140!) */
    for (int u = 0; u < 3; u++) {
        DeviceState *ehci = qdev_new(TYPE_TEGRA2_EHCI);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(ehci), &error_fatal);
        memory_region_add_subregion(regs, 0x00050000U + (hwaddr)u * 0x1000U,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(ehci), 0));
        sysbus_connect_irq(SYS_BUS_DEVICE(ehci), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_USB0 + u));
    }

    /* 9. Marvell Hardware XOR (+0x60000), Dual `mvneta` GbE (+0x70000/+0x74000) & `mvSata` (+0xA0000) */
    DeviceState *mvxor = qdev_new(TYPE_ARMADA_XP_MVXOR);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mvxor), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MVXOR_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mvxor), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(mvxor), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_MVXOR0));

    DeviceState *gbe0 = qdev_new(TYPE_ARMADA_XP_MVNETA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(gbe0), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_GBE0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(gbe0), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(gbe0), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_GBE0));

    DeviceState *gbe1 = qdev_new(TYPE_ARMADA_XP_MVNETA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(gbe1), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_GBE1_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(gbe1), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(gbe1), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_GBE1));

    DeviceState *sata = qdev_new(TYPE_ARMADA_XP_MVSATA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(sata), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MVSATA_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(sata), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(sata), 0, qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_MVSATA));

    /* 10. 16550A UART0 (VxWorks/U-Boot JP3 -> serial0), UART1 (Linux JP2), UART2 (MSP430 PMU) */
    serial_mm_init(regs, DROBO_AXP_UART0_OFF, 2,
                   qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART0),
                   115200, serial_hd(0), DEVICE_LITTLE_ENDIAN);
    if (is_amp_dual_os) {
        /* Dual-OS AMP: serial0=UART0 (VxWorks), serial1=UART1 (Linux), serial2=UART2 (MSP430) */
        serial_mm_init(regs, DROBO_AXP_UART1_OFF, 2,
                       qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART1),
                       115200, serial_hd(1), DEVICE_LITTLE_ENDIAN);
        if (has_uart2_pmu) {
            serial_mm_init(regs, DROBO_AXP_UART2_OFF, 2,
                           qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART2),
                           38400, serial_hd(2), DEVICE_LITTLE_ENDIAN);
        }
    } else {
        /* Single-OS mode: serial0=UART0 (Console), serial1=UART2 (MSP430 PMU), serial2=UART1 */
        if (has_uart2_pmu) {
            serial_mm_init(regs, DROBO_AXP_UART2_OFF, 2,
                           qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART2),
                           38400, serial_hd(1), DEVICE_LITTLE_ENDIAN);
        }
        serial_mm_init(regs, DROBO_AXP_UART1_OFF, 2,
                       qdev_get_gpio_in(mpic, DROBO_AXP_IRQ_UART1),
                       115200, serial_hd(2), DEVICE_LITTLE_ENDIAN);
    }

    /* Boot extracted `VXI2.bin` (VxWorks 6.8 ELF @ 0x01000000) or `LXKI.zImage` (AMP Group 1 @ 0x20008000) */
    if (is_amp_dual_os && machine->ram_size >= 1024 * MiB) {
        /* Stock Drobo 5N/5N2 Linux 3.2.96-3 (`CONFIG_MV_DRAM_BASE=0x20000000`, no AUTO_ZRELADDR) */
        drobo_binfo.loader_start = 0x20000000;
        drobo_binfo.ram_size = machine->ram_size - 0x20000000;
    } else {
        drobo_binfo.loader_start = 0x00000000;
        drobo_binfo.ram_size = machine->ram_size;
    }
    drobo_binfo.board_id = board_id;
    arm_load_kernel(cpus[0], machine, &drobo_binfo);
}

static void drobo_armada_xp_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_REGS_BASE, DROBO_BOARD_ID_ARMADA_XP, 0x7846, true, false);
}

static void drobo_armada_xp_amp_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_REGS_BASE, DROBO_BOARD_ID_ARMADA_XP, 0x7846, true, true);
}

static void drobo_armada_385_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_REGS_BASE, DROBO_BOARD_ID_ARMADA_385, 0x6820, true, false);
}

static void drobo_kirkwood_init(MachineState *m)
{
    drobo_marvell_board_init(m, DROBO_AXP_LINUX_REGS_BASE, DROBO_BOARD_ID_KIRKWOOD, 0x6281, false, false);
}

static void drobo_armada_xp_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo 5N / 5N2 / 5D / 5D3 / 8N / B820n (Marvell Armada XP MV78460 — OpenDrobo Tier 4)";
    mc->init = drobo_armada_xp_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-axp.ram";
    mc->max_cpus = DROBO_AXP_MAX_CPUS;
}

static void drobo_armada_xp_amp_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo 5N / 5N2 Dual-OS AMP (4-Core MV78460, 1 GiB RAM, Core 0 VxWorks + Core 1-3 Linux + SHMQueue)";
    mc->init = drobo_armada_xp_amp_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 1024 * MiB;
    mc->default_ram_id = "drobo-axp-amp.ram";
    mc->default_cpus = DROBO_AXP_MAX_CPUS;
    mc->max_cpus = DROBO_AXP_MAX_CPUS;
}

static void drobo_armada_385_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo Mini / 5C / Gen3 / 8D / B810n / B810i (Marvell Armada 370/385 — OpenDrobo Tier 4)";
    mc->init = drobo_armada_385_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("cortex-a9");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-a385.ram";
    mc->max_cpus = 2;
}

static void drobo_kirkwood_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo FS / ProFS / B800fs / B800i / Pro / S / Gen2 / DroboShare (Marvell Kirkwood/Orion)";
    mc->init = drobo_kirkwood_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("arm926");
    mc->default_ram_size = 256 * MiB;
    mc->default_ram_id = "drobo-kw.ram";
    mc->max_cpus = 1;
}

DEFINE_MACHINE("drobo-armada-xp", drobo_armada_xp_machine_init)
DEFINE_MACHINE("drobo-armada-xp-amp", drobo_armada_xp_amp_machine_init)
DEFINE_MACHINE("drobo-armada-385", drobo_armada_385_machine_init)
DEFINE_MACHINE("drobo-kirkwood", drobo_kirkwood_machine_init)
