# Unreleased & Cancelled Drobo Models — Forensic Binary Evidence (`8N`, `B820n`, `B820i`, `8i`, `Chase`, `10slot`, `Bishop+`)

Binary-verified forensic study answering *"What do we actually know about the unreleased Drobo models hidden inside Official Drobo Dashboard and shipped `vxWorks` firmware?"* — strictly separating **byte-verified evidence** from **genuinely unknown hardware details**.

Every address, enum ID, hex product ID, and codename below was verified directly from Official Drobo Dashboard (`1.8.4`–`3.6.1`, `DDService64d` / `DDService.exe` / `Drobo Dashboard.app`), `DroboTBT.kext`, `TrustedDataSCSIDriver.kext`, and shipped `vxWorks` kernels across all 18 firmware families.

---

## 1. The 4 Named Unreleased Models in Official `ESADeviceTypes`

All four appear in `ESADeviceTypes::DeviceTypeStrings` (`DDService64d @ 0x1004d2400`, `DDService.exe @ 0x1d91d0..0x1d91f4`), `ESATransportManager::addDeviceType` (`DDService64d @ 0x1000aaf58`), `DroboDevice::GetMaxSlotCount` (`@ 0x10041cb30`), and (for 3 of the 4) directly inside shipped **Armada XP `vxWorks` `4.2.x`/`4.3.x`** binaries!

| Model | `ESADeviceType` | Serial Hex PID (`serial[7:10]`) | VxWorks `BoardType` & Robot Codename | VxWorks Catchphrase | Bays | Transport / Protocol / Rear Ports | First Seen |
|---|---:|---:|---|---|---:|---|---|
| **Drobo 8N** | **`21`** (`0x15`) | **`024`** (`ESADevice::isEve @ 0x1000749c2`) | **`0x0A` (`10`)**, **`Eve`** (`opTypeIsEve @ 0x0228b5fc` in 5D, `0x0128bfdc` in B810n) | `"Directive?"` *(WALL-E)* | **8** (`HasDiskInBackSlot = false`) | **NAS** (`DroboSWAdapter`, `DNASAutoDiscoveryThread`, `DroboFSDevice` UI, `8slot` art) | Dashboard **`3.2.0`** *(note: `B810n` PID `020` was briefly titled `Drobo 8N` in `2.6.10` before renaming in `2.8.5`!)* |
| **Drobo B820n** | **`22`** (`0x16`) | **`027`** (`isFugi @ 0x100074a12` mask `0x40800009`) | **`0x0B` (`11`)**, **`Krymax`** (`opTypeIsKrymax @ 0x010b0620` in `B810n 4.3.1` & `B810i 2.0.1` `VXI2`) | `"Spin my nipple nuts and send me to Alaska!"` *(Red Dwarf Kryten)* | **8** (`HasDiskInBackSlot = false`) | **Business NAS** (`DroboSWAdapter`, `DNASAutoDiscoveryThread`, `isFugi = true`, `DroboFSDevice` UI, `8slot` art) | Dashboard **`3.2.0`** |
| **Drobo B820i** | **`23`** (`0x17`) | **`028`** (`ESADevice::isB820i @ 0x100074962`) | *Absent from shipped `vxWorks` `opProjectName`* | *(none found)* | **8** (`HasDiskInBackSlot = false`) | **iSCSI SAN** (`EMPAutoDiscoveryThread` `GORTMGMT`, SCSI Inquiry `"b820i           "`, `DroboB810iDevice` UI, `GetMaxVolumes = 255`, **`base3port.png` = 3 rear RJ45 ports**) | Dashboard **`3.2.0`** |
| **Drobo 8i** | **`24`** (`0x18`) | **`02D`** (`ESADevice::isWallE @ 0x100074972`) | **`0x0C` (`12`)**, **`WALL_E`** (`opTypeIsWALL_E @ 0x0228b614` in 5D, `0x0128bff4` in B810n) | `"[Beep, squawk, whirr.]"` *(WALL-E)* | **8** (`HasDiskInBackSlot = false`) | **iSCSI SAN** (`EMPAutoDiscoveryThread` `GORTMGMT`, SCSI Inquiry `"8i              "`, `DroboB810iDevice` UI, `GetMaxVolumes = 255`, **`base4port.png` = 4 rear RJ45 ports!**) | Dashboard **`3.5.0`** |

