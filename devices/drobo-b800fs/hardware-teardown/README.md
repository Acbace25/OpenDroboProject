# Drobo B800fs / ProFS ("Fugitoid") — Complete Hardware Teardown, Screw Map & Silicon BOM

> **Hardware Bench Teardown (`2026-12-22`, Acbace25):** Complete step-by-step physical disassembly, screw inventory, high-voltage PSU safety notes, 19 EXIF-stripped macro photos, and **world-first verified IC Bill of Materials (BOM)** of a live **Drobo B800fs (`P/N 913-20001-001`)** — reassembled and confirmed booting cleanly afterward!

> [!CAUTION]
> **HIGH-VOLTAGE INTERNAL PSU WARNING:**
> Unlike the 5N/5N2/5D (which use external 12 V bricks), the **Drobo B800fs houses an open-frame `180 W` AC-to-DC switching power supply (`FSP180-1H01`) directly inside the chassis!** Primary-side bulk capacitors can remain charged to lethal DC voltages hours or even days after unplugging. Let the unit sit unplugged, **verify primary capacitor voltage is `0 V` with a multimeter before touching the PSU PCB**, and never power the unit with the open-frame PSU exposed.

---

## 1. Key Silicon & Architecture Discoveries (Verified From 50 MP PCB Macros)

1. **Shares the `DroboPro MB V3.1` Mainboard & `DroboPro BP V3.1` Backplane:**
   - Mainboard silkscreen: **`DroboPro MB V3.1`** (`Data Robotics 200-00021-004` / `100-00032-001`).
   - Backplane silkscreen: **`DroboPro BP V3.1`** (`Data Robotics, Inc. 200-00022-004`).
   - An unpopulated 2×24 (`48`-pin) mezzanine header **`J1`** sits on the mainboard (used on the DroboPro DAS variant for FireWire 800 / USB 2.0).
2. **PMU Silicon Confirmed — `U47` = Texas Instruments `MSP430F2132` (`M430F2132`):**
   - **CRITICAL:** The B800fs does **NOT** use the Armada XP `MSP430F2252` (`5N`/`5N2`/`5D`/`5D3`) or `MSP430F2272` (`5C`/`8D`/`B810*`)!
   - `U47` is a **28-pin TSSOP `TI MSP430F2132`** (`8 KiB` main flash `0xE000`–`0xFFFF` + `256 B` Info Flash + `512 B` RAM) — **100% matching the `0xE000..0xF4F7` MSP430 S-Record image we statically unpacked from `Fugitoid.release.bin`!** Never flash `PMU_Full_v307a.txt` or `patch_tdf_immortal_pmu.py` to a B800fs.
3. **Primary Flash Confirmed — `U5` = Spansion `S29GL512P11TFI01` (`64 MiB` Parallel CFI NOR):**
   - Mounted on the underside of the mainboard (`TSOP-56`, paired with TI `SN74ALVCH162260` bus buffer `U4`).
   - **100% confirms `@iGino`'s live Linux `mtdparts` reading** (`Issue #10`: `mtdparts=cfi_flash_0:3m@1m(kernel),21m@4m(root_fs),2m@59m(var)`): `64 MiB` total CFI NOR holds U-Boot + env (`0–1 MiB`, unmapped in Linux), Bank 1 (`LXKI` + `LXFS` + `VXIM`), Bank 2 (inactive A/B bank), and `var` (`59–61 MiB`).
4. **True 8-Lane Native SATA (ZERO Port Multipliers!):**
   - Uses **2 × Marvell `88SX7042-BDU1`** 4-port PCIe SATA-II controllers (`U24` & `U25`), giving every single one of the 8 drive bays its own dedicated 3 Gbps SATA lane across the PCIe-style gold edge connector (`J7` ↔ `J9`)!
5. **Backplane Hardware Monitoring & Per-Bay Power Switching (`DroboPro BP V3.1`):**
   - **2 × NXP `PCA9555`** (`U19` & `U21`): 16-bit I²C GPIO expanders for drive-presence detection & bay power/LED control.
   - **2 × TI / National `LM95234`** (`U18` & `U20`, marked `95234C1`): 4-channel remote + local SMBus/I²C digital thermal sensors (per-bay temperature sensing!).
   - **16 × Fairchild `FDS4435BZ`** P-channel MOSFETs (`U2`–`U17`, **2 per bay** switching `+12 V` and `+5 V` independently) with dual `100 µF 16 V` polymer caps per bay + onboard `12 V → 5 V` buck converter (`L1 1R5`, `C112`/`C113 220 µF`).

