# Changelog

All notable releases of **OpenDroboProject (`Acbace25/OpenDroboProject`)** are documented here.

---

## `Unreleased` — 4-for-4 Dead-Board Clean Sweep (`5N2 #2`), Pre-Patched DOM Auto-Patch Discovery & OEM Battery Catalog

- **4-for-4 Clean Sweep — Second Dead Drobo 5N2 (`#2`, `DRA171402300425`, PCB `200-00067-001`, `2026-12-08`):**
  - Dumped strictly read-only (`5N2_dead_2verify`), proving **4-for-4 (`100%`) identical `0xF32C = 0x0000` (`validateAppCRC`) + aborted `Info C` (`2/64` B `00 40`)** and **`0 / 6,110` Failsafe byte differences** vs. dead `5N #1` and `5N2 #1`!
  - Revived hands-free on Attempt 1 via `msp430_sbw_flash.py --delay 5` (`16,512/16,512` B verified, `Info A` preserved), **discovered that booting a freshly revived board with a pre-patched 5N2 Immortal PMU DOM automatically upgrades its MSP430 PMU (`v122 → v123`) within ~10 seconds**, and confirmed manual `.tdf` updating + Dashboard boot (5 EXIF-stripped photos added to [`devices/drobo-5n2/hardware-recovery/`](devices/drobo-5n2/hardware-recovery/README.md)).
- **OEM Internal Battery Pack Reference Catalog ([`devices/pmu/oem-batteries.md`](devices/pmu/oem-batteries.md)):**
  - Added 4 EXIF-stripped macro photos & full label specs for genuine Drobo OEM packs pulled from real units: **5N/5D `668-00008-001`** (`Panasonic CGR18650 CH`, `2150 mAh`, `2013` & `2016`), **5N2 / late 5-bay `668-00008-001 / 668-00009-001`** (`Samsung SDI INR18650-20Q`, `2000 mAh`, `2017`), and **DroboPro / 8-bay `55-002011-01 Rev. 01`** (`3.7 V 7500 mAh 27.75 Wh`, `2013`).

---

## `v1.54` — World-First Live-Verified No-Solder "Immortal PMU" (`5N`/`5N2`/`5D`), 3-for-3 Dead-Board Resurrections, `OpenBeyondRAID v1` Prototype & Emulation Study

Everything added since **`v1.53`** (`fd4fd4c`):

### 1. WORLD FIRST — Live-Verified No-Solder "Immortal PMU" (`App_Immortal_v123`) `.tdf` Software Updates Across ALL 3 Models (`5N`, `5N2`, `5D`)!
- **3-for-3 Live Physical Hardware Verification (`2026-12-07`):** Installed our stock-patched **OpenDrobo Immortal PMU (`v123`, Layer 1 `writeInfoC` → `RET 0`, `stay-off`)** `.tdf` updates via standard **official Drobo Dashboard** onto all three Armada XP models — **Drobo 5N (`4.2.1`, `DRA165101A00178`)**, **Drobo 5N2 (`4.2.2`, `DRA171802300677`)**, and **Drobo 5D (`4.2.3`, `DRB163401701003`)**. Every unit silently upgraded its `TI MSP430F2252` PMU in-band over UART2 (`v120`/`v122` → `v123`) and booted cleanly back into official Drobo Dashboard (~5 minutes from update reboot to healthy ready state) — eliminating `100%` of runtime PMU flash writes so a dead or removed 18650 battery can **never again** trigger `writeInfoC` brownout flash corruption!
- **Critical Live-Caught Fix (`0xC7C2` UART `'V'` Version Immediate):** Disassembled `App_v122`'s UART `'V'` handler during live 5D testing and discovered `0xC7C0: BIS #0x007A, R13` hardcoded `122` instead of reading `0x1000`. Patching `0xC7C2` (`0x7A → 0x7B`) fixed the version-mismatch reboot loop on the very first try across 5D, 5N2, and 5N (now enforced permanently by unit tests!).
- **Dedicated Cross-Model PMU Family Hub & Per-Device `.tdf` Guides:**
  - Created family-scoped PMU hub [**`devices/pmu/armada-xp-msp430f2252/`**](devices/pmu/armada-xp-msp430f2252/README.md) ([`immortal-pmu.md`](devices/pmu/armada-xp-msp430f2252/immortal-pmu.md), [`tdf-software-updater.md`](devices/pmu/armada-xp-msp430f2252/tdf-software-updater.md)) covering **Drobo 5N, Drobo 5N2, Drobo 5D, and Drobo 5D3**.
  - Added ready-to-flash stock-base Immortal PMU `.tdf` packages, plain-English install guides, trade-off explanations, direct-to-DOM `tdf_unpack.py` tips, and EXIF-stripped live Dashboard verification screenshots inside:
    - [`devices/drobo-5n/pmu/`](devices/drobo-5n/pmu/README.md) (`stock_5N_421_immortal_pmu_v123.tdf`, `4.2.1`)
    - [`devices/drobo-5n2/pmu/`](devices/drobo-5n2/pmu/README.md) (`stock_5N2_422_immortal_pmu_v123.tdf`, `4.2.2`)
    - [`devices/drobo-5d/pmu/`](devices/drobo-5d/pmu/README.md) (`stock_5D_423_immortal_pmu_v123.tdf`, `4.2.3`)
- **Customizable 4-Layer Builder & `.tdf` Patcher Tooling (`tools/msp430-pmu/`):**
  - Built [**`build_immortal_pmu.py`**](tools/msp430-pmu/build_immortal_pmu.py) (`--layer app-only|full-lockdown`, `--power-on stay-off|auto`, `--version 122|123`) and [**`patch_tdf_immortal_pmu.py`**](tools/msp430-pmu/patch_tdf_immortal_pmu.py) (verified end-to-end across `5N 4.2.1` `0x78→0x7B`, `5N2 4.2.2` `0x78→0x7B`, and `5D 4.2.3` `0x7A→0x7B`, permanently blocking pulled/bad `4.3.0`/`4.3.1`), backed by **`5/5` offline unit tests** in [**`tools/test_immortal_pmu.py`**](tools/test_immortal_pmu.py).

