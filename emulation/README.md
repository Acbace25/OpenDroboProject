# OpenDrobo Emulation Suite (`emulation/`)

Complete, zero-dependency, cross-platform **Drobo Emulation Hub** for **Windows, macOS, and Linux** — cleanly split into **two purpose-built emulators** (plus our Tier 1–4 real-firmware QEMU `9.2.0` lab), both fully manageable from our unified [**OpenDrobo Web & Android Dashboard (`dashboard/`)**](../dashboard/README.md) AND **Official Drobo Dashboard `3.5.0`**!

## Pick Your Emulator (2 Clean Emulators Inside `emulation/`)

| Emulator | Location | What It Focuses On | Best For |
|---|---|---|---|
| **Emulator #1 — Classic / Legacy Drobo Service** | [**`emulation/drobo-service/`**](./drobo-service/README.md) | **Pure authentic legacy Drobo hardware + Legacy BeyondRAID (zero `OpenBeyondRAID`):** Real mainline Linux I²C `PCA9555` 17-LEDs, staggered bay power, 30s PMU fan keepalive, `GPIO 40` power button shutdown, strictly-RO Legacy BeyondRAID pack host, and Official Dashboard LAN protocol across all 24 profiles | Installing on **mainline Debian 13 on real Drobo 5N/5N2 (`george-debian-drobo-5n`)** or hosting authentic Legacy BeyondRAID packs on Windows/macOS/Linux |
| **Emulator #2 — `OpenBeyondRAID` Virtual Drobo (+ Tier 1–4 QEMU `9.2.0`)** | [**`virtual_drobo_gui.py`**](./virtual_drobo_gui.py) & [**`qemu/`**](./qemu/README.md) | **Next-gen `OpenBeyondRAID` (`OBR1`) Virtual Drobo Appliance** (R/W Playground across all 21 models, Official Dashboard `3.5.0` discovery, NBD, iSCSI, virtual file share) **+ Tier 1–4 real-firmware QEMU `9.2.0`** (10 real Drobo models + custom `ODP-CF` firmwares live-booted!) | Experimenting with the new `OpenBeyondRAID` standard, Official Dashboard `3.5.0` demos, and live-booting real Drobo firmware binaries in QEMU `9.2.0` |

---

## 1. Quick Launch — Desktop GUIs & Standalone Executables

| Platform | 1-Click Script Launcher (Zero `pip install`) | Automated Standalone Release Binary (`release.yml`) |
|---|---|---|
| **Windows (64-bit)** | Double-click [**`launchers/launch_windows.bat`**](./launchers/launch_windows.bat) *(or `py emulation/virtual_drobo_gui.py`)* | `OpenDrobo-Emulator-GUI-win64.exe` *(GUI)* & `OpenDrobo-Virtual-5N-win64.exe` *(CLI)* |
| **macOS (Intel & Apple Silicon via Rosetta 2)** | Double-click [**`launchers/launch_macos.command`**](./launchers/launch_macos.command) *(first time: right-click → Open)* | `OpenDrobo-Emulator-GUI-macos.zip` *(Native `.app`)* & `OpenDrobo-Virtual-5N-macos.zip` |
| **Linux (Desktop or Headless)** | Run [**`launchers/launch_linux.sh`**](./launchers/launch_linux.sh) *(auto-falls back to CLI if headless)* | `opendrobo-emulator-gui-linux-x64` *(GUI)* & `opendrobo-virtual-5n-linux-x64` *(CLI)* |
| **Docker / Linux NAS Appliance** | `docker compose -f emulation/docker/docker-compose.yml up -d --build` | [`docker/Dockerfile`](./docker/Dockerfile) + [`docker/docker-compose.yml`](./docker/docker-compose.yml) |

---

## 2. Seeing Your Emulated Drobo Inside Official Drobo Dashboard `3.5.0` ✅ LIVE-VERIFIED!

