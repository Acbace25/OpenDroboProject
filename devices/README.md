# Drobo Devices (`devices/`)

Drobo firmware, hardware architecture, internal boot OS, and host interfaces **differ significantly by device model**. Every model has its own dedicated folder here so hardware maps, per-version firmware releases, internal Disk-on-Module (DOM) dumps, and custom-OS work stay cleanly separated from device-independent BeyondRAID code (`../beyondraid/`).

---

> **Live Dump & Teardown Tracker:** See [**`testing-tracker.md`**](testing-tracker.md) for every verified disk dump (what it proved & why), pre-teardown checklists, and upcoming device plans!
> **Shared PMU Hardware & Immortal Firmware Families:** See [**`pmu/`**](pmu/README.md) ([**Armada XP `MSP430F2252` Family (`5N` · `5N2` · `5D` · `5D3`)**](pmu/armada-xp-msp430f2252/README.md))!

## 1. Active & Owned Test Hardware

| Folder | Model | Bays & Interface | SoC / OS Architecture | Host Filesystem | Status |
|---|---|---|---|---|---|
| [`drobo-5n/`](drobo-5n/README.md) | **Drobo 5N** ("Shockwave") | 5 × 3.5" SATA + underside mSATA cache, 1 GbE NAS | Marvell Armada XP MV78460 (quad ARMv7), Dual-OS VxWorks 6.8 + Linux 3.2.96, TI `MSP430F2252` PMU, ~981 MB internal eUSB DOM | GPT + ext4 (`64 TiB` thin LUN, layout `2/18`) | ✅ **Owned & Active / Verified** (`FW 3.1.1`–`4.3.1` unpacked; 1–5 bay SDR/DDR `53/53` runs verified; Custom FW `v1`/`v2`/`v3` confirmed working on our 5N; [`hardware-recovery/`](drobo-5n/hardware-recovery/README.md)) |
| [`drobo-5n2/`](drobo-5n2/README.md) | **Drobo 5N2** ("Baymax") | 5 × 3.5" SATA + underside mSATA cache, 2 × 1 GbE NAS | Marvell Armada XP (`1.6 GHz`), Dual-OS VxWorks 6.8 + Linux 3.2.96 (`60 MiB` JFFS2), **TI `MSP430F2252` PMU (`0/10,144` identical to 5N/5D!)**, removable Apacer eUSB DOM | GPT + ext4 (`64 TiB` thin LUN, layout `2/19`) | 🔥 **Active PMU Revival Breakthrough!** World-first dead-board `MSP430F2252` forensic dump (`0x1040`/`0xF32C`), 1×4 `SBW` + Blue Jumper discovery & live PMU revival ([`hardware-recovery/`](drobo-5n2/hardware-recovery/README.md)) |
| [`drobo-5d/`](drobo-5d/README.md) | **Drobo 5D** ("Bumblebee") | 5 × 3.5" SATA + underside mSATA cache, USB 3.0 (`PLX USB3380`) + 2 × Thunderbolt (`Intel DSL3510L`) DAS | Shared 5-slot Armada XP (`200-00038-005`, `1 GB` DDR3), **Single-OS monolithic VxWorks 6.8** + ROMFS `runesa.vxe`, **TI `MSP430F2252` PMU (verified!)**, `982 MiB` Apacer eUSB DOM (`1005:b155`) | Host-formatted raw SCSI LUN(s) (NTFS / HFS+ / exFAT, layout `0/34`) | ✅ **Owned & Active — Recovery, Teardown & DOM Complete!** (`FW 3.2.2`–`4.2.3` archived; 3–5 bay SDR/DDR `38/38` runs verified; teardown guide + DOM backup + [`hardware-recovery/`](drobo-5d/hardware-recovery/README.md)) |
| [`drobo-b800fs/`](drobo-b800fs/README.md) | **Drobo B800fs / ProFS** ("Fugitoid") | 8 × 3.5" SATA, 2 × 1 GbE NAS | Marvell `MV78200` Dual-OS (`Linux 2.6.22.18` + `VxWorks 5.5`; `FW 2.1.8` unpacked: built-in Dropbear SSH, `DroboSync` `rsyncd`, `bond0`, zero GA!) | GPT + ext4 (8-bay NAS, 2× 16 TiB volumes) | ✅ **Owned by Acbace25 — Static RE Complete (`FW 2.1.8`), Teardown & Live 8-Bay Verification Next!** |
| [`droboshare/`](droboshare/README.md) | **DroboShare** ("Sled") | USB 2.0 → 1 GbE NAS Sled (for Gen1/Gen2) | Marvell Orion `ARM926EJ-S`, `Linux 2.6.12.6-arm1`, U-Boot `1.1.1`/`1.1.4`, Paragon `ufsd.ko` (R/W NTFS/HFS+), unsigned `DSIH` v1 `.tds` (`.tar.gz` + `uImage`) | Native NTFS / HFS+ / ext3 / FAT32 over SMB | 🆕 **2 Units Acquired by Acbace25 (£13!) — Firmware `v1.0.1`–`v1.1.2` Pre-Analyzed, Teardown & UART Next!** |
| [`drobo-pro/`](drobo-pro/README.md) | **DroboPro** (`DRPR1-A`) | 8 × 3.5" SATA, iSCSI / FireWire 800 / USB 2.0 | Shares `MV78200` Dual-OS platform with B800fs (`FW 1.2.3` verified `imageKey = 0x18812005`) | Host-formatted DAS / single-initiator iSCSI (`0/24`) | ⬜ **Community / Future Target** |

