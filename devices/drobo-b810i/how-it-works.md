# How the Drobo B810i ("Heatwave") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell Armada XP MV78460 (quad ARMv7)
- **OS Stack:** Dual-OS AMP: Core 0 VxWorks 6.8 (`VXI2`+`RTPI`) + Cores 1–3 Linux 3.2.96-3 (`LXKI`+`LXFS` 30 MiB)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v1.3.1`–`2.0.1`, `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** TI `MSP430F2272` (32 KiB flash, `v112`, Family B)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo B810i
- **Pool & Parity Model:** Family 1 (iSCSI SAN), SDR + DDR (multi-LUN thin iSCSI + SSD tiering)
- **Filesystem Layer:** Host-formatted multi-LUN iSCSI (VMFS / NTFS / ext4)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
