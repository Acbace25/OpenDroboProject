# OpenDroboProject Roadmap (Active & Upcoming To-Do)

Forward-looking roadmap for **`Acbace25/OpenDroboProject`**. Because Phases 1, 2, 2.5, 4 (Stages 4A–4D), and our `5N` / `5N2` / `5D` Immortal PMU `v124` + SuperCompatible + Hardened Custom Firmware + Web Dashboard `v2.0` + Auto-Built Android `.apk` milestones are **already completed and verified**, all finished work lives in [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md) so this page tracks **only what is genuinely left to build or test on hardware**.

- ✅ **Already Completed Milestones:** See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md)
- 📋 **Per-Device Dumps, Proof & Next-Dump Checklist:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)
- 📜 **Full Release History (`v0.1` → `v1.58`):** See [**`CHANGELOG.md`**](CHANGELOG.md)

---

## 1. Active Hardware Bench Queue (Owned Units on Acbace25's Bench)

- [ ] **Drobo B800fs / ProFS (`Fugitoid`, 8-Bay NAS — Static RE `FW 2.1.8` Done, Hardware Next!):**
  - ✅ **Static Binary Proof Complete:** Deep RE of `B800fs 2.1.8` proved `B800fs` (`Fugitoid`) compiles **ZERO `PQStripe`** — ONLY `HStripe` (6 classes) and `DRStripe` (`XOR2DWindow` RDP, 6 classes), meaning our existing Stage 4A–4D recovery engine already covers 100% of `B800fs`'s compiled parity algorithms ([`all-models-beyondraid-and-internals-discoveries.md`](docs/stock-firmware-analysis/all-models-beyondraid-and-internals-discoveries.md))!
  - Next on physical hardware: capture real 6- to 8-bay BeyondRAID disk packs (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`), validate Stage 4A plug-and-play caddy recovery on 6–8 bays, complete physical teardown & PCB photography, capture dual UART logs, and build hardened B800fs custom `.tdf` firmware.
- [ ] **DroboShare ("Sled" ×2 Units — Teardown, Brick Analysis & Universal DAS Custom `.tds` Complete; Live Bench Next!):**
  - ✅ Physical PCB teardown & 6 EXIF-stripped photos complete ([`devices/droboshare/hardware-teardown.md`](devices/droboshare/hardware-teardown.md) — `88F5182-A2`, `64 MiB` DDR, `16 MiB` NOR, zero MSP430 PMU!) + ready-to-flash [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) (`sledd` `0x4E410` `19b9:*` unlock!).
  - Capture `CON5` 3.3 V UART0 boot log (`115200 8N1`), dump `/dev/mtd*` 16 MiB NOR backup on Unit #1 (keep Unit #2 stock), and live-test Drobo 5D USB 2.0 + `ufsd.ko` mounting on `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`!
- [ ] **Drobo 5N (`Shockwave`) Teardown & PCB Photo Guide (`devices/drobo-5n/photos/`):**
  - Complete step-by-step disassembly, internal battery removal, eUSB DOM access, `JP3`/`J3` UART, and 1×4 `SBW` + Blue Jumper macro photos matching our Drobo 5D teardown standard ([`devices/drobo-5d/teardown-guide.md`](devices/drobo-5d/teardown-guide.md)).
- [ ] **Drobo 5D (`4.2.3`) PC-Relative 17-LED Custom Firmware Rewrite Over UART0 *(⏸️ Paused — Board Revived & `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE` Already Live!)*:**
  - Wire UART0 on the revived 5D board and rewrite `tODShow` with pure PC-relative ARM32 addressing (fixing the VxWorks 6.8 RTP `0xCF101000` literal-pool crash documented in [`5D-ODP-CF-LED_SHOW_PAUSED/README.md`](devices/drobo-5d/custom-firmware/5D-ODP-CF-LED_SHOW_PAUSED/README.md)) to unlock all 17 LEDs & `SYSOP 0x0A` console on 5D.

---

## 2. Custom Firmware, Mainline Linux & Native On-Box NTFS

- [ ] **Cross-Compile & Live-Test `fuse.ko` + `ntfs-3g` / `hfsplus.ko` on Drobo `5N` & `5N2` (`Linux 3.2.96-3`):**
  - Use our ready-to-run [`tools/extract_nas_kernel_kit.py`](tools/extract_nas_kernel_kit.py) + Docker ARMv7 cross-compile kit ([`docs/research/nas-native-ntfs-kernel-study.md`](docs/research/nas-native-ntfs-kernel-study.md)) to compile `fuse.ko`, `ntfs.ko`, and `hfsplus.ko` matching `vermagic=3.2.96-3 SMP mod_unload ARMv7 ` so a SuperCompatible `5N`/`5N2` can mount and serve a `5D` NTFS/HFS+ pack **directly over native SMB** without needing the PC SSH/WebDAV bridge!
- [ ] **Mainline Debian 13 Live Hardware Daemons (`devices/drobo-5n/custom-linux/`):**
  - Validate the userspace LED daemon (`i2c-0 0x21`, `i2c-1 0x20`, `GPIO 26/28/35`), `GPIO 40` power-button → MSP430 `S\n` graceful shutdown daemon, and `sata_mv` Port 1 mSATA SSD on live Debian 13 hardware.
- [ ] **5N / 5N2 Custom Firmware Quality-of-Life Extras (Optional):**
  - User-selectable boot light-show presets in `/var/opendrobo/boot_show.conf` and optional Samba / `smb.conf` tuning toggles from the Web Dashboard.

---

## 3. OpenDrobo Dashboards & `OpenBeyondRAID` Future Enhancements

- [ ] **macOS Live Hardware Validation (Apple Silicon / Intel):**
  - Native macOS support is now **built & CI-tested on `macos-latest`** (`diskutil` physical discovery in `live_disks.py`, zero-driver Finder `mount_webdav` in `macos_mount.py`, `recover_macos.command` / `recover_macos.sh`, `launch_macos.command`, `drobo_5n_remote_mount.py` macOS support, and automated macOS `.app` builds in `release.yml`!). Next: verify live on a physical Mac with USB/Thunderbolt Drobo drives and explore optional `IOKit` `SCSITaskUserClient` passthrough for live 5D SCSI telemetry on macOS.
- [ ] **Android App (`dashboard/android/`) Live Bench Polish (`v2.2` Auto-Built `.apk` + 5D LAN Relay Mode Already Live!):**
  - Live-verify `v2.2` direct Wi-Fi (`5N`/`5N2`) and `5D Relay` (`http://<PC_IP>:8085`) on physical Android hardware, and optionally add a Fleet Switcher tab inside the Android UI.
- [ ] **Hardware Bench Execution Using Turnkey [`tools/bench_capture_kit.py`](tools/bench_capture_kit.py):**
  - All prep scripts (`01_backup_nor_flash.sh`, `02_verify_universal_5d_usb.sh`, `verify_onbox_ntfs_ro.sh`, and B800fs 6–8 bay + `PQStripe` checklists) are ready — next step is physical bench execution on owned hardware above!
- [ ] **`OpenBeyondRAID v1` (`beyondraid/open_beyondraid/`) Optional Multi-Gigabit Performance Backend:**
  - Pure-Python `OBR1` R/W NBD, Virtual Drobo (`tools/virtual_drobo.py` with Legacy Dead-Chassis `--legacy-auto` RO mode + interactive Web Dashboard Playground tab), turnkey Docker Compose appliance (`dashboard/web/docker-compose.virtual-drobo.yml`), and automated Windows `.exe` / macOS / Linux CI releases (`release.yml`) are **all complete**! Next: optional Rust / Linux `ublk` native backend for multi-gigabit throughput & >64 KiB metadata scaling.
- [ ] **Emulation Tier 4 Full End-to-End `mvSata` DMA + AMP Dual-OS Boot in QEMU (Longer-Term Optional):**
  - ✅ **Tiers 1–4, All 21 Drobo Models, Multi-Transport & 4-Tier Firmware Verifier** are now implemented & CI-tested: **Tier 1** covers BOTH `MSP430F2252` & `MSP430F2272` (all 10 modern models), **Tier 2** JFFS2 + `qemu-arm-static`, **Tier 3** ARM32 `runesa.vxe` Unicorn oracle, **Tier 4** ([`emulation/tier4_armada_xp.py`](emulation/tier4_armada_xp.py) + 8-driver QEMU `9.2.0` C suite in [`emulation/qemu/`](emulation/qemu/README.md) with **`+0x20000` MBus dynamic `0xD0000000 ↔ 0xF1000000` remap**, **MPIC + `SHMQueue` Doorbell**, **`mvXor`**, and 3 QEMU machines: `-M drobo-armada-xp`, `-M drobo-armada-385`, `-M drobo-kirkwood`), **Native Drobo SCSI Mode Page `0x3A` & RFC 3720 iSCSI (`TCP 3260`)** ([`emulation/drobo_scsi_iscsi.py`](emulation/drobo_scsi_iscsi.py)), **21-Model Virtual Drobo** with exact `DDService.exe` `0x004cf0e0` serial hex IDs, AND **4-Tier Pre-Flash Firmware Verification Harness** ([`emulation/firmware_verifier.py`](emulation/firmware_verifier.py) — live-proving Stock `6` `FCTL3` flash unlocks vs Immortal `0` unlocks across all 9 shipped custom firmwares!).
  - Next (optional long-term): upgrade [`armada_xp_mvsata.c`](emulation/qemu/hw/arm/armada_xp_mvsata.c) with full QEMU `BlockBackend` CRQB/CRPB scatter-gather DMA + simultaneous Core 0 VxWorks / Core 1–3 Linux `SHMQueue` AMP handoff.
- [ ] **BeyondRAID `PQStripe*` Reed-Solomon `Q` Parity Solver (If Ever Seen on Real Hardware):**
  - Normal reads and 1-disk `P` XOR are implemented (`runesa.vxe` on 5N/5D only implements `DRStripe` RDP `XOR2DWindow`); add 2-disk `PQStripe` Galois-Field `Q` reconstruction if a real Drobo dump (e.g. B800fs / 8D / B1200i) ever emits `PQStripe` zones.

---

## 4. Community Hardware Expansion (Remaining 13 of 17 Models)

Binary/firmware static analysis is **17 / 17 complete**, and Immortal PMU + SuperCompatible tooling now covers **10 / 10 modern TI MSP430 ARM32 models**. Community disk-pack metadata dumps (`DIS` + `RMMD` + `ZoneTabl`), real hardware flash tests, and teardown photos are welcome for:
- [ ] **Modern ARM32 (`MSP430F2252` / `MSP430F2272`):** `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810n`, `B810i` (live-test our byte-verified `patch_tdf_immortal_pmu.py` & `patch_supercompatible.py` outputs on hardware!).
- [ ] **Legacy / SAN / iSCSI:** `DroboPro`, `Drobo FS`, `B800i`, `Drobo S`, `Gen2`, and MIPS64 Big-Endian `B1200i`.