---

## 2. Cross-Model `TDIH` Firmware Discovery (`imageKey = 0x18812005` — **17 / 17 Models Verified!**)

> **Full 17-Model Deep-Dive Matrix:** See [**`all-models-hardware-matrix.md`**](all-models-hardware-matrix.md) for the complete internal Board-ID/Codename map (`01A`–`02D`), per-model I²C expander (`0x20`/`0x23`/`0x22`), Blue LED (`bspBlueLedMap`), and `PMU_DiskTempDelta` tables, Drobo Mini (`Wheems`) & B1200i (Cavium Octeon MIPS64 BE) profiles, all 13 Drobo 5N firmware releases (`3.1.1` → `4.3.1`), and the DroboShare `.tds` (`DSIH` v1) header spec!

Using the community-preserved **`DroboApps_Full`** archive (**Dhomas1**), we tested the latest official firmware for **every single one of all 17 Drobo product models** (noting that `.tdz` releases on Gen2, Drobo FS, B800fs, and B800i are simply standard ZIP files wrapping a `.tdf`). **100% (`17/17`) of Drobo's entire product history uses the exact same unsigned `TDIH` header & hardcoded `imageKey = 0x18812005` XOR signature — zero RSA or ECDSA signing anywhere:**

| Model | `TDIH` Model ID | Verified Release | Container / Arch | Segment Layout | `imageKey = 0x18812005` |
|---|---|---|---|---|---|
| **Drobo Gen2** | `Drobbie` | `1.4.2` (`.tdz` ZIP) | `TDIH v4` (`484 B`) | Monolithic `3.33 MB` payload | ✅ **EXACT** |
| **Drobo S** | `Drobo3` | `2.1.5` | `TDIH v5` (`556 B`) | `FPGA` (781 KB) + `VXIM` (`uImage` gzip) | ✅ **EXACT** |
| **Drobo Gen3 / 5C** | `4D` | `4.2.3` *(identical binary!)* | ARM32/LE ELF | `VXIM` (`19.28 MB`, unstripped `runesa.vxe`) | ✅ **EXACT** |
| **Drobo 5D / Mini** | `5D/Mini` | `3.2.2`–`4.2.3` (6/6) | ARM32/LE ELF | `VXIM` (+ `UBBB` & `UBWH` on `3.2.2`/`4.1.3`) | ✅ **EXACT** |
| **Drobo 5D3** | `Marvin` | `4.2.3` | ARM32/LE ELF | `VXIM` (`20.78 MB`, unstripped `runesa.vxe`, VxWorks-only, removable TB daughter board) | ✅ **EXACT** |
| **Drobo 8D** | `Gerty` | `4.2.3` | ARM32/LE ELF | `VXIM` (`20.10 MB`, unstripped `runesa.vxe`) | ✅ **EXACT** |
| **Drobo FS** | `DroboNAS` | `1.2.7` (`.tdz` ZIP) | Dual-OS (`Linux 2.6.22.18` + VxWorks) | Flash-aligned `LXKI` + `LXFS` + `VXIM` | ✅ **EXACT** |
| **Drobo B800fs / ProFS** | `Fugitoid` | `2.1.8` (`.tdz` ZIP) | Dual-OS (`Linux 2.6.22.18` + VxWorks) | Flash-aligned `LXKI` + `LXFS` + `VXIM` | ✅ **EXACT** |
| **Drobo 5N** | `5N` | `3.1.1`–`4.3.1` (5/5) | ARM32/LE Dual-OS (`Linux 3.2.96-3`) | `VXI2`/`VXIM` + `RTPI` + `LXKI` + `LXFS` (`30 MiB`) | ✅ **EXACT** |
| **Drobo 5N2** | `5N2` (`Baymax 1.0`) | `4.3.1` | ARM32/LE Dual-OS (`1.6 GHz`, `Linux 3.2.96-3`) | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`60 MiB` — 2× 5N!) | ✅ **EXACT** |
| **Drobo B810n** | `Kryten` | `4.3.1` | ARM32/LE Dual-OS (`Linux 3.2.96-3`) | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`30 MiB`) | ✅ **EXACT** |
| **DroboPro** | `DroboPro` | `1.2.3` | `MV78200` Dual-OS (`Linux 2.6.22.18` + VxWorks) | Flash-aligned `LXKI` @ `0x0`, `LXFS` @ `0x400000`, `VXIM` @ `0x1200000` | ✅ **EXACT** |
| **Drobo B800i / Elite** | `Voltron` | `2.0.6` (`.tdz` ZIP) | `MV78200` Dual-OS (`Linux 2.6.22.18` + VxWorks) | Flash-aligned `LXKI` + `LXFS` + `VXIM` | ✅ **EXACT** |
| **Drobo B810i** | `Heatwave` | `2.0.1` | ARM32/LE Dual-OS (`Linux 3.2.96-3`) | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`30 MiB`) | ✅ **EXACT** |
| **Drobo B1200i** | `Drobo B1200i` | `1.3.7` | **MIPS BE** ELF | Flash-aligned `LXKI` (`6.18 MB`) + `LXFS` (`22.02 MB`) | ✅ **EXACT** |

