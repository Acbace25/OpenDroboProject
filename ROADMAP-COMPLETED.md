# OpenDroboProject — Completed Roadmap Archive

Archive of every verified milestone already delivered in **`Acbace25/OpenDroboProject`**.

- **Active & Upcoming To-Do:** See [**`ROADMAP.md`**](ROADMAP.md)
- **Full Per-Device Dumps & Verification Tracker:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)
- **Release History:** See [**`CHANGELOG.md`**](CHANGELOG.md)

---

## `v1.57` + Emulation Tier 1 & Virtual Drobo Appliance (`2026-12-13`–`2026-12-14`) ✅ COMPLETE & VERIFIED

- [x] **Tier 1 TI `MSP430F2252` PMU CPU & Peripheral Emulator ([`tools/msp430-pmu/msp430_sim.py`](tools/msp430-pmu/msp430_sim.py), `6/6` tests PASS):**
  - Pure-Python, zero-dependency instruction-accurate MSP430 simulator that boots real `PMU_Full_v307a.txt` & `App_Immortal_v124` from reset vector `0xFFFE`, computes real 16-bit CRC-16 (`0x76E9`), drives real `USCI_A0` RX (`0xFFEE`) / TX (`0xFFEC`) interrupts to emit live `'V'` (`1.0.0x307C`) and `'S'` (`s`), verifies cold-AC `stay-off` vs `auto` with frozen `Info C`, proves **ZERO `FCTL3` flash unlocks** on Immortal PMU, and reproduces our dead-board `0xF32C = 0x0000` brick in `< 3.5 s`!
- [x] **Software-Defined Virtual Drobo 5N Appliance ([`tools/virtual_drobo.py`](tools/virtual_drobo.py)) & Modern NAS Guide ([`docs/guides/openbeyondraid-nas-and-appliance.md`](docs/guides/openbeyondraid-nas-and-appliance.md)):**
  - Zero-dependency, cross-platform (PyInstaller `.exe`/`.app` packable) Virtual Drobo 5N backed by a live mixed-size **`OpenBeyondRAID v1` (`OBR1`)** pool (live `scrub` CRC32C self-healing, live crash-safe `SDR ↔ DDR` `relayout`, optional R/W NBD `--nbd-port`) + live Tier 1 **`MSP430F2252`** PMU emulation + authentic Drobo 5N TCP `5000` (`DRINASD\0`) / TCP `5001` (`DRINETTM` `<TMCmd>` + `CmdID 51`) wire protocol — verified end-to-end against `drobo_vitals.py` & `drobo5n_leds.py` (`tools/test_virtual_drobo.py`).
- [x] **Live DroboShare `.tds` OTA Flash Verification, Ghidra 12.2 C Decompilation Dossier & REA Cross-Project Binary Audit:**
  - Live-verified DroboShare OTA firmware flashing via Web Dashboard + fixed `240s` OTA timeout (`v1.57`), shipped [**Ghidra 12.2 Full C Decompilation Dossier**](docs/research/ghidra-decompilation-dossier.md) (`sledd`, `ufsd.ko`, `vmlinux.bin`, `DDService.exe`, 5D `runesa.vxe`) and [**REA Cross-Project Binary/Package/Firmware Audit Dossier**](docs/research/rea-binary-audit-dossier.md) (including exact `Linux 2.6.12.6-arm1` `IKCONFIG` proof), and fixed `macos-latest` CI runner green across Windows/Linux/macOS!

---

## `v1.55`–`v1.56` Major Releases (`2026-12-08`–`2026-12-10`) ✅ COMPLETE & LIVE-PROVEN

- [x] **Immortal PMU `v124` Guaranteed Stay-Off + 10-Model TI MSP430 Expansion (`5N` Live-Verified!):**
  - Fixed the cold-boot check (`0xD9D8..0xD9E3`) so **all 10 repo `.tdf`s stay OFF when plugged into AC power** regardless of frozen Flash `Info C`, bumped to **`App_Immortal_v124` (`0x007C`)** for automatic `v123 → v124` upgrades, live-verified on physical `Drobo 5N`, and expanded both [`patch_tdf_immortal_pmu.py`](tools/msp430-pmu/patch_tdf_immortal_pmu.py) & [`patch_supercompatible.py`](tools/patch_supercompatible.py) across **all 10 TI MSP430 models** (Family A `MSP430F2252`: `5N`, `5N2`, `5D`, `5D3`, `Mini`; Family B `MSP430F2272`: `5C`/`Gen3`, `8D`, `B810n`, `B810i`).
