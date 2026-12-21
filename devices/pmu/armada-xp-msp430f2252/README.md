# Armada XP `TI MSP430F2252` PMU Family (`Drobo 5N` · `Drobo 5N2` · `Drobo 5D` · `Drobo 5D3`)

Unified hardware, forensic, and recovery hub for the **Texas Instruments `MSP430F2252` (`U30`, 38-pin TSSOP)** Power Management Unit shared across Drobo's Marvell Armada XP family.

> [!IMPORTANT]
> **100.000% Unified Silicon & Firmware Proven Across 3 Physical Models (`5N`, `5N2`, `5D`):**
> - Extracting all `636` S-Records of `Pmu_DVT_Firmware` from **Drobo 5N `4.2.1`**, **Drobo 5N2 `4.2.2` / `4.3.1`**, and **Drobo 5D `4.2.3`** confirms **`0` byte differences (`100.000%` identical)** against [`PMU_Full_v307a.txt`](../../drobo-5n/firmware/pmu/PMU_Full_v307a.txt)!
> - Physical continuity probing across **Drobo 5N**, **Drobo 5N2**, and **Drobo 5D** motherboards confirms the **exact same `U30` `MSP430F2252` chip**, **exact same 1×4 unpopulated Spy-Bi-Wire (`SBW`) header**, and **exact same adjacent 2-pin Blue Isolation Jumper**!
> - *(Correction: The unpopulated 14-pin `J18` header is Marvell Armada XP JTAG, NOT MSP430!)*

---

## 1. Shared Hardware Interface (`5N` / `5N2` / `5D`)

### 1×4 Spy-Bi-Wire (`SBW`) Header (`J11` — Along Board Edge Beside `J6`, Starting at Square Pad)

| Pad | Position / Shape | Signal | Direct Continuity to `U30` (`MSP430F2252`) | `TI MSP-FET430UIF` Socket Pin (Notch UP, Pins 1/2 Right) |
|---:|---|---|---|---:|
| **Pad 1** | **Square pad** (outer edge) | **`VCC` (`+2.97 V`)** | `U30` **Pin 2** (`DVCC`) | **Pin 4** (`VCC_TARGET` — leave Pin 2 `VCC_TOOL` EMPTY!) |
| **Pad 2** | Round pad | **`SBWTCK`** (`TEST`) | `U30` **Pin 1** (`TEST/SBWTCK`) | **Pin 7** (`TCK`) |
| **Pad 3** | Round pad | **`SBWTDIO`** (`RST/NMI`) | `U30` **Pin 7** (`RST/NMI/SBWTDIO`) | **Pin 1** (`TDO/TDI`) |
| **Pad 4** | Round pad (toward `J6`) | **`GND`** | `U30` **Pins 4 & 15** (`DVSS`/`AVSS`) | **Pin 9** (`GND`) |

