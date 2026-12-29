# How the Drobo FS ("DroboNAS") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Marvell MV78100 (Discovery Innovation ARMv5TE)
- **OS Stack:** Dual-OS AMP: VxWorks 6.3 (BeyondRAID) + Linux 2.6.22.18 (Samba 3 / DroboApps)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v1.2.7` (`.tdz` ZIP), `LXKI@0x0` + `LXFS@0x300000` (21 MiB) + `VXIM@0x1800000`, `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** TI `MSP430F2132` (8 KiB flash)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo FS
- **Pool & Parity Model:** Family 2 (NAS), SDR + DDR (16 TiB thin ext3/ext4 volume)
- **Filesystem Layer:** Internal ext3/ext4 over GPT shared via SMBv1/AFP
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
