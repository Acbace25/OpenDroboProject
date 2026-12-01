# DroboApps Ecosystem & Drobo Dashboard Protocol Catalog (`DDService 3.5.0`)

Complete byte-verified reference for:
1. **All 52 DroboApps packages** in `DroboApps.zip` (plus `DroboAccess`, `DroboPix`, and the stock 5N `DroboApps.sh` / built-in **UDP 4999 factory SSH recovery trigger**),
2. **All 104 exact numeric `<CmdID>` values (`0..103`)** for Drobo Dashboard (`DDService.exe 3.5.0`) and `/sbin/nasd` TCP 5001 `<TMCmd>` XML messaging, and
3. **Complete DAS/SAN SCSI Management Protocol** — exact CDB opcodes (`0x12`, `0x5A`, `0x55`, **`0xEA`**), all **21 Mode Page `0x3A` (`0x7A`) subpages**, all **29 `ESA_SYSOPID_*` operations**, and the exact **`Ctrl+Alt+Shift+R` Read-Only Mode** mechanism!

---

## 1. Stock Drobo 5N Built-In SSH Recovery Hook & `DroboApps.sh` Lifecycle

### A. Built-In Zero-Modification SSH Trigger (`UDP Port 4999`!)
Extracting `/etc/init.d/rcS.2` and `/usr/local/sbin/dropbear.sh` directly from stock Drobo 5N `4.3.1` `rootfs.jffs2` proves that **Dropbear SSH (`dropbearmulti`, 251,912 B) is already installed in stock firmware**, and stock `rcS.2` launches a 10-second boot-time recovery listener on **UDP port `4999`**:

```sh
# /etc/init.d/rcS.2 (stock 4.3.1 rootfs.jffs2):
bootinfo "rcS.2" "Starting recovery server"
# Change 'rcs_start' to 'start' in the following line to enable SSH permanently
dropbear.sh rcs_start 2>&1 | bootout

# /usr/local/sbin/dropbear.sh:
_rcs_start() {
  # wait 10 seconds for a UDP packet on port 4999
  nc -v -l -u -p 4999 -w 10 -e /usr/local/sbin/dropbear.sh start verbose &
}
```

- **How it works:** Sending **any single UDP packet to port `4999`** on the Drobo 5N's IP address during the 10-second window after `50-start_network` runs automatically generates RSA/DSS/ECDSA host keys in `/var/dropbear` and starts `dropbear` on TCP port `22` — **with zero firmware patching and zero DroboApps installed!**
- **Alternatively, via `dropbear.tgz` (900 B):** Dropping the 900-byte `dropbear.tgz` from `DroboApps.zip` into `/mnt/DroboFS/Shares/DroboApps/` and rebooting permanently enables the exact same built-in `/sbin/dropbear` binary on port `22` via `DroboApps.sh`.
- **Linux → VxWorks Bridge (`/bin/esa` → `/sbin/nasd`):** `/bin/esa` and `/sbin/esa` are symlinks to `/sbin/nasd` (`1.53 MB`). Invoking `esa` exposes built-in CLI bridges into VxWorks/BeyondRAID: `esa vxver`, `esa vxusedcapacity`, `esa vxphyscapacity`, `esa vxcapacity`, `esa vxdiskpackid`, **`esa vxcmd <cmd ...>`**, `esa vxreboot confirm`, and `esa vxshutdown confirm`.

### B. `DroboApps.sh` Auto-Install & Analytics Opt-Out
- **Install directory:** `/mnt/DroboFS/Shares/DroboApps/` (data in `.AppData/<name>`, temp/logs in `/tmp/DroboApps/<name>`).
- **Auto-unpack on boot (`check_new`):** Scans `DroboApps/` for `*.tgz`, extracts each archive into `DroboApps/<name>/`, validates `service.sh` (`framework_version="2.1"`, `. /etc/service.subr`) with `/bin/DroboAppsValidate.sh`, and runs `service.sh start`.
- **Telemetry Opt-Out (`/bin/DroboAppsAnalytics.sh`):** Creating an empty file `/mnt/DroboFS/Shares/DroboApps/.notrack` immediately disables Google Analytics event pings (`ssl.google-analytics.com/collect`).

---

## 2. Complete Catalog of All 52 Packages in `DroboApps.zip` (Plus Companion Apps)