- **Adjacent 2-Pin Blue Isolation Jumper (`J13`):** **MUST BE REMOVED** for Spy-Bi-Wire communication (otherwise `RST/SBWTDIO` is clamped to `0.01 V` and returns `err=5`). Removing `J13` raises `RST/SBWTDIO` cleanly to `+2.88 V`! *(Silkscreen designators `J11`/`J13` independently confirmed by [`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N).)*
- **Drobo 5N (`4.2.1`) · Drobo 5N2 (`4.2.2`) · Drobo 5D (`4.2.3`):** ✅ **ALL 3 MODELS LIVE-VERIFIED** with **OpenDrobo Immortal PMU (`App_Immortal_v124`)** via standard Drobo Dashboard `.tdf` updates (`2026-12-07` — ~5 minutes reboot to Dashboard, ZERO soldering for already-working Drobos!):
  - [5N `.tdf` Guide](../../drobo-5n/pmu/README.md) · [5N2 `.tdf` Guide](../../drobo-5n2/pmu/README.md) · [5D `.tdf` Guide](../../drobo-5d/pmu/README.md)
- **Full Wiring Photos & Windows 11 `msp430tools.inf` Driver Guide:** See [`devices/drobo-5n2/hardware-recovery/README.md`](../../drobo-5n2/hardware-recovery/README.md).

---

## 2. 5-for-5 Independent Multi-Lab Forensic Proof (`5N2 #1`, `5N #1`, `5D #1`, `5N2 #2` + Community `xsrf/Drobo5N` Unit 1!)

Dumping **five completely independent bricked motherboards across two separate hardware labs** (`Acbace25` ×4 + **[`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N)** ×1) strictly read-only BEFORE erasing proved the **EXACT SAME failure signature 5 out of 5 times (`100%`) across all three Drobo models**:

| Bricked Board | Original App | `Info C` (`0x1040`) Brownout Abort | `0xF32C` (`validateAppCRC`) | Other `1 → 0` Corruptions in Failsafe | Live Revival & Immortal PMU Result |
|---|---|---|---|---|---|
| **Drobo 5N2 #1** (`DRA171802300677`) | `App_v120` (intact) | **2 / 64 B** (`00 E0 FF...`) | **`00 00`** (was `B2 90`) | None (`0/6,110` diffs vs `5N #1` & `5N2 #2`!) | ✅ **Revived + Live `4.2.2` Immortal PMU `v124`!** ([photos](../../drobo-5n2/hardware-recovery/README.md)) |
| **Drobo 5N #1** (`DRA165101A00178`) | `App_v120` (intact) | **14 / 64 B** (`02 51 ... 00 00 FF...`) | **`00 00`** (was `B2 90`) | None (restores exact `0xEB52`!) | ✅ **Revived + Live `4.2.1` Immortal PMU `v124`!** ([photos](../../drobo-5n/hardware-recovery/README.md)) |
| **Drobo 5D #1** (`DRB163401701003`) | `App_v122` (`0` diffs!) | **4 / 64 B** (`02 01 14 C4 FF...`) | **`00 00`** (was `B2 90`) | `0xF39E` (`82 4F→00 00`), `0xED10` (`1D→0D`) | ✅ **Revived Hands-Free + Live `4.2.3` Immortal PMU `v124`!** ([photos](../../drobo-5d/hardware-recovery/README.md)) |
| **Drobo 5N2 #2** (`DRA171402300425`, PCB `200-00067-001`) | `App_v120` (intact) | **2 / 64 B** (`00 40 FF...`) | **`00 00`** (was `B2 90`) | None (**`0 / 6,110` diffs** vs `5N #1` & `5N2 #1`!) | ✅ **Revived Hands-Free + Auto-Patched by 5N2 DOM + Manual `.tdf` Verified!** ([photos](../../drobo-5n2/hardware-recovery/README.md)) |
| **Drobo 5N (`xsrf` Unit 1)** *(credit: [`github.com/xsrf/Drobo5N`](https://github.com/xsrf/Drobo5N))* | `App_v120` (`0xB003 OK`) | **28 / 64 B** (`00 E0 0A FA...`, `magic@0x107E=0xFFFF`) | **`00 00`** (was `B2 90`) | `0xED10` (`1D→19` — same byte as `5D #1`!), `0xEF10` (`3E→08`), `0xFF00` (`06→00`) *(only 5 bytes differ vs `xsrf` Working Unit 2 `0xEB52 OK`!)* | ✅ **Revived via Unit 2 dump + VxWorks `v122` self-update + `Q2` SATA rail repair!** |

- **Newly Discovered `Info C` Live Counters (Credit: `xsrf/Drobo5N`):** Comparing repeated live dumps of healthy Unit 2 & revived Unit 1 proved two big-endian `uint16` counters inside `Info C` (`0x1040`–`0x107F`, tail magic `D3 6C` at `0x107E`–`0x107F`): **`0x105A`–`0x105B`** increments on every **system boot-up**, and **`0x1064`–`0x1065`** increments on every **PMU start/reset** — now decoded automatically by [`tools/msp430-pmu/msp430_sbw_dump.py`](../../../tools/msp430-pmu/msp430_sbw_dump.py)!

> [!TIP]
> **Bonus Discovery (`2026-12-08` — Pre-Patched DOM "Immortal PMU Magic Key"):**
> When our freshly revived **Drobo 5N2 #2** (`PMU_Full_v307a.txt`, `App_v122`) booted with the eUSB DOM borrowed from **Drobo 5N2 #1** (which already held our patched `4.2.2` `vxWorks`), `vxWorks` **automatically detected `v122 < v123`, upgraded `5N2 #2`'s MSP430 PMU to `App_Immortal_v124` within ~10 seconds, and rebooted cleanly into Drobo Dashboard!** One pre-patched eUSB DOM can therefore auto-immunize multiple sister boards of the same model on first boot!

Plus **live observed self-re-corruption** on `5N2 #1`: power-cycling without a charged 18650 battery caused stock `App_v122` to abort `writeInfoC` at byte `52/64` and spray `7` fresh `1→0` corruptions into `Failsafe_v3` (`0xF12C`, `0xF58A`, `0xF788`, `0xFB02` CRC table)!

---

## 3. Recovery & Immortal PMU Guides for This Family

- 🛡️ [**OpenDrobo "Immortal PMU" 4-Layer Firmware & Customizable Builder (`immortal-pmu.md`)**](immortal-pmu.md) — Make your `MSP430F2252` permanently unbrickable even with the 18650 battery removed!
- 💿 [**No-Solder Stock `.tdf` Software Updater (`tdf-software-updater.md`)**](tdf-software-updater.md) — Patch known-good stock **`5N 4.2.1`**, **`5N2 4.2.2`**, and **`5D 4.2.3`** `.tdf` files so already-working Drobos can install Layer 1 (`App_Immortal_v124`) via official Drobo Dashboard!
- 🔧 [**Hands-Free Countdown Spy-Bi-Wire Flasher (`tools/msp430-pmu/msp430_sbw_flash.py`)**](../../../tools/msp430-pmu/README.md) — Built-in 10-second audible countdown + automatic `AUTOMATIC_IF`/`SPYBIWIRE_IF` speed cycling + strict Info A protection + full read-back verification (ideal when holding probes on `U30` with both hands!).
- 🔋 [**OEM Internal Battery Pack Catalog (`../oem-batteries.md`)**](../oem-batteries.md) — Exact photos & part numbers for genuine 5N/5D/5N2 (`668-00008-001` Panasonic `CGR18650 CH` & Samsung `INR18650-20Q`) and DroboPro (`55-002011-01` `7500 mAh`) packs!
- 📚 **Deep-Dive References:**
  - [Full `App_v122` + `Failsafe_v3` Disassembly & Death Analysis](../../drobo-5n/pmu-battery-and-death-analysis.md)
  - [Stock `PMU_Full_v307a.txt` Archive](../../drobo-5n/firmware/pmu/README.md)
  - [MSP430 UART2 ASCII Protocol (`38400 8N1`)](../../drobo-5n/pmu-msp430-protocol.md)
  - Per-device hardware recovery pages: [Drobo 5N](../../drobo-5n/hardware-recovery/README.md) · [Drobo 5N2](../../drobo-5n2/hardware-recovery/README.md) · [Drobo 5D](../../drobo-5d/hardware-recovery/README.md)
