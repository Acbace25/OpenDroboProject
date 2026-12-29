# Drobo Gen 2 ("Drobbie") — Device Hub

> **Quick Links:** [**How Drobo Gen 2 Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Drobbie` (Board/PID ID `002`) |
| **Bays & Host Interfaces** | 4 × 3.5" SATA, USB 2.0 + 2 × FireWire 800 DAS |
| **Main SoC / CPU** | Marvell Orion ARM926EJ-S |
| **Internal OS Architecture** | Single-OS VxWorks (no Linux, no MSP430 PMU) |
| **Firmware Container & Signing** | TDIH v4 (484 B, `0x1E4`), `v1.4.2` (`.tdz` ZIP), `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | None (pure SoC power supervisor) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR (`Mirrored` + `HStripe` / `VStripe`) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (NTFS / HFS+ / ext3) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo Gen 2 disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Compatible with DroboShare (`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`). Full static RE in [`b1200i-drobos-gen2-deep-re.md`](../../docs/stock-firmware-analysis/b1200i-drobos-gen2-deep-re.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
