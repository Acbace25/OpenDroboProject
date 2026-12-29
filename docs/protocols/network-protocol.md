# Drobo NAS LAN Management Protocol

Verified wire specification for Drobo 5N/5N2 network discovery, telemetry, and management, sourced from live packet captures in [`dashboard/reference/tsak/drobo_vitals.py`](../../dashboard/reference/tsak/drobo_vitals.py) (tested against Drobo 5N firmware `4.3.1-8.126.117497`).

> **Where It Runs:** All three network listeners run inside **`nasd` on the Linux side (`LXFS`)**, NOT inside `vxWorks` or `runesa.vxe`. Reading vitals requires **no authentication/password**.

---

## 1. Ports & Magic Headers

| Port | Transport | Magic (8 Bytes) | Direction / Role |
|---:|---|---|---|
| **UDP 5002** | Broadcast + Unicast | `"DRINETTM"` | **Client Discovery Announce** (306 bytes). **Required before connecting to TCP 5001** — the Drobo registers the announcing client IP and otherwise responds with TCP `RST` on port 5001. |
| **TCP 5000** | Persistent stream | `"DRINASD\x00"` | **Notify / Push Channel.** Device pushes `<ESATMUpdate>` XML status snapshots. **Must stay open** for the duration of a TCP 5001 session. |
| **TCP 5001** | Request / Reply | `"DRINETTM"` | **Command Channel.** Login handshake + `<TMCmd>` XML requests and replies. |

---

## 2. 16-Byte Frame Header (Big-Endian)

Used on both TCP 5000 and TCP 5001:

| Offset | Size | Field | Values |
|---:|---:|---|---|
| `0..7` | 8 B | `magic` | `"DRINETTM"` (TCP 5001) or `"DRINASD\x00"` (TCP 5000) |
| `8` | 1 B | `cmd` | `0x07` Login req / `0x87` Login reply; `0x0A` TMCmd req / `0x8A` TMCmd reply; `0x09`/`0x89` Keepalive; `0x01` DRINASD status push |
| `9` | 1 B | `version` | `0x01` |
| `10` | 1 B | `sub / status` | Sub-code or reply status |
| `11` | 1 B | `pad` | `0x00` |
| `12..15` | 4 B | `payload_len` | Big-Endian `uint32` payload byte count |

---

## 3. Verified Cold-Start Handshake

