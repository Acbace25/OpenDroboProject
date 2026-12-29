# Drobo B810n ("Kryten") — Device Hub

> **Quick Links:** [**How Drobo B810n Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Kryten` (Board/PID ID `018`) |
| **Bays & Host Interfaces** | 8 × 3.5" SATA (with hybrid SSD tiering), 2 × 1 GbE NAS |
| **Main SoC / CPU** | Marvell Armada XP MV78460 (quad ARMv7) |
| **Internal OS Architecture** | Dual-OS AMP: Core 0 VxWorks 6.8 (`VXI2`+`RTPI`) + Cores 1–3 Linux 3.2.96-3 (`LXKI`+`LXFS` 30 MiB) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v3.5.6`–`4.2.2` (avoid pulled `4.3.1`!), `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2272` (32 KiB flash, `v112`, Family B) |
| **BeyondRAID Layout & Redundancy** | Family 2 (NAS), SDR + DDR (64 TiB thin ext4 volume + SSD data-aware tiering) |
| **Host Filesystem** | Internal GPT + ext4 shared via SMB/AFP/DroboApps |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo B810n disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Supported by [`tools/build_5n_5n2_custom_tdf.py --model b810n`](../../tools/build_5n_5n2_custom_tdf.py) and live Tier 4 QEMU boot!
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
