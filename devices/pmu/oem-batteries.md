# Drobo OEM Internal Battery Pack Reference (`devices/pmu/oem-batteries.md`)

Physical reference catalog of **genuine OEM internal Li-ion backup battery packs** pulled directly from Acbace25's Drobo units (**Drobo 5N**, **Drobo 5D**, **Drobo 5N2**, and **DroboPro / 8-bay class**).

> [!CAUTION]
> **WHY AGING OEM 18650 PACKS KILL DROBO MOTHERBOARDS (AND WHAT TO DO):**
> - Every OEM battery pack pictured below is now **9 to 13+ years old (`2013`–`2017`)**. Aged Li-ion cells develop high internal resistance (`ESR`) and/or open protection circuits, causing wall-power cutover voltage to collapse instantly.
> - **CRITICAL:** On stock Armada XP firmware (`5N`, `5N2`, `5D`, `5D3`), **simply unplugging a dead 18650 does NOT stop the PMU from bricking itself** — `App_v120`/`App_v122` still calls `writeInfoC` (`0xDD78`) on power-down with zero hardware `SVSCTL` brownout supervisor!
> - **The Permanent Safe Fix (Battery Removed):**
>   1. Install [**OpenDrobo Immortal PMU (`App_Immortal_v124`)**](armada-xp-msp430f2252/README.md) via our no-solder `.tdf` software update ([`5N`](../drobo-5n/pmu/README.md) · [`5N2`](../drobo-5n2/pmu/README.md) · [`5D`](../drobo-5d/pmu/README.md)) so the motherboard can **never** brick itself again, even with **no internal battery installed**.
>   2. Safely remove and recycle the aged Li-ion pack (eliminating swelling/fire risk inside a hot chassis!).
>   3. Use a standard **external AC UPS** (or clean Dashboard shutdown) to protect your BeyondRAID drives from sudden mid-write power loss.

---

## 1. Verified OEM Battery Pack Summary Table

| Pack Variant | Models Observed | Drobo P/N | Customer / Model P/N | Cell Chemistry & Model | Nominal Rating | Connector / Wiring | Observed Ship Dates |
|---|---|---|---|---|---|---|---|
| **Single-Cell 18650 (Early Rev — Panasonic)** | Drobo 5N, Drobo 5D *(Bumblebee / Shockwave)* | `668-00008-001` | `55-003234-01` (`Model: Bumblebee b`) | **Panasonic `CGR18650 CH`** (1S1P) | `3.6 V`, `2150 mAh` (`~7.7 Wh`) | 4-pin white JST-style (`Black`, `Black`, `Red`, `Green` — includes NTC thermistor) | `09/04/2013`, `08/04/2016` |
| **Single-Cell 18650 (Late Rev — Samsung SDI)** | Drobo 5N2, later 5N / 5D / 5D3 | `668-00008-001` / `668-00009-001` | `TDBT-SAM20Q-1S1P` | **Samsung SDI `INR18650-20Q`** (`1INR19/65`, 1S1P) | `3.6 V`, `2000 mAh`, `7.2 Wh` | 4-pin white JST-style (`Black`, `Black`, `Red`, `Green` — drop-in pin-compatible!) | `2017-02-11` |
| **3-Cell Parallel 18650 Pack (8-Bay Chassis)** | **Drobo B800fs** *(physically verified on `DroboPro MB V3.1` `CON5`!)* & DroboPro / B800i class | — | `55-002011-01` (`Rev. 01`, `Drobopro Rechargeable Battery`) | 3× Japanese Li-ion 18650 cells in parallel (**1S3P**), assembled in Taiwan at JM (Joules Miles) | `3.7 V`, `7500 mAh`, `27.75 Wh` | 2-wire `Red` / `Black` into 3-pin `CON5` header | `131202-0299` (`Dec 2013`), `140225-0077` (`Feb 2014`) |

---

## 2. OEM Pack Photos & Label Transcriptions

### A. Drobo 5N / 5D — `668-00008-001` (`Panasonic CGR18650 CH`, `2013` & `2016`)

