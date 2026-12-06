# OpenDroboProject Roadmap (Active & Upcoming To-Do)

Forward-looking roadmap for **`Acbace25/OpenDroboProject`**. Because major milestones across Phases 1, 2, 3, and 5 are already **completed and live-hardware verified**, all finished work has been archived so this page stays laser-focused on **what we are building and testing next**.

- ✅ **Already Completed Milestones:** See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md)
- 📋 **Per-Device Dumps, Proof & Next-Dump Checklist:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)

---

## 🔥 Current Main Focus — Saving Dead Drobo Motherboards (`TI MSP-FET430UIF` PMU Rescue & "Immortal PMU" Patch)

> **Why This Is #1 Right Now:** The single biggest killer of Drobo 5N, 5D, and 5N2 hardware worldwide is the **"no front lights, full-speed fan, intermittent blinking rear green LED, dead power button"** lockup — which we have now **forensically proven on real bricked silicon (`2026-12-06`)** is the **TI `MSP430F2252` PMU** suffering brownout flash corruption (`writeInfoC` with `SVSCTL = 0x0000` disabled!). We discovered the **true 1×4 Spy-Bi-Wire (`SBW`) header + mandatory 2-pin Blue Isolation Jumper** across `5N2`, `5N`, and `5D` (correcting earlier `J18` notes — `J18` is Armada XP JTAG!), dumped a dead **Drobo 5N2** (`0x1040` aborted mid-write + `0xF32C = 0x0000` wiping out `validateAppCRC` inside `Failsafe_v3`!), and **revived its PMU live with TI UniFlash `9.7.2`!** See [**`devices/drobo-5n2/hardware-recovery/README.md`**](devices/drobo-5n2/hardware-recovery/README.md).

- [ ] **Step 1 — Forensic Corrupted-Flash Dumps Across All 4 Dead Boards (`1/4` DONE: `5N2 #1` ✅; Remaining: `5N2 #2`, `5N #1`, `5D #1`):**
  - ✅ **`Drobo 5N2 #1` DONE (`2026-12-06`):** Connected **`TI MSP-FET430UIF`** to the continuity-verified **1×4 `SBW` header** with the adjacent **2-pin Blue Isolation Jumper REMOVED**, dumped `0x1000`–`0x10FF` + `0xC000`–`0xFFFF` via [`tools/msp430-pmu/msp430_sbw_dump.py`](tools/msp430-pmu/msp430_sbw_dump.py), and captured irrefutable proof (`Info C` `0x1040` aborted after 2 bytes + `0xF32C` zeroed to `00 00` inside `validateAppCRC`!).
  - [ ] Dump **`5N2 #2`**, **`5N #1`** (check solder joints / `MSP-TS430DA38` socket), and **`5D #1`** (using intact test via above Pad 2) **BEFORE erasing** to compare corruption signatures across all 4 boards!
- [ ] **Step 2 — Revive All 4 Dead Motherboards Live & Complete Full Boot Verification (`1/4` PMU Revived: `5N2 #1` ✅):**
  - ✅ **`Drobo 5N2 #1` PMU REVIVED (`2026-12-06`):** Verified **`0 / 10,144` diffs** between 5N2 `vxWorks` `Pmu_DVT_Firmware` and `PMU_Full_v307a.txt`, flashed via TI UniFlash `9.7.2` (keeping Info Segment A `0x10C0`–`0x10FF` protected!), replaced the Blue Jumper → **PMU woke up, enabled main VRM rails, and lit all 5 drive bays + power LED!** Next: attach `JP3` UART0 (`115200 8N1`) to trace why Armada XP pauses at all-yellow pre-boot LEDs, and revive the remaining 3 boards!
  - ✅ Published per-device **`hardware-recovery/`** hubs ([`5N2`](devices/drobo-5n2/hardware-recovery/README.md), [`5N`](devices/drobo-5n/hardware-recovery/README.md), [`5D`](devices/drobo-5d/hardware-recovery/README.md)) + 4 EXIF-stripped bench photos + [`tools/msp430-pmu/msp430_sbw_dump.py`](tools/msp430-pmu/msp430_sbw_dump.py)!
