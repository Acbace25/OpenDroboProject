# Drobo 5D ("Bumblebee") — Complete Teardown, Battery Removal, eUSB DOM & Silicon Guide

Complete step-by-step physical disassembly, internal 18650 battery safety removal, **Apacer eUSB DOM** extraction, and **physically verified PCB/silicon hardware map** for the **Drobo 5D** (documented & photographed by **Acbace25**).

> [!WARNING]
> **SAFETY & ESD NOTICE:** Always shut the Drobo 5D down cleanly, unplug AC power, and remove **all 5 front HDDs and the underside mSATA SSD** before opening the chassis. Take extra care around the internal decade-old **18650 Li-ion battery pack** (never puncture, crush, or short-circuit its leads!). Provided **AS-IS with no warranty** under GNU GPL-3.0.

**Tools Needed:** Phillips #1 / #2 screwdriver, plastic spudger / pry tool (for plastic fascia clips), flush wire cutters (if removing zip ties on the internal 18650 battery), and a **2.0 mm-pitch 10-pin (2×5) internal USB 2.0 header adapter cable** to read/back up the eUSB DOM on any PC.

---

## Step-by-Step Disassembly Guide

### Step 1 — Empty Chassis & Front Overview
Remove the magnetic front bezel and pull out all 5 SATA drives.

![Step 1 — Empty Drobo 5D front chassis](photos/1.jpg)

---

### Step 2 — Flip Upside Down, Remove mSATA SSD & Bottom Rubber Feet / Screws
Place the Drobo 5D upside down on a soft surface (`2.jpg`). Pop open the underside bay and **remove the mSATA Accelerator Cache SSD** if one is installed. Peel off / lift the rubber feet and remove the **4 bottom screws** (`2A.jpg`).

| Bottom Overview | Remove 4 Bottom Screws Under Feet |
|---|---|
| ![Step 2 — Bottom of Drobo 5D](photos/2.jpg) | ![Step 2A — Bottom screws removed](photos/2A.jpg) |

---

### Step 3 — Slide Off the Black Outer Metal Surround & Rubber Gasket
Set the Drobo onto its back (fan and power-switch side). **The black outer metal shell is designed to slide straight off** — gently work and slide it out smoothly while **watching the mSATA SSD bay clip carefully** so you don't snap it!

> [!NOTE]
> Photo `3.jpg` below shows the author's **"brute-force" pull-off method** — **do not copy that!** Normally the black metal surround simply **slides cleanly off** the chassis without bending or forcing it. Keep track of the **rubber gasket** that separates with the shell (`3A.jpg`).

| Outer Metal Surround *(Normally Slides Off — `3.jpg` Shows Brute-Force!)* | Rubber Gasket to Keep Safe |
|---|---|
| ![Step 3 — Removing metal surround](photos/3.jpg) | ![Step 3A — Rubber gasket](photos/3A.jpg) |

---

### Step 4 — Unclip the Front Drive-Bay Plastic Fascia
With the Drobo resting on its back (fan/power-button side) again, carefully release the plastic retaining clips around the front drive-bay frame (`4.jpg`, `4A.jpg`) and lift off the front fascia.

| Releasing Front Fascia Clips | Front Fascia Removed |
|---|---|
| ![Step 4 — Front fascia clips](photos/4.jpg) | ![Step 4A — Front clips detail](photos/4A.jpg) |

---

### Step 5 — Flip 180° & Unclip the Rear Plastic Fascia
Flip the Drobo 180° onto its front face (where the drives insert) and unclip the rear plastic fascia (`5.jpg`, `5A.jpg`).

| Rear Plastic Fascia Clips | Rear Fascia Removed |
|---|---|
| ![Step 5 — Rear fascia clips](photos/5.jpg) | ![Step 5A — Rear fascia open](photos/5A.jpg) |

---

### Step 6 & 7 — Remove the 8 Side Chassis Screws (4 Per Side)
Stand the Drobo right-side-up and remove the **4 screws on each side (8 screws total)** along the rear/fan edges (`6.jpg`, `6A.jpg`). Once all 8 screws are out, your bare internal frame should look like `7.jpg`.

