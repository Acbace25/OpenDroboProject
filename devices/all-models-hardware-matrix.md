# Complete 17-Model Drobo Hardware, OS & Firmware Architecture Matrix

Comprehensive byte- and symbol-verified architectural encyclopedia covering **all 17 Drobo storage models** (plus DroboShare), extracted directly from official firmware containers in the community-preserved **`DroboApps_Full`** archive (**Dhomas1**).

Every board ID, internal codename, SoC architecture, OS split, `TDIH` header layout, `imageKey = 0x18812005` verification, I²C expander address table, Blue LED pin map, and thermal delta array below was verified directly against unpacked firmware ELFs (`vxWorks`, `runesa.vxe`, `LxImage`, `rootfs.jffs2`).

---

## 1. Internal Drobo Board IDs & Engineering Codenames

Extracted directly from `vxWorks` board-identification tables across the Armada XP and legacy firmware families:

| Board ID | Retail Model | Internal Codename | Family | Bays & Cache | Host Interface |
|---|---|---|---|---|---|
| `01A` | **Drobo 5N** | **Shockwave** | NAS (`2/18`) | 5 × 3.5" + mSATA | 1 × GbE |
| `01C` | **Drobo B810i** | **Heatwave** | iSCSI (`1/xx`) | 8 × 3.5" | 2 × GbE iSCSI |
| `01D` | **Drobo Gen3** | **Bender** (`4D`) | DAS (`0/34`) | 4 × 3.5" | USB 3.0 |
| `020` | **Drobo B810n** | **Kryten** | NAS (`2/18`) | 8 × 3.5" | 2 × GbE |
| `021` | **Drobo 5C** | **Bev** *(shares exact `4D` binary with Gen3!)* | DAS (`0/34`) | 5 × 3.5" | USB-C (USB 3.0) |
| `022` | **Drobo 8D** | **Gerty** | DAS (`0/34`) | 8 × 3.5" + mSATA | 2 × Thunderbolt 3 |
| `023` | **Drobo 5N2** | **Baymax** | NAS (`2/18`) | 5 × 3.5" + mSATA | 2 × GbE (`1.6 GHz` SoC) |
| `026` | **Drobo 5D3** | **Marvin** | DAS (`0/34`) | 5 × 3.5" + mSATA | USB-C + 2 × Thunderbolt 3 *(removable TB daughter board)* |
| — | **Drobo 5D / 5Dt** | **Bumblebee** | DAS (`0/34`) | 5 × 3.5" + mSATA | USB 3.0 (`PLX USB3380`) + 2 × TB1/TB2 |
| — | **Drobo Mini** | **Wheems** | DAS (`0/34`) | 4 × 2.5" + mSATA | USB 3.0 + 2 × Thunderbolt 1 |
| — | **Drobo Gen2** | **Drobbie** | DAS (`0/xx`) | 4 × 3.5" | USB 2.0 + FireWire 800 |
| — | **Drobo S / S2** | **Drobo3** | DAS (`0/xx`) | 5 × 3.5" | USB 2.0/3.0 + FireWire 800 + eSATA |
| — | **Drobo FS** | **DroboNAS** | NAS (`2/xx`) | 5 × 3.5" | 1 × GbE |
| — | **Drobo B800fs / ProFS** | **Fugitoid** | NAS (`2/xx`) | 8 × 3.5" | 2 × GbE (`Marvell 88E1121R`) |
| — | **DroboPro** | **DroboPro** | iSCSI/DAS (`1/xx`) | 8 × 3.5" | GbE iSCSI + FW800 + USB 2.0 |
| — | **Drobo B800i / Elite** | **Voltron** | iSCSI (`1/xx`) | 8 × 3.5" | 2 × GbE iSCSI + USB 2.0 |
| — | **Drobo B1200i** | **B1200i** | iSCSI (`1/xx`) | 12 × 3.5" | 3 × GbE iSCSI (MIPS64 Cavium Octeon) |

