# Drobo B800fs / ProFS (`nasd-fugi` `2.1.8`) & Drobo FS (`nasd` `1.2.7`) — Complete Binary `DRINETTM` Protocol & Command Dispatch RE

Byte-verified ARM32 disassembly of `/usr/bin/nasd-fugi` (`1,733,356 B`, stripped ARMv5TE ELF extracted from stock Drobo B800fs `2.1.8` `LXFS`) and `/usr/bin/nasd` (`1,642,844 B`, Drobo FS `1.2.7`), explaining the **hybrid management protocol** bridging legacy DroboShare (`v1.1.2`) and modern Drobo 5N/5N2 (`4.2.x`).

---

## 1. The Hybrid Wire Architecture (`TCP 5000` XML + `TCP 5001` Binary!)

| Transport / Port | DroboShare (`v1.1.2` `sledd`) | **Drobo FS (`1.2.7`) & B800fs (`2.1.8` `nasd-fugi`)** | Modern 5N / 5N2 / B810n (`4.2.x` `nasd`) |
|---|---|---|---|
| **UDP `5002` Discovery** | Binary `_NetClientInfo` (`flags=0x03`) | Standard `DRINETTM` discovery | Standard `DRINETTM` discovery |
| **TCP `5000` Notify Stream** | Binary `0x1D73 B` `ESAINFO` struct | **Modern `<ESATMUpdate>` XML** *(omits `<mModel>`!)* | Modern `<ESATMUpdate>` XML (includes `<mModel>`) |
| **TCP `5001` Login (`0x07`)** | 220 B `DRICMDSIG` + `esaid` → `0x87` | **220 B `DRICMDSIG` + `esaid` → `0x87`** | 220 B `DRICMDSIG` + `esaid` → `0x87` |
| **TCP `5001` Commands** | Binary `0x03`/`0x04` (`SledCommandThread`) | **Binary `0x03` (33 ops) & `0x04` (3 ops) — ZERO `<TMCmd>` XML (`0x0A`)!** | XML `<TMCmd><CmdID>..</CmdID>` (`msg_type=0x0A` → `0x8A`) |

> **Why Modern 5N XML Commands Time Out on B800fs:** `nasd-fugi` (`SledCommandThread::HandleTimeoutEvent` @ `0x00041C40`) strictly branches on `msg_type == 0x03`, `0x04`, `0x08`, or `0x09` — it completely ignores modern `msg_type == 0x0A` (`<TMCmd>`) XML packets! OpenDrobo Web Dashboard (`dashboard/web/opendrobo_web.py` + `tools/drobo5n-leds/drobo5n_leds.py`) automatically detects B800fs & Drobo FS and speaks native binary `0x03` / `0x04`.

---

## 2. Complete 36-Opcode Binary Command Table (`nasd-fugi` `2.1.8`)

### A. 16-Byte `DRINETTM` Framing
```
Bytes 0..7   : "DRINETTM" (8 B ASCII)
Byte  8      : msg_type (0x03 = ESA/NAS Command, 0x04 = Sled/System Command, 0x07 = Login;
                         replies set bit 7 -> 0x83, 0x84, 0x87)
Byte  9      : version  (0x01)
Byte 10      : status   (0x00 = OK, 0x01 = Error)
Byte 11      : pad      (0x00)
Bytes 12..15 : uint32_be(payload_len)
```

### B. `msg_type = 0x03` — All 33 Active Opcodes (Jump Table @ VA `0x00041D08`, `cmp r3, #0x38`)

