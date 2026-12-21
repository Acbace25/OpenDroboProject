# OpenDroboProject

**Free, open-source data recovery and hardware preservation for Drobo storage devices** — licensed under **GNU GPL-3.0**.

If your Drobo died, you don't need to buy an overpriced replacement chassis or pay steep commercial recovery fees. Plug your surviving drives into any regular PC or USB/SATA drive caddy and recover your files **strictly read-only** — in any bay order, across mixed drive sizes, even with 1 or 2 failed drives.

> **Latest Release — `v1.62` (WORLD-FIRST Tier 4 Real-Firmware QEMU `9.2.0` Live Boots Across 10 Drobo Models + Custom `ODP-CF`, Emulator #1 Classic Drobo Service inside `emulation/drobo-service/`, 7 Unreleased Drobo Models Forensics & 6-Package Ghidra Deep RE — Zero Encryption Proof, Allocation/Scavenger Engine, Subpage `0x35` Port & Drobo S FPGA!):**
> - **WORLD-FIRST Tier 4 Live Upstream QEMU `9.2.0` Real-Firmware Boots Across 10 Drobo Models + Custom `ODP-CF` ([`emulation/qemu/`](emulation/qemu/README.md), [`run_tier4_qemu.py`](emulation/qemu/run_tier4_qemu.py)):** Compiled real upstream QEMU `9.2.0` with **10 modular Marvell C drivers** (`MBus`, 4-CPU `MPIC`, `Timers`, `SPI NOR`, `TWSI`, `GPIO`, `PCIe USB3380`, `mvXor`, `mvSata`) and live-booted **10 real Drobo models + our own custom `ODP-CF` firmwares**: `5N` & `5N2` Linux `3.2.96-3` `/ #` shells + `VxWorks 6.8` (`WIND 2.13`) + U-Boot↔Tier 1 `MSP430F2252` (`"1.0.0x307C"`, `0` flash unlocks), `5C` (`VxWorks 6.8 WIND 2.13` banner!), `5D`, `5D3` (`2 GB`), `8D` (`2 GB`), `Mini`, `B810n` (`Linux 3.2.58-2`), `B810i`, and `DroboShare` (`DS-ODP-CF` `Linux 2.6.12.6-arm1`)!
> - **Clean App Split — One Unified Dashboard + Two Dedicated Emulators Inside `emulation/` ([`emulation/drobo-service/`](emulation/drobo-service/README.md), [`emulation/README.md`](emulation/README.md)):** Built **Emulator #1 (`emulation/drobo-service/`)** purely for classic Drobo hardware & strictly-RO Legacy BeyondRAID (`george-debian-drobo-5n` mainline Debian 13 I²C `PCA9555` 17-LEDs, staggered bay power, 30s PMU fan keepalive, `GPIO 40` power button + Win/macOS/Linux Desktop GUI & Official Dashboard LAN protocol across all 24 profiles, zero `OpenBeyondRAID`), cleanly separated from **Emulator #2 (`emulation/virtual_drobo_gui.py` + `emulation/qemu/`)** for `OpenBeyondRAID` (`OBR1`) & real-firmware QEMU — with **one unified Web/Android Dashboard** supporting all real AND emulated Drobos!
> - **7 Unreleased & Cancelled Drobo Models Forensics ([`unreleased-drobo-models-forensics.md`](docs/stock-firmware-analysis/unreleased-drobo-models-forensics.md)):** Byte-verified all 4 named unreleased `ESADeviceTypes` (`Drobo 8N` = `Eve`, `B820n` = `Krymax`, `B820i`, `Drobo 8i` = `WALL_E`) plus 3 newly uncovered prototypes (`Chase` PID `01B`, orphaned `10slot` 8+2-bay dual-PSU artwork, `Bishop+`/`DroboNas+`) and proved all 10 modern models run Marvell Armada XP (`MV78130`–`MV78460`).
> - **6-Package Ghidra `12.2` Deep RE, Live Tools & Community `xsrf/Drobo5N` Hardware Integration (`docs/stock-firmware-analysis/`, `docs/beyondraid/`, `devices/drobo-5n/`):** Disproved the rumored hidden ATA SMART tunnel & mapped `DiskOp` (`0xE1`/`0xE2`), ported live **SCSI Subpage `0x35`** (`ESASlotInfo2`: SMART temp, SSD wear %, `RPM / 200`, credit `@ricotrevisan`) to Web Dashboard & Emulator, decompiled BeyondRAID's **generative allocation, relayout & `ClusterScavenger` engine**, proved **ZERO native BeyondRAID volume encryption at rest across all 18 models** + cracked the shared LCG auth keystream (`0x348A7D74`), decoded `Drobo S`'s Xilinx Virtex-5 (`XC5VLX20T`) FPGA bitstream + U-Boot board specs, shipped a turnkey Docker + `vermagic` on-box foreign-pack kernel kit, and integrated [`xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N)'s **5-for-5 multi-lab `0xF32C = 0x0000` proof**, `U13`/`U15` backplane pinout fix in `emulation/drobo-service/`, `Info C` boot/reset counters, and `88SE9120` `Q1`/`Q2` `1.0 V` SATA rail repair guide. See [**`CHANGELOG.md`**](CHANGELOG.md) for complete notes!

### 30-Second Quick Start — What Do You Need To Do?

| Your Situation | Recommended Starting Point | What You Get |
|---|---|---|
| **Dead Drobo 5N** (5-bay NAS, `ext4`) | Plug surviving drives into a USB/SATA caddy → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (Admin) or [`recover_linux.sh`](beyondraid/recovery/launchers/recover_linux.sh) | Mounts your files read-only as **`R:\`** in Windows Explorer (or **`/dev/nbd0`** on Linux) — zero Drobo required! |
| **Dead Drobo 5D** (5-bay USB/TB, `NTFS`) | Plug surviving drives into a USB/SATA caddy → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (Admin) or `python -m beyondraid.recovery gui` | Mounts **`R:\`** or opens the Desktop GUI — handles mixed drive sizes & mSATA cache automatically! |
| **Working Drobo 5N / 5N2 / 5D** (prevent battery-brick death, harden zero phone-home, OR unlock cross-model disk packs!) | **Pick your exact OpenDrobo `.tdf` firmware** (no soldering — installs via official Drobo Dashboard!):<br>• **Pure stock + Immortal PMU only (✅ live-verified):** [`5N pmu/`](devices/drobo-5n/pmu/README.md) · [`5N2 pmu/`](devices/drobo-5n2/pmu/README.md) · [`5D pmu/`](devices/drobo-5d/pmu/README.md)<br>• **⭐ Hardened `*-ODP-CF-*` Custom Firmwares (Immortal PMU + Zero Phone-Home + 17-LED/Cylon + optional SuperCompatible & SSH — ✅ 6/6 LIVE PROVEN!):** [**Step-by-Step Guide**](docs/guides/supercompatible-cross-model-guide.md) · [**`5N-ODP-CF-*`**](devices/drobo-5n/custom-firmware/README.md) · [**`5N2-ODP-CF-*`**](devices/drobo-5n2/custom-firmware/README.md) · [**`5D-ODP-CF-*`**](devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) | Permanently stops `MSP430F2252` brownout bricking (`App_Immortal_v124`), blocks dead Drobo/Google telemetry & UDP `4999`, unlocks cross-model BeyondRAID packs (`--preserve-dis`), **AND lets you browse 5D `NTFS` packs via 5N/5N2 or 5N/5N2 `ext4` packs via 5D straight in Windows File Explorer (`R:\`)!** |
| **Dead Drobo Motherboard** (no front lights, full-speed fan, blinking rear green LED) | **Don't throw it away!** Read our [**PMU Family Hub**](devices/pmu/armada-xp-msp430f2252/README.md) & per-model revival guides: [**`5N`**](devices/drobo-5n/hardware-recovery/README.md) · [**`5N2`**](devices/drobo-5n2/hardware-recovery/README.md) · [**`5D`**](devices/drobo-5d/hardware-recovery/README.md) | **4-for-4 dead boards (`5N`, `5N2` ×2, `5D`) revived to Dashboard!** Exact 1×4 Spy-Bi-Wire + Blue Jumper pinout, OEM battery catalog, dumper & hands-free flasher (`tools/msp430-pmu/`). |
| **Working Drobo 5N / 5N2 / 5D** (want modern control, hardening or custom firmware comparison) | Try the [**OpenDrobo Web Dashboard**](dashboard/web/README.md) / [**Android App**](dashboard/android/README.md) or browse each device's **Custom Firmware Hub**: [**`5N`**](devices/drobo-5n/custom-firmware/README.md) · [**`5N2`**](devices/drobo-5n2/custom-firmware/README.md) · [**`5D`**](devices/drobo-5d/custom-firmware/README.md) | Clear side-by-side picker for every OpenDrobo `.tdf`, local browser/phone control, zero phone-home, 17-LED Studio & UPS auto-shutdown! |
| **Emulate Classic Drobo OR Next-Gen `OpenBeyondRAID` (+ Real-Firmware QEMU `9.2.0`)** | [**`emulation/`**](emulation/README.md) has **2 clear emulators:**<br>• **Emulator #1 (Classic Drobo):** [**`emulation/drobo-service/`**](emulation/drobo-service/README.md) *(pure legacy Drobo hardware + Legacy BeyondRAID — ideal for `george-debian-drobo-5n` Debian 13 or Win/macOS/Linux)*<br>• **Emulator #2 (`OpenBeyondRAID` + QEMU `9.2.0`):** [**`emulation/virtual_drobo_gui.py`**](emulation/README.md) & [**`emulation/qemu/`**](emulation/qemu/README.md) *(all 21 models, `OBR1` R/W Playground, & 10 real models live-booted in QEMU `9.2.0`!)* | Clear split between authentic classic Drobo hardware/BeyondRAID emulation and the new `OpenBeyondRAID` standard — and **both** appear in our unified Web/Android Dashboard AND Official Drobo Dashboard `3.5.0`! |

### Which App Does What? (Clear Project Map)

OpenDroboProject keeps every app's job simple and distinct: **one Dashboard** for all Drobos (real or emulated), **two Emulators** inside `emulation/` (Classic Drobo vs. new `OpenBeyondRAID`), plus Recovery and `@ricotrevisan`'s Rust Workbench:

| App | Best For | Platforms & Release Assets | Key Capabilities |
|---|---|---|---|
| **1. Dashboard — [Web Dashboard](dashboard/web/README.md) + [Android App](dashboard/android/README.md)** | **Unified control for ALL Drobos** — both **real hardware** (`5N`, `5N2`, `5D`, `5D3`, `Mini`, `5C`, `B800fs`, `DroboShare`, etc.) **AND both of our emulators** | **Windows** (`.exe`), **macOS** (`.zip`), **Linux** (binary + Docker), **Android** (`.apk`) | Complete replacement for Official Drobo Dashboard: LAN NAS + USB/TB DAS control, 4/5/8/12-bay panel, 17-LED Studio, VxWorks console, Power/Standby, DroboDR, Lifetime Stats, Custom `.tdf`/`.tds` Audit & Flasher |
| **2. Emulator #1 — [Classic / Legacy Drobo Service (`emulation/drobo-service/`)](emulation/drobo-service/README.md)** 🆕 | **Pure classic Drobo hardware & Legacy BeyondRAID** (zero `OpenBeyondRAID`) — e.g. **mainline Debian 13 on real Drobo 5N/5N2 (`george-debian-drobo-5n`)** or Win/macOS/Linux | **Debian 13 ARMv7 (`systemd`)**, **Windows** (`.exe`), **macOS** (`.zip`), **Linux x64** | Authentic legacy Drobo hardware daemon + Desktop GUI: real I²C `PCA9555` 17-LEDs, staggered bay power, 30s PMU fan keepalive, `GPIO 40` power button shutdown, strictly-RO Legacy BeyondRAID pack host, & Official Dashboard LAN protocol across all 24 profiles |
| **3. Emulator #2 — [`OpenBeyondRAID` Virtual Drobo (`emulation/`)](emulation/README.md) + [Real-Firmware QEMU `9.2.0` (`emulation/qemu/`)](emulation/qemu/README.md)** | **New `OpenBeyondRAID` (`OBR1`) standard Virtual Drobo** (all 21 models) + **booting real Drobo firmware binaries** in upstream QEMU `9.2.0` | **Windows** (`.exe`), **macOS** (`.app.zip`), **Linux** (binary + Docker) | Mixed-size `OBR1` R/W Playground (Official Dashboard `3.5.0` discovery, bit-rot self-heal, live expansion, NBD, iSCSI, Tier 1 MSP430 sim) + Tier 4 QEMU `9.2.0` live-booting 10 real Drobo models & custom `ODP-CF` firmwares |
| **4. [OpenDrobo Hardware Bench (`rust/opendrobo-app`)](rust/opendrobo-app/README.md)** *(by `@ricotrevisan`)* | **Native Rust `OpenBeyondRAID` (`OBR1`/`OBR2`, `t = 1..=4`) workbench** & **strictly read-only remote Drobo 5D monitoring over Tailscale** | **macOS** native `.app` (`arm64` & `x86_64`), **Linux `x86_64`** (`.tar.gz`) | Native GPUI desktop UI (11 themes), hardware-accelerated Rust `OBR1`/`OBR2` pools (`13.8 GB/s` CRC32C, `6.4 GB/s` SIMD), and compile-time strictly read-only Linux `SG_IO` 5D telemetry |

> **Simple rule of thumb:** **Dashboard** (`dashboard/`) manages *any* Drobo (real or emulated). Inside **`emulation/`**, pick **`emulation/drobo-service/`** for **classic Drobo hardware / Legacy BeyondRAID** (including `george-debian-drobo-5n`), or **`emulation/virtual_drobo_gui.py`** for the **new `OpenBeyondRAID` Virtual Drobo & Tier 4 QEMU `9.2.0`**. Need one-shot dead-chassis data recovery? Use **`beyondraid/recovery/`**. Want the native Rust `OBR1`/`OBR2` bench? Use **`rust/opendrobo-app/`**!

### Which Storage Engine Should I Use? (Legacy Recovery vs. Python `OBR1` vs. Rust `OBR1`/`OBR2`)

| Your Goal | Use This Stack | Maturity & Safety Label |
|---|---|---|
| **Recover files from a real dead Drobo** (`5N`, `5N2`, `5D`, `5D3`, `B800fs`, etc.) | [**Legacy BeyondRAID Recovery (`beyondraid/recovery/`)**](beyondraid/recovery/README.md) — Python 3, zero external deps | ✅ **Production-Trusted, Strictly Read-Only** (`91/91` live hardware SHA-256 verified, zero-write assertions) |
| **Learn, emulate, or script `OpenBeyondRAID v1` (`OBR1`)** in zero-dependency Python / Virtual Drobo Playground | [**Python `OBR1` (`beyondraid/open_beyondraid/`)**](beyondraid/open_beyondraid/README.md) + [**Virtual Drobo (`emulation/`)**](emulation/README.md) | 🧪 **Reference Prototype & Playground** (cross-platform pure Python, R/W NBD, 250-cycle crash-tested) |
| **High-speed native `OBR1`/`OBR2` (`t = 1..=4` SDR/DDR/TDR/QDR) bench & future NAS appliance** | [**Rust `OpenBeyondRAID` (`rust/openbeyondraid/`)**](rust/openbeyondraid/README.md) *(by `@ricotrevisan`)* | 🔬 **Lab / Research Preview for Write Paths** (`13.8 GB/s` CRC32C, `6.4 GB/s` SIMD; keep backups until multi-TB field soak testing is complete!) |

> [!WARNING]
> **USE STRICTLY AT YOUR OWN RISK — NO WARRANTY / NO LIABILITY:**
> This project provides experimental reverse-engineered tools, hardware guides, and custom firmware (`.tdf`). **The author and contributors are NOT responsible or liable for anything that breaks** — including bricked devices, hardware damage, security exposure, or data loss. For failing drives, always clone them to `.img` files first and recover from the clones. Provided **"AS IS"** under **GNU GPL-3.0 (Sections 15–16)**.

---



https://github.com/user-attachments/assets/5c9210f0-2b78-4a33-8d9e-628313693e38


https://github.com/user-attachments/assets/859bdd73-e464-4caf-be24-c511639d9977




## About OpenDroboProject

**OpenDroboProject** is a community hobby project dedicated to keeping Drobo hardware out of landfills and keeping owners' data accessible forever.

It started with one practical goal — **free, hardware-free data recovery** for BeyondRAID disk packs — and has grown into an open toolkit and technical wiki covering:
- **Plug-and-play read-only data recovery** (Desktop GUI, Windows `R:\` drive mount, Linux `/dev/nbd0` block mount, and CLI — zero external Python dependencies).
- **Self-hosted Drobo Dashboard replacements** (local Web Dashboard for 5N + 5D, plus a native Android app).
- **Hardware preservation & repair** (step-by-step teardowns, internal flash DOM backups, LED/I²C maps, custom hardened 5N firmware, and our active MSP430 dead-motherboard rescue).

### What Works Today vs. What's Next

| Status | What Works Today | What's Next / Limitations |
|---|---|---|
| ✅ **Ready to Use** | **Hardware-Free Read-Only Data Recovery (`ext4` / `NTFS` / `HFS+` / `exFAT`), Bad-Sector & Journal Resilience & Virtual Drive Mounting:** Recover from `.img` clones or live USB/SATA drive caddies on Windows, Linux, and macOS — via Desktop GUI, CLI, zero-driver read-only **`R:\`** drive (plus `http://127.0.0.1:8089/` for files >50 MB), or hardened Linux **`/dev/nbd0`**. Native zero-dependency readers for **`ext4`, `NTFS`, `HFS+/HFSX`, and `exFAT`**, GNU `ddrescue` mapfiles, backup `RMMD`/`ZoneTabl` healing, bad-sector parity reconstruction, opt-in `hibHdr`/`J1`/`J2` overlays (`@ricotrevisan`), and proven `BFC` mSATA cache safety (`msata-bfc-cache.md`)! | APFS packs can be mounted read-only on Linux/macOS via Stage 4A NBD (`recover_linux.sh`). Live 6–8 bay `B800fs` hardware capture queued next! |
| ✅ **Ready to Use** | **OpenDrobo Dashboards (`Web v2.0` + Auto-Built Android `.apk`), `.tdf` Tooling, 10-Model Patchers & Custom Firmwares:** Self-hosted 8-tab Web Dashboard `v2.0` (Multi-Drobo Fleet Switcher, DroboDR Target Generator, Lifetime Stats `.zip` uploader, `5N`/`5N2` LAN + `5D` USB/TB), auto-built sideloadable Android `.apk`, parallel Windows disk dumper, **10-model Immortal PMU & SuperCompatible patchers** (`5N`, `5N2`, `5D`, `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810n`, `B810i`), and **6/6 live-proven hardened `*-ODP-CF-*` firmwares** (`4.3.0`/`4.3.1` permanently blocked!). | Turnkey Docker cross-compile kit (`tools/extract_nas_kernel_kit.py`) ready to build ARMv7 `fuse.ko`/`ntfs.ko`/`hfsplus.ko` for native on-box `5N`/`5N2` SMB mounting of foreign packs. *(Earlier 5D `v3` LED show experiment remains safely [paused](devices/drobo-5d/custom-firmware/5D-ODP-CF-LED_SHOW_PAUSED/README.md)!)* |
| ✅ **WORLD FIRST!** | **No-Solder "Immortal PMU", 4-for-4 Dead-Board Rescue, Complete `runesa.vxe` + Dashboard RE & `OpenBeyondRAID v1` Stage 4C/4D R/W NBD Engine:** Proved **4-for-4 `0xF32C = 0x0000` + aborted `Info C`** across dead `5N`/`5N2`(×2)/`5D` boards, resurrected all 4, live-verified battery-less AC-pull survival, decompiled `runesa.vxe` (`7,127` funcs) & Official Dashboard `1.8.4–3.6.1`, AND shipped [`OpenBeyondRAID v1`](beyondraid/open_beyondraid/README.md) with a **mountable Read/Write NBD server**, **crash-safe live `SDR ↔ DDR` relayout**, and **8-experiment all-21-model automated VM torture verification**! | Next: live hardware 6–8 bay capture on Acbace25's **8-bay `Drobo B800fs`** and `CON5` UART / 5D USB test on **DroboShare** — see [**`ROADMAP.md`**](ROADMAP.md). |

---

## Quickstart — Recover Your Files (Python 3.10+, Zero Dependencies)

> **Important Safety Tip:** Never put drives needing recovery back into a working Drobo (BeyondRAID's background scavenger can permanently wipe deleted blocks). If a drive is making clicking noises or has bad sectors, **clone your drives to `.img` files first** and run recovery only on the copies — see the [Data Recovery Guide](docs/guides/data-recovery.md).

```powershell
# 1. Easiest — Plug drives into a USB/SATA caddy & run the guided launcher:
#    Windows: Right-click beyondraid\recovery\launchers\recover_windows.bat -> Run as administrator
#    Linux  : sudo bash beyondraid/recovery/launchers/recover_linux.sh

# 2. Or use the Desktop GUI (browse folders, test missing drives, extract or mount R:\):
python -m beyondraid.recovery gui

# 3. Or mount directly from CLI (strictly read-only):
python -m beyondraid.recovery live-scan
python -m beyondraid.recovery mount --live-disks --drive R:

# 4. Safe clone-first workflow (recommended for aging/failing drives):
python tools/dump_drobo_disks.py --list
python tools/dump_drobo_disks.py --auto --dest D:\DroboDump
python -m beyondraid.recovery mount --folder D:\DroboDump --drive R:
```

---

## Hardware-Verified Recovery Summary

All recovery results below were verified bit-for-bit (`100%` SHA-256 match) against real physical Drobo hardware — currently **91 / 91 live runs across 2 models (`Drobo 5N` & `Drobo 5D`)**, with **`Drobo 5N2`** (post-PMU revival) and **`Drobo B800fs`** (8-bay) queued next:

| Platform | Verified Configurations | Live Verification Result | Full Breakdown |
|---|---|---|---|
| **Drobo 5N** (`4.2.1`, NAS, `ext4`) | **1–5 bays**, SDR & DDR, healthy + every 1-disk & 2-disk failure (`Mirrored`, `Mirrored3`, `HStripe3/4/5`, `MStripe4`, `DRStripe4/5`) | **53 / 53 runs — 100% SHA-256 Match** (`0` errors) | [Testing Tracker §1](devices/testing-tracker.md#1-drobo-5n-shockwave--5-bay-nas) |
| **Drobo 5D** (`4.2.3`, DAS, `NTFS`) | **3–5 mixed-size bays + mSATA cache**, SDR & DDR, live 90s battery power-cut flush & bad-sector HDD, healthy + every 1-disk & 2-disk failure | **38 / 38 runs — 100% SHA-256 Match** (`0` errors) | [Testing Tracker §2](devices/testing-tracker.md#2-drobo-5d-bumblebee--5-bay-das) |
| **Automated CI & Pre-Push Ship-Gate** (Ubuntu, macOS & Windows) | BeyondRAID RDP parity, `NTFS`/`HFS+`/`exFAT`/`ext4`, `J1`/`J2` replay, Stage 4A NBD/WebDAV, **`OpenBeyondRAID v1` Python + Rust `OBR1`/`OBR2` (`cargo test --workspace`)**, **5-Gate Firmware Preflight Ship-Gate (`tools/test_firmware_preflight.py` — live Tier 1 MSP430 boot + JFFS2/TDS + stock `LXKI` bit-exact proof across ALL 12 shipped custom firmwares!)**, Virtual Drobo 47-opcode parity, Web Dashboard `v2.0`, DroboShare, HDD Self-Healer & Markdown link audit (`1,500+` links) | **100% PASS** (`python tools/run_prepush_checks.py` + GitHub Actions CI + pre-release `preflight-gate`) | [Firmware Preflight Guide](docs/guides/firmware-preflight-testing.md) · [Compatibility Matrix](docs/beyondraid/compatibility-matrix.md) |

---

## Project Wiki & Documentation

### For Users — Recovery, Dashboards & Device Guides
- [**SuperCompatible Cross-Model Guide (`5N` ↔ `5N2` ↔ `5D` in Explorer `R:\`!)**](docs/guides/supercompatible-cross-model-guide.md) 🔥 · [**Recovery Engine & Showcase Guide**](beyondraid/recovery/README.md) · [**Windows & Linux Caddy Launchers**](beyondraid/recovery/launchers/README.md) · [**Safe Cloning & Data Recovery Guide**](docs/guides/data-recovery.md) · [**Complete Recovery CLI Reference**](docs/guides/recovery-cli-reference.md)
- [**OpenDrobo Web Dashboard & Android App (`dashboard/`)**](dashboard/README.md) — 1-click self-hosted [Web Dashboard](dashboard/web/README.md) + native Kotlin [Android App](dashboard/android/README.md).
- [**Device Hubs (`devices/`)**](devices/README.md) — [**Drobo 5N**](devices/drobo-5n/README.md) ([hardware recovery](devices/drobo-5n/hardware-recovery/README.md)) · [**Drobo 5N2**](devices/drobo-5n2/README.md) ([hardware recovery 🔥](devices/drobo-5n2/hardware-recovery/README.md)) · [**Drobo 5D**](devices/drobo-5d/README.md) ([34-photo teardown](devices/drobo-5d/teardown-guide.md) · [hardware recovery](devices/drobo-5d/hardware-recovery/README.md)) · [**DroboShare**](devices/droboshare/README.md) 🆕 · [**Drobo B800fs**](devices/drobo-b800fs/README.md) · [**DroboPro**](devices/drobo-pro/README.md).
- [**Active Roadmap (`ROADMAP.md`)**](ROADMAP.md) · [**Completed Milestones (`ROADMAP-COMPLETED.md`)**](ROADMAP-COMPLETED.md) · [**Device & Dump Testing Tracker**](devices/testing-tracker.md).

### For Engineers & Contributors — Deep-Dive Reverse Engineering
- [**Master Documentation Index (`docs/INDEX.md`)**](docs/INDEX.md) — Full map of every spec, tool, and firmware archive.
- [**PMU Hardware Families (`devices/pmu/`)**](devices/pmu/README.md) 🛡️ — [**Armada XP `MSP430F2252` Family (`5N` · `5N2` · `5D` · `5D3`)**](devices/pmu/armada-xp-msp430f2252/README.md) · [**OEM Battery Pack Catalog (`oem-batteries.md`)**](devices/pmu/oem-batteries.md) 🔋 · [**4-Layer Immortal PMU Options**](devices/pmu/armada-xp-msp430f2252/immortal-pmu.md) · [**No-Solder Stock `4.2.x` `.tdf` Updater**](devices/pmu/armada-xp-msp430f2252/tdf-software-updater.md).
- [**MSP430F2252 PMU Death Proof**](devices/drobo-5n/pmu-battery-and-death-analysis.md) & [**Dead-Board PMU Rescue Guide**](devices/drobo-5n/pmu-recovery.md) — Why Drobo motherboards get stuck with full fan + blinking rear green LED (even with the battery removed!) and how we are reviving them.
- [**`OpenBeyondRAID v1` (`OBR1`) Clean-Room Spec**](docs/beyondraid/open-beyondraid-v1-spec.md) & [**Reference Prototype (`beyondraid/open_beyondraid/`)**](beyondraid/open_beyondraid/README.md) 🆕 — Patent-clean CoW + `CRC32C` + `GF(2^8)` Reed-Solomon `P+Q` mixed-size storage engine prototype!
- [**Drobo Emulation Feasibility Study (`docs/research/emulation-feasibility.md`)**](docs/research/emulation-feasibility.md) 🆕 — 4-tier technical assessment (`MSP430` sim, `qemu-arm-static`, `Unicorn` ARM32 oracle, vs. full `qemu-system-arm` Armada XP `vxWorks`).
- [**BeyondRAID Algorithms & Complete Math**](docs/beyondraid/algorithms-and-math.md) · [**Firmware Features, Self-Healing & Quirks**](docs/beyondraid/features-and-quirks.md) 🆕 · [**`J1`/`J2` Write Journals & `hibHdr` Spec**](docs/beyondraid/journals-and-hibernation.md) · [**Engineering FAQ**](docs/beyondraid/architecture-faq.md) · [**Cross-Chassis Migration & SuperCompatible**](docs/beyondraid/cross-chassis-and-migration.md) · [**Compatibility Matrix**](docs/beyondraid/compatibility-matrix.md).
- [**17-Model Hardware & Firmware Matrix**](devices/all-models-hardware-matrix.md) · [**DroboApps & Dashboard Protocol Catalog**](docs/protocols/droboapps-and-dashboard-catalog.md) · [**All Tools CLI Wiki (`tools/CLI-REFERENCE.md`)**](tools/CLI-REFERENCE.md) · [**5N LED Light-Show Suite**](tools/drobo5n-leds/README.md).

---

## Repository Layout

```text
open-drobo-project/
├── README.md                  # Overview & quickstart
├── CHANGELOG.md               # Release history
├── ROADMAP.md                 # Active roadmap & current #1 focus
├── ROADMAP-COMPLETED.md       # Completed milestones archive
├── CONTRIBUTING.md            # How to contribute PRs, dumps & tests
├── beyondraid/                # Recovery engine (GUI, CLI, NBD/WebDAV mount, launchers) & unit tests
├── dashboard/                 # OpenDrobo Web Dashboard (5N + 5D) & Android app
├── devices/                   # Device hubs, teardowns, DOM backups, firmware archives & PMU guides
├── tools/                     # Disk dumper, .tdf packer, 5N LED suite, CI audit & RE scripts
└── docs/                      # Technical specs, math, FAQ, guides, protocols & legal history
```

---

> ### Disclaimer & AI Transparency Notice
>
> Drobo, BeyondRAID, and related model names are trademarks of Data Robotics, Inc. / their respective owners. This project is independent and not affiliated with or supported by Data Robotics, Inc., Drobo, StorCentric, or Nexsan.
>
> All code, firmware tools, and hardware guides are provided **"AS IS" without warranty** ([GNU GPL-3.0](LICENSE), Sections 15–16) — you assume 100% of the risk when running tools or modifying hardware. This project is developed with AI assistance; because Drobo hardware and BeyondRAID have little public documentation, some technical notes or edge cases may still contain errors until confirmed on more hardware. Corrections, issues, and PRs are always welcome!

## License, Maintainer & Contributors

- **License:** [GNU General Public License v3.0 (GPL-3.0)](LICENSE)
- **Founder & Maintainer:** **Acbace25**
- **Contributors:**
  - **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** — [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2) (Phase 2.5A partial/damaged metadata resilience, `RegionManager::ReadRMMD` verification, `ZoneTabl` peer healing & GNU `ddrescue` bad-sector recovery), [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) (Phase 2.5B `hibHdr`/`J1`/`J2` write-journal reverse engineering & strictly read-only replay overlay across 5N & 5D — **`HibHdr.parse()`, `discover_hib_dir()` fail-closed safety & 4/4 `J2IdentBlock` `B10C` CRCs live-verified on physical Drobo 5D hardware `2026-12-08`!**), [PR #4](https://github.com/Acbace25/OpenDroboProject/pull/4) (hardened Linux Stage 4A NBD recovery launcher + `19` offline unit tests), [PR #5](https://github.com/Acbace25/OpenDroboProject/pull/5) (`HFS+`/`HFSX` `keyCompareType`/`fileMode`/Extents Overflow ordering & `exFAT` `ValidDataLength`/UTF-16LE emoji/`ActiveFat` field-decoding fixes + CLI inspect/mount fixes + `10` new tests), [PR #6](https://github.com/Acbace25/OpenDroboProject/pull/6) (`OpenBeyondRAID v1` allocated-block RMW, degraded read fallback & R/W NBD protocol/fsync/`NO_HOLE` hardening + `16` tests), and [PR #7](https://github.com/Acbace25/OpenDroboProject/pull/7) (`OpenBeyondRAID v1` `OBR1SB01` header+payload CRC32C, bay-order-independent split-brain detection, live fencing `PoolFencedError`, atomic single-generation `relayout_redundancy`, exclusive cross-process member locking & positional unbuffered I/O + `19` durability tests)!
