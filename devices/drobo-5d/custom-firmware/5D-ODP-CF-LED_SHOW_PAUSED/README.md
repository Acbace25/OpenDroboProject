# Drobo 5D Custom Lighting (`tODShow`) — PAUSED R&D Archive & Historical Post-Mortem

> [!NOTE]
> **Current Status (`2026-12-27` Update):** All 4 dead motherboards (`1× 5D + 1× 5N + 2× 5N2`) were **successfully revived**, our **Immortal PMU `v124`** is live-verified, AND clean **no-lighting** [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](../5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) (with live USB 3.0 `SYSOP 0x0A` console & PMU telemetry) is **shipped and live-verified!**
>
> Only the **experimental 5D custom LED animation (`--experimental-led-show`)** remains paused offline for R&D (see §2 below for the 4 findings from our `2026-12-27` live 5D hardware bench run — we will fix `LEDMan::SetCapacityLeds`, `SystemPolicy::SetLEDState()` restore, `ledtest bays`, and single-command firmware-native shows before unparking!).

---

## 1. Historical Incident Forensic Post-Mortem (`2026-12-04`, Resolved)

We are documenting this failure openly because **real-world hardware logs are pure gold** for saving Drobo units worldwide:

### What Happened Step by Step
1. **Flash Accepted Cleanly (`4.2.3` base):** Official Drobo Dashboard accepted `custom_5d_423_v3.tdf` (`imageKey = 0x18812005` + IEEE CRC-32 passed `flashCheckHeader` / `flashCheckSignature` 100%), wrote it to `/bd0/vxWorks` + `/bd0/hdr`, and rebooted cleanly.
2. **U-Boot (`UBBB`) & `vxWorks` Kernel Booted Cleanly:** `vxWorks` initialized the Armada XP SoC, `PLX USB3380`, SEEPROM, and TI `MSP430F2252` PMU (`PMU Version: 1.0.0x007a, Download Version 122 (Variant 0) [Failsafe Ver 3]`) and launched `/romfs/runesa.vxe`.
3. **Exact Crash Inside `LEDMan::Initialize()` (Captured Live in `Crashlogs/crashlog-20460805-0315`):**
   ```text
   Severity/Facility:   FATAL/RTP
   <<<<<Exception Information>>>>>
   Data abort
   Exception address: 0xcf4bffdc
   0xcf313d0c SystemStatusPool::Initialize()+0x48 : LEDMan::Initialize() ()
   0xcf5f2f94 LEDMan::Initialize()+0xcc : 0xcf4bffd0 ()
   ```
   - **Root Cause (100% Proven):** VxWorks's RTP loader (`rtpSpawn`) relocates `/romfs/runesa.vxe` by `+0xCF101000` (`LEDMan::Initialize()` at `0x004F1EC8` → `0xCF5F2EC8`, our cave at `0x003BEFB8` → `0xCF4BFFB8`). All PC-relative `B`/`BL` branches worked automatically, **but** our literal pool word `0x0079D800` (not listed in `.rela.text`) was NOT relocated to `0xCF89E800` → `ldr r0, [r6, #0]` at `0xCF4BFFDC` faulted immediately with `Exception 11` (`SIGSEGV`).
   - **How We Will Fix It (Once Board Is Revived):** Replace every absolute address in the `tODShow` literal pool with pure **PC-relative `ADR` / `ADD rX, pc, #offset`** (zero `.rela.text` dependency — works at ANY RTP base address!), verify via unit tests + live UART0 console!
4. **How the Crash-Loop Triggered the Classic "Dead Drobo" Motherboard Lockup:**
   - The 5D rebooted repeatedly during the crash-loop (`bootCount` jumped `19 → 28`, `amitLog` recorded `====` — four consecutive crash-reboots), with the **18650 backup battery unplugged**.
   - Mid-reboot, the board entered the exact permanent failure state seen across dead Drobo 5N / 5N2 / 5D units worldwide: **all front LEDs dark, fan locked at 100% full speed, rear green power LED blinking intermittently, power button unresponsive**.
   - Restoring the verified stock `4.2.3` `982 MiB` Apacer eUSB DOM backup (`Disk3_982MB.img`) did **not** clear the lockup — proving the lockup lives inside the **onboard TI `MSP430F2252` PMU flash**, NOT on the eUSB DOM!

---

## 2. Huge Discovery From This Incident: `5D` PMU = `100.000%` Identical to `5N` PMU!

Extracting all `636` Motorola S-Record lines from Drobo 5D `4.2.3` `vxWorks` (`Pmu_DVT_Firmware` @ `0x02F36FF0`) and diffing every single byte against Drobo 5N [`PMU_Full_v307a.txt`](../../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt):
- **Info Segment D (`0x1000`–`0x103F`):** **`0 / 64` byte differences**
- **`App_v122` Main Flash (`0xC000`–`0xE7FF`):** **`0 / 10,240` byte differences (`100.000%` byte-for-byte identical!)**

