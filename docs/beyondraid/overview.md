# BeyondRAID Technical Overview

Verified architectural overview of Drobo **BeyondRAID**, synthesized from official `decryptDroboDiags` source code, real decrypted 5N diagnostics (`DRB134201A01182_20260217_214150_d.zip`), ReclaiMe Pro & UFS Explorer technical analyses, expired USPTO patents (`US7814272`, `US7814273`, `US7873782`), and live raw 5N disk dumps.

---

## 1. Core Architectural Concepts

Unlike static RAID (RAID 1/5/6/10) where every sector across a fixed set of identical disks follows a single geometric formula, **BeyondRAID is a dynamically virtualized, thin-provisioned, copy-on-write block-mapping storage engine**:

1. **Logical Disks (`LD`) & Physical Regions:**
   - Each physical drive in a DiskPack is assigned a Logical Disk ID (`LD #0, #1, #2, ...`) stored in its LBA 0 Disk Info Sector (`DIS`). Because identity lives on the drive itself, **drives are bay-order independent**.
   - Every disk is sliced into fixed-size **Regions** (`87,360` 512-byte sectors ≈ **42.656 MiB** per region on 5N, plus 8 padding sectors).
2. **Dynamic Zones (~1 GiB Logical Buckets):**
   - `24` data-worth regions are grouped into a **Zone** (~1 GiB usable capacity per zone).
   - **Each zone independently chooses its own RAID layout** (e.g., 2-way `Mirrored`, 3-way `Mirrored3`, single-parity `HStripe3/4/5/7/9`, or dual-parity `DRStripe`/`PQStripe`) based on how many drives have free regions at allocation time and whether single- or dual-disk redundancy is enabled.
   - As drives are added, removed, or replaced with larger ones, BeyondRAID incrementally creates new zones or relayouts existing zones across heterogeneous drive sizes without rebuilding the entire array at once.
   - **Variable Block Sizes:** Different zones within the same LUN can even use different internal block sizes (e.g., a real 5N pack showed 186 zones at `16,384` B and 1 zone at `12,288` B).
3. **Extreme Thin Provisioning & Virtual LUN Mapping:**
   - The host OS (Linux on 5N, or USB/Thunderbolt host on 5D/5D3) sees a single massive thinly-provisioned virtual block device (16 TB on older firmware, up to **64 TB** on 5N firmware ≥ 3.5.2).
   - Host LBAs (as fine as 4 KB / 16 KB blocks) are dynamically translated via an internal **Block Allocation Map** (`HLBAT` / `CAT` / `CLT` / `DLBAT`) into `(ZoneNum, offset)` → `(LD, Region, sector)`.
4. **Copy-on-Write (CoW) & Write Journaling (`J1` / `J2`):**
   - Incoming writes are absorbed into battery-backed DRAM journals (`SM_ID_J1`, `SM_ID_J2`), then committed to allocated zone space via Copy-on-Write.
   - On unexpected power loss, the internal Li-ion battery keeps RAM alive while VxWorks hibernates `J1`/`J2`/`J1TAGS` to the internal eUSB SSD (`/bd0/`).
5. **mSATA Accelerator Cache (`BFC`, `disk_flags & 0x02000000`):**
   - On the 5N, an installed mSATA SSD is initialized directly by BeyondRAID as an additional Logical Disk (with its own `0xFEEDBEEF` `DIS` + `RMMD`, `padding_sectors = 64`, and `BFC-rmrh` cache metadata).
   - Dirty hot/transactional blocks may reside on the mSATA SSD after an improper shutdown — **always include a clone of the mSATA SSD during data recovery**.

---

## 2. The 55 Internal BeyondRAID Subsystems (`runesa.vxe`)

Enumerated verbatim from `vxLockedDiags.txt` (`Invoking DiagnosticHandler function for ...`) inside real decrypted Drobo 5N diagnostics:

| Layer | Verified Firmware Module Names |
|---|---|
| **Pack & Disk Management** | `SystemManager`, `DiskPackManager` (`DPM`), `DiskManager`, `DUD`, `RegionManager` (`RM`), `RMDTracker` |
| **Zone & Redundancy Layout** | `ZoneManager` (`ZM`), `ZMDTracker`, `Z0IT` (Zone 0 Index Table), `LayoutManager`, `CopyManager`, `DataScrubber`, `defrag` |
| **LBA Virtualization & Thin Mapping** | `HLBATracker` (Host LBA), `DLBATracker` (Disk LBA), `CATManager`, `catmscan`, `CLT`, `ClusterManager`, `ClusterScavenger` |
| **Write Journaling & Caching** | `J1Manager`, `J1Replay`, `J2Manager`, `CacheManager`, `Dispatcher`, `SPMM`, `TopEnd`, `HAManager` |
| **Logging & Telemetry** | `EventLogmanager` *(plus additional sub-handlers across the 55 diagnostic slots)* |

All of these subsystems live inside the **unstripped `runesa.vxe` ELF binary** (10,586 named C++ symbols), giving Phase 2 direct visibility into their exact algorithms and struct layouts.

---

## 3. Critical Architectural Vulnerabilities (Important for Recovery & Open-Source Redesign)

Documented by ReclaiMe Pro (`drobo-specifics.aspx.html`), UFS Explorer (`Understanding BeyondRAID.html`), and `US7873782`:

1. **In-Place Logical Block Map (Single Point of Logical Failure):**
   - Although the Block Map is physically mirrored across 2–3 drives (protecting against physical disk failure), it is **updated synchronously in place logically** with no versioned snapshots. If logical corruption wipes the map, reconstructing randomly scattered 4–16 KB blocks across zones is effectively impossible.
2. **Pre-TRIM Filesystem-Aware Garbage Collector (`ClusterScavenger`):**
   - Because BeyondRAID predated standard SATA `TRIM`/`UNMAP`, it directly parses host filesystem metadata (NTFS `$Bitmap`/MFT, HFS+, ext3/ext4 block bitmaps — patented in `US7873782`) to discover deleted or formatted blocks and asynchronously unmaps them on an unpredictable background schedule.
   - **Operational rule:** Never leave drives needing recovery powered on inside a Drobo — remove and sector-clone all drives immediately.
3. **Design Goal for Phase 3 (Clean-Room Open BeyondRAID):**
   - Retain BeyondRAID's best ideas (mixed drive sizes, zone-level dynamic RAID, single/dual redundancy, hot-swap growth) while **eliminating** both flaws above by using **immutable CoW-versioned metadata trees** (like ZFS/Btrfs uberblocks) and **explicit OS `DISCARD`/`TRIM`** instead of host-filesystem snooping.
