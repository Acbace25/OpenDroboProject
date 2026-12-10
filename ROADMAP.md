# OpenDroboProject Roadmap (Active & Upcoming To-Do)

Forward-looking roadmap for **`Acbace25/OpenDroboProject`**. Because major milestones across Phases 1, 2, 3, and 5 are already **completed and live-hardware verified**, all finished work has been archived so this page stays laser-focused on **what we are building and testing next**.

- ✅ **Already Completed Milestones:** See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md)
- 📋 **Per-Device Dumps, Proof & Next-Dump Checklist:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)

---

## ✅ Just Completed — 4-for-4 Dead Motherboard Rescue Clean Sweep & "Immortal PMU" Fix!

> **4-FOR-4 CLEAN SWEEP (`2026-12-06`–`2026-12-08`):** ALL FOUR dead Drobo motherboards on Acbace25's bench (**`Drobo 5N #1`**, **`Drobo 5N2 #1`**, **`Drobo 5D #1`**, and **`Drobo 5N2 #2`** `DRA171402300425`) have been forensically dumped (**4-for-4 `0xF32C = 0x0000` + aborted `Info C`!**), resurrected back into official Drobo Dashboard, AND live-immunized with **OpenDrobo Immortal PMU (`App_Immortal_v123`)**! Also cataloged all OEM internal battery packs ([`devices/pmu/oem-batteries.md`](devices/pmu/oem-batteries.md)). See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md) & [**`devices/pmu/`**](devices/pmu/README.md).

### 🔥 Active Bench Focus — `B800fs` Live Teardown, `DroboShare` Live Bench & Native `5N/5N2` NTFS Module
- [x] **Phase 2.5 Live Battery-Less Dirty Power-Cut Capture on Immortal-PMU `Drobo 5D` ✅ COMPLETED (`2026-12-08`!):**
  - Pulled 12 V mid-copy WITH NO 18650 BATTERY on our Immortal-PMU `5D` (`4.2.3`) → **ZERO PMU corruption!** Verified `38/38` baseline `Recovery_Test` files `100%` SHA-256 (healthy & Disk-2 dropped), `1,354.8 MiB` `Space Engineers` video flushed intact, `4/4` `J2IdentBlock` (`B10C`) CRCs verified, `hibHdr` `flags=0` confirmed `tHibernate` never fires without a battery, and caught **live torn `HSTRIPE3` XOR parity (`20/24`) in active `Zone 137`**! Full report in [`docs/beyondraid/features-and-quirks.md`](docs/beyondraid/features-and-quirks.md).
- [x] **Live Bench-Test "SuperCompatible" Cross-Model `.tdf` Firmware (`5N` ↔ `5N2` ↔ `5D`) ✅ COMPLETED (`6/6` LIVE-PROVEN `2026-12-10`!) + Expanded to 10 Models!**
  - Live-verified all 6 cross-model pairs (`5D → 5N`, `5N2 → 5D`, `5N2 → 5N`, `5N → 5N2 → 5N` preserving `2/18`, `5D → 5N2`, plus non-SuperCompatible rejection control!). Extended [`tools/patch_supercompatible.py`](tools/patch_supercompatible.py) and [`tools/msp430-pmu/patch_tdf_immortal_pmu.py`](tools/msp430-pmu/patch_tdf_immortal_pmu.py) across **all 10 TI MSP430 modern ARM32 models** (`5N`, `5N2`, `5D`, `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810n`, `B810i`)!
