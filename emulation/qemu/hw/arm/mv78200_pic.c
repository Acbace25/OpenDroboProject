/*
 * Marvell Discovery Innovation MV78200 / MV78100 & Kirkwood 88F6281 / Orion 88F5182
 * Dual-Core Interrupt Controller (`+0x20200` / `+0x24200`), CPU Bridge Timer/Watchdog
 * Interrupt Controller (`+0x20110` / `+0x24110`), and AMP Inter-Core Doorbell (`+0x20400` / `+0x24400`)
 *
 * Reverse-engineered and byte-verified directly against live Drobo B800fs (`FW 2.1.8`)
 * decompressed `Fugitoid.release.bin` (`VxWorks 6.3` `WIND 2.9`: `0x100B4..0x100C0`,
 * `0x3A864`, `0x53344`, `0x5830C..0x58310`, `0x7669C`) and `Linux 2.6.22.18` `vmlinux`
 * (`mv78xx0_init_irq` @ `0x8800BAF0..0x8800BB54`, `plat_serial8250_port` @ `+0x318730`:
 * `UART0 = IRQ 12`, `UART1 = IRQ 13`, `UART2 = IRQ 14`, `Bridge = IRQ 1`, `Doorbell = IRQ 2`).
 *
 * Per-CPU MMIO bank layout (`+0x20100` for CPU 0, `+0x24100` for CPU 1, size `0x400` each):
 *   +0x000 (+0x20100): CPU_CONFIG
 *   +0x004 (+0x20104): CPU_CTRL_STAT
 *   +0x008 (+0x20108): RSTOUTn_MASK
 *   +0x00C (+0x2010C): SYS_SOFT_RST
 *   +0x010 (+0x20110): BRIDGE_INT_CAUSE (bit 1 = Timer0, bit 2 = Timer1, bit 3 = WDT; W0C)
 *   +0x014 (+0x20114): BRIDGE_INT_MASK  (asserts Main Low IRQ 1 when cause & mask != 0)
 *   +0x100 (+0x20200): MAIN_ERR_CAUSE   (IRQs 64..95; Kirkwood mode: MAIN_LOW_CAUSE)
 *   +0x104 (+0x20204): MAIN_LOW_CAUSE   (IRQs 0..31: bit0=Err, bit1=Bridge, bit2=Doorbell)
 *   +0x108 (+0x20208): MAIN_HIGH_CAUSE  (IRQs 32..63)
 *   +0x10C (+0x2020C): IRQ_ERR_MASK
 *   +0x110 (+0x20210): IRQ_LOW_MASK
 *   +0x114 (+0x20214): IRQ_HIGH_MASK
 *   +0x118 (+0x20218): IRQ_SELECT_CAUSE (bit30=Low active, bit31=High active)
 *   +0x300 (+0x20400): IN_DOORBELL_CAUSE (Dual-CPU AMP Core 0 <-> Core 1 SHMQueue doorbell)
 *   +0x304 (+0x20404): IN_DOORBELL_MASK  (asserts Main Low IRQ 2 when cause & mask != 0)
 *
 * Inbound GPIO IRQ lines (0..97):
 *   0..31  -> Shared Main Low IRQs (e.g. 5=XOR0, 12=UART0, 13=UART1, 14=UART2, 16..18=USB0..2, 22..23=TWSI0..1)
 *   32..63 -> Shared Main High IRQs (e.g. 32=PEX0, 36=PEX1, 40=GE0, 41=GE1, 54=SATA)
 *   64..95 -> Shared Main Error IRQs
 *   96     -> Bridge Timer0 tick (sets bit 1 in BRIDGE_INT_CAUSE)
 *   97     -> Bridge Timer1 tick (sets bit 2 in BRIDGE_INT_CAUSE)
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

#define MV78200_MAX_CORES 2
#define MV78200_NUM_GPIO_IN 99

OBJECT_DECLARE_SIMPLE_TYPE(Mv78200PicState, MV78200_PIC)

typedef struct {
    uint32_t cpu_cfg[4];     /* +0x100..+0x10C */
    uint32_t bridge_cause;   /* +0x110 */
    uint32_t bridge_mask;    /* +0x114 */
    uint32_t err_mask;       /* +0x20C */
    uint32_t low_mask;       /* +0x210 */
    uint32_t high_mask;      /* +0x214 */
    uint32_t fiq_err_mask;   /* +0x21C */
    uint32_t fiq_low_mask;   /* +0x220 */
    uint32_t fiq_high_mask;  /* +0x224 */
    uint32_t doorbell_cause; /* +0x400 */
    uint32_t doorbell_mask;  /* +0x404 */
} Mv78200CorePic;

