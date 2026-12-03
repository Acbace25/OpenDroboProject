# Drobo 5D ("Bumblebee") — Active & Live Recovery Verified!

5-Bay **Direct-Attached Storage (DAS)** unit (**USB 3.0 + dual Thunderbolt + underside mSATA Accelerator Cache slot**), owned by **Acbace25**.

---

## Current Status

- ✅ **Live Mixed-Size NTFS Recovery Verified (`FW 4.2.3`, `500 GB + 500 GB + 1 TB + 2 TB` + `250 GB` mSATA, SDR & DDR):**
  - Uncovered and implemented Zone 0 **`TI0Z-MA` (`AlignmentManager`, `"AM-ODS"` v2)** automatic LBA translation (`LBA 0+ -> +0s`, `LBA 34+ [MSR] -> +6s`, `LBA 32768+ [64 TiB NTFS] -> +8s` = `+4096 B`) **AND** live 4K-aligned **`LBA 8` (`0x1000`) `DIS`** discovery on the Drobo 5D mSATA Accelerator Cache SSD (`flags=0x02000000`, `padding_sectors=64`).
  - **3-HDD SDR (`ZIS seq=147`):** Confirmed mixed-size tiering live (`126 × Mirrored` on `LD #[1, 2]` + `6 × HStripe3` across `LD #[0, 1, 2]`), **`38 / 38` files (`3.88 GiB`) 100% SHA-256 match** across **all `4/4` runs** (`69.2–288.7 MiB/s`, `0` errors) using zero-dependency [`beyondraid/recovery/ntfs.py`](../../beyondraid/recovery/ntfs.py)!
  - **3-HDD DDR (`ZIS seq=693`):** Converted in-place to Dual Disk Redundancy (`135/135` active zones `Mirrored3` across `500 GB + 1 TB + 2 TB`), verified **`38 / 38` files (`3.88 GiB`) 100% SHA-256 match** across **ALL `7/7` runs** — healthy (`144.6 MiB/s`), all 3 single-disk drops (`154.9–343.3 MiB/s`), AND **all 3 double-disk failures** (ONLY `500 GB`, ONLY `1 TB`, or ONLY `2 TB` surviving, `0` errors)!
  - **4-HDD DDR + mSATA Cache (`ZIS seq=725`):** Added 4th `500 GB` HDD + `250 GB` mSATA SSD (`128 × Mirrored3` + **`7 × DRStripe4`** `P+Q` RDP `16 KiB` across `LD #[0, 1, 2, 4]`, `LD #3` mSATA cache), verified **`38 / 38` files (`3.88 GiB`) 100% SHA-256 match** across **ALL `11/11` runs** (`123.1–256.6 MiB/s`, `0` warnings)!
  - **5-HDD DDR + mSATA Cache + Live AC Power Cut & Bad-Sector Drive (`ZIS seq=760`):** Full 5-bay mixed-size (`500 GB × 3 + 1 TB + 2 TB` + `250 GB` mSATA, incl. 104,432-hr Hitachi `LD #5` with 1 pending/uncorrectable sector at `RN 2469` unallocated) — `128 × Mirrored3` + **`12 × DRStripe5` (`12 KiB` RDP)**! Verified **`38 / 38` files (`3.88 GiB`) 100% SHA-256 match** across **ALL `16/16` runs** (healthy + 5 single drops + **ALL 10 double-disk failures**, `79.1–334.9 MiB/s`, `0` warnings), AND proved the 5D's **14-year-old internal 18650 battery** kept the unit alive ~90 seconds after a live mid-copy AC pull (all 10 blue LEDs ON, all 5 bay LEDs RED) to flush DRAM/cache cleanly (`2/2` completed `.mp4`s `1.55 GiB` 100% SHA-256 intact, `0` BeyondRAID metadata corruption)!