---

## 3. Community Firmware & Software Preservation Inventory (`DroboApps_Full` by Dhomas1)

To keep this Git repository lean and well under GitHub's storage and 100 MB per-file limits, we only commit unpacked/verified firmware packages for **actively researched models** (`drobo-5n/`, `drobo-5d/`, and next `drobo-pro/`).

For reference, the community-preserved **`DroboApps_Full` archive (`~3.85 GiB`, 238 files, curated by Dhomas1)** preserves historical firmware zips, PDF release notes, user guides, legacy Drobo Dashboard installers (`1.33 GiB`), and DroboApps packages (`921.5 MiB`) across **17 Drobo models**:

- **Direct-Attached (DAS, Family `0`):** `Gen2` (`1.4.2`), `DroboS` (`2.1.5`), `Gen3` (`3.1.0`–`4.2.3`), `Mini` (`3.0.10`–`3.5.5`), **`5D`** (`3.2.2`–`4.2.3`, imported into [`drobo-5d/firmware/`](drobo-5d/firmware/README.md)), `5C` (`3.5.4`–`4.2.3`), `5D3` (`4.2.1`–`4.2.3`), `8D` (`4.2.3`).
- **Network-Attached (NAS, Family `2`):** `DroboFS` (`1.2.7`), `B800fs / ProFS` (`2.1.6`–`2.1.8`), **`5N`** (`3.1.1`–`4.3.1`, core releases imported into [`drobo-5n/firmware/`](drobo-5n/firmware/README.md)), `5N2` (`4.0.2`–`4.3.1`), `B810n` (`3.5.6`–`4.3.1`).
- **iSCSI / SAN (Family `1`):** **`DroboPro`** (`1.2.3`), `B800i / Elite` (`2.0.5`–`2.0.6`), `B810i` (`1.3.1`–`2.0.1`), `B1200i` (`1.2.0`–`1.3.7`).

*(Additional models can be promoted to their own `devices/<model>/` folder whenever hardware, disk-pack samples, or dedicated reverse-engineering work begins.)*
