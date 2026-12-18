/*
 * Marvell Armada XP Integrated SATA / EDMA Controller (`mvSata`) — Real Block-Backed DMA Model
 *
 * Bit-for-bit CRQB / ePRD / CRPB hardware contract decompiled via Ghidra 12.2 directly from
 * Drobo 5N 4.2.1 `VXI2` (`VxWorks 6.8`):
 *   - `writeEdmaRequestEntry` (0x01041B70): 32-byte CRQB layout (`ePRD_lo`, `ePRD_hi`,
 *     `cFlags` [bit0=READ, bits5..1=cTag, bits15..12=pmPort], 11x u16 ATA register pairs
 *     `0x11`..`0x16` + terminal `0x97xx` command: 0x25/0x35 LBA48 DMA, 0x60/0x61 NCQ,
 *     0xC8/0xCA LBA28 DMA)
 *   - `handleEdmaResponse`    (0x010430C4): 8-byte CRPB completion (`u16 cTag`, `u16 flags=0`,
 *     `u32 timestamp`)
 *   - `mvSataInitAdapter`     (0x0104BEB8)
 *
 * Attach up to 5 virtual SATA drive bays on Port 0 PMP (`pmPort 0..4`) + mSATA on Port 1:
 *   -drive if=none,id=drobo-bay0,format=raw,file=bay0.img
 *   -drive if=none,id=drobo-bay1,format=raw,file=bay1.img ...
 *
 * Mapped at `+0xA0000` (size 0x6000, MPIC IRQ 55):
 *   +0x0000..0x00FF  Global SATA HC / Interrupt Cause & Mask
 *   +0x2000..0x2FFF  Port 0 EDMA + SStatus (+0x2300 = 0x123 Gen2 PMP) + Shadow ATA
 *   +0x4000..0x4FFF  Port 1 EDMA + SStatus (+0x4300 = 0x123 mSATA)
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "qemu/bswap.h"
#include "exec/address-spaces.h"
#include "hw/irq.h"
#include "hw/arm/drobo_armada_xp.h"
#include "sysemu/block-backend.h"
#include "sysemu/dma.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpMvSataState, ARMADA_XP_MVSATA)

#define MVSATA_MAX_PMP_BAYS 8

struct ArmadaXpMvSataState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;

    uint32_t main_cause;
    uint32_t main_mask;

    /* Per-port EDMA ring registers (Port 0 = 5-bay PMP, Port 1 = mSATA/Aux) */
    uint32_t port_edma_cfg[2];
    uint32_t port_edma_cmd[2];
    uint32_t port_req_base_hi[2];
    uint32_t port_req_in[2];   /* +0x014: physical ring in-pointer (32B stride) */
    uint32_t port_req_out[2];  /* +0x018: physical ring out-pointer */
    uint32_t port_rsp_base_hi[2];
    uint32_t port_rsp_in[2];   /* +0x020: physical CRPB in-pointer (8B stride) */
    uint32_t port_rsp_out[2];  /* +0x024: physical CRPB out-pointer */
    uint32_t port_int_cause[2];
    uint32_t port_int_mask[2];
    uint32_t port_serror[2];
    uint32_t port_scontrol[2];
    uint32_t crpb_seq;

    /* Real QEMU BlockBackends resolved from `-drive if=none,id=drobo-bay<N>` */
    BlockBackend *bays[MVSATA_MAX_PMP_BAYS];
};

static void axp_mvsata_update_irq(ArmadaXpMvSataState *s)
{
    uint32_t active = s->main_cause & (s->main_mask ? s->main_mask : 0xFFFFFFFFU);
    qemu_set_irq(s->irq, active ? 1 : 0);
}

static BlockBackend *axp_mvsata_get_blk(ArmadaXpMvSataState *s, int port, uint8_t pm_port)
{
    int idx = (port == 0) ? (int)(pm_port & 0x7) : 5;
    if (idx < 0 || idx >= MVSATA_MAX_PMP_BAYS) {
        return NULL;
    }
    if (s->bays[idx] == NULL) {
        char name[32];
        snprintf(name, sizeof(name), "drobo-bay%d", idx);
        s->bays[idx] = blk_by_name(name);
    }
    return s->bays[idx];
}