Extracted from `DroboApps_Full` (`DroboApps.zip`, `921.5 MiB`, 52 archives, all `framework_version=2.1` targeting ARMv7 EABI5 `Linux 3.2.96` / `glibc 2.25`):

| Category | Package (`.tgz`) | Size | Version | Description |
|---|---|---:|---|---|
| **SSH / Shell / Admin** | **`dropbear.tgz`** | **900 B** | `2015.67.2` | **Enables built-in `/sbin/dropbear` SSH server on port 22** |
| | `bash.tgz` | 2.11 MiB | `4.3.42` | GNU Bourne Again Shell |
| | `screen.tgz` | 1.06 MiB | `4.3.1` | Terminal multiplexer |
| | `htop.tgz` | 666 KiB | `1.0.3-1` | Interactive process viewer |
| | `mc.tgz` | 6.31 MiB | `4.8.14` | Midnight Commander console file manager |
| | `nano.tgz` | 1.21 MiB | `2.4.2` | Console text editor |
| | `locale.tgz` | 3.77 MiB | `2.11.1.16` | UTF-8 / locale support for DroboApps |
| | `git.tgz` | 9.79 MiB | `2.6.3` | Git version control |
| | `svn.tgz` | 4.91 MiB | `1.9.0` | Subversion version control |
| | `p7zip.tgz` | 1.79 MiB | `9.38.1-1` | 7-Zip archive utility |
| | `unrar.tgz` | 127 KiB | `5.3.2` | RAR extractor |
| | `par2.tgz` | 95 KiB | `0.6.14` | PAR2 parity repair tool |
| **Networking / Sharing** | `nfs.tgz` | 1.49 MiB | `1.3.3.10` | NFSv3 Network File System server |
| | `proftpd.tgz` | 6.55 MiB | `1.3.5a-1` | FTP server |
| | `wsdd.tgz` | 17 KiB | `0.6.4.6` | Web Services Dynamic Discovery (Windows 10/11 Network neighborhood!) |
| | `netsnmp.tgz` | 2.00 MiB | `5.7.3.13` | SNMP monitoring daemon |
| | `DroboAccess.tgz` | 32.97 MiB | `9.1.8.127` | OwnCloud-based remote web/mobile file portal (depends: `apache`, `locale`, `mysql`) |
| | `myDrobo.tgz` | 17.10 MiB | `1.1.1.121` | Official Drobo remote relay client *(cloud backend now defunct)* |
| | `DroboPix.tgz` | 5.22 MiB | `1.0.3.80` | Photo upload receiver *(paired with `DroboPix.1.0.8.apk`, 13.6 MiB Android app)* |
| | `owncloud.tgz` | 29.08 MiB | `8.2.0` | Self-hosted file sync & share |
| | `pydio.tgz` | 17.38 MiB | `6.0.8` | Pydio web file manager |
| | `BitTorrent_Sync.tgz` | 5.38 MiB | `2.3.8.4` | Legacy BitTorrent Sync |
| | `ResilioSync.tgz` | 12.16 MiB | `2.6.3.18` | Resilio Sync P2P file sync |
| **Languages / Runtimes** | **`python3.tgz`** | **38.50 MiB** | **`3.9.7.2`** | **Python 3.9.7 runtime** *(runs modern Python scripts directly on 5N!)* |
| | `python2.tgz` | 36.58 MiB | `2.7.11.7` | Python 2.7.11 runtime |
| | `nodejs.tgz` | 19.19 MiB | `8.11.2.7` | Node.js JavaScript runtime |
| | `perl5.tgz` | 16.09 MiB | `5.20.2` | Perl 5.20.2 runtime |
| | `ruby2.tgz` | 6.69 MiB | `2.2.3` | Ruby 2.2.3 runtime |
| | `java8.tgz` | 33.89 MiB | `8.33.05` | Java 8u33 JRE |
| | `mono.tgz` | 143.95 MiB | `5.12.0.226.2` | Mono .NET runtime |
| **Web / DB / Mail** | `apache.tgz` | 51.83 MiB | `2.4.37.48` | Apache HTTP Server + PHP |
| | `mysql.tgz` | 33.50 MiB | `5.6.32.29` | MySQL 5.6 database server |
| | `wordpress.tgz` | 13.37 MiB | `5.3.2.26` | WordPress CMS |
| | `koken.tgz` | 14.29 MiB | `0.22.24.35` | Photographer CMS |
| | `mailserver.tgz` (+ `1.0.0-1`) | 38.75 MiB | `1.0.1` | Self-hosted mail server |
| **Media & Search** | `plex.tgz` | 94.50 MiB | `1.24.5.5173.39` | Plex Media Server |
| | `minidlna.tgz` | 7.41 MiB | `1.1.5` | Lightweight DLNA/UPnP media server |
| | `twonky.tgz` | 4.62 MiB | `8.4.0.8` | Twonky DLNA media server |
| | `firefly.tgz` | 709 KiB | `0.2.4.2-3` | Firefly iTunes/DAAP media server |
| | `QuikFynd.tgz` | 84.59 MiB | `3.0.6.12` | Local NAS file indexing & search |
| **Downloaders & Backup** | `transmission.tgz` | 15.82 MiB | `2.84-2` | BitTorrent daemon + web UI |
| | `aria2.tgz` | 5.29 MiB | `1.17.1-2` | Multi-protocol download utility |
| | `nzbget.tgz` | 5.57 MiB | `15.0-1` | Usenet NZB downloader |
| | `sabnzbd.tgz` | 5.05 MiB | `0.7.20-1` | Usenet binary newsreader |
| | `couchpotato.tgz` | 8.40 MiB | `3.0.1` | Automated movie downloader |
| | `sickbeard.tgz` | 3.25 MiB | `0.507.63-1` | Automated TV PVR |
| | `headphones.tgz` | 3.08 MiB | `0.5.9` | Automated music downloader |
| | `crashplan.tgz` | 46.19 MiB | `4.7.0.14` | CrashPlan cloud backup |
| | `elephantdrive.tgz` | 4.42 MiB | `4.4.9.11` | ElephantDrive cloud backup |
| | `fileshadow.tgz` | 5.00 MiB | `3006.10` | FileShadow cloud indexing |
| | `RetrospectBackup.tgz` | 45 B | *(stub)* | Empty stub archive |

