# Ghidra 12.2 Full C Decompilation Dossier

> **Method:** Headless C decompilation via Ghidra `12.2` (`ARM:LE:32:v8` & `x86:LE:32:default`) across shipped DroboShare, Drobo Dashboard, and Drobo 5D VxWorks RTP binaries. Every function address, struct offset, constant, and control-flow branch below is verified directly against Ghidra C pseudocode and binary literal pools.

---

## 1. DroboShare `sledd` (`v1.1.2`, ARM32 ELF)

Source binary: `/usr/local/sledd` unpacked from official `DroboShare_Firmware_1.1.2.tds` (ARMv5TE little-endian, unstripped C++).

### 1.1 USB Drobo Detection Pipeline (`isESA` → `buildESAID` → `enumESAs`)

1. **`PNPManager::isESA(char const*)` @ `0x000557d8`**
   - Reads `/sys/block/<sdX>/device/vendor` (16 bytes) and returns `1` if `strstr()` matches any of:
     - `"TRUSTED"`, `"trusted"`, `"DROBO"`, `"drobo"`
   - **Compatibility result:** Modern Drobo DAS units (Drobo 5D, 5Dt, 5C, 5D3, Mini, Gen3, S) all report SCSI INQUIRY vendor `"DROBO   "`, so `isESA()` **passes natively with zero patch required**.

2. **`PNPManager::buildESAID(char const*)` @ `0x00055e2c`**
   - Resolves `/sys/block/<sdX>/device` via `readlink()` and walks up the `/sys/devices/...` USB tree reading `idVendor` and `idProduct`:
     ```c
     if (strcmp(idVendor, "19b9") == 0 &&
        (strcmp(idProduct, "0000") == 0 || strcmp(idProduct, "4d10") == 0)) {
         // Read 12 bytes from sysfs `serial` (requires read() == 12)
         // Format ESAID: "netesa#<serial>&<lun>#<dev>"
     }
     ```
   - **C-Verification of OpenDrobo's 4-Byte Universal DAS Patch (`tools/tds_pack.py`):**
     - `0x000563e0`: `1a000065` (`BNE`) — enforces `idVendor == "19b9"` (kept intact so non-Drobo USB drives are never misidentified).
     - `0x00056410` (**ELF file offset `0x4e410`**): `1a000059` (`BNE`) — rejects any `idProduct` other than `"0000"` or `"4d10"`.
     - Replacing the single word at `0x4e410` with `e1a00000` (`NOP`) lets **every Data Robotics (`19b9:*`) USB Drobo** (Gen1/Gen2 `4d10`, S/Mini/Gen3 `4d11`, 5D/5C/5Dt/5D3 `4d20`) proceed directly into serial extraction and `netesa#...` registration.
   - **Serial length check:** `read(fd, buf, 12) == 12` — Drobo 5D serials (`DRB...` / `TDA...`, 12–15 ASCII chars) satisfy `== 12` cleanly.

3. **`PNPManager::enumESAs()` @ `0x00056acc`**
   - Queries `ESASCSISession::getFirmwareInfo()` and checks `(fw_major > 1 || fw_minor > 0xb6)` before scheduling share mounting. Drobo 5D firmware `4.2.3` (`fw_major == 4 > 1`) passes cleanly.
   - Enforces a **maximum of 2 distinct attached Drobo units** (`map.size() < 2`), matching the DroboShare's two rear USB 2.0 host ports.

### 1.2 Partition Selection & Mounting (`findPartitionPath` → `mountPartition` → `addAndMountExistingShare`)

1. **`LinuxSupportThread::findPartitionPath(LinuxSupportShareInfo&)` @ `0x00073f0c`**
   - Enumerates `/sys/block/<sdX>/` entries of length `4` or `5` matching the block device prefix (`sda1`, `sda2`, ..., `sda15`).
   - Reads `/sys/block/<sdX>/<part>/size` (up to 15 ASCII digits) and parses it via 64-bit `convertToUnsignedLongLong()`.
   - **Exact partition threshold (C-verified):**
     ```c
     if (((uint64_t)sectors >> 32) != 0 || (uint32_t)sectors > 1999999999U) {
         // Select this partition as the main data volume!
     }
     ```
   - `2,000,000,000` 512-byte sectors ≈ **1.024 TB**. Because a GPT-formatted Drobo 5D LUN places a tiny 16–128 MiB Microsoft Reserved Partition at `sda1` and the 64 TiB NTFS data partition at `sda2` (`high32 = 0x20 != 0`), **`sledd` automatically skips `sda1` and selects `sda2`**.

