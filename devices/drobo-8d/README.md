# Drobo 8D ("Gerty") — Device Hub

> **Quick Links:** [**How Drobo 8D Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Gerty` (Board/PID ID `023`) |
| **Bays & Host Interfaces** | 8 × 3.5" SATA + dedicated 2.5" SATA SSD accelerator bay, 2 × Thunderbolt 3 DAS |
| **Main SoC / CPU** | Marvell Armada XP (`2 GB` DDR3, dual TB3) |
| **Internal OS Architecture** | Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (unstripped) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v4.2.3` (`VXIM` 20.10 MB), `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2272` (32 KiB flash, `v112`, Family B) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR + DDR (128 TiB thin LUN + dedicated 2.5" SSD cache) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (APFS / HFS+ / NTFS / exFAT) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo 8D disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Live Tier 4 QEMU boots `8D` (`2 GB` RAM profile); `MSP430F2272` Family B documented in [`devices/pmu/armada-385-msp430f2272/`](../pmu/armada-385-msp430f2272/README.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
