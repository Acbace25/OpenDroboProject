# Complete 18-Model Firmware & Source-Archive Reverse-Engineering Dossier

> **Evidence Standard:** Every hash, offset, opcode, Xilinx FPGA `IDCODE`, Big-Endian JFFS2 file, Linux kernel banner, and live `MSP430` CPU trace below was extracted directly from the unmodified official Drobo firmware & software archive (read-only analysis + live Tier 1 CPU emulation).

This document completes our cross-archive reverse-engineering sweep across **all 18 Drobo firmware families**, **all 10 TI MSP430 PMU models (Family A & Family B)**, **legacy Xilinx FPGA / Kirkwood / MIPS64 Cavium Octeon platforms**, and **Drobo's companion apps (`DroboAccess`, `DroboPix`, `DDAssist`, `Drobo Dashboard`)**.

---

## 1. Master 18-Firmware Binary & Architecture Matrix

| Model | Firmware & Inner File | Container & `imageKey` | Segments | OS / CPU Architecture | Embedded PMU | Immortal PMU (`patch_tdf`) | SuperCompatible (`patch_super`) |
|---|---|---|---|---|---|---|---|
| **Drobo Gen2** | `Drobo_Firmware_1-4-2.tdz` → `v1.254.50341_rev2.tdf` (`3.18 MiB`) | **`TDIH v4` (`484 B` hdr)**, `0x00000004` | Legacy flat `TDIH v4` | VxWorks / ColdFire/ARM | None *(immune to MSP430 brick)* | N/A | N/A |
| **Drobo S** (`Drobo3`) | `release.Drobo3_rev3.tdf` (`4.07 MiB`) | `TDIH v5` (`556 B`), `0x00000005` | **`FPGA`** (`781,400 B`), `VXIM` (`3.33 MiB`) | VxWorks + **Xilinx FPGA (`IDCODE 0x02A56093`)** | None *(immune)* | N/A | N/A |
| **DroboPro** (`DroboPro`) | `release.Drobo_pro1.tdf` (`21.25 MiB`) | `TDIH v5`, `0x00000005` | `LXKI`, `LXFS`, `VXIM` | **Linux `2.6.22.18`** (`gcc 4.2.0`) + VxWorks | None *(immune)* | N/A | N/A |
| **Drobo FS** (`DroboNAS`) | `v1.2.7.tdz` → `release.DroboNAS.tdf` (`27.19 MiB`) | `TDIH v5`, `0x00000005` | `LXKI`, `LXFS`, `VXIM` | **Linux `2.6.22.18`** (`dri_dnas`) + VxWorks | None *(immune)* | N/A | N/A |
| **Drobo B800fs** (`Fugitoid`) | `Drobo-B800fs-Firmware-2.1.8.tdz` → `release.Fugitoid.tdf` (`27.19 MiB`) | `TDIH v5`, `0x00000005` | `LXKI`, `LXFS`, `VXIM` | **Linux `2.6.22.18`** (`dri_dnas`) + VxWorks | None *(immune)* | N/A | N/A |
| **Drobo B800i / Elite** (`Voltron`) | `Drobo-B800i-Elite-firmware-2.0.6.tdz` → `release.Drobo_elite1.tdf` (`21.30 MiB`) | `TDIH v5`, `0x00000005` | `LXKI`, `LXFS`, `VXIM` | **Linux `2.6.22.18`** + VxWorks | None *(immune)* | N/A | N/A |
| **Drobo B1200i** (`Gort`) | `Drobo_B1200i.tdf` (`27.00 MiB`) | `TDIH v5`, `0x00000005` | `LXKI`, **`LXFS` (BE JFFS2!)** | **MIPS64 Cavium Octeon `CN56xx`** Wind River Linux `2.6.34.10` + **`/vxWorks` (`24.5 MiB` MIPS32 BE)** | None *(immune)* | N/A | N/A |
| **Drobo Mini** | `release.Drobo5D.3-5-5.tdf` (`17.31 MiB`) | `TDIH v5`, `0x00000005` | `VXIM` | VxWorks `6.8` ARM32 LE | **`MSP430F2252`** `v120` (`0xE604`, `0x0078`) | **PASS** (`3/3` movs, Tier 1 `0` unlocks!) | **PASS** (`VXIM`) |
| **Drobo 5D** (`Bumblebee`) | `release.Drobo5D.4-2-3.tdf` (`19.25 MiB`) | `TDIH v5`, `0x00000005` | `VXIM` | VxWorks `6.8 SMP` ARM32 LE | **`MSP430F2252`** `v122` (`0xE5F0`, `0x007A`) | **PASS** (`3/3` movs, Tier 1 + live HW!) | **PASS** (`VXIM`, live HW!) |
| **Drobo 5D3** (`Marvin`) | `release.Drobo5D3.4-2-3.tdf` (`19.81 MiB`) | `TDIH v5`, `0x00000005` | `VXIM` | VxWorks `6.8 SMP` ARM32 LE | **`MSP430F2252`** `v122` (`0xE5F0`, `0x007A`) | **PASS** (`3/3` movs, Tier 1 `0` unlocks!) | **PASS** (`VXIM`) |
| **Drobo 5C** (`4D`) | `release.Drobo4D.4-2-3.tdf` (`18.39 MiB`, `ef3882deda...`) | `TDIH v5`, `0x00000005` | `VXIM` | VxWorks `6.8` ARM32 LE | **`MSP430F2272`** `v111` (`0xA5BC`, **`0x036F`**) | **PASS** (`3/3` movs, Tier 1 `0` unlocks!) | **PASS** (`VXIM`) |
| **Drobo Gen3** (`4D`) | `release.Drobo4D.4-2-3.tdf` (`18.39 MiB`, **`ef3882deda...` — 100% BIT-EXACT TO 5C!**) | `TDIH v5`, `0x00000005` | `VXIM` | VxWorks `6.8` ARM32 LE | **`MSP430F2272`** `v111` (`0xA5BC`, **`0x036F`**) | **PASS** (`3/3` movs, Tier 1 `0` unlocks!) | **PASS** (`VXIM`) |
| **Drobo 8D** (`Gerty`) | `release.Drobo8D.4-2-3.tdf` (`19.17 MiB`) | `TDIH v5`, `0x00000005` | `VXIM` | VxWorks `6.8 SMP` ARM32 LE | **`MSP430F2272`** `v111` (`0xA594`, **`0x046F`**) | **PASS** (`3/3` movs, Tier 1 `0` unlocks!) | **PASS** (`VXIM`) |
| **Drobo 5N** (`Shockwave`) | `release.Drobo5N.4-2-1.tdf` (`51.11 MiB`) | `TDIH v5`, `0x00000005` | `VXI2`, `RTPI`, `LXKI`, `LXFS` | VxWorks `6.8` + **Linux `3.2.96-3`** (`IKCONFIG=1947`) | **`MSP430F2252`** `v122` (`0xE5F0`, `0x007A`) | **PASS** (`3/3` movs, Tier 1 + live HW!) | **PASS** (`RTPI`, live HW!) |
| **Drobo 5N2** (`5N2`) | `release.Drobo5N2.4-2-2.tdf` (`81.11 MiB`) | `TDIH v5`, `0x00000005` | `VXI2`, `RTPI`, `LXKI`, `LXFS` | VxWorks `6.8` + **Linux `3.2.96-3`** (`IKCONFIG=1949`) | **`MSP430F2252`** `v122` (`0xE5F0`, `0x007A`) | **PASS** (`3/3` movs, Tier 1 + live HW!) | **PASS** (`RTPI`, live HW!) |
| **Drobo B810n** (`Kryten`) | `release.B810n.4-2-2.tdf` (`51.11 MiB`) | `TDIH v5`, `0x00000005` | `VXI2`, `RTPI`, `LXKI`, `LXFS` | VxWorks `6.8` + **Linux `3.2.96-3`** (`IKCONFIG=1951`) | **`MSP430F2272`** `v111` (`0xA594`, **`0x046F`**) | **PASS** (**fixed `R2`/`R3` `3/3` movs**, Tier 1 `0` unlocks!) | **PASS** (`RTPI`) |
| **Drobo B810i** (`Heatwave` `2.0.1`) | `release.B810i.2-0-1.tdf` (`51.16 MiB`) | `TDIH v5`, `0x00000005` | `VXI2`, `RTPI`, `LXKI`, `LXFS` | VxWorks `6.8` + **Linux `3.2.96-3`** (`IKCONFIG=1934`) | **`MSP430F2272`** `v111` (`0xA594`, **`0x046F`**) | **PASS** (**fixed `R2`/`R3` `3/3` movs**, Tier 1 `0` unlocks!) | **PASS** (`RTPI`) |
| **Drobo B810i** (`Heatwave` `1.3.5`) | `release.B810i.1-3-5.tdf` (`50.62 MiB`) | `TDIH v5`, `0x00000005` | `VXI2`, `RTPI`, `LXKI`, `LXFS` | VxWorks `6.8` + **Linux `3.2.58-2`** (`IKCONFIG=2678`) | **`MSP430F2272`** `v108` (`0xA5BE`, **`0x046C`**) | **PASS** (`3/3` movs) | `2.0.1` target |