> **WORLD-FIRST LIVE PROOF (`2026-12-15`):** Verified live on Windows 11 with unmodified **Official Drobo Dashboard `3.5.0` (`DDService.exe`)** — `OpenDrobo-Virtual-5N | Drobo 5N` (`DRB260101A00001`, Health: `Good`, 4 mixed-size `OBR1` bays `2 MB / 3 MB / 4 MB / 6 MB` + Bay 5 `Empty`) discovered automatically over LAN alongside our embedded OpenDrobo Web Dashboard (`127.0.0.1:8085`)!

1. Launch the GUI (**`launchers/launch_windows.bat`**, **`launch_macos.command`**, or **`launch_linux.sh`**).
2. Leave **Model Profile** set to **`5n`** (or **`5n2`**) and click **`▶ Start Emulated Drobo`**.
3. Open **Official Drobo Dashboard** (on the exact same PC or any other PC/Mac on your LAN!).
4. Watch the GUI's **Live Log**:
   - Official Drobo Dashboard (`DDService.exe`) broadcasts a 306-byte `DRINETTM` packet on **UDP `5002`** containing its dynamic TCP callback port at bytes `[12:14]`.
   - Our emulator executes the **exact `/sbin/nasd` (`SledDiscoveryAgent::run`, `0x39794..0x39e00`) TCP callback** back to `DDService.exe`, sending the verified 294-byte `DRINASD\0` announcement (`ver=1`, `len=0x126`, `flags=0x0C`, `num_addrs=2`, `our_ip:5000`, `our_ip:5001`, and valid hex product-ID serial `DRB260101A00001` where `01A` = `0x1A` = Drobo 5N per `DDService.exe` `DNASAutoDiscoveryThread` @ `0x00548d7c`!).
   - Official Drobo Dashboard connects straight to **TCP `5000`** (`<ESATMUpdate>`) and **TCP `5001`** (`<TMCmd>`), displays your Virtual Drobo 5N's drive bays & capacity, and clicking **Blink Lights** in Official Drobo Dashboard **blinks the virtual front-panel LEDs live in our GUI**!
   - **Embedded OpenDrobo Web Dashboard:** Leave **`Auto-Host OpenDrobo Web Dashboard (127.0.0.1:8085)`** checked (default) and click **`Open OpenDrobo Web Dashboard`** — the GUI automatically hosts the full Web Dashboard in-process with zero extra terminals!

### Honest Note: Drobo 5N / 5N2 vs Drobo 5D in Official Drobo Dashboard

- **Drobo 5N / 5N2 (LAN):** Discovered **100% natively with zero drivers** by Official Drobo Dashboard on Windows/macOS AND by OpenDrobo Web Dashboard + Android App!
- **Drobo 5D (`--model 5d`):** Physical Drobo 5Ds connect over USB 3.0 / Thunderbolt SCSI (`VID 0x19B9`, `PID 0x4D10`, SCSI Mode Page `0x3A`). Because Windows/macOS do not allow an unsigned user-space `.exe` to inject fake USB/Thunderbolt SCSI hardware into the kernel, selecting `5d` runs a **simulated Drobo 5D profile over the LAN bridge** (visible in OpenDrobo Web Dashboard and protocol tests). To see your emulated Drobo pop up inside **Official Drobo Dashboard**, choose **`5n`** or **`5n2`**!

---

## 3. Two Strictly Separated Storage Modes

