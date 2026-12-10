# BeyondRAID Compatibility & Validation Matrix

Because BeyondRAID on-disk layouts, metadata versions, and host filesystems can vary by **Drobo model**, **firmware version**, **drive count**, and **redundancy mode**, this page tracks **exactly what has been tested and proven** versus what is still **untested / in progress**.

---

## 1. Tested Device Models & Firmware Releases

*(See [**Cross-Chassis Disk Pack Migration & Universal Recovery Study**](cross-chassis-and-migration.md) for Drobo's official DAS/NAS/iSCSI migration charts, exact machine-code `understandLayout()` whitelists across all 8 modern ARM32 models, and how OpenDroboProject bypasses Drobo's cross-model locks!)*

| Device Model | Bays & Interface | Host Filesystem | Firmware Tested | Metadata Observed | Recovery Status | Device Hub |
|---|---|---|---|---|---|---|
| **Drobo 5N** | 5-bay NAS (GbE + underside mSATA cache) | GPT + ext4 (`64 TiB` thin LUN) | `4.2.1-8.123.114095` *(firmwares `3.1.1`–`4.3.1` unpacked)* | `DIS v19`, Global Meta `2/18` (NAS), `RMMD v8`, `ZIS v9`, `Z0IT v5`, `CLT v6` | ✅ **v0.1 COMPLETE & VERIFIED** (ALL 1–5 HDD SDR & 3–5 HDD DDR configs + mixed-zone packs!) | [`devices/drobo-5n/`](../../devices/drobo-5n/README.md) |
| **Drobo 5D** | 5-bay DAS (USB 3.0 / Thunderbolt + mSATA cache) | GPT/MBR + NTFS / HFS+ / exFAT (`64 TiB` thin LUN) | `4.2.3` *(firmwares `3.2.2`–`4.2.3` archived & verified)* | `DIS v19` (`LBA 0` HDD / `LBA 8` mSATA), Global Meta `0/34` (DAS), `RMMD v8`, `ZIS v9`, `Z0IT v5`, **`TI0Z-MA` (`AM-ODS` v2 `+6s`/`+8s`)**, `CATLooku v6` | ✅ **LIVE HARDWARE VERIFIED (SDR & DDR, 3–5 Bays + mSATA + Power Cut)** (`500×3 + 1 TB + 2 TB` + `250 GB` mSATA **NTFS**: SDR `4/4`, DDR `Mirrored3` `7/7`, `DRStripe4` `11/11`, **AND `DRStripe5` `12 KiB` `16/16`** = **`38/38` runs, `3.88 GiB` 100% SHA-256**!) | [`devices/drobo-5d/`](../../devices/drobo-5d/README.md) |
| **Drobo B800fs / ProFS** | 8-bay NAS (2 × 1 GbE) | GPT + ext4 | `2.1.8` *(`Fugitoid`, `imageKey = 0x18812005` verified; **owned by Acbace25**)* | NAS Major `2`; Marvell `MV78200` dual-core AMP (`Linux 2.6.22.18` + VxWorks) | ⏳ **Queued Next (After 5N & 5D)** | [`devices/drobo-b800fs/`](../../devices/drobo-b800fs/README.md) |
| **DroboPro** | 8-bay iSCSI / FireWire 800 / USB 2.0 | NTFS / HFS+ / ext4 | `1.2.3` *(`imageKey = 0x18812005` verified)* | `0/24` (DAS/single-initiator iSCSI); Marvell `MV78200` dual-core AMP | ⬜ **Community dumps welcome** | [`devices/drobo-pro/`](../../devices/drobo-pro/README.md) |
| **Drobo 5N2 / 5D3 / 5C / 8D / B810n / B810i** | Various (4–8 bays) | ext4 / NTFS / HFS+ | *All 8 ARM32 `runesa.vxe` `understandLayout()` tables decoded; live disk dumps welcome!* | `2/19`, `0/37`, `0/36`, `0/38`, `2/13..21`, `1/0..6` | ⬜ **Community disk dumps welcome** | [`devices/README.md`](../../devices/README.md) |

---

## 2. Drobo 5N Disk-Pack Configuration Matrix (`FW 4.2.1`, `DIS v19`)