> **Key Discovery — `Drobo 5C` == `Drobo Gen3` (100% Bit-for-Bit Identical):** Both `Drobo-5C-firmware-4.2.3.zip` and `Drobo-Gen3-firmware-4.2.3.zip` unpack to the **exact same `release.Drobo4D.4-2-3.tdf`** (`SHA-256: ef3882deda2d0e01f6087b31f6fc56f805a76df5d8854154febdc31314a0c887`). Both models share identical Armada 385 + `MSP430F2272` firmware (`hdr=4`, `v111`, Family ID `0x03`).

---

## 2. WORLD-FIRST Proof: All 10 Modern Models (`MSP430F2252` + `MSP430F2272`) Live Tier 1 CPU Verification & `B810n`/`B810i` Bug Fix

By extracting the real embedded Motorola S-Record from every single modern Drobo `.tdf` and booting it instruction-by-instruction on our Tier 1 `MSP430F2252`/`MSP430F2272` emulator (`emulation/msp430_sim.py`), we established **four landmark facts**:

1. **Family B (`MSP430F2272`: `5C`, `Gen3`, `8D`, `B810n`, `B810i`) uses the exact same `Info B 0x1084` → `0xEA00` Failsafe syscall ABI as Family A (`MSP430F2252`)** — including the IAR PIC indirect-call thunk (`MOV &0x1084, R15; PUSH PC; ADD #imm, PC`) and `ADD #4, 0(SP); RET` return convention!
2. **ALL 10 stock models trigger `4–6` live `FCTL3` flash unlocks on cold boot** — proving that **Family B (`5C`, `Gen3`, `8D`, `B810n`, `B810i`) AND `Drobo Mini` suffer from the exact same Info C brownout flash-corruption bricking bug** as `5N`/`5N2`/`5D`/`5D3`!
3. **Our Immortal PMU patch drops `FCTL3` flash unlocks to `0` across ALL 10 MODELS:**