- [x] **Drobo 5N2 (`4.2.2`) Live Validation + EB `239` SSH + Hardened `*-ODP-CF-*` Firmwares ✅ COMPLETED (`2026-12-10`!):**
  - Live-verified `5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf` (Boot Cylon, Dropbear SSH, `vxsh`, null-routed telemetry, `eth1` outer NIC, 5N `2/18` SMB + 5D `NTFS` `R:\` Explorer mount!).
- [ ] **Live Bench-Test Acbace25's 2× `DroboShare` Units & `Drobo B800fs` (`Fugitoid`) 8-Bay Hardware:**
  - Static RE is **100% COMPLETE** for both [`devices/droboshare/`](devices/droboshare/reverse-engineering.md) and [`devices/drobo-b800fs/`](devices/drobo-b800fs/README.md)! Next: physical teardowns, PCB photos, UART captures, and live 6–8 bay B800fs BeyondRAID validation!

---

## Phase 2.5 — Unclean Shutdown & Dirty Cache Recovery (Next Core Recovery Upgrade)

Right now our recovery engine achieves **100% SHA-256 recovery** on cleanly shut-down packs (even with 1–2 missing drives). Note that during our live Drobo 5D AC power-cut test, the 5D's **14-year-old 18650 battery worked** and stayed up ~90 seconds (`tHibernate` flushed DRAM/journals cleanly), so **BeyondRAID's shutdown was still clean** (only the Windows host copy of the 3rd `.mp4` was truncated mid-stream). Real-world dead Drobos with flat batteries can die **before** flushing — leaving dirty `J1`/`J2` journals or uncommitted `BFC-rmrh` mSATA cache blocks:

- [x] **Partial/Damaged Metadata Resilience & Bad-Sector Recovery ✅ COMPLETE! *(Contributed by `@ricotrevisan` in [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2)!)*:**
  - Implemented Primary/Backup `RMMD` probing + generation-number selection (`--rmmd-source auto|primary|backup`, matching `RegionManager::ReadRMMD` @ `0x001b51f8`), `--force-zis-seq`, `--backup-zonetable`, same-sequence `ZoneTabl` sector-level peer healing, automatic downstream Zone 0 / `CATLooku` CRC fallback, GNU `ddrescue` mapfiles (`--ddrescue-map LD=PATH`), sub-block `DRStripe` RDP bad-sector reconstruction, `512 B` → `4Kn` raw read auto-escalation, and `--tolerate-read-errors` (`22` new offline unit tests in `beyondraid/tests/test_metadata_resilience.py`!).
- [x] **`J1` / `J2` Write-Journal Inspection & Read-Only Replay Overlay ✅ DISASSEMBLY-PROVEN & IMPLEMENTED! *(Contributed by `@ricotrevisan` in [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3)!)*:**
  - Reverse-engineered `/bd0/hibHdr`, `J1`/`J1TAGS` host write journal (pre-`TI0Z-MA` alignment space), and `J2` physical sector journal (LBA `512` `B10C` Ident Block + 64-bit `atomicSetID` cross-disk forward repair) across **Drobo 5N `4.2.1` & 5D `4.2.3`**, verified byte-for-byte against live 5N `hibHdr`, added `inspect-journal` + opt-in `--hib-dir` / `--j2` / `--j1-tags` / `--j1-data` read-only overlays, [`docs/beyondraid/journals-and-hibernation.md`](docs/beyondraid/journals-and-hibernation.md), and `9` unit tests! *(Live dirty power-cut DOM capture cross-validation remains `TBD` once our brownout-proof PMU patch is ready.)*
- [x] **mSATA Accelerator Cache (`BFC-rmrh` / `BFC-Z0IT`) Deep Analysis ✅ COMPLETED (`2026-12-10`!):**
  - Reverse-engineered all `1,777` `BFC`/`HardCache` symbols in `runesa.vxe` ([`docs/beyondraid/msata-bfc-cache.md`](docs/beyondraid/msata-bfc-cache.md)): proved `BFC` is strictly a clean read-accelerating / write-invalidated cache (dirty user data is NEVER exclusively stranded on the mSATA SSD!), explaining why removing a dead mSATA SSD or skipping `is_cache_ssd` in offline recovery never loses data!

---

## Phase 3 — Multi-Device Completion, Teardowns & Universal Mounting

### Drobo 5D ("Bumblebee" — 5/5-Bay Recovery, Teardown & DOM Done; Custom FW `v3` Paused Pending PMU Rescue)
- [x] **Full 5/5-Bay Mixed-Size Recovery (`38/38` live runs, 100% SHA-256) ✅ COMPLETE!** *(Includes `DRStripe5` `12 KiB`, `LBA 8` mSATA `DIS`, `TI0Z-MA`, live 90s 18650 power-cut flush, and bad-sector HDD resilience!)*
- [x] **Physical Teardown, 34 PCB/Silicon Photos & `982 MiB` Apacer eUSB DOM Backup ✅ COMPLETE!** *(See [`teardown-guide.md`](devices/drobo-5d/teardown-guide.md), [`dom/README.md`](devices/drobo-5d/dom/README.md) & [`hardware-recovery/README.md`](devices/drobo-5d/hardware-recovery/README.md): physically verified `TI MSP430F2252` PMU + **1×4 `SBW` header & Blue Isolation Jumper** (`J18` confirmed Armada XP JTAG), `PLX USB3380`, `Intel DSL3510L`, `1 GB` SK Hynix DDR3, shared `Bumblebee & Shockwave BP V4.0` backplane, live 46s `tHibernate` 18650 proof, and `0/10,304` byte-identical `App_v122` PMU firmware vs. 5N & 5N2!)*
- [ ] **⏸️ PAUSED — Drobo 5D Custom Firmware `v3` Rewrite & UART0 Live Test:** *(See real-life post-mortem in [`custom-firmware/v3/README.md`](devices/drobo-5d/custom-firmware/5D-ODP-CF-LED_SHOW_PAUSED/README.md): initial `v3` crashed on VxWorks RTP `0xCF101000` relocation and crash-reboots with the 18650 removed triggered MSP430 Failsafe lockup.)* Resume ONLY after: (1) `TI MSP-FET430UIF` revives the 5D board, (2) we wire UART0 serial console for live boot monitoring, and (3) `tODShow` is rewritten with pure PC-relative addressing! *(⚠️ **NEVER** pull AC power on a battery-removed Drobo until the brownout-proof "Immortal PMU" patch is flashed!)*

### Drobo 5N ("Shockwave" — Teardown Documentation)
- [ ] **Drobo 5N Teardown Guide & High-Res PCB Photography (`devices/drobo-5n/photos/`):**
  - Document a full step-by-step disassembly, internal battery replacement, and DOM-access photo guide matching the Drobo 5D teardown standard (highlighting `JP3`/`J3` UART, MSP430 Spy-Bi-Wire pads, `TWSI` expanders, and the removable Apacer eUSB DOM).

### Drobo B800fs / ProFS ("Fugitoid", 8-Bay NAS — Owned by Acbace25, Static RE Complete!)
- [x] **Firmware & Architecture Baseline (`devices/drobo-b800fs/README.md`) ✅ COMPLETED (`2026-12-10`!):**
  - Unpacked and analyzed `FW 2.1.8` (`Drobo-B800fs-Firmware-2.1.8.tdz` → `release.Fugitoid.tdf`, `MV78200` `Linux 2.6.22.18` + `VxWorks 5.5`, `21 MiB` JFFS2 `LXFS` with built-in Dropbear SSH, `DroboSync` `rsync` daemon, dual-GbE `bond0`, zero Google Analytics telemetry, and legacy `0xE000..0xF4F7` MSP430 PMU).
- [ ] **Live 8-Bay BeyondRAID Validation & Teardown:**
  - Capture and verify 6- to 8-bay stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`, and `PQStripe*` Reed-Solomon `Q` if emitted!), test Stage 4A plug-and-play caddy recovery, complete full teardown/PCB photos, and build custom hardened B800fs `.tdf` firmware!

