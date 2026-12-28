# Drobo B800fs / ProFS ("Fugitoid") — Complete Teardown, Battery Removal, PSU Safety & Silicon Guide

Complete step-by-step physical disassembly, internal **`FSP180-1H01` `180 W` PSU** removal, aged **`55-002011-01`** 3-cell 18650 battery removal, **8-bay `DroboPro BP V3.1`** backplane teardown, and **physically verified PCB/silicon hardware map** for the **Drobo B800fs (`P/N 913-20001-001`)** (documented & photographed in 50 MP by **Acbace25**, `2026-12-22` — reassembled and verified booting cleanly afterward!).

> [!CAUTION]
> **HIGH-VOLTAGE INTERNAL PSU & SAFETY NOTICE:**
> Unlike the 5N/5N2/5D (which use external 12 V power bricks), the **Drobo B800fs houses an open-frame `180 W` mains AC-to-DC switching power supply (`FSP180-1H01`) directly inside the chassis!** Primary-side bulk capacitors can hold lethal DC charge hours or even days after unplugging. Always shut the unit down cleanly, remove all 8 front HDDs, unplug AC power, let the PSU discharge, and **verify `0 V` across the primary capacitors with a multimeter before touching the PSU PCB!** Never power the unit on with the open-frame PSU exposed. Provided **AS-IS with no warranty** under GNU GPL-3.0.

