# TI `MSP430F2252` Spy-Bi-Wire Dumper & OpenDrobo "Immortal PMU" Builder (`tools/msp430-pmu/`)

Zero-dependency Python 3 utilities for safely dumping, forensically analyzing, and building brownout-proof **"Immortal PMU"** firmware for the **TI `MSP430F2252`** PMU on **Drobo 5N, Drobo 5N2, and Drobo 5D** motherboards.

> **Related Hardware & Firmware Docs:**
> - [**OpenDrobo "Immortal PMU" 4-Layer Options & No-Solder `.tdf` Proof**](../../devices/drobo-5n/firmware/pmu/immortal-pmu.md) 🛡️
> - [**5N2 Hardware Recovery (`SBW` Pinout, Blue Jumper & Photos)**](../../devices/drobo-5n2/hardware-recovery/README.md) · [**5N Hardware Recovery**](../../devices/drobo-5n/hardware-recovery/README.md) · [**5D Hardware Recovery**](../../devices/drobo-5d/hardware-recovery/README.md)

---

## 1. `msp430_sbw_dump.py` — Strictly Read-Only Flash Dumper & Forensic Analyzer

1. **Strictly Read-Only Backup Before Flashing:** Dumps Info Flash (`0x1000`–`0x10FF`, including factory DCO calibration at `0x10F8`–`0x10FF`) and Main Flash (`0xC000`–`0xFFFF`) via TI UniFlash's `MSP430.dll` (`ctypes`).
2. **Instant Forensic Health Check:** Verifies Info D (App version), Info B (Failsafe header), Info C (`0x1040`–`0x107F` brownout abort check), Info A (`0x10F8`–`0x10FF` factory DCO calibration), App CRC-16 (`0xE7FE`), Failsafe CRC-16 (`0xFFDE`), and `validateAppCRC` (`0xF32C`).
3. **Windows 11 `MSP-FET430UIF` Driver Tip:** If UniFlash reports `No USB FET was found`, manually update the COM port driver from:
   `C:\ti\uniflash_9.7.2\deskdb\content\TICloudAgent\win\ccs_base\emulation\drivers\msp430\USB_CDC\msp430tools.inf` (`MSP-FET430UIF - CDC`).

```powershell
# Live strictly read-only dump (Blue Isolation Jumper REMOVED, 12 V brick plugged in):
python tools/msp430-pmu/msp430_sbw_dump.py --prefix 5D_board1 --out-dir dumps

# Offline forensic analysis of saved .bin files:
python tools/msp430-pmu/msp430_sbw_dump.py --analyze-only dumps/5D_board1_info.bin dumps/5D_board1_main.bin
```

---

## 2. `build_immortal_pmu.py` — Customizable Brownout-Proof "Immortal PMU" Builder

Generates user-configurable TI-TXT (for TI UniFlash) and 636-line Motorola S-Record (for `Pmu_DVT_Firmware`) images from stock `PMU_Full_v307a.txt` with recalculated App & Failsafe CRC-16s (and **never** emits Info A or Info C!):

```powershell
# Full Lockdown (Layer 1 + Layer 2: ZERO FCTL3 unlock anywhere in 16 KiB!) + Layer 3 Stay Off:
python tools/msp430-pmu/build_immortal_pmu.py --layer full-lockdown --power-on stay-off --version 122 --out-txt PMU_Immortal_Full_v122_StayOff.txt

# App-Only v123 (Layer 1 + Stay Off + S-Record compatible with stock Failsafe / future .tdf updater):
python tools/msp430-pmu/build_immortal_pmu.py --layer app-only --power-on stay-off --version 123 --out-txt PMU_Immortal_App_v123.txt --out-srec App_Immortal_v123.srec
```

Automated offline unit tests: `python -m unittest tools/test_immortal_pmu.py` (`3/3` PASS).
