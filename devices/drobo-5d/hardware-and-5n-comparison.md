# Drobo 5D ("Bumblebee") Hardware & Drobo 5N ("Shockwave") Comparison

Byte- and machine-code-verified comparison between the **Drobo 5D ("Bumblebee", FW `4.2.3`)** and **Drobo 5N ("Shockwave", FW `4.2.1`)**, extracted directly from unstripped `vxWorks` (`29,564` symbols), ROMFS-embedded `runesa.vxe` (`10,611` symbols), and `UBBB.bin` (`4.1.3`).

---

## 1. Why Drobo 5N and Drobo 5D Reject Each Other's Disk Packs (Machine-Code Proof!)

If you move a healthy disk pack from a Drobo 5N into a Drobo 5D (or vice versa), the unit immediately refuses the pack as incompatible. **Underneath, the BeyondRAID storage engine is `99.65%` identical** — the rejection is an intentional **storage-family version gate** enforced inside `DiskPackManager::understandLayout()`.

### Disassembly Proof (`DiskPackManager::understandLayout` & `DIS::packViable`)

Every BeyondRAID pack stores a 32-bit `layout_version = (major << 16) | minor` (logged as `disk pack layout <major>/<minor> is UNDERSTOOD` vs. `NOT UNDERSTOOD`), where **`major`** identifies the Drobo product family:

| `major` | Family | Typical Models | Virtual Storage Presentation |
|---:|---|---|---|
| **`0`** (`0x0000xxxx`) | **DAS (Direct-Attached)** | Gen2, Drobo S, Gen3, Mini, **5D**, 5C, 5D3, 8D | Raw SCSI block LUN(s) formatted by the host OS (**NTFS**, **HFS+**, **APFS**, **exFAT**, **ext4**); supports multiple thin-provisioned LUNs |
| **`1`** (`0x0001xxxx`) | **iSCSI / SAN** | DroboPro, B800i, B810i, B1200i | Raw iSCSI block LUNs |
| **`2`** (`0x0002xxxx`) | **NAS (Network-Attached)** | Drobo FS, B800fs, **5N**, 5N2, B810n | Single internal `64 TiB` GPT + **ext4** LUN mounted by embedded Linux and shared via SMB/AFP |

Disassembling `DiskPackManager::understandLayout()` in **both** unstripped `runesa.vxe` binaries proves the exact whitelist each device accepts:

| Binary | Function Address | Native Layout Written | Additional Whitelisted Migration Layouts | Rejects |
|---|---|---|---|---|
| **Drobo 5N (`4.2.1`)** `runesa.vxe` | `0x000903B8` (`DIS::packViable` @ `0x000944E4`) | **`2/18`** (`0x00020012`) | `2/3`, `2/5`, `2/9`, `2/11`, `2/12`, `2/14`, `2/15` (**Major `2` only**) | All `0/xx` (5D/DAS) & `1/xx` (iSCSI) packs |
| **Drobo 5D (`4.2.3`)** ROMFS `runesa.vxe` | `0x00095E7C` (`DIS::packViable` @ `0x0009F824`) | **`0/34`** (`0x00000022`) | `0/23`, `0/26`, `0/27`, `0/30`, `0/31`, `0/32`, `0/33`, `0/36` (**Major `0` only**) | All `2/xx` (5N/NAS) & `1/xx` (iSCSI) packs |

### Why It Matters for Hardware-Free Recovery (`beyondraid/recovery/`)

