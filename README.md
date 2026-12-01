# OpenDroboProject (`Acbace25/OpenDroboProject`)

**World-first open-source BeyondRAID reverse-engineering, hardware-free data recovery, and Drobo preservation project** — licensed under **GNU GPL-3.0**.

> **Current Release (`v1.2` — Drobo 5N, Drobo 5D, 17-Model Matrix, MSP430 Death Analysis & LED Light-Show Suite):** Full 1–5 bay Drobo 5N (`ext4`) **AND** live mixed-size Drobo 5D (`500 GB + 1 TB + 2 TB`, `64 TiB` `NTFS` + `TI0Z-MA`) hardware-free recovery (CLI + built-in Desktop GUI), complete 17-model hardware/firmware matrix (`imageKey = 0x18812005`), MSP430 PMU battery-death proof, 104-`<CmdID>` Dashboard & 52-DroboApp catalog, dedicated [`tools/drobo5n-leds/`](tools/drobo5n-leds/README.md) light-show & Lab-Mode `.tdf` controller, and unified [`tools/CLI-REFERENCE.md`](tools/CLI-REFERENCE.md) wiki ([`CHANGELOG.md`](CHANGELOG.md)).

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
| ✅ **Working & Verified** | **Hardware-free read-only data recovery** (CLI **and** zero-dependency Windows/macOS/Linux **Desktop GUI**!) for **Drobo 5N (`ext4`)** (1–5 bays, SDR & DDR, single- and double-disk failures) and **Drobo 5D (`NTFS`)** (mixed drive sizes `500 GB + 1 TB + 2 TB`, `64 TiB` thin LUN, `TI0Z-MA` alignment, **both SDR 1-disk AND DDR 2-disk-failure** recovery). | **HFS+ / APFS / exFAT** partitions currently require `dump-lun` + an external reader (native HFS+ & read-only NBD/FUSE mounting planned in Phase 3). |
| ✅ **Working & Verified** | **Firmware & Hardware RE Tools + LIVE Custom `.tdf` Flashing (`v1` / `v2` / `v3`) + Web & Android Dashboards:** Parallel Windows disk dumper (`dump_drobo_disks.py`), `.tdf` unpacker & verified repacker (`tdf_pack.py`, `imageKey = 0x18812005` proven on **17/17** Drobo models), **live-hardware verified custom Drobo 5N `.tdf` [`v1`](devices/drobo-5n/custom-firmware/v1/README.md), [`v2`](devices/drobo-5n/custom-firmware/v2/README.md) & [`v3 Hardened`](devices/drobo-5n/custom-firmware/v3/README.md)** (1-byte `CmdID 51` unlock, all 17 LEDs, **60s standalone Boot Speed-5 Cylon @ full brightness**, zero dead-company phone-home hardening, built-in UPS auto-shutdown + Dropbear Admin SSH & `vxsh`), **100% compatible side-by-side with official Drobo Dashboard**, plus self-hosted **5N (LAN) + 5D (USB 3.0/TB DAS)** Web Dashboard (`dashboard/web/`) and native Android app (`dashboard/android/`)! | **Unclean power-pull recovery** (`J1`/`J2` write-journal replay & dirty mSATA cache `BFC-rmrh` overlay) is not yet implemented (Phase 2.5). |
| 🔄 **In Progress** | **Cross-Model Expansion:** All 8 modern ARM32 `understandLayout()` whitelists decoded, official migration charts documented, Drobo 5D DDR + DOM dump (to unlock custom 5D `.tdf` safely) & DroboPro (`8-bay`) queued next. | **Live 8-bay DroboPro (`HStripe7/9`, `DRStripe8`)** and **Drobo 5D custom `.tdf`** (waiting on safe physical 5D DOM dump!) are queued next! |

---

## Documentation Starting Points (Project Wiki)