Manufactured by **Joules Miles Co., Ltd** (`Model: Bumblebee b`, `Customer P/N: 55-003234-01`, `Drobo PN: 668-00008-001`, `3.6V`, `2150mAh`, `Panasonic CGR18650 CH`). Note that the exact same `Bumblebee b` pack was used across multi-year production runs (`2013` through at least `2016`) and shared between **Drobo 5D ("Bumblebee")** and **Drobo 5N ("Shockwave")**:

![OEM Drobo 668-00008-001 Panasonic CGR18650 CH 2150mAh pack shipped 09/04/2013](photos/battery_panasonic_cgr18650ch_2013.jpg)

![OEM Drobo 668-00008-001 Panasonic CGR18650 CH 2150mAh pack shipped 08/04/2016](photos/battery_panasonic_cgr18650ch_2016.jpg)

---

### B. Drobo 5N2 / Late 5-Bay — `668-00008-001 / 668-00009-001` (`Samsung SDI INR18650-20Q`, `2017`)

Manufactured by **Mega Cycle Tech. Limited** (`Model No.: TDBT-SAM20Q-1S1P`, `Drobo PN: 668-00008-001 / 668-00009-001`, `3.6V-2000mAh, 7.2WH (1INR19/65)`, `Cell: SAMSUNG SDI INR18650-20Q`, `2017-02-11`). Uses the exact same 4-pin (`Black`/`Black`/`Red`/`Green`) connector as the earlier Panasonic pack:

![OEM Drobo 668-00008-001 / 668-00009-001 Samsung SDI INR18650-20Q 2000mAh pack dated 2017-02-11](photos/battery_samsung_inr18650_20q_2017.jpg)

---

### C. DroboPro / 8-Bay — `55-002011-01 Rev. 01` (`7500 mAh / 27.75 Wh`, `2013`)

High-capacity 3-cell parallel (`1S3P`) pack (`P/N: 55-002011-01 Drobopro Rechargeable Battery`, `Rev. 01`, `3.7V, Li-ion, 7500mAh, 27.75Wh`, `Cell from Japan, Made In Taiwan at JM facility`, lot `131202-0299`, 2-wire `Red`/`Black` lead):

![OEM DroboPro 55-002011-01 Rev. 01 3.7V 7500mAh 27.75Wh 3-cell Li-ion pack](photos/battery_drobopro_55-002011-01_7500mah_2013.jpg)

---

## 3. Connector & Replacement Notes

- **5-Bay Armada XP 4-Pin Pack (`668-00008-001` / `668-00009-001`):**
  - Uses a 4-pin white plug (`Black` / `Black` / `Red` / `Green`). The extra wire is an **NTC thermistor** monitored by the `MSP430F2252` PMU ADC (`battTemp`, reported via UART2 `Td`/`Tc`/`Tp` and `showBattState`) to inhibit charging outside safe temperatures!
  - If you choose to rebuild a pack with a fresh high-drain 18650 cell (`Samsung 20Q/25R/30Q`, `Panasonic/Sanyo NCR18650GA`, etc.) instead of running battery-less + Immortal PMU + UPS, **always transfer the original protection PCB + NTC thermistor harness** and match the exact `3.6 V–3.7 V` (`4.20 V` max charge) Li-ion chemistry!
  - **NEVER** solder directly onto bare 18650 tabs without spot-welding — use a spot welder or pre-tabbed cell, and insulate thoroughly with Kapton tape + heat-shrink.
- **Safety Disposal:** Never throw swollen or dead Li-ion packs in household trash — tape the connector leads and drop them at a local Li-ion battery recycling point.

---

## Related Links
- [**PMU Families Overview (`devices/pmu/`)**](README.md)
- [**Armada XP `MSP430F2252` Family Hub (`5N` · `5N2` · `5D` · `5D3`)**](armada-xp-msp430f2252/README.md)
- [**Why Dead/Removed Batteries Brick Stock `MSP430F2252` PMUs**](../drobo-5n/pmu-battery-and-death-analysis.md)
- [**Drobo 5D Teardown & Battery Removal Photos**](../drobo-5d/teardown-guide.md)
- [**Drobo B800fs Teardown & `55-002011-01` Battery Removal Photos**](../drobo-b800fs/hardware-teardown/README.md)