struct Mv78200PicState {
    SysBusDevice parent_obj;
    MemoryRegion core_iomem[MV78200_MAX_CORES];
    qemu_irq parent_irq[MV78200_MAX_CORES];

    uint32_t num_cpus;
    bool kirkwood_layout;
    uint32_t shared_low;
    uint32_t shared_high;
    uint32_t shared_err;
    Mv78200CorePic core[MV78200_MAX_CORES];
};

static uint32_t mv78200_pic_low_cause(const Mv78200PicState *s, int c)
{
    uint32_t low = s->shared_low & ~0x07U;
    if (s->shared_err & s->core[c].err_mask) {
        low |= (1U << 0); /* IRQ 0: Error summary */
    }
    if (s->core[c].bridge_cause & s->core[c].bridge_mask) {
        if (s->core[c].bridge_cause & s->core[c].bridge_mask & 0x0EU) {
            low |= (1U << 1); /* IRQ 1: CPU Bridge Timer0/Timer1/WDT */
        }
        if (s->core[c].bridge_cause & s->core[c].bridge_mask & 0x40U) {
            low |= (1U << 10); /* IRQ 10: MV78200 CPU 1 Timer2/3 (bit 6 in +0x24110) */
        }
    }
    if (s->core[c].doorbell_cause & s->core[c].doorbell_mask) {
        low |= (1U << 2); /* IRQ 2: Host-to-CPU Inbound Doorbell */
    }
    return low;
}

static void mv78200_pic_update(Mv78200PicState *s)
{
    if (s->num_cpus <= 1) {
        /* Single-CPU boot: deliver BOTH Core 0 (VxWorks) and Core 1 (B800fs Linux whoAmI=1) IRQs to CPU 0! */
        bool active = false;
        for (int c = 0; c < MV78200_MAX_CORES; c++) {
            if ((mv78200_pic_low_cause(s, c) & s->core[c].low_mask) ||
                (s->shared_high & s->core[c].high_mask) ||
                (s->shared_err & s->core[c].err_mask)) {
                active = true;
            }
        }
        qemu_set_irq(s->parent_irq[0], active ? 1 : 0);
        return;
    }
    for (uint32_t c = 0; c < s->num_cpus && c < MV78200_MAX_CORES; c++) {
        uint32_t low_active = mv78200_pic_low_cause(s, (int)c) & s->core[c].low_mask;
        uint32_t high_active = s->shared_high & s->core[c].high_mask;
        uint32_t err_active = s->shared_err & s->core[c].err_mask;
        qemu_set_irq(s->parent_irq[c], (low_active || high_active || err_active) ? 1 : 0);
    }
}

static void mv78200_pic_set_irq(void *opaque, int irq, int level)
{
    Mv78200PicState *s = MV78200_PIC(opaque);
    if (irq < 0 || irq >= MV78200_NUM_GPIO_IN) {
        return;
    }
    if (irq >= 96 && irq <= 98) {
        /* Bridge Timer0 (bit 1), Timer1 (bit 2), MV78200 Timer2/3 (bit 6 = 0x40) */
        uint32_t bit = (irq == 96) ? (1U << 1) : ((irq == 97) ? (1U << 2) : (1U << 6));
        if (level) {
            for (int c = 0; c < MV78200_MAX_CORES; c++) {
                s->core[c].bridge_cause |= bit;
            }
        }
        mv78200_pic_update(s);
        return;
    }
    if (irq < 32) {
        if (level) {
            s->shared_low |= (1U << irq);
        } else {
            s->shared_low &= ~(1U << irq);
        }
    } else if (irq < 64) {
        uint32_t bit = 1U << (irq - 32);
        if (level) {
            s->shared_high |= bit;
        } else {
            s->shared_high &= ~bit;
        }
    } else {
        uint32_t bit = 1U << (irq - 64);
        if (level) {
            s->shared_err |= bit;
        } else {
            s->shared_err &= ~bit;
        }
    }
    mv78200_pic_update(s);
}

