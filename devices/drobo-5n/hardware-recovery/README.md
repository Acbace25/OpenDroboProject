# Drobo 5N ("Bumblebee") — Complete Hardware Recovery Guide (`MSP430F2252` Spy-Bi-Wire, Blue Jumper & eUSB DOM)

> [!IMPORTANT]
> **FULL DEAD-TO-DASHBOARD RESURRECTION VERIFIED LIVE (`2026-12-07`):**
> On **Acbace25's hardware bench**, a completely bricked **Drobo 5N (`DRA165101A00178`)** was dumped strictly read-only over Spy-Bi-Wire (`MSP-FET430UIF` + [`tools/msp430-pmu/msp430_sbw_dump.py`](../../../tools/msp430-pmu/msp430_sbw_dump.py)), forensically proven to have the **EXACT SAME 2-byte `0xF32C = 0x0000` corruption** as our dead Drobo 5N2 and Drobo 5D boards (**1-in-65,536 CRC-16 `0xEB52` proof — 4-for-4 across independent boards!**) plus brownout-aborted `Info C`, reflashed with [`PMU_Full_v307a.txt`](../firmware/pmu/PMU_Full_v307a.txt) (protecting Info A), and **booted straight into official Drobo Dashboard (`4.2.1-8.123.114095`) on the very first try!**

> [!WARNING]
> **USE AT YOUR OWN RISK:** Board-level probing/soldering and microcontroller flashing carry real risk of permanent hardware damage. Always dump existing flash first, **NEVER erase Info Segment A (`0x10C0`–`0x10FF`)**, and never connect both `VCC_TOOL` (Pin 2) and external 12 V power simultaneously!

---

## 1. Symptoms of the "Dead Drobo 5N" PMU Brick

A Drobo 5N suffering from the `MSP430F2252` brownout-corruption brick exhibits:
- Rear fan **immediately spins at 100% full speed** on power-on and never slows down.
- Front LEDs either stay **completely dark** or stick on **all-yellow** / endless restart loop.
- No Ethernet link, no Drobo Dashboard detection, no drive spin-up (the Marvell Armada XP main CPU never receives its power-good release from the `MSP430F2252` PMU!).
- **Why Drobo's own software update or pinhole reset can NEVER fix it:** The corruption hits `Failsafe_v3` (`0xE800`–`0xFFFF`, specifically `0xF32C = 0x0000` inside `validateAppCRC`), which runs **before** the main CPU powers on and is outside the `App` flash window (`0xC000`–`0xE7FF`). Only external Spy-Bi-Wire (`SBW`) reflashing can revive the board — and once revived, flashing our **Immortal PMU (`v124`) `.tdf`** prevents it from **ever** happening again!

---

## 2. Exact 1×4 Spy-Bi-Wire (`SBW`) Header (`J11`) & Mandatory Blue Isolation Jumper (`J13` / `U30`)

