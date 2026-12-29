# BeyondRAID Write Journals (`J1` / `J2`) & Battery-Backed Hibernation (`hibHdr`)

This document specifies the byte-verified binary formats and offline read-only replay semantics of BeyondRAID's **battery-backed DRAM hibernation header (`hibHdr`)**, **host-LUN logical write-back journal (`J1` + `J1TAGS`)**, and **physical-disk atomic commit journal (`J2` + LBA `512` Ident Block)**.

Every verified offset, magic constant, CRC algorithm, and replay rule below was proven directly by ARM32 disassembly of unstripped firmware binaries in this repository:
- **Drobo 5N Firmware `4.2.1`:**
  - [`devices/drobo-5n/dom/live-files/vxWorks`](../../devices/drobo-5n/dom/live-files/vxWorks) (VxWorks 6.8 ARM32 kernel)
  - [`devices/drobo-5n/dom/live-files/runesa.vxe`](../../devices/drobo-5n/dom/live-files/runesa.vxe) (`10,573` symbols, [`runesa_symbols.json`](../../devices/drobo-5n/firmware/4.2.1/runesa_symbols.json))
  - Live DOM sample [`devices/drobo-5n/dom/live-files/hibHdr`](../../devices/drobo-5n/dom/live-files/hibHdr)
- **Drobo 5D Firmware `4.2.3` cross-check:**
  - [`devices/drobo-5d/firmware/4.2.3/vxworks_symbols.json`](../../devices/drobo-5d/firmware/4.2.3/vxworks_symbols.json) (`hibHdr` 512 B @ `0x030abb5c`, `hibHdrInitialize` @ `0x0208045c`, `hibCopyBack` @ `0x020806a0`, `hibInitialize` @ `0x02080c5c`, `hibHdrWrite` @ `0x02081628`, `bspHibernateRecordUpdate` @ `0x02081a20`, `getCRC_C` @ `0x0207fd34`) and [`devices/drobo-5d/dom/README.md`](../../devices/drobo-5d/dom/README.md) (live 46-second AC-loss `tHibernate` capture).