---

## 3. Complete Exact `<CmdID>` Table (`0..103`) — `DDService.exe 3.5.0` & `/sbin/nasd`

Extracted directly from `DDService.exe`'s sequential `const char* g_CmdNames[104]` table at VA **`0x005a6138`** (file offset `0x1a4d38`), matching live-captured `TCP 5001` `<TMCmd>` IDs (`30`, `61`, `82`) 100%:

| ID | Hex | Enum Name | ID | Hex | Enum Name | ID | Hex | Enum Name |
|---:|---|---|---:|---|---|---:|---|---|
| `0` | `0x00` | `eCmdSetAdmin` | `35` | `0x23` | `eCmdGetDroboSyncSettings` | `70` | `0x46` | `eCmdReadHostBuffer` |
| `1` | `0x01` | `eCmdGetAdmin` | `36` | `0x24` | `eCmdSetDroboSyncSettings` | `71` | `0x47` | `eCmdWriteHostBuffer` |
| `2` | `0x02` | `eCmdCreateLUN` | `37` | `0x25` | `eCmdGetDroboSyncSummaryLog` | `72` | `0x48` | `eCmdGetTMDiagFilePath` |
| `3` | `0x03` | `eCmdDeleteLUN` | `38` | `0x26` | `eCmdGetDroboSyncDetailedLog` | `73` | `0x49` | `eCmdForceRepair` |
| `4` | `0x04` | `eCmdRenameLUN` | `39` | `0x27` | `eCmdGetDroboSyncLog` | `74` | `0x4a` | `eCmdGetLunInitatorExtraInfo` |
| `5` | `0x05` | `eCmdGetNextUniqueLUNID` | `40` | `0x28` | `eCmdSyncNow` | `75` | `0x4b` | `eCmdDoPoll` |
| `6` | `0x06` | `eCmdSetCHAP` | `41` | `0x29` | `eCmdStopSync` | **`76`** | **`0x4c`** | **`eCmdToggleNightMode`** |
| `7` | `0x07` | `eCmdGetVersion` | `42` | `0x2a` | `eCmdGetReservedDriveLetters` | `77` | `0x4d` | `eCmdGetDroboAppsStatus` |
| **`8`** | **`0x08`** | **`eCmdSetDimming`** | `43` | `0x2b` | `eCmdGetDemoModeInfo` | `78` | `0x4e` | `eCmdDroboAppsAction` |
| **`9`** | **`0x09`** | **`eCmdGetDimming`** | `44` | `0x2c` | `eCmdSetDemoModeInfo` | `79` | `0x4f` | `eCmdAuthenticateUser` |
| `10` | `0x0a` | `eCmdDeviceLogin` | `45` | `0x2d` | `eCmdUpdateUserEmailSetting` | `80` | `0x50` | `eCmdGetAdminConfig` |
| `11` | `0x0b` | `eCmdDeviceLogout` | `46` | `0x2e` | `eCmdGetUserEmailSettings` | `81` | `0x51` | `eCmdGetSharesConfig` |
| `12` | `0x0c` | `eCmdMount` | `47` | `0x2f` | `eCmdGetDevices` | **`82`** | **`0x52`** | **`eCmdSetTime`** |
| `13` | `0x0d` | `eCmdUnmount` | **`48`** | **`0x30`** | **`eCmdGetUpdate`** | `83` | `0x53` | `eCmdGetEventLogs` |
| `14` | `0x0e` | `eCmdForceUpdate` | `49` | `0x31` | `eCmdInsertDrive` | `84` | `0x54` | `eCmdGetSessionIPAddress` |
| `15` | `0x0f` | `eCmdGetDiskPackId` | `50` | `0x32` | `eCmdRemoveDrive` | `85` | `0x55` | `eCmdGetAllDevicesStatusXML` |
| `16` | `0x10` | `eCmdRepair` | **`51`** | **`0x33`** | **`eCmdRunESACommand`** | `86` | `0x56` | `eCmdUploadFileToSupport` |
| **`17`** | **`0x11`** | **`eCmdSetFlashConfig`** | `52` | `0x34` | `eCmdSendTMCommand` | `87` | `0x57` | `eCmdCancelUploadToSupport` |
| `18` | `0x12` | `eCmdSendTestEmail` | `53` | `0x35` | `eCmdEnableAutoDiscovery` | `88` | `0x58` | `eCmdGetRegisteredEmail` |
| `19` | `0x13` | `eCmdSendDashboardTestEmail` | `54` | `0x36` | `eCmdIsAutoDiscoveryEnabled` | `89` | `0x59` | `eCmdRunCommand` |
| `20` | `0x14` | `eCmdGetKernelInterfaceInfo` | `55` | `0x37` | `eCmdAddManualDiscoveryIP` | `90` | `0x5a` | `eCmdGetUserGroupList` |
| **`21`** | **`0x15`** | **`eCmdRestart`** | `56` | `0x38` | `eCmdRemoveManualDiscoveryIP` | `91` | `0x5b` | `eCmdGetUserEventLog` |
| **`22`** | **`0x16`** | **`eCmdStandby`** | `57` | `0x39` | `eCmdGetManualDiscoveryIPList` | `92` | `0x5c` | `eCmdUpdateUserGroupList` |
| **`23`** | **`0x17`** | **`eCmdShutdown`** | `58` | `0x3a` | `eCmdModeSense` | `93` | `0x5d` | `eCmdGetDeviceNamesToShutdown` |
| **`24`** | **`0x18`** | **`eCmdReset`** | `59` | `0x3b` | `eCmdIsSCSIConnAvailable` | `94` | `0x5e` | `eCmdGetSavedFileContent` |
| `25` | `0x19` | `eCmdRename` | `60` | `0x3c` | `eCmdAddVolume` | `95` | `0x5f` | `eCmdDownloadConfigFile` |
| **`26`** | **`0x1a`** | **`eCmdIdentify` (Blink Lights!)** | **`61`** | **`0x3d`** | **`eCmdGetSysInfo`** | `96` | `0x60` | `eCmdDownloadAllConfigFiles` |
| **`27`** | **`0x1b`** | **`eCmdInstallFirmware`** | `62` | `0x3e` | `eCmdGetPerformance` | `97` | `0x61` | `eCmdGetDASDeviceNamesWithMountedVolumes` |
| `28` | `0x1c` | `eCmdRevertFirmware` | `63` | `0x3f` | `eCmdGetFanInfo` | `98` | `0x62` | `eCmdGetDeviceMountedVolumesCount` |
| `29` | `0x1d` | `eCmdUploadDiags` | `64` | `0x40` | `eCmdGetPowerInfo` | `99` | `0x63` | `eCmdPostUserEvent` |
| **`30`** | **`0x1e`** | **`eCmdGetConfig`** | `65` | `0x41` | `eCmdGetControllerCard` | `100` | `0x64` | `eCmdDownloadFTPFileToSharedPath` |
| `31` | `0x1f` | `eCmdSetConfig` | `66` | `0x42` | `eCmdGetExpanderCard` | `101` | `0x65` | `eCmdGetAppDataFile` |
| `32` | `0x20` | `eCmdGetFirmwareInfo` | `67` | `0x43` | `eCmdCacheBattery` | `102` | `0x66` | `eCmdGetNASUsernamePassword` |
| `33` | `0x21` | `eCmdFormatDevice` | `68` | `0x44` | `eCmdForceSingleInitiator` | `103` | `0x67` | `eCmdChkFullDiskAccessOnMac` |
| `34` | `0x22` | `eCmdFormatLUN` | `69` | `0x45` | `eCmdGetOSInfo` | | | |

