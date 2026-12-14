# OpenDroboProject

**Free, open-source data recovery and hardware preservation for Drobo storage devices** — licensed under **GNU GPL-3.0**.

If your Drobo died, you don't need to buy an overpriced replacement chassis or pay steep commercial recovery fees. Plug your surviving drives into any regular PC or USB/SATA drive caddy and recover your files **strictly read-only** — in any bay order, across mixed drive sizes, even with 1 or 2 failed drives.

> **Latest Release — `v1.57` (WORLD-FIRST Live DroboShare OTA Flash & Universal DAS Custom `.tds` + Full PCB Teardown, Ghidra 12.2 Full C Decompilation Dossier, Native macOS Finder Recovery + Docker Web Dashboard + Android `v2.2` 5D LAN Relay, Community PRs #5–#7 by `@ricotrevisan` Merged — `182 / 182` CI PASS!):**
> - **WORLD-FIRST Live DroboShare ("Sled") OTA Custom Firmware Flash, Native `DRINETTM` Control & Full PCB Teardown (`devices/droboshare/`):** Torn down Acbace25's physical DroboShare (`88F5182-A2 C500`, `64 MiB` DDR, `16 MiB` Spansion NOR — 6 EXIF-stripped photos + zero-PMU brick-risk audit), built native zero-dependency [`tools/droboshare_client.py`](tools/droboshare_client.py) + 1-click Web Dashboard `.tds` OTA flasher (replacing defunct Drobo Dashboard 1.6.8!), shipped ready-to-flash [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](devices/droboshare/custom-firmware/README.md) (`4`-byte `sledd` `0x4e410` `19b9:*` unlock for 5D/5D3/5C/Mini/Gen3!) & `DS-ODP-CF-SSH+HARDENED.tds`, and **live-verified OTA flashing + persistent Dropbear SSH on real DroboShare hardware (`S/N TDA091660649`)**!
> - **Ghidra `12.2` Full C Decompilation Dossier ([`docs/research/ghidra-decompilation-dossier.md`](docs/research/ghidra-decompilation-dossier.md)):** Full C-decompiled proofs across DroboShare `sledd` (`isESA`, `buildESAID` `0x4e410` verification, `findPartitionPath` 64-bit `>= 2B` sector GPT MSR skip, `mountPartition` read-only auto-unmount quirk, `DRINETTM` `0x84` MD5 CHAP), Paragon `ufsd.ko` + `vmlinux.bin` (GPT `EFI PART` & `> 2 TiB` `READ CAPACITY(16)` verification), official `DDService.exe` (complete 64-bit status bitmask table bits `1..41` + proof why Dashboard 3.x dropped Sled), and Drobo 5D `runesa.vxe` (`understandLayout` 9-layout whitelist, `InLabMode` syscall `0x1a52`, live `setWatermarks`, `scrubZone`, `RemapAbub`)!
> - **Native macOS Support, Docker Web Dashboard, Android `v2.2` 5D LAN Relay & Clean `ODP-CF` Web UI:** Added native macOS Finder WebDAV recovery (`recover_macos.command`, `mount_webdav`, Disk Arbitration probe, `.app` CI), turnkey self-hosted Docker container (`dashboard/web/Dockerfile` + `docker-compose.yml`), **Android Dashboard `v2.2`** with **5D USB/TB LAN Relay Mode** (`--lan` bridge to Windows/macOS/Linux host), and cleaned up all legacy `v1`/`v2`/`v3` Web Dashboard UI labels to modern `*-ODP-CF-*` naming (hiding irrelevant `.tdf` builder CTAs on DroboShare & already-custom units!).
> - **Community Pull Requests Merged — Thank You Rico Trevisan (`@ricotrevisan`)!:** Merged **PR #5** (`HFS+/HFSX` & `exFAT` decoding + CLI inspect fixes), **PR #6** (`OpenBeyondRAID v1` allocated-block RMW, degraded read fallback & NBD hardening), and **PR #7** (`OBR1SB01` header+payload `CRC32C`, split-brain detection, atomic relayout & cross-process exclusive locking — with full Windows handle-close integration verified!). See [**`CHANGELOG.md`**](CHANGELOG.md) for complete `v1.56 → v1.57` notes.

### 30-Second Quick Start — What Do You Need To Do?

| Your Situation | Recommended Starting Point | What You Get |
|---|---|---|
| **Dead Drobo 5N** (5-bay NAS, `ext4`) | Plug surviving drives into a USB/SATA caddy → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (Admin) or [`recover_linux.sh`](beyondraid/recovery/launchers/recover_linux.sh) | Mounts your files read-only as **`R:\`** in Windows Explorer (or **`/dev/nbd0`** on Linux) — zero Drobo required! |
| **Dead Drobo 5D** (5-bay USB/TB, `NTFS`) | Plug surviving drives into a USB/SATA caddy → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (Admin) or `python -m beyondraid.recovery gui` | Mounts **`R:\`** or opens the Desktop GUI — handles mixed drive sizes & mSATA cache automatically! |
| **Working Drobo 5N / 5N2 / 5D** (prevent battery-brick death, harden zero phone-home, OR unlock cross-model disk packs!) | **Pick your exact OpenDrobo `.tdf` firmware** (no soldering — installs via official Drobo Dashboard!):<br>• **Pure stock + Immortal PMU only (✅ live-verified):** [`5N pmu/`](devices/drobo-5n/pmu/README.md) · [`5N2 pmu/`](devices/drobo-5n2/pmu/README.md) · [`5D pmu/`](devices/drobo-5d/pmu/README.md)<br>• **⭐ Hardened `*-ODP-CF-*` Custom Firmwares (Immortal PMU + Zero Phone-Home + 17-LED/Cylon + optional SuperCompatible & SSH — ✅ 6/6 LIVE PROVEN!):** [**Step-by-Step Guide**](docs/guides/supercompatible-cross-model-guide.md) · [**`5N-ODP-CF-*`**](devices/drobo-5n/custom-firmware/README.md) · [**`5N2-ODP-CF-*`**](devices/drobo-5n2/custom-firmware/README.md) · [**`5D-ODP-CF-*`**](devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) | Permanently stops `MSP430F2252` brownout bricking (`App_Immortal_v124`), blocks dead Drobo/Google telemetry & UDP `4999`, unlocks cross-model BeyondRAID packs (`--preserve-dis`), **AND lets you browse 5D `NTFS` packs via 5N/5N2 or 5N/5N2 `ext4` packs via 5D straight in Windows File Explorer (`R:\`)!** |
| **Dead Drobo Motherboard** (no front lights, full-speed fan, blinking rear green LED) | **Don't throw it away!** Read our [**PMU Family Hub**](devices/pmu/armada-xp-msp430f2252/README.md) & per-model revival guides: [**`5N`**](devices/drobo-5n/hardware-recovery/README.md) · [**`5N2`**](devices/drobo-5n2/hardware-recovery/README.md) · [**`5D`**](devices/drobo-5d/hardware-recovery/README.md) | **4-for-4 dead boards (`5N`, `5N2` ×2, `5D`) revived to Dashboard!** Exact 1×4 Spy-Bi-Wire + Blue Jumper pinout, OEM battery catalog, dumper & hands-free flasher (`tools/msp430-pmu/`). |
| **Working Drobo 5N / 5N2 / 5D** (want modern control, hardening or custom firmware comparison) | Try the [**OpenDrobo Web Dashboard**](dashboard/web/README.md) / [**Android App**](dashboard/android/README.md) or browse each device's **Custom Firmware Hub**: [**`5N`**](devices/drobo-5n/custom-firmware/README.md) · [**`5N2`**](devices/drobo-5n2/custom-firmware/README.md) · [**`5D`**](devices/drobo-5d/custom-firmware/README.md) | Clear side-by-side picker for every OpenDrobo `.tdf`, local browser/phone control, zero phone-home, 17-LED Studio & UPS auto-shutdown! |
| **Emulate a Drobo 5N / 5N2 / 5D** (Official Drobo Dashboard proof, `OBR1` Playground, or Dead-Chassis RO view!) | Launch [**`emulation/`**](emulation/README.md) (`launch_windows.bat` / `launch_macos.command` / `launch_linux.sh` or standalone `.exe`/`.app`) | Native Desktop GUI with animated front-panel LEDs, real `/sbin/nasd` `DRINASD` TCP callback so **Official Drobo Dashboard** discovers it live, Tier 1 `MSP430F2252` PMU CPU sim, AND `--legacy-auto` dead-chassis read-only mode! |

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
| ✅ **WORLD FIRST!** | **No-Solder "Immortal PMU", 4-for-4 Dead-Board Rescue & `OpenBeyondRAID v1` Stage 4C/4D R/W NBD Engine:** Proved **4-for-4 `0xF32C = 0x0000` + aborted `Info C`** across dead `5N`/`5N2`(×2)/`5D` boards, resurrected all 4, live-verified battery-less AC-pull survival, AND shipped [`OpenBeyondRAID v1`](beyondraid/open_beyondraid/README.md) with a **mountable Read/Write NBD server**, **crash-safe live `SDR ↔ DDR` relayout**, and **250-cycle power-cut chaos verification**! | Next: physical teardowns & live hardware tests on Acbace25's **2× `DroboShare`** units and **8-bay `Drobo B800fs`** — see [**`ROADMAP.md`**](ROADMAP.md). |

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
| **Automated CI Suite** (Ubuntu, macOS & Windows) | BeyondRAID RDP parity, Phase 2.5 resilience & `J1`/`J2` replay, `NTFS` + `HFS+`/`HFSX` + `exFAT` (PR #5), Stage 4A NBD/WebDAV & macOS Finder recovery, **`OpenBeyondRAID v1` 250-cycle power-cut chaos + R/W NBD + `OBR1SB01` split-brain/durability (PR #6 & #7)**, **10-model Immortal PMU** & **SuperCompatible**, **Web Dashboard `v2.0` + DroboShare OTA (`5` tests)**, **DroboShare `DRINETTM` client & `.tds` packer**, **NAS Kernel Kit**, **HDD Self-Healer**, Lifetime Stats, `.tdf` packer & Markdown link audit (`1,314` links) | **182 / 182 unit tests PASS** (`137` BeyondRAID + `40` tools + `5` Web Dashboard; *20 POSIX-only skipped on Windows*) | [Compatibility Matrix](docs/beyondraid/compatibility-matrix.md) |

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
