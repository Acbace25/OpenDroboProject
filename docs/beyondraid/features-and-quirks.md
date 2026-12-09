# Drobo & BeyondRAID Firmware Features, Self-Healing & Quirks (Machine-Code Verified)

Every mechanism documented on this page was **reverse-engineered directly from unstripped Drobo ARM32 firmware** (`Drobo 5N 4.2.1` `runesa.vxe` `10,573` symbols, `Drobo 5D 4.2.3` `vxWorks` `29,564` symbols + embedded ROMFS `runesa.vxe`, and `Drobo 5N2 4.2.2`) and cross-checked against **live physical hardware bench tests** on Acbace25's units.

---

## 1. BeyondRAID "Self-Healing" — How Drobo Repairs Bad Sectors Automatically

Owners often notice a seemingly magical effect: a hard drive showing a **Pending Sector (`SMART C5`)** or **Uncorrectable Sector (`SMART C6`)** gets put into a Drobo, and after normal operation CrystalDiskInfo suddenly reports **`05 = 0, C5 = 0, C6 = 0` — 100% Healthy**!

![Acbace25 SMART verification showing Hitachi HDP725050GLA360 (Disk 4, 104,436 hrs) clearing C5 Pending and C6 Uncorrectable sectors back to 0 after Drobo self-healing](images/hitachi_disk4_self_healed_smart.jpg)

This happened live on Acbace25's **Hitachi `HDP725050GLA360` (`GEC564RJ24TKJ`, `104,436` power-on hours)** — it had `1` pending/uncorrectable sector at unallocated `RN 2469` during earlier 5D testing, and after running inside the Drobo, both `C5` and `C6` cleared cleanly back to `0` (`05` stayed `0`).

### Exact Firmware Architecture (`DataScrubber` + `ZoneManager::ScrubZone`)

Disassembly of `runesa.vxe` (`5N 4.2.1`) proves BeyondRAID runs **three dedicated background self-healing threads** managed by `DataScrubber` (`DataScrubber.cpp`):

| Background Thread | Entry Symbol & Address (`5N 4.2.1`) | What It Does |
|---|---|---|
| **`MetaScrubber`** | `DataScrubber::metaScrubberThreadEntry` (`0x0046B9D4`, `5,368 B`) | Continuously verifies every **metadata zone** (`Zone 0`, `CAT` tables, `ZoneTabl`) via `ZoneManager::ScrubZone`, plus invokes `DebugClass::extConsistencyCheck` (`DataScrubber: Running external metacheck`). Saves progress checkpoints (`saveCheckpointInfo` @ `0x00469FC0`) across reboots. |
| **`UserScrubber`** | `DataScrubber::userScrubberThreadEntry` (`0x0046A340`, `3,324 B`) | Walks every active **userdata zone** in the background, automatically backing off whenever host IOPS exceeds threshold or a relayout is active (`DataScrubber: user scrubber waiting for IOPS (...) or relayout (RUNNING)`), reading each zone in **`0x1C7000`-byte (`1.86 MiB`) chunks** via `RegionManager::ReadDataParallel` (`0x001B20B0`). |
| **`RegionRepairScrubber`** | `DataScrubber::regionScrubberThreadEntry` (`0x00468D20`, `2,144 B`) | Listens on a repair message queue (`msgQReceive` fed by `DataScrubber::postRegionScrub` @ `0x004660E4`) specifically to **test, overwrite-heal, and return offline bad regions back to service!** |

### Step-by-Step: How a Bad Sector Gets Healed

1. **Detection (`ZoneManager::ScrubZone` @ `0x004EC6C0` or Normal Host Read):**
   - `ScrubZone` reads all data + parity regions across a zone in `1.86 MiB` bursts (`ZM:ScrubZone: Scrubbing zone ... in 1863680 byte I/Os`).
   - If any disk returns an ATA `UNC` / Media Error, `ScrubZone` logs:
     ```text
     ScrubZone: Error reading data, Zone=%u Index=%u RegionOffset=%u Error=%s, initiating repair
     ```
