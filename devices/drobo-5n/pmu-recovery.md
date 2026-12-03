# PMU Failure Diagnosis & TI MSP430 (`MSP430F2252`) Reflash & Rescue Guide

Verified troubleshooting, forensic dump, and repair workflow for dead/boot-looping **Drobo 5N, Drobo 5D, Drobo 5N2, and Drobo 5D3** motherboards caused by **TI MSP430 PMU flash corruption**, sourced from former Drobo Engineering Lead Douglas ([`logs/Messages from Drobo eng and reddit man.txt`](logs/Messages%20from%20Drobo%20eng%20and%20reddit%20man.txt)), [`logs/Serial_LOG3.txt`](logs/Serial_LOG3.txt), [`firmware/pmu/`](firmware/pmu/README.md), and **Acbace25's live 4-board rescue bench (`1× 5D` + `1× 5N` + `2× 5N2`)**.

> [!IMPORTANT]
> **Active Main Project Focus (`TI MSP-FET430UIF` + `MSP-TS430DA38 Rev 1.3`):**
> On **2026-12-04**, we physically verified on Drobo 5D teardown photos that **`U30` is a Texas Instruments `MSP430F2252` (38-pin TSSOP `DA` package)** with an unpopulated **14-pin (`2×7`) TI JTAG / Spy-Bi-Wire header (`J18`)** right next to the Apacer eUSB DOM ([`../drobo-5d/photos/14.jpg`](../drobo-5d/photos/14.jpg)), AND proved that 5D `4.2.3` `Pmu_DVT_Firmware` (`App_v122`) is **100.000% byte-for-byte identical (`0/10,304` diffs)** to 5N [`PMU_Full_v307a.txt`](firmware/pmu/PMU_Full_v307a.txt)!
>
> We have ordered a **TI `MSP-FET430UIF`** programmer (pairing with our **TI `MSP-TS430DA38 Rev 1.3`** 38-pin TSSOP socket board) to:
> 1. **Dump the exact corrupted MSP430 flash (`0x1000`–`0x10FF` + `0xC000`–`0xFFFF`)** from all **4 dead Drobo motherboards (`1× 5D + 1× 5N + 2× 5N2`)** before touching a single byte — proving the exact corruption signature in the wild!
> 2. **Revive all 4 motherboards** by reflashing `PMU_Full_v307a.txt` (strictly preserving Info Segment A `0x10C0`–`0x10FF`!).
> 3. **Develop & test a permanent brownout-proof "Immortal PMU" patch** for `App_v122` (enabling `SVSCTL` brownout protection & disabling fatal `batteryPanicShutdown` flash erases on dying capacitors, with recalculated CRC-16 at `0xE7FE`) so dead or removed 18650 batteries can never brick Drobo hardware again!

---

## 1. Root Cause & Symptoms

### Why Drobos Enter PMU Boot Loops / Fail to Power On
Drobo 5N/5D3 units rely on a **TI MSP430F1611** Power Management Unit (PMU) microcontroller (and an internal Li-ion backup battery) to supervise power rails, fan speed, LED dimming, and graceful power-loss hibernation. Power brownouts during shutdown or age-related flash corruption can **corrupt the MSP430's App flash image** (leaving it stuck in Failsafe mode or unresponsive), or wear out the MSP430 flash entirely.

> **Complete Machine-Code Root-Cause Proof:** See [**MSP430 PMU Battery Logic & "Dead Drobo" Analysis**](pmu-battery-and-death-analysis.md) for the full disassembly of `PMU_Full_v307a.txt` (`App_v122` + `Failsafe_v3`) proving why **AC power masks dead Li-ion cells (`"unknown, probably <= X.XXXV"`)**, how brownout flash writes (`writeInfoC` @ `0xDD78` with zero `SVSCTL` guard) corrupt Info Flash, why Failsafe locks the fan constant and blinks the rear power LED (`P4.6`) dimly/rapidly, and why **the 5N/5D3 unified PMU binary targets the TI MSP430F22xx family (`ADC10` + `USCI_A0` + Spy-Bi-Wire + 64-byte Info Segments D/C/B/A)**.

> **CRITICAL — NEVER Erase Info Segment A (`0x10C0`–`0x10FF`):** `Failsafe_v3` (`0xF382`) reads TI factory 8 MHz DCO calibration bytes at `0x10FC`–`0x10FF` to drive the flash timing generator (`FCTL2 = 0xA599`, `8 MHz / 26 = 307.7 kHz`). Erasing `0x10C0`–`0x10FF` drops DCO to 1 MHz (`38.5 kHz` flash clock — 7× below TI spec!) and causes persistent flash/S-Record corruption errors!

