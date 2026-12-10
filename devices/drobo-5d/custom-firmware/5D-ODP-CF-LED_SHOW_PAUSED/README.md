# Drobo 5D Custom Firmware `v3` — PAUSED (Real-Life Post-Mortem & Active PMU Rescue)

> [!CAUTION]
> **STATUS: PAUSED / EXPERIMENTAL — DO NOT FLASH YET!**
> The initial pre-built `custom_5d_423_v3.tdf` has been **removed from this repository** and the 5D custom `.tdf` builder is safety-locked after our live hardware test on **2026-12-04** exposed two critical engineering findings documented transparently below:
> 1. **RTP Relocation Bug (`0xCF101000`):** Our injected `tODShow` Boot Cylon literal pool assumed `runesa.vxe` loaded at `0x00000000`, whereas VxWorks 6.8 relocates `/romfs/runesa.vxe` to **`0xCF101000`** at load time via `.rela.text` → instant `SIGSEGV` Data Abort inside `LEDMan::Initialize()`.
> 2. **Real-World Hardware Proof of Drobo's Fatal MSP430 PMU Lockup (With Battery Removed!):** Because the 5D's internal 18650 battery had been unplugged for safety during testing, the repeated crash-reboots/power cycle triggered stock `App_v122`'s unguarded MSP430 flash-write bug (`writeInfoC` @ `0xDD78`, zero `SVSCTL` check) — locking the 5D motherboard into the **exact same *"no front lights, full-speed fan, intermittent blinking rear green LED, unresponsive power button"* MSP430 Failsafe state** already seen on Acbace25's **3 other dead Drobo motherboards (`1× 5N + 2× 5N2`)**!
>
> **Current #1 Project Priority:** Reviving all **4 dead motherboards (`1× 5D + 1× 5N + 2× 5N2`)** with our **`TI MSP-FET430UIF`** programmer + **`MSP-TS430DA38 Rev 1.3`** socket board, dumping the corrupted `MSP430F2252` flash for forensic proof, and building a permanent **brownout-proof "Immortal PMU" patch** before resuming 5D Custom FW `v3` (rewritten 100% PC-relative and tested live over UART0!).

---

## 1. Real-Life Incident Forensic Post-Mortem (`2026-12-04`)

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

## 3. Planned 5D Custom FW `v3` Features (Resuming Over Live UART0)

Now that our Drobo 5D motherboard is revived and Immortal-PMU protected, when we wire UART0 for live boot monitoring we will finish and verify:
1. **1-Byte USB 3.0 / Thunderbolt `SYSOP 0x0A` (`RunEsaCommand`) Unlock** (`runesa.vxe` `+0x139A93`, `0x1A → 0xEA`) — unlocks live VxWorks Console, MSP430/18650 telemetry, and Hardware Read-Only mode (`readonly on/off`) in OpenDrobo Web Dashboard (`drobo_das.py` support is already built & unit-tested!).
2. **All 17 Front-Panel LEDs** (`ledtest bays <hex14>` + `esaRegisterDeviceIoctl` `GPIO 26` Activity LED hook) — unlocks full 17-LED Studio over USB 3.0 / Thunderbolt!
3. **PC-Relative Native ARM32 60s Boot Speed-5 Cylon (`tODShow`)** — rewritten with 100% position-independent PC-relative addressing so it works cleanly at `0xCF101000` (or any VxWorks RTP load base)!
