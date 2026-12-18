# Official Drobo Dashboard Complete Reverse Engineering (`1.8.4` – `3.6.1`, Windows & macOS)

> **Purpose:** Clean-room, open-source preservation and protocol interoperability reference derived from official archived Drobo Dashboard installers (`1.8.4` through `3.6.1`, macOS `.dmg` & Windows `.exe`, 2009–2022). Every symbol, opcode, device ID, PCIe match, and byte diff below was verified directly against the archived installers.

---

## 1. Executive Summary & Major Discoveries

| Discovery | Verified Evidence |
| :--- | :--- |
| **Internal Project Codename** | **`Alcatraz`** (`/Users/test/automated_build/compiling_build_ToT/Alcatraz/TransportManager/DDService/`) |
| **macOS `DDService64d` & UI Unstripped** | Every macOS release (`1.8.4`–`3.6.1`) ships **full unstripped C++ symbol tables** (`27,909`–`47,899` symbols in `DDService64d`, `66,930` symbols in `Drobo Dashboard`, `2,513` symbols in `DroboTBT.kext`). |
| **`3.5.0` vs `3.6.1` Proof** | In `DDService64d` (`7,271,776 B`), **zero CPU instructions changed** between macOS `3.5.0 [113780]` and `3.6.1 [115880]` (`__DATA`: `0` diff bytes; `__TEXT`: only `20` bytes = 16-byte `LC_UUID` + 4-byte version string; `__LINKEDIT`: code signature). **`3.6.1` existed solely to recompile `DroboTBT.kext` & `TrustedDataSCSIDriver.kext` as Universal `x86_64` + `arm64` (Apple Silicon M1) KEXTs** (adding `IOMapper` DMA support). |
| **Why `2.x`/`3.x` Dropped DroboShare** | In `1.8.4`, DroboShare was handled by `NetESAManager.cpp` + `NetPNPManager.cpp` (MD4 challenge-response + `sendSledCommand` + `installSledware`). Between `1.8.4` and `2.5.3`, **Data Robotics completely deleted `NetESAManager` and `NetPNPManager` from the codebase**, leaving only the orphan error string `kStatusString_IncompatibleDroboOnDroboShare`. No config flag can re-enable DroboShare in Dashboard 2.x/3.x — use OpenDrobo Web Dashboard or `tools/droboshare_client.py`. |
| **4 Unreleased Models in Official Table** | `ESADeviceTypes::DeviceTypeStrings` (`@ 0x1004d2400`) defines **25 entries**, including **4 unreleased Drobo models**: `Drobo 8N` (`21`), `B820n` (`22`), `B820i` (`23`), and `Drobo 8i` (`24`). |
| **Hidden `Appclicks.framework` Telemetry** | macOS `2.5.3` quietly bundled `Appclicks.framework` (`ACAppUuid`, `ACProductUuid`, `ACUserUuid`, `Appclicks::uploadToService`, `AppclicksDebug::systemProfile`) to upload desktop usage & host hardware profiles. Removed by `2.6.10`. |
| **Thunderbolt PCIe ASCII Easter Eggs** | `DroboTBT.kext` matches PCI Vendor `0x4452` (**`"DR"`** = Data Robotics) with Device `0x5570` (`5D`/`Mini`/`5D3`) and Device `0x3844` (**`"8D"`** = Drobo 8D). |
| **`DroboLock.tda` Developer Easter Egg** | Windows `3.5.0` ships a 56-byte sentinel file `DroboLock.tda` whose literal ASCII contents are: `"This is a test of the file being long enough. Whaoooooo."` |

---

## 2. Version Evolution Matrix (`1.8.4` → `3.6.1`, 2009–2022)

All 9 landmark macOS `.dmg` releases and Windows `.exe` InstallShield releases were unpacked and cross-compared:

| Version | Era / Architecture | `DDService64d` Size / Arch | `Drobo Dashboard` UI Arch | `TMCmd` Count | `ESADeviceTypes` Count | Bundled KEXTs / Frameworks & Key Changes |
| :--- | :--- | :--- | :--- | :---: | :---: | :--- |
| **`1.8.4`** | Legacy Pre-Alcatraz | `3.77 MB` (`x86_64`) + `DDServiced` (`i386/ppc`) | `i386, ppc` | `0` (legacy `NetESAManager`) | Legacy | **`DRI_iSCSI_Initiator.kext` (in-house v1.4.31)**, `TrustedDataSCSIDriver.kext` (Tiger + Non-Tiger), `IPWorksSSL.framework 6.2`, `Growl.framework`. **Last major branch with full DroboShare (`NetESAManager`) support.** |
| **`2.5.3`** | Alcatraz 2.x Rewrite | `4.01 MB` (`x86_64`) + `3.87 MB` (`i386`) | `i386` (Cocoa/C++ on macOS, WPF/.NET 4.0 on Win) | **`83`** | **`14`** (up to `B1200i`) | Introduced `TMCmd`, `DroboSWAdapter`, `DroboFSAdapter`, `ESAMPDevice`, `DDAssist`, **`DroboTBT.kext` (`0x55704452`)**, **`ATTOiSCSI.kext` (v3.4.1b1)** replacing DRI iSCSI, and **`Appclicks.framework` telemetry**. **Deleted `NetESAManager` (DroboShare dropped).** |
| **`2.6.10`** | 2.6 Mature | `4.07 MB` (`x86_64`) + `i386` | `i386` | **`84`** | **`16`** (+prototype `Drobo 8N`) | **Removed `Appclicks.framework` telemetry.** Added `myproducts.drobo.com` registration & S3/KB links. |
| **`2.8.5`** | 64-bit macOS UI | `4.15 MB` (`x86_64`) + `i386` | **`x86_64`** (dropped `i386` UI) | **`85`** | **`18`** (`B810n`, `B810i`, `5C`) | First 64-bit macOS UI (`Drobo Dashboard` & `DDAssist`). Installer still ~62 MB (`ATTOiSCSI` + Windows `.NET 4.0` redistributable). |
| **`3.0.0`** | 3.x Slimline | `6.8 MB` (`x86_64` only) | `x86_64` | **`89`** | **`20`** (`Drobo 8D`, `5N2`) | **Dropped 32-bit `DDServiced`**, dropped bundled `ATTOiSCSI.kext` (macOS) and `.NET 4.0` redistributable (Windows) — **installer shrunk from ~64 MB → ~16–20 MB!** |
| **`3.2.0`** | Gen-3 / 5D3 Era | `7.12 MB` (`x86_64`) | `x86_64` | **`90`** | **`24`** (`5D3`, `8N`, `B820n`, `B820i`) | Added Drobo `5D3` and 3 unreleased 8-bay models (`8N`, `B820n`, `B820i`). |
| **`3.4.2`** | 8D Thunderbolt 3 Era | `7.25 MB` (`x86_64`) | `x86_64` | **`100`** | **`24`** | Added `0x38444452` (`"8D"`) to `DroboTBT.kext`, `relaunch` helper, `eCmdPostUserEvent`, `eCmdDownloadConfigFile`, `eCmdGetDASDeviceNamesWithMountedVolumes`, `DRINASD4` + `DRINASDL`. |
| **`3.5.0`** | Final Windows Build (`[113780]`) | `7.27 MB` (`x86_64`) | `x86_64` (Win: WPF/.NET + native C++ `DDService.exe`) | **`104`** | **`25`** (+unreleased `Drobo 8i`) | Added `eCmdDownloadFTPFileToSharedPath`, `eCmdGetAppDataFile`, `eCmdGetNASUsernamePassword`, `eCmdChkFullDiskAccessOnMac`. **Final official Windows release.** |
| **`3.6.1`** | Final macOS Build (`[115880]`) | `7.27 MB` (`x86_64`, identical code to `3.5.0`) | `x86_64` (Rosetta 2 on M1) | **`104`** | **`25`** | **Universal `x86_64` + `arm64` KEXTs** (`DroboTBT.kext` v1.4 with `IOMapper`, `TrustedDataSCSIDriver.kext` v1.9.1). `DDService64d` has 0 changed code instructions vs `3.5.0`. |

---

## 3. Complete Two-Process Architecture (`Alcatraz`)

Both Windows and macOS share the exact same **two-process privileged-daemon + unprivileged-UI** architecture:

```
┌──────────────────────────────────────────┐      ┌──────────────────────────────┐
│  Drobo Dashboard UI                      │      │  DDAssist (Menu Bar / Tray)  │
│  - Windows: WPF / .NET XAML (8.36 MB)    │      │  - Windows: DDAssist.exe     │
│  - macOS: Cocoa + C++ (8.28 MB)          │      │  - macOS: DDAssist.app       │
└────────────────────┬─────────────────────┘      └──────────────┬───────────────┘
                     │  Localhost TCP 127.0.0.1:50005            │
                     │  Magic: "DRIDDSVC" (SkyPCManager)         │
                     └────────────────────┬──────────────────────┘
                                          ▼
┌────────────────────────────────────────────────────────────────────────────────┐
│  DDService (Windows: DDService.exe 3.2 MB | macOS: DDService64d 7.27 MB)      │
│  Runs as LocalSystem (Win) / root launchd daemon (macOS)                      │
│  Static libs: /n software IP*Works! SSL v8 (ipworksssl8.dll / ipsl::*), zlib  │
│                                                                                │
│  ┌──────────────────┬──────────────────┬──────────────────┬─────────────────┐  │
│  │ ESABlockDevice   │ DroboFSAdapter   │ DroboSWAdapter   │ ESAMPDevice     │  │
│  │ USB/FW/TBT/iSCSI │ Legacy NAS       │ ShockWave NAS    │ Ethernet Mgmt   │  │
│  │ (v1..8D, B800i)  │ (FS, B800fs)     │ (5N, 5N2, B810n) │ (B800i..B1200i) │  │
│  └────────┬─────────┴────────┬─────────┴────────┬─────────┴────────┬────────┘  │
└───────────┼──────────────────┼──────────────────┼──────────────────┼───────────┘
            │                  │                  │                  │
     SCSI Mode Page 0x3A   UDP 5002 (DRINASD / DRINASD4 /       EMP Heartbeat &
     via DroboTBT.kext /   FUGINASD / B800FSID) + TCP           iSCSI Target Auto
     TrustedDataSCSIDriver 5000/5001 (DRINETTM XML/TMCmd)       Login (TCP 3260)
```

### Wire Protocols & Port Map Discovered in `DDService64d`

| Magic / Class | Transport & Port | Direction | Role |
| :--- | :--- | :--- | :--- |
| **`DRIDDSVC`** (`SkyPCManager::SkyPCListener`) | **`TCP 127.0.0.1:50005`** (`0xC355` verified at `0x10003ec40+7`) | UI / `DDAssist` ↔ `DDService` | Local IPC carrying XML status broadcasts (`DDClientProxy::SendDeviceListUpdate`) and `TMCmd` requests (`<TMCmdAck><CmdID>...</CmdID></TMCmdAck>`). |
| **`DRINASD`** / **`DRINASD4`** / **`FUGINASD`** / **`B800FSID`** / **`DRINASDL`** | **`UDP 5002`** + TCP callback | NAS `/sbin/nasd` ↔ `DNASAutoDiscoveryThread` | LAN auto-discovery beacons (`FUGINASD` = Fuji/B810n, `B800FSID` = B800fs, `DRINASD4` = v4/5N2). |
| **`DRINETTM`** | **`TCP 5000` (Notify) & `TCP 5001` (Command)** | `ESANASSession` ↔ NAS `/sbin/nasd` | Network Transport Manager framing for all `TMCmd` XML calls & streaming diagnostics/firmware upload. |
| **`DRIDPROP`** | **`TCP 5001` / `UDP 5002`** | `DDService` ↔ NAS / DroboShare | Binary Drobo Properties / Sled configuration records. |
| **`EMPAutoDiscoveryThread`** + **`EMPHeartbeatThread`** | Ethernet Management Port + **`TCP 3260`** (iSCSI) | `DAiSCSIManager` ↔ `B800i` / `B810i` / `B1200i` | Discovers `com.datarobotics` iSCSI targets, auto-logs in via Windows iSCSI / ATTO iSCSI, and maintains out-of-band management heartbeat. |
| **SCSI Mode Sense/Select `0x3A`** | USB / FireWire / Thunderbolt / iSCSI CDB | `ESABlockDevice` ↔ DAS/SAN Firmware | Direct SCSI vendor-specific page `0x3A` (subpages `0x01`–`0x0F`) for telemetry, LEDs, formatting, and firmware updates. |
| **`NetESAManager`** (`1.8.4` ONLY) | **`TCP 5000`/`5001`** + MD4 Challenge-Response | `DDService 1.8.4` ↔ DroboShare | `sendSledCommand`, `sendESACommand`, `sendCDB`, `installSledware`, `getMD4HashString`. **Deleted in `2.5.3+`.** |

