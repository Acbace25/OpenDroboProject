# BeyondRAID Generative Allocation Engine, Relayout State Machine & `ClusterScavenger` Internals

> **Forensic Source:** Ghidra `12.2` C decompilation of unstripped **`runesa_5d_423.vxe`** (`Drobo 5D` FW `4.2.3`, `10,598` C++ symbols) — specifically `ZoneManager::AllocateZone`, `CreateZone`, `SelectRegions`, `CalcBestRedundancy`, `CalcBestRedundancyUsingSortedCollection`, `LayoutManager::RelayoutDiskFull`, `RelayoutEfficiency`, `RelayoutTiers`, `RebalanceDisks`, `ZoneManager::PerformRelayoutsSR/DR`, and `ClusterScavenger` (`MainScavengerLoop`, `ScavengeFromDSTs`, `ScavengeFromBitmaps`, `SleepUntilIdleOrUrgent`, `ProcessBlock`).
>
> **Scope Note (Recovery vs. Clean-Room Engine):** Legacy BeyondRAID recovery in [`beyondraid/recovery/`](../../beyondraid/recovery/) remains **100% read-only**. For creating and running new open-source mixed-drive R/W pools, see **OpenBeyondRAID (OBR1 / OBR2)** in [`beyondraid/open_beyondraid/README.md`](../../beyondraid/open_beyondraid/README.md) and [`beyondraid/open_beyondraid/OBR2/README.md`](../../beyondraid/open_beyondraid/OBR2/README.md). This document closes the long-standing reverse-engineering gap on *how stock Drobo firmware actually decides where to place new zones, when to trigger background relayouts, and how `ClusterScavenger` reclaims freed space from host filesystems*.

---

## 1. Zone Allocation Engine (`ZoneManager::AllocateZone @ 0x58eeb8`)

When a host write targets an unmapped virtual cluster in the Cluster Allocation Table (`CAT`), BeyondRAID allocates a new physical **Zone** (composed of `1..N` equal-sized **Regions** spread across distinct physical drives). The allocation pipeline follows four deterministic stages:

| Stage | Function & VA | Exact Responsibility |
|---|---|---|
| **1. Tier Routing** | `ZoneManager::AllocateZone` (`0x58eeb8`) | Checks `SystemManager + 0xF4 == 1` (SSD/hybrid tiering enabled); separates candidate drives into **`FastDiskList`** vs **`BulkDiskList`** |
| **2. Zone Synthesis** | `ZoneManager::CreateZone` (`0x58d63c`) | Calls `CalcBestRedundancy` to choose the optimal stripe geometry, then calls `SelectRegions` to pick specific drives and region indices |
| **3. Redundancy Selection** | `ZoneManager::CalcBestRedundancy` (`0x58c9d8`) → `CalcBestRedundancyUsingSortedCollection` (`0x59ec58`) | Sorts drives by free regions, subtracts a **24-region (`0x18`) safety reserve** per drive, and walks the exact DDR or SDR stripe-width waterfall |
| **4. Region Picking & Tie-Break** | `ZoneManager::SelectRegions` (`0x58cc84`) | Sorts eligible disks by most-free-regions-first (`FreeRegionsComparer`) with **`rand() % 3` tie-breaking** to distribute stripes across equal-free-space bays |

### 1.1 The Hardcoded 24-Region (`0x18`) Per-Drive Safety Reserve

Inside `CalcBestRedundancyUsingSortedCollection @ 0x59ec58`, before evaluating whether a candidate redundancy mode can fit, firmware subtracts a fixed **`0x18` (`24`) free regions** from every disk's available free-region count. This guarantees that normal host writes never starve a disk of the emergency metadata/relayout scratch regions needed to migrate degraded zones or commit `RMMD`/`CAT` updates.

### 1.2 Exact Redundancy Priority Waterfalls (`CalcBestRedundancyUsingSortedCollection @ 0x59ec58`)

Firmware checks `ZoneManager + 0x20C & 0x4000` (Dual Disk Redundancy enabled) and selects the **widest legal stripe geometry** whose required disk count is satisfied by the post-reserve sorted disk list:

#### Dual Disk Redundancy (DDR — survives 2 simultaneous drive failures)

| Priority | Layout Code | Mode Name | Min Disks | Data/Parity Efficiency | Parity Geometry |
|---|---|---|---|---|---|
| 1 | `0x10` | **`DRStripe8`** | 8 | `6/8` (`75.0%`, `Z/6` per disk) | Dual-diagonal XOR (`HStripe` + `DRStripe`, zero Galois!) |
| 2 | `0x0F` | **`DRStripe6`** | 6 | `4/6` (`66.7%`, `Z/4` per disk) | Dual-diagonal XOR |
| 3 | `0x0E` | **`DRStripe5`** | 5 | `3/5` (`60.0%`, `Z/3` per disk) | Dual-diagonal XOR |
| 4 | `0x0D` | **`DRStripe4`** | 4 | `2/4` (`50.0%`, `Z/2` per disk) | Dual-diagonal XOR |
| 5 | `0x18`/`0x17`/`0x16` | **Hybrid / Wide `MStripe`** | 4–8 | Model/tier dependent | Mixed mirror/stripe fallback |
| 6 | `0x0C` | **`Mirrored3`** | 3 | `1/3` (`33.3%`, `Z` per disk) | 3-way full mirror |

