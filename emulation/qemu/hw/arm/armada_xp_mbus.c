/*
 * Marvell Armada XP / Armada 385 / Kirkwood MBus Address Decoding & Dynamic
 * Internal-Register Base Remap (`+0x20000`, remap reg `+0x20080`) QEMU Model
 *
 * On real Marvell Armada SoCs (Drobo 5N/5N2/5D/5D3/Mini/5C/Gen3/8D/B810n/B810i),
 * U-Boot & VxWorks 6.8 access the 1 MiB internal register block at `0xD0000000`,
 * while Linux (`LXKI`) or early boot remaps the entire container live to
 * `0xF1000000` by writing `0xF1000000` to `base + 0x20080` (`INTER_REGS_BASE`).
 *
 * This driver holds a pointer to the board's parent `internal_regs` MemoryRegion
 * container and calls `memory_region_set_address()` live whenever `+0x80` is written!
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMbusState, ARMADA_XP_MBUS)

struct ArmadaXpMbusState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    MemoryRegion *regs_container;

    uint32_t windows[128]; /* +0x20000 .. +0x201FC */
    uint32_t regs_base;
};

void armada_xp_mbus_attach_container(DeviceState *dev, MemoryRegion *container,
                                     hwaddr initial_base)
{
    ArmadaXpMbusState *s = ARMADA_XP_MBUS(dev);
    s->regs_container = container;
    s->regs_base = (uint32_t)initial_base;
    s->windows[0x80 >> 2] = s->regs_base;
}

static uint64_t axp_mbus_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMbusState *s = ARMADA_XP_MBUS(opaque);
    if (offset == 0x80) {
        return s->regs_base;
    }
    /* Armada XP SDRAM CS0 Base (+0x20180) & CS0 Size (+0x20184: 512 MiB enabled) */
    if (offset == 0x180 && s->windows[0x180 >> 2] == 0) {
        return 0x00000000U;
    }
    if (offset == 0x184 && s->windows[0x184 >> 2] == 0) {
        return 0x1FFFF001U; /* 512 MiB CS0 window enabled */
    }
    if ((offset >> 2) < 128) {
        return s->windows[offset >> 2];
    }
    return 0;
}

static void axp_mbus_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMbusState *s = ARMADA_XP_MBUS(opaque);
    uint32_t v = (uint32_t)val;

    if ((offset >> 2) < 128) {
        s->windows[offset >> 2] = v;
    }
    if (offset == 0x80) {
        uint32_t new_base = v & 0xFFF00000U;
        if (new_base != 0 && new_base != s->regs_base) {
            s->regs_base = new_base;
            if (s->regs_container != NULL) {
                memory_region_set_address(s->regs_container, (hwaddr)new_base);
            }
        }
    }
}

static const MemoryRegionOps axp_mbus_ops = {
    .read = axp_mbus_read,
    .write = axp_mbus_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
    .valid = { .min_access_size = 4, .max_access_size = 4 },
};

static void armada_xp_mbus_init(Object *obj)
{
    ArmadaXpMbusState *s = ARMADA_XP_MBUS(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    s->regs_base = DROBO_AXP_REGS_BASE;
    s->windows[0x80 >> 2] = s->regs_base;
    memory_region_init_io(&s->iomem, obj, &axp_mbus_ops, s, "armada-xp-mbus", 0x200);
    sysbus_init_mmio(sbd, &s->iomem);
}

static const TypeInfo armada_xp_mbus_info = {
    .name = TYPE_ARMADA_XP_MBUS,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpMbusState),
    .instance_init = armada_xp_mbus_init,
};

static void armada_xp_mbus_register_types(void)
{
    type_register_static(&armada_xp_mbus_info);
}

type_init(armada_xp_mbus_register_types)
