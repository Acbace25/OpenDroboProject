# OpenDroboProject (`Acbace25/OpenDroboProject`)

**World-first open-source BeyondRAID reverse-engineering, hardware-free data recovery, and Drobo preservation project** — licensed under **GNU GPL-3.0**.

> **Current Release (`v1.5` — World-First Plug-and-Play External Caddy Virtual Drive `R:\` & `/dev/nbd0`, Full 5/5-Bay Drobo 5D Support, 34-Photo 5D Teardown & Active `MSP430F2252` Dead-Board PMU Rescue):** Full **Drobo 5N** (1–5 bays, `ext4`) **AND** full **5/5-bay mixed-size Drobo 5D** (`500 GB × 3 + 1 TB + 2 TB` + `250 GB` mSATA `LBA 8` `DIS`, `DRStripe5` `12 KiB`, `64 TiB` `NTFS` + `TI0Z-MA`, live 90s 18650 battery flush & bad-sector HDD) hardware-free recovery (**91/91 live runs 100% SHA-256**), **live-verified Stage 4A plug-and-play Windows `R:\` / Linux `/dev/nbd0` caddy virtual drive**, complete **15-step Drobo 5D teardown (`34` photos) + `982 MiB` Apacer eUSB DOM backup**, **GitHub Actions CI/Release**, **live-confirmed Drobo 5N custom firmware `v1`/`v2`/`v3 Hardened`** (`4.3.0`/`4.3.1` permanently blocked!), and our **current #1 focus: reviving 4 dead Drobo motherboards (`1× 5D + 1× 5N + 2× 5N2`) via `TI MSP-FET430UIF` & building a permanent brownout-proof "Immortal PMU" patch** ([`CHANGELOG.md`](CHANGELOG.md) · [`ROADMAP.md`](ROADMAP.md)).

> [!WARNING]
> **USE STRICTLY AT YOUR OWN RISK — NO WARRANTY / NO LIABILITY:**
> This repository contains experimental reverse-engineered tools, hardware guides, and **custom firmware images (`.tdf`)** that flash directly to Drobo devices. **The repository author/owner and all contributors are NOT responsible or liable for anything that breaks** — including bricked devices, corrupted firmware or flash DOMs, hardware damage, security exposure, or data loss. Always work strictly on **read-only `.img` clones** of your drives, always back up your internal flash DOM before flashing custom firmware, and never run unlocked custom firmware on untrusted networks. Provided **"AS IS"** without warranty of any kind under **GNU GPL-3.0 (Sections 15–16)**.

---



https://github.com/user-attachments/assets/5c9210f0-2b78-4a33-8d9e-628313693e38


https://github.com/user-attachments/assets/859bdd73-e464-4caf-be24-c511639d9977




## About OpenDroboProject

**The OpenDroboProject is a hobby project dedicated to exploring, documenting, and opening up the inner workings of Drobo storage devices.** It started with one practical goal — **free, hardware-free data recovery** so that if a Drobo chassis dies, owners can plug their drives into any regular PC or drive caddy and get their data back without hunting down overpriced replacement units or paying steep commercial recovery fees. From there, it has grown into a full open technical wiki and toolkit covering BeyondRAID's on-disk format and parity math, cross-chassis compatibility, unsigned `.tdf` firmware tooling, front-panel LED/PMU hardware reverse engineering, and running modern mainline Linux on legacy Drobo hardware.

### Current Capabilities & Limitations (At a Glance)

| Status | What Works Today | Current Limitations / Next Up |
|---|---|---|
| ✅ **Working & Verified** | **World-First Hardware-Free Read-Only Data Recovery & Stage 4A Plug-and-Play Virtual Drive Mounting** (CLI, Desktop GUI, **Windows/Linux external caddy launchers**, zero-driver **Read-Only WebDAV Drive Letter `R:\`** for `ext4`/`NTFS`, AND pure-Python **Read-Only NBD Block Server** for Linux/Windows/macOS!) for **Drobo 5N (`ext4`)** (1–5 bays, SDR & DDR, 1- and 2-disk failures) and **full 5/5-bay Drobo 5D (`NTFS`)** (mixed drive sizes `500 GB × 3 + 1 TB + 2 TB` + `250 GB` mSATA `LBA 8` `DIS`, `64 TiB` thin LUN, `TI0Z-MA` alignment, `Mirrored3`/`DRStripe4`/`DRStripe5` `12 KiB`, live 90s 18650 power-cut flush & bad-sector HDD). | **Native HFS+ / exFAT browsing without NBD** is planned in Phase 3 (today, mount via Stage 4A **Read-Only NBD** on Linux to mount `HFS+`/`APFS`/`exFAT` directly!). |
| ✅ **Working & Verified** | **Firmware & Hardware RE Tools + LIVE Drobo 5N Custom `.tdf` (`v1` / `v2` / `v3`) + Web & Android Dashboards + GitHub CI:** Parallel Windows disk dumper (`dump_drobo_disks.py`), `.tdf` unpacker & verified repacker (`tdf_pack.py`, `imageKey = 0x18812005` proven on **17/17** Drobo models), **custom Drobo 5N `.tdf` [`v1`](devices/drobo-5n/custom-firmware/v1/README.md), [`v2`](devices/drobo-5n/custom-firmware/v2/README.md) & [`v3 Hardened`](devices/drobo-5n/custom-firmware/v3/README.md) all confirmed working live on our physical Drobo 5N (`4.2.1`)** *(results may vary on other units — always back up DOM/data first!)* — 1-byte `CmdID 51` unlock, all 17 LEDs, **60s standalone Boot Speed-5 Cylon @ full brightness**, zero dead-company phone-home hardening, built-in UPS auto-shutdown + Dropbear Admin SSH & `vxsh`, **100% compatible side-by-side with official Drobo Dashboard**, self-hosted **5N (LAN) + 5D (USB 3.0/TB DAS)** Web Dashboard (`dashboard/web/`), native Android app (`dashboard/android/`), and automated **GitHub Actions CI/Release**! | **Drobo 5D Custom FW `v3` is safely PAUSED** ([post-mortem](devices/drobo-5d/custom-firmware/v3/README.md)) after a live VxWorks RTP relocation crash + battery-removed MSP430 Failsafe lockup on our 5D — will resume over UART0 after PMU revival! |
| 🔥 **Current Main Focus** | **Saving Dead Drobo Motherboards (`TI MSP-FET430UIF` PMU Rescue & "Immortal PMU" Patch):** Physically verified **TI `MSP430F2252`** (`U30`) + 14-pin JTAG/SBW header **`J18`** on our Drobo 5D teardown (`34` photos, [`teardown-guide.md`](devices/drobo-5d/teardown-guide.md), `982 MiB` DOM backed up) and proved **Drobo 5D `4.2.3` & 5N `4.2.1` run `100.000%` byte-identical `App_v122` (`0/10,304` diffs)**! Ordered **`TI MSP-FET430UIF`** (pairing with our `MSP-TS430DA38 Rev 1.3` socket board) to dump, revive, and permanently brownout-proof **4 dead boards (`1× 5D + 1× 5N + 2× 5N2`)** — see [**`ROADMAP.md`**](ROADMAP.md) & [**`pmu-recovery.md`**](devices/drobo-5n/pmu-recovery.md). | **Next after PMU rescue & patch:** PC-relative Drobo 5D Custom FW `v3` on UART0, **Drobo 5N teardown photo guide**, and live **8-bay Drobo B800fs (`HStripe7/9`, `DRStripe6/8`)** — see [**`devices/testing-tracker.md`**](devices/testing-tracker.md)! |

---

## Documentation Starting Points (Project Wiki)

- [**Master Documentation Index (`docs/INDEX.md`)**](docs/INDEX.md) — Complete wiki map of every technical spec, device hub, and recovery guide.
- [**Current & Upcoming Devices & Dump Tracker (`devices/testing-tracker.md`)**](devices/testing-tracker.md) — Every disk-pack dump we have verified, **why** each test mattered, and exactly what dumps & teardowns are queued next across Drobo 5N, 5D, DroboPro, and community models.
- [**Active Roadmap (`ROADMAP.md`)**](ROADMAP.md) & [**Completed Roadmap Archive (`ROADMAP-COMPLETED.md`)**](ROADMAP-COMPLETED.md) — What we are building next (Phase 2.5 dirty cache, 5D teardown/DOM, DroboPro, Phase 4 clean-room engine) vs. every finished milestone.
- [**BeyondRAID Recovery Engine & Showcase Guide (`beyondraid/recovery/`)**](beyondraid/recovery/README.md), [**Plug-and-Play External Caddy Launchers (Windows & Linux — Stage 4A)**](beyondraid/recovery/launchers/README.md) & [**Complete Recovery CLI Reference**](docs/guides/recovery-cli-reference.md) — **World-first hardware-free recovery**: plug dead-Drobo drives into any USB/SATA caddy, mount as a read-only Virtual Drive (`R:\` in Windows Explorer or `/dev/nbd0` on Linux), or browse visually in the Desktop GUI!
- [**OpenDrobo Web Dashboard & Android App (`dashboard/`)**](dashboard/README.md) — Zero-dependency self-hosted Windows/macOS/Linux [**Web Dashboard**](dashboard/web/README.md) (1-click launch + live clickable Drobo 5N front panel + Demo Mode) and standalone native Kotlin/Compose [**Android App**](dashboard/android/README.md)!
- [**All Tools CLI & Passthrough Wiki (`tools/CLI-REFERENCE.md`)**](tools/CLI-REFERENCE.md) & [**Drobo 5N LED Light-Show & Lab-Mode `.tdf` Wiki**](tools/drobo5n-leds/README.md) — Every flag, variable, and passthrough command across every script in the repo, plus the default `apeshit` 6-act 5N front-panel light show.
- [**Complete 17-Model Hardware/OS Matrix**](devices/all-models-hardware-matrix.md), [**MSP430F2252 PMU Battery-Death Proof**](devices/drobo-5n/pmu-battery-and-death-analysis.md) & [**Dead-Board PMU Rescue Guide**](devices/drobo-5n/pmu-recovery.md) — Every Drobo hardware model, DroboApps (52 apps) + Dashboard 104-`<CmdID>` catalog ([`droboapps-and-dashboard-catalog.md`](docs/protocols/droboapps-and-dashboard-catalog.md)), the proven `0/10,304` byte-identical `5N`/`5D` MSP430 Failsafe lockup root cause (including why removing the 18650 does NOT prevent it!), and our active **`TI MSP-FET430UIF`** 4-board rescue bench!
- [**Compatibility & Validation Matrix**](docs/beyondraid/compatibility-matrix.md) — Exact hardware-verified status by Device Model × Firmware × Drive Count × Redundancy Mode.
- [**BeyondRAID Algorithms, Data Structures & Complete Math**](docs/beyondraid/algorithms-and-math.md) — Full mathematical write-up: mixed-drive-size tier algebra, `TI0Z-MA` alignment, 7-byte `CATEntry`, all 30 zone layouts, Horizontal XOR, and Row-Diagonal Parity (`DRStripe4/5/6/8/10`).
- [**Drobo & BeyondRAID Engineering FAQ**](docs/beyondraid/architecture-faq.md) — Deep dives on 5D vs. 5N performance, why 5D prompts to format, `Ctrl+Alt+Shift+R` Read-Only mode, `/bd0/FlashConfigData`, and lazy DDR relayouts.
- [**Cross-Chassis Migration Charts & Universal Recovery Study**](docs/beyondraid/cross-chassis-and-migration.md) — Official Drobo migration matrices, all 8 ARM32 layout whitelists, and safe ways to recover packs across models.
- [**Device Hubs (`devices/`)**](devices/README.md) — [**Drobo 5N**](devices/drobo-5n/README.md) · [**Drobo 5D**](devices/drobo-5d/README.md) · [**Drobo B800fs**](devices/drobo-b800fs/README.md) · [**DroboPro**](devices/drobo-pro/README.md) · 17-model `TDIH` catalog.

---

> ### Disclaimer, No Liability & AI Transparency Notice
>
> Drobo, BeyondRAID, and Drobo device names (such as Drobo 5N, Drobo 5D, DroboPro, etc.) and all related trademarks are the property of Data Robotics, Inc. / their respective owners. This repository is not affiliated with, endorsed by, or supported by Data Robotics, Inc., Drobo, StorCentric, or Nexsan in any way.
>
> **No Liability / Use At Your Own Risk:** All software, scripts, custom `.tdf` firmware images, disassembly notes, and hardware repair/teardown guides in this repository are provided **"AS IS", without warranty or guarantee of any kind** (GNU GPL-3.0 Sections 15–16). **Neither the project author/owner nor any contributors accept any responsibility or liability if anything breaks** — including bricked Drobos, damaged hardware/batteries/PMUs, lost or corrupted data, or network security issues. By downloading, building, flashing, or running anything from this repository, **you assume 100% of the risk**. Always work on **read-only `.img` clones** of your drives and keep verified internal DOM backups before modifying firmware.
>
> **AI Notice:** This project is developed with AI assistance. Because there is little to no public technical documentation for Drobo hardware or BeyondRAID, everything this project discovers and builds is documented openly — however, there is **no guarantee that everything is 100% accurate**, and it is likely that some documentation or edge cases still contain errors until verified against more hardware and disk-pack configurations. Contributions, corrections, and test reports are warmly welcome!

---

## Hardware-Verified Recovery Summary

Our zero-dependency Python 3 recovery tool ([`beyondraid/recovery/`](beyondraid/recovery/)) recovers files directly from raw BeyondRAID disk dumps **without needing a working Drobo unit** — in any bay order, across mixed drive sizes, including **degraded 1-disk AND 2-disk-missing parity/mirror reconstruction** on both **`ext4`** and **`NTFS`**:

| Hardware Platform | Disk-Pack Configs & Redundancy Modes Verified | Total Runs & Verification Result | Full Per-Dump Breakdown |
|---|---|---|---|
| **Drobo 5N (`4.2.1`, NAS `2/18`, `ext4`)** | **1 to 5 bays** (known-truth, blind real-world media, mixed unlabeled packs, SDR & DDR, lazy mixed-zone downgrades): `SelfMirrored`, `Mirrored`, `Mirrored3`, `MStripe4`, `HStripe3/4/5`, **`DRStripe4` (`16 KiB` RDP)** & **`DRStripe5` (`12 KiB` RDP)** | **53 / 53 runs** (`3.88 GiB` test corpus, healthy + every 1-disk & 2-disk failure) — **100% SHA-256 Match** (`45–340 MiB/s`, `0` errors) | [**Testing Tracker §1**](devices/testing-tracker.md#1-drobo-5n-shockwave--5-bay-nas) |
| **Drobo 5D (`4.2.3`, DAS `0/34`, `64 TiB` `NTFS` + `TI0Z-MA`)** | **3 to 5 mixed-size bays + mSATA cache** (`500 GB × 3 + 1 TB + 2 TB` + `250 GB` mSATA `LBA 8` `DIS`, incl. live 90s 18650 battery power-cut flush & bad-sector HDD!), SDR & DDR: `Mirrored`, `HStripe3`, **`Mirrored3`** (single survivor!), **`DRStripe4` (`16 KiB` RDP)** & **`DRStripe5` (`12 KiB` RDP)** | **38 / 38 runs** (`3.88 GiB` test corpus + `1.55 GiB` power-cut `.mp4`s, healthy + every 1-disk & 2-disk failure) — **100% SHA-256 Match** (`69–343 MiB/s`, `0` errors) | [**Testing Tracker §2**](devices/testing-tracker.md#2-drobo-5d-bumblebee--5-bay-das) |
| **Offline Automated Unit Suites (GitHub Actions CI)** | BeyondRAID (`104` RDP pairs, `LBA 8` cache `DIS` fallback), **Stage 4A Read-Only NBD + WebDAV Virtual Drive + Live Caddy Scanner + Windows UAC Drive Mount**, `NTFS` (`4–128 KiB` clusters, `$ATTRIBUTE_LIST`, `TI0Z-MA`), `tdf_pack` (`11` official 5N/5D sigs, `v1`/`v2`/`v3 Hardened`, JFFS2 CRC, 5D safety gate, Web Dashboard 17-Device/DAS DDR API & GitHub MathJax linter) | **32 / 32 unit tests PASS** (Ubuntu & Windows CI) | [`compatibility-matrix.md`](docs/beyondraid/compatibility-matrix.md) |

*(See [**Current & Upcoming Devices & Dump Tracker (`devices/testing-tracker.md`)**](devices/testing-tracker.md) for every individual dump, exact zone counts, and why each test was run!)*

---

## Quickstart — Recover Data Without a Drobo (Python 3.10+, Zero Dependencies)

> **CRITICAL:** Never insert drives needing recovery back into a live Drobo (BeyondRAID's background `ClusterScavenger` can permanently unmap deleted blocks). **Always dump your physical drives to read-only `.img` clones first**, disconnect your original drives, and run recovery ONLY on the `.img` copies — see [Data Recovery Guide](docs/guides/data-recovery.md).

```powershell
# Option A (Plug-and-Play External USB/SATA Caddy — Windows & Linux Stage 4A):
#   Windows: Right-click beyondraid\recovery\launchers\recover_windows.bat -> Run as administrator
#   Linux  : sudo beyondraid/recovery/launchers/recover_linux.sh
python -m beyondraid.recovery live-scan
python -m beyondraid.recovery mount --live-disks --drive R:   # Windows read-only R:\ + NBD :10809!

# Option B (Safe Clone First — Recommended for Failing Drives):
python tools/dump_drobo_disks.py --list
python tools/dump_drobo_disks.py --auto --dest D:\DroboDump

# Option C (Easy Desktop GUI — Browse, Verify, Recover & Mount Virtual Drive):
python -m beyondraid.recovery gui

# Option D (CLI on .img Clones):
python -m beyondraid.recovery scan disk1.img disk2.img disk3.img
python -m beyondraid.recovery mount --drive R: disk1.img disk2.img disk3.img
python -m beyondraid.recovery extract --remote-path /Recovery_Test -o D:\Recovered disk1.img disk2.img disk3.img
```

---

## Repository Layout

```text
open-drobo-project/
├── README.md                          # Project overview, intro, disclaimer & quickstart
├── CHANGELOG.md                       # Release history
├── LICENSE                            # GNU General Public License v3.0 (GPL-3.0)
├── ROADMAP.md                         # Active forward roadmap (Phase 2.5 → 5D/Pro → Clean-Room Engine → Dashboards)
├── ROADMAP-COMPLETED.md               # Archive of all completed & verified milestones
├── CONTRIBUTING.md                    # How to contribute tests, firmware analyses & new device models
│
├── beyondraid/                        # [DEVICE-INDEPENDENT] BeyondRAID core software
│   ├── recovery/                      # Read-only CLI, Desktop GUI, ext4/NTFS, Stage 4A NBD/WebDAV Mount & Caddy Launchers
│   ├── engine/                        # Future clean-room open-source BeyondRAID engine (Stages 4B–4D)
│   └── tests/                         # Offline BeyondRAID + NTFS + Stage 4A NBD/WebDAV/Live-Caddy unit tests
│
├── devices/                           # [BY DEVICE MODEL & FIRMWARE VERSION]
│   ├── README.md                      # Device directory + 17/17-model unsigned TDIH firmware catalog
│   ├── testing-tracker.md             # Current & upcoming devices, full dump ledger & pre-teardown checklists
│   ├── drobo-5n/                      # Drobo 5N ("Shockwave") — Owned, Active & Verified (FW 3.1.1–4.3.1, v1/v2/v3, DOM, LEDs, PMU)
│   ├── drobo-5d/                      # Drobo 5D ("Bumblebee") — Owned, 5/5-Bay Recovery Verified, 34-Photo Teardown, DOM & Active PMU Rescue
│   ├── drobo-b800fs/                  # Drobo B800fs ("Fugitoid", 8-Bay NAS) — Owned by Acbace25, queued after 5N & 5D!
│   └── drobo-pro/                     # DroboPro ("DRPR1-A", 8-Bay) — Shared MV78200 baseline (community target)
│
├── tools/                             # [SHARED RE TOOLS] Disk dumper, drobo5n-leds/, .tdf unpacker/packer, CLI-REFERENCE.md, ARM32 disasm
│   ├── CLI-REFERENCE.md               # Unified CLI, flags, env vars & passthrough wiki for EVERY tool in the repo
│   ├── drobo5n-leds/                  # Dedicated Drobo 5N LED light-show controller (default 'apeshit'), Lab-Mode .tdf builder & wiki
│   └── decrypt-drobo-diags/           # Official Drobo Go diagnostic decryptor (credit: jasonobroin/decryptDroboDiags)
├── dashboard/                         # Open-source Drobo Dashboard replacement (Phase 5)
│
└── docs/                              # [PROJECT WIKI — SPECS, MATH, FAQ, GUIDES & LEGAL]
    ├── INDEX.md                       # Master wiki index
    ├── beyondraid/                    # Algorithms & Math, Engineering FAQ, Migration Charts, On-Disk Spec, Compatibility Matrix
    ├── guides/                        # Hardware-free recovery guide + complete 1–8 bay CLI command reference
    ├── protocols/network-protocol.md  # Shared LAN & Drobo Dashboard SCSI/XML protocol reference
    └── legal/ip-and-patents.md        # BeyondRAID patents & StorCentric bankruptcy history
```

## License & Maintainer

- **License:** [GNU General Public License v3.0 (GPL-3.0)](LICENSE) — keeps all OpenDroboProject code free and open-source forever.
- **Founder & Maintainer:** **Acbace25**