| # | Drive Count | Cache SSD | Redundancy Mode | BeyondRAID Zone Types | Degraded Recovery Tested | Status |
|---:|---|---|---|---|---|---|
| **1** | 3 × 500 GB HDDs | 250 GB mSATA (`LD #3`, clean shutdown) | Single Disk Redundancy (SDR) | `Mirrored`, `HStripe3` | Drop LD #0, LD #1, LD #2 individually | ✅ **PASS** — Known-truth `27/27` files (`1.25 GiB`), 100% SHA-256 |
| **2** | 3 × 500 GB HDDs | *(3 HDDs dumped standalone)* | Single Disk Redundancy (SDR) | `Mirrored`, `HStripe3` (live pack growth `seq 152→274`, `zones 134→182`) | Drop LD #0, LD #1, LD #2 individually | ✅ **PASS** — Blind test `11/11` files (`2.63 GiB` `.mp4`/`.mp3`/`.png`), 100% SHA-256 vs. PC originals |
| **3** | 3 × 500 GB HDDs | *(3 HDDs dumped standalone after DDR relayout)* | **Dual Disk Redundancy (DDR)** | `Mirrored3` (`191/191` active zones, `ZIS seq=1025`) | Healthy + **DOUBLE-DISK FAILURE** (passing ONLY Disk 1, ONLY Disk 2, or ONLY Disk 3 alone!) | ✅ **PASS** — `38/38` files (`3.88 GiB`), 100% SHA-256 from every single surviving disk (`142–199 MiB/s`) |
| **4** | 1 × 500 GB HDD | 250 GB mSATA | Single-Bay Critical (`SelfMirrored`, 5N refuses ext4 format until 2nd bay added) | `SelfMirrored` (`129/129` active zones, `ZIS seq=145`, GPT written, Part 0 unformatted) | Pack UUID `d7b29a528dc4f124` auto-separated via `scan` | ✅ **PASS (Metadata & GPT)** — Verified `SelfMirrored` (`RedundancyType=1`) live! |
| **5** | 2 × 500 GB HDDs | *(2 HDDs dumped standalone)* | Single Disk Redundancy (SDR) | `Mirrored` (`134/134` active zones, `ZIS seq=150`, Pack UUID `1d822109ddf4476a`) | Healthy + **1-DISK FAILURE** (passing ONLY Disk 1 or ONLY Disk 2 alone!) | ✅ **PASS** — `38/38` files (`3.88 GiB`), 100% SHA-256 on healthy & both single-disk survivors (`179–262 MiB/s`) |
| **6a** | 4 × 500 GB HDDs | *(4 HDDs dumped standalone; cache `LD #0`, HDDs `LD #1..4`)* | **Single Disk Redundancy (SDR)** | `MStripe4` (`128` zones) + `HStripe4` (`7` zones), `ZIS seq=152`, Pack UUID `e137ea00a336821e` | Healthy + **1-DISK FAILURE** dropping every single disk (`LD #1`, `LD #2`, `LD #3`, `LD #4`)! | ✅ **PASS** — `38/38` files (`3.88 GiB`), 100% SHA-256 healthy & on all 4 single-disk drops (`130–318 MiB/s`)! |
| **6b** | 4 × 500 GB HDDs | *(4 HDDs dumped standalone; cache `LD #0`, HDDs `LD #1..4`)* | **Dual Disk Redundancy (DDR)** | `Mirrored3` (`128` zones) + `DRStripe4` (`10` zones: `2 data + P + RDP Q`), `ZIS seq=712`, Pack UUID `e137ea00a336821e` | Healthy + all 4 single-disk drops (`P` XOR) + **ALL 6 DOUBLE-DISK FAILURES** (only 2 surviving disks at a time!) | ✅ **PASS** — `38/38` files (`3.88 GiB`), 100% SHA-256 across all **11/11** runs (`119–340 MiB/s`, `0` warnings)! |
| **7a** | 5 × 500 GB HDDs (full 5N bays!) | *(5 HDDs dumped standalone; cache `LD #0`, HDDs `LD #1..5`)* | **Dual Disk Redundancy (DDR)** | `Mirrored3` (`128` zones) + `DRStripe5` (`12` zones: `3 data + P + RDP Q`, `12 KiB` blocks, leading zero-pad col 0), `ZIS seq=756` | Healthy + all 5 single-disk drops (`P` XOR) + **ALL 10 DOUBLE-DISK FAILURES** (only 3 surviving disks at a time!) | ✅ **PASS** — `38/38` files (`3.88 GiB`), 100% SHA-256 across all **16/16** runs (`45–328 MiB/s`, `0` warnings)! |
| **7b** | 5 × 500 GB HDDs (full 5N bays!) | *(5 HDDs dumped standalone; cache `LD #0`, HDDs `LD #1..5`)* | **Single Disk Redundancy (SDR)** *(mixed-zone pack after disabling DDR)* | `HStripe5` (`11` zones: `4 data + P`, `16 KiB`) + `DRStripe5` (`5`) + `MStripe4` (`1`) + `Mirrored3` (`127`), `ZIS seq=793` | Healthy + **all 5 single-disk drops** (`LD #1`–`#5` dropped individually!) | ✅ **PASS** — `38/38` files (`3.88 GiB`), 100% SHA-256 across all **6/6** runs (`89–202 MiB/s`, `0` warnings)! |
| **8a** | **Drobo 5D (`4.2.3`) — MIXED SIZES: `500 GB + 1 TB + 2 TB`** | *(None — 3 HDDs only)* | **Single Disk Redundancy (SDR)** (`0/34` DAS, `64 TiB` **NTFS** `16 KiB` clusters, `TI0Z-MA +8s`) | **`126 × Mirrored`** (`LD #[1, 2]` — 1 TB + 2 TB only!) + **`6 × HStripe3`** (`LD #[0, 1, 2]`), `ZIS seq=147`, Pack UUID `1d9fed1b4ae8e366` | Healthy + **all 3 single-disk drops** (`LD #0` 500 GB, `LD #1` 1 TB, `LD #2` 2 TB failed individually!) | ✅ **PASS** — **`38/38` files (`3.88 GiB`), 100% SHA-256 across ALL `4/4` runs (`69–289 MiB/s`, `0` errors)**! |
| **8b** | **Drobo 5D (`4.2.3`) — MIXED SIZES: `500 GB + 1 TB + 2 TB`** | *(None — 3 HDDs only, converted in-place to DDR)* | **Dual Disk Redundancy (DDR)** (`0/34` DAS, `64 TiB` **NTFS** `16 KiB` clusters, `TI0Z-MA +8s`) | **`135/135 × Mirrored3`** (`LD #[0, 1, 2]`), `ZIS seq=693`, Pack UUID `1d9fed1b4ae8e366` | Healthy + all 3 single-disk drops + **ALL 3 DOUBLE-DISK FAILURES** (ONLY `500 GB`, ONLY `1 TB`, or ONLY `2 TB` surviving!) | ✅ **PASS** — **`38/38` files (`3.88 GiB`), 100% SHA-256 across ALL `7/7` runs (`145–343 MiB/s`, `0` errors)**! |
| **8c** | **Drobo 5D (`4.2.3`) — MIXED SIZES: `500 GB + 500 GB + 1 TB + 2 TB`** | **`250 GB` mSATA (`LD #3`, `LBA 8` `DIS`, `pad=64`)** | **Dual Disk Redundancy (DDR)** (`0/34` DAS, `64 TiB` **NTFS** `16 KiB` clusters, `TI0Z-MA +8s`) | **`128 × Mirrored3` + `7 × DRStripe4`** (`2 data + P + RDP Q`, `16 KiB`, `LD #[0, 1, 2, 4]`), `ZIS seq=725`, Pack UUID `1d9fed1b4ae8e366` | Healthy (+ cache SSD) + all 4 single-disk drops + **ALL 6 DOUBLE-DISK FAILURES** (incl. dropping BOTH `1 TB + 2 TB`!) | ✅ **PASS** — **`38/38` files (`3.88 GiB`), 100% SHA-256 across ALL `11/11` runs (`123–257 MiB/s`, `0` warnings)**! |
| **8d** | **Drobo 5D (`4.2.3`) — FULL 5-BAY MIXED SIZES: `500 GB × 3 + 1 TB + 2 TB`** *(incl. 104,432-hr bad-sector HDD `LD #5` + Live Mid-Copy AC Power Cut!)* | **`250 GB` mSATA (`LD #3`, `LBA 8` `DIS`, `pad=64`)** | **Dual Disk Redundancy (DDR)** (`0/34` DAS, `64 TiB` **NTFS** + `TI0Z-MA +8s`, 90s 18650 battery flush!) | **`128 × Mirrored3` + `12 × DRStripe5`** (`3 data + P + RDP Q`, **`12 KiB`**, zero-pad col 0, `LD #[0,1,2,4,5]`), `ZIS seq=760` | Healthy (+ cache SSD) + all 5 single-disk drops + **ALL 10 DOUBLE-DISK FAILURES**! | ✅ **PASS** — **`38/38` `Recovery_Test` (`3.88 GiB`) 100% SHA-256 across ALL `16/16` runs (`79–335 MiB/s`, `0` warnings)** + `2/2` completed `Powercut_test` `.mp4`s (`1.55 GiB`) 100% intact! |
| **9** | 3–5 HDDs + Active Cache (No Battery) | 250 GB mSATA (true dirty / battery-removed power-cut) | SDR / DDR | `J1` (`0x4A315201`) journal replay + `BFC-rmrh` dirty cache overlay | Power-cut without battery | ⬜ Queued (Phase 2.5) |

