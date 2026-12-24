# OpenDroboProject Roadmap (Active & Upcoming To-Do)

Forward-looking roadmap for **`Acbace25/OpenDroboProject`**. Because Phases 1, 2, 2.5, 4 (Stages 4A–4D), and our `5N` / `5N2` / `5D` Immortal PMU `v124` + SuperCompatible + Hardened Custom Firmware + Web Dashboard `v2.1` + Auto-Built Android `v2.3` `.apk` milestones are **already completed and verified**, all finished work lives in [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md) so this page tracks **only what is genuinely left to build or test on hardware**.

- ✅ **Already Completed Milestones:** See [**`ROADMAP-COMPLETED.md`**](ROADMAP-COMPLETED.md)
- 📋 **Per-Device Dumps, Proof & Next-Dump Checklist:** See [**`devices/testing-tracker.md`**](devices/testing-tracker.md)
- 📜 **Full Release History (`v0.1` → `v1.61`):** See [**`CHANGELOG.md`**](CHANGELOG.md)

---

## 1. Active Hardware Bench Queue (Owned Units on Acbace25's Bench)

- [ ] **Drobo B800fs / ProFS (`Fugitoid`, 8-Bay NAS — Static RE `FW 2.1.8`, Reversible Root SSH & Physical Teardown Complete; UART / Custom `.tdf` & 6–8 Bay Packs Next!):**
  - ✅ **Static Binary Proof Complete:** Deep RE of `B800fs 2.1.8` proved `B800fs` (`Fugitoid`) compiles **ZERO `PQStripe`** — ONLY `HStripe` (6 classes) and `DRStripe` (`XOR2DWindow` RDP, 6 classes), meaning our existing Stage 4A–4D recovery engine already covers 100% of `B800fs`'s compiled parity algorithms ([`all-models-beyondraid-and-internals-discoveries.md`](docs/stock-firmware-analysis/all-models-beyondraid-and-internals-discoveries.md))!
  - ✅ **Zero-Teardown Reversible Root SSH (`Dropbear v0.52`) & Active-Bank CFI NOR Backup Complete (`2026-12-22`, PR #13 by [`@iGino`](https://github.com/iGino)):** Live-verified on `FW 2.1.8` (including survival across factory reset) in [`devices/drobo-b800fs/access/README.md`](devices/drobo-b800fs/access/README.md) — fixed both stock community-app bugs (RSA-only host key + guarded `service.subr`) and documented clean `dd` backup of active `/dev/mtd{0,1,2}`!
  - ✅ **Full Physical Teardown & 50 MP Silicon BOM Complete (`2026-12-22`, Acbace25):** 48 EXIF-stripped photos (37 step-by-step + 11 silicon macro close-ups) published in [`devices/drobo-b800fs/hardware-teardown/README.md`](devices/drobo-b800fs/hardware-teardown/README.md) — physically confirmed `DroboPro MB/BP V3.1`, **`U47 = TI MSP430F2132`** PMU, **`U5 = Spansion S29GL512P11TFI01` `64 MiB` CFI NOR** (confirming `@iGino`'s Issue #10 `mtdparts`!), **`2× Marvell 88SX7042`** (8 native SATA lanes), **`Marvell 88E1121R`** dual GbE, `FSP180-1H01` `180 W` PSU, `55-002011-01` `7500 mAh` battery, `2× PCA9555` + `2× LM95234` backplane, and `J2`/`J3` dual UARTs + `CON1` JTAG + `J13`!
  - Next on physical hardware: capture dual `J2`/`J3` 3.3 V UART logs + U-Boot `printenv` + full `64 MiB` NOR (incl. inactive 2nd bank), verify `J13` → `U47` `MSP430F2132` continuity, build hardened B800fs custom `.tdf` firmware, and validate live 6- to 8-bay BeyondRAID disk packs (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8` — coordinating with `@iGino` in Issue #10).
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
- [ ] **Android App (`dashboard/android/`) Live Bench Polish (`v2.3` Auto-Built `.apk` + Dynamic 4/5/8/12-Bay + `VIRTUAL OBR1` + PC/5D Relay Already Live!):**
  - Live-verify `v2.3` direct Wi-Fi (`5N`/`5N2`/`B810n`/Virtual Drobo) and `PC/5D Relay` (`http://<PC_IP>:8085`) on physical Android hardware, and optionally add a Fleet Switcher tab inside the Android UI.
- [ ] **Hardware Bench Execution Using Turnkey [`tools/bench_capture_kit.py`](tools/bench_capture_kit.py):**
  - All prep scripts (`01_backup_nor_flash.sh`, `02_verify_universal_5d_usb.sh`, `verify_onbox_ntfs_ro.sh`, and B800fs 6–8 bay + `PQStripe` checklists) are ready — next step is physical bench execution on owned hardware above!
- [x] **`OpenBeyondRAID` Native Rust `OBR1`/`OBR2` Multi-Gigabit Engine (`t = 1..=4`), Read-Only Linux 5D Daemon & GPUI Desktop App (PR #8 by [`@ricotrevisan`](https://github.com/ricotrevisan) — ✅ MERGED!):**
  - Native Rust [`rust/openbeyondraid/`](rust/openbeyondraid/README.md) (`13.8 GB/s` CRC32C, `6.4 GB/s` `SSSE3` SIMD `GF(2^8)`, `OBR2` `t = 1..=4` SDR/DDR/TDR/QDR Cauchy RS, `zstd`-compressed CoW metadata trees, R/W NBD & `ublk` dispatcher), strictly read-only Linux `SG_IO` Drobo 5D daemon (`rust/opendrobo-daemon/`), and 11-theme native GPUI desktop Hardware Bench ([`rust/opendrobo-app/`](rust/opendrobo-app/README.md), macOS Apple Silicon + Intel ZIPs in `release.yml`). Next follow-up: multi-chunk `OBR2` manifests for >100 TB scale & Windows positional I/O support in Rust.
- [ ] **Emulation Tier 4 Simultaneous Dual-OS AMP `SHMQueue` Bring-Up (Optional Long-Term):**
  - ✅ **Tier 4 / Phase 4 Single-OS Real-Firmware Boots Now LIVE-PROVEN in Compiled Upstream QEMU `9.2.0`!** All 10 modular Marvell C drivers (`emulation/qemu/hw/arm/` — adding `armada_xp_spi.c`, `armada_xp_pcie_usb3380.c`, Marvell PJ4B CP15 ARMv7 mode, MPIC `+0x210A0` one-hot group/bitmask encoding, 3× Marvell EHCI, `64 MiB` CFI NOR, and `-M drobo-armada-xp-amp`) + turnkey [`run_tier4_qemu.py`](emulation/qemu/run_tier4_qemu.py) now boot unmodified Drobo 5N `LXKI.zImage` + `LXFS.jffs2` to a live `/ #` root shell, unmodified Drobo 5N `UBSW.bin` talking live over `UART2` to Tier 1 `MSP430F2252` (`"1.0.0x307C"`), and unmodified `VXI2.bin` (`VxWorks 6.8` `WIND 2.13`) across `5N`, `5N2`, and `5D`!
  - Remaining optional research: boot Core 0 `VXI2.bin` + `runesa.vxe` simultaneously with Cores 1–3 `LXKI.zImage` in one QEMU instance to complete the live `0x7BFFC000` `SHMQueue` ring handoff.
- ✅ **BeyondRAID `PQStripe*` Question CLOSED (Ghidra `12.2` Definitive Cross-Architecture Proof!):**
  - **All 16 ARM Drobo models** (`5N`/`5N2`/`5D`/`5D3`/`8D`/`B810n`/`B810i`/`Mini`/`5C`/`Gen3`/`B800fs`/`B800i`/`DroboFS`/`DroboPro`/`Drobo S`/`Gen2`) compile **ZERO `PQStripe` or Galois-Field functions** — 100% of ARM Dual-Disk Redundancy uses Corbett et al. Row-Diagonal Parity (`XOR2DWindow`, already 100% supported & verified in `beyondraid/recovery/` up to `DRStripe10`!).
  - **Drobo B1200i (`Gort`, Cavium Octeon MIPS BE)** is the **sole exception**: Ghidra `12.2` decompilation of B1200i's embedded `runesa.vxe` (`82,480` symbols) & `/vxWorks` (`16,992` symbols) proved **LIVE hardware GF($2^8$) Reed-Solomon `PQStripe4..PQStripe10`** (`ZoneManager::RecoverPQStripeBlockDual @ 0x615670` + `cvmrc_raid6_recover_2datablocks @ 0xc1895d84`, Layout Major `3`: `3/1` & `3/2`) — fully documented in [`b1200i-drobos-gen2-deep-re.md`](docs/stock-firmware-analysis/b1200i-drobos-gen2-deep-re.md)!

---

## 4. Community Hardware Expansion (Remaining 13 of 17 Models)

Binary/firmware static analysis is **17 / 17 complete**, and Immortal PMU + SuperCompatible tooling now covers **10 / 10 modern TI MSP430 ARM32 models**. Community disk-pack metadata dumps (`DIS` + `RMMD` + `ZoneTabl`), real hardware flash tests, and teardown photos are welcome for:
- [ ] **Modern ARM32 (`MSP430F2252` / `MSP430F2272`):** `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810n`, `B810i` (live-test our byte-verified `patch_tdf_immortal_pmu.py` & `patch_supercompatible.py` outputs on hardware!).
- [ ] **Legacy / SAN / iSCSI:** `DroboPro`, `Drobo FS`, `B800i`, `Drobo S`, `Gen2`, and MIPS64 Big-Endian `B1200i`.
