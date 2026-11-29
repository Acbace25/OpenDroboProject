# OpenDroboProject (`Acbace25/OpenDroboProject`)

**World-first open-source BeyondRAID reverse-engineering, hardware-free data recovery, and Drobo preservation project** — licensed under **GNU GPL-3.0**.

> **Current Release: `v1.1`** — Full 1–5 bay Drobo 5N SDR & DDR data recovery + verified `.tdf` firmware repacking ([`tools/tdf_pack.py`](tools/tdf_pack.py)), complete Project "North Star" LED/I²C/PMU hardware map ([`devices/drobo-5n/leds-and-i2c.md`](devices/drobo-5n/leds-and-i2c.md)), full internal eUSB DOM specs, and complete 1–8 bay CLI reference ([`CHANGELOG.md`](CHANGELOG.md)).

> ### Disclaimer & AI Transparency Notice
>
> Drobo, BeyondRAID, and Drobo device names (such as Drobo 5N, Drobo 5D, DroboPro, etc.) and all related trademarks are the property of Data Robotics, Inc. / their respective owners. This repository is not affiliated with, endorsed by, or supported by Data Robotics, Inc., Drobo, StorCentric, or Nexsan in any way.
>
> The information, documentation, and software provided in this repository are provided **as-is, without warranty or guarantee of any kind**, and may be used strictly at your own risk. Always work on **read-only clones** of your drives.
>
> This is a solo hobby project by **Acbace25** dedicated to fully open-sourcing my own Drobo devices — for example, so that if a Drobo 5N dies one day, anyone can connect the drives to an external multi-bay drive caddy, dump the disks, and recover their data for free without paying steep commercial recovery license fees.
>
> **AI Notice:** This project is developed with AI assistance. Because there is little to no public technical documentation for Drobo hardware or BeyondRAID, everything this project discovers and builds is documented openly — however, there is **no guarantee that everything is 100% accurate**, and it is likely that some documentation or edge cases still contain errors until verified against more hardware and disk-pack configurations. Contributions, corrections, and test reports are warmly welcome!

---

## What Works Today (Verified Hardware-Free Recovery)

Our zero-dependency Python 3 recovery tool ([`beyondraid/recovery/`](beyondraid/recovery/)) recovers files directly from raw BeyondRAID disk dumps **without needing a working Drobo unit** — in any bay order, including **degraded 1-disk AND 2-disk-missing parity/mirror reconstruction** (`Mirrored`, `Mirrored3`, `HStripe*`, `MStripe*`, `M3Stripe*`, and `DRStripe*` Row-Diagonal Parity `P+Q`):

