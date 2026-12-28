/*
 * Marvell Armada XP (MV78460) SoC Misc, GPIO (`mvGpp`), SDRAM & CPU Fabric QEMU Model
 *
 * Derived from Drobo 5N 4.2.1 `VXI2` symbols:
 *   `sysHwInit`    (0x01069F70) -> DDR3 0xD0001400..0xD0001580, MPP 0xD0018010, CPU 0xD0020228
 *   `mvGppInit`    (0x010322D8) -> GPIO0 0xD0018100, GPIO1 0xD0018140
 *   `mvCtrlEnvInit`(0x0101C9F4) -> SAR/Clock/DevID 0xD0018204..0xD0018234, 0xD0020200..0xD0020280
 */

#include "qemu/osdep.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpGpioSocState, ARMADA_XP_GPIO_SOC)

struct ArmadaXpGpioSocState {
    SysBusDevice parent_obj;
    MemoryRegion misc_iomem;   /* 0xD0018000 (size 0x1000): MPP + GPIO0/1 + SAR/DevID */
    MemoryRegion sdram_iomem;  /* 0xD0001400 (size 0x200):  DDR3 Controller */
    MemoryRegion fabric_iomem; /* 0xD0020200 (size 0x100):  CPU Coherency / Control */

    uint32_t dev_id;
    uint32_t misc_regs[0x400];
    uint32_t sdram_regs[0x80];
    uint32_t fabric_regs[0x40];
};

static uint64_t axp_misc_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(opaque);
    switch (offset) {
    case 0x110: /* GPIO0 DATA_IN */
        return s->misc_regs[0x100 >> 2];
    case 0x150: /* GPIO1 DATA_IN: GPIO 40 (bit 8) HIGH = Rear Power Button NOT pressed */
        return (1U << (40 - 32)) | s->misc_regs[0x140 >> 2];
    case 0x204: /* Clock Gating Control: all peripherals enabled */
        return 0xFFFFFFFFU;
    case 0x230: /* Sample-at-Reset Low (Drobo 5N MV78460 1.6 GHz / 800 MHz DDR) */
        return 0x00444000U;
    case 0x234: /* Sample-at-Reset High */
        return 0x00000001U;
    case 0x238: /* Device ID: MV78460 (0x7846), 88F6820 (0x6820), or 88F6281 (0x6281) */
        return ((s->dev_id ? s->dev_id : 0x7846U) << 16) | 0x0001U;
    default:
        return (offset < sizeof(s->misc_regs)) ? s->misc_regs[offset >> 2] : 0;
    }
}

static void axp_misc_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(opaque);
    if (offset < sizeof(s->misc_regs)) {
        s->misc_regs[offset >> 2] = (uint32_t)val;
    }
}

static uint64_t axp_sdram_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(opaque);
    return (offset < sizeof(s->sdram_regs)) ? s->sdram_regs[offset >> 2] : 0;
}

static void axp_sdram_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(opaque);
    if (offset < sizeof(s->sdram_regs)) {
        s->sdram_regs[offset >> 2] = (uint32_t)val;
    }
}

static uint64_t axp_fabric_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(opaque);
    if (offset == 0x00) {
        return 0x0000000F; /* 4 CPU cores present in fabric */
    }
    return (offset < sizeof(s->fabric_regs)) ? s->fabric_regs[offset >> 2] : 0;
}

static void axp_fabric_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(opaque);
    if (offset < sizeof(s->fabric_regs)) {
        s->fabric_regs[offset >> 2] = (uint32_t)val;
    }
}

static const MemoryRegionOps axp_misc_ops = {
    .read = axp_misc_read, .write = axp_misc_write, .endianness = DEVICE_LITTLE_ENDIAN,
};
static const MemoryRegionOps axp_sdram_ops = {
    .read = axp_sdram_read, .write = axp_sdram_write, .endianness = DEVICE_LITTLE_ENDIAN,
};
static const MemoryRegionOps axp_fabric_ops = {
    .read = axp_fabric_read, .write = axp_fabric_write, .endianness = DEVICE_LITTLE_ENDIAN,
};

static void armada_xp_gpio_soc_init(Object *obj)
{
    ArmadaXpGpioSocState *s = ARMADA_XP_GPIO_SOC(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    /* Drobo 5N Shockwave & B800fs MV78200 SDRAM defaults (+0x1500/+0x1504 = CS0 512 MiB enabled) */
    s->misc_regs[0x10 >> 2] = 0x00000040U;   /* MPP33 Config (0xD0018010) */
    s->sdram_regs[0x00 >> 2] = 0x72000000U;  /* DDR3/DDR2 SDRAM Config (0xD0001400) */
    s->sdram_regs[0x100 >> 2] = 0x00000000U; /* MV78200 SDRAM CS0 Base (0xF1001500) */
    s->sdram_regs[0x104 >> 2] = 0x1FFFFF01U; /* MV78200 SDRAM CS0 Size = 512 MiB enabled (0xF1001504) */
    s->sdram_regs[0x180 >> 2] = 0x00000000U; /* DRAM TBsAddr (0xD0001580) */

    memory_region_init_io(&s->misc_iomem, obj, &axp_misc_ops, s, "armada-xp-soc-misc", 0x1000);
    memory_region_init_io(&s->sdram_iomem, obj, &axp_sdram_ops, s, "armada-xp-sdram", 0x200);
    memory_region_init_io(&s->fabric_iomem, obj, &axp_fabric_ops, s, "armada-xp-fabric", 0x100);
    sysbus_init_mmio(sbd, &s->misc_iomem);
    sysbus_init_mmio(sbd, &s->sdram_iomem);
    sysbus_init_mmio(sbd, &s->fabric_iomem);
}

static Property axp_gpio_soc_properties[] = {
    DEFINE_PROP_UINT32("dev-id", ArmadaXpGpioSocState, dev_id, 0x7846),
    DEFINE_PROP_END_OF_LIST(),
};

static void armada_xp_gpio_soc_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    device_class_set_props(dc, axp_gpio_soc_properties);
}

static const TypeInfo armada_xp_gpio_soc_info = {
    .name = TYPE_ARMADA_XP_GPIO_SOC,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpGpioSocState),
    .instance_init = armada_xp_gpio_soc_init,
    .class_init = armada_xp_gpio_soc_class_init,
};

static void armada_xp_gpio_soc_register_types(void)
{
    type_register_static(&armada_xp_gpio_soc_info);
}

type_init(armada_xp_gpio_soc_register_types)
