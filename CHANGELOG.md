# Changelog

All notable releases of **OpenDroboProject (`Acbace25/OpenDroboProject`)** are documented here.

---

## `v1.2` — Live Drobo 5D (`NTFS` + `TI0Z-MA`) Recovery & Desktop GUI, 17-Model Matrix, MSP430 Battery-Death Proof, Dashboard 104-`<CmdID>` Catalog & Dedicated Drobo 5N LED Show Suite

### Highlights & New Capabilities
1. **Live Mixed-Size Drobo 5D Recovery (`NTFS` + `TI0Z-MA`) & Zero-Dependency Desktop GUI (`beyondraid/recovery/`):**
   - Built a native, read-only **`NTFS` filesystem reader** (`beyondraid/recovery/ntfs.py`) supporting Drobo's `64 TiB` thin LUNs (`4–128 KiB` clusters, `$ATTRIBUTE_LIST`, non-resident runs, sparse/compressed handling) and discovered/implemented **Drobo `TI0Z-MA` (+8-sector / `4 KiB` alignment) cluster-offset translation** on DAS (`0/34`) packs!
   - **100% SHA-256 hardware-verified** on a live mixed-size **Drobo 5D (`4.2.3`)** pack (`500 GB + 1 TB + 2 TB`, `0/34` DAS, `64 TiB` `NTFS`) in **BOTH** **SDR** (`126 × Mirrored` + `6 × HStripe3`, `4/4` runs) **AND** **DDR** (`135/135 × Mirrored3`, `ZIS seq=693`, **all `7/7` runs** including all 3 double-disk failures with only 1 surviving drive — `38/38` files, `3.88 GiB`, `145–343 MiB/s`, zero errors!).
   - Added a built-in zero-dependency **`tkinter` Desktop Recovery GUI** (`python -m beyondraid.recovery gui` — `beyondraid/recovery/gui.py`) to load `.img` clones or dump folders, browse `ext4` and `NTFS` trees visually, toggle simulated failed drives, verify SHA-256 digests, and recover files/volumes straight to local disk.
   - Archived all 6 official **Drobo 5D** firmware releases (`3.2.2`–`4.2.3`, `UBBB`/`UBWH` U-Boot binaries, unpacked `4.1.3`/`4.2.3` `vxWorks`, `29,564` symbols, and 9 release-note PDFs) plus full `5D vs 5N` hardware/firmware comparison ([`devices/drobo-5d/`](devices/drobo-5d/README.md)).