- [ ] **Step 3 — Build & Hardware-Verify the Permanent Brownout-Proof "Immortal PMU" Patch (`App_v122-OpenDrobo`):**
  - Patch `App_v122` (`0xC000`–`0xE7FF`) to:
    1. **Enable MSP430 `SVSCTL` brownout hardware protection** (so a voltage droop cleanly resets the MCU instead of corrupting flash!),
    2. **Eliminate fatal unguarded `writeInfoC` (`0xDD78`) flash erase/writes during `batteryPanicShutdown` (`0xDB5E`)** so running with a dead OR removed 18650 battery can **NEVER brick a Drobo motherboard again**, and
    3. Recalculate the `App_v122` CRC-16 at `0xE7FE` (`0x1021`) so stock `Failsafe_v3` accepts it natively — and make it flashable both via `MSP-FET430UIF` and (for healthy boards!) directly via UART2 / custom `.tdf`!

---

## Phase 2.5 — Unclean Shutdown & Dirty Cache Recovery (Next Core Recovery Upgrade)

Right now our recovery engine achieves **100% SHA-256 recovery** on cleanly shut-down packs (even with 1–2 missing drives). Note that during our live Drobo 5D AC power-cut test, the 5D's **14-year-old 18650 battery worked** and stayed up ~90 seconds (`tHibernate` flushed DRAM/journals cleanly), so **BeyondRAID's shutdown was still clean** (only the Windows host copy of the 3rd `.mp4` was truncated mid-stream). Real-world dead Drobos with flat batteries can die **before** flushing — leaving dirty `J1`/`J2` journals or uncommitted `BFC-rmrh` mSATA cache blocks:

- [x] **Partial/Damaged Metadata Resilience & Bad-Sector Recovery ✅ COMPLETE! *(Contributed by `@ricotrevisan` in [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2)!)*:**
  - Implemented Primary/Backup `RMMD` probing + generation-number selection (`--rmmd-source auto|primary|backup`, matching `RegionManager::ReadRMMD` @ `0x001b51f8`), `--force-zis-seq`, `--backup-zonetable`, same-sequence `ZoneTabl` sector-level peer healing, automatic downstream Zone 0 / `CATLooku` CRC fallback, GNU `ddrescue` mapfiles (`--ddrescue-map LD=PATH`), sub-block `DRStripe` RDP bad-sector reconstruction, `512 B` → `4Kn` raw read auto-escalation, and `--tolerate-read-errors` (`22` new offline unit tests in `beyondraid/tests/test_metadata_resilience.py`!).
- [x] **`J1` / `J2` Write-Journal Inspection & Read-Only Replay Overlay ✅ DISASSEMBLY-PROVEN & IMPLEMENTED! *(Contributed by `@ricotrevisan` in [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3)!)*:**
  - Reverse-engineered `/bd0/hibHdr`, `J1`/`J1TAGS` host write journal (pre-`TI0Z-MA` alignment space), and `J2` physical sector journal (LBA `512` `B10C` Ident Block + 64-bit `atomicSetID` cross-disk forward repair) across **Drobo 5N `4.2.1` & 5D `4.2.3`**, verified byte-for-byte against live 5N `hibHdr`, added `inspect-journal` + opt-in `--hib-dir` / `--j2` / `--j1-tags` / `--j1-data` read-only overlays, [`docs/beyondraid/journals-and-hibernation.md`](docs/beyondraid/journals-and-hibernation.md), and `9` unit tests! *(Live dirty power-cut DOM capture cross-validation remains `TBD` once our brownout-proof PMU patch is ready.)*
- [ ] **mSATA Accelerator Cache (`BFC-rmrh`) Deep Analysis & Dirty-Cache Overlay:**
  - Document the exact `BFC-rmrh` region layout, hash/index entries, and clean-vs-dirty flags across Drobo 5N and Drobo 5D, and implement dirty write-cache overlay once a safe dirty sample is captured (post-PMU patch or via firmware analysis).

---

