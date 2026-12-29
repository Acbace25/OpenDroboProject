# Drobo Gen 1 ("RaptorM") — Device Hub

> **Quick Links:** [**How Drobo Gen 1 Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `RaptorM` (Board/PID ID `001`) |
| **Bays & Host Interfaces** | 4 × 3.5" SATA, USB 2.0 DAS |
| **Main SoC / CPU** | Marvell Orion ARM926EJ-S (88F5181/5182/5281) |
| **Internal OS Architecture** | Single-OS VxWorks (no Linux, no MSP430 PMU) |
| **Firmware Container & Signing** | TDIH v4 (484 B, `0x1E4`), `v1.253.25784`, `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | None (pure SoC power supervisor) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR only (`Mirrored` + `VStripe3/4/5/7`) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (2 TiB max per LUN; NTFS / HFS+ / ext3 / FAT32) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo Gen 1 disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Read-only recovery supported in `beyondraid.recovery` (including `VStripe3/4/5/7`!) and full static RE in [`docs/stock-firmware-analysis/drobo-gen1-raptorm-re.md`](../../docs/stock-firmware-analysis/drobo-gen1-raptorm-re.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
