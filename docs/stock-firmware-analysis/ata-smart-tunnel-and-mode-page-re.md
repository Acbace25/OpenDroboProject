# Hidden ATA SMART Tunnel Myth, Undocumented `DiskOp` (`0xE1`/`0xE2`) & Complete ESA Mode Page `0x3A` Matrix

> **Forensic Source:** Ghidra `12.2` C decompilation of unstripped macOS **`TrustedDataSCSIDriver.kext` (`3.5.0`, `122,688 B` x86\_64 Mach-O)** paired with unstripped **`runesa_5d_423.vxe`** (`Drobo 5D` FW `4.2.3`, `10,598` C++ symbols) and `5N` `/sbin/nasd`.
>
> **Community Credit:** Live-silicon validation of Mode Page `0x3A` Subpage `0x35` (`ESASlotInfo2`) on a real Drobo 5D FW `4.2.3` was first achieved by **`@ricotrevisan`** in [`rust/opendrobo-daemon/src/drobo5d_ro.rs`](../../rust/opendrobo-daemon/src/drobo5d_ro.rs) (PR #8). The Ghidra `12.2` decompilation below supplies the exact firmware-authoritative byte layout for every field in `0x35` — including a key discovery distinguishing byte `+0x09` (true SMART temperature in °C) from byte `+0x0B` (`RPM / 200`).

---

## Executive Summary

1. **The "Hidden ATA SMART Tunnel" is a myth.** `ataReadCommandMethod` (`0x4860`) and `ataWriteCommandMethod` (`0x4d60`) in `TrustedDataSCSIDriver.kext` do **not** pass raw ATA SMART commands to member drives. They implement Data Robotics' legacy **eSATA management transport (`ATASCSISession`)** for eSATA bridges (such as the Drobo S) that cannot pass SCSI `MODE SENSE(10)` (`0x5A`) or Vendor-Unique (`0xEA`) CDBs — tunneling ESA management frames inside standard 512-byte `WRITE(10)` (`0x2A`) and `READ(10)` (`0x28`) LBA mailbox transfers capped at `0x10000` (64 KiB / 128 sectors).
2. **`TrustedDataSCSIDriver.kext` explicitly blocks SCSI ATA Pass-Through (`0x85` / `0xA1`).** `CREATE_PASS_THROUGH_CDB` (`0x22d6`) enforces a hard 6-opcode allowlist (`0x12`, `0x28`, `0x2A`, `0x55`, `0x5A`, `0xEA`).
3. **Drobo 5D firmware (`runesa_5d_423.vxe`) has NO host-side raw ATA SMART passthrough.** `HAManager::vendorUnique` (`0x13b750`) only dispatches `CDB[1] == 0x10` (`systemOperation`) and `0x11` (`snapshotOperation`). Instead, VxWorks reads SMART internally in `DiskManager::GetDrivesInfo` (`0x68954`), extracting **4 attributes** (`0xC2` Temperature, `0x01` Raw Read Error Rate, `0x05` Reallocated Sectors, `0xC6` Offline Uncorrectable) and caching temperature (`+0x216`) + SSD wear life for **Mode Page `0x3A` Subpage `0x35` (`ESASlotInfo2`)**.
4. **Undocumented Secret Found (`HAManager::DiskOp @ 0x123f54`):** Sending `MODE SENSE(10)` Page `0x3A` Subpage **`0xE1`** or **`0xE2`** with `CDB[4] = slot (0..5)` invokes **`SlotPowerSwitch(slot, 1)`** (bay power ON) or **`SlotPowerSwitch(slot, 0)`** (bay power OFF), gated by `*(ham + 0x91c)`.
5. **Complete 24-Entry `HAManager::modeSense` (`0x13d5a8`) Table Mapped:** Every subpage (`0x01`–`0xE2`) is now documented below, and Subpage `0x35` (`ESASlotInfo2`) is implemented across both [`dashboard/web/drobo_das.py`](../../dashboard/web/drobo_das.py) and [`emulation/drobo_scsi_iscsi.py`](../../emulation/drobo_scsi_iscsi.py).

---

## 1. Decompiling `TrustedDataSCSIDriver.kext` (`3.5.0`): What `ataReadCommandMethod` Actually Does

Previous community speculation (including ReDrobo notes) wondered whether `TrustedDataSCSIDriver.kext`'s `ataReadCommandMethod` / `ataWriteCommandMethod` user-client entry points were an undocumented SMART command mailbox. Full Ghidra `12.2` decompilation of all 15 SCSI/ATA helper functions proves otherwise:

### 1.1 Exact Function & Transport Map (`TrustedDataSCSIDriver.kext`)

| Function | x86\_64 VA | SCSI Opcode(s) Emitted | Exact Role |
|---|---|---|---|
| `getESAModePage` / `GetModePage` | `0x0d3a` / `0x1184` | `0x5A` (`MODE SENSE(10)`) | Reads Mode Page `0x3A` subpages |
| `setESAModePage` / `SetModePage` | `0x1348` / `0x170c` | `0x55` (`MODE SELECT(10)`) | Writes Mode Page `0x3A` subpages |
| `vendorSpecificOut` / `CREATE_VSP_CDB` | `0x18b6` / `0x1abc` | `0xEA` (`CDB[1]=0x10`) | Sends Drobo `ESA_SYSOPID` data-out commands |
| `vendorSpecificIn` | `0x1d16` | `0xEA` (`CDB[1]=0x10`, `CDB[2]=0x80`) | Reads Drobo `ESA_SYSOPID` data-in replies |
| `vendorSpecificPassThroughOut` / `In` | `0x2084` / `0x24c0` | Allowlisted CDBs only | Pass-through guarded by `CREATE_PASS_THROUGH_CDB` |
| `CREATE_PASS_THROUGH_CDB` | `0x22d6` | 6-opcode bitmask check | **Blocks all ATA Pass-Through (`0x85`/`0xA1`)** |
| `ataWriteData` | `0x28c0` | `0x2A` (`WRITE(10)`) | Writes `len` bytes (`<= 0x10000`) to reserved LBA |
| `ataReadData` | `0x2ade` | `0x28` (`READ(10)`) | Reads `len` bytes (`<= 0x10000`) from reserved LBA |
| `ataReadCommandMethod` | `0x4860` | `0x2A` then `0x28` | Legacy eSATA `ATASCSISession` request→reply mailbox |
| `ataWriteCommandMethod` | `0x4d60` | `0x2A` then `0x28` | Legacy eSATA `ATASCSISession` write→status mailbox |

### 1.2 Exact `ATACmdMethodRequestStruct` & `ATACmdMethodResponseStruct` Layout

Recovered directly from `ataReadCommandMethod @ 0x4860` and `ataWriteCommandMethod @ 0x4d60`:

```c
// Input struct passed from DDService64d / ATASCSISession via IOConnectCallStructMethod:
struct ATACmdMethodRequest {
    uint32_t write_lba;      // +0x00: reserved mailbox LBA for WRITE(10) (0x2A)
    uint32_t _pad0;          // +0x04
    uint64_t write_buf;      // +0x08: user-space pointer to ESA command packet
    uint32_t write_len;      // +0x10: byte count (512B aligned, max 0x10000 = 64 KiB)
    uint32_t read_lba;       // +0x14: reserved mailbox LBA for READ(10) (0x28)
    uint64_t read_buf;       // +0x18: user-space pointer to ESA reply buffer
    uint32_t read_len;       // +0x20: byte count (512B aligned, max 0x10000 = 64 KiB)
};

// Output struct returned to user space:
struct ATACmdMethodResponse {
    uint32_t write_status;   // +0x00: IOReturn / SCSI status from ataWriteData
    uint32_t bytes_written;  // +0x04: actual bytes written via 0x2A
    uint32_t read_status;    // +0x08: IOReturn / SCSI status from ataReadData
    uint32_t bytes_read;     // +0x0C: actual bytes read via 0x28
};
```

Cross-referencing `/sbin/nasd` (which shares Data Robotics' common `ESASession` C++ transport library) confirms the class hierarchy:
- `10ESASession` → `11SCSISession` → `14ESASCSISession` (USB/TB/iSCSI direct SCSI), `14IOCSCSISession` (Linux `ioctl`), and **`14ATASCSISession`** (eSATA LBA-mailbox encapsulation for Drobo S eSATA controllers that strip vendor-unique SCSI opcodes).

### 1.3 Strict 6-Opcode Allowlist in `CREATE_PASS_THROUGH_CDB @ 0x22d6`

Ghidra reveals two 64-bit bitmasks that reject every SCSI opcode outside Data Robotics' exact 6-command set:

```c
// Low mask (opcodes 0x00..0x3F):  0x00000500_00040000 -> bits 0x12, 0x28, 0x2A
// High mask (opcodes 0x40..0xFF): bits 0x55, 0x5A, 0xEA
// Strictly permitted opcodes:
//   0x12  INQUIRY
//   0x28  READ(10)
//   0x2A  WRITE(10)
//   0x55  MODE SELECT(10)
//   0x5A  MODE SENSE(10)
//   0xEA  DROBO VENDOR UNIQUE
```

Any attempt to send SAT `ATA PASS-THROUGH(16)` (`0x85`) or `ATA PASS-THROUGH(12)` (`0xA1`) through `TrustedDataSCSIDriver.kext` is dropped at the kext boundary before ever reaching USB/Thunderbolt.

---

## 2. How Drobo 5D Firmware Actually Collects Drive SMART (`DiskManager::GetDrivesInfo @ 0x68954`)

Decompiling `runesa_5d_423.vxe` resolves both halves of the SMART question:

1. **`HAManager::vendorUnique @ 0x13b750`** inspects `CDB[1]` and ONLY dispatches:
   - `0x10` → `HAManager::systemOperation` (`ESA_SYSOPID` jump table at `0x121ed4`)
   - `0x11` → `HAManager::snapshotOperation`
   - Anything else returns `ILLEGAL REQUEST` (`0x05 / 0x20 / 0x00`). No raw ATA SMART pass-through exists in 5D firmware.
2. **`DiskManager::GetDrivesInfo(diskSmartInfo *out, bool force) @ 0x68954`** is how VxWorks itself polls every bay's SATA drive:
   - Calls `SetSMARTOps(slot, 1)` (ATA `SMART ENABLE OPERATIONS`, `0xB0 / 0xD8`),
   - Calls `ReadSMARTAttributes(slot, buf[512])` (ATA `SMART READ DATA`, `0xB0 / 0xD0`),
   - Calls `SetSMARTOps(slot, 0)` (re-disables/cleans up),
   - Loops over the standard 30 × 12-byte SMART attribute descriptors (`offset 2` to `offset 0x16A`) and extracts **only four attribute IDs**:

| SMART Attribute ID | Meaning | Firmware Action in `GetDrivesInfo` | Exposed to Host? |
|---|---|---|---|
| **`0xC2` (194)** | Temperature (°C) | Cached at `disk + 0x216` (read by `DiskManager::GetCachedTemperature`) | ✅ **Yes — Mode Page `0x3A` Subpage `0x35` byte `+0x09`** |
| **`0x01` (1)** | Raw Read Error Rate | Stored into `diskSmartInfo` struct (`out[slot]`) | Only via VxWorks `SmartStatus` console |
| **`0x05` (5)** | Reallocated Sectors Count | Stored into `diskSmartInfo` + feeds `ErrorPolicy` | Error counts in `0x35` (`+0x02..0x07`); raw via `SmartStatus` |
| **`0xC6` (198)** | Offline Uncorrectable | Stored into `diskSmartInfo` + feeds `ErrorPolicy` | Error counts in `0x35` (`+0x02..0x07`); raw via `SmartStatus` |

3. **SSD Wear Life (`DiskManager::GetDrivesLifeRemaining`):** Polls SMART wear-leveling / media-wearout indicators (`0..100`%, defaulting to `100` for HDDs or unsupported drives) and exposes the percentage directly in **Subpage `0x35` byte `+0x0A`**.

### Practical Summary: Getting Per-Drive Health Without Official Drobo Dashboard

| Firmware State | Best Method | Available Telemetry |
|---|---|---|
| **Stock 5D / 5D3 / Mini / 5C / 8D / B810i** | **SCSI `MODE SENSE(10)` Page `0x3A` Subpage `0x35`** (implemented in `dashboard/web/drobo_das.py` and `rust/opendrobo-daemon`) | Per-bay **real temperature (°C)**, **SSD life remaining (%)**, **spindle RPM**, **drive type** (`SATA/SAS HDD/SSD/mSATA`), **model**, **firmware rev**, **serial number**, **capacity**, **error count & error flags** — **100% read-only, zero LBA probing!** |
| **OpenDrobo Custom FW (`ODP-CF` + `EXTRAS`)** | VxWorks `SmartStatus` over `0xEA SysOp 0x0A` (5D) or LAN `TMCmd 51` / `vxsh SmartStatus` (5N/5N2) | Full SMART attribute readout (`0x01`, `0x05`, `0xC2`, `0xC6`) + live PMU temperatures & battery rail |

---

## 3. Undocumented Discovery: `HAManager::DiskOp @ 0x123f54` (Subpages `0xE1` & `0xE2`)

While mapping the complete ARM32 jump table of `HAManager::modeSense @ 0x13d5a8`, we discovered two previously undocumented vendor subpages at the top of the switch table:

| Subpage | `CDB[4]` | Gate | Firmware Call | Effect |
|---|---|---|---|---|
| **`0xE1`** | `slot` (`0..5`) | `*(ham + 0x91c) != 0` | `DiskManager::SlotPowerSwitch(slot, 1)` | Powers **ON** the specified drive bay |
| **`0xE2`** | `slot` (`0..5`) | `*(ham + 0x91c) != 0` | `DiskManager::SlotPowerSwitch(slot, 0)` | Powers **OFF** the specified drive bay |

> [!CAUTION]
> **Never issue Subpage `0xE1` or `0xE2` against a populated live array!** Powering off an active BeyondRAID drive bay mid-I/O simulates a sudden drive failure and triggers an immediate rebuild or pack loss if redundancy is exceeded. OpenDrobo tools intentionally omit `0xE1`/`0xE2` from automated probes.

---

## 4. Complete 24-Entry `HAManager::modeSense @ 0x13d5a8` Subpage Matrix

Extracted directly from the ARM32 switch table at `0x13d678` in `runesa_5d_423.vxe` (covering `subpage - 1` up to `0xE1`):

| Subpage | Case VA | Handler Symbol & VA | Payload Summary |
|---|---|---|---|
| **`0x01`** | `0x13dc08` | `HAManager::GetConfigInfo` (`0x122cf4`) | Max slots (`+4`), max LUNs (`+5`), max LUN bytes (`+6..13` u64 BE); also exposes internal `demomode` (`+0x10`), `scalefactor` (`+0x14`), `readonly` (`+0x18`) |
| **`0x02`** | `0x13dfd0` | `HAManager::GetCapacityInfo` (`0x123610`) | Protected free (`+4`), used (`+12`), total (`+20`), unallocated (`+28`) — all `u64 BE` |
| **`0x03`** | `0x13e0c0` | `HAManager::GetSlotInfo` (`0x126f30`) | Legacy 72 B/slot records (slot, physical cap, LED/status, 32 B make, 16 B rev — no serial/temp) |
| **`0x04`** | `0x13dee8` | `HAManager::GetLunInfo` (`0x1269b4`) | Thin-provisioned SCSI LUN table & capacities |
| **`0x05`** | `0x13e104` | `HAManager::GetSystemInfo` (`0x124e30`) | Clock epoch (`+4` u32 BE), GMT offset mins (`+8` i16 BE), Drobo name (`+10..41`) |
| **`0x06`** | `0x13e07c` | `HAManager::GetProtocolVersion` (`0x123d78`) | ESA protocol major/minor revision |
| **`0x07`** | `0x13e148` | `HAManager::GetLunInfo2` (`0x12562c`) | Extended LUN info: partition count + filesystem bitmask (`0x00`=FAT32, `0x01`=Unformatted, `0x02`=NTFS, `0x03`=Apple CoreStorage, `0x04`=HFS+, `0x08`=ext2/3/4, `0x20`=Unused, `0x40`=Multi/Unknown) |
| **`0x08`** | `0x13dc4c` | `HAManager::GetFirmwareInfo` (`0x1250ac`) | Major/minor/build (`+4..7`), build date (`+0x0A`), arch (`+0x2A`), version string (`+0x3A`), feature bitmask (`+0xBE` u32 BE) |
| **`0x09`** | `0x13dc90` | `HAManager::GetStatusInfo` (`0x1279d4`) | Overall health `status_bits` (`+4` u32 BE) & `relayout_count` (`+12` u32 BE) |
| **`0x11`** | `0x13dcd4` | `HAManager::GetDiskPackInfo` (`0x1350f4`) | BeyondRAID disk pack GUID, layout major/minor & redundancy metadata |
| **`0x15`** | `0x13dd18` | `HAManager::GetLunIdentity` (`0x123284`) | Per-LUN NAA / WWN identity descriptors |
| **`0x30`** | `0x13dd5c` | `HAManager::GetOptions` (`0x124a5c`) | Legacy options bitfield (DDR, disk spindown) |
| **`0x31`** | `0x13dda0` | `HAManager::GetOptions2` (`0x124458`) | Extended options: flags byte `+0x0B` (`bit 0`=DDR, `bit 1`=Disk idle spindown, `bit 2`=Manual Volume Mgmt, `bit 3`=Static IP, `bit 4`=Admin account) + spindown delay mins (`+0x0C..0x0D`) |
| **`0x33`** | `0x13dde4` | `HAManager::GetSysStatus` (`0x126590`) | Live chassis uptime in seconds (`+8` u32 BE) & backplane temperature °C (`+12` u32 BE) |
| **`0x34`** | `0x13de28` | `HAManager::GetSysPerformance` (`0x128468`) | Live read/write IOPS & throughput telemetry |
| **`0x35`** | `0x13de6c` | **`HAManager::GetSlotInfo2` (`0x13bed0`)** | **Full 108 B/slot extended drive & mSATA telemetry (spec below!)** |
| **`0x36`–`0x3A`, `0x82`** | `0x13deb0`–`0x13dfb4` | Inline / stub cases | Model-dependent trace/battery/diagnostic hooks (`0x3A` = battery status on supported builds) |
| **`0xE1` / `0xE2`** | `0x13da40` | `HAManager::DiskOp` (`0x123f54`) | Undocumented per-bay `SlotPowerSwitch(slot, 1/0)` (lab-gated) |

---

## 5. Exact Byte Specification of Subpage `0x35` (`ESASlotInfo2`)

Byte-verified line-by-line from `HAManager::GetSlotInfo2 @ 0x13bed0` (`runesa_5d_423.vxe`):

### 5.1 12-Byte Subpage Header

| Offset | Type | Value on 5D `4.2.3` | Meaning |
|---|---|---|---|
| `+0x00` | `u8` | `0x7A` | Mode Page `0x3A` with SPF bit (`0x40`) set |
| `+0x01` | `u8` | `0x35` | Subpage code `0x35` (`ESASlotInfo2`) |
| `+0x02..0x03` | `u16 BE` | `0x0290` (`656`) | SCSI page payload length (`8 + slot_count * 108`) |
| `+0x04..0x05` | `u16 LE` | `0x0294` (`660`) | Internal struct total size (`4 + payload_len`) |
| `+0x06` | `u8` | `0x01` | Struct format version (`1`) |
| `+0x07` | `u8` | `0x00` | Reserved |
| `+0x08` | `u8` | `0x06` | `slot_count` (`6` on 5D: Bays 0–4 + Slot 5 mSATA!) |
| `+0x09` | `u8` | `0x6C` (`108`) | Per-slot record stride in bytes (`0x6C`) |
| `+0x0A..0x0B` | `u16` | `0x0000` | Reserved |

### 5.2 108-Byte (`0x6C`) Per-Slot Record (`offset = 12 + slot * 108`)

Notice that `GetSlotInfo2` builds multi-byte integers in host little-endian and then explicitly byte-swaps `+0x02..0x03`, `+0x04..0x07`, `+0x5C..0x63`, and `+0x64..0x6B` to **big-endian** right before returning (`0x13ca50`–`0x13cb40`):

| Record Offset | Size | Type | Firmware Source | Meaning |
|---|---|---|---|---|
| `+0x00` (`0`) | 1 B | `u8` | Loop index `0..slot_count-1` | Physical slot number (`0..4` = HDD bays, `5` = mSATA) |
| `+0x01` (`1`) | 1 B | `u8` | `SystemPolicy::GetSlotLEDColors` | LED/status code (`bit 7 = 0x80` set when empty/expunged) |
| `+0x02` (`2`) | 2 B | `u16 BE` | `ErrorPolicy::GetErrorCount` | Total recorded drive error count |
| `+0x04` (`4`) | 4 B | `u32 BE` | `ErrorPolicy` + `rtpGetSlotType` | Flags: `0x01`=block err, `0x02`=timeout/start err, `0x03`=failed, `0x10`=data bay, `0x20`=cache/fast tier (`0x30` combined; `0x10` cleared for dedicated mSATA), `0x80000000`=expunged |
| `+0x08` (`8`) | 1 B | `u8` | `rtpGetSlotType` + model check | Drive type: `0`=SATA HDD, `1`=SAS HDD, `2`=SATA SSD, `3`=SAS SSD, `4`=mSATA Cache |
| **`+0x09` (`9`)** | **1 B** | **`u8`** | **`DiskManager::GetCachedTemperature`** | **True SMART Attribute `0xC2` drive temperature in °C** |
| **`+0x0A` (`10`)** | **1 B** | **`u8`** | **`DiskManager::GetDrivesLifeRemaining`** | **SSD life remaining (`0..100`%; `100` for HDDs / unsupported)** |
| **`+0x0B` (`11`)** | **1 B** | **`u8`** | **`(rpm * 0x51EB851F) >> 38`** | **Spindle RPM divided by 200 (`0`=unknown, `1`=SSD, `27`=5400 RPM, `29`=5900 RPM, `36`=7200 RPM, `50`=10k, `75`=15k)** |
| `+0x0C` (`12`) | 44 B | `char[44]` | `DiskIdentifier::GetModelString` | NUL-terminated drive model string |
| `+0x38` (`56`) | 12 B | `char[12]` | `DiskIdentifier::GetRevisionString` | NUL-terminated drive firmware revision |
| `+0x44` (`68`) | 24 B | `char[24]` | `DiskIdentifier::GetSerialNumString` | NUL-terminated drive serial number |
| `+0x5C` (`92`) | 8 B | `u64 BE` | `DiskManager::GetDriveCapacity << 9` | Physical drive capacity in bytes |
| `+0x64` (`100`) | 8 B | `u64 BE` | Zeroed | Reserved |

> [!TIP]
> **Subtle Real-World Discovery (`+0x09` vs `+0x0B`):**
> Because `7200 / 200 = 36` (`0x24`) and `5400 / 200 = 27` (`0x1B`), byte `+0x0B` (`rpm_code`) looks uncannily like a realistic drive temperature in °C (`27°C` or `36°C`) when inspecting raw hex dumps! Decompiling `GetSlotInfo2` proves that the compiler emitted fixed-point division by `200` (`0x51EB851F >> 38`) into `rec[0x0B]`, while `DiskManager::GetCachedTemperature(slot)` is written directly into `rec[0x09]`. Both `dashboard/web/drobo_das.py` (`parse_slots_35`) and `emulation/drobo_scsi_iscsi.py` now implement the exact firmware layout.