| Verification Run | Device & Firmware | Disk Pack Config | Files & Volume Verified | Result |
|---|---|---|---|---|
| **1. Known-Truth Pack (`Recovery_Test`)** | Drobo 5N (`4.2.1-8.123.114095`) | 3 × 500 GB HDDs (+ 250 GB mSATA cache SSD), Single Disk Redundancy | `27 / 27` files (`1.25 GiB`), healthy + dropping each HDD (`LD 0/1/2`) | **100% SHA-256 Match** (`181–323 MiB/s`) |
| **2. Blind Real-World Media Test (`Dump extra`, SDR)** | Drobo 5N (`4.2.1-8.123.114095`) | Same 3 × 500 GB HDDs after live writes (unknown `.mp4` videos, `.mp3` songs, `.png` images) | `11 / 11` blind files (`2.63 GiB`), healthy + dropping each HDD (`LD 0/1/2`) | **100% SHA-256 Match** vs. original PC files (`155–226 MiB/s`) |
| **3. 3-HDD Dual Disk Redundancy (`Mirrored3`, DDR)** | Drobo 5N (`4.2.1-8.123.114095`) | Same 3 × 500 GB HDDs relayouted to DDR (`191/191` active zones `Mirrored3`, `seq=1025`) | `38 / 38` files (`3.88 GiB`), healthy + **2-disk failure** (recovering from **ONLY 1 surviving disk**: Disk 1, Disk 2, or Disk 3 alone!) | **100% SHA-256 Match** on every single surviving disk (`142–199 MiB/s`) |
| **4. 2-HDD Array (`Mirrored`, SDR) + 1-HDD (`SelfMirrored`) Mixed Scan** | Drobo 5N (`4.2.1-8.123.114095`) | 3 unlabeled disks mixed from two factory resets (`scan` separated 2-HDD `Mirrored` pack from 1-HDD `SelfMirrored` disk via `Pack UUID`) | `38 / 38` files (`3.88 GiB`) on 2-HDD pack (healthy + Disk 1 alone + Disk 2 alone); `129/129` `SelfMirrored` zones + GPT decoded on 1-HDD disk | **100% SHA-256 Match** (`179–262 MiB/s`) |
| **5. 4-HDD Array (`MStripe4` + `HStripe4`, SDR)** | Drobo 5N (`4.2.1-8.123.114095`) | 4 × 500 GB HDDs (`LD #1..4`, `128 × MStripe4` RAID-10 + `7 × HStripe4` XOR parity, `seq=152`) | `38 / 38` files (`3.88 GiB`), healthy + dropping every single HDD (`LD #1`, `#2`, `#3`, `#4`) | **100% SHA-256 Match** across all 5 runs (`130–318 MiB/s`) |
| **6. 4-HDD Dual Disk Redundancy (`DRStripe4` + `Mirrored3`, DDR)** | Drobo 5N (`4.2.1-8.123.114095`) | 4 × 500 GB HDDs (`LD #1..4`, `128 × Mirrored3` + `10 × DRStripe4` `P+Q` RDP, `seq=712`) | `38 / 38` files (`3.88 GiB`), healthy + all 4 single-disk drops + **ALL 6 double-disk failures** (only 2 surviving disks at a time!) | **100% SHA-256 Match** across all **11/11** runs (`119–340 MiB/s`, `0` warnings) |
| **7. 5-HDD Dual Disk Redundancy (`DRStripe5` `12 KiB` + `Mirrored3`, DDR)** | Drobo 5N (`4.2.1-8.123.114095`) | 5 × 500 GB HDDs (`LD #1..5`, `128 × Mirrored3` + `12 × DRStripe5` `12 KiB` `P+Q` RDP with leading zero-pad col 0, `seq=756`) | `38 / 38` files (`3.88 GiB`), healthy + all 5 single-disk drops + **ALL 10 double-disk failures** (only 3 surviving disks at a time!) | **100% SHA-256 Match** across all **16/16** runs (`45–328 MiB/s`, `0` warnings) |
| **8. 5-HDD Single Disk Redundancy (`HStripe5` + Mixed Zones, SDR)** | Drobo 5N (`4.2.1-8.123.114095`) | 5 × 500 GB HDDs (`LD #1..5`, `11 × HStripe5` + `5 × DRStripe5` + `1 × MStripe4` + `127 × Mirrored3`, `seq=793`) | `38 / 38` files (`3.88 GiB`), healthy + dropping every single HDD (`LD #1`–`#5`) | **100% SHA-256 Match** across all **6/6** runs (`89–202 MiB/s`, `0` warnings) |
| **9. Offline Synthetic Suite** | Device-independent | `Mirrored`, `Mirrored3`, `HStripe3`, `MStripe4`, **all 104 2-disk failure pairs** across `DRStripe4/5/6/8/10`, 18-bit `CATEntry`, `Pack UUID` mismatch check | `11 / 11` unit tests | **PASS** |

See the full **[Device, Firmware & Disk-Pack Compatibility Matrix](docs/beyondraid/compatibility-matrix.md)** for what is verified today vs. actively queued next (Drobo 5D, DroboPro, unclean-shutdown journal/cache replay).

---

## Quickstart — Recover Data Without a Drobo (Python 3.10+, Zero Dependencies)