---

## 2. Verified Hardware Bill of Materials (BOM)

### Mainboard (`DroboPro MB V3.1` — `200-00021-004` / `100-00032-001`)

| Ref | IC / Component Marking | Function & Verified Specs |
|---|---|---|
| **SoC** *(under heatsink)* | **Marvell `MV78200`** | Discovery Innovation dual-core ARMv5TE AMP (Core 0 = VxWorks 5.5, Core 1 = Linux `2.6.22.18`) |
| **`U8`, `U9`, `U10`, `U11`** | **4 × SK hynix `H5PS1G63JFR-S5C`** | `1 Gb` (`128 MiB`) DDR2-800 SDRAM each = **`512 MiB` total RAM** (all 4 on top; none on bottom) |
| **`U5`** *(underside)* | **Spansion `S29GL512P11TFI01`** | **`64 MiB` (`512 Mbit`) Parallel CFI NOR Flash** (`TSOP-56`) — U-Boot, A/B firmware banks & `var` |
| **`U4`** *(underside)* | **TI `SN74ALVCH162260`** | 12-to-24-bit bus exchanger/buffer paired with `U5` CFI NOR flash |
| **`U24`, `U25`** | **2 × Marvell `88SX7042-BDU1`** | Dual 4-port PCIe SATA-II controllers (**8 dedicated SATA ports**, zero port multipliers!) |
| **`U46`** | **Marvell `88E1121R-TFE1`** | **Dual-port Gigabit Ethernet RGMII PHY** (128-pin TQFP driving BOTH rear RJ45 ports `J10`/`J11`, `25 MHz` crystal `Y4`) |
| **`U14`, `U15`** | **2 × IDT/ICS `557G-05ALF`** | PCIe `100 MHz` differential clock buffers (`U14` + `Y1` for SATA; `U15` + `Y2` for SoC/GbE) |
| **`U47`** | **TI `MSP430F2132`** (`M430F2132`) | **28-pin TSSOP Power Management Unit** (`8 KiB` flash `0xE000`–`0xFFFF`, green factory-programmed pin-1 dot) |
| **`U28`** | **TI `LM258`** | Dual op-amp near fan/power headers (`S1` unpopulated) |
| **`CON5` + `F4` + `L12`** | **3-pin Battery Header + `55-002011-01`** | **`3.7 V` Li-Ion `7500 mAh` (`27.75 Wh`)** 3×18650 parallel pack (`Rev. 01`, Japanese cells, assembled in Taiwan) |
| **Coin Cell Holder** *(top-right)* | **Vertical `CR2032` / `BR2032` Holder** | Real-Time Clock (RTC) backup coin battery |

### Debug Headers & Connectors (`DroboPro MB V3.1`)

| Ref | Pin Count / Type | Verified / Candidate Role |
|---|---|---|
| **`J2` & `J3`** | **2 × 4-pin populated right-angle headers** *(inner edge beside `J15`/`J16`)* | **Dual 3.3 V UART headers** (U-Boot/VxWorks console + Linux `2.6.22.18` console) |
| **`CON1`** | **2×10 (`20`-pin) unpopulated header** *(rear edge beside `Y4` & RJ45)* | Standard 20-pin ARM JTAG header (`MV78200`) |
| **`J13`** | **4-pin populated header** *(front/bottom edge)* | Candidate `MSP430F2132` (`U47`) Spy-Bi-Wire (`SBW`) / PMU debug header *(verify continuity to `U47` `RST`/`TEST` before connecting!)* |
| **`J1`** | **2×24 (`48`-pin) unpopulated header** | DroboPro FireWire 800 / USB 2.0 mezzanine expansion (unused on B800fs) |
| **`J7`** | **Gold PCIe-style edge-finger connector** | Plugs into backplane `J9` (all 8 SATA lanes + I²C + bay control) |

### Power Supply & Backplane (`FSP180-1H01` + `DroboPro BP V3.1`)