| Opcode | Dec | Handler VA | Verified Function / Callee | Request Payload Format |
|---:|---:|---|---|---|
| **`0x00`** | `0` | `0x41DEC` | **Blink Identify** (`0xD40D8` → `ESADevice` vtable `+0x64`) | `[0x00]` + NUL-terminated `esaid` |
| **`0x03`** | `3` | `0x43FD4` | **Firmware Update** (`/dev/shm/firmware.tdf`, `0x40404`) | `[0x03]` + upgrade stream |
| **`0x04`** | `4` | `0x42C84` | **Standby / Spin Down** (`0xDAB68` → `ESATransportManager::standDownESA`) | `[0x04]` + NUL-terminated `esaid` |
| **`0x09`** | `9` | `0x443F4` | **Collect Diagnostics** (`/dev/shm/diags`, `0x3F248`) | `[0x09]` |
| **`0x16`** | `22` | `0x44710` | **Reset / Clear Disks** | `[0x16]` |
| **`0x17`** | `23` | `0x41E88` | **`SetNASConfig`** (`DNASConfig::DNASSetAllConfig` @ `0x6A830`) | `[0x17]` + XML payload |
| **`0x18`** | `24` | `0x42398` | **`GetNASNetworkConfig`** (`bond0`/`eth0`/`eth1` XML @ `0x5ABE0`) | `[0x18]` (1 B) → XML in `0x83` reply |
| **`0x19`** | `25` | `0x42200` | **`GetNASSharesConfig`** (Shares XML @ `0x5B3C4`) | `[0x19]` (1 B) → XML in `0x83` reply |
| **`0x1A`** | `26` | `0x42530` | **`GetNASEmailConfig`** (Email Alerts XML @ `0x66428`) | `[0x1A]` (1 B) → XML in `0x83` reply |
| **`0x20`** | `32` | `0x42068` | **`GetNASAdminConfig`** (Admin XML @ `0x52684`) | `[0x20]` (1 B) → XML in `0x83` reply |
| **`0x21`** | `33` | `0x42AEC` | **`GetNASAppsConfig`** (DroboApps XML @ `0x4FC74`) | `[0x21]` (1 B) → XML in `0x83` reply |
| **`0x22`** | `34` | `0x42D34` | **Safe Shutdown (Power Off)** (`0xDA980` → `hsapi: Got shutdown command` → `shutdownESA`) | `[0x22]` + NUL-terminated `esaid` |
| **`0x23`** | `35` | `0x42DE4` | **Safe Restart / Reboot** (`0xD4210` → `ESADevice::restartESA` vtable `+0x54` @ `0xA2570`) | `[0x23]` + NUL-terminated `esaid` |
| **`0x25`** | `37` | `0x43C00` | **Set Device Option / Threshold** (`0xD4990`) | `[0x25]` + `200 B` `esaid` + args |
| **`0x26`** | `38` | `0x43024` | **`SetDimLevel`** (`len >= 202`, `0xD4990`) | `[0x26]` + `200 B` `esaid` + `u16_be(level)` |
| **`0x27`** | `39` | `0x42E80` | **`GetDimLevel`** (`0xD4990`) | `[0x27]` + `200 B` `esaid` |
| **`0x28`** | `40` | `0x43318` | **Set ESA Option (`u64`)** (`0xD4358` → vtable `+0x4C`) | `[0x28]` + `esaid` + `u64` |
| **`0x29`** | `41` | `0x4311C` | **`GetDeviceConfigInfo`** (`0xD3F2C` → vtable `+0xA0`) | `[0x29]` + `esaid` |
| **`0x2A`** | `42` | `0x43260` | **Set Device Config Info** (`0xD3E8C` → vtable `+0xA4`) | `[0x2A]` + `esaid` + config |
| **`0x2B`** | `43` | `0x44408` | **`RunESACommand`** (`HSAPI::RunEsaCommand` @ `0xD65B0`, `len >= 204`) | `[0x2B]` + `200 B` `esaid` + `u32_be(n)` + ASCII cmd |
| **`0x2C`** | `44` | `0x44724` | **`RepairFS`** (`NetTMCmds::RepairFS`) | `[0x2C]` |
| **`0x2D`** | `45` | `0x43E78` | **`GetDemoMode`** (`HSAPI::GetDemoMode` @ `0xD66A4`) | `[0x2D]` + `esaid` |
| **`0x2E`** | `46` | `0x43C94` | **`SetFlashConfig`** (`0xD4990`) | `[0x2E]` + `200 B` `esaid` + flash cfg |
| **`0x2F`** | `47` | `0x427B4` | **`SendTestEmail`** (`DNASGetTestEmailConfig` @ `0x6611C`) | `[0x2F]` |
| **`0x30`** | `48` | `0x43434` | **`GetDroboSyncSettings`** (`GOT DROBO SYNC CMD: GET`) | `[0x30]` (1 B) → XML |
| **`0x31`** | `49` | `0x435F0` | **`SetDroboSyncSettings`** (`GOT DROBO SYNC CMD: SET`) | `[0x31]` + XML |
| **`0x32`** | `50` | `0x438AC` | **`GetDroboSyncSummaryLog`** | `[0x32]` |
| **`0x33`** | `51` | `0x43A6C` | **`GetDroboSyncDetailedLog`** (`SendFile` @ `0x3ED8C`) | `[0x33]` + filename |
| **`0x34`** | `52` | `0x4370C` | **`SyncShareNow`** (`ReplicationManager::StartDroboSyncNow`) | `[0x34]` |
| **`0x35`** | `53` | `0x437E0` | **`StopSync`** | `[0x35]` |
| **`0x36`** | `54` | `0x44760` | **`ForceRepairFS`** | `[0x36]` |
| **`0x37`** | `55` | `0x44A20` | **`WriteHostData`** (`writePersistentUIData`) | `[0x37]` + `200 B` `esaid` + data |
| **`0x38`** | `56` | `0x4479C` | **`ReadHostData`** (`readPersistentUIData`) | `[0x38]` + `200 B` `esaid` |

### C. `msg_type = 0x04` — All 3 System Opcodes (`0x00044E78..0x000452E0`)
| Opcode | Handler VA | Function | Request Payload |
|---:|---|---|---|
| **`0x10`** (`16`) | `0x44F18` | **`Authenticate`** (`0x3E72C`) | Challenge-response auth frame |
| **`0x11`** (`17`) | `0x44FF4` | **`SetTime`** (`settimeofday`, `len >= 6`) | `[0x11]` + `u32_be(unix_epoch)` + `u8(flag)` |
| **`0x24`** (`36`) | `0x44FE8` | **System Status / Keepalive** | `[0x24]` |

---

## 3. Intercore Sysfs Bridge (`icore_control`)
`nasd-fugi` communicates with Core 0 VxWorks through `/sys/bus/dri_dnas_fake_bus/drivers/dri_dnas_scsi/icore_control` (strings @ `0x15337C`–`0x1534F0`), handling four intercore events: `FS_MIGRATION` (`FSMigrationFlag`, `diskPackId`), `ISCSI_ENABLE`, `LX_CLEARDISK`, and `TIME_VALID` (syncing Linux time from the `CR2032`-backed VxWorks hardware RTC whenever NTP/Dashboard haven't set the clock yet).

---

## Related Documentation
- [**Drobo B800fs Hub (`README.md`)**](README.md)
- [**Drobo B800fs Custom Firmware (`custom-firmware/README.md`)**](custom-firmware/README.md) — Live-verified `B800FS-ODP-CF-SSH+HARDENED.tdf`!
- [**Legacy `MV78200` (`Drobo FS`, `B800i`, `DroboPro`) & `Drobo S`/`Gen2` Complete RE**](../../docs/stock-firmware-analysis/legacy-mv78200-and-pmu-complete-re.md)