| Model | PMU Chip & Family Byte | Stock `FCTL3` Unlocks (Live CPU) | Immortal PMU `FCTL3` Unlocks (Live CPU) | Stock → Immortal `UART 'V'` | `sendPmuVerCmd` Patched Checks |
|---|---|---:|---:|---|---:|
| **5N / 5N2 / 5D / 5D3** | `MSP430F2252` (`0x00`) | `4` | **`0`** | `1.0.0x307A` → `1.0.0x307C` (`v124`) | `3 / 3` (`MOV R3`) |
| **Drobo Mini (`3.5.5`)** | `MSP430F2252` (`0x00`) | `6` | **`0`** | `1.0.0x3078` → `1.0.0x3079` (`v121`) | `3 / 3` (`MOV R3`) |
| **Drobo 5C / Gen3 (`4.2.3`)** | `MSP430F2272` (`0x03`) | `4` | **`0`** | `0x036F` → `0x0370` (`v112`) | `3 / 3` (`MOV R3`) |
| **Drobo 8D (`4.2.3`)** | `MSP430F2272` (`0x04`) | `4` | **`0`** | `0x046F` → `0x0470` (`v112`) | `3 / 3` (`MOV R3`) |
| **Drobo B810n (`4.2.2`)** | `MSP430F2272` (`0x04`) | `4` | **`0`** | `0x046F` → `0x0470` (`v112`) | **`3 / 3` (`1× R3 + 2× R2` — FIXED!)** |
| **Drobo B810i (`2.0.1`)** | `MSP430F2272` (`0x04`) | `4` | **`0`** | `0x046F` → `0x0470` (`v112`) | **`3 / 3` (`1× R3 + 2× R2` — FIXED!)** |

