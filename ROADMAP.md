# OpenDroboProject Roadmap

Single authoritative roadmap for **`Acbace25/OpenDroboProject`**, ordered by impact:
**Hardware-Free Data Recovery First → Multi-Config & Multi-Model Validation → Clean-Room Open BeyondRAID → Drobo 5N/5D/Pro Hardware, Custom OS & Open Dashboard.**

---

## Phase 1 — Repository Cleanup, Forensic Audit & Verified Docs ✅ COMPLETE

- [x] Audit all source material, historical notes, and live Drobo 5N disk dumps.
- [x] Quarantine early untested exploratory notes into local `archive/` (excluded from public Git).
- [x] Compile verified documentation and organize cleanly into device-independent (`beyondraid/`, `tools/`, `docs/`) vs. per-device/per-firmware (`devices/drobo-5n/`, `devices/drobo-5d/`, `devices/drobo-pro/`).

---

## Phase 2 — BeyondRAID Reverse Engineering & Drobo 5N Data Recovery (Active Focus → v0.1 Release)

### Step 2.1 — Firmware Unpacking & Symbol/Disassembly Tooling ✅ COMPLETE
- [x] Build stdlib-only `.tdf` (`TDIH`) unpacker & CRC verifier ([`tools/tdf_unpack.py`](tools/tdf_unpack.py)) — unpacked and verified **20/20 segments IEEE CRC-32 OK** across Drobo 5N firmwares `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, and `4.3.1` under `devices/drobo-5n/firmware/`.
- [x] Build ARM32 ELF symbol dumper ([`tools/dump_elf_symbols.py`](tools/dump_elf_symbols.py)) and annotated ARM32 disassembler ([`tools/disasm_arm32.py`](tools/disasm_arm32.py)) — exported all **10,573 symbols** from 5N `4.2.1` `runesa.vxe` (and `4.3.1`).

### Step 2.2 — On-Disk Format Reverse Engineering ✅ CORE COMPLETE
- [x] Fully proved & documented **LBA 0 `DIS v19`** (all 4 CRCs), **LBA 1152 & Mid-Disk Backup `RMMD`** (CRC + per-disk `padding_sectors` at `+0x78`), **3-way `ZoneManager` `ZoneTabl` (`ZIS` + 456 B `ZoneTableEntry[]`)**, **Zone 0 `InfoTabl` (`Z0IT`) & `CATLooku` (`CLT`)**, **7-byte `CATEntry`** (18-bit ZoneNum + 18-bit Cluster), and exact striping/parity formulas across all 30 `RedundancyType` enums.

### Step 2.3 — Open-Source Recovery CLI & Drobo 5N Validation Matrix ✅ COMPLETE (READY FOR `v0.1` RELEASE)
- [x] Built zero-dependency hardware-free read-only recovery CLI & library ([`beyondraid/recovery/`](beyondraid/recovery/)) with native cross-platform GPT + ext4 browser/extractor.
- [x] **Test 1 (Known-Truth 3 × 500 GB HDDs + 250 GB mSATA cache, SDR):** `27/27` files (`1.25 GiB`), **100% SHA-256 match** healthy + dropping LD #0, #1, #2 (`181–323 MiB/s`).
- [x] **Test 2 (Blind Media Dump `Dump extra`, 3 × 500 GB HDDs, SDR):** `11/11` unknown files (`2.63 GiB` `.mp4`/`.mp3`/`.png`), **100% SHA-256 match** against PC originals healthy + dropping LD #0, #1, #2 (`155–226 MiB/s`).
- [x] **Test 3 (3 × 500 GB HDDs, Dual Disk Redundancy — `Mirrored3`):** `191/191` active zones converted to `Mirrored3` (`ZIS seq=1025`); **38/38 files (`3.88 GiB`) 100% SHA-256 match** healthy AND under **double-disk failure** recovering from **ONLY Disk 1**, **ONLY Disk 2**, or **ONLY Disk 3** alone (`142–199 MiB/s`)!
- [x] **Test 4 (1-HDD `SelfMirrored` + 2-HDD `Mirrored` SDR, Mixed Mystery Dump):** Added `scan` subcommand & `Pack UUID` validation (`DIS+0x07C`); auto-separated 2-HDD `Mirrored` pack (`134/134` zones) from 1-HDD `SelfMirrored` disk (`129/129` zones); **38/38 files (`3.88 GiB`) 100% SHA-256 match** healthy + Disk 1 alone + Disk 2 alone (`179–262 MiB/s`).
- [x] **Test 5 (4 × 500 GB HDDs, Single Disk Redundancy — `MStripe4` + `HStripe4`):** `128 × MStripe4` (RAID-10) + `7 × HStripe4` (4-col XOR parity) (`LD #1..4`, `ZIS seq=152`); **38/38 files (`3.88 GiB`) 100% SHA-256 match** healthy AND dropping every single disk (`LD #1`, `#2`, `#3`, `#4`) at `130–318 MiB/s`!
- [x] **Test 6 (4 × 500 GB HDDs, Dual Disk Redundancy — `DRStripe4` + `Mirrored3`):** Disassembled `DataWindow::buildXOR2DWindows` (`0x0045AFAC`) and `ZoneManager::RecoverDRStripeBlockWithData` (`0x004F03B0`), implemented full generic **Row-Diagonal Parity (RDP) 2-disk `Q` solver** for all 5 widths (`DRStripe4/5/6/8/10`, incl. leading zero-padding on `DRStripe5`/`DRStripe10`), and verified **38/38 files (`3.88 GiB`) 100% SHA-256 match** across **all 11 configurations** (healthy, all 4 single-disk drops, and **all 6 double-disk failure pairs**) at `119–340 MiB/s` with `0` warnings!
- [x] **Test 7a (5 × 500 GB HDDs, Dual Disk Redundancy — `DRStripe5` `12 KiB` + `Mirrored3`):** Verified all 11 written `DRStripe5` zones (`bs=12,288`, `p=5`, leading zero-pad col `0`, `LD #1..5`, `ZIS seq=756`) pass `32/32` P+Q RDP checks, and **38/38 files (`3.88 GiB`) 100% SHA-256 match** across **all 16/16 configurations** (healthy, all 5 single-disk drops, and **all 10 double-disk failure pairs**) at `45–328 MiB/s` with `0` warnings!
- [x] **Test 7b (5 × 500 GB HDDs, Single Disk Redundancy — `HStripe5` + Mixed Zones):** Verified live mixed-zone pack (`11 × HStripe5` + `5 × DRStripe5` + `1 × MStripe4` + `127 × Mirrored3`, `LD #1..5`, `ZIS seq=793`), **38/38 files (`3.88 GiB`) 100% SHA-256 match** across **all 6/6 configurations** (healthy + dropping each of `LD #1..5`) at `89–202 MiB/s` with `0` warnings!
- [ ] **Unclean Shutdown Hardening (Phase 2.5):** Reverse-engineer `J1`/`J2` journal replay & dirty mSATA cache (`BFC-rmrh`) overlay.
- [x] **Milestone: Ready to Cut Initial `v0.1` GitHub Release (`Acbace25/OpenDroboProject`)** — full 1–5 bay Drobo 5N SDR & DDR recovery hardware-verified!

