# Current & Upcoming Devices — Hardware Testing & Dump Verification Tracker

Living tracker for **`Acbace25/OpenDroboProject`** showing **every hardware device we own or target**, **every disk-pack dump we have captured**, **what each dump confirmed AND why it mattered**, and **what dumps, teardowns, and milestones are queued next**.

- **Active Forward Roadmap:** [`ROADMAP.md`](../ROADMAP.md) · **Completed Archive:** [`ROADMAP-COMPLETED.md`](../ROADMAP-COMPLETED.md)
- **Technical Compatibility Matrix:** [`docs/beyondraid/compatibility-matrix.md`](../docs/beyondraid/compatibility-matrix.md)

---

## High-Level Device Status Summary

| Device Model | Role / Interface | Firmware | Live Recovery Runs Verified | Hardware / Custom FW Status | Next Milestone |
|---|---|---|---|---|---|
| **[Drobo 5N](#1-drobo-5n-shockwave--5-bay-nas)** | 5-bay GbE NAS (`ext4`, layout `2/18`) | `4.2.1` | ✅ **53 runs** across **1–5 bays** (SDR & DDR, 1- & 2-disk failures) — **100% SHA-256** | ✅ DOM dumped, LEDs/PMU/I²C mapped, **Custom FW `v1`/`v2`/`v3 Hardened` + Immortal + SuperCompatible** ([`v3/`](drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) — **LIVE-PROVEN loading 5D pack to GREEN `2026-12-08`!**), **Dead `5N #1` revived**, **Immortal PMU `v123` `.tdf` LIVE-VERIFIED** ([`pmu/`](drobo-5n/pmu/README.md))! | Test `5N/5N2 ↔ 5D` swaps + 5N `LxImage` NTFS/FUSE research + teardown photos (`photos/`) |
| **[Drobo 5D](#2-drobo-5d-bumblebee--5-bay-das)** | 5-bay USB 3.0 / TB DAS (`NTFS`, layout `0/34`) | `4.2.3` | ✅ **40 runs** across **3–5 mixed-size bays + mSATA** (SDR, DDR `Mirrored3`, `DRStripe4`, **`DRStripe5` `12 KiB`**, battery flush, bad-sector disk **& battery-less dirty AC pull!**) — **100% SHA-256** | ✅ **Teardown + 34 photos + `982 MiB` DOM + Stage 4A `R:\` LIVE**, **Dead `5D #1` revived hands-free**, **Immortal PMU `v123` LIVE & AC-PULL PROVEN**, **[`stock/` Immortal + SuperCompatible BOOTED LIVE (`2026-12-08`)](drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)**; ⏸️ `v3` LED show paused | Live bench test `5N`/`5N2` drives in `5D`, then 5D `v3` PC-relative rewrite over UART0 |
| **[Drobo 5N2](drobo-5n2/README.md)** | 5-bay Dual-GbE NAS (`ext4`, layout `2/19`) | `4.2.2` | ⏳ **Queued** *(BOTH `5N2 #1` & `5N2 #2` freshly revived & Immortal-PMU protected!)* | ✅ **BOTH Dead `5N2 #1` (`DRA171802300677`) & `5N2 #2` (`DRA171402300425`) revived to Dashboard**, **Immortal PMU `v123` LIVE-VERIFIED**, **[`stock/` Immortal + SuperCompatible ready](drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)**! | Live bench test `5N ↔ 5N2` SuperCompatible + 5N2 BeyondRAID disk-pack validation |
| **[Drobo B800fs](#3-drobo-b800fs--profs-fugitoid--8-bay-nas-owned-queued-next)** | 8-bay 2×GbE NAS (`ext4`, layout Major `2`) | `2.1.8` | ⏳ **Queued** *(owned by Acbace25 — after 5N & 5D!)* | `TDIH` `imageKey = 0x18812005` verified (`MV78200` dual-OS `Fugitoid`) | Unpack `2.1.8` + live 6–8 bay stripe dumps (`HStripe7/9`, `DRStripe6/8`, `PQStripe`) + teardown & custom FW |
| **[DroboShare](droboshare/README.md)** | USB 2.0 → 1 GbE NAS Sled (`NTFS`/`HFS+`/`ext3`) | `1.1.2` | 🆕 **2 Units Acquired (£13!)** | Unsigned `DSIH` v1 `.tds` (`v1.0.1`–`v1.1.2`) unpacked — Marvell Orion `ARM926EJ-S`, `Linux 2.6.12.6`, Paragon `ufsd.ko`, `#dropbear` in `/etc/init.sh`! | Physical teardown, 3.3 V UART capture, `/dev/mtd*` flash backup & SSH `.tds`! |
| **[Other 14 Models](#4-community--upcoming-models-remaining-14-of-17)** | `5N2`, `5D3`, `5C`, `8D`, `B810n/i`, `Mini`, `FS`, `DroboPro`, `B800i`, `S`, `Gen2/3`, `B1200i` | Various | ⬜ **Community dumps welcome** | `17/17` `imageKey = 0x18812005` + `8/8` ARM32 `understandLayout()` decoded | Community metadata & disk-pack validation |

---

## 1. Drobo 5N ("Shockwave") — 5-Bay NAS

- **Hardware Owned:** Primary unit (`DRB134201A01182`, `FW 4.2.1-8.123.114095`), Marvell Armada XP `MV78460`, Dual-OS (VxWorks 6.8 + Linux 3.2.96), TI MSP430 PMU, removable Apacer eUSB DOM, underside mSATA cache slot.
- **Device Hub:** [`devices/drobo-5n/README.md`](drobo-5n/README.md)

### Completed Disk-Pack Dumps & Why Each One Mattered

| # | Dump Configuration | Zones / Structures Exercised | What It Confirmed (Result) | **Why We Ran This Test** |
|---:|---|---|---|---|
| **1** | **3 × 500 GB HDDs + 250 GB mSATA** (SDR, `ext4`) | `DIS v19`, `RMMD v8`, `ZoneTabl`, `Z0IT`, `CATLooku`, `Mirrored`, `HStripe3` | `27/27` files (`1.25 GiB`), **100% SHA-256** healthy + dropping each HDD (`4/4` runs, `181–323 MiB/s`) | Proved our clean-room core BeyondRAID metadata parser, 7-byte `CATEntry` lookup, horizontal XOR (`HStripe3`), and native `ext4` reader against known-truth files. |
| **2** | **3 × 500 GB HDDs — Blind Media Pack** (SDR, `ext4`) | Live pack growth (`ZIS seq 152→274`, `zones 134→182`), unknown `.mp4`/`.mp3`/`.png` files | `11/11` blind files (`2.63 GiB`), **100% SHA-256** healthy + every 1-disk drop (`4/4` runs, `155–226 MiB/s`) | Proved zero overfitting: recovered real unknown large binary media files across grown zones without seeing the originals first. |
| **3** | **3 × 500 GB HDDs — DDR Conversion** (DDR, `ext4`) | `191/191` active zones `Mirrored3` (`ZIS seq=1025`) | `38/38` files (`3.88 GiB`), **100% SHA-256** healthy + **ONLY 1 surviving disk** (`4/4` runs, `142–199 MiB/s`) | Proved 3-way mirroring (`Mirrored3`) survives simultaneous 2-disk failure on a 3-bay DDR pack. |
| **4** | **1-HDD + 2-HDD Unlabeled Mystery Pack** (SDR, `ext4`) | `129 × SelfMirrored` (1-bay critical) + `134 × Mirrored` (2-bay), mixed in one folder | Auto-separated via `Pack UUID`; `38/38` files **100% SHA-256** healthy + either single survivor (`3/3` runs, `179–262 MiB/s`) | Proved `scan` safely separates packs even from the same Drobo unit after a reset (`Pack UUID` vs `Unit ID`), and proved live `SelfMirrored` (`RedundancyType=1`) & `Mirrored` (`2`). |
| **5** | **4 × 500 GB HDDs** (SDR, `ext4`) | `128 × MStripe4` (RAID-10) + `7 × HStripe4` (`3 data + P`), `ZIS seq=152` | `38/38` files (`3.88 GiB`), **100% SHA-256** across all `5/5` runs (`130–318 MiB/s`) | Proved BeyondRAID switches Zone 0/CAT metadata to 4-drive `MStripe4` (slot `+24` mirror stride) and user data to 4-column `HStripe4` XOR parity. |
| **6** | **4 × 500 GB HDDs — DDR** (DDR, `ext4`) | `128 × Mirrored3` + `10 × DRStripe4` (`2 data + P + RDP Q`, `p=3`, `16 KiB`), `ZIS seq=712` | `38/38` files (`3.88 GiB`), **100% SHA-256** across **ALL `11/11` runs** (incl. all 6 double-disk drops, `119–340 MiB/s`) | Proved our disassembled Row-Diagonal Parity (`Q`) peeling solver works mathematically and bit-for-bit on real 4-drive double-disk failures. |
| **7a** | **5 × 500 GB HDDs — Full 5-Bay DDR** (DDR, `ext4`) | `128 × Mirrored3` + `12 × DRStripe5` (`3 data + P + RDP Q`, `p=5`, **`12 KiB`**, leading zero-pad col 0), `ZIS seq=756` | `38/38` files (`3.88 GiB`), **100% SHA-256** across **ALL `16/16` runs** (incl. all 10 double-disk drops, `45–328 MiB/s`) | Critical test! Proved `DRStripe5`'s non-obvious **`12 KiB` stripe block size** and **leading zero-padded virtual column 0** (`pad=1`, `p=5`) under all 10 double-disk failure pairs! |
| **7b** | **5 × 500 GB HDDs — DDR → SDR Downgrade** (`ext4`) | Mixed-zone pack: `11 × HStripe5` + `5 × DRStripe5` + `1 × MStripe4` + `127 × Mirrored3`, `ZIS seq=793` | `38/38` files (`3.88 GiB`), **100% SHA-256** across all `6/6` runs (`89–202 MiB/s`) | Proved BeyondRAID performs **lazy relayouts** (leaving old `DRStripe5`/`Mirrored3` zones mixed with new `HStripe5` zones) and our engine handles heterogeneous zones in one pack seamlessly! |

### Completed Hardware & Custom Firmware Milestones (Drobo 5N)
- ✅ **Internal eUSB DOM Dumped & Reverse-Engineered** (`bootCount`, `hibHdr`, `amitLog`, `eventLog`, A/B OS headers).
- ✅ **All 17 LEDs, I²C Expanders, GPIOs & TI MSP430 PMU Fully Mapped** + Dead-Battery `Failsafe_v3` Brick Proof.
- ✅ **Custom Firmware `v1`, `v2`, and `v3 Hardened` Confirmed Working on Our Physical Drobo 5N (`4.2.1`):**
  - `v1` (1-byte `CmdID 51` LAN console unlock), `v2` (all 17 LEDs + Dropbear Admin SSH + `vxsh`), and **`v3 Hardened`** (60s standalone boot Speed-5 Cylon @ full brightness, zero phone-home hardening, UDP `4999` removal, built-in UPS shutdown, `[v3]` LAN tag) have all been **flashed via standard Drobo Dashboard and confirmed working live on our physical Drobo 5N unit** *(individual units/configurations may differ — always back up your DOM and data first; provided AS-IS)*.
- ✅ **OpenDrobo Web Dashboard & Native Android App** verified live against Stock, `v1`, `v2`, and `v3` firmware!

### Still Planned for Drobo 5N
- [ ] **Teardown Guide & High-Resolution PCB Photography (`devices/drobo-5n/photos/`):** Step-by-step disassembly, internal battery replacement, eUSB DOM removal, `JP3`/`J3` UART header, and MSP430 Spy-Bi-Wire pad close-ups (matching the planned Drobo 5D teardown standard).
- [ ] **Mainline Debian 13 Live Hardware Daemons:** Live validation of userspace LED daemon, `GPIO 40` power button → MSP430 `S\n` power-off hook, and `sata_mv` Port 1 mSATA SSD.

---

## 2. Drobo 5D ("Bumblebee") — 5-Bay DAS

- **Hardware Owned:** Physical unit (`FW 4.2.3`), USB 3.0 (`PLX USB3380`) + dual Thunderbolt + underside mSATA cache slot, monolithic VxWorks 6.8 + ROMFS `runesa.vxe`, layout `0/34` (DAS).
- **Device Hub:** [`devices/drobo-5d/README.md`](drobo-5d/README.md)

### Completed Disk-Pack Dumps & Why Each One Mattered

| # | Dump Configuration | Zones / Structures Exercised | What It Confirmed (Result) | **Why We Ran This Test** |
|---:|---|---|---|---|
| **1** | **3 Mixed-Size HDDs (`500 GB + 1 TB + 2 TB`)** (SDR, `NTFS`, no cache) | Layout `0/34` DAS, `64 TiB` `NTFS` (`16 KiB` clusters), **`TI0Z-MA` (`AM-ODS` v2 `+6s`/`+8s`)**, `126 × Mirrored` (`1 TB + 2 TB` only!) + `6 × HStripe3` (`ZIS seq=147`) | `38/38` files (`3.88 GiB`), **100% SHA-256** across all `4/4` runs (`69–289 MiB/s`, `0` errors) | **Huge milestone!** Uncovered Drobo's undocumented **`TI0Z-MA` (+8-sector / `4 KiB`) LBA shift** on DAS volumes, proved our brand-new zero-dependency `NTFS` reader (`64 TiB` thin LUN + Windows MSR auto-skip), and proved mixed-drive-size tier placement live! |
| **2** | **3 Mixed-Size HDDs (`500 GB + 1 TB + 2 TB`) — In-Place DDR** (`NTFS`, no cache) | `135/135` active zones converted to **`Mirrored3`** (`ZIS seq=693`) across all 3 unequal drives | `38/38` files (`3.88 GiB`), **100% SHA-256** across **ALL `7/7` runs** — healthy + 3 single drops + **all 3 double-disk failures (ONLY 1 surviving drive!)** (`145–343 MiB/s`) | Proved in-place SDR → DDR conversion on a mixed-size DAS `NTFS` array converts every metadata & data zone to `Mirrored3` so even the lone `500 GB` drive alone recovers 100% of data! |
| **3** | **4 Mixed-Size HDDs (`500 GB + 500 GB + 1 TB + 2 TB`) + `250 GB` mSATA Cache SSD** (DDR, `NTFS`) | `128 × Mirrored3` + **`7 × DRStripe4`** (`2 data + P + RDP Q`, `16 KiB` across `LD #[0,1,2,4]`), `ZIS seq=725`, **`LD #3` mSATA Cache SSD (`DIS` at 4K-aligned `LBA 8` / `0x1000`, `pad=64`)** | `38/38` files (`3.88 GiB`), **100% SHA-256** across **ALL `11/11` runs** — healthy + 4 single drops + **all 6 double-disk failures** (incl. dropping BOTH `1 TB + 2 TB`, leaving only the two `500 GB` drives!) at `123–257 MiB/s`, `0` warnings! | **Two major proofs in one dump:** (1) Proved mixed-size Tier-1 **`DRStripe4` (`P+Q` RDP)** + `TI0Z-MA` + `NTFS` survives every possible 2-drive failure! (2) **Discovered a real live quirk:** Drobo 5D writes its mSATA cache SSD `DIS` at **4K-aligned `LBA 8`** (leaving prior MBR/GPT at LBAs `0..2` untouched!), which let us immediately fix `pack.py`, `cli.py`, `gui.py`, and `dump_drobo_disks.py` so whole-folder recovery handles 5D mSATA SSDs seamlessly! |
| **4** | **5 Mixed-Size HDDs (`500 GB × 3 + 1 TB + 2 TB`, incl. 104,432-hr bad-sector disk `LD #5`) + `250 GB` mSATA — Live Mid-Copy AC Power Cut!** (DDR, `NTFS`) | `128 × Mirrored3` + **`12 × DRStripe5`** (`3 data + P + RDP Q`, **`12 KiB`**, zero-pad col 0, `LD #[0,1,2,4,5]`), `ZIS seq=760`, `J1R` magic `0x4A315201` observed in Zone 0 `EventLog`, `LD #5` bad sector (`RN 2469`, unallocated) | **`Recovery_Test`: `38/38` files (`3.88 GiB`), 100% SHA-256 across ALL `16/16` runs** (healthy + 5 single drops + **ALL 10 double-disk failures**, `79–335 MiB/s`, `0` warnings)! **`Powercut_test`: `2/2` completed `.mp4`s (`1.55 GiB`) 100% SHA-256 INTACT**; 3rd mid-copy `.mp4` truncated at exact AC-cut point! | **Three huge real-world proofs:** (1) Proved full **5-bay mixed-size `DRStripe5` (`12 KiB`) on Drobo 5D `NTFS` + `TI0Z-MA`** across all 16/16 runs! (2) **Proved live 14-year-old 18650 battery flush:** when AC was pulled mid-copy, the 5D lit all 10 blue LEDs + 5 red bays and stayed up ~90s on battery to flush DRAM/cache cleanly with ZERO BeyondRAID corruption! (3) Proved real bad-sector disk resilience (`104,432` power-on hours, `1` pending/uncorrectable sector)! |
| **5** | **3 × 500 GB HDDs + `250 GB` Samsung 860 EVO mSATA — Battery-Less Dirty Mid-Copy AC Power Cut (`App_Immortal_v123`, `2026-12-08`)!** (SDR, `NTFS`, + full `982 MiB` eUSB DOM!) | `HSTRIPE3` (`ZIS seq=152`), live `/bd0/hibHdr` (`flags=0`, `4` regions), **4/4 `J2IdentBlock` (`B10C` @ LBA `512`)**, `BFC-Z0IT` (`2,130/2,790` cache regions), **live torn `HSTRIPE3` XOR parity (`20/24` in active `Zone 137`)** | **`Recovery_Test`: `38/38` files (`3.88 GiB`), 100% SHA-256** healthy + Disk-2 dropped (`2/2` runs)! **`Space Engineers ...mp4` (`1,354.8 MiB`)** flushed intact! **ZERO PMU corruption!** | **Four huge proofs ([`features-and-quirks.md §6`](../docs/beyondraid/features-and-quirks.md#6-live-bench-proof--battery-less-dirty-power-cut-capture-drobo-5d-423--app_immortal_v123-2026-12-08)):** (1) First live battery-less mid-write AC pull proving `App_Immortal_v123` prevents PMU bricking! (2) **Live physical hardware proof of Rico Trevisan (`@ricotrevisan`)'s PR #2 & PR #3** (`HibHdr.parse()`, `discover_hib_dir()` fail-closed guard, & **4/4 `J2IdentBlock` `B10C` CRCs** across HDDs + mSATA)! (3) Caught live torn `HSTRIPE3` XOR parity (`Zone 137`)! (4) Proved Hitachi `HDP725050GLA360` `C5`/`C6` bad sector self-healed back to `0`! |

### Drobo 5D Teardown, DOM Backup & Active `TI MSP-FET430UIF` PMU Rescue Bench

> [!CAUTION]
> **CRITICAL SAFETY DISCOVERY (2026-12-04) — DO NOT Power-Cut a Battery-Removed Drobo!**
> Previously we considered testing a battery-removed power cut to capture a dirty `BFC-rmrh` cache. **We have since proven live on hardware that removing the 18650 battery does NOT protect against MSP430 PMU Failsafe death** (`0 V < 3.20 V` causes `App_v122` to fire `batteryPanicShutdown` → unguarded `writeInfoC` flash erase on dying bulk caps with `SVSCTL = 0x0000`!). During our 5D `v3` crash-reboot test with the 18650 unplugged, this exact sequence locked our 5D's `MSP430F2252` into permanent **`Failsafe_v3`** (identical to Acbace25's other 3 dead Drobo boards!). **Do NOT test unclean power-cuts without an 18650 until we finish our brownout-proof "Immortal PMU" patch!**

| Status | Hardware / Rescue Task | Verified Findings / Active Plan |
|---|---|---|
| ✅ **DONE** | **Live `4.2.3` Event Log + OpenDrobo Web Dashboard JSON Bundle** | Captured live on `4.2.3` (4 HDDs + mSATA) — confirmed live Mode Page `0x3A` fields, caught & fixed live `ddr_enabled` flag detection in `drobo_das.py`! |
| ✅ **DONE** | **5-Bay Mixed-Size (`500×3 + 1T + 2T` + mSATA) + 18650 Battery Flush Dump** | **Completed & Verified (`16/16` 100% SHA-256)!** Proved 5-bay `DRStripe5` (`12 KiB`) on `NTFS` + live 90-second battery flush + real bad-sector HDD! |
| ✅ **DONE** | **Imaged the Internal Apacer eUSB Flash DOM (`1005:b155`)** | Backed up `982 MiB` unencrypted FAT16 DOM (`AP-UM001GR31CG-2MSNRT`) — `vxWorks` byte-matches `4.2.3`, captured live 46s `tHibernate` 18650 battery log ([`dom/README.md`](drobo-5d/dom/README.md)), plus post-incident crashlog `crashlog-20460805-0315`! |
| ✅ **DONE** | **High-Resolution Teardown & Silicon Photos (`34` photos)** | Published full 28-step walkthrough + 6 macro close-ups ([`teardown-guide.md`](drobo-5d/teardown-guide.md)) — physically verified **`U30` TI `MSP430F2252` PMU** + **1×4 `SBW` header & Blue Isolation Jumper** (`J18` proved Armada XP JTAG!), `200-00038-005` mainboard, `1 GB` SK Hynix DDR3, `PLX USB3380`, `Intel DSL3510L` Thunderbolt card, and shared `Bumblebee & Shockwave BP V4.0` backplane! |
| ✅ **DONE** | **`100.000%` Byte-Identical 5D vs. 5N vs. 5N2 PMU Firmware Proof** | Extracted all `636` S-Records from 5D `4.2.3` `vxWorks` (`0/10,304` diffs) AND 5N2 `vxWorks` (`0/10,144` diffs) vs. 5N `PMU_Full_v307a.txt` — **`100.000%` identical across all 3 models!** |
| ✅ **4-FOR-4 CLEAN SWEEP (`4/4` REVIVED + ALL IMMORTAL PMU LIVE!)** | **4-Board Dead-Motherboard `TI MSP-FET430UIF` PMU Rescue (`1× 5D + 1× 5N + 2× 5N2`) & No-Solder Immortal PMU `.tdf`s** | **4-FOR-4 `0xF32C = 00 00` PROOF, 4-FOR-4 REVIVALS & 4-FOR-4 LIVE IMMORTAL PMU VERIFICATION (`2026-12-06`–`2026-12-08`):** ALL FOUR dead boards (**`5N #1`**, **`5N2 #1`**, **`5D #1`**, and **`5N2 #2`** `DRA171402300425`) are back in official Drobo Dashboard AND running **`App_Immortal_v123`**! Also cataloged OEM internal batteries ([`oem-batteries.md`](pmu/oem-batteries.md)) and proved pre-patched DOM auto-updating on `5N2 #2`. Next: safe battery-less dirty power-cut capture on `5D #1`! |
| ⏸️ **PAUSED** | **Drobo 5D (`4.2.3`) Custom `.tdf` Firmware (`v3` PC-Relative Rewrite) + UART0** | Safely paused ([post-mortem](drobo-5d/custom-firmware/5D-ODP-CF-LED_SHOW_PAUSED/README.md)) after the VxWorks RTP `0xCF101000` relocation crash. Resumes over live UART0 once the 5D board is revived via `MSP-FET430UIF`! |

---

## 3. Drobo B800fs / ProFS ("Fugitoid") — 8-Bay NAS (Owned, Queued Next)

- **Hardware Owned:** Owned by **Acbace25** (`FW 2.1.8` `Fugitoid`, Marvell `MV78200` dual-OS `Linux 2.6.22.18` + VxWorks, `imageKey = 0x18812005` already verified!).
- **Device Hub:** [`devices/drobo-b800fs/README.md`](drobo-b800fs/README.md)
- **Planned Work & Dumps Needed (Right After Finishing 5N & 5D Teardowns & Custom FW):**
  1. **Unpack `FW 2.1.8` (`LXKI` + `LXFS` + `VXIM`)** — compare `DIS` / 8-bay NAS layout & `ZoneTableEntry` structures against modern Armada XP (`5N`/`5D`).
  2. **6- to 8-Bay SDR & DDR Disk Dumps (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`, and/or `PQStripe*`)** — proves our recovery engine & Stage 4A plug-and-play caddy mount across **6–8 drive bays** (currently unit-tested on `DRStripe6/8/10`) and checks for live **`PQStripe` Reed-Solomon `Q`** zones!
  3. **Full Teardown, Flash Backup, UART Photos & Custom Hardened `.tdf` Firmware** — preserve PCB/UART/flash documentation for 8-bay NAS units before aging hardware fails.

---

## 4. Community & Upcoming Models (Remaining 14 of 17)

We have already verified **`imageKey = 0x18812005` across all 17/17 Drobo models** ([`devices/all-models-hardware-matrix.md`](all-models-hardware-matrix.md)) and decoded all **8 modern ARM32 `understandLayout()` whitelists** ([`cross-chassis-and-migration.md`](../docs/beyondraid/cross-chassis-and-migration.md)). Community contributions of **small sanitized metadata dumps** (or test-pack `.img` runs) are especially welcome for:

| Model Family | Target Models | What Community Dumps / Reports Help Prove |
|---|---|---|
| **Modern ARM32 NAS** | `5N2`, `B810n` | Confirm `2/19` & `2/13..21` layouts, `60 MiB` JFFS2 (`5N2`), and safe porting of OpenDrobo Custom Firmware `v3` (`4.2.x` base ONLY — never `4.3.0`/`4.3.1`!). |
| **Modern ARM32 DAS** | `5D3`, `5C`, `Gen3`, `8D`, `Mini` | Confirm `0/36`–`0/38` layouts, `TI0Z-MA` offsets, `8D` 8-bay stripes, and `Mini` 2.5" + mSATA cache `LBA 8` `DIS` behavior. |
| **iSCSI / SAN** | `DroboPro`, `B800i`, `B810i`, `B1200i` | Confirm `0/24` & `1/0..6` iSCSI multi-LUN layouts, `B1200i` MIPS64 Big-Endian `DIS`/`RMMD` endianness, and 12-bay stripes (`DRStripe10`, `M3Stripe12`). |
| **Legacy NAS & DAS** | `Drobo FS`, `Drobo S`, `Gen2` | Confirm legacy `DIS` versions (`< v19`) and legacy `VStripe3/4/5/7` layouts for older dead chassis recovery! |
