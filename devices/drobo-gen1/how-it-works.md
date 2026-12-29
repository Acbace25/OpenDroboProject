# How the Drobo Gen 1 ("RaptorM") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell Orion ARM926EJ-S (88F5181/5182/5281)
- **OS Stack:** Single-OS VxWorks (no Linux, no MSP430 PMU)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v4 (484 B, `0x1E4`), `v1.253.25784`, `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** None (pure SoC power supervisor)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo Gen 1
- **Pool & Parity Model:** Family 0 (DAS), SDR only (`Mirrored` + `VStripe3/4/5/7`)
- **Filesystem Layer:** Host-formatted raw SCSI LUN (2 TiB max per LUN; NTFS / HFS+ / ext3 / FAT32)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
