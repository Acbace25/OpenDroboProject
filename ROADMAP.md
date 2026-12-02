# OpenDroboProject Roadmap (Active & Upcoming To-Do)

Forward-looking roadmap for **`Acbace25/OpenDroboProject`**. Because major milestones across Phases 1, 2, 3, and 5 are already **completed and live-hardware verified**, all finished work has been archived so this page stays laser-focused on **what we are building and testing next**.

- ✅ **Already Completed Milestones:** See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md)
- 📋 **Per-Device Dumps, Proof & Next-Dump Checklist:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)

---

## Phase 2.5 — Unclean Shutdown & Dirty Cache Recovery (Next Core Recovery Upgrade)

Right now our recovery engine achieves **100% SHA-256 recovery** on cleanly shut-down packs (even with 1–2 missing drives). Real-world dead Drobos often die mid-write or during a power cut:

- [ ] **mSATA Accelerator Cache (`BFC-rmrh`) Deep Analysis & Dirty-Cache Overlay:**
  - Capture a controlled **dirty/unclean power-cut dump** (4 HDDs + mSATA SSD on disposable test data) to observe live dirty `BFC-rmrh` write-cache blocks and validate overlaying uncommitted cache data on top of the HDD array.
  - Document the exact `BFC-rmrh` region layout, hash/index entries, and clean-vs-dirty flags across Drobo 5N and Drobo 5D.
- [ ] **`J1` / `J2` Write-Journal Replay (`hibHdr` + On-Disk Journals):**
  - Reverse-engineer BeyondRAID's `J1`/`J2` metadata/data journal commit records so packs interrupted mid-zone-update or mid-relayout can replay cleanly instead of falling back to an older `ZoneTabl`.
- [ ] **Partial/Damaged Metadata Resilience:**
  - Add `--force-zis-seq` / backup-`RMMD` / backup-`ZoneTabl` recovery switches for packs with a corrupted primary `ZoneTabl` or single-sector read errors (bad sectors on dying HDDs).

---

## Phase 3 — Multi-Device Completion, Teardowns & Universal Mounting

### Drobo 5D ("Bumblebee" — Active Hardware)
- [ ] **Final Pre-Teardown Live Dumps & Captures** *(see exact checklist in [`devices/testing-tracker.md`](devices/testing-tracker.md))*:
  - Optional: 5-HDD mixed-size DDR (`DRStripe5` `12 KiB`) + mSATA cache dump.
  - Controlled **unclean power-cut dump** (with disposable test data) for Phase 2.5 dirty mSATA cache / `J1`/`J2` journal research.
  - Live Drobo 5D `4.2.3` encrypted diagnostic bundle export (via Drobo Dashboard) + OpenDrobo Web Dashboard JSON bundle for archive reference.
  - Optional: macOS `HFS+` or multi-LUN (`>64 TiB` / 2nd LUN) sample dump.
- [ ] **Drobo 5D Physical Teardown & Internal eUSB DOM Backup:**
  - Capture sharp, well-lit PCB & silicon photos (`devices/drobo-5d/photos/` — Armada XP, `PLX USB3380`, Intel Thunderbolt, SPI flash, SEEPROM, PMU IC laser markings, UART0 header, backplane).
  - Image the **internal eUSB DOM** cleanly (mandatory prerequisite before building/testing custom Drobo 5D `.tdf` firmware!).
  - Capture a live **UART0 serial boot log** and confirm whether the 5D physical PMU IC matches the 5N's TI MSP430F1611/F22xx pin-for-pin.

### Drobo 5N ("Shockwave" — Teardown Documentation)
- [ ] **Drobo 5N Teardown Guide & High-Res PCB Photography (`devices/drobo-5n/photos/`):**
  - Document a full step-by-step disassembly, internal battery replacement, and DOM-access photo guide matching the Drobo 5D teardown standard (highlighting `JP3`/`J3` UART, MSP430 Spy-Bi-Wire pads, `TWSI` expanders, and the removable Apacer eUSB DOM).

