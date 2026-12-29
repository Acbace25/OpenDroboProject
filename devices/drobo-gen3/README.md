# Drobo Gen 3 (4-Bay USB 3.0) ("4D") — Device Hub

> **Quick Links:** [**How Drobo Gen 3 (4-Bay USB 3.0) Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `4D` (Board/PID ID `017`) |
| **Bays & Host Interfaces** | 4 × 3.5" SATA, USB 3.0 DAS |
| **Main SoC / CPU** | Marvell Armada 385 (dual ARMv7 Cortex-A9) |
| **Internal OS Architecture** | Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (bit-identical binary to Drobo 5C `4.2.3`!) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v4.2.3` (`VXIM` 19.28 MB), `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2272` (32 KiB flash, `v112`, Family B) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR + DDR (`HStripe` / `DRStripe` RDP) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (NTFS / HFS+ / exFAT) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo Gen 3 (4-Bay USB 3.0) disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Shares exact binary with Drobo 5C (`4.2.3`) and `MSP430F2272` Family B Immortal PMU tooling in [`devices/pmu/armada-385-msp430f2272/`](../pmu/armada-385-msp430f2272/README.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
