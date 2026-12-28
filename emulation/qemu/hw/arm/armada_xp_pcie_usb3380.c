/*
 * Marvell Armada XP PCIe0 Root Complex (+0x40000) + Drobo 5D PLX USB3380 (10B5:3380) &
 * Intel DSL3510L Thunderbolt (8086:1547) PCIe Model + Marvell `mvneta` GbE (+0x70000/+0x74000)
 *
 * Derived from Drobo 5D 4.2.3 (`usbPlxTcdCore.c`, `78X60PCIeChipsetInterface.c`),
 * Official `DroboTBT.kext` PCIe IDs (`0x55704452` / `0x38444452`), and Drobo 5N `neta(1,0)`.
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/qdev-properties.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

/* --------------------------------------------------------------------------
 * 1. Marvell PCIe0 Root Complex + Virtual 5D PLX USB3380 & Intel DSL3510L TB
 * -------------------------------------------------------------------------- */
OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpPcieUsb3380State, ARMADA_XP_PCIE_USB3380)

struct ArmadaXpPcieUsb3380State {
    SysBusDevice parent_obj;
    MemoryRegion pcie_iomem; /* +0x40000 (0x2000): Marvell PCIe0 RC + CONF_ADDR/DATA */
    MemoryRegion plx_bar0;   /* 0xE0000000 (0x10000): PLX USB3380 USB 3.0 Gadget MMIO */
    qemu_irq irq;

    uint32_t dev_id;
    uint32_t conf_addr;
    uint32_t pcie_regs[0x800]; /* Full 8 KiB RW backing so U-Boot PCIe register patches stick */
    uint32_t plx_devinit;
    uint32_t plx_usbctl;
    uint32_t plx_irqenb0;
    uint32_t plx_irqstat0;
    uint32_t plx_regs[0x400];
};

static uint32_t axp_pcie_read_cfg(ArmadaXpPcieUsb3380State *s)
{
    uint32_t bus = (s->conf_addr >> 16) & 0xFFU;
    uint32_t dev = (s->conf_addr >> 11) & 0x1FU;
    uint32_t reg = s->conf_addr & 0xFCU;

    if (bus == 0 && dev == 0) {
        /* Marvell PCIe Root Port (11AB:7846 Armada XP, 11AB:7820 MV78200, 11AB:6281 Kirkwood) */
        uint32_t did = s->dev_id ? s->dev_id : 0x7846U;
        switch (reg) {
        case 0x00: return (did << 16) | 0x11ABU;
        case 0x04: return 0x00100007U;
        case 0x08: return 0x06040001U; /* PCI-to-PCI bridge */
        case 0x0C: return 0x00010000U;
        default:   return 0;
        }
    }
    if (bus == 1 && dev == 0) {
        if (s->dev_id == 0x7820) {
            /* Marvell 88SX7042 4-Port PCIe SATA-II Controller (Drobo B800fs / ProFS / DroboPro U24 & U25) */
            switch (reg) {
            case 0x00: return 0x704211ABU;
            case 0x04: return 0x00100007U;
            case 0x08: return 0x01000002U; /* Mass Storage / SCSI-SATA controller */
            case 0x10: return 0xE8000004U; /* 64-bit MMIO BAR0 */
            case 0x2C: return 0x704211ABU;
            case 0x3C: return 0x00000120U;
            default:   return 0;
            }
        }
        /* PLX Technology USB3380 PCIe-to-USB 3.0 Peripheral Controller (Drobo 5D/5D3/Mini) */
        switch (reg) {
        case 0x00: return 0x338010B5U;
        case 0x04: return 0x00100006U;
        case 0x08: return 0x0C03FE02U; /* USB Device Controller */
        case 0x10: return DROBO_AXP_PLX_BAR0_BASE; /* BAR0 */
        case 0x2C: return 0x55704452U; /* DroboTBT / 5D subsystem ID */
        case 0x3C: return 0x0000013AU; /* IRQ line 58 */
        default:   return 0;
        }
    }
    if (bus == 2 && dev == 0) {
        /* Intel DSL3510L Cactus Ridge Thunderbolt Controller (Drobo 5D) */
        switch (reg) {
        case 0x00: return 0x15478086U;
        case 0x04: return 0x00100006U;
        case 0x08: return 0x06040003U;
        case 0x2C: return 0x38444452U; /* Drobo subsystem "DRD8" */
        default:   return 0;
        }
    }
    return 0xFFFFFFFFU;
}