### 2. 3-for-3 Dead Motherboard Resurrections (`5N`, `5N2`, `5D`), 3-for-3 `0xF32C = 0x0000` Forensic Proof & Hands-Free SBW Flasher
- **Dead Drobo 5N #1 (`DRA165101A00178`, `FW 4.2.1`):** Dumped strictly read-only via `MSP-FET430UIF` ([`devices/drobo-5n/hardware-recovery/`](devices/drobo-5n/hardware-recovery/README.md)) — proving **identical `0xF32C = 0x0000` corruption** (restoring ONLY those 2 bytes changes Failsafe CRC-16 from `0x6C37` to exact factory `0xEB52`, 1-in-65,536 proof!) + `Info C` aborted at `14/64` bytes. Reflashed `PMU_Full_v307a.txt` via TI UniFlash `9.7.2` (protecting Info A) → **booted cleanly on the very first try into official Drobo Dashboard over Ethernet** (3 EXIF-stripped victory photos added).
- **Dead Drobo 5N2 #1 (`DRA171802300677`):** Caught stock `App_v122` **re-corrupting its own flash live** (`Info C` aborted at `52/64` bytes + `7` fresh `1→0` bit flips at `0xF12C` DCO init, `0xF58A`, `0xF788` Flash Erase, and `0xFB02` CRC-16 lookup table) after power-cycling without a charged 18650 battery! Verified clean reflash (`5N2_verify`: `App CRC 0x76E9 OK`, `Failsafe CRC 0xD5CB OK`) → **booted cleanly into official Drobo Dashboard over Ethernet** (2 EXIF-stripped victory photos added to [`devices/drobo-5n2/hardware-recovery/`](devices/drobo-5n2/hardware-recovery/README.md)).
- **Dead Drobo 5D #1 (`DRB163401701003`, `FW 4.2.3`) & Hands-Free Countdown Flasher ([`msp430_sbw_flash.py`](tools/msp430-pmu/msp430_sbw_flash.py)):** Dumped strictly read-only directly off `U30` pins ([`devices/drobo-5d/hardware-recovery/`](devices/drobo-5d/hardware-recovery/README.md)) — completing **3-for-3 cross-model forensic proof** (`Info C` aborted at `4/64` B, intact `App_v122` `0/10,240` diffs, intact `Info A`, and the **EXACT SAME `0xF32C = 0x0000`** + `0xF39E`/`0xED10` restoring exact `0xEB52`!). Built hands-free countdown flasher **`msp430_sbw_flash.py`** (`--delay 10`, audible beeps, `AUTOMATIC_IF`/`SPYBIWIRE_IF` speed cycling, triple Info A protection, 100% read-back verify) and revived `5D #1` on the very first run!

### 3. Phase 4 Stage 4B/4C Kickoff — Clean-Room `OpenBeyondRAID v1` (`OBR1`) Spec, Prototype & Unit Tests
- **Clean-Room Open Storage Spec ([`docs/beyondraid/open-beyondraid-v1-spec.md`](docs/beyondraid/open-beyondraid-v1-spec.md)):** Designed `OBR1`, a patent-clean open storage architecture preserving BeyondRAID's best ideas (mixed-size tiered pools, dynamic `Mirror2`/`Mirror3`/`XOR`/`RS_PQ`, bay-order independence, online expansion) while fixing legacy flaws via **A/B Copy-on-Write superblocks**, **per-block `CRC32C` Castagnoli checksums**, **standard OS `TRIM`/`DISCARD`**, and **automatic silent bit-rot self-healing**.
- **Zero-Dependency Reference Prototype ([`beyondraid/open_beyondraid/`](beyondraid/open_beyondraid/README.md)):** Implemented pure-Python `parity.py` (`CRC32C` + `GF(2^8)` Reed-Solomon `P+Q`) and file-backed `pool.py` (mixed-size free-space-weighted zone allocator, torn-write A/B superblock rollback, 1- and 2-disk degraded reads, silent bit-rot repair, `TRIM`, and online `add_disk()`), backed by **`5/5` comprehensive offline unit tests** ([`beyondraid/tests/test_open_beyondraid.py`](beyondraid/tests/test_open_beyondraid.py)) — bringing total automated CI coverage to **`93 / 93` unit tests PASS**!

### 4. Drobo Hardware & Firmware Emulation Feasibility Study
- Added [**`docs/research/emulation-feasibility.md`**](docs/research/emulation-feasibility.md) evaluating all 4 tiers of Drobo emulation: **Tier 1** (`MSP430F2252` firmware simulation — easy/high ROI), **Tier 2** (`qemu-arm-static` Linux 3.2 userland — easy/high ROI), **Tier 3** (`Unicorn Engine` ARM32 `runesa.vxe`/`vxWorks` function oracle — medium/high ROI), and **Tier 4** (full `qemu-system-arm` Marvell Armada XP `MV78460` + VxWorks 6.8 boot — very hard/low ROI due to undocumented custom silicon/AMP IPC, explaining why Tiers 1–3 + `OpenBeyondRAID v1` win).

---

## `v1.53` — Phase 2.5B `J1`/`J2` Write Journals, Hardened Linux NBD Launcher & World-First Dead Drobo 5N2 `MSP430F2252` Forensic Proof & PMU Revival

### 1. Community Contributions by Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan)) — PR #3 & PR #4
- **[PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) — Phase 2.5B `hibHdr` & `J1`/`J2` Write-Journal Inspection & Read-Only Replay Overlay:**
  - Reverse-engineered `/bd0/hibHdr`, `J1`/`J1TAGS` host write journal (`J1Replay::writeTag` in pre-`TI0Z-MA` host-LBA space, UNMAP/UUID guards), and `J2` physical-sector journal (LBA `512` `B10C` Ident Block binding + 64-bit `atomicSetID` cross-disk forward repair) across **Drobo 5N (`4.2.1`) & Drobo 5D (`4.2.3`)** `runesa.vxe`, validated byte-for-byte against live 5N `hibHdr`!
  - Added [`beyondraid/recovery/journal.py`](beyondraid/recovery/journal.py), new CLI subcommand **`inspect-journal`**, opt-in strictly read-only `--hib-dir` / `--j2` / `--j1-tags` / `--j1-data` / `--j2-disk-map` replay overlays across recovery commands, full spec [`docs/beyondraid/journals-and-hibernation.md`](docs/beyondraid/journals-and-hibernation.md), and **9 comprehensive offline unit tests** ([`test_journals.py`](beyondraid/tests/test_journals.py)).
