# Drobo Hardware & Firmware Emulation Feasibility Study

Honest engineering assessment of how feasible it is to **emulate** Drobo hardware and firmware in software (for automated PMU regression testing, custom `.tdf` dry-runs, `runesa.vxe` algorithm verification, and long-term digital preservation) without risking physical motherboards.

---

## Summary Matrix — 4 Tiers of Drobo Emulation (+ Software-Defined Virtual Drobo)

| Tier | Target Subsystem | Best Tooling | Status | Engineering Effort | Immediate Value to OpenDroboProject |
|---|---|---|---|---|---|
| **Tier 1** | **TI `MSP430F2252` (Family A, 16 KiB) & `MSP430F2272` (Family B, 32 KiB) PMU Firmware** (ALL 10 modern Drobo models: `5N`/`5N2`/`5D`/`5D3`/`Mini` + `5C`/`Gen3`/`8D`/`B810n`/`B810i`) | Pure-Python MSP430 ISA + `FCTL`/`USCI_A0` ISR/`ADC10` + TI-TXT & Motorola S-Record simulator ([`emulation/msp430_sim.py`](../../emulation/msp430_sim.py)) | ✅ **IMPLEMENTED & VERIFIED (`7/7` tests PASS)** | **Done!** | Boots real `PMU_Full_v307a.txt` & `App_Immortal_v124` from reset vector `0xFFFE`, runs real CRC-16 (`0x76E9`), executes real `USCI_A0` RX/TX ISRs (`'V'` → `1.0.0x307C`, `'S'` → `s`), proves cold-AC `stay-off` vs `auto`, asserts **ZERO `FCTL3` flash unlocks**, reproduces real dead-board `0xF32C = 0x0000` bricks, AND auto-detects Family B `MSP430F2272` (`0x8000` flash + `1 KiB` SRAM)! |
| **Virtual Appliance** | **All 21 Drobo Models Software-Defined Virtual Drobo** (`5N`, `5N2`, `B810n`, `B800fs`, `FS`, `ProFS`, `8N`, `B820n`, `5D`, `5D3`, `5C`, `Mini`, `Gen3`, `Gen2`, `S`, `8D`, `B810i`, `B800i`, `B1200i`, `Pro`, **`DroboShare`**) + `OBR1` R/W Playground **AND** Strictly Read-Only Legacy BeyondRAID Dead-Chassis Auto-Detect + Desktop GUI + Auto-Hosted Web Dashboard | Pure-Python cross-platform appliance & Tkinter Desktop GUI ([`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py), [`emulation/virtual_drobo_gui.py`](../../emulation/virtual_drobo_gui.py), auto-built `.exe`/`.app`/Linux/Docker!) | ✅ **IMPLEMENTED & LIVE-VERIFIED (`test_virtual_drobo.py` + `test_vxworks_emu.py` PASS)** | **Done!** | **All 21 models use exact `DDService.exe` `0x004cf0e0`-verified 3-digit hex serial product IDs!** All 8 Official Dashboard LAN NAS models (`5N`, `5N2`, `B810n`, `B800fs`, `FS`, `ProFS`, `8N`, `B820n`) show up natively in unmodified Official Drobo Dashboard `3.5.0`, while all 21 models (including USB/TB DAS, iSCSI SAN, and DroboShare) work live in OpenDrobo Web Dashboard (`127.0.0.1:8085`), `droboshare_client.py`, & Android App! |
| **Tier 2** | **Drobo 5N / 5N2 Linux Userland** (`nasd`, Samba, Dropbear SSH, DroboApps from `rootfs.jffs2`) | Pure-Python JFFS2 auditor + turnkey `qemu-arm-static` Docker harness ([`emulation/tier2_rootfs_harness.py`](../../emulation/tier2_rootfs_harness.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_emulation_tiers.py` PASS)** | **Done!** | Parses 30 MiB `LXFS` (`rootfs.jffs2`) from any `5N`/`5N2` `.tdf` in `~40 ms`, verifies Zero Phone-Home `/etc/hosts`, `/etc/opendrobo-release`, and Boot Cylon scripts, and emits a ready-to-run `qemu-arm-static` Docker verification kit with `/bin/esa` mock stub! |
| **Tier 3** | **Individual `runesa.vxe` / `vxWorks` C++ Functions** (`understandLayout`, `InLabMode`, `CATLooku`, `ZoneTabl`) | **Unicorn Engine** ARM32 oracle + zero-dep ELF32 verifier ([`emulation/tier3_unicorn_oracle.py`](../../emulation/tier3_unicorn_oracle.py)) | ✅ **IMPLEMENTED & VERIFIED (`test_emulation_tiers.py` PASS)** | **Done!** | Parses real `11.2 MiB` ARM32 `runesa.vxe` ELFs (`10,464` symbols), verifies `understandLayout` & `InLabMode` prologues zero-dep, and executes unmodified ARM32 BeyondRAID machine code live when `pip install unicorn` is present! |
| **Tier 4** | **Full-System Multi-SoC Co-Emulation & GCC-Verified QEMU `9.2.0` 8-Driver C Suite** (`ArmadaXpMmioBus` + Dual-CPU `UART2 ↔ MSP430` Bridge + **8 Real QEMU `9.2.0` C Drivers**: `MBus` `+0x20080` dynamic remap, `MPIC`+`SHMQueue` Doorbell, `25 MHz` Timers, `TWSI`+`PCA9555`, Multi-SoC `GPIO/MPP/SAR/DDR3`, `mvXor` Hardware XOR, Block-Backed `mvSata` CRQB/ePRD/CRPB DMA, & `-M drobo-armada-xp` / `-M drobo-armada-385` / `-M drobo-kirkwood` + Turnkey `Dockerfile` + Live TCP `pmu_uart2_bridge.py`) | Pure-Python Armada XP MMIO Bus + real QEMU `9.2.0` 8-driver C suite ([`emulation/qemu/`](../../emulation/qemu/README.md)) + ([`emulation/tier4_armada_xp.py`](../../emulation/tier4_armada_xp.py)) | ✅ **DUAL-CPU BRIDGE + ALL 8 QEMU `9.2.0` C DRIVERS COMPILED & LIVE-EXECUTED (`gcc -Wall -Wextra -Werror`, `test_full_emulation_and_verifier.py` PASS)** | **Done for single-OS drivers!** *(Optional long-term: simultaneous Dual-OS AMP `VXI2`+`LXKI` `SHMQueue` boot in Docker QEMU)* | **All 8 C drivers compiled & live-executed in Linux GCC:** verified `+0x20080` `0xD0000000 → 0xF1000000` remap, real 32B `CRQB` → 16B `ePRD` → `BlockBackend` DMA → 8B `CRPB` → MPIC IRQ 55, `mvXor` EOC completion, and Multi-SoC `dev-id` (`0x7846`/`0x6820`/`0x6281`)! |

---

## 1. Tier 1 — `MSP430F2252` PMU Emulation (✅ IMPLEMENTED & VERIFIED!)

The `MSP430F2252` is a 16-bit RISC CPU with **27 core instructions**, `512 B` RAM (`0x0200`–`0x03FF`), `256 B` Info Flash (`0x1000`–`0x10FF`), and `16 KiB` Main Flash (`0xC000`–`0xFFFF`) (plus `MSP430F2272` Family B with `32 KiB` Flash & `1 KiB` SRAM). Our pure-Python, zero-dependency simulator ([`emulation/msp430_sim.py`](../../emulation/msp430_sim.py), tested in [`tools/test_msp430_sim.py`](../../tools/test_msp430_sim.py)) models the full MSP430 ISA (including constant generators `R2`/`R3`, MSP430 `PC`-source extension-word timing per TI SLAU144J, and `USCI_A0` RX `0xFFEE` / TX `0xFFEC` interrupt vectors) plus `WDTCTL`, `FCTL1`–`FCTL3` flash-unlock spy, `USCI_A0` UART2, `ADC10`, `TimerA`/`TimerB`, and `P1`–`P4` GPIO:

```bash
# Verify Stock App_v122 (boots -> CRC 0x76E9 OK -> auto-boots on frozen Info C -> 2 FCTL3 unlocks!)
python emulation/msp430_sim.py --image devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt

# Verify Immortal PMU v124 stay-off (boots -> CRC OK -> STAYS OFF -> live UART 'V' = 1.0.0x307C -> ZERO FCTL3 unlocks!)
python emulation/msp430_sim.py --immortal --power-on stay-off

# Run all 7 automated PMU regression & brick-reproduction tests (including dead-board 0xF32C = 0x0000 & Family B F2272!)
python -m unittest tools/test_msp430_sim.py -v
```

### Software-Defined Virtual Drobo Appliance (`emulation/virtual_drobo.py`) — ✅ ALL 21 MODELS LIVE-VERIFIED!

Building directly on Tier 1 (`msp430_sim.py`) and `OpenBeyondRAID v1` (`beyondraid/open_beyondraid/`), [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py) (tested end-to-end in [`tools/test_virtual_drobo.py`](../../tools/test_virtual_drobo.py) & [`emulation/all_drobos_disk_experiments.py`](../../emulation/all_drobos_disk_experiments.py)) launches a cross-platform Virtual Drobo across all 21 models speaking real `DRINASD\0` (TCP `5000`), `DRINETTM` `<TMCmd>` (TCP `5001`), `UDP 5002` discovery, native SCSI Mode Page `0x3A` + RFC 3720 iSCSI (`TCP 3260`), and optional Read/Write NBD (`--nbd-port 10810`). See [**Running `OpenBeyondRAID v1` & Virtual Drobo on Modern NAS Platforms & PCs**](../guides/openbeyondraid-nas-and-appliance.md) for usage and PyInstaller `.exe`/`.app`/Linux packaging instructions.

---

## 2. Tier 2 — Drobo 5N / 5N2 Linux Userland (`qemu-arm-static`)

On Dual-OS Drobo NAS models (`5N`, `5N2`, `B810n`), Cores 1–3 run standard **ARMv7 little-endian Linux (`3.2.96`)** out of `rootfs.jffs2`:
- Unpacking `rootfs.jffs2` (`jefferson` / `jffs2dump`) and running `/bin/sh`, `dropbear`, `smbd`, or `/etc/init.d/rcS` helpers under **`qemu-arm-static`** on a Linux host works out of the box.
- Only calls to `/dev/drobo*` (`SHMQueue` IPC to Core 0 VxWorks) require a small `LD_PRELOAD` or mock device stub to emulate `esa vxcmd` / `nasd` responses.
- **Best use case:** Automated CI testing of custom firmware `v3`/`v4` Linux rootfs changes (boot light-show scripts, UPS ping watchdog, Samba config, Dropbear keys) before building `.tdf` files!

---

## 3. Tier 3 — ARM32 Function Emulation (`Unicorn Engine`)

When reverse-engineering complex BeyondRAID routines (such as `DiskPackManager::understandLayout`, `XOR2DWindow` RDP recovery, `WriteRMMD`, or `BFC-rmrh` mSATA cache logic), we do **not** need to boot all of VxWorks:
- **Unicorn Engine** (QEMU's CPU core extracted as a Python library) can load our unpacked `runesa.vxe` ELF directly into flat virtual memory, set `R0`–`R3` + `SP`, and run a single function (e.g., `DiskPackManager::understandLayout` or a parity solver) instruction-by-instruction!
- **Zero peripheral modeling needed** — only stub `malloc`/`free`/`printf` hooks if the target function calls them.

---

## 4. Tier 4 — Full-System Armada XP (`MV78460`) Prototype & What Still Remains for Unmodified `vxWorks 6.8`

### What We Just Built & Verified (`emulation/qemu/` + `emulation/tier4_armada_xp.py` + `emulation/vxworks_emu.py`)
We now have **both** a pure-Python **Tier 4 Prototype, Dual-CPU Co-Emulation Framework & VxWorks 6.8 Shell** ([`emulation/tier4_armada_xp.py`](../../emulation/tier4_armada_xp.py), [`emulation/vxworks_emu.py`](../../emulation/vxworks_emu.py)) **AND** a complete, modular **QEMU `9.2.0` C Driver Suite** ([`emulation/qemu/`](../../emulation/qemu/README.md)) built directly from reverse-engineering Drobo 5N `4.2.1` `VXI2` (`27,921` symbols, `sysHwInit @ 0x01069f70`, full guide in [`docs/emulation/vxworks-and-tier4-guide.md`](../emulation/vxworks-and-tier4-guide.md), verified in [`tools/test_tier4_armada_xp.py`](../../tools/test_tier4_armada_xp.py) & [`tools/test_vxworks_emu.py`](../../tools/test_vxworks_emu.py)):
1. **Complete 8-Driver GCC-Verified QEMU `9.2.0` Multi-SoC Suite (`emulation/qemu/hw/arm/`):**
   - [`armada_xp_mbus.c`](../../emulation/qemu/hw/arm/armada_xp_mbus.c) — Dynamic `+0x20080` Internal Register Base Address remapping (`0xD0000000 ↔ 0xF1000000`)
   - [`armada_xp_mpic.c`](../../emulation/qemu/hw/arm/armada_xp_mpic.c) — Main MPIC (`0xD0020A00`, 116 IRQs) + Per-CPU MPIC (`0xD0021800`) + `SHMQueue` Doorbell (`0xD0021878`/`0xD002187C`)
   - [`armada_xp_timers.c`](../../emulation/qemu/hw/arm/armada_xp_timers.c) — `25 MHz` Global (`0xD0020300`) & Local (`0xD0021040`) `ptimer` blocks
   - [`armada_xp_twsi.c`](../../emulation/qemu/hw/arm/armada_xp_twsi.c) — Marvell TWSI0/1 I²C + Virtual `PCA9555` (`0x21`/`0x20`) 17-LED state machines
   - [`armada_xp_gpio_soc.c`](../../emulation/qemu/hw/arm/armada_xp_gpio_soc.c) — MPP, GPIO0/1 (`0xD0018100`/`0xD0018140`, GPIO 40 power button), SAR/Clock/Multi-SoC `dev-id` (`0x7846` Armada XP / `0x6820` Armada 385 / `0x6281` Kirkwood), DDR3 (`0xD0001400`), CPU Fabric (`0xD0020200`)
   - [`armada_xp_mvxor.c`](../../emulation/qemu/hw/arm/armada_xp_mvxor.c) — Marvell hardware XOR DMA engine (`+0x60800/+0x60900`) with EOC interrupt completion
   - [`armada_xp_mvsata.c`](../../emulation/qemu/hw/arm/armada_xp_mvsata.c) — Block-backed Marvell `mvSata` (`0xD00A0000`) implementing Ghidra-decompiled 32B `CRQB` (`pmPort 0..4`, `cTag`) → 16B `ePRD` → QEMU `BlockBackend` DMA → 8B `CRPB` → MPIC IRQ 55
   - [`drobo_armada_xp.c`](../../emulation/qemu/hw/arm/drobo_armada_xp.c) — Registers 3 machines (`-M drobo-armada-xp`, `-M drobo-armada-385`, `-M drobo-kirkwood`) wiring all 7 peripheral drivers + 16550A `UART0`/`UART2` + `arm_load_kernel()`
   - [`Dockerfile`](../../emulation/qemu/Dockerfile) + [`pmu_uart2_bridge.py`](../../emulation/qemu/pmu_uart2_bridge.py) — Turnkey Debian Bookworm QEMU `v9.2.0` builder + live TCP `127.0.0.1:4302` bridge wiring QEMU `UART2` directly into Tier 1 `Msp430F2252Sim` (`App_Immortal_v124`).
2. **Verified Pure-Python Marvell Armada XP (`MV78460`) MMIO Bus (`ArmadaXpMmioBus`):** Models dynamic `+0x20080` `0xD0000000 ↔ 0xF1000000` remapping across `UART0`, live Dual-CPU `UART2 ↔ MSP430F2252`, `TWSI0/1` `PCA9555` 17-LED decoders, `GPIO0/1`, `MPIC`+Doorbell, `Global Timers`, `mvXor`, and `mvSata`.
3. **Real `.tdf` Boot-Image Extractor (`extract-boot-kit`):** Extracts `UBSW`, `VXI2`/`VXIM`, `LXKI.uImage`, stripped `LXKI.zImage`, and `LXFS.jffs2` from any Drobo 5N/5N2/5D `.tdf`:
   ```bash
   # Live Dual-CPU Demo (Armada XP UART2 0xF1012200 <-> Real Tier 1 MSP430F2252 App_Immortal_v124!)
   python emulation/tier4_armada_xp.py demo-bridge

   # Build real qemu-system-arm with -M drobo-armada-xp / -M drobo-armada-385 / -M drobo-kirkwood via Docker:
   docker build -t opendrobo-qemu-armada-xp emulation/qemu/

   # Extract U-Boot / VxWorks / Linux zImage / JFFS2 from any 5N/5N2/5D .tdf:
   python emulation/tier4_armada_xp.py extract-boot-kit devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf --out-dir tier4_boot_kit
   ```

### What Still Remains for Simultaneous Dual-OS AMP Boot in QEMU (Optional Long-Term)
With all **8 core Multi-SoC drivers (`MBus`, `MPIC`, `Timers`, `TWSI`, `GPIO/SoC`, `mvXor`, Block-Backed `mvSata` CRQB/ePRD/CRPB DMA, & 3 QEMU Machines)** now implemented and GCC-verified in [`emulation/qemu/hw/arm/`](../../emulation/qemu/README.md), the only remaining optional work for live unmodified Dual-OS boot is:
1. **Dual-OS AMP Core 0 (`vxWorks`) ↔ Core 1–3 (`Linux`) `SHMQueue` Shared-Memory Bring-Up**: Booting both `VXI2` and `LXKI.zImage` simultaneously inside the built Docker QEMU image with iterative `SHMQueue` ring-buffer handoff across the `0xD0021878`/`0xD002187C` MPIC doorbell.
2. **Board-Specific DAS/Flash Peripherals**: Parallel/SPI NOR flash `mtd`, Apacer eUSB DOM, and (`5D`/`5D3`/`8D`) `PLX USB3380` PCIe-to-USB3 gadget + Intel `DSL3510L` Thunderbolt.
3. **Why Virtual Drobo + Tiers 1–3 + Tier 4 Co-Emulation Already Deliver Full Practical Value:**
   - Combining **Tier 1 (`MSP430F2252`/`F2272`) + Tier 2 (`qemu-arm` Linux) + Tier 3 (`Unicorn` `runesa.vxe` oracle) + Tier 4 (`ArmadaXpMmioBus` Dual-CPU bridge + `emulation/qemu/`)** with our **Official-Dashboard-compatible Virtual Drobo (all 21 models)** and **clean-room `OpenBeyondRAID v1` (`OBR1`)** gives owners immediate hardware-free recovery, live firmware verification, and modern software-defined storage right now!