4. **Critical Bug Caught & Fixed (`B810n 4.2.2` & `B810i 2.0.1`):**
   - Disassembling `sendPmuVerCmd()` (`0x010AEF18` on B810n, `0x010AF0C8` on B810i) revealed GCC allocated **`MOV R3, #0x6F`** (`+0x0e8`) for the first check, but **`MOV R2, #0x6F`** (`+0x168` and `+0x1e8`) for the 2nd and 3rd checks!
   - Earlier versions of `patch_tdf_immortal_pmu.py` only matched `0xE3A03000` (`R3`), which would have patched only 1 of 3 checks on B810n/B810i and caused a PMU re-flash boot-loop. **`patch_tdf_immortal_pmu.py` now preserves `Rd` across both `R2` and `R3`** and is permanently regression-tested in [`tools/test_immortal_pmu.py`](../../tools/test_immortal_pmu.py)!

---

## 3. Deep Hardware & Firmware RE of Legacy & Enterprise Models

### 3.1 Drobo S (`Drobo3`, FW `2.1.5`) — Xilinx FPGA Bitstream (`IDCODE 0x02A56093`)
- Unlike later Armada-XP DAS units, Drobo S (`release.Drobo3_rev3.tdf`) contains a **`781,400 B` `FPGA` segment** alongside `VXIM` (`3.33 MiB`).
- Raw header starts with Xilinx SelectMAP bus-width auto-detection (`0x000000BB 0x11220044`), Xilinx sync word **`0xAA995566`**, and Type 1 Register `0x0C` (`IDCODE`) write `30018001 02A56093` → **Xilinx Manufacturer `0x093`, Device `IDCODE = 0x02A56093`**!
- Contains **no TI MSP430 PMU**, making Drobo S immune to the Armada XP PMU brownout death.