static uint64_t axp_pcie_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpPcieUsb3380State *s = ARMADA_XP_PCIE_USB3380(opaque);
    uint32_t did = s->dev_id ? s->dev_id : 0x7846U;
    switch (offset) {
    case 0x0000: return s->pcie_regs[0] ? s->pcie_regs[0] : ((did << 16) | 0x11ABU);
    case 0x0008: return s->pcie_regs[2] ? s->pcie_regs[2] : 0x06040001U;
    case 0x18F8: return s->conf_addr;
    case 0x18FC: return axp_pcie_read_cfg(s);
    case 0x1A04: return 0x00000000U; /* PCIE_STAT: bit0=0 means Link UP! */
    default:
        return ((offset >> 2) < 0x800) ? s->pcie_regs[offset >> 2] : 0;
    }
}

static void axp_pcie_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpPcieUsb3380State *s = ARMADA_XP_PCIE_USB3380(opaque);
    uint32_t v = (uint32_t)val;
    if (offset == 0x18F8) {
        s->conf_addr = v;
    }
    if ((offset >> 2) < 0x800) {
        s->pcie_regs[offset >> 2] = v;
    }
}

static uint64_t plx_usb3380_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpPcieUsb3380State *s = ARMADA_XP_PCIE_USB3380(opaque);
    switch (offset) {
    case 0x000: return s->plx_devinit | 0x00000001U; /* DEVINIT: ready */
    case 0x004: return 0x338000AAU;                  /* CHIPREV: USB3380-AA */
    case 0x010: return s->plx_irqenb0;
    case 0x024: return s->plx_irqstat0;
    case 0x080: return s->plx_usbctl;
    case 0x084: return 0x00000105U;                  /* USBSTAT: VBUS valid + SuperSpeed 5 Gbps */
    default:
        return ((offset >> 2) < 0x400) ? s->plx_regs[offset >> 2] : 0;
    }
}

static void plx_usb3380_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpPcieUsb3380State *s = ARMADA_XP_PCIE_USB3380(opaque);
    uint32_t v = (uint32_t)val;
    switch (offset) {
    case 0x000: s->plx_devinit = v; break;
    case 0x010: s->plx_irqenb0 = v; break;
    case 0x024: s->plx_irqstat0 &= ~v; break;
    case 0x080: s->plx_usbctl = v; break;
    default:
        if ((offset >> 2) < 0x400) {
            s->plx_regs[offset >> 2] = v;
        }
        break;
    }
    qemu_set_irq(s->irq, (s->plx_irqstat0 & s->plx_irqenb0) ? 1 : 0);
}

static const MemoryRegionOps axp_pcie_ops = {
    .read = axp_pcie_read, .write = axp_pcie_write, .endianness = DEVICE_LITTLE_ENDIAN,
};
static const MemoryRegionOps plx_usb3380_ops = {
    .read = plx_usb3380_read, .write = plx_usb3380_write, .endianness = DEVICE_LITTLE_ENDIAN,
};

static void armada_xp_pcie_usb3380_init(Object *obj)
{
    ArmadaXpPcieUsb3380State *s = ARMADA_XP_PCIE_USB3380(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    sysbus_init_irq(sbd, &s->irq);
    memory_region_init_io(&s->pcie_iomem, obj, &axp_pcie_ops, s, "armada-xp-pcie0", 0x2000);
    memory_region_init_io(&s->plx_bar0, obj, &plx_usb3380_ops, s, "drobo-5d-plx-usb3380", DROBO_AXP_PLX_BAR0_SIZE);
    sysbus_init_mmio(sbd, &s->pcie_iomem);
    sysbus_init_mmio(sbd, &s->plx_bar0);
}

/* --------------------------------------------------------------------------
 * 2. Marvell `mvneta` Gigabit Ethernet Controller (+0x70000 / +0x74000)
 * -------------------------------------------------------------------------- */
OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMvnetaState, ARMADA_XP_MVNETA)