#### Single Disk Redundancy (SDR — survives 1 drive failure)

| Priority | Layout Code | Mode Name | Min Disks | Data/Parity Efficiency | Parity Geometry |
|---|---|---|---|---|---|
| 1 | `0x0A` | **`HStripe7`** | 7 | `6/7` (`85.7%`, `Z/6` per disk) | Single horizontal XOR |
| 2 | `0x09` | **`HStripe5`** | 5 | `4/5` (`80.0%`, `Z/4` per disk) | Single horizontal XOR |
| 3 | `0x08` | **`HStripe4`** | 4 | `3/4` (`75.0%`, `Z/3` per disk) | Single horizontal XOR |
| 4 | `0x07` | **`HStripe3`** | 3 | `2/3` (`66.7%`, `Z/2` per disk) | Single horizontal XOR |
| 5 | `0x15` | **`MStripe12`** (narrow/hybrid) | 3+ | Intermediate | Hybrid stripe |
| 6 | `0x02` | **`Mirrored`** | 2 | `1/2` (`50.0%`, `Z` per disk) | 2-way full mirror |
| 7 | `0x01` | **`SelfMirrored`** | 1 | `1/2` (single-bay fallback) | Intra-disk mirror (unprotected against bay loss) |

> [!NOTE]
> **Why BeyondRAID Uses `rand() % 3` Tie-Breaking (`SelectRegions @ 0x58cc84`):**
> When a user installs 4 or 5 identical-capacity drives (e.g., 5 × 4 TB), every drive initially has the exact same free region count. Without tie-breaking, narrow stripes (`Mirrored` / `HStripe3`) would deterministically pile onto bays 0–2 while bays 3–4 sat cold. `SelectRegions` injects a small bounded jitter (`rand() % 3`) among tied top candidates so wear, thermal load, and spindle IOPS balance organically across matching drives.

---

## 2. Background Relayout & Space-Pressure State Machines (`LayoutManager`)

Unlike static RAID arrays whose geometry is frozen at creation time, BeyondRAID continuously reshapes existing zones in the background via four specialized `LayoutManager` passes (which in turn invoke `ZoneManager::PerformRelayoutsSR @ 0x5550e8` or `ZoneManager::PerformRelayoutsDR @ 0x562274`):

| Pass | Function & VA | Trigger & Exact Firmware Thresholds |
|---|---|---|
| **Disk-Full Emergency Relayout** | `LayoutManager::RelayoutDiskFull` (`0x538a7c`) | Fires whenever **any single drive drops below `0x49` (`73`) free regions**. Consolidates narrow/mirrored zones into wider stripes (`Mirrored` → `HStripe3/4/5`) or moves regions off the fullest drive onto roomier bays. |
| **Efficiency Upgrade** | `LayoutManager::RelayoutEfficiency` (`0x53b134`) | Upgrades older low-efficiency zones (e.g. `Mirrored` created when only 2 drives existed) to wider stripes (`HStripe3/4/5` or `DRStripe4/5/6`) after the user hot-inserts additional drives. |
| **Tier Migration** | `LayoutManager::RelayoutTiers` (`0x544be8`) | Promotes hot zones onto `FastDiskList` (SSD/mSATA tier) and demotes cold zones back to `BulkDiskList` (HDD tier) when hybrid tiering is active. |
| **Disk Rebalancing** | `LayoutManager::RebalanceDisks` (`0x537d54`) | Equalizes free-region variance across populated bays after drive swaps or capacity upgrades. |

### 2.1 Exact Space-Pressure Guards & Priority Curve in `RelayoutDiskFull @ 0x538a7c`

Ghidra reveals three critical safety and scheduling thresholds that explain real-world Drobo behavior near 90–95% full:

1. **Trigger Threshold (`< 73` free regions):** `RelayoutDiskFull` scans every populated drive's free region count; if any drive falls below `0x49` (`73`) free regions, emergency relayout engages.
2. **Low-Free-Zone Degraded Guard (`< 500` free zones):** If total pool free zones drop below `500` **and** `DiskUtilizationDaemon + 0x204` flags critical utilization, firmware **aborts degraded-zone relayout** to prevent deadlocking metadata commits while the array is nearly full.
3. **Dynamic Priority Escalation (`1..4`):** As free headroom shrinks below **`4%`** of pool capacity or below **`21` (`0x15`) free zones**, `RelayoutDiskFull` escalates its background scheduler priority from `1` (opportunistic idle) up to `4` (preempting host write throughput — directly contributing to the classic 95%-full write throttling documented in [`docs/beyondraid/features-and-quirks.md`](features-and-quirks.md)).