2. **FIRST LIVE-HARDWARE VERIFIED Custom Drobo 5N `.tdf` Firmware (`v1` + `v2` + `v3 Hardened`), Community Modding Guide & OpenDrobo Dashboards ([`devices/drobo-5n/custom-firmware/`](devices/drobo-5n/custom-firmware/README.md), [`dashboard/`](dashboard/README.md)):**
   - **100% Compatible Side-by-Side with Official Drobo Dashboard:** All custom firmware builds (`v1`/`v2`/`v3`) and the OpenDrobo Web Dashboard preserve stock LAN/SCSI protocols and run cleanly alongside official Drobo Dashboard!
   - **WORLD FIRST LIVE FLASH (`v1`):** Built, signed (`imageKey = 0x18812005`), and **flashed [`custom_5n_421_esacommand.tdf`](devices/drobo-5n/custom-firmware/v1/README.md) onto a live physical Drobo 5N (`4.2.1`) via standard Drobo Dashboard manual update** — unlocking all **276 built-in `runesa.vxe` VxWorks commands** via a **1-byte** `0x1A` → `0xEA` patch (`HAManager::systemOperation` @ `0x1255C3`)!
   - **LIVE-HARDWARE VERIFIED Custom Firmware `v2` ([`custom_5n_421_v2_leds_ssh.tdf`](devices/drobo-5n/custom-firmware/v2/README.md)):** Flashed live via Drobo Dashboard onto the physical Drobo 5N (`4.2.1`), adding **ALL 17 front-panel LEDs over LAN** (5 Drive Bays + 17th Data Activity LED `⇌` (`GPIO 26`) via 34-byte `VXI2` patch, also verified on `5D 4.2.3`!), **persistent Linux Admin SSH (Dropbear `v2018.76` on TCP 22)** via pure-Python JFFS2 append in `EB #239`, and **`/usr/local/bin/vxsh`** interactive CPU 0 console bridge!
   - **NEW Custom Firmware `v3` Hardened ([`custom_5n_421_v3_hardened.tdf`](devices/drobo-5n/custom-firmware/v3/README.md)) & [`MODDING-GUIDE.md`](devices/drobo-5n/custom-firmware/MODDING-GUIDE.md):** Builds on live-verified `v2` (`4.2.1` base ONLY — pulled/bad `4.3.0`/`4.3.1` permanently blocked!) to add: (a) **Standalone 60-second Boot-Time Speed-5 Cylon Light Show @ Full Brightness (`ledLevel 64`)** running natively on the Drobo with ZERO PC connected (`/var/opendrobo/boot_show.conf`), (b) **Security Hardening & Zero Phone-Home** (null-routes dead `*.drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` domains, disables all 3 stock telemetry scripts, removes stock unauthenticated UDP `4999` debug backdoor), (c) **Built-In UPS Auto-Shutdown** (`/usr/local/bin/drobo-poweroff` 1-command root SSH shutdown + optional autonomous Ping Watchdog `/var/opendrobo/ups_watchdog.conf` — zero third-party DroboApps needed!), and (d) persistent `/var/opendrobo/rc.local` startup hook!
   - **OpenDrobo Web Dashboard ([`dashboard/web/`](dashboard/web/README.md)) & Native Android App ([`dashboard/android/`](dashboard/android/README.md)):** Zero-dependency 6-tab self-hosted Control Center verified live on **BOTH Drobo 5N (LAN)** AND **Drobo 5D / DAS (USB 3.0 / Thunderbolt SCSI Mode Page `0x3A` + `0xEA` SysOps)**, automatic Stock vs Custom feature gating, `mSATA SSD` bay labeling, multi-device show isolation (switching from 5N → 5D cleanly preserves each unit's front panel!), **17-Device Auto-Selecting Firmware Catalog & CRC Verifier + Offline `v1`/`v2`/`v3` Builder** (`4.3.0`/`4.3.1` hard-blocked), LAN & USB/TB auto-discovery, live Battery/CPU sparklines, Raw `<TMCmd>` + Mode Page `0x3A` Explorers, plus the standalone Kotlin/Compose Android app!

3. **Drobo 5N MSP430 PMU Battery Logic & "Dead Drobo" Brick Proof ([`devices/drobo-5n/pmu-battery-and-death-analysis.md`](devices/drobo-5n/pmu-battery-and-death-analysis.md)):**
   - Disassembled both `PMU_Full_v307a.srec` (MSP430 ISA — `App_v122` + `Failsafe_v3`) and Drobo 5N `vxWorks` `4.2.1` (`140` `pmu*` symbols), proving **why dead Li-ion Drobo 5N units exhibit the classic symptom** (dark front panel, constant fan, dim fast-blinking rear `P4.6` power LED): AC masks weak battery impedance until cutover, MSP430 `SVSCTL` brownout supervisor is never configured (`0x0000`), causing flash/Info-segment corruption and locking the PMU in `Failsafe_v3`'s `P4.6` fast-blink loop! *(Explicitly scoped to physically verified Drobo 5N — other models remain unconfirmed on physical hardware unless verified, and legacy non-Armada-XP models do not embed MSP430 PMU firmware.)*

4. **Complete 17-Model Hardware/OS Matrix, Dashboard 104-`<CmdID>` & 52-DroboApp Catalog, Cross-Chassis Migration & Unified Tools CLI Wiki:**
   - Added [`devices/all-models-hardware-matrix.md`](devices/all-models-hardware-matrix.md) covering all **17/17 Drobo models** (`imageKey = 0x18812005` proven universal across ARMv7, PowerPC, and MIPS64, plus DroboShare `.tds` `DSIH` v1), [`docs/protocols/droboapps-and-dashboard-catalog.md`](docs/protocols/droboapps-and-dashboard-catalog.md) (52 DroboApps, all 104 TCP `5001` `<CmdID>` values, all 21 SCSI Mode Page `0x3A` subpages, all 29 `ESA_SYSOPID` operations, and `Ctrl+Alt+Shift+R` Read-Only wire proof), [`docs/beyondraid/algorithms-and-math.md`](docs/beyondraid/algorithms-and-math.md), [`docs/beyondraid/architecture-faq.md`](docs/beyondraid/architecture-faq.md), and [`docs/beyondraid/cross-chassis-and-migration.md`](docs/beyondraid/cross-chassis-and-migration.md).
   - Added unified **[`tools/CLI-REFERENCE.md`](tools/CLI-REFERENCE.md)** documenting **every** script, subcommand, flag, environment variable, and passthrough command in the entire repository.

---

## `v1.1` — Firmware Repacking (`.tdf`), Project "North Star" LED/I²C/PMU Hardware Map, Complete DOM Specs & Full CLI Reference

### Highlights & New Capabilities
1. **Verified `.tdf` Firmware Packer & Signing Cracked ([`tools/tdf_pack.py`](tools/tdf_pack.py), [`devices/drobo-5n/custom-firmware-feasibility.md`](devices/drobo-5n/custom-firmware-feasibility.md)):**
   - Disassembled `flashCheckHeader` (`0x01289bfc`) and `flashCheckSignature` (`0x01289dfc`) in unstripped Drobo 5N `4.2.1` `vxWorks` (`27,921` symbols), proving **zero RSA / ECDSA / secure boot** — `.tdf` validation is pure IEEE CRC-32 + XOR with hardcoded `imageKey = 0x18812005` (`0x013b1e24`).
   - Built zero-dependency **`tools/tdf_pack.py`** (`verify`, `pack`, `patch`) with **5/5 byte-for-byte SHA-256 round-trip verification** across official Drobo 5N releases `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, and `4.3.1`, plus safety guard blocking `UBSW` (U-Boot) patches unless `--allow-uboot` is explicitly passed.
   - Inspected `4.2.1` and `4.3.1` `rootfs.jffs2` (`240 × 128 KiB` LE JFFS2 = `30 MiB`), documenting built-in `dropbear` SSH (commented out in `/etc/init.d/rcS`), hidden UDP `4999` debug hook, Samba `4.4.16` / `4.10.6` SMB2+ hardening, and dual-OS root access paths.
   - Added offline + round-trip test suite [`tools/test_tdf_pack.py`](tools/test_tdf_pack.py) (`4/4` PASS).

2. **Project "North Star" — Complete Drobo 5N Front-Panel LED, I²C, GPIO & Hardware Power-Off Map ([`devices/drobo-5n/leds-and-i2c.md`](devices/drobo-5n/leds-and-i2c.md)):**
   - **Solved mystery `TWSI0 0x21`:** PCA9555 (`i2c-0 @ 0x21`) driving **all 10 Blue Capacity-Gauge LEDs** (**active-HIGH**) via `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]` (`mvBoardBlueLedTwsiAddrGet`, `bspBlueLedI2CInit`, `bspSetCapacityLEDs`).
   - **Solved mystery `TWSI0 0x50`:** 8 KiB (`0x2000`) **2-byte-addressed** AT24C64-class board config SEEPROM (`seepromInstalledList`, explaining why 1-byte Linux `i2cdump` reads `0xFF`). Confirmed `TWSI0 0x6E` has zero `mvTwsi*` callers in `vxWorks`.
   - **Cracked 5 Drive-Bay Bi-Color LEDs (`TWSI1 0x20`):** Confirmed **active-LOW (`0 = ON`)** across `vxWorks` (`bspSetDriveLEDColor`), `runesa.vxe` (`SystemPolicy::SetLED`), and power-on register dumps (`0xFF` / `0x03`): even bit = Green_n, odd bit = Red_n (`0 = Yellow/Amber`, `1 = Red`, `2 = Green`, `3 = Off`).
   - **Mapped All Front-Panel & Chassis SoC GPIOs:** `GPIO 26` Activity LED (active-LOW), `GPIO 28`/`35` Power LED Green_n/Red_n (active-LOW), `GPIO 40` Front Power Button / `PMU PowerDownReq` (active-HIGH), `GPIO 56` mSATA SSD Present Detect (active-LOW), `GPIO 65` Rear Pinhole Reset (active-LOW), `GPIO 66` mSATA Power Enable (active-HIGH).
   - Included copy-pasteable Linux `i2cset` commands and step-by-step mainline Debian 13 power-button + real hardware power-off flow.

3. **Complete TI MSP430 PMU UART2 Protocol Decoded ([`devices/drobo-5n/pmu-msp430-protocol.md`](devices/drobo-5n/pmu-msp430-protocol.md)):**
   - Decoded all UART2 (`/dev/ttyS2`, `38400 8N1`) ASCII commands (`V`, `Y`, `B`, `D`, `R`, **`S` → `'s'` graceful hardware power-off**, `K`, `A`, `T`, `FD`/`FT`/`FA` fan PWM, `LD`/`LT`/`LA` master LED brightness PWM `0–31`, default `25`) and every previously unmapped variable token (`a`, `v`, `Cd`/`Cc`/`Cp`, `Sd`/`Sc`/`Sp`, `Td`/`Tc`/`Tp`, `w`, `X`, `s`, `L`).
   - Confirmed the 636-line `Pmu_DVT_Firmware` S-Record table embedded inside `4.2.1` `vxWorks` (`0x013a4078`) is byte-identical to `App_v122.srec` (`0x007A`).

4. **Every Internal eUSB DOM File Fully Reverse-Engineered ([`devices/drobo-5n/dom/README.md`](devices/drobo-5n/dom/README.md)):**
   - Byte-verified specifications for `bootCount` (LE `u32`), `amitLog` (rolling 1-char/boot battery DRAM preservation log with all 8 codes from `amitHistoryDisplay`), `hibHdr` (512-byte 4-region `J1`/`J2`/`J1TAGS`/`AMIT` DRAM hibernation table covering `225 MiB` of journal RAM), `eventLog`/`userEventLog` (`4 B` index + `8,000 × 128 B` ring buffers), `RebootReason`, `NoCrashMsg`, `UBSW.hdr`/`UBSW.bin`, and A/B OS headers.

5. **New Complete Recovery CLI & Dumper Reference + Documentation Polish:**
   - Added **[`docs/guides/recovery-cli-reference.md`](docs/guides/recovery-cli-reference.md)** with ready-to-run **1-, 2-, 3-, 4-, 5-, and 8-bay** recovery commands and every CLI subcommand/flag/option for `beyondraid.recovery`, `tools/dump_drobo_disks.py`, and `verify_live_pack.py`.
   - Added explicit upstream GitHub credits for [jasonobroin/decryptDroboDiags](https://github.com/jasonobroin/decryptDroboDiags) and [georgestephanis/drobo-5n](https://github.com/georgestephanis/drobo-5n), polished relative links in `tools/README.md`, and verified **248/248** internal markdown links cleanly.

---

## `v0.1` — Initial Public Release (Full 1–5 Bay Drobo 5N BeyondRAID Data Recovery)

- Hardware-free, read-only, zero-dependency Python 3 BeyondRAID recovery engine (`beyondraid/recovery/`) + cross-platform Windows raw disk dumper (`tools/dump_drobo_disks.py`).
- **100% SHA-256 hardware-verified** across every Drobo 5N drive count (**1, 2, 3, 4, and 5 HDDs**) in **both Single Disk Redundancy (SDR) and Dual Disk Redundancy (DDR)** — including `Mirrored`, `SelfMirrored`, `Mirrored3`, `HStripe3/4/5`, `MStripe4`, `DRStripe4` (all 6 double-disk failures), and `DRStripe5` `12 KiB` (all 10 double-disk failures) Row-Diagonal Parity (`P+Q`) recovery.
- Complete byte-verified BeyondRAID on-disk specification (`DIS v19`, `RMMD`, `ZoneTabl`, `Z0IT`, `CATLooku`, 7-byte `CATEntry`, CRC-32 proofs) and Drobo 5N firmware archive (`3.1.1`–`4.3.1` + MSP430 PMU firmware + internal DOM dump).
