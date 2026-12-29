# Drobo B1200i ("Drobo B1200i") — Device Hub

> **Quick Links:** [**How Drobo B1200i Works (`how-it-works.md`)**](how-it-works.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) · [**All-Models Hardware Matrix**](../all-models-hardware-matrix.md)

## Hardware & Firmware Snapshot

| Property | Byte-Verified Specification |
|---|---|
| **Internal Codename / Model ID** | `Drobo B1200i` (Board/PID ID `009`) |
| **Bays & Host Interfaces** | 12 × 3.5" SAS/SATA (3U rackmount, Dual Redundant PSUs), 3 × 1 GbE iSCSI + 1 × Mgmt GbE |
| **Main SoC / CPU** | Cavium Octeon CN56xx (MIPS64 Big-Endian) |
| **Internal OS Architecture** | Dual-OS: Linux + BeyondRAID storage engine (`LXKI` 6.18 MB + `LXFS` 22.02 MB) |
| **Firmware Container & Signing** | TDIH v5 (556 B), `v1.3.7`, MIPS64 BE ELF, `imageKey = 0x18812005` |
| **Power Management Unit (PMU)** | Enterprise rack BMC / Dual-PSU controller (NOT MSP430) |
| **BeyondRAID Layout & Redundancy** | Family 1 (iSCSI SAN), SDR + DDR — **SOLE Drobo model using `PQStripe4/5/6/8/10` GF(2^8) Reed-Solomon Q parity!** |
| **Host Filesystem** | Host-formatted multi-LUN iSCSI (up to 16 LUNs; VMFS / NTFS / ext4) |

## Recovery, Emulation & Project Notes

- **Dead-Chassis Data Recovery:** Drobo B1200i disk packs can be read **strictly read-only** without Drobo hardware by plugging surviving drives into any PC/USB-SATA caddy and running `python -m beyondraid.recovery` (or `beyondraid/recovery/launchers/`).
- **Specific Engineering Findings:** Full 2-disk `PQStripe4/5/6/8/10` GF(2^8) recovery implemented & exhaustively tested in `beyondraid/recovery/pack.py`! See [`b1200i-drobos-gen2-deep-re.md`](../../docs/stock-firmware-analysis/b1200i-drobos-gen2-deep-re.md).
- **Virtual / Emulated Testing:** Supported as a selectable hardware profile in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) and [`emulation/drobo-service/`](../../emulation/drobo-service/README.md).
