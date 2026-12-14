# Drobo Hardware & Firmware Emulation Feasibility Study

Honest engineering assessment of how feasible it is to **emulate** Drobo hardware and firmware in software (for automated PMU regression testing, custom `.tdf` dry-runs, `runesa.vxe` algorithm verification, and long-term digital preservation) without risking physical motherboards.

---

## Summary Matrix — 4 Tiers of Drobo Emulation (+ Software-Defined Virtual Drobo)

| Tier | Target Subsystem | Best Tooling | Status | Engineering Effort | Immediate Value to OpenDroboProject |
|---|---|---|---|---|---|
| **Tier 1** | **TI `MSP430F2252` PMU Firmware** (`PMU_Full_v307a.txt` / Immortal PMU `v124`) | Pure-Python MSP430 ISA + `FCTL`/`USCI_A0` ISR/`ADC10` simulator ([`tools/msp430-pmu/msp430_sim.py`](../../tools/msp430-pmu/msp430_sim.py)) | ✅ **IMPLEMENTED & VERIFIED (`6/6` tests PASS)** | **Done!** | Boots real `PMU_Full_v307a.txt` & `App_Immortal_v124` from reset vector `0xFFFE`, runs real CRC-16 (`0x76E9`), executes real `USCI_A0` RX/TX ISRs (`'V'` → `1.0.0x307C`, `'S'` → `s`), proves cold-AC `stay-off` vs `auto`, asserts **ZERO `FCTL3` flash unlocks**, and reproduces our dead-board `0xF32C = 0x0000` brick in `< 3.5 s`! |
| **Virtual Appliance** | **Software-Defined Virtual Drobo 5N** (`OBR1` storage + Tier 1 MSP430 PMU + Drobo 5N TCP `5000`/`5001` LAN protocol + R/W NBD) | Pure-Python cross-platform appliance ([`tools/virtual_drobo.py`](../../tools/virtual_drobo.py), PyInstaller `.exe`/`.app` packable) | ✅ **IMPLEMENTED & VERIFIED (`test_virtual_drobo.py` PASS)** | **Done!** | Connects natively to **OpenDrobo Web Dashboard**, `drobo_vitals.py`, and Android App — backed by a live mixed-size `OpenBeyondRAID v1` pool (live `scrub` self-heal, `relayout 1|2`, R/W NBD) and real Tier 1 `MSP430F2252` UART emulation! See [`docs/guides/openbeyondraid-nas-and-appliance.md`](../guides/openbeyondraid-nas-and-appliance.md). |
| **Tier 2** | **Drobo 5N / 5N2 Linux Userland** (`nasd`, Samba, Dropbear SSH, DroboApps from `rootfs.jffs2`) | `qemu-arm-static` (Linux user-mode emulation) + extracted `rootfs.jffs2` | 🔜 **Planned (High Feasibility)** | **Low–Medium** (2–3 days) | Test custom `*-ODP-CF-*` Linux rootfs scripts, boot light-show daemons, UPS shutdown hooks, and `TMCmd` XML protocol changes without flashing a real 5N/5N2! |
| **Tier 3** | **Individual `runesa.vxe` / `vxWorks` C++ Functions** (`CATLooku`, `ZoneTabl`, `understandLayout`, `J1Replay`) | **Unicorn Engine** (`unicorn` ARM32 CPU emulation) | 🔜 **Planned (Targeted)** | **Medium** (3–5 days) | Execute unmodified ARM32 BeyondRAID functions in isolation against synthetic memory buffers to cross-check our clean-room Python recovery engine (e.g., 8-bay `PQStripe` Reed-Solomon `Q` or `BFC-rmrh` dirty cache!) with zero hardware peripherals required. |
| **Tier 4** | **Full-System Armada XP Boot (`U-Boot` → `vxWorks 6.8` → `runesa.vxe` + virtual SATA drives)** | Custom **QEMU `qemu-system-arm`** board model (`MV78460`) | ⚠️ **Hard (Longer-Term)** | **High** (weeks–months) | Full historical preservation VM. Blocked by missing upstream QEMU models for Marvell Armada XP proprietary peripherals (see Section 4); `OpenBeyondRAID` + Virtual Drobo + Tiers 1–3 deliver far higher practical ROI. |

---

## 1. Tier 1 — `MSP430F2252` PMU Emulation (✅ IMPLEMENTED & VERIFIED!)

The `MSP430F2252` is a 16-bit RISC CPU with **27 core instructions**, `512 B` RAM (`0x0200`–`0x03FF`), `256 B` Info Flash (`0x1000`–`0x10FF`), and `16 KiB` Main Flash (`0xC000`–`0xFFFF`). Our pure-Python, zero-dependency simulator ([`tools/msp430-pmu/msp430_sim.py`](../../tools/msp430-pmu/msp430_sim.py), tested in [`tools/test_msp430_sim.py`](../../tools/test_msp430_sim.py)) models the full MSP430 ISA (including constant generators `R2`/`R3`, MSP430 `PC`-source extension-word timing per TI SLAU144J, and `USCI_A0` RX `0xFFEE` / TX `0xFFEC` interrupt vectors) plus `WDTCTL`, `FCTL1`–`FCTL3` flash-unlock spy, `USCI_A0` UART2, `ADC10`, `TimerA`/`TimerB`, and `P1`–`P4` GPIO:

```bash
# Verify Stock App_v122 (boots -> CRC 0x76E9 OK -> auto-boots on frozen Info C -> 2 FCTL3 unlocks!)
python tools/msp430-pmu/msp430_sim.py --image devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt

# Verify Immortal PMU v124 stay-off (boots -> CRC OK -> STAYS OFF -> live UART 'V' = 1.0.0x307C -> ZERO FCTL3 unlocks!)
python tools/msp430-pmu/msp430_sim.py --immortal --power-on stay-off

# Run all 6 automated PMU regression & brick-reproduction tests (including dead-board 0xF32C = 0x0000!)
python -m unittest tools/test_msp430_sim.py -v
```

### Software-Defined Virtual Drobo 5N Appliance (`tools/virtual_drobo.py`) — ✅ LIVE-VERIFIED!

Building directly on Tier 1 (`msp430_sim.py`) and `OpenBeyondRAID v1` (`beyondraid/open_beyondraid/`), [`tools/virtual_drobo.py`](../../tools/virtual_drobo.py) (tested end-to-end in [`tools/test_virtual_drobo.py`](../../tools/test_virtual_drobo.py)) launches a cross-platform Virtual Drobo 5N speaking real `DRINASD\0` (TCP `5000`), `DRINETTM` `<TMCmd>` (TCP `5001`), `UDP 5002` discovery, and optional Read/Write NBD (`--nbd-port 10810`). See [**Running `OpenBeyondRAID v1` & Virtual Drobo on Modern NAS Platforms & PCs**](../guides/openbeyondraid-nas-and-appliance.md) for usage and PyInstaller `.exe`/`.app` packaging instructions.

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