struct ArmadaXpMvnetaState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;

    uint32_t smi_reg;
    uint32_t regs[0x1000];
};

static uint64_t axp_mvneta_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMvnetaState *s = ARMADA_XP_MVNETA(opaque);
    switch (offset) {
    case 0x2004: /* MVNETA_SMI (+0x72004 = MV643XX_ETH_SMI on MV78200/Kirkwood!): PHY ID & 1000M Link-Up */
        return s->smi_reg | (1U << 27); /* READ_VALID, not BUSY */
    case 0x2444: /* MV643XX_ETH Port Status (+0x72444 / +0x76444): Link UP + 1000M + Full Duplex */
        return 0x0000003BU;
    case 0x2C10: /* MVNETA_GMAC_STATUS: Link UP + 1000 Mbps + Full Duplex */
        return 0x00000007U;
    default:
        return ((offset >> 2) < 0x1000) ? s->regs[offset >> 2] : 0;
    }
}

static void axp_mvneta_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMvnetaState *s = ARMADA_XP_MVNETA(opaque);
    uint32_t v = (uint32_t)val;
    if (offset == 0x2004) {
        /* Emulate MDIO read of Marvell 88E1512 PHY */
        uint32_t phy_reg = (v >> 21) & 0x1FU;
        uint16_t data = 0x0000;
        if (phy_reg == 0) { data = 0x1140; }       /* BMCR: Auto-neg, 1000M Full */
        else if (phy_reg == 1) { data = 0x796D; }  /* BMSR: Link UP + AN complete */
        else if (phy_reg == 2) { data = 0x0141; }  /* Marvell OUI hi */
        else if (phy_reg == 3) { data = 0x0DD1; }  /* 88E1512 PHY ID lo */
        else if (phy_reg == 17) { data = 0xAC00; } /* Marvell Specific Status: 1000M Full Link UP */
        s->smi_reg = (v & 0xFFFF0000U) | data;
        return;
    }
    if ((offset >> 2) < 0x1000) {
        s->regs[offset >> 2] = v;
    }
}

static const MemoryRegionOps axp_mvneta_ops = {
    .read = axp_mvneta_read, .write = axp_mvneta_write, .endianness = DEVICE_LITTLE_ENDIAN,
};

static void armada_xp_mvneta_init(Object *obj)
{
    ArmadaXpMvnetaState *s = ARMADA_XP_MVNETA(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    sysbus_init_irq(sbd, &s->irq);
    memory_region_init_io(&s->iomem, obj, &axp_mvneta_ops, s, "armada-xp-mvneta", 0x4000);
    sysbus_init_mmio(sbd, &s->iomem);
}

static Property axp_pcie_properties[] = {
    DEFINE_PROP_UINT32("dev-id", ArmadaXpPcieUsb3380State, dev_id, 0x7846),
    DEFINE_PROP_END_OF_LIST(),
};

static void armada_xp_pcie_usb3380_class_init(ObjectClass *oc, void *data)
{
    DeviceClass *dc = DEVICE_CLASS(oc);
    device_class_set_props(dc, axp_pcie_properties);
}

static const TypeInfo armada_xp_pcie_usb3380_info = {
    .name = TYPE_ARMADA_XP_PCIE_USB3380,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpPcieUsb3380State),
    .instance_init = armada_xp_pcie_usb3380_init,
    .class_init = armada_xp_pcie_usb3380_class_init,
};

static const TypeInfo armada_xp_mvneta_info = {
    .name = TYPE_ARMADA_XP_MVNETA,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpMvnetaState),
    .instance_init = armada_xp_mvneta_init,
};

static void armada_xp_pcie_neta_register_types(void)
{
    type_register_static(&armada_xp_pcie_usb3380_info);
    type_register_static(&armada_xp_mvneta_info);
}

type_init(armada_xp_pcie_neta_register_types)