- ✅ **Full Pre-Teardown & Post-Teardown Checklist:** See [**`devices/testing-tracker.md`**](../testing-tracker.md#2-drobo-5d-bumblebee--5-bay-das) for the exact remaining optional dumps before teardown (diagnostics export, controlled dirty-cache power-cut dump for Phase 2.5, optional 5-HDD `DRStripe5`) plus teardown DOM/PCB/UART plan.
- ✅ **Firmware Archive Organized & Verified (`3.2.2` – `4.2.3`):** All 6 official `.tdf` packages + 9 official release-note PDFs archived in [`firmware/`](firmware/README.md). All `6/6` pass [`tools/tdf_pack.py`](../../tools/tdf_pack.py) verification (`imageKey = 0x18812005`, zero RSA), and `4.1.3` & `4.2.3` are **100% byte-for-byte SHA-256 round-trip verified**.
- ✅ **Unstripped Symbols Extracted:** All **29,564 symbols** exported from `4.2.3` `vxWorks` ([`firmware/4.2.3/vxworks_symbols.json`](firmware/4.2.3/vxworks_symbols.json)), plus ROMFS-embedded `runesa.vxe` (`10,611` symbols at offset `0x00303278`) diffed against Drobo 5N `4.2.1`.
- ✅ **5D vs. 5N Hardware & Disk-Pack Compatibility Proven:** See [**`hardware-and-5n-comparison.md`**](hardware-and-5n-comparison.md) and [**`docs/beyondraid/cross-chassis-and-migration.md`**](../../docs/beyondraid/cross-chassis-and-migration.md).
- ⏳ **Next Milestones (Physical Unit):**
  1. High-resolution teardown & PCB photography (`photos/` — see checklist below).
  2. Internal eUSB DOM backup + serial UART header verification.
  3. 4-HDD mixed-size DDR (`500 GB + 500 GB + 1 TB + 2 TB` → `DRStripe4` `P+Q` RDP + mSATA cache) & optional HFS+ / multi-LUN 5D validation.

---

## Documentation Map

- [**Firmware Archive (`firmware/`)**](firmware/README.md) — All 6 verified `.tdf` packages (`3.2.2`–`4.2.3`), `UBBB`/`UBWH` U-Boot segments, `4.2.3` unstripped symbols, and 9 release-note PDFs.
- [**Hardware & 5N Comparison (`hardware-and-5n-comparison.md`)**](hardware-and-5n-comparison.md) — Exact differences vs. Drobo 5N (`PLX USB3380`, dual Thunderbolt, monolithic VxWorks + ROMFS `runesa.vxe`, `PMU_DiskTempDelta_5D`) and `DiskPackManager::understandLayout()` machine-code proof.

---

## Teardown & High-Resolution Photo Checklist (`photos/` — Planned)

High-resolution, sharp, well-lit photos (`1–3 MB` `.jpg`/`.webp` each, avoiding raw `20 MB` files) are **invaluable** for hardware preservation, component identification, and helping owners repair dead boards or locate UART/JTAG headers:

1. **Mainboard Top & Bottom (Full Overview)** — straight-down, even lighting so silkscreen labels (`JP*`, `J*`, `U*`, board rev) are readable.
2. **Primary Silicon Close-Ups** (readable laser markings on chip packages):
   - Marvell **Armada XP** SoC (and DRAM chips)
   - **PLX `USB3380`** PCIe-to-USB 3.0 target controller
   - **Intel Thunderbolt** controller IC + power/retimer ICs
   - **SPI Flash** (`SPANSION S25FL128` or equivalent) & **AT24C64 SEEPROM**
3. **Power & Debug Headers:**
   - **PMU microcontroller IC** area + Spy-Bi-Wire / JTAG pads *(verify exact laser markings — `5D 4.2.3` firmware contains `Pmu_DVT_Firmware`/`MSP430_PANIC`, but exact physical PMU IC part number & 5N compatibility are unconfirmed until teardown!)*
   - **UART0 serial header** (`JP3` / `J3` equivalent) and any unpopulated jumper pads
   - **Internal eUSB DOM** connector & module label, plus the **internal rechargeable backup battery**
4. **SATA Backplane & Front-Panel Board:**
   - Backplane PCB revision string (`Bumblebee & Shockwave BP V4.0`?) and **PCA9555** I²C expanders (`0x20`/`0x23`/`0x21`)
   - Underside **mSATA Accelerator Cache** bay
