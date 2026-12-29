# Drobo B810i ("Heatwave") — Device Hub

> **Quick Links:** [**How Drobo B810i Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Heatwave` (Board/PID ID `019`) |
| **Bays & Host Interfaces** | 8 × 3.5" SATA (with hybrid SSD tiering), 2 × 1 GbE iSCSI + 1 × Mgmt GbE |
| **Main SoC / CPU** | Marvell Armada XP MV78460 (quad ARMv7) |
| **Internal OS Architecture** | Dual-OS AMP: Core 0 VxWorks 6.8 (`VXI2`+`RTPI`) + Cores 1–3 Linux 3.2.96-3 (`LXKI`+`LXFS` 30 MiB) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v1.3.1`–`2.0.1`, `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2272` (32 KiB flash, `v112`, Family B) |
| **BeyondRAID Layout & Redundancy** | Family 1 (iSCSI SAN), SDR + DDR (multi-LUN thin iSCSI + SSD tiering) |
| **Host Filesystem** | Host-formatted multi-LUN iSCSI (VMFS / NTFS / ext4) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo B810i disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Live Tier 4 QEMU boot verified in `emulation/qemu/`; `MSP430F2272` Family B documented in [`devices/pmu/armada-385-msp430f2272/`](../pmu/armada-385-msp430f2272/README.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
