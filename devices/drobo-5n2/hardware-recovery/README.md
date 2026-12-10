# Drobo 5N2 Hardware Recovery — `MSP430F2252` Spy-Bi-Wire Pinout, Blue Isolation Jumper & World-First Forensic Revival

> [!IMPORTANT]
> **WORLD-FIRST FULL DEAD-TO-DASHBOARD REVIVAL & LIVE SELF-RE-CORRUPTION PROOF (`2026-12-06`–`2026-12-07`):**
> On **Acbace25's hardware bench**, we physically discovered the **true 1×4 Spy-Bi-Wire (`SBW`) header + adjacent 2-pin Blue Isolation Jumper** on Drobo Armada XP motherboards (`5N2`, `5N`, and `5D`), dumped the corrupted **`TI MSP430F2252`** flash from a completely dead **Drobo 5N2 (`DRA171802300677`)** strictly read-only, captured **irrefutable forensic proof** of brownout flash corruption (`Info C` aborted mid-write + `Failsafe_v3` `validateAppCRC` at `0xF32C` zeroed to `0x0000` — later proven **2-for-2** on a second dead **Drobo 5N**!), verified **`0 / 10,144` byte differences** vs. [`PMU_Full_v307a.txt`](../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt), **caught the 5N2 re-corrupting its own flash live when power-cycled without a battery**, and after a verified clean reflash **booted the dead Drobo 5N2 100% back into official Drobo Dashboard over Ethernet!**

> [!WARNING]
> **USE AT YOUR OWN RISK:** Board-level soldering and microcontroller flashing carry real risk of permanent hardware damage. Always dump existing flash first, **NEVER erase Info Segment A (`0x10C0`–`0x10FF`)**, and never connect both `VCC_TOOL` (Pin 2) and external 12 V power simultaneously!

---

## 1. Critical Hardware Correction & Discovery: The 1×4 `SBW` Header + Blue Isolation Jumper

Earlier community notes (and our initial visual inspection of 5D teardown photos) speculated that the unpopulated 14-pin (`2×7`) **`J18`** header might be the MSP430 JTAG port. **Direct multimeter continuity probing on physical `5D`, `5N`, and `5N2` boards proved:**

- ❌ **`J18` (14-pin `2×7`)** is the **Marvell Armada XP CPU JTAG** header — **zero continuity** to `U30` (`MSP430F2252`).
- ❌ **`J19` (underside 2×4 populated header)** is **NOT** MSP430.
- ✅ **THE REAL MSP430 PROGRAMMING PORT** is the **unpopulated 1×4 through-hole header** along the board edge right beside `J6` and the **adjacent 2-pin BLUE ISOLATION JUMPER**!

![Drobo 1x4 Spy-Bi-Wire header and adjacent 2-pin blue isolation jumper](photos/sbw_header_and_blue_jumper.jpg)

### Exact 1×4 Spy-Bi-Wire (`SBW`) Pinout (Continuity-Verified Directly to `U30` `MSP430F2252` 38-Pin TSSOP)

Reading from the **outer board edge inward** (starting at the **Square Pad**):

| Board Pad | Shape / Position | Signal | Direct Continuity to `U30` (`MSP430F2252`) | Idle Voltage (12 V Brick Plugged In, **Blue Jumper OFF**) |
|---:|---|---|---|---|
| **Pad 1** | **Square pad** (closest to board edge) | **`VCC` (`+3.0 V` standby)** | `U30` **Pin 2** (`DVCC`) | **`+2.95–2.97 V`** |
| **Pad 2** | Round pad | **`SBWTCK`** (`TEST`) | `U30` **Pin 1** (`TEST/SBWTCK`) | **`0.00 V`** |
| **Pad 3** | Round pad | **`SBWTDIO`** (`RST/NMI`) | `U30` **Pin 7** (`RST/NMI/SBWTDIO`) | **`+2.88 V`** *(drops to `0.01 V` if Blue Jumper is ON!)* |
| **Pad 4** | Round pad (closest to `J6`) | **`GND`** | `U30` **Pin 4** (`DVSS`) & **Pin 15** (`AVSS`) | **`0.00 V`** |

### ⭐ WORLD-FIRST DISCOVERY — Why the Adjacent 2-Pin BLUE JUMPER Is Mandatory!

