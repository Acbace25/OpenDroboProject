# Drobo Mini ("Wheems") — Device Hub

> **Quick Links:** [**How Drobo Mini Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Wheems` (Board/PID ID `013`) |
| **Bays & Host Interfaces** | 4 × 2.5" SATA + underside mSATA cache, USB 3.0 + 2 × Thunderbolt DAS |
| **Main SoC / CPU** | Marvell Armada XP MV78460 (ARMv7, shared 5D firmware image `5D/Mini`) |
| **Internal OS Architecture** | Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (unstripped) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v3.0.10`–`3.5.5` (shared `5D/Mini` branch), `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2252` (16 KiB flash — same brownout-vulnerable family as 5D/5N!) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR + DDR (mSATA BFC read-only accelerator) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (NTFS / HFS+ / exFAT) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo Mini disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Tier 4 QEMU boots real `Mini` VxWorks 6.8 (`emulation/qemu/`). Uses the same `MSP430F2252` family documented in [`devices/pmu/armada-xp-msp430f2252/`](../pmu/armada-xp-msp430f2252/README.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