2. **`LinuxSupportThread::mountPartition(LinuxSupportShareInfo&)` @ `0x00074b8c`**
   - Detects filesystem type via `/sbin/vol_id -t <dev>`. Accepted values: `ext3`, `vfat`, `hfsplus`, `ntfs` (note: `ext4` is **not** supported by DroboShare's Linux `2.6.12.6-arm1` kernel).
   - Runs `/usr/local/tune_iosched.sh <dev>` and reads volume label via `/sbin/vol_id -l <dev>`.
   - Creates `/mnt/DroboShares/<label>` (`chmod 777`) and runs `/bin/mount`:
     - `ext3`: `-o noatime,nodiratime`
     - `vfat`: `-t vfat -o codepage=850,umask=0,noatime,nodiratime`
     - `hfsplus` / `ntfs`: `-o umask=0,noatime,nodiratime` (NTFS handled by Paragon `ufsd.ko`)
   - **Critical Read-Only Auto-Unmount Quirk:** Immediately after `mount` succeeds, `sledd` calls `isMountReadOnly()`. If the volume mounted read-only (most commonly caused by a **dirty NTFS flag** after Windows Fast Startup or an unclean power cut, or a dirty HFS+ journal), `sledd` logs `"mounted partition %s found read only using mount"`, **immediately unmounts the volume**, removes the mount point, and refuses to publish the SMB share. Always run a clean eject / `chkdsk` on Windows before moving a 5D NTFS pack onto DroboShare!

3. **`LinuxSupportThread::addAndMountExistingShare(...)` @ `0x000758ac`**
   - Calls `findPartitionPath()` → `mountPartition()`, checks `time(NULL) <= 0x458c7180` (2006-12-22 — warns if RTC is unset), registers the Samba share via `SambaInterface::addShare()`, and if DroboApps are enabled invokes `/etc/init.d/droboapps` for the mounted volume.

### 1.3 OTA Flash & Wire Protocol (`flashKernelFile`, `flashFSFile`, `AuthenticateHost`, `GetAllDiags`)

- **`SledUpgrade::flashKernelFile()` @ `0x0000fdac`**: Executes `/bin/dd if=<uImage> of=/dev/mtdblock0 bs=128k count=16` (2 MiB kernel NOR partition).
- **`SledUpgrade::flashFSFile()` @ `0x00010120`**: Executes `/bin/tar -xvzf <rootfs.tgz> -C /` onto live JFFS2 `/dev/mtdblock1` (~12.75 MiB). Writing ~8.2 MiB of rootfs files + erasing/writing 16 MiB parallel NOR flash routinely takes **120–140 seconds** before reboot, which is why `tools/droboshare_client.py` uses a 240-second post-upload timeout.
- **`SledCommandThread::AuthenticateHost()` @ `0x00015ebc` & `SledConfigureInterface::checkUserAuthentication()` @ `0x00030914`**:
  - When admin password authentication is enabled (`*(this + 0x48) == 1`), `sledd` sends `DRINETTM` opcode `0x84` (`flags=0x08`, `0x82` bytes: `[0x01, 0x01]` + 128 random bytes from `/dev/urandom`).
  - Client responds with `DRINETTM` `flags=0x01`, `0x21` bytes (`[status_byte]` + 32-byte ASCII hex MD5 digest).
  - `sledd` computes `MD5(username || password || 128_byte_challenge)` by writing the concatenation to a temp file, invoking `md5sum`, comparing 32 uppercase hex characters (`toupper`), zero-wiping the temp file, and unlinking it.
- **`SledCommandThread::GetAllDiags()` @ `0x00014a1c`**: Runs `UploadDiagnostics`, reads the diagnostic file list plus directory entries, and streams each file over `DRINETTM` opcode `0x83` (`flags=0x01`) packets.

---

## 2. DroboShare Kernel (`vmlinux.bin`) & Paragon NTFS (`ufsd.ko`, ARM32)

Source binaries: Kernel `2.6.12.6-arm1` (`uImage`, built `2008-10-30` on `apache@asimov.trusteddata.com` with CodeSourcery ARM `gcc 3.4.4`) and `/lib/modules/2.6.12.6-arm1/kernel/fs/ufsd/ufsd.ko` (`vermagic = 2.6.12.6-arm1 ARMv5 gcc-3.4`) from DroboShare `v1.1.2`.

### 2.1 Kernel Large-Disk & GPT Verification (`vmlinux.bin` — Verified via REA `inspect_kernel_build_config`)
- **GPT (`CONFIG_EFI_PARTITION=y`):** Verified directly from embedded `IKCFG_ST` gzip `.config` (`732` options)!
- **Large Block Devices (`CONFIG_LBD=y`, > 2 TiB):** Verified directly from embedded `.config` + `"READ CAPACITY(16)"`!
- **Built-in filesystems:** `ext3`, `hfsplus` (`CONFIG_HFSPLUS_FS=y`), `vfat` (no `ext4`, no `CONFIG_FUSE_FS`).

### 2.2 Paragon `ufsd.ko` 64-Bit Volume & 32-Bit Cluster Limits
- **`UFSD_BdGetNumberOfBlocks()` @ `0x00010d1c`**: Reads full **64-bit** block device `i_size` (`*(inode + 0x40..0x47)`) and shifts right by `s_blocksize_bits` — supports block devices larger than 2 TiB.
- **`ufsd_read_super2()` @ `0x00013d70`**: Calls `UFSDAPI_VolumeMount()` (`0x000147f4`) and `UFSDAPI_QueryVolumeInfo()`, clamping `sb->s_maxbytes` cleanly to the kernel 64-bit LFS limit.
- **`ufsd_statfs()` @ `0x000135c0`**:
  ```c
  param_2[2] = f_blocks_lo;  param_2[3] = 0; // high32 zeroed!
  param_2[4] = f_bfree_lo;   param_2[5] = 0; // high32 zeroed!
  param_2[6] = f_bavail_lo;  param_2[7] = 0; // high32 zeroed!
  ```
- **Cluster-index architecture (`UFSD::CRunMapperT<uint32_t>`, `UFSD::CBitmapWnd`):**
  - Paragon's 2008 `ufsd.ko` tracks NTFS clusters with **32-bit unsigned integers (`uint32_t`, max `2^32 - 1` clusters)**.
  - For a **Drobo 5D 64 TiB thin-provisioned NTFS LUN**: Windows formats 64 TiB NTFS volumes with **16 KiB** (`2^32` clusters — right on the 32-bit boundary) or **64 KiB** (`1,073,741,824 = 0x40000000` clusters — fits comfortably inside `uint32_t`). However, `ufsd_statfs()` truncates `f_blocks`/`f_bfree` to 32-bit `uint32_t` counts, so reported free/total space over SMB may wrap or show 32-bit cluster counts while normal file read/write works.

---

## 3. Official Drobo Dashboard `DDService.exe` (x86 PE)

Source binary: Official Windows Drobo Dashboard `DDService.exe` (32-bit x86 MSVC PE).

### 3.1 Complete C-Verified 64-Bit Drobo Status Bitmask (`FUN_00540bf0` @ `0x00540bf0`)

`FUN_00540bf0(out_str, status_lo32, status_hi32)` maps every single-bit 64-bit BeyondRAID status code to its official wide-string name:

| Bit (64-bit) | Low32 (`param_2`) | High32 (`param_3`) | Official `DDService.exe` Name |
|---:|---:|---:|---|
| 1 | `0x00000002` | `0x00000000` | `RedThresholdExceeded` |
| 2 | `0x00000004` | `0x00000000` | `YellowThresholdExceeded` |
| 4 | `0x00000010` | `0x00000000` | `BadDisk` |
| 5 | `0x00000020` | `0x00000000` | `TooManyMissingDisks` |
| 6 | `0x00000040` | `0x00000000` | `NoRedundancy` |
| 11 | `0x00000800` | `0x00000000` | `MismatchedDisks` |
| 20 | `0x00100000` | `0x00000000` | `PowerSupplyFailure` |
| 21 | `0x00200000` | `0x00000000` | `FanPartialFailure` |
| 22 | `0x00400000` | `0x00000000` | `FanFailure` |
| 23 | `0x00800000` | `0x00000000` | `FanMissing` |
| 25 | `0x02000000` | `0x00000000` | `HybridTieringState` |
| **32** | `0x00000000` | `0x00000001` | **`StatusDroboShareAlert`** |
| 33 | `0x00000000` | `0x00000002` | `StatusDriveAdded` |
| 34 | `0x00000000` | `0x00000004` | `StatusDriveRemoved` |
| **35** | `0x00000000` | `0x00000008` | **`StatusDDRUpdated`** *(DroboDR)* |
| 36 | `0x00000000` | `0x00000010` | `StatusLunUsageOverLimit` |
| 37 | `0x00000000` | `0x00000020` | `StatusLunUsageAllOverLimit` |
| 38 | `0x00000000` | `0x00000040` | `TargetLoginBits` |
| 39 | `0x00000000` | `0x00000080` | `StatusRelayoutComplete` |
| 41 | `0x00000000` | `0x00000200` | `Status3SSDAndHDDRequired` |

### 3.2 Proof of Why Official Dashboard 3.x Dropped DroboShare & Hardcoded Update Host
- `DDService.exe` still retains 5 localized strings for `"DroboShare cannot recognize the attached Drobo because it has an older version of Drobo Firmware"` (`0x00600828`, `0x00654548`, `0x00675f58`, `0x006995e8`, `0x006c17f8`) and bit 32 `StatusDroboShareAlert`, left over from Dashboard 1.x — but the binary `DRINETTM` UDP `5002` / TCP `5000`/`5001` Sled transport was removed. That is why **OpenDrobo Web Dashboard + `tools/droboshare_client.py`** is required to manage and OTA-flash DroboShare on modern OSes.
- Four static C++ CRT initializers (`FUN_0058b390`, `FUN_0058d920`, `FUN_0058ddf0`, `FUN_0058e290`) unconditionally register `"updates.drobo.com"` at service startup.

---

## 4. Drobo 5D `runesa.vxe` (`v4.2.3`, ARM32 VxWorks RTP)

Source binary: Unstripped ARM32 VxWorks Real-Time Process `runesa.vxe` (7,146 function symbols) from Drobo 5D `4.2.3`.

1. **`DiskPackManager::understandLayout() const` @ `0x00095e7c`**
   - Reads the 32-bit packed disk-pack layout version `(major << 16) | minor` from `*(this + 0xec)`.
   - Exact stock whitelist on Drobo 5D `4.2.3` (Major `0` = DAS only):
     ```c
     bool ok = (v == 0x17 || v == 0x1a || v == 0x1b || v == 0x1e ||
                v == 0x1f || v == 0x20 || v == 0x21 || v == 0x22 || v == 0x24);
     // Decimal: 0/23, 0/26, 0/27, 0/30, 0/31, 0/32, 0/33, 0/34, 0/36
     ```
   - On rejection (`ok == false`), it logs `UserEventLogManager::PostEvent(0xe3, ...)` ("Incompatible disk pack layout") and sets `*(this + 0x248) = 2` (solid red drive bays). This C-verifies OpenDrobo's `SUPERCOMPATIBLE` patch across 5D, 5N, and 5N2.

2. **`InLabMode()` @ `0x002ea82c`**
   - Invokes custom VxWorks kernel syscall **`0x1a52`** once (`syscall(&val, 0,0,0,0,0,0,0, 0x1a52)`) and caches the boolean result in static globals (`piRam002ea8e4` / `piRam002ea8e8`).

3. **`setWatermarksCommandHandler(int, char**, std::ostream&)` @ `0x000d5b1c`**
   - Parses two integers `<yellow> <red>` in **basis points (`0..9999` = `0.00%..99.99%`)**, validates `yellow < red < 10000`, and writes them directly into `DiskUtilizationDaemon::GetInstance()`:
     - `*(dud + 0x204) = red_bps`
     - `*(dud + 0x208) = yellow_bps`
   - Confirms capacity warning/throttling watermarks can be inspected and adjusted live on `vxsh`-enabled firmware (`setWatermarks 8500 9500`).

4. **`scrubZoneCommandHandler(int, char**, std::ostream&)` @ `0x00582478`**
   - Creates `BgSched::BackgroundProcess(bgp_id = 9)`, joins `MLFQueue::TaskGroup`, elevates priority via `vxworks_code_path_priority_start()`, and invokes `ZoneManager::GetInstance()->ScrubZone(&zone_id, &bg_proc, &errors)` — confirming on-demand per-zone BeyondRAID scrub/self-healing via `vxsh` (`scrubZone <zone_id>`).

5. **`AbubContainer::RemapAbub()` @ `0x0032b17c` & `FilesystemManager::RemapPartition()` @ `0x0010fbd4`**
   - Both hash tables pack their 32-bit lookup key as `(lun_id << 16) | partition_id`, re-hashing and moving the live `Abub*` / `VolParserBase*` entry atomically under `LockObject::ExclusiveLockInstance`.

---

## See Also
- [DroboShare Reverse Engineering](../../devices/droboshare/reverse-engineering.md)
- [Cross-Chassis Migration Charts & Universal Recovery Study](../beyondraid/cross-chassis-and-migration.md)
- [Drobo & BeyondRAID Firmware Features, Self-Healing & Quirks](../beyondraid/features-and-quirks.md)
- [Stock Firmware Telemetry & Network Analysis](../stock-firmware-analysis/README.md)
