# Drobo 5D Device-Side USB 3.0 (`PLX USB3380`), Thunderbolt (`Intel DSL3510L`), Mode Pages & `SYSOP` Reference

> **Status:** Binary-verified from unstripped Drobo 5D `4.2.3` (`18,144` VxWorks symbols in `VXIM` + `RTPI` `runesa.vxe`) and Official Drobo Dashboard `3.6.1` macOS/Windows driver analysis.
> **Hardware Covered:** Drobo 5D (`Marvell Armada XP MV78460`, `PLX USB3380` PCIe→USB 3.0 device controller, `Intel DSL3510L` Cactus Ridge Thunderbolt controller, `TI MSP430F2252` PMU).

---

## 1. Dual-Transport Architecture (`USB 3.0` + `Thunderbolt` → `VxWorks` → `runesa.vxe`)

Unlike the NAS models (5N/5N2/B810n) that bridge Linux `dri_dnas` over `mv_sh_mem` to VxWorks, the **Drobo 5D** runs **VxWorks 6.8 + `runesa.vxe` directly across the Armada XP** with **two independent PCIe-attached host-side SCSI/RBC target transports** feeding the same BeyondRAID storage engine (`runesa.vxe` RTP):

```
Host PC / Mac
 ├── USB 3.0 (SuperSpeed 5 Gbps / HighSpeed 480 Mbps / FullSpeed 12 Mbps)
 │     └── PLX USB3380 (PCIe Gen2 x1 → USB 3.0 Peripheral Controller)
 │           └── VxWorks `usbPlxTcdCore.c` (206 symbols)
 │                 ├── `usbTgtRbcModeSense` / `usbTgtRbcModeSense10` (0x22f5248 / 0x22f55e4)
 │                 ├── `usbTgtRbcModeSelect` / `usbTgtRbcModeSelect10` (0x22f50f4 / 0x22f5404)
 │                 └── `usbModeSelect10PayloadToRtp` (0x22fa8c4) ──► `runesa.vxe` RTP
 │
 └── Thunderbolt 1/2 (Dual 10 Gbps ports, PCIe tunneling)
       └── Intel DSL3510L (Cactus Ridge) + host `DroboTBT.kext` (macOS) / `DroboTBT.sys` (Windows)
             └── VxWorks `78X60PCIeChipsetInterface.c` + `PCIeHWInterface.c` + `PCIeTargRbcCmd.c` (99 symbols)
                   ├── `mvInitialiseDMAForPCIeIO` (0x22a2408) — **uses Armada XP XOR DMA engine!**
                   ├── `pcieTargRbcModeSense` / `pcieTargRbcModeSense10` (0x22a0088 / 0x22a01e8)
                   ├── `pcieTargRbcModeSelect` / `pcieTargRbcModeSelect10` (0x22a006c / 0x22a01cc)
                   └── Shared `processSCSIModePage` (0x2294ca8, 984 B) ──► `runesa.vxe` RTP
```

---

## 2. PLX USB3380 USB 3.0 Target Stack (`206` Verified Symbols)

The Drobo 5D connects a **PLX Technology (now Broadcom) USB3380** PCIe-to-USB 3.0 SuperSpeed peripheral controller on the Armada XP PCIe bus, driven by Wind River USB Target Controller Driver (TCD) code compiled into `VXIM` (`usbPlxTcdCore.c`):

| Symbol | Address (`5D 4.2.3`) | Size | Role |
|---|---:|---:|---|
| `usbPlxGetReg` / `usbPlxSetReg` | `0x22d5224` / `0x22d52d8` | `180 B` / `244 B` | Direct MMIO register access to PLX USB3380 BAR0 |
| `usbPlxTcdCreatePipe` | `0x22cf468` | `932 B` | Allocates USB Bulk-In/Bulk-Out/EP0 endpoint pipes |
| `usbPlxTcdCtrlDataInit` | `0x22d2658` | `832 B` | Initializes `USB_PLX_CTRL` / `USB_PLX_DATA` structures & DMA rings |
| `usbPlxTcdCancelErp` | `0x22d04a8` | `552 B` | Cancels pending USB Endpoint Request Packets on host reset |
| `usbPlxResetSpamReconnect` | `0x22d58d8` | `132 B` | Workaround for host USB 3.0 bus-reset storms |
| `usbPlxCheckForResetSpamReconnect` | `0x22d59ac` | `92 B` | Detects repeated SuperSpeed enumeration failures |
| `gUsbPlxTcdVid` / `Pid` / `BcdDevice` | `0x304811a`..`0x3048128` | `2–4 B` | USB Device Descriptor VID (`0x19B9`), PID (`0x4D10`), product/serial strings |
| `getCurrentPlxTcdInterruptStat0/1` | `0x22d7d08` / `0x22d7d14` | `12 B` | Diagnostic IRQ sequence & status ring (`irqSeqno`, `uIrqStat0/1`) |

