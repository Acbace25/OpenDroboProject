/*
 * Marvell Armada XP / Armada 385 / Kirkwood Hardware XOR Engine (`mvXor`) QEMU Model
 *
 * Mapped at `+0x60000` (size 0x1000, MPIC IRQ 51).
 * Used by Drobo BeyondRAID (`runesa.vxe`) and Linux `mv_xor` for RAID parity/memcpy DMA.
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "exec/cpu-common.h"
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
    uint32_t init_val_lo;
    uint32_t init_val_hi;
};

static void axp_mvxor_run_dma(ArmadaXpMvXorState *s, int ch)
{
    /* Execute Marvell XOR/DMA/MemInit descriptor chain directly in guest physical RAM! */
    uint32_t mode = s->cfg[ch] & 0x7U;
    uint32_t desc_addr = s->next_desc[ch];
    int safety = 0;

    while (desc_addr != 0 && safety++ < 64) {
        uint32_t desc[14];
        cpu_physical_memory_read(desc_addr, desc, sizeof(desc));
        uint32_t desc_cmd = le32_to_cpu(desc[2]);
        uint32_t next_p   = le32_to_cpu(desc[3]);
        uint32_t bcnt     = le32_to_cpu(desc[4]);
        uint32_t dst_addr = le32_to_cpu(desc[5]);
        uint32_t src0     = le32_to_cpu(desc[6]);

        if (bcnt > 0 && bcnt <= (4U * 1024U * 1024U) && dst_addr != 0) {
            uint8_t *buf = g_malloc0(bcnt);
            if (mode == 2U && src0 != 0) {
                /* DMA memcpy */
                cpu_physical_memory_read(src0, buf, bcnt);
                cpu_physical_memory_write(dst_addr, buf, bcnt);
            } else if (mode == 4U) {
                /* Memory Init (memset / memzero) */
                if (s->init_val_lo != 0 || s->init_val_hi != 0) {
                    for (uint32_t i = 0; i + 8 <= bcnt; i += 8) {
                        stl_le_p(buf + i, s->init_val_lo);
                        stl_le_p(buf + i + 4, s->init_val_hi);
                    }
                }
                cpu_physical_memory_write(dst_addr, buf, bcnt);
            } else if (mode == 0U) {
                /* Multi-source RAID XOR */
                uint8_t *tmp = g_malloc(bcnt);
                for (int si = 0; si < 8; si++) {
                    if (desc_cmd & (1U << si)) {
                        uint32_t sa = le32_to_cpu(desc[6 + si]);
                        if (sa != 0) {
                            cpu_physical_memory_read(sa, tmp, bcnt);
                            for (uint32_t i = 0; i < bcnt; i++) {
                                buf[i] ^= tmp[i];
                            }
                        }
                    }
                }
                cpu_physical_memory_write(dst_addr, buf, bcnt);
                g_free(tmp);
            }
            g_free(buf);
        }

        /* Mark descriptor DONE (bit 30 = OWN_SUCCESS) */
        uint32_t st = cpu_to_le32(le32_to_cpu(desc[0]) | (1U << 30));
        cpu_physical_memory_write(desc_addr, &st, sizeof(st));
        s->cur_desc[ch] = desc_addr;
        s->byte_cnt[ch] = 0;
        desc_addr = next_p;
    }
}

static void axp_mvxor_update_irq(ArmadaXpMvXorState *s)
{
    qemu_set_irq(s->irq, (s->cause & s->mask) ? 1 : 0);
}

static uint64_t axp_mvxor_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMvXorState *s = ARMADA_XP_MVXOR(opaque);
    /* MV78200 / Kirkwood XOR Engine places Unit 0 at +0x800..+0x9FF (+0x930=cause, +0xA00=next_desc) */
    if (offset >= 0x800 && offset < 0xC00) {
        if (offset == 0x930) { return s->cause | 0x00030003U; }
        if (offset == 0x934) { return s->mask; }
        offset -= 0x800;
    }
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

    if (offset >= 0x800 && offset < 0xC00) {
        if (offset == 0x930) { s->cause &= v; axp_mvxor_update_irq(s); return; }
        if (offset == 0x934) { s->mask = v; axp_mvxor_update_irq(s); return; }
        offset -= 0x800;
    }

    switch (offset) {
    case 0x000: s->cfg[0] = v; break;
    case 0x004: s->cfg[1] = v; break;
    case 0x020:
        s->act[0] = v & ~1U; /* Self-clearing START bit */
        if (v & 1U) {
            axp_mvxor_run_dma(s, 0);
            s->cause |= 0x00000003U; /* EOD + EOC channel 0 */
        }
        break;
    case 0x024:
        s->act[1] = v & ~1U;
        if (v & 1U) {
            axp_mvxor_run_dma(s, 1);
            s->cause |= 0x00030000U; /* EOD + EOC channel 1 */
        }
        break;
    case 0x030: s->cause &= v; break; /* Write-0-to-clear */
    case 0x034: s->mask = v; break;
    case 0x200: s->next_desc[0] = v; break;
    case 0x204: s->next_desc[1] = v; break;
    case 0x220: s->byte_cnt[0] = v; break;
    case 0x224: s->byte_cnt[1] = v; break;
    case 0x2D0: s->init_val_lo = v; break;
    case 0x2D4: s->init_val_hi = v; break;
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