## Phase 3 — Multi-Device Completion, Teardowns & Universal Mounting

### Drobo 5D ("Bumblebee" — 5/5-Bay Recovery, Teardown & DOM Done; Custom FW `v3` Paused Pending PMU Rescue)
- [x] **Full 5/5-Bay Mixed-Size Recovery (`38/38` live runs, 100% SHA-256) ✅ COMPLETE!** *(Includes `DRStripe5` `12 KiB`, `LBA 8` mSATA `DIS`, `TI0Z-MA`, live 90s 18650 power-cut flush, and bad-sector HDD resilience!)*
- [x] **Physical Teardown, 34 PCB/Silicon Photos & `982 MiB` Apacer eUSB DOM Backup ✅ COMPLETE!** *(See [`teardown-guide.md`](devices/drobo-5d/teardown-guide.md), [`dom/README.md`](devices/drobo-5d/dom/README.md) & [`hardware-recovery/README.md`](devices/drobo-5d/hardware-recovery/README.md): physically verified `TI MSP430F2252` PMU + **1×4 `SBW` header & Blue Isolation Jumper** (`J18` confirmed Armada XP JTAG), `PLX USB3380`, `Intel DSL3510L`, `1 GB` SK Hynix DDR3, shared `Bumblebee & Shockwave BP V4.0` backplane, live 46s `tHibernate` 18650 proof, and `0/10,304` byte-identical `App_v122` PMU firmware vs. 5N & 5N2!)*
- [ ] **⏸️ PAUSED — Drobo 5D Custom Firmware `v3` Rewrite & UART0 Live Test:** *(See real-life post-mortem in [`custom-firmware/v3/README.md`](devices/drobo-5d/custom-firmware/v3/README.md): initial `v3` crashed on VxWorks RTP `0xCF101000` relocation and crash-reboots with the 18650 removed triggered MSP430 Failsafe lockup.)* Resume ONLY after: (1) `TI MSP-FET430UIF` revives the 5D board, (2) we wire UART0 serial console for live boot monitoring, and (3) `tODShow` is rewritten with pure PC-relative addressing! *(⚠️ **NEVER** pull AC power on a battery-removed Drobo until the brownout-proof "Immortal PMU" patch is flashed!)*

### Drobo 5N ("Shockwave" — Teardown Documentation)
- [ ] **Drobo 5N Teardown Guide & High-Res PCB Photography (`devices/drobo-5n/photos/`):**
  - Document a full step-by-step disassembly, internal battery replacement, and DOM-access photo guide matching the Drobo 5D teardown standard (highlighting `JP3`/`J3` UART, MSP430 Spy-Bi-Wire pads, `TWSI` expanders, and the removable Apacer eUSB DOM).

### Drobo B800fs / ProFS ("Fugitoid", 8-Bay NAS — Owned by Acbace25, Queued Next After 5N & 5D)
- [ ] **Firmware & Architecture Baseline (`devices/drobo-b800fs/`):**
  - Unpack and analyze `FW 2.1.8` (`Fugitoid`, `MV78200` dual-OS `Linux 2.6.22.18` + VxWorks; `imageKey = 0x18812005` already verified).
  - Document `DIS` / 8-bay NAS layout deltas vs. Armada XP (`5N` `2/18`, `5D` `0/34`), dual-bank flash recovery (`flashboot 1/2`), and UART headers.
