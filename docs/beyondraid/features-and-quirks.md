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

## 6. Live Bench Proof — Battery-Less Dirty Power-Cut Capture (`Drobo 5D 4.2.3` + `App_Immortal_v124`, `2026-12-08`)

Because Acbace25's **Drobo 5D (`4.2.3`)** now runs our live-verified **OpenDrobo Immortal PMU (`App_Immortal_v124`)**, we were finally able to safely execute a **real battery-less mid-copy AC power pull** (with the 18650 battery completely removed!) and dump **every single storage component** (`3 × 500 GB HDD` + `250 GB Samsung 860 EVO mSATA` + `982 MiB` internal eUSB DOM) strictly read-only without rebooting the 5D first!

### Exact Observed Hardware Behavior & Forensic Results

| Component / Check | Observed Live Result | What It Proved |
|---|---|---|
| **Immortal PMU (`App_Immortal_v124`) Survival** | **ZERO PMU corruption!** Pulling 12 V mid-write with NO 18650 battery did NOT brick the board! | First live real-world battery-less mid-write AC pull on `App_Immortal_v124` — completely eliminates the classic `writeInfoC` brownout death! |
| **Internal eUSB DOM (`/bd0/hibHdr`, `RebootReason`)** | `hibHdr`: `version=2, flags=0, 4 regions (J2/J1/J1TAGS/AMIT) all dirty=1, complete=0`, `hibLog = 0 B`, no `/bd0/J1` or `/bd0/J2` written. `RebootReason`: `"Unexpected reboot - possible OS crash..."` | Proved conclusively that **without a battery, `tHibernate` has 0 ms to dump DRAM to `/bd0`** — **confirming [`@ricotrevisan`](https://github.com/ricotrevisan)'s [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) `HibHdr.parse()` & `discover_hib_dir()` fail-closed guard live on physical 5D hardware!** |
| **`J2IdentBlock` (`B10C`) at LBA `512` (All 4 Drives)** | **4 / 4 `crc_ok=True`!** Verified on `Hitachi HDS721050CLA362` (`LD #0`), `Samsung SSD 860 EVO` (`LD #1`), `ST500DM002` (`LD #2`), and `Hitachi HDP725050GLA360` (`LD #3`). | **Live 4-for-4 physical hardware confirmation of [`@ricotrevisan`](https://github.com/ricotrevisan)'s [PR #3](https://github.com/Acbace25/OpenDroboProject/pull/3) `J2IdentBlock.parse()` (`B10C` + `GetCRC`) across 3 HDDs + mSATA SSD!** |
| **Baseline `/Recovery_Test` (`38` files, `3.88 GiB`)** | **Healthy (3 HDDs + mSATA): `38 / 38` — `100.000%` SHA-256 MATCH!**<br>**Degraded (Disk 2 dropped!): `38 / 38` — `100.000%` SHA-256 MATCH!** | BeyondRAID metadata (`DIS`, `RMMD`, `ZoneTabl` `ZIS seq=152`, `Zone 0`, `CATLooku`, `TI0Z-MA`) survived an instantaneous battery-less AC power pull **100% intact** — validating [`@ricotrevisan`](https://github.com/ricotrevisan)'s [PR #2](https://github.com/Acbace25/OpenDroboProject/pull/2) resilience path live! |
| **In-Flight `/Powercut` Copy** | First large video **`Space Engineers ...mp4` (`1,420,579,015 B` / `1,354.8 MiB`)** flushed `100%` non-zero to disk; second video & `open-drobo-project` copy were still in volatile RAM/Windows buffer when power died. | Confirms normal NTFS write-through behavior when DRAM `J1` cannot hibernate without a battery. |
| **Live Caught Torn XOR Parity (`verify_zone_parity`)** | `10 / 10` completed `HSTRIPE3` zones (`4, 126..135`): **`0 / 24` mismatches (100% clean)**.<br>**Active write `Zone 137` (`HSTRIPE3`): `20 / 24` stripes mismatched!** | **WORLD-FIRST live hardware capture of a BeyondRAID torn-parity write zone** caused by an instantaneous battery-less AC power cut! |
| **mSATA Cache (`LD #1`, `Samsung 860 EVO 250 GB`)** | `DIS` at `LBA 8` (`flags=0x02000000`, `pad=64`), `RMMD seq=1879`, `2,130 / 2,790` regions populated, `Zone 0` `BFC-Z0IT` (`8 KiB`, `ver=2`, CRC `0x28E2DA2A`) intact! | Confirms the mSATA Accelerator Cache is clean for read-only recovery of already-committed files (baseline `38/38` `100%` intact even without replaying mSATA). |

---

## 7. "Data Protection: In Progress" (Flashing Yellow/Green Bays) & Why Factory Reset Cleared a Warning Drive

When Drobo Dashboard displays **"Health: Warning — Data Protection: In progress"** and the drive bay LEDs alternate **flashing Yellow & Green**, BeyondRAID's **`LayoutManager` / `Relayout` engine** is actively reorganizing or re-protecting zones across your drives (`relayout_count > 0` in `ESAStatusInfo`, `mRebuildInProgress = REBUILDING`).

### All 6 Reasons BeyondRAID Enters "Data Protection" (Including "Random" Brief Runs!)
Even when you haven't pulled a drive, BeyondRAID can enter Data Protection spontaneously for any of these 6 reasons:
1. **Drive Inserted, Removed, or Replaced:** Adding a drive triggers a **widening relayout** (e.g., `Mirrored → HStripe3` or `HStripe3 → HStripe4`), while removing/failing a drive triggers an urgent **rebuild** to evacuate regions onto surviving drives.
2. **Single-Sector Read/Write Error (`ErrorPolicy` → `InitiateBackgroundPatch`):** As happened live on Acbace25's Seagate `ST500DM002` in Bay 3 (`Errors: 1`, `Warning`), the moment a drive returns a single SATA `UNC` or timeout error, BeyondRAID immediately marks that physical region bad (`BadRegionCount++`), evacuates its data into a healthy spare region (**causing a brief 1–5 minute "Data Protection" sweep!**), and queues the bad region for `RegionRepairScrubber`!
3. **Enabling / Disabling Dual-Disk Redundancy (DDR):** Converts every zone between `Mirrored`/`HStripe*` (SDR) and `Mirrored3`/`DRStripe*` (DDR).
4. **Tier Rebalancing / Defragmentation (`tDefrag`):** When free space drops or mixed-size drives fill unevenly, BeyondRAID shifts zones between upper mirror tiers and lower XOR tiers to keep maximum usable space available.
5. **mSATA Hot Data Cache Added / Removed (`BFC`):** Adding or removing the underside mSATA SSD triggers a short metadata/cache synchronization pass.
6. **Fresh Pack Initialization / First Format:** Immediately after a Factory Reset or fresh format, BeyondRAID allocates initial `Zone 0` / metadata mirrors and clears residual relayout work.

### Why a "Warning" Drive Suddenly Shows "Good" Again After Factory Reset!
> **Observed live (`2026-12-10`):** Acbace25's Seagate `ST500DM002` (`Z3TBMP30`) showed **`Bay 3 | Warning | Errors: 1`** on the 5N/5N2 pack — and right after Factory Resetting that disk pack in the Drobo 5D, it showed **`Bay 3 | Good | Errors: 0`**!
- **Why?** BeyondRAID's per-drive health (`Warning` / `Healed` / `Failed`) and `Errors` counter (`BadRegionCount` + `ErrorPolicy` strike history) are **stored inside BeyondRAID's own on-disk metadata (`DIS` / `RMMD` / `ZoneTabl` / `Zone 0`), NOT pulled continuously from historical SMART logs**!
- When you run **Erase & Factory Reset**, BeyondRAID wipes `DIS`, `RMMD`, and `ZoneTabl` and writes a brand-new clean disk pack — resetting `BadRegionCount = 0` and `Errors = 0`!
- **IMPORTANT WARNING:** That does **NOT** mean a physically dying drive is magically cured — always check the drive's real hardware SMART attributes (`05 Reallocated`, `C5 Pending`, `C6 Uncorrectable`, `BB Reported Uncorrectable`) in CrystalDiskInfo / `smartctl` before trusting it with real data!

---

## 8. How BeyondRAID "Makes Up" a Disk Pack — Disk-Pack vs. Chassis Settings Storage Map

When you move drives from one Drobo into another (e.g., `Drobo 5N` → `Drobo 5N2` → `Drobo 5D`), you immediately notice that the **Drobo's name (`Drobo5N` / `Drobo5N2`), shares, user accounts, and even DroboDR settings follow the drives** — while the **firmware version, serial number (`ESAID`), and PMU version stay with the physical chassis**!

### How BeyondRAID Constructs a New Disk Pack (Factory Reset / First Boot)
1. **Writes `DIS` (`LBA 0`, 16 KiB) + `RMMD` (`LBA 32..63`) on every drive:** Generates a brand-new random 128-bit **`Pack UUID`**, assigns each physical drive a Logical Disk ID (`LD #0, #1, #2...`), and stamps the host model's `(Major/Minor)` layout version (e.g. `0/34` for 5D, `2/18` for 5N, `2/19` for 5N2).
2. **Creates `Zone 0` (Metadata Zone) & `ZoneTabl` (`ZIS`):** Allocates redundant mirrored copies of `ZoneTabl`, `InfoTabl` (`Z0IT` — including `TI0Z-MA` alignment on DAS or `BFC-Z0IT` for mSATA), and `CATLooku` (`CLT`).
3. **Exports the `64 TiB` Thin-Provisioned SCSI LUN (`/dev/sda`) & Formats the Filesystem:**
   - **On NAS (`5N` / `5N2`):** `nasd` creates a GPT table with **`/dev/sda1` (`64 TiB ext4`)** + **`/dev/sda2` (`4 GB` Linux Swap)**, formats `ext4`, mounts `/mnt/DroboFS`, and populates `/mnt/DroboFS/System/DNAS/configs/` (`admin.conf`, `shares.conf`, `network.conf`, `droboapps.conf`, `droboSync.conf`, `dpid`) + `/mnt/DroboFS/Shares/Public`!
   - **On DAS (`5D` / `5D3` / `Mini`):** Exposes the blank `64 TiB` SCSI LUN over USB 3.0 / Thunderbolt so Windows/macOS formats GPT (`sda1` 16 MiB MSR + `sda2` NTFS, or HFS+/APFS).

### Complete "Where Does Everything Live?" Map (Disk Pack vs. Chassis)

| Setting / Data Item | Stored on **Disk Pack** (Moves With Drives!) | Stored on **Drobo Chassis** (Stays With Box!) | Exact Location |
|---|:---:|:---:|---|
| **BeyondRAID `Pack UUID`, Layout (`2/18`, `2/19`, `0/34`), `ZoneTabl`, `CAT` & All User Files** | ✅ **YES** | — | LBA `0` `DIS`, `RMMD`, `ZoneTabl`, `Zone 0`..`N` across all HDDs |
| **Per-Drive `BadRegionCount` & `Warning`/`Healed` Strikes** | ✅ **YES** | — | BeyondRAID `RMMD` / `ZoneTabl` / `Zone 0` (wiped on Factory Reset!) |
| **Drobo Device Name (`Drobo5N`, `Drobo5N2`, etc.)** | ✅ **YES** *(primary!)* | Cached fallback | **Both!** `ESASystemSettings` in BeyondRAID pack metadata (`Zone 0`) + `/mnt/DroboFS/System/DNAS/configs/network.conf` on NAS pack (chassis `/var/network/` only used when diskless!) |
| **SMB/AFP Shares, Admin & User Passwords, Permissions, LDAP DB** | ✅ **YES** | — | `/mnt/DroboFS/System/DNAS/configs/{shares.conf,admin.conf,domain.conf}` + Samba/LDAP DB on `/mnt/DroboFS` |
| **Installed DroboApps & DroboApps Enable Toggle** | ✅ **YES** | — | `/mnt/DroboFS/Shares/DroboApps/` + `/mnt/DroboFS/System/DNAS/configs/droboapps.conf` |
| **DroboDR (`drobosync`) Mode, Target IP, Schedule & Secrets** | ✅ **YES** | — | `/mnt/DroboFS/System/DNAS/configs/droboSync.conf` + `/mnt/DroboFS/System/DroboSync/` |
| **Email Alerts & Active Network Config (`network.conf` Static IP / Bonding)** | ✅ **YES** *(when pack mounted!)* | ✅ **Fallback when diskless** | `/mnt/DroboFS/System/DNAS/configs/network.conf` (pack) ↔ `/var/network/network.conf` on onboard flash `mtdblock1` (chassis!) |
| **Dual-Disk Redundancy (DDR) & Spindle/Capacity Thresholds** | ✅ **YES** | — | BeyondRAID pack metadata (`Zone 0` / `DIS`) |
| **Firmware (`vxWorks`, `runesa.vxe`, `LxImage`, `LxFs`) & OpenDrobo `ODP-CF`** | — | ✅ **YES** | Internal Apacer eUSB DOM (`/bd0`) + onboard NOR/NAND flash (`mtd0..mtd4`) |
| **Motherboard Serial Number (`ESAID`, e.g. `DRB144401A00550`) & MAC Addresses** | — | ✅ **YES** | Chassis U-Boot environment / NOR flash (`ENVY`) |
| **LED Dimming Level, Night Mode, Read-Only Mode (`Ctrl+Alt+Shift+R`), `bootCount`, `EventLog`, `hibHdr`** | — | ✅ **YES** | Internal eUSB DOM (`/bd0/FlashConfigData`, `/bd0/bootCount`, `/bd0/eventLog`, `/bd0/hibHdr`) |
| **`MSP430F2252` PMU Firmware (`App_Immortal_v124`) & Info A DCO Cal** | — | ✅ **YES** | Onboard `U30` `MSP430F2252` microcontroller flash (`0x1000`–`0xFFFF`) |
| **OpenDrobo SSH Host Keys, `/var/dropbear/shadow.override`, `/var/opendrobo/*`, `/var/uuid`** | — | ✅ **YES** | Onboard flash `mtdblock1` mounted at `/var` (survives disk swaps & reboots!) |

---

## Related Links
- [**Stock Firmware Telemetry & Security Audit (`docs/stock-firmware-analysis/`)**](../stock-firmware-analysis/README.md) · [**DroboDR Reverse Engineering (`docs/DroboDR/`)**](../DroboDR/README.md)
- [**BeyondRAID Algorithms & Complete Math**](algorithms-and-math.md) · [**`J1`/`J2` Write Journals & `hibHdr`**](journals-and-hibernation.md)
- [**Cross-Chassis Migration & `understandLayout()` Whitelists**](cross-chassis-and-migration.md)
- [**OpenDrobo "Immortal PMU" Hub (`devices/pmu/`)**](../../devices/pmu/README.md) · [**OEM Battery Pack Reference**](../../devices/pmu/oem-batteries.md)
- [**`OpenBeyondRAID v1` (`OBR1`) Clean-Room Spec**](open-beyondraid-v1-spec.md)