- **[PR #4](https://github.com/Acbace25/OpenDroboProject/pull/4) — Hardened Linux Stage 4A NBD Launcher (`recover_linux.sh`):**
  - Added free `/dev/nbdX` discovery, PID-verified TCP readiness probing, `setsid` + `trap '' INT` process-group isolation (so `Ctrl+C` never kills an active backing NBD server), ownership-safe fail-closed `findmnt` / `/proc/self/mountinfo` / sysfs `holders` cleanup, updated launcher docs, and **19 strictly offline unit tests** ([`test_linux_launcher.py`](beyondraid/tests/test_linux_launcher.py)) — bringing total automated CI coverage to **`83 / 83` unit tests PASS**!

### 2. World-First Hardware Breakthrough — Dead Drobo 5N2 `MSP430F2252` Forensic Proof, Blue Isolation Jumper Discovery & Live PMU Revival
- **Discovered the True 1×4 Spy-Bi-Wire (`SBW`) Header & Mandatory 2-Pin Blue Isolation Jumper ([`devices/drobo-5n2/hardware-recovery/`](devices/drobo-5n2/hardware-recovery/README.md)):**
  - Continuity-verified directly across physical **Drobo 5N2, Drobo 5N, and Drobo 5D** motherboards (`U30` = `TI MSP430F2252`, 38-pin TSSOP): corrected earlier `J18` notes (`J18` 14-pin is Armada XP JTAG, not MSP430!) and mapped the true **1×4 unpopulated `SBW` header** beside `J6` (`Pad 1` square = `VCC`, `Pad 2` = `SBWTCK` Pin 1, `Pad 3` = `SBWTDIO` Pin 7, `Pad 4` = `GND` Pins 4/15).
  - **World-First Blue Jumper Discovery:** The adjacent populated **2-pin blue shunt jumper** clamps `RST/SBWTDIO` to `0.01 V` during normal operation — **removing it** raises `RST/SBWTDIO` cleanly to `2.88 V` for instant `TI MSP-FET430UIF` & TI UniFlash `9.7.2` detection (`MSP430F2252_G2544`), and **replacing it** restores normal boot!
- **World-First Forensic Corrupted-Flash Proof Captured From a Dead Drobo 5N2 (`MSP430F2252`):**
  - Dumped `0x1000`–`0x10FF` (Info Flash) and `0xC000`–`0xFFFF` (Main Flash) strictly read-only via our new zero-dependency TI `MSP430.dll` dumper & forensic analyzer ([`tools/msp430-pmu/msp430_sbw_dump.py`](tools/msp430-pmu/msp430_sbw_dump.py)), capturing **two smoking guns on the bricked chip**:
    1. **`Info C` (`0x1040`–`0x107F`) aborted mid-brownout write:** erased to `0xFF` with only the first 2 bytes (`00 E0`) programmed before power collapsed (`0xD36C` magic missing!).
    2. **`Failsafe_v3` `validateAppCRC` at `0xF32C` zeroed from `B2 90` to `00 00`:** permanently trapped the chip in Failsafe on every boot forever (unfixable by Drobo's in-band updater because `0xF32C` is inside Failsafe itself!), while `App_v120` (`CRC 0xB003`) and factory DCO calibration (`Info A` `0x10F8`–`0x10FF`) remained intact!
  - Extracted all `636` S-Records of `Pmu_DVT_Firmware` from a genuine Drobo 5N2 (`Baymax_VIP`) DOM's `vxWorks` and proved **`0 / 10,144` byte differences (`100.000%` byte-identical!)** vs. Drobo 5N/5D [`PMU_Full_v307a.txt`](devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt).
- **Live Dead-Board PMU Revival & Dedicated Per-Device `hardware-recovery/` Hubs:**
  - Reflashed `PMU_Full_v307a.txt` onto the dead Drobo 5N2 via TI UniFlash `9.7.2` (keeping Info Segment A `0x10C0`–`0x10FF` strictly protected!) → **the dead board woke up**, enabling main VRM rails and illuminating all 5 backplane drive bay LEDs + the front power LED (next step: `JP3` UART0 boot trace to move past all-yellow pre-boot LEDs, plus dumping/reviving our remaining 3 dead boards: `5N2 #2`, `5N #1`, `5D #1`).
  - Added dedicated **`hardware-recovery/`** documentation hubs inside [`devices/drobo-5n2/`](devices/drobo-5n2/hardware-recovery/README.md) (new 5N2 hub + 4 EXIF-stripped bench photos!), [`devices/drobo-5n/`](devices/drobo-5n/hardware-recovery/README.md), and [`devices/drobo-5d/`](devices/drobo-5d/hardware-recovery/README.md), plus [`tools/msp430-pmu/`](tools/msp430-pmu/README.md).

---

## `v1.52` — Phase 2.5A Partial/Damaged Metadata Resilience & Bad-Sector Recovery *(First Community PR!)*

What's new since `v1.51`:
- **Community Contribution — [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2) by Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan)):** Implemented the first major slice of Phase 2.5 inside `beyondraid/recovery/` (100% stdlib, strictly read-only, **`+22` unit tests → `55/55` total PASS!**):
  - **Primary & Backup `RMMD` Probing (`--rmmd-source auto|primary|backup`):** Probes both Primary and Backup `RMMD` copies and picks the highest-generation (`sequence`) CRC-valid copy, verified against Drobo 5N `4.2.1` `runesa.vxe` `RegionManager::ReadRMMD` (`0x001b51f8`, logs at `0x001b5c58`/`0x001b5e74`).
  - **`ZoneTabl` (`ZIS`) Replica Fallback & Sector-Level Peer Healing (`--force-zis-seq`, `--backup-zonetable`):** Heals bad sectors across same-sequence `ZoneTabl` peers (with overlap consensus & conflict exclusion) and automatically falls back to the next valid replica if downstream Zone 0 or `CATLooku` CRC fails.
  - **Dying-HDD & GNU `ddrescue` Bad-Sector Recovery (`--ddrescue-map LD=PATH`, `--tolerate-read-errors`):** Transparently reconstructs unreadable ranges via mirrors/XOR/sub-block `DRStripe` RDP, auto-escalates `512 B` raw reads to `4Kn` on `EINVAL`, caches bad sectors at runtime, keeps Zone 0/CAT metadata strict, and reports `[INCONCLUSIVE]` / `[READ-ERR]` (exit `2`) in `verify-parity`.
  - Updated `docs/beyondraid/on-disk-format.md`, `beyondraid/recovery/README.md`, `docs/guides/recovery-cli-reference.md`, `tools/CLI-REFERENCE.md`, `ROADMAP.md`, `ROADMAP-COMPLETED.md`, and `README.md` with full documentation & contributor credit.

