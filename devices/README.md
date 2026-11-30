# Drobo Devices (`devices/`)

Drobo firmware, hardware architecture, internal boot OS, and host interfaces **differ significantly by device model**. Every model has its own dedicated folder here so hardware maps, per-version firmware releases, internal Disk-on-Module (DOM) dumps, and custom-OS work stay cleanly separated from device-independent BeyondRAID code (`../beyondraid/`).

---

## 1. Active & Owned Test Hardware

| Folder | Model | Bays & Interface | SoC / OS Architecture | Host Filesystem | Status |
|---|---|---|---|---|---|
| [`drobo-5n/`](drobo-5n/README.md) | **Drobo 5N** ("Shockwave") | 5 × 3.5" SATA + underside mSATA cache, 1 GbE NAS | Marvell Armada XP MV78460 (quad ARMv7), Dual-OS VxWorks 6.8 + Linux 3.2.96, MSP430F1611 PMU, ~981 MB internal eUSB DOM | GPT + ext4 (`64 TiB` thin LUN, layout `2/18`) | ✅ **Active / Verified** (`FW 3.1.1`–`4.3.1` archived & unpacked; 1–5 bay SDR & DDR recovery verified) |
| [`drobo-5d/`](drobo-5d/README.md) | **Drobo 5D** ("Bumblebee") | 5 × 3.5" SATA + underside mSATA cache, USB 3.0 (`PLX USB3380`) + 2 × Thunderbolt DAS | Shared 5-slot Armada XP (`bspCheckPlatformIs5Slot`), **Single-OS monolithic VxWorks 6.8** + ROMFS `runesa.vxe`, MSP430F1611 PMU, internal eUSB DOM | Host-formatted raw SCSI LUN(s) (NTFS / HFS+ / exFAT, layout `0/34`) | ✅ **Active — Firmware & Architecture Verified** (`FW 3.2.2`–`4.2.3` + 9 PDFs archived; hardware teardown & disk-pack tests next) |
| [`drobo-pro/`](drobo-pro/README.md) | **DroboPro** | 8 × 3.5" SATA, iSCSI / FireWire 800 / USB 2.0 | Distinct earlier generation (`FW 1.2.3` verified to use the same `TDIH` `imageKey = 0x18812005`, with flash-aligned `LXKI`/`LXFS`/`VXIM`) | Host-formatted iSCSI/DAS LUN(s) (layout family `1/xx`) | ⏳ **Owned by Acbace25 — Queued** |

---

## 2. Cross-Model `TDIH` Firmware Discovery (`imageKey = 0x18812005`)

Using community-preserved firmware archives (notably **`DroboApps_Full`** preserved by **Dhomas1**), we verified that Drobo reused the **exact same `TDIH` 556-byte header format and hardcoded `imageKey = 0x18812005` XOR signature** (zero RSA/ECDSA cryptographic signing!) across **multiple distinct product lines and hardware generations**:

| Model | `TDIH` Model String | Verified Release(s) | Segment Layout | `imageKey = 0x18812005` Verified? |
|---|---|---|---|---|
| **Drobo 5N** | `5N` | `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, `4.3.1` (5/5) | `VXI2`/`VXIM` + `RTPI` + `LXKI` + `LXFS` (+ `UBSW` on `3.1.1`) | ✅ **EXACT** |
| **Drobo 5D / Mini** | `5D/Mini` | `3.2.2`, `3.5.3`, `3.5.4`, `4.1.3`, `4.2.1`, `4.2.3` (6/6) | `VXIM` (+ `UBBB` & `UBWH` on `3.2.2` & `4.1.3`) | ✅ **EXACT** |
| **Drobo 5D3** | `Marvin` | `4.2.3` (`20,775,665 B`) | `VXIM` (monolithic VxWorks) | ✅ **EXACT** |
| **Drobo 5N2** | `5N2` | `4.3.1` (`85,065,899 B`) | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`60 MiB`) | ✅ **EXACT** |
| **DroboPro** | `DroboPro` | `1.2.3` (`22,278,440 B`) | Flash-aligned `LXKI` @ `0x0`, `LXFS` @ `0x400000`, `VXIM` @ `0x1200000` | ✅ **EXACT** *(non-contiguous alignment noted for future packer support)* |

---

## 3. Community Firmware & Software Preservation Inventory (`DroboApps_Full` by Dhomas1)

To keep this Git repository lean and well under GitHub's storage and 100 MB per-file limits, we only commit unpacked/verified firmware packages for **actively researched models** (`drobo-5n/`, `drobo-5d/`, and next `drobo-pro/`).

For reference, the community-preserved **`DroboApps_Full` archive (`~3.85 GiB`, 238 files, curated by Dhomas1)** preserves historical firmware zips, PDF release notes, user guides, legacy Drobo Dashboard installers (`1.33 GiB`), and DroboApps packages (`921.5 MiB`) across **17 Drobo models**:

- **Direct-Attached (DAS, Family `0`):** `Gen2` (`1.4.2`), `DroboS` (`2.1.5`), `Gen3` (`3.1.0`–`4.2.3`), `Mini` (`3.0.10`–`3.5.5`), **`5D`** (`3.2.2`–`4.2.3`, imported into [`drobo-5d/firmware/`](drobo-5d/firmware/README.md)), `5C` (`3.5.4`–`4.2.3`), `5D3` (`4.2.1`–`4.2.3`), `8D` (`4.2.3`).
- **Network-Attached (NAS, Family `2`):** `DroboFS` (`1.2.7`), `B800fs / ProFS` (`2.1.6`–`2.1.8`), **`5N`** (`3.1.1`–`4.3.1`, core releases imported into [`drobo-5n/firmware/`](drobo-5n/firmware/README.md)), `5N2` (`4.0.2`–`4.3.1`), `B810n` (`3.5.6`–`4.3.1`).
- **iSCSI / SAN (Family `1`):** **`DroboPro`** (`1.2.3`), `B800i / Elite` (`2.0.5`–`2.0.6`), `B810i` (`1.3.1`–`2.0.1`), `B1200i` (`1.2.0`–`1.3.7`).

*(Additional models can be promoted to their own `devices/<model>/` folder whenever hardware, disk-pack samples, or dedicated reverse-engineering work begins.)*