static uint64_t mv78200_pic_core_read(Mv78200PicState *s, int c, hwaddr offset)
{
    const Mv78200CorePic *cp = &s->core[c];
    uint32_t low = mv78200_pic_low_cause(s, c);
    uint32_t high = s->shared_high;

    if (offset < 0x10) {
        return cp->cpu_cfg[offset >> 2];
    }
    if (offset == 0x10) { /* +0x20110: BRIDGE_INT_CAUSE */
        return cp->bridge_cause;
    }
    if (offset == 0x14) { /* +0x20114: BRIDGE_INT_MASK */
        return cp->bridge_mask;
    }

    if (s->kirkwood_layout) {
        /* Kirkwood 88F6281 / Orion 88F5182 layout (+0x20200=LowCause, +0x20204=LowMask, +0x20210=HighCause, +0x20214=HighMask) */
        switch (offset) {
        case 0x100: return low;
        case 0x104: return cp->low_mask;
        case 0x110: return high;
        case 0x114: return cp->high_mask;
        default: break;
        }
    }

    /* MV78200 / MV78100 Discovery Innovation layout */
    switch (offset) {
    case 0x100: /* +0x20200: MAIN_ERR_CAUSE */
        return s->shared_err;
    case 0x104: /* +0x20204: MAIN_LOW_CAUSE */
        return low;
    case 0x108: /* +0x20208: MAIN_HIGH_CAUSE */
        return high;
    case 0x10C: /* +0x2020C: IRQ_ERR_MASK */
        return cp->err_mask;
    case 0x110: /* +0x20210: IRQ_LOW_MASK */
        return cp->low_mask;
    case 0x114: /* +0x20214: IRQ_HIGH_MASK */
        return cp->high_mask;
    case 0x118: { /* +0x20218: IRQ_SELECT_CAUSE */
        uint32_t lm = low & cp->low_mask;
        uint32_t hm = high & cp->high_mask;
        uint32_t sel = 0;
        if (lm && hm) {
            sel = (lm & 0x3FFFFFFFU) | (1U << 31) | (1U << 30);
        } else if (lm) {
            sel = (lm & 0x3FFFFFFFU); /* bit 30 == 0 -> Low word selected */
        } else if (hm) {
            sel = (hm & 0x3FFFFFFFU) | (1U << 30); /* bit 30 == 1 -> High word selected */
        }
        return sel;
    }
    case 0x11C: return cp->fiq_err_mask;
    case 0x120: return cp->fiq_low_mask;
    case 0x124: return cp->fiq_high_mask;
    case 0x300: /* +0x20400: IN_DOORBELL_CAUSE */
        return cp->doorbell_cause;
    case 0x304: /* +0x20404: IN_DOORBELL_MASK */
        return cp->doorbell_mask;
    default:
        return 0;
    }
}