- [**Master Documentation Index (`docs/INDEX.md`)**](docs/INDEX.md) — Complete wiki map of every technical spec, device hub, and recovery guide.
- [**Data Recovery Guide**](docs/guides/data-recovery.md) & [**Complete Recovery CLI Reference**](docs/guides/recovery-cli-reference.md) — Step-by-step cloning workflow, Desktop GUI launch (`python -m beyondraid.recovery gui`), and copy-pasteable 2–8 bay commands.
- [**OpenDrobo Web Dashboard & Android App (`dashboard/`)**](dashboard/README.md) — Zero-dependency self-hosted Windows/macOS/Linux [**Web Dashboard**](dashboard/web/README.md) (1-click launch + live clickable Drobo 5N front panel + Demo Mode) and standalone native Kotlin/Compose [**Android App**](dashboard/android/README.md)!
- [**All Tools CLI & Passthrough Wiki (`tools/CLI-REFERENCE.md`)**](tools/CLI-REFERENCE.md) & [**Drobo 5N LED Light-Show & Lab-Mode `.tdf` Wiki**](tools/drobo5n-leds/README.md) — Every flag, variable, and passthrough command across every script in the repo, plus the default `apeshit` 6-act 5N front-panel light show.
- [**Complete 17-Model Hardware/OS Matrix**](devices/all-models-hardware-matrix.md) & [**MSP430 PMU Battery-Death Proof**](devices/drobo-5n/pmu-battery-and-death-analysis.md) — Every Drobo hardware model, DroboApps (52 apps) + Dashboard 104-`<CmdID>` catalog ([`droboapps-and-dashboard-catalog.md`](docs/protocols/droboapps-and-dashboard-catalog.md)), and the MSP430 Failsafe lockup root cause.
- [**Compatibility & Validation Matrix**](docs/beyondraid/compatibility-matrix.md) — Exact hardware-verified status by Device Model × Firmware × Drive Count × Redundancy Mode.
- [**BeyondRAID Algorithms, Data Structures & Complete Math**](docs/beyondraid/algorithms-and-math.md) — Full mathematical write-up: mixed-drive-size tier algebra, `TI0Z-MA` alignment, 7-byte `CATEntry`, all 30 zone layouts, Horizontal XOR, and Row-Diagonal Parity (`DRStripe4/5/6/8/10`).
- [**Drobo & BeyondRAID Engineering FAQ**](docs/beyondraid/architecture-faq.md) — Deep dives on 5D vs. 5N performance, why 5D prompts to format, `Ctrl+Alt+Shift+R` Read-Only mode, `/bd0/FlashConfigData`, and lazy DDR relayouts.
- [**Cross-Chassis Migration Charts & Universal Recovery Study**](docs/beyondraid/cross-chassis-and-migration.md) — Official Drobo migration matrices, all 8 ARM32 layout whitelists, and safe ways to recover packs across models.
- [**Device Hubs (`devices/`)**](devices/README.md) — [**Drobo 5N**](devices/drobo-5n/README.md) · [**Drobo 5D**](devices/drobo-5d/README.md) · [**DroboPro**](devices/drobo-pro/README.md) · 17-model `TDIH` catalog.

---

> ### Disclaimer, No Liability & AI Transparency Notice
>
> Drobo, BeyondRAID, and Drobo device names (such as Drobo 5N, Drobo 5D, DroboPro, etc.) and all related trademarks are the property of Data Robotics, Inc. / their respective owners. This repository is not affiliated with, endorsed by, or supported by Data Robotics, Inc., Drobo, StorCentric, or Nexsan in any way.
>
> **No Liability / Use At Your Own Risk:** All software, scripts, custom `.tdf` firmware images, disassembly notes, and hardware repair/teardown guides in this repository are provided **"AS IS", without warranty or guarantee of any kind** (GNU GPL-3.0 Sections 15–16). **Neither the project author/owner nor any contributors accept any responsibility or liability if anything breaks** — including bricked Drobos, damaged hardware/batteries/PMUs, lost or corrupted data, or network security issues. By downloading, building, flashing, or running anything from this repository, **you assume 100% of the risk**. Always work on **read-only `.img` clones** of your drives and keep verified internal DOM backups before modifying firmware.
>
> **AI Notice:** This project is developed with AI assistance. Because there is little to no public technical documentation for Drobo hardware or BeyondRAID, everything this project discovers and builds is documented openly — however, there is **no guarantee that everything is 100% accurate**, and it is likely that some documentation or edge cases still contain errors until verified against more hardware and disk-pack configurations. Contributions, corrections, and test reports are warmly welcome!

---

## Hardware-Verified Recovery Runs