---

## 3. Redundancy Layout Support Inside `beyondraid/recovery/`

| Redundancy Family | Enum Values | Normal Read | 1-Disk Missing Recovery | 2-Disk Missing Recovery | Verified On |
|---|---|---|---|---|---|
| `None` | `0` | ✅ Implemented | N/A | N/A | `runesa.vxe` |
| `SelfMirrored`, `Mirrored` | `1, 2` | ✅ Implemented | ✅ Mirror fallback | N/A | **Live 5N 1-HDD (`SelfMirrored`) & 2-HDD (`Mirrored`, 38/38 files)** + Unit Tests |
| `Mirrored3` | `12` | ✅ Implemented | ✅ Mirror fallback | ✅ 3-way mirror fallback | **Live 5N & 5D Mixed-Size DDR (38/38 files, 3.88 GiB)** + Unit Tests |
| `HStripe3/4/5/7/9` | `7..11` | ✅ Implemented | ✅ Horizontal XOR (`P`) | N/A | **Live 5N (`HStripe3`, `HStripe4`, & `HStripe5`, 38/38 files)** + `runesa.vxe` |
| `MStripe4/6/8/12` | `18..21` | ✅ Implemented | ✅ Mirror fallback (`slot+24`) | Per-pair only | **Live 5N 4-HDD (`128 × MStripe4` zones, 38/38 files)** + Unit Tests |
| `M3Stripe6/9/12` | `22..24` | ✅ Implemented | ✅ Mirror fallback | ✅ 3-way (`+24/+48`) | `runesa.vxe` |
| `DRStripe4/5/6/8/10` | `13..17` | ✅ Implemented | ✅ Horizontal XOR (`P`) | ✅ **RDP Diagonal `Q` solver** (`p=3,5,5,7,11`, leading zero-pad on `5`/`10`) | **Live 5N 4-HDD (`DRStripe4`, 6/6) & 5-HDD (`DRStripe5` `12 KiB`, 10/10) + Live 5D 4-HDD (`DRStripe4`, 6/6) & FULL 5-HDD (`DRStripe5` `12 KiB`, 10/10) Mixed-Size `NTFS`** + `runesa.vxe` + Unit Tests (`104` pairs) |
| `PQStripe4/5/6/8/10` | `25..29` | ✅ Implemented | ✅ Horizontal XOR (`P`) | ⏳ RS `Q` solver pending | `runesa.vxe` |
| `VStripe3/4/5/7` (legacy) | `3..6` | ⬜ Unsupported on 5N | — | — | Rejected by 5N `runesa.vxe` |

