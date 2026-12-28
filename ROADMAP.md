# OpenDroboProject Roadmap (Active Hardware Bench & Community Queue)

Forward-looking roadmap for **`Acbace25/OpenDroboProject`**. All software, reverse-engineering, cross-compilation, emulation (Tiers 1–4 including live Simultaneous Dual-OS AMP & B800fs `MV78200` boots in QEMU `9.2.0`), firmware builder, dashboard, and `OpenBeyondRAID` (`OBR1`/`OBR2`) milestones are **already completed and verified** — see [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md). This page tracks **only physical-hardware bench validation and community-owned models**.

- ✅ **Already Completed Milestones:** See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md)
- 📋 **Per-Device Dumps, Proof & Next-Dump Checklist:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)
- 📜 **Full Release History (`v0.1` → `v1.62` + local unreleased):** See [**`CHANGELOG.md`**](CHANGELOG.md)

---

## 1. Active Physical Hardware Bench Queue (Owned Units on Acbace25's Bench)

- [ ] **Drobo B800fs / ProFS (`Fugitoid`, 8-Bay NAS — Static RE, Root SSH, 48-Photo Teardown, Dual UART, `64 MiB` NOR Backup, Custom `.tdf` Builder, 6–9 Bay Recovery Suite & Live QEMU `VxWorks 6.3`/`Linux 2.6.22.18` Boots ALL Complete; Physical Flash & Live Pack Capture Next!):**
  - ✅ **Software & Emulation 100% Complete:** Built [`tools/build_b800fs_custom_tdf.py`](tools/build_b800fs_custom_tdf.py) (`LXFS`-only hardened persistent-SSH `.tdf`, keeping `LXKI` & `VXIM`/`MSP430F2132` 100% bit-for-bit stock — see [`devices/drobo-b800fs/custom-firmware/README.md`](devices/drobo-b800fs/custom-firmware/README.md)), verified all 6–9 bay B800fs stripe geometries (`DRStripe6`, `HStripe7`, `DRStripe8` all 28/28 dual drops, `MStripe8`, `HStripe9`) in [`beyondraid/tests/test_b800fs_8bay_packs.py`](beyondraid/tests/test_b800fs_8bay_packs.py), and booted unmodified B800fs `VxWorks 6.3` (`WIND 2.9`) + `Linux 2.6.22.18` live in QEMU `9.2.0` `-M drobo-mv78200`!
  - **Remaining on physical silicon:** Flash the built `B800FS-ODP-CF-SSH+HARDENED.tdf` on Acbace25's unit (backed up by our verified `64 MiB` NOR dump) and validate real 6- to 8-bay physical disk packs (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, coordinating with [`@iGino`](https://github.com/iGino) in Issue #10).
- [ ] **DroboShare ("Sled" ×2 Units — Teardown, Brick Analysis, Universal DAS Custom `.tds` & QEMU `-M drobo-kirkwood` Boot Complete; Live Bench Next!):**
  - ✅ Physical PCB teardown & 6 EXIF-stripped photos complete ([`devices/droboshare/hardware-teardown.md`](devices/droboshare/hardware-teardown.md)) + ready-to-flash [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](devices/droboshare/custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) (`sledd` `0x4E410` `19b9:*` unlock!).
  - **Remaining on physical silicon:** Capture `CON5` 3.3 V UART0 boot log (`115200 8N1`), dump `/dev/mtd*` 16 MiB NOR backup on Unit #1 (keep Unit #2 stock), and live-test Drobo 5D USB 2.0 + `ufsd.ko` mounting on `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`.
- [ ] **Drobo 5N (`Shockwave`) Physical Teardown Photography & Live Kernel/Debian Bench (`devices/drobo-5n/`):**
  - ✅ **Software 100% Complete:** Cross-compiled & **live-QEMU-verified** [`fuse.ko`, `ntfs.ko`, and `hfsplus.ko`](devices/drobo-5n/kernel-modules/README.md) (`vermagic=3.2.96-3 SMP mod_unload ARMv7 `), shipped [`opendrobo-boot-show.sh`](devices/drobo-5n/custom-firmware/opendrobo-boot-show.sh) (`/var/opendrobo/boot_show.conf`), Web Dashboard `/api/nas/tune`, and [`drobo-debian-health.sh`](devices/drobo-5n/custom-linux/opendrobo-debian-kit/drobo-debian-health.sh)!
  - **Remaining on physical silicon:** Photograph step-by-step 5N teardown (`devices/drobo-5n/photos/`), `insmod` our verified `fuse.ko`/`ntfs.ko`/`hfsplus.ko` onto a real 5N/5N2 mounting a 5D NTFS/HFS+ pack over SMB, and run `drobo-debian-health.sh` on live Debian 13 5N hardware.
