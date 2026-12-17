# Drobo Hardware & Firmware Emulation Feasibility Study

Honest engineering assessment of how feasible it is to **emulate** Drobo hardware and firmware in software (for automated PMU regression testing, custom `.tdf` dry-runs, `runesa.vxe` algorithm verification, and long-term digital preservation) without risking physical motherboards.

---

## Summary Matrix — 4 Tiers of Drobo Emulation (+ Software-Defined Virtual Drobo)

| Tier | Target Subsystem | Best Tooling | Status | Engineering Effort | Immediate Value to OpenDroboProject |
|---|---|---|---|---|---|
| **Tier 1** | **TI `MSP430F2252` (Family A, 16 KiB) & `MSP430F2272` (Family B, 32 KiB) PMU Firmware** (ALL 10 modern Drobo models: `5N`/`5N2`/`5D`/`5D3`/`Mini` + `5C`/`Gen3`/`8D`/`B810n`/`B810i`) | Pure-Python MSP430 ISA + `FCTL`/`USCI_A0` ISR/`ADC10` + TI-TXT & Motorola S-Record simulator ([`emulation/msp430_sim.py`](../../emulation/msp430_sim.py)) | ✅ **IMPLEMENTED & VERIFIED (`7/7` tests PASS)** | **Done!** | Boots real `PMU_Full_v307a.txt` & `App_Immortal_v124` from reset vector `0xFFFE`, runs real CRC-16 (`0x76E9`), executes real `USCI_A0` RX/TX ISRs (`'V'` → `1.0.0x307C`, `'S'` → `s`), proves cold-AC `stay-off` vs `auto`, asserts **ZERO `FCTL3` flash unlocks**, reproduces real dead-board `0xF32C = 0x0000` bricks, AND auto-detects Family B `MSP430F2272` (`0x8000` flash + `1 KiB` SRAM)! |
| **Virtual Appliance** | **Multi-Model Software-Defined Virtual Drobo** (`5N`, `5N2`, `5D`, **`B800fs` 8-Bay**, & **`DroboShare` native binary `sledd` v1.1.2**) + `OBR1` R/W Playground **AND** Strictly Read-Only Legacy BeyondRAID Dead-Chassis Auto-Detect + Desktop GUI + Auto-Hosted Web Dashboard | Pure-Python cross-platform appliance & Tkinter Desktop GUI ([`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py), [`emulation/virtual_drobo_gui.py`](../../emulation/virtual_drobo_gui.py), auto-built `.exe`/`.app`/Linux/Docker!) | ✅ **IMPLEMENTED & LIVE-VERIFIED (`test_virtual_drobo.py` PASS)** | **Done!** | **Live-verified inside unmodified Official Drobo Dashboard `3.5.0`** (UDP `5002` → 294 B `DRINASD\0` TCP callback, real-5N-matched `<ESATMUpdate>` with `<DNASStatus>5</DNASStatus>`, `<mFirmwareFeatures>2456813055</mFirmwareFeatures>`, integer `<IPConfigType>0</IPConfigType>`, `<DRIShareConfig>`, `<FirmwareInfo>`, & `<ESAID>` replies), OpenDrobo Web Dashboard, `droboshare_client.py`, & Android App! |
| **Tier 2** | **Drobo 5N / 5N2 Linux Userland** (`nasd`, Samba, Dropbear SSH, DroboApps from `rootfs.jffs2`) | Pure-Python JFFS2 auditor + turnkey `qemu-arm-static` Docker harness ([`emulation/tier2_rootfs_harness.py`](../../emulation/tier2_rootfs_harness.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_emulation_tiers.py` PASS)** | **Done!** | Parses 30 MiB `LXFS` (`rootfs.jffs2`) from any `5N`/`5N2` `.tdf` in `~40 ms`, verifies Zero Phone-Home `/etc/hosts`, `/etc/opendrobo-release`, and Boot Cylon scripts, and emits a ready-to-run `qemu-arm-static` Docker verification kit with `/bin/esa` mock stub! |
| **Tier 3** | **Individual `runesa.vxe` / `vxWorks` C++ Functions** (`understandLayout`, `InLabMode`, `CATLooku`, `ZoneTabl`) | **Unicorn Engine** ARM32 oracle + zero-dep ELF32 verifier ([`emulation/tier3_unicorn_oracle.py`](../../emulation/tier3_unicorn_oracle.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_emulation_tiers.py` PASS)** | **Done!** | Parses real `11.2 MiB` ARM32 `runesa.vxe` ELFs (`10,464` symbols), verifies `understandLayout` & `InLabMode` prologues zero-dep, and executes unmodified ARM32 BeyondRAID machine code live when `pip install unicorn` is present! |
| **Tier 4** | **Full-System Armada XP (`MV78460`) Co-Emulation & QEMU Preservation** (`ArmadaXpMmioBus` + Dual-CPU `UART2 ↔ MSP430` Bridge + `TWSI0/1` `PCA9555` 17-LED + `.tdf` Boot Kit + QEMU C Board Scaffold) | Pure-Python Armada XP MMIO Bus + optional Unicorn ARM32-on-MMIO + exportable QEMU C board (`hw/arm/drobo_armada_xp.c`) ([`emulation/tier4_armada_xp.py`](../../emulation/tier4_armada_xp.py)) | 🟡 **PROTOTYPE & DUAL-CPU BRIDGE VERIFIED (`test_tier4_armada_xp.py` PASS); Full Unmodified `vxWorks 6.8` SMP Kernel Boot Remaining** | **Medium → High** (C upstream QEMU work for full `mvSata`/`SHMQueue` SMP) | **Live Dual-CPU co-emulation working today:** ARM32 writes to Armada XP `UART2` (`0xF1012200` / `0xD0012200`) trigger real Tier 1 `MSP430F2252` `USCI_A0` ISRs and return real `1.0.0x307C` / `s` via 16550A `LSR`/`RBR`, decodes `TWSI0/1` PCA9555 LEDs + `GPIO 26/40`, extracts `UBSW`/`VXIM`/`LXKI.zImage`/`LXFS`, and emits a ready-to-compile QEMU `drobo_armada_xp_board.c` scaffold! |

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

## 4. Tier 4 — Full-System Armada XP (`MV78460`) Prototype & What Still Remains for Unmodified `vxWorks 6.8`

### What We Just Built & Verified (`emulation/tier4_armada_xp.py` + `emulation/vxworks_emu.py`)
We now have a working, CI-tested **Tier 4 Prototype, Dual-CPU Co-Emulation Framework & VxWorks 6.8 Shell** ([`emulation/tier4_armada_xp.py`](../../emulation/tier4_armada_xp.py), [`emulation/vxworks_emu.py`](../../emulation/vxworks_emu.py), full guide in [`docs/emulation/vxworks-and-tier4-guide.md`](../emulation/vxworks-and-tier4-guide.md), verified in [`tools/test_tier4_armada_xp.py`](../../tools/test_tier4_armada_xp.py) & [`tools/test_vxworks_emu.py`](../../tools/test_vxworks_emu.py)):
1. **Verified Marvell Armada XP (`MV78460`) MMIO Bus (`ArmadaXpMmioBus`):** Models both the U-Boot boot window (`0xD0000000`) and Linux/VxWorks remapped window (`0xF1000000`) across `UART0` (`+0x12000` console), **`UART2` (`+0x12200` — live Dual-CPU bridge directly into Tier 1 `Msp430F2252Sim`!)**, `TWSI0`/`TWSI1` (`+0x11000`/`+0x11100` → virtual `PCA9555` `0x21`/`0x20` 17-LED decoders), `GPIO0`/`GPIO1` (`+0x18100`/`+0x18140` → Activity LED `GPIO 26`, Power Button `GPIO 40`), `Global Timers` (`+0x20300`), and `mvSata` (`+0xA0000`).
2. **Real `.tdf` Boot-Image Extractor & QEMU C Board Scaffold (`extract-boot-kit`):** Extracts `UBSW`, `VXIM`, `LXKI.uImage`, stripped `LXKI.zImage`, and `LXFS.jffs2` from any Drobo 5N/5N2/5D `.tdf`, and writes a ready-to-compile upstream QEMU C board scaffold (`drobo_armada_xp_board.c` registering `DEFINE_MACHINE("drobo-armada-xp", ...)`), `armada_xp_memory_map.json`, and `run_qemu_probe.sh`:
   ```bash
   # Live Dual-CPU Demo (Armada XP UART2 0xF1012200 <-> Real Tier 1 MSP430F2252 App_Immortal_v124!)
   python emulation/tier4_armada_xp.py demo-bridge

   # Extract U-Boot / VxWorks / Linux zImage / JFFS2 + QEMU C board scaffold from any 5N/5N2/5D .tdf:
   python emulation/tier4_armada_xp.py extract-boot-kit devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf --out-dir tier4_boot_kit
   ```

### What Still Remains for Booting Unmodified `vxWorks 6.8` End-to-End in Upstream QEMU
Booting Drobo's unmodified closed-source `U-Boot` + `vxWorks 6.8` SMP kernel + `runesa.vxe` inside `qemu-system-arm` still requires implementing full C models inside upstream QEMU for the remaining proprietary 2012 Marvell Armada XP silicon:
1. **Armada XP MBus Address Decoding & Full MPIC IRQ Routing (`0xD0020000`):** `vxWorks 6.8` configures dynamic MBus DRAM/PCIe/NAND windows and expects real MPIC per-CPU IRQ delivery + IPI signaling between Core 0 (`vxWorks`) and Cores 1–3 (`Linux`).
2. **Board-Specific Storage & DMA Silicon:**
   - **Drobo 5N/5N2:** Dual-OS AMP Core 0 ↔ Core 1–3 shared-memory `SHMQueue`, Marvell `mvSata` + Port Multiplier (`PMP`) DMA descriptor rings, `mvXor` hardware XOR engine, NOR flash `mtd`, and Apacer eUSB DOM.
   - **Drobo 5D:** `PLX USB3380` PCIe-to-USB3 gadget + Intel `DSL3510L` Thunderbolt + Apacer eUSB DOM.
3. **Why Virtual Drobo + Tiers 1–3 + Tier 4 Co-Emulation Still Deliver 10× Faster Value:**
   - Combining **Tier 1 (`MSP430F2252`/`F2272`) + Tier 2 (`qemu-arm` Linux) + Tier 3 (`Unicorn` `runesa.vxe` oracle) + Tier 4 (`ArmadaXpMmioBus` Dual-CPU bridge)** with our **Official-Dashboard-compatible Virtual Drobo (`5N`/`5N2`/`5D`/`B800fs`/`DroboShare`)** and **clean-room `OpenBeyondRAID v1` (`OBR1`)** gives owners immediate hardware-free recovery, live firmware verification, and modern software-defined storage without waiting months for upstream QEMU `mvSata`/`SHMQueue` C drivers!