---

## 3. `ClusterScavenger`: How Thin-Provisioned Free Space Is Reclaimed

Because Drobo exports a **thin-provisioned** 16 TiB or 64 TiB virtual LUN regardless of physical drive sizes, deleting a file in Windows, macOS, or Linux normally only updates the host filesystem's allocation bitmap — it does **not** automatically inform the storage controller which sectors are now unused. Without reclamation, a Drobo's physical pool would fill to 100% and never recover free space even after deleting terabytes of files.

Decompiling `ClusterScavenger` reveals the exact two-pronged reclamation engine:

### 3.1 Scheduler Lifecycle (`MainScavengerLoop @ 0x48d664` & `SleepUntilIdleOrUrgent @ 0x484d4c`)

- Registered as **`BgSched::BackgroundProcess` ID `0x0C`**, joined to the shared `MLFQueue::TaskGroup` so it yields immediately to host I/O.
- Gated by two `SystemPolicy` flags at **`SystemPolicy + 0x1BE`** and **`SystemPolicy + 0x1BF`** (paused during rebuilds, disk-pack transitions, or critical health states).
- Between passes, `SleepUntilIdleOrUrgent @ 0x484d4c` sleeps for **`10 seconds`** while idle or blocks on `semTake` until `ClusterScavenger::WakeUp()` is signaled by host write/unmap pressure.
- Live runtime telemetry is printable on the VxWorks console via `ShowScavengerStatusCommandHandler @ 0x48a4f8`.

### 3.2 Pass 1 — Explicit SCSI `UNMAP` / Delete Sector Table (`ScavengeFromDSTs @ 0x485940`)

- Consumes queued **Delete Sector Tables (`DST`)** populated by explicit host SCSI `UNMAP` / TRIM requests (e.g., macOS APFS/HFS+ trim or Windows NTFS thin-provisioning unmap).
- Walks each DST extent, verifies alignment with BeyondRAID's cluster granularity, and unmaps completely freed clusters in `CAT` via `ProcessBlock @ 0x486e88`.

### 3.3 Pass 2 — Live Host Filesystem Bitmap Parsing (`ScavengeFromBitmaps @ 0x48b134`)

When the host OS does *not* issue SCSI `UNMAP` (common over USB 3.0 bridges, older Windows/macOS versions, or Linux `ext4` without `discard`), BeyondRAID **reaches inside the host filesystem itself**:

1. **Hot-Segment Selection via `Abub` (`Allocation Bitmap Update Buffer`):**
   - As host writes arrive, BeyondRAID tracks which regions of each partition's allocation bitmap were recently modified in the **`Abub`**.
   - `ScavengeFromBitmaps` calls `Abub::GetNumUpdatesInSegments` and selects the bitmap segment with the **highest count of recent host updates** first — ensuring space freed by recent deletions is reclaimed immediately rather than scanning the entire 64 TiB LUN linearly.
2. **In-Firmware Filesystem Parsing (`FilesystemManager::GetParser`):**
   - Uses `LuAccessor::Read` to read the live host filesystem metadata directly from the virtual LUN.
   - Dispatches to Drobo's built-in read-only filesystem parsers for **NTFS (`$Bitmap`)**, **ext2/ext3/ext4 (group block bitmaps)**, **HFS+ (Allocation File)**, and **FAT32 (FAT table)** — the exact same parser family that populates Mode Page `0x3A` Subpage `0x07` (`GetLunInfo2` filesystem bitmask).
   - Adjusts partition LBAs through **`AlignmentManager::GetAdjustedLba`** (honoring the `TI0Z-MA` 1 MiB / 4 KiB partition alignment header).
3. **Cluster Unmap (`ProcessBlock @ 0x486e88`):**
   - Whenever an entire BeyondRAID cluster (`1 MiB` / `2048` sectors) corresponds to **100% free bits** in the host OS bitmap, `ProcessBlock` removes its mapping from `CAT` and returns the freed capacity to the pool's free-zone ledger.

> [!WARNING]
> **Why `ClusterScavenger` Makes Live-Array Deletion Irreversible:**
> Because `ScavengeFromBitmaps` actively watches `Abub` for recent bitmap writes and wakes within ~10 seconds of idle time, **permanently deleting files on a live Drobo unmaps their physical BeyondRAID clusters in `CAT` almost immediately**, after which subsequent writes or `RelayoutDiskFull` will overwrite those regions. If accidental deletion occurs, **power off the Drobo immediately** and use strictly read-only recovery ([`beyondraid/recovery/cli.py`](../../beyondraid/recovery/cli.py)) against raw disk clones.
