/*
 * Marvell Armada XP (MV78460) Global & Local Counter/Timers QEMU Model
 *
 * Derived from Drobo 5N 4.2.1 `VXI2` symbols:
 *   `mvCntmrLoad` (0x01027954), `mvCntmrRead` (0x01027A90), `vxCntmrIntCtrlInit` (0x0100D134)
 *   Mapped at `0xD0020300` (Global Timers, 25 MHz fabric clock) + `0xD0021040` (Local Timers).
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/ptimer.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

#define AXP_TIMER_FREQ_HZ 25000000U

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpTimersState, ARMADA_XP_TIMERS)

struct ArmadaXpTimersState {
    SysBusDevice parent_obj;
    MemoryRegion global_iomem;
    MemoryRegion local_iomem;
    qemu_irq irq[4]; /* 0=Global0 (IRQ 37), 1=Global1 (IRQ 38), 2=Local0 (IRQ 5), 3=MV78200 Timer2/3 */
    ptimer_state *ptimer[4];

    uint32_t ctrl;
    uint32_t events;
    uint32_t reload[4];
    uint32_t local_ctrl;
    uint32_t local_events;
    uint32_t local_reload;
    uint32_t local_val;
    bool fixed_tclk_200m; /* MV78200: bit 11 is NOT 25 MHz prescaler; Timer0 always ticks at 200 MHz TClk */
};

static void axp_local_timer0_tick(void *opaque)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    s->local_events |= (1U << 0);
    qemu_irq_raise(s->irq[2]);
}

static void axp_timer2_tick(void *opaque)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    s->events |= (1U << 16);
    qemu_irq_pulse(s->irq[3]);
    if (s->ctrl & (1U << 7)) {
        ptimer_set_count(s->ptimer[3], s->reload[2] ? s->reload[2] : 2000000U);
    }
}

static void axp_timer0_tick(void *opaque)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    s->events |= (1U << 0);
    if (s->fixed_tclk_200m) {
        /* MV78200 latches Timer0 in CPU Bridge Cause (+0x20110/+0x24110), not +0x20304 */
        qemu_irq_pulse(s->irq[0]);
    } else {
        qemu_irq_raise(s->irq[0]);
    }
    if (s->ctrl & (1U << 1)) { /* Auto-reload */
        ptimer_set_count(s->ptimer[0], s->reload[0] ? s->reload[0] : 250000U);
    }
}

static void axp_timer1_tick(void *opaque)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    s->events |= (1U << 8);
    if (s->fixed_tclk_200m) {
        qemu_irq_pulse(s->irq[1]);
    } else {
        qemu_irq_raise(s->irq[1]);
    }
    if (s->ctrl & (1U << 3)) { /* Auto-reload */
        ptimer_set_count(s->ptimer[1], s->reload[1] ? s->reload[1] : 250000U);
    }
}

static uint64_t axp_timers_global_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    switch (offset) {
    case 0x00: return s->ctrl;
    case 0x04: return s->events;
    case 0x10: return s->reload[0];
    case 0x14: {
        uint32_t cnt = (uint32_t)ptimer_get_count(s->ptimer[0]);
        if (cnt == 0 && !(s->ctrl & (1U << 0))) {
            /* Free-running 25 MHz down-counter (U-Boot/MV78200 mvOsDelay reads Timer0 directly) */
            return (uint32_t)(0U - (uint64_t)(qemu_clock_get_ns(QEMU_CLOCK_VIRTUAL) / 40ULL));
        }
        return cnt;
    }
    case 0x18: return s->reload[1];
    case 0x1C: return (uint32_t)ptimer_get_count(s->ptimer[1]);
    case 0x20: return s->reload[2];
    case 0x24: return (uint32_t)ptimer_get_count(s->ptimer[3]);
    case 0x28: return s->reload[3];
    case 0x2C: return (uint32_t)ptimer_get_count(s->ptimer[3]);
    default:   return 0;
    }
}

