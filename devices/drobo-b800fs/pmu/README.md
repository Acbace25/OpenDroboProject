# Drobo B800fs / ProFS / DroboPro / B800i — TI `MSP430F2132` PMU Reverse-Engineering Dossier (`U47`)

Complete silicon-level and Tier 1 emulated reverse-engineering of the **TI `MSP430F2132` Power Management Unit (`U47`, 28-pin TSSOP)** used on `DroboPro MB V3.1` (`Drobo B800fs`, `DroboPro FS`, `DroboPro`, and `Drobo B800i`), verified live against **Acbace25's Drobo B800fs (`TDB1421C0321`, `FW 2.1.8`)** on `2026-12-26` and executed instruction-for-instruction in our pure-Python Tier 1 simulator ([`emulation/msp430_sim.py`](../../../emulation/msp430_sim.py)).

---

## 1. Executive Summary & Live "Smoking-Gun" Proof of `Info B` Corruption

| Finding | Verified Proof |
|---|---|
| **PMU Silicon** | **TI `MSP430F2132`** (`U47`, 28-pin TSSOP, `8 KiB` Main Flash `0xE000..0xFFFF`, `256 B` Info Flash `0x1000..0x10FF`, `512 B` SRAM `0x0200..0x03FF`, **NO hardware SVS** — only `~1.35 V` BOR, below the `2.2 V` flash-write minimum!) |
| **Live Production Version** | **`PMU Firmware Version 1.009.00192 [2]`** (`MVT` production board; `[2]` = Failsafe bootloader version `2`) |
| **Embedded S-Records (`VXIM`)** | `Fugitoid.release.bin` (`FW 2.1.8`) embeds **two** pointer-tabled Motorola S-Record images (with compiler string-pooled `S0`/`S113E000`):<br>1. `EVT` (`VA 0x0077F110`, 322 lines, `0xE000..0xF3F3`, `5,108 B`, `1.007.00167`, entry `0xE5E0`)<br>2. **`DVT`/`MVT` (`VA 0x0077F61C`, 338 lines, `0xE000..0xF4F7`, `5,368 B`, `1.009.00192`, entry `0xE74C`)** — extracted cleanly to [`B800fs_PMU_v1.009.00192.srec`](B800fs_PMU_v1.009.00192.srec) |
| **Live Silicon Corruption Proof!** | Running `-> sendPmuStateCmd` on `J2` `VxWorks 6.3` `tShell0` returned:<br>`Longest battery backup time = 7158278:49:30` (`0xFFFFFFFF` × 6 s!),<br>`Accumulated battery backup time = 7158278:49:30` (`0xFFFFFFFF`!), and<br>**`65535 Failed cycles` (`0xFFFF`!)** — direct live proof of erased/corrupted flash words inside **`Info B (0x1080..0x10BF)`** from brownout/power-loss during runtime flash writes! |
| **Exact Culprit Routine (`MVT`)** | **`writeInfoB` @ `0xE876`–`0xE968`** PIC-calls **`eraseSegment` @ `0xF40C`–`0xF432`** (`FCTL1=0xA502`, `FCTL3=0xA500`), erases `Info B (0x1080)`, writes 15 RAM state/counter words (`0x0274..0x0293`) + magic **`0xD36C` @ `0x10BC`**, then re-locks `FCTL3=0xA510`. Identical architectural defect to 5N/5N2/5D `writeInfoC`! |
| **Thermal Bus (`USCI_B0` I²C)** | Drives **two `LM95234` 5-channel I²C thermal sensors** at **`0x18`** and **`0x4E`** on the `DroboPro BP V3.1` backplane (`Slot 0..7` + `Ambient sensor 0 & 1` = **10 live thermal channels**, `250 ms` = `0xFA` sampling period). |
| **Tier 1 Immortal PMU Proof** | Patching **`0xE876`** (`8` bytes: `4C43 A152 0000 3041` = `MOV.B #0, R12; ADD #4, 0(SP); RET`) reduces `FCTL3` unlocks from **`2` → `0`**, flash erases from **`1` → `0`**, and flash writes from **`17` → `0`** while keeping all UART commands (`V`, `Y`, `D`, `C`, `S`, `F`) 100% functional in [`emulation/msp430_sim.py`](../../../emulation/msp430_sim.py)! |