> **CRITICAL:** Never insert drives needing recovery back into a live Drobo (BeyondRAID's background `ClusterScavenger` can permanently unmap deleted blocks). **Always dump your physical drives to read-only `.img` clones first** (using [`tools/dump_drobo_disks.py`](tools/dump_drobo_disks.py) on Windows or `ddrescue` on Linux), disconnect your original drives, and run recovery ONLY on the `.img` copies — see [Data Recovery Guide](docs/guides/data-recovery.md).

```powershell
# Step 1 (Windows Admin): Dump all attached BeyondRAID drives read-only to .img copies (any bay count!)
python tools/dump_drobo_disks.py --list
python tools/dump_drobo_disks.py --auto --dest D:\DroboDump

# Step 2: Run recovery ONLY against the .img copies (bay order does not matter!)
# Don't know which drives belong together? Scan & auto-group by Pack UUID:
python -m beyondraid.recovery scan disk1.img disk2.img disk3.img disk4.img

# Inspect pack metadata, CRCs, disks, LUNs, GPT, and ext4 label:
python -m beyondraid.recovery inspect disk1.img disk2.img disk3.img disk4.img

# 2. List files inside the ext4 volume directly (works natively on Windows, macOS, and Linux)
python -m beyondraid.recovery ls -r -p /Shares/Public disk1.img disk2.img disk3.img

# 3. Extract a file or entire folder (strictly read-only)
python -m beyondraid.recovery extract --remote-path /Shares/Public/MyFolder -o ./recovered disk1.img disk2.img disk3.img

# 4. Simulate a failed drive (--drop-ld 0) to verify degraded XOR/mirror recovery
python -m beyondraid.recovery hash --drop-ld 0 --remote-path /Shares/Public/example.mp4 disk1.img disk2.img disk3.img

# 5. Export a raw byte range from a virtual LUN for external NTFS/HFS+/ext4 tools
python -m beyondraid.recovery dump-lun --offset 0x100000 --length 0x40000000 -o slice.img disk1.img disk2.img disk3.img
```

---

## Project Pillars & Repository Layout

This repository is organized cleanly by **what is device-independent software** versus **what is specific to each Drobo hardware model and firmware version**:

```text
open-drobo-project/
├── README.md                          # Project overview, disclaimer & quickstart (this file)
├── CHANGELOG.md                       # Release history (v0.1 → v1.1)
├── LICENSE                            # GNU General Public License v3.0 (GPL-3.0)
├── ROADMAP.md                         # Phased roadmap (5N Recovery → 5D/Pro → Open BeyondRAID → Custom OS)
├── CONTRIBUTING.md                    # How to contribute tests, firmware analyses & new device models
│
├── beyondraid/                        # [DEVICE-INDEPENDENT] BeyondRAID core software
│   ├── recovery/                      # Hardware-free read-only recovery CLI & library (Active Focus)
│   ├── engine/                        # Future clean-room open-source BeyondRAID engine (Endgame Goal)
│   └── tests/                         # Offline synthetic unit tests + live-pack regression suite
│
├── devices/                           # [BY DEVICE MODEL & FIRMWARE VERSION]
│   ├── README.md                      # Device family comparison (5N vs 5D vs DroboPro vs 5N2)
│   ├── drobo-5n/                      # Drobo 5N (5-Bay NAS, Armada XP, ext4) — Active & Verified
│   │   ├── firmware/                  # Per-version .tdf releases, unpacked binaries & symbols (3.1.1 – 4.3.1 + PMU)
│   │   ├── dom/                       # Internal USB Disk-on-Module (eUSB DOM) OS files & decoded binary specs
│   │   ├── custom-linux/              # Mainline Debian 13, LEDs & PMU daemon work
│   │   └── *.md                       # Hardware map, LEDs/I2C ("North Star"), custom .tdf feasibility, PMU UART protocol
│   ├── drobo-5d/                      # Drobo 5D (5-Bay DAS USB3/Thunderbolt) — Owned, queued
│   └── drobo-pro/                     # DroboPro (8-Bay iSCSI/FireWire/USB) — Owned, queued
│
├── tools/                             # [SHARED RE TOOLS] Disk dumper, .tdf unpacker/packer, ELF symbol & ARM32 disassembler
├── dashboard/                         # Open-source Drobo Dashboard replacement (future)
│
└── docs/                              # [CROSS-DEVICE SPECS, GUIDES & LEGAL]
    ├── INDEX.md                       # Master documentation map
    ├── beyondraid/                    # Compatibility matrix, verified on-disk spec, ZoneTable spec, RE proof ledger
    ├── guides/                        # Hardware-free recovery guide + complete 1–8 bay CLI command reference
    ├── protocols/network-protocol.md  # Shared LAN discovery & management protocol
    └── legal/ip-and-patents.md        # BeyondRAID patents & StorCentric bankruptcy history
```

---

## Documentation Starting Points

- [**Master Documentation Index**](docs/INDEX.md) — Complete map of all specs, device folders, and guides.
- [**Complete Recovery CLI & Dumper Command Reference**](docs/guides/recovery-cli-reference.md) — Copy-pasteable 2-, 3-, 4-, 5-, and 8-bay recipes plus every CLI option and flag.
- [**Compatibility Matrix**](docs/beyondraid/compatibility-matrix.md) — Exact status by Device Model × Firmware × Drive Count × Redundancy Mode.
- [**BeyondRAID On-Disk Format (Verified Spec)**](docs/beyondraid/on-disk-format.md) — Byte-verified `DIS v19`, `RMMD`, `ZoneTabl`, `Z0IT`, `CATLooku`, 7-byte `CATEntry`, striping & parity math, and CRC-32 algorithms.
- [**Reverse-Engineering Methodology & Proof Ledger**](docs/beyondraid/reverse-engineering-methodology.md) — Exact `runesa.vxe` symbol addresses, ARM32 proofs, and reproducible stdlib-only tools.
- [**Drobo 5N Hub**](devices/drobo-5n/README.md) — Hardware map, firmware `3.1.1`–`4.3.1` binaries & symbols, internal DOM OS files, PMU protocol, and mainline Linux notes.

## License & Maintainer

- **License:** [GNU General Public License v3.0 (GPL-3.0)](LICENSE) — keeps all OpenDroboProject code free and open-source forever.
- **Founder & Maintainer:** **Acbace25**