static void axp_timers_global_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    uint32_t v = (uint32_t)val;

    switch (offset) {
    case 0x00:
        s->ctrl = v;
        ptimer_transaction_begin(s->ptimer[0]);
        ptimer_set_freq(s->ptimer[0],
                        (!s->fixed_tclk_200m && (v & (1U << 11)))
                            ? AXP_TIMER_FREQ_HZ
                            : (AXP_TIMER_FREQ_HZ * 10U));
        if (v & (1U << 0)) {
            ptimer_run(s->ptimer[0], !(v & (1U << 1)));
        } else {
            ptimer_stop(s->ptimer[0]);
        }
        ptimer_transaction_commit(s->ptimer[0]);

        ptimer_transaction_begin(s->ptimer[1]);
        ptimer_set_freq(s->ptimer[1],
                        (!s->fixed_tclk_200m && (v & (1U << 12)))
                            ? AXP_TIMER_FREQ_HZ
                            : (AXP_TIMER_FREQ_HZ * 10U));
        if (v & (1U << 2)) {
            ptimer_run(s->ptimer[1], !(v & (1U << 3)));
        } else {
            ptimer_stop(s->ptimer[1]);
        }
        ptimer_transaction_commit(s->ptimer[1]);

        /* MV78200 Timer 2 (ctrl bits 6..7) / Timer 3 (ctrl bits 8..9) */
        ptimer_transaction_begin(s->ptimer[3]);
        ptimer_set_freq(s->ptimer[3], 200000000U);
        if (v & ((1U << 6) | (1U << 8))) {
            ptimer_run(s->ptimer[3], !(v & ((1U << 7) | (1U << 9))));
        } else {
            ptimer_stop(s->ptimer[3]);
        }
        ptimer_transaction_commit(s->ptimer[3]);
        break;
    case 0x04: /* Write-0-to-clear event status */
        s->events &= v;
        if (!(s->events & (1U << 0))) { qemu_irq_lower(s->irq[0]); }
        if (!(s->events & (1U << 8))) { qemu_irq_lower(s->irq[1]); }
        break;
    case 0x10:
        s->reload[0] = v;
        ptimer_transaction_begin(s->ptimer[0]);
        ptimer_set_limit(s->ptimer[0], v ? v : 250000U, 0);
        ptimer_transaction_commit(s->ptimer[0]);
        break;
    case 0x14:
        ptimer_transaction_begin(s->ptimer[0]);
        if (s->reload[0] == 0) {
            ptimer_set_limit(s->ptimer[0], v ? v : 1U, 1);
        } else {
            ptimer_set_count(s->ptimer[0], v);
        }
        if (s->ctrl & (1U << 0)) {
            ptimer_run(s->ptimer[0], !(s->ctrl & (1U << 1)));
        }
        ptimer_transaction_commit(s->ptimer[0]);
        break;
    case 0x18:
        s->reload[1] = v;
        ptimer_transaction_begin(s->ptimer[1]);
        ptimer_set_limit(s->ptimer[1], v ? v : 250000U, 0);
        ptimer_transaction_commit(s->ptimer[1]);
        break;
    case 0x1C:
        ptimer_transaction_begin(s->ptimer[1]);
        if (s->reload[1] == 0) {
            ptimer_set_limit(s->ptimer[1], v ? v : 1U, 1);
        } else {
            ptimer_set_count(s->ptimer[1], v);
        }
        if (s->ctrl & (1U << 2)) {
            ptimer_run(s->ptimer[1], !(s->ctrl & (1U << 3)));
        }
        ptimer_transaction_commit(s->ptimer[1]);
        break;
    case 0x20:
    case 0x28:
        s->reload[offset == 0x20 ? 2 : 3] = v;
        ptimer_transaction_begin(s->ptimer[3]);
        ptimer_set_limit(s->ptimer[3], v ? v : 2000000U, 0);
        ptimer_transaction_commit(s->ptimer[3]);
        break;
    case 0x24:
    case 0x2C:
        ptimer_transaction_begin(s->ptimer[3]);
        if (s->reload[2] == 0 && s->reload[3] == 0) {
            ptimer_set_limit(s->ptimer[3], v ? v : 2000000U, 1);
        } else {
            ptimer_set_count(s->ptimer[3], v ? v : 2000000U);
        }
        if (s->ctrl & ((1U << 6) | (1U << 8))) {
            ptimer_run(s->ptimer[3], !(s->ctrl & ((1U << 7) | (1U << 9))));
        }
        ptimer_transaction_commit(s->ptimer[3]);
        break;
    default:
        break;
    }
}

static uint64_t axp_timers_local_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    switch (offset) {
    case 0x00: return s->local_ctrl;
    case 0x10: return s->local_reload;
    case 0x14: return (uint32_t)ptimer_get_count(s->ptimer[2]);
    case 0x28: return s->local_events;
    default:   return 0;
    }
}