---

## `v1.51` — Windows CI Fix, Read-Only Mount Hardening & Cleaner Front Page

Minor maintenance & polish release on top of `v1.5`:
- **Fixed Windows GitHub Actions CI & Windows `cmd.exe` Compatibility:** Added automatic ASCII box-drawing fallback in [`tools/drobo5n-leds/drobo5n_leds.py`](tools/drobo5n-leds/drobo5n_leds.py) so `--preview` never crashes on Windows `cp1252` terminals, and upgraded `.github/workflows/ci.yml` & `.github/workflows/release.yml` to `@v6` (Node.js 24 native, zero deprecation warnings).
- **Stage 4A Read-Only Mount Hardening:** Added explicit `UNLOCK`/`POST` `403 Forbidden` guards in [`webdav_mount.py`](beyondraid/recovery/webdav_mount.py), a 15-second WebDAV loopback health check + automatic Windows `R:\` remount watchdog and clearer `http://127.0.0.1:8089/` >50 MB guidance in [`cli.py`](beyondraid/recovery/cli.py), and a new automated zero-write Explorer denial test (`desktop.ini` / `Thumbs.db` / `.DS_Store` + SHA-256 disk immutability proof) in [`test_virtual_mount.py`](beyondraid/tests/test_virtual_mount.py) (**`33/33` unit tests PASS**).
- **Newcomer-Friendly Front Page & Roadmap Polish:** Rewrote [`README.md`](README.md) with a concise `v1.51` summary, 30-second Quick Start table, and clean User vs. Engineering doc split; clarified Phase 2.5 battery-flushed vs. dirty shutdowns and Safe-Mode (No-SSH) options in [`ROADMAP.md`](ROADMAP.md).

---

## `v1.5` — World-First Plug-and-Play External Caddy Virtual Drive (`R:\` & `/dev/nbd0`), Full 5/5-Bay Drobo 5D (`DRStripe5` `12 KiB` + Battery Flush), 34-Photo 5D Teardown & Active `MSP430F2252` Dead-Board PMU Rescue