### SuperSpeed Negotiation & Fallback Behavior (Verified Strings)
The PLX TCD explicitly retries SuperSpeed (`5 Gbps`) enumeration before falling back to High Speed (`480 Mbps`) or Full Speed (`12 Mbps`):
- `INFO: usbPlx - %s: Not super speed so retrying (%u)`
- `INFO: usbPlx - %s: Maximum retries reached - giving up on Super Speed`
- `INFO: usbPlx - Reset: Full speed detected` / `High speed detected` / `Super speed detected`
- `INFO: usbPlx - Reset: Unknown speed of the hardware, with uUsbStat 0x%08X - default to Super speed`

### Why Unplugging USB/Thunderbolt Puts the 5D Into Amber Standby
When both `usbPlx` and `pcieHotplugThread` report host link loss (`pcieHostConnectionLost @ 0x22946d8`), VxWorks transitions the chassis into host-absent standby (spinning down bays, extinguishing drive/capacity LEDs, leaving only the amber power LED) until a host cable re-asserts VBUS / PCIe PERST# (`mv78X60TBPCIeResetIntHandler`).

---

## 3. Intel DSL3510L Thunderbolt / PCIe Target Stack (`99` Verified Symbols)

Rather than bridging Thunderbolt through a SATA-over-Thunderbolt chip, the Drobo 5D exposes the **Marvell Armada XP itself as a custom PCIe Endpoint** behind the **Intel DSL3510L (Cactus Ridge)** Thunderbolt controller, paired with Drobo's host-side kernel driver (`DroboTBT.kext` on macOS, `DroboTBT.sys` on Windows):

| Source Module / Symbol | Address (`5D 4.2.3`) | Size | Role |
|---|---:|---:|---|
| `78X60PCIeChipsetInterface.c` | — | — | Armada XP (`MV78460`) PCIe Endpoint BAR0 & outbound bus-master window driver |
| `PCIeHWInterface.c` / `PCIeTransportIO.c` | — | — | Ring-buffer doorbell & SGL scatter-gather transport over tunneled PCIe |
| `PCIeTargRbcCmd.c` | — | — | SCSI Reduced Block Commands (RBC) & Vendor Mode Page parser over PCIe |
| `activateThunderbolt` | `0x229fb80` | `180 B` | Enables Thunderbolt interface & checks cable/link presence |
| `mv78X60TBPCIeResetIntHandler` | `0x22a1220` | `240 B` | ISR handling Thunderbolt PCIe PERST# assert/deassert hotplug events |
| `mvInitialiseDMAForPCIeIO` | `0x22a2408` | `940 B` | Initializes **Armada XP hardware XOR DMA engine** for zero-copy PCIe host transfers (`"Thunderbolt transport is using the XOR engine"`) |
| `pcieDmaTransferWithSGLAsync` | `0x2293410` | `44 B` | Asynchronous host↔Drobo DMA scatter-gather transfer |
| `pcieCompletionThread` | `0x2298568` | `2,428 B` | Completes host PCIe I/O carriers and rings outbound MSI/doorbell interrupt |
| `pcieHotplugThread` | `0x229c714` | `852 B` | Monitors cable attach/detach and calls `pcieInterfaceSleep` (`0x229fcfc`) |
| `pcieExposeNewLUN` | `0x229f9b8` | `128 B` | Publishes BeyondRAID virtual LUNs (up to 64 TiB thin-provisioned) to `DroboTBT` |

### Host-Side `DroboTBT.kext` / `DroboTBT.sys` Interaction
- **PCIe Vendor/Device Matching:** The host driver binds to the Armada XP PCIe Endpoint exposed across the Thunderbolt tunnel (`PCIe BAR0` + outbound DMA bus-master window via `pcieBar0Access @ 0x229fe8c` and `pcieCloseBusMasterMappingWindow @ 0x22933c0`).
- **Dual-Mode Storage + Control:** Just like USB Mass Storage (`usbTgtRbc*`), `DroboTBT` presents a standard OS SCSI block device while tunneling **Drobo Vendor SCSI Mode Pages (`0x3A` / `0xEA` / `0x3E` / `0x3F`)** through `pcieTargRbcModeSense10` (`0x22a01e8`) and `pcieTargRbcModeSelect10` (`0x22a01cc`) into the shared `processSCSIModePage` (`0x2294ca8`).
- **macOS Limitation:** Because `DroboTBT.kext` is an unsigned/legacy kernel extension incompatible with modern Apple Silicon SIP policies without lowered security, **USB 3.0 (`PLX USB3380`) is the recommended zero-driver connection** on modern macOS, Windows, and Linux — both transports expose the exact same SCSI Mode Pages and `SYSOP` command plane!