> [!TIP]
> **BACK UP ACTIVE FLASH BEFORE OPENING THE CHASSIS!** If your B800fs still boots, run [`@iGino`](https://github.com/iGino)'s zero-teardown, fully reversible **[Dropbear `v0.52` Root SSH + Active-Bank CFI NOR (`/dev/mtd0`–`mtd2`) Backup Guide](../access/README.md)** first so you have a verified snapshot of your active firmware bank and `/mnt/DroboFS/System/DNAS/configs/` before touching a single screw!

**Tools Needed:** Phillips #1 / #2 screwdriver, **4-compartment magnetic screw tray** (CRITICAL — the B800fs uses **4 distinct screw lengths/threads**!), digital multimeter (to verify PSU discharge), and a soft ESD-safe workbench mat.

---

## Master Screw Inventory (Do NOT Mix These Up!)

Keep **4 separate compartments** as you disassemble — forcing a longer screw into a shallow stand-off can damage the chassis or backplane:

| Screw Group | Quantity | Length / Type | Exact Locations |
|---|---:|---|---|
| **Group A** | **10** | Short Phillips | `6` on bottom outer shell + `4` of the `6` on top PSU bracket |
| **Group B** | **6** | Medium-Long Phillips | `2` specifically marked holes on top PSU bracket + `4` holding the drive cage (`2` per side) |
| **Group C** | **8** | Motherboard/Backplane Phillips *(distinct thread!)* | `6` securing the `DroboPro MB V3.1` mainboard + `2` flanking the backplane edge connector |
| **Group D** | **3** | Very Long Phillips *(unique length!)* | `3` securing the backplane metal bracket to the 8-bay plastic drive cage |

---

## Step-by-Step Disassembly Guide

### Step 1 — Empty Chassis, Remove Front Faceplate & 6 Bottom Outer-Shell Screws
1. Pull off the magnetic front faceplate (`01a`) and remove all 8 SATA drives. Check the rear panel (`01b`: dual Gigabit Ethernet, IEC AC socket, rocker power switch, and dual rear cooling fans).
2. Place the B800fs **upside down** with the rear Ethernet and AC power connectors facing you (`02a`).
3. Remove the **6 short Phillips screws** (`Group A`) from the bottom panel (`02b`).

| Front Overview (Magnetic Faceplate) | Rear I/O (Dual GbE, AC IEC, Dual Fans) |
|---|---|
| ![Step 1a — Drobo B800fs front exterior](photos/01a_exterior_front.jpg) | ![Step 1b — Drobo B800fs rear ports and fans](photos/01b_exterior_rear.jpg) |

| Bottom Panel Showing 6 Short Screws (`Group A`) | All 6 Bottom Screws Removed |
|---|---|
| ![Step 2a — Bottom 6 screws](photos/02a_bottom_6_screws.jpg) | ![Step 2b — Bottom screws removed](photos/02b_bottom_screws_removed.jpg) |

---

### Step 2 — Slide Off the Outer Black Metal Shell (Watch the Rubber Gasket!)
With all 6 bottom screws removed, keep the unit upside down with the rear facing you and **gently slide the inner chassis straight out of the black outer metal shell** (`03a`).

> [!NOTE]
> **Watch the Front Rubber Gasket!** Take care not to snag, tear, or lose the **rubber gasket** (`03b`) that seals the front of the 8 drive bays against the outer metal shell.

| Sliding Inner Chassis Out of Outer Shell | Rubber Gasket Surrounding Front Drive Bays | Outer Metal Shell Fully Removed |
|---|---|---|
| ![Step 3a — Sliding off outer shell](photos/03a_shell_sliding_off.jpg) | ![Step 3b — Front rubber gasket](photos/03b_shell_rubber_gasket.jpg) | ![Step 3c — Outer shell separated](photos/03c_outer_shell_removed.jpg) |

---

### Step 3 — Flip Right-Side Up & Remove 6 Top PSU Bracket Screws (Watch the 2 Longer Screws!)
Flip the unit **right-side up** with the 8 drive bays facing you (`04a`–`04c`). You can already spot the blue **`55-002011-01`** backup battery tucked into the right side (`04a`) and the main wiring loom on the left (`04b`).

Remove the **6 Phillips screws** holding the top PSU bracket (`04c`):
- **4 short screws** (`Group A` — same as the 6 bottom shell screws, making **10 short screws** total).
- **2 longer screws** (`Group B`) — **pointed out directly in `04d` below!** Keep them separate!

| Right Side Peek (Blue Battery Pack Visible) | Left Side Peek (Rear Fans & Wiring Loom) |
|---|---|
| ![Step 4a — Right side battery peek](photos/04a_top_right_battery_peek.jpg) | ![Step 4b — Left side wiring peek](photos/04b_top_left_wires_peek.jpg) |

| Full Top View (6 PSU Bracket Screws) | Pointing Out the **2 Longer** `Group B` Screw Holes! |
|---|---|
| ![Step 4c — Top PSU bracket overview](photos/04c_top_overview_6_screws.jpg) | ![Step 4d — Pointing to the 2 longer screws](photos/04d_top_psu_2_long_screws.jpg) |

---

### Step 4 — Slide, Swing & Unplug the Internal `FSP180-1H01` Power Supply (HIGH-VOLTAGE CAUTION!)
1. Gently lift and **push the PSU and its metal bracket to the right** (`05a`) so it clears the metal retention tab on the 8-bay drive cage (`05b`).
2. Tilt the PSU bracket upward (`05c`) and **swing it over to the left** (`05d`) so you can clearly see and **unplug the 2 power connectors** on the board (`05e`).
3. **High-Voltage Reminder:** Even after disconnecting the cables, **never touch the underside or primary bulk capacitors** (`06a`) until verified at **`0 V`** with a multimeter! Label (`06b`) confirms **FSP Group `FSP180-1H01`**, `P/N: 9OC1800900`, `+12 V === 15 A` (`180 W`).

| Push PSU Bracket Right to Clear Cage Tab | Retention Tab Cleared on Right Edge | Tilting PSU Bracket Upward |
|---|---|---|
| ![Step 5a — Push PSU right](photos/05a_psu_push_right_tab.jpg) | ![Step 5b — Cage tab clearance](photos/05b_psu_tab_clearance.jpg) | ![Step 5c — Tilting PSU up](photos/05c_psu_tilting_up.jpg) |

| Swing Left to Expose 2 Power Connectors | Both PSU Connectors Unplugged |
|---|---|
| ![Step 5d — Swing PSU left for connectors](photos/05d_psu_swing_left_cables.jpg) | ![Step 5e — PSU connectors unplugged](photos/05e_psu_connectors_unplugged.jpg) |

| Open-Frame PSU Board (`HV` Primary Caps!) | FSP Group `FSP180-1H01` (`+12 V === 15 A`, `180 W`) |
|---|---|
| ![Step 6a — Open-frame PSU board](photos/06a_psu_internal_board.jpg) | ![Step 6b — FSP180-1H01 PSU label](photos/06b_psu_fsp180_label.jpg) |

---

### Step 5 — Remove 4 Side Drive-Bay Screws (`Group B`) & Pull Out the 8-Bay Drive Cage
1. With the PSU removed, locate the **2 Phillips screws on each side** of the chassis (**4 screws total**, `07a` & `07b`). These are **`Group B` (longer screws)** — the exact same size as the 2 longer top screws! At this point your tray should hold **6 longer (`Group B`)** and **10 shorter (`Group A`)** screws.
2. With the chassis right-side up and the drive bays facing you, **pull the front of the 8-bay cage straight toward you** (`07c`), then lift the rear upward and slide the entire drive-bay assembly cleanly out of the chassis (`07d`–`07f`).

| Left Side — 2 Longer `Group B` Screws | Right Side — 2 Longer `Group B` Screws | Pull Front of 8-Bay Cage Forward |
|---|---|---|
| ![Step 7a — Left side 2 screws](photos/07a_side_left_2_screws.jpg) | ![Step 7b — Right side 2 screws](photos/07b_side_right_2_screws.jpg) | ![Step 7c — Pull cage forward](photos/07c_cage_pull_forward.jpg) |

| Entire 8-Bay Cage Removed From Chassis | Top 18-Pipe Acrylic Light Diffuser Harness | Rear of Cage & 6-Pin `+12 V` Harness |
|---|---|---|
| ![Step 7d — 8-bay cage removed](photos/07d_cage_removed_overview.jpg) | ![Step 7e — 18-pipe light diffusers](photos/07e_cage_light_diffusers_top.jpg) | ![Step 7f — Rear 6-pin power harness](photos/07f_cage_rear_power_harness.jpg) |

---

### Step 6 — Remove Aged Li-Ion Battery (`55-002011-01`) & `DroboPro MB V3.1` Mainboard
1. The entire **`DroboPro MB V3.1`** motherboard is now exposed (`08a`)!
2. **Strongly Recommended — Remove the Aged Backup Battery:** Unplug the blue **`55-002011-01 Rev. 01`** (`3.7 V` `7500 mAh` / `27.75 Wh`, 3-cell parallel 18650 pack) from `CON5` on the right edge (`08b`) and unstrap its Velcro holder. These packs are now 10+ years old and are a swelling/leakage risk inside a hot chassis.
3. Unplug the **3 remaining board connectors** (2 on the left, 1 on the right — rear fans & power switch).
4. Remove the **6 motherboard Phillips screws** (`Group C` — completely different thread from Groups A & B!) and gently lift the `DroboPro MB V3.1` mainboard straight out (`08c`–`08e`).

| Full `DroboPro MB V3.1` Exposed Inside Chassis | OEM `55-002011-01` `3.7 V 7500 mAh` 3-Cell Li-Ion Pack |
|---|---|
| ![Step 8a — Motherboard inside chassis](photos/08a_mb_in_chassis_full.jpg) | ![Step 8b — OEM 55-002011-01 battery pack](photos/08b_battery_55_002011_01.jpg) |

| 3 Connectors Unplugged & 6 `Group C` Screws Removed | Removed Mainboard Top (`DroboPro MB V3.1`) | Removed Mainboard Underside (`U5` 64 MiB CFI NOR) |
|---|---|---|
| ![Step 8c — Mainboard freed from chassis](photos/08c_mb_lifted_from_chassis.jpg) | ![Step 8d — Mainboard top overview](photos/08d_mb_top_overview.jpg) | ![Step 8e — Mainboard underside overview](photos/08e_mb_bottom_overview.jpg) |

---

### Step 7 — Disassemble the 8-Bay Drive Cage & Backplane (`DroboPro BP V3.1`)
1. Rest the removed 8-bay drive-bay enclosure **face-down** (drive openings flat on your mat). Remove the **2 Phillips screws** flanking the mainboard edge connector (`09a` — **`Group C`**, same thread as the 6 motherboard screws!).
2. Using both hands, gently push the **top metal frame** (the metal holding the plastic drive guides — **pointed out in `09b`, NOT the green backplane PCB!**) to create clearance, then slide the backplane board off (`09c`–`09d`). **Take extra care with the fragile 18-pipe acrylic light diffuser harness attached to the backplane!**
3. Remove the **3 very long Phillips screws** (`Group D`, `09e` — unique length, do not mix with any other group!) and give the backplane a firm, gentle pull straight up so it separates cleanly from its metal bracket (`09f`, `09g`).

| Cage Face-Down — 2 `Group C` Screws by Edge Slot | Push Top Metal Frame (**NOT** the Green PCB!) | Backplane & Light Diffusers Separated |
|---|---|---|
| ![Step 9a — 2 screws flanking edge slot](photos/09a_backplane_2_screws_bottom.jpg) | ![Step 9b — Push top metal frame](photos/09b_push_top_metal_frame.jpg) | ![Step 9c — Backplane separated](photos/09c_backplane_separated_diffusers.jpg) |

| Empty 8-Bay Drive Cage Interior | Backplane Bracket — Remove **3 Very Long** `Group D` Screws |
|---|---|
| ![Step 9d — Empty 8-bay cage interior](photos/09d_empty_8bay_cage_interior.jpg) | ![Step 9e — Backplane bracket 3 long screws](photos/09e_backplane_bracket_3_long_screws.jpg) |

| Bare `DroboPro BP V3.1` Underside Popped Off Bracket | Fragile 18-Pipe Acrylic Light Diffuser Harness Angle |
|---|---|
| ![Step 9f — Bare backplane underside](photos/09f_backplane_bare_underside.jpg) | ![Step 9g — 18-pipe acrylic light diffuser fan](photos/09g_backplane_diffuser_fan_view.jpg) |

---

### Step 8 — Reassembly & Power-On Verification
Reassemble in exact reverse order: pop the `DroboPro BP V3.1` backplane onto its bracket (`3× Group D`), re-seat onto the 8-bay cage (`2× Group C`) with the light diffusers aligned, screw in the mainboard (`6× Group C`) and reconnect the 3 cables, slide in the 8-bay cage (`4× Group B`), hook up and mount the PSU (`2× Group B` + `4× Group A`), seat the rubber gasket, and slide on the outer metal shell (`6× Group A`).

Power on to verify normal boot — all 8 bay LEDs and the blue capacity gauge illuminate cleanly!

![Step 10 — Reassembled Drobo B800fs booted cleanly with front LEDs active](photos/10_reassembled_booted.jpg)

---

## Physically Verified Silicon & PCB Hardware Map (`DroboPro MB V3.1` & `BP V3.1`)

Every IC marking, PCB revision, and debug header below was read directly from the 50 MP macro close-ups captured during this teardown:

### Mainboard (`DroboPro MB V3.1` — `Data Robotics 200-00021-004` / `100-00032-001`)

| Component / RefDes | Exact Silkscreen / Laser Marking | Function & Significance | Macro Photo |
|---|---|---|---|
| **Mainboard PCB** | `DroboPro MB V3.1` (`200-00021-004` / `100-00032-001`) | Shared DroboPro / B800fs mainboard (`J1` 48-pin FW800/USB mezzanine unpopulated on B800fs) | [`closeup_sata_uarts_macs.jpg`](photos/closeup/closeup_sata_uarts_macs.jpg) |
| **Main SoC** *(under spring-pin heatsink)* | **Marvell `MV78200`** Discovery Innovation | Dual-core ARMv5TE AMP (`1200 MHz`) — Core 0 runs **`VxWorks 6.3`** (`WIND 2.9`, `/romfs/runesa.vxe`), Core 1 runs **Linux `2.6.22.18`** | [`closeup_soc_ram_rtc_battery.jpg`](photos/closeup/closeup_soc_ram_rtc_battery.jpg) |
| **System RAM (`U8`–`U11`)** | **4 × SK hynix `H5PS1G63JFR-S5C`** | `4 × 1 Gb` (`128 MiB`) DDR2-800 = **`512 MiB` total RAM** (all 4 on top; none on underside) | [`closeup_soc_ram_rtc_battery.jpg`](photos/closeup/closeup_soc_ram_rtc_battery.jpg) |
| **Primary Flash (`U5`, underside)** | **Spansion `S29GL512P11TFI01`** (`TSOP-56`) | **`64 MiB` Parallel CFI NOR Flash** (paired with **`U4` TI `SN74ALVCH162260`** buffer) — **100% confirms `@iGino`'s Issue #10 `mtdparts=cfi_flash_0:3m@1m(kernel),21m@4m(root_fs),2m@59m(var)`!** | [`closeup_bottom_nor_flash_u5.jpg`](photos/closeup/closeup_bottom_nor_flash_u5.jpg) |
| **PMU Microcontroller (`U47`)** | **TI `M430F2132`** (`3CK1G4 APBVB`, 28-pin TSSOP) | **Texas Instruments `MSP430F2132`** (`8 KiB` main flash `0xE000`–`0xFFFF` + `256 B` Info Flash) — **100% matches the `0xE000..0xF4F7` S-Record in `Fugitoid.release.bin`!** *(Distinct from `MSP430F2252`/`F2272` — NEVER flash `PMU_Full_v307a.txt`!)* | [`closeup_pmu_msp430f2132_gbe_jtag.jpg`](photos/closeup/closeup_pmu_msp430f2132_gbe_jtag.jpg) |
| **SATA Controllers (`U24`, `U25`)** | **2 × Marvell `88SX7042-BDU1`** | Dual 4-port PCIe SATA-II controllers = **8 dedicated native 3 Gbps SATA lanes (ZERO port multipliers!)** | [`closeup_sata_uarts_macs.jpg`](photos/closeup/closeup_sata_uarts_macs.jpg) |
| **Dual GbE PHY (`U46`)** | **Marvell `88E1121R-TFE1`** (`128`-pin TQFP) | Dual-port Gigabit Ethernet RGMII PHY driving BOTH rear RJ45 ports (`25 MHz` crystal `Y4`) | [`closeup_pmu_msp430f2132_gbe_jtag.jpg`](photos/closeup/closeup_pmu_msp430f2132_gbe_jtag.jpg) |
| **PCIe Clock Buffers (`U14`, `U15`)** | **2 × IDT/ICS `557G-05ALF`** | `100 MHz` differential PCIe clock distribution (`U14` + `Y1` for SATA; `U15` + `Y2` for SoC/GbE) | [`closeup_sata_uarts_macs.jpg`](photos/closeup/closeup_sata_uarts_macs.jpg) |
| **RTC & Backup Battery (`CON5`)** | Vertical `CR2032` holder + **`55-002011-01 Rev. 01`** | RTC coin cell + **`3.7 V` `7500 mAh` (`27.75 Wh`)** 3-cell parallel 18650 backup pack | [`closeup_soc_ram_rtc_battery.jpg`](photos/closeup/closeup_soc_ram_rtc_battery.jpg) |
| **Op-Amp (`U28`)** | **TI `LM258`** | Dual op-amp near fan/power headers | [`closeup_sata_uarts_macs.jpg`](photos/closeup/closeup_sata_uarts_macs.jpg) |

### Debug Headers & Expansion Connectors (`DroboPro MB V3.1`)

| Ref | Pin Count / Type | Role & Bench Probing Notes | Macro Photo |
|---|---|---|---|
| **`J3` & `J2`** | **2 × 4-pin populated headers** *(beside `J15`/`J16`)* | **Live-verified dual `3.3 V` UARTs (`115200 8N1`: `1=+3.3V, 2=RX, 3=TX, 4=GND`):** **`J3`** = CPU 1 `U-Boot 1.1.4` + Linux `#` root shell; **`J2`** = CPU 0 `VxWorks 6.3` `tShell0` `->` — see [`serial-and-uboot.md`](../serial-and-uboot.md)! | [`closeup_sata_uarts_macs.jpg`](photos/closeup/closeup_sata_uarts_macs.jpg) |
| **`CON1`** | **2×10 (`20`-pin) unpopulated header** *(beside `Y4`)* | Standard 20-pin ARM JTAG (`MV78200`) | [`closeup_pmu_msp430f2132_gbe_jtag.jpg`](photos/closeup/closeup_pmu_msp430f2132_gbe_jtag.jpg) |
| **`J13`** | **1×4 populated header** *(front edge by `MT4`/`U47`)* | **Continuity-verified `U47` (`MSP430F2132`) SBW header (`1=GND [Pin 4], 2=SBWTDIO [Pin 7], 3=SBWTCK [Pin 1], 4=VCC [Pin 2]`)** — hard-loaded (`716 Ω`/`493 Ω`) on board, blocking plug-in SBW (`err=5`); see [`serial-and-uboot.md`](../serial-and-uboot.md)! | [`closeup_j13_edge_pmu_region.jpg`](photos/closeup/closeup_j13_edge_pmu_region.jpg) |
| **`J1`** | **2×24 (`48`-pin) unpopulated header** | DroboPro FireWire 800 / USB 2.0 mezzanine slot (unpopulated on B800fs) | [`closeup_sata_uarts_macs.jpg`](photos/closeup/closeup_sata_uarts_macs.jpg) |
| **`J7`** | **Gold PCIe-style edge fingers** | Plugs into backplane `J9` (8 native SATA lanes + I²C + bay control) | [`closeup_j13_edge_pmu_region.jpg`](photos/closeup/closeup_j13_edge_pmu_region.jpg) |

### 8-Bay SATA Backplane (`DroboPro BP V3.1` — `Data Robotics, Inc. 200-00022-004`)

| Component / RefDes | Exact Silkscreen / Laser Marking | Function & Significance | Macro Photo |
|---|---|---|---|
| **Backplane PCB** | `DroboPro BP V3.1` (`200-00022-004`) | 8 × native SATA ports, `J9` mainboard slot, `J10` 6-pin `+12 V` PSU input, 18-pipe acrylic light diffusers | [`closeup_backplane_front_silkscreen.jpg`](photos/closeup/closeup_backplane_front_silkscreen.jpg) |
| **I²C GPIO Expanders (`U19`, `U21`)** | **2 × NXP `PCA9555`** | 16-bit I²C GPIO expanders controlling drive-presence sense, bay power enables & bay LEDs | [`closeup_backplane_rear_pca9555_lm95234.jpg`](photos/closeup/closeup_backplane_rear_pca9555_lm95234.jpg) |
| **Thermal Sensors (`U18`, `U20`)** | **2 × TI/National `LM95234`** (`95234C1`) | Dual 4-channel remote + local SMBus/I²C digital thermal sensors (per-bay thermal monitoring!) | [`closeup_backplane_rear_pca9555_lm95234.jpg`](photos/closeup/closeup_backplane_rear_pca9555_lm95234.jpg) |
| **Per-Bay Power MOSFETs (`U2`–`U17`)** | **16 × Fairchild `FDS4435BZ`** | P-channel MOSFETs (**2 per bay** independently switching `+12 V` and `+5 V`) + dual `100 µF 16 V` polymer caps + onboard `12 V → 5 V` buck converter (`L1 1R5`) | [`closeup_backplane_rear_buck_mosfets.jpg`](photos/closeup/closeup_backplane_rear_buck_mosfets.jpg) |

---

## Key Close-Up Silicon & Backplane Macro Gallery

| `MV78200` Heatsink, 4× SK hynix DDR2-800 (`512 MiB`), `CON5` & `CR2032` | `U47` TI `MSP430F2132` PMU, `U46` `88E1121R` Dual GbE & `CON1` JTAG |
|---|---|
| ![MV78200, 4x SK hynix DDR2, CON5 and CR2032](photos/closeup/closeup_soc_ram_rtc_battery.jpg) | ![TI MSP430F2132 PMU, 88E1121R GbE and CON1 JTAG](photos/closeup/closeup_pmu_msp430f2132_gbe_jtag.jpg) |

| Dual Marvell `88SX7042` (8 Native SATA), `J2`/`J3` UARTs & `J1` Header | `J7` Gold Edge Connector, `J13` Front-Edge Header & `U47` PMU Region |
|---|---|
| ![Dual 88SX7042 SATA controllers and J2/J3 dual UARTs](photos/closeup/closeup_sata_uarts_macs.jpg) | ![J7 edge connector, J13 header and U47 region](photos/closeup/closeup_j13_edge_pmu_region.jpg) |

| Underside `U5` Spansion `S29GL512P11TFI01` (`64 MiB` CFI NOR) & `U4` Buffer | Underside Routing Beneath `MV78200` SoC & Dual RJ45 Ports |
|---|---|
| ![U5 Spansion 64 MiB CFI NOR flash and U4 bus buffer](photos/closeup/closeup_bottom_nor_flash_u5.jpg) | ![Underside routing beneath SoC and RJ45](photos/closeup/closeup_bottom_right_routing.jpg) |

| Backplane Front — `DroboPro BP V3.1` Silkscreen & Native SATA Ports | Backplane Front — `200-00022-004` & SMD LEDs Into 18 Light Pipes |
|---|---|
| ![DroboPro BP V3.1 silkscreen and SATA ports](photos/closeup/closeup_backplane_front_silkscreen.jpg) | ![Backplane 200-00022-004 and SMD LEDs into acrylic light pipes](photos/closeup/closeup_backplane_front_diffusers.jpg) |

| Backplane Rear — `U19`/`U21` `PCA9555` + `U18`/`U20` `LM95234` + `J9` Slot | Backplane Rear — `12 V → 5 V` Buck (`L1 1R5`) & `FDS4435BZ` MOSFETs | Backplane Rear — `J10` 6-Pin `+12 V` PSU Input |
|---|---|---|
| ![Backplane PCA9555 and LM95234 thermal sensors](photos/closeup/closeup_backplane_rear_pca9555_lm95234.jpg) | ![Backplane 12V-to-5V buck converter and FDS4435BZ MOSFETs](photos/closeup/closeup_backplane_rear_buck_mosfets.jpg) | ![Backplane J10 6-pin PSU power input](photos/closeup/closeup_backplane_rear_j10_psu_in.jpg) |
