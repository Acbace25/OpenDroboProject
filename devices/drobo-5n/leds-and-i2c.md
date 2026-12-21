# Drobo 5N Front-Panel LEDs, I²C Expanders, GPIOs & Hardware Power-Off ("North Star")

Complete, byte-verified hardware control reference for **every front-panel LED, drive-bay switch, button, I²C chip, and hardware power-off path** on the Drobo 5N ("Shockwave").

All register addresses, bit positions, polarities, and serial commands below were extracted directly from unstripped Drobo 5N `4.2.1` [`vxWorks`](firmware/4.2.1/README.md) (`27,921` symbols) and [`runesa.vxe`](firmware/4.2.1/README.md) (`10,573` symbols), cross-checked against live hardware power-on register dumps from [`custom-linux/george-debian-drobo-5n/`](custom-linux/george-debian-drobo-5n/research/backplane-and-bays.md).

---

## 1. Complete I²C Bus Map (`TWSI0` & `TWSI1`)

Scanning every `mvTwsiRead` / `mvTwsiWrite` call site across `vxWorks` (`4.2.1`) accounts for every I²C chip used by the firmware:

| Bus | 7-Bit Addr | Device | Linux Bus | Role & Verified `vxWorks` Proof |
|---|---|---|---|---|
| **`TWSI0`** (`0xD0011000`) | **`0x21`** | **PCA9555** (16-bit I²C GPIO expander) | `i2c-0` | **All 10 Blue Capacity-Gauge LEDs!** (`mvBoardBlueLedTwsiAddrGet` `0x01021f64`, `bspBlueLedI2CInit` `0x010758fc`, `bspBlueLedMap` `0x013a1fb8`). Active-HIGH (`1 = ON`). |
| **`TWSI0`** (`0xD0011000`) | **`0x50`** | **AT24C64-class SEEPROM** (`8 KiB`, **2-byte** offset addressing!) | `i2c-0` | Board config / serial / boot register SEEPROM (`seepromInstalledList` `0x013a2754`: `addrWidth=2, addr=0x50, size=0x2000`; `esaSEEPROMReadByteEx` `0x0107b354`). *(Explains why 1-byte `i2cdump` reads `0xFF` under Linux!)* |
| **`TWSI0`** (`0xD0011000`) | `0x6E` | *(Unreferenced by `vxWorks`)* | `i2c-0` | Zero `mvTwsiRead`/`mvTwsiWrite` callers in `vxWorks` access `0x6E` — not needed for LEDs, bays, fan, power, or storage (likely an SMBus clock buffer / charger IC). |
| **`TWSI1`** (`0xD0011100`) | **`0x20`** | **PCA9555** (on backplane) | `i2c-1` | **5 Drive-Bay Bi-Color Red/Green LEDs** (`I2CExpanderTableBumblebee` `0x013a303c`, `slotToI2CExpanderTableBumblebee` `0x013a304c`, `bspSetDriveLEDColor` `0x01074b04`). **Active-LOW (`0 = ON`).** |
| **`TWSI1`** (`0xD0011100`) | **`0x23`** | **PCA9555** (on backplane) | `i2c-1` | **Port 0 = 5-Bay Drive Power Switches** (active-HIGH, `bspSetDrivesPowered` `0x01077584`); **Port 1 = 5-Bay Drive Presence Detect** (active-LOW input, `bspGetDrivesDetected` `0x01077060`). |

> **PCA9555 Register Layout (`PCAcontrolTable` @ `0x013a301c`):**
> - **Port 0:** Input = `0x00`, Output = `0x02`, Polarity = `0x04`, Config = `0x06` (`0` = output, `1` = input)
> - **Port 1:** Input = `0x01`, Output = `0x03`, Polarity = `0x05`, Config = `0x07` (`0` = output, `1` = input)

---

## 2. The 5 Front-Panel Drive Bay LEDs (`i2c-1` @ `0x20`)