- Implemented strictly read-only in [`beyondraid/recovery/journal.py`](../../beyondraid/recovery/journal.py) and integrated into [`beyondraid/recovery/pack.py`](../../beyondraid/recovery/pack.py) and [`beyondraid/recovery/cli.py`](../../beyondraid/recovery/cli.py) by **Rico Trevisan ([`@ricotrevisan`](https://github.com/ricotrevisan), [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3))**, alongside the primary/backup `RMMD` + `ZoneTabl` + bad-sector resilience engine ([PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2)).

> [!TIP]
> **LIVE PHYSICAL HARDWARE CONFIRMATION (`2026-12-08`, Drobo 5D `4.2.3` Battery-Less Dirty Power-Cut Dump) — Huge Thanks to [`@ricotrevisan`](https://github.com/ricotrevisan)!**
> Running `beyondraid.recovery` against Acbace25's live physical **Drobo 5D (`4.2.3` + Immortal PMU `v124`)** battery-less mid-copy AC power-cut dump (3× 500 GB HDD + 250 GB Samsung 860 EVO mSATA + `982 MiB` internal eUSB DOM — full report in [`features-and-quirks.md §6`](features-and-quirks.md#6-live-bench-proof--battery-less-dirty-power-cut-capture-drobo-5d-423--app_immortal_v123-2026-12-08)) **directly proved four critical parts of Rico Trevisan's PR #2 & PR #3 on real physical silicon**:
> 1. **`HibHdr.parse()` (`PR #3`):** Byte-for-byte verified on live physical Drobo 5D `4.2.3` `/bd0/hibHdr` (`version=2`, `flags=0`, `num_regions=4`: `J2 10 MiB`, `J1 256 MiB`, `J1TAGS 1 MiB`, `AMIT 8 MiB`).
> 2. **`discover_hib_dir()` fail-closed guard (`PR #3`):** Confirmed live on a real battery-less dirty power-cut DOM (`flags=0`, `isDirty=1, isComplete=0`) — cleanly warns and refuses to replay stale/incomplete DRAM data!
> 3. **`J2IdentBlock.parse()` LBA `512` `B10C` (`PR #3`):** **4-for-4 (`100%`, `crc_ok=True`) live-verified** across ALL 3 physical HDDs (`Hitachi HDS721050CLA362`, `Hitachi HDP725050GLA360`, `Seagate ST500DM002`) **AND** the `250 GB Samsung SSD 860 EVO` mSATA Accelerator Cache!
> 4. **`BeyondRaidPack` / `ZisReplicaInfo` metadata & parity verification (`PR #2`):** Verified `38/38` baseline `Recovery_Test` files (`100.000%` SHA-256, healthy & Disk-2 dropped) and pinpointed live torn XOR parity (`20/24`) in active `Zone 137` (`HSTRIPE3`)!
> *(Still pending for a future battery-backed test: live dirty `/bd0/J1` + `/bd0/J1TAGS` + `/bd0/J2` files written by `tHibernate` — because this test was battery-less, `tHibernate` had `0 ms` to flush DRAM to `/bd0`.)*

Anything not yet validated on a live battery-backed dirty power-cut hardware capture is explicitly marked **`TBD`**.

---

## 1. Architecture: How `hibHdr`, `J1`, and `J2` Fit Together

BeyondRAID uses **two distinct battery-backed DRAM journals** (stashed to the internal FAT16 eUSB DOM `/bd0` during AC power loss via `tHibernate` / `bspHibernateRecordUpdate`):

| Layer | DOM Files | DRAM Base (5N `4.2.1`) | Size | Operates On | Purpose |
|---|---|---:|---:|---|---|
| **Hibernation Table** | `/bd0/hibHdr` | `0x0151528C` (`vxWorks` `.bss`) | `512 B` | DOM metadata | Lists stashed DRAM regions, dirty flags, and IEEE CRC-32s |
| **`J1` + `J1TAGS`** | `/bd0/J1`, `/bd0/J1TAGS` | `0xB6000000`, `0xF410A000` | `206 MiB`, `1 MiB` | **Virtual LUN LBAs (host / pre-`TI0Z-MA`)** | Host-facing write-back & UNMAP cache replayed through `PartitionsCheckAndAdjust` → `CATManager::LockAndWriteData` |
| **`J2`** | `/bd0/J2` *(+ disk LBA `512`)* | `0xD0100000` | `10 MiB` | **Physical Disk LBAs** | Double-buffered atomic physical-sector commits across drives (metadata & parity consistency) |
| **mSATA Cache (`BFC-rmrh`)** | Cache SSD `RMMD+0x84` region | — | SSD-resident | **Read-Accelerating / Write-Invalidated** | **Verified (`1,777` `BFC` symbols in `runesa.vxe`)**: hot-read cache only — never strands dirty user data on the mSATA SSD (see [`msata-bfc-cache.md`](msata-bfc-cache.md)) |

> **Offline Read-Only Replay Ordering (Verified Exact):**
> 1. **`J2` replays first at the physical-disk layer** (before parsing `RMMD`, `ZoneTabl`, Zone 0, CAT, or data zones), because `J2` holds atomic physical-sector writes `(drive, phys_lba, sectors)` identified per physical disk via the LBA `512` `B10C` Ident Block.
> 2. **`J1` replays second at the virtual-LUN layer** (on top of `BeyondRaidPack.read_lun()` in **host-visible, pre-`TI0Z-MA`** byte coordinates), because `J1Replay::writeTag` (`0x00133b78`) feeds `(lun, host_lba, len_sectors)` into `BitmapBlockUpdatesMonitor::PartitionsCheckAndAdjust` (`0x0039178c`) → `AlignmentManager::GetAdjustedLba` (`0x00391808..0x00391818`, adjusting only the starting LBA while preserving request length) → `CATManager::LockAndWriteData` (`0x003f2a34`).

---

## 2. `/bd0/hibHdr` (`512` Bytes, Little-Endian)

Verified in **Drobo 5N `4.2.1` `vxWorks`** (`hibHdrInitialize` `0x0107f998`, `hibCopyBack` `0x0107fbdc..0x0107ffb8`, `hibInitialize` `0x01080198..0x010807f0`, `hibHdrWrite` `0x01080b64`, `bspHibernateRecordUpdate` `0x01080ed8`, `getCRC_C` `0x0107f270`), cross-checked in **Drobo 5D `4.2.3` `vxWorks`** (`hibHdr` @ `0x030abb5c`, `hibHdrInitialize` @ `0x0208045c`, `hibCopyBack` @ `0x020806a0`, `hibInitialize` @ `0x02080c5c`, `hibHdrWrite` @ `0x02081628`, `bspHibernateRecordUpdate` @ `0x02081a20`, `getCRC_C` @ `0x0207fd34`), and validated against live [`devices/drobo-5n/dom/live-files/hibHdr`](../../devices/drobo-5n/dom/live-files/hibHdr).

### Header Prefix (`0x000..0x00B`, 12 Bytes)
| Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `0x00` | 4 B | `u32` | `version` (`2`) |
| `0x04` | 4 B | `u32` | `flags` (`1` = populated/valid, `0` = cleared) |
| `0x08` | 4 B | `u32` | `num_regions` (`4` on 5N / 5D / 5N2) |

### Region Descriptors (`num_regions × 52` B starting at `0x00C`, zero-padded to 512 B)
| Rel. Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `+0x00` | 10 B | `char[10]` | Null-terminated region name (`"J2"`, `"J1"`, `"J1TAGS"`, `"AMIT"`) |
| `+0x0A` | 22 B | `char[22]` | Null-terminated DOM path (`"/bd0/J2"`, `"/bd0/J1"`, `"/bd0/J1TAGS"`, `"/bd0/AMIT"`) |
| `+0x20` | 4 B | `u32` | `dram_addr` (VxWorks virtual/DRAM base address) |
| `+0x24` | 4 B | `u32` | `size` (region byte length) |
| `+0x28` | 4 B | `u32` | **`isDirty`** (`1` = dirty / needs copy-back on boot, `0` = clean; verified from 5N `vxWorks` DWARF `RegionInfo` + `hibInitialize` @ `0x0108060c..0x01080784`) |
| `+0x2C` | 4 B | `u32` | **`isComplete`** (`1` = hibernate write completed cleanly, `0` = incomplete; `hibInitialize` @ `0x0108060c..0x01080784` logs `"HIB: ERROR: %s is DIRTY but not COMPLETE. Wiping %s \n"` and discards the region unless **both** `isDirty != 0` and `isComplete != 0`) |
| `+0x30` | 4 B | `u32` | **`crc32`** — **Standard IEEE 802.3 CRC-32** (`zlib.crc32`, reflected polynomial `0xEDB88320`, `init = 0xFFFFFFFF`, `xorout = 0xFFFFFFFF`), computed incrementally in `256 KiB` (`0x40000`) chunks by `getCRC_C` (`0x0107f270` in 5N `vxWorks`, polynomial table at `0x01610b90`, constant `0xEDB88320` at file offset `0x80268`). `hibCopyBack` (`0x0107fddc..0x0107fde0`) rejects short region files; when stored `crc32 == 0`, `hibCopyBack` (`0x0107fef8`) skips CRC validation, while any non-zero mismatch discards the region (`0x0107ff10..0x0107ff78`). |

---

## 3. `J1` & `J1TAGS` — Host-LUN Write-Back & UNMAP Journal (Little-Endian)

Verified in **Drobo 5N `4.2.1` `runesa.vxe`**:
- `J1Replay::Initialize` (`0x0012e420`), `J1Replay::setupTagCache` (`0x00130f0c`), `J1Replay::addTagToReplayList` (`0x0012f3c8`), `J1Replay::writeTag` (`0x00133b78`), `J1Replay::replay` (`0x00134028`), `J1Replay::allocateTag` (`0x001363e8`), `J1Replay::accountForExecutedJ1Space` (`0x0012ede8`), `J1Replay::freeTag` (`0x00130acc`), `operator<<(ostream&, J1ReplayTag&)` (`0x0012f1f0`), `operator<<(ostream&, J1ReplayTag::ReplayTagState&)` (`0x0012eb58`), `BitmapBlockUpdatesMonitor::PartitionsCheckAndAdjust` (`0x0039178c`), and `CATManager::LockAndWriteData` (`0x003f2a34`) → `CATManager::UnmapData` (`0x003f24ec`).

### `J1TAGS` Header (`0x00..0x13`, 20 Bytes in `/bd0/J1TAGS`)
| Offset | Size | Type | Verified Field & Proof |
|---:|---:|---|---|
| `0x00` | 4 B | `u32` | **`magic` = `0x4A315201`** (`"J1R\x01"` BE / `01 52 31 4A` LE; checked at `0x0012e444`, `0x00130f38`, `0x00134074`). Known clean/wiped magics: `0x00000000` and `0x55555555` (`0x001340a4`). |
| `0x04` | 4 B | `u32` | `DiskPackId.unit_id` (first 4 bytes of 12-byte `DiskPackId`) |
| `0x08` | 8 B | `bytes` | **`DiskPackId.pack_uuid`** — compared via `memcmp(..., 8)` against the active pack's 64-bit UUID (`DIS+0x07C`) in `J1Replay::replay` (`0x001343cc..0x001343dc`: `"loading pack 0x... does not own J1 tags 0x..."`). |
| `0x10` | 4 B | `u32` | **`num_tags`** — count of `J1ReplayTag` entries (`0 .. 0x1744` = `5,956` max; verified at `0x0013108c` & `0x001310b4`). |

### `J1ReplayTag` Array (starting at `+0x14`, exact stride = `0x2C` = `44` Bytes)
| Rel. Offset | Size | Type | Verified Field & Proof |
|---:|---:|---|---|
| `+0x00` | 4 B | `u32` | **`state`** (`J1ReplayTag::ReplayTagState`, verified from jump table @ `0x0012eb78`): `0 = FREE`, `1 = ALLOCATED`, **`2 = PENDING`**, **`3 = EXECUTED`**, `4 = FLUSHED`. `J1Replay::allocateTag` also writes non-replayed state `5` when `ClientRequest.flags & (0x20000 \| 0x40000)` (`0x001365dc..0x0013675c`) and transient barrier state `6` while populating fields (`0x0013660c`). `J1Replay::replay` (`0x001346dc..0x001346f8`) replays only `{2, 3}`, silently skips `{0, 1, 4, 5, 6}`, and warns if `state > 6`. |
| `+0x04` | 8 B | `u64` | **`lba`** — **Host-visible (pre-`TI0Z-MA`)** virtual LUN LBA in 512-byte sectors (`0x0012f290`, `0x00134ad8`; passed to `PartitionsCheckAndAdjust` → `AlignmentManager::GetAdjustedLba` @ `0x00391808..0x00391818`, which adjusts only the starting LBA and preserves `len`, before `CATManager::LockAndWriteData`). |
| `+0x0C` | 4 B | `u32` | **`lun`** — Virtual LUN index (`0x0012f260`). |
| `+0x10` | 4 B | `u32` | **`startOffset`** — **Byte offset** directly into `/bd0/J1` (`J1Replay::writeTag` @ `0x00133e68..0x00133e74`: `pJ1DataBuf + tag->startOffset`), or `0` for UNMAP/non-payload tags (`0x001365d4`). |
| `+0x14` | 4 B | `u32` | **`len`** — Length in **512-byte sectors** (`J1Replay::writeTag` @ `0x00133e80`: `len << 9` bytes). |
| `+0x18` | 4 B | `u32` | **`order`** — Strict monotonic replay sequence counter (`J1Replay::addTagToReplayList` @ `0x0012f418..0x0012f444`). |
| `+0x1C` | 4 B | `u32` | `executeTick` — VxWorks sysTick when executed (`0x0012f320`). |
| `+0x20` | 4 B | `u32` | `store` — Runtime `DataStore*` pointer (`0x0012f338`; ignored offline). |
| `+0x24` | 4 B | `u32` | `next` — Runtime linked-list `J1ReplayTag*` pointer (`0x0012f350`; ignored offline). |
| `+0x28` | 4 B | `u32` | **`numJ1Buffers`** — Count of J1 buffer-pool slots accounted to this tag (`1` or `2` for normal payload writes in `allocateTag` @ `0x0013686c..0x00136918`, subtracted in `accountForExecutedJ1Space` @ `0x0012ee18` and `freeTag` @ `0x00130b28`; **`0` for UNMAP / non-payload tags** when `ClientRequest.flags & (0x8000 \| 0x10000 \| 0x40000)` @ `0x001365b8..0x001365d0`). |

### Verified Replay & UNMAP Rules (`J1Replay::replay` @ `0x00134028` & `J1Replay::writeTag` @ `0x00133b78`)
1. Check `magic == 0x4A315201` and `pack_uuid` matches `DIS.pack_uuid`.
2. Scan `0 .. num_tags - 1`: select tags where **`state ∈ {2 (PENDING), 3 (EXECUTED)}`** AND **`len > 0`** (`0x001346dc..0x00134a68`).
3. Sort selected tags **strictly ascending by `order`** (`J1Replay::addTagToReplayList` @ `0x0012f3c8`).
4. Dispatch each tag (`0x00134798..0x001347e0` and `0x00134c30..0x00134c98`):
   - **UNMAP tag (`numJ1Buffers == 0` AND `startOffset == 0`):** Calls `J1Replay::writeTag(tag, /*isUnmap=*/true)` (`r2 = 1` @ `0x00134c64`; counted under `"unmapped [...]"` @ `0x00134bb0`, `0x00134c20`). `writeTag` ORs `0x8000` into `ClientRequest.flags` (`0x00133c6c`), backs the `DataStore` with `pReservedMemPoolBuf` (`[this+0x284]`, assertion @ `0x00135e28`), and calls `PartitionsCheckAndAdjust` → `CATManager::LockAndWriteData` (`0x003f2ac0..0x003f2b24`, `0x003f2be0..0x003f2c18`), which rounds the **adjusted** byte range **outward to 4 KiB CAT-cluster boundaries** (`aligned_start = adj_start & ~4095`, `aligned_end = ceil(adj_end / 4096) * 4096`) and invokes **`CATManager::UnmapData`** (`0x003f24ec`). Offline read-only replay zeroes that exact adjusted 4 KiB-aligned cluster span without reading `/bd0/J1`.
   - **Data-write tag (`numJ1Buffers != 0` OR `startOffset != 0`):** Calls `J1Replay::writeTag(tag, /*isUnmap=*/false)` (`r2 = 0` @ `0x001347c4`; counted under `"written [...]"` @ `0x00134bac`). `writeTag` reads `J1[startOffset : startOffset + len * 512]` (`0x00133e68..0x00133e88`) and writes it through `PartitionsCheckAndAdjust` → `CATManager::LockAndWriteData`. Offline read-only replay starts from the tag's host-visible (pre-`TI0Z-MA`) `lba`, adjusts only that starting LBA via `AlignmentManager::GetAdjustedLba` (`0x00391808..0x00391818`), and overlays the full `J1[startOffset : startOffset + len * 512]` payload contiguously at the adjusted start offset.
5. Later tags in `order` overwrite overlapping byte ranges of earlier tags (including a write overwriting an earlier UNMAP, or an UNMAP zeroing an earlier write).

---

## 4. `J2` — Physical-Disk Atomic Write Journal (Little-Endian)

Verified in **Drobo 5N `4.2.1` `runesa.vxe`**:
- `J2Manager::Initialize` (`0x002948c8`), `J2Manager::startSoft` (`0x002935ac`), `J2Manager::commit` (`0x00291c04`), `J2Manager::doSpill` (`0x004b2f38`), `J2Manager::Dump` (`0x0028ff34`), `J2Manager::resetSoftJournalette` (`0x0028bcd8`), `J2Manager::readIdentBlock` (`0x0028d7b4`), `operator<<(J2diskHeader const&)` (`0x0028ae90`), and `operator<<(DiskIdentifier const&)` (`0x00476250`).

### 4.1 `j2soft` Top-Level Header (Offset `0x0000` of `/bd0/J2`)
| Offset | Size | Type | Verified Field & Proof |
|---:|---:|---|---|
| `0x00` | 4 B | `u32` | **`magic` = `0x4A323130`** (`"J210"` v1.0; `0x00294a44`, `0x00294ff0`). Upgrade/legacy `"J20B"` (`0x4A323042`); wiped `"J20\x00"` (`0x4A323000`) or `0x55555555`. |
| `0x04` | 4 B | `u32` | **`numDisks`** (`6` on Drobo 5N = `MAX_NUMBER_OF_DRIVES`, 5 bays + mSATA; `0x00295018`). |
| `0x08` | 4 B | `u32` | **`activeBuffer`** (`0` or `1`, ping-pong buffer index; `0x00294fe0`). |
| `0x0C` | `numDisks × 0x68` | `J2diskHeader[]` | Array of `numDisks` × `104`-byte per-disk headers (`0x00294d70..0x00294d8c`). |
| `0x400` | remainder | Journalettes | Double-buffered journalette arenas (`0x00294d50`). |

### 4.2 `J2diskHeader` (`0x68` = `104` Bytes per Drive at `0x000C + disk_idx * 0x68`)
| Rel. Offset | Size | Type | Verified Field & Proof |
|---:|---:|---|---|
| `+0x00` | 4 B | `u32` | **`magic`** — **`0x4A323130`** (`"J210"`) or upgrade signature **`0x4A323042`** (`"J20B"`), verified in `J2Manager::Initialize` (`0x00294f20`, `0x00295b88..0x00295bd4`: `"dh->magic != J2signature && dh->magic != J2upgradeSignature"`) and `J2Manager::startSoft` (`0x00293780..0x00293798`). |
| `+0x04` | 68 B | `DiskIdentifier` | ATA drive identity (`0x00476250`): `+0x00..+0x27` model (`40 B`), `+0x28..+0x2F` firmware (`8 B`), `+0x30..+0x43` serial (`20 B`). |
| `+0x48` | 2 B | `u16` | **`diskNum`** — drive index (`0 .. numDisks - 1`; `0x0028af3c`, `0x00294ef4`). |
| `+0x4A` | 2 B | `u16` | **`valid`** (`1 = TRUE`, `0 = FALSE`; `0x0028af54`). |
| `+0x4C` | 4 B | `u32` | **`clean[0]`** (`1 = TRUE` clean, `0 = FALSE` dirty; `0x0028af80`). |
| `+0x50` | 4 B | `u32` | **`clean[1]`** (`1 = TRUE` clean, `0 = FALSE` dirty; `0x0028afe0`). |
| `+0x54` | 4 B | `u32` | **`activeBuf`** (`0` or `1` active ping-pong journalette for this drive; `0x0028af94`). |
| `+0x58` | 4 B | `u32` | **`journalette[0]`** — **Relative byte offset** from `j2soft` (`0x0000`) to buffer 0 control area (`0x00294ec8..0x00294ed4`). |
| `+0x5C` | 4 B | `u32` | **`payload[0]`** — Relative byte offset from `j2soft` to buffer 0 payload (`journalette[0] + 0x4400`). |
| `+0x60` | 4 B | `u32` | **`journalette[1]`** — Relative byte offset from `j2soft` to buffer 1 control area (`journalette[0] + 0xD5480`). |
| `+0x64` | 4 B | `u32` | **`payload[1]`** — Relative byte offset from `j2soft` to buffer 1 payload (`journalette[1] + 0x4400`). |

*(Exact 5N geometry verified at `0x00294d74..0x00294efc`: `ctrl = 0x4400` B, `payload = 0xD1080` B, per-buffer stride = `0xD5480` B, 2 buffers/disk × 6 disks + `0x400` = `0x9FFA00` = `10,484,224` B inside the `10 MiB` `0x00A00000` region.)*

### 4.3 Journalette `J2AtomicSet` & `J2diskTran` Records (at `j2soft + journalette[buf]`)
Each dirty journalette control area contains back-to-back variable-length **Atomic Sets**, terminated when the 16-bit magic `!= 0x4A32` (`J2Manager::Dump` @ `0x00290af0..0x00290d58`, `J2Manager::doSpill` @ `0x004b3070..0x004b3218`):

**Atomic Set Header (`0x10` = 16 Bytes):**
| Rel. Offset | Size | Type | Verified Field & Proof |
|---:|---:|---|---|
| `+0x00` | 2 B | `u16` | **`magic` = `0x4A32`** (`"J2"`, stamped last across all participating disks in `J2Manager::commit` @ `0x002926d4..0x002926e4`). |
| `+0x02` | 8 B | `u16[4]` | **`atomicSetId` (`uint64`)** — Full 64-bit unsigned set ID stored as four unaligned LE `u16` halfwords (`+0x02`, `+0x04`, `+0x06`, `+0x08`; verified in `J2Manager::commit` @ `0x00292f38..0x00292f60` copying `ldmia {r3, r4}` from `J2set+0x18` and compared as full 64-bit in `J2Manager::Initialize` @ `0x002964d8..0x00296594`; `J2Manager::Dump` prints only the low 32 bits at `0x00290b3c..0x00290b4c`). |
| `+0x0A` | 2 B | `u16` | **`numTran`** — number of 16-byte `J2diskTran` records immediately following at `+0x10` (`0x00290b98`). Next set sits at `cur + 0x10 + numTran * 0x10` (`0x00290d38..0x00290d40`). |
| `+0x0C` | 4 B | `u16 + u16` | `extraClids` — runtime `clidTracker*` pointer (`0x00290bb8`; ignored offline). |

**Transaction Entry (`J2diskTran`, `0x10` = 16 Bytes each at `set + 0x10 + i * 0x10`):**
| Rel. Offset | Size | Type | Verified Field |
|---:|---:|---|---|
| `+0x00` | 4 B | `u16 + u16` | `clid` — runtime cache-line ID pointer (`0x00290d10`; ignored offline). |
| `+0x04` | 8 B | `u16[4]` | **`phys_lba`** — 64-bit physical disk LBA in 512-byte sectors (`0x00290cac..0x00290cc8`, `0x004b310c..0x004b3120`). |
| `+0x0C` | 2 B | `u16` | **`payloadSectorOffset`** — 512-byte sector offset from **`journalette[buf]`** base (`J2Manager::commit` @ `0x00291e78..0x00291e90`, `J2Manager::doSpill` @ `0x004b30f8..0x004b3104`: payload byte offset in `/bd0/J2` = `journalette[buf] + payloadSectorOffset * 512`). |
| `+0x0E` | 2 B | `u16` | **`numSecs`** — Bits `0..14`: sector count (`& 0x7FFF`). Bit `15` (`0x8000`): lab error-injection flag (`J2Manager::doSpill` @ `0x004b312c..0x004b3134`, `0x004b34cc..0x004b3538`, skipped during replay). |

### 4.4 Cross-Disk Atomic Commit & Boot-Time Forward-Repair Protocol (Verified)
Disassembly of `J2Manager::commit` (`0x0029267c..0x002926f0`, `0x00292f1c..0x00292f78`), `J2Manager::Initialize` (`0x00295f50..0x002965b4`), and `J2Manager::startSoft` (`0x002935ac..0x00293c74`) proves **BeyondRAID uses forward-repair (never rollback)** for interrupted multi-disk commits:

1. **Two-Phase Commit in DRAM (`J2Manager::commit`):**
   - Phase 1 (`0x00292f1c..0x00292f78`): For every participating disk `0..5`, writes all payload sectors, `J2diskTran[]`, and `J2AtomicSet` header fields (`atomicSetId`, `numTran`, `extraClids`), zeroes the following slot's magic (`0x00292f78`), and leaves the current set's `+0x00` magic unstamped (`0x0000`).
   - Phase 2 (`0x002926cc..0x002926f0`): Executes `dsb sy` (`0xf57ff04f`), then loops `d = 0..5` in ascending order stamping `magic = 0x4A32` with `dsb sy` after each store.
2. **Forward-Repair on Boot (`J2Manager::Initialize` @ `0x00295f50..0x002965b4`):**
   - If power failed mid-Phase 2, an earlier disk `i` has `magic == 0x4A32` on its final `atomicSetId = N`, while a later disk `j > i` (with matching `dh[j].activeBuf == j2soft->activeBuffer`) already holds its complete payload and `J2AtomicSet` header at its tail slot with `magic != 0x4A32` and `atomicSetId == N`.
   - `Initialize()` compares each outer disk `i`'s last stamped 64-bit `atomicSetId` (`target_id`) against every later disk `j > i`: if disk `j`'s last stamped set has `id < target_id` (or disk `j` has no stamped sets) AND disk `j`'s immediately following unstamped slot has `cand_id == target_id` (`0x002964f4..0x00296504`), `Initialize()` **repairs forward by stamping `0x4A32`** (`0x00296518`, logging `"J2::Init: Repairing transaction ID <N> in journalette <j>"` @ `0x00296754` and posting `"J2: Repaired <count> broken sub-tranasctions in the journal"` to Zone 0 `EventLog` @ `0x00296208`).
   - If disk `j`'s unstamped slot does **not** carry `target_id` (e.g., disk `j` did not participate in set `N`, or power cut during Phase 1 before any disk was stamped), disk `j` is untouched and all `0x4A32`-stamped sets on every disk still spill independently.
3. **Boot-Time Replay (`J2Manager::startSoft` @ `0x002935ac..0x00293c74`):**
   - Matches each physical drive via a unique raw 68-byte `DiskIdentifier` match (`operator==(DiskIdentifier const&, DiskIdentifier const&)` @ `0x00476070`) against its on-disk LBA `512` `B10C` Ident Block (`readIdentBlock` @ `0x00293658`) — explicitly honoring the on-disk `IdentBlock` even on **`[CLONED]`** drives whose live ATA serial differs (`0x00293b8c..0x00293bd4`). Offline replay never guesses by `diskNum == ld` (use `--j2-disk-map J2_DISK=LD` when an Ident Block is missing or ambiguous).
   - For each matched dirty journalette (`clean[buf] != 1`), replays **inactive buffer (`activeBuf ^ 1`) FIRST** (`0x00293b6c`), then **active buffer (`activeBuf`) SECOND** (`0x00293b78`) via `J2Manager::doSpill`.

### 4.5 On-Disk J2 Ident Block (Physical Disk LBA `512` / `0x200`, `4096` Bytes)
Verified in `J2Manager::readIdentBlock` (`0x0028d7b4..0x0028d968`):
- `+0x00` (`u32`): magic = **`0x42313043`** (`"B10C"`)
- `+0x04` (`u32`): **`GetCRC`** (`crc32_zero` over all `4096` bytes with `[+0x04:+0x08]` zeroed)
- `+0x08` (`68 B`): **`DiskIdentifier`** (`model[40]`, `firmware[8]`, `serial[20]`) — matches `J2diskHeader.diskId` so `J2` journalettes map back to the exact physical drive regardless of bay order or drive cloning.

---

## 5. Zone 0 `InfoTabl` & `EventLog` Cross-Check for `J1R` (`0x4A315201`) & `J2`

Verified across the entire Drobo 5N `4.2.1` `runesa.vxe` binary:
- **Not stored in Zone 0 `InfoTabl`:** The constant `0x4A315201` (`J1_REPLAY_MAGIC`) occurs in only **three** places in `runesa.vxe` (`0x0012e500` in `J1Replay::Initialize`, `0x00131240` in `J1Replay::setupTagCache`, and `0x00134b38` in `J1Replay::replay`). Neither `J1`/`J1TAGS` nor `J2` has a Zone 0 `InfoTabl` directory tag — both journals live exclusively in battery-backed DRAM and `/bd0/` on the internal eUSB DOM.
- **Actively logged to Zone 0 `EventLog` (`EventLogManager::PostEvent` @ `0x000eab30`):** Both journals post forensic replay records directly into Zone 0 `EventLog` (readable offline with `python -m beyondraid.recovery eventlog` and mirrored on `/bd0/eventLog`):
  - `J1Replay::replay`: `0x001341f8` (`"J1R:replay: known magic [0x...] no J1 replay, expected 0x4a315201"` / `"bad magic"`), `0x00135564` (`"J1R:replay GOOD sig 0x... replayed N tags written [...] unmapped [...]"` / `"NO REPLAY NEEDED"`), and `0x00135774` (`"J1R:replay: loading pack 0x... does not own J1 tags 0x..."`).
  - `J2Manager::startSoft`: `0x0029372c` (`"J2::startSoft: bad signature [...] on disk N NOT checking WWN"`) and `0x00293920` (`"J2::startSoft: journalette [N] DIRTY, replaying to disk M from journalette N/buf [CLONED]"`).
  - `J2Manager::Initialize`: `0x00296208` (`"J2: Repaired N broken sub-tranasctions in the journal"`).

---

## 6. Offline Usage & Related Metadata Resilience

Use `python -m beyondraid.recovery inspect-journal` to inspect extracted `/bd0/` files, and pass `--hib-dir <DIR>` (or individual `--j2`, `--j1-tags`, `--j1-data`, `--j2-disk-map`) to any read-only pack command (`inspect`, `ls`, `extract`, `hash`, `dump-lun`, `verify-parity`, `mount`). See [`docs/guides/recovery-cli-reference.md`](../guides/recovery-cli-reference.md) for full CLI usage.

For primary/backup `RMMD` generation selection, `ZoneTabl` (`ZIS`) multi-replica fallback & peer-sector healing, GNU `ddrescue` bad-sector maps, and `--tolerate-read-errors`, see [`beyondraid/recovery/pack.py`](../../beyondraid/recovery/pack.py) and [`beyondraid/tests/test_metadata_resilience.py`](../../beyondraid/tests/test_metadata_resilience.py).

---

## 7. Hardware-Capture Validation Status

- [x] **Live battery-less mid-write AC power-cut DOM & disk capture (`2026-12-08`):** Captured full `982 MiB` DOM (`/bd0/hibHdr` + `J1`/`J2`) + 3× HDDs + mSATA on Acbace25's Immortal-PMU Drobo 5D — live-verified `HibHdr.parse()`, `discover_hib_dir()` fail-closed guard, and **4/4 `J2IdentBlock` (`B10C` @ LBA `512`) CRCs** across HDDs + mSATA! See [`features-and-quirks.md §6`](features-and-quirks.md#6-live-bench-proof--battery-less-dirty-power-cut-capture-drobo-5d-423--app_immortal_v124-2026-12-08).
- [x] **mSATA Accelerator Cache (`BFC-rmrh` / `BFC-Z0IT`) Proof (`2026-12-10`):** Disassembled all `1,777` `BFC` symbols in `runesa.vxe` ([`msata-bfc-cache.md`](msata-bfc-cache.md)), proving `BFC` is strictly read-accelerating / write-invalidated and never strands dirty user data exclusively on the mSATA SSD!

---

## 7. Byte-Verified Forensic Decode: `8 MiB` `/bd0/AMIT` & `5D` `RTPCORE1.z`

### `/bd0/AMIT` (`8,388,608 B` = `8 MiB` Persistent Crash/Hibernate Ring)
Inspected directly from an active Drobo 5N eUSB DOM (`Unit1/USB-DOM/UBSW/AMIT`, `xsrf/Drobo5N` archive) alongside `amitLog` (`1 B` per boot: `o` = normal boot, `.` = clean poweroff, `=` = crash reboot, `_` = AC/PMU event):
- **Offset `0x0000` (`4 B` LE):** Magic **`0xAB1EFEED`** (`ed fe 1e ab`) — header validity signature for the fixed `8 MiB` pre-allocated ring file.
- **Offset `0x0004..0x000F` (`12 B`):** `96`-bit active-slot bitmap (observed `ff ff ff ff ff ff ff ff ff ff f7 ff` — bit `83` cleared, indicating an active ring entry).
- **Offset `0x0010` & `0x0020` (`2 × 16 B`):** Twin mirrored slot headers tagged with **`0x4AFACADE`** (`de ca fa 4a`) followed by `12 B` of CRC/state metadata, guarding against torn writes during sudden battery-fail shutdowns.
- **Payload (`0x0030..0x7FFFFF`):** Fixed-stride ring body (`2,048 × 4 KiB` pages, obfuscated/scrambled in place when initialized). **Recovery implication:** `/bd0/AMIT` holds strictly chassis-internal VxWorks runtime/diagnostic state — **zero BeyondRAID user data or zone-table mappings live exclusively inside `AMIT`**, so a lost or wiped eUSB DOM NEVER prevents offline data recovery from the SATA drives!

### Drobo 5D `RTPCORE1.txt` / `/bd0/rtpcore1.z` Core Dump Anatomy
Captured live from our physical Drobo 5D (`4.2.3`) DOM during `SysOp 0x07` (`getDiag`) crash diagnostics:
- **`/bd0/RTPCORE1.txt`:** Plain-text VxWorks 6.8 RTP core header recording compressed core path (`/bd0/rtpcore1.z`, `~4.2 MiB` zlib-compressed ELF core), failing task (`"tMgmt"`), RTP process (`"/romfs/runesa.vxe"`), ARM exception number (`0x10` = abort / `0x11` = SIGSEGV), and relocated `PC` / `FP` / `SP` (`0xCFxxxxxx` RTP relocation window, `+0xCF101000` above `runesa.vxe` link addresses!).
- **Diagnostic rule:** Subtracting the RTP base (`0xCF101000` on 5D `4.2.3`) from `Program counter` in `RTPCORE1.txt` maps directly back to the exact unstripped `.symtab` function in `runesa.vxe`!
