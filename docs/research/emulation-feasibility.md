# Drobo Hardware & Firmware Emulation Feasibility Study

Honest engineering assessment of how feasible it is to **emulate** Drobo hardware and firmware in software (for automated PMU regression testing, custom `.tdf` dry-runs, `runesa.vxe` algorithm verification, and long-term digital preservation) without risking physical motherboards.

---

## Summary Matrix — 4 Tiers of Drobo Emulation

| Tier | Target Subsystem | Best Tooling | Feasibility | Engineering Effort | Immediate Value to OpenDroboProject |
|---|---|---|---|---|---|
| **Tier 1** | **TI `MSP430F2252` PMU Firmware** (`PMU_Full_v307a.txt` / Immortal PMU) | `mspdebug sim` or pure-Python MSP430 ISA + `FCTL`/`USCI_A0`/`ADC10` simulator | ✅ **Very High (Ready Today!)** | **Low** (1–2 days) | Automatically verify `V` replies (`1.0.0x307B`), CRC-16 boot gate (`validateAppCRC`), and **assert ZERO `FCTL3 = 0xA500` flash unlocks** on simulated power cuts — catching bugs like `0xC7C2` before touching real silicon! |
| **Tier 2** | **Drobo 5N / 5N2 Linux Userland** (`nasd`, Samba, Dropbear SSH, DroboApps from `rootfs.jffs2`) | `qemu-arm-static` (Linux user-mode emulation) + extracted `rootfs.jffs2` | ✅ **High** | **Low–Medium** (2–3 days) | Test custom `v3`/`v4` Linux rootfs scripts, boot light-show daemons, UPS shutdown hooks, and `TMCmd` XML protocol changes without flashing a real 5N/5N2! |
| **Tier 3** | **Individual `runesa.vxe` / `vxWorks` C++ Functions** (`CATLooku`, `ZoneTabl`, `understandLayout`, `J1Replay`) | **Unicorn Engine** (`unicorn` ARM32 CPU emulation) | ✅ **High (Targeted)** | **Medium** (3–5 days) | Execute unmodified ARM32 BeyondRAID functions in isolation against synthetic memory buffers to cross-check our clean-room Python recovery engine (e.g., 8-bay `PQStripe` Reed-Solomon `Q` or `BFC-rmrh` dirty cache!) with zero hardware peripherals required. |
| **Tier 4** | **Full-System Armada XP Boot (`U-Boot` → `vxWorks 6.8` → `runesa.vxe` + virtual SATA drives)** | Custom **QEMU `qemu-system-arm`** board model (`MV78460`) | ⚠️ **Hard (Major Effort)** | **High** (weeks–months) | Full virtual Drobo appliance in software. Blocked by missing upstream QEMU models for Marvell Armada XP proprietary peripherals (see Section 4). |

---

## 1. Tier 1 — `MSP430F2252` PMU Emulation (Easiest & Highest Immediate ROI!)

The `MSP430F2252` is a simple 16-bit RISC CPU with only **27 core instructions**, `512 B` RAM (`0x0200`–`0x03FF`), `256 B` Info Flash (`0x1000`–`0x10FF`), and `16 KiB` Main Flash (`0xC000`–`0xFFFF`). We already have the complete memory map and peripheral addresses ([`pmu-battery-and-death-analysis.md`](../../devices/drobo-5n/pmu-battery-and-death-analysis.md)):
- **Only 5 peripherals need minimal stubs:**
  1. `WDTCTL` (`0x0120`) — watchdog timer/reset
  2. `FCTL1`/`FCTL2`/`FCTL3` (`0x0128`–`0x012C`) — flash lock/erase/write monitor (**can throw an immediate test failure if Immortal PMU EVER writes `0xA500` to `FCTL3`!**)
  3. `USCI_A0` (`0x0060`–`0x0067`) — virtual UART2 loopback (feed `"V\r"`, `"Y\r"`, `"S\r"`, `"F\r"` + S-Records!)
  4. `ADC10` (`0x01AE`–`0x01BC`) — inject simulated `V_ac` (`12.0 V` → `0.0 V` power cut!) and `V_batt` (`0.0 V` removed battery!)
  5. `P1`–`P4` GPIO & `TimerB0` — simulate rear power switch (`P1.1`), `VRM_PG` (`P3.0`), and `P4.6` LED toggles!