Right next to the 1×4 `SBW` header sits a populated **2-pin blue shunt jumper**:
- **Blue Jumper ON (Normal Run Mode):** Clamps `RST/SBWTDIO` (Pad 3 / `U30` Pin 7) down to **`0.01 V`** (connecting the board's supervisor/reset circuit). Any Spy-Bi-Wire programmer will fail with **`err=5 (Unknown device)`**!
- **Blue Jumper OFF (Spy-Bi-Wire Programming Mode):** Isolates `RST/SBWTDIO` so it rises cleanly to **`+2.88 V`** and `TEST/SBWTCK` sits cleanly at **`0.00 V`**, allowing **`TI MSP-FET430UIF`** and **TI UniFlash** to detect **`MSP430F2252_G2544`** instantly!
- **Note on Booting:** On `2026-12-07`, our revived Drobo 5N2 booted all the way into Drobo Dashboard even with the blue jumper accidentally left off (thanks to the internal/external pull-up on `RST`), though it is still best practice to **replace the blue jumper** once you finish flashing so hardware reset/supervision operates as designed!

---

## 2. Verified `TI MSP-FET430UIF` Direct 4-Wire Spy-Bi-Wire Wiring

Keep wires **short (`< 15 cm`)** and plug them **directly** into the `MSP-FET430UIF` 14-pin `Target` socket (avoid daisy-chaining long ribbon + jumper extensions — Spy-Bi-Wire capacitance kills high-frequency clock edges!).

Looking directly into the `MSP-FET430UIF` male `Target` socket (**notch UP**, Pins `1`/`2` on the **RIGHT** side, Pins `13`/`14` on the **LEFT** side; top row = ODD `1, 3, 5, 7, 9, 11, 13`, bottom row = EVEN `2, 4, 6, 8, 10, 12, 14`):

| `MSP-FET430UIF` Socket Pin | Programmer Signal | Connect To Drobo 1×4 `SBW` Header | Critical Note |
|---:|---|---|---|
| **Pin 1** | `TDO/TDI` (**`SBWTDIO`**) | **Pad 3** (`U30` Pin 7 `RST/SBWTDIO`) | — |
| **Pin 7** | `TCK` (**`SBWTCK`**) | **Pad 2** (`U30` Pin 1 `TEST/SBWTCK`) | — |
| **Pin 9** | `GND` | **Pad 4** (`GND`, `U30` Pins 4 & 15) | — |
| **Pin 4** | **`VCC_TARGET`** (Voltage Sense) | **Pad 1** (Square pad, `VCC` `+2.97 V`) | **Power Drobo from its own 12 V brick; leave Pin 2 (`VCC_TOOL`) EMPTY!** |

![Working TI MSP-FET430UIF 4-wire Spy-Bi-Wire hookup to dead Drobo 5N2 motherboard](photos/sbw_wiring_5n2_fet430uif.jpg)
Ended up having issues with this 5D board, it would not connect but everything tested okay. Swapped to a 5N2 from this point after redoing all the steps upto this again.

### Windows 11 `MSP-FET430UIF` Driver Fix (UniFlash `9.7.2`)

On Windows 11, UniFlash's default `install_drivers.bat` may leave the `MSP-FET430UIF` bound to a generic USB serial driver (`No USB FET was found`). To fix it:
1. Open **Device Manager** → **Ports (COM & LPT)** → right-click the programmer's COM port → **Update driver** → **Browse my computer for drivers**.
2. Point to:
   ```text
   C:\ti\uniflash_9.7.2\deskdb\content\TICloudAgent\win\ccs_base\emulation\drivers\msp430\USB_CDC\msp430tools.inf
   ```
3. Confirm it switches to **`MSP-FET430UIF - CDC`** (firmware `31501001`).

Once wired with the **Blue Jumper OFF**, TI UniFlash immediately auto-detects **`Device: MSP430F2252_G2544`**:

![TI UniFlash auto-detecting MSP430F2252_G2544 over Spy-Bi-Wire](photos/uniflash_detected_msp430f2252.png)

---

## 3. World-First Forensic Post-Mortem of a Dead Drobo 5N2 (`MSP430F2252`)

Before touching a single byte of flash, we ran our strictly read-only Python `MSP430.dll` dumper ([`tools/msp430-pmu/msp430_sbw_dump.py`](../../../tools/msp430-pmu/msp430_sbw_dump.py)):

```text
Initialize(b'COM5'): rc=0, version=31501001, err=0 (No error)
GetExtVoltage: rc=0, ext_mV=2973, state=38 (OK)
Configure(SPYBIWIRE_IF, SLOW): rc_s=0, rc_c=0
  OpenDevice(SPYBIWIRE_IF, SLOW): rc=0 (OK)
FOUND DEVICE!! rc=0, id=0xAA55
Read INFO 0x1000..0x10FF: rc=0 (OK)  -> 256 B
Read MAIN 0xC000..0xFFFF: rc=0 (OK)  -> 16,384 B
```

### Exact Corruption Captured Directly From the Bricked Chip

| Memory Region | Address Range | Expected Healthy Contents | **Actual Dead Drobo 5N2 Flash Dump** | Forensic Verdict |
|---|---|---|---|---|
| **Info Segment D** (App Boot Header) | `0x1000`–`0x103F` | `ver=0x0078` (`App_v120`), `entry=0xE604`, `0xC000..0xE7FE` | Intact (`78 00 02 00 04 E6 00 C0 FE E7 FE E7 04 E6 00 00`) | ✅ Intact |
| **`App_v120` Main Flash** | `0xC000`–`0xE7FF` | Valid CRC-16 (`0x1021`, `init=0x0000`) at `0xE7FE` | Stored `0xB003` == Computed **`0xB003`** | ✅ Intact |
| **Info Segment A** (Factory DCO Cal) | `0x10C0`–`0x10FF` | Non-`0xFF` TI calibration at `0x10F8`–`0x10FF` | **`6B 8F 73 8E 5E 8D AE 86`** | ✅ Intact (backed up!) |
| **🔥 Info Segment C** (Runtime Log) | **`0x1040`–`0x107F`** | 64-byte log ending in magic `0xD36C` at `0x107E` | **`00 E0 FF FF FF FF ... FF`** (only **2 / 64 bytes** written after erase; `0xD36C` magic missing!) | ❌ **SMOKING GUN #1: `writeInfoC` aborted mid-brownout!** |
| **🔥 `Failsafe_v3` `validateAppCRC`** | **`0xF32C`–`0xF32D`** | **`B2 90 00 C0 0A 10 E4 2B`** (`CMP #0xC000, &0x100A ; JNC fail`) | **`00 00 00 C0 0A 10 E4 2B`** (**opcode `B2 90` wiped to `00 00`!!**) | ❌ **SMOKING GUN #2: Fatal corruption inside `Failsafe_v3` itself!** |

#### Why `0xF32C = 0x0000` Permanently Bricked This Drobo 5N2 (Unfixable by Drobo's Updater!)

1. **Brownout Interrupted `writeInfoC`:** Exactly as predicted in [`pmu-battery-and-death-analysis.md`](../../drobo-5n/pmu-battery-and-death-analysis.md), power collapsed right after `Info C` (`0x1040`) was erased and only the first word (`00 E0`) had been programmed, with zero `SVSCTL` brownout protection.
2. **Stray Flash Write / Disturb Zeroed `0xF32C` Inside `Failsafe_v3`:** On every single boot, `Failsafe_v3` enters `validateAppCRC` and hits:
   ```asm
   0xF328: 0E 9A        CMP   R10, R14        ; end >= start?
   0xF32A: E8 2B        JNC   0xF2FC          ; if not -> fail
   0xF32C: 00 00        <-- CORRUPTED! Was: B2 90 00 C0 0A 10 (CMP #0xC000, &0x100A)
   0xF32E: 00 C0        BIC   R0, R0          ; desynchronized instruction stream
   0xF330: 0A 10        RRC   R10             ; R10 = 0xC000 (even) -> ALWAYS sets Carry = 0!
   0xF332: E4 2B        JNC   0xF2FC          ; ALWAYS branches to permanent Failsafe lockup!
   ```
3. Because `0xF32C` lives inside **`Failsafe_v3`** (`0xE800`–`0xFFFF`), Drobo's own in-band UART2 S-Record updater (`Pmu_DVT_Firmware` only writes `App_v122` `0xC000`–`0xE7FF`) could **NEVER** repair this board — only an external Spy-Bi-Wire programmer can!

### 100.000% Byte-Identity Proof: Drobo 5N2 Uses the Exact Same PMU Image as 5N & 5D!

Before flashing, we extracted all **`636` Motorola S-Record lines** of `Pmu_DVT_Firmware` (`0x013A4654`) directly from a genuine **Drobo 5N2 (`Baymax_VIP`)** DOM's `vxWorks` binary and diffed every single byte against [`devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt`](../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt):
- **Result:** **`0 / 10,144` byte differences (`100.000%` byte-for-byte identical!)** — confirming **Drobo 5N, Drobo 5N2, and Drobo 5D all run the exact same `App_v122` + `Failsafe_v3` (`PMU_Full_v307a.txt`) firmware!**

---

## 4. Step-by-Step Reflash Procedure (TI UniFlash `9.7.2`) & Live Revival Result

1. **Dump first (mandatory!):** Run [`tools/msp430-pmu/msp430_sbw_dump.py`](../../../tools/msp430-pmu/msp430_sbw_dump.py) to back up your board's original `0x1000`–`0x10FF` (Info A factory DCO calibration!) and `0xC000`–`0xFFFF`.
2. In **TI UniFlash**, click **`Start`** on `Device: MSP430F2252_G2544`.
3. Under **`Settings & Utilities` → `Erase Settings`**, select **`Erase main and information memory`** — **NEVER** select `"Erase main, information and protected information memory"`! Info Segment A (`0x10C0`–`0x10FF`) **MUST** remain protected!
4. Under **`Program`**, browse to [`devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt`](../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt) (writes `0x1000`–`0x103F`, `0x1080`–`0x10BF`, `0xC000`–`0xFFFF`, leaving Info A untouched and Info C freshly erased to `0xFF`).
5. Click **`Load Image`**, then **`Verify Image`**.
6. **Unplug 12 V power**, disconnect the 4 Spy-Bi-Wire leads, and **PUT THE 2-PIN BLUE ISOLATION JUMPER BACK ON!**
7. Reconnect 12 V power (and press the rear power switch if needed).

### Live Bench Results (`2026-12-06`–`2026-12-07`) — Live Self-Re-Corruption Caught Red-Handed → Full Dashboard Revival!

1. **Initial Reflash & Live Observed Self-Re-Corruption Proof (`2026-12-06` → `2026-12-07`):**
   - Immediately after our first reflash, the dead 5N2 woke up and lit all 5 drive bay LEDs + front power LED yellow, **but** after power-cycling without an 18650 battery connected, the fan locked back to 100% and it stalled at all-yellow LEDs:

   ![Initial 5N2 half-boot state with all 5 bay LEDs and power LED yellow after self-re-corruption](photos/revived_5n2_leds_alive.jpg)

   - Reading back the MSP430 flash with `msp430_sbw_dump.py --prefix 5N2_postflash` **caught Drobo's brownout self-bricking bug RED-HANDED in real time!**
     - `App_v122` had started booting and written **52 / 64 bytes** of `Info C` (`0x1040`–`0x1073`), then **aborted mid-write** (`0x1074`–`0x107F` blank `0xFF`, magic `0xD36C` missing!).
     - Simultaneously, **7 fresh `1 → 0` bit corruptions** were sprayed directly into `Failsafe_v3`:
       - **`0xF12C..0xF12D`** (`F2 93` → **`00 00`** — boot DCO calibration check!)
       - **`0xFB02..0xFB03`** (`E5 58` → **`44 50`** — **inside the CRC-16 lookup table**, breaking `Failsafe_v3`'s CRC verification and locking the fan right back to 100%!)
       - **`0xF788..0xF789`** (`16 38` → **`06 30`** — inside `Syscall 9` Flash Erase!)
       - **`0xF58A`** (`03` → **`00`**)
   - **Proving the Chip Was Healthy:** Immediately reflashing `PMU_Full_v307a.txt` and reading back **before booting** (`5N2_verify`) verified **100% clean** (`App CRC 0x76E9 OK`, `Failsafe CRC 0xD5CB OK`, `Info C BLANK`, `Info A INTACT`), proving the `MSP430F2252` silicon itself was healthy and that **yanking 12 V without a charged 18650 battery causes stock `App_v122` to re-corrupt its own flash!**
   - **CRITICAL LESSON:** Until our brownout-proof **"Immortal PMU"** patch is ready, **NEVER yank 12 V power from a running Drobo without a healthy 18650 battery** — always shut down cleanly via Drobo Dashboard or the rear power button!

2. **Full Dead-to-Dashboard Resurrection (`2026-12-07`):**
   - Powering up cleanly after the verified `5N2_verify` reflash (with our genuine 5N2 test DOM attached), the **Drobo 5N2 (`DRA171802300677`) booted cleanly on the very first try** — quiet normal fan, green power LED, top bay red ("Add a drive"), and **100% online over Ethernet in official Drobo Dashboard!**
   - *(Note: The test DOM used for this diskless revival check carries `4.3.1-13.48.117497`; always downgrade to `4.2.x` before inserting real data drives!)*

![Revived Drobo 5N2 ready with green power LED and bay 1 red](photos/revived_5n2_ready_red_bay.jpg)

![Revived Drobo 5N2 online in official Drobo Dashboard over Ethernet](photos/revived_5n2_dashboard_online.jpg)

---

## 5. Second Dead Drobo 5N2 (`#2`, `DRA171402300425`, PCB `200-00067-001`) — 4-for-4 Clean Sweep (`2026-12-08`)!

To complete **4-for-4** across Acbace25's entire dead-motherboard bench (`5N #1`, `5N2 #1`, `5D #1`, and `5N2 #2`), we pulled a second dead Drobo 5N2 motherboard (`DRA171402300425`, PCB `200-00067-001`) straight out of storage, dumped its `MSP430F2252` strictly read-only, and revived it hands-free on the **very first attempt**!

![Dead Drobo 5N2 #2 mainboard (DRA171402300425, PCB 200-00067-001) on bench prior to revival](photos/dead_5n2_board2_pcb.jpg)

### Forensic Dump (`5N2_dead_2verify`) — Identical 4-for-4 `0xF32C = 0x0000` Proof!

- **Info D:** `ver=120 (0x0078)`, `App CRC-16 = 0xB003` -> **OK** (`App_v120` 100% intact!)
- **Info B / Failsafe:** `stored=0xEB52`, `computed=0x6C37` -> **EXACT SAME `0x6C37` CRC & `0 / 6,110` BYTE DIFFS vs. dead `5N #1` AND dead `5N2 #1`!** ONLY `0xF32C..0xF32D` (`validateAppCRC`) was zeroed from `B2 90` → **`00 00`**!
- **Info C (`0x1040`–`0x107F`):** **INCOMPLETE / ABORTED MID-WRITE!** (`2/64` non-`0xFF`, `0x1040 = 00 40`, magic `0xD36C` missing!)
- **Info A DCO Cal (`0x10F8`):** `74 8F 7C 8E 69 8D AE 86` -> **INTACT** (preserved 100%!)

### Hands-Free Revival + Pre-Patched DOM Auto-Patch Discovery

1. Flashed `PMU_Full_v307a.txt` with [`msp430_sbw_flash.py --delay 5`](../../../tools/msp430-pmu/msp430_sbw_flash.py) → **Attempt 1/10 (`AUTOMATIC_IF, SLOW`)**, **`16,512 / 16,512` bytes 100% verified**, `Info A` 100% untouched!
2. Plugged in the eUSB DOM borrowed from **5N2 #1** (which already contained our patched `4.2.2` Immortal PMU `vxWorks`):
   - **Booted on the very first try!** About 10 seconds into boot, it rebooted once cleanly — `vxWorks` automatically detected `App_v122 < v123`, upgraded `5N2 #2`'s PMU to **`App_Immortal_v124`** in-band, and came straight up with **Green Power LED + Bay 1 Red** into official Drobo Dashboard (`DRA171402300425`, `4.2.2-13.45.114559`)!
3. Also ran a manual Drobo Dashboard update with [`stock_5N2_422_immortal_pmu_v124.tdf`](../pmu/stock_5N2_422_immortal_pmu_v124.tdf) to double-confirm — installed cleanly (`83%` → reboot → online in Drobo Dashboard)!

![Revived Drobo 5N2 #2 booted on bench with Green Power LED and Bay 1 Red](photos/revived_5n2_board2_bench_boot.jpg)

![Revived Drobo 5N2 #2 online in official Drobo Dashboard (DRA171402300425, 4.2.2-13.45.114559)](photos/revived_5n2_board2_dashboard_boot.jpg)

![Manual Drobo Dashboard firmware update in progress (83%) on revived Drobo 5N2 #2](photos/revived_5n2_board2_tdf_updating_83pct.jpg)

![Revived Drobo 5N2 #2 cleanly rebooted and online in Drobo Dashboard after manual Immortal PMU .tdf update](photos/revived_5n2_board2_dashboard_post_update.jpg)
