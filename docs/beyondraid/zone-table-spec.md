# BeyondRAID Zone Table Specification

Exact, verified binary specification of BeyondRAID's `ZoneTable` diagnostic structure, extracted directly from official Drobo Inc. source code ([`tools/decrypt-drobo-diags/binary/zoneTable/zoneTable.go`](../../tools/decrypt-drobo-diags/binary/zoneTable/zoneTable.go)) and validated against real Drobo 5N `ZoneTabl` regions and `runesa.vxe`.

---

## 1. Constants

| Constant | Value | Meaning |
|---|---:|---|
| `REGIONS_PER_ZONE_DEFAULT` | **`24`** | Usable data-equivalent regions per zone (~1 GiB per zone on 5N, since `24 × 87,360 sectors × 512 B ≈ 1,023.75 MiB`). |
| `MAX_REGIONS_PER_ZONE` | **`72`** | Maximum physical regions per zone (`24 × 3`, used by 3-way mirroring `Mirrored3` / `M3Stripe*`). |
| `sizeof(ZoneTableEntry)` | **`456` bytes** | Fixed binary record size in `ZoneTable.bin` (immediately following the 112-byte `BinaryHdr`). |

---

## 2. `ZoneTableEntry` Binary Layout (456 Bytes)

Encoded in the endianness declared by the file's 112-byte `BinaryHdr` (`0 = LittleEndian` on ARM 5N/5N2/5D/5D3, `1 = BigEndian` on legacy MIPS Drobos):

| Offset | Size | Type | Field | Description |
|---:|---:|---|---|---|
| `0x000` | 4 B | `uint32` | `ZoneNum` | Logical Zone index (`0`, `1`, `2`, ...) |
| `0x004` | 4 B | `uint32` | `Redundancy` | `RedundancyType` enum (`0..29`, see Section 3) |
| `0x008` | 144 B | `uint16[72]` | `LogicalDisks` | Array of Logical Disk IDs (`LD`) for each physical region slot |
| `0x098` | 288 B | `uint32[72]` | `Regions` | Array of Region Numbers (`RN`) on the corresponding `LogicalDisks[i]` |
| `0x1B8` | 4 B | `uint32` | `Flags` | Bitfield (see Section 4). **Endianness trap:** Because this is a C bitfield, on Big-Endian MIPS systems it must be **32-bit bit-reversed** (`BitFlip()`), not just byte-swapped! |
| `0x1BC` | 4 B | `uint32` | `WriteTimestamp` | Last write timestamp |
| `0x1C0` | 4 B | `uint32` | `IoCount` | Small I/O counter |
| `0x1C4` | 4 B | `uint32` | `BlockSize` | Internal block size in bytes for this zone (observed on real 5N: `16384` and `12288`) |

Each active slot `i` (`0 <= i < active_regions`) forms an **`LD:Region`** pair (`LogicalDisks[i] : Regions[i]`).

---

## 3. All 30 `RedundancyType` Layouts & Active Region Formulas