### DroboPro ("DRPR1-A", 8-Bay — Owned by Acbace25, Queued Next)
- [ ] **Firmware & Architecture Baseline (`devices/drobo-pro/`):**
  - Unpack and analyze `FW 1.2.3` (`MV78200` dual-OS `Linux 2.6.22.18` + VxWorks; `imageKey = 0x18812005` already verified).
  - Document `DIS` / layout `1/xx` (iSCSI) & `0/24` (DAS) deltas vs. Armada XP (`0/34`, `2/18`).
- [ ] **Live 8-Bay BeyondRAID Validation:**
  - Capture and verify 6- to 8-bay stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`, `PQStripe*`) and verify `PQStripe` Reed-Solomon `Q` 2-disk parity reconstruction if observed on live hardware!

### Additional Filesystems & Read-Only Virtual Mounting
- [ ] **Read-Only NBD / FUSE / WinFsp Virtual LUN Mount (`beyondraid.recovery mount`):**
  - Expose any BeyondRAID pack directly as a read-only virtual block device / drive letter on Windows, Linux, and macOS — letting native OS drivers (`NTFS`, `ext4`, `HFS+`, `APFS`, `exFAT`, `Disk Utility`, `TestDisk`) read a dead Drobo's array directly with **zero full-LUN disk copy**!
- [ ] **Native Read-Only `HFS+` & `exFAT` Readers:**
  - Add zero-dependency `HFS+` and `exFAT` filesystem browsers alongside `ext4` and `NTFS` (critical for Mac Drobo 5D / 5D3 / Mini / S owners).

### Community Device Expansion (All 17 Models)
- [ ] Collect & validate community disk-pack metadata (`DIS` + `RMMD` + `ZoneTabl` headers) and hardware photos for **`5N2`, `5D3`, `5C`, `8D`, `B810n`, `B810i`, `Mini`, `Gen3`, `FS`, `B800fs`, `B800i`, `Drobo S`, `Gen2`, and `B1200i`**.

---

## Phase 4 — Clean-Room Open-Source BeyondRAID Engine (`beyondraid/engine/`)

> **Feasibility Reality Check:** Building a clean-room open-source storage engine inspired by BeyondRAID (mixed drive sizes + live single/dual redundancy switching + plug-and-play expansion) is **genuinely achievable in staged milestones**, NOT a pipe dream — because we have already built and hardware-verified the **entire read/degraded-parity/tiering math** (`beyondraid/recovery/`). The hard part of a real write-capable storage engine is **crash consistency, concurrent write locking, and safe live relayouts** (never losing data if power cuts mid-relayout!). That is why Phase 4 is broken into 4 incremental, testable stages:

- [ ] **Stage 4A — Read-Only Virtual Block Device Driver (NBD / FUSE / Linux `ublk`):**
  - Wrap our already-verified BeyondRAID read + degraded-parity engine behind a fast read-only block server (`NBD` / Linux `ublk` / `WinFsp`) to establish the block-device interface and benchmark throughput.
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

### Drobo 5D Custom `.tdf` Firmware *(Gated on Physical DOM Backup!)*
- [ ] **Build & Safely Test Drobo 5D (`4.2.3`) Custom `.tdf`:**
  - Only after capturing a verified physical 5D eUSB DOM backup!
  - Apply the already-verified `5D 4.2.3` `vxWorks` Activity LED (`GPIO 26`) patch, explore safe SCSI diagnostic/LED passthrough unlocks (`0xEA` / `runesa.vxe` console), and investigate a **Read-Only Universal Cross-Chassis Recovery `.tdf`** (bypassing `understandLayout()` in strict read-only mode so a working 5D can safely read packs from dead sister models).

### Drobo 5N Custom Firmware `v4` & Mainline Debian 13
- [ ] **Mainline Debian 13 Live Hardware Daemons (`devices/drobo-5n/custom-linux/`):**
  - Validate the userspace LED controller (`i2c-0 0x21`, `i2c-1 0x20`, `GPIO 26/28/35`), `GPIO 40` front power button → `S\n` MSP430 graceful power-off daemon, and `sata_mv` Port 1 mSATA SSD on live Debian 13 hardware.
- [ ] **Drobo 5N Custom Firmware `v4` Ideas:**
  - Explore optional lightweight telemetry/metrics endpoint (Prometheus / JSON over LAN), user-selectable boot light-show presets in `/var/opendrobo/boot_show.conf`, and optional Samba / `smb.conf` tuning toggles from the Web Dashboard.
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
