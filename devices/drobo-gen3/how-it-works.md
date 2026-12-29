# How the Drobo Gen 3 (4-Bay USB 3.0) ("4D") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell Armada 385 (dual ARMv7 Cortex-A9)
- **OS Stack:** Single-OS VxWorks 6.8 + ROMFS `/romfs/runesa.vxe` (bit-identical binary to Drobo 5C `4.2.3`!)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v4.2.3` (`VXIM` 19.28 MB), `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** TI `MSP430F2272` (32 KiB flash, `v112`, Family B)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo Gen 3 (4-Bay USB 3.0)
- **Pool & Parity Model:** Family 0 (DAS), SDR + DDR (`HStripe` / `DRStripe` RDP)
- **Filesystem Layer:** Host-formatted raw SCSI LUN (NTFS / HFS+ / exFAT)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