---

## 4. Filesystem Support

- **GPT + ext4 (Drobo 5N / 5N2 / FS / B800fs):** ✅ Built-in zero-dependency browser & streaming extractor (`ls`, `extract`, `hash`) — works natively on Windows, macOS, and Linux without FUSE or root.
- **GPT/MBR + NTFS (Drobo 5D / 5C / 5D3 / 8D / DroboPro / Gen3 / S):** ✅ Built-in zero-dependency read-only NTFS parser (`beyondraid/recovery/ntfs.py`) + automatic Zone 0 **`TI0Z-MA` (`AlignmentManager`)** LBA translation + 4K-aligned **`LBA 8` mSATA `DIS`** detection — **live-hardware verified across FULL 5/5 bays** on Drobo 5D `4.2.3` (`500 GB × 3 + 1 TB + 2 TB` + `250 GB` mSATA mixed-size `64 TiB` NTFS, `16 KiB` clusters, auto-skipping Windows MSR Part 0, `38/38` files `3.88 GiB` **100% SHA-256** across all **`38/38` runs**: SDR `4/4`, DDR `Mirrored3` `7/7`, DDR `DRStripe4` `11/11`, AND **full 5-bay DDR `DRStripe5` `12 KiB` `16/16`** + live 90s 18650 battery power-cut flush + bad-sector disk!).
- **HFS+ (`HFSX`) & exFAT (macOS & Cross-Platform Drobo DAS):** ✅ **Built-in zero-dependency read-only readers** ([`beyondraid/recovery/hfsplus.py`](../../beyondraid/recovery/hfsplus.py) with Catalog + Extents Overflow B-Trees & [`beyondraid/recovery/exfat.py`](../../beyondraid/recovery/exfat.py) with `NoFatChain` + FAT chains) wired into CLI, Desktop GUI, Windows `R:\` WebDAV virtual drive, and `drobo_5n_remote_mount.py` — plus Stage 4A **Read-Only NBD** (`/dev/nbd0`) for native OS mounting (including APFS)!