Our zero-dependency Python 3 recovery tool ([`beyondraid/recovery/`](beyondraid/recovery/)) recovers files directly from raw BeyondRAID disk dumps **without needing a working Drobo unit** — in any bay order, including **degraded 1-disk AND 2-disk-missing parity/mirror reconstruction** across both **`ext4`** and **`NTFS`**:

| Verification Run | Device & Firmware | Disk Pack Config | Files & Volume Verified | Result |
|---|---|---|---|---|
| **1. Known-Truth Pack (`Recovery_Test`)** | Drobo 5N (`4.2.1`) | 3 × 500 GB HDDs (+ 250 GB mSATA cache), SDR, `ext4` | `27 / 27` files (`1.25 GiB`), healthy + dropping each HDD (`LD 0/1/2`) | **100% SHA-256 Match** (`181–323 MiB/s`) |
| **2. Blind Real-World Media Test (SDR)** | Drobo 5N (`4.2.1`) | 3 × 500 GB HDDs (unknown `.mp4`/`.mp3`/`.png`), SDR, `ext4` | `11 / 11` blind files (`2.63 GiB`), healthy + dropping each HDD (`LD 0/1/2`) | **100% SHA-256 Match** (`155–226 MiB/s`) |
| **3. 3-HDD Dual Disk Redundancy (`Mirrored3`)** | Drobo 5N (`4.2.1`) | 3 × 500 GB HDDs (`191/191` zones `Mirrored3`), DDR, `ext4` | `38 / 38` files (`3.88 GiB`), healthy + **2-disk failure** (ONLY 1 surviving disk!) | **100% SHA-256 Match** (`142–199 MiB/s`) |
| **4. 2-HDD (`Mirrored`) + 1-HDD (`SelfMirrored`)** | Drobo 5N (`4.2.1`) | 3 mixed unlabeled disks auto-grouped via `Pack UUID`, `ext4` | `38 / 38` files (`3.88 GiB`) healthy + either single survivor; `129` `SelfMirrored` zones | **100% SHA-256 Match** (`179–262 MiB/s`) |
| **5. 4-HDD Array (`MStripe4` + `HStripe4`)** | Drobo 5N (`4.2.1`) | 4 × 500 GB HDDs (`128 × MStripe4` + `7 × HStripe4`), SDR, `ext4` | `38 / 38` files (`3.88 GiB`), healthy + dropping each HDD (`LD #1..4`) | **100% SHA-256 Match** (`130–318 MiB/s`) |
| **6. 4-HDD DDR (`DRStripe4` + `Mirrored3`)** | Drobo 5N (`4.2.1`) | 4 × 500 GB HDDs (`10 × DRStripe4` `P+Q` RDP), DDR, `ext4` | `38 / 38` files (`3.88 GiB`), healthy + all 4 single drops + **ALL 6 double-disk failures** | **100% SHA-256 Match** across **11/11** runs (`119–340 MiB/s`) |
| **7. 5-HDD DDR (`DRStripe5` `12 KiB` + `Mirrored3`)** | Drobo 5N (`4.2.1`) | 5 × 500 GB HDDs (`12 × DRStripe5` `12 KiB` zero-pad col 0), DDR, `ext4` | `38 / 38` files (`3.88 GiB`), healthy + all 5 single drops + **ALL 10 double-disk failures** | **100% SHA-256 Match** across **16/16** runs (`45–328 MiB/s`) |
| **8. 5-HDD SDR (`HStripe5` + Mixed Zones)** | Drobo 5N (`4.2.1`) | 5 × 500 GB HDDs (`HStripe5`+`DRStripe5`+`MStripe4`+`Mirrored3`), `ext4` | `38 / 38` files (`3.88 GiB`), healthy + dropping every single HDD (`LD #1..5`) | **100% SHA-256 Match** across **6/6** runs (`89–202 MiB/s`) |
| **9. Mixed-Size Drobo 5D SDR (`NTFS` + `TI0Z-MA`)** | **Drobo 5D (`4.2.3`)** | **`500 GB + 1 TB + 2 TB`** mixed drives (no cache), `0/34` DAS, `126 × Mirrored` (`LD 1+2`) + `6 × HStripe3` (`LD 0+1+2`), `64 TiB` **NTFS** (`16 KiB` clusters, `TI0Z-MA +8s`) | **`38 / 38` files (`3.88 GiB`)**, healthy + dropping `500 GB`, `1 TB`, and `2 TB` drives individually! | **100% SHA-256 Match** across **4/4** runs (`69–289 MiB/s`, `0` errors) |
| **10. Mixed-Size Drobo 5D DDR (`Mirrored3`, `NTFS`)** | **Drobo 5D (`4.2.3`)** | **`500 GB + 1 TB + 2 TB`** mixed drives converted to **DDR** (`135/135` active zones `Mirrored3`, `ZIS seq=693`), `0/34` DAS, `64 TiB` **NTFS** (`TI0Z-MA +8s`) | **`38 / 38` files (`3.88 GiB`)**, healthy + all 3 single-disk drops + **ALL 3 DOUBLE-DISK FAILURES** (ONLY `500 GB`, ONLY `1 TB`, or ONLY `2 TB` surviving!) | **100% SHA-256 Match** across **7/7** runs (`145–343 MiB/s`, `0` errors) |
| **11. Offline Unit Suites** | Device-independent | BeyondRAID (`104` RDP pairs), NTFS (4–128 KiB clusters, `$ATTRIBUTE_LIST`, `TI0Z-MA`), `tdf_pack` (`11` official 5N/5D sigs + round-trip + `v1`/`v2`/`v3 Hardened` custom firmware, Drepper SHA-512, JFFS2 CRC scan, 5D Activity patch & Web Dashboard 17-Device/DAS API) | `25 / 25` unit tests | **PASS** |