| Side Chassis Screws (4 Per Side) | Top Rail Alignment Before Sliding | Ready to Slide Top Assembly |
|---|---|---|
| ![Step 6 — Side screws](photos/6.jpg) | ![Step 6A — Top rail position before slide](photos/6A.jpg) | ![Step 7 — Screws removed](photos/7.jpg) |

---

### Step 8 — Slide Back & Carefully Disconnect the Fan & Power Cables
Slide the top/rear assembly **backwards** (compare `6A.jpg` to `8.jpg`).

> [!IMPORTANT]
> **DO NOT YANK THE REAR SHELL OFF!** Two short cables are still connected inside:
> 1. Lift the top slightly and **unplug the cooling fan connector** (`8A.jpg`).
> 2. Gently tilt the rear section backwards away from the top to expose and **unplug the internal power cable near the motherboard** (`8B.jpg`).
> 3. The rear fan/power housing now separates cleanly (`8C.jpg`).

| Slide Rear Assembly Backwards | Unplug Cooling Fan Cable |
|---|---|
| ![Step 8 — Rear assembly slid back](photos/8.jpg) | ![Step 8A — Fan connector](photos/8A.jpg) |

| Tilt Back & Unplug Power Connector | Rear Assembly Separated |
|---|---|
| ![Step 8B — Power connector near motherboard](photos/8B.jpg) | ![Step 8C — Rear fan assembly removed](photos/8C.jpg) |

---

### Step 9 & 10 — Unplug Battery & Pull Out the Shared 5-Bay SATA Backplane
1. **Unplug the internal battery cable connector** (`9.jpg`).
2. Because the backplane screws were already removed in Step 6, give the metal backplane carrier a **gentle but firm pull straight upwards** (`10.jpg`, `10A.jpg`) to unseat it from the motherboard's PCIe-style edge connector.
3. Flipping it over reveals the 5-bay SATA backplane PCB (`10B.jpg`) — **physically silkscreened `Bumblebee & Shockwave BP V4.0`**, proving Drobo 5D ("Bumblebee") and Drobo 5N ("Shockwave") share the exact same SATA backplane!

| Unplug Battery Connector | Firm Upward Pull on Backplane |
|---|---|
| ![Step 9 — Battery connector](photos/9.jpg) | ![Step 10 — Pulling backplane](photos/10.jpg) |

| Backplane Unseated | Shared `Bumblebee & Shockwave BP V4.0` SATA Backplane |
|---|---|
| ![Step 10A — Backplane removed](photos/10A.jpg) | ![Step 10B — SATA backplane PCB](photos/10B.jpg) |

---

### Step 11 — Internal 18650 Battery Safety Inspection / Removal
With the backplane assembly out, inspect the blue-wrapped **18650 Li-ion backup battery** zip-tied inside its metal cradle (`11.jpg`). Even though this specific unit's 14-year-old cell still held **`4.214 V → 3.929 V`** under a live 46-second DRAM hibernation test (see [`dom/README.md`](dom/README.md)), aging decade-old 18650 cells are both a fire/swelling hazard and a known trigger for MSP430 PMU brownout lockups when they degrade. **Cut the zip ties carefully (without nicking the cell wrapper!) to remove or replace the cell.**

