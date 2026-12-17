/*
 * Marvell Armada XP (MV78460) MPIC Interrupt Controller + SHMQueue Doorbell QEMU Model
 *
 * Derived from Drobo 5N 4.2.1 `VXI2` symbols:
 *   `vxbArmadaXpIntCtlrInitCore`  (0x01096138)
 *   `vxbArmadaXpIntCtlrInstInit`  (0x0109632C)
 *   `vxbmvArmadaXpIntCtlrEnable`  (0x010969EC)
 *   `shmDoorbellISR`              (0x010B6340) -> 0xD0020A04 / 0xD0021878 / 0xD002187C
 *
 * Exposes two MMIO regions:
 *   Region 0 (Main MPIC, 0xD0020A00, size 0x400): Control, Set/Clear Enable, Source Ctl
 *   Region 1 (Per-CPU,   0xD0021800, size 0x100): IACK (0xB4), Set/Clear Mask, Doorbell (0x78/0x7C)
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMpicState, ARMADA_XP_MPIC)

struct ArmadaXpMpicState {
    SysBusDevice parent_obj;
    MemoryRegion main_iomem;
    MemoryRegion cpu_iomem;
    qemu_irq parent_irq;

    uint32_t ctrl;
    uint32_t pending[4];      /* 128 IRQ pending bitmap */
    uint32_t enabled[4];      /* 128 IRQ enable bitmap */
    uint32_t source_ctl[128]; /* Per-IRQ priority & affinity */
    uint32_t doorbell_cause;  /* 0xD0021878 (SHMQueue AMP Core0 <-> Linux) */
    uint32_t doorbell_mask;   /* 0xD002187C */
};

static int armada_xp_mpic_highest_irq(ArmadaXpMpicState *s)
{
    for (int w = 0; w < 4; w++) {
        uint32_t active = s->pending[w] & s->enabled[w];
        if (active) {
            return w * 32 + ctz32(active);
        }
    }
    if (s->doorbell_cause & s->doorbell_mask) {
        return 1; /* Per-CPU doorbell summary IRQ */
    }
    return 0x3FF; /* Spurious */
}

static void armada_xp_mpic_update(ArmadaXpMpicState *s)
{
    bool raise = armada_xp_mpic_highest_irq(s) != 0x3FF;
    qemu_set_irq(s->parent_irq, raise ? 1 : 0);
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
        /* Software Triggered Interrupt / Outbound Doorbell (0xD0020A04) */
        unsigned irq = v & 0x3FF;
        if (irq < DROBO_AXP_MPIC_NUM_IRQS) {
            s->pending[irq >> 5] |= (1U << (irq & 31));
        }
    } else if (offset == 0x30) {
        /* INT_SET_ENABLE (writes IRQ number to enable) */
        unsigned irq = v & 0x3FF;
        if (irq < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[irq >> 5] |= (1U << (irq & 31));
        }
    } else if (offset == 0x34) {
        /* INT_CLEAR_ENABLE */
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
    switch (offset) {
    case 0x78: /* IN_DOORBELL_CAUSE (0xD0021878, SHMQueue) */
        return s->doorbell_cause;
    case 0x7C: /* IN_DOORBELL_MASK (0xD002187C, SHMQueue) */
        return s->doorbell_mask;
    case 0xB4: /* INT_ACK */
        return (uint64_t)armada_xp_mpic_highest_irq(s);
    default:
        return 0;
    }
}

static void armada_xp_mpic_cpu_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(opaque);
    uint32_t v = (uint32_t)val;

    switch (offset) {
    case 0x78: /* Clear doorbell cause bits (write-0-to-clear on Armada XP) */
        s->doorbell_cause &= v;
        break;
    case 0x7C:
        s->doorbell_mask = v;
        break;
    case 0xB0: /* INT_CLEAR_MASK (unmask IRQ) */
        if ((v & 0x3FF) < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[(v & 0x3FF) >> 5] |= (1U << (v & 31));
        }
        break;
    case 0xB4: /* INT_SET_MASK (mask IRQ) */
        if ((v & 0x3FF) < DROBO_AXP_MPIC_NUM_IRQS) {
            s->enabled[(v & 0x3FF) >> 5] &= ~(1U << (v & 31));
        }
        break;
    default:
        break;
    }
    armada_xp_mpic_update(s);
}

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

static void armada_xp_mpic_init(Object *obj)
{
    ArmadaXpMpicState *s = ARMADA_XP_MPIC(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    qdev_init_gpio_in(DEVICE(obj), armada_xp_mpic_set_irq, DROBO_AXP_MPIC_NUM_IRQS);
    sysbus_init_irq(sbd, &s->parent_irq);
    memory_region_init_io(&s->main_iomem, obj, &armada_xp_mpic_main_ops, s, "armada-xp-mpic-main", 0x400);
    memory_region_init_io(&s->cpu_iomem, obj, &armada_xp_mpic_cpu_ops, s, "armada-xp-mpic-cpu", 0x100);
    sysbus_init_mmio(sbd, &s->main_iomem);
    sysbus_init_mmio(sbd, &s->cpu_iomem);
}

static const TypeInfo armada_xp_mpic_info = {
    .name = TYPE_ARMADA_XP_MPIC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpMpicState),
    .instance_init = armada_xp_mpic_init,
};

static void armada_xp_mpic_register_types(void)
{
    type_register_static(&armada_xp_mpic_info);
}

type_init(armada_xp_mpic_register_types)
