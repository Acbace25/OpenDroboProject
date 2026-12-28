# DroboShare ("Sled") — Complete Teardown, Verified Silicon BOM, Brick-Risk Analysis & Universal Drobo DAS Guide

Complete step-by-step physical disassembly, metal sleeve & fascia clip removal, full motherboard extraction, **both-sides PCB silicon hardware map**, brick-risk comparison, and Universal Drobo DAS (`5D` / `5D3` / `5C` / `Gen3` / `Mini` / `S` / `Pro`) guide for the **Data Robotics DroboShare (`Model: DR00D-E`, `P/N 905-00001-002`, PCB `ASSY 100-000200-001` / `P/N: EPB0004450`)** — documented & photographed in 50 MP by **Acbace25** (`2026-12-27`, across two physical bench units: Unit #1 `S/N TDA091660649` / `MAC 00:1A:62:00:46:86` and Unit #2 `S/N TDA085161630` / `MAC 00:1A:62:00:37:A3`).

> [!WARNING]
> **SAFETY, ESD & FRAGILE PCB CONNECTOR NOTICE:**
> - Always unplug the external `12 V DC` power adapter and any attached USB/Ethernet cables before opening the DroboShare.
> - **Watch out when cutting the rubber feet** if using a Stanley/craft knife — cut slowly and away from your fingers along the casing seam line.
> - **Extremely fragile light connectors (`CON2` & `CON4`):** On physical units, **both 2-pin white front-light sockets can feel very loose on the PCB**! Always support the white header housing with one finger while pressing the retention tab and gently pulling the plug straight out so you do not lift a PCB pad.
> - Provided **AS-IS with no warranty** under GNU GPL-3.0.

**Tools Needed:** Phillips #1 / #2 screwdriver, **2-compartment magnetic screw tray** (the 4 outer bottom screws and 4 inner motherboard screws are **different sizes** — keep them separate!), Stanley knife or plastic spudger (to slice or peel the 4 bottom rubber feet), and a soft ESD-safe mat.

---

## Master Screw Inventory (Do NOT Mix These Up!)

| Screw Group | Quantity | Type / Size | Exact Locations |
|---|---:|---|---|
| **Group A** | **4** | Outer chassis Phillips | `4` recessed screws on the bottom panel securing the black outer metal shell to the inner frame |
| **Group B** | **4** | Inner motherboard Phillips *(different size/thread from Group A!)* | `4` screws securing the `ASSY 100-000200-001` PCB to the chassis stand-offs (`H1`, `H3`, `H4`, `H5`) |

---

## 1. Quick Answers (TL;DR)

1. **Does DroboShare have a "bricking" problem like the 5N / 5N2 / 5D?**
   - **NO MSP430 PMU brownout self-bricking!** Full front-and-back motherboard removal proves there is **zero TI MSP430 PMU** and **zero internal 18650 battery pack** on the DroboShare board. It only has a removable **`CR2032` 3 V lithium coin cell (`BT1`)** for the **`NXP PCF8563T` (`U15`)** wall-clock RTC — when `BT1` dies, the clock resets to `1970-01-01` until NTP syncs; it **cannot brick** the unit.
   - **The only real bricking risk is flash-time power loss during `/dev/mtdblock0` kernel flashing** (~5 seconds during a `.tds` upgrade, because there is no A/B kernel slot). Even then, U-Boot remains intact in parallel NOR flash (`U14`), and **both a populated 2×5 UART0 header (`CON5`) and a 2×10 JTAG header (`CON6`)** sit right on the PCB for serial/JTAG recovery!
2. **Hidden Underside Hardware Discovery (`128 MiB` RAM + `88E1118` GbE PHY + `24C02` EEPROM!):**
   - Pulling the motherboard completely out of the chassis revealed **a second `64 MiB` Hynix DDR-400 chip (`U12`) mirrored directly underneath `U11`** — proving the board physically carries **`128 MiB` (`2 × 64 MiB`, 32-bit bus) DDR-400 SDRAM**, alongside an underside **Marvell Alaska `88E1118-NNC1` Gigabit Ethernet PHY (`U17`)** and **`CSI 24C02WI` 2 Kbit I²C EEPROM (`U16`)**!
3. **Can DroboShare work with ANY Drobo DAS (including a Drobo 5D)?**
   - **Stock `v1.1.2` artificially blocks newer USB Drobos with ONE single ARM32 branch instruction!**
   - In `usr/sbin/sledd` (`PNPManager::buildESAID` @ VA `0x00056410`, file offset `0x0004E410`), stock firmware checks `idVendor == "19b9"` and then rejects any `idProduct` other than `"0000"` or `"4d10"` (Gen1/Gen2 only) via **`bne 0x0005657c` (`0x1A000059`)**.
   - Patching that **single 4-byte instruction to `NOP` (`0xE1A00000`)** unlocks **all Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) while still ignoring non-Drobo USB devices.
   - Ready-to-flash custom firmware: [**`DS-ODP-CF-SSH+UNIVERSAL_DAS`**](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) (see live 5D test caveats in [Section 5](#5-universal-drobo-das-5d--5d3--5c--gen3--mini--s--pro-analysis--live-5d-test-guide) below!).

---

## 2. Step-by-Step Disassembly Guide

All 24 step-by-step photos below were captured in 50 MP by **Acbace25** (EXIF-stripped) from Unit #2 (`S/N TDA085161630`, `MAC 00:1A:62:00:37:A3`), followed by Unit #1 comparison close-ups.

### Step 1 — Exterior Overview (Top, Front Fascia & Rear I/O)
Before opening the unit, inspect the top rubber-pad cutouts (where a Gen1/Gen2 Drobo's feet nest), the glossy black front fascia with the DroboShare `S` logo, and the rear I/O panel (recessed factory-reset switch, Gigabit Ethernet RJ-45, 2× USB 2.0 Host, and `12 V DC` barrel jack).

| Top Vented Metal Shell | Front Glossy Fascia (`S` Logo) | Rear I/O Ports (Reset, GbE, 2× USB 2.0, `12 V`) |
|---|---|---|
| ![Step 1a — DroboShare top exterior](photos/teardown/01a_exterior_top.jpg) | ![Step 1b — DroboShare front fascia](photos/teardown/01b_exterior_front.jpg) | ![Step 1c — DroboShare rear I/O ports](photos/teardown/01c_exterior_rear_ports.jpg) |

---

### Step 2 — Flip Upside Down, Remove 4 Bottom Screws (`Group A`) & Remove or Cut the 4 Rubber Feet
1. Place the DroboShare **upside down** with the **rear ports facing you** (`02a`).
2. Undo the **4 Phillips screws (`Group A`)** recessed along the left and right bottom channels — set them aside in their own compartment.
3. The **4 circular rubber feet** bridge directly across the seam between the outer metal shell and the inner base plate. Either **peel off all 4 rubber feet completely**, or carefully **slice each rubber foot straight along the seam line with a Stanley knife** (`02b`) so the outer shell can slide freely without tearing the pads.

| Bottom Panel — 4 `Group A` Screws & 4 Rubber Feet Bridging Seam | Screws Removed & All 4 Rubber Feet Sliced Cleanly Along Seam |
|---|---|
| ![Step 2a — Bottom 4 screws and rubber feet](photos/teardown/02a_bottom_4_screws_and_feet.jpg) | ![Step 2b — Screws removed and rubber feet cut along seam](photos/teardown/02b_bottom_screws_removed_feet_cut.jpg) |

---

### Step 3 — Slide Metal Enclosure to the Rear & Remove the Front Fascia
1. With the 4 bottom screws out and the rubber feet freed/cut, **slide the black metal enclosure toward the rear ports** (`03a`). This completely exposes the **front fascia** and its retaining edge (`03b`).
2. **Gently slide the front fascia to either the left or the right while pulling gently upward** so the plastic retaining clips release cleanly and the fascia lifts completely off (`03c`).

> [!TIP]
> **Take Your Time on the Front Fascia Clips!** The front fascia clips can be a bit fiddly — work slowly and gently left/right while lifting upward rather than forcing them, and note the clear acrylic LED lightpipe poking out of the inner frame once the fascia is free (`03c`).

| Slide Black Metal Shell Toward Rear Ports | Front Fascia Completely Exposed | Front Fascia Unclipped & Removed (Lightpipe Visible) |
|---|---|---|
| ![Step 3a — Slide outer shell toward rear](photos/teardown/03a_slide_shell_to_rear.jpg) | ![Step 3b — Front fascia exposed](photos/teardown/03b_front_fascia_exposed.jpg) | ![Step 3c — Front fascia removed](photos/teardown/03c_front_fascia_removed.jpg) |

---

### Step 4 — Slide Metal Shell Forward to Expose Clips & Remove the Rear Fascia
1. Now that the front fascia is off, **slide the black metal casing as far as it will go toward the front** (`04a`).
   - *(Note: The shell **will not** come off over the front end — sliding it forward is specifically what uncovers the rear fascia's retaining clips!)*
2. Inspect the exposed **left and right rear fascia clips** (`04b`, `04c`) and gently unclip the **rear fascia** (`04d`), exposing the rear metal I/O bracket and port cutouts.

| Slide Outer Metal Shell All the Way Forward | Left Rear Fascia Clip Exposed |
|---|---|
| ![Step 4a — Slide outer shell forward](photos/teardown/04a_slide_shell_forward.jpg) | ![Step 4b — Left rear fascia retaining clip](photos/teardown/04b_rear_fascia_clip_left.jpg) |

| Right Rear Fascia Clip Exposed | Rear Fascia Unclipped & Removed |
|---|---|
| ![Step 4c — Right rear fascia retaining clip](photos/teardown/04c_rear_fascia_clip_right.jpg) | ![Step 4d — Rear fascia removed](photos/teardown/04d_rear_fascia_removed.jpg) |

---

### Step 5 — Slide Outer Metal Casing Completely Off Toward the Rear Ports
With **both** the front and rear plastic fascias removed, **slide the black outer metal shell straight off toward the rear ports** (`05a`). It now slides completely free, separating the outer cover from the inner chassis and fully exposing the DroboShare motherboard (`05b`).

| Sliding Outer Shell Straight Off Toward Rear Ports | Outer Metal Shell & Open Inner Chassis Separated |
|---|---|
| ![Step 5a — Slide shell off toward rear](photos/teardown/05a_slide_shell_off_rear.jpg) | ![Step 5b — Outer shell separated from inner chassis](photos/teardown/05b_outer_shell_separated.jpg) |

---

### Step 6 — Carefully Unplug Both Front-Light Connectors (`CON2` & `CON4`), Remove 4 Motherboard Screws (`Group B`) & Lift Motherboard Out
1. Inspect the exposed motherboard inside the inner metal frame (`06a`–`06e`). Notice the **two black-and-white twisted front-light cables**:
   - **Right-side light connector (`CON2`):** Located next to the populated `CON5` 2×5 UART0 header and `BT1` `CR2032` coin cell (`06b`).
   - **Left-side light connector (`CON4`):** Located directly next to the rear recessed reset switch (`SW2`) and RJ-45 port (`06d`).
2. **Unplug both 2-pin white front-light connectors (`07a`):** Press the small retention tab and pull each plug gently straight out.
   > [!CAUTION]
   > **Hold the PCB Header Socket Down!** On physical units, **both white 2-pin connectors (`CON2` and `CON4`) can be very loose on the PCB** — press the tab gently and support the PCB socket with a finger while unplugging so you don't strain the solder joints.
3. Undo the **4 motherboard Phillips screws (`Group B`)** at `H1`, `H3`, `H4`, and `H5`. **Keep these 4 screws strictly separate from the 4 outer-shell `Group A` screws** — they are a different size!
4. **Route the reset-button-side light cable (`CON4`) back through the main chassis cutout** so both light cables hang cleanly out of the way (`07b`).
5. Gently **pull the motherboard slightly back toward the front of the unit** (so the rear ports clear the rear bracket cutouts) and **lift the PCB cleanly up and out** (`07b`).

| Motherboard Seated in Chassis (Both Light Cables Visible) | Right-Side Loose Connector `CON2`, `CON5` UART0 & `BT1` `CR2032` | Center Board (`88F5182`, `U11` DDR, `U14` NOR, `U13` Latch) |
|---|---|---|
| ![Step 6a — Motherboard in chassis](photos/teardown/06a_mb_in_chassis_overview.jpg) | ![Step 6b — CON2 light cable and CON5 UART0](photos/teardown/06b_con2_light_cable_and_uart.jpg) | ![Step 6c — Center silicon in chassis](photos/teardown/06c_mb_soc_flash_ram_in_chassis.jpg) |

| Rear Edge Showing `CON4` Next to `SW2` Reset Button | Rear Port Bracket Close-Up (Reset, GbE, 2× USB, `12 V`) |
|---|---|
| ![Step 6d — Rear edge and CON4 reset-side cable](photos/teardown/06d_rear_io_and_con4_reset_cable.jpg) | ![Step 6e — Rear ports bracket close-up](photos/teardown/06e_rear_ports_bracket_closeup.jpg) |

| Pressing Tab to Unplug Loose 2-Pin Light Connector | Cables Routed Clear (`CON4` Back Through Chassis) — Pull Forward & Lift Out |
|---|---|
| ![Step 7a — Unplugging front light connector](photos/teardown/07a_unplug_front_light_connector.jpg) | ![Step 7b — Motherboard pulled forward and lifted out](photos/teardown/07b_mb_slide_forward_lift_out.jpg) |

---

### Step 7 — Bare Motherboard Inspection (Top & Underside Macro Gallery)
With the motherboard completely removed from the chassis, **both sides of `ASSY 100-000200-001` (`P/N: EPB0004450`)** are 100% visible — revealing the **second `64 MiB` Hynix DDR-400 chip (`U12`, bringing total board RAM to `128 MiB`!)**, the **Marvell Alaska `88E1118-NNC1` Gigabit Ethernet PHY (`U17`)**, and the **`CSI 24C02WI` I²C EEPROM (`U16`)**!

| Bare Motherboard Top (`ASSY 100-000200-001`, Unit #2) | Bare Motherboard Underside (`P/N: EPB0004450`, `S08D1901-B1`) | Underside Silicon Close-Up (`U12` DDR, `U17` `88E1118`, `U16` `24C02WI`) |
|---|---|---|
| ![Step 8c — Bare motherboard top full view](photos/teardown/08c_pcb_top_full_bare.jpg) | ![Step 8a — Bare motherboard underside full view](photos/teardown/08a_pcb_underside_full.jpg) | ![Step 8b — Underside RAM, Marvell PHY, and EEPROM](photos/teardown/08b_pcb_underside_ram_phy_eeprom.jpg) |

#### Unit #1 (`S/N TDA091660649`, `MAC 00:1A:62:00:46:86`) Reference Close-Ups
Captured during the initial Unit #1 bench inspection (confirming identical PCB layout with multi-source `74LVC244A` at `U2` — TI on Unit #1 vs. NXP on Unit #2):

| Unit #1 Full Chassis & Front Acrylic Lightpipe | Unit #1 Top Overview & Labels | Unit #1 `CON5` UART0, `CON6` JTAG & `88F5182` Close-Up |
|---|---|---|
| ![Unit 1 full chassis and lightpipe](photos/03_full_chassis_and_lightpipe.jpg) | ![Unit 1 PCB top overview](photos/02_pcb_top_overview.jpg) | ![Unit 1 SoC, RAM and CON5 UART0 closeup](photos/06_pcb_soc_ram_uart_closeup.jpg) |

| Unit #1 Rear Ports | Unit #1 Silicon Markings | Unit #1 `BT1` / `U14` / `CON5` / `CON6` |
|---|---|---|
| ![Unit 1 rear ports](photos/01_rear_ports_and_chassis.jpg) | ![Unit 1 silicon markings](photos/04_pcb_silicon_and_labels.jpg) | ![Unit 1 headers and NOR flash](photos/05_pcb_headers_bt1_flash.jpg) |

---

### Step 8 — Reassembly Notes
Reassemble in exact reverse order:
1. Seat the motherboard back into the chassis rear-ports-first, fasten the **4 `Group B` motherboard screws** (`H1`, `H3`, `H4`, `H5`), route the `CON4` light wire cleanly back in place, and gently reconnect both **`CON2` and `CON4`** light connectors.
2. Slide the **black outer metal shell** completely back onto the inner frame from the rear, and fasten the **4 `Group A` bottom screws** (and re-seat the rubber feet if removed).
3. > [!IMPORTANT]
   > **Put the Front and Rear Fascias Back On LAST!** Do **not** clip the front or rear plastic fascias back onto the inner frame until the metal shell is already back in place — otherwise the outer casing cannot slide over them.

---

## 3. Verified Hardware Silicon & Component BOM

Every IC part number below was read directly off the 50 MP top and underside PCB photographs and cross-verified against `v1.1.2.tds`'s decompressed `vmlinux` (`Linux-2.6.12.6-arm1`):

| Ref / Side | Part Number / Marking | Verified Function & Spec | Notes |
|---|---|---|---|
| **PCB Silkscreen (Top & Bottom)** | Top: `data robotics, inc.` · `ASSY 100-000200-001`<br>Bottom: `S08D1901-B1` · `P/N: EPB0004450` · `CA-P121 94V-0 V1.1` | Main DroboShare ("Sled") Logic Board | Chassis label: `Model: DR00D-E`, `P/N 905-00001-002`, `DC 12V ⎓ 850mA`. Unit #1 `S/N TDA091660649` (`00:1A:62:00:46:86`), Unit #2 `S/N TDA085161630` (`00:1A:62:00:37:A3`) |
| **`U10` (Top Center BGA)** | **Marvell `88F5182-A2` `C500`** (`88F5-BEG1`, `GU69631.0`) | **Orion-2 ARM926EJ-S @ `500 MHz`** (ARMv5TE) | Confirmed in `vmlinux` (`88F5182 A2`, `RD-88F5182-NAS-2/3`); integrated GbE MAC, USB 2.0 EHCI, XOR engine, DDR & Flash controllers |
| **`U11` (Top) + `U12` (Bottom)** | **2× Hynix `HY5DU121622DTP-D43`** (`KOR`, `512 Mbit` / `32M × 16` each) | **`128 MiB` Total (`2 × 64 MiB`, 32-bit bus) DDR-400 SDRAM** | Discovered by removing the PCB completely! (`U12` sits mirrored directly underneath `U11`; `mem=32M` in `vmlinux` is only the dev-board fallback cmdline overridden by U-Boot) |
| **`U14` (Top)** | **Spansion `S29GL128P11TFI01`** | **`16 MiB` (`128 Mbit`) Parallel CFI NOR Flash** | TSOP-56, `110 ns`; stores U-Boot, Linux `uImage` (`/dev/mtdblock0`), JFFS2 rootfs, and `/etc/sled` config |
| **`U13` (Top)** | **Texas Instruments `ALVCH162260`** | **12-bit to 24-bit Multiplexed D-Type Latch** | Address/data bus interface between `88F5182` Device Bus and `U14` parallel NOR flash |
| **`U17` (Bottom)** | **Marvell Alaska `88E1118-NNC1`** (`GY64821.2 0838 A1S`) | **10/100/1000BASE-T RGMII Gigabit Ethernet PHY** | Positioned directly behind `CON3` RJ-45 (`UDE RDA-105BAK1A`); driven by Orion `egiga` + `E1116PhyB` PHY table in `vmlinux` |
| **`U16` (Bottom)** | **Catalyst Semi `CSI 24C02WI`** (`40B36C`) | **`2 Kbit` (`256 B`) I²C Serial EEPROM** | Underside 8-pin SOIC near mounting hole `H3` (board/MAC/configuration EEPROM) |
| **`BT1` + `U15` + `Y1` (Top)** | **`CR2032` 3 V Coin Cell (`BT1`)** + **NXP `PCF8563T` (`8563T`, `U15`)** + **`32.768 kHz` Crystal (`Y1`)** | **Real-Time Clock (RTC) Subsystem** | Verified in `vmlinux` (`PCF8563`) & read/written by `/sbin/drclock`; removable `CR2032` holder — dead battery only resets wall clock |
| **`U2` (Top)** | **TI / NXP `74LVC244A`** (`LVC244A`) | **Octal Buffer / Line Driver (JTAG)** | Positioned right next to `CON6` (20-pin JTAG); TI on Unit #1, NXP on Unit #2 |
| **`OSC1` (Top)** | **`HXO-36B 25.000 MHz`** | **25 MHz System / Ethernet Reference Oscillator** | Drives `88F5182` PLL and `88E1118` Gigabit PHY clock |
| **`U3`–`U9` (Top) & `F1`/`F2` (Bottom)** | `U3` **AOS `AOZ1013AI`** (`Z1013AI` + `L2` `4R7` + `SK34A` `D4`); `U4`–`U6` `G31` (`2R2` ×3); `U7` `G16` (`4R7`); `U8`/`U9` LDOs; `F1`/`F2` `075` (`750 mA` USB polyfuses) | **Direct `12 V` → `5 V` / `3.3 V` / `2.5 V` / `1.8 V` / `1.2 V` Power Rails + USB Overcurrent Protection** | **Zero battery charger IC, zero 18650 cells, zero MSP430 PMU!** |
| **`CON5` (Populated, Top)** | **2×5 (10-pin) Male Shroudless Header** | **Marvell Orion `UART0` Serial Console (`3.3 V` TTL)** | Populated right out of the factory! Stock `/etc/init.sh` ends with unauthenticated `exec /bin/sh` directly on this console! |
| **`CON6` (Unpopulated, Top)** | **2×10 (20-pin) Through-Hole Footprint** | **Standard 20-pin ARM JTAG Header** | Alongside `BT1` and `U2` (`LVC244A`); enables unbricking even if U-Boot in `U14` were erased |
| **`CON7` (Unpopulated, Top)** | **1×4 Through-Hole Footprint** | **4-Pin Auxiliary Header** | Located along left edge directly beside `SW2` reset switch |
| **`CON2` & `CON4` (Top)** | **2× 2-Pin White JST Connectors** | **Front Acrylic LED Lightpipe Cables** | `CON2` (right edge by `CON5` UART0) and `CON4` (bottom-left by `SW2` reset button) — both sockets can be loose on the PCB! |
| **`SW2` (Populated) / `SW1` (Unpopulated)** | `SW2`: Right-angle rear tactile switch<br>`SW1`: Unpopulated 2-pin footprint | **Recessed Rear Factory-Reset Switch (`MVSled_Switch`)** | Holding `SW2` at boot wipes `/etc/sled`, rotates logs, and resets `PCF8563T` RTC to `1970-01-01` |
| **Rear I/O (`CON1`, `CON3`, `CON8`, `CON9`)** | `CON3` `UDE RDA-105BAK1A` GbE RJ-45, `CON8`/`CON9` 2× USB 2.0 Host, `CON1` `12 V` DC Barrel | **External Connectivity** | Both USB 2.0 ports support Drobo DAS units **and** Ralink `rt73`/`rt2870` USB Wi-Fi dongles |

---

## 4. Complete Brick-Risk Analysis (DroboShare vs. Drobo 5N / 5N2 / 5D)

| Risk Factor | Drobo 5N / 5N2 / 5D | **DroboShare ("Sled")** | Verdict |
|---|---|---|---|
| **MSP430 PMU Brownout Self-Bricking** | **CRITICAL** on stock firmware (dead 18650 pack browns out MSP430 `Info C` write → wipes `0xF32C`) | **IMPOSSIBLE** — there is **no MSP430 PMU** and **no 18650 battery pack** on this board! | **100% Immune** |
| **Dead RTC Coin Cell (`BT1` `CR2032`)** | N/A | Only resets `PCF8563T` RTC to `1970-01-01` until NTP syncs (`set_clock_from_ntp.sh`); zero flash corruption risk | **Harmless** |
| **Stock `.tds` Firmware Upgrade Kernel Flash** | A/B dual-slot on 5N2 / DOM-removable on 5D | **MODERATE** — `SledUpgrade::flashKernelFile` (`0x0000fdac`) runs `dd if=<kernel> of=/dev/mtdblock0 bs=128k count=16` with **no A/B fallback slot**! Power loss during those ~5 seconds (or a bad `uImage`) stops Linux boot. | **Only real brick risk** — mitigated by keeping stock `uImage` untouched & having `CON5` UART! |
| **U-Boot Recovery Safety Net** | Requires soldering/probing SWD/SBW if PMU dies | **BUILT-IN** — U-Boot is NOT touched by `.tds` upgrades, and **`CON5` (populated 2×5 UART0)** + **`CON6` (20-pin JTAG)** allow direct U-Boot `tftpboot`/`loadb` kernel recovery! | **Very Recoverable** |
| **Stock Security Exposure** | Stock analytics phone-home, no SSH | **HIGH on stock if SSH enabled raw** — empty-password `user::500:500:`, shared factory Dropbear RSA key, open guest `force user = root` Samba, unauthenticated UART `exec /bin/sh` | **Fixed by `--harden` in our custom `.tds`** |

### Safe Bench Protocol (Especially Since You Have 2 Units!)
1. **Keep one unit 100% untouched stock** as your golden reference unit.
2. **Probe `CON5` with a multimeter first (power off, then power on)** before plugging in a 3.3 V USB-TTL UART adapter:
   - Identify **GND** (continuity to RJ-45 metal shield / mounting screw holes `H1`, `H3`, `H4`, `H5`), **3.3 V** (`~3.3 V` steady — **NEVER connect VCC from your USB-TTL!**), **TX** (idles at `~3.3 V`, dips/toggles on boot), and **RX** (`~0 V` or weak pull-up, does not drive).
   - Connect **GND, TX, RX only** at `115200 8N1` (standard Marvell Orion U-Boot & Linux `ttyS0` baud rate) to capture U-Boot `printenv` + full `dmesg` + `/proc/mtd`!
3. **Dump `/dev/mtd0`..`/dev/mtdN` before or right after flashing** (either over `CON5` serial shell or via SSH), saving a complete 16 MiB raw NOR backup (`dd if=/dev/mtdblockX ...`) over the network!
4. **Never cut power** during the ~30-second `.tds` upgrade reboot (all OpenDrobo custom `.tds` images preserve the **100% bit-for-bit identical stock `uImage` kernel**, modifying only the rootfs `.tar.gz`).

---

## 5. Universal Drobo DAS (`5D` / `5D3` / `5C` / `Gen3` / `Mini` / `S` / `Pro`) Analysis & Live 5D Test Guide

### Why Stock DroboShare `v1.1.2` Rejects a Drobo 5D (Exact ARM32 Disassembly Proof)

We traced the complete USB hotplug → SCSI device discovery → partition mount pipeline inside `usr/sbin/sledd` (`1,372,499 B`, unstripped ARM32 ELF) and `vmlinux` (`Linux-2.6.12.6-arm1`):

1. **Step 1 — SCSI Vendor Check (`PNPManager::isESA` @ VA `0x000557d8`): ALREADY PASSES FOR ALL DROBOS!**
   - `isESA()` opens `/sys/block/sdX/device/vendor` and checks only for `"TRUSTED"`, `"trusted"`, `"DROBO"`, or `"drobo"`.
   - Every Drobo DAS (`Gen1`, `Gen2`, `S`, `Pro`, `5D`, `Mini`, `Gen3`, `5C`, `5D3`, `8D`) reports `"DROBO"` / `"TRUSTED"` and **passes**.
2. **Step 2 — USB VID/PID Gate (`PNPManager::buildESAID` @ VA `0x000563cc..0x00056414`, file offset `0x0004E3CC..0x0004E414`): THE ONLY HARDCODED LOCK!**
   ```asm
   ; Read /sys/bus/usb/devices/.../idVendor and idProduct
   0x000563c0: bl   strcmp          ; idVendor == "19b9" (Data Robotics USB VID 0x19B9)
   0x000563cc: bne  0x0005657c      ; reject non-Data-Robotics USB devices (KEPT INTACT!)

   0x000563e4: bl   strcmp          ; idProduct == "0000" (Drobo Gen1)
   0x000563f0: beq  0x00056414      ; accept Gen1

   0x00056404: bl   strcmp          ; idProduct == "4d10" (Drobo Gen2)   [foff 0x4E404]
   0x00056408: mov  r3, r0          ;                                     [foff 0x4E408]
   0x0005640c: cmp  r3, #0          ;                                     [foff 0x4E40C]
   0x00056410: bne  0x0005657c      ; <-- REJECTS 5D/5D3/5C/Gen3/Mini/S!  [foff 0x4E410]
   ```
   - **Patch (`--universal-das` in [`tools/tds_pack.py`](../../tools/tds_pack.py)):** Overwrites **`0x0004E410`** from `1A000059` (`bne 0x0005657c`) → **`E1A00000` (`mov r0, r0` / `NOP`)**!
   - Result: **Every Data Robotics `19b9:*` USB Drobo DAS is now accepted** while random USB flash drives/printers (`idVendor != "19b9"`) are still safely ignored!
3. **Step 3 — `ESA_FEATURE_SUPPORTS_DROBOSHARE` (`0x200`) Audit: NOT BLOCKING!**
   - We audited **every** caller of `getFeatureTable` and every bitmask test for `0x200` / `lsr #9` in `sledd`: `sledd` **never** rejects a Drobo for missing bit 9 (`0x200`). It only inspects bit 10 (`0x400` = `SUPPORTS_NEW_LUNINFO2`) to choose `getLUNInfo2` vs `getLUNInfo`.
4. **Step 4 — Kernel 64-Bit LBA & GPT Partition Support (`vmlinux`): ALREADY COMPILED IN!**
   - `vmlinux` (`Linux-2.6.12.6-arm1`) ALREADY has **`CONFIG_LBD=y`** (64-bit `sector_t` for >2 TiB LUNs) AND **`CONFIG_EFI_PARTITION=y`** (`EFI PART` GPT support)!
   - `LinuxSupportThread::findPartitionPath` automatically scans all partitions on `/dev/sdX` and picks the **largest partition** (`partition Size: %llu`), which automatically skips the 16 MiB Windows MSR partition (`/dev/sda1`) on a Drobo 5D and targets the NTFS data partition (`/dev/sda2`)!

### Honest Live-Test Caveat for Drobo 5D (`64 TiB` Thin-Provisioned NTFS vs. 2008 `ufsd.ko`)
- Drobo 5D exposes a **`64 TiB` thin-provisioned GPT NTFS LUN** (`16 KiB` clusters), whereas DroboShare's 2008 Paragon `ufsd.ko` driver was officially rated up to `8 TB` / `16 TB` NTFS.
- **What we want to observe live when you plug your Drobo 5D into the patched DroboShare over USB 2.0:**
  1. Does `sledd` recognize the 5D in `/var/log/sledd.log` and mount `/dev/sda2` via `ufsd.ko` over SMB?
  2. If `ufsd.ko` rejects a `64 TiB` NTFS volume (check `dmesg`), what exact error does `ufsd` log? (And does a Drobo 5D formatted with **HFS+** or **ext3** via in-kernel Linux drivers mount & share immediately over Gigabit Ethernet?!)

### Step-by-Step Drobo 5D Live Test Commands (Over SSH!)
After flashing [**`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`**](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) to one unit:

```bash
# 1. SSH into DroboShare (Dropbear 0.48 needs legacy KEX/RSA/cipher/MAC flags on modern OpenSSH)
#    Default password: opendrobo
ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa -o Ciphers=+aes128-cbc -o MACs=+hmac-sha1 root@<DROBOSHARE_IP>

# 2. Live-verified on hardware (2026-12-27):
#    free -> Mem: 126320 KB (full 128 MiB U11+U12 active in Linux!)
#    /proc/mtd -> mtd0: 00200000 "kernel" (2 MiB), mtd1: 00d80000 "root_fs" (13.5 MiB)
#    /proc/cmdline -> console=ttyS0,115200 mtdparts=phys_mapped_flash:2m(kernel),13824k@2m(root_fs) root=/dev/mtdblock1 rw ...
cat /etc/opendrobo-release
cat /proc/mtd
free
cat /proc/cmdline

# 3. Plug Drobo 5D into either rear USB 2.0 port and watch live detection + mount!
dmesg | tail -n 60
cat /proc/partitions
mount
tail -n 80 /var/log/sledd.log
```

---

## Related Documentation
- [**DroboShare Device Hub (`README.md`)**](README.md)
- [**How the DroboShare Actually Works (`how-it-works.md`)**](how-it-works.md)
- [**DroboShare Custom Firmware Hub (`custom-firmware/README.md`)**](custom-firmware/README.md)
- [**DroboShare Static Reverse-Engineering Dossier (`reverse-engineering.md`)**](reverse-engineering.md)
- [**`tools/tds_pack.py`**](../../tools/tds_pack.py) — Zero-dependency `.tds` unpacker, repacker & patcher