> **Important Note on Battery Replacement:** Simply replacing the internal backup battery does **not** reliably fix a dead or boot-looping PMU once the MSP430 flash is already corrupted. Reflashing the MSP430 chip directly (below) — AND replacing the flat Li-ion cell so it does not re-corrupt on the next power outage — is the recommended recovery method.

### Diagnostic Symptoms (UART0 `JP3` @ 115200 8N1)
- **Totally dead / fan spins only, no serial output:** MSP430 fails to release main SoC power rails.
- **Boot loop with empty PMU replies:** U-Boot prints:
  ```text
  Checking PMU Version and Status...
  pmuCmd: "V" --> ""
  pmuCmd: "Y" --> ""
  ```
  *(Healthy output looks like `V --> "1.0.0x307A"` and `Y --> "0x0682,11:34.06,0,0,0"`.)*
- **VxWorks boot-loop cascade:** Repeated `Attempt to Send PMU Debug Cmd "@." has Failed (-2000)`, VxWorks reads `AC=0.-01V, Batt=0.-01V`, assumes `Running on DC Power`, sets disk slot count to `0`, hibernates caches to `/bd0`, and triggers `Sending SYS_RESET Signal to PMU`.
- **S-Record loop (also reported on 5N2):** `SRec [0] response indicates that the Download was corrupted '#' (== 0x23) / Retry S0-record` — VxWorks attempting and failing to update the PMU over UART2.
- *(Also check crashlogs for **CPU over-temperature**, e.g. `CPU Core Temp: 104 C`, which indicates thermal damage or a stalled fan rather than PMU flash corruption alone.)*

---

## 2. Step-by-Step MSP430F1611 Reflash Procedure

### Step 1 — Dump Original MSP430 Flash Before Writing
Using a **TI MSP430 LaunchPad** (Spy-Bi-Wire / JTAG) and **TI UniFlash GUI**:
1. **Halt the main Armada XP CPU in U-Boot** (press Enter at UART0 `JP3`, see [`serial-and-uboot.md`](serial-and-uboot.md)) if the board powers up, so the main SoC isn't actively talking to the MSP430 over UART2 while flashing.
2. **Take a full backup dump** of the MSP430's existing memory before erasing anything.

### Step 2 — Flash the Official Combined Image (`PMU_Full_v307a`)
Official MSP430 firmware images are archived right in [`firmware/pmu/`](firmware/pmu/README.md):
- **Recommended image:** [`PMU_Full_v307a.txt`](firmware/pmu/PMU_Full_v307a.txt) (TI-TXT format for UniFlash) or [`PMU_Full_v307a.srec`](firmware/pmu/PMU_Full_v307a.srec) (Motorola S-Record).
- Confirmed by Douglas to be the exact unified build used on **both Drobo 5N and Drobo 5D3**, containing:
  - `@1000` + `@C000`: App `v122` (`0x7A`) — also archived separately as [`App_v122.txt`](firmware/pmu/App_v122.txt) / `.srec`
  - `@1080` + `@E800` + `@FFE0`: Failsafe `v3` (`0x3000`) + interrupt vectors — also archived separately as [`Failsafe_v3.txt`](firmware/pmu/Failsafe_v3.txt) / `.srec`
- Verify the write succeeded, **click `Run` in TI UniFlash before disconnecting power** *(UniFlash leaves the MSP430 in a suspended halt state right after programming — cutting power without resuming can leave the unit stuck spinning fans with no boot!)*, power-cycle cleanly, and check UART0 for `pmuCmd: "V" --> "1.0.0x307A"`.
- **Additional Field Tips (Verified):**
  - On a totally silent fan-only boot hang, **erasing MSP430 info segment `0x1000`** breaks the silent hang and lets the Armada XP progress into UART0 serial output (still requires full `PMU_Full_v307a` reflash to clear PMU status loops).
  - After reboot, MSP430 info-memory bytes at `0x1040` and `0x1070` change during normal runtime status logging. If flash verification fails repeatedly, the MSP430F1611 chip itself may have flash wear and require hot-air replacement.
  - **Backup Battery Cell:** The shrink-wrapped internal Li-ion battery contains a small inline protection/charge-control PCB that can be transferred onto a matching off-the-shelf Li-ion cell if rebuilding a flat pack.