Comparing all non-zero C++ symbols between **5N `4.2.1` `runesa.vxe`** and **5D `4.2.3` ROMFS `runesa.vxe`** (extracted from `4.2.3/unpacked/vxWorks` at offset `0x00303278`, size `11,898,048 B`):
- **`10,397` shared C++ symbols** out of `10,433` non-zero symbols on 5N (**`99.65%` identical!**).
- Only **`36` symbols are 5N-only** (almost all Linux AMP IPC hooks such as `sendChunkToLx` and `lxShutdown`), and **`61` symbols are 5D-only** (USB/Thunderbolt SCSI target hooks).
- Core BeyondRAID structures and parity solvers are **identical down to exact function byte size**:
  - `CATEntry::Dump` — **`236 B`** on both 5N and 5D
  - `ZoneManager::RecoverDRStripeBlockPrimary` — **`2,052 B`** on both 5N and 5D
  - `ZoneManager::RecoverDRStripeBlockWithData` — **`5,912 B`** on both 5N and 5D
  - `DataWindow::buildXOR2DWindows` — `3,028 B` (5N) vs. `3,036 B` (5D)

**Bottom line for recovery:** The underlying `DIS`, `RMMD`, `ZoneTabl`, `Zone 0 InfoTabl`, `CATLooku`, `7-byte CATEntry`, SDR XOR, and DDR Row-Diagonal Parity (`DRStripe4/5`) formats are the same BeyondRAID core! The **only** practical difference when recovering a 5D disk pack is **what lives inside the reconstructed virtual block device(s)**:
- **Drobo 5N** always creates one internal GPT + **ext4** volume (`volume 0`).
- **Drobo 5D** exposes raw block LUN(s) directly to Windows/macOS, so the virtual LUN will contain **GPT/MBR + NTFS, HFS+, APFS, or exFAT** (and may have multiple thin LUNs if the user enabled multi-volume formatting in Drobo Dashboard).

---

## 2. Byte-Verified Hardware Comparison: Drobo 5D vs. Drobo 5N

Both units share the Marvell **Armada XP** 5-slot platform (`bspCheckPlatformIs5Slot` @ `0x02073F34` on 5D `4.2.3`) and even share the exact same backplane PCB (`"Bumblebee & Shockwave BP V4.0"`).

### A. What Is **100% Byte-Identical** Between 5D and 5N

| Subsystem | 5D `4.2.3` `vxWorks` Symbol & Address | Verified Value / Behavior | Matches 5N `4.2.1`? |
|---|---|---|---|
| **5-Bay Red/Green LEDs & Bay Power/Detect** | `I2CExpanderTableBumblebee` @ `0x02F35D1C` (`16 B`) & `slotToI2CExpanderTableBumblebee` @ `0x02F35D2C` (`240 B`) | `i2c-1 0x20` (PCA9555, active-LOW bay LEDs) + `i2c-1 0x23` (PCA9555, bay power & drive detect) | ✅ **Byte-for-byte identical** |
| **10 Blue Capacity-Gauge LEDs** | `bspBlueLedMap` @ `0x02F34D50` (`20 B`) | `[0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` on `i2c-0 0x21` (PCA9555, active-HIGH) | ✅ **Byte-for-byte identical** |
| **Board Identity SEEPROM** | `seepromInstalledList` @ `0x02F354EC` (`28 B`) | `i2c-0 0x50` (8 KiB, 2-byte address AT24C64) | ✅ **Byte-for-byte identical** |
| **Power Management Unit (PMU)** | `PMUDevName` @ `0x02F36F98` (`"/tyCo/2"`), `Pmu_DVT_Firmware` @ `0x02F36FF0` (`2,548 B`) | TI **MSP430F1611** over UART2 (`38400 8N1`), same ASCII command/telemetry protocol ([`pmu-msp430-protocol.md`](../drobo-5n/pmu-msp430-protocol.md)) | ✅ **Identical** |
| **Internal Boot Storage** | `UBBB.bin` (`4.1.3`), `vxWorks` strings | **Internal eUSB DOM** (`"Drobo eUSB Boot"`, `hibHdr`, `amitHistory`) + **16 MB SPI Flash** (`"SPANSION S25FL128"`) | ✅ **Same boot architecture** |
| **`.tdf` Firmware Validation** | `flashCheckHeader` @ `0x0228953C`, `flashCheckSignature` @ `0x0228973C`, `imageKey` @ `0x02F45708` | IEEE CRC-32 + `0x18812005 ^ payload_crc ^ payload_size ^ build_tag` (zero RSA/ECDSA) | ✅ **Identical formula & key** |