/*
 * Parse a single 32-byte Marvell CRQB written by `writeEdmaRequestEntry` (0x01041B70),
 * execute the scatter-gather ePRD DMA transfer against the attached QEMU BlockBackend,
 * and write back the 8-byte CRPB completion read by `handleEdmaResponse` (0x010430C4).
 */
static void axp_mvsata_process_crqb(ArmadaXpMvSataState *s, int port, hwaddr crqb_addr)
{
    uint8_t crqb[32];
    if (dma_memory_read(&address_space_memory, crqb_addr, crqb, sizeof(crqb),
                        MEMTXATTRS_UNSPECIFIED) != MEMTX_OK) {
        return;
    }

    uint32_t prd_lo = ldl_le_p(crqb + 0);
    uint16_t cflags = lduw_le_p(crqb + 8);
    bool is_read = (cflags & 0x0001U) != 0;
    uint16_t ctag = (cflags >> 1) & 0x1FU;
    uint8_t pm_port = (cflags >> 12) & 0x0FU;

    /* Decode the 11x 16-bit ATA taskfile pairs written at CRQB + 0x0A..0x1F */
    uint8_t lba_bytes[6] = {0};
    int lba_seen[3] = {0, 0, 0}; /* track LBA48 high-then-low writes to 0x13/0x14/0x15 */
    uint8_t ata_cmd = 0;

    for (int i = 0; i < 11; i++) {
        uint16_t pair = lduw_le_p(crqb + 10 + i * 2);
        uint8_t reg = (pair >> 8) & 0x7FU;
        uint8_t val = pair & 0xFFU;
        bool is_last = (pair & 0x8000U) != 0;

        if (reg == 0x13) { /* LBA Low: 1st=LBA[31:24] (if LBA48), 2nd=LBA[7:0] */
            if (lba_seen[0] == 0) { lba_bytes[0] = val; }
            else { lba_bytes[3] = lba_bytes[0]; lba_bytes[0] = val; }
            lba_seen[0]++;
        } else if (reg == 0x14) { /* LBA Mid: 1st=LBA[39:32], 2nd=LBA[15:8] */
            if (lba_seen[1] == 0) { lba_bytes[1] = val; }
            else { lba_bytes[4] = lba_bytes[1]; lba_bytes[1] = val; }
            lba_seen[1]++;
        } else if (reg == 0x15) { /* LBA High: 1st=LBA[47:40], 2nd=LBA[23:16] */
            if (lba_seen[2] == 0) { lba_bytes[2] = val; }
            else { lba_bytes[5] = lba_bytes[2]; lba_bytes[2] = val; }
            lba_seen[2]++;
        } else if (reg == 0x17) {
            ata_cmd = val;
        }
        if (is_last) {
            break;
        }
    }

    uint64_t lba = ((uint64_t)lba_bytes[0]) |
                   ((uint64_t)lba_bytes[1] << 8) |
                   ((uint64_t)lba_bytes[2] << 16) |
                   ((uint64_t)lba_bytes[3] << 24) |
                   ((uint64_t)lba_bytes[4] << 32) |
                   ((uint64_t)lba_bytes[5] << 40);

    BlockBackend *blk = axp_mvsata_get_blk(s, port, pm_port);
    if (blk != NULL && prd_lo != 0 && ata_cmd != 0) {
        uint64_t disk_off = lba * 512ULL;
        hwaddr prd_addr = (hwaddr)prd_lo;
        for (int seg = 0; seg < 64; seg++) {
            uint8_t prd[16];
            if (dma_memory_read(&address_space_memory, prd_addr + seg * 16,
                                prd, sizeof(prd), MEMTXATTRS_UNSPECIFIED) != MEMTX_OK) {
                break;
            }
            uint32_t buf_lo = ldl_le_p(prd + 0);
            uint16_t cnt_raw = lduw_le_p(prd + 4);
            uint16_t pflags = lduw_le_p(prd + 6);
            uint32_t byte_cnt = (cnt_raw == 0) ? 65536U : (uint32_t)cnt_raw;

            g_autofree uint8_t *tmp = g_malloc0(byte_cnt);
            if (is_read) {
                blk_pread(blk, disk_off, byte_cnt, tmp, 0);
                dma_memory_write(&address_space_memory, (hwaddr)buf_lo,
                                 tmp, byte_cnt, MEMTXATTRS_UNSPECIFIED);
            } else {
                dma_memory_read(&address_space_memory, (hwaddr)buf_lo,
                                tmp, byte_cnt, MEMTXATTRS_UNSPECIFIED);
                blk_pwrite(blk, disk_off, byte_cnt, tmp, 0);
            }
            disk_off += byte_cnt;
            if (pflags & 0x8000U) { /* End-Of-Table */
                break;
            }
        }
    }

    /* Emit 8-byte CRPB completion at current rsp_in pointer (matches handleEdmaResponse 0x010430C4) */
    if (s->port_rsp_in[port] != 0) {
        uint8_t crpb[8];
        stw_le_p(crpb + 0, ctag);
        stw_le_p(crpb + 2, 0x0000U); /* 0x0000 = GOOD (zero EDMA/ATA errors) */
        stl_le_p(crpb + 4, ++s->crpb_seq);
        dma_memory_write(&address_space_memory, (hwaddr)s->port_rsp_in[port],
                         crpb, sizeof(crpb), MEMTXATTRS_UNSPECIFIED);
        uint32_t base_mask = s->port_rsp_in[port] & ~0xFFU;
        uint32_t next_off = (s->port_rsp_in[port] + 8U) & 0xFFU;
        s->port_rsp_in[port] = base_mask | next_off;
    }

    s->port_int_cause[port] |= 0x00000002U; /* eCRPB_DONE */
    s->main_cause |= (port == 0) ? 0x00000002U : 0x00000008U;
    axp_mvsata_update_irq(s);
}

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
        case 0x008: return s->port_int_cause[port];
        case 0x00C: return s->port_int_mask[port];
        case 0x010: return s->port_req_base_hi[port];
        case 0x014: return s->port_req_in[port];
        case 0x018: return s->port_req_out[port];
        case 0x01C: return s->port_rsp_base_hi[port];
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

    if (offset == 0x20) { s->main_cause &= v; axp_mvsata_update_irq(s); return; }
    if (offset == 0x24) { s->main_mask = v; axp_mvsata_update_irq(s); return; }

    if (offset >= 0x2000 && offset < 0x6000) {
        int port = (offset >= 0x4000) ? 1 : 0;
        hwaddr p = offset & 0x1FFF;
        switch (p) {
        case 0x000: s->port_edma_cfg[port] = v; break;
        case 0x008: s->port_int_cause[port] &= v; axp_mvsata_update_irq(s); break;
        case 0x00C: s->port_int_mask[port] = v; break;
        case 0x010: s->port_req_base_hi[port] = v; break;
        case 0x014: {
            /* Walk every newly queued 32-byte CRQB from req_out -> new req_in! */
            uint32_t cur = s->port_req_out[port];
            s->port_req_in[port] = v;
            if (cur == 0) {
                cur = v;
            }
            int guard = 0;
            while (cur != v && guard++ < 32) {
                axp_mvsata_process_crqb(s, port, (hwaddr)cur);
                uint32_t base_mask = cur & ~0x3FFU;
                cur = base_mask | ((cur + 32U) & 0x3FFU);
            }
            s->port_req_out[port] = v;
            break;
        }
        case 0x018: s->port_req_out[port] = v; break;
        case 0x01C: s->port_rsp_base_hi[port] = v; break;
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
