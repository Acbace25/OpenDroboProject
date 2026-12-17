/*
 * Marvell Armada XP TWSI (I2C) Controller + Virtual PCA9555 17-LED Expander QEMU Model
 *
 * Derived from Drobo 5N 4.2.1 `VXI2` symbols:
 *   `mvTwsiInit` (0x0103833C), `mvTwsiStartBitSet` (0x01037E40),
 *   `mvTwsiAddrSet` (0x010386F8), `mvTwsiWrite` (0x010393FC), `mvTwsiRead` (0x01039130).
 *
 * Bus 0 (`0xD0011000`): PCA9555 @ 0x21 -> 5 Drive Bay R/G LEDs + Power LED
 * Bus 1 (`0xD0011100`): PCA9555 @ 0x20 -> 10 Blue Capacity Bar LEDs
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpTwsiState, ARMADA_XP_TWSI)

enum { TWSI_IDLE = 0, TWSI_ADDR = 1, TWSI_REG = 2, TWSI_DATA = 3 };

struct ArmadaXpTwsiState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;

    uint32_t pca_addr;
    uint8_t data_reg;
    uint8_t ctrl_reg;
    uint8_t status_reg;
    uint8_t state;
    uint8_t active_addr;
    uint8_t reg_ptr;
    uint8_t pca_regs[8]; /* PCA9555 regs 0..7 (2=Out0, 3=Out1, 6=Cfg0, 7=Cfg1) */
};

static uint64_t axp_twsi_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpTwsiState *s = ARMADA_XP_TWSI(opaque);
    switch (offset) {
    case 0x04: return s->data_reg;
    case 0x08: return s->ctrl_reg;
    case 0x0C: return s->status_reg;
    default:   return 0;
    }
}

static void axp_twsi_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpTwsiState *s = ARMADA_XP_TWSI(opaque);
    uint8_t v = (uint8_t)val;

    if (offset == 0x04) {
        s->data_reg = v;
        return;
    }
    if (offset == 0x1C) { /* Soft reset */
        s->state = TWSI_IDLE;
        s->status_reg = 0xF8;
        s->ctrl_reg = 0x00;
        qemu_irq_lower(s->irq);
        return;
    }
    if (offset != 0x08) {
        return;
    }

    s->ctrl_reg = v;
    if (v & 0x20) { /* START */
        s->state = TWSI_ADDR;
        s->status_reg = 0x08;
        s->ctrl_reg |= 0x08; /* Set IFLG */
        qemu_irq_raise(s->irq);
    } else if (v & 0x10) { /* STOP */
        s->state = TWSI_IDLE;
        s->status_reg = 0xF8;
        s->ctrl_reg &= ~0x08;
        qemu_irq_lower(s->irq);
    } else if (!(v & 0x08)) { /* IFLG cleared -> advance state */
        if (s->state == TWSI_ADDR) {
            bool is_read = (s->data_reg & 1) != 0;
            s->active_addr = s->data_reg >> 1;
            if (s->active_addr == (uint8_t)s->pca_addr) {
                if (is_read) {
                    s->data_reg = s->pca_regs[s->reg_ptr & 7];
                    s->status_reg = 0x40; /* SLA+R ACK */
                } else {
                    s->state = TWSI_REG;
                    s->status_reg = 0x18; /* SLA+W ACK */
                }
            } else {
                s->status_reg = is_read ? 0x48 : 0x20; /* NACK */
            }
        } else if (s->state == TWSI_REG) {
            s->reg_ptr = s->data_reg & 7;
            s->state = TWSI_DATA;
            s->status_reg = 0x28;
        } else if (s->state == TWSI_DATA) {
            if (s->active_addr == (uint8_t)s->pca_addr) {
                s->pca_regs[s->reg_ptr & 7] = s->data_reg;
                s->reg_ptr = (s->reg_ptr + 1) & 7;
            }
            s->status_reg = 0x28;
        }
        s->ctrl_reg |= 0x08;
        qemu_irq_raise(s->irq);
    }
}

static const MemoryRegionOps axp_twsi_ops = {
    .read = axp_twsi_read,
    .write = axp_twsi_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static Property axp_twsi_properties[] = {
    DEFINE_PROP_UINT32("pca-addr", ArmadaXpTwsiState, pca_addr, 0x21),
    DEFINE_PROP_END_OF_LIST(),
};

static void armada_xp_twsi_init(Object *obj)
{
    ArmadaXpTwsiState *s = ARMADA_XP_TWSI(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    s->status_reg = 0xF8;
    s->pca_regs[2] = 0xFF;
    s->pca_regs[3] = 0xFF;
    sysbus_init_irq(sbd, &s->irq);
    memory_region_init_io(&s->iomem, obj, &axp_twsi_ops, s, "armada-xp-twsi", 0x100);
    sysbus_init_mmio(sbd, &s->iomem);
}

static void armada_xp_twsi_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    device_class_set_props(dc, axp_twsi_properties);
}

static const TypeInfo armada_xp_twsi_info = {
    .name = TYPE_ARMADA_XP_TWSI,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpTwsiState),
    .instance_init = armada_xp_twsi_init,
    .class_init = armada_xp_twsi_class_init,
};

static void armada_xp_twsi_register_types(void)
{
    type_register_static(&armada_xp_twsi_info);
}

type_init(armada_xp_twsi_register_types)