| Mode | How to Select | What It Does & Safety Guarantee |
|---|---|---|
| **Mode A — `OpenBeyondRAID v1` (`OBR1`) R/W Playground** | Default (`--dir ./my_pool`) | Creates a real mixed-size `OBR1` CoW pool (`2+3+4+6 MiB`) with live bit-rot injection, CRC32C self-healing `scrub`, online `+ Add Bay`, simulated `Pull Bay` + `Rebuild`, crash-safe `SDR ↔ DDR` `relayout`, live Tier 1 `MSP430F2252` PMU emulation (`1.0.0x307C`, `0` flash unlocks), and optional Read/Write NBD (`--nbd-port 10810`). |
| **Mode B — Dead-Chassis Legacy BeyondRAID Auto-Detect (RO)** | GUI radio button or `--legacy-auto` / `--legacy-disks ...` | Chassis died? Plug your original BeyondRAID drives into any USB/SATA caddy (or pick `.img` clones). Opens your real dead Drobo's pack **STRICTLY READ-ONLY** via `beyondraid.recovery`, brings it back into Official & OpenDrobo Dashboards with real bays/capacities/layout, hard-locks all writes OFF, and optionally serves strictly **Read-Only NBD** (`--nbd-port 10809`)! |

---

## 4. Complete 4-Tier Emulation Architecture (`emulation/`)

