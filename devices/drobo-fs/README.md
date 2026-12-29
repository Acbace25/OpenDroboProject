# Drobo FS ("DroboNAS") — Device Hub

> **Quick Links:** [**How Drobo FS Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `DroboNAS` (Board/PID ID `006`) |
| **Bays & Host Interfaces** | 5 × 3.5" SATA, 1 GbE NAS |
| **Main SoC / CPU** | Marvell MV78100 (Discovery Innovation ARMv5TE) |
| **Internal OS Architecture** | Dual-OS AMP: VxWorks 6.3 (BeyondRAID) + Linux 2.6.22.18 (Samba 3 / DroboApps) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v1.2.7` (`.tdz` ZIP), `LXKI@0x0` + `LXFS@0x300000` (21 MiB) + `VXIM@0x1800000`, `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2132` (8 KiB flash) |
| **BeyondRAID Layout & Redundancy** | Family 2 (NAS), SDR + DDR (16 TiB thin ext3/ext4 volume) |
| **Host Filesystem** | Internal ext3/ext4 over GPT shared via SMBv1/AFP |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo FS disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Supported by [`tools/build_b800fs_custom_tdf.py --model fs`](../../tools/build_b800fs_custom_tdf.py) (safe LXFS-only SSH+Hardened build!) and the [`Modern Protocol Upgrade Kit`](../../tools/modern-protocol-kit/README.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