### 3.2 Drobo B1200i (`Gort`, FW `1.3.7`) — Big-Endian MIPS64 Cavium Octeon `CN56xx` + Hidden `/var/labmode`
- First full unpack of B1200i's **`22,020,096 B` Big-Endian JFFS2 (`0x1985` BE)** root filesystem (**`1,721` files**):
  - **Linux Kernel (`LXKI`, `6.18 MiB`):** 64-bit Big-Endian MIPS ELF (`EM_MIPS=8`, entry `0xffffffff81105cb0`), **Wind River Linux `2.6.34.10-WR4.3.0.0_standard`** (`Cavium Networks SDK-2.0`, `octeon_cn56xx-wrlinux`).
  - **Embedded U-Boot Upgrade:** `/Gort_uboot.bin` (flagged by `/uboot_upgrade_todo`).
  - **Hidden `/var/labmode` Switch (`/etc/rcS.d/S25vxWorks`):**
    ```sh
    if [ -f /var/labmode ]; then
      /bin/wrload -f /vxWorks -cpu 1 -tsym "*sysBootLine= motetsec(2,1) f=0x400 s=#/romfs/runesa.vxe"&
    else
      /bin/wrload -f /vxWorks -cpu 1 -tsym "*sysBootLine= motetsec(2,1) f=0x0 s=#/romfs/runesa.vxe"&
    fi
    ```
  - **AMP Dual-OS Storage Core (`/vxWorks`, `24,511,839 B` MIPS32 BE ELF):** Launched on secondary Octeon cores via Wind River `wrload` (`coremanager` `c 241 0`) and bridged to Linux `/usr/bin/iSCSITgt.out` (symlinked as `/usr/bin/esa` for live CLI debug commands!) over `/dev/shared_mem` (`c 252 0`).
  - **BeyondRAID Proof on 12-Bay Enterprise SAN (UPDATED with Ghidra `12.2` Proof!):** `/vxWorks` contains `Cavium56xxSMP`, `OcteonRaid.c` (**Cavium Octeon hardware GF($2^8$) RAID-6 offload**: `cvmrc_raid6_offload_with_gfmult`, `cvmrc_raid6_recover_2datablocks @ 0xc1895d84`), `GortSesLED.c`, and its embedded `/romfs/runesa.vxe` (`82,480` symbols!) compiles **LIVE `PQStripe4..PQStripe10`** (`ZoneManager::RecoverPQStripeBlockDual @ 0x615670`, Layout Major `3`: `3/1` & `3/2`) — making **B1200i (`Gort`) the ONLY Drobo model with hardware Reed-Solomon `PQStripe` RAID-6** (while all 16 ARM Drobo models have zero `PQStripe`)! See full Ghidra `12.2` C decompilation in [**`b1200i-drobos-gen2-deep-re.md`**](b1200i-drobos-gen2-deep-re.md).

### 3.3 DroboPro (`1.2.3`), Drobo FS (`1.2.7`), B800fs (`2.1.8`), B800i / Elite (`2.0.6`) — Shared Kirkwood/Armada `2.6.22.18` Security & Dev Hooks
- All four models run **Linux `2.6.22.18`** (`gcc 4.2.0`, built on `root@jwinfield01`) + `VXIM` (zero MSP430 PMU).
- **Hardcoded Stock Root Password (`root`):** All four models ship with the identical empty-salt MD5-crypt hash in `/etc/passwd`:
  `root:$1$$oCLuEVgI1iAqOA8pwkzAg1:0:0:root:...` → verified plaintext **`root`**!
- **Undocumented Developer Override Files Found in `/etc/init.d/rcS`:**
  - **Drobo B800i / Elite (`Voltron`):** Creating `/developer` prevents `rcS` from overwriting `eth0` with link-local `169.254.3.0/16` (`eth1` defaults to `169.254.2.0/16`). Both `DroboPro` and `B800i` explicitly comment out `#/etc/init.d/enable_var` with Drobo's own note: *"This may be causing us some problems with kernel crashes"*.
  - **Drobo B800fs (`Fugitoid`):** Creating `/static`, `/static.eth0`, or `/static.eth1` prevents `rcS` from wiping interface IPs during boot.

---

## 4. Companion Software & Mobile Apps Reverse Engineering

### 4.1 `DroboAccess.tgz` (`v9.1.8.127`, `34.5 MiB`, `12,156` Files)
- **What it actually is:** A themed **ownCloud `9.1.8`** (`2018-03-12`, commit `7993a510`) web stack running under DroboApps `apache` (>= `2.4.25`) + `mysql` (>= `5.6.32.20`) on **TCP `8060` (HTTPS)** and **TCP `18060` (HTTP)** (`etc/DroboAccessapp.conf`).
- **Live NAS Sync Daemon (`libexec/ocadapter`, `5.46 MiB`):** A statically-linked **Go `1.10` ARMv7 ELF binary** triggered automatically by `incron` (`DroboAccess.incron`) whenever `/mnt/DroboFS/System/DNAS/configs/admin.conf` or `shares.conf` changes, synchronizing Drobo NAS accounts and shares into ownCloud's MySQL database (and embedding `zxcvbn-go` for password-strength checks).
- **Self-Signed Certs & Security Note:** `install.sh` generates a 10-year self-signed X.509 cert (`CN=$(hostname)`) in `.AppData/DroboAccess/certs/` and disables ownCloud's upstream update checker (`'updatechecker' => false`). Because ownCloud `9.1.8` is end-of-life from 2018, **never expose TCP `8060`/`18060` directly to the public internet** — use Tailscale or a modern reverse proxy instead.