*(Additional internal/unreleased codenames referenced inside Armada XP `vxWorks` strings: `024 Eve`, `027 Krymax`, `02D WALL-E`, and `Optimus Prime` — the internal development reference board without NOR flash.)*

---

## 2. Master 17-Model Firmware, SoC, OS & Internal Storage Map

**100% (`17/17`) of Drobo's entire product lineup** uses the exact same unsigned **`TDIH`** firmware container and hardcoded **`imageKey = 0x18812005`** XOR signature (`flashCheckSignature`, zero RSA/ECDSA). `.tdz` archives (Gen2, FS, B800fs, B800i) are simply standard ZIP files containing a `.tdf`.

| Model | Latest Verified FW | CPU / SoC Architecture | OS Architecture | Internal Boot Storage | `.tdf` Segment Layout | `imageKey = 0x18812005` |
|---|---|---|---|---|---|---|
| **Gen2** (`Drobbie`) | `1.4.2` (`.tdz`) | ARM32 LE (Marvell) | Single-OS VxWorks (`uImage` gzip `8.04 MB`) | Onboard NOR Flash | `TDIH v4` (`484 B` hdr), monolithic `3.33 MB` payload | ✅ |
| **Drobo S** (`Drobo3`) | `2.1.5` | Marvell MV78x00 ARM32 LE + FPGA | Single-OS VxWorks (`uImage` gzip `8.41 MB`) | Onboard NOR Flash | `FPGA` (`781 KB`) + `VXIM` | ✅ |
| **Gen3 / 5C** (`4D`) | `4.2.3` *(identical!)* | Marvell Armada XP ARM32 LE | **Single-OS VxWorks 6.8** + embedded ROMFS `runesa.vxe` | Internal eUSB DOM + SPI Flash | `VXIM` (`19.28 MB`) | ✅ |
| **Mini** (`Wheems`) | `3.5.5` *(shares `5D/Mini`!)* | Marvell Armada XP ARM32 LE | **Single-OS VxWorks 6.8** + embedded ROMFS `runesa.vxe` | Internal eUSB DOM + SPI Flash | `VXIM` (+ `UBWH` U-Boot on `3.2.2`/`4.1.3`) | ✅ |
| **5D / 5Dt** (`Bumblebee`) | `4.2.3` | Marvell Armada XP ARM32 LE | **Single-OS VxWorks 6.8** + embedded ROMFS `runesa.vxe` | Internal eUSB DOM + SPI Flash | `VXIM` (`19.63 MB`) (+ `UBBB` on `3.2.2`/`4.1.3`) | ✅ |
| **5D3** (`Marvin`) | `4.2.3` | Marvell Armada XP `1.6 GHz` ARM32 LE | **Single-OS VxWorks 6.8** + embedded ROMFS `runesa.vxe` | Internal eUSB DOM + SPI Flash | `VXIM` (`20.78 MB`) | ✅ |
| **8D** (`Gerty`) | `4.2.3` | Marvell Armada XP ARM32 LE | **Single-OS VxWorks 6.8** + embedded ROMFS `runesa.vxe` | Internal eUSB DOM + SPI Flash | `VXIM` (`20.10 MB`) | ✅ |
| **Drobo FS** (`DroboNAS`) | `1.2.7` (`.tdz`) | Marvell MV78100 ARM32 LE | Dual-OS (`Linux 2.6.22.18` + VxWorks `8.00 MB`) | Onboard NOR Flash | Flash-aligned `LXKI` + `LXFS` + `VXIM` | ✅ |
| **B800fs / ProFS** (`Fugitoid`) | `2.1.8` (`.tdz`) | Marvell MV78200 ARM32 LE | Dual-OS (`Linux 2.6.22.18` + VxWorks `8.01 MB`) | Onboard NOR Flash | Flash-aligned `LXKI` + `LXFS` + `VXIM` | ✅ |
| **5N** (`Shockwave`) | `4.3.1` | Marvell Armada XP MV78460 ARM32 LE | Dual-OS AMP (Core 0 VxWorks 6.8 + Cores 1–3 `Linux 3.2.96-3`) | Internal eUSB DOM + 64 MiB NOR (`rfs0`/`rfs1`) + SPI | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`30 MiB` JFFS2 LE) | ✅ |
| **5N2** (`Baymax`) | `4.3.1` | Marvell Armada XP `1.6 GHz` ARM32 LE | Dual-OS AMP (VxWorks 6.8 + `Linux 3.2.96-3`) | Internal eUSB DOM + 128 MiB NOR + SPI | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`60 MiB` JFFS2 LE — **2× 5N!**) | ✅ |
| **B810n** (`Kryten`) | `4.3.1` | Marvell Armada XP ARM32 LE | Dual-OS AMP (VxWorks 6.8 + `Linux 3.2.96-3`) | Internal eUSB DOM + 64 MiB NOR + SPI | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`30 MiB` JFFS2 LE) | ✅ |
| **DroboPro** | `1.2.3` | Marvell MV78200 ARM32 LE | Dual-OS (`Linux 2.6.22.18` + VxWorks `8.18 MB`) | Onboard NOR Flash | Flash-aligned `LXKI` (`0x0`), `LXFS` (`0x400000`), `VXIM` (`0x1200000`) | ✅ |
| **B800i / Elite** (`Voltron`) | `2.0.6` (`.tdz`) | Marvell MV78200 ARM32 LE | Dual-OS (`Linux 2.6.22.18` + VxWorks `8.30 MB`) | Onboard NOR Flash | Flash-aligned `LXKI` + `LXFS` + `VXIM` | ✅ |
| **B810i** (`Heatwave`) | `2.0.1` | Marvell Armada XP ARM32 LE | Dual-OS AMP (VxWorks 6.8 + `Linux 3.2.96-3`) | Internal eUSB DOM + 64 MiB NOR + SPI | `VXI2` + `RTPI` + `LXKI` + `LXFS` (`30 MiB` JFFS2 LE) | ✅ |
| **B1200i** | `1.3.7` | **Cavium Octeon MIPS64 BE** (`ELF64 MSB`) | **Dual-OS AMP** (Wind River `Linux 2.6.34.10` + `/vxWorks` `24.5 MiB` MIPS32 BE ELF + `runesa.vxe` `82,480` syms!) | Onboard Flash | `LXKI` (`6.18 MB` MIPS64 ELF) + `LXFS` (`22.02 MB` **Big-Endian JFFS2** `0x1985`) | ✅ |