| Enum ID | Name | Redundancy Class | Stripe Width (`W`) | Active Regions Formula | Active Regions |
|---:|---|---|---:|---|---:|
| `0` | `None` | No redundancy | 1 | `24` | **24** |
| `1` | `SelfMirrored` | Single (2 copies, same disk) | 2 | `2 × 24` | **48** |
| `2` | `Mirrored` | Single (2-way mirror) | 2 | `2 × 24` | **48** |
| `3` | `VStripe3` | Legacy vertical single-parity | — | `24` | **24** |
| `4` | `VStripe4` | Legacy vertical single-parity | — | `24` | **24** |
| `5` | `VStripe5` | Legacy vertical single-parity | — | `24` | **24** |
| `6` | `VStripe7` | Legacy vertical single-parity | — | `24` | **24** |
| `7` | `HStripe3` | Single-parity horizontal (RAID 5, 2D+1P) | 3 | `24 / (W - 1) × W` | **36** |
| `8` | `HStripe4` | Single-parity horizontal (RAID 5, 3D+1P) | 4 | `24 / (W - 1) × W` | **32** |
| `9` | `HStripe5` | Single-parity horizontal (RAID 5, 4D+1P) | 5 | `24 / (W - 1) × W` | **30** |
| `10` | `HStripe7` | Single-parity horizontal (RAID 5, 6D+1P) | 7 | `24 / (W - 1) × W` | **28** |
| `11` | `HStripe9` | Single-parity horizontal (RAID 5, 8D+1P) | 9 | `24 / (W - 1) × W` | **27** |
| `12` | `Mirrored3` | Dual (3-way mirror) | 3 | `3 × 24` | **72** |
| `13` | `DRStripe4` | Dual-redundancy (`DStripe4`, 2D+2P) | 4 | `24 / (W - 2) × W` | **48** |
| `14` | `DRStripe5` | Dual-redundancy (`DStripe5`, 3D+2P) | 5 | `24 / (W - 2) × W` | **40** |
| `15` | `DRStripe6` | Dual-redundancy (`DStripe6`, 4D+2P) | 6 | `24 / (W - 2) × W` | **36** |
| `16` | `DRStripe8` | Dual-redundancy (`DStripe8`, 6D+2P) | 8 | `24 / (W - 2) × W` | **32** |
| `17` | `DRStripe10` | Dual-redundancy (`DStripe10`, 8D+2P) | 10 | `24 / (W - 2) × W` | **30** |
| `18` | `MStripe4` | Mirrored stripe (2-way) | 2 | `2 × 24` | **48** |
| `19` | `MStripe6` | Mirrored stripe (2-way) | 2 | `2 × 24` | **48** |
| `20` | `MStripe8` | Mirrored stripe (2-way) | 2 | `2 × 24` | **48** |
| `21` | `MStripe12` | Mirrored stripe (2-way) | 2 | `2 × 24` | **48** |
| `22` | `M3Stripe6` | 3-way mirrored stripe | 3 | `3 × 24` | **72** |
| `23` | `M3Stripe9` | 3-way mirrored stripe | 3 | `3 × 24` | **72** |
| `24` | `M3Stripe12` | 3-way mirrored stripe | 3 | `3 × 24` | **72** |
| `25` | `PQStripe4` | Dual P+Q Reed-Solomon (2D+2P) | 4 | `24 / (W - 2) × W` | **48** |
| `26` | `PQStripe5` | Dual P+Q Reed-Solomon (3D+2P) | 5 | `24 / (W - 2) × W` | **40** |
| `27` | `PQStripe6` | Dual P+Q Reed-Solomon (4D+2P) | 6 | `24 / (W - 2) × W` | **36** |
| `28` | `PQStripe8` | Dual P+Q Reed-Solomon (6D+2P) | 8 | `24 / (W - 2) × W` | **32** |
| `29` | `PQStripe10` | Dual P+Q Reed-Solomon (8D+2P) | 10 | `24 / (W - 2) × W` | **30** |

*Notice why `24` was chosen as `REGIONS_PER_ZONE_DEFAULT`: `24` is divisible by `1, 2, 3, 4, 6, 8` — so EVERY single-parity width `(W-1) ∈ {2,3,4,6,8}` and EVERY dual-parity width `(W-2) ∈ {2,3,4,6,8}` divides `24` with zero remainder!*

---

## 4. `ZoneFlags` Bitfield

| Bit | Mask | Flag Name | Display Behavior in `zoneTable.go` |
|---:|---|---|---|
| `0` | `0x01` | `MirrorOnly` | Shown when `1` (metadata/critical zones restricted to mirrors) |
| `1` | `0x02` | `Metadata` | Shown when `1` (zone stores BeyondRAID internal metadata) |
| `2` | `0x04` | `InUse` | Displays `"NotInUse"` when `0` |
| `3` | `0x08` | `PreInit` | Shown when `1` |
| `4` | `0x10` | `InitComplete` | Displays `"InitializationIncomplete"` when `0` |
| `5` | `0x20` | `InitInProgress` | Shown when `1` |
| `6` | `0x40` | `Transactional` | Shown when `1` (transactional/small random I/O tier) |
| `7` | `0x80` | `RelayoutNeeded` | Shown when `1` (scheduled for background `LayoutManager` migration) |

---

## 5. Real-World Drobo 5N Sample (`DRB134201A01182_20260217_214150_d.zip`)

From an actual Drobo 5N (`Shockwave 1.0`, fw `4.2.1`, pack created on `4.3.1`, global metadata `2/18`, DIS v19):
- **187 active zones total:**
  - `Mirrored`: 73 zones
  - `Mirrored3`: 56 zones
  - `HStripe3`: 54 zones
  - `HStripe5`: 3 zones
  - `DStripe5` (`DRStripe5`): 1 zone
- **Block sizes:** `16,384` bytes (186 zones), `12,288` bytes (1 zone).
- **ZoneManager replicas (`DPM::setZMInfo`):** 3 copies placed at `LD/RN = 1/24520`, `2/20867`, `3/28429`.