| Subsystem | Part Number / Markings | Specs |
|---|---|---|
| **Internal PSU** | **FSP Group `FSP180-1H01`** (`P/N: 9OC1800900`) | Open-frame internal switching PSU: `100–240 V~ 3.0 A 50–60 Hz` → **`+12 V === 15 A` (`180 W`)** |
| **Backplane PCB** | **`DroboPro BP V3.1`** (`Data Robotics, Inc. 200-00022-004`) | 8 × SATA connectors, `J9` mainboard slot, `J10` 6-pin `+12 V` PSU input, 18-pipe acrylic light diffuser harness |
| **Backplane ICs** | `U19`, `U21` (**2 × NXP `PCA9555`**) · `U18`, `U20` (**2 × `LM95234`** `95234C1`) · `U2`–`U17` (**16 × `FDS4435BZ`**) | I²C bay power/LED/detect expanders, 8-channel remote thermal sensors, dual `+12 V`/`+5 V` MOSFETs per bay |

---

## 3. Master Screw Inventory (Do NOT Mix These Up!)

Keep **4 separate magnetic tray compartments** as you disassemble — mixing screw lengths risks damaging the chassis or backplane:

| Group | Quantity | Length / Type | Where They Go |
|---|---:|---|---|
| **Group A** | **10** | Short Phillips | `6` on bottom outer shell + `4` of the `6` on top PSU bracket |
| **Group B** | **6** | Medium-Long Phillips | `2` specifically marked holes on top PSU bracket + `4` holding the drive cage (2 on each side) |
| **Group C** | **8** | Motherboard/Backplane Phillips *(distinct thread!)* | `6` securing the `DroboPro MB V3.1` mainboard + `2` flanking the backplane mainboard connector |
| **Group D** | **3** | Very Long Phillips | `3` securing the backplane metal bracket to the plastic drive-bay assembly |

---

## 4. Step-by-Step Physical Teardown Guide

### Step 1 — Remove Front Faceplate & 6 Bottom Outer-Shell Screws
1. Pull off the magnetic front drive cover and remove all drives.
2. Place the B800fs **upside down** with the rear Ethernet and AC power connectors facing you.
3. Remove the **6 short Phillips screws** (`Group A`) from the bottom panel.

![Drobo B800fs rear panel ports and dual fans](photos/01_exterior_rear.jpg)

![Drobo B800fs bottom panel showing the 6 outer-shell screws](photos/02_bottom_6_screws.jpg)

---

### Step 2 — Slide Off the Outer Metal Shell
With all 6 bottom screws removed, carefully slide the inner chassis out of the outer black metal shell, **taking care not to tear or lose the front rubber gasket** surrounding the drive bays.

![Outer metal shell removed showing internal chassis and front rubber gasket](photos/03_outer_shell_removed.jpg)

---

### Step 3 — Remove the 6 Top PSU Bracket Screws (Watch the 2 Longer Screws!)
Flip the unit **right-side up** with the 8 drive bays facing you. Remove the **6 Phillips screws** holding the top PSU bracket:
- **4 short screws** (`Group A`)
- **2 longer screws** (`Group B`) — **pointed out directly below!** Keep them separated.

![Pointing out the 2 longer top PSU bracket screw holes](photos/04_top_psu_2_long_screws.jpg)

---

### Step 4 — Remove the Internal `FSP180-1H01` Power Supply (HIGH-VOLTAGE CAUTION!)
1. Gently lift and push the PSU and its metal bracket **to the right** so it clears the retention tab on the drive bay cage.
2. Lift it upward and swing it **to the left** so you can clearly see and unplug the **2 power connectors** on the board.
3. **Safety reminder:** Never touch the underside or primary capacitors of the open-frame `FSP180-1H01` PSU until you have verified **`0 V` with a multimeter**!

![Lifting and swinging the PSU bracket left to unplug the two power connectors](photos/05_psu_lift_connectors.jpg)

![Open-frame internal PSU board showing primary high-voltage capacitors](photos/06_psu_internal_board.jpg)

![FSP Group FSP180-1H01 12V 15A 180W internal PSU label](photos/07_psu_fsp180_label.jpg)

---