### 4.2 `DroboPix.1.0.8.apk` (`14.3 MiB`, `1,802` Entries)
- **Architecture:** Native Android app (`99` `com.drobo.drobopix.*` classes) backed by **Realm** (`librealm-jni.so` for `arm64-v8a`/`armeabi-v7a`/`x86`/`x86_64`/`mips`) and **ZXing** (`BarcodeFragment`, `DialogQrFragment`) for QR-code pairing with `DroboAccess`.
- **Sync Triggers:** Uses `WifiReceiver`, `GPSTracker`, and `GeofenceTransitionsIntentService` (`ACCESS_FINE_LOCATION` + `ACCESS_COARSE_LOCATION` + `CAMERA` + `READ/WRITE_EXTERNAL_STORAGE`) to auto-upload phone photos over Wi-Fi/geofence via `UploaderTask` & `ApiClient`.
- **Embedded Third-Party Telemetry SDKs:** Bundles full Google Play Services, Firebase (`console.firebase.google.com`, `mobilecrashreporting.googleapis.com`), Google Analytics (`www.google-analytics.com`), and Google Mobile Ads (`googleads.g.doubleclick.net`).

### 4.3 Windows `DDAssist.exe` (`827 KiB`) & `Drobo Dashboard.exe` (`8.36 MiB`)
- Both communicate strictly with the local `DDService.exe` daemon via **`DRIDDSVC`** (`127.0.0.1:50005`).
- `Drobo Dashboard.exe` hardcodes legacy Drobo support/registration portals (`myproducts.drobo.com`, `supportportal.drobo.com`, `dashboardhelp.drobo.com/guide/250/%s/index.htm`, `manuals.drobo.com`, `www.drobo.com/droboapps`, `/migration`, `/support/drobocare.php`) — all now defunct and safely blocked by OpenDrobo custom firmwares' `/etc/hosts` sinkhole.

---

## 5. Archived Official Drobo US Patent Corpus (`44` Patents) & Historical Engineering Confirmations

The reference archive preserves **44 official Data Robotics / Drobo US patents and published applications** (`4` expired foundational patents `US7814272`, `US7814273`, `US7873782`, `US8156303` + `40` granted patents & applications spanning `US3400371`, `US8156303`–`US11182258`, and `US20120198152`–`US20210264509`) covering BeyondRAID dynamic virtual-to-physical zone mapping, mixed-size disk utilization, hot-swap relayout, thin provisioning, dual-disk redundancy, hybrid SSD tiering, and DroboDR replication.

Archived historical correspondence with a former Drobo engineering lead independently corroborates our silicon findings:
- The MSP430 corruption issue begins during shutdown when the internal 18650 battery pack is flat or degraded (our forensic proof identified the exact mechanism: brownout mid-`writeInfoC()` leaving `Info C` aborted and `validateAppCRC @ 0xF32C = 0x0000`).
- `5D3` and `5N` share the same latest `MSP430F2252` PMU firmware build (`App_v122`), and `5D3` is VxWorks-only (single serial debug output) whereas NAS models run Dual-OS VxWorks + Linux.
- The U-Boot message `## Unknown FLASH on Bank 1 - Size = 0x00000000 = 0 MB` on 5N/5D is completely normal/expected hardware probing behavior.