static void axp_timers_local_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(opaque);
    uint32_t v = (uint32_t)val;
    switch (offset) {
    case 0x00:
        s->local_ctrl = v;
        ptimer_transaction_begin(s->ptimer[2]);
        if (v & (1U << 0)) {
            ptimer_run(s->ptimer[2], !(v & (1U << 1)));
        } else {
            ptimer_stop(s->ptimer[2]);
        }
        ptimer_transaction_commit(s->ptimer[2]);
        break;
    case 0x10:
        s->local_reload = v;
        ptimer_transaction_begin(s->ptimer[2]);
        ptimer_set_limit(s->ptimer[2], v ? v : 250000U, 0);
        ptimer_transaction_commit(s->ptimer[2]);
        break;
    case 0x14:
        s->local_val = v;
        ptimer_transaction_begin(s->ptimer[2]);
        ptimer_set_count(s->ptimer[2], v);
        ptimer_transaction_commit(s->ptimer[2]);
        break;
    case 0x28: /* Local Timer Event Cause (write-0-to-clear bit 0) */
        s->local_events &= v;
        if (!(s->local_events & (1U << 0))) {
            qemu_irq_lower(s->irq[2]);
        }
        break;
    default:
        break;
    }
}

static const MemoryRegionOps axp_timers_global_ops = {
    .read = axp_timers_global_read,
    .write = axp_timers_global_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static const MemoryRegionOps axp_timers_local_ops = {
    .read = axp_timers_local_read,
    .write = axp_timers_local_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static void armada_xp_timers_init(Object *obj)
{
    ArmadaXpTimersState *s = ARMADA_XP_TIMERS(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    s->reload[0] = 0xFFFFFFFFU;
    s->reload[1] = 250000U;
    s->reload[2] = 2000000U;
    s->reload[3] = 2000000U;
    s->ctrl = 0x00000803U; /* Leave Global Timer 0 free-running @ 25 MHz as U-Boot does for VXI2.bin */
    s->local_reload = s->local_val = 250000U;
    s->ptimer[0] = ptimer_init(axp_timer0_tick, s, PTIMER_POLICY_LEGACY);
    s->ptimer[1] = ptimer_init(axp_timer1_tick, s, PTIMER_POLICY_LEGACY);
    s->ptimer[2] = ptimer_init(axp_local_timer0_tick, s, PTIMER_POLICY_LEGACY);
    s->ptimer[3] = ptimer_init(axp_timer2_tick, s, PTIMER_POLICY_LEGACY);
    ptimer_transaction_begin(s->ptimer[0]);
    ptimer_set_freq(s->ptimer[0], AXP_TIMER_FREQ_HZ * 10U); /* 250 MHz TClock default for U-Boot/VXI2 */
    ptimer_set_limit(s->ptimer[0], 0xFFFFFFFFU, 1);
    ptimer_run(s->ptimer[0], 0);
    ptimer_transaction_commit(s->ptimer[0]);
    ptimer_transaction_begin(s->ptimer[1]);
    ptimer_set_freq(s->ptimer[1], AXP_TIMER_FREQ_HZ * 10U);
    ptimer_set_limit(s->ptimer[1], 250000U, 1);
    ptimer_transaction_commit(s->ptimer[1]);
    ptimer_transaction_begin(s->ptimer[2]);
    ptimer_set_freq(s->ptimer[2], AXP_TIMER_FREQ_HZ);
    ptimer_set_limit(s->ptimer[2], 250000U, 1);
    ptimer_transaction_commit(s->ptimer[2]);
    ptimer_transaction_begin(s->ptimer[3]);
    ptimer_set_freq(s->ptimer[3], 200000000U);
    ptimer_set_limit(s->ptimer[3], 2000000U, 1);
    ptimer_transaction_commit(s->ptimer[3]);

    sysbus_init_irq(sbd, &s->irq[0]);
    sysbus_init_irq(sbd, &s->irq[1]);
    sysbus_init_irq(sbd, &s->irq[2]);
    sysbus_init_irq(sbd, &s->irq[3]);
    memory_region_init_io(&s->global_iomem, obj, &axp_timers_global_ops, s, "armada-xp-timers-global", 0x100);
    /* Local timers occupy ONLY +0x21040..+0x2106F (leaving +0x21070..+0x210FF to Per-CPU MPIC!) */
    memory_region_init_io(&s->local_iomem, obj, &axp_timers_local_ops, s, "armada-xp-timers-local", 0x30);
    sysbus_init_mmio(sbd, &s->global_iomem);
    sysbus_init_mmio(sbd, &s->local_iomem);
}

static Property axp_timers_properties[] = {
    DEFINE_PROP_BOOL("fixed-tclk-200m", ArmadaXpTimersState, fixed_tclk_200m, false),
    DEFINE_PROP_END_OF_LIST(),
};

static void armada_xp_timers_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    device_class_set_props(dc, axp_timers_properties);
}

static const TypeInfo armada_xp_timers_info = {
    .name = TYPE_ARMADA_XP_TIMERS,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpTimersState),
    .instance_init = armada_xp_timers_init,
    .class_init = armada_xp_timers_class_init,
};

static void armada_xp_timers_register_types(void)
{
    type_register_static(&armada_xp_timers_info);
}

type_init(armada_xp_timers_register_types)
