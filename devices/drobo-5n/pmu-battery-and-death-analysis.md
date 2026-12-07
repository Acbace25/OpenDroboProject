# Drobo 5N MSP430 PMU Battery Logic & "Dead Drobo" Brick Root-Cause Analysis

> [!IMPORTANT]
> **Hardware Scope & WORLD-FIRST LIVE FORENSIC PROOF (`5N` + `5D` + `5N2` Verified — `2 / 4` Dead Boards Fully Revived Into Drobo Dashboard!):**
> - **Drobo 5N, Drobo 5D & Drobo 5N2 (`U30` = Texas Instruments `MSP430F2252`, 38-pin TSSOP):** All three physically verified! Extracting all `636` S-Records from Drobo 5D `4.2.3` (`0x02F36FF0`, `0 / 10,304` diffs) AND Drobo 5N2 `vxWorks` (`0x013A4654`, `0 / 10,144` diffs) confirms **`100.000%` byte-identical** `App_v122` firmware across **5N, 5D, and 5N2** matching [`PMU_Full_v307a.txt`](firmware/pmu/PMU_Full_v307a.txt)!
> - **WORLD-FIRST 2-FOR-2 CORRUPTION PROOF + LIVE SELF-RE-CORRUPTION PROOF (`2026-12-06`–`2026-12-07`):** Using our **`TI MSP-FET430UIF`** + newly discovered **1×4 Spy-Bi-Wire header & Blue Isolation Jumper** (*note: 14-pin `J18` is Armada XP JTAG, not MSP430!*), we dumped **TWO independent bricked boards** (**`Drobo 5N2 #1`** `DRA171802300677` AND **`Drobo 5N #1`** `DRA165101A00178`) strictly read-only:
>   1. **BOTH boards had `Info C` (`0x1040`–`0x107F`) aborted mid-brownout write** (`2/64` bytes on 5N2; `14/64` bytes on 5N; `0xD36C` magic missing on both!), **AND**
>   2. **BOTH boards had the EXACT SAME 2 bytes at `0xF32C..0xF32D` inside `Failsafe_v3` `validateAppCRC` zeroed from `B2 90` → `00 00`** (on `5N #1`, restoring ONLY `0xF32C` turns the Failsafe CRC-16 from `0x6C37` into the exact stored `0xEB52` — 1-in-65,536 proof!).
>   3. **Live Self-Re-Corruption Caught Red-Handed:** On `5N2 #1`, power-cycling without an 18650 battery after the first reflash caused stock `App_v122` to abort `writeInfoC` at byte `52/64` and spray `7` fresh `1→0` corruptions into `Failsafe_v3` (`0xF12C` DCO init, `0xF58A`, `0xF788` Flash Erase, `0xFB02` CRC-16 table!). After a clean verified reflash, **BOTH `Drobo 5N #1` (`4.2.1`) AND `Drobo 5N2 #1` (`4.3.1` test DOM) booted 100% into official Drobo Dashboard over Ethernet!** See [`devices/drobo-5n/hardware-recovery/`](hardware-recovery/README.md) & [`devices/drobo-5n2/hardware-recovery/`](../drobo-5n2/hardware-recovery/README.md)!
> - **CRITICAL REAL-WORLD FINDING (`2026-12-04`) — DO NOT ASSUME REMOVING THE 18650 PREVENTS PMU DEATH!** Both our 5D live test AND our 5N2 live self-re-corruption proof show that yanking 12 V without a healthy 18650 battery (`0 V < 3.20 V`) causes `App_v122` to fire `batteryPanicShutdown` (`0xDB5E`) → unguarded `writeInfoC` (`0xDD78`) on dying bulk caps and brick the board! Always shut down cleanly via Dashboard / rear power button until our **"Immortal PMU"** patch is ready!
> - **Active Main Focus (`2/4` Fully Revived!):** `Drobo 5N #1` ✅ and `Drobo 5N2 #1` ✅ are back online in Drobo Dashboard! Next up: dump & revive `5N2 #2` and `5D #1`, then build & verify the permanent **brownout-proof "Immortal PMU" patch** for `App_v122`!
> - *(Legacy/non-Armada-XP models — `Gen2`, `S`, `DroboPro`, `FS`, `B800fs`, `B800i`, `B1200i` — do **not** use MSP430 / `Pmu_DVT_Firmware`. Always verify your board's PMU IC markings before flashing!)*

Complete, machine-code-verified analysis of how the **Drobo 5N** Power Management Unit (PMU) measures AC and Li-ion battery voltage, switches onto battery power, writes runtime status to internal flash, and **why aged Li-ion batteries permanently lock Drobo 5N (and potentially similar MSP430-equipped units) into the infamous "no front lights, constant fan speed, dim fast-blinking rear power LED" failure state**.

Every memory address, register bit, voltage formula, and blink period below was disassembled directly from official Drobo 5N PMU firmware [`firmware/pmu/PMU_Full_v307a.txt`](firmware/pmu/PMU_Full_v307a.txt) (`Failsafe_v3` + `App_v122`) and cross-verified against unstripped Drobo 5N `4.2.1` [`vxWorks`](firmware/4.2.1/README.md) (which embeds the exact same `App_v122` S-Record image as `Pmu_DVT_Firmware` @ `0x013a4078`) and [`runesa.vxe`](firmware/4.2.1/README.md).

---

## 1. Executive Summary — Why Aged Li-Ion Drobo 5N Units Die With That Exact Symptom

The widely observed dead-Drobo symptom on **Drobo 5N** (and reported on similar Armada XP units, though physical PMU hardware is only confirmed on 5N so far) — **all front-panel LEDs off, fan locked at constant speed, and the rear power-switch LED blinking rapidly/dimly** — is **100% reproduced in the MSP430 Failsafe bootloader (`0xE860`–`0xE958` & `0xEC94`)**:

1. **AC Power Masks a Dead Li-Ion Cell (Proven in Both `vxWorks` and `runesa.vxe`):**
   - While 12 V wall power is connected, the internal charger rail floats the battery ADC sense node (`ADC10` `A1`) near ~4.1–4.2 V even when the Li-ion cell has high internal resistance (ESR) or near-zero capacity.
   - `vxWorks` `pmuVoltageDisplay` (`0x010aead0`) literally checks if `V_ac > 0.999 V` and prepends **`"unknown, probably <= "`** to the battery voltage readout!
   - `runesa.vxe` `showBattState` (`0x001d3730`) explicitly prints **`"(NOTE: batt voltage inaccurate when charging)"`**.
   - Consequently, the MSP430's `BATT_LOW` flag (`< 3.200 V`) stays **`0`** on wall power, fooling the PMU into believing the backup battery is healthy.
2. **Instant Voltage Collapse Triggers a Flash Erase/Write With ZERO Brownout Guard:**
   - The moment AC fails (or the PMU engages battery backup via `0xDAFE(1)` → `P4.1 = 1, P3.7 = 1`), the degraded Li-ion cell collapses under load below **`3.200 V`** (`0xCFE4: CMP #0x0C80, R12`).
   - `App_v122` enters `batteryPanicShutdown` (`0xDB5E`), which immediately calls `0xDCD0` → `writeInfoC` (`0xDD78`) → Failsafe syscalls `9` (**Flash Segment Erase**, `FCTL1 = 0xA502`) and `10` (**Flash Word Write**, `FCTL1 = 0xA540`) to log the failure into Info Flash Segment C (`0x1040`–`0x107F`), followed immediately by a forced Watchdog reset (`WDTCTL = 0x5A0B`).
   - **Critical Firmware Bug:** Neither `App_v122` nor `Failsafe_v3` **ever configures or checks the MSP430 Supply Voltage Supervisor (`SVSCTL` @ `0x0055` = 0 code references)**. Erasing/programming MSP430 flash while $V_{\text{CC}}$ droops below $V_{\text{CC(min,flash)}} = 2.2\text{ V}$ starves the internal flash charge pump and causes flash disturb / corruption across adjacent Info Flash Segment D (`0x1000`–`0x103F`, the App Boot Header!) or App code (`0xC000`–`0xE7FD`).
3. **Permanent Failsafe Lockup Produces the Exact Three Physical Symptoms:**
   - On every reset, `Failsafe_v3` (`0xF2E2`–`0xF372`) computes a strict CRC-16 over **`0x1000..0x103F` + `0xC000..0xE7FD`** and compares it against `[0xE7FE]`.
   - When corrupted, Failsafe sets `APP_CORRUPT` (`&0x0206 |= 0x40`) and traps forever in `failsafeMainLoop` (`0xE860`–`0xE958`):
     - **Constant Fan Speed:** `0xF3D4` disconnects TimerA PWM from `P1.2`/`P1.3` (`AND.B #0xF3, &P1SEL`) and `0xE87C` latches `P1.2 = 1` (constant unregulated fan).
     - **Zero Front-Panel Lights:** `App_v122` never runs; the Armada XP SoC either fails to receive VRM power-good or boot-loops on empty PMU replies (`pmuCmd: "V" --> ""`) before initializing the front PCA9555 LED expanders.
     - **Rapid / Dim Blinking Rear Power LED (`P4.6`):** `0xE934`–`0xE958` toggles `XOR.B #0x40, &P4OUT` every **`260 ms`** (`0x1A` ticks) on AC, **`250 ms` / `1750 ms`** (`0x19`/`0xAF` — **12.5% dim pulse!**) on battery, and `0xEC94` toggles `P4.6` on **every CPU loop pass** while waiting for VRM Power-Good (`P3.0`)!

---

## 2. Silicon Architecture Correction (MSP430F22xx Family Verified!)

Community repair posts often refer to the Drobo 5N/5D3 PMU chip as an `MSP430F1611`. Disassembling `PMU_Full_v307a.txt` and `Pmu_DVT_Firmware` proves that the **5N / 5D3 unified PMU binary is compiled for the TI MSP430F22xx family** (e.g., `MSP430F2234` / `MSP430F2254` / `MSP430F2274`, 16 KB+ Flash, 512 B RAM, **Spy-Bi-Wire**):

| Hardware Feature in `PMU_Full_v307a.txt` | Observed Address / Value | MSP430F1611 (1xx) | **MSP430F22xx (2xx) — Exact Match** |
|---|---|---|---|
| **ADC Peripheral** | `0x01B0` (`ADC10CTL0`), `0x01B2` (`ADC10CTL1`), `0x01B4` (`ADC10MEM`), `0x004A` (`ADC10AE0`) | `ADC12` (`0x0140`–`0x01A8`) — no `ADC10`! | ✅ **10-bit `ADC10` (`0x01AE`–`0x01BC`)** |
| **UART / I²C Peripheral** | `0x0060`–`0x0067` (`USCI_A0`), `0x0068`–`0x0069` (`USCI_B0`) | `USART0/1` (`0x0070`–`0x007F`) — no `USCI`! | ✅ **`USCI_A0` (UART2) + `USCI_B0` (I²C)** |
| **Factory DCO Calibration** | `0x10FC` (`CALDCO_8MHZ`), `0x10FD` (`CALBC1_8MHZ`), `0x10FE` (`CALDCO_1MHZ`), `0x10FF` (`CALBC1_1MHZ`) | None in 1xx family | ✅ **Info Segment A (`0x10C0`–`0x10FF`)** |
| **Info Flash Layout** | Four **64-byte** segments (`0x1000`, `0x1040`, `0x1080`, `0x10C0`) | Two 128-byte segments (`0x1000`, `0x1080`) | ✅ **Seg D (`1000`), Seg C (`1040`), Seg B (`1080`), Seg A (`10C0`)** |
| **RAM Stack Top (`SP`)** | `0xE804: MOV #0x0400, SP` (512 B RAM `0x0200`–`0x03FF`) | 10 KB RAM (`0x1100`–`0x38FF`) | ✅ **512 B–1 KB RAM starting at `0x0200`** |
| **Debug Interface** | 2-wire Spy-Bi-Wire (TI LaunchPad) | 4-wire JTAG only (no SBW!) | ✅ **Native Spy-Bi-Wire (SBW)** |

*(Always verify the exact laser-etched part number on your board's PMU IC when selecting a target device in TI UniFlash, and **NEVER erase Info Segment A `0x10C0`–`0x10FF`** — see Section 6!)*

---

## 3. Complete MSP430 Memory & Vector Map (`PMU_Full_v307a.txt`)

| Address Range | Size | Segment / Role | Exact Contents Verified |
|---|---:|---|---|
| `0x0200`–`0x03FF` | 512 B | SRAM (`SP = 0x0400`) | Shared flags (`0x0204`, `0x0206`), TimerB tick (`0x020E`), flash target (`0x0216`), ISR vectors (`0x0238`–`0x0246`), UART RX/TX rings (`0x0248`/`0x0278`), 64 B runtime log mirror (`0x02D2`–`0x0311`), `V_ac` (`0x0306`), `V_batt` (`0x0308`), `PMU_State` (`0x0341`) |
| **`0x1000`–`0x103F`** | **64 B** | **Info Segment D — App Boot Header** | `ver=0x007A` (`v122`), `hdr_ver=0x0002`, `entry=0xE5F0`, `start=0xC000`, `end=0xE7FE`, `crc_ptr=0xE7FE`, `entry_dup=0xE5F0` |
| **`0x1040`–`0x107F`** | **64 B** | **Info Segment C — Persistent Runtime Log** | Rewritten on EVERY boot, shutdown, fan/LED default change, and battery panic (`0xDD78`); magic `0xD36C` at `+0x3E` (`0x107E`) |
| `0x1080`–`0x10BF` | 64 B | Info Segment B — Failsafe Header | `ver=0x3000` (`v3`), `hdr_ver=0x0002`, **`jump_table=0xEA00`** (`&0x1084`), `start=0xE800`, `end=0xFFDE` |
| **`0x10C0`–`0x10FF`** | **64 B** | **Info Segment A — TI Factory Clock Cal** | **`CALDCO_8MHZ` (`0x10FC`), `CALBC1_8MHZ` (`0x10FD`), `CALDCO_1MHZ` (`0x10FE`), `CALBC1_1MHZ` (`0x10FF`)** — **DO NOT ERASE!** |
| `0xC000`–`0xE7FF` | 10,240 B | **`App_v122` Main PMU Firmware** | Entry `0xE5F0`, ADC10 battery/AC monitor, thermal/fan PWM, UART2 command parser, state machine (`0`–`7`), CRC-16 stored at `0xE7FE` |
| `0xE800`–`0xFFDF` | 6,112 B | **`Failsafe_v3` Bootloader & Syscalls** | Reset `0xE804`, App CRC gate `0xF2E2`, 17-entry syscall table `0xEA00`, flash erase `0xF77C` / write `0xF800`, S-Record parser `0xEE00`, Failsafe loop `0xE860` |
| `0xFFE0`–`0xFFFF` | 32 B | Interrupt Vector Table | `RESET -> 0xE804`, `TB0 -> 0xF726`, `USCI_RX -> 0xFBC2`, `USCI_TX -> 0xF9C6`, `ADC10 -> 0xF8EC`, `P1 -> 0xF8A0`, `P2 -> 0xFCC2`, `WDT -> 0xFD80` |

### Failsafe Syscall Table (`&0x1084` → `0xEA00`, 17 Syscalls `0..16`)

`App_v122` never touches flash registers (`FCTL1`/`FCTL2`/`FCTL3`) directly — it calls into `Failsafe_v3` through the pointer at `0x1084` (`0xEA00`):

- **Syscall `1` (`0xEA48` → `0xF200`):** Sub-op `0` (`0xF232`) sets the active Info Flash target pointer `&0x0216` after range-checking `(addr - 0x1000) < 0x80` (`0x1000`–`0x107F`).
- **Syscall `9` (`0xEB14` → `0xF77C`):** Disables interrupts, unlocks `FCTL3 = 0xA500`, sets `FCTL1 = 0xA502` (**Segment Erase**), dummy-writes `0` to `[&0x0216]`, spins on `BUSY`, relocks `FCTL3 = 0xA510`.
- **Syscall `10` (`0xEB34` → `0xF800`):** Unlocks `FCTL3 = 0xA500`, sets `FCTL1 = 0xA540` (**Word Write**), writes `R14` words (byte-swapped via `SWPB`) to `[&0x0216]`, relocks `FCTL3 = 0xA510`.
- **Syscall `11` (`0xEB5A` → `0xFF3E`):** Reads words from `[&0x0216]` into RAM.

---

## 4. Exact Battery, AC & Thermal Sensing Math (`App_v122`)

`App_v122` cycles `ADC10` across three channels (`0xDA9E`–`0xDAF6`) and converts raw 10-bit readings (`0..1023`) inside `0xCF98`–`0xD0A2`:

| Channel Mask (`&0x0338`) | `ADC10CTL1` | Physical Input | Exact Firmware Conversion Formula | RAM Var | Threshold & Action |
|---:|---|---|---|---|---|
| `1` | `0x1018` (`INCH_1` = `A1`) | **1S Li-Ion Backup Battery** | $V_{\text{batt}} = \lfloor \text{ADC} \times 408456 / 976 / 100 \rfloor\text{ mV}$ (`4.185 mV/LSB`, max `4.28 V`) | `&0x0308` | **`< 3200 mV` (`0x0C80` @ `0xCFE4`):** Sets `BATT_LOW` (`&0x0204 |= 0x0080`) |
| `2` | `0x3018` (`INCH_3` = `A3`) | **12 V AC Adapter Rail** | $V_{\text{ac}} = \lfloor \text{ADC} \times 471408 / 392 / 100 \rfloor\text{ mV}$ (`12.026 mV/LSB`, max `12.30 V`) | `&0x0306` | **`< 10700 mV` (`0x29CC` @ `0xD036`)** OR **`P1.5 == 0`** (`0xE3D4`): Sets `AC_FAIL` (`&0x0204 |= 0x0004`) |
| `4` | `0xA098` (`INCH_10` = `A10`) | **MSP430 Internal Die Temp** | $T_{\text{PMU}} = (\text{ADC} \times 244 - 98600) / 355\ ^\circ\text{C}$ | `&0x02C0` | Yellow alert `> [&0x033B]`, Red alert `>= 86 °C` (`0x56` @ `0xC832`) |

### Why AC Power Hides a Dead Battery (Exact `vxWorks` + `runesa.vxe` Proof)

- **`vxWorks` `pmuVoltageDisplay` (`0x010aead0`–`0x010aeaf8`):**
  ```asm
  ldr  r3, [r11, #-0x10]   ; r3 = V_ac_mV (from PMU 'a' command)
  add  r3, r3, #0x3e4      ; r3 += 996
  add  r3, r3, #0x3        ; r3 += 999
  movw r2, #0x07ce         ; 1998  -> tests |V_ac_mV| <= 999 mV
  cmp  r3, r2
  bhi  0x010aeaf4          ; If AC > 0.999 V -> prefix = "unknown, probably <= "
  ```
  Prints: `PMU Reports Voltages:  (AC == 11.980V)    (Batt == unknown, probably <=  4.120V)`.
- **`runesa.vxe` `showBattStateCommandHandler` (`0x001d3730`):**
  Prints: `AC rail = 11980 mV, battery = 4120 mV (NOTE: batt voltage inaccurate when charging)`.

Because the onboard Li-ion charger pulls the `A1` sense node up to ~4.1 V whenever AC is present, **neither the MSP430 nor VxWorks ever performs a periodic load-test of the Li-ion cell**. The PMU only discovers the cell is dead when AC disappears and `setBatteryPower(1)` (`0xDAFE`) switches the board onto battery (`P4.1 = 1, P3.7 = 1`)!

---

## 5. Exact PMU State Machine & Every Flash-Write Trigger (`writeInfoC` @ `0xDD78`)

### The 8 `App_v122` States (`&0x0341`, Matched to `vxWorks` `PMUStateMachine` @ `0x013a402c`)

| State | `vxWorks` Name | Role in `App_v122` (`0xC196`–`0xC6C8`) |
|---:|---|---|
| `0` | `POWER_OFF` | Rails off (`0xDFCC(0,0)`), waits for power-on / AC return |
| `1` | `POWER_OFF_DELAY` | Post-shutdown delay; updates `BootOnBatt` (`&0x0316`), transitions to `IN_ACTIVE` (`2`) |
| `2` | `IN_ACTIVE` | Standby; checks `isPowerSourceAvailable()` (`0xE0C6`), awaits power switch (`P1.1`) or auto-boot flag (`&0x0206 & 1`) |
| `3` | `POWER_WAIT_VRM` | Enables main rails (`P1.7=1, P4.4=1`), waits for `VRM_PG` (`P3.0 == 1`) |
| `4` | `POWER_GOOD` | Updates cycle counters, **calls `writeInfoC` (`0xC436`)**, enables UART/I²C pins (`P3SEL=0x36`), releases SoC reset (`P2.0 = 1`) |
| `5` | `RELEASE_POWER_SW` | Waits for rear power button (`P1.1`) release, sets rear power LED solid (`P4.6 = 1`), transitions to `NORMAL` (`6`) |
| `6` | `NORMAL` | Normal operation; monitors AC fail (`0xD37C`), battery low (`0xD556`), thermals (`0xD44A`), UART2 commands (`0xC6D0`), shutdown timer (`&0x0312`) |
| `7` | `SHUTDOWN_WAIT` | Drives power-down / DDR3 self-refresh (`P4.7`), drops `P2.0 = 0`, turns off fan/LEDs, **calls `0xDCD0` → `writeInfoC` (`0xC6A8`)** |

### All 7 Call Sites of `writeInfoC` (`0xDD78` — Erase & Rewrite `0x1040`–`0x107F`)

| Caller Addr | Trigger Event | Why It Is Dangerous on a Flat Battery |
|---|---|---|
| **`0xDB5E` → `0xDCD0` → `0xDCF4`** | **`batteryPanicShutdown`** — triggered inside main loop (`0xD556`–`0xD59A`) when `BATT_LOW` (`< 3.20 V`) + `AC_FAIL` during states `1..5` | **Worst-case brownout:** executes flash erase (`0xA502`) + 32-word write (`0xA540`) **at the exact millisecond the dying Li-ion cell is collapsing under SoC load**, then forces WDT reset (`0x5A0B`)! |
| **`0xC6A8` → `0xDCD0` → `0xDCF4`** | **State `7` (`SHUTDOWN_WAIT`) completion** — every normal or AC-loss hibernation shutdown | Runs at the end of battery-backed hibernation (`bspHibernate`), right when the degraded cell is most depleted! |
| `0xC436` | State `4` (`POWER_GOOD`) — every boot-up | Rewrites `ActiveCycles`/`PowerCycles` counters on every power-on |
| `0xD9FE` | Boot init (`0xD9D0`) — logs previous unexpected reset (`&0x02F6`) | Writes immediately on power-up if rail bounces |
| `0xCB22` | UART `'S'` command (`pmuShutdownNow` / clean power-off) | Saves clean shutdown bit (`0x80`) before powering down |
| `0xCB46` | UART `'F'` command (`pmuReprogramImage` — enter Failsafe) | Clears flag and reboots into Failsafe |
| `0xCD92`, `0xCE32` | UART `FD` / `LD` commands (set default fan / LED PWM) | Persists new default PWM levels into Info Segment C |

*(In `vxWorks` `bspHibernate` @ `0x01081804`, on AC loss VxWorks shuts down `runesa.vxe`, flushes dirty metadata/caches to `/bd0`, invalidates `pmDefaultArena`, calls `SetBatteryOff()` if hibernation succeeded or `SetBatteryOn()` if it failed, sends `pmuShutdownNow`, and halts. Fun Easter egg: if `mvBoardReset()` ever returns at `0x01081cac`, VxWorks prints the Monty Python Holy Grail Castle Aaaargh dialogue: `"Aaaaaaaaaaaaargh... (He must have died while coding it) [He wouldn't code 'Aaaargh', he'd just say it!] (Perhaps he was dictating)"`!)*

---

## 6. Three Verified Failure Traps That Brick the MSP430 Into Failsafe

### Trap A — Brownout Flash Disturb (`SVSCTL` Never Enabled)
During `batteryPanicShutdown` (`0xDB5E`) or `SHUTDOWN_WAIT` (`0xC6A8`) on a high-ESR Li-ion battery, `writeInfoC` (`0xDD78`) erases and programs Info Segment C (`0x1040`–`0x107F`) with **zero `SVSCTL` (`0x0055`) check**. Under rapid $V_{\text{CC}}$ collapse below `2.2 V`, MSP430F2xx flash charge-pump instability can corrupt adjacent Info Segment D (`0x1000`–`0x103F`) or main flash (`0xC000`–`0xE7FD`), breaking `validateAppCRC` (`0xF2E2`) permanently.

### Trap B — Failsafe `S0` Eager-Erase Loop (`0xEEAA`–`0xEEC0`)
When `vxWorks` attempts an automated in-band PMU firmware update (`pmuReprogramImage` @ `0x010afba0`), it sends `F` (enter Failsafe) followed by `Pmu_DVT_Firmware` (636 Motorola S-Records). Inside `Failsafe_v3`'s S-Record parser (`0xEE00`):
- On receipt of the very first **`S0`** record (`0xEEAA`–`0xEEC0`), Failsafe **immediately erases Info Segment D (`0x1000`) AND all 20 sectors (`10 KiB`, `0xC000`–`0xE7FF`) of `App_v122`** before any `S1` code records arrive!
- If UART framing fails (`'#'` corruption response, commonly seen on failing 5N/5N2 boards) or power drops mid-update, `App_v122` is wiped clean and the unit is permanently stuck in Failsafe.

### Trap C — Erasing Factory DCO Calibration (`0x10FC`–`0x10FF`) Breaks the Flash Clock!
- `Failsafe_v3` configures the Flash Timing Generator once at boot (`0xF158`): **`FCTL2 = 0xA599`** (`SMCLK / 26`).
- At `0xF382`–`0xF398`, Failsafe checks `CALBC1_8MHZ` (`0x10FD`) and `CALDCO_8MHZ` (`0x10FC`). When intact, DCO runs at `8 MHz`, giving $f_{\text{FTG}} = 8\text{ MHz} / 26 = 307.7\text{ kHz}$ (valid: TI spec is `257–476 kHz`).
- **If a repair technician accidentally mass-erases Info Segment A (`0x10C0`–`0x10FF`)**, `0x10FC`/`0x10FD` read `0xFF`, so `0xF386` **skips switching to 8 MHz** and leaves DCO at **1 MHz** — dropping the flash clock to **$1\text{ MHz} / 26 = 38.5\text{ kHz}$ (7× below TI's minimum!)**, causing silent flash write failures and persistent `'#'` S-Record errors!

---

## 7. Exact Mapping of the "Dead Drobo" Rear Power LED (`P4.6`) Blink Codes

`TimerB0` (`0xF726`) increments `&0x020E` every `5000` ticks (`5 ms` at `8 MHz / 8 = 1 MHz`). `Failsafe_v3` shifts `&0x020E` right by 1 (`10 ms` per unit) and toggles **`P4.6` (`XOR.B #0x40, &P4OUT`)** in three distinct modes:

| Code Location | Hardware Condition | Exact `P4.6` Toggle Timing | Visible Physical Symptom |
|---|---|---|---|
| **`0xE934`–`0xE958`** | Failsafe Mode (`APP_CORRUPT`) + **AC Present (`P1.5 == 1`)** | `0x1A` = `260 ms` ON / `260 ms` OFF (`~1.9 Hz`) | **Rapid constant blinking rear power LED**, constant fan (`P1.2=1`), dark front panel |
| **`0xE8EC`–`0xE92E`** | Failsafe Mode (`APP_CORRUPT`) + **AC Lost / Battery (`P1.5 == 0`)** | `0x19` = `250 ms` vs. `0xAF` = `1750 ms` (**12.5% duty cycle**) | **Dim / short-pulse blinking rear power LED** while battery rail (`P4.1`/`P3.7`) is latched |
| **`0xEC94`–`0xECA0`** | Failsafe `POWER_WAIT_VRM` waiting for **`VRM_PG` (`P3.0 == 0`)** | Toggles `P4.6` on **every loop iteration** (`kHz` flicker!) | **Dim continuous rapid flickering rear power LED** + constant fan + dark front panel (indicates VRM rail/power-good fault or stuck Failsafe power-up!) |

---

## 8. Prevention & Repair Guidance

1. **Replace Aging Li-Ion Backup Batteries Proactively:** Any 5N / 5N2 / 5D / 5D3 over ~5–7 years old likely has a high-ESR cell that reads `~4.1 V` on AC (`unknown, probably <= 4.1xxV`) yet collapses instantly on power loss. Always keep Drobo units on an external UPS and replace swollen/aged internal cells (transferring the inline protection PCB inside the shrink-wrap if building a replacement pack).
2. **When Reflashing a Bricked MSP430 With TI UniFlash (`pmu-recovery.md`):**
   - **Always dump the full MSP430 memory first** (including `0x1000`–`0x10FF` Info Flash!).
   - **NEVER erase Info Segment A (`0x10C0`–`0x10FF`)** — preserve `0x10FC`–`0x10FF` factory DCO calibration bytes!
   - Flash [`PMU_Full_v307a.txt`](firmware/pmu/PMU_Full_v307a.txt) (`0x1000`–`0x103F`, `0x1080`–`0x10BF`, `0xC000`–`0xFFFF`), click **`Run`** in UniFlash before unplugging power, and verify `pmuCmd: "V" --> "1.0.0x307A"` on UART0 (`JP3`).
3. **See Also:** [`pmu-recovery.md`](pmu-recovery.md) (step-by-step TI LaunchPad workflow) and [`pmu-msp430-protocol.md`](pmu-msp430-protocol.md) (UART2 ASCII protocol).
