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
- ✅ **Complete Physical Teardown, Battery Removal, Silicon Map & `982 MiB` Internal eUSB DOM Backup Completed (December 2026):**
  - Full 15-step photo-illustrated disassembly & reassembly guide + 6 high-resolution motherboard silicon close-ups (**34 optimized EXIF-stripped photos**) in [**`teardown-guide.md`**](teardown-guide.md).
  - **Physically verified key silicon directly from macro PCB inspection:**
    - **PMU MCU (`U30`):** **Texas Instruments `MSP430F2252`** (`M430F2252`, 38-pin TSSOP) + `U34` `LVC244A` octal buffer — physically confirms `MSP430F22xx` family match with `PMU_Full_v307a.srec`!
    - **Mainboard PCB:** `drobo 200-00038-005` (`00-00038-005R3`, date code `1623`), **`1 GB` DDR3-1333** (`4 × SK Hynix H5TQ2G63FFR-H9C`), **PLX `USB3380`** (`U50`), removable **Intel `DSL3510L`** Thunderbolt daughterboard (`drobo 100-00052-003 Rev 1.0`), underside **IDT `9DB403DGLF`** PCIe clock buffer (`U39`), and shared **`Bumblebee & Shockwave BP V4.0`** SATA backplane!
    - **Internal eUSB DOM (`J4`, 2mm-pitch 2×5 USB 2.0 header):** **Apacer `AP-UM001GR31CG-2MSNRT`** (`USB ID 1005:b155`, **`982.00 MiB` unencrypted FAT16**) — fully backed up & analyzed in [**`dom/README.md`**](dom/README.md), including the **live 46-second 18650 battery `tHibernate` crashlog (`crashlog-20261202-2132`)** proving `bspScuttle` cuts HDD power in 1 s and writes DRAM to `/bd0` while the 14-year-old 18650 holds **`4.214 V → 3.929 V`**!
  - **Drobo 5D Custom `.tdf` Firmware is NOW UNLOCKED safely** thanks to the verified physical eUSB DOM backup!
- ✅ **Full Hardware & Testing Tracker:** See [**`devices/testing-tracker.md`**](../testing-tracker.md#2-drobo-5d-bumblebee--5-bay-das) for every verified dump, teardown milestone, and next targets.
- ✅ **Firmware Archive Organized & Verified (`3.2.2` – `4.2.3`):** All 6 official `.tdf` packages + 9 official release-note PDFs archived in [`firmware/`](firmware/README.md). All `6/6` pass [`tools/tdf_pack.py`](../../tools/tdf_pack.py) verification (`imageKey = 0x18812005`, zero RSA), and `4.1.3` & `4.2.3` are **100% byte-for-byte SHA-256 round-trip verified**.
- ✅ **Unstripped Symbols Extracted:** All **29,564 symbols** exported from `4.2.3` `vxWorks` ([`firmware/4.2.3/vxworks_symbols.json`](firmware/4.2.3/vxworks_symbols.json)), plus ROMFS-embedded `runesa.vxe` (`10,611` symbols at offset `0x00303278`) diffed against Drobo 5N `4.2.1`.
- ✅ **5D vs. 5N Hardware & Disk-Pack Compatibility Proven:** See [**`hardware-and-5n-comparison.md`**](hardware-and-5n-comparison.md) and [**`docs/beyondraid/cross-chassis-and-migration.md`**](../../docs/beyondraid/cross-chassis-and-migration.md).
- ⏳ **Next Milestones (Physical Unit):**
  1. **Drobo 5D Custom `.tdf` Firmware (`v1`)** — now safely unlocked with physical DOM backup! (Standalone boot Cylon / front-panel LED control & zero-cloud hardening on `4.2.3`).
  2. Optional UART0 serial console header pinout verification (`J11` / mainboard header) & boot log capture.
  3. Optional `HFS+` / multi-LUN (older FW) 5D pack dumps if needed.

---

## Documentation Map

- [**Photo-Illustrated Teardown, Battery Removal & Silicon Guide (`teardown-guide.md`)**](teardown-guide.md) — Step-by-step 15-stage disassembly, safe 18650 battery removal, eUSB DOM extraction, full verified IC table (`MSP430F2252`, `PLX USB3380`, `Intel DSL3510L`, `1 GB` SK Hynix DDR3, `BP V4.0`), and 34 curated photos (`photos/`).
- [**Internal eUSB DOM Backup & Live 18650 Hibernation Analysis (`dom/README.md`)**](dom/README.md) — Complete `982 MiB` Apacer FAT16 DOM layout (`vxWorks`, `hdr`, `hibHdr`, `Crashlogs/`), 5D vs. 5N comparison, safe USB cloning guide, and live `tHibernate` `4.214 V → 3.929 V` power-cut trace.
- [**Firmware Archive (`firmware/`)**](firmware/README.md) — All 6 verified `.tdf` packages (`3.2.2`–`4.2.3`), `UBBB`/`UBWH` U-Boot segments, `4.2.3` unstripped symbols, and 9 release-note PDFs.
- [**Hardware & 5N Comparison (`hardware-and-5n-comparison.md`)**](hardware-and-5n-comparison.md) — Exact differences vs. Drobo 5N (`PLX USB3380`, dual Thunderbolt, monolithic VxWorks + ROMFS `runesa.vxe`, `PMU_DiskTempDelta_5D`) and `DiskPackManager::understandLayout()` machine-code proof.
