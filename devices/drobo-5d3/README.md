# Drobo 5D3 ("Marvin") — Device Hub

> **Quick Links:** [**How Drobo 5D3 Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Marvin` (Board/PID ID `022`) |
| **Bays & Host Interfaces** | 5 × 3.5" SATA + underside mSATA cache, 2 × Thunderbolt 3 + USB-C (USB 3.0) DAS |
| **Main SoC / CPU** | Marvell Armada XP (ARMv7, removable TB3 daughter board) |
| **Internal OS Architecture** | Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (unstripped) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v4.2.1`–`4.2.3` (`VXIM` 20.78 MB), `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2252` (16 KiB flash — same Armada XP PMU family as 5D/5N/5N2!) |
| **BeyondRAID Layout & Redundancy** | Family 0 (DAS), SDR + DDR (64 TiB thin LUN + mSATA BFC read cache) |
| **Host Filesystem** | Host-formatted raw SCSI LUN (NTFS / HFS+ / APFS / exFAT) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo 5D3 disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Live Tier 4 QEMU boots `5D3` (`2 GB` RAM profile); `MSP430F2252` revival & Immortal PMU documented in [`devices/pmu/armada-xp-msp430f2252/`](../pmu/armada-xp-msp430f2252/README.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
