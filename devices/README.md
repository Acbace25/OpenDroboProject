# Drobo Devices (`devices/`)

Drobo firmware, hardware architecture, internal boot OS, and host interfaces **differ significantly by device model**. Every model has its own dedicated folder here so hardware maps, per-version firmware releases, internal Disk-on-Module (DOM) dumps, and custom-OS work stay cleanly separated from device-independent BeyondRAID code (`../beyondraid/`).

---

> - 🚨 **Dead Drobo? Start Here:** [**Hardware-Free BeyondRAID Data Recovery Handbook (`docs/guides/data-recovery.md`)**](../docs/guides/data-recovery.md) ⭐
> - 🧠 **How Every Drobo Actually Works (Dual-OS CPUs, PMU & BeyondRAID Principle vs. Practice):** [**`docs/beyondraid/how-drobo-and-beyondraid-work.md`**](../docs/beyondraid/how-drobo-and-beyondraid-work.md) 🆕 *(plus a dedicated `how-it-works.md` inside every device folder below!)*
> - 📋 **Live Dump & Teardown Tracker:** See [**`testing-tracker.md`**](testing-tracker.md) for every verified disk dump (what it proved & why), pre-teardown checklists, and upcoming device plans!
> - ⚡ **Shared PMU Hardware & Immortal Firmware Families:** See [**`pmu/`**](pmu/README.md) ([**Armada XP `MSP430F2252` Family (`5N` · `5N2` · `5D` · `5D3`)**](pmu/armada-xp-msp430f2252/README.md))!

## 1. Active & Owned Test Hardware

| Folder | Model | Bays & Interface | SoC / OS Architecture | Host Filesystem | Status |
|---|---|---|---|---|---|
| [`drobo-5n/`](drobo-5n/README.md) · [How It Works](drobo-5n/how-it-works.md) | **Drobo 5N** ("Shockwave") | 5 × 3.5" SATA + underside mSATA cache, 1 GbE NAS | Marvell Armada XP MV78460 (quad ARMv7), Dual-OS VxWorks 6.8 + Linux 3.2.96, TI `MSP430F2252` PMU, ~981 MB internal eUSB DOM | GPT + ext4 (`64 TiB` thin LUN, layout `2/18`) | ✅ **Owned & Active / Verified** (`53/53` runs verified; `5N-ODP-CF-*` live; prebuilt `fuse.ko`/`ntfs.ko`/`hfsplus.ko`; [`hardware-recovery/`](drobo-5n/hardware-recovery/README.md)) |
| [`drobo-5n2/`](drobo-5n2/README.md) · [How It Works](drobo-5n2/how-it-works.md) | **Drobo 5N2** ("Baymax") | 5 × 3.5" SATA + underside mSATA cache, 2 × 1 GbE NAS | Marvell Armada XP (`1.6 GHz`), Dual-OS VxWorks 6.8 + Linux 3.2.96 (`60 MiB` JFFS2), **TI `MSP430F2252` PMU**, removable Apacer eUSB DOM | GPT + ext4 (`64 TiB` thin LUN, layout `2/19`) | ✅ **Owned & Active** (Both dead boards revived, Immortal PMU `v124` + `5N2-ODP-CF-*` live-verified; [`hardware-recovery/`](drobo-5n2/hardware-recovery/README.md)) |
| [`drobo-5d/`](drobo-5d/README.md) · [How It Works](drobo-5d/how-it-works.md) | **Drobo 5D** ("Bumblebee") | 5 × 3.5" SATA + underside mSATA cache, USB 3.0 (`PLX USB3380`) + 2 × Thunderbolt (`Intel DSL3510L`) DAS | Shared 5-slot Armada XP (`200-00038-005`, `1 GB` DDR3), **Single-OS monolithic VxWorks 6.8** + ROMFS `runesa.vxe`, **TI `MSP430F2252` PMU**, `982 MiB` Apacer eUSB DOM | Host-formatted raw SCSI LUN(s) (NTFS / HFS+ / exFAT, layout `0/34`) | ✅ **Owned & Active** (`40/40` runs verified; 34-photo teardown + DOM + revived + `5D-ODP-CF-*` + PC-Rel `+EXTRAS` QEMU-verified!) |
| [`drobo-b800fs/`](drobo-b800fs/README.md) · [How It Works](drobo-b800fs/how-it-works.md) | **Drobo B800fs / ProFS** ("Fugitoid") | 8 × 3.5" SATA (`2× 88SX7042`), 2 × 1 GbE NAS | Marvell `MV78200` Dual-OS (**`VxWorks 6.3 WIND 2.9`** + `Linux 2.6.22.18`), **`64 MiB` Spansion NOR**, **`TI MSP430F2132`** (`U47`) | GPT + ext4 (8-bay NAS, 2× 16 TiB volumes) | ✅ **Owned & Active** (48-photo teardown, Dual UART, full `64 MiB` NOR dump, Root SSH, QEMU-verified `B800FS-ODP-CF-SSH+HARDENED.tdf`!) |
| [`droboshare/`](droboshare/README.md) · [How It Works](droboshare/how-it-works.md) | **DroboShare** ("Sled") | USB 2.0 → 1 GbE NAS Sled (for USB Drobo DAS) | Marvell Orion `88F5182-A2`, **Linux `2.6.12.6-arm1` ONLY** (zero VxWorks, **zero MSP430 PMU!**), Paragon `ufsd.ko`, `16 MiB` NOR | Native NTFS / HFS+ / ext3 / FAT32 over SMB | ✅ **2 Units Owned** (PCB teardown, live `.tds` OTA, `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` ready for live 5D USB test!) |
| [`drobo-pro/`](drobo-pro/README.md) · [How It Works](drobo-pro/how-it-works.md) | **DroboPro** (`DRPR1-A`) | 8 × 3.5" SATA, iSCSI / FireWire 800 / USB 2.0 | Shares `DroboPro MB V3.1` `MV78200` Dual-OS (`VxWorks 6.3` + `Linux 2.6.22.18` `iscsiTgt`) + `TI MSP430F2132` with B800fs | Host-formatted DAS / single-initiator iSCSI (`0/24`) | ⬜ **Community / Future Target** |

