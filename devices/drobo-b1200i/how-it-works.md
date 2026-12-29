# How the Drobo B1200i ("Drobo B1200i") Actually Works

> **Master Architectural Deep Dive:** See [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) for the complete cross-model architecture of Drobo's CPUs, PMUs, BeyondRAID engine, and OpenBeyondRAID (`OBR1`/`OBR2`).

## 1. Compute & OS Architecture
- **SoC:** Cavium Octeon CN56xx (MIPS64 Big-Endian)
- **OS Stack:** Dual-OS: Linux + BeyondRAID storage engine (`LXKI` 6.18 MB + `LXFS` 22.02 MB)
- **Firmware Verification:** Uses Drobo's unsigned TDIH v5 (556 B), `v1.3.7`, MIPS64 BE ELF, `imageKey = 0x18812005` container (`imageKey = 0x18812005`, IEEE CRC-32 — zero RSA/ECDSA).

## 2. Power Management & Battery Architecture
- **PMU Silicon:** Enterprise rack BMC / Dual-PSU controller (NOT MSP430)
- **Why Internal Battery Health Matters:** On battery-backed Drobo models, the rechargeable pack powers a brief emergency write-cache flush during AC loss. For `MSP430F2252` / `MSP430F2272` models, see [`devices/pmu/`](../pmu/README.md) for brownout-protection and Immortal PMU upgrades.

## 3. BeyondRAID Storage Engine on Drobo B1200i
- **Pool & Parity Model:** Family 1 (iSCSI SAN), SDR + DDR — **SOLE Drobo model using `PQStripe4/5/6/8/10` GF(2^8) Reed-Solomon Q parity!**
- **Filesystem Layer:** Host-formatted multi-LUN iSCSI (up to 16 LUNs; VMFS / NTFS / ext4)
- **Hardware-Free Recovery:** Every drive carries self-describing `DIS` / `RMMD` / `ZoneTabl` / `CATLooku` metadata, so surviving drives can always be assembled strictly read-only in any bay order using [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) (see [`docs/guides/data-recovery.md`](../../docs/guides/data-recovery.md)).
