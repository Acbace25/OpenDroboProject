/*
 * Marvell Armada XP Integrated SATA / EDMA Controller (`mvSata`) QEMU Model
 *
 * Derived from Drobo 5N 4.2.1 `VXI2` symbols:
 *   `mvSataInitAdapter` (0x0104BEB8), `writeEdmaRequestEntry` (0x01041B70),
 *   `handleEdmaResponse` (0x010430C4), `resetEdmaChannel` (0x01046660).
 *
 * Mapped at `0xD00A0000` (size 0x6000):
 *   +0x0000..0x00FF  Global SATA HC / Interrupt Cause & Mask
 *   +0x2000..0x2FFF  Port 0 EDMA + SStatus (+0x2300 = 0x123 Gen2 device present) + Shadow ATA
 *   +0x4000..0x4FFF  Port 1 EDMA + SStatus (+0x4300 = 0x123 mSATA / PMP present)
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/arm/drobo_armada_xp.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMvSataState, ARMADA_XP_MVSATA)

struct ArmadaXpMvSataState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;

    uint32_t main_cause;
    uint32_t main_mask;
    uint32_t port_edma_cfg[2];
    uint32_t port_edma_cmd[2];
    uint32_t port_req_in[2];
    uint32_t port_req_out[2];
    uint32_t port_rsp_in[2];
    uint32_t port_rsp_out[2];
    uint32_t port_serror[2];
    uint32_t port_scontrol[2];
};

static uint64_t axp_mvsata_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpMvSataState *s = ARMADA_XP_MVSATA(opaque);

    if (offset == 0x20) { return s->main_cause; }
    if (offset == 0x24) { return s->main_mask; }

    if (offset >= 0x2000 && offset < 0x6000) {
        int port = (offset >= 0x4000) ? 1 : 0;
        hwaddr p = offset & 0x1FFF;
        switch (p) {
        case 0x000: return s->port_edma_cfg[port];
        case 0x014: return s->port_req_in[port];
        case 0x018: return s->port_req_out[port];
        case 0x020: return s->port_rsp_in[port];
        case 0x024: return s->port_rsp_out[port];
        case 0x028: return s->port_edma_cmd[port];
        case 0x034: return 0x00000001U; /* EDMA Status: Idle */
        case 0x11C: return 0x00000050U; /* ATA Status: DRDY | DSC (Drive Ready) */
        case 0x300: return 0x00000123U; /* SStatus: DET=3, SPD=2 (Gen2), IPM=1 */
        case 0x304: return s->port_serror[port];
        case 0x308: return s->port_scontrol[port];
        default:    return 0;
        }
    }
    return 0;
}

static void axp_mvsata_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpMvSataState *s = ARMADA_XP_MVSATA(opaque);
    uint32_t v = (uint32_t)val;

    if (offset == 0x20) { s->main_cause &= v; return; }
    if (offset == 0x24) { s->main_mask = v; return; }

    if (offset >= 0x2000 && offset < 0x6000) {
        int port = (offset >= 0x4000) ? 1 : 0;
        hwaddr p = offset & 0x1FFF;
        switch (p) {
        case 0x000: s->port_edma_cfg[port] = v; break;
        case 0x014:
            s->port_req_in[port] = v;
            /* Complete queued EDMA request immediately in bring-up stub */
            s->port_req_out[port] = v;
            break;
        case 0x018: s->port_req_out[port] = v; break;
        case 0x020: s->port_rsp_in[port] = v; break;
        case 0x024: s->port_rsp_out[port] = v; break;
        case 0x028:
            /* Bit 2 = eHardReset (self-clearing) */
            s->port_edma_cmd[port] = v & ~(1U << 2);
            break;
        case 0x304: s->port_serror[port] &= ~v; break;
        case 0x308: s->port_scontrol[port] = v; break;
        default:    break;
        }
    }
}

static const MemoryRegionOps axp_mvsata_ops = {
    .read = axp_mvsata_read,
    .write = axp_mvsata_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static void armada_xp_mvsata_init(Object *obj)
{
    ArmadaXpMvSataState *s = ARMADA_XP_MVSATA(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    sysbus_init_irq(sbd, &s->irq);
    memory_region_init_io(&s->iomem, obj, &axp_mvsata_ops, s, "armada-xp-mvsata", 0x6000);
    sysbus_init_mmio(sbd, &s->iomem);
}

static const TypeInfo armada_xp_mvsata_info = {
    .name = TYPE_ARMADA_XP_MVSATA,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpMvSataState),
    .instance_init = armada_xp_mvsata_init,
};

static void armada_xp_mvsata_register_types(void)
{
    type_register_static(&armada_xp_mvsata_info);
}

type_init(armada_xp_mvsata_register_types)
