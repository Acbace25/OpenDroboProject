# PMU (TI MSP430F1611) UART2 Protocol & Firmware

Complete byte-verified specification of the Drobo 5N/5D3 Power Management Unit (PMU), sourced from unstripped Drobo 5N `4.2.1` [`vxWorks`](firmware/4.2.1/README.md) (`140` `pmu*` symbols @ `0x010aa3bc`–`0x010b0088`), [`custom-linux/george-debian-drobo-5n/research/pmu-protocol.md`](custom-linux/george-debian-drobo-5n/research/pmu-protocol.md), [`logs/Serial_LOG3.txt`](logs/Serial_LOG3.txt), and [`firmware/pmu/`](firmware/pmu/README.md).

---

## 1. Hardware & Serial Interface

- **Microcontroller:** **TI MSP430F1611IPM** (64-pin TQFP, 1.8–3.6 V, hardware BOR ~1.8–2.0 V).
- **Connection:** SoC **UART2** (`0xD0012200`, mainline Linux `/dev/ttyS2`, VxWorks `PMUDevName = "/tyCo/2"` @ `0x013a4010`) at **38400 baud, 8N1**.
- **Responsibilities:** Standby power sequencing, front power button monitoring, internal Li-ion backup battery management, voltage-controlled chassis fan (`J7`), master front-panel LED PWM dimming, thermal protection, and hardware shutdown/snooze watchdogs.
- **SoC Interrupt Lines:** GPIO `32` (`PMU Panic`), GPIO `40` (`PMU PowerDownReq` — active-HIGH, `bspIsPowerDownReq` `0x01077b88`), GPIO `57` (`PMU OverTemp`).

---

## 2. Complete ASCII Command Protocol (Decoded from `vxWorks` `0x010aa804`–`0x010b0034`)

- Commands are plain ASCII sent byte-by-byte (`PMU_WriteDelay = 2` ticks between bytes in `pmuWriteBuff` `0x010aaa20`), terminated by `\0` / `\n`.
- Replies terminate with `!`.
- Appending `.` queries a register/value; passing a 2-digit decimal (`00`–`31`) writes PWM values.

### A. Core Control, Status & Hardware Power-Off Commands

| Command | Expected Reply | `vxWorks` Handler | Function |
|---|---|---|---|
| `V` | `1.0.0x307A!` | `pmuVersionGet` (`0x010abb80`) | Query PMU version: top nibble = Failsafe rev (`3`), low 12 bits = App rev (`0x07A` = `v122`). Empty reply `""` indicates corrupted PMU / stuck failsafe! |
| `Y` | `0x0682,11:34.06,0,0,0!` | `pmuStateGet` (`0x010abda0`) | Query PMU state word (hex) + 6 decimal counters/uptime fields. |
| `B` | *(6 decimals)* | `pmuStateGet` (`0x010abda0`) | Query secondary PMU battery/boot counters (paired with `Y`). |
| `D` | *(10–11 decimals)* | `pmuTempsGet` (`0x010ac208`) | Query all thermal sensors & fan/thermal telemetry in one shot. |
| `R` | *(hex + fields)* | `pmuShutdownReason` (`0x010ac98c`) | Query reason for the previous hardware shutdown / reset. |
| **`S`** | **`s` (`0x73`)** | **`pmuShutdownNow` (`0x010ac7f0`)** | **Graceful Hardware Power-Off!** Instructs the MSP430 PMU to cut mainboard power into standby *(solves mainline Linux `poweroff`!)*. |
| `K` | *(ack)* | `pmuCpuAwake` (`0x010ac8a0`) | Signal PMU that the SoC CPU is awake (heartbeat / cancel boot watchdog). |
| `A` | *(ack)* | `pmuShutdownAbort` (`0x010ac92c`) | Abort an in-progress PMU shutdown countdown. |
| `T` | *(ack)* | `pmuSnooze` (`0x010aeccc`) | Start PMU hibernation/snooze overwatch timer (length set via variable `L`). |

### B. Fan & Front-Panel LED Master PWM Commands (`pmuPWMCmd` @ `0x010acdd8`)

| Command | Query | Range | `vxWorks` Handler | Function |
|---|---|---|---|---|
| `FDnn` | `FD.` | `01`–`31` | `pmuFanDefault` (`0x010acf30`) | Fan default speed level (stored default). |
| `FTnn` | `FT.` | `01`–`31` | `pmuFanTarget` (`0x010acf64`) | **Fan target speed** (**must be 2-digit decimal**, hex is ignored!). **Auto-decay quirk:** PMU steps target down ~1×/min toward default unless refreshed (refresh every 30 s; floor `16` prevents Sunon MagLev stall). |
| `FAnn` | `FA.` | `01`–`31` | `pmuFanActual` (`0x010acf98`) | Fan actual current PWM level (ramps smoothly toward target). |
| `LDnn` | `LD.` | `00`–`31` | `pmuLEDDefault` (`0x010ace94`) | **Master LED brightness default** (VxWorks boot default = **`25`** in `pmuDefaultLEDSettings` `0x010af5b8`). |
| `LTnn` | `LT.` | `00`–`31` | `pmuLEDTarget` (`0x010acec8`) | **Master LED brightness target** (ramps smoothly; `0` = all front LEDs dark, `31` = max brightness). |
| `LAnn` | `LA.` | `00`–`31` | `pmuLEDActual` (`0x010acefc`) | Master LED brightness actual PWM level (immediate override). |