---

## 4. Complete Official `TMCmdNames` Opcode Table (`0`–`103`)

Extracted directly from `__ZL10TMCmdNames @ 0x1004cf6e0` in `DDService64d 3.5.0`:

| ID | Opcode | ID | Opcode | ID | Opcode | ID | Opcode |
| :---: | :--- | :---: | :--- | :---: | :--- | :---: | :--- |
| `0` | `eCmdSetAdmin` | `26` | `eCmdIdentify` | `52` | `eCmdSendTMCommand` | `78` | `eCmdDroboAppsAction` |
| `1` | `eCmdGetAdmin` | `27` | `eCmdInstallFirmware` | `53` | `eCmdEnableAutoDiscovery` | `79` | `eCmdAuthenticateUser` |
| `2` | `eCmdCreateLUN` | `28` | **`eCmdRevertFirmware`** | `54` | `eCmdIsAutoDiscoveryEnabled` | `80` | `eCmdGetAdminConfig` |
| `3` | `eCmdDeleteLUN` | `29` | `eCmdUploadDiags` | `55` | `eCmdAddManualDiscoveryIP` | `81` | `eCmdGetSharesConfig` |
| `4` | `eCmdRenameLUN` | `30` | `eCmdGetConfig` | `56` | `eCmdRemoveManualDiscoveryIP` | `82` | `eCmdSetTime` |
| `5` | `eCmdGetNextUniqueLUNID` | `31` | `eCmdSetConfig` | `57` | `eCmdGetManualDiscoveryIPList` | `83` | `eCmdGetEventLogs` |
| `6` | `eCmdSetCHAP` | `32` | `eCmdGetFirmwareInfo` | `58` | `eCmdModeSense` | `84` | `eCmdGetSessionIPAddress` |
| `7` | `eCmdGetVersion` | `33` | `eCmdFormatDevice` | `59` | `eCmdIsSCSIConnAvailable` | `85` | `eCmdGetAllDevicesStatusXML` |
| `8` | `eCmdSetDimming` | `34` | `eCmdFormatLUN` | `60` | `eCmdAddVolume` | `86` | `eCmdUploadFileToSupport` |
| `9` | `eCmdGetDimming` | `35` | `eCmdGetDroboSyncSettings` | `61` | `eCmdGetSysInfo` | `87` | `eCmdCancelUploadToSupport` |
| `10` | `eCmdDeviceLogin` | `36` | `eCmdSetDroboSyncSettings` | `62` | `eCmdGetPerformance` | `88` | `eCmdGetRegisteredEmail` |
| `11` | `eCmdDeviceLogout` | `37` | `eCmdGetDroboSyncSummaryLog` | `63` | `eCmdGetFanInfo` | `89` | `eCmdRunCommand` |
| `12` | `eCmdMount` | `38` | `eCmdGetDroboSyncDetailedLog` | `64` | `eCmdGetPowerInfo` | `90` | `eCmdGetUserGroupList` |
| `13` | `eCmdUnmount` | `39` | `eCmdGetDroboSyncLog` | `65` | `eCmdGetControllerCard` | `91` | `eCmdGetUserEventLog` |
| `14` | `eCmdForceUpdate` | `40` | `eCmdSyncNow` | `66` | `eCmdGetExpanderCard` | `92` | `eCmdUpdateUserGroupList` |
| `15` | `eCmdGetDiskPackId` | `41` | `eCmdStopSync` | `67` | `eCmdCacheBattery` | `93` | `eCmdGetDeviceNamesToShutdown` |
| `16` | `eCmdRepair` | `42` | `eCmdGetReservedDriveLetters` | `68` | `eCmdForceSingleInitiator` | `94` | `eCmdGetSavedFileContent` |
| `17` | `eCmdSetFlashConfig` | `43` | **`eCmdGetDemoModeInfo`** | `69` | `eCmdGetOSInfo` | `95` | `eCmdDownloadConfigFile` |
| `18` | `eCmdSendTestEmail` | `44` | **`eCmdSetDemoModeInfo`** | `70` | `eCmdReadHostBuffer` | `96` | `eCmdDownloadAllConfigFiles` |
| `19` | `eCmdSendDashboardTestEmail` | `45` | `eCmdUpdateUserEmailSetting` | `71` | `eCmdWriteHostBuffer` | `97` | `eCmdGetDASDeviceNamesWithMountedVolumes` |
| `20` | `eCmdGetKernelInterfaceInfo` | `46` | `eCmdGetUserEmailSettings` | `72` | `eCmdGetTMDiagFilePath` | `98` | `eCmdGetDeviceMountedVolumesCount` |
| `21` | `eCmdRestart` | `47` | `eCmdGetDevices` | `73` | **`eCmdForceRepair`** | `99` | `eCmdPostUserEvent` |
| `22` | `eCmdStandby` | `48` | `eCmdGetUpdate` | `74` | `eCmdGetLunInitatorExtraInfo` | `100` | `eCmdDownloadFTPFileToSharedPath` |
| `23` | `eCmdShutdown` | `49` | **`eCmdInsertDrive`** | `75` | `eCmdDoPoll` | `101` | `eCmdGetAppDataFile` |
| `24` | `eCmdReset` | `50` | **`eCmdRemoveDrive`** | `76` | `eCmdToggleNightMode` | `102` | `eCmdGetNASUsernamePassword` |
| `25` | `eCmdRename` | `51` | **`eCmdRunESACommand`** | `77` | `eCmdGetDroboAppsStatus` | `103` | `eCmdChkFullDiskAccessOnMac` |