Combined with our physical teardown & continuity confirmation that Drobo 5D `U30` is a **Texas Instruments `MSP430F2252`** (38-pin TSSOP) wired to the **1×4 unpopulated Spy-Bi-Wire (`SBW`) header + adjacent 2-pin Blue Isolation Jumper** beside `J6` (*correction: 14-pin `J18` is Armada XP JTAG, not MSP430 — see [`../../hardware-recovery/README.md`](../../hardware-recovery/README.md)!*):
- **Removing/unplugging the 18650 battery is electrically identical to a dead/flat 18650!** Whenever AC drops or glitches during a reboot/shutdown, stock `App_v122` sees `AC_FAIL` + `BATT_LOW` (`0 V < 3.20 V`) and executes `batteryPanicShutdown` (`0xDB5E`) → `writeInfoC` (`0xDD78`) with **zero `SVSCTL` brownout protection**, erasing/writing MSP430 flash on dying capacitors and corrupting Info Segment D or `App_v122` into permanent **`Failsafe_v3` (`APP_CORRUPT`)** lockup!
- **4-for-4 Rescue Complete & Immortal PMU `v124` Live:** This 5D board (plus `5N` & `2× 5N2`) has since been **revived back into official Drobo Dashboard**, immunized with **OpenDrobo Immortal PMU (`v124` guaranteed stay-off)**, and live-verified running [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE`](../5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md)! See [**`pmu-battery-and-death-analysis.md`**](../../../drobo-5n/pmu-battery-and-death-analysis.md) and [**`devices/pmu/armada-xp-msp430f2252/`**](../../../pmu/armada-xp-msp430f2252/README.md).

---

## 3. COMPLETED: 100% PC-Relative Rewrite (`tools/build_5d_custom_tdf.py`)

> [!TIP]
> **RELOCATION BUG FIXED & EMULATION-VERIFIED (`tools/build_5d_custom_tdf.py` + `tools/test_5d_custom_tdf.py`)!**
> Both root causes of the original `v3` RTP crash have now been permanently eliminated and verified across arbitrary VxWorks RTP load bases (`0x00000000`, `0xCF101000`, `0xA0400000`):
> 1. **1-Byte USB 3.0 / Thunderbolt `SYSOP 0x0A` (`RunEsaCommand`) Unlock** (`runesa.vxe + 0x139A90`, `0x1A00000E -> 0xEA00000E`) — 100% position-independent; unlocks live VxWorks Console, MSP430/18650 telemetry, Hardware Read-Only mode (`readonly on/off`), and `ledtest bays` in OpenDrobo Web Dashboard (`dashboard/web/drobo_das.py`).
> 2. **ZERO-`.rela.text` 256-Byte Cave (`0x003BF8C0..0x003BF9BF`):** Audited against all `261,803` relocation entries in `runesa.vxe`'s `.rela.text` section — **0 relocation entries** touch `0x003BF8C0..0x003BF9BF` (inside dead unit-test function `BFCPack<BFCUnitTestParams>::CreateAndLoadBFCs`) or either hook site (`0x004F1F94`, `0x00139A90`).
> 3. **100% PC-Relative Native ARM32 `tODShow` Boot Cylon:** Uses zero literal-pool words and zero absolute addresses — `ADR` (`ADD rX, pc, #imm`) for `"tODShow"` and `tODShow_worker`, PC-relative `BL` to `taskSpawn` (`0x005F0C7C`), `LEDMan::SetSlotLed` (`0x004F1D08`), and `taskDelay` (`0x005F45D4`), passing `LEDMan*` (`r0` at `LEDMan::Initialize()` epilogue) directly as `arg1` to `taskSpawn` with a `NULL` safety guard.
> 4. **Stacks Cleanly on Immortal PMU + SuperCompatible:** Never touches `MSP430F2252` S-Records or `SuperCompatible` offsets (`0x399150`/`0x3A2674`).
>
> ```bash
> # Build on top of your live-proven Immortal PMU + SuperCompatible 5D 4.2.3 .tdf:
> python tools/build_5d_custom_tdf.py \
>   --base devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf \
>   --out 5D-ODP-CF-IMMORTAL+SUPERCOMPATIBLE+SYSOP+LEDSHOW.tdf
> python tools/build_5d_custom_tdf.py --verify 5D-ODP-CF-IMMORTAL+SUPERCOMPATIBLE+SYSOP+LEDSHOW.tdf
> ```
>
> **Bench Status (Updated `2026-12-27` — Custom 5D Lighting Parked Offline for R&D):**
> The 100% PC-relative `tODShow` prototype (`tools/build_5d_custom_tdf.py --experimental-led-show`) **booted cleanly on real Drobo 5D hardware (`DRB163401701003`) with ZERO crashes** and verified the `r4` (`LEDMan* this`) ABI fix! However, live hardware testing exposed **four lighting polish gaps** that led us to **park 5D custom lighting & boot animation offline** while keeping `5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf` rock-solid (`Immortal PMU v124 + SuperCompatible + SYSOP 0x0A` console/PMU/readonly ONLY, stock LEDs untouched):
>
> | Live 5D Hardware Finding (`2026-12-27`) | Root Cause Proven on Real 5D Silicon | Offline Fix Needed Before Shipping 5D Lighting |
> |---|---|---|
> | **1. Boot animation only swept 5 vertical drive bays red** (did not look like the 5N's 10-blue-LED + bays Cylon) | `tODShow` only called `LEDMan::SetSlotLed(this, slot, color=1 [RED], blink=0)` — it did not drive the 10-LED horizontal blue capacity bar (`ledseq capacity` / `LEDMan::SetCapacityLeds`). | Drive both the 10 blue capacity LEDs and the 5 drive bays inside `tODShow` (or an expanded zero-`.rela.text` cave) so it mirrors the 5N Speed-5 Cylon! |
> | **2. Drive bay LEDs stayed yellow after `tODShow` finished** instead of showing normal BeyondRAID bay status | `tODShow` only cleared the last lit slot to `OFF (0)` on exit without invoking `SystemPolicy::SetLEDState()` / forcing a BeyondRAID LED state refresh, leaving bays frozen in startup yellow until a state change occurs. | Call `SystemPolicy::SetLEDState()` (or trigger `toggleNightMode` twice / `LEDMan` refresh) at `tODShow` exit so normal BeyondRAID drive-bay status returns immediately! |
> | **3. Live 17-LED Studio over USB 3.0 `SysOp 0x0A` didn't animate drive bays** | Stock 5D `ledtest` only accepts `power`, `sysfault`, and `bladefault` — unlike 5N `ODP-CF`, stock 5D has no `ledtest bays <hex14>` patch yet. | Port our 5N `ledtest bays <hex14>` ARM32 patch cleanly to 5D `4.2.3` `ledTestCommandHandler` (`0` `.rela.text` conflicts). |
> | **4. Live USB 3.0 `SysOp 0x0A` multi-frame LED shows hit `WinError 121` / slow effect switching** | Live 5D `DebugProxy::passData` requires **`2048 B` (`0x800`) chunks** and can take up to `~5.4s` on busy USB frames; firing rapid per-frame SCSI `0xEA` `SysOp 0x0A` calls can stall `m_debugProxy` behind Windows USB host timeouts (individual CLI commands `help`, `ledman`, `showBattState`, `showPMUTemps`, `ledLevel`, `ledtest power`, `ledseq capacity` work cleanly in `~0.15s` each!). | Keep rapid animations **firmware-native** inside `runesa.vxe` (triggered by a single `SysOp 0x0A` command!) rather than streaming 10+ SCSI `0xEA` commands per second over USB 3.0! |
>
> *(Bonus finding from `2026-12-27` live bench:* **Starting the boot light show immediately while the disk pack is loading** looked awesome — so we removed the ~60s startup wait loop across **all 6 shipped Drobo 5N & 5N2 custom `.tdf` firmwares**, where the 17-LED Cylon + clean `restore_leds()` already works 100%!)

---

## 4. Verified Drobo 5D `4.2.3` `runesa.vxe` Symbol Blueprint (Offline R&D Roadmap)

To prevent USB 3.0 `SysOp 0x0A` frame-streaming timeouts (`WinError 121`) AND achieve clean stock status handback when we resume 5D lighting offline, all LED choreography must run **firmware-natively** inside `runesa.vxe` triggered by a single `ledtest` command, using these byte-verified `4.2.3` `.symtab` addresses (all reachable via 100% PC-relative `BL`, zero `.rela.text` entries):

| Verified VA (`runesa.vxe` `4.2.3`) | Size | Symbol | Role in Offline Firmware-Native 5D Show |
|---|---:|---|---|
| `0x004F04E0` | 96 B | `LEDMan::GetInstance()` | Obtain singleton `LEDMan*` from any CLI / worker task |
| `0x004F03D0` | 52 B | `LEDMan::SetLEDSeqDefault(int, int)` | Drive the 10-LED horizontal blue capacity bar natively (`0..10` mask) |
| `0x004F1D08` | 448 B | `LEDMan::SetSlotLed(uchar, uchar, uchar)` | Drive the 5 vertical drive bay LEDs (`slot 0..4`, `color`, `blink`) |
| `0x004F1B5C` | 428 B | `LEDMan::SetPowerLed(uchar, uchar)` | Drive the front green/amber/red power LED |
| `0x001E9458` | 3,128 B | `SystemPolicy::SetLEDState()` | **Clean exit handback** — immediately restores genuine BeyondRAID bay colors (fixes frozen yellow bays!) |
| `0x001E7258` | 256 B | `SystemPolicy::SetCapacityLEDcolorByPolicy()` | Restores genuine thin-provisioned blue capacity bar |
| `0x004F1604` | 512 B | `ledTestCommandHandler(int, char**, ostream&)` | Hook point for single-command `ledtest show <preset>` / `ledtest bays <hex14>` |

> **Important:** The shipped [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](../5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) remains intentionally **stock-LED-only** until this firmware-native engine passes full live-bench verification!
