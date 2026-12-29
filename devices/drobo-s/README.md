# Drobo S (Gen 1 & Gen 2) ("Drobo3") — Device Hub

> **Quick Links:** [**How Drobo S (Gen 1 & Gen 2) Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Drobo3` (Board/PID ID `004`) |
| **Bays & Host Interfaces** | 5 × 3.5" SATA, USB 2.0/3.0 + FireWire 800 + eSATA DAS |
| **Main SoC / CPU** | Marvell MV78100/MV78200 + Xilinx Virtex-5 FPGA (`xc5vlx30t`) |
| **Internal OS Architecture** | Single-OS VxWorks + FPGA (`FPGA` 781 KiB + `VXIM` uImage) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v2.1.5`, `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2132` (8 KiB flash, failsafe + UART) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR + DDR (`HStripe` / `DRStripe` RDP) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (NTFS / HFS+ / exFAT) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo S (Gen 1 & Gen 2) disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Unique Xilinx Virtex-5 FPGA segment (`FPGA`) decoded in [`uboot-board-configs-and-drobo-s-fpga-re.md`](../../docs/stock-firmware-analysis/uboot-board-configs-and-drobo-s-fpga-re.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