---

## 4. Complete DAS / USB / Thunderbolt / iSCSI Management Protocol

Disassembling `HAManager::ProcessMgmtReq` (`0x001279b4`) in `runesa.vxe` and the `ESAProtocol::` classes in `DDService.exe` proves the entire SCSI management protocol used by all DAS/SAN Drobos (`5D`, `Mini`, `Gen3`, `5C`, `5D3`, `8D`, `DroboPro`, `B800i`, `B810i`):

### A. SCSI Management CDB Opcodes
| CDB[0] | SCSI Command | `DDService.exe` Class | `runesa.vxe` Handler | Purpose |
|---:|---|---|---|---|
| **`0x12`** | `INQUIRY` (`EVPD=0/1`) | `InquirySCSIRequest` / `VPDInquirySCSIRequest` | Standard SCSI target | Device identification & VPD serial number |
| **`0x5A`** | `MODE SENSE (10)` | `ModeSenseSCSIRequest` | `HAManager::modeSense` (`0x0011fe28`) | Read Drobo vendor Mode Page **`0x3A`** (`0x7A` with SPF bit) subpages `0x01`–`0x3A` |
| **`0x55`** | `MODE SELECT (10)` | `ModeSelectSCSIRequest` | `HAManager::modeSelect` (`0x0011ec58`) | Write Drobo settings (`ESASystemSettings`, `ESAOptions`/`2`, `ESASetCHAP`, etc.) |
| **`0xEA`** | **Drobo Vendor-Unique** | `ESAVendorUniqueSCSIRequest` / `ESASystemOperationRequest` | `HAManager::vendorUnique` (`0x001271dc`) → `systemOperation` (`0x00121e78`) | `CDB[1] = 0x10` or `0x11`, **`CDB[3] = ESA_SYSOPID`** (`1..128`) |