### Additional Filesystems & Community Expansion
- [x] **Native Zero-Dependency Read-Only `HFS+` (`HFSX`) & `exFAT` Readers ✅ COMPLETED (`2026-12-10`!):**
  - Implemented [`beyondraid/recovery/hfsplus.py`](beyondraid/recovery/hfsplus.py) (HFS+/HFSX Volume Header, Catalog B-Tree, Extents Overflow B-Tree >8 extents, UTF-16BE) and [`beyondraid/recovery/exfat.py`](beyondraid/recovery/exfat.py) (`EXFAT   ` VBR, `NoFatChain` + FAT cluster chains, UTF-16LE), wired cleanly into CLI, GUI, `ReadOnlyWebDavServer` (`R:\`), and `tools/drobo_5n_remote_mount.py`, with full synthetic unit tests in [`beyondraid/tests/test_hfsplus_exfat.py`](beyondraid/tests/test_hfsplus_exfat.py)!

### Community Device Expansion (All 17 Models)
- [ ] Collect & validate community disk-pack metadata (`DIS` + `RMMD` + `ZoneTabl` headers) and hardware photos for **`5N2`, `5D3`, `5C`, `8D`, `B810n`, `B810i`, `Mini`, `Gen3`, `FS`, `B800fs`, `B800i`, `Drobo S`, `Gen2`, and `B1200i`**.

---

## Phase 4 — Clean-Room Open-Source BeyondRAID Engine (`beyondraid/engine/`)

> **Feasibility Reality Check:** Building a clean-room open-source storage engine inspired by BeyondRAID (mixed drive sizes + live single/dual redundancy switching + plug-and-play expansion) is **genuinely achievable in staged milestones**, NOT a pipe dream — because we have already built and hardware-verified the **entire read/degraded-parity/tiering math** (`beyondraid/recovery/`). The hard part of a real write-capable storage engine is **crash consistency, concurrent write locking, and safe live relayouts** (never losing data if power cuts mid-relayout!). That is why Phase 4 is broken into 4 incremental, testable stages:

- [x] **Stage 4A — Read-Only Virtual Drive & Live Caddy Auto-Recovery ✅ COMPLETE!** *(See [`ROADMAP-COMPLETED.md`](ROADMAP-COMPLETED.md) & [`beyondraid/recovery/launchers/`](beyondraid/recovery/launchers/README.md): pure-Python Read-Only NBD block server, zero-driver Read-Only WebDAV drive letter `R:\`, cross-platform live caddy scanner, Desktop GUI integration, and Windows/Linux plug-and-play launchers!)*
- [x] **Stage 4B — Clean-Room Open-Format Specification (`OpenBeyondRAID v1` / `OBR1`) ✅ v1 SPEC PUBLISHED!**
  - Published [**`docs/beyondraid/open-beyondraid-v1-spec.md`**](docs/beyondraid/open-beyondraid-v1-spec.md) defining a modern, patent-clean open on-disk format with **A/B Copy-on-Write (CoW) versioned superblocks**, **end-to-end per-block `CRC32C` Castagnoli checksums** (automatic silent bit-rot detection & self-healing), **mixed-size free-space-weighted zone allocation** (`Mirror2`, `Mirror3`, `XOR`, `GF(2^8)` Reed-Solomon `P+Q`), and **standard OS `TRIM` / `DISCARD`**!
- [x] **Stage 4C — Userspace Read/Write Engine (`beyondraid/open_beyondraid/` → R/W NBD) ✅ COMPLETED (`2026-12-10`!):**
  - Shipped [`beyondraid/open_beyondraid/nbd_rw.py`](beyondraid/open_beyondraid/nbd_rw.py) (full fixed-newstyle R/W NBD server supporting `READ`/`WRITE`/`FLUSH`/`TRIM`/`WRITE_ZEROES`) + [`beyondraid/open_beyondraid/__main__.py`](beyondraid/open_beyondraid/__main__.py) CLI (`create`, `inspect`, `add-disk`, `relayout`, `rebuild`, `scrub`, `serve-nbd`)!
  - [ ] Optional future optimization: Rust / Linux `ublk` native backend for multi-gigabit throughput.
- [x] **Stage 4D — Crash-Safe Live Relayout Engine & 250-Cycle Power-Cut Chaos Torture Suite ✅ COMPLETED (`2026-12-10`!):**
  - Implemented atomic Copy-on-Write live `relayout_redundancy()` (`SDR ↔ DDR`), `rebuild_degraded()`, `rebalance()`, and `scrub(repair=True)` in [`beyondraid/open_beyondraid/pool.py`](beyondraid/open_beyondraid/pool.py), verified by **250 simulated sudden power-cut cycles** (mid-chunk crashes, pre-superblock cuts, and torn partial superblock sector writes!) in [`beyondraid/tests/test_open_beyondraid_chaos.py`](beyondraid/tests/test_open_beyondraid_chaos.py) with 100% SHA-256 survival!

---

## Phase 5 — Custom Firmware, Mainline Linux & OpenDrobo Dashboard Expansion

### Drobo 5D Custom `.tdf` Firmware *(⏸️ PAUSED Pending `TI MSP-FET430UIF` Revival + PC-Relative RTP Rewrite)*
- [ ] **Rewrite & Safely Test Drobo 5D (`4.2.3`) Custom `.tdf` Over UART0:**
  - Verified physical `982 MiB` Apacer DOM backup is in hand, and `drobo_das.py` `SYSOP 0x0A` / Web Dashboard plumbing is already complete.
  - Once our 5D is revived via `TI MSP-FET430UIF` and monitored on UART0, replace the un-relocated literal-pool pointers in `tODShow` with pure PC-relative ARM32 addressing (accounting for VxWorks 6.8 RTP relocation to `0xCF101000`), verify all 17 LEDs + `SYSOP 0x0A` console live, and later explore a **Read-Only Universal Cross-Chassis Recovery `.tdf`** (bypassing `understandLayout()` in strict read-only mode so a working 5D can safely read packs from dead sister models).

### Drobo 5N Custom Firmware `v4` & Mainline Debian 13
- [ ] **Mainline Debian 13 Live Hardware Daemons (`devices/drobo-5n/custom-linux/`):**
  - Validate the userspace LED controller (`i2c-0 0x21`, `i2c-1 0x20`, `GPIO 26/28/35`), `GPIO 40` front power button → `S\n` MSP430 graceful power-off daemon, and `sata_mv` Port 1 mSATA SSD on live Debian 13 hardware.
- [ ] **Drobo 5N Custom Firmware `v4` & Safe-Mode (No-SSH) Variant:**
  - Offer a minimal **"Safe-Mode / No-SSH" firmware option** (hardening + dead-company phone-home removal + future brownout-proof PMU update, with **zero SSH / network shell exposure** for cautious users!), plus optional lightweight telemetry/metrics, user-selectable boot light-show presets in `/var/opendrobo/boot_show.conf`, and optional Samba / `smb.conf` tuning toggles from the Web Dashboard.
- [ ] **Drobo 5N2 / B810n Custom Firmware Porting:**
  - Port the verified `v2`/`v3` patches to Drobo 5N2 (`60 MiB` JFFS2, `Baymax`) and B810n (`Kryten`) once community DOM backups and test volunteers are available (always strictly avoiding pulled/bad `4.3.0`/`4.3.1`!).

### OpenDrobo Web Dashboard & Android App (`dashboard/`)
- [x] **Web Dashboard `v2.0` Upgrades (`dashboard/web/`) ✅ COMPLETED (`2026-12-10`!):**
  - Added **Multi-Drobo Fleet Switcher** (pin & switch between multiple LAN `5N`/`5N2`/`B800fs` + USB/TB `5D` units in 1 click!), built-in **DroboDR (`rsyncd`) Sync Manager & Linux/UnRAID/Synology/TrueNAS Target Generator**, and built-in **Lifetime Biography & Heirloom Stats** Diagnostics `.zip` uploader (`dashboard/web/test_web_dashboard.py` PASS!).
- [ ] **Web Dashboard & Packaging Next:**
  - Explore standalone packaged builds (PyInstaller `.exe` / macOS `.app` / Docker container) and cross-compiling ARMv7 `fuse.ko` + `ntfs-3g` for native on-box 5N/5N2 SMB serving of 5D NTFS packs ([`docs/research/nas-native-ntfs-kernel-study.md`](docs/research/nas-native-ntfs-kernel-study.md)).
- [ ] **Android App Enhancements (`dashboard/android/`):**
  - Add **LAN Relay Mode** (optional connection to a PC running OpenDrobo Web Dashboard so Android can also monitor & control a USB/Thunderbolt Drobo 5D remotely!).
  - Add pre-built GitHub Releases `.apk` CI workflow so Android users don't need Android Studio to install it.
