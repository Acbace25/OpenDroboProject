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
/* Per-CPU PJ4B CP15 vendor registers (4 Armada XP cores) so AMP Core 0 (VxWorks)
 * and Cores 1-3 (Linux) never clobber each other's AUX/SMP/L2 control bits! */
static uint64_t pj4b_aux_regs[4][16] = {
    [0] = { [8] = 0x00030000ULL }, /* cp15,1,c15,c12,0 bits[19:16]=3 -> ARMv7 mode */
    [1] = { [8] = 0x00030000ULL },
    [2] = { [8] = 0x00030000ULL },
    [3] = { [8] = 0x00030000ULL },
};

static uint64_t pj4b_cp_read(CPUARMState *env, const ARMCPRegInfo *ri)
{
    CPUState *cs = env_cpu(env);
    unsigned cpu = cs ? ((unsigned)cs->cpu_index & 3u) : 0u;
    unsigned idx = ri->opaque ? ((uintptr_t)ri->opaque & 15u) : 0u;
    return pj4b_aux_regs[cpu][idx];
}

static void pj4b_cp_write(CPUARMState *env, const ARMCPRegInfo *ri, uint64_t val)
{
    CPUState *cs = env_cpu(env);
    unsigned cpu = cs ? ((unsigned)cs->cpu_index & 3u) : 0u;
    unsigned idx = ri->opaque ? ((uintptr_t)ri->opaque & 15u) : 0u;
    pj4b_aux_regs[cpu][idx] = val;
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

/*
 * Marvell Feroceon (88FR571-VD / MV78200 / MV78100 / Kirkwood 88F6281 / Orion 88F5182)
 * vendor CP15 co-processor registers (`crn = 15`) verified from B800fs `Linux 2.6.22.18`
 * (`whoAmI` @ `0x880ED49C`) & `VxWorks 6.3` (`Fugitoid.release.bin` @ `0x0001AE94`):
 *   - `MRC p15, 1, Rd, c15, c1, 0` (`FEROCEON_EXTRA_FEAT`):
 *       * Bit 14 (`0x00004000`) = Core ID (`0` = CPU 0 VxWorks, `1` = CPU 1 Linux!)
 *       * Bit 22 (`0x00400000`) = L2 Cache Enabled
 *   - `MCR p15, 1, Rd, c15, c9/c10/c11, *`: Feroceon L2 Cache Clean / Invalidate / Barrier ops
 */
static bool feroceon_single_cpu_is_core1;
static uint64_t feroceon_extra_feat[2] = { 0x00400000ULL, 0x00400000ULL };

static uint64_t feroceon_feat_read(CPUARMState *env, const ARMCPRegInfo *ri)
{
    CPUState *cs = env_cpu(env);
    unsigned cpu = (cs != NULL && cs->cpu_index == 1) ? 1u : 0u;
    uint64_t v = feroceon_extra_feat[cpu];
    if (cpu == 1u || feroceon_single_cpu_is_core1) {
        v |= (1ULL << 14); /* whoAmI() == 1 (CPU 1 Linux) */
    } else {
        v &= ~(1ULL << 14); /* whoAmI() == 0 (CPU 0 VxWorks / U-Boot) */
    }
    return v;
}

static void feroceon_feat_write(CPUARMState *env, const ARMCPRegInfo *ri, uint64_t val)
{
    CPUState *cs = env_cpu(env);
    unsigned cpu = (cs != NULL && cs->cpu_index == 1) ? 1u : 0u;
    feroceon_extra_feat[cpu] = val;
}

static uint64_t feroceon_nop_read(CPUARMState *env, const ARMCPRegInfo *ri)
{
    return 0;
}

static void feroceon_nop_write(CPUARMState *env, const ARMCPRegInfo *ri, uint64_t val)
{
}

#define FEROCEON_NOP_REG(nm, o1, cm, o2) \
    { .name = (nm), .cp = 15, .opc1 = (o1), .crn = 15, .crm = (cm), .opc2 = (o2), \
      .access = PL1_RW, .readfn = feroceon_nop_read, .writefn = feroceon_nop_write }

static const ARMCPRegInfo marvell_feroceon_cp_reginfo[] = {
    { .name = "FEROCEON_EXTRA_FEAT", .cp = 15, .opc1 = 1, .crn = 15, .crm = 1, .opc2 = 0,
      .access = PL1_RW, .readfn = feroceon_feat_read, .writefn = feroceon_feat_write },
    FEROCEON_NOP_REG("FEROCEON_C15_0_13_1", 0, 13, 1),
    FEROCEON_NOP_REG("FEROCEON_L2_9_0",     1,  9, 0),
    FEROCEON_NOP_REG("FEROCEON_L2_9_1",     1,  9, 1),
    FEROCEON_NOP_REG("FEROCEON_L2_9_4",     1,  9, 4),
    FEROCEON_NOP_REG("FEROCEON_L2_9_5",     1,  9, 5),
    FEROCEON_NOP_REG("FEROCEON_L2_10_0",    1, 10, 0),
    FEROCEON_NOP_REG("FEROCEON_L2_10_1",    1, 10, 1),
    FEROCEON_NOP_REG("FEROCEON_L2_11_0",    1, 11, 0),
    FEROCEON_NOP_REG("FEROCEON_L2_11_1",    1, 11, 1),
    FEROCEON_NOP_REG("FEROCEON_L2_11_4",    1, 11, 4),
    FEROCEON_NOP_REG("FEROCEON_L2_11_5",    1, 11, 5),
    FEROCEON_NOP_REG("FEROCEON_DBG_2_4_3",  2,  4, 3),
    FEROCEON_NOP_REG("FEROCEON_DBG_3_4_3",  3,  4, 3),
    FEROCEON_NOP_REG("FEROCEON_PM_5_13_0",  5, 13, 0),
    FEROCEON_NOP_REG("FEROCEON_PM_5_13_1",  5, 13, 1),
    FEROCEON_NOP_REG("FEROCEON_PM_5_14_0",  5, 14, 0),
    FEROCEON_NOP_REG("FEROCEON_PM_5_14_1",  5, 14, 1),
    FEROCEON_NOP_REG("FEROCEON_PM_5_15_0",  5, 15, 0),
    FEROCEON_NOP_REG("FEROCEON_PM_5_15_1",  5, 15, 1),
    FEROCEON_NOP_REG("FEROCEON_WB_7_4_3",   7,  4, 3),
    FEROCEON_NOP_REG("FEROCEON_WB_7_4_5",   7,  4, 5),
};

static struct arm_boot_info drobo_binfo;

/*
 * Marvell MV78200 `ATAG_MV_UBOOT` (`0x41000403`) payload parsed by stock B800fs
 * `Linux 2.6.22.18` (`parse_tag_mv_uboot` @ `0x8800B88C`):
 *   +0x00 (tag+0x08): u_boot_version (low byte = gBoardId = 0x70 = DB_78XX0_ID)
 *   +0x04 (tag+0x0C): is_sata_present / flags
 *   +0x08 (tag+0x10): sysclk (400 MHz)
 *   +0x0C (tag+0x14): tclk   (200 MHz)
 *   +0x10..+0x27:     4x 6-byte MAC addresses (eth0..eth3)
 *   +0x28..+0x2F:     4x u16 MTU values (1500)
 */
static int mv78200_atag_board(const struct arm_boot_info *info, void *p)
{
    uint8_t *b = (uint8_t *)p;
    memset(b, 0, 48);
    stl_le_p(b + 0x00, 0x03030570U); /* Marvell U-Boot 3.3.5 + gBoardId = 0x70 (DB-78XX0-A-BP) */
    stl_le_p(b + 0x04, 0x00000001U);
    stl_le_p(b + 0x08, 400000000U);  /* SysClock = 400 MHz */
    stl_le_p(b + 0x0C, 200000000U);  /* TClock   = 200 MHz */
    /* Live B800fs MACs from NOR Board Tokens (0xF80C0000) */
    static const uint8_t mac0[6] = { 0x00, 0x1a, 0x62, 0x04, 0x57, 0x6b };
    static const uint8_t mac1[6] = { 0x00, 0x1a, 0x62, 0x04, 0x57, 0x6a };
    memcpy(b + 0x10, mac0, 6);
    memcpy(b + 0x16, mac1, 6);
    memcpy(b + 0x1C, mac0, 6);
    memcpy(b + 0x22, mac1, 6);
    for (int i = 0; i < 4; i++) {
        stw_le_p(b + 0x28 + i * 2, 1500);
    }
    return 48;
}

/*
 * Stateful 1 MiB background scratchpad for Marvell Armada XP internal registers not
 * explicitly intercepted by our 9 specialized drivers (e.g. Aurora L2 +0x08000,
 * Device Bus +0x10400, PMSU/Per-CPU Coherency +0x20800/+0x21020, RTC +0x10300).
 * Prevents spurious ARM Data Aborts while keeping writes readable back by U-Boot/VxWorks/Linux!
 */
typedef struct {
    uint32_t *words;
    uint8_t hw_sema[8]; /* MV78200 Hardware Semaphores (+0x20500..+0x2051C, 0xFF = unlocked) */
} DroboRegsBgState;

static uint64_t drobo_regs_bg_read(void *opaque, hwaddr offset, unsigned size)
{
    DroboRegsBgState *s = opaque;
    if (offset >= 0x20500 && offset < 0x20520) {
        /* MV78200 Dual-CPU Hardware Semaphore: read atomically acquires if 0xFF! */
        unsigned idx = (offset - 0x20500) >> 2;
        uint8_t cid = current_cpu ? (uint8_t)(current_cpu->cpu_index & 7) : 0;
        if (s->hw_sema[idx] == 0xFF) {
            s->hw_sema[idx] = cid;
        }
        return s->hw_sema[idx];
    }
    if (offset == 0x10300 && s->words[offset >> 2] == 0) {
        return 0x00213000U; /* Marvell RTC Time Register (BCD 21:30:00) */
    }
    if (offset == 0x10304 && s->words[offset >> 2] == 0) {
        return 0x00261226U; /* Marvell RTC Date Register (BCD 2026-12-26) */
    }
    if ((offset >= 0x10400 && offset <= 0x10470) && s->words[offset >> 2] == 0) {
        return 0x4FEFFFFFU; /* MV78200 DEV_BOOCS (+0x10408..+0x1046C): bits[31:30]=01 -> 16-bit x16 Spansion NOR! */
    }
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
    if (offset >= 0x20500 && offset < 0x20520) {
        unsigned idx = (offset - 0x20500) >> 2;
        if ((val & 0xFF) == 0xFF) {
            s->hw_sema[idx] = 0xFF; /* Unlock hardware semaphore */
        }
        return;
    }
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

    bool is_mv78200 = (soc_dev_id == 0x7820);
    bool is_feroceon = (soc_dev_id == 0x7820 || soc_dev_id == 0x6281);
    /* On MV78200 B800fs, single-CPU `-kernel` boots Core 1 Linux (whoAmI=1 -> cpu1=eth0,eth1,nor,xor & UART1)! */
    feroceon_single_cpu_is_core1 = (is_mv78200 && smp_cpus == 1 && machine->kernel_filename != NULL);

    ARMCPU *cpus[DROBO_AXP_MAX_CPUS] = { NULL };
    for (unsigned int i = 0; i < smp_cpus; i++) {
        Object *cpuobj = object_new(machine->cpu_type);
        cpus[i] = ARM_CPU(cpuobj);
        if (is_mv78200) {
            /* Real Marvell MV78200 Feroceon ARM926EJ-S MIDR [41159260] verified from live B800fs boot log */
            cpus[i]->midr = 0x41159260U;
        }
        qdev_realize(DEVICE(cpuobj), NULL, &error_fatal);
        if (soc_dev_id == 0x7846 || soc_dev_id == 0x6820) {
            define_arm_cp_regs(cpus[i], marvell_pj4b_cp_reginfo);
        } else if (is_feroceon) {
            define_arm_cp_regs(cpus[i], marvell_feroceon_cp_reginfo);
        }
    }

    /* Main DDR3/DDR2 RAM at 0x00000000 */
    memory_region_add_subregion(sysmem, 0x00000000, machine->ram);

    /* 64 MiB Parallel NOR Flash Bank 0:
     *   - Armada XP / 385: CFI01 @ 0xD8000000 (x16)
     *   - MV78200 B800fs:  AMD/Spansion S29GL512P11TFI01 CFI02 @ 0xF8000000 (x16, DEV_BOOCS busWidth=2) */
    DriveInfo *pflash_di = drive_get(IF_PFLASH, 0, 0);
    if (is_mv78200) {
        pflash_cfi02_register(DROBO_MV78200_NOR_BASE, "drobo.nor-flash",
                              DROBO_AXP_NOR_SIZE,
                              pflash_di ? blk_by_legacy_dinfo(pflash_di) : NULL,
                              128 * KiB, 1, 2,
                              0x0001, 0x227E, 0x2223, 0x2201,
                              0x555, 0x2AA, 0);
    } else {
        pflash_cfi01_register(DROBO_AXP_NOR_BASE, "drobo.nor-flash",
                              DROBO_AXP_NOR_SIZE,
                              pflash_di ? blk_by_legacy_dinfo(pflash_di) : NULL,
                              128 * KiB, 2, 0x0001, 0x227E, 0x2223, 0x2201, 0);
    }

    /* Unpopulated NOR Bank 1 window at 0xDC000000 (32 MiB) + VxWorks BootCS alias at 0xF4000000 (64 MiB) */
    if (soc_dev_id != 0x7820) {
        create_unimplemented_device("drobo.nor-bank1-empty", 0xDC000000U, 32 * MiB);
        create_unimplemented_device("drobo.vxworks-bootcs", 0xF4000000U, 64 * MiB);
    } else {
        /* MV78200 B800fs Uncached/PSRAM/SHM window (0xFC000000..0xFDFFFFFF, 32 MiB real RAM) + DEV_CS1 */
        MemoryRegion *psram = g_new(MemoryRegion, 1);
        memory_region_init_ram(psram, NULL, "drobo.mv78200-psram", 32 * MiB, &error_fatal);
        memory_region_add_subregion(sysmem, 0xFC000000U, psram);
        create_unimplemented_device("drobo.mv78200-devcs1", 0xFE000000U, 1 * MiB);
    }

    /* Parent 1 MiB internal-register container (live-remappable via MBus +0x20080!) */
    MemoryRegion *regs = g_new(MemoryRegion, 1);
    memory_region_init(regs, OBJECT(machine), "drobo.internal-regs", DROBO_AXP_REGS_SIZE);
    memory_region_add_subregion(sysmem, regs_base, regs);

    /* Low-priority stateful background so aux SoC regs (L2, PMSU, DevBus, MV78200 Semaphores) never Data-Abort */
    DroboRegsBgState *bg_state = g_new0(DroboRegsBgState, 1);
    bg_state->words = g_new0(uint32_t, DROBO_AXP_REGS_SIZE >> 2);
    memset(bg_state->hw_sema, 0xFF, sizeof(bg_state->hw_sema));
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

    /* 2. Interrupt Controller:
     *   - MV78200 / Kirkwood: Dual-Core PIC (+0x20100..+0x204FF CPU0 & +0x24100..+0x244FF CPU1)
     *   - Armada XP / 385:    4-CPU SMP/AMP MPIC (+0x20A00 Main, +0x21800 Per-CPU & SHMQueue Doorbell) */
    DeviceState *intc = NULL;
    if (is_feroceon) {
        intc = qdev_new(TYPE_MV78200_PIC);
        qdev_prop_set_uint32(intc, "num-cpus", smp_cpus);
        qdev_prop_set_bit(intc, "kirkwood-layout", soc_dev_id == 0x6281);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(intc), &error_fatal);
        /* Note: MBus owns +0x20000..+0x201FF at priority 0; overlap PIC at priority 1 so +0x20100..+0x204FF wins! */
        memory_region_add_subregion_overlap(regs, 0x00020100U,
                                            sysbus_mmio_get_region(SYS_BUS_DEVICE(intc), 0), 1);
        memory_region_add_subregion_overlap(regs, 0x00024100U,
                                            sysbus_mmio_get_region(SYS_BUS_DEVICE(intc), 1), 1);
        for (unsigned int i = 0; i < smp_cpus && i < 2; i++) {
            sysbus_connect_irq(SYS_BUS_DEVICE(intc), i, qdev_get_gpio_in(DEVICE(cpus[i]), ARM_CPU_IRQ));
        }
    } else {
        intc = qdev_new(TYPE_ARMADA_XP_MPIC);
        qdev_prop_set_uint32(intc, "num-cpus", smp_cpus);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(intc), &error_fatal);
        memory_region_add_subregion(regs, DROBO_AXP_MPIC_MAIN_OFF,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(intc), 0));
        memory_region_add_subregion(regs, DROBO_AXP_MPIC_CPU_OFF,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(intc), 1));
        memory_region_add_subregion(regs, 0x00021070U,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(intc), 2));
        for (unsigned int i = 0; i < smp_cpus; i++) {
            sysbus_connect_irq(SYS_BUS_DEVICE(intc), i, qdev_get_gpio_in(DEVICE(cpus[i]), ARM_CPU_IRQ));
        }
    }

    int irq_tmr0  = is_feroceon ? DROBO_MV78200_IRQ_TIMER0 : DROBO_AXP_IRQ_TIMER0;
    int irq_tmr1  = is_feroceon ? DROBO_MV78200_IRQ_TIMER1 : DROBO_AXP_IRQ_TIMER1;
    int irq_twsi0 = is_feroceon ? DROBO_MV78200_IRQ_TWSI0  : DROBO_AXP_IRQ_TWSI0;
    int irq_twsi1 = is_feroceon ? DROBO_MV78200_IRQ_TWSI1  : DROBO_AXP_IRQ_TWSI1;
    int irq_pcie0 = is_feroceon ? DROBO_MV78200_IRQ_PCIE0  : DROBO_AXP_IRQ_PCIE0;
    int irq_usb0  = is_feroceon ? DROBO_MV78200_IRQ_USB0   : DROBO_AXP_IRQ_USB0;
    int irq_xor0  = is_feroceon ? DROBO_MV78200_IRQ_MVXOR0 : DROBO_AXP_IRQ_MVXOR0;
    int irq_gbe0  = is_feroceon ? DROBO_MV78200_IRQ_GBE0   : DROBO_AXP_IRQ_GBE0;
    int irq_gbe1  = is_feroceon ? DROBO_MV78200_IRQ_GBE1   : DROBO_AXP_IRQ_GBE1;
    int irq_sata  = is_feroceon ? DROBO_MV78200_IRQ_MVSATA : DROBO_AXP_IRQ_MVSATA;
    int irq_uart0 = is_feroceon ? DROBO_MV78200_IRQ_UART0  : DROBO_AXP_IRQ_UART0;
    int irq_uart1 = is_feroceon ? DROBO_MV78200_IRQ_UART1  : DROBO_AXP_IRQ_UART1;
    int irq_uart2 = is_feroceon ? DROBO_MV78200_IRQ_UART2  : DROBO_AXP_IRQ_UART2;

    /* 3. Global (+0x20300) & Local (+0x21040, IRQ 5) 25 MHz / 200 MHz Timers
     *    Use overlap priority 2 so +0x20300 sits cleanly inside MV78200 PIC's +0x20100..+0x204FF span! */
    DeviceState *timers = qdev_new(TYPE_ARMADA_XP_TIMERS);
    qdev_prop_set_bit(timers, "fixed-tclk-200m", is_mv78200);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(timers), &error_fatal);
    memory_region_add_subregion_overlap(regs, DROBO_AXP_TIMERS_OFF,
                                        sysbus_mmio_get_region(SYS_BUS_DEVICE(timers), 0), 2);
    memory_region_add_subregion_overlap(regs, DROBO_AXP_LOCAL_TMR_OFF,
                                        sysbus_mmio_get_region(SYS_BUS_DEVICE(timers), 1), 2);
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 0, qdev_get_gpio_in(intc, irq_tmr0));
    sysbus_connect_irq(SYS_BUS_DEVICE(timers), 1, qdev_get_gpio_in(intc, irq_tmr1));
    if (is_mv78200) {
        /* MV78200 CPU 1 Private Timers (+0x24300) used by Core 1 Linux 2.6.22.18! */
        DeviceState *timers1 = qdev_new(TYPE_ARMADA_XP_TIMERS);
        qdev_prop_set_bit(timers1, "fixed-tclk-200m", true);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(timers1), &error_fatal);
        memory_region_add_subregion_overlap(regs, 0x00024300U,
                                            sysbus_mmio_get_region(SYS_BUS_DEVICE(timers1), 0), 2);
        sysbus_connect_irq(SYS_BUS_DEVICE(timers1), 0, qdev_get_gpio_in(intc, irq_tmr0));
        sysbus_connect_irq(SYS_BUS_DEVICE(timers1), 1, qdev_get_gpio_in(intc, irq_tmr1));
        sysbus_connect_irq(SYS_BUS_DEVICE(timers1), 3, qdev_get_gpio_in(intc, 98));
    }
    if (!is_feroceon) {
        sysbus_connect_irq(SYS_BUS_DEVICE(timers), 2, qdev_get_gpio_in(intc, DROBO_AXP_IRQ_LOCAL_TIMER0));
    }

    /* 4. Marvell SPI0 NOR Flash Controller (+0x10600, Macronix MX25L12805D 16 MiB) */
    DeviceState *spi0 = qdev_new(TYPE_ARMADA_XP_SPI);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(spi0), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_SPI0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(spi0), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(spi0), 0, qdev_get_gpio_in(intc, DROBO_AXP_IRQ_SPI0));

    /* 5. TWSI0 (PCA9555 @ 0x21 Bay LEDs) & TWSI1 (PCA9555 @ 0x20 Blue LEDs) */
    DeviceState *twsi0 = qdev_new(TYPE_ARMADA_XP_TWSI);
    qdev_prop_set_uint32(twsi0, "pca-addr", 0x21);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(twsi0), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_TWSI0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(twsi0), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(twsi0), 0, qdev_get_gpio_in(intc, irq_twsi0));

    DeviceState *twsi1 = qdev_new(TYPE_ARMADA_XP_TWSI);
    qdev_prop_set_uint32(twsi1, "pca-addr", 0x20);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(twsi1), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_TWSI1_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(twsi1), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(twsi1), 0, qdev_get_gpio_in(intc, irq_twsi1));

    /* 6. SoC Misc / GPIO0-1 / Sample-at-Reset / DevID / DDR3 / CPU Fabric */
    DeviceState *soc = qdev_new(TYPE_ARMADA_XP_GPIO_SOC);
    qdev_prop_set_uint32(soc, "dev-id", soc_dev_id);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(soc), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_SOC_MISC_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 0));
    memory_region_add_subregion(regs, DROBO_AXP_SDRAM_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 1));
    if (!is_feroceon) {
        /* On Armada XP/385 +0x20200 is CPU Fabric; on MV78200/Kirkwood +0x20200 is Main PIC! */
        memory_region_add_subregion(regs, DROBO_AXP_CPU_FABRIC_OFF,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(soc), 2));
    }

    /* 7. PCIe0 Root Complex (+0x40000) + 5D PLX USB3380 / B800fs 2x 88SX7042 (+0x44000, +0x80000) */
    DeviceState *pcie = qdev_new(TYPE_ARMADA_XP_PCIE_USB3380);
    qdev_prop_set_uint32(pcie, "dev-id", soc_dev_id);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(pcie), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_PCIE0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(pcie), 0));
    memory_region_add_subregion(sysmem, DROBO_AXP_PLX_BAR0_BASE,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(pcie), 1));
    sysbus_connect_irq(SYS_BUS_DEVICE(pcie), 0, qdev_get_gpio_in(intc, irq_pcie0));

    if (is_mv78200) {
        /* MV78200 additional PCIe Root Ports PEX0.1 (+0x44000) & PEX1.0 (+0x80000, 2nd 88SX7042!) */
        DeviceState *pex01 = qdev_new(TYPE_ARMADA_XP_PCIE_USB3380);
        qdev_prop_set_uint32(pex01, "dev-id", soc_dev_id);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(pex01), &error_fatal);
        memory_region_add_subregion(regs, 0x00044000U,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(pex01), 0));

        DeviceState *pex10 = qdev_new(TYPE_ARMADA_XP_PCIE_USB3380);
        qdev_prop_set_uint32(pex10, "dev-id", soc_dev_id);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(pex10), &error_fatal);
        memory_region_add_subregion(regs, 0x00080000U,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(pex10), 0));
        sysbus_connect_irq(SYS_BUS_DEVICE(pex10), 0, qdev_get_gpio_in(intc, DROBO_MV78200_IRQ_PCIE1));
    }

    /* 8. Marvell EHCI0/1/2 USB 2.0 Hosts (+0x50000/+0x51000/+0x52000: caps +0x100, USBCMD +0x140!) */
    for (int u = 0; u < 3; u++) {
        DeviceState *ehci = qdev_new(TYPE_TEGRA2_EHCI);
        sysbus_realize_and_unref(SYS_BUS_DEVICE(ehci), &error_fatal);
        memory_region_add_subregion(regs, 0x00050000U + (hwaddr)u * 0x1000U,
                                    sysbus_mmio_get_region(SYS_BUS_DEVICE(ehci), 0));
        sysbus_connect_irq(SYS_BUS_DEVICE(ehci), 0, qdev_get_gpio_in(intc, irq_usb0 + u));
    }

    /* 9. Marvell Hardware XOR (+0x60000), Dual `mvneta`/`mv643xx_eth` GbE (+0x70000/+0x74000) & `mvSata` (+0xA0000) */
    DeviceState *mvxor = qdev_new(TYPE_ARMADA_XP_MVXOR);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(mvxor), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MVXOR_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(mvxor), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(mvxor), 0, qdev_get_gpio_in(intc, irq_xor0));

    DeviceState *gbe0 = qdev_new(TYPE_ARMADA_XP_MVNETA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(gbe0), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_GBE0_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(gbe0), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(gbe0), 0, qdev_get_gpio_in(intc, irq_gbe0));

    DeviceState *gbe1 = qdev_new(TYPE_ARMADA_XP_MVNETA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(gbe1), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_GBE1_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(gbe1), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(gbe1), 0, qdev_get_gpio_in(intc, irq_gbe1));

    DeviceState *sata = qdev_new(TYPE_ARMADA_XP_MVSATA);
    sysbus_realize_and_unref(SYS_BUS_DEVICE(sata), &error_fatal);
    memory_region_add_subregion(regs, DROBO_AXP_MVSATA_OFF,
                                sysbus_mmio_get_region(SYS_BUS_DEVICE(sata), 0));
    sysbus_connect_irq(SYS_BUS_DEVICE(sata), 0, qdev_get_gpio_in(intc, irq_sata));

    /* 10. 16550A UART0 (VxWorks/U-Boot JP3/J2 -> serial0), UART1 (Linux JP2/J3), UART2 (MSP430 PMU) */
    serial_mm_init(regs, DROBO_AXP_UART0_OFF, 2,
                   qdev_get_gpio_in(intc, irq_uart0),
                   115200, serial_hd(0), DEVICE_LITTLE_ENDIAN);
    if (is_amp_dual_os) {
        /* Dual-OS AMP: serial0=UART0 (VxWorks), serial1=UART1 (Linux), serial2=UART2 (MSP430) */
        serial_mm_init(regs, DROBO_AXP_UART1_OFF, 2,
                       qdev_get_gpio_in(intc, irq_uart1),
                       115200, serial_hd(1), DEVICE_LITTLE_ENDIAN);
        if (has_uart2_pmu) {
            serial_mm_init(regs, DROBO_AXP_UART2_OFF, 2,
                           qdev_get_gpio_in(intc, irq_uart2),
                           38400, serial_hd(2), DEVICE_LITTLE_ENDIAN);
        }
    } else {
        /* Single-OS mode: serial0=UART0 (Console), serial1=UART2 (MSP430 PMU), serial2=UART1 */
        if (has_uart2_pmu) {
            serial_mm_init(regs, DROBO_AXP_UART2_OFF, 2,
                           qdev_get_gpio_in(intc, irq_uart2),
                           38400, serial_hd(1), DEVICE_LITTLE_ENDIAN);
        }
        serial_mm_init(regs, DROBO_AXP_UART1_OFF, 2,
                       qdev_get_gpio_in(intc, irq_uart1),
                       115200, serial_hd(2), DEVICE_LITTLE_ENDIAN);
    }

    /* Boot extracted `VXI2.bin` (VxWorks 6.8 ELF @ 0x01000000), `LXKI.zImage` (Armada XP @ 0x20008000),
     * or MV78200 B800fs `Linux 2.6.22.18` (Core 1 @ 0x08008000, 128 MiB offset in 512 MiB DDR2)! */
    if (soc_dev_id == 0x7820 && machine->ram_size >= 256 * MiB) {
        drobo_binfo.loader_start = 0x08000000;
        drobo_binfo.ram_size = machine->ram_size - 0x08000000;
    } else if (is_amp_dual_os && machine->ram_size >= 1024 * MiB) {
        /* Stock Drobo 5N/5N2 Linux 3.2.96-3 (`CONFIG_MV_DRAM_BASE=0x20000000`, no AUTO_ZRELADDR) */
        drobo_binfo.loader_start = 0x20000000;
        drobo_binfo.ram_size = machine->ram_size - 0x20000000;
    } else {
        drobo_binfo.loader_start = 0x00000000;
        drobo_binfo.ram_size = machine->ram_size;
    }
    drobo_binfo.board_id = board_id;
    drobo_binfo.atag_board = is_mv78200 ? mv78200_atag_board : NULL;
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