---

## Phase 3 — Expand Hardware-Free Recovery to Drobo 5D & DroboPro (Full Cross-Model Compatibility)

- [x] **Drobo 5D Firmware & Architecture Baseline (`devices/drobo-5d/`):** Archived & verified all 6 `.tdf` releases (`3.2.2`–`4.2.3` + 9 PDFs, `imageKey = 0x18812005` now proven across **17/17 Drobo models**!), extracted `4.2.3` unstripped `vxWorks` (`29,564` symbols) & ROMFS `runesa.vxe` (`10,611` symbols), decoded all 8 modern ARM32 `understandLayout()` whitelists, and documented the official migration charts & cross-chassis recovery paths ([`cross-chassis-and-migration.md`](docs/beyondraid/cross-chassis-and-migration.md)).
- [x] **Native Read-Only NTFS, `TI0Z-MA` Alignment & Desktop Recovery GUI:** Built & verified zero-dependency NTFS parser ([`beyondraid/recovery/ntfs.py`](beyondraid/recovery/ntfs.py)), Zone 0 `TI0Z-MA` (`AlignmentManager` v2) LBA shift engine, and cross-platform `tkinter` Desktop Recovery GUI (`python -m beyondraid.recovery gui`).
- [x] **Live Drobo 5D Mixed-Size (`500 GB + 1 TB + 2 TB`) NTFS Validation:** Verified **`38/38` files (`3.88 GiB`) 100% SHA-256 match** across **all `4/4` runs** (healthy + dropping `500 GB`, `1 TB`, and `2 TB` drives individually at `69–289 MiB/s`, `0` errors) on Drobo 5D `4.2.3` (`layout 0/34`, `64 TiB` NTFS, `126 × Mirrored` + `6 × HStripe3`).
- [ ] **Drobo 5D Hardware Teardown & HFS+/FUSE Helpers:** Capture high-res PCB photos (`devices/drobo-5d/photos/`), image internal eUSB DOM, and add read-only NBD/FUSE mounting & HFS+ helpers.
- [ ] **DroboPro (8-Bay — Owned):** Unpack `FW 1.2.3` (`MV78200` dual-OS, `imageKey = 0x18812005` verified), document `DIS`/region deltas, and verify 8-bay stripes (`HStripe7/9`, `DRStripe6/8`, `MStripe8`).
- [ ] **Universal Cross-Chassis Recovery Objective:** Support recovering **any** Drobo disk pack regardless of model silo — both **hardware-free** (via `beyondraid/recovery/` on cloned `.img` files or read-only raw devices) and via **any working 5-bay Drobo chassis** (Mainline Debian 13 on a spare 5N, `/bd0/FlashConfigData` `readonly 1`, or a Phase 5 read-only universal recovery `.tdf` on 5D!).