### C. Named PMU Variables (`pmuGet` `0x010ad49c` / `pmuSet` `0x010ad58c` / `pmuVarAddr` `0x010ad0a4`)

Previously unmapped in `george-debian-drobo-5n` (`pv <var>` in U-Boot) — every variable token is now decoded directly from `vxWorks`:

| Variable Token | `vxWorks` Function | Meaning |
|---|---|---|
| `a` | `pmuVoltageGet` (`0x010ae9dc`) | **AC / 12 V input supply voltage** |
| `v` | `pmuVoltageGet` (`0x010ae9dc`) | **Internal Li-ion backup battery voltage** |
| `Cd` / `Cc` / `Cp` | `pmuTempDisk` / `pmuTempCPU` / `pmuTempPMU` (`0x010ae338`–`0x010ae390`) | Current **Disk / CPU / PMU temperatures** |
| `Sd` / `Sc` / `Sp` | `pmuSetPointDisk` / `pmuSetPointCPU` / `pmuSetPointPMU` (`0x010ae464`–`0x010ae4bc`) | Thermal fan-ramp **Set Points** (Disk / CPU / PMU) |
| `Td` / `Tc` / `Tp` | `pmuWarnThreshDisk` / `pmuWarnThreshCPU` / `pmuWarnThreshPMU` (`0x010ae590`–`0x010ae5e8`) | Over-temperature **Warning Thresholds** (Disk / CPU / PMU) |
| `w` | `pmuGenWordGet` / `pmuGenWordRMW` (`0x010ad680`–`0x010ad758`) | **PMU General Config Word** (bit 3 = `0x08` disables PMU Fan Speed AutoAdjust in `pmuDefaultFanSettings` `0x010af620`) |
| `X` | `pmuSysFlagGet` (`0x010ad824`) | PMU system status flags |
| `s` | `pmuShutdownTimerRemaining` (`0x010aec10`) | Shutdown/hibernation countdown timer remaining (`0xFFFF` = not running) |
| `L` | `pmuSnoozeDelay` (`0x010aec60`) | Hibernation overwatch snooze delay (`0x1194` = `4500` in `bspHibernate`) |
| `0x190` | `pmuRndGet` (`0x010ad8e4`) | PMU memory location `0x190` read (`pmuLocationGet`) |

*Access protocol note (`pmuVarAddr` `0x010ad0a4`):* Variable operations send `X<op>.<token>` / `=` / `@` frames to select the variable address inside the MSP430 RAM/register table, then read/write values. Single-host serialized access (e.g., via `flock` in `drobo-pmu.sh`) is mandatory because interleaved writes corrupt replies.

---

## 3. Official MSP430 PMU Firmware Images (`v307A`) & Embedded `vxWorks` Copy

Provided directly by former Drobo Engineering Lead Douglas ([`logs/Messages from Drobo eng and reddit man.txt`](logs/Messages%20from%20Drobo%20eng%20and%20reddit%20man.txt)) and archived inside [`firmware/pmu/`](firmware/pmu/README.md) (both Motorola `.srec` and TI-TXT `.txt` formats). **Confirmed identical build used on both Drobo 5N and Drobo 5D3:**

| File | MSP430 Memory Segments | Contents |
|---|---|---|
| `App_v122.{srec,txt}` | `@1000` (Info mem `7A 00 ...` = v122) + `@C000` (`0xC000–0xE7FE`) | Main PMU application firmware — **also verified byte-identical to the 636-line `Pmu_DVT_Firmware` S-Record table embedded inside `4.2.1` `vxWorks` (`0x013a4078`)!** |
| `Failsafe_v3.{srec,txt}` | `@1080` (Info mem `00 30 ...` = v3) + `@E800` + `@FFE0` (vectors) | Failsafe bootloader & interrupt vectors (note: `vxWorks` only upgrades the App partition via `pmuReprogramImage` `0x010afba0` if `Failsafe v3` is already intact!) |
| `PMU_Full_v307a.{srec,txt}` | `@1000`, `@1080`, `@C000`, `@E800`, `@FFE0` | **Combined full flash image (`v307A`)** — use this for TI LaunchPad / UniFlash JTAG/SBW recovery (see [`pmu-recovery.md`](pmu-recovery.md)) |

*(Note: The PMU writes live status metadata into Info Flash segments `0x1040` and `0x1070` before rebooting, so those bytes will naturally differ after first boot.)*

---

## 4. Remaining Optional Deep-Dive

- [ ] Test the `GPIO 40` power-button listener + `S\n` hardware `poweroff` hook live under mainline Debian 13 (see [`leds-and-i2c.md`](leds-and-i2c.md) and [`custom-linux/README.md`](custom-linux/README.md)).
- [x] **Disassembled `PMU_Full_v307a.srec` (`App_v122` + `Failsafe_v3`, MSP430 ISA):** Mapped `writeInfoC` (`0xDD78`), cold-boot power-on check (`0xD9D8..0xD9E3`), `initInfoCDefaults` (`0xDC98`), UART `'V'` (`0xC7C2`), `Failsafe_v3` `validateAppCRC` (`0xF2E2`/`0xF32C`), and Syscalls 9/10 (`0xF77C`/`0xF800`) — powering our live-verified **OpenDrobo Immortal PMU (`v124`)** ([`devices/pmu/armada-xp-msp430f2252/immortal-pmu.md`](../pmu/armada-xp-msp430f2252/immortal-pmu.md))!
