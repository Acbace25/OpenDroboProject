# OpenDroboProject

**Free, open-source data recovery and hardware preservation for Drobo storage devices** — licensed under **GNU GPL-3.0**.

If your Drobo died, you don't need to buy an overpriced replacement chassis or pay steep commercial recovery fees. Plug your surviving drives into any regular PC or USB/SATA drive caddy and recover your files **strictly read-only** — in any bay order, across mixed drive sizes, even with 1 or 2 failed drives.

> **Latest Release — `v1.55` (WORLD-FIRST 6/6 Live-Proven "SuperCompatible" Cross-Model Migration `5N` ↔ `5N2` ↔ `5D` + Explorer Bridge, Descriptive Hardened `*-ODP-CF-*` Firmwares, DroboShare & DroboDR Full RE, Telemetry Audit, Lifetime Stats & HDD Self-Healer — `112 / 112` CI PASS!):**
> - **WORLD FIRST — 6 / 6 Live-Proven "SuperCompatible" Cross-Chassis Migration (`5N` ↔ `5N2` ↔ `5D`) + Universal Windows Explorer Bridge:** Swap disk packs freely across **Drobo 5N, 5N2, and 5D** without overwriting `DIS` (`--preserve-dis` round-trip proven live!), and mount 5D `NTFS` packs via 5N/5N2 (`--host`) OR 5N/5N2 `ext4` packs via 5D (`--das-auto`) straight into **Windows File Explorer (`R:\`)**! ([**SuperCompatible Guide**](docs/guides/supercompatible-cross-model-guide.md) · [`tools/patch_supercompatible.py`](tools/patch_supercompatible.py) · [`tools/drobo_5n_remote_mount.py`](tools/drobo_5n_remote_mount.py))
> - **Reorganized `*-ODP-CF-*` Custom Firmwares (Mandatory Hardening + Immortal PMU + 17-LED & 60s Boot Cylon on ALL 5N/5N2 Builds + 5N2 EB `239` SSH Fix):** Clear model-prefixed feature folders with **mandatory zero phone-home hardening** (analytics disabled, dead Drobo/Google Analytics null-routed, UDP `4999` backdoor removed), Immortal PMU `v123`, and Boot Cylon across [**`5N`**](devices/drobo-5n/custom-firmware/README.md), [**`5N2`**](devices/drobo-5n2/custom-firmware/README.md) *(newly ported 17-LED + Boot Cylon + EB `239` SSH live-verified!)*, and [**`5D`**](devices/drobo-5d/custom-firmware/README.md)!
> - **Stock Telemetry Audit, DroboDR Full RE & DroboShare ("Sled") Reverse Engineering:** New [**`docs/stock-firmware-analysis/`**](docs/stock-firmware-analysis/README.md) (`UA-18066430-6`, cleartext FTP DroboApps RCE risk, `8.8.8.8`/`8.8.4.4` DNS fallback), new [**`docs/DroboDR/`**](docs/DroboDR/README.md) (proving DroboDR is standard unencrypted `rsync --daemon` over TCP `873` + hidden 5N parity!), and full [**DroboShare ARM32 RE & `.tds` Packer**](devices/droboshare/reverse-engineering.md) ([`tools/tds_pack.py`](tools/tds_pack.py))!
> - **4-for-4 Dead-Board Clean Sweep (`5N2 #2`), Lifetime Heirloom Stats, Standalone HDD Self-Healer & Quirks Encyclopedia (`112 / 112` Tests PASS):** Revived a 4th dead board (`DRA171402300425`), upgraded [**5N Hardware Recovery**](devices/drobo-5n/hardware-recovery/README.md), added [**OEM Battery Catalog**](devices/pmu/oem-batteries.md), [**Lifetime Stats Extractor**](tools/drobo_lifetime_stats.py), [**HDD Pending-Sector Healer**](tools/hdd_sector_healer.py), and [**BeyondRAID Quirks, Data Protection & Live Dirty Power-Cut Proof**](docs/beyondraid/features-and-quirks.md) (confirming [`@ricotrevisan`](https://github.com/ricotrevisan)'s PR #2 & PR #3 live on silicon!). See [**`CHANGELOG.md`**](CHANGELOG.md) for full `v1.54 → v1.55` notes.

### 30-Second Quick Start — What Do You Need To Do?

| Your Situation | Recommended Starting Point | What You Get |
|---|---|---|
| **Dead Drobo 5N** (5-bay NAS, `ext4`) | Plug surviving drives into a USB/SATA caddy → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (Admin) or [`recover_linux.sh`](beyondraid/recovery/launchers/recover_linux.sh) | Mounts your files read-only as **`R:\`** in Windows Explorer (or **`/dev/nbd0`** on Linux) — zero Drobo required! |
| **Dead Drobo 5D** (5-bay USB/TB, `NTFS`) | Plug surviving drives into a USB/SATA caddy → run [`recover_windows.bat`](beyondraid/recovery/launchers/recover_windows.bat) (Admin) or `python -m beyondraid.recovery gui` | Mounts **`R:\`** or opens the Desktop GUI — handles mixed drive sizes & mSATA cache automatically! |
| **Working Drobo 5N / 5N2 / 5D** (prevent battery-brick death, harden zero phone-home, OR unlock cross-model disk packs!) | **Pick your exact OpenDrobo `.tdf` firmware** (no soldering — installs via official Drobo Dashboard!):<br>• **Pure stock + Immortal PMU only (✅ live-verified):** [`5N pmu/`](devices/drobo-5n/pmu/README.md) · [`5N2 pmu/`](devices/drobo-5n2/pmu/README.md) · [`5D pmu/`](devices/drobo-5d/pmu/README.md)<br>• **⭐ Hardened `*-ODP-CF-*` Custom Firmwares (Immortal PMU + Zero Phone-Home + 17-LED/Cylon + optional SuperCompatible & SSH — ✅ 6/6 LIVE PROVEN!):** [**Step-by-Step Guide**](docs/guides/supercompatible-cross-model-guide.md) · [**`5N-ODP-CF-*`**](devices/drobo-5n/custom-firmware/README.md) · [**`5N2-ODP-CF-*`**](devices/drobo-5n2/custom-firmware/README.md) · [**`5D-ODP-CF-*`**](devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) | Permanently stops `MSP430F2252` brownout bricking (`App_Immortal_v123`), blocks dead Drobo/Google telemetry & UDP `4999`, unlocks cross-model BeyondRAID packs (`--preserve-dis`), **AND lets you browse 5D `NTFS` packs via 5N/5N2 or 5N/5N2 `ext4` packs via 5D straight in Windows File Explorer (`R:\`)!** |
| **Dead Drobo Motherboard** (no front lights, full-speed fan, blinking rear green LED) | **Don't throw it away!** Read our [**PMU Family Hub**](devices/pmu/armada-xp-msp430f2252/README.md) & per-model revival guides: [**`5N`**](devices/drobo-5n/hardware-recovery/README.md) · [**`5N2`**](devices/drobo-5n2/hardware-recovery/README.md) · [**`5D`**](devices/drobo-5d/hardware-recovery/README.md) | **4-for-4 dead boards (`5N`, `5N2` ×2, `5D`) revived to Dashboard!** Exact 1×4 Spy-Bi-Wire + Blue Jumper pinout, OEM battery catalog, dumper & hands-free flasher (`tools/msp430-pmu/`). |
| **Working Drobo 5N / 5N2 / 5D** (want modern control, hardening or custom firmware comparison) | Try the [**OpenDrobo Web Dashboard**](dashboard/web/README.md) / [**Android App**](dashboard/android/README.md) or browse each device's **Custom Firmware Hub**: [**`5N`**](devices/drobo-5n/custom-firmware/README.md) · [**`5N2`**](devices/drobo-5n2/custom-firmware/README.md) · [**`5D`**](devices/drobo-5d/custom-firmware/README.md) | Clear side-by-side picker for every OpenDrobo `.tdf`, local browser/phone control, zero phone-home, 17-LED Studio & UPS auto-shutdown! |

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
| ✅ **Ready to Use** | **Hardware-Free Read-Only Data Recovery, Bad-Sector & Journal Resilience & Virtual Drive Mounting:** Recover from `.img` clones or live USB/SATA drive caddies on Windows, Linux, and macOS — via Desktop GUI, CLI, zero-driver read-only **`R:\`** drive (plus `http://127.0.0.1:8089/` for files >50 MB), or hardened Linux **`/dev/nbd0`**. Supports GNU `ddrescue` mapfiles, backup `RMMD`/`ZoneTabl` healing, bad-sector parity reconstruction, and opt-in `hibHdr` / `J1` / `J2` read-only journal overlays (Phase 2.5A/B by `@ricotrevisan`), and is live-verified on **Drobo 5N (`ext4`, 1–5 bays)** and **Drobo 5D (`NTFS`, 3–5 mixed-size bays + mSATA)** across healthy, 1-disk, and 2-disk failure modes! | Native Windows/macOS `HFS+` / `exFAT` browsing without NBD is planned in Phase 3 *(today, Linux NBD mounts them read-only!)*. Remaining Phase 2.5 item: mSATA dirty cache (`BFC-rmrh`) overlay & live dirty DOM capture. |
| ✅ **Ready to Use** | **OpenDrobo Dashboards, `.tdf` Firmware Tooling, Lifetime Stats Extractor & Custom Firmwares:** Self-hosted Web Dashboard (`5N` LAN + `5D` USB/Thunderbolt), native Android app, parallel Windows disk dumper, **strictly read-only [Drobo Lifetime Biography & Heirloom Stats Extractor](tools/drobo_lifetime_stats.py)** (pulls 10+ yrs of power-on hours, drive roster, failures, scrubs & SMART from 100% stock Drobos!), `.tdf` verify/pack tools (17/17 Drobo models), and **live-verified Immortal PMU + SuperCompatible custom firmwares** neatly organized per tier across [**`5N`**](devices/drobo-5n/custom-firmware/README.md) (`stock`/`v1`/`v2`/`v3` — **✅ `v3` loaded a 5D pack to solid GREEN live!**), [**`5N2`**](devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md), and [**`5D`**](devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) (**✅ `5D` flashed & booted live!** `4.3.0`/`4.3.1` permanently blocked!). | Stock 5N Linux `3.2.96` (`LxImage`) only has `ext4` compiled in (`0` NTFS/FUSE drivers), so while 5N loads a 5D BeyondRAID pack to solid GREEN, native 5N SMB mounting of DAS `NTFS` requires a future NTFS/FUSE `LxImage` build. *(Earlier 5D `v3` LED show experiment remains safely [paused](devices/drobo-5d/custom-firmware/5D-ODP-CF-LED_SHOW_PAUSED/README.md)!)* |
| ✅ **WORLD FIRST!** | **No-Solder "Immortal PMU" (`App_Immortal_v123`), 4-for-4 Dead-Board Rescue & Live Battery-Less AC-Pull Proof:** Proved **4-for-4 `0xF32C = 0x0000` + aborted `Info C`** across dead `5N`/`5N2`(×2)/`5D` boards, resurrected all 4 into official Drobo Dashboard, cataloged OEM batteries ([`oem-batteries.md`](devices/pmu/oem-batteries.md)), **live-verified Immortal PMU `.tdf`s on `5N`/`5N2`(×2)/`5D`**, and **proved `App_Immortal_v123` survives a live battery-less mid-copy 5D AC power pull** ([`features-and-quirks.md`](docs/beyondraid/features-and-quirks.md)) — also live-confirming `@ricotrevisan`'s `HibHdr` / `J2IdentBlock` (`4/4` `B10C` CRCs) & resilience engine! | Next: live cross-model bench testing of **`v4` SuperCompatible**, `5N2` & **8-bay `B800fs`** packs, and advancing **`OpenBeyondRAID v1`** — see [**`ROADMAP.md`**](ROADMAP.md). |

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
| **Automated CI Suite** (Ubuntu & Windows) | BeyondRAID RDP parity, Phase 2.5 bad-sector/metadata resilience (`22` tests) & `J1`/`J2` journal replay (`9` tests), `NTFS` + `TI0Z-MA`, Stage 4A NBD/WebDAV (`19` Linux launcher tests), **Immortal PMU builder & `.tdf` patcher (`5` tests)**, **SuperCompatible patcher (`3` tests)**, **Universal Explorer Bridge (`3` tests)**, **Lifetime Biography & Heirloom Stats Extractor (`4` tests)**, **`OpenBeyondRAID v1` (`OBR1`) CoW/CRC32C/RS-PQ prototype (`5` tests)**, `.tdf` packer, Dashboard API & link audit | **103 / 103 unit tests PASS** *(18 POSIX-only skipped on Windows)* | [Compatibility Matrix](docs/beyondraid/compatibility-matrix.md) |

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
  - **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan))** — [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2) (Phase 2.5A partial/damaged metadata resilience, `RegionManager::ReadRMMD` verification, `ZoneTabl` peer healing & GNU `ddrescue` bad-sector recovery), [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) (Phase 2.5B `hibHdr`/`J1`/`J2` write-journal reverse engineering & strictly read-only replay overlay across 5N & 5D — **`HibHdr.parse()`, `discover_hib_dir()` fail-closed safety & 4/4 `J2IdentBlock` `B10C` CRCs live-verified on physical Drobo 5D hardware `2026-12-08`!**), and [PR #4](https://github.com/Acbace25/OpenDroboProject/pull/4) (hardened Linux Stage 4A NBD recovery launcher + `19` offline unit tests)!
