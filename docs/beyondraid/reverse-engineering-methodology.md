# BeyondRAID Reverse-Engineering Methodology & Proof Ledger

This document permanently records **every reverse-engineering method, binary proof, exact firmware symbol/address, and verification run** used by Open-Drobo-Project to crack Drobo BeyondRAID and build an independent open-source recovery engine. Everything here is 100% reproducible using only Python 3 standard library tools included in this repository.

---

## 1. Drobo 5N Storage Roles (Do Not Confuse!)

The Drobo 5N is a **5-bay NAS** with **three physically and logically distinct storage tiers**:

| Storage Tier | Physical Hardware | Role | Part of BeyondRAID Pack? |
|---|---|---|---|
| **1. Front Drive Bays (Up to 5 × 3.5" SATA)** | e.g., 3 × 500 GB HDDs in our baseline test pack (`LD #0`, `LD #1`, `LD #2`) | Primary data-storage array holding BeyondRAID regions, ZoneManager replicas, Zone 0 metadata, CAT zones, and user data zones. | **Yes** (`disk_flags` bit `0x02000000 = 0`, `RMMD` region padding = `8` sectors) |
| **2. Underside Accelerator Cache Slot (1 × SSD)** | 250 GB cache SSD (`LD #3` in our baseline test pack; mSATA slot / M.2-to-mSATA adapter) | Drobo Hot Data Cache (`BFC`). Registered inside BeyondRAID with its own `DIS v19` and `RMMD`, storing `BFC-rmrh` cache metadata rather than user capacity zones. | **Yes — Cache Member Only** (`disk_flags` bit `0x02000000 = 1`, `RMMD` region padding = `64` sectors) |
| **3. Internal USB Disk-on-Module (eUSB DOM)** | Apacer ~981 MB internal USB 2.0 DOM (`1005:b155`) mounted on the mainboard | Stores the Drobo 5N's bootloader backup (`UBSW.bin`), VxWorks & Linux firmware (`vxWorks`, `runesa.vxe`, `LxImage`), `ENVY.bin`, and crashlogs. | **No** — completely separate from BeyondRAID disk packs |

---

## 2. Reproducible Reverse-Engineering Pipeline (Zero Third-Party Tools)

Every single on-disk formula in [`on-disk-format.md`](on-disk-format.md) was independently proved from Drobo 5N firmware **`release.Drobo5N.4-2-1.tdf`** using three stdlib-only scripts in this repository:

### Step 1 — Unpack & CRC-Verify `.tdf` Firmware Containers
Tool: [`tools/tdf_unpack.py`](../../tools/tdf_unpack.py)
- Decoded the 556-byte Big-Endian `TDIH` header (`>4sIIIII` 24-byte segment descriptors: `tag`, `rel_offset`, `size`, `flags`, `build_tag`, `ieee_crc32`).
- Verified **20/20 segments IEEE CRC-32 OK** across all 5 Drobo 5N releases (`3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, `4.3.1`), unpacked directly under [`devices/drobo-5n/firmware/`](../../devices/drobo-5n/firmware/README.md).
- Extracted `RTPI` → **`runesa.vxe`** (11.2 MB ARM32 VxWorks RTP ELF — the entire BeyondRAID storage engine).

### Step 2 — Dump Unstripped C++ Symbols from `runesa.vxe`
Tool: [`tools/dump_elf_symbols.py`](../../tools/dump_elf_symbols.py)
- Confirmed `runesa.vxe` ships **completely unstripped** with **10,573 named C++ symbols** across all BeyondRAID subsystems (`DIS`, `DiskPackManager`, `RegionManager`, `ZoneTable`, `ZoneManager`, `Zone0InfoTable`, `CATLookupTable`, `CATEntry`, `LayoutManager`, `BFC`, `J1Manager`, `J2Manager`), exported to [`devices/drobo-5n/firmware/4.2.1/runesa_symbols.json`](../../devices/drobo-5n/firmware/4.2.1/README.md).

### Step 3 — Disassemble Exact ARM32 Functions
Tool: [`tools/disasm_arm32.py`](../../tools/disasm_arm32.py)
- Built a zero-dependency ARM32 (A32) disassembler with ELF symbol & string-literal annotation so anyone can inspect any `runesa.vxe` function directly from Python:
  ```powershell
  python tools/disasm_arm32.py --elf devices/drobo-5n/firmware/4.2.1/unpacked/runesa.vxe --symbols devices/drobo-5n/firmware/4.2.1/runesa_symbols.json --symbol _ZNK8CATEntry4DumpERSo
  ```

---

## 3. Complete `runesa.vxe` (4.2.1) Binary Proof Ledger

Each row links an on-disk rule in [`beyondraid/recovery/`](../../beyondraid/recovery/) to the exact ARM32 function in `runesa.vxe` that proved it:

| On-Disk Rule / Formula | Mangled Symbol in `runesa.vxe` (4.2.1) | Virtual Address | Size | Key Verified Proof |
|---|---|---:|---:|---|
| **CRC Variant A (`GetCRC`)** | `GetCRC` | `0x00250520` | 72 B | IEEE table `CRCTable` (`0x0074C7A4`), `mov r0, #0` (init `0`), no final invert (`xorout = 0`). |
| **CRC Variant B (`GetGPTCRC`)** | `GetGPTCRC` | `0x002505B8` | 76 B | IEEE table `CRCTable`, `mvn r0, #0` (init `0xFFFFFFFF`), final `mvn r0, r0` (`xorout = 0xFFFFFFFF`). |
| **`DIS` LBA 0 CRCs (all 4)** | `_ZN3DIS15updateSingleDisEPNS_20LogicalDiskContainerER9IOTrackerb` | `0x00089950` | 2,704 B | `0x60 = GetCRC(0x00:0x60)`; `0x64 = GetGPTCRC(0x68 : 0x68+size-4)`; `0x150 = GetCRC(0x134:0x150)` (28 B); `0x15C = GetCRC(0x154:0x15C)` (8 B). |
| **`ZoneTabl` ZIS Validation** | `_ZN9ZoneTable11ValidateZISEPNS_23ZoneInfoStructureHeaderE` | `0x0053B338` | 288 B | Checks magic `0x5461626C` / `0x5A6F6E65` (`b"lbaTenoZ"`), zeroes `+0x08`, checks `GetCRC(hdr, hdr->size)` (56 B). |
| **Zone 0 `InfoTabl` Validation** | `_ZN14Zone0InfoTable8ValidateEb` | `0x00222E50` | 568 B | Zeroes `+0x0C`, checks `GetGPTCRC(z0it, size)` (`0x4C8` = 1224 B) with `GetCRC` legacy fallback. |
| **`CATLooku` Header & LUN Table** | `_ZNK14CATLookupTable10reportLunsERSo` | `0x003AAC04` | 1,508 B | Per-LUN `max_lba_lo` at `+0x1C + lun*16`, `max_lba_hi` at `+0x11C + lun*4`, `lun_id` at `+0x15C + lun*2`, flags (`0x02` = BACKUP) at `+0x14 + lun*16`; `total_sectors = max_lba + 1`. |
| **`CATLooku` Chunks/Zone & CRC** | `_ZN14CATLookupTable24ReadCATZoneChunksPerZoneEv` / `Validate` | `0x003B2A94` / `0x003B512C` | 724 B / 4,320 B | `chunksPerZone` at `+0x114` (v6) or `+0x24` (v1); CRC at `+0x118` (v6) or `+0x28` (v1) via `GetCRC(hdr, hdr_size)` (`0x017E` = 382 B). |
| **`CATLooku` Multi-LUN Data Offset** | `_ZN14CATLookupTable22ReadOneCATZoneInfoDataEmR9IOTracker` | `0x003B244C` | 280 B | `offset = 0x200 + lun_index * per_lun_stride`. |
| **7-Byte `CATEntry` Bitfields** | `_ZNK8CATEntry4DumpERSo` | `0x003A8768` | 236 B | `Zone (18b) = b0 \| ((b1 & 0x3F) << 8) \| (((b4 >> 3) & 0x0F) << 14)`; `Cluster (18b) = (b1 >> 6) \| (b2 << 2) \| (b3 << 10)`; `HashKey = (b4 & 7) \| (b5 << 8)`; `Timestamp = b6`. |
| **Default Stripe Block Sizes** | `_ZN9ZoneTable14ZoneTableEntry25GetDefaultStripeBlockSizeENS0_14RedundancyTypeE` | `0x0053A214` | 108 B | `DRStripe5/6` → `0x3000` (12 KiB); `PQStripe4..10` → `0x8000` (32 KiB); all others → `0x4000` (16 KiB). |
| **Stripe Widths & Region Counts** | `GetStripeWidth` / `GetStripeDataWidth` / `GetRegionCount` | `0x0053AF58` / `0x0053AE38` / `0x0053B0A0` | 328 / 288 / 464 B | Complete 30-entry switch tables confirming `data_cols`, `stripe_width`, and `total_regions = width * (24 // data_cols)`. |
| **Data Slot Formula (All 30 Modes)** | `_ZNK9ZoneTable14ZoneTableEntry19CalculateDataRegionEmRj` | `0x0053A848` | 708 B | `Mirrored`: load-balanced by `ZoneNum & 1` across `0..23` / `24..47`; `Mirrored3`: `ZoneNum % 3`; Striped: `slot = ((zoff // bs) % data_cols) * (24 // data_cols) + zoff // (region_bytes * data_cols)`. |
| **Primary Parity / Mirror Slot** | `_ZNK9ZoneTable14ZoneTableEntry32CalculatePrimaryRedundancyRegionEmRj` | `0x0053A55C` | 748 B | `HStripe*` / `DRStripe*` / `PQStripe*`: non-rotating primary XOR parity `P` always in column `data_cols` (`slots 24..24+rpc-1`). `MStripe*` / `M3Stripe*`: mirror of `slot` at `slot + 24`. |
| **Secondary Parity / 3rd Mirror Slot** | `_ZNK9ZoneTable14ZoneTableEntry34CalculateSecondaryRedundancyRegionEmRj` | `0x0053A334` | 552 B | `Mirrored3` / `M3Stripe*`: 3rd copy at `slot + 48`. `DRStripe*` / `PQStripe*`: secondary parity `Q` in column `data_cols + 1` (`slots 24+rpc..24+2*rpc-1`). |
| **DRStripe Super-Stripe Size** | `_ZNK9ZoneTable14ZoneTableEntry22GetSuperStripeLineSizeEv` | `0x0053B680` | 224 B | `DRStripe4..10` super-stripe sizes: `4, 12, 16, 36, 80` × `block_size` (`m = p - 1` rows for prime $p \in \{3, 5, 5, 7, 11\}$). |
| **DRStripe Diagonal `Q` Generator** | `_ZN10DataWindow17buildXOR2DWindowsEmPPS_S1_m` / `_Z17XORDiagonalWindowR10DataWindowPPS_jm` | `0x0045AFAC` / `0x002203D8` | 3,028 / 1,948 B | Proved exact Row-Diagonal Parity (RDP): $Q[d] = \bigoplus_{r=0}^{p-2} \text{grid}[r][(r + d) \bmod p]$ across padded data columns + `P`, omitting diagonal $(c - r) \bmod p = p - 1$. |
| **DRStripe Zero-Padding & 2-Disk Solver** | `_ZNK11ZoneManager27RecoverDRStripeBlockWithDataE...` (`0x004F03B0`) / `RecoverDRStripeBlockSecondary` | `0x004F03B0` / `0x004F1AC8` | 5,912 / 7,432 B | Proved **leading** zero-padding (`DRStripe5` pads col 0 to width 6; `DRStripe10` pads cols 0–1 to width 12) and full 2-disk iterative RDP recovery matrix. |

---

## 4. Key Non-Obvious Discoveries (Live Pack + Firmware)

1. **Non-Rotating Parity (`HStripe*` = RAID-4-Style Within Each Zone):** Unlike traditional Linux RAID-5, parity `P` inside a BeyondRAID `HStripe` zone does **not** rotate per stripe — column `data_cols` (`slots 24..24+rpc-1`) always holds `P = XOR(col 0 .. col data_cols-1)`. BeyondRAID achieves wear/load distribution across disks at the **region/zone assignment** layer instead of per-stripe rotation.
2. **Why `87,360` Sectors Per Region:** $87{,}360 \times 512 = 44{,}728{,}320\text{ B} = 2^{15} \times 3 \times 5 \times 7 \times 13$. It divides evenly by every cluster size (`4 KiB`) and every stripe block size (`12 KiB`, `16 KiB`, `32 KiB`), guaranteeing no chunk ever crosses a region boundary.
3. **Different Region Strides for HDD vs. Cache SSD:** `RMMD` stores `padding_sectors` as a `uint8` at offset `+0x78`: `8` sectors on 500 GB HDDs (stride `87,368` sectors) vs. `64` sectors on the 250 GB cache SSD (stride `87,424` sectors). Reading `padding_sectors` dynamically from `RMMD+0x78` handles both automatically.
4. **Lazy Zone Allocation (Stale Unwritten Regions):** BeyondRAID does **not** wipe unwritten regions when allocating a zone (nor LBA `1..127` when formatting a disk — `disk3_dump.img` still retains an old TiVo Apple Partition Map at LBA `8..14`). Consequently, raw parity/mirror checks on partially written zones (such as `Zone 9`, where ext4 only writes block-group metadata every 128 MiB = every 3rd region) only match on regions that have actually been written.
5. **18-Bit Zone Numbers Split Across Bytes 0, 1, and 4 of `CATEntry`:** The low 14 bits live in bytes `0..1`, while the upper 4 bits live in bits `3..6` of byte `4` — supporting up to `262,144` zones (~256 TiB) per disk pack.

---

## 5. Multi-Configuration Validation Matrix (Road to Initial v0.1 Release)

Before cutting the initial public GitHub release of the Drobo 5N data recovery tool, we will validate [`beyondraid/recovery/`](../../beyondraid/recovery/) across a systematic matrix of real Drobo 5N dumps:

| # | Test Scenario | Disk Configuration | Redundancy Mode | Expected Zone Layouts Exercised | Status |
|---:|---|---|---|---|---|
| **1** | Baseline Known-Truth Pack (`Recovery_Test`) | 3 × 500 GB HDDs (+ 250 GB cache SSD) | Single Disk Redundancy (SDR) | `Mirrored`, `HStripe3` (normal + drop LD 0/1/2) | ✅ **PASS** (`27/27` files, `1.25 GiB`, 100% SHA-256) |
| **2** | **Blind Recovery Test (`Dump extra`)** | Same 3 × 500 GB HDDs (new unknown videos, MP3s, PNGs added live via Drobo 5N, re-dumped) | SDR | `Mirrored`, `HStripe3` (`ZoneTable` grew `seq 152→274`, `zones 134→182`; normal + drop LD 0/1/2) | ✅ **PASS** (`11/11` blind files, `2.63 GiB` / `2,819,196,319 B`, all PNG CRCs + MP4 atom trees + MP3 ID3 tags valid, 100% identical SHA-256 across all 3 degraded single-disk drops!) |
| **3** | **1-Disk Pack (`SelfMirrored`)** | 1 × 500 GB HDD (`Pack UUID d7b29a528dc4f124`, `ZIS seq=145`, `129/129` zones `SelfMirrored`) | Critical (5N blocks ext4 format on 1 bay) | `SelfMirrored` (`Zone 0`, `CAT`, `GPT` decoded cleanly with 0 warnings) | ✅ **PASS (Metadata & GPT)** — Live `SelfMirrored` & `Pack UUID` separation verified! |
| **4** | **2-Disk Pack (`Mirrored`, SDR)** | 2 × 500 GB HDDs (`Pack UUID 1d822109ddf4476a`, `ZIS seq=150`, `134/134` zones `Mirrored`) | Single Disk Redundancy (SDR) | `Mirrored` (healthy + ONLY Disk 1 alone + ONLY Disk 2 alone!) | ✅ **PASS** (`38/38` files, `3.88 GiB`, 100% SHA-256 match healthy & on both single-disk survivors at `179–262 MiB/s`!) |
| **5** | **3-Disk Pack — Dual Disk Redundancy** | Same 3 × 500 GB HDDs after live DDR relayout (`ZIS seq 274→1025`, `191/191` active zones `Mirrored3`) | Dual Disk Redundancy (DDR) | `Mirrored3` (normal + **2-disk failure**: ONLY Disk 1, ONLY Disk 2, or ONLY Disk 3 surviving!) | ✅ **PASS** (`38/38` files, `3.88 GiB` / `4,161,505,805 B`, 100% SHA-256 match from every single surviving disk alone at `142–199 MiB/s`!) |
| **6a** | **4-Disk Pack — Single Disk Redundancy** | 4 × 500 GB HDDs (`LD #1..4`, `Pack UUID e137ea00a336821e`, `ZIS seq=152`, `128 × MStripe4` + `7 × HStripe4`) | Single Disk Redundancy (SDR) | `MStripe4` (RAID-10) + `HStripe4` (3 data + 1 XOR parity), healthy + dropping each of LD #1, #2, #3, #4 | ✅ **PASS** (`38/38` files, `3.88 GiB`, 100% SHA-256 match healthy & on all 4 single-disk drops at `130–318 MiB/s`!) |
| **6b** | **4-Disk Pack — Dual Disk Redundancy** | 4 × 500 GB HDDs (`LD #1..4`, `Pack UUID e137ea00a336821e`, `ZIS seq=712`, `128 × Mirrored3` + `10 × DRStripe4`) | Dual Disk Redundancy (DDR) | `Mirrored3` + `DRStripe4` (`2 data + P + RDP Q`), healthy + all 4 single-disk drops (`P` XOR) + **all 6 double-disk failure pairs** (`Q` diagonal RDP!) | ✅ **PASS** (`38/38` files, `3.88 GiB`, 100% SHA-256 across all **11/11** runs at `119–340 MiB/s`, `0` warnings!) |
| **7a** | **5-Disk Pack — Dual Disk Redundancy (Full 5N Bays)** | 5 × 500 GB HDDs (`LD #1..5`, `Pack UUID e137ea00a336821e`, `ZIS seq=756`, `128 × Mirrored3` + `12 × DRStripe5`) | Dual Disk Redundancy (DDR) | `Mirrored3` + `DRStripe5` (`12 KiB` blocks, `p=5`, `4` rows, leading zero-padded col `0`), healthy + all 5 single-disk drops + **all 10 double-disk failure pairs** | ✅ **PASS** (`38/38` files, `3.88 GiB`, 100% SHA-256 across all **16/16** runs at `45–328 MiB/s`, `0` warnings; `11/11` written zones `32/32` P+Q RDP OK!) |
| **7b** | **5-Disk Pack — Single Disk Redundancy (Full 5N Bays, Mixed Zones)** | 5 × 500 GB HDDs (`LD #1..5`, `Pack UUID e137ea00a336821e`, `ZIS seq=793`, `11 × HStripe5` + `5 × DRStripe5` + `1 × MStripe4` + `127 × Mirrored3`) | Single Disk Redundancy (SDR) | `HStripe5` (`4 data + P`, `16 KiB` blocks) + coexisting `DRStripe5`/`MStripe4`/`Mirrored3`, healthy + all 5 single-disk drops | ✅ **PASS** (`38/38` files, `3.88 GiB`, 100% SHA-256 across all **6/6** runs at `89–202 MiB/s`, `0` warnings!) |
| **8** | Unclean Shutdown / Dirty Cache Stress | 3–5 HDDs + active cache SSD | SDR / DDR | `J1`/`J2` journal replay & `BFC-rmrh` dirty cache overlay | ⬜ Planned |
