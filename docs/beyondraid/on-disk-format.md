# BeyondRAID On-Disk Format (Verified Specification)

This is the authoritative specification of BeyondRAID's **raw on-disk binary format**, verified directly by:
1. Disassembling unstripped Drobo 5N `runesa.vxe` (firmware 4.2.1 — 10,573 named C++ symbols).
2. Parsing and validating every header, CRC-32, ZoneTable replica, CAT mapping, and RAID stripe against live Drobo 5N disk dumps across **1-, 2-, 3-, 4-, and 5-HDD arrays** (both Single Disk Redundancy and Dual Disk Redundancy, plus the underside 250 GB mSATA accelerator cache SSD — distinct from the 5N's ~1 GB internal USB Disk-on-Module that stores firmware/OSes).
3. Byte-for-byte SHA-256 recovery of all 38 ground-truth test files (`3.88 GiB` total) across healthy, single-disk degraded, and double-disk degraded modes via [`beyondraid/recovery/`](../../beyondraid/recovery/).

> **Key Verified Facts:**
> - BeyondRAID physical drives on the Drobo 5N are **NOT encrypted**. All headers, ZoneTables, Cluster Allocation Tables (CATs), and user data blocks are stored in plaintext binary structures directly on disk.
> - **Lazy Zone Allocation:** BeyondRAID does **not** zero unwritten regions when allocating a zone. Only written clusters/regions have synchronized mirror copies and XOR parity; unwritten regions retain stale raw disk bytes until written.

---

## 1. Checksum Algorithms (`runesa.vxe`)

BeyondRAID uses two IEEE 802.3 CRC-32 variants (verified in `runesa.vxe`):

| Function | `runesa.vxe` Address | Parameters | Used By |
|---|---:|---|---|
| **`GetCRC`** (`crc32_zero`) | `0x00250520` | IEEE poly `0xEDB88320`, **`init = 0x00000000`, `xorout = 0x00000000`** | `DIS` Section A (`0x60`), `DIS` per-disk block (`0x150`), `DIS` expunge (`0x15C`), `RMMD` (`0x70`), `ZoneTabl` ZIS (`0x08`), `CATLooku` header (`0x118`) |
| **`GetGPTCRC`** (`crc32_ieee`) | `0x002505B8` | Standard IEEE 802.3 (`init = 0xFFFFFFFF`, `xorout = 0xFFFFFFFF`, i.e., `zlib.crc32`) | `DIS` pack-wide block (`0x64`), `Zone0InfoTable` (`InfoTabl`, `0x0C`), standard GPT headers |

---

## 2. Physical Disk Layout & Bootstrap Chain

Every BeyondRAID member disk follows the same bootstrap chain:

```text
LBA 0 (DIS v19)
  ├── Primary/Backup RMMD LBA ──► LBA 1152 & Mid-Disk Backup (RMMD, Big-Endian)
  │                                  └── sectors_per_region (87,360) + padding (8 HDD / 64 mSATA)
  │                                      phys_lba = region_num * (sectors_per_region + padding)
  └── 3 × ZoneManager Replicas (LD, RegionNum) ──► ZoneTabl (ZIS Header + 456 B ZoneTableEntry[])
                                                      ├── Zone 0 (Mirrored / Mirrored3)
                                                      │     ├── +0x000000: InfoTabl (Z0IT directory)
                                                      │     ├── +0x003000: EventLog (128 B records @ +0x1000)
                                                      │     └── +0x725000: CATLooku (CLT header + LUN CAT zone lists)
                                                      ├── CAT Zones (e.g. Zones 13..125, Mirrored)
                                                      │     └── 73 × 7-byte CATEntry per 512 B sector
                                                      │         LUN 4 KiB cluster ──► (18-bit ZoneNum, 18-bit ClusterInZone)
                                                      └── Data Zones (Mirrored / HStripe* / MStripe* / DRStripe* ...)
                                                            └── Virtual LUN (GPT + ext4 / NTFS / HFS+)
```

| Physical LBA | Byte Offset | Structure | Notes |
|---:|---:|---|---|
| **LBA `0`** | `0x00000000` | **Disk Info Sector (`DIS`)** | Little-Endian. Present on all HDDs (`LD #0..2`) and mSATA cache SSD (`LD #3`). |
| **LBA `1..127`** | `0x00000200..` | Unused / Legacy leftovers | Not wiped by BeyondRAID during formatting. |
| **LBA `128..256`** | `0x00010000..` | **LBA 128 Table** | 129 consecutive sectors of sequential LE `uint32`s on HDDs (zeroed on mSATA). |
| **LBA `1152`** | `0x00090000` | **Primary `RMMD`** | Big-Endian Region Manager Metadata (`MD=0:1152`). Pointer stored in `DIS+0x144`. |
| **Mid-disk LBA** | `DIS+0x148` | **Backup `RMMD`** | Exact backup copy halfway across the drive (`5589 * 87368 = 488,299,752` on 500 GB HDD; `2793 * 87424 = 244,175,232` on 250 GB mSATA). |
| **Region `N`** | `N * stride * 512` | **42.66 MiB Regions** | `87,360` usable sectors (`44,728,320` B) per region, stride `87,368` (HDD) or `87,424` (mSATA). |

---

## 3. LBA 0 — Disk Info Sector (`DIS v19`, Little-Endian)

Verified byte-for-byte across all 3 data-bay HDDs (`LD #0..2`) and the 250 GB accelerator cache SSD (`LD #3`) of the live Drobo 5N pack, plus `DIS::updateSingleDis` (`0x00089950`):

### Section A (`0x000`–`0x063`, Legacy DIS Header)
| Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `0x000` | 4 B | `u32` | Magic #1: **`0xFEEDBEEF`** |
| `0x004` | 4 B | `u32` | Section A version (`16`) |
| `0x00C` | 4 B | `u32` | **Unit / Chassis ID** (e.g. `0xCE5B8510`, persists across factory resets on the same Drobo unit) |
| `0x044` | 4 B | `u32` | **Logical Disk ID (`LD`)** (`0`, `1`, `2`, `3`, ...) |
| `0x048` | 4 B | `u32` | **Logical Disk Bitmask** (`1 << LD`) |
| `0x05C` | 4 B | `u32` | Sentinel: **`0xDEADC01D`** |
| `0x060` | 4 B | `u32` | **Section A CRC32** = `GetCRC(dis[0x000:0x060])` *(verified 4/4 drives)* |

### Section B (`0x064`–`0x16F`, `DIS v19` Pack & Disk Metadata)
| Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `0x064` | 4 B | `u32` | **Pack-wide CRC32** = `GetGPTCRC(dis[0x068 : 0x068 + size - 4])` *(identical across pack)* |
| `0x068` | 4 B | `u32` | Pack section size (`100` / `0x64` in `DIS v19`) |
| `0x06C` | 4 B | `u32` | Magic #2: **`0xFEEDBEEF`** |
| `0x070` | 4 B | `u32` | **`DIS` Version** (`19`) |
| `0x074` | 4 B | `u16, u16` | **Global Metadata Version** `(minor=18, major=2)` → `"2/18"` |
| `0x078` | 4 B | `u32` | **Unit / Chassis ID** (constant per Drobo unit across resets) |
| `0x07C` | 8 B | `bytes` | **64-bit Disk Pack UUID** — regenerated on every factory reset (the true unique pack identifier!) |
| `0x084` | 4 B | `u32` | Max drive bays (`5` for Drobo 5N) |
| `0x088` | 4 B | `u32` | Active Logical Disk bitmask (e.g. `0x0F` = 3 HDDs + cache SSD; `0x07` = 2 HDDs + cache SSD; `0x03` = 1 HDD + cache SSD) |
| `0x090` | 16 B | `char[]` | Null-terminated **Drobo Device Name** (defaults to `"Drobo"` after reset, updated when renamed in Dashboard, e.g. `"Drobo5N"`) |
| `0x0B0` | 3 × 8 B | `(u16, u16, u32)[3]` | **3 ZoneManager Replica Pointers:** `(zm_ld, pad, zm_region_num)`. On test pack: `(LD 0, RN 5998)`, `(LD 1, RN 7417)`, `(LD 2, RN 5848)` |
| `0x134` | 2 B | `u16` | Self **Logical Disk ID (`LD`)** |
| `0x138` | 4 B | `u32` | Self **LD Bitmask** (`1 << LD`) |
| `0x13C` | 4 B | `u32` | **Disk Flags** (`0x02000000` = mSATA / SSD Accelerator Cache disk) |
| `0x140` | 4 B | `u32` | Per-disk DIS update sequence counter |
| `0x144` | 4 B | `u32` | **Primary `RMMD` LBA** (`1152` / `0x480`) |
| `0x148` | 4 B | `u32` | **Backup `RMMD` LBA** (`488,299,752` on 500 GB HDDs; `244,175,232` on 250 GB mSATA) |
| `0x14C` | 4 B | `u32` | Sentinel: **`0xDEADC01D`** |
| `0x150` | 4 B | `u32` | **Per-Disk CRC32** = `GetCRC(dis[0x134:0x150])` *(28 bytes, verified 4/4 drives)* |
| `0x154` | 4 B | `u32` | Expunge magic: **`0xFACEBEAD`** |
| `0x158` | 4 B | `u32` | Expunge flags (`0`) |
| `0x15C` | 4 B | `u32` | **Expunge CRC32** = `GetCRC(dis[0x154:0x15C])` *(8 bytes)* |
| `0x160` | 16 B | `char[]` | Expunge status string (`"NOT EXPUNGED\0"`) |

---

## 4. Region Manager Metadata (`RMMD`, Big-Endian)

Stored at `DIS.primary_rmmd_lba` (LBA `1152`) and duplicated at `DIS.backup_rmmd_lba`:

| Offset | Size | Endianness | Verified Value / Meaning |
|---:|---:|---|---|
| `0x00` | 4 B | ASCII | Magic: **`"RMMD"`** (`52 4D 4D 44`) |
| `0x04` | 4 B | Big-Endian `u32` | `RMMD` format version (`8`) |
| `0x08` | 4 B | Big-Endian `u32` | Header field (`12`) |
| `0x0C` | 4 B | Big-Endian `u32` | **`sectors_per_region` = `87,360` (`0x00015540`)** → `44,728,320` data bytes/region |
| `0x10` | 8 B | Big-Endian `u64` | Update sequence / generation counter |
| `0x18` | 8 B | Big-Endian `u64` | Region map field (`0x600` on HDDs, `0x400` on mSATA) |
| `0x70` | 4 B | Big-Endian `u32` | **RMMD CRC32** = `GetCRC(rmmd_512_bytes with [0x70:0x74] zeroed)` *(verified 4/4 drives)* |
| `0x74` | 4 B | Big-Endian `u32` | Flags / layout version (`3`) |
| `0x78` | 1 B | `u8` | **`padding_sectors`**: **`8`** on 512e/512n HDDs, **`64`** on mSATA SSD (`0x40`) |
| `0x84` | 4 B | Big-Endian `u32` | Disk's own metadata region (`ZoneManager` replica on HDDs; `BFC-rmrh` cache metadata region on mSATA) |

### Physical Region Addressing Formula

```math
B_{\text{phys}}(RN, B_{\text{inReg}}) = RN \times (S_{\text{reg}} + S_{\text{pad}}) \times 512 + B_{\text{inReg}}
```

*(where $S_{\text{reg}}$ = `sectors_per_region`, $S_{\text{pad}}$ = `padding_sectors`, and $B_{\text{inReg}}$ = byte offset inside the region.)*

- **Why `87,360`?** $87{,}360 \times 512 = 44{,}728{,}320\text{ B} = 2^{15} \times 3 \times 5 \times 7 \times 13$, which divides evenly by `4,096` (cluster), `12,288` (`DRStripe5/6` block), `16,384` (`HStripe`/`MStripe` block), and `32,768` (`PQStripe` block), so no stripe chunk ever straddles a region boundary.
- **Data Zone Capacity:** $24 \times 44{,}728{,}320 = 1{,}073{,}479{,}680\text{ B}$ (`0x3FFC0000`, `262,080` 4 KiB clusters ≈ 1 GiB).
- **Primary vs. Backup `RMMD` Selection (Firmware-Verified — credit `@ricotrevisan`, PR #2):** Disassembly of `RegionManager::ReadRMMD` (`0x001b51f8` in Drobo 5N `4.2.1` `runesa.vxe`, logging `"RM::ReadRMMD: Generation number for second metadata is newest - making first metadata match"` at `0x001b5c58` and `0x001b5e74`) proves BeyondRAID probes **both** Primary and Backup `RMMD` copies and picks the **highest-generation (`sequence` @ `+0x10`) CRC-valid copy**. `beyondraid/recovery/pack.py` mirrors this automatically (`--rmmd-source auto`, with `primary` / `backup` manual overrides).

---

## 5. ZoneManager Region — Live `ZoneTabl` (`ZIS` + `ZoneTableEntry[]`, Little-Endian)

Stored identically in up to 3 `ZoneManager` replica regions referenced by `DIS+0x0B0`. Pick the replica with the highest `sequence` whose CRC validates (`ZoneTable::ValidateZIS` @ `0x0053B338`). In damaged/dying-drive packs, `beyondraid/recovery/pack.py` also supports same-sequence sector-level peer healing across replicas, automatic downstream Zone 0 / `CATLooku` CRC fallback, and manual `--force-zis-seq` / `--backup-zonetable` selection.

### `ZoneInfoStructureHeader` (`ZIS`, 56 bytes at offset `0x0000`)
| Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `0x00` | 8 B | `bytes` | Magic: **`b"lbaTenoZ"`** (two LE `u32`s: `0x5461626C`, `0x5A6F6E65`) |
| `0x08` | 4 B | `u32` | **Header CRC32** = `GetCRC(zis[:header_size] with [0x08:0x0C] zeroed)` *(verified exact)* |
| `0x0C` | 4 B | `u32` | `header_size` (`56`) |
| `0x10` | 4 B | `u32` | Format version (`9`) |
| `0x14` | 4 B | `u32` | Monotonic sequence number (e.g. `152`) |
| `0x1A` | 6 B | `u16[3]` | Logical Disk IDs of the 3 ZM replicas |
| `0x20` | 12 B | `u32[3]` | Region numbers of the 3 ZM replicas |
| `0x2C` | 4 B | `u32` | `table_offset` (`0x1000`) |
| `0x30` | 4 B | `u32` | `num_zones` (e.g. `134`) |
| `0x34` | 4 B | `u32` | `zone_bytes` (`0x3FFC0000` = `1,073,479,680`) |

### `ZoneTableEntry` Array (starting at `+table_offset`, exact stride = `456` bytes)
Matches [`zone-table-spec.md`](zone-table-spec.md) byte-for-byte:
- `+0x000` (`u32`): `ZoneNum`
- `+0x004` (`u32`): `RedundancyType` (`0..29` — see Section 8)
- `+0x008` (`u16[72]`): `LogicalDisks[72]` (`0xFFFF` = unused)
- `+0x098` (`u32[72]`): `Regions[72]` (`0` = unused)
- `+0x1B8` (`u32`): `Flags`
- `+0x1BC` (`u32`): `WriteTimestamp`
- `+0x1C0` (`u32`): `IoCount`
- `+0x1C4` (`u32`): `BlockSize` (stripe chunk size in bytes, e.g. `16384`)

---

## 6. Zone 0 — `InfoTabl` (`Z0IT`) & `CATLooku` (`CLT`)

Zone 0 is a mirrored metadata zone (`Mirrored` for single-disk redundancy, `Mirrored3` for dual-disk redundancy).

### `InfoTabl` (`Z0IT` at `Zone 0 + 0x000000`, Little-Endian)
- **Header (24 B):**
  - `+0x00` (`8 B`): Magic **`b"InfoTabl"`**
  - `+0x08` (`u32`): `size` (`1224` = `0x4C8`)
  - `+0x0C` (`u32`): **CRC32** = `GetGPTCRC(z0it[:size] with [0x0C:0x10] zeroed)` (falls back to `GetCRC` on legacy packs — verified in `Zone0InfoTable::Validate` @ `0x00222E50`)
  - `+0x10` (`u32`): `version` (`5`)
  - `+0x14` (`u32`): `max_entries` (`50`)
- **Directory Entries (`50 × 24 B` starting at `+0x18`):**
  - `+0x00` (`u32`): `offset` (byte offset inside Zone 0)
  - `+0x04` (`u32`): `size` (bytes)
  - `+0x08` (`u32`): `version` (`0xFFFFFFFF` = unused slot)
  - `+0x0C` (`char[12]`): Null-padded ASCII tag (`"CATLooku"`, `"CatMTabl"`, `"EventLog"`, `"UELog"`, `"DiskLog"`, `"BFC-Z0IT"`, etc.)

### `CATLooku` (`CLT` — Location from `Z0IT["CATLooku"]`, e.g. `Zone 0 + 0x00725000`)
Verified against `CATLookupTable::reportLuns` (`0x003AAC04`), `ReadCATZoneChunksPerZone` (`0x003B2A94`), and `Validate` (`0x003B512C`):

| Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `0x000` | 8 B | `bytes` | Magic: **`b"CATLooku"`** |
| `0x008` | 2 B | `u16` | `header_size` (`0x017E` = `382` bytes for v6) |
| `0x00A` | 2 B | `u16` | `clt_version` (`6`) |
| `0x00C` | 4 B | `u32` | `max_luns` (`16`; legacy v1 uses `1`) |
| `0x010 + i*16` | 16 B | `4 × u32` | Per-LUN descriptor `i` (`0..15`): `(num_cat_zones, flags [bit 1 = BACKUP], lun_idx, max_lba_lo)` |
| `0x114` | 4 B | `u32` | `chunksPerZone` (e.g. `3,744` = `0x0EA0`) |
| `0x118` | 4 B | `u32` | **Header CRC32** = `GetCRC(clt[:header_size] with [0x118:0x11C] zeroed)` *(verified exact)* |
| `0x11C + i*4` | 4 B | `u32` | `max_lba_hi` for LUN `i` (`total_sectors = ((max_lba_hi << 32) | max_lba_lo) + 1`, e.g. `0x20_0000_0000` = **64 TiB**) |
| `0x15C + i*2` | 2 B | `u16` | `lun_id` for LUN `i` (e.g. `1000` = `0x03E8` for LUN 0) |
| `0x200` | `4 * N` B | `u32[]` | **LUN 0 CAT Zone IDs** (`num_cat_zones` entries; e.g. Zones `13..125`, all `Mirrored`) |

### `TI0Z-MA` (`AlignmentManager::OnDiskStore` — `"AM-ODS"` v2, e.g. `Zone 0 + 0x00CCD000`)
Verified directly in Drobo 5D `4.2.3` `runesa.vxe` (`TableReaderDefault::ReadIntoCache` @ `0x00318d34`, `AlignmentManager::GetAdjustedLba` @ `0x00311934`) and proven on live Windows GPT + MSR + NTFS 5D hardware:
- **Header (`+0x000`, 512 B):** `char sig[8] = "AM-ODS\0\0"`, `uint32 version = 2` (rest zero-padded).
- **Per-LUN Table (`+0x200 + lun_index * 2560`, 5 sectors = up to `128 × 20 B` records):**
  - Each 20-byte Little-Endian record `<QQI>`: `(uint64 start_lba, uint64 num_blocks, uint32 adjustment_sectors)`, terminated when `num_blocks == 0`.
  - Before translating any host LBA through `CAT`, BeyondRAID finds the matching range `start_lba <= host_lba < start_lba + num_blocks` and computes `adjusted_lba = host_lba + adjustment_sectors`.
  - **Live Drobo 5D (`64 TiB` Windows GPT + NTFS) Example:** Record 0: `LBA 0..33 -> +0s`; Record 1 (`MSR`): `LBA 34..32767 -> +6s` (aligns `LBA 34` to 4 KiB cluster boundary `40`); Record 2 (`NTFS Part 1`): `LBA 32768.. -> +8s` (`+4096 B` = `+1` cluster so NTFS 16 KiB clusters stay aligned without colliding with MSR's last cluster!).

---

## 7. Cluster Allocation Table (`CAT`) — 7-Byte Thin-Provisioning Entries

Virtual LUNs are thinly provisioned in **4 KiB clusters** (`8` × 512 B host sectors). Every 512-byte sector in a CAT Zone packs **`73` × 7-byte `CATEntry` structs** (`73 × 7 = 511` B + 1 trailing zero pad byte):

- **Clusters per CAT Zone:** $24 \times 87{,}360 \times 73 = 153{,}054{,}720$ clusters (`626,912,133,120` B ≈ 583.86 GiB of virtual LUN space per CAT zone; `113` CAT zones cover a full 64 TiB thin LUN).
- **CAT Lookup for `lun_cluster = host_byte_offset // 4096`:**
  - `cat_zone_num = lun.cat_zones[lun_cluster // clusters_per_cat_zone]`
  - `in_cz = lun_cluster % clusters_per_cat_zone`
  - `cat_byte_offset = (in_cz // 73) * 512 + (in_cz % 73) * 7`

### Exact 7-Byte `CATEntry` Bitfields (Proven from `CATEntry::Dump` @ `0x003A8768`)
Given raw bytes `b[0..6]`:

```python
zone_num        = b[0] | ((b[1] & 0x3F) << 8) | (((b[4] >> 3) & 0x0F) << 14)  # 18-bit Zone ID (0..262,143)
cluster_in_zone = (b[1] >> 6) | (b[2] << 2) | (b[3] << 10)                    # 18-bit Cluster (0..262,079 -> * 4096 B)
hash_key        = (b[4] & 0x07) | (b[5] << 8)                                 # 11-bit HashKey (bits 0..2 + 8..15)
timestamp       = b[6]                                                        #  8-bit Timestamp
```

- When `zone_num == 0 and cluster_in_zone == 0 and b[4] == 0`, the cluster is **unallocated** (reads return `4,096` zero bytes).

---

## 8. Intra-Zone Striping & Parity Math (All Redundancy Modes)

Proven directly from `ZoneTableEntry::CalculateDataRegion` (`0x0053A848`), `CalculatePrimaryRedundancyRegion` (`0x0053A55C`), and `CalculateSecondaryRedundancyRegion` (`0x0053A334`) in `runesa.vxe`:

Let `zoff = cluster_in_zone * 4096`, `R = region_data_bytes` (`44,728,320`), `bs = entry.block_size` (typically `16,384`).

| Family | Enum IDs | `W` (Cols) | `D` (Data Cols) | `rpc = 24/D` | Total Regions | Data Slot Layout | Redundancy / Degraded Recovery |
|---|---|---:|---:|---:|---:|---|---|
| **`None`** | `0` | 1 | 1 | 24 | 24 | `ri = zoff // R` (`0..23`) | None |
| **`SelfMirrored` / `Mirrored`** | `1, 2` | 2 | 1 | 24 | 48 | Copy A: `0..23`, Copy B: `24..47` *(read load-balanced by `ZoneNum & 1`)* | Read surviving copy (`ri` or `ri + 24`) |
| **`Mirrored3`** | `12` | 3 | 1 | 24 | 72 | Copies A/B/C: `0..23`, `24..47`, `48..71` | Read any surviving copy (`+0`, `+24`, `+48`) — survives **2 missing disks** |
| **`HStripe3/4/5/7/9`** | `7..11` | `3,4,5,7,9` | `W - 1` | `12,8,6,4,3` | `W * rpc` | **Non-rotating RAID-4 style:** `stripe = zoff // (D * bs)`, `col = (zoff // bs) % D`, `col_off = stripe * bs + (zoff % bs)`, `slot = col * rpc + (col_off // R)` | Parity `P = XOR(cols 0..D-1)` always in column `D` (**slots `24..24+rpc-1`**). Reconstruct any 1 missing column by XORing the other `D` columns at identical `(reg_in_col, col_off % R)`. *(Verified byte-for-byte on live 5N pack!)* |
| **`MStripe4/6/8/12`** | `18..21` | `4,6,8,12` | `W / 2` | `12,8,6,4` | 48 | Same striped formula (`slots 0..23`) | Mirror of `slot` is always `slot + 24` (RAID-10). |
| **`M3Stripe6/9/12`** | `22..24` | `6,9,12` | `W / 3` | `12,8,6` | 72 | Same striped formula (`slots 0..23`) | Mirrors at `slot + 24` and `slot + 48` (3-way RAID-10) — survives **2 missing disks**. |
| **`DRStripe4/5/6/8/10`** | `13..17` | `4,5,6,8,10` | `W - 2` | `12,8,6,4,3` | `W * rpc` | Same striped formula (`slots 0..23`); `bs = 12 KiB` (`DRStripe5/6`) or `16 KiB` (`DRStripe4/8/10`) | Primary `P` (horizontal XOR) in col `D` (`24..24+rpc-1`); Secondary `Q` (Row-Diagonal Parity / RDP, prime $p \in \{3,5,5,7,11\}$, $m = p - 1$ rows per super-stripe) in col `D+1` (`24+rpc..24+2*rpc-1`). **Survives ANY 2 missing disks** — see Section 8.1 below! |
| **`PQStripe4/5/6/8/10`** | `25..29` | `4,5,6,8,10` | `W - 2` | `12,8,6,4,3` | `W * rpc` | Same striped formula (`slots 0..23`, default `bs = 32 KiB`) | `P` in col `D`, Reed-Solomon `Q` in col `D+1` (not used on 5N hardware). |

*(Legacy `VStripe3..7`, enums `3..6`, are rejected as unsupported by Drobo 5N `runesa.vxe`.)*

### 8.1 Exact `DRStripe*` Dual-Disk Redundancy Math (Row-Diagonal Parity / RDP)

Proved directly from `DataWindow::buildXOR2DWindows` (`0x0045AFAC`), `XORDiagonalWindow` (`0x002203D8`), `ZoneTableEntry::GetSuperStripeLineSize` (`0x0053B680`), and `ZoneManager::RecoverDRStripeBlockWithData` (`0x004F03B0`) in Drobo 5N `runesa.vxe` (4.2.1), and hardware-verified on **both live 4-bay DDR (`DRStripe4`) and live 5-bay DDR (`DRStripe5`, `12 KiB` blocks with leading zero-padded column 0)**:

BeyondRAID's `DRStripe` implements **Corbett et al. Row-Diagonal Parity (RDP)** over prime modulus $p$ with $m = p - 1$ stripe rows per super-stripe:

| Mode | Enum | Real Width `W` | Data Cols `D` | Leading Zero-Pad Cols (`pad`) | Padded Width (`p + 1`) | RDP Prime `p` | Rows/Super-Stripe (`m = p - 1`) | Default `bs` | Super-Stripe Data Size (`m * D * bs`) | Super-Stripes / Region (`44,728,320 B`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`DRStripe4`** | `13` | 4 | 2 | **0** | 4 | **3** | 2 | `16 KiB` | `4 × 16 KiB` = `64 KiB` | `1,365` (exact) |
| **`DRStripe5`** | `14` | 5 | 3 | **1** *(col 0 = zeros)* | 6 | **5** | 4 | `12 KiB` | `12 × 12 KiB` = `144 KiB` | `910` (exact) |
| **`DRStripe6`** | `15` | 6 | 4 | **0** | 6 | **5** | 4 | `12 KiB` | `16 × 12 KiB` = `192 KiB` | `910` (exact) |
| **`DRStripe8`** | `16` | 8 | 6 | **0** | 8 | **7** | 6 | `16 KiB` | `36 × 16 KiB` = `576 KiB` | `455` (exact) |
| **`DRStripe10`** | `17` | 10 | 8 | **2** *(cols 0–1 = zeros)* | 12 | **11** | 10 | `16 KiB` | `80 × 16 KiB` = `1,280 KiB` | `273` (exact) |

> **Critical Implementation Detail (`DRStripe5` & `DRStripe10` Zero-Padding):** As proven in `RecoverDRStripeBlockWithData` (`0x004F17A8`–`0x004F1948`: `"P: Disk Window indices 0 & 1 being pointed at the zeroed Window"`), the virtual all-zero padding columns sit at the **beginning** (padded columns `0 .. pad - 1`), shifting real data column $k \in \{0 \dots D - 1\}$ to padded column $c = \text{pad} + k$. Putting zero-padding at the end produces the wrong diagonal parity!

For each super-stripe of $m = p - 1$ rows ($r \in \{0 \dots m - 1\}$) across padded columns $c \in \{0 \dots p - 1\}$ (where `grid[r][0..pad-1] = 0`, `grid[r][pad + k] = Data[r][k]`, and `grid[r][m] = P[r]`):

1. **Horizontal Parity $P$** (stored at real column $D$, row $r$):

```math
P[r] = \bigoplus_{c=0}^{m-1} \text{grid}[r][c] \quad \Longleftrightarrow \quad \bigoplus_{c=0}^{p-1} \text{grid}[r][c] = 0
```

2. **Diagonal Parity $Q$** (stored at real column $D + 1$, row $d \in \{0 \dots m - 1\}$):

```math
Q[d] = \bigoplus_{r=0}^{m-1} \text{grid}[r][(r + d) \bmod p]
```
   Cells with $(c - r) \bmod p = p - 1$ form the single omitted diagonal (never stored).
   - **Concrete `DRStripe4` example ($p = 3, m = 2, \text{pad} = 0$):**
     - $P[0] = D_0[0] \oplus D_1[0]$, $\quad P[1] = D_0[1] \oplus D_1[1]$
     - $Q[0] = D_0[0] \oplus D_1[1]$, $\quad Q[1] = D_1[0] \oplus P[1] = D_1[0] \oplus D_0[1] \oplus D_1[1]$
     - *(Omitted diagonal $d = 2$: $P[0]$ and $D_0[1]$.)*
3. **2-Disk Failure Recovery:** Any 2 missing columns (data+data, data+$P$, data+$Q$, or $P$+$Q$) are reconstructed uniquely by iteratively solving any horizontal row equation ($P$) or diagonal equation ($Q$) that has exactly 1 unknown until all $m \times D$ data blocks are filled. Because $p$ is prime, the solver is mathematically guaranteed to terminate with all unknowns recovered.

---

## 9. Remaining Advanced / Unclean-Shutdown Topics (Future Hardening)

- [x] **2-Disk `DRStripe*` Diagonal `Q` Parity Solver:** Implemented in [`beyondraid/recovery/pack.py`](../../beyondraid/recovery/pack.py) for all five widths (`DRStripe4/5/6/8/10`) and hardware-verified on **both live 4-bay DDR (`DRStripe4`, all 6/6 2-disk drops) and live 5-bay DDR (`DRStripe5` `12 KiB`, all 10/10 2-disk drops)**.
- [ ] **2-Disk `PQStripe*` Galois-Field `Q` Parity Solver:** Normal reads and 1-disk `P` XOR are implemented; `PQStripe` Reed-Solomon `Q` (used on non-5N models if encountered) remains to be verified once encountered on real hardware.
- [ ] **Dirty mSATA Accelerator Cache (`BFC-rmrh`) & Live Dirty `J1`/`J2` Hardware Validation:** The live 5N test pack had a clean shutdown, so all user blocks were flushed to HDDs (and the cache SSD's `RMMD+0x84` region holds magic `b"hrmr-CFB"`). Exact `hibHdr`, `J1`/`J1TAGS` (writes + UNMAPs + `TI0Z-MA` host-LBA semantics), and `J2` (64-bit `atomicSetId`, cross-disk forward-repair, and LBA `512` `B10C` Ident Block) binary formats and strictly read-only offline replay overlays are documented in [`journals-and-hibernation.md`](journals-and-hibernation.md) and implemented in [`beyondraid/recovery/journal.py`](../../beyondraid/recovery/journal.py); live dirty power-cut hardware validation and `BFC-rmrh` dirty-cache overlay remain `TBD`.
