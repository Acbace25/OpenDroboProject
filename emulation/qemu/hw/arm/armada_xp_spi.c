/*
 * Marvell Orion / Armada XP SPI0 Flash Controller (+0x10600) + Built-In 16 MiB
 * Macronix MX25L12805D (JEDEC 0xC2 0x20 0x18) SPI NOR State Machine
 *
 * Emulates the exact SPI flash controller probed by Drobo 5N / 5D / Mini U-Boot
 * (`sf probe 0`, `saveenv`, `UBSW.bin` / `UBBB.bin`) and Linux `spi-orion` (`mtdblock0`).
 *
 * License: GNU GPL-3.0 (or GPL-2.0-or-later for upstream QEMU integration)
 */

#include "qemu/osdep.h"
#include "hw/irq.h"
#include "hw/arm/drobo_armada_xp.h"
#include "sysemu/block-backend.h"
#include "qom/object.h"

OBJECT_DECLARE_SIMPLE_TYPE(ArmadaXpSpiState, ARMADA_XP_SPI)

#define AXP_SPI_FLASH_SIZE (16U * 1024U * 1024U)

struct ArmadaXpSpiState {
    SysBusDevice parent_obj;
    MemoryRegion iomem;
    qemu_irq irq;

    uint32_t ctrl;
    uint32_t cfg;
    uint32_t data_out;
    uint32_t data_in;
    uint32_t int_cause;
    uint32_t int_mask;

    /* JEDEC SPI NOR flash protocol state */
    uint8_t cmd;
    uint32_t byte_pos;
    uint32_t addr;
    uint8_t status_reg;
    uint8_t *flash;
    BlockBackend *blk;
};

static void axp_spi_ensure_flash(ArmadaXpSpiState *s)
{
    if (s->flash != NULL) {
        return;
    }
    s->flash = g_malloc(AXP_SPI_FLASH_SIZE);
    memset(s->flash, 0xFF, AXP_SPI_FLASH_SIZE);
    s->blk = blk_by_name("drobo-spi0");
    if (s->blk != NULL) {
        int64_t len = blk_getlength(s->blk);
        if (len > 0) {
            size_t to_read = (len > AXP_SPI_FLASH_SIZE) ? AXP_SPI_FLASH_SIZE : (size_t)len;
            blk_pread(s->blk, 0, to_read, s->flash, 0);
        }
    }
}

static uint8_t axp_spi_xfer_byte(ArmadaXpSpiState *s, uint8_t tx)
{
    axp_spi_ensure_flash(s);
    uint8_t rx = 0xFF;

    if (s->byte_pos == 0) {
        s->cmd = tx;
        s->addr = 0;
        if (s->cmd == 0x06) { /* WREN */
            s->status_reg |= 0x02;
        } else if (s->cmd == 0x04) { /* WRDI */
            s->status_reg &= ~0x02;
        }
        s->byte_pos = 1;
        return 0xFF;
    }

    switch (s->cmd) {
    case 0x9F: /* RDID -> Macronix MX25L12805D (16 MiB SPI NOR) */
        if (s->byte_pos == 1) { rx = 0xC2; }
        else if (s->byte_pos == 2) { rx = 0x20; }
        else if (s->byte_pos == 3) { rx = 0x18; }
        break;
    case 0x05: /* RDSR */
        rx = s->status_reg;
        break;
    case 0x03: /* READ (3-byte addr) */
    case 0x0B: /* FAST_READ (3-byte addr + 1 dummy) */
        if (s->byte_pos <= 3) {
            s->addr = (s->addr << 8) | tx;
        } else if (s->cmd == 0x0B && s->byte_pos == 4) {
            rx = 0xFF; /* dummy byte */
        } else {
            uint32_t off = s->addr & (AXP_SPI_FLASH_SIZE - 1);
            rx = s->flash[off];
            s->addr++;
        }
        break;
    case 0x02: /* Page Program */
        if (s->byte_pos <= 3) {
            s->addr = (s->addr << 8) | tx;
        } else if (s->status_reg & 0x02) {
            uint32_t off = s->addr & (AXP_SPI_FLASH_SIZE - 1);
            s->flash[off] &= tx;
            s->addr++;
        }
        break;
    case 0xD8: /* 64 KiB Sector Erase */
        if (s->byte_pos <= 3) {
            s->addr = (s->addr << 8) | tx;
            if (s->byte_pos == 3 && (s->status_reg & 0x02)) {
                uint32_t base = (s->addr & ~(0xFFFFU)) & (AXP_SPI_FLASH_SIZE - 1);
                memset(s->flash + base, 0xFF, 0x10000U);
                s->status_reg &= ~0x02;
            }
        }
        break;
    default:
        break;
    }
    s->byte_pos++;
    return rx;
}