### Step 5 — Remove the 4 Side Drive-Bay Screws & Lift Out the Drive Cage
1. With the PSU removed, locate the **2 Phillips screws on each side** of the chassis (**4 total**, `Group B` — the **exact same longer size** as the 2 longer top screws; at this point you should have **6 longer screws** and **10 shorter screws** set aside).
2. With the unit right-side up and the drive bays facing you, **pull the front of the drive cage straight toward you**, then lift the rear upward and pull the entire 8-bay cage cleanly out of the chassis!

![Side view pointing out the 2 longer drive-bay retention screws per side](photos/08_drive_cage_4_side_screws.jpg)

![Entire 8-bay drive cage with acrylic light-pipe diffuser harness removed](photos/09_drive_cage_slide_out.jpg)

---

### Step 6 — Remove the Aged Li-Ion Battery (`55-002011-01`) & `DroboPro MB V3.1` Mainboard
1. The full motherboard is now exposed! **Strongly recommended:** unplug and remove the aged blue **`55-002011-01`** (`3.7 V` `7500 mAh` 3-cell 18650) battery pack from `CON5` (Velcro-strapped to the right wall) to prevent swelling or leakage on 10+ year-old cells.
2. Unplug the **3 remaining board connectors** (2 on the left, 1 on the right — fans/power switch).
3. Remove the **6 motherboard Phillips screws** (`Group C` — completely different thread from Groups A & B!).
4. Gently lift and pull the `DroboPro MB V3.1` motherboard straight out.

![Full DroboPro MB V3.1 motherboard exposed inside chassis with fans and battery](photos/10_motherboard_in_chassis.jpg)

![OEM 55-002011-01 3.7V 7500mAh 27.75Wh 3-cell Li-Ion battery pack](photos/11_battery_55_002011_01.jpg)

![Removed DroboPro MB V3.1 mainboard top overview](photos/12_mb_top_overview.jpg)

#### Mainboard High-Resolution Silicon Macros

![Macro of MV78200 heatsink, 88E1121R dual-GbE PHY, U47 TI MSP430F2132 PMU, and CON1 ARM JTAG](photos/13_mb_soc_pmu_gbe_macro.jpg)

![Macro of dual Marvell 88SX7042 4-port SATA controllers, J2 and J3 dual UART headers, and J7 edge fingers](photos/14_mb_sata_uarts_macro.jpg)

![Underside macro showing U5 Spansion S29GL512P11TFI01 64 MiB CFI NOR flash and U4 bus buffer](photos/15_mb_bottom_nor_flash.jpg)

---

### Step 7 — Disassemble the 8-Bay Drive Cage & Backplane (`DroboPro BP V3.1`)
1. Place the removed drive-bay enclosure **face-down** (drive bay openings resting on your workbench mat).
2. Remove the **2 Phillips screws** flanking the mainboard edge connector (`Group C`, same thread as the motherboard screws).
3. Using both hands, gently push the **top metal frame** (the metal holding the plastic drive-bay guides — **NOT the green backplane PCB!**) to create clearance, then carefully slide the backplane board off — **watch the fragile 18-pipe acrylic light diffuser harness attached to the backplane!**
4. Remove the **3 very long Phillips screws** (`Group D` — unique length, do not mix with any other group!) and give the backplane assembly a firm, gentle pull straight up so it pops off cleanly.

![Backplane separated from the 8-bay drive cage showing the 18-pipe acrylic light diffuser harness](photos/16_backplane_removal_diffusers.jpg)

![DroboPro BP V3.1 front side with 8 native SATA connectors and SMD LEDs](photos/17_backplane_top_8bays.jpg)

![DroboPro BP V3.1 underside showing dual NXP PCA9555 expanders, dual LM95234 thermal sensors, and 16 FDS4435BZ bay power MOSFETs](photos/18_backplane_bottom_pca9555_lm95234.jpg)

---

### Step 8 — Reassembly & Verification
Reassemble in exact reverse order (making sure the front rubber gasket seats cleanly around the drive cage and every screw group goes back to its matching holes). Power on to verify normal boot — all 8 bay LEDs + blue capacity gauge illuminate cleanly!

![Reassembled Drobo B800fs powered back on with front LEDs active](photos/19_reassembled_booted.jpg)
