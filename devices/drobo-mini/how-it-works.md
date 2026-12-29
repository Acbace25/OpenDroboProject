# How the Drobo Mini ("Wheems") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell Armada XP MV78460 (ARMv7, shared 5D firmware image `5D/Mini`)
- **OS Stack:** Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (unstripped)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v3.0.10`–`3.5.5` (shared `5D/Mini` branch), `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** TI `MSP430F2252` (16 KiB flash — same brownout-vulnerable family as 5D/5N!)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo Mini
- **Pool & Parity Model:** Family 0 (DAS), SDR + DDR (mSATA BFC read-only accelerator)
- **Filesystem Layer:** Host-formatted raw SCSI LUN (NTFS / HFS+ / exFAT)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
