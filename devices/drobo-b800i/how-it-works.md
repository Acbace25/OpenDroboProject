# How the Drobo B800i / DroboElite ("Voltron") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell MV78200 Dual-Core ARMv5TE (shared PCB family with DroboPro/B800fs)
- **OS Stack:** Dual-OS AMP: VxWorks 6.3 + Linux 2.6.22.18 (`iscsiTgt`)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v2.0.6` (`.tdz` ZIP), `LXKI` + `LXFS` + `VXIM`, `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** TI `MSP430F2132` (8 KiB flash)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo B800i / DroboElite
- **Pool & Parity Model:** Family 1 (iSCSI SAN), SDR + DDR (multi-LUN thin iSCSI targets)
- **Filesystem Layer:** Host-formatted raw iSCSI LUNs (NTFS / VMFS / ext4 / HFS+)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