> **Notable `DRINASD4` Beacon Discovery:** `NetDiscoveryAgent::HandleTimeoutEvent @ 0x1000b26d0` in `DDService64d 3.6.1` parses a **`DRINASD4`** discovery packet with the literal log `"Received NAS Eth4 discovery packet from %s"` — indicating Data Robotics was prototyping **4-Ethernet-port NAS** hardware (possibly for `B820n` / `8N`), mirroring `Drobo 8i`'s 4-port `base4port.png` rear plate.

---

## 2. Three Additional Hidden / Cancelled Prototypes Discovered

1. **`Chase` (Serial Hex PID `01B` / `0x1B`) — Cancelled Shockwave-Era NAS:**
   - Proven in `DDService64d 2.6.10`–`3.6.1`: `ESADevice::isChase() @ 0x1000749d2` (`cmp dword [rdi+0x77c8], 0x1b; sete al`).
   - Whitelisted in both `DNASAutoDiscoveryThread::HandleTimeoutEvent @ 0x10004b993` (`0x000000990C001280`) and `ESANASDevice::InitializeDevice @ 0x10008fb96` (`DroboSWAdapter` — Shockwave NAS stack!).
   - Numerically sits directly between `Drobo 5N` (`01A`, `Shockwave`) and `Drobo B810i` (`01C`, `Heatwave` — *Transformers Rescue Bots* pair!). Never wired into `ESATransportManager::addDeviceType`, so PID `01B` falls through to `ESADeviceType = 0` (`Unknown`).
2. **Orphaned `10slot` Rack/Enterprise Chassis Artwork (`Styles/Default/DetailedStatus/10slot/device.png`, 77,762 B + 9 companion PNGs):**
   - Shipped inside **every** Drobo Dashboard release from `2.5.3` (2013) through `3.6.1` (2021) and loaded into `GLDetailedDeviceStatus` slot `+0x22c0` (`kUIImage_Detailed10SlotDevice` + `back_slot_selector.png`, `power_selector.png`, `fan_selector.png`).
   - Depicts an **8-bay 3.5" front + 2 vertical rear 2.5" SSD bays + dual redundant IEC C14 PSUs + 2 rear fans + 3 rear Ethernet/iSCSI ports (2+1)** chassis.
   - `GLDetailedDeviceStatus::PropertyChanged @ 0x10015bbe2` maps all 24 `ESADeviceTypes` exclusively to `4slot`/`4slot_mini`/`4slot_selectable`/`5slot`/`5slot_selectable`/`8slot`/`12slot` — **`+0x22c0` (`10slot`) is completely unreachable dead code!**
3. **`Bishop+` / `DroboNas+` — Cancelled Enhanced Drobo FS Revision:**
   - Found inside `Drobo S 2.1.5` `VXIM @ 0x75db68..0x75db98`: EVT/DVT/Production board strings pair `Bishop` (`DroboNas` = Drobo FS) & `Kitt` (`Drobo3` = Drobo S Gen 1) with **`Bishop+` (`DroboNas+ Production`)** & **`Irona` (`Drobo4` = Drobo S Gen 2 USB 3.0)** — `Irona` shipped (`00A`), while `Bishop+` was superseded by Armada XP `5N` (`Shockwave`).

---

## 3. Complete Sci-Fi Robot Codename Rosetta Stone (All Shipped + Unreleased Models)

Every modern Drobo hardware project was named after a famous sci-fi robot (verified across `opProjectName`, `bspUsbProductNameAndIDGet`, live Tier 4 QEMU `9.2.0` boots, and `DDService64d`):