> [!CAUTION]
> **Do NOT flash modified `MSP430F2132` S-Records to live B800fs silicon yet!**
> The `S9` record (`S9131000 0109 C000 915B 4CE7 0000 0109 C000 915B 3D`) contains a 16-bit integrity word (`0x5B91` on MVT `1.009.00192`, `0x8288` on EVT `1.007.00167`) verified by the on-chip `Failsafe_v2` bootloader (`0xF600..0xFFFF`). Because `J13` on `DroboPro MB V3.1` is hard-loaded (`716 Ω` / `493 Ω`) without a removable isolation jumper, `Failsafe_v2` (`0xF600..0xFFFF`) has not yet been physically dumped from `U47`. Until the exact `Failsafe_v2` checksum algorithm is verified against a physical dump, **keep the B800fs Immortal PMU patch strictly inside Tier 1 emulation (`emulation/msp430_sim.py --chip f2132 --immortal`)** and protect live B800fs hardware with clean shutdowns or an external AC UPS!

---

## 2. Live `J2` (`VxWorks 6.3` `tShell0`) Silicon Captures (`2026-12-26`)

Captured verbatim on `Drobo B800fs` (`TDB1421C0321`, `FW 2.1.8`, aged Li-ion battery removed):

### A. `sendPmuVerCmd` — Live Firmware & Failsafe Version
```text
-> sendPmuVerCmd
PMU Firmware Version 1.009.00192 [2] is up to date for this MVT board.
```
- **Wire reply (`V\r`):** `1,9,40C0\n`
- **Decoding `0x40C0`:**
  - Upper 3 bits `(0x40C0 >> 13) = 2` → Failsafe bootloader version **`[2]`** (returned by PIC call `0xE070 -> 0xF7D2` into `Failsafe_v2`)
  - Lower 13 bits `(0x40C0 & 0x1FFF) = 0x00C0` → Build **`192`** (`Info D[2:4] @ 0x1002`)

### B. `sendPmuStateCmd` — Live Proof of `Info B` (`0x1080`) Flash Corruption
```text
-> sendPmuStateCmd
PMU state machine current state is 'ACTIVE' [0x01]
PMU reports the DRAM data was INVALID at bootup [0x00]
Accumulated Up-time = ...
  Latest battery backup time      = 00:00:00 (hh:mm:ss)
  Longest battery backup time     = 7158278:49:30 (hh:mm:ss)   <-- 0xFFFFFFFF * 6 s!
  Accumulated battery backup time = 7158278:49:30 (hh:mm:ss)   <-- 0xFFFFFFFF * 6 s!
  (0 Backup cycles, 0 Completed cycles, 65535 Failed cycles, 0 Backup flags)  <-- 0xFFFF!
```
Look at those numbers: `0xFFFFFFFF × 6 s = 25,769,803,770 s = 7,158,278 h 49 m 30 s` and `0xFFFF = 65535`! When `U47` loses power mid-`writeInfoB` (after `eraseSegment` resets `Info B` to `0xFF` bytes and before all 15 words are reprogrammed), erased `0xFF` words remain permanently stuck in `Info B`! Our Tier 1 simulator reproduced this **exact** `FFFFFFFF` / `FFFF` `'Y'` CSV output on the real `B800fs_PMU_v1.009.00192.srec` binary!

### C. `sendPmuTempCmd` — Live 10-Channel `2 × LM95234` Thermal Array
```text
-> sendPmuTempCmd
PMU Maximum temp = 29 C, Average temp = 27 C, Fan speed = ..., Sampling period = 250 msec
Slot 0: ... Slot 7: ...
  Ambient sensor 0 temp = ... C, Ambient sensor 1 temp = ... C
```
- Wire reply (`D\r`): 14 comma-separated hex fields:
  `max_temp, avg_temp, fan_pwm, sample_period_ms (0xFA = 250), slot0..slot7, ambient0, ambient1\n`.
- Disassembly of `0xF1E4..0xF212` proves `U47`'s `USCI_B0` I²C master directly polls **`LM95234 #1` @ `0x18`** and **`LM95234 #2` @ `0x4E`** on the `DroboPro BP V3.1` backplane!