### B. All 21 Vendor Mode Page `0x3A` (`0x7A`) Subpage Codes (`DDService.exe` `0x004ddb6c`–`0x004e1252`)

| Subpage | `ESAProtocol::` Parser Class | Subpage | `ESAProtocol::` Parser Class | Subpage | `ESAProtocol::` Parser Class |
|---:|---|---:|---|---:|---|
| **`0x01`** | `ESAConfigurationInfo` | **`0x09`** | `ESAStatusInfo` *(includes `readonlyMode`!)* | **`0x35`** | `ESASlotInfo2` |
| **`0x02`** | `ESACapacityInfo` / `PT` | **`0x11`** | `ESADiskPackInfo` | **`0x36`** | `ESAPowerSupply` |
| **`0x03`** | `ESASlotInfo` | **`0x15`** | `ESALUNMappingInfo` | **`0x37`** | `ESAFanInfo` |
| **`0x04`** | `ESALUNInfo` / `2` | **`0x30`** | `ESAOptions` | **`0x38`** | `ESAControllerCard` |
| **`0x05`** | `ESASystemSettings` | **`0x31`** | `ESAOptions2` | **`0x39`** | `ESAExpanderInfo` |
| **`0x06`** | `ESAProtocolVersion` | **`0x32`** | `ESAModePageB1200NetworkInterfaces` | **`0x3A`** | `ESABatteryInfo` |
| **`0x08`** | `ESAFirmwareInfo` | **`0x33`** | `ESASystemInfo` | *(std)* | `ESAGetKernelInterfaceInfo` |
| | | **`0x34`** | `ESASystemPerformance` | | |