| Codename | Model | Status | `ESADeviceType` | Serial PID | VxWorks `BoardType` | True Silicon |
|---|---|---|---:|---:|---:|---|
| `Drobbie` | Drobo Gen 2 | Shipped | `2` | `002` | Legacy | Marvell Orion `88F5182` |
| `Kitt` / `Irona` | Drobo S (Gen 1 / Gen 2 USB 3.0) | Shipped | `4` | `005` / `00A` | Legacy | Marvell Discovery `MV78100` + Xilinx `XC5VLX20T` |
| `Bishop` | Drobo FS | Shipped | `10` | `007` | Legacy | Marvell Discovery `MV78100` |
| **`Bishop+`** | **DroboNas+** | **Unreleased** | — | — | Legacy | Marvell Discovery `MV78100` |
| `Voltron` | DroboElite / B800i | Shipped | `9` / `8` | `008` / `00B` | Legacy | Marvell Discovery `MV78100`/`MV78200` |
| `Fugitoid` | DroboPro FS / B800fs | Shipped | `13` / `12` | `009` / `00C` | Legacy | Marvell Discovery `MV78100`/`MV78200` |
| `Gort` | Drobo B1200i | Shipped | `14` | `010` | MIPS64 | Cavium Octeon `CN56xx` |
| `BumbleBee` | Drobo 5D | Shipped | `5` | `017` | `0x00` | Marvell Armada XP (`MV78460`) |
| `Wheems` | Drobo Mini | Shipped | `6` | `019` | `0x01` | Marvell Armada XP (`MV78130`–`460`) |
| `Shockwave` | Drobo 5N | Shipped | `11` | `01A` | `0x02` | Marvell Armada XP (`MV78460`) |
| **`Chase`** | *(unnamed Shockwave-era NAS)* | **Unreleased** | `0` *(unmapped)* | **`01B`** | *None* | Marvell Armada XP (presumed) |
| `Heatwave` | Drobo B810i | Shipped | `16` | `01C` | `0x04` | Marvell Armada XP (`MV78460`) |
| `Bender` (`4D`) | Drobo Gen 3 | Shipped | `3` | `01D` | `0x05` | Marvell Armada XP (`MV78130`–`460`) |
| `Kryten` | Drobo B810n | Shipped | `15` | `020` | `0x03` | Marvell Armada XP (`MV78460`) |
| `Bev` (`4D`) | Drobo 5C | Shipped | `17` | `021` | `0x06` | Marvell Armada XP (`MV78130`–`460`) |
| `Gerty` | Drobo 8D | Shipped | `18` | `022` | `0x07` | Marvell Armada XP (`MV78460`, 2 GB DRAM) |
| `Baymax` | Drobo 5N2 | Shipped | `19` | `023` | `0x08` | Marvell Armada XP (`MV78460` Rev2) |
| **`Eve`** | **Drobo 8N** | **Unreleased** | **`21`** | **`024`** | **`0x0A`** | Armada XP/next-gen *(no `.tdf` shipped)* |
| `Marvin` | Drobo 5D3 | Shipped | `20` | `026` | `0x09` | Marvell Armada XP (`MV78460`, 2 GB DRAM) |
| **`Krymax`** | **Drobo B820n** | **Unreleased** | **`22`** | **`027`** | **`0x0B`** | Armada XP/next-gen *(no `.tdf` shipped)* |
| *(unnamed)* | **Drobo B820i** | **Unreleased** | **`23`** | **`028`** | *None* | Unknown *(3-port iSCSI, no `.tdf` shipped)* |
| **`WALL_E`** | **Drobo 8i** | **Unreleased** | **`24`** | **`02D`** | **`0x0C`** | Armada XP/next-gen *(4-port iSCSI, no `.tdf`)* |

---

## 4. Honest Boundary — What Remains Unknown

Even with complete Dashboard + firmware binary access, we do **NOT** have (and cannot fabricate):
- Any `.tdf` firmware images, `I2CExpanderTable` / `diskSlotTable` entries, or `TrustedDataSCSIDriver.kext` entries for `8N`, `B820n`, `B820i`, `8i`, `Chase`, `10slot`, or `Bishop+`.
- Exact SoC SKU, RAM size, 1GbE vs 10GbE PHY speed, PMU silicon revision, or physical PCB/enclosure photos (unless prototype engineering units surface in the community).
- **Explicit negative verification:** Zero genuine binary evidence exists for rumored names `Toby`, `Lurch`, `Hulk`, `B1200n`, `B1600`, `12N`, `5N3`, `5D4`, `S2`, `Mini2`, `FS2`, or `Pro2`.
