# OpenDroboProject

**Free, open-source data recovery and hardware preservation for Drobo storage devices** — licensed under **GNU GPL-3.0**.

If your Drobo died, you don't need to buy an overpriced replacement chassis or pay steep commercial recovery fees. Plug your surviving drives into any regular PC or USB/SATA drive caddy and recover your files **strictly read-only** — in any bay order, across mixed drive sizes, even with 1 or 2 failed drives.

> **Latest Release — `v1.63` (`2026-12-28`):** Huge live-hardware, custom-firmware, emulation & Rust `OBR2` release covering everything since the B800fs teardown guide — including [`@iGino`](https://github.com/iGino)'s B800fs SSH/NOR access guide (PR #13), live **B800fs dual-UART + 64 MiB NOR + `SSH+HARDENED` `.tdf` + 36-op binary protocol + 6–9 bay pack suite**, **DroboShare 24-photo teardown (`128 MiB` DDR) + world-first live Drobo 5D `64 TiB` NTFS bridge over Gigabit Ethernet**, live **Drobo 5D USB 3.0 `SYSOP 0x0A` console/PMU telemetry** & clean no-lighting `+EXTRAS`, **zero-delay 5N/5N2 Boot Cylon**, **QEMU `9.2.0` MV78200 PIC + Simultaneous Dual-OS AMP** + live-verified 5N kernel modules (`fuse.ko`/`ntfs.ko`/`hfsplus.ko`), **Universal Linux NAS Appliance**, Android `v2.4` Fleet + macOS `IOKit`, overhauled **Data Recovery Handbook** & **How Drobo/BeyondRAID Work** guides, and [`@ricotrevisan`](https://github.com/ricotrevisan)'s **PRs #14–#16** (`systemd`, `OBR2MDIR` multi-chunk manifests, native Windows I/O & CI) + our rebuilt `OBR2` ops suite (profiles, live expand/shrink, replace, scrub, CoW snapshots, planner).
>
> 📜 **See [`CHANGELOG.md`](CHANGELOG.md) for the full breakdown, checksums, and technical details.**

### 30-Second Quick Start — What Do You Need To Do?

| Your Situation | Recommended Starting Point | What You Get |
|---|---|---|
| **Dead Drobo (ANY Model — `5N`/`5N2`/`5D`/`5D3`/`B800fs`/`Mini`/etc.)** | ⭐ **Start here:** [**Hardware-Free Data Recovery Handbook (`docs/guides/data-recovery.md`)**](docs/guides/data-recovery.md) → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat), [`recover_macos.command`](beyondraid/recovery/launchers/recover_macos.command), or [`recover_linux.sh`](beyondraid/recovery/launchers/recover_linux.sh) | Mounts your files strictly read-only in **Windows Explorer (`R:\`)**, **macOS Finder**, or **Linux `/dev/nbd0`** (or Desktop GUI) — `ext4`, `NTFS`, `HFS+`, `exFAT` & `APFS`, mixed drive sizes, 1–2 failed drives, zero Drobo required! |
| **Want to understand how Drobo's Dual-OS CPUs & BeyondRAID actually work?** | Read [**How Drobo Hardware & BeyondRAID Work (`Legacy → OBR1 → OBR2`)**](docs/beyondraid/how-drobo-and-beyondraid-work.md) 🆕 + per-device `how-it-works.md` guides in [`devices/`](devices/README.md) | Deep-dive architecture of every Drobo CPU/OS stack (VxWorks + Linux AMP, MSP430 PMU, BeyondRAID in principle vs. practice) and how `OBR1` & `OBR2` evolve it! |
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
| **4. [OpenDrobo Hardware Bench (`rust/opendrobo-app`)](rust/opendrobo-app/README.md)** *(by `@ricotrevisan`)* | **Native Rust `OpenBeyondRAID v2` (`OBR1`/`OBR2`, `t = 1..=4`) workbench** & **strictly read-only remote Drobo 5D monitoring over Tailscale** | **macOS** native `.app` (`arm64` & `x86_64`), **Linux `x86_64`** (`.tar.gz`) | Native GPUI desktop UI (11 themes), hardware-accelerated Rust `OBR1`/`OBR2` pools (`13.8 GB/s` CRC32C, `6.4 GB/s` SIMD), and compile-time strictly read-only Linux `SG_IO` 5D telemetry |

> **Simple rule of thumb:** **Dashboard** (`dashboard/`) manages *any* Drobo (real or emulated). Inside **`emulation/`**, pick **`emulation/drobo-service/`** for **classic Drobo hardware / Legacy BeyondRAID** (including `george-debian-drobo-5n`), or **`emulation/virtual_drobo_gui.py`** for the **new `OpenBeyondRAID` Virtual Drobo & Tier 4 QEMU `9.2.0`**. Need one-shot dead-chassis data recovery? Start with the [**Hardware-Free Data Recovery Handbook**](docs/guides/data-recovery.md) (`beyondraid/recovery/`). Want our next-gen **`OBR2`** native Rust bench? Use [**`rust/`**](beyondraid/open_beyondraid/OBR2/README.md)!

### Which Storage Spec Should I Use? (Original Legacy BeyondRAID vs. `OBR1` vs. `OBR2`)

| Spec & Location | What It Is | Maturity & Safety Label |
|---|---|---|
| **Original Legacy BeyondRAID** — [**`beyondraid/recovery/`**](beyondraid/recovery/README.md) · [**Recovery Handbook**](docs/guides/data-recovery.md) ⭐ | Hardware-free reader for **real dead Drobo disk packs** (`5N`, `5N2`, `5D`, `5D3`, `B800fs`, etc.) — Python 3, zero deps | ✅ **Production-Trusted, Strictly Read-Only** (`91/91` live hardware SHA-256 verified, zero-write assertions) |
| **`OBR1` (`OpenBeyondRAID v1`)** — [**`beyondraid/open_beyondraid/`**](beyondraid/open_beyondraid/README.md) + [**Virtual Drobo**](emulation/README.md) | **Open-source clean-room answer to classic BeyondRAID** (Python 3, SDR/DDR `P+Q`, `CRC32C` self-heal, R/W NBD) | 🧪 **Reference Spec & Virtual Playground** (cross-platform pure Python, 250-cycle crash-tested) |
| **`OBR2` (`OpenBeyondRAID v2`)** — [**`rust/`**](beyondraid/open_beyondraid/OBR2/README.md) *(by `@ricotrevisan`)* | **Our next-gen take on how BeyondRAID should be built** (`13.8 GB/s` CRC32C, `6.4 GB/s` SIMD, `t = 1..=4` SDR/DDR/TDR/QDR, `OBR2MDIR` multi-level manifests, Win/macOS/Linux I/O, GPUI app) | 🔬 **Lab / Research Preview for Write Paths** (keep backups until multi-TB field soak testing completes!) |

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
- ⭐ [**Hardware-Free Data Recovery Handbook (`docs/guides/data-recovery.md`)**](docs/guides/data-recovery.md) *(Decision Flowchart, Golden Safety Rules, Win/macOS/Linux Walkthroughs, `ddrescue`, 7 Failure Playbooks & FAQ!)* · [**Recovery Engine Showcase**](beyondraid/recovery/README.md) · [**1-Click Caddy Launchers**](beyondraid/recovery/launchers/README.md) · [**Complete CLI Reference**](docs/guides/recovery-cli-reference.md) · [**SuperCompatible Cross-Model Guide (`5N` ↔ `5N2` ↔ `5D`)**](docs/guides/supercompatible-cross-model-guide.md) 🔥
- 🧠 [**How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work (`Legacy → OBR1 → OBR2`)**](docs/beyondraid/how-drobo-and-beyondraid-work.md) 🆕 — Plus dedicated `how-it-works.md` architecture guides inside every [`devices/`](devices/README.md) hub!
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
├── ROADMAP.md                 # Active hardware bench & community roadmap
├── ROADMAP-COMPLETED.md       # Completed milestones archive
├── CONTRIBUTING.md            # How to contribute PRs, dumps & tests
├── beyondraid/                # Original BeyondRAID recovery (recovery/), Python OBR1 (open_beyondraid/) & Rust OBR2 (rust/)
├── dashboard/                 # OpenDrobo Web Dashboard (5N/5N2/B800fs/5D/DroboShare) & Android app (v2.4)
├── devices/                   # Device hubs, how-it-works.md guides, teardowns, DOM/NOR backups, firmware & PMU guides
├── emulation/                 # Classic Drobo Service (drobo-service/), Virtual Drobo (21 models + 14 presets) & QEMU 9.2.0
├── tools/                     # Disk dumper, .tdf/.tds builders, MSP430 PMU suite, 5N LED suite, CI audit & RE scripts
└── docs/                      # Technical specs, Recovery Handbook, Emulation Cookbook, math, FAQ, guides & protocols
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
  - **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** — [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2) (Phase 2.5A partial/damaged metadata resilience, `RegionManager::ReadRMMD` verification, `ZoneTabl` peer healing & GNU `ddrescue` bad-sector recovery), [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) (Phase 2.5B `hibHdr`/`J1`/`J2` write-journal reverse engineering & strictly read-only replay overlay across 5N & 5D — **`HibHdr.parse()`, `discover_hib_dir()` fail-closed safety & 4/4 `J2IdentBlock` `B10C` CRCs live-verified on physical Drobo 5D hardware `2026-12-08`!**), [PR #4](https://github.com/Acbace25/OpenDroboProject/pull/4) (hardened Linux Stage 4A NBD recovery launcher + `19` offline unit tests), [PR #5](https://github.com/Acbace25/OpenDroboProject/pull/5) (`HFS+`/`HFSX` `keyCompareType`/`fileMode`/Extents Overflow ordering & `exFAT` `ValidDataLength`/UTF-16LE emoji/`ActiveFat` field-decoding fixes + CLI inspect/mount fixes + `10` new tests), [PR #6](https://github.com/Acbace25/OpenDroboProject/pull/6) (`OpenBeyondRAID v1` allocated-block RMW, degraded read fallback & R/W NBD protocol/fsync/`NO_HOLE` hardening + `16` tests), [PR #7](https://github.com/Acbace25/OpenDroboProject/pull/7) (`OpenBeyondRAID v1` `OBR1SB01` header+payload CRC32C, bay-order-independent split-brain detection, live fencing `PoolFencedError`, atomic single-generation `relayout_redundancy`, exclusive cross-process member locking & positional unbuffered I/O + `19` durability tests), and [PR #8](https://github.com/Acbace25/OpenDroboProject/pull/8) (the entire native Rust `rust/` workspace: `openbeyondraid` `OBR1`/`OBR2` `t = 1..=4` multi-gigabit engine, strictly read-only Linux `SG_IO` 5D daemon with first live Subpage `0x35` capture, and 11-theme GPUI `opendrobo-app` Hardware Bench)!
  - **iGino ([`@iGino`](https://github.com/iGino))** — [Issue #9](https://github.com/Acbace25/OpenDroboProject/issues/9) (real-world 5N `Linux 3.2.96-3` / `dri_dnas` sustained-write panic logs that led to full `vmlinux` disassembly & zero-reflash mitigations), [Issue #10](https://github.com/Acbace25/OpenDroboProject/issues/10) (B800fs 6–8 bay live hardware testing coordination), and [PR #13](https://github.com/Acbace25/OpenDroboProject/pull/13) (zero-teardown reversible Dropbear `v0.52` root SSH & active-bank CFI NOR backup guide live-verified on Drobo B800fs `FW 2.1.8`)!