---

## Phase 4 — Clean-Room Open-Source BeyondRAID Engine (`beyondraid/engine/`)

- [ ] Design and prototype a modern, open-source heterogeneous zone-RAID storage engine inspired by BeyondRAID's strengths (mixed drive sizes, automatic dynamic single/dual redundancy, live expansion) while eliminating historical failure modes (copy-on-write versioned block maps instead of in-place maps, native `TRIM`/`DISCARD` instead of invasive `ClusterScavenger`, standard block checksums).

---

## Phase 5 — Drobo 5N/5D/Pro Custom Firmware, Mainline Linux & Open Dashboard

- [x] **Drobo 5N `.tdf` Pipeline, Signing & Lab-Mode Custom LED Show App ([`tools/tdf_pack.py`](tools/tdf_pack.py), [`tools/drobo5n-leds/`](tools/drobo5n-leds/README.md)):** Proved `flashCheckSignature` (`imageKey = 0x18812005`, zero RSA across **17/17 Drobo models**), verified byte-for-byte SHA-256 round-trip, traced `nasd` → `fwDUpgrade` → `/bd0`/`rfs0` end-to-end, built the dedicated `tools/drobo5n-leds/` light-show controller (default 6-act `apeshit` mode, 14 presets, live `--preview`, `i2c`/`esa`/`net` backends, and 8-byte `InLabMode` `.tdf` builder), and documented the built-in UDP `4999` stock SSH hook ([`devices/drobo-5n/custom-firmware-feasibility.md`](devices/drobo-5n/custom-firmware-feasibility.md)).
- [x] **Complete 17-Model Matrix, MSP430 Battery Death Root Cause, 52 DroboApps & Dashboard Protocol (`DDService 3.5.0`):** Disassembled MSP430F22xx `PMU_Full_v307a.txt` proving AC battery masking + zero-`SVSCTL` brownout flash corruption + constant-fan/blinking-rear-LED Failsafe lockup ([`pmu-battery-and-death-analysis.md`](devices/drobo-5n/pmu-battery-and-death-analysis.md)), mapped all 17 models + DroboShare `.tds` ([`all-models-hardware-matrix.md`](devices/all-models-hardware-matrix.md)), and decoded all 52 DroboApps, 104 `<CmdID>` values, 21 SCSI Mode Page `0x3A` subpages, and 29 `ESA_SYSOPID` ops ([`droboapps-and-dashboard-catalog.md`](docs/protocols/droboapps-and-dashboard-catalog.md)).
- [x] **Drobo 5N Front-Panel LEDs, I²C & PMU Hardware Reverse Engineering ("North Star"):** Decoded all 5 drive-bay LEDs (`TWSI1 0x20`, active-LOW), all 10 blue capacity-gauge LEDs (`TWSI0 0x21`, active-HIGH), 8 KiB 2-byte SEEPROM (`TWSI0 0x50`), Power/Activity LEDs (`GPIO 26/28/35`), Power Button (`GPIO 40`), mSATA Detect (`GPIO 56`), full MSP430 PMU UART2 variable map, and `S\n` hardware power-off ([`devices/drobo-5n/leds-and-i2c.md`](devices/drobo-5n/leds-and-i2c.md), [`devices/drobo-5n/pmu-msp430-protocol.md`](devices/drobo-5n/pmu-msp430-protocol.md), [`devices/drobo-5n/dom/README.md`](devices/drobo-5n/dom/README.md)).
- [ ] **Hardware Validation & Daemons on Mainline Debian 13:** Test LED controller, `GPIO 40` + `S\n` power-off hook, and `sata_mv` port 1 mSATA live on hardware (`devices/drobo-5n/custom-linux/`).
- [x] **Custom Hardened `.tdf` Build (Stock BeyondRAID + Root SSH + All 17 LEDs on Known-Good `4.2.1`):** Repacked `4.2.1` `rootfs.jffs2` (`LXFS`) + `runesa.vxe` (`RTPI`) + `vxWorks` (`VXI2`) with persistent Dropbear Admin SSH + `vxsh` + all 17 LEDs (live-hardware verified; pulled/bad `4.3.0` & `4.3.1` permanently blocked!).
- [x] **Open Drobo Dashboard (`dashboard/`):** Self-hosted 6-tab Web Control Center (Windows/macOS/Linux/LAN) + native Android Compose app with automatic Stock vs Custom firmware tier detection & strict feature gating.