static void mv78200_pic_core_write(Mv78200PicState *s, int c, hwaddr offset, uint32_t v)
{
    Mv78200CorePic *cp = &s->core[c];

    if (offset < 0x10) {
        cp->cpu_cfg[offset >> 2] = v;
        return;
    }
    if (offset == 0x10) { /* +0x20110: BRIDGE_INT_CAUSE (write-0-to-clear) */
        cp->bridge_cause &= v;
        mv78200_pic_update(s);
        return;
    }
    if (offset == 0x14) { /* +0x20114: BRIDGE_INT_MASK */
        cp->bridge_mask = v;
        mv78200_pic_update(s);
        return;
    }

    if (s->kirkwood_layout) {
        switch (offset) {
        case 0x100: s->shared_low &= v; mv78200_pic_update(s); return;
        case 0x104: cp->low_mask = v; mv78200_pic_update(s); return;
        case 0x110: s->shared_high &= v; mv78200_pic_update(s); return;
        case 0x114: cp->high_mask = v; mv78200_pic_update(s); return;
        default: break;
        }
    }

    switch (offset) {
    case 0x100: s->shared_err &= v; break;
    case 0x10C: cp->err_mask = v; break;
    case 0x110: cp->low_mask = v; break;
    case 0x114: cp->high_mask = v; break;
    case 0x11C: cp->fiq_err_mask = v; break;
    case 0x120: cp->fiq_low_mask = v; break;
    case 0x124: cp->fiq_high_mask = v; break;
    case 0x300: /* +0x20400 / +0x24400: Doorbell Cause (W0C for own bits, or set from peer!) */
        cp->doorbell_cause &= v;
        break;
    case 0x304:
        cp->doorbell_mask = v;
        break;
    case 0x308: /* Outbound doorbell trigger to peer core */
        s->core[(c ^ 1) & 1].doorbell_cause |= v;
        break;
    default:
        break;
    }
    mv78200_pic_update(s);
}

static uint64_t mv78200_pic_c0_read(void *opaque, hwaddr off, unsigned sz)
{
    return mv78200_pic_core_read(MV78200_PIC(opaque), 0, off);
}
static void mv78200_pic_c0_write(void *opaque, hwaddr off, uint64_t v, unsigned sz)
{
    mv78200_pic_core_write(MV78200_PIC(opaque), 0, off, (uint32_t)v);
}
static uint64_t mv78200_pic_c1_read(void *opaque, hwaddr off, unsigned sz)
{
    return mv78200_pic_core_read(MV78200_PIC(opaque), 1, off);
}
static void mv78200_pic_c1_write(void *opaque, hwaddr off, uint64_t v, unsigned sz)
{
    mv78200_pic_core_write(MV78200_PIC(opaque), 1, off, (uint32_t)v);
}

static const MemoryRegionOps mv78200_pic_c0_ops = {
    .read = mv78200_pic_c0_read,
    .write = mv78200_pic_c0_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};
static const MemoryRegionOps mv78200_pic_c1_ops = {
    .read = mv78200_pic_c1_read,
    .write = mv78200_pic_c1_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static void mv78200_pic_init(Object *obj)
{
    Mv78200PicState *s = MV78200_PIC(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    qdev_init_gpio_in(DEVICE(obj), mv78200_pic_set_irq, MV78200_NUM_GPIO_IN);
    for (int c = 0; c < MV78200_MAX_CORES; c++) {
        sysbus_init_irq(sbd, &s->parent_irq[c]);
    }
    memory_region_init_io(&s->core_iomem[0], obj, &mv78200_pic_c0_ops, s,
                          "mv78200-pic-core0", 0x400);
    memory_region_init_io(&s->core_iomem[1], obj, &mv78200_pic_c1_ops, s,
                          "mv78200-pic-core1", 0x400);
    sysbus_init_mmio(sbd, &s->core_iomem[0]);
    sysbus_init_mmio(sbd, &s->core_iomem[1]);
}

static Property mv78200_pic_properties[] = {
    DEFINE_PROP_UINT32("num-cpus", Mv78200PicState, num_cpus, 1),
    DEFINE_PROP_BOOL("kirkwood-layout", Mv78200PicState, kirkwood_layout, false),
    DEFINE_PROP_END_OF_LIST(),
};

static void mv78200_pic_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    device_class_set_props(dc, mv78200_pic_properties);
}

static const TypeInfo mv78200_pic_info = {
    .name = TYPE_MV78200_PIC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(Mv78200PicState),
    .instance_init = mv78200_pic_init,
    .class_init = mv78200_pic_class_init,
};

static void mv78200_pic_register_types(void)
{
    type_register_static(&mv78200_pic_info);
}

type_init(mv78200_pic_register_types)