static uint64_t axp_spi_read(void *opaque, hwaddr offset, unsigned size)
{
    ArmadaXpSpiState *s = ARMADA_XP_SPI(opaque);
    switch (offset) {
    case 0x00: return s->ctrl | (1U << 1); /* SMEMRdy always ready */
    case 0x04: return s->cfg;
    case 0x08: return s->data_out;
    case 0x0C: return s->data_in;
    case 0x10: return s->int_cause;
    case 0x14: return s->int_mask;
    default:   return 0;
    }
}

static void axp_spi_write(void *opaque, hwaddr offset, uint64_t val, unsigned size)
{
    ArmadaXpSpiState *s = ARMADA_XP_SPI(opaque);
    uint32_t v = (uint32_t)val;

    switch (offset) {
    case 0x00:
        if (!(v & 1U)) { /* CS deasserted -> reset flash command state */
            s->byte_pos = 0;
            s->cmd = 0;
        }
        s->ctrl = v;
        break;
    case 0x04:
        s->cfg = v;
        break;
    case 0x08:
        s->data_out = v;
        if (s->cfg & (1U << 5)) { /* 16-bit mode */
            uint8_t hi = axp_spi_xfer_byte(s, (uint8_t)((v >> 8) & 0xFF));
            uint8_t lo = axp_spi_xfer_byte(s, (uint8_t)(v & 0xFF));
            s->data_in = ((uint32_t)hi << 8) | lo;
        } else {
            s->data_in = axp_spi_xfer_byte(s, (uint8_t)(v & 0xFF));
        }
        s->int_cause |= 1U;
        qemu_set_irq(s->irq, (s->int_cause & s->int_mask) ? 1 : 0);
        break;
    case 0x10:
        s->int_cause &= v;
        qemu_set_irq(s->irq, (s->int_cause & s->int_mask) ? 1 : 0);
        break;
    case 0x14:
        s->int_mask = v;
        qemu_set_irq(s->irq, (s->int_cause & s->int_mask) ? 1 : 0);
        break;
    default:
        break;
    }
}

static const MemoryRegionOps axp_spi_ops = {
    .read = axp_spi_read,
    .write = axp_spi_write,
    .endianness = DEVICE_LITTLE_ENDIAN,
};

static void armada_xp_spi_init(Object *obj)
{
    ArmadaXpSpiState *s = ARMADA_XP_SPI(obj);
    SysBusDevice *sbd = SYS_BUS_DEVICE(obj);

    sysbus_init_irq(sbd, &s->irq);
    memory_region_init_io(&s->iomem, obj, &axp_spi_ops, s, "armada-xp-spi0", 0x100);
    sysbus_init_mmio(sbd, &s->iomem);
}

static void armada_xp_spi_finalize(Object *obj)
{
    ArmadaXpSpiState *s = ARMADA_XP_SPI(obj);
    g_free(s->flash);
    s->flash = NULL;
}

static const TypeInfo armada_xp_spi_info = {
    .name = TYPE_ARMADA_XP_SPI,
    .parent = TYPE_SYS_BUS_DEVICE,
    .instance_size = sizeof(ArmadaXpSpiState),
    .instance_init = armada_xp_spi_init,
    .instance_finalize = armada_xp_spi_finalize,
};

static void armada_xp_spi_register_types(void)
{
    type_register_static(&armada_xp_spi_info);
}

type_init(armada_xp_spi_register_types)