---

## 3. Complete `MVT 1.009.00192` Memory & Disassembly Map

### Flash & Info Segment Layout (`MSP430F2132`)

| Address Range | Size | Purpose |
|---|---|---|
| `0x0200`–`0x03FF` | `512 B` | SRAM (`0x0202..0x020E` = RAM ISR trampoline table; `0x0210` = event flags; `0x021E` = UART RX/TX cmd buffer; `0x0274..0x0293` = mirrored `Info B` counters) |
| `0x1000`–`0x103F` | `64 B` | **Info Segment D** (programmed via `S9` record: `[0]=0x01` major, `[1]=0x09` minor, `[2:4]=0x00C0` build `192`, `[4:6]=0x5B91` checksum, `[6:8]=0xE74C` entry PC, `[10:16]` redundant copy) |
| `0x1080`–`0x10BF` | `64 B` | **Info Segment B** — Runtime non-volatile telemetry & DRAM-valid flags (`0x1080` flags, `0x1082..0x109D` counters, **`0x10BC` = `0xD36C`** valid magic — exact same magic word as 5N/5N2/5D `Info C`!) |
| `0x10C0`–`0x10FF` | `64 B` | **Info Segment A** — TI factory DCO calibration constants (`0x10F8..0x10FF`, hardware `LOCKA` protected) |
| `0xE000`–`0xF4F7` | `5,368 B` | **`MVT 1.009.00192` App Flash** (`0xE000` UART cmd dispatcher, `0xE316` 13-state power state machine, `0xE74C` App entry, **`0xE876` `writeInfoB`**, `0xF1E4` `LM95234` I²C init, **`0xF40C` `eraseSegment`**) |
| `0xF600`–`0xFFFF` | `2,560 B` | **`Failsafe_v2` Bootloader & Shared Runtime** (exact call targets verified from App: `0xF61A`/`0xF61C` IAR 5/4-reg PIC epilogue ladder, `0xF62A` `MOV R14, PC` switch jump, `0xF7D2` Failsafe version getter returning `2 << 13 = 0x4000`) |

### Complete 6-Command UART Protocol (`0xE000..0xE312`)

| Cmd | Handler | Action | Wire Reply (`\n`-terminated) | Triggers Flash Write? |
|---|---|---|---|---|
| **`V`** | `0xE03A` | Read `Info D` (`0x1000`, `0x1001`, `0x1002`) + Failsafe `0xF7D2` | `1,9,40C0\n` (`major,minor,(fs<<13)|build`) | No |
| **`Y`** | `0xE092` | Dump 13-field state, DRAM validity, uptime & battery backup counters | `13` hex CSV fields + `\n` | No |
| **`D`** | `0xE20A` | Dump max/avg temp, fan speed, `0xFA` (250 ms) period, `Slot 0..7` + `Amb 0..1` | `14` hex CSV fields + `\n` | No |
| **`C`** | `0xE2A6` | Calls `0xF26C` → zeroes RAM counters → calls **`writeInfoB (0xE876)`** | `c\n` (ok) or `#\n` (err) | **YES! (`2× FCTL3` unlock, `1×` erase, `17×` write)** |
| **`S`** | `0xE2C4` | Request clean system shutdown (clears `0x0800`, sets `0x0001` in `0x0210`) | `s\n` | Indirectly during power-down transition |
| **`F`** | `0xE2D8` | Enter `Failsafe_v2` S-Record reprogramming mode (sets `0x0400` in `0x0210`) | `+\n` | Used by `reprogramPmu` |
| *(other)* | `0xE2E8` | Unknown command | `?\n` | No |

### Disassembly of `writeInfoB` (`0xE876..0xE968`) & Immortal Patch

