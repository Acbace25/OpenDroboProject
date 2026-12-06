# TI `MSP430F2252` Spy-Bi-Wire Read-Only Dumper & Forensic Checker (`tools/msp430-pmu/`)

Zero-dependency Python 3 utility for safely dumping and analyzing the **TI `MSP430F2252`** PMU flash on dead **Drobo 5N2, Drobo 5N, and Drobo 5D** motherboards **before** erasing or reflashing with TI UniFlash.

> **Full Hardware Wiring, Blue Isolation Jumper Discovery & Dead-5N2 Forensic Proof:**
> See [**`devices/drobo-5n2/hardware-recovery/README.md`**](../../devices/drobo-5n2/hardware-recovery/README.md) and [**`devices/drobo-5n/pmu-recovery.md`**](../../devices/drobo-5n/pmu-recovery.md).

---

## Why This Tool Exists

1. **Strictly Read-Only Backup Before Flashing:** Never erase a dead Drobo's `MSP430F2252` without first dumping Info Flash (`0x1000`–`0x10FF`, including factory DCO calibration at `0x10F8`–`0x10FF`) and Main Flash (`0xC000`–`0xFFFF`).
2. **Bypasses `MSP430Flasher.exe` Silent-Exit Quirks:** Calls TI's official `MSP430.dll` v3 (bundled with TI UniFlash) directly via `ctypes` using verified `SPYBIWIRE_IF` (`1`) + `SLOW` (`2`) speed and auto-sensed external target voltage (`VCC_TARGET` ~`2.97 V`).
3. **Instant Forensic Health Check:** Immediately decodes Info Segment D (App version), Info Segment B (Failsafe header), Info Segment C (`0x1040`–`0x107F` brownout abort check), Info Segment A (`0x10F8`–`0x10FF` factory DCO calibration), App CRC-16 (`0xE7FE`), Failsafe CRC-16 (`0xFFDE`), and `validateAppCRC` (`0xF32C`).

---

## Usage

### 1. Live Strictly Read-Only Dump (Windows + TI UniFlash + `MSP-FET430UIF`)

1. Install **TI UniFlash** (tested with `9.7.2`).
2. **Windows 11 `MSP-FET430UIF` Driver Tip:** If Device Manager shows a generic USB serial device or UniFlash reports `No USB FET was found`, manually update the COM port driver from:
   ```text
   C:\ti\uniflash_9.7.2\deskdb\content\TICloudAgent\win\ccs_base\emulation\drivers\msp430\USB_CDC\msp430tools.inf
   ```
   so it switches to **`MSP-FET430UIF - CDC`**.
3. **REMOVE the adjacent 2-pin BLUE ISOLATION JUMPER** on the Drobo board, plug in the 12 V brick, wire the 4 Spy-Bi-Wire pins (see [`devices/drobo-5n2/hardware-recovery/README.md`](../../devices/drobo-5n2/hardware-recovery/README.md)), and run:

```powershell
python tools\msp430-pmu\msp430_sbw_dump.py --prefix 5N2_board1 --out-dir dumps
```

### 2. Offline Forensic Analysis of Existing `.bin` Dumps

```powershell
python tools\msp430-pmu\msp430_sbw_dump.py --analyze-only dumps\5N2_board1_info.bin dumps\5N2_board1_main.bin
```