### 1. WORLD FIRST — Live Plug-and-Play Hardware-Free BeyondRAID Virtual Drive (`beyondraid/recovery/`, Stage 4A)
- **LIVE-HARDWARE VERIFIED ON WINDOWS!** Plug all surviving drives from a dead Drobo (**Drobo 5N `ext4` OR Drobo 5D `NTFS`**, in any bay order, even with **1–2 missing drives!**) into any external USB/SATA caddy and mount the entire array **strictly read-only** directly as a **native Windows File Explorer drive letter (`R:\`)** or **Linux `/dev/nbd0` block device** — **free, open-source, zero third-party drivers, zero Drobo chassis required!**
- **Windows UAC Split-Token & `WebClient` Fixes ([`win_mount.py`](beyondraid/recovery/win_mount.py), [`webdav_mount.py`](beyondraid/recovery/webdav_mount.py)):** Automatically bridges Windows UAC drive visibility (`schtasks /IT` + `SHChangeNotify` so File Explorer sees `R:\` immediately even when elevated for raw physical disks!), auto-starts the built-in Windows `WebClient` service, emits full Win32 WebDAV attributes (`creationdate`, `isreadonly`, `Z:Win32FileAttributes`), and documents Windows WebClient's 50 MB Explorer limit (use HTTP `http://127.0.0.1:8089/` or Extract for large videos).
- **Rebuilt & Hardened All Recovery Tools:** Rebuilt [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (clean `goto :OPT_N` dispatch, Admin check, drag-and-drop quote stripping, `--folder` support) and [`recover_linux.sh`](beyondraid/recovery/launchers/recover_linux.sh), fixed direct script execution across `cli.py`, `gui.py`, `live_disks.py`, `nbd.py`, and `webdav_mount.py` (works both via `python -m beyondraid.recovery ...` AND direct `python beyondraid/recovery/gui.py`!), upgraded the Desktop GUI with **Scan Plugged-In Caddy (Live)** & 1-click **Mount Virtual Drive (4A)**, and added the comprehensive showcase guide [`beyondraid/recovery/README.md`](beyondraid/recovery/README.md).

### 2. Full 5/5-Bay Mixed-Size Drobo 5D DDR (`DRStripe5` `12 KiB`) + 14-Year-Old 18650 Battery Flush + Bad-Sector Proof
- **16/16 Runs 100% SHA-256 Match (`ZIS seq=760`, `500 GB × 3 + 1 TB + 2 TB` + `250 GB` mSATA):** Verified `128 × Mirrored3` + **`12 × DRStripe5` (`12 KiB`, zero-pad col 0)** on mixed-size Drobo 5D `64 TiB` `NTFS` + `TI0Z-MA` across healthy + all 5 single-disk drops + **all 10 double-disk failures** (`79–335 MiB/s`, `0` warnings) — bringing total live hardware-verified runs to **91/91 (`53` 5N + `38` 5D)**!
- **Live AC Power-Cut & 90-Second Battery-Flush Proof:** Pulling AC mid-copy triggered the 5D's 14-year-old internal 18650 battery (all 10 blue LEDs ON + all 5 bay LEDs RED) for ~90s to flush DRAM/cache cleanly (`0` BeyondRAID metadata corruption, `38/38` `Recovery_Test` + `2/2` completed `Powercut_test` `.mp4`s `1.55 GiB` 100% SHA-256 intact, `J1R` magic `0x4A315201` observed in Zone 0 `EventLog`), alongside a real `104,432`-hour bad-sector HDD (`LD #5`, `1` pending/uncorrectable sector at unallocated `RN 2469`).

### 3. Complete Drobo 5D Teardown (34 Photos), eUSB DOM Backup, `TI MSP430F2252` Byte-Identity Proof & Real-Life 5D `v3` Post-Mortem / Active PMU Rescue
- Published [**`devices/drobo-5d/teardown-guide.md`**](devices/drobo-5d/teardown-guide.md) (28 numbered step-by-step disassembly photos + 6 curated silicon macro close-ups, optimized & EXIF-stripped) — physically verifying **`U30` TI `MSP430F2252` PMU** + unpopulated **14-pin TI JTAG/SBW header `J18`**, `200-00038-005` mainboard, `1 GB` SK Hynix DDR3, `PLX USB3380`, removable **Intel `DSL3510L`** Thunderbolt daughterboard (`100-00052-003 Rev 1.0`), `IDT 9DB403DGLF`, and shared **`Bumblebee & Shockwave BP V4.0`** SATA backplane!
- Documented the backed-up `982 MiB` unencrypted FAT16 **Apacer `AP-UM001GR31CG-2MSNRT` (`1005:b155`)** internal eUSB DOM in [**`devices/drobo-5d/dom/README.md`**](devices/drobo-5d/dom/README.md), including the live `crashlog-20261202-2132` trace proving `bspScuttle` cuts HDD power in 1s and dumps DRAM to `/bd0` over 46s (`4.214V → 3.929V`)!
- **100.000% Byte-Identical 5D vs. 5N PMU Proof & Critical Battery-Removed Death Discovery ([`pmu-battery-and-death-analysis.md`](devices/drobo-5n/pmu-battery-and-death-analysis.md)):** Extracted all `636` S-Records from Drobo 5D `4.2.3` `vxWorks` (`Pmu_DVT_Firmware` @ `0x02F36FF0`) and diffed against Drobo 5N `PMU_Full_v307a.txt` — **`0 / 64` diffs in Info Segment D and `0 / 10,240` diffs in `App_v122` (`100.000%` identical!)**. Also proved live on hardware that **removing the 18650 battery does NOT protect against MSP430 PMU Failsafe death** (`0 V < 3.20 V` triggers `batteryPanicShutdown` → unguarded `writeInfoC` flash erase on dying caps!).
- **Real-Life Drobo 5D Custom Firmware `v3` Post-Mortem & Safety Pause ([`devices/drobo-5d/custom-firmware/v3/README.md`](devices/drobo-5d/custom-firmware/v3/README.md)):** Full forensic root-cause report from our live 5D crashlog (`crashlog-20460805-0315`: VxWorks 6.8 relocates `/romfs/runesa.vxe` to `0xCF101000`, causing a Data Abort at `0xCF4BFFDC` on un-relocated literal-pool addresses; crash-reboots with the 18650 removed then triggered MSP430 Failsafe lockup — identical to Acbace25's other 3 dead Drobo boards!). The experimental 5D `.tdf` was immediately removed and safety-gated (`build_5d_v3_tdf()` & Web Dashboard refuse by default), while our **`drobo_das.py` `SYSOP 0x0A` plumbing** stays ready for when the PC-relative rewrite is tested over UART0.
- **New #1 Main Focus — Active 4-Board Dead-Motherboard PMU Rescue ([`pmu-recovery.md`](devices/drobo-5n/pmu-recovery.md) · [`ROADMAP.md`](ROADMAP.md)):** Purchased a **TI `MSP-FET430UIF`** (pairing with our existing **`MSP-TS430DA38 Rev 1.3`** socket board) to dump the corrupted `MSP430F2252` flash from all **4 dead motherboards (`1× 5D + 1× 5N + 2× 5N2`)**, revive them with `PMU_Full_v307a.txt`, and build a permanent brownout-proof **"Immortal PMU"** patch to save dying Drobo hardware worldwide!

### 4. GitHub Actions CI/Release Automation, Owned-Hardware Alignment (`5N`, `5D`, `B800fs`) & Live 5D DDR Bug Fix
- Added `.github/workflows/ci.yml` (Ubuntu & Windows `Python 3.11`/`3.13` test & link-audit matrix), `.github/workflows/release.yml` (automated standalone Windows `.exe` & Linux binary builds on `v*` tags), and [`tools/ci_audit.py`](tools/ci_audit.py).
- Fixed live Drobo 5D `ddr_enabled` detection in [`dashboard/web/drobo_das.py`](dashboard/web/drobo_das.py) (mode page `0x0B` bit `0`/`2` + capacity-ratio inference).
- Added [`devices/drobo-b800fs/README.md`](devices/drobo-b800fs/README.md) and aligned all project documentation to accurately reflect Acbace25's hardware bench (**Drobo 5N**, **Drobo 5D**, **Drobo B800fs**, plus 4 dead PMU rescue boards: `1× 5D + 1× 5N + 2× 5N2`).

---

## `v1.4` — Live Drobo 5N Custom FW `v1`/`v2`/`v3 Hardened`, OpenDrobo Web & Android Dashboards (5N LAN + 5D USB/TB DAS), Mixed-Size 5D DDR (`Mirrored3` + `DRStripe4`) & `LBA 8` mSATA Cache Discovery

Everything shipped since `v1.2` (`68c8b53`):

### 1. Live-Confirmed Drobo 5N Custom `.tdf` Firmware (`v1`, `v2`, and `v3 Hardened`) & `4.3.x` Safety Block
- **100% Side-by-Side Compatible with Official Drobo Dashboard:** All custom firmware builds (`v1`/`v2`/`v3`) preserve stock LAN protocols (`UDP 5002`, `TCP 5000/5001`), BeyondRAID, Samba, and manual firmware updates — official Drobo Dashboard and OpenDrobo Web Dashboard work cleanly side-by-side!
- **WORLD FIRST LIVE FLASH — [`v1`](devices/drobo-5n/custom-firmware/v1/README.md) (`custom_5n_421_esacommand.tdf`):** Flashed onto our physical Drobo 5N (`4.2.1`) via standard Drobo Dashboard manual update — surgical 1-byte `0x1A` → `0xEA` patch (`HAManager::systemOperation` @ `0x1255C3`) unlocking all **276 built-in `runesa.vxe` VxWorks commands** over Ethernet TCP `5001`.
- **LIVE-VERIFIED — [`v2`](devices/drobo-5n/custom-firmware/v2/README.md) (`custom_5n_421_v2_leds_ssh.tdf`):** Adds **ALL 17 front-panel LEDs over LAN** (5 bi-color Drive Bays + 17th Data Activity LED `⇌` `GPIO 26` via 34-byte `VXI2` patch, also verified statically on `5D 4.2.3`!), **persistent Linux Admin SSH (Dropbear `v2018.76` on TCP 22)** via pure-Python JFFS2 append in `EB #239`, **`/usr/local/bin/vxsh`** interactive CPU 0 bridge, and self-service interactive menu `drobo5n_menu.py` (`5x` turbo speed).
- **CONFIRMED WORKING LIVE ON OUR 5N — [`v3 Hardened`](devices/drobo-5n/custom-firmware/v3/README.md) (`custom_5n_421_v3_hardened.tdf`) ⭐ & [`MODDING-GUIDE.md`](devices/drobo-5n/custom-firmware/MODDING-GUIDE.md):** Confirmed working live on our physical Drobo 5N (`4.2.1` base ONLY; *individual units/configs may differ — always back up DOM & data first!*) adding:
  - **Standalone 60-Second Boot-Time Speed-5 Cylon @ Full Brightness (`ledLevel 64`)** running natively after `nasd.sh start` (monotonic `/proc/uptime` immune to NTP/Dashboard clock jumps, works diskless or with drives, configurable via `/var/opendrobo/boot_show.conf`),
  - **Security Hardening & Zero Dead-Company Phone-Home** (sinkholes dead `*.drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` in `/etc/hosts`, neutralizes all 3 stock telemetry scripts, removes stock unauthenticated UDP `4999` debug backdoor),
  - **Built-In UPS Auto-Shutdown** (`/usr/local/bin/drobo-poweroff` 1-command root SSH shutdown for UnRAID/NUT/Pi + optional autonomous Ping Watchdog `/var/opendrobo/ups_watchdog.conf` — zero third-party DroboApps needed!),
  - **`[v3]` LAN identification tag** & persistent `/var/opendrobo/rc.local` startup hook!
- **Permanent Hard Block on Pulled/Bad `4.3.0` & `4.3.1` Firmware:** Permanently blocked across `tdf_pack.py`, `drobo5n_leds.py`, Web/Android Dashboards, documentation, and unit tests — all custom builds require known-good **`4.2.1`**.

### 2. OpenDrobo Web Dashboard (`dashboard/web/`) & Native Android App (`dashboard/android/`)
- **Self-Hosted 6-Tab Web Control Center (`dashboard/web/`):** Zero-dependency Python 3 + offline HTML/JS dashboard verified live on **BOTH Drobo 5N (LAN)** AND **Drobo 5D / DAS (USB 3.0 / Thunderbolt SCSI Mode Page `0x3A` + `0xEA` SysOps)**!
- **Automatic Firmware-Tier Detection & Strict Feature Gating:** Auto-detects Stock Official vs Custom `v1` vs `v2` vs `v3` vs Local DAS SCSI and enables/locks controls accurately (`17-LED Studio`, `VxWorks Console`, `PMU Telemetry`, `Admin SSH`).
- **Key Features Added:** LAN & USB/TB auto-discovery, live clickable front-panel LED visualizer with multi-device show isolation (switching 5N → 5D cleanly preserves each device's front panel!), `mSATA SSD` bay labeling, **BeyondRAID Storage Array & Cross-Chassis Compatibility Inspector**, **17-Device Auto-Selecting `.tdf` Firmware Catalog / CRC Verifier & Offline `v1`/`v2`/`v3` Builder**, live Battery/CPU sparklines, Raw `<TMCmd>` + SCSI Mode Page `0x3A` Explorers, and JSON diagnostic bundle export.
- **Native Android App (`dashboard/android/`):** Standalone Kotlin + Jetpack Compose Material 3 app talking directly over Wi-Fi to Drobo 5N with Stock/`v1`/`v2`/`v3` gating, tap-to-paint front panel, 17-LED Studio (`5x` turbo), Stock Clock Sync (`CmdID 82`), and VxWorks Console.

### 3. Live Mixed-Size Drobo 5D DDR (`Mirrored3` + `DRStripe4` `P+Q` RDP) & `LBA 8` mSATA Cache Discovery
- **Drobo 5D 3-HDD Mixed-Size DDR (`500 GB + 1 TB + 2 TB`, `135/135 × Mirrored3`, `ZIS seq=693`):** Verified **`38/38` files (`3.88 GiB`) 100% SHA-256 across ALL `7/7` runs** — healthy + all 3 single-disk drops + **all 3 double-disk failures** (recovering 100% from ONLY a single surviving drive at `145–343 MiB/s`, `0` errors!).
- **Drobo 5D 4-HDD Mixed-Size DDR + `250 GB` mSATA Cache (`500 GB + 500 GB + 1 TB + 2 TB`, `128 × Mirrored3` + `7 × DRStripe4` `P+Q` RDP, `ZIS seq=725`):** Verified **`38/38` files (`3.88 GiB`) 100% SHA-256 across ALL `11/11` runs** — healthy + all 4 single-disk drops + **all 6 double-disk failure pairs** (including dropping BOTH `1 TB + 2 TB` at once!) at `123–257 MiB/s`, `0` warnings!
- **Live mSATA Cache `LBA 8` `DIS` Discovery & Fix:** Proved live that Drobo 5D places its mSATA Accelerator Cache SSD `DIS` (`flags=0x02000000`, `pad=64`) at **4K-aligned `LBA 8` (`0x1000`)** leaving prior Windows MBR/GPT at LBAs `0..2` untouched; added automatic `LBA 0` → `LBA 8` `DIS` fallback (`DisHeader.parse_from_stream()`) across `pack.py`, `cli.py`, `gui.py`, and `tools/dump_drobo_disks.py` (+ offline unit test).

### 4. Testing Tracker, Split Roadmap, MathJax Fixes & Documentation Polish
- Added [**`devices/testing-tracker.md`**](devices/testing-tracker.md) (complete per-device dump verification ledger explaining what each dump confirmed & why, plus pre/post-teardown checklists for 5N, 5D, DroboPro, and community models) and streamlined the main `README.md` Hardware-Verified Recovery Summary (`75/75` live runs!).
- Split all completed milestones into [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md) so [**`ROADMAP.md`**](ROADMAP.md) stays focused on upcoming phases (Phase 2.5 dirty cache, 5D teardown/DOM, DroboPro 8-bay, staged Phase 4 clean-room engine, Phase 5 expansion).
- Fixed **100% of GitHub MathJax `'_' allowed only in math mode` errors** (converting display math to fenced ```` ```math ```` blocks with a permanent automated regression test in `tools/test_tdf_pack.py`), strictly scoped MSP430 PMU hardware claims to physically verified Drobo 5N, added prominent AS-IS / no-liability warnings, and integrated live demo videos & dashboard screenshots (`499/499` valid markdown links, `26/26` unit tests PASS).

---

## `v1.2` — Live Drobo 5D SDR (`NTFS` + `TI0Z-MA`) Recovery & Desktop GUI, 17-Model Matrix, MSP430 Battery-Death Proof, Dashboard 104-`<CmdID>` Catalog & Dedicated Drobo 5N LED Show Suite

### Highlights & New Capabilities
1. **Live Mixed-Size Drobo 5D SDR Recovery (`NTFS` + `TI0Z-MA`) & Zero-Dependency Desktop GUI (`beyondraid/recovery/`):**
   - Built a native, read-only **`NTFS` filesystem reader** (`beyondraid/recovery/ntfs.py`) supporting Drobo's `64 TiB` thin LUNs (`4–128 KiB` clusters, `$ATTRIBUTE_LIST`, non-resident runs, sparse/compressed handling) and discovered/implemented **Drobo `TI0Z-MA` (+8-sector / `4 KiB` alignment) cluster-offset translation** on DAS (`0/34`) packs!
   - **100% SHA-256 hardware-verified** on a live mixed-size **Drobo 5D (`4.2.3`)** pack (`500 GB + 1 TB + 2 TB`, `0/34` DAS, `126 × Mirrored` + `6 × HStripe3`, `64 TiB` `NTFS`) across **4/4 runs** (healthy + dropping each individual drive: `500 GB`, `1 TB`, and `2 TB` — `38/38` files, `3.88 GiB`, zero errors!).
   - Added a built-in zero-dependency **`tkinter` Desktop Recovery GUI** (`python -m beyondraid.recovery gui` — `beyondraid/recovery/gui.py`) to load `.img` clones or dump folders, browse `ext4` and `NTFS` trees visually, toggle simulated failed drives, verify SHA-256 digests, and recover files/volumes straight to local disk.
   - Archived all 6 official **Drobo 5D** firmware releases (`3.2.2`–`4.2.3`, `UBBB`/`UBWH` U-Boot binaries, unpacked `4.1.3`/`4.2.3` `vxWorks`, `29,564` symbols, and 9 release-note PDFs) plus full `5D vs 5N` hardware/firmware comparison ([`devices/drobo-5d/`](devices/drobo-5d/README.md)).

2. **Drobo 5N MSP430 PMU Battery Logic & "Dead Drobo" Brick Proof ([`devices/drobo-5n/pmu-battery-and-death-analysis.md`](devices/drobo-5n/pmu-battery-and-death-analysis.md)):**
   - Disassembled both `PMU_Full_v307a.srec` (MSP430 ISA — `App_v122` + `Failsafe_v3`) and Drobo 5N `vxWorks` `4.2.1` (`140` `pmu*` symbols), proving **why dead Li-ion Drobo 5N units exhibit the classic symptom** (dark front panel, constant fan, dim fast-blinking rear `P4.6` power LED): AC masks weak battery impedance until cutover, MSP430 `SVSCTL` brownout supervisor is never configured (`0x0000`), causing flash/Info-segment corruption and locking the PMU in `Failsafe_v3`'s `P4.6` fast-blink loop! *(Explicitly scoped to physically verified Drobo 5N — other models remain unconfirmed on physical hardware unless verified, and legacy non-Armada-XP models do not embed MSP430 PMU firmware.)*

3. **Complete 17-Model Hardware/OS Matrix, Dashboard 104-`<CmdID>` & 52-DroboApp Catalog, Cross-Chassis Migration, LED Suite & Unified Tools CLI Wiki:**
   - Added [`devices/all-models-hardware-matrix.md`](devices/all-models-hardware-matrix.md) covering all **17/17 Drobo models** (`imageKey = 0x18812005` proven universal across ARMv7, PowerPC, and MIPS64, plus DroboShare `.tds` `DSIH` v1), [`docs/protocols/droboapps-and-dashboard-catalog.md`](docs/protocols/droboapps-and-dashboard-catalog.md) (52 DroboApps, all 104 TCP `5001` `<CmdID>` values, all 21 SCSI Mode Page `0x3A` subpages, all 29 `ESA_SYSOPID` operations, and `Ctrl+Alt+Shift+R` Read-Only wire proof), [`docs/beyondraid/algorithms-and-math.md`](docs/beyondraid/algorithms-and-math.md), [`docs/beyondraid/architecture-faq.md`](docs/beyondraid/architecture-faq.md), and [`docs/beyondraid/cross-chassis-and-migration.md`](docs/beyondraid/cross-chassis-and-migration.md).
   - Added dedicated [`tools/drobo5n-leds/`](tools/drobo5n-leds/README.md) light-show controller (`apeshit` 6-act mode, 14 presets) and unified **[`tools/CLI-REFERENCE.md`](tools/CLI-REFERENCE.md)** documenting **every** script, subcommand, flag, environment variable, and passthrough command in the entire repository.

---

## `v1.1` — Firmware Repacking (`.tdf`), Project "North Star" LED/I²C/PMU Hardware Map, Complete DOM Specs & Full CLI Reference

### Highlights & New Capabilities
1. **Verified `.tdf` Firmware Packer & Signing Cracked ([`tools/tdf_pack.py`](tools/tdf_pack.py), [`devices/drobo-5n/custom-firmware-feasibility.md`](devices/drobo-5n/custom-firmware-feasibility.md)):**
   - Disassembled `flashCheckHeader` (`0x01289bfc`) and `flashCheckSignature` (`0x01289dfc`) in unstripped Drobo 5N `4.2.1` `vxWorks` (`27,921` symbols), proving **zero RSA / ECDSA / secure boot** — `.tdf` validation is pure IEEE CRC-32 + XOR with hardcoded `imageKey = 0x18812005` (`0x013b1e24`).
   - Built zero-dependency **`tools/tdf_pack.py`** (`verify`, `pack`, `patch`) with **5/5 byte-for-byte SHA-256 round-trip verification** across official Drobo 5N releases `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, and `4.3.1`, plus safety guard blocking `UBSW` (U-Boot) patches unless `--allow-uboot` is explicitly passed.
   - Inspected `4.2.1` and `4.3.1` `rootfs.jffs2` (`240 × 128 KiB` LE JFFS2 = `30 MiB`), documenting built-in `dropbear` SSH (commented out in `/etc/init.d/rcS`), hidden UDP `4999` debug hook, Samba `4.4.16` / `4.10.6` SMB2+ hardening, and dual-OS root access paths.
   - Added offline + round-trip test suite [`tools/test_tdf_pack.py`](tools/test_tdf_pack.py) (`4/4` PASS).

2. **Project "North Star" — Complete Drobo 5N Front-Panel LED, I²C, GPIO & Hardware Power-Off Map ([`devices/drobo-5n/leds-and-i2c.md`](devices/drobo-5n/leds-and-i2c.md)):**
   - **Solved mystery `TWSI0 0x21`:** PCA9555 (`i2c-0 @ 0x21`) driving **all 10 Blue Capacity-Gauge LEDs** (**active-HIGH**) via `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` (`mvBoardBlueLedTwsiAddrGet`, `bspBlueLedI2CInit`, `bspSetCapacityLEDs`).
   - **Solved mystery `TWSI0 0x50`:** 8 KiB (`0x2000`) **2-byte-addressed** AT24C64-class board config SEEPROM (`seepromInstalledList`, explaining why 1-byte Linux `i2cdump` reads `0xFF`). Confirmed `TWSI0 0x6E` has zero `mvTwsi*` callers in `vxWorks`.
   - **Cracked 5 Drive-Bay Bi-Color LEDs (`TWSI1 0x20`):** Confirmed **active-LOW (`0 = ON`)** across `vxWorks` (`bspSetDriveLEDColor`), `runesa.vxe` (`SystemPolicy::SetLED`), and power-on register dumps (`0xFF` / `0x03`): even bit = Green_n, odd bit = Red_n (`0 = Yellow/Amber`, `1 = Red`, `2 = Green`, `3 = Off`).
   - **Mapped All Front-Panel & Chassis SoC GPIOs:** `GPIO 26` Activity LED (active-LOW), `GPIO 28`/`35` Power LED Green_n/Red_n (active-LOW), `GPIO 40` Front Power Button / `PMU PowerDownReq` (active-HIGH), `GPIO 56` mSATA SSD Present Detect (active-LOW), `GPIO 65` Rear Pinhole Reset (active-LOW), `GPIO 66` mSATA Power Enable (active-HIGH).
   - Included copy-pasteable Linux `i2cset` commands and step-by-step mainline Debian 13 power-button + real hardware power-off flow.

3. **Complete TI MSP430 PMU UART2 Protocol Decoded ([`devices/drobo-5n/pmu-msp430-protocol.md`](devices/drobo-5n/pmu-msp430-protocol.md)):**
   - Decoded all UART2 (`/dev/ttyS2`, `38400 8N1`) ASCII commands (`V`, `Y`, `B`, `D`, `R`, **`S` → `'s'` graceful hardware power-off**, `K`, `A`, `T`, `FD`/`FT`/`FA` fan PWM, `LD`/`LT`/`LA` master LED brightness PWM `0–31`, default `25`) and every previously unmapped variable token (`a`, `v`, `Cd`/`Cc`/`Cp`, `Sd`/`Sc`/`Sp`, `Td`/`Tc`/`Tp`, `w`, `X`, `s`, `L`).
   - Confirmed the 636-line `Pmu_DVT_Firmware` S-Record table embedded inside `4.2.1` `vxWorks` (`0x013a4078`) is byte-identical to `App_v122.srec` (`0x007A`).

4. **Every Internal eUSB DOM File Fully Reverse-Engineered ([`devices/drobo-5n/dom/README.md`](devices/drobo-5n/dom/README.md)):**
   - Byte-verified specifications for `bootCount` (LE `u32`), `amitLog` (rolling 1-char/boot battery DRAM preservation log with all 8 codes from `amitHistoryDisplay`), `hibHdr` (512-byte 4-region `J1`/`J2`/`J1TAGS`/`AMIT` DRAM hibernation table covering `225 MiB` of journal RAM), `eventLog`/`userEventLog` (`4 B` index + `8,000 × 128 B` ring buffers), `RebootReason`, `NoCrashMsg`, `UBSW.hdr`/`UBSW.bin`, and A/B OS headers.

5. **New Complete Recovery CLI & Dumper Reference + Documentation Polish:**
   - Added **[`docs/guides/recovery-cli-reference.md`](docs/guides/recovery-cli-reference.md)** with ready-to-run **1-, 2-, 3-, 4-, 5-, and 8-bay** recovery commands and every CLI subcommand/flag/option for `beyondraid.recovery`, `tools/dump_drobo_disks.py`, and `verify_live_pack.py`.
   - Added explicit upstream GitHub credits for [jasonobroin/decryptDroboDiags](https://github.com/jasonobroin/decryptDroboDiags) and [georgestephanis/drobo-5n](https://github.com/georgestephanis/drobo-5n), polished relative links in `tools/README.md`, and verified **248/248** internal markdown links cleanly.

---

## `v0.1` — Initial Public Release (Full 1–5 Bay Drobo 5N BeyondRAID Data Recovery)

- Hardware-free, read-only, zero-dependency Python 3 BeyondRAID recovery engine (`beyondraid/recovery/`) + cross-platform Windows raw disk dumper (`tools/dump_drobo_disks.py`).
- **100% SHA-256 hardware-verified** across every Drobo 5N drive count (**1, 2, 3, 4, and 5 HDDs**) in **both Single Disk Redundancy (SDR) and Dual Disk Redundancy (DDR)** — including `Mirrored`, `SelfMirrored`, `Mirrored3`, `HStripe3/4/5`, `MStripe4`, `DRStripe4` (all 6 double-disk failures), and `DRStripe5` `12 KiB` (all 10 double-disk failures) Row-Diagonal Parity (`P+Q`) recovery.
- Complete byte-verified BeyondRAID on-disk specification (`DIS v19`, `RMMD`, `ZoneTabl`, `Z0IT`, `CATLooku`, 7-byte `CATEntry`, CRC-32 proofs) and Drobo 5N firmware archive (`3.1.1`–`4.3.1` + MSP430 PMU firmware + internal DOM dump).