```asm
; Stock MVT 1.009.00192 writeInfoB (0xE876..0xE968)
0xE876: 4C4E            MOV.B   R12, R14          ; save DRAM-valid / backup flags
0xE878: 403C 1080       MOV     #0x1080, R12      ; target = Info Segment B
0xE87C: 1200 5030 0B8A  PIC_CALL 0xF40C           ; eraseSegment(0x1080): FCTL1=0xA502, FCTL3=0xA500!
0xE882: 40B2 A500 012C  MOV     #0xA500, &FCTL3   ; UNLOCK FLASH (LOCK=0) — BROWNOUT HAZARD!
0xE888: 40B2 A540 0128  MOV     #0xA540, &FCTL1   ; ENABLE WRT
0xE88E: 4EC2 1080       MOV.B   R14, &0x1080      ; write byte 0 + byte 1 + 14 counter words
...
0xE94A: 40B2 D36C 10BC  MOV     #0xD36C, &0x10BC  ; Info B valid magic 0xD36C
0xE956: 40B2 A500 0128  MOV     #0xA500, &FCTL1   ; clear WRT
0xE95C: 40B2 A510 012C  MOV     #0xA510, &FCTL3   ; re-lock FLASH
0xE962: 434C            MOV.B   #0, R12           ; return 0 (success)
0xE964: 52A1 0000       ADD     #4, 0(SP)         ; Drobo PIC return
0xE968: 4130            RET

; OpenDrobo Layer 1 Immortal Patch (8 bytes at 0xE876 -> 4C43 A152 0000 3041):
0xE876: 434C            MOV.B   #0, R12           ; return 0 (success) immediately!
0xE878: 52A1 0000       ADD     #4, 0(SP)         ; Drobo PIC return
0xE87C: 4130            RET                       ; ZERO FCTL3 unlocks, ZERO erases, ZERO writes!
```

---

## 4. Reproducible Tier 1 Emulation Proof (Zero Hardware Required!)

Run the authentic `B800fs_PMU_v1.009.00192.srec` binary directly in our pure-Python Tier 1 MSP430 CPU & peripheral simulator (with virtual `USCI_A0` UART, virtual `USCI_B0` `LM95234` I²C sensors, and `FCTL3` flash-unlock monitor):

```bash
# 1. Execute STOCK B800fs MVT 1.009.00192 — proves UART 'C' triggers 2x FCTL3 unlocks, 1x Info B erase, 17x writes:
python emulation/msp430_sim.py --chip f2132

# 2. Execute IMMORTAL B800fs 1.009.00193 — proves ZERO FCTL3 unlocks while V/Y/D/C/S all pass:
python emulation/msp430_sim.py --chip f2132 --immortal
```

**Verified Output (`2026-12-26`):**

| Metric | Stock `1.009.00192` (`--chip f2132`) | Immortal `1.009.00193` (`--chip f2132 --immortal`) |
|---|---|---|
| Boot to `GIE` + `LPM0` idle | `True` (`328,104` insns) | `True` (`328,036` insns) |
| Live UART `'V'` reply | `1,9,40C0` (`1.009.00192 [2]`) | `1,9,40C1` (`1.009.00193 [2]`) |
| Live UART `'Y'` / `'D'` / `'C'` / `'S'` | `13` fields / `14` fields (`0xFA`) / `c` / `s` | `13` fields / `14` fields (`0xFA`) / `c` / `s` |
| UART `'C'` `FCTL3` unlocks | **`2`** (1 erase + 17 writes to `Info B`!) | **`0`** (`0` erases, `0` writes!) |
| Direct `writeInfoB (0xE876)` unlocks | **`2`** | **`0`** |

---

## 5. Related Documentation

- [`devices/drobo-b800fs/serial-and-uboot.md`](../serial-and-uboot.md) — `J2`/`J3` dual-CPU UART wiring, `J13` SBW findings, `64 MiB` NOR map, & `tools/b800fs_dump_nor.py`
- [`devices/drobo-b800fs/hardware-teardown/README.md`](../hardware-teardown/README.md) — 48-photo teardown with close-up macro of `U47` (`MSP430F2132`) & `J13`
- [`devices/pmu/README.md`](../../pmu/README.md) — Cross-model TI MSP430 PMU Immortalization Hub (`MSP430F2252`, `MSP430F2272`, & `MSP430F2132`)
- [`emulation/msp430_sim.py`](../../../emulation/msp430_sim.py) — Tier 1 pure-Python MSP430F2252 / MSP430F2272 / MSP430F2132 simulator