---

## 3. Armada XP Per-Model Hardware Deltas (I²C Expanders, Blue LEDs & Thermal Offsets)

Every modern Armada XP Drobo firmware image (`5N`, `5N2`, `5D`, `5D3`, `Mini`, `Gen3`, `5C`, `8D`, `B810n`, `B810i`) shares the **same core `vxWorks` BSP software layout**: `PMUDevName = "/tyCo/2"`, `Pmu_DVT_Firmware` / `sysPmuInit`, `SPANSION S25FL128` / `MX25L6405` SPI flash, internal FAT16 eUSB DOM (`/bd0`), and PCA9555 I²C expanders — differing in three compile-time tables verified directly from `vxWorks`. *(Hardware note: Family A **`MSP430F2252`** silicon & Immortal PMU `v124` are **live hardware-verified on `5N`, `5N2`, and `5D`**; `S`, `Pro`, `FS`, `B800fs`, and `B800i` use the older **`TI MSP430F2132`** (`U47`, `8 KiB` flash, `0xE000..0xF5FE`, live-verified on Acbace25's `B800fs`!); only **`Gen1`, `Gen2`, `DroboShare`, and `B1200i`** contain NO MSP430 PMU! See [`devices/pmu/README.md`](pmu/README.md).)*

| Platform Table | `I2CExpanderTable` (TWSI1 / `i2c-1` PCA9555s) | 10 Blue LEDs (`bspBlueLedMap` @ `i2c-0 0x21`) | `PMU_DiskTempDelta` (Signed °C per slot) |
|---|---|---|---|
| **5D / 5Dt** (`Bumblebee`) | `16 B`: `0x20` (P0/P1 bay LEDs) + `0x23` (P0 power, P1 detect) | `[0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` *(interleaved!)* | **`[+7, +1, -2, -4, -4]`** |
| **5N** (`Shockwave`) & **5N2** (`Baymax`) | `16 B`: `0x20` (P0/P1) + `0x23` (P0/P1) | `[0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` *(interleaved!)* | **`[+4, +4, +4, +1, 0]`** |
| **Drobo Mini** (`Wheems`) | `16 B`: `0x20` (P0/P1) + `0x23` (P0/P1) | `[0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` *(interleaved!)* | **`[-20, -20, -20, -20, 0]`** *(heavy cooling offset for compact 2.5" enclosure!)* |
| **Gen3 / 5C** (`BenderEVT1` / `EVT2`) | EVT1: `16 B` (`0x20` + `0x23`); **EVT2: `8 B` (`0x20` P0/P1 ONLY!)** | `[0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` *(interleaved!)* | Classic `[0, 0, +1, +1, 0]` |
| **5D3** (`Marvin`) | `16 B`: `0x20` + `0x23` | `[0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` *(interleaved!)* | Uses 5D thermal profile |
| **B810n** (`Kryten`) & **B810i** (`Heatwave`) | `16 B`: `0x20` + `0x23` (`slotToI2CExpanderTableKryten = 384 B`, 8 bays) | **`[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]` *(sequential!)*** | 8-byte `PMU_DiskTempDelta_Kryten` |
| **8D** (`Gerty`) | **`20 B` (3 chips!):** `0x20` (P0/P1) + `0x23` (P0/P1) + **`0x22` (P0)** (`432 B` slot table!) | **`[0, 1, 2, 3, 4, 5, 6, 7, 8, 9]` *(sequential!)*** | 8-bay profile |

### Spotlight: Drobo Mini (`Wheems`) Hardware & Firmware Profile
- **Unified `5D/Mini` Firmware Package:** Drobo Mini (`3.0.10`–`3.5.5`) shares the exact same Armada XP VxWorks/BeyondRAID codebase and `TDIH` model ID (`"5D/Mini"`) as the Drobo 5D, with its own U-Boot image (`UBWH.bin` = "U-Boot Wheems") packaged alongside `UBBB.bin` ("U-Boot Bumblebee") in early unified `.tdf` releases.
- **Storage & Chassis:** 4 × 2.5" SATA drive bays + 1 × underside mSATA Hot Data Cache SSD, USB 3.0 + dual Thunderbolt 1, internal eUSB DOM, and MSP430 PMU.
- **Why Mini Packs Are Isolated in Official Migration Charts:** Even though Mini uses the same DAS family (`0/34`) and `runesa.vxe` engine, its 2.5" physical bay geometry and `PMU_DiskTempDelta_Mini = [-20, -20, -20, -20, 0]` caused Drobo to restrict official chassis migration to Mini-only — yet offline recovery in [`beyondraid/recovery/`](../beyondraid/README.md) reads Mini packs identically to 5D/Gen3/5C!

---

## 4. Drobo 5N Firmware Evolution Timeline (`3.1.1` → `4.3.1`, All 13 Releases)

Verified across all 13 official Drobo 5N `.tdf` packages in `DroboApps_Full`:

| Release | `build_tag` | Segments & Sizes | Linux Kernel (`LXKI`) | Architectural Milestone |
|---|---|---|---|---|
| `3.1.1` | `0x0023002d` | `UBSW:782K`, `VXIM:14347K`, `LXKI:3075K`, `LXFS:30720K` | `Linux-3.2.27` | Original monolithic `VXIM` (VxWorks + ESA linked together) |
| `3.2.0`–`3.2.3` | `0x002d1ac1`–`0x003e23dd` | `UBSW:782K`, `VXIM:16359K`, `LXKI:3111K`, `LXFS:30720K` | `Linux-3.2.27` | Expanded BeyondRAID (`VXIM` +2 MB) |
| `3.3.0` | `0x004b2adf` | `UBSW:782K`, `VXIM:16358K`, `LXKI:3149K`, `LXFS:30720K` | `Linux-3.2.27` | Last `Linux-3.2.27` build |
| `3.5.6` | `0x00543646` | **`UBSW:782K`**, `VXIM:17226K`, `LXKI:3628K`, `LXFS:30720K` | `Linux-3.2.58-2` | **Last 5N release shipping U-Boot (`UBSW`)**; kernel bumped to `3.2.58-2` |
| `3.5.7`, `3.5.13` | `0x00553898`, `0x0063669e` | `VXIM:17264K`, `LXKI:3628K`, `LXFS:30720K` | `Linux-3.2.58-2` | No `UBSW`; final `3.x` monolithic `VXIM` series |
| **`4.1.2`** | `0x00739c98` | **`VXI2:7511K`, `RTPI:10760K`**, `LXKI:3124K`, `LXFS:30720K` | **`Linux-3.2.96-3`** | **Major Architecture Split:** `VXIM` split into `VXI2` (VxWorks kernel) + `RTPI` (`runesa.vxe` RTP process); `64 TiB` volumes & Samba 4.4 |
| **`4.2.1`** | `0x007bbdaf` | `VXI2:7516K`, `RTPI:10972K`, `LXKI:3124K`, `LXFS:30720K` | `Linux-3.2.96-3` | **✅ Recommended / Last Known-Good Stable Release**; archived in [`drobo-5n/firmware/4.2.1/`](drobo-5n/firmware/4.2.1/README.md) |
| `4.3.0`, `4.3.1` | `0x007dca98`, `0x007ecaf9` | `VXI2:7520K`, `RTPI:10997K`, `LXKI:3113K`, `LXFS:30720K` | `Linux-3.2.96-3` | **⛔ PULLED BY DROBO (VERIFIED BAD) — DO NOT FLASH!** Archived strictly for offline research in [`drobo-5n/firmware/4.3.1/`](drobo-5n/firmware/4.3.1/README.md) |

---

## 5. Legacy DroboShare `.tds` (`DSIH` v1) Container Format

Inspecting `DroboShare.zip` (`v1.0.1.tds` – `v1.1.2.tds` / `v51SledUpgrade.tds` + `ReleaseNotes51.txt`) decoded Drobo's predecessor container to `.tdf` (`TDIH`):

- **Header:** **280-byte (`0x118`) Big-Endian `DSIH` ("DroboShare Image Header")**:
  - `0x00`: `uint32 header_size` = `0x00000118` (`280` bytes)
  - `0x04`: `uint32 version` = `0x00000001`
  - `0x08`: `char[4] magic` = `"DSIH"`
  - `0x0C`: `uint32 build_or_flags` = `0x00022328`
  - `0x10`: `uint32 rootfs_size` = `0x006A5670` (`6,968,944` B — gzipped JFFS2 rootfs beginning at `0x120`, right after an 8-byte zero pad at `0x118`)
  - `0x14`: `uint32 kernel_size` = `0x0019EEC0` (`1,699,520` B — Linux `uImage` `0x27051956` starting at `0x118 + 8 + rootfs_size = 0x6A5790`; `280 + 8 + 6,968,944 + 1,699,520 = 8,668,752` B = exact file size of `v1.1.2.tds`!)
- **Factory SSH Note (`ReleaseNotes51.txt`):** *"SSH is now disabled on the sled with this build. If you need to enable it please do `dropbear` on the serial shell or to permanently enable it uncomment it in `/etc/init.sh` and reboot."*
