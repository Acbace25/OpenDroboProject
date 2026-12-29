# Drobo B800i / DroboElite ("Voltron") — Device Hub

> **Quick Links:** [**How Drobo B800i / DroboElite Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Voltron` (Board/PID ID `007`) |
| **Bays & Host Interfaces** | 8 × 3.5" SATA, 2 × 1 GbE iSCSI + USB 2.0 SAN |
| **Main SoC / CPU** | Marvell MV78200 Dual-Core ARMv5TE (shared PCB family with DroboPro/B800fs) |
| **Internal OS Architecture** | Dual-OS AMP: VxWorks 6.3 + Linux 2.6.22.18 (`iscsiTgt`) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v2.0.6` (`.tdz` ZIP), `LXKI` + `LXFS` + `VXIM`, `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | TI `MSP430F2132` (8 KiB flash) |
| **BeyondRAID Layout & Redundancy** | Family 1 (iSCSI SAN), SDR + DDR (multi-LUN thin iSCSI targets) |
| **Host Filesystem** | Host-formatted raw iSCSI LUNs (NTFS / VMFS / ext4 / HFS+) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo B800i / DroboElite disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Full MV78200 dual-OS & PMU RE in [`legacy-mv78200-and-pmu-complete-re.md`](../../docs/stock-firmware-analysis/legacy-mv78200-and-pmu-complete-re.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