1. **UDP 5002 Discovery:** Broadcast a **306-byte** `"DRINETTM"` packet (`p[12] = 0xC0`, service ID string `"%x-%d"` at offset `17`) to `255.255.255.255`, subnet broadcast, and the Drobo's unicast IP.
2. **TCP 5000 Open & Hold:** Connect to TCP 5000 and keep the socket open; read pushed `"DRINASD\x00"` frames containing `<ESATMUpdate>` XML (which gives the device's `ESAID` / serial number, firmware version, capacity totals, thresholds `8500`/`9500` permille, `mRelayoutCount`, and per-slot `mSlotsExp` details).
3. **TCP 5001 Login (`cmd = 0x07`):** Send a **220-byte** payload with the ASCII `ESAID` placed in bytes `[0..19]` AND repeated in `[20..39]`, zero-padded to 220 bytes. Wait for `cmd = 0x87` acknowledgement.
4. **TCP 5001 `TMCmd` (`cmd = 0x0A` → `0x8A`):** Send an XML payload **terminated with a trailing NUL byte (`\x00`)** — without `\x00`, `nasd`'s C-string parser returns empty:
   ```xml
   <TMCmd><CmdID>61</CmdID><ESAID>DRB134201A01182</ESAID></TMCmd>\x00
   ```

---

## 4. Verified `CmdID`s (All 104 Mapped in `droboapps-and-dashboard-catalog.md`)

| `CmdID` | Name | Extra XML `<Params>` | Response |
|---:|---|---|---|
| **`30`** | `GetConfig` | `<Params><Network>Network</Network></Params>` | `<DRINasNetworkConfig>` (IP, MAC, link speed/duplex, subnet, gateway, DNS1/2) |
| **`61`** | `GetSysInfo` | *(none)* | XML-escaped `<SysInfo>` (`UpTime`, `Temperature`) |
| **`77`** | `GetUpdate` | *(none)* | Returns installed `<DroboApps>` XML on TCP 5001 (`<Stopped>0</Stopped>` = running) and triggers a fresh `<ESATMUpdate>` push on TCP 5000 |
| **`82`** | `SetTime` | `<Params><Time>epoch</Time><GMTOffset>min</GMTOffset></Params>` | Sets system clock |

---

## 5. Disk Health & Model Identification

### Disk Health Decoding (Verified Against `DDUtils::GetDiskState` in Drobo Dashboard)
From each slot's `<mSlotsExp>` entry in `<ESATMUpdate>`:
1. **Check empty slot first:** `int(mStatus) & 0x80 != 0` → Slot is **Empty**.
2. **Decode health from low nibble of `mDiskState`:** `int(mDiskState) & 0x0F`:
   - `0` → **Good** (e.g., `16 = 0x10`)
   - `1` → **Healed** (e.g., `17 = 0x11`)
   - `2` → **Warning**
   - `3` → **Failed**
   *(Upper bits of `mDiskState` are non-label status flags.)*

### Model Identification via Serial Number (`DDService.exe` `0x004afcf0` Switch Table)
Official Drobo Dashboard (`DDService.exe`) identifies the exact hardware model by parsing the **3-digit hex model code at `serial[7:10]`** (`strtol(serial[7:10], NULL, 16)`):
e.g., `001=Gen1`, `002=Gen2`, `004=DroboPro`, `005/00A=Drobo S`, `007=Drobo FS`, `009=ProFS`, `00B=B800i`, `00C=B800fs`, `010=B1200i`, `017=5D`, `019=Mini`, **`01A=5N`**, `01C=B810i`, `01D=Gen3`, `020=B810n`, `021=5C`, `022=8D`, **`023=5N2`**, `026=5D3` (`TDA...` = DroboShare). *(See [`all-models-firmware-and-soc-re-atlas.md`](../stock-firmware-analysis/all-models-firmware-and-soc-re-atlas.md) for the complete 21-model table.)*

---

## 6. Drobo Dashboard `3.5.0` (`DDService.exe`) Protocol Blueprint (Phase 5 Reference)

Static inspection of Drobo Dashboard `3.5.0` (`DDService.exe`, C++ RTTI & strings) revealed the full transport, discovery, and SCSI Mode Page map across **all** Drobo families (DAS, NAS, and iSCSI SAN):

- **All 9 Discovery / Wire Magic Tokens:**
  - NAS: `DRINETTM`, `DRINASD`, `DRINASDL`, `DRINASD4`, `FUGINASD` (DroboPro FS / B800fs), `B800FSID`
  - DAS / iSCSI / SAN: `DRIDPROP` (DroboPro), `GORTMGMT` (B810/B1200i management)
- **Transport Sessions (`ESAProtocol::`):** `ATASCSISession`, `ESASCSISession`, `IOCSCSISession`, `NETSCSISession`, `ESANASSession` (`NASHeartbeatThread`) — using standard SCSI CDBs (`InquirySCSIRequest`, `VPDInquirySCSIRequest`, `ModeSenseSCSIRequest`, `ModeSelectSCSIRequest`, `ESAVendorUniqueSCSIRequest`).
- **SCSI Mode Page Parsers (`ESAModePageParser`):** `ESAConfigurationInfo`, `ESACapacityInfo`/`PT`, `ESASlotInfo`/`2`, `ESALUNInfo`/`2`, `ESALUNMappingInfo`, `ESADiskPackInfo`, `ESAFirmwareInfo`, `ESAStatusInfo`, `ESASystemInfo`, `ESASystemSettings`, `ESASystemPerformance`, `ESAOptions`/`2`, `ESABatteryInfo`, `ESAFanInfo`, `ESAPowerSupply`, `ESAExpanderInfo`, `ESAControllerCard`, `ESADeviceSerial`, `ESAEventMessage(s)`, `ESASnapshotInfo`, `ESAStateChange`, `ESAGetKernelInterfaceInfo`, `ESAProtocolVersion`, `ESAModePageB1200NetworkInterfaces`, `ESAiSCSIAdmin`, `ESASetCHAP`, `ESASetLUNName`, `ESASetSingleInitiator`, `ESASetUsedCapacity`.
- **NAS UTF-16LE XML Schemas:** `DRINASConfig`, `DRINasAdminConfig`, `DRINasDomainConfig`, `DRINasDroboAppsConfig`, `DRINasDroboLoginLogout`, `DRINasEmailAlertConfig`, `DRINasNetworkConfig`, `ESATMRemoval`, `ESATMUpdate`, `<TMCmdAck>`, and `DO_ESA_LOCKEDDIAGS` (locked diagnostic bundle pull).

---

## 7. Complete `<CmdID>` Table, SCSI Mode Pages & Phase 5 Roadmap

- [x] **Decoded All 104 `<CmdID>` Values (`0..103`), All 21 SCSI Mode Page `0x3A` (`0x7A`) Subpages, All 29 `ESA_SYSOPID` Operations, `Ctrl+Alt+Shift+R` Read-Only Mode, All 52 DroboApps, and the UDP 4999 Built-In SSH Recovery Trigger!** See the full reference in [**`droboapps-and-dashboard-catalog.md`**](droboapps-and-dashboard-catalog.md).
- [x] **Implemented full open-source Dashboard apps under [`dashboard/`](../../dashboard/README.md)!** Zero-dependency **Web Dashboard `v2.1`** ([`dashboard/web/`](../../dashboard/web/README.md)) covering LAN (`TCP 5000–5001`, 36-op binary `B800fs`/`FS`, `DroboShare` OTA) and USB/Thunderbolt SCSI Mode Pages (`0x5A`/`0x55`/`0xEA`, `0x35` SMART) + Multi-Drobo Fleet Switcher + DroboDR Generator + Lifetime Stats, plus native **Android App `v2.4`** ([`dashboard/android/`](../../dashboard/android/README.md)) with Fleet tab & auto-built GitHub Releases `.apk`!
