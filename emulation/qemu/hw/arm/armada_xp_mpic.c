/*
 * Marvell Armada XP (MV78460) 4-CPU SMP/AMP MPIC Interrupt Controller + SHMQueue Doorbell
 *
 * Derived from Drobo 5N 4.2.1 `VXI2` symbols:
 *   `vxbArmadaXpIntCtlrInitCore`  (0x01096138)
 *   `vxbArmadaXpIntCtlrInstInit`  (0x0109632C)
 *   `vxbmvArmadaXpIntCtlrEnable`  (0x010969EC)
 *   `shmDoorbellISR`              (0x010B6340) -> 0xD0020A04 / 0xD0021870 / 0xD0021878 / 0xD002187C
 *
 * Supports 1..4 ARM cores (`-smp 1..4`) with per-CPU SHMQueue inbound/outbound doorbells so
 * Core 0 (VxWorks 6.8 `VXI2`) and Cores 1..3 (Linux 3.2.96 `LXKI`) can exchange real
 * inter-processor doorbell interrupts across `mv_sh_mem`!
 */

#include "qemu/osdep.h"
#include "hw/core/cpu.h"
#include "hw/irq.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMpicState, ARMADA_XP_MPIC)

struct ArmadaXpMpicState {
    SysBusDevice parent_obj;
    MemoryRegion main_iomem;
    MemoryRegion cpu_iomem;       /* +0x21800..+0x218FF (CPU0 bank / VxWorks shmDoorbell) */
    MemoryRegion cpu_alias_iomem; /* +0x21070..+0x210FF (Per-CPU self-aliased MPIC for Linux!) */
    qemu_irq parent_irq[DROBO_AXP_MAX_CPUS];

    uint32_t num_cpus;
    uint32_t ctrl;
    uint32_t pending[4];      /* 128 shared IRQ pending bitmap */
    uint32_t enabled[4];      /* 128 shared IRQ enable bitmap */
    uint32_t source_ctl[128]; /* Per-IRQ priority & CPU affinity mask (bits 3..0) */
    uint32_t doorbell_cause[DROBO_AXP_MAX_CPUS]; /* +0x21878 per-CPU IN_DOORBELL_CAUSE */
    uint32_t doorbell_mask[DROBO_AXP_MAX_CPUS];  /* +0x2187C per-CPU IN_DOORBELL_MASK */
};

static int axp_current_cpu_idx(ArmadaXpMpicState *s)
{
    if (current_cpu != NULL && current_cpu->cpu_index >= 0 &&
        current_cpu->cpu_index < (int)s->num_cpus) {
        return current_cpu->cpu_index;
    }
    return 0;
}

static int armada_xp_mpic_highest_irq_for_cpu(ArmadaXpMpicState *s, int cpu_idx)
{
    if (s->doorbell_cause[cpu_idx] & s->doorbell_mask[cpu_idx]) {
        return 1; /* Per-CPU SHMQueue / IPI doorbell summary IRQ */
    }
    uint32_t cpu_bit = 1U << cpu_idx;
    for (int w = 0; w < 4; w++) {
        uint32_t active = s->pending[w] & s->enabled[w];
        while (active) {
            int bit = ctz32(active);
            int irq = w * 32 + bit;
            uint32_t aff = s->source_ctl[irq] & 0x0FU;
            /* Route to CPU 0 by default if affinity mask is unprogrammed (0) */
            if ((aff == 0 && cpu_idx == 0) || (aff & cpu_bit)) {
                return irq;
            }
            active &= ~(1U << bit);
        }
    }
    return 0x3FF; /* Spurious */
}

static void armada_xp_mpic_update(ArmadaXpMpicState *s)
{
    for (uint32_t c = 0; c < s->num_cpus && c < DROBO_AXP_MAX_CPUS; c++) {
        bool raise = armada_xp_mpic_highest_irq_for_cpu(s, (int)c) != 0x3FF;
        qemu_set_irq(s->parent_irq[c], raise ? 1 : 0);
    }
}

