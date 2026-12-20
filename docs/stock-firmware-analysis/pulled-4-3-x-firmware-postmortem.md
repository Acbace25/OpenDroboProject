# Pulled Drobo `4.3.0` & `4.3.1` NAS Firmware Forensic Post-Mortem (`5N`, `5N2`, `B810n`)

> **Status:** Complete segment-, symbol-, and file-level forensic diff of official Drobo `4.2.1`/`4.2.2` → `4.3.0` (April 2022) → `4.3.1` (May 2022) `.tdf` releases across **Drobo 5N**, **Drobo 5N2**, and **Drobo B810n**.
> **Recommendation:** OpenDrobo custom firmwares (`*-ODP-CF-*`) remain anchored on the battle-tested **`4.2.1` (5N) / `4.2.2` (5N2 / B810n)** baseline rather than the pulled `4.3.x` builds.

---

## 1. Executive Summary: What Really Happened in `4.3.0` and `4.3.1`

In April 2022 — just two months before Drobo filed for Chapter 11 bankruptcy (June 2022) — Drobo released firmware **`4.3.0`** simultaneously for the **5N (`8.125.117400`)**, **5N2 (`13.46.x`)**, and **B810n**. One month later (May 2022), Drobo rushed out **`4.3.1`** (`8.126.117497` on 5N), and shortly afterward **pulled both `4.3.0` and `4.3.1`** from automatic Dashboard updates.

Binary forensic comparison proves **exactly** what changed at every layer:

1. **Why `4.3.0` was hotfixed to `4.3.1` one month later (Single-File Root Cause!):**
   - Comparing `4.3.0` vs. `4.3.1` across **5N, 5N2, and B810n** shows:
     - **`LXKI` (Linux kernel):** **100% bit-for-bit identical** SHA-256 (`8ab352fcc5e7` on 5N, `6348cf86be5e` on 5N2, `fa1dc6dc3b1d` on B810n).
     - **`VXI2` (`vxWorks`) & `RTPI` (`runesa.vxe`):** **0 byte size change, 0 function size changes** — only build metadata / anonymous-namespace linker seed hashes changed.
     - **`LXFS` (`rootfs.jffs2`):** **0 added or removed files**; **ONE SINGLE functional binary changed in size across the entire filesystem:** **`/lib/system/libdb-5.3.so` jumped from `759,912 B` → `817,412 B` (`+57,500 B`)** (Berkeley DB `5.3.28`, used by `netatalk` `cnid_dbd` for AFP share Catalog Node IDs and `slapd`!), alongside a timestamp/build-ID relink of Samba/OpenLDAP libraries.
   - This matches the single-line `4.3.1` release note verbatim: **`Fixes in 4.3.1: Fix for mounting shares via AFP`**. `4.3.0` shipped a miscompiled/stripped `libdb-5.3.so` that broke `netatalk` AFP share mounts!
2. **Why `4.3.x` was risky / subsequently pulled:**
   - `4.3.0` bundled an **ambitious, late-stage rewrite across ALL FOUR segments at once** right before Drobo's engineering team dissolved:
     - **Samba major ABI jump (`4.4.16` → `4.10.6`)** for Time Machine over SMB and `CVE-2021-44142`, upgrading `libldb` (`1.1.26 → 1.5.5`), `libtalloc` (`2.1.6 → 2.1.16`), `libtdb` (`1.3.8 → 1.3.18`), `libtevent` (`0.9.28 → 0.9.39`), `libndr` (`0.0.5 → 0.2.0`), `libwbclient` (`0.12 → 0.15`), `libsamba-passdb` (`0.25.0 → 0.27.2`), stripping all Samba Python/AD libraries, and adding `deadtime = 2` + `max smbd processes = 100` to `/etc/samba/smb.conf`.
     - **Major `runesa.vxe` (`RTPI`) BeyondRAID storage-engine refactor (`+49` added symbols, `-19` removed, `80+` functions modified)** touching `ClusterPool::ReallocateClusters`, `DeallocateClusterRuns`, `ZoneManager::WriteRegionData`, `ReadOriginalData`, `SystemManager::secondStageLoadDiskPack2`, `RegionManager::ReadRMMDn`, `BFC` `SlabAllocator` / `ErrorManager::notifyError`, and `LayoutManager::UpdateRepairData`.
     - **Unpatched legacy Linux & crypto stack:** Despite the 2021/2022 rebuild, `/build.properties` proves `4.3.1` STILL shipped **Linux `3.2.96-3`**, **`dri_dnas 2.1.0 [20170725]`** (unchanged!), **`openssl 1.0.2h`** (2016), **`dropbear 2018.76`**, **`glibc 2.25`**, and **unpatched MSP430 PMU `v307a`** (still vulnerable to the fatal `0xF32C` / Info C flash-lock brick!).