- [ ] **Drobo 5D (`4.2.3`) Live UART0 Bench Flash of New 100% PC-Relative `SYSOP 0x0A` + `tODShow` Firmware:**
  - ✅ **Software Rewrite & Relocation Proof 100% Complete:** [`tools/build_5d_custom_tdf.py`](tools/build_5d_custom_tdf.py) + [`tools/test_5d_custom_tdf.py`](tools/test_5d_custom_tdf.py) rewrote `tODShow` with **zero literal-pool words / zero `.rela.text` entries** inside the verified 256-byte cave `0x003BF8C0..0x003BF9BF` and executed every ARM32 instruction across 3 arbitrary RTP load bases (`0x00000000`, `0xCF101000`, `0xA0400000`).
  - **Remaining on physical silicon:** Wire UART0 on Acbace25's revived 5D board and flash `5D-ODP-CF-SYSOP+LEDSHOW.tdf` to confirm live 17-LED boot show & `SYSOP 0x0A` console on silicon.

---

## 2. Physical Platform Verification (macOS & Android Bench)

- [ ] **Physical Mac (`Apple Silicon` / `Intel`) Live USB/Thunderbolt Validation:**
  - ✅ **Software 100% Complete:** Native macOS `diskutil` discovery, zero-driver Finder `mount_webdav`, automated `macos-latest` CI & `.app` releases, AND native macOS `IOKit` `SCSITaskDeviceInterface` ctypes bridge in [`dashboard/web/drobo_das.py`](dashboard/web/drobo_das.py) (`iokit://` + `ioreg` discovery).
  - **Remaining on physical Mac:** Plug a real USB/Thunderbolt Drobo 5D into a physical Mac to live-verify `IOKit` SCSI Mode Page `0x3A`/`0x35` telemetry and Finder recovery mounting.
- [ ] **Physical Android Device Live Validation (`v2.4` + Fleet Switcher):**
  - ✅ **Software 100% Complete:** Android `v2.4` ([`dashboard/android/`](dashboard/android/README.md)) adds the 4th bottom-nav **Fleet** tab (multi-Drobo saved list, live `"Probe All"`, 1-tap switch) alongside dynamic 4/5/8/12-bay panels and PC/5D LAN Relay.
  - **Remaining on physical phone:** Sideload `v2.4` APK and live-verify direct Wi-Fi (`5N`/`5N2`/`B810n`/Virtual Drobo), Fleet `"Probe All"`, and `PC/5D Relay` (`http://<PC_IP>:8085`).
- [ ] **Hardware Bench Execution Using Turnkey [`tools/bench_capture_kit.py`](tools/bench_capture_kit.py):**
  - Run the generated prep scripts (`01_backup_nor_flash.sh`, `02_verify_universal_5d_usb.sh`, `verify_onbox_ntfs_ro.sh`) during the physical bench sessions above.

---

## 3. Optional Long-Term Emulation Research

- [ ] **Live `SHMQueue` (`0x7BFFC000`) End-to-End Storage Handoff Inside Simultaneous Dual-OS AMP QEMU `9.2.0`:**
  - ✅ **WORLD-FIRST Simultaneous Dual-OS AMP Boot Already LIVE-PROVEN!** Our 11-driver QEMU `9.2.0` suite (`-M drobo-armada-xp-amp -m 2048M -smp 2`, `run_tier4_qemu.py amp` & `verify-all` `4/4 PASS`) already boots unmodified Drobo 5N `VXI2.bin` (`VxWorks 6.8` on UART0) AND `LXKI.zImage` (`Linux 3.2.96-3` on UART1) **simultaneously in ONE QEMU instance** — plus full unmodified B800fs `VxWorks 6.3` (`WIND 2.9`) & `Linux 2.6.22.18` on `-M drobo-mv78200`!
  - Optional future research: wire virtual `runesa.vxe` RTP startup + `0x7BFFC000` `SHMQueue` SCSI completions live between Core 0 `VXI2` and Core 1 `dri_dnas` inside AMP mode.

---

## 4. Community Hardware Expansion (Remaining 13 of 17 Models)

Binary/firmware static analysis is **17 / 17 complete**, `PQStripe` is definitively closed (Ghidra `12.2` proved **B1200i MIPS BE is the sole Drobo with GF($2^8$) `PQStripe`**; all 16 ARM models use `HStripe` + `DRStripe` RDP only), and Immortal PMU + SuperCompatible tooling covers **10 / 10 modern TI MSP430 ARM32 models**. Community disk-pack metadata dumps (`DIS` + `RMMD` + `ZoneTabl`), real hardware flash tests, and teardown photos are welcome for:
- [ ] **Modern ARM32 (`MSP430F2252` / `MSP430F2272`):** `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810n`, `B810i` (live-test our byte-verified `patch_tdf_immortal_pmu.py` & `patch_supercompatible.py` outputs on hardware!).
- [ ] **Legacy / SAN / iSCSI:** `DroboPro`, `Drobo FS`, `B800i`, `Drobo S`, `Gen2`, and MIPS64 Big-Endian `B1200i`.