Proven from `slotToI2CExpanderTableBumblebee` (`0x013a304c`, shared across 5-slot platforms **Bumblebee 5D / Shockwave 5N / Baymax 5N2 / Bev 5C**), `bspSetDriveLEDColor` (`0x01074b04`), `runesa.vxe` `SystemPolicy::SetLED` (`0x001c0d94`), and **live physical bench verification on Debian 13 by [`github.com/georgestephanis/drobo-5n`](https://github.com/georgestephanis/drobo-5n)** & **1 MHz PulseView captures by [`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N)**:

> [!IMPORTANT]
> **Live Silicon Polarity Confirmation (Debian 13 Physical Bench, Nov 2026):**
> Driving each PCA9555 pin directly on a real Drobo 5N under mainline Linux (`gpioset`) proved that the physical LED pins on `U13` (`0x20`), `0x21`, and SoC GPIOs `26`/`28`/`35` are **Active-HIGH (`1 = LED ON`, `0 = LED OFF`)** — which also explains why power-on default `0xFF`/`0x03` lights all 5 bays yellow/amber!
> - **Bay LEDs (`U13` @ `0x20`):** Even bit (`line A`) = **Green**, Odd bit (`line B`) = **Red** (`0b00 = Off`, `0b01 = Green`, `0b10 = Red`, `0b11 = Yellow`).
> - **Power LED:** **`GPIO 28` = Red**, **`GPIO 35` = Green** (active-HIGH: `28=0, 35=1` → Green; `28=1, 35=0` → Red; `28=1, 35=1` → Yellow; `28=0, 35=0` → Off).
> - **Activity LED:** **`GPIO 26`** = active-HIGH (`1 = ON`, `0 = OFF`).

| 2-Bit Physical Value `(odd bit = Red, even bit = Green)` | Binary | Visible Front-Panel Color | Used By Drobo OS For |
|---|---|---|---|
| **`0`** | `00` | **Off** *(Red + Green OFF)* | Empty bay, Night Mode, shutdown/hibernation |
| **`1`** | `01` | **Green** *(Green ON, Red OFF)* | Healthy drive bay |
| **`2`** | `10` | **Red** *(Red ON, Green OFF)* | Failed / critically full / replace drive (`2 ↔ 0` flashing red) |
| **`3`** | `11` | **Yellow / Amber** *(Red + Green ON)* | Early boot *(power-on default `0xFF`/`0x03`)*, capacity warning, rebuild (`3 ↔ 1`) |

### Per-Bay Bit & Register Map (`TWSI1` / `i2c-1` @ `0x20` — Backplane **`U13`**, `A0=A1=A2=GND`)

*(Independently verified by physical backplane continuity tracing & 1 MHz Sigrok/PulseView logic-analyzer captures from [`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N); unused `U13` pins `P12`–`P17` route to test pads `TP22`–`TP17`.)*

| Bay | PCA9555 Port | Output Reg | Config Reg | **Green_n** Bit (even) | **Red_n** Bit (odd) | Shift |
|---|---|---:|---:|---:|---:|---:|
| **Bay 0 (Top)** | Port 0 | `0x02` | `0x06` | Bit `6` (`0x40`) | Bit `7` (`0x80`) | `<< 6` |
| **Bay 1** | Port 0 | `0x02` | `0x06` | Bit `4` (`0x10`) | Bit `5` (`0x20`) | `<< 4` |
| **Bay 2** | Port 0 | `0x02` | `0x06` | Bit `2` (`0x04`) | Bit `3` (`0x08`) | `<< 2` |
| **Bay 3** | Port 0 | `0x02` | `0x06` | Bit `0` (`0x01`) | Bit `1` (`0x02`) | `<< 0` |
| **Bay 4 (Bottom)** | Port 1 | `0x03` | `0x07` | Bit `0` (`0x01`) | Bit `1` (`0x02`) | `<< 0` |

### Backplane Disk Power & Presence Map (`TWSI1` / `i2c-1` @ `0x23` — Backplane **`U15`**, `A0=A1=Vcc, A2=GND`)

Verified live via 1 MHz PulseView I²C capture (`xsrf/Drobo5N`): SATA Connector Pin 6 (`GND`) connects through a `5 kΩ` series resistor (`R1`/`R2`/`R7`/`R8`/`R20`) to `U15` Port 1, pulling the active-LOW presence pin to `0` when a drive is inserted (unused pins `P05`–`P07` = `TP26`–`TP28`):

| Bay | **Disk Power** (`U15` Port 0, reg `0x02`, active-HIGH) | **Disk Presence** (`U15` Port 1, reg `0x01`, active-LOW, `reg 0x07 = 0x1F`) | Live PulseView Proof (`Slot 0` Populated) |
|---|---|---|---|
| **Bay 0 (Top)** | `P03` (`0x08`) | `P13` (`0x08`) | `R 23 01 :: F7` / `17` (bit 3 LOW) → **`W 23 02 08`** powers Slot 0! |
| **Bay 1** | `P02` (`0x04`) | `P12` (`0x04`) | — |
| **Bay 2** | `P01` (`0x02`) | `P11` (`0x02`) | — |
| **Bay 3** | `P00` (`0x01`) | `P10` (`0x01`) | — |
| **Bay 4 (Bottom)** | `P04` (`0x10`) | `P14` (`0x10`) | Power-off cuts all bays via **`W 23 02 00`** |

### Quick Linux `i2cset` Examples (Drive Bay LEDs)

```sh
# Configure all Port 0 & Port 1 LED pins as outputs (0x00)
i2cset -y 1 0x20 0x06 0x00
i2cset -y 1 0x20 0x07 0x00

# All 5 bays SOLID GREEN (0b01 per bay -> P0 = 0x55, P1 = 0x01)
i2cset -y 1 0x20 0x02 0x55
i2cset -y 1 0x20 0x03 0x01

# All 5 bays SOLID RED (0b10 per bay -> P0 = 0xAA, P1 = 0x02)
i2cset -y 1 0x20 0x02 0xAA
i2cset -y 1 0x20 0x03 0x02

# All 5 bays SOLID YELLOW (0b11 per bay -> P0 = 0xFF, P1 = 0x03)
i2cset -y 1 0x20 0x02 0xFF
i2cset -y 1 0x20 0x03 0x03

# All 5 bays OFF (0b00 per bay -> P0 = 0x00, P1 = 0x00)
i2cset -y 1 0x20 0x02 0x00
i2cset -y 1 0x20 0x03 0x00

# All 5 bays SOLID YELLOW/AMBER (0b00 per bay -> P0 = 0x00, P1 = 0x00)
i2cset -y 1 0x20 0x02 0x00
i2cset -y 1 0x20 0x03 0x00

# All 5 bays OFF (0b11 per bay -> P0 = 0xFF, P1 = 0x03)
i2cset -y 1 0x20 0x02 0xFF
i2cset -y 1 0x20 0x03 0x03
```

*(Note: When `drobo5n-fixups.dtsi` binds `gpio-pca953x`, the same pins are exposed to `libgpiod` as `bayN-led-a` = Green_n and `bayN-led-b` = Red_n — or raw `i2cset` can be used with `-f` if unbound.)*

---

## 3. The 10 Blue Capacity-Gauge LEDs (`i2c-0` @ `0x21`)

Proven from `mvBoardBlueLedTwsiAddrGet` (`0x01021f64` → `0x21`), `bspBlueLedI2CInit` (`0x010758fc`), `bspBlueLedCharWrite` (`0x01075804`, bus `0`), `bspSetCapacityLEDs` (`0x010759b8`), `bspSetCapacity` (`0x01075aa0`), and **`bspBlueLedMap` (`0x013a1fb8`)**:

- **Chip:** PCA9555 on **`TWSI0` (`i2c-0`) at address `0x21`**.
- **Polarity:** **Active-HIGH (`1 = Blue LED ON`, `0 = Blue LED OFF`)** (`bspSetCapacityOff` writes `0x00` to regs `0x02` & `0x03`; `bspSetCapacity(pct)` lights `n = (pct + 5) // 10` LEDs using `0x03FF >> (10 - n)`).
- **Non-Linear Pin Remapping (`bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`):** The first 8 blue LEDs are interleaved between the low and high nibbles of Port 0!

| Logical LED (Left → Right) | Capacity Step | `bspBlueLedMap[i]` | PCA9555 Port | Output Reg | Bit Mask |
|---:|---:|---:|---|---:|---:|
| **Blue LED 0** | 10% | `0` | Port 0 | `0x02` | `0x01` (bit 0) |
| **Blue LED 1** | 20% | `4` | Port 0 | `0x02` | `0x10` (bit 4) |
| **Blue LED 2** | 30% | `1` | Port 0 | `0x02` | `0x02` (bit 1) |
| **Blue LED 3** | 40% | `5` | Port 0 | `0x02` | `0x20` (bit 5) |
| **Blue LED 4** | 50% | `2` | Port 0 | `0x02` | `0x04` (bit 2) |
| **Blue LED 5** | 60% | `6` | Port 0 | `0x02` | `0x40` (bit 6) |
| **Blue LED 6** | 70% | `3` | Port 0 | `0x02` | `0x08` (bit 3) |
| **Blue LED 7** | 80% | `7` | Port 0 | `0x02` | `0x80` (bit 7) |
| **Blue LED 8** | 90% | `8` | Port 1 | `0x03` | `0x01` (bit 0) |
| **Blue LED 9** | 100% | `9` | Port 1 | `0x03` | `0x02` (bit 1) |

### Quick Linux `i2cset` Examples (10 Blue Capacity LEDs)

```sh
# Initialize PCA9555 @ i2c-0 0x21 (all outputs, all OFF)
i2cset -y 0 0x21 0x02 0x00
i2cset -y 0 0x21 0x03 0x00
i2cset -y 0 0x21 0x06 0x00
i2cset -y 0 0x21 0x07 0x00

# Light 50% (LEDs 0..4 -> Port 0 bits 0,4,1,5,2 = 0x37, Port 1 = 0x00)
i2cset -y 0 0x21 0x02 0x37
i2cset -y 0 0x21 0x03 0x00

# Light 100% (All 10 Blue LEDs ON -> Port 0 = 0xFF, Port 1 = 0x03)
i2cset -y 0 0x21 0x02 0xFF
i2cset -y 0 0x21 0x03 0x03

# Turn all 10 Blue LEDs OFF
i2cset -y 0 0x21 0x02 0x00
i2cset -y 0 0x21 0x03 0x00
```

---

## 4. Armada XP SoC GPIOs: Power LED, Activity LED, Buttons & mSATA

Proven from `bspSetGPIO` (`0x010763b4`), `bspGetGPIO` (`0x01076328`), `bspSetPowerLED` (`0x010742ac`), `bspSetHDActivity` (`0x01076560`), `bspIsPowerDownReq` (`0x01077b88`), `bspGetClearDiskButtonState` (`0x01076530`), `bspIsMsataPresent` (`0x01077030`), and `bspSetDrivesPowered` (`0x01077584`):

| SoC GPIO # | Bank / Bit Mask | Direction | Polarity | Function & `vxWorks` Symbol |
|---:|---|---|---|---|
| **GPIO 26** | Bank 0, `0x04000000` | Output | **Active-HIGH (`1 = ON`)** | **Front-Panel Activity LED** (next to the 10 blue LEDs) — `bspSetHDActivity` (`0x01076560`) |
| **GPIO 28** | Bank 0, `0x10000000` | Output | **Active-HIGH (`1 = ON`)** | **Power LED — Red channel** — `bspSetPowerLED` (`0x010742ac`, live-verified on 5N!) |
| **GPIO 29** | Bank 0, `0x20000000` | Input / IRQ | — | Disk Detected backplane interrupt |
| **GPIO 32** | Bank 1, `0x00000001` | Input / IRQ | **Active-LOW (`0 = AC Lost`)** | **PMU Panic / AC Power-Fail interrupt** *(drops LOW simultaneously with `GPIO 40` rising on power loss!)* |
| **GPIO 35** | Bank 1, `0x00000008` | Output | **Active-HIGH (`1 = ON`)** | **Power LED — Green channel** — `bspSetPowerLED` (`0x010742ac`, live-verified on 5N!) |
| **GPIO 40** | Bank 1, `0x00000100` | Input / IRQ | **Active-HIGH (`1 = Pressed`)** | **Power-Down Request (`PMU PowerDownReq`)** — requires sending **`K\n`** (`pmuCpuAwake`) to `/dev/ttyS2` at boot! |
| **GPIO 56** | Bank 1, `0x01000000` | Input | **Active-LOW (`0 = Present`)** | **mSATA Accelerator SSD Present Detect** — `bspIsMsataPresent` (`0x01077030`) |
| **GPIO 57** | Bank 1, `0x02000000` | Input / IRQ | — | PMU OverTemp interrupt |
| **GPIO 65** | Bank 2, `0x00000002` | Input | **Active-LOW (`0 = Pressed`)** | **Rear Pinhole Reset / Clear-Disk Button** — `bspGetClearDiskButtonState` (`0x01076530`) |
| **GPIO 66** | Bank 2, `0x00000004` | Output | **Active-HIGH (`1 = ON`)** | **mSATA Accelerator SSD Power Enable** — `bspSetDrivesPowered` (`0x01077584`) |

### Power LED Truth Table (`GPIO 28` = Red, `GPIO 35` = Green — Active-HIGH)

| `bspSetPowerLED(arg)` | `GPIO 28` (Red) | `GPIO 35` (Green) | Visible Color |
|---:|---:|---:|---|
| `0` | `0` | `0` | **Off** *(Shutdown / standby)* |
| `1` | `1` | `0` | **Red** *(Shutting down / critical alert)* |
| `2` | `0` | `1` | **Green** *(Normal healthy operation)* |
| `3` | `1` | `1` | **Yellow / Amber** *(Early boot / degraded)* |

---

## 5. Master LED Brightness (PWM Dimming) & Real Hardware Power-Off via MSP430 PMU

All front-panel LEDs share a **master PWM brightness rail controlled by the TI MSP430 PMU** over **UART2 (`/dev/ttyS2`, `38400 8N1`)** — see [`pmu-msp430-protocol.md`](pmu-msp430-protocol.md) for the full command set:

### LED Brightness Control (1–31)
- Commands: `LDnn` (Default), `LTnn` (Target, ramps smoothly), `LA` (Actual) — values `0` (dark) to `31` (brightest); VxWorks boot default is **`25`** (`pmuDefaultLEDSettings` @ `0x010af5b8`).
- Query current target/actual: `LT.` / `LA.` → replies e.g. `LT25!` / `LA25!`.
- **Important:** If all LEDs appear dark after `bspScuttle` / shutdown or PMU reset, send **`LT25\n`** to `/dev/ttyS2` so the master PWM rail is energized!

### Solving Mainline Linux Power Button + Real Hardware Power-Off
Under stock mainline Linux (`george-debian-drobo-5n`), pressing the front power button did nothing and `poweroff` halted without cutting chassis power. Disassembling `bspIsPowerDownReq` (`0x01077b88`), `bspScuttle` (`0x01077c9c`), and `pmuShutdownNow` (`0x010ac7f0`) gives the exact hardware shutdown flow:

1. **Monitor Power Button Press:** Watch **Armada XP SoC GPIO 40** (`gpio-keys` or `gpiomon`) for a rising edge (`HIGH` = PMU asserting `PowerDownReq` when the front power button is pressed, or on AC power loss).
2. **Clean Linux Shutdown:** Trigger `systemctl poweroff` (unmount filesystems cleanly, sync disks, spin down HDDs with `hdparm -Y`).
3. **Cut Drive Bay Power (`bspScuttle`):** Write `0x00` to `i2c-1 0x23` Output Port 0 (`reg 0x02`) to power down all 5 drive bays (and clear SoC GPIO 66 for mSATA) and turn off front LEDs (`i2c-1 0x20` = `0xFF`/`0x03`, `i2c-0 0x21` = `0x00`/`0x00`, `LA0` / `LT0`).
4. **Cut Chassis Power (`pmuShutdownNow`):** In a late `systemd-shutdown` hook (after rootfs is read-only), send **`S\n`** over **`/dev/ttyS2` (`38400 8N1`)** — the MSP430 PMU replies `'s'` (`PMU responded to Shutdown system command`) and powers down the mainboard cleanly into standby!

> **Safety Note:** Always test `S\n` shutdown on a bench setup with **no mounted read-write disk array** first so you can confirm the PMU cuts power cleanly without abrupt disk head-park!

---

## 6. Scripting Custom LEDs & Light Shows on Stock Dual-OS 5N & Mainline Debian 13 (`tools/drobo5n-leds/`)

Disassembling `/sbin/nasd` (which is also symlinked to `/bin/esa` and `/sbin/esa`), `runesa.vxe`, and `vxWorks` (`LEDCtlList` @ `0x013a25e0`) revealed that **stock Drobo 5N firmware already contains a built-in real-time LED sequencer engine (`tLedSeq`) and CLI commands** reachable from the Linux shell via `esa vxcmd` or over LAN TCP `5001` (`CmdID 51 = eCmdRunESACommand`, unlocked by our 8-byte Lab-Mode `.tdf` patch in [`custom-firmware-feasibility.md`](custom-firmware-feasibility.md)):

| `runesa.vxe` CLI Command | Symbol & Address (`4.2.1`) | Exact Syntax & Capability |
|---|---|---|
| **`ledtest`** | `ledTestCommandHandler` (`0x00492d54`) | `ledtest <power\|sysfault\|bladefault> <off\|red\|green\|amber>` — direct LED override |
| **`ledseq`** | `ledSeqTestCommandHandler` (`0x00492698`) | `ledseq <power\|capacity\|1000\|sysfault\|powerwait\|bladefault\|expfault\|fanfault> [stop \| default <color\|hex> \| loop <N> <val0> <ms0> ...]` — up to 4 timed steps per call; **`capacity` accepts arbitrary 10-bit hex masks (`0`..`3ff`)** directly via `bspSetCapLED`, and **`1000`** drives `bspSetDim`! |
| **`ledLevel`** | `LEDLevelCommandHandler` (`0x000a2140`) | `ledLevel <1-64>` — master MSP430 PWM LED brightness dimming |
| **`toggleNightMode`** | `toggleNightModeCommandHandler` (`0x001db854`) | Toggles Night Mode for slot & capacity LEDs (also `CmdID 76` over TCP `5001`!) |
| **`ledman`** | `showLEDCommandHandler` (`0x00492f54`) | Dumps all live `LEDMan` states |

See the dedicated subfolder & full wiki **[`tools/drobo5n-leds/README.md`](../../tools/drobo5n-leds/README.md)** for **`drobo5n_leds.py`** — defaults to the 6-act **`apeshit`** light show (14 presets, live terminal `--preview`, smooth non-epileptic cadence), supports **Mainline Debian 13** (`--mode i2c` driving all 5 bays + 10 blue LEDs + Power/Activity GPIOs + MSP430 PWM), **Stock Dual-OS 5N** (`--mode esa` / `--mode net` over SSH or LAN TCP `5001` + UDP `4999` `wake-ssh`), and builds the verified **8-byte Lab-Mode `.tdf`** patch:

```bash
# Preview the default 6-act "apeshit" light show live in your terminal (any OS!):
python tools/drobo5n-leds/drobo5n_leds.py --preview --cycles 1

# Run on Mainline Debian 13 (locally or remotely over SSH):
python tools/drobo5n-leds/drobo5n_leds.py --mode i2c --ssh root@192.168.1.50 --force-i2c --cycles 2

# Trigger stock 5N boot-time Dropbear SSH on UDP 4999 (no firmware mod required):
python tools/drobo5n-leds/drobo5n_leds.py wake-ssh --host 192.168.1.50

# Run a custom 10-Blue-LED hex bitmask sequence on stock 5N (`esa vxcmd`):
python tools/drobo5n-leds/drobo5n_leds.py esa-seq --led capacity --loops 5 --pattern 155 200 2aa 200 --dry-run
```