---

## 5. Complete Official `ESADeviceTypes` Table (`0`–`24`)

Extracted directly from `__ZN14ESADeviceTypesL17DeviceTypeStringsE @ 0x1004d2400`:

| ID | Name | Status | ID | Name | Status | ID | Name | Status |
| :---: | :--- | :--- | :---: | :--- | :--- | :---: | :--- | :--- |
| `0` | `Unknown` | — | `9` | `DroboElite` | Shipped | `18` | `Drobo 8D` | Shipped |
| `1` | `Drobo` (Gen 1) | Shipped | `10` | `Drobo FS` | Shipped | `19` | `Drobo 5N2` | Shipped |
| `2` | `Drobo` (Gen 2) | Shipped | `11` | `Drobo 5N` | Shipped | `20` | `Drobo 5D3` | Shipped |
| `3` | `Drobo` (Gen 3) | Shipped | `12` | `B800fs` | Shipped | `21` | **`Drobo 8N`** | **Unreleased** |
| `4` | `Drobo S` | Shipped | `13` | `DroboPro FS` | Shipped | `22` | **`B820n`** | **Unreleased** |
| `5` | `Drobo 5D` | Shipped | `14` | `B1200i` | Shipped | `23` | **`B820i`** | **Unreleased** |
| `6` | `Drobo Mini` | Shipped | `15` | `B810n` | Shipped | `24` | **`Drobo 8i`** | **Unreleased** |
| `7` | `DroboPro` | Shipped | `16` | `B810i` | Shipped | | | |
| `8` | `B800i` | Shipped | `17` | `Drobo 5C` | Shipped | | | |

---

## 6. macOS Kernel Extensions (KEXTs) Reverse Engineered

1. **`DroboTBT.kext` (`com.drobo.SCSI.ThunderBolt`, v1.1 → v1.4 Universal `x86_64`+`arm64`)**:
   - PCIe matching: `IOPCIMatch = 0x55704452` (`5D`/`Mini`/`5D3`) and `0x38444452` (`8D` = ASCII `"8D"` + `"DR"`).
   - Implements `IOSCSIParallelInterfaceController` (`com_drobo_SCSI_ThunderBoltController`) with 3 ring-buffered DMA channels (`com_drobo_SCSIChannel`, `com_drobo_SysControlChannel`, `com_drobo_TMChannel`) backed by `com_drobo_AtomicQueue` and `IOMapper` (added in `3.6.1` for Apple Silicon IOMMU).
   - **Why Thunderbolt Drobos broke on macOS Sequoia / Apple Silicon without reduced security:** Because `DroboTBT.kext` is a legacy kernel extension (`KEXT`), never ported to Apple's user-space `DriverKit` (`.dext`).