Direct multimeter continuity probing on physical Drobo **5N, 5N2, and 5D** motherboards (plus independent PCB silkscreen mapping by **[`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N)**) proved that all three Armada XP boards share the **exact same `U30` `TI MSP430F2252` (38-pin TSSOP) + unpopulated 1×4 Spy-Bi-Wire (`SBW`) header (`J11`) + adjacent 2-pin Blue Isolation Jumper (`J13`)**:

- ❌ **`J18` (14-pin `2×7`)** is the **Marvell Armada XP CPU JTAG** header — **zero continuity** to `U30` (`MSP430F2252`).
- ❌ **`J19` (underside 2×4 populated header)** is **NOT** MSP430.
- ✅ **THE REAL MSP430 PROGRAMMING PORT** is **`J11`** (unpopulated 1×4 `0.1"` through-hole header along the board edge right beside `J6`) paired with **`J13`** (the adjacent 2-pin **BLUE ISOLATION JUMPER**)!

![Drobo 1x4 Spy-Bi-Wire header and adjacent 2-pin blue isolation jumper](../../drobo-5n2/hardware-recovery/photos/sbw_header_and_blue_jumper.jpg)

### Exact 1×4 `SBW` Pinout (Reading From Outer Board Edge Inward Toward `J6`)

| Board Pad | Shape / Position | Signal | Direct Continuity to `U30` (`MSP430F2252`) | Idle Voltage (12 V Brick Plugged In, **Blue Jumper OFF**) |
|---:|---|---|---|---|
| **Pad 1** | **Square pad** (closest to board edge) | **`VCC` (`+3.0 V` standby)** | `U30` **Pin 2** (`DVCC`) | **`+2.95–2.97 V`** |
| **Pad 2** | Round pad | **`SBWTCK`** (`TEST`) | `U30` **Pin 1** (`TEST/SBWTCK`) | **`0.00 V`** |
| **Pad 3** | Round pad | **`SBWTDIO`** (`RST/NMI`) | `U30` **Pin 7** (`RST/NMI/SBWTDIO`) | **`+2.88 V`** *(drops to `0.01 V` if Blue Jumper is ON!)* |
| **Pad 4** | Round pad (closest to `J6`) | **`GND`** | `U30` **Pin 4** (`DVSS`) & **Pin 15** (`AVSS`) | **`0.00 V`** |

### Why Removing the 2-Pin BLUE ISOLATION JUMPER Is Mandatory

- **Blue Jumper ON (Normal Run Mode):** Clamps `RST/SBWTDIO` (Pad 3 / `U30` Pin 7) down to **`0.01 V`** (supervisor/reset circuit). Any Spy-Bi-Wire programmer will fail with **`err=5 (Unknown device)`**!
- **Blue Jumper OFF (Spy-Bi-Wire Programming Mode):** Isolates `RST/SBWTDIO` so it rises cleanly to **`+2.88 V`** and `TEST/SBWTCK` sits at **`0.00 V`**, allowing `TI MSP-FET430UIF` / `MSP-FET` to detect **`MSP430F2252_G2544`** immediately.
- **After flashing:** Unplug 12 V power, remove the 4 SBW leads, and **put the 2-pin Blue Jumper back on** before normal booting!

---

## 3. Verified `TI MSP-FET430UIF` Direct 4-Wire Spy-Bi-Wire Wiring

Keep wires **short (`< 15 cm`)** and plug them **directly** into the `MSP-FET430UIF` 14-pin `Target` socket (avoid long ribbon cables + jumper extensions — Spy-Bi-Wire capacitance degrades the fast `SBWTCK` edges).

Looking directly into the `MSP-FET430UIF` male `Target` socket (**notch UP**, Pins `1`/`2` on the **RIGHT**, Pins `13`/`14` on the **LEFT**; top row = ODD `1, 3, 5, 7, 9, 11, 13`, bottom row = EVEN `2, 4, 6, 8, 10, 12, 14`):

| `MSP-FET430UIF` Socket Pin | Programmer Signal | Connect To Drobo 5N 1×4 `SBW` Header | Critical Note |
|---:|---|---|---|
| **Pin 1** | `TDO/TDI` (**`SBWTDIO`**) | **Pad 3** (`U30` Pin 7 `RST/SBWTDIO`) | — |
| **Pin 7** | `TCK` (**`SBWTCK`**) | **Pad 2** (`U30` Pin 1 `TEST/SBWTCK`) | — |
| **Pin 9** | `GND` | **Pad 4** (`GND`, `U30` Pins 4 & 15) | — |
| **Pin 4** | **`VCC_TARGET`** (Voltage Sense) | **Pad 1** (Square pad, `VCC` `+2.97 V`) | **Power Drobo 5N from its own 12 V brick; leave Pin 2 (`VCC_TOOL`) EMPTY!** |

> **Solderless Probe Tip:** You don't even have to solder pins if you have a steady hand or 4-pin 2.54 mm pogo/male header pressed at a slight angle into the 1×4 plated holes — use `--delay 6` on [`msp430_sbw_flash.py`](../../../tools/msp430-pmu/msp430_sbw_flash.py) so you have time to hold the header steady with both hands!

### Windows 11 `MSP-FET430UIF` Driver Fix (UniFlash `9.7.2`)

If UniFlash / `MSP430.dll` reports `No USB FET was found` on Windows 11:
1. Open **Device Manager** → **Ports (COM & LPT)** → right-click the programmer's COM port → **Update driver** → **Browse my computer for drivers**.
2. Point to:
   ```text
   C:\ti\uniflash_9.7.2\deskdb\content\TICloudAgent\win\ccs_base\emulation\drivers\msp430\USB_CDC\msp430tools.inf
   ```
3. Confirm it switches to **`MSP-FET430UIF - CDC`** (firmware `31501001`).

![TI UniFlash auto-detecting MSP430F2252_G2544 over Spy-Bi-Wire](../../drobo-5n2/hardware-recovery/photos/uniflash_detected_msp430f2252.png)

---

## 4. Step-by-Step Dump & Reflash Procedure (Recommended: Automated Python Scripts)

### Step A — Strictly Read-Only Forensic Dump & Info A Backup (MANDATORY!)

Always back up your board's original Info Segment A (`0x10C0`–`0x10FF`, unique factory DCO clock calibration!) and Main Flash BEFORE erasing anything:

```powershell
cd tools\msp430-pmu
py msp430_sbw_dump.py --prefix 5N_backup --out-dir .\backups
```

This saves `5N_backup_info.bin` (`256 B`) and `5N_backup_main.bin` (`16,384 B`) and prints an instant **Drobo MSP430F2252 Forensic Health Check** (checking `App` CRC-16, `Failsafe` CRC-16, `0xF32C`, `Info C` magic `0xD36C`, and `Info A` DCO calibration bytes).

### Step B — Flash Clean Unified PMU Firmware (`PMU_Full_v307a.txt`)

**Option 1 (Fastest & Safest — Hands-Free Countdown + Automatic Info A Lock + 100% Verify):**

```powershell
cd tools\msp430-pmu
py msp430_sbw_flash.py --image ..\..\devices\drobo-5n\firmware\pmu\PMU_Full_v307a.txt --delay 6 --backup-dir .\backups
```

- Automatically locks Info Segment A (`LOCKED_FLASH_ACCESS = 0`), backs up `Info A` before erasing, auto-scans `SBW` and `AUTOMATIC_IF` speeds, erases `Info D/C/B` + `Main`, programs all `16,512` bytes, verifies `100%` byte-for-byte, and proves `Info A` is `100% UNCHANGED`!

**Option 2 (TI UniFlash `9.7.2` GUI):**
1. Click **`Start`** on `Device: MSP430F2252_G2544`.
2. Under **`Settings & Utilities` → `Erase Settings`**, select **`Erase main and information memory`** — **NEVER** select `"Erase main, information and protected information memory"`!
3. Under **`Program`**, browse to [`devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt`](../firmware/pmu/PMU_Full_v307a.txt).
4. Click **`Load Image`**, then **`Verify Image`**.

### Step C — Power Off, Restore Blue Jumper, Boot & Immediately Install Immortal PMU `.tdf`!

1. **Unplug 12 V power**, disconnect the 4 `SBW` leads, and **reinstall the 2-pin Blue Isolation Jumper**.
2. Reconnect your **Apacer eUSB DOM** (see Section 6 if your DOM is missing or corrupt) and Ethernet cable, then plug in 12 V power.
3. Wait ~60–90 seconds for the Drobo 5N to boot cleanly into Drobo Dashboard (**green power LED + bay 1 red** when diskless).
4. **IMMEDIATELY make it permanent ("Immortal PMU `v124`")** via **Drobo Dashboard → Tools → Manual Update** using either:
   - Pure stock `4.2.1` + Immortal PMU: [`../pmu/stock_5N_421_immortal_pmu_v124.tdf`](../pmu/stock_5N_421_immortal_pmu_v124.tdf), OR
   - OpenDrobo Custom Firmware (Immortal PMU + 17-LED + Boot Cylon + optional SuperCompatible & SSH/Extras): [`../custom-firmware/README.md`](../custom-firmware/README.md)!
   - **Never yank 12 V power before installing Immortal PMU `v124`** — stock `App_v122` will re-corrupt `Failsafe_v3` on brownout if the 18650 battery is removed or dead!

---

## 5. Forensic Post-Mortem of Dead Drobo 5N #1 (`DRA165101A00178`) — 2-for-2 Smoking Gun!

Before erasing a single byte, we dumped `5N #1` strictly read-only (`ext_mV=2972`, `SPYBIWIRE_IF`, `SLOW`):

| Memory Region | Address Range | Actual Dead Drobo 5N #1 Dump | Forensic Verdict |
|---|---|---|---|
| **Info Segment D** | `0x1000`–`0x103F` | `App_v120` (`0x0078`), `entry=0xE604` | ✅ Intact |
| **`App_v120` Main Flash** | `0xC000`–`0xE7FF` | Stored CRC `0xB003` == Computed **`0xB003`** | ✅ Intact |
| **Info Segment A** (Factory DCO Cal) | `0x10F6`–`0x10FF` | `B5 8A 7A 8F 86 8E 75 8D BB 86` | ✅ Intact (backed up!) |
| **🔥 Info Segment C** | **`0x1040`–`0x107F`** | **`02 51 07 53 01 A4 00 08 04 D5 04 DE 00 00 FF FF ...`** (**14 / 64 bytes** written; `0x104E`–`0x107F` blank `0xFF`, magic `0xD36C` missing!) | ❌ **Brownout aborted `writeInfoC` mid-write!** |
| **🔥 `Failsafe_v3` `validateAppCRC`** | **`0xF32C`–`0xF32D`** | **`00 00`** (expected **`B2 90`** = `CMP #0xC000, &0x100A`) | ❌ **EXACT SAME 2-BYTE CORRUPTION AS DEAD 5N2 & 5D!** |

### Why `0xF32C = 0x0000` Permanently Bricked This Drobo 5N (1-in-65,536 Proof)

```asm
0xF328: 0E 9A        CMP   R10, R14        ; end >= start?
0xF32A: E8 2B        JNC   0xF2FC          ; if not -> fail
0xF32C: 00 00        <-- CORRUPTED! Was: B2 90 00 C0 0A 10 (CMP #0xC000, &0x100A)
0xF32E: 00 C0        BIC   R0, R0          ; desynchronized instruction stream
0xF330: 0A 10        RRC   R10             ; R10 = 0xC000 (even) -> ALWAYS sets Carry = 0!
0xF332: E4 2B        JNC   0xF2FC          ; ALWAYS branches to permanent Failsafe lockup!
```

- Changing **ONLY those 2 bytes (`0xF32C`: `00 00` → `B2 90`)** restores the Failsafe CRC-16 from `0x6C37` to **`0xEB52` — an EXACT 100% match to the factory CRC stored at `0xFFDE` (`0xEB52`)!**
- Live revival result (`2026-12-07`): quiet normal fan, clean blue LED boot sweep, green power LED + bay 1 red, and **immediate discovery in official Drobo Dashboard (`DRA165101A00178`, `FW 4.2.1-8.123.114095`) over Ethernet!**

![Revived Drobo 5N sweeping blue capacity LEDs on first boot](photos/revived_5n_blue_leds_boot.jpg)

![Revived Drobo 5N ready at green power LED and bay 1 red](photos/revived_5n_ready_red_bay.jpg)

![Revived Drobo 5N online in official Drobo Dashboard over Ethernet](photos/revived_5n_dashboard_online.jpg)

---

## 6. Internal eUSB DOM (`Apacer` / `ADATA IUM01`) & Dual Serial Consoles (`J3` Linux / `J2` VxWorks)

If your Drobo 5N boots past the PMU (quiet fan, front LEDs light) but stalls or loops during VxWorks/Linux boot (for example after a failed software update or dead flash):
- **Internal eUSB DOM (`128 MB` Apacer or `1 GB` FAT16 ADATA `IUM01`, 2.0 mm pitch internal USB header):** Holds the active `vxWorks`, `runesa.vxe`, `LxImage`, `LxFs`, and `Crashlogs/`! Pull it off the motherboard, attach via a cheap 2.0 mm-pitch USB-A header adapter, back up a raw `.img`, and inspect crashlogs or restore a clean `4.2.1` image — see [**Internal eUSB DOM Guide (`../dom/README.md`)**](../dom/README.md).
- **Dual 3.3 V Serial Consoles (`115200 8N1`, 2.54 mm 4-pin headers — pinout verified by `xsrf/Drobo5N`):**
  - **`J3` (populated — Linux UART):** `Pin 1 = 3.3 V (marked)`, `Pin 2 = RX (send to Drobo)`, `Pin 3 = TX (3.3 V from Drobo)`, `Pin 4 = GND`
  - **`J2` (unpopulated — VxWorks UART):** `Pin 1 = 3.3 V (marked)`, `Pin 2 = RX (send to Drobo)`, `Pin 3 = TX (3.3 V from Drobo)`, `Pin 4 = GND`
  - See [**Serial Console & `U-Boot` Guide (`../serial-and-uboot.md`)**](../serial-and-uboot.md).

---

## 7. Non-PMU Motherboard Failure: Dead Marvell `88SE9120` SATA Controller `1.0 V` Rail (`Q1` / `Q2` Repair)

> **Community Hardware Discovery — Credit: [`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N)**
> If your Drobo 5N **powers on and appears in Drobo Dashboard, but refuses to spin up ANY drives** (top bay red, remaining bays dark, and crashlogs on the USB DOM show **`diskInterfaceInitialise: Adapter 1 Init Failed`** → **`Disk Controller Failed to initialise: Forcing system shutdown...`**), the PMU is NOT the culprit — one of the two PCIe Marvell `88SE9120` SATA controllers has lost its **`1.0 V` `VCONT_10` core rail**!

### Verified Drobo 5N SATA Adapter-to-Slot & Power Transistor Map

| VxWorks Adapter | Physical IC & SPI Flash | Bottom-Side `1.0 V` (`VCONT_10`) PNP Pass Transistor | Drive Slots Served |
|---:|---|---|---|
| **Adapter 0** | **`U19`** (Marvell `88SE9120`) + `U20` (`4M` SPI Flash) | **`Q1`** (`1.0 V` normal) | **Slot 3** (ch 0) & **Slot 4** (ch 1) |
| **Adapter 1** | **`U21`** (Marvell `88SE9120`) + `U22` (`4M` SPI Flash) | **`Q2`** (`1.0 V` normal; failed unit measured **`0.5 V`**!) | **Slot 1** (ch 0) & **Slot 2** (ch 1) |
| **Adapter 2** | Armada XP integrated `mvSata` | SoC core rail | **Slot 0** (top bay, ch 0) & **Slot 5** (underside mSATA, ch 1) |

- **How to Diagnose:** Check `UBSW/Crashlogs/` on the internal USB DOM for `Adapter 0 Init Failed` or `Adapter 1 Init Failed`. On a thermal camera, the dead `88SE9120` runs **~10 °C cooler** than its working sibling and never toggles CS# on its SPI flash (`U20`/`U22`). Measure **`VCONT_10`** at bottom-side PNP transistors **`Q1`** (for `U19`) and **`Q2`** (for `U21`): a healthy rail reads **`1.0 V`**; a burnt-out `Q1`/`Q2` collapses to **`~0.5 V`**.
- **Repair:** Replacing the failed PNP pass transistor (`Q2` for Adapter 1 / `Q1` for Adapter 0) restores a rock-solid `1.0 V` rail and brings all 5 SATA bays back to life!

---

## 8. Rear Power-Switch Pinout, LED Blink Decoder & Bench Resources (Credit: `xsrf/Drobo5N`)

### Rear Power-Switch 3-Wire Cable Mapping (`MSP430F2252`)

| Wire Color | Circuit & `MSP430F2252` Pin |
|---|---|
| **White** | `+3 V` standby supply & Power-Switch green LED anode |
| **Blue** | Switched to White when pressed → pulls up **`MSP430 P1.1`** |
| **Red** | Power-Switch LED cathode → pulled LOW by **`MSP430 P4.6` via `Q87`** *(holding MSP430 in reset turns both the Fan and Power-Switch LED ON; every UART2 command parsed briefly pulses `P4.6` OFF)* |

### Rear Power-Switch LED Diagnostic Blink Decoder

| Rear Power-Switch LED Pattern | Verified Meaning |
|---|---|
| **Solid ON** | System running normally |
| **Solid OFF** | Normal standby / powered off |
| **3× `790 ms`, 4× `160 ms` (repeating)** | Performing graceful shutdown |
| **`256 ms` ON / `256 ms` OFF (repeating) + full-speed fan** | Running in **PMU Failsafe mode** (`v78` / `Failsafe_v3`) |
| **Extremely faint short flash every `~500 ms`** *(look in a dark room!)* | **PMU reset-loop** — classic signature of brownout-corrupted `Info C` + `0xF32C = 0x0000`! |
| **1× `330 ms` flash (+ short fan twitch)** | PMU (`v78`) entering Failsafe Standby after AC connect / reset |
| **1× `300 ms`, 3× `80 ms`, 3× `160 ms`, 3× `80 ms`, 2× `160 ms` (+ short fan spin-up)** | PMU (`v7a` / `v122`) entering regular Standby after AC connect / reset |

- **Disassembly & 3D-Printable Bench Carrier:** See **[`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N)** for a 25-step photo disassembly guide (`PH1`, `PH2`, 3 mm flathead) and OpenSCAD/STL 3D-printable Drobo 5N PCB bench carriers (`Drobo-PCB-Carrier*.scad`).
- **Verified Logic-Analyzer (`sigrok` / PulseView) Backplane I²C Bus Traces (`U13 @ 0x20` & `U15 @ 0x23`):**
  - `U15` (`TCA9555` @ `0x23`) controls per-bay drive power (`Port 0`: `P03=Slot0`, `P02=Slot1`, `P01=Slot2`, `P00=Slot3`, `P04=Slot4`) and active-LOW drive presence sensing (`Port 1`: `P13=Slot0`, `P12=Slot1`, `P11=Slot2`, `P10=Slot3`, `P14=Slot4`; `0x17` = Slot 0 inserted, `0xFF` = empty).
  - On power-up, VxWorks initializes `W 23 07 FF` → polls `R 23 01` → sets `W 23 06 00` / `W 23 02 00` → enables individual bays staggered via `W 23 02 <bitmask>` (e.g. `0x08` = Slot 0 only) and cuts all bay power on shutdown with `W 23 02 00`.
  - `U13` (`TCA9555` @ `0x20`) drives the 5 bi-color green/red drive bay LEDs (`P06/P07=Slot0`, `P04/P05=Slot1`, `P02/P03=Slot2`, `P00/P01=Slot3`, `P10/P11=Slot4`).

---

## 9. Related Guides & Tools

- [**Unified PMU Family Hub & Immortal PMU (`devices/pmu/README.md`)**](../../pmu/README.md) 🔥
- [**Drobo 5N Immortal PMU Stock `.tdf` (`../pmu/README.md`)**](../pmu/README.md) · [**Drobo 5N Custom Firmware Hub (`../custom-firmware/README.md`)**](../custom-firmware/README.md)
- [**Drobo 5N2 Hardware Recovery Hub (4-for-4 Proof & Photos)**](../../drobo-5n2/hardware-recovery/README.md)
- [**Unified PMU Reflash & Troubleshooting Guide (`../pmu-recovery.md`)**](../pmu-recovery.md)
- [**MSP430F2252 Battery Logic & "Dead Drobo" Disassembly Proof (`../pmu-battery-and-death-analysis.md`)**](../pmu-battery-and-death-analysis.md)
- [**Spy-Bi-Wire Dump & Flash Tools (`tools/msp430-pmu/`)**](../../../tools/msp430-pmu/README.md)
- [**OEM 18650 Battery Pack Teardown Catalog (`devices/pmu/oem-batteries.md`)**](../../pmu/oem-batteries.md)