static void armada_xp_mpic_trigger_doorbell(ArmadaXpMpicState *s, uint32_t v)
{
    /* Armada XP SW_TRIG / OUT_DOORBELL format: bits [11:8] = target CPU mask, bits [7:0] = bit idx */
    uint32_t target_mask = (v >> 8) & 0x0FU;
    uint32_t bit = v & 0x1FU;
    if (target_mask == 0) {
        target_mask = 0x0FU; /* Broadcast if unspecified */
    }
    for (uint32_t c = 0; c < s->num_cpus && c < DROBO_AXP_MAX_CPUS; c++) {
        if (target_mask & (1U << c)) {
            s->doorbell_cause[c] |= (1U << bit);
        }
    }
}

static void armada_xp_mpic_set_irq(void *opaque, int irq, int level)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(opaque);
    if (irq < 0 || irq >= DROBO_AXP_MPIC_NUM_IRQS) {
        return;
    }
    uint32_t mask = 1U << (irq & 31);
    if (level) {
        s->pending[irq >> 5] |= mask;
    } else {
        s->pending[irq >> 5] &= ~mask;
    }
    armada_xp_mpic_update(s);
}

static uint64_t armada_xp_mpic_main_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(opaque);
    if (offset == 0x00) {
        return s->ctrl | ((DROBO_AXP_MPIC_NUM_IRQS & 0x7FF) << 2);
    }
    if (offset >= 0x100 && offset < 0x300) {
        unsigned idx = (offset - 0x100) >> 2;
        if (idx < 128) {
            return s->source_ctl[idx];
        }
    }
    return 0;
}

static void armada_xp_mpic_main_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(opaque);
    uint32_t v = (uint32_t)val;

    if (offset == 0x00) {
        s->ctrl = v;
    } else if (offset == 0x04) {
        /* INT_SW_TRIG_INT (0xD0020A04): bits [11:8] target CPUs if bit 15..8 set & irq==1, else shared IRQ */
        unsigned irq = v & 0x3FF;
        if (irq == 1 || (v & 0x0F00U)) {
            armada_xp_mpic_trigger_doorbell(s, v);
        } else if (irq < DROBO_AXP_MPIC_NUM_IRQS) {
            s->pending[irq >> 5] |= (1U << (irq & 31));
        }
    } else if (offset == 0x70) {
        /* Explicit Main Outbound Doorbell Trigger */
        armada_xp_mpic_trigger_doorbell(s, v);
    } else if (offset == 0x30) {
        unsigned irq = v & 0x3FF;
        if (irq < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[irq >> 5] |= (1U << (irq & 31));
        }
    } else if (offset == 0x34) {
        unsigned irq = v & 0x3FF;
        if (irq < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[irq >> 5] &= ~(1U << (irq & 31));
        }
    } else if (offset >= 0x100 && offset < 0x300) {
        unsigned idx = (offset - 0x100) >> 2;
        if (idx < 128) {
            s->source_ctl[idx] = v;
        }
    }
    armada_xp_mpic_update(s);
}

static uint64_t armada_xp_mpic_cpu_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(opaque);
    int c = axp_current_cpu_idx(s);
    switch (offset) {
    case 0x78: /* IN_DOORBELL_CAUSE (+0x21078 / +0x21878, SHMQueue) */
        return s->doorbell_cause[c];
    case 0x7C: /* IN_DOORBELL_MASK (+0x2107C / +0x2187C, SHMQueue) */
        return s->doorbell_mask[c];
    case 0xA0: { /* Armada XP SDK CPU_INT_CAUSE (+0x210A0 / +0x218A0): bit31=valid, [30:29]=irq/29, [28:0]=1<<(irq%29) */
        int irq = armada_xp_mpic_highest_irq_for_cpu(s, c);
        if (irq == 0x3FF) {
            return 0;
        }
        if (irq == 1 && (s->doorbell_cause[c] & s->doorbell_mask[c])) {
            return 0x80000001U;
        }
        unsigned group = (unsigned)irq / 29U;
        unsigned bit = (unsigned)irq % 29U;
        return 0x80000000U | ((group & 3U) << 29) | (1U << bit);
    }
    case 0xB0: /* Armada XP alternate CPU_INTACK (+0x210B0 / +0x218B0) */
    case 0xB4: /* Mainline DT INT_ACK (+0x210B4 / +0x218B4) */
        return (uint64_t)armada_xp_mpic_highest_irq_for_cpu(s, c);
    default:
        return 0;
    }
}