2. **`TrustedDataSCSIDriver.kext` (`com.TrustedData.driver.VendorSpecificType00`, v1.7 → v1.9.1 Universal)**:
   - Matches SCSI Inquiry Vendor/Product pairs: `TRUSTED / USB Mass Storage` (legacy name!), `Drobo / Drobo`, `Drobo / B800i`, `Drobo / B1200i`.
   - Exposes `com_TrustedData_UserClient_SCSIType00` so `DDService64d` can issue vendor SCSI Mode Sense/Select `0x3A` commands without fighting macOS's built-in `IOSCSIBlockCommandsDevice`.
3. **`DRI_iSCSI_Initiator.kext` (`1.8.4` only) → `ATTOiSCSI.kext` (`2.5.3`–`2.8.5`) → Dropped (`3.0.0+`)**:
   - Data Robotics originally wrote their own iSCSI initiator KEXT (`com_DataRobotics_iSCSIInitiator`, `iscsi_sessctrl`), switched to licensed ATTO iSCSI in 2.x, and removed bundled iSCSI initiators in 3.0.0.

---

## 7. Cloud Endpoints, Update Servers & Telemetry Audit

| Endpoint / SDK | Versions Present | Purpose & Security Impact |
| :--- | :--- | :--- |
| **`ftp://updates.drobo.com/index.xml`** | `2.5.3`–`3.6.1` | **Unencrypted anonymous FTP** firmware & Dashboard version manifest (`eCmdDownloadFTPFileToSharedPath`). Dead/hijackable domain risk! |
| **`ftp://updates.drobo.com/droboapps/2.0/droboapps_listing_2.5.2.xml`** | `2.5.3`–`3.6.1` | DroboApps catalog & category XML (`droboapps/2.1/droboappscategories_2.5.2.xml`, `droboapps_listing_SDK.%s.xml`). |
| **`regapi.drobo.com`** | `2.6.10`–`3.6.1` | Device registration & **`AlertMailer::SendUsingDroboRelay`** JSON cloud email relay (sends alert payloads through Drobo's cloud instead of user SMTP when "Drobo Email Relay" is selected). |
| **`Appclicks.framework`** | **`2.5.3` ONLY** | Third-party analytics SDK (`ACUserUuid`, `ACProductUuid`, `Appclicks::uploadToService`, `AppclicksDebug::systemProfile`) persisting events to `Appclicks/appclicks.plist`. Removed by `2.6.10`. |
| **`myproducts.drobo.com` / `supportportal.drobo.com`** | `2.5.3`–`3.6.1` | Login, warranty/DroboCare lookup, and S3 KB article fetch (`knowledge/s3/retrieve?path=knowledge/AA/AA-*.html`). |
| **`IPWorksSSL` (`ipworksssl8.dll` / `ipsl::*`)** | `1.8.4`–`3.6.1` | Third-party networking suite (FTP, HTTP/S, SMTP, and unused XMPP/Jabber symbols `etherx.jabber.org/streams` statically linked into `DDService64d`). |

---

## 8. Reproducible Reverse-Engineering Methods & Examples

```powershell
# 1. Unpack any macOS Drobo-Dashboard-*.dmg on Windows/Linux using 7-Zip:
7z x Drobo-Dashboard-3.6.1.dmg -o step1_dmg
7z x step1_dmg\2.hfs -o step2_hfs
7z x step2_hfs\*.pkg -o step3_pkg
7z x step3_pkg\comdataroboticsddservice64d.pkg\Payload -o step4_root

# 2. Verify 3.5.0 vs 3.6.1 DDService64d code identity & dump TMCmdNames / ESADeviceTypes:
# Parse LC_SYMTAB in Mach-O 64-bit binary for:
#   __ZL10TMCmdNames                         (0x1004cf6e0 -> 104 const char* opcodes)
#   __ZN14ESADeviceTypesL17DeviceTypeStringsE (0x1004d2400 -> 25 const char* models)
#   __ZN12SkyPCManager13SkyPCListener10InitializeEv (0x10003ec40 -> port 50005 / 0xC355)
```

For full stock firmware phone-home & telemetry analysis across all Drobo hardware devices, see [telemetry-and-phone-home.md](telemetry-and-phone-home.md) and [all-models-firmware-and-soc-re-atlas.md](all-models-firmware-and-soc-re-atlas.md).