### Complete 13-Model Reference Device Hubs (19/19 Total Drobo Models Documented!)

Every other Drobo product ever released now has its own dedicated hub (`README.md` + `how-it-works.md`) with verified SoC, OS, `TDIH`, PMU, and BeyondRAID recovery details:

- **Direct-Attached (DAS):** [`drobo-gen1/`](drobo-gen1/README.md) (`RaptorM`) · [`drobo-gen2/`](drobo-gen2/README.md) (`Drobbie`) · [`drobo-s/`](drobo-s/README.md) (`Drobo3` + Virtex-5 FPGA) · [`drobo-mini/`](drobo-mini/README.md) (`Wheems`) · [`drobo-gen3/`](drobo-gen3/README.md) (`4D`) · [`drobo-5c/`](drobo-5c/README.md) (`4D/5C`) · [`drobo-5d3/`](drobo-5d3/README.md) (`Marvin`) · [`drobo-8d/`](drobo-8d/README.md) (`Gerty`)
- **Network-Attached (NAS):** [`drobo-fs/`](drobo-fs/README.md) (`DroboNAS`) · [`drobo-b810n/`](drobo-b810n/README.md) (`Kryten`)
- **iSCSI SAN:** [`drobo-b800i/`](drobo-b800i/README.md) (`Voltron`) · [`drobo-b810i/`](drobo-b810i/README.md) (`Heatwave`) · [`drobo-b1200i/`](drobo-b1200i/README.md) (`Cavium Octeon` `PQStripe`)

---

## 2. Cross-Model `TDIH` Firmware Discovery (`imageKey = 0x18812005` — **18 / 18 Models Verified!**)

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
