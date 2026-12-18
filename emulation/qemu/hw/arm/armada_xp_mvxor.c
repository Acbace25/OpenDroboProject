/*
 * Marvell Armada XP / Armada 385 / Kirkwood Hardware XOR Engine (`mvXor`) QEMU Model
 *
 * Mapped at `+0x60000` (size 0x1000, MPIC IRQ 51).
 * Used by Drobo BeyondRAID (`runesa.vxe`) and Linux `mv_xor` for RAID parity/memcpy DMA.
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMvXorState, ARMADA_XP_MVXOR)

struct ArmadaXpMvXorState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;

    uint32_t cfg[2];
    uint32_t act[2];
    uint32_t cause;
    uint32_t mask;
    uint32_t next_desc[2];
    uint32_t cur_desc[2];
    uint32_t byte_cnt[2];
};

static void axp_mvxor_update_irq(ArmadaXpMvXorState *s)
{
    qemu_set_irq(s->irq, (s->cause & s->mask) ? 1 : 0);
}

static uint64_t axp_mvxor_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMvXorState *s = ARMADA_XP_MVXOR(opaque);
    switch (offset) {
    case 0x000: return s->cfg[0];
    case 0x004: return s->cfg[1];
    case 0x020: return s->act[0];
    case 0x024: return s->act[1];
    case 0x030: return s->cause;
    case 0x034: return s->mask;
    case 0x200: return s->next_desc[0];
    case 0x204: return s->next_desc[1];
    case 0x210: return s->cur_desc[0];
    case 0x214: return s->cur_desc[1];
    case 0x220: return s->byte_cnt[0];
    case 0x224: return s->byte_cnt[1];
    default:    return 0;
    }
}

static void axp_mvxor_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMvXorState *s = ARMADA_XP_MVXOR(opaque);
    uint32_t v = (uint32_t)val;

    switch (offset) {
    case 0x000: s->cfg[0] = v; break;
    case 0x004: s->cfg[1] = v; break;
    case 0x020:
        s->act[0] = v & ~1U; /* Self-clearing START bit */
        if (v & 1U) {
            s->cur_desc[0] = s->next_desc[0];
            s->byte_cnt[0] = 0;
            s->cause |= (1U << 1); /* EOC channel 0 */
        }
        break;
    case 0x024:
        s->act[1] = v & ~1U;
        if (v & 1U) {
            s->cur_desc[1] = s->next_desc[1];
            s->byte_cnt[1] = 0;
            s->cause |= (1U << 17); /* EOC channel 1 */
        }
        break;
    case 0x030: s->cause &= v; break; /* Write-0-to-clear */
    case 0x034: s->mask = v; break;
    case 0x200: s->next_desc[0] = v; break;
    case 0x204: s->next_desc[1] = v; break;
    case 0x220: s->byte_cnt[0] = v; break;
    case 0x224: s->byte_cnt[1] = v; break;
    default:    break;
    }
    axp_mvxor_update_irq(s);
}

static const MemoryRegionOps axp_mvxor_ops = {
    .read = axp_mvxor_read,
    .write = axp_mvxor_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void armada_xp_mvxor_init(Object *obj)
{
    ArmadaXpMvXorState *s = ARMADA_XP_MVXOR(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    sysbus_init_irq(sbd, &s->irq);
    memory_region_init_io(&s->iomem, obj, &axp_mvxor_ops, s, "armada-xp-mvxor", 0x1000);
    sysbus_init_mmio(sbd, &s->iomem);
}

static const TypeInfo armada_xp_mvxor_info = {
    .name = TYPE_ARMADA_XP_MVXOR,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpMvXorState),
    .instance_init = armada_xp_mvxor_init,
};

static void armada_xp_mvxor_register_types(void)
{
    type_register_static(&armada_xp_mvxor_info);
}

type_init(armada_xp_mvxor_register_types)