> [!WARNING]
> **Battery-Removed Caution (Proven Live 2026-12-04):** Running with the 18650 unplugged removes the fire risk, **but does NOT prevent MSP430 PMU Failsafe lockup on sudden power loss or crash-reboots** (`0 V < 3.20 V` still triggers `App_v122`'s unguarded `writeInfoC` flash erase on dying capacitors — see [`pmu-battery-and-death-analysis.md`](../drobo-5n/pmu-battery-and-death-analysis.md)). If you run without an 18650, always keep the Drobo on a reliable external UPS and shut down cleanly via Dashboard until our brownout-proof "Immortal PMU" patch is released!

![Step 11 — Internal 18650 battery in metal cradle](photos/11.jpg)

---

### Step 12, 13 & 14 — Remove the Motherboard Metal Shield & Mainboard
1. Back on the main chassis, remove the **4 screws** securing both the metal EMI/protector shield **and** the motherboard (`12.jpg`), plus **2 more screws** along the rear (fan-side) edge of the motherboard (`13.jpg`).
2. Lift out the metal shield and the Drobo 5D motherboard cleanly (`14.jpg` top side, `14A.jpg` underside with the mSATA slot).

| 4 Screws (Motherboard & Metal Shield) | 2 Additional Rear Screws |
|---|---|
| ![Step 12 — Shield & motherboard screws](photos/12.jpg) | ![Step 13 — Rear motherboard screws](photos/13.jpg) |

| Drobo 5D Mainboard Top (`200-00038-005`) | Drobo 5D Mainboard Underside (`mSATA` Slot) |
|---|---|
| ![Step 14 — Mainboard top](photos/14.jpg) | ![Step 14A — Mainboard underside](photos/14A.jpg) |

---

### Step 15 — Remove & Back Up the Internal Apacer eUSB DOM (Zero Encryption!)
1. Locate the green **Apacer USB Disk-on-Module (DOM)** near the front edge of the mainboard (`14.jpg`).
2. Remove the **single Phillips retaining screw** and pull the DOM straight up off its **2.0 mm-pitch 10-pin (2×5) internal USB 2.0 header (`J4`)** (`15.jpg`, `15A.jpg`).
3. **Module Details (Verified):**
   - **Manufacturer:** Apacer (`P/N: 8D.U9923.1A12C`, **`M/N: AP-UM001GR31CG-2MSNRT`**, `1 GB` / `982 MiB` raw)
   - **USB VID:PID:** **`1005:b155`**
   - **Filesystem & Encryption:** Standard **unencrypted FAT16** — plug into any Windows/Linux/macOS PC using a cheap 2.0 mm-pitch internal USB 2.0 cable to back up both the files in Explorer AND a raw `.img` clone! See [**`dom/README.md`**](dom/README.md) for the complete file breakdown.

| eUSB DOM Removed (`J4` Header & `MSP430F2252` Visible!) | Apacer `AP-UM001GR31CG-2MSNRT` Label |
|---|---|
| ![Step 15 — DOM removed](photos/15.jpg) | ![Step 15A — Apacer eUSB DOM label](photos/15A.jpg) |

---

### Rear I/O Connectors Overview
From left to right (`Connectors.jpg`): **2 × Thunderbolt** ports (on removable daughterboard `100-00052-003 Rev 1.0`), **1 × USB 3.0 Type-B** (`Win Win 3.0`), rear power button switch, and **12V DC Barrel Power Input**.

![Drobo 5D rear I/O connectors](photos/Connectors.jpg)

---

## Physically Verified Silicon & PCB Hardware Map (`200-00038-005`)

Every chip and revision below was read directly from the high-resolution macro close-ups captured during this teardown:

| Component / RefDes | Exact Silkscreen / Laser Marking | Function & Significance | Macro Photo |
|---|---|---|---|
| **Mainboard PCB** | `drobo 200-00038-005` (`00-00038-005R3`, date `1623`) | Drobo 5D ("Bumblebee") Rev 3 mainboard | [`closeup_ddr3_skhynix_and_board_rev.jpg`](photos/closeup/closeup_ddr3_skhynix_and_board_rev.jpg) |
| **Main SoC** *(under aluminum heatsink)* | Marvell **Armada XP** (`MV78460` / `ArmMarvell`) | Quad-core ARMv7 running monolithic **VxWorks 6.8 + ROMFS `runesa.vxe`** | [`14.jpg`](photos/14.jpg) |
| **System RAM** | **4 × SK Hynix `H5TQ2G63FFR-H9C`** | `4 × 256 MB` = **`1 GB` DDR3-1333** *(half the Drobo 5N's 2 GB because 5D has no Linux OS!)* | [`closeup_ddr3_skhynix_and_board_rev.jpg`](photos/closeup/closeup_ddr3_skhynix_and_board_rev.jpg) |
| **PMU Microcontroller (`U30`)** | **TI `M430F2252` (`61AV68TJ G4`)** | **Texas Instruments `MSP430F2252`** (38-pin TSSOP) — **PHYSICALLY CONFIRMED!** Same `MSP430F22xx` family as `PMU_Full_v307a.srec` (`App_v122` + `Failsafe_v3`)! Paired with **`U34` `LVC244A`** octal buffer. | [`closeup_pmu_msp430f2252_and_dom_header.jpg`](photos/closeup/closeup_pmu_msp430f2252_and_dom_header.jpg) |
| **USB 3.0 Target (`U50`)** | **PLX `USB3380`** | PCIe-to-USB 3.0 SuperSpeed peripheral device controller | [`closeup_plx_usb3380_and_tb_overview.jpg`](photos/closeup/closeup_plx_usb3380_and_tb_overview.jpg) |
| **Thunderbolt Daughterboard** | `drobo 100-00052-003 Rev 1.0` — **Intel `DSL3510L`** + TI retimer/power IC | Removable dual-port Thunderbolt 1 (Cactus Ridge 4C) mezzanine card | [`closeup_thunderbolt_daughterboard_dsl3510l.jpg`](photos/closeup/closeup_thunderbolt_daughterboard_dsl3510l.jpg) |
| **SATA Controllers (`U19`, `U21`)** | Dual QFN Marvell SATA bridges (`25.000 MHz` crystals) | Drive the 5 front SATA bays + underside mSATA slot | [`closeup_pmu_msp430f2252_and_dom_header.jpg`](photos/closeup/closeup_pmu_msp430f2252_and_dom_header.jpg) |
| **PCIe Clock Buffer (`U39`)** | **IDT `9DB403DGLF`** (underside, next to mSATA slot) | 4-output differential PCIe clock buffer | [`closeup_bottom_msata_clock_idt9db403.jpg`](photos/closeup/closeup_bottom_msata_clock_idt9db403.jpg) |
| **SPI Flash (`U8`, `U20`, `U22`)** | 8-pin SOIC NOR SPI flash ICs (near Armada XP & SATA bridges) | Bootloader (`UBBB`/`UBWH` U-Boot) & controller firmware | [`closeup_pmu_msp430f2252_and_dom_header.jpg`](photos/closeup/closeup_pmu_msp430f2252_and_dom_header.jpg) |
| **SATA Backplane** | **`Bumblebee & Shockwave BP V4.0`** (`1620`) | Physically identical 5-bay SATA backplane shared between Drobo 5D & Drobo 5N! | [`10B.jpg`](photos/10B.jpg) |
| **Internal eUSB DOM (`J4`)** | **Apacer `AP-UM001GR31CG-2MSNRT`** (`1005:b155`) | `982 MiB` unencrypted FAT16 boot flash holding `vxWorks`, `hdr`, `hibHdr`, and logs | [`15A.jpg`](photos/15A.jpg) |
| **Front-Panel Blue LEDs** | 10 × acrylic light-pipes + underside I²C expander (`PCA9555`) | 10-segment blue capacity bar on bottom front edge | [`closeup_bottom_blue_leds_and_msata.jpg`](photos/closeup/closeup_bottom_blue_leds_and_msata.jpg) |

### Key Close-Up Silicon Gallery

| `U30` TI `MSP430F2252` PMU + `J4` DOM Header | Thunderbolt Daughterboard (`DSL3510L`) |
|---|---|
| ![TI MSP430F2252 PMU closeup](photos/closeup/closeup_pmu_msp430f2252_and_dom_header.jpg) | ![Intel DSL3510L Thunderbolt daughterboard](photos/closeup/closeup_thunderbolt_daughterboard_dsl3510l.jpg) |

| PLX `USB3380` & Mainboard Midsection | SK Hynix DDR3 (`1 GB`) & `200-00038-005` Silkscreen |
|---|---|
| ![PLX USB3380 and Thunderbolt overview](photos/closeup/closeup_plx_usb3380_and_tb_overview.jpg) | ![SK Hynix DDR3 and board revision](photos/closeup/closeup_ddr3_skhynix_and_board_rev.jpg) |

| Underside mSATA Slot & IDT `9DB403DGLF` | Underside 10 Blue LED Light-Pipes & I²C Driver |
|---|---|
| ![mSATA slot and IDT clock generator](photos/closeup/closeup_bottom_msata_clock_idt9db403.jpg) | ![Underside blue LED light-pipes](photos/closeup/closeup_bottom_blue_leds_and_msata.jpg) |