- **Why build this:** A 400-line Python MSP430 simulator (or `mspdebug sim` harness) would have caught our `0xC7C2` hardcoded `'V'` version byte in 50 milliseconds in CI before ever flashing a real Drobo 5D!

---

## 2. Tier 2 — Drobo 5N / 5N2 Linux Userland (`qemu-arm-static`)

On Dual-OS Drobo NAS models (`5N`, `5N2`, `B810n`), Cores 1–3 run standard **ARMv7 little-endian Linux (`3.2.96`)** out of `rootfs.jffs2`:
- Unpacking `rootfs.jffs2` (`jefferson` / `jffs2dump`) and running `/bin/sh`, `dropbear`, `smbd`, or `/etc/init.d/rcS` helpers under **`qemu-arm-static`** on a Linux host works out of the box.
- Only calls to `/dev/drobo*` (`SHMQueue` IPC to Core 0 VxWorks) require a small `LD_PRELOAD` or mock device stub to emulate `esa vxcmd` / `nasd` responses.
- **Best use case:** Automated CI testing of custom firmware `v3`/`v4` Linux rootfs changes (boot light-show scripts, UPS ping watchdog, Samba config, Dropbear keys) before building `.tdf` files!

---

## 3. Tier 3 — ARM32 Function Emulation (`Unicorn Engine`)

When reverse-engineering complex BeyondRAID routines (such as `PQStripe` Reed-Solomon `Q` on 8-bay models, or `BFC-rmrh` mSATA dirty cache), we do **not** need to boot all of VxWorks:
- **Unicorn Engine** (QEMU's CPU core extracted as a Python library) can load our unpacked `runesa.vxe` ELF directly into flat virtual memory, set `R0`–`R3` + `SP`, and run a single function (e.g., `DiskPackManager::understandLayout` or a parity solver) instruction-by-instruction!
- **Zero peripheral modeling needed** — only stub `malloc`/`free`/`printf` hooks if the target function calls them.

---

## 4. Tier 4 — Full-System `vxWorks 6.8` Boot in `qemu-system-arm` (Why It's Hard)

Booting Drobo's unmodified `U-Boot` + `vxWorks 6.8` kernel inside full-system `qemu-system-arm` is **technically possible, but a major multi-week C project**, because upstream QEMU does **not** implement the Marvell Armada XP (`MV78460`) SoC machine:
1. **Armada XP `0xD0000000` Internal Register Space:** `U-Boot` and `vxWorks` directly poke Marvell MBus address decoding windows, MPIC interrupt controller (`0xD0020000`), Marvell timers, TWSI I²C controllers (`0xD0011000`/`0xD0011100`), and `mvSata` / `mvXor` DMA engines — none of which exist in standard QEMU `virt`.
2. **Board-Specific Silicon:**
   - **Drobo 5N/5N2:** Dual-OS AMP Core 0 ↔ Core 1–3 shared-memory `SHMQueue` + NOR flash `mtd` + Apacer eUSB DOM + PCA9555 LED expanders + UART2 MSP430 PMU.
   - **Drobo 5D:** `PLX USB3380` PCIe-to-USB3 gadget + Intel `DSL3510L` Thunderbolt + Apacer eUSB DOM + UART2 MSP430 PMU.
3. **Practical Alternative — Why OpenBeyondRAID + Tier 1–3 Beats Full QEMU:**
   - Rather than spending months emulating proprietary 2012 Marvell Armada XP silicon just to run closed-source VxWorks 6.8, the community gets **10× more value** by combining:
     - **Tier 1 (`MSP430` sim) + Tier 2 (`qemu-arm` Linux) + Tier 3 (`Unicorn` function oracle)** for safe firmware & recovery testing,
     - **Our hardware-free `beyondraid/recovery/` engine** for reading any legacy Drobo pack on any modern OS, AND
     - **Phase 4 `OpenBeyondRAID v1`** ([`open-beyondraid-v1-spec.md`](../beyondraid/open-beyondraid-v1-spec.md)) — a clean-room, open-source storage engine that runs natively on any Linux/Windows/macOS PC with zero Drobo hardware!