static void armada_xp_mpic_cpu_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(opaque);
    int c = axp_current_cpu_idx(s);
    uint32_t v = (uint32_t)val;

    switch (offset) {
    case 0x70: /* Per-CPU OUT_DOORBELL_TRIG -> routes to target CPU(s) */
        armada_xp_mpic_trigger_doorbell(s, v);
        break;
    case 0x78: /* Write-0-to-clear IN_DOORBELL_CAUSE */
        s->doorbell_cause[c] &= v;
        break;
    case 0x7C:
        s->doorbell_mask[c] = v;
        break;
    case 0xB0: /* Legacy INT_SET_MASK */
    case 0xB8: /* Armada XP INT_SET_MASK (+0x210B8: mask/disable IRQ) */
        if ((v & 0x3FF) < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[(v & 0x3FF) >> 5] &= ~(1U << (v & 31));
        }
        break;
    case 0xB4: /* Legacy INT_CLEAR_MASK */
    case 0xBC: /* Armada XP INT_CLEAR_MASK (+0x210BC: unmask/enable IRQ!) */
        if ((v & 0x3FF) < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[(v & 0x3FF) >> 5] |= (1U << (v & 31));
        }
        break;
    default:
        break;
    }
    armada_xp_mpic_update(s);
}

static uint64_t armada_xp_mpic_alias_read(void *opaque, hwaddr offset, unsigned size)
{
    return armada_xp_mpic_cpu_read(opaque, offset + 0x70, size);
}

static void armada_xp_mpic_alias_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    armada_xp_mpic_cpu_write(opaque, offset + 0x70, val, size);
}

static const MemoryRegionOps armada_xp_mpic_alias_ops = {
    .read = armada_xp_mpic_alias_read,
    .write = armada_xp_mpic_alias_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static const MemoryRegionOps armada_xp_mpic_main_ops = {
    .read = armada_xp_mpic_main_read,
    .write = armada_xp_mpic_main_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static const MemoryRegionOps armada_xp_mpic_cpu_ops = {
    .read = armada_xp_mpic_cpu_read,
    .write = armada_xp_mpic_cpu_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static Property armada_xp_mpic_properties[] = {
    DEFINE_PROP_UINT32("num-cpus", ArmadaXpMpicState, num_cpus, 1),
    DEFINE_PROP_END_OF_LIST(),
};

static void armada_xp_mpic_init(Object *obj)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    s->num_cpus = 1;
    qdev_init_gpio_in(DEVICE(obj), armada_xp_mpic_set_irq, DROBO_AXP_MPIC_NUM_IRQS);
    for (int c = 0; c < DROBO_AXP_MAX_CPUS; c++) {
        sysbus_init_irq(sbd, &s->parent_irq[c]);
    }
    memory_region_init_io(&s->main_iomem, obj, &armada_xp_mpic_main_ops, s, "armada-xp-mpic-main", 0x400);
    memory_region_init_io(&s->cpu_iomem, obj, &armada_xp_mpic_cpu_ops, s, "armada-xp-mpic-cpu", 0x100);
    memory_region_init_io(&s->cpu_alias_iomem, obj, &armada_xp_mpic_alias_ops, s, "armada-xp-mpic-cpu-alias", 0x90);
    sysbus_init_mmio(sbd, &s->main_iomem);
    sysbus_init_mmio(sbd, &s->cpu_iomem);
    sysbus_init_mmio(sbd, &s->cpu_alias_iomem);
}

static void armada_xp_mpic_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    device_class_set_props(dc, armada_xp_mpic_properties);
}

static const TypeInfo armada_xp_mpic_info = {
    .name = TYPE_ARMADA_XP_MPIC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpMpicState),
    .instance_init = armada_xp_mpic_init,
    .class_init = armada_xp_mpic_class_init,
};

static void armada_xp_mpic_register_types(void)
{
    type_register_static(&armada_xp_mpic_info);
}

type_init(armada_xp_mpic_register_types)