static void drobo_mv78200_init(MachineState *m)
{
    /* Live-verified Drobo B800fs / ProFS / DroboPro / B800i (Marvell MV78200 Dual-CPU ARM926EJ-S,
     * INTER_REGS @ 0xF1000000, 64 MiB Spansion S29GL512P CFI NOR @ 0xF8000000, board_id = 0x210,
     * serial0 = UART0 VxWorks J2, serial1 = UART1 Linux/U-Boot J3, serial2 = UART2 MSP430F2132 PMU) */
    drobo_marvell_board_init(m, DROBO_AXP_LINUX_REGS_BASE, DROBO_BOARD_ID_MV78200, 0x7820, true, true);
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
    mc->desc = "Drobo FS / S / Gen2 / DroboShare (Marvell Kirkwood/Orion 88F6281/88F5182)";
    mc->init = drobo_kirkwood_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("arm926");
    mc->default_ram_size = 256 * MiB;
    mc->default_ram_id = "drobo-kw.ram";
    mc->max_cpus = 1;
}

static void drobo_mv78200_machine_init(MachineClass *mc)
{
    mc->desc = "Drobo B800fs / ProFS / DroboPro / B800i (Marvell MV78200 Discovery Innovation — Live-Verified Tier 4)";
    mc->init = drobo_mv78200_init;
    mc->default_cpu_type = ARM_CPU_TYPE_NAME("arm926");
    mc->default_ram_size = 512 * MiB;
    mc->default_ram_id = "drobo-mv78200.ram";
    mc->max_cpus = 2;
}

DEFINE_MACHINE("drobo-armada-xp", drobo_armada_xp_machine_init)
DEFINE_MACHINE("drobo-armada-xp-amp", drobo_armada_xp_amp_machine_init)
DEFINE_MACHINE("drobo-armada-385", drobo_armada_385_machine_init)
DEFINE_MACHINE("drobo-kirkwood", drobo_kirkwood_machine_init)
DEFINE_MACHINE("drobo-mv78200", drobo_mv78200_machine_init)