### B. Exact Verified Differences (5D vs. 5N)

| Feature | Drobo 5N ("Shockwave") | Drobo 5D ("Bumblebee") |
|---|---|---|
| **OS Architecture** | Dual-OS AMP: VxWorks 6.8 (CPU 0) + Linux 3.2.96 (CPUs 1–3) + `SHMQueue` IPC | **Single-OS monolithic VxWorks 6.8** (`e_entry = 0x02000000`); no Linux kernel (`LXKI`) or JFFS2 rootfs (`LXFS`) |
| **`runesa.vxe` Packaging** | Separate `.tdf` `RTPI` segment (`11.24 MB` on `4.2.1`) | **Embedded inside `vxWorks` ROMFS** at offset `0x00303278` (`11.90 MB` on `4.2.3`) |
| **U-Boot Tag** | `UBSW` (`UBSW.bin`, `shockwave-uboot`) | `UBBB` (`UBBB.bin`, Bumblebee 5D) + `UBWH` (`UBWH.bin`, Wheems Mini) |
| **Host Interface** | 1 GbE Ethernet (owned by Linux `eth0`, SMB/AFP + LAN `TCP 5000–5001` / `UDP 5002`) | **USB 3.0 Target (`PLX Technology USB3380`** over PCIe: `"Registering USB PLX TCD Driver over PCI Bus"`) + **Dual Thunderbolt** (`activateThunderbolt` @ `0x0229FB80`, `tbTargDroboLogin` @ `0x0229F888`) |
| **Thermal Delta Table** | `PMU_DiskTempDelta_5N` @ `0x02F36FDD`: `[4, 4, 4, 1, 0]` °C | `PMU_DiskTempDelta_5D` @ `0x02F36FD8`: **`[7, 1, -2, -4, -4]` °C** |
| **Disk-Pack Layout Major** | **`2/18`** (NAS — single ext4 LUN) | **`0/34`** (DAS — raw SCSI LUN(s), NTFS/HFS+/exFAT) |

---

## 3. Implications for Custom Firmware & Live Debugging on Drobo 5D

Because the Drobo 5D has **no embedded Linux OS or Ethernet port**, its custom-firmware path differs from the 5N:
1. **Unsigned `.tdf` Works Here Too:** `tools/tdf_pack.py` already verifies and round-trips Drobo 5D `4.1.3` and `4.2.3` `.tdf` images byte-for-byte with identical SHA-256 hashes.
2. **Serial Console (`UART0`):** Because VxWorks runs directly on the Armada XP, the board's `UART0` header provides direct U-Boot and `[vxWorks *]#` / `td_debug` (`qwer`) access (pinout & header label to be confirmed during Acbace25's physical 5D teardown!).
3. **Internal eUSB DOM + SPI Flash:** Backing up the internal eUSB DOM (and reading board markings during teardown) will let us verify exact RAM size, CPU stepping, Thunderbolt controller silicon (Intel Cactus Ridge / Light Ridge), and PLX `USB3380` wiring.
4. **Zero-Patch Read-Only Mode (`/bd0/FlashConfigData`) & Cross-Chassis Universal Recovery:** Stock 5D `4.2.3` `runesa.vxe` parses `/bd0/FlashConfigData` (`readonly 1`, `hreadonly 1`, `noscavenging 1`, `nobgthreads 1`). See [**`docs/beyondraid/cross-chassis-and-migration.md`**](../../docs/beyondraid/cross-chassis-and-migration.md) for the complete 8-model `understandLayout()` table, official migration charts, and safe read-only cross-chassis recovery paths!
