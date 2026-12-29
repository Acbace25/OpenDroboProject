# How the Drobo 8D ("Gerty") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell Armada XP (`2 GB` DDR3, dual TB3)
- **OS Stack:** Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (unstripped)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v4.2.3` (`VXIM` 20.10 MB), `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** TI `MSP430F2272` (32 KiB flash, `v112`, Family B)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo 8D
- **Pool & Parity Model:** Family 0 (DAS), SDR + DDR (128 TiB thin LUN + dedicated 2.5" SSD cache)
- **Filesystem Layer:** Host-formatted raw SCSI LUN (APFS / HFS+ / NTFS / exFAT)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