---

## 2. Segment-by-Segment Forensic Matrix (`5N`, `5N2`, `B810n`)

| Model & Release | `VXI2` (`vxWorks`) | `RTPI` (`runesa.vxe`) | `LXKI` (`LxImage` / `vmlinux`) | `LXFS` (`rootfs.jffs2`) |
|---|---:|---:|---:|---:|
| **5N `4.2.1`** *(Known Good)* | `7,696,633 B` (`1683ca242f61`) | `11,235,408 B` (`3945c6f4ea6f`) | `3,199,632 B` / `6,660,300 B` (`May 21 2019`) | `31,457,280 B` (`57004c1d95ed`) |
| **5N `4.3.0`** *(Pulled)* | `7,700,743 B` (`f1a3db279d97`) | `11,261,016 B` (`e4674dbc26c7`) | `3,188,128 B` / `6,627,468 B` (`Dec 13 2021`) | `31,457,280 B` (`c5b270346290`) |
| **5N `4.3.1`** *(Pulled)* | `7,700,743 B` (`31b036ec7387`) | `11,261,016 B` (`4fd19792df91`) | **`3,188,128 B` (`8ab352fcc5e7` — IDENTICAL to `4.3.0`)** | `31,457,280 B` (`0328e439d5f1`) |
| **5N2 `4.2.2`** *(Known Good)* | `7,696,141 B` (`e8b1005d4e88`) | `11,235,844 B` (`5f3914b8647f`) | `3,199,600 B` / `6,660,300 B` (`May 21 2019`) | `62,914,560 B` (`14e68ea06aca`) |
| **5N2 `4.3.0`** *(Pulled)* | `7,700,187 B` (`2d28939e0552`) | `11,262,284 B` (`6db69e5e7108`) | `3,188,312 B` / `6,627,468 B` (`Dec 13 2021`) | `62,914,560 B` (`1ac979ee4ef9`) |
| **5N2 `4.3.1`** *(Pulled)* | `7,700,187 B` (`8fd7a5a851f8`) | `11,262,284 B` (`8d3bc4789bb0`) | **`3,188,312 B` (`6348cf86be5e` — IDENTICAL to `4.3.0`)** | `62,914,560 B` (`bcbacd1e1e63`) |
| **B810n `4.2.2`** *(Known Good)* | `7,696,028 B` (`ee8698ce3835`) | `11,240,676 B` (`59ec81de71bb`) | `3,200,272 B` / `6,660,300 B` (`May 21 2019`) | `31,457,280 B` (`cc3a15978a6b`) |
| **B810n `4.3.0`** *(Pulled)* | `7,700,010 B` (`da0ee83fbaea`) | `11,278,244 B` (`2c11d25b24b0`) | `3,187,616 B` / `6,627,468 B` (`Dec 13 2021`) | `31,457,280 B` (`045379daccb6`) |
| **B810n `4.3.1`** *(Pulled)* | `7,700,010 B` (`11184880ad5d`) | `11,278,244 B` (`cff2da60d1de`) | **`3,187,616 B` (`fa1dc6dc3b1d` — IDENTICAL to `4.3.0`)** | `31,457,280 B` (`c3ae9a143913`) |

---

## 3. Exact Userland (`LXFS`) & Package Changes (`4.2.1` → `4.3.1`)

Extracted verbatim from `/build.properties` and `/etc/` inside `LXFS`:

| Component | `4.2.1` (`5N`) | `4.3.1` (`5N`) | Forensic Notes |
|---|---|---|---|
| `samba_version` | `4.4.16` | **`4.10.6`** | Fixes `CVE-2021-44142` (`vfs_fruit` OOB heap R/W); enables Time Machine over SMB (`avahi-timemachine.inc` with `adVF=0x83`) |
| `nasd_version` | `114093.10` | **`117399.9`** | Updated `nasd` daemon + new `05-mount_tmp`, `bootlog.inc`, `lxnethistory.sh` in `rcS`/`rcS.2` |
| `sharedb_version` / `userdb_version` | `1.1.1` | **`1.1.2`** | Share & user database schema/handler bump |
| `libdb_version` | `5.3.28` | `5.3.28` *(broken in `4.3.0`: `759,912 B` → fixed in `4.3.1`: `817,412 B`)* | Root cause of the `4.3.0` AFP mount regression! |
| `/etc/samba/smb.conf` | *(no limits)* | **`deadtime = 2`**, **`max smbd processes = 100`** | Added to cap `smbd` RAM consumption on 512 MiB Linux slice |
| `/sbin/mbgroups.sh` | *(absent)* | **Added** | Background `nice -n 19 ionice -c 3 cat /proc/fs/ext4/sda1/mb_groups > /dev/null` to pre-warm ext4 block-allocation bitmaps on boot |
| `/sbin/fifotail.sh` | *(absent)* | **Added** | Ring-buffer FIFO tail logger for `bootlog.inc` |
| `/etc/init.d/rcS` | `# /usr/local/sbin/dropbear.sh start &` | Comment removed, adds `set -o pipefail`, `05-mount_tmp`, `bootlog.inc` | Still ships `dropbear 2018.76` binary, disabled by default |
| `openssl_version` / `linux` / `dri_dnas` | `1.0.2h` / `3.2.96-3` / `20170725` | `1.0.2h` / `3.2.96-3` (`Dec 13 2021`, `-32,832 B`) / `20170725` | `dri_dnas` driver date (`20170725`) unchanged — **Issue #9 `dri_dnas` panic still present in `4.3.x`!** |

---

## 4. Exact BeyondRAID (`RTPI` `runesa.vxe`) & `VXI2` Changes (`4.2.1` → `4.3.0`)

Symbol-table comparison of unstripped `runesa.vxe` (`4.2.1` vs `4.3.0`) reveals **`+49` new symbols, `-19` removed symbols, and `80+` modified functions**:

- **Cluster Allocation & Free-Run Management:** Rewrote `ClusterManager::ClusterPool::ReallocateClusters`, `ReallocateClustersPT`, `DeallocateClusterRuns`, `CATManager::Validate` (`2,144 → 2,256 B`), `Defragmenter::RelocateClusterRuns` (`13,888 → 14,184 B`).
- **Write/Read Path & Repair:** Modified `ZoneManager::WriteRegionData` (`23,504 → 24,124 B`), `ZoneManager::ReadOriginalData` (`24,260 → 24,624 B`), `RegionManager::ReadRMMDn` (`5,628 → 6,452 B`), `LayoutManager::UpdateRepairData` (`908 → 1,332 B`), `XORWindow` (`1,928 → 2,068 B`).
- **BFC (mSATA Hot Data Cache) Hardening:** Added `BFC::ErrorManager::notifyError(StatusCode, const char*, int)`, `CantReturnMissOp`, `ModifyWithoutAllocatingOp`, `SlabAllocator::InitPool` specializations, and `HostLbaTracker::LockRangeMultiple` + `DeadlockWatchdog::Extend(bool)`.
- **New Console / Policy Features:** Added `LimitWriteRateCommand` (`LimitWriteRateCommandHandler`), `BitmapBlockUpdatesMonitor::PartitionsCheckForChange`, renamed `DiskManager::isDiskBlacklisted` → `isDiskProhibited`, and updated `VXI2` `bspHibernateRecordUpdate` (`1,408 → 1,740 B`), `j1Allocate` (`3,752 → 3,856 B`), `j1Init` (`480 → 548 B`), `j2Init` (`368 → 408 B`), and `pmuThermalConfig` (`636 → 680 B`).

---

## 5. Practical Guidance for Drobo 5N / 5N2 / B810n Owners

- **Why OpenDrobo builds on `4.2.1` (5N) / `4.2.2` (5N2):** `4.2.1`/`4.2.2` had 3+ years of stable field validation across thousands of units, never suffered the `4.3.0` `libdb-5.3.so` AFP corruption bug, and avoids the untested 2022 `ClusterPool` / `ReadRMMDn` / `nasd 117399.9` changes that Drobo abandoned upon bankruptcy.
- **If you are already running stock `4.3.1`:** Your disk pack (`Layout 2/18`) is 100% compatible with `4.2.1`/`4.2.2`-based OpenDrobo custom firmware (`*-ODP-CF-IMMORTAL_PMU*`) — and flashing `*-ODP-CF-*` additionally patches the MSP430 PMU to Immortal `v123/v124`, sinkholes dead `drobo.com` phone-home domains, and applies the Issue #9 `vm.dirty_ratio` / `nr_requests` stability tuning!