- [x] **WORLD-FIRST 6/6 Live-Proven "SuperCompatible" Cross-Chassis Disk-Pack Migration (`5N` ↔ `5N2` ↔ `5D`):**
  - Live-verified `5D → 5N`, `5N2 → 5D`, `5N2 → 5N`, `5N → 5N2 → 5N` (preserving `2/18` via `--preserve-dis`), `5D → 5N2` (`R:\` Explorer mount via [`drobo_5n_remote_mount.py`](tools/drobo_5n_remote_mount.py)), plus non-SuperCompatible rejection control — documented in [`docs/guides/supercompatible-cross-model-guide.md`](docs/guides/supercompatible-cross-model-guide.md).
- [x] **Feature-Based Hardened Custom Firmware Matrix (`*-ODP-CF-*`) & 5N2 `EB 239` SSH Fix:**
  - Reorganized `5N`, `5N2`, and `5D` custom firmwares into clear feature-named folders (`IMMORTAL_PMU` no-SSH safe mode, `+SUPERCOMPATIBLE`, `+EXTRAS`) with mandatory Zero Phone-Home Hardening, UDP `4999` backdoor removal, full 17-LED control, and 60s Boot Cylon across all NAS tiers; fixed `5N2` JFFS2 `EB 239` SSH + `eth1` outer NIC and live-verified on physical `5N2`!
- [x] **Battery-Less 5D Dirty Power-Cut Proof (`features-and-quirks.md §6`) & `BFC-rmrh` mSATA Cache Proof (`msata-bfc-cache.md`):**
  - Live-verified battery-less mid-copy AC pull on Immortal-PMU `5D` (`0` PMU corruption, `38/38` baseline files `100%` SHA-256, live proof of `@ricotrevisan`'s PR #2/#3 `hibHdr` + 4/4 `J2IdentBlock` `B10C` CRCs, live torn `Zone 137` parity) and proved `BFC-rmrh` (`1,777` `runesa.vxe` symbols) never strands dirty user data on mSATA!
- [x] **Community PRs #5, #6 & #7 Merged (Credit: Rico Trevisan [`@ricotrevisan`](https://github.com/ricotrevisan) + GPT-6.3 Astra Council Review):**
  - **PR #5 (`HFS+/HFSX` & `exFAT` Decoding + CLI):** Fixed `exFAT` `ValidDataLength` zero-fill, supplementary-plane UTF-16LE emoji filenames, `ActiveFat` selection, `root_cluster` validation; fixed `HFS+/HFSX` `keyCompareType` (offset `37`), `fileMode` (offset `42`), Extents Overflow B-Tree ordering, extent bounds & `last_leaf` termination; fixed `cli.py` `inspect`/`mount` labels & stderr warnings (`+10` tests).
  - **PR #6 (`OpenBeyondRAID v1` RMW, Degraded Fallback & NBD Hardening):** Fixed allocated-block partial overwrites, multi-block rejection, short-read degraded reconstruction, and hardened `nbd_rw.py` (`fsync` ordering, `NBD_CMD_FLAG_NO_HOLE` CoW headroom, oversized write limits, lifecycle serialization, `+16` tests).
  - **PR #7 (`OpenBeyondRAID v1` `OBR1SB01` Durability & Atomic Relayout):** Added header+payload CRC32C (`OBR1SB01` with `OBR1SB00` backward compat), bay-order-independent split-brain detection, `PoolFencedError` live fencing, atomic single-generation `relayout_redundancy()`, exclusive cross-process member locking (`fcntl.flock` / `msvcrt.locking`), and positional unbuffered I/O (`+19` durability tests).
- [x] **Native DroboShare ("Sled") Web Dashboard Control, 1-Click `.tds` OTA Flasher & REA Binary Hardening Audit:**
  - Decoded DroboShare's complete binary `DRINETTM` v1 wire protocol (`UDP 5002` `flags=0x03` standalone bit, `TCP 5000` `0x1D73`-byte `ESAINFO` + `netesafake#<serial>`, `TCP 5001` `Login 0x07`, `GetConfigV2 0x0B`, `SetTime 0x11`, and 4-step `UpdateSledware 0x02` `.tds` OTA flasher!).
  - Shipped zero-dependency [`tools/droboshare_client.py`](tools/droboshare_client.py) (+ loopback mock-`sledd` unit tests) AND integrated native DroboShare auto-detection, live telemetry & 1-click `.tds` OTA flashing directly into [**OpenDrobo Web Dashboard**](dashboard/web/README.md) — completely eliminating any need for ancient Drobo Dashboard `1.6.8`!
  - Verified with **REA (`reverse-engineer-anything`)** that modern `DDService.exe` (`3.5.0`) completely removed binary Sled protocol support (and ships with `ASLR=disabled`, `DEP/NX=disabled`, `CFG=disabled` despite running as `SYSTEM`!), plus parsed `sledd` ELF hardening and `ufsd.ko` kernel module metadata.
- [x] **DroboShare Physical PCB Teardown, Brick-Risk Analysis & Universal DAS Custom `.tds` Firmwares:**
  - Photographed & silicon-identified Unit #1 ([`devices/droboshare/hardware-teardown.md`](devices/droboshare/hardware-teardown.md) — **Marvell `88F5182-A2 C500`**, **Hynix `64 MiB` DDR**, **Spansion `16 MiB` NOR**, **`CON5` populated UART0**, **`CON6` JTAG**, and **zero MSP430 PMU / zero 18650 battery** → immune to brownout self-bricking!).
  - Disassembled `usr/sbin/sledd` (`PNPManager::buildESAID` @ `0x00056410`) to locate the exact 4-byte `19b9:4d10` USB PID lock, upgraded [`tools/tds_pack.py`](tools/tds_pack.py) (`--enable-ssh`, `--harden`, `--universal-das`, pure-Python glibc `$1$` `md5_crypt`), and shipped ready-to-flash [`DS-ODP-CF-SSH+HARDENED.tds`](devices/droboshare/custom-firmware/DS-ODP-CF-SSH+HARDENED/README.md) & [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md)!
- [x] **Complete Stock Firmware Security Audits (`docs/stock-firmware-analysis/` & `docs/DroboDR/`):**
  - Published [**Telemetry & Phone-Home Audit**](docs/stock-firmware-analysis/telemetry-and-phone-home.md), [**Built-In Direct-to-SMTP Email Alerts RE**](docs/stock-firmware-analysis/email-alerts.md), [**Complete 52-App DroboApps Forensic Audit** (`nfs.tgz` Ring-0 RCE!)](docs/stock-firmware-analysis/drobo-companion-apps-and-drobolock.md), [**DroboDR (`rsyncd`) Full RE**](docs/DroboDR/README.md), [**Drobo B800fs `2.1.8` Static RE**](devices/drobo-b800fs/README.md), [**7-Model Legacy Firmware Dossier (17/17 total model coverage!)**](docs/stock-firmware-analysis/legacy-models-firmware-dossier.md), and [**DroboShare Full Static RE + `.tds` Packer**](devices/droboshare/reverse-engineering.md).
- [x] **Native `HFS+`/`HFSX` & `exFAT` Readers + `OpenBeyondRAID v1` Stage 4C/4D R/W NBD & 250-Cycle Chaos Suite:**
  - Shipped pure-Python [`hfsplus.py`](beyondraid/recovery/hfsplus.py) & [`exfat.py`](beyondraid/recovery/exfat.py), plus mountable R/W NBD server ([`nbd_rw.py`](beyondraid/open_beyondraid/nbd_rw.py)), crash-safe live `SDR ↔ DDR` relayout/rebuild/scrub, and 250-cycle sudden power-cut chaos suite ([`test_open_beyondraid_chaos.py`](beyondraid/tests/test_open_beyondraid_chaos.py)).
- [x] **Native macOS Support (Apple Silicon & Intel), Docker Web Dashboard & Android `v2.2` 5D LAN Relay Mode:**
  - Added [`beyondraid/recovery/macos_mount.py`](beyondraid/recovery/macos_mount.py) (`diskutil list -plist physical` + zero-driver strictly read-only Finder `mount_webdav -i -o rdonly`), 1-click [`recover_macos.command`](beyondraid/recovery/launchers/recover_macos.command) / [`recover_macos.sh`](beyondraid/recovery/launchers/recover_macos.sh), macOS Finder support in `cli.py` & [`drobo_5n_remote_mount.py`](tools/drobo_5n_remote_mount.py), [`dashboard/web/launch_macos.command`](dashboard/web/launch_macos.command), automated `macos-latest` CI & Apple Silicon `.app` Release builds ([`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`.github/workflows/release.yml`](.github/workflows/release.yml)), zero-pip-install [`dashboard/web/Dockerfile`](dashboard/web/Dockerfile) + [`docker-compose.yml`](dashboard/web/docker-compose.yml), and Android App **`v2.2` LAN Relay Mode** (`http://<PC_IP>:8085` for remote USB/TB Drobo 5D control!).
- [x] **Web Dashboard `v2.0`, Auto-Built Android `.apk` (`v2.2`), Standalone HDD Sector Healer, Lifetime Stats & NAS Kernel Kit:**
  - Upgraded [`dashboard/web/`](dashboard/web/README.md) (`v2.0` Fleet Switcher, DroboDR Generator, Lifetime Biography uploader), shipped automatic GitHub Actions Android `.apk` builds ([`.github/workflows/android-apk.yml`](.github/workflows/android-apk.yml), `v2.1` timeout fix!), [`hdd_sector_healer.py`](tools/hdd_sector_healer.py), [`drobo_lifetime_stats.py`](tools/drobo_lifetime_stats.py), and [`extract_nas_kernel_kit.py`](tools/extract_nas_kernel_kit.py).

---

## Hardware Rescue & "Immortal PMU" Breakthrough (`v1.53`–`v1.54`) ✅ 4-FOR-4 CLEAN SWEEP & WORLD-FIRST LIVE-VERIFIED

- [x] **4-for-4 Dead Motherboard Forensic Proof & Full Dashboard Resurrections (`5N #1`, `5N2 #1`, `5D #1`, `5N2 #2`):**
  - Discovered the true **1×4 `MSP430F2252` Spy-Bi-Wire (`SBW`) header + mandatory 2-pin Blue Isolation Jumper** across `5N`, `5N2`, and `5D` (correcting `J18` = Armada XP JTAG) and proved **`0/10,144` byte-identical `App_v122` PMU firmware** across all 3 models.
  - Dumped ALL FOUR dead boards strictly read-only via [`msp430_sbw_dump.py`](tools/msp430-pmu/msp430_sbw_dump.py), proving **4-for-4 (`100%`) identical `0xF32C = 0x0000` (`validateAppCRC`) + mid-write aborted `Info C` (`0x1040`)** (`0 / 6,110` Failsafe byte diffs across `5N #1`, `5N2 #1`, and `5N2 #2`!) AND catching stock `App_v122` self-re-corrupting `7` fresh bytes live on `5N2 #1` without an 18650!
  - Built hands-free countdown flasher [`msp430_sbw_flash.py`](tools/msp430-pmu/msp430_sbw_flash.py) (`--delay 10`, audible beeps, speed cycling, strict Info A protection) and revived **`Drobo 5N #1`**, **`Drobo 5N2 #1`**, **`Drobo 5D #1`**, AND **`Drobo 5N2 #2` (`DRA171402300425`)** back into official Drobo Dashboard!
  - Cataloged OEM internal battery packs across 5N/5D/5N2 (`668-00008-001`/`668-00009-001` Panasonic `CGR18650 CH` & Samsung `INR18650-20Q`) and DroboPro (`55-002011-01` `7500 mAh` 3-cell) in [`devices/pmu/oem-batteries.md`](devices/pmu/oem-batteries.md).
- [x] **WORLD FIRST — Live-Verified No-Solder OpenDrobo "Immortal PMU" (`App_Immortal_v123`) `.tdf` Software Updates Across ALL 4 Boards / 3 Models (`5N 4.2.1`, `5N2 4.2.2` ×2, `5D 4.2.3`):**
  - Created family-scoped PMU hub [`devices/pmu/armada-xp-msp430f2252/`](devices/pmu/armada-xp-msp430f2252/README.md), customizable 4-layer [`build_immortal_pmu.py`](tools/msp430-pmu/build_immortal_pmu.py) + [`patch_tdf_immortal_pmu.py`](tools/msp430-pmu/patch_tdf_immortal_pmu.py) (`5/5` unit tests PASS, permanently blocking `4.3.0`/`4.3.1`), fixed the live-caught `0xC7C2` UART `'V'` immediate (`0x7A→0x7B`), proved **automatic 10-second PMU immunization via a borrowed pre-patched DOM** on `5N2 #2`, and **live-verified no-solder Dashboard `.tdf` installation across physical `5N`, `5N2` (×2), and `5D` units** (`devices/drobo-{5n,5n2,5d}/pmu/`)!
- [x] **Phase 4 Stage 4B Spec + Stage 4C Reference Prototype (`OpenBeyondRAID v1` / `OBR1`) & Emulation Feasibility Study:**
  - Published [`docs/beyondraid/open-beyondraid-v1-spec.md`](docs/beyondraid/open-beyondraid-v1-spec.md), implemented zero-dependency clean-room [`beyondraid/open_beyondraid/`](beyondraid/open_beyondraid/README.md) (`CRC32C` + `GF(2^8)` Reed-Solomon `P+Q` + A/B CoW superblocks + silent bit-rot self-healing + `TRIM` + online `add_disk()`, `5/5` unit tests PASS), and published [`docs/research/emulation-feasibility.md`](docs/research/emulation-feasibility.md).

---

## Phase 1 — Repository Cleanup, Forensic Audit & Verified Docs ✅ COMPLETE

- [x] Audited all source material, historical notes, firmware archives, and live Drobo disk dumps.
- [x] Quarantined early untested exploratory notes out of public Git (`archive/`).
- [x] Organized the repository cleanly into device-independent core (`beyondraid/`, `tools/`, `docs/`) vs. per-device/per-firmware hubs (`devices/drobo-5n/`, `devices/drobo-5d/`, `devices/drobo-pro/`).
- [x] Built automated pre-release hygiene checks (GPL-3.0 license check, internal markdown link checker, GitHub MathJax regression tests, 100 MB file-size gate, and PII/local-path scanner).

---

## Phase 2 — BeyondRAID Reverse Engineering & Drobo 5N Data Recovery ✅ CORE COMPLETE

### Step 2.1 — Firmware Unpacking & Symbol/Disassembly Tooling
- [x] Built stdlib-only `.tdf` (`TDIH`) unpacker & CRC verifier ([`tools/tdf_unpack.py`](tools/tdf_unpack.py)) — unpacked and verified **20/20 segments IEEE CRC-32 OK** across Drobo 5N firmwares `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, and `4.3.1` under `devices/drobo-5n/firmware/`.
- [x] Built ARM32 ELF symbol dumper ([`tools/dump_elf_symbols.py`](tools/dump_elf_symbols.py)) and annotated ARM32 disassembler ([`tools/disasm_arm32.py`](tools/disasm_arm32.py)) — exported all **10,573 symbols** from 5N `4.2.1` `runesa.vxe` (and `4.3.1`), plus **27,921 symbols** from 5N `4.2.1` `vxWorks`.

### Step 2.2 — On-Disk Format & Parity Math Reverse Engineering
- [x] Proved and documented **LBA 0 / LBA 8 `DIS v19`** (all 4 CRCs), **LBA 1152 & Mid-Disk Backup `RMMD`** (CRC + per-disk `padding_sectors` at `+0x78`), **3-way `ZoneManager` `ZoneTabl` (`ZIS` + 456 B `ZoneTableEntry[]`)**, **Zone 0 `InfoTabl` (`Z0IT`) & `CATLooku` (`CLT`)**, **7-byte `CATEntry`** (18-bit ZoneNum + 18-bit Cluster), and exact striping/parity formulas across all 30 `RedundancyType` enums ([`docs/beyondraid/on-disk-format.md`](docs/beyondraid/on-disk-format.md), [`docs/beyondraid/algorithms-and-math.md`](docs/beyondraid/algorithms-and-math.md)).
- [x] Disassembled `DataWindow::buildXOR2DWindows` (`0x0045AFAC`) and `ZoneManager::RecoverDRStripeBlockWithData` (`0x004F03B0`) to prove and implement the full generic **Row-Diagonal Parity (RDP) 2-disk `Q` solver** for all 5 widths (`DRStripe4/5/6/8/10`, including leading zero-padding on `DRStripe5`/`DRStripe10`).

### Step 2.3 — Open-Source Recovery CLI, Desktop GUI & Drobo 5N Full 1–5 Bay Validation
- [x] Built zero-dependency hardware-free read-only recovery CLI & library ([`beyondraid/recovery/`](beyondraid/recovery/)) with native cross-platform GPT + `ext4` browser/extractor, `scan` (`Pack UUID` auto-grouping), and Windows parallel raw disk dumper ([`tools/dump_drobo_disks.py`](tools/dump_drobo_disks.py)).
- [x] **Drobo 5N (`FW 4.2.1`, `ext4`) — 100% Hardware-Verified Across ALL 1–5 Bay SDR & DDR Configurations** (see [**`devices/testing-tracker.md`**](devices/testing-tracker.md) for every individual dump & proof):
  - **1-Bay Critical (`SelfMirrored`)** & **2-Bay SDR (`Mirrored`)** — auto-separated mixed mystery dump via `Pack UUID`; `38/38` files (`3.88 GiB`) 100% SHA-256 healthy + either single survivor.
  - **3-Bay SDR (`Mirrored` + `HStripe3`)** — both Known-Truth (`27/27`, `1.25 GiB`) and Blind Real-World Media (`11/11`, `2.63 GiB`) 100% SHA-256 healthy + dropping every HDD.
  - **3-Bay DDR (`Mirrored3`)** — `191/191` zones `Mirrored3`; `38/38` files 100% SHA-256 from **any single surviving disk** (2-disk failure!).
  - **4-Bay SDR (`MStripe4` + `HStripe4`)** — `38/38` files 100% SHA-256 across all 5/5 runs.
  - **4-Bay DDR (`DRStripe4` `P+Q` RDP + `Mirrored3`)** — `38/38` files 100% SHA-256 across **all 11/11 runs** (including all 6 double-disk failure pairs!).
  - **5-Bay DDR (`DRStripe5` `12 KiB` `P+Q` RDP + `Mirrored3`)** — `38/38` files 100% SHA-256 across **all 16/16 runs** (including all 10 double-disk failure pairs!).
  - **5-Bay SDR Mixed-Zone (`HStripe5` + `DRStripe5` + `MStripe4` + `Mirrored3`)** — `38/38` files 100% SHA-256 across all 6/6 runs.
- [x] Shipped initial `v0.1`, `v1.1`, and `v1.2` GitHub releases (`Acbace25/OpenDroboProject`).

### Step 2.5A — Partial/Damaged Metadata Resilience & Bad-Sector Recovery *(Contributed by `@ricotrevisan`, [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2))* ✅ COMPLETE
- [x] **Primary & Backup `RMMD` Generation Selection (`--rmmd-source auto|primary|backup`):** Probes both Primary and Backup `RMMD` copies and selects the highest-generation (`sequence`) CRC-valid copy, verified against Drobo 5N `4.2.1` `runesa.vxe` `RegionManager::ReadRMMD` (`0x001b51f8`, logs at `0x001b5c58`/`0x001b5e74`).
- [x] **`ZoneTabl` (`ZIS`) Fallback, Peer Healing & Downstream Rollback (`--force-zis-seq`, `--backup-zonetable`):** Discovers all `ZoneTabl` replicas, heals damaged sectors across same-sequence peer replicas (with overlap consensus & conflict exclusion), and automatically rolls back to the next valid replica if Zone 0 or `CATLooku` CRC fails.
- [x] **Dying-HDD & Bad-Sector Reconstruction (`--ddrescue-map LD=PATH`, `--tolerate-read-errors`):** Parses GNU `ddrescue` mapfiles, handles live `OSError` / `DiskReadError` with runtime bad-sector caching, performs sector-boundary splitting + sub-block partial-cell `DRStripe` RDP reconstruction, auto-escalates `512 B` raw reads to `4Kn` on `EINVAL`, keeps Zone 0/CAT metadata strict, reports `[INCONCLUSIVE]` / `[READ-ERR]` in `verify-parity`, and ships **22 offline unit tests** (`beyondraid/tests/test_metadata_resilience.py`)!

### Step 2.5B — `J1`/`J2` Write-Journal Inspection & Read-Only Replay Overlay *(Contributed by `@ricotrevisan`, [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3))* ✅ COMPLETE
- [x] **`hibHdr`, `J1`/`J1TAGS` & `J2` ARM32 Firmware Specification & Strictly Read-Only Overlay:** Disassembled & verified `/bd0/hibHdr` (validated byte-for-byte against live 5N `hibHdr`), `J1`/`J1TAGS` logical host-LBA write journal (`J1Replay::writeTag` pre-`TI0Z-MA` space, UNMAP/UUID guards), and `J2` physical-sector journal (LBA `512` `B10C` Ident Block + 64-bit `atomicSetID` cross-disk forward repair) across **5N `4.2.1` & 5D `4.2.3`** — implemented in [`beyondraid/recovery/journal.py`](beyondraid/recovery/journal.py) with `inspect-journal`, opt-in `--hib-dir` / `--j2` / `--j1-tags` / `--j1-data` overlays, [`docs/beyondraid/journals-and-hibernation.md`](docs/beyondraid/journals-and-hibernation.md), and **9 comprehensive offline unit tests** (`beyondraid/tests/test_journals.py`).

### Stage 4A Linux NBD Launcher Hardening *(Contributed by `@ricotrevisan`, [PR #4](https://github.com/Acbace25/OpenDroboProject/pull/4))* ✅ COMPLETE
- [x] **Production-Hardened `recover_linux.sh` + 19 Offline Unit Tests:** Added free `/dev/nbdX` auto-selection, PID-verified TCP readiness probing, `setsid` + `trap '' INT` process-group isolation (so `Ctrl+C` never kills a backing NBD server while mounted), ownership-safe fail-closed `findmnt` / `/proc/self/mountinfo` / sysfs `holders` cleanup, and **19 strictly offline mock-shim unit tests** (`beyondraid/tests/test_linux_launcher.py`).

---

## Phase 3 — Drobo 5D Recovery, Desktop GUI & Cross-Model Baselines (Completed Milestones)

- [x] **Drobo 5D Firmware & Architecture Baseline (`devices/drobo-5d/`):** Archived & verified all 6 official `.tdf` releases (`3.2.2`–`4.2.3` + 9 release-note PDFs), extracted `4.2.3` unstripped `vxWorks` (`29,564` symbols) & ROMFS `runesa.vxe` (`10,611` symbols), decoded all 8 modern ARM32 `DiskPackManager::understandLayout()` whitelists, and documented official cross-chassis migration charts ([`docs/beyondraid/cross-chassis-and-migration.md`](docs/beyondraid/cross-chassis-and-migration.md)).
- [x] **Native Read-Only `NTFS`, `TI0Z-MA` Alignment & Desktop Recovery GUI:** Built zero-dependency `NTFS` parser ([`beyondraid/recovery/ntfs.py`](beyondraid/recovery/ntfs.py)) for `64 TiB` thin LUNs (`4–128 KiB` clusters, `$ATTRIBUTE_LIST`, auto-skipping Windows MSR), discovered & implemented Zone 0 **`TI0Z-MA` (`AlignmentManager`, `"AM-ODS"` v2 `+6s`/`+8s`)** LBA translation, and built the cross-platform `tkinter` **Desktop Recovery GUI** (`python -m beyondraid.recovery gui`).
- [x] **Live Drobo 5D Mixed-Size (`500 GB + 500 GB + 1 TB + 2 TB` + 250 GB mSATA) SDR & DDR `NTFS` Validation:**
  - **3-HDD SDR (`ZIS seq=147`):** `126 × Mirrored` (`1 TB + 2 TB`) + `6 × HStripe3` (`500 GB + 1 TB + 2 TB`) — `38/38` files (`3.88 GiB`), **100% SHA-256 across 4/4 runs** (`69–289 MiB/s`).
  - **3-HDD DDR (`ZIS seq=693`):** `135/135 × Mirrored3` — `38/38` files (`3.88 GiB`), **100% SHA-256 across 7/7 runs**, including **all 3 double-disk failures** (single surviving drive!) at `145–343 MiB/s`.
  - **4-HDD DDR + mSATA Cache (`ZIS seq=725`):** `128 × Mirrored3` + `7 × DRStripe4` (`P+Q` RDP `16 KiB` across `LD #[0, 1, 2, 4]`) + `LD #3` `250 GB` mSATA Cache SSD — `38/38` files (`3.88 GiB`), **100% SHA-256 across ALL 11/11 runs** (healthy + all 4 single drops + **all 6 double-disk failure pairs**, `123–257 MiB/s`, `0` warnings)!
  - **5-HDD DDR + mSATA Cache + Live Battery AC Power Cut & Bad-Sector Disk (`ZIS seq=760`):** `128 × Mirrored3` + **`12 × DRStripe5` (`12 KiB` RDP across `500×3 + 1 TB + 2 TB`)** — `38/38` files (`3.88 GiB`), **100% SHA-256 across ALL 16/16 runs** (`79–335 MiB/s`, `0` warnings), PLUS proved live 90-second 14-yr 18650 battery DRAM/cache flush (`2/2` completed `.mp4`s `1.55 GiB` intact) & live bad-sector drive resilience!
  - **Stage 4A Live Windows Plug-and-Play Caddy Mount (`R:\`) Verified on Live Hardware!** Confirmed mounting plugged-in BeyondRAID drives straight into Windows File Explorer strictly read-only via UAC split-token `schtasks /IT` + `SHChangeNotify` + `WebClient` auto-start + Win32 WebDAV attributes!
- [x] **Drobo 5D Complete Physical Teardown, Silicon Verification & Internal eUSB DOM Backup:**
  - Published photo-illustrated 28-step disassembly + 6 silicon close-up guide ([`devices/drobo-5d/teardown-guide.md`](devices/drobo-5d/teardown-guide.md)), physically confirming **TI `MSP430F2252` PMU (`U30`)**, `200-00038-005` mainboard, `4 × SK Hynix H5TQ2G63FFR-H9C` (`1 GB` DDR3), `PLX USB3380`, removable **Intel `DSL3510L`** Thunderbolt card (`100-00052-003 Rev 1.0`), `IDT 9DB403DGLF`, and shared **`Bumblebee & Shockwave BP V4.0`** SATA backplane.
  - Backed up & documented the unencrypted `982 MiB` FAT16 **Apacer `AP-UM001GR31CG-2MSNRT` (`1005:b155`)** internal eUSB DOM ([`devices/drobo-5d/dom/README.md`](devices/drobo-5d/dom/README.md)) including live `crashlog-20261202-2132` 46-second 18650 `tHibernate` DRAM-to-eUSB proof — unlocking safe **Drobo 5D Custom `.tdf` Firmware**!
- [x] **Drobo 5D mSATA Cache SSD 4K-Aligned `DIS` Discovery (`LBA 8`):** Discovered live that Drobo 5D places the mSATA cache SSD's `DIS` (`flags=0x02000000`, `padding_sectors=64`) at **LBA 8 (`0x1000`)** while leaving any prior MBR/GPT at LBAs 0..2 untouched; upgraded `DisHeader.parse_from_stream()` across `pack.py`, `cli.py`, `gui.py`, and `tools/dump_drobo_disks.py` (+ offline unit test).
- [x] **Complete 17-Model Firmware & Hardware Matrix:** Verified unsigned `TDIH` `imageKey = 0x18812005` across **17/17 Drobo models** (ARMv7, PowerPC, MIPS64 + DroboShare `.tds` `DSIH` v1) in [`devices/all-models-hardware-matrix.md`](devices/all-models-hardware-matrix.md).

---

## Phase 4 (Stage 4A) & Automated CI/Release Engineering ✅ COMPLETE

- [x] **Stage 4A — Read-Only Virtual Drive Mounting & Live External Caddy Recovery ([`beyondraid/recovery/launchers/`](beyondraid/recovery/launchers/README.md)):**
  - Built cross-platform strictly read-only physical caddy scanner ([`live_disks.py`](beyondraid/recovery/live_disks.py)) supporting Windows (`\\.\PhysicalDriveN`, 4Kn-safe aligned raw reads in `pack.py`), Linux (`/dev/sd*`, `/dev/nvme*`), and macOS (`/dev/rdisk*`) with automatic `LBA 0`/`LBA 8` `DIS` detection and `Pack UUID` grouping.
  - Built pure-Python RFC-compliant **Read-Only NBD Virtual Block Server** ([`nbd.py`](beyondraid/recovery/nbd.py), `NBD_OPT_GO`, `NBD_FLAG_READ_ONLY`, strictly rejecting writes/trims with `NBD_EPERM`) for native Linux `/dev/nbd0` (`ext4`/`NTFS`/`HFS+`/`exFAT`) and Windows `wnbd-client` mounting.
  - Built pure-Python zero-driver **Read-Only WebDAV Virtual Drive Server** ([`webdav_mount.py`](beyondraid/recovery/webdav_mount.py), `PROPFIND`, `Range: 206`, strictly rejecting write verbs with `403`) so Windows File Explorer mounts both **Drobo 5N (`ext4`) AND Drobo 5D (`NTFS`)** packs as a native read-only drive letter (`R:\`) with zero third-party drivers!
  - Integrated `live-scan` & `mount` into CLI (`cli.py`), added **Scan Plugged-In Caddy (Live)** + **Mount Virtual Drive (4A)** buttons to Desktop GUI (`gui.py`), shipped plug-and-play launchers (`recover_windows.bat`, `recover_linux.sh`), and verified with offline unit tests (`beyondraid/tests/test_virtual_mount.py`).
- [x] **GitHub Actions CI & Standalone Release Binary Workflows (`.github/workflows/`):**
  - Added `.github/workflows/ci.yml` running all BeyondRAID, Stage 4A, TDF/Dashboard, and GitHub MathJax unit tests + `tools/ci_audit.py` across **Ubuntu & Windows** (`Python 3.11` & `3.13`) on every push & PR.
  - Added `.github/workflows/release.yml` to automatically build & attach standalone Windows `.exe` (`OpenDrobo-Recovery-GUI-win64.exe`, `OpenDrobo-Web-Dashboard-win64.exe`) and Linux (`opendrobo-recovery-linux-x64`) binaries on every version tag `v*`!

---

## Phase 5 — Custom Firmware (`v1`/`v2`/`v3`), Hardware RE & OpenDrobo Dashboards (Completed Milestones)

- [x] **Unsigned `.tdf` Repacker (`tools/tdf_pack.py`):** Proved `flashCheckSignature` (`imageKey = 0x18812005`, zero RSA/ECDSA), achieved byte-for-byte SHA-256 round-trip across 5N (`3.1.1`–`4.3.1`) and 5D (`4.1.3`–`4.2.3`), and added permanent safety blocks against U-Boot overwrites and pulled/bad `4.3.0`/`4.3.1` firmware.
- [x] **Drobo 5N Hardware, LEDs, I²C, DOM & MSP430 PMU Reverse Engineering:**
  - Mapped all 17 front-panel LEDs (`TWSI1 0x20` active-LOW 5 bays, `TWSI0 0x21` active-HIGH 10 blue LEDs, `GPIO 26/28/35` Activity/Power), `TWSI0 0x50` 2-byte SEEPROM, `GPIO 40/56/65/66`, and full MSP430 UART2 protocol (`S\n` hardware power-off) ([`leds-and-i2c.md`](devices/drobo-5n/leds-and-i2c.md), [`pmu-msp430-protocol.md`](devices/drobo-5n/pmu-msp430-protocol.md)).
  - Disassembled `PMU_Full_v307a.srec` + `4.2.1` `vxWorks` to prove the classic **dead-battery Drobo 5N brick root cause** (AC impedance masking + zero-`SVSCTL` brownout flash corruption → `Failsafe_v3` `P4.6` fast-blink lockup) ([`pmu-battery-and-death-analysis.md`](devices/drobo-5n/pmu-battery-and-death-analysis.md)).
  - Reverse-engineered every internal eUSB DOM file ([`devices/drobo-5n/dom/README.md`](devices/drobo-5n/dom/README.md)) and decoded all 52 DroboApps, 104 LAN `<CmdID>` values, 21 SCSI Mode Page `0x3A` subpages, and 29 `ESA_SYSOPID` ops ([`droboapps-and-dashboard-catalog.md`](docs/protocols/droboapps-and-dashboard-catalog.md)).
- [x] **LIVE-HARDWARE VERIFIED Custom Drobo 5N `.tdf` Firmware (`v1`, `v2`, and `v3 Hardened`):**
  - **[`v1`](devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/README.md):** World-first live flash via official Drobo Dashboard — 1-byte `CmdID 51` unlock exposing all 276 VxWorks commands over Ethernet.
  - **[`v2`](devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md):** Live-verified all 17 front-panel LEDs over LAN (incl. 34-byte `VXI2` `GPIO 26` Activity LED patch), persistent Dropbear Admin SSH (JFFS2 `EB #239`), and `/usr/local/bin/vxsh`.
  - **[`v3 Hardened`](devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐:** **Live-verified on our physical Drobo 5N (`4.2.1`)** — standalone 60-second boot-time Speed-5 Cylon @ full brightness (`ledLevel 64`, monotonic `/proc/uptime`), zero dead-company phone-home hardening, stock UDP `4999` backdoor removal, built-in UPS auto-shutdown (`/usr/local/bin/drobo-poweroff` + Ping Watchdog), `[v3]` LAN identification tag, persistent `/var/opendrobo/rc.local`, and [`MODDING-GUIDE.md`](devices/drobo-5n/custom-firmware/MODDING-GUIDE.md).
- [x] **OpenDrobo Web Dashboard & Native Android App (`dashboard/`):**
  - Zero-dependency 6-tab self-hosted Web Dashboard verified live on **BOTH Drobo 5N (LAN)** and **Drobo 5D (USB 3.0 / Thunderbolt SCSI Mode Page `0x3A` + `0xEA` SysOps)**, with automatic Stock vs Custom `v1`/`v2`/`v3` feature gating, 17-LED Studio (`5x` turbo), BeyondRAID Array & Cross-Chassis Inspector, 17-Device Auto-Selecting `.tdf` Verifier & Offline `v1`/`v2`/`v3` Builder, and full side-by-side compatibility with official Drobo Dashboard.
  - Standalone native Kotlin/Jetpack Compose **Android App** (`dashboard/android/`) talking directly over Wi-Fi to Drobo 5N with Stock/`v1`/`v2`/`v3` gating.
- [x] **Dedicated LED Controller & Unified Tools CLI Wiki:** Shipped [`tools/drobo5n-leds/`](tools/drobo5n-leds/README.md) (`apeshit` 6-act show, 14 presets, interactive `drobo5n_menu.py`) and [`tools/CLI-REFERENCE.md`](tools/CLI-REFERENCE.md).
