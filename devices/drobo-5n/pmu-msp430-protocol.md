# PMU (TI MSP430F1611) UART2 Protocol & Firmware

Verified specification of the Drobo 5N/5D3 Power Management Unit (PMU), sourced from [`custom-linux/george-debian-drobo-5n/research/pmu-protocol.md`](custom-linux/george-debian-drobo-5n/research/pmu-protocol.md), [`logs/Serial_LOG3.txt`](logs/Serial_LOG3.txt), [`logs/Messages from Drobo eng and reddit man.txt`](logs/Messages%20from%20Drobo%20eng%20and%20reddit%20man.txt), and [`firmware/pmu/`](firmware/pmu/README.md).

---

## 1. Hardware & Serial Interface

- **Microcontroller:** **TI MSP430F1611IPM** (64-pin TQFP, 1.8–3.6 V, hardware BOR ~1.8–2.0 V).
- **Connection:** SoC **UART2** (`0xD0012200`, mainline Linux `/dev/ttyS2`, VxWorks `/tyCo/2`) at **38400 baud, 8N1**.
- **Responsibilities:** Standby power sequencing, front power button monitoring, internal Li-ion backup battery management, voltage-controlled chassis fan (`J7`), LED dimming PWM, thermal protection, and hardware reset/shutdown watchdogs.
- **SoC Interrupt Lines:** GPIO `32` (`PMU Panic`), GPIO `40` (`PMU PowerDownReq`), GPIO `57` (`PMU OverTemp`).

---

## 2. ASCII Command Protocol

- Commands are plain ASCII terminated with `\n`.
- Replies terminate with `!`.
- A trailing `.` queries a register/value.

### Hardware-Verified Commands (`george-debian-drobo-5n` + `Serial_LOG3.txt`)

| Command | Example Reply | Function |
|---|---|---|
| `V` | `1.0.0x307A!` | Query PMU firmware version (`0x307A` = Failsafe `v3` + App `v122` (`0x7A`)). An empty reply `""` indicates a dead/corrupted PMU or stuck failsafe! |
| `Y` | `0x0682,11:34.06,0,0,0!` | Query PMU status/uptime flags (`0x0680` in U-Boot, `0x06C0` in mainline Linux). |
| `FD.` / `FT.` / `FA.` | *(numeric)* | Query **F**an **D**efault / **T**arget / **A**ctual speed. |
| `FTnn` | `...!` | Set fan target speed using **2-digit decimal `01`–`31`** (hex values are ignored!). **Auto-decay quirk:** the PMU automatically steps the fan target down roughly once per minute back toward `01` unless refreshed! `drobo-fand.sh` resends `FTnn` every 30 s with a floor of `16` (to avoid Sunon MagLev bearing stall). |
| `LD.` / `LT.` / `LA.` / `LDnn` / `LTnn` | `...!` | **L**ED **D**efault / **T**arget / **A**ctual brightness (observed in `Serial_LOG3.txt`: `LD25`, `LT25`, `LT15`, `LT30`, `LT1`). |

### Additional VxWorks Commands Observed in `Serial_LOG3.txt` *(Semantics TBD from `vxWorks` DWARF)*
- `=6000`, `=.`, `=1`, `=4500`, `=1500`, `=300` — BootOnBatt / Shutdown watchdog timers & voltage thresholds.
- `X~20`, `X~28`, `X~18`, `X~1c`, `x.`, `x.+`, `~88` — PMU memory/GPIO reads & Disk Temp Deltas.
- `@.`, `@.+`, `@fffff4ff`, `@fffffff7` — PMU configuration bitmasks (`VRM_EN`, `Skip-OverTemp`, `Fan AutoAdjust`).
- `~51`, `~52`, `~99`, `K`, `A`, `B`, `XCc` — CPU thermal/state telemetry & shutdown handshake.

---

## 3. Official MSP430 PMU Firmware Images (`v307A`)

Provided directly by former Drobo Engineering Lead Douglas ([`logs/Messages from Drobo eng and reddit man.txt`](logs/Messages%20from%20Drobo%20eng%20and%20reddit%20man.txt)) and archived inside [`firmware/pmu/`](firmware/pmu/README.md) (both Motorola `.srec` and TI-TXT `.txt` formats). **Confirmed identical build used on both Drobo 5N and Drobo 5D3:**

| File | MSP430 Memory Segments | Contents |
|---|---|---|
| `App_v122.{srec,txt}` | `@1000` (Info mem `7A 00 ...` = v122) + `@C000` (`0xC000–0xE7FE`) | Main PMU application firmware |
| `Failsafe_v3.{srec,txt}` | `@1080` (Info mem `00 30 ...` = v3) + `@E800` + `@FFE0` (vectors) | Failsafe bootloader & interrupt vectors |
| `PMU_Full_v307a.{srec,txt}` | `@1000`, `@1080`, `@C000`, `@E800`, `@FFE0` | **Combined full flash image (`v307A`)** — use this for TI LaunchPad / UniFlash recovery |

*(Note: The PMU writes live status metadata into Info Flash segments `0x1040` and `0x1070` before rebooting, so those bytes will naturally differ after first boot.)*

---

## 4. Open Phase 4 Work

- [ ] Disassemble VxWorks PMU driver routines from `vxWorks` DWARF to decode `=`, `@`, `~`, `X~`, and the graceful shutdown / power-off handshake so mainline Linux supports the front power button and real hardware `poweroff`.
- [ ] Disassemble `PMU_Full_v307a.srec` (MSP430 ISA) to document every supported UART2 command definitively.