---

## 4. Shared SCSI Mode Page & `ESA_SYSOPID_*` Control Plane

Both USB 3.0 and Thunderbolt funnel management requests into `processSCSIModePage` (`0x2294ca8`, `984 B`) and `usbModeSelect10PayloadToRtp` (`0x22fa8c4`, `592 B`), which dispatch **33 documented `ESA_SYSOPID_*` operations** inside `runesa.vxe` (the DAS equivalent of the NAS `TMCmd` TCP 5001 protocol):

| Category | Verified `ESA_SYSOPID_*` Commands (`5D 4.2.3`) |
|---|---|
| **Diagnostics & Console (`SYSOP 0x0A`)** | `ESA_SYSOPID_RUN_ESA_COMMAND` (*executes VxWorks/RTP CLI commands over USB/TB!*), `ESA_SYSOPID_DO_ESA_LOCKEDDIAGS`, `ESA_SYSOPID_UPLOAD_DIAGS`, `ESA_SYSOPID_USER_EVENT_LOG`, `ESA_SYSOPID_POST_USER_EVENT`, `ESA_SYSOPID_CRASH_ESA` |
| **Power & Standby** | `ESA_SYSOPID_SHUTDOWN_ESA`, `ESA_SYSOPID_POWER_OFF_ESA`, `ESA_SYSOPID_RESTART_ESA`, `ESA_SYSOPID_STANDBY_ESA`, `ESA_SYSOPID_CLEAR_BAD_SHUTDOWN` |
| **LEDs & Front Panel** | `ESA_SYSOPID_IDENTIFY_ESA`, `ESA_SYSOPID_SET_DIM_LEVEL`, `ESA_SYSOPID_GET_DIM_LEVEL`, `ESA_SYSOPID_SET_CAPACITY_LEDS`, `ESA_SYSOPID_SET_USED_CAPACITY` |
| **Firmware & Flash Config** | `ESA_SYSOPID_INSTALL_FIRMWARE`, `ESA_SYSOPID_REVERT_FIRMWARE`, `ESA_SYSOPID_GET_FIRMWARE_STATUS`, `ESA_SYSOPID_SET_FLASH_CONFIG` / `ESA_SYSOPID_SET_FLASHCONFIG`, `ESA_SYSOPID_ACCESS_GUI_DATA` |
| **LUN & Volume Management** | `ESA_SYSOPID_CREATE_LUN`, `ESA_SYSOPID_AUTO_LUN_CREATE`, `ESA_SYSOPID_DELETE_LUN`, `ESA_SYSOPID_RESIZE_LUNS`, `ESA_SYSOPID_FORMAT_ESA`, `ESA_SYSOPID_PARTITION_FORMAT_ESA`, `ESA_SYSOPID_FORMAT_FILE_SYSTEM`, `ESA_SYSOPID_GET_FORMAT_CMD_STATUS`, `ESA_SYSOPID_GET_NEXT_UNIQUE_LUN_ID` |

### `SYSOP 0x0A` (`ESA_SYSOPID_RUN_ESA_COMMAND`) as a First-Class Console Surface
On USB-connected 5D / 5C / 5D3 / 8D units, OpenDrobo's `dashboard/drobo_das_client.py` and `tools/drobo_5d_diag.py` send SCSI `MODE SELECT (10)` with Mode Page `0x3A` and `SYSOP` opcode `0x0A` (`ESA_SYSOPID_RUN_ESA_COMMAND`), which invokes `HAM: ESA_SYSOPID_RUN_ESA_COMMAND` inside `runesa.vxe` — providing full read-only diagnostics (`listSlots`, `capacity`, `showPMUState`, `showBattState`, `showPMUTemps`, `SmartStatus`) and LED dimming (`ESA_SYSOPID_SET_DIM_LEVEL`) **without opening the chassis or soldering UART0**.

For physical UART0 serial access (JP3/J3, `115200 8N1`), `VXIM` exposes `mvConsoleTtyGet` (`0x206b2c8`), `shellConsoleInit` (`0x21c0edc`), `consoleLogin` (`0x21c35f8`), and `ipcom_vxshell_add_cmd` (`0x210ca34`).

### Note on QEMU Emulation Scope
Emulating the 5D's **PLX USB3380** and **Intel DSL3510L** PCIe endpoints inside full-system `qemu-system-arm` is **not required** for practical 5D workflows or firmware verification because:
1. All BeyondRAID storage logic (`runesa.vxe`), MSP430 PMU firmware (`Tier 1`), and `understandLayout` / SuperCompatible verification (`Tier 3`) run independently of the host USB3/TB PHY.
2. Full Official Drobo Dashboard & OpenDrobo Dashboard interaction is already emulated at the protocol layer in [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) (`47`-opcode `TMCmd` parity across all 21 models).