- [ ] **Live 8-Bay BeyondRAID Validation & Teardown:**
  - Capture and verify 6- to 8-bay stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`, and `PQStripe*` Reed-Solomon `Q` if emitted!), test Stage 4A plug-and-play caddy recovery, complete full teardown/PCB photos, and build custom hardened B800fs `.tdf` firmware!

### Additional Filesystems & Community Expansion
- [ ] **Native Read-Only `HFS+` & `exFAT` Browsers (Without NBD):**
  - *(Note: Today, Linux users can already mount `HFS+`/`APFS`/`exFAT` packs read-only via **Stage 4A NBD** (`beyondraid/recovery/launchers/recover_linux.sh`)!)* Native zero-dependency `HFS+` & `exFAT` readers inside `beyondraid/recovery/` will bring Mac-formatted pack browsing directly to Windows without NBD/drivers.

### Community Device Expansion (All 17 Models)
- [ ] Collect & validate community disk-pack metadata (`DIS` + `RMMD` + `ZoneTabl` headers) and hardware photos for **`5N2`, `5D3`, `5C`, `8D`, `B810n`, `B810i`, `Mini`, `Gen3`, `FS`, `B800fs`, `B800i`, `Drobo S`, `Gen2`, and `B1200i`**.

---

## Phase 4 — Clean-Room Open-Source BeyondRAID Engine (`beyondraid/engine/`)

> **Feasibility Reality Check:** Building a clean-room open-source storage engine inspired by BeyondRAID (mixed drive sizes + live single/dual redundancy switching + plug-and-play expansion) is **genuinely achievable in staged milestones**, NOT a pipe dream — because we have already built and hardware-verified the **entire read/degraded-parity/tiering math** (`beyondraid/recovery/`). The hard part of a real write-capable storage engine is **crash consistency, concurrent write locking, and safe live relayouts** (never losing data if power cuts mid-relayout!). That is why Phase 4 is broken into 4 incremental, testable stages:

- [x] **Stage 4A — Read-Only Virtual Drive & Live Caddy Auto-Recovery ✅ COMPLETE!** *(See [`ROADMAP-COMPLETED.md`](ROADMAP-COMPLETED.md) & [`beyondraid/recovery/launchers/`](beyondraid/recovery/launchers/README.md): pure-Python Read-Only NBD block server, zero-driver Read-Only WebDAV drive letter `R:\`, cross-platform live caddy scanner, Desktop GUI integration, and Windows/Linux plug-and-play launchers!)*
- [ ] **Stage 4B — Clean-Room Open-Format Specification (`OpenBeyondRAID v1`):**
  - Design a modern, patent-clean open on-disk format that keeps BeyondRAID's best ideas (mixed-size tiered zones, automatic dynamic SDR/DDR, live drive-add/swap) while fixing Drobo's historical flaws:
    - **Copy-on-Write (CoW) versioned zone/extent trees** (eliminating in-place `CAT` corruption on power loss!).
    - **End-to-end per-block checksums** (CRC32C / BLAKE3) to detect silent bit-rot before parity reconstruction.
    - **Standard OS `TRIM` / `DISCARD` reclamation** instead of Drobo's invasive filesystem-peeking `ClusterScavenger`.
- [ ] **Stage 4C — Userspace Read/Write Prototype (Rust / Python + NBD/`ublk`):**
  - Implement a clean-room userspace block engine supporting mixed-size virtual pools (`Mirrored`, `Mirrored3`, `HStripe`, `DRStripe` RDP), thin provisioning, online drive addition, and full degraded read/write handling.
- [ ] **Stage 4D — Crash-Safe Live Relayout Engine & Chaos Torture Suite:**
  - Implement atomic zone migration (SDR ↔ DDR, drive-size upgrade, drive rebuild) backed by an automated **power-cut / fuzz / chaos test suite** (thousands of simulated mid-write and mid-relayout power failures with 100% SHA-256 verification before ever recommending for real user data).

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
- [ ] **Web Dashboard Enhancements (`dashboard/web/`):**
  - Add multi-Drobo sidebar/switcher (monitor a 5N + 5D simultaneously in one window!).
  - Add guided **DOM Backup & Recovery Checklist** + live **BeyondRAID Pack Inspector** enhancements (showing exact zone/tier breakdown when inspecting `.img` clones directly from the web UI!).
  - Explore standalone packaged builds (PyInstaller `.exe` / macOS `.app` / Docker container) for non-technical Drobo owners.
- [ ] **Android App Enhancements (`dashboard/android/`):**
  - Add **LAN Relay Mode** (optional connection to a PC running OpenDrobo Web Dashboard so Android can also monitor & control a USB/Thunderbolt Drobo 5D remotely!).
  - Add pre-built GitHub Releases `.apk` CI workflow so Android users don't need Android Studio to install it.