### C. Key `ESA_SYSOPID` Operations (`CDB[0] = 0xEA`, `CDB[1] = 0x10/0x11`, `CDB[3] = SysOpID`)

All 29 named `ESA_SYSOPID_*` operations implemented in `HAManager::systemOperation` (`0x00121e78`):
- **Firmware & Diagnostics:** `ESA_SYSOPID_INSTALL_FIRMWARE` (`112` / `0x70`), `ESA_SYSOPID_GET_FIRMWARE_STATUS` (`113` / `0x71`), `ESA_SYSOPID_UPLOAD_DIAGS` (`1`/`3`/`4`), `ESA_SYSOPID_DO_ESA_LOCKEDDIAGS`, `ESA_SYSOPID_USER_EVENT_LOG` (`34` / `0x22`), `ESA_SYSOPID_POST_USER_EVENT` (`35` / `0x23`), `ESA_SYSOPID_CRASH_ESA` (`5`).
- **LEDs & Identification:** `ESA_SYSOPID_IDENTIFY_ESA` (Blink Lights), `ESA_SYSOPID_SET_CAPACITY_LEDS` (**direct 10-LED blue gauge override!**), `ESA_SYSOPID_SET_DIM_LEVEL`, `ESA_SYSOPID_GET_DIM_LEVEL` (`33` / `0x21`).
- **Power & Admin:** `ESA_SYSOPID_SHUTDOWN_ESA`, `ESA_SYSOPID_POWER_OFF_ESA`, `ESA_SYSOPID_STANDBY_ESA`, `ESA_SYSOPID_RESTART_ESA`, `ESA_SYSOPID_CLEAR_BAD_SHUTDOWN`, `ESA_SYSOPID_SET_FLASHCONFIG` (`15` / `0x0F`), **`ESA_SYSOPID_RUN_ESA_COMMAND`** (`6` — passes arbitrary `runesa.vxe` CLI strings through `DebugProxy::passData` when `InLabMode() == 1`!).
- **LUN & Formatting:** `ESA_SYSOPID_CREATE_LUN`, `ESA_SYSOPID_DELETE_LUN` (`17`/`19`), `ESA_SYSOPID_AUTO_LUN_CREATE` (`20`), `ESA_SYSOPID_RESIZE_LUNS`, `ESA_SYSOPID_FORMAT_ESA`, `ESA_SYSOPID_FORMAT_FILE_SYSTEM`, `ESA_SYSOPID_PARTITION_FORMAT_ESA`, `ESA_SYSOPID_GET_FORMAT_CMD_STATUS`, `ESA_SYSOPID_GET_NEXT_UNIQUE_LUN_ID`, `ESA_SYSOPID_SET_USED_CAPACITY`, `ESA_SYSOPID_ACCESS_GUI_DATA`.

### D. How `Ctrl+Alt+Shift+R` Read-Only Mode Actually Works on the Wire
1. Pressing `Ctrl+Alt+Shift+R` in `Drobo Dashboard.exe` triggers `AdvancedToolsPresenter::OnReadOnlyMode()`.
2. Dashboard dispatches **`CmdID 17` (`eCmdSetFlashConfig`)** / `ESA_SYSOPID_SET_FLASHCONFIG` to toggle **`FlashConfigData::ReadOnly`** (`0x006f2d20` in `runesa.vxe`, persisted in `/bd0/FlashConfigData`) — and reads back the active `readonlyMode %d` status bit in Mode Page `0x3A` subpage `0x09` (`ESAStatusInfo`).
3. Inside `runesa.vxe`, `SystemManager::LoadDiskPackReadOnly()` (`0x001ce3f0`) sets the disk-pack read-only flag (`[SystemManager + 0x1c9] = 1`), identical to running **`readonly on`** via the `runesa.vxe` CLI (`readonlyCommandHandler` @ `0x001d42cc`, which discards all disk writes — while `hreadonly 1` discards host writes only).
4. On NAS models (`5N`/`5N2`/`B810n`), `runesa.vxe` also signals `/sbin/nasd` (`icore_control: Received PACK_READ_ONLY message: ReadOnlyFlag=%d`), which mounts the volume read-only and exposes read-only SMB shares.