| File | Emulation Tier | What It Does | Automated Tests |
|---|---|---|---|
| [`virtual_drobo.py`](./virtual_drobo.py) | **Virtual Appliance** | All **21 Drobo Models** (`DDService.exe` `0x004cf0e0` serial hex IDs: 8 Official LAN NAS + 12 DAS/SAN + DroboShare binary `sledd` v1.1.2) + `OBR1` R/W Playground + Dead-Chassis Legacy RO + NBD + Virtual Share + optional RFC 3720 iSCSI (`--iscsi-port 3260`) | [`tools/test_virtual_drobo.py`](../tools/test_virtual_drobo.py) |
| [`virtual_drobo_gui.py`](./virtual_drobo_gui.py) | **Desktop GUI** | Cross-platform Tkinter GUI with animated 4/5/8/12-bay 17-LED Drobo front panel, auto-hosted OpenDrobo Web Dashboard (`127.0.0.1:8085`), live Official Dashboard log, `vxworks>` console & Playground controls | [`tools/test_virtual_drobo.py`](../tools/test_virtual_drobo.py) |
| [`drobo_scsi_iscsi.py`](./drobo_scsi_iscsi.py) | **Native SCSI & iSCSI (`TCP 3260`)** | Pure-Python **RFC 3720 iSCSI Target (`TCP 3260`)** + byte-verified **Drobo Mode Page `0x3A`** (`0x01`/`0x02`/`0x03`/`0x05`/`0x08`/`0x09`/`0x0B`/`0x33`) + **`0xEA` Vendor SYSOP** for all 12 DAS & SAN models (`5D`, `5D3`, `5C`, `Mini`, `Gen3`, `Gen2`, `S`, `8D`, `Pro`, `B800i`, `B810i`, `B1200i`) | [`tools/test_full_emulation_and_verifier.py`](../tools/test_full_emulation_and_verifier.py) |
| [`firmware_verifier.py`](./firmware_verifier.py) | **4-Tier Pre-Flash Verifier** | Runs ALL 4 emulation tiers on any stock or custom `.tdf`/`.tds` before flashing real silicon (TDIH/DSIH crypto, **live Tier 1 MSP430 CPU boot & `0` `FCTL3` flash-unlock proof**, Tier 2 JFFS2 hardening, Tier 3 `sledd`/`understandLayout`, Tier 4 `+0x20080` remap & MPIC IRQ 43)! | [`tools/test_full_emulation_and_verifier.py`](../tools/test_full_emulation_and_verifier.py) |
| [`all_models_disk_bench.py`](./all_models_disk_bench.py) | **4/5/8/12-Bay Disk Bench** | Automated multi-geometry `OBR1` + Virtual Drobo stress suite across 4-bay (`mini`), 5-bay (`5n`), 8-bay (`b810i` + live 6→8 expansion), & 12-bay (`b1200i`) — proves SDR→DDR relayout, 1B bit-rot CRC32C self-heal, simultaneous 2-drive pull survival, & SCSI `0x3A`/iSCSI parity! | [`tools/test_full_emulation_and_verifier.py`](../tools/test_full_emulation_and_verifier.py) |
| [`legacy_pack_synthesizer.py`](./legacy_pack_synthesizer.py) | **Legacy Pack Synthesizer** | Clean-room **Legacy BeyondRAID Disk-Pack Synthesizer** (`DIS` + `RMMD` + 3-copy `ZoneTabl` + `InfoTabl` + `CATLooku` + `CAT` + `HStripe3/5/7/9` + `DRStripe4/5/8/10` RDP) derived from Ghidra `12.2` `runesa.vxe` decompilation — generates verifiable 4/5/8/12-bay Legacy packs offline! | [`tools/test_full_emulation_and_verifier.py`](../tools/test_full_emulation_and_verifier.py) |
| [`unowned_models_lab.py`](./unowned_models_lab.py) | **Unowned-Models Lab** | Exhaustive **`C(n,2)` double-disk RDP lab** (`6` Mini + `10` 5D + **`28` B800fs** + `6` B1200i pairs), **all 17 unowned & unreleased model protocol checks** (`DDService` hex ID, XML/SCSI 0x3A slots, iSCSI `3260`, RO write-block), & multi-SoC `+0x20080` remap! | [`tools/test_full_emulation_and_verifier.py`](../tools/test_full_emulation_and_verifier.py) |
| [`all_drobos_disk_experiments.py`](./all_drobos_disk_experiments.py) | **All-21-Model Automated Disk Suite** | Runs **all 8 hands-on disk torture experiments** across all 21 models in `~6s`: mixed-size pools + SCSI `0x3A` + VxWorks, bit-rot self-heal scrub, hot drive pull + degraded R/W + rebuild, SDR→DDR + double-pull + 8-bay 3-drive limit proof, dirty power-cut + Immortal PMU, live expansion, ENOSPC + TRIM, & cross-chassis legacy migration! | [`tools/test_full_emulation_and_verifier.py`](../tools/test_full_emulation_and_verifier.py) |
| [`msp430_sim.py`](./msp430_sim.py) | **Tier 1 (PMU Silicon)** | Pure-Python 27-instruction TI **`MSP430F2252` (Family A, 16 KiB), `MSP430F2272` (Family B, 32 KiB), & `MSP430F2132` (B800fs/DroboPro, 8 KiB + virtual `LM95234` I²C)** CPU + `USCI_A0`/`USCI_B0` ISRs + `FCTL3` spy covering **ALL 14 MSP430 Drobo models** | [`tools/test_msp430_sim.py`](../tools/test_msp430_sim.py) + [`tools/test_b800fs_pmu_and_nor.py`](../tools/test_b800fs_pmu_and_nor.py) |
| [`tier2_rootfs_harness.py`](./tier2_rootfs_harness.py) | **Tier 2 (Linux Userland)** | Pure-Python 30 MiB JFFS2 auditor (`~40 ms`) + turnkey `qemu-arm-static` Docker verification kit with `/bin/esa` stub | [`tools/test_emulation_tiers.py`](../tools/test_emulation_tiers.py) |
| [`tier3_unicorn_oracle.py`](./tier3_unicorn_oracle.py) | **Tier 3 (ARM32 Oracle)** | Zero-dep ARM32 `runesa.vxe` ELF parser (`10,464` symbols) + live Unicorn Engine execution for `understandLayout` / `InLabMode` | [`tools/test_emulation_tiers.py`](../tools/test_emulation_tiers.py) |
| [`tier4_armada_xp.py`](./tier4_armada_xp.py) | **Tier 4 (Full `+0x20000` MBus/MPIC)** | Complete Marvell Armada XP/385/Kirkwood MMIO Bus with **live `+0x20080` dynamic `0xD0000000 ↔ 0xF1000000` remap**, **MPIC + `SHMQueue` Doorbell (`+0x20A00`/`+0x21800`)**, **`mvXor` (`+0x60000`)**, `UART0`/`TWSI0-1`/`GPIO`/`Timers`/`mvSata` + Live Dual-CPU `UART2 ↔ MSP430` Bridge | [`tools/test_tier4_armada_xp.py`](../tools/test_tier4_armada_xp.py) |
| [`vxworks_emu.py`](./vxworks_emu.py) | **VxWorks 6.8 + `runesa.vxe`** | Zero-dep `VXI2` (`27,921` kernel syms) + `RTPI` (`10,464` syms) ELF inspector, interactive `vxworks>` shell (`i`, `lkup`, `InLabMode`, `setWatermarks`, `mmio`, live `UART2 ↔ MSP430` `pmu`) & optional Unicorn `SVC 0x1a52` harness | [`tools/test_vxworks_emu.py`](../tools/test_vxworks_emu.py) |
| [`drobo-service/`](./drobo-service/README.md) | **Emulator #1 (Classic / Legacy Drobo)** | Pure authentic legacy Drobo hardware daemon + Desktop GUI (`george-debian-drobo-5n` I²C/GPIO/MSP430 + strictly-RO Legacy BeyondRAID + Official Dashboard LAN protocol across all 24 profiles — zero `OpenBeyondRAID`) | [`drobo-service/test_drobo_service.py`](./drobo-service/test_drobo_service.py) (`5/5` PASS) |
| [`linux-nas-appliance/`](./linux-nas-appliance/README.md) | **Universal Linux NAS Appliance** 🆕 | Zero-dependency turnkey installer (`install_linux_nas.sh` + `opendrobo_nas_appliance.py`) for **Netgear ReadyNAS OS 6 (ARMv7/x86_64)**, Synology, QNAP, OMV, Debian & Raspberry Pi — runs `OBR1` R/W, strictly-RO Legacy BeyondRAID packs, optional Rust `OBR2`, RFC 3720 iSCSI, NBD, and Official Drobo Dashboard LAN with ReadyNAS `md0` OS-protection guards! | [`linux-nas-appliance/test_linux_nas_appliance.py`](./linux-nas-appliance/test_linux_nas_appliance.py) |
| [`qemu/`](./qemu/README.md) | **Tier 4 Multi-SoC QEMU `9.2.0`** | **11 modular QEMU `9.2.0` C drivers + 2 patches** (`drobo-armada-xp`, `drobo-armada-xp-amp`, `drobo-armada-385`, **`drobo-mv78200`**, `drobo-kirkwood`) + `Dockerfile` + `pmu_uart2_bridge.py` + `run_tier4_qemu.py` — **live-verified booting 11 real Drobo models, custom `ODP-CF` firmwares (incl. `B800fs` & `5D`), AND Simultaneous Dual-OS AMP!** | [`tools/test_tier4_armada_xp.py`](../tools/test_tier4_armada_xp.py) |

See also:
- [**Emulation Cookbook, 14 Scenario Presets, JSON Configs & "Do I Need UART?" Guide (`docs/emulation/cookbook-and-configs.md`)**](../docs/emulation/cookbook-and-configs.md) 🆕
- [**4-Tier Pre-Flash Firmware Verification & Drobo SCSI / iSCSI Guide**](../docs/emulation/firmware-verification-and-scsi-guide.md)
- [**All-Models Drobo Firmware, SoC Silicon & Protocol RE Atlas**](../docs/stock-firmware-analysis/all-models-firmware-and-soc-re-atlas.md)
- [**Complete 18-Model Emulation Hub & Worked Examples**](../docs/emulation/README.md)
- [**VxWorks 6.8 & Tier 4 Armada XP Deep Technical Guide**](../docs/emulation/vxworks-and-tier4-guide.md)
- [**Drobo Hardware & Firmware Emulation Feasibility Study**](../docs/research/emulation-feasibility.md)
- [**Running `OpenBeyondRAID v1` & Virtual Drobo on Modern NAS Platforms & PCs**](../docs/guides/openbeyondraid-nas-and-appliance.md)