---

## Quickstart — Recover Data Without a Drobo (Python 3.10+, Zero Dependencies)

> **CRITICAL:** Never insert drives needing recovery back into a live Drobo (BeyondRAID's background `ClusterScavenger` can permanently unmap deleted blocks). **Always dump your physical drives to read-only `.img` clones first**, disconnect your original drives, and run recovery ONLY on the `.img` copies — see [Data Recovery Guide](docs/guides/data-recovery.md).

```powershell
# Step 1 (Windows Admin): Dump all attached BeyondRAID drives read-only to .img copies (any bay count!)
python tools/dump_drobo_disks.py --list
python tools/dump_drobo_disks.py --auto --dest D:\DroboDump

# Step 2A (Easy Desktop GUI): Browse & recover ext4 or NTFS files visually (Windows/macOS/Linux!)
python -m beyondraid.recovery gui

# Step 2B (CLI): Inspect, browse, verify, or extract directly from your .img copies
python -m beyondraid.recovery scan disk1.img disk2.img disk3.img
python -m beyondraid.recovery inspect disk1.img disk2.img disk3.img
python -m beyondraid.recovery ls -r -p / disk1.img disk2.img disk3.img
python -m beyondraid.recovery extract --remote-path /Recovery_Test -o D:\Recovered disk1.img disk2.img disk3.img
```

---

## Repository Layout

```text
open-drobo-project/
├── README.md                          # Project overview, intro, disclaimer & quickstart
├── CHANGELOG.md                       # Release history
├── LICENSE                            # GNU General Public License v3.0 (GPL-3.0)
├── ROADMAP.md                         # Phased roadmap (5N/5D Recovery → Pro → Open BeyondRAID → Custom OS)
├── CONTRIBUTING.md                    # How to contribute tests, firmware analyses & new device models
│
├── beyondraid/                        # [DEVICE-INDEPENDENT] BeyondRAID core software
│   ├── recovery/                      # Hardware-free read-only CLI, Desktop GUI (`gui.py`), ext4 & NTFS readers
│   ├── engine/                        # Future clean-room open-source BeyondRAID engine (Phase 4)
│   └── tests/                         # Offline BeyondRAID + NTFS + TI0Z-MA + GUI unit tests
│
├── devices/                           # [BY DEVICE MODEL & FIRMWARE VERSION]
│   ├── README.md                      # Device directory + 17/17-model unsigned TDIH firmware catalog
│   ├── drobo-5n/                      # Drobo 5N ("Shockwave") — Active & Verified (FW 3.1.1–4.3.1, DOM, LEDs, PMU, Linux)
│   ├── drobo-5d/                      # Drobo 5D ("Bumblebee") — Active & Verified (FW 3.2.2–4.2.3, 5N comparison, NTFS live-tested)
│   └── drobo-pro/                     # DroboPro ("DRPR1-A", 8-Bay) — Hardware/FW baseline seeded, live tests queued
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