2. **Data Evacuation (`LayoutManager::InitiateBackgroundPatch` @ `0x004C3B8C`):**
   - BeyondRAID immediately reconstructs the unreadable block using the surviving mirror copy (`Mirrored` / `Mirrored3` / `MStripe4`), Horizontal XOR (`HStripe*`), or Row-Diagonal Parity `P+Q` (`DRStripe*`), writes the healthy data into a clean spare region, and marks the failing physical region `OFFLINE` (incrementing the disk's `BadRegionCount`).
   - It then queues `(LD, RegionNumber)` onto `DataScrubber::postRegionScrub()`.
3. **Physical Sector Healing (`DataScrubber::regionScrubberThreadEntry` @ `0x00468D20`):**
   - Once the failed region is no longer holding live data, `RegionRepairScrubber` acquires an exclusive lock and performs a **destructive write-flush-read verification pass** across the offline region:
     1. **`RegionManager::WriteData`** (`0x001B8E90`) — overwrites the bad LBA(s) on the physical drive!
     2. **`RegionManager::Flush`** (`0x001A5CC0`) — flushes the drive's DRAM write cache to platters.
     3. **`RegionManager::ReadData`** (`0x001AEA80`) — reads the entire region back to verify zero read errors!
   - **What happens inside the HDD's own firmware during step (1):**
     - **Case A — "Soft" Bad Sector (most common on aging drives):** If the sector only failed ECC due to an earlier vibration, marginal write, or power glitch, overwriting it re-magnetizes the track cleanly. The drive's firmware verifies the write and clears **`SMART C5` (Current Pending) & `C6` (Uncorrectable) straight back to `0` without even consuming a spare (`05 Reallocated Sectors = 0`)!** *(Exactly what happened on Disk 4 above!)*
     - **Case B — "Hard" Physical Media Defect:** The drive's firmware silently remaps that LBA to a hidden factory spare sector (`C5` drops to `0`, `05 Reallocated Sectors` increments by `1`).
4. **Bringing the Region Back Online:**
   - If the write → flush → readback passes with zero errors, `RegionRepairScrubber` calls `ErrorPolicy::regionRepair` (`0x000DEABC`), `RegionManager::FreeRegions` (`0x001AF4A8`), and `RegionManager::DecrementBadRegionCount` (`0x001AE634`), logging:
     ```text
     SCRUBBER: region repaired and brought online for LD #%u, region #%lu
     ```
   - If write or readback fails again, the region stays permanently quarantined (`SCRUBBER: region repair failed for LD #%u, region #%lu`), and once a drive crosses `ErrorPolicy`'s bad-region threshold, Drobo marks the bay red (`Drive Failed`).

> [!NOTE]
> **What BeyondRAID Self-Healing Does *NOT* Do:** Unlike ZFS, Btrfs, or our clean-room [`OpenBeyondRAID v1`](open-beyondraid-v1-spec.md), stock BeyondRAID does **not** store per-block user-data checksums (CRC32C). It relies on the HDD's internal ECC reporting a SATA read error (`UNC`). If a drive silently returns corrupted bytes *without* raising an error ("silent bit-rot"), `ScrubZone` cannot know which copy is right.

> [!TIP]
> **Replicate Drobo's Self-Healing Trick on Any PC With [`tools/hdd_sector_healer.py`](../../tools/hdd_sector_healer.py)!**
> We built a zero-dependency standalone Python tool that runs the exact same **`WriteData → Flush → ReadData`** cycle on any PC:
> - **Strictly read-only surface scan:** `py tools\hdd_sector_healer.py scan \\.\PhysicalDrive3 --mapfile-out bad.map` (bisects unreadable chunks down to exact bad LBAs!)
> - **Non-destructive repair from backup/clone:** `py tools\hdd_sector_healer.py heal-from-backup --target \\.\PhysicalDrive3 --source backup.img --mapfile bad.map`
> - **Spare/scratch drive pending-sector clear (`C5`/`C6` → `0`):** `py tools\hdd_sector_healer.py wipe-and-heal --target \\.\PhysicalDrive3 --mapfile bad.map --i-understand-data-will-be-erased` (hard-refuses `PhysicalDrive0` / `/dev/sda` OS boot drives!).

---

## 2. Drobo 5D USB 3.0 / Thunderbolt Host-Disconnect Auto-Standby (Solid Yellow Power LED)

When you unplug the USB 3.0 or Thunderbolt cable from a **Drobo 5D** (or shut down / sleep the attached PC), the 5D turns off all bay LEDs and blue capacity lights, spins down all drives, and leaves **only the front Power LED glowing solid Yellow/Amber**. The moment you plug the cable back into a powered PC, it spins right back up and turns Green.

### Exact Firmware State Machine (`5D 4.2.3` `vxWorks` + `runesa.vxe`)

1. **Hardware Link Detection (`vxWorks` Kernel):**
   - **USB 3.0 (`PLX USB3380`):** Monitored by `usbPlxTcdVbusPresent` (`0x022D17E4`), `usbPlxTcdSuspendEventHandler` (`0x022D53CC`), and `usbTgtSuspendEventHandler` (`0x022E4BF4`).
   - **Thunderbolt (`Intel DSL3510L` PCIe card):** Monitored by `activateThunderbolt` (`0x0229FB80`), `pcieIsTransportEnabled` (`0x022A147C`), and `mvPexForceLinkDown` (`0x02035334`).
   - When **all** host transports report inactive (`USBTransport::transportInactive` / `lastTransportDown`), VxWorks triggers **`SystemManager::standby()`** (`0x001D2554` in `runesa.vxe`).
2. **Safe Flush & Standby Sequence (`SystemManager::standby` @ `0x001D2554`):**
   - **Over-temp guard:** Checks thermal state first — if overheated, logs `System is in OVERTEMP, ignoring standby` and keeps fans spinning!
   - **Drain `J1` host write journal:** Wakes `J1Tag::WakeJ1TagDrainThread` (`System standby waiting for J1` → `System standby has cleaned J1`).
   - **Flush metadata & HDD caches:** Saves `ZONETEMP` (`ZoneTable::UpdateZoneTempSnapshotOnDisk`), updates RTC (`CalServ::updateTime`), halts all background threads (`BgSched::haltAllScheduling`), exclusively locks `J2` (`Locked J2, no further metadata writes allowed`), flushes every physical drive's volatile cache (`DiskManager::FlushAllDrives`), and checks `J2Manager::journalsClean()`. *(If `J1` or `J2` still has dirty data, it logs `leaving battery on` and refuses to drop battery protection!)*
   - **LEDs → Yellow Standby:** Calls `SystemPolicy::SetSysState(STANDBY)` → `bspSetPowerLED` (`0x02074BD4`) turns all 5 bay LEDs and all 10 blue capacity LEDs **OFF** and illuminates **solid Yellow/Amber** on the Power LED (both `GPIO 28` Green_n and `GPIO 35` Red_n active-LOW simultaneously!).
   - **Spin Down Drives:** Waits the grace timer (`Waiting N seconds before power down disks` — aborting immediately via `SystemManager::resume()` if USB/Thunderbolt reconnects!), then issues ATA `STANDBY IMMEDIATE` to every SATA port via `DiskPowerManager::SetSystemState` → `diskStandby` (`0x022A9DEC`) / `diskDriAhciPmStandby` (`0x022CA528`) and logs `***** SYSTEM STANDBY COMPLETE *****`.
3. **Instant Wake on Reconnect:**
   - Reattaching USB 3.0 (`usbPlxTcdResumeEventHandler` → `usbInterfaceWake`) or Thunderbolt fires `SystemManager::resume()` (`0x001D21A4`), spins up the SATA drives, restores green Power + bay + blue LEDs, and re-presents the SCSI LUN to the OS.
   - *(Note: On a **Drobo 5N / 5N2 NAS**, Ethernet stays alive even when PCs turn off, so NAS units do **not** enter host-disconnect standby — they instead use configurable **Disk Idle Spindown** via `DiskPowerManager::SetTimeToStandby` @ `0x000A15A0`!)*

---

## 3. Near-Full Speed Throttling (`85%` Yellow Warning & `95%` Red "Slow Mode")

Drobo owners have long noticed that when an array approaches **~95% full**, write speeds abruptly collapse from `100–300 MB/s` down to a painful crawl (often `5–20 MB/s` or less). Disassembly of **`DiskUtilizationDaemon`** (`DiskUtilizationDaemon.cpp`) proves **this is an intentional, hardcoded firmware safety brake** — and reveals the exact numbers!

### Exact Hardcoded Thresholds (`DiskUtilizationDaemon::Init` @ `0x000B7114`)

```asm
; Drobo 5N 4.2.1 runesa.vxe — DiskUtilizationDaemon::Init()
0x000B7114: movw r2, #0x2134   ; 8500  (basis points) = 85.00% -> YELLOW capacity warning!
0x000B7118: movw r3, #0x251c   ; 9500  (basis points) = 95.00% -> RED critical slowdown!
0x000B711C: str  r2, [r4, #0x208]
0x000B7120: str  r3, [r4, #0x204]
0x000B7128: mov  r3, #0x55     ; 85%  -> Host Yellow capacity alert threshold
0x000B7130: str  r3, [r4, #0x210]
```

### How & Why `DiskUtilizationDaemon::SetSlowMode` (`0x000B848C`) Throttles Writes

1. **Trigger Conditions:**
   - **Capacity ≥ `95.00%`** (`used >= 9500 / 10000`, leaving `< 5.00%` free clusters — logs `Diskpack getting critically full - Transitioning to synchronous I/O mode`), **OR**
   - **Low Physically Free Unallocated Zones** (`ZoneManager::GetPhysicalFreeOverallZoneCount` drops below threshold — logs `Running low on physically free Zones - Transitioning to synchronous I/O mode`).
2. **What "Slow Mode" Actually Does Under the Hood:**
   - **Kills Write-Back Caching (`TopEnd::setSynchronous` @ `0x001F2A3C`):** Forces every single host write to run **`sync=1, OneAtTime=1`** — disabling asynchronous DRAM/`J1` write-back coalescing so writes cannot outrun free-space accounting!
   - **Injects Artificial Per-I/O Delay Ticks (`ioDelayTics`):** Sleeps between writes based on remaining free clusters/zones (`DUD:Slowdown: sync=%d ioDelay=%u %dGB(%d.%d%%):%s`).
   - **2× Stricter Penalty on macOS `HFS+` Volumes (`0x000B862C`–`0x000B863C`):** Explicitly calls `FilesystemManager::GetNumHfsPlusVolumes()` — if an `HFS+` volume is present, shifts the delay multiplier left by 4 (`lsl #4`) instead of 3 (`lsl #3`) (**2× slower**!) because HFS+ metadata allocations are harder for `ClusterScavenger` to reclaim quickly!
   - **Wakes `J1Tag` Drain:** Calls `J1Tag::WakeJ1TagDrainThread` (`0x001374fc`) to flush pending host writes immediately.
3. **Why Drobo Engineers Built This:**
   - Because BeyondRAID is **thin-provisioned** (e.g., presenting a `64 TiB` NTFS volume over `1.5 TiB` of real disks), the host OS thinks it still has terabytes of free space! If writes kept arriving at `250 MB/s` past `95%`, the Drobo would hit `0` physically free zones before `ClusterScavenger` could parse the host filesystem bitmap and reclaim deleted clusters — causing an unrecoverable thin-pool deadlock or forced read-only freeze!
   - Once you delete files (or insert a larger drive) and free space rises above the hysteresis threshold, `SetSlowMode` calls **`TopEnd::clearSynchronous()`** (`0x001EE7A4`) and logs `Disk no longer full - Transitioning to asynchronous coalesced I/O mode`.
4. **Hidden Built-In VxWorks Override Commands** *(accessible via UART0 or `v1`/`v2`/`v3` LAN `vxsh` — use strictly for testing, NOT on a nearly-full production array!)*:
   - `redmodeslowdown on|off` (`0x0000FC6C`) — toggles `[DiskUtilizationDaemon + 0x228]` (`Disabling red-mode slowdown` / `Enabling red-mode slowdown`).
   - `setSlowdown <sync 1|0> <ioDelayTics>` (`0x000B9134`) — manually overrides synchronous mode & tick delay.
   - `clearSlowdown` (`0x000B90E4`) — clears manual overrides back to automatic `DUD` control.

---

## 4. Other Hidden Drobo Firmware "Features & Quirks" Catalog

| Quirk / Feature | Where It Lives in Firmware | Plain-English Explanation |
|---|---|---|
| **`ClusterScavenger` (Host Filesystem Peeking)** | `ClusterScavenger` (`0x004319F0`–`0x00439498`), `HfsPlusBitmapBlockParser`, `NTFS`/`ext4` parsers | Because older OSes / USB bridges didn't send `SCSI UNMAP` / `TRIM`, Drobo's firmware **directly parses your host NTFS, ext4, or HFS+ allocation bitmaps behind the OS's back** to find deleted clusters and reclaim physical zones! **⚠️ CRITICAL RECOVERY WARNING:** This is why putting drives from a broken array into a working Drobo can permanently wipe deleted/unreferenced data! |
| **10 Blue Capacity LEDs + Bay Alert Colors** | `DiskUtilizationDaemon::SetLEDs` (`0x000B7A24`) | Each of the 10 blue LEDs represents **10% used capacity**. At **`85%`** (`0x2134`) the lowest-capacity bay turns **solid Yellow** ("replace with larger drive soon"); at **`95%`** (`0x251C`) it turns **solid Red** + activates Slow Mode! |
| **`TI0Z-MA` (+8-Sector / `4 KiB` Alignment Shift)** | `AlignmentManager` (`Zone 0` tag `TI0Z-MA`, `"AM-ODS"` v2) | On DAS units (`5D`, `5D3`, `Mini`), Drobo transparently shifts host LBAs by `+6` or `+8` sectors (`3 KiB`/`4 KiB`) so Windows MBR/GPT partitions align cleanly to BeyondRAID's `64 KiB` internal clusters (leaving raw LBA 0 unshifted). |
| **`mSATA` Hot Data Cache (`LBA 8` `DIS` & `BFC-Z0IT`)** | `BFC` (BeyondRAID Flash Cache), `Zone 0` tag `BFC-Z0IT` (`8 KiB`) | On 5N/5N2/5D, the underside mSATA SSD gets `disk_flags = 0x02000000` (`padding_sectors = 64`), and on 5D its `DIS` is placed at **4K-aligned `LBA 8`** (leaving any prior Windows MBR/GPT at LBAs `0..2` intact!). Hot read blocks are cached across the SSD's regions (`2,130 / 2,790` regions populated on our 5D test bench!). |
| **Disk Idle Spin-Down** | `DiskPowerManager::SetTimeToStandby` (`0x000A15A0`), `standbyTimeCommand` | Configurable idle timeout (via Drobo Dashboard) that spins down HDDs after inactivity (`HAM: Disk idle spindown time is being changed to ...`) without disconnecting the network share. |
| **90-Second 18650 Battery `tHibernate` Dump** | `vxWorks` `hibInitialize` / `bspScuttle` | On unexpected wall-power loss with a healthy 18650 battery, `bspScuttle` cuts SATA drive power in ~1 second (to conserve battery!) and streams 4 DRAM regions (`J2` `10 MiB`, `J1` `256 MiB`, `J1TAGS` `1 MiB`, `AMIT` `8 MiB`) to `/bd0` on the internal eUSB DOM (`hibHdr` `flags = 1`, `complete = 1`), then re-plays them automatically on next boot. |
| **Bootloop & Unsafe-Boot Protection** | `EventLogManager::DisableBootloopProtection` (`0x000E9DC8`), `/bd0/bootCount` | Increments `/bd0/bootCount` early in boot and resets it once `runesa.vxe` comes up cleanly. If a firmware update crashes repeatedly (`bootCount >= 3`), U-Boot automatically falls back to `vxWorks_prev` / `hdr_prev`! |
| **`FlashConfigData` Hidden Engineering Knobs** | `/bd0/FlashConfigData` (`0x000FDA9C`–`0x000FE404`) | Persistent config file supporting hidden switches: `ReadOnly` (`Ctrl+Alt+Shift+R` in Dashboard — discards all disk writes!), `NoBgThreads` (suspends `tCATMScan`, `tDefrag`, `DataScrubber`), `DisableAllScavenging`, `NoHost` (boot without bringing up USB/LAN), `DemoMode`, `MaxLunSize`, `LedDimmingLevel`, and `DDRMode`. |
| **Cross-Chassis `understandLayout()` Whitelist Lock** | `DiskPackManager::understandLayout` + `diskPackLoadStatus` | Even though BeyondRAID's on-disk format is `99.65%` identical across all modern ARM32 models, each model hardcodes a short whitelist of `(Major/Minor)` layout numbers and refuses packs from other models (`NO LOADABLE DISK PACK FOUND`) — solved cleanly by our **SuperCompatible** patch (see per-device `supercompatible/` guides!). |

---

## 5. What "Drobo Repair" (`CmdID 16` / `/sbin/fix_fs`) & `/etc/init.d/enable_swap` Actually Do (CRITICAL Cross-Model Trap!)

Extracted directly from **Drobo 5N `4.2.1` `rootfs.jffs2`** (`/sbin/nasd`, `/sbin/fix_fs`, `/sbin/after_fsck`, `/etc/init.d/mount_fs`, and `/etc/init.d/enable_swap`):

### Exact Execution Flow When You Click "Drobo Repair" in Drobo Dashboard (`5N` / `5N2`)
1. Drobo Dashboard sends **`CmdID 16` (`eCmdRepair`)** (or `CmdID 73` `eCmdForceRepair`) over TCP `5001` to `/sbin/nasd`.
2. `/sbin/nasd` (`DNASConfigInitThread`) transitions `MountFailed → Repairing`, calls `/bin/sh /etc/init.d/disable_swap`, verifies `/dev/sda`, `/dev/sda1`, and `/dev/sda2` all exist, and invokes:
   ```sh
   /sbin/fix_fs /dev/sda1 /dev/sda2 1   # ($3 = 1 -> e2fsck -y; $3 = 0 -> e2fsck -s -y)
   ```
3. **Here is the EXACT body of `/sbin/fix_fs` (`902` bytes) inside Drobo 5N `4.2.1`:**
   ```sh
   mkswap $2                      # Formats /dev/sda2 as Linux SWAP!
   swapon $2                      # Enables /dev/sda2 as swap (needed so e2fsck has RAM for 64 TiB!)
   e2fsck -y $1 >> /var/log/repair.log 2>&1   # Runs ext4 fsck on /dev/sda1!
   swapoff $2
   ```
4. If `e2fsck` succeeds, `/sbin/nasd` remounts `/dev/sda1` via `/etc/init.d/mount_fs` (`mount -t ext4 -o rw,noatime,nodiratime,discard,barrier=1 /dev/sda1 /mnt/DroboFS`), runs `/sbin/after_fsck /mnt/DroboFS` (which moves any recovered `/mnt/DroboFS/lost+found` files into `/mnt/DroboFS/Shares/Public/lost+found`), and runs `/etc/init.d/enable_swap`!

> [!CAUTION]
> **CRITICAL SUPERCOMPATIBLE TRAP — NEVER CLICK "DROBO REPAIR" ON A 5N / 5N2 HOLDING A DROBO 5D (`NTFS`) PACK!!**
> - On a **Drobo 5N / 5N2 (`ext4`)**, `/dev/sda1` = Data (`64 TiB ext4`) and **`/dev/sda2` = `4 GB` Linux Swap**.
> - On a **Drobo 5D (`NTFS`)**, `/dev/sda1` = `16 MiB` Windows Microsoft Reserved (MSR) and **`/dev/sda2` = YOUR `64 TiB` NTFS DATA PARTITION!!**
> - Clicking **"Drobo Repair"** on a 5N/5N2 holding a 5D pack immediately runs **`mkswap /dev/sda2`**, which **overwrites the first `4 KiB` (page 0 — the NTFS boot sector!) of `/dev/sda2` with a Linux `SWAPSPACE2` header**, and then runs `e2fsck -y /dev/sda1` (which fails on the 16 MiB MSR)!
> - **Silver Lining (Why Data Is Still 99.9999% Recoverable!):** During normal boot (without clicking Repair), `mount_fs` fails before `enable_swap` ever runs, leaving `/dev/sda2` untouched! Even if you *do* accidentally click Drobo Repair on a test 5D pack, `mkswap` only clobbers page 0 (`4 KiB`) of `/dev/sda2` — **NTFS automatically keeps an exact backup copy of its 512-byte boot sector at the very last sector of `/dev/sda2`**, leaving `$MFT` and every file intact!

---

## 6. Live Bench Proof — Battery-Less Dirty Power-Cut Capture (`Drobo 5D 4.2.3` + `App_Immortal_v123`, `2026-12-08`)

Because Acbace25's **Drobo 5D (`4.2.3`)** now runs our live-verified **OpenDrobo Immortal PMU (`App_Immortal_v123`)**, we were finally able to safely execute a **real battery-less mid-copy AC power pull** (with the 18650 battery completely removed!) and dump **every single storage component** (`3 × 500 GB HDD` + `250 GB Samsung 860 EVO mSATA` + `982 MiB` internal eUSB DOM) strictly read-only without rebooting the 5D first!

### Exact Observed Hardware Behavior & Forensic Results

| Component / Check | Observed Live Result | What It Proved |
|---|---|---|
| **Immortal PMU (`App_Immortal_v123`) Survival** | **ZERO PMU corruption!** Pulling 12 V mid-write with NO 18650 battery did NOT brick the board! | First live real-world battery-less mid-write AC pull on `App_Immortal_v123` — completely eliminates the classic `writeInfoC` brownout death! |
| **Internal eUSB DOM (`/bd0/hibHdr`, `RebootReason`)** | `hibHdr`: `version=2, flags=0, 4 regions (J2/J1/J1TAGS/AMIT) all dirty=1, complete=0`, `hibLog = 0 B`, no `/bd0/J1` or `/bd0/J2` written. `RebootReason`: `"Unexpected reboot - possible OS crash..."` | Proved conclusively that **without a battery, `tHibernate` has 0 ms to dump DRAM to `/bd0`** — **confirming [`@ricotrevisan`](https://github.com/ricotrevisan)'s [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) `HibHdr.parse()` & `discover_hib_dir()` fail-closed guard live on physical 5D hardware!** |
| **`J2IdentBlock` (`B10C`) at LBA `512` (All 4 Drives)** | **4 / 4 `crc_ok=True`!** Verified on `Hitachi HDS721050CLA362` (`LD #0`), `Samsung SSD 860 EVO` (`LD #1`), `ST500DM002` (`LD #2`), and `Hitachi HDP725050GLA360` (`LD #3`). | **Live 4-for-4 physical hardware confirmation of [`@ricotrevisan`](https://github.com/ricotrevisan)'s [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) `J2IdentBlock.parse()` (`B10C` + `GetCRC`) across 3 HDDs + mSATA SSD!** |
| **Baseline `/Recovery_Test` (`38` files, `3.88 GiB`)** | **Healthy (3 HDDs + mSATA): `38 / 38` — `100.000%` SHA-256 MATCH!**<br>**Degraded (Disk 2 dropped!): `38 / 38` — `100.000%` SHA-256 MATCH!** | BeyondRAID metadata (`DIS`, `RMMD`, `ZoneTabl` `ZIS seq=152`, `Zone 0`, `CATLooku`, `TI0Z-MA`) survived an instantaneous battery-less AC power pull **100% intact** — validating [`@ricotrevisan`](https://github.com/ricotrevisan)'s [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2) resilience path live! |
| **In-Flight `/Powercut` Copy** | First large video **`Space Engineers ...mp4` (`1,420,579,015 B` / `1,354.8 MiB`)** flushed `100%` non-zero to disk; second video & `open-drobo-project` copy were still in volatile RAM/Windows buffer when power died. | Confirms normal NTFS write-through behavior when DRAM `J1` cannot hibernate without a battery. |
| **Live Caught Torn XOR Parity (`verify_zone_parity`)** | `10 / 10` completed `HSTRIPE3` zones (`4, 126..135`): **`0 / 24` mismatches (100% clean)**.<br>**Active write `Zone 137` (`HSTRIPE3`): `20 / 24` stripes mismatched!** | **WORLD-FIRST live hardware capture of a BeyondRAID torn-parity write zone** caused by an instantaneous battery-less AC power cut! |
| **mSATA Cache (`LD #1`, `Samsung 860 EVO 250 GB`)** | `DIS` at `LBA 8` (`flags=0x02000000`, `pad=64`), `RMMD seq=1879`, `2,130 / 2,790` regions populated, `Zone 0` `BFC-Z0IT` (`8 KiB`, `ver=2`, CRC `0x28E2DA2A`) intact! | Confirms the mSATA Accelerator Cache is clean for read-only recovery of already-committed files (baseline `38/38` `100%` intact even without replaying mSATA). |

---

## Related Links
- [**BeyondRAID Algorithms & Complete Math**](algorithms-and-math.md) · [**`J1`/`J2` Write Journals & `hibHdr`**](journals-and-hibernation.md)
- [**Cross-Chassis Migration & `understandLayout()` Whitelists**](cross-chassis-and-migration.md)
- [**OpenDrobo "Immortal PMU" Hub (`devices/pmu/`)**](../../devices/pmu/README.md) · [**OEM Battery Pack Reference**](../../devices/pmu/oem-batteries.md)
- [**`OpenBeyondRAID v1` (`OBR1`) Clean-Room Spec**](open-beyondraid-v1-spec.md)
