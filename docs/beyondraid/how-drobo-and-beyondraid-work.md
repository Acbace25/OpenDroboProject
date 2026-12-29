# How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work

> **Why These ~20-Year-Old Storage Appliances Are Remarkably Over-Engineered:**
> Inside a quiet black consumer box from 2007–2018 sits **an aerospace-grade Wind River VxWorks real-time OS**, often **running simultaneously alongside a completely separate Linux kernel on split CPU cores (Asymmetric Multi-Processing / AMP)**, supervised by **an independent 16-bit Texas Instruments MSP430 power-management microcontroller with its own internal Li-ion battery pack** — all orchestrating a **log-virtualized, mixed-size, thin-provisioned block engine (`BeyondRAID`)** that predated consumer ZFS/Btrfs NAS appliances!

This master architectural guide explains **every single layer** — from silicon and dual-OS boot to **BeyondRAID in principle vs. in practice**, **how BeyondRAID changes across every Drobo model**, **how Drobo's official host software interacts with each unit**, and **how OpenDroboProject's three specs (`Legacy BeyondRAID` → `OBR1` → `OBR2`) preserve and evolve the architecture**.

- **Need to recover files from a dead Drobo right now?** Go straight to the [**Hardware-Free Data Recovery Handbook (`docs/guides/data-recovery.md`)**](../guides/data-recovery.md)!
- **Per-Device Architecture Guides (`how-it-works.md`):**
  - [**Drobo 5N (`Shockwave`)**](../../devices/drobo-5n/how-it-works.md) · [**Drobo 5N2 (`Baymax`)**](../../devices/drobo-5n2/how-it-works.md) · [**Drobo 5D (`BumbleBee`)**](../../devices/drobo-5d/how-it-works.md) · [**Drobo B800fs / ProFS (`Fugitoid`)**](../../devices/drobo-b800fs/how-it-works.md) · [**DroboPro / B800i (`DroboPro` / `Fugitoid`)**](../../devices/drobo-pro/how-it-works.md) · [**DroboShare (`Sled`)**](../../devices/droboshare/how-it-works.md)
- **Full 17-Model Hardware & Silicon Atlas:** [`devices/all-models-hardware-matrix.md`](../../devices/all-models-hardware-matrix.md) & [`docs/stock-firmware-analysis/all-models-firmware-and-soc-re-atlas.md`](../stock-firmware-analysis/all-models-firmware-and-soc-re-atlas.md)

---

## 1. The 5 Hardware & Multi-OS Architectures Drobo Built

Unlike modern Synology/QNAP/TrueNAS boxes (which simply run Linux + `mdadm`/ZFS on one OS), Data Robotics / Drobo built **five distinct multi-CPU hardware architectures** over 15 years — yet kept the exact same C++ BeyondRAID core (`runesa.vxe`) across nearly all of them!

```mermaid
flowchart TB
    subgraph DualOS["Architecture 2: Dual-OS AMP NAS (5N, 5N2, B810n, B800fs, FS, ProFS)"]
        direction LR
        C0["Core 0: Wind River VxWorks (6.3 / 6.8)\n• Owns SATA controllers & mvXor DMA\n• Runs runesa.vxe (BeyondRAID RTP)\n• Drives PCA9555 17-LEDs & Fans\n• Talks UART2 to TI MSP430 PMU"]
        SHM["Zero-Copy Shared RAM Ring\n(SHARED_MEM + SHMQueue Doorbells)\n• Virtual SCSI LUN (/dev/sda, 16-64 TiB)\n• ASCII/XML Control Pipe (esa vxcmd)"]
        C1["Cores 1-3 (or Core 1): Embedded Linux\n• Owns Gigabit Ethernet (eth0/eth1)\n• Mounts ext4 on /dev/sda\n• Runs Samba, AFP, Dropbear, DroboApps\n• Runs nasd (UDP 5002 / TCP 5000-5001)"]
        C0 <--> SHM <--> C1
    end

    subgraph PMU["The Hidden 3rd CPU (Every Real Drobo Except DroboShare)"]
        M["TI MSP430 Microcontroller (F2132 / F2252 / F2272)\n• Always-on 16-bit RISC MCU + Internal Li-ion Battery\n• Monitors AC rails, fans, chassis thermals, power button\n• Gives VxWorks 45-90s battery runtime to flush DRAM -> DOM/Disks"]
    end

    C0 <-- "38400 8N1 ASCII UART2" --> M
```

### All 5 Drobo Hardware Families Compared

| # | Architecture Family | Drobo Models | Main SoC / CPU | OS(es) Running | Host Interface | TI MSP430 PMU | Boot Media |
|---|---|---|---|---|---|---|---|
| **1** | **Classic Single-OS Embedded DAS** | `Gen1`, `Gen2`, `Drobo S` | Marvell Orion / ARM926 *(Drobo S adds Xilinx Virtex-5 `XC5VLX20T` FPGA!)* | **VxWorks `5.5`** only | USB 2.0, FireWire 800, eSATA | `Gen1`/`Gen2`: **NONE**; `Drobo S`: `MSP430F2132` (`705` S-Records) | Parallel NOR Flash (`16–32 MiB`) |
| **2a** | **Dual-OS AMP (`MV78200` NAS & iSCSI SAN)** | `Drobo FS`, `DroboPro FS`, **`Drobo B800fs`**, **`DroboPro`**, **`Drobo B800i`** | Marvell Discovery Innovation **`MV78200`** (2× ARMv5TE @ `1.2 GHz`) + `512 MiB` DDR2 | **Core 0:** `VxWorks 6.3` (`WIND 2.9`)<br>**Core 1:** `Linux 2.6.22.18` *(`nasd` SMB/AFP on FS/B800fs; `/usr/bin/iscsiTgt` + `mmap_init` on DroboPro/B800i!)* | `1–2× 1 GbE` (`Marvell 88E1121R`, SMB/AFP or iSCSI; DroboPro adds USB/FW800) | **`MSP430F2132`** (`8 KiB` flash, `2` `FCTL3` unlocks on all 4 models!) | **`64 MiB` Spansion CFI NOR** (dual A/B banks) |
| **2b** | **Dual-OS AMP NAS (Gen 2, `Armada XP`)** | **`Drobo 5N`**, **`Drobo 5N2`**, `Drobo B810n` | Marvell Armada XP **`MV78460`** (4× PJ4B ARMv7 @ `1.2–1.6 GHz`) + `1–2 GiB` DDR3 | **Core 0:** `VxWorks 6.8` (`WIND 2.13`)<br>**Cores 1–3:** `Linux 3.2.96-3` (`3.2.58-2` on B810n) | `1–2× 1 GbE` (`mvneta`) | **`MSP430F2252`** (`5N`/`5N2`) or **`MSP430F2272`** (`B810n`) | Removable **1 GB Apacer eUSB DOM** + SPI/NOR |
| **3** | **Modern Single-OS `Armada XP` DAS / SAN** | **`Drobo 5D`**, `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `B810i` | Marvell Armada XP (`MV78130`–`MV78460`) + `512 MiB–2 GiB` DDR3 | **VxWorks `6.8`** only (`runesa.vxe`, ZERO Linux!) | `PLX USB3380` USB 3.0, `Intel DSL3510L`/Alpine Ridge TB1–3, or iSCSI (`B810i`) | **`MSP430F2252`** (`5D`/`5D3`/`Mini`) or **`MSP430F2272`** (`5C`/`Gen3`/`8D`/`B810i`) | Removable **eUSB DOM** or SPI/NOR |
| **4** | **Enterprise MIPS64 Big-Endian SAN** | **`Drobo B1200i`** (`Gort`, 12-Bay) | Cavium Octeon **`CN5650`** (MIPS64 Big-Endian + HW RAID-6 GF engine!) | **Dual-OS AMP:** Wind River `Linux 2.6.34` + `/vxWorks` BE (`82,480`-sym `runesa.vxe` + `iSCSITgt.out`) | `3× 1 GbE` iSCSI + `1×` Mgmt GbE | **NONE** (Dual hot-swap PSU / SES-2!) | Big-Endian JFFS2 NOR |
| **5** | **USB-to-NAS Sled Bridge** | **`DroboShare`** (`Sled`) | Marvell Orion **`88F5182-A2`** + `128 MiB` DDR (`2 × 64 MiB`) + **`88E1118`** GbE PHY | **Linux `2.6.12.6-arm1`** ONLY (ZERO VxWorks, ZERO BeyondRAID!) | Bridges USB 2.0 DAS Drobo → `1 GbE` Samba/AFP via `sledd` + Paragon `ufsd.ko` | **NONE** (zero battery, immune to PMU bricking!) | `16 MiB` Spansion NOR |

### Why Did Drobo Run TWO Operating Systems on One Chip?
In 2009–2013, Data Robotics already had a mature, deterministic, battle-tested BeyondRAID engine running in **Wind River VxWorks** (`runesa.vxe`), with bare-metal Marvell `mvSata` EDMA and `mvXor` drivers — **but VxWorks lacked Samba, Netatalk AFP, Avahi mDNS, Dropbear SSH, and a modern Linux app ecosystem (`DroboApps`)**.

Rather than rewrite BeyondRAID for Linux, Drobo engineers did something extraordinarily clever:
1. **U-Boot boots BOTH OSes onto separate cores of the same Marvell SoC** (Asymmetric Multi-Processing, or **AMP**).
2. **Core 0 (`VxWorks`)** takes physical ownership of the SATA ports, hardware XOR engine, I²C LED expanders, and MSP430 PMU. It loads `runesa.vxe` as a VxWorks Real-Time Process (**RTP**).
3. **Core 1 (or Cores 1–3, `Linux`)** boots with a carved-out RAM window (`0x20000000+` on Armada XP) and loads a tiny proprietary virtual SCSI host driver (**`dri_dnas.ko`** on 5N/5N2/B810n, **`shared_mem.ko`** on B800fs).
4. To Linux, the entire BeyondRAID array looks like **one giant local SCSI hard drive (`/dev/sda`, `16 TiB` or `64 TiB` thin-provisioned!)** — Linux formats it `ext4`, mounts it at `/mnt/DroboFS`, and shares it over Samba/AFP!
5. When a Windows or Mac client saves a file over SMB:
   `SMB packet → Linux mvneta NIC → smbd → ext4 VFS → /dev/sda → dri_dnas.ko → 1 MiB SHARED_MEM ring → MPIC hardware doorbell → Core 0 VxWorks → runesa.vxe BeyondRAID → mvXor parity → mvSata EDMA DMA → Physical HDDs`!

### The Hidden 3rd CPU — Why Every Real Drobo Has an Internal Li-Ion Battery & TI MSP430
BeyondRAID updates its in-place block map (`CATLooku`), `ZoneTabl`, and write journals (`J1`/`J2`) in DRAM for speed. If someone yanks the power cord mid-write, an unbacked array could tear metadata across drives. So Data Robotics embedded:
- A dedicated **16-bit TI `MSP430` microcontroller** that stays powered as long as AC or the internal Li-ion pack is alive.
- On sudden AC loss, the MSP430 signals VxWorks (`GPIO 32` / UART2 `'Y'`/`'S'`), switches the chassis onto the internal `18650` (or 3-cell `7500 mAh` on B800fs/DroboPro) battery for ~45–90 seconds, and lets `tHibernate` cleanly flush DRAM caches and journals (`/bd0/hibHdr`, `J1`, `J2`) to the internal DOM and disks before cutting power!
- **The tragic flaw we solved:** On `MSP430F2252` (`5N`/`5N2`/`5D`/`5D3`/`Mini`), `MSP430F2272` (`5C`/`Gen3`/`8D`/`B810n`/`B810i`), and `MSP430F2132` (`B800fs`/`DroboPro`), stock PMU firmware left Brownout Voltage Supervision disabled (`SVSCTL = 0x0000`) while erasing/rewriting its own Info Flash during dying-battery panics — self-bricking thousands of Drobos into the famous `0xF32C = 0x0000` constant-fan death loop (which our **OpenDrobo Immortal PMU** permanently fixes!).

### Two Completely Different Batteries: Li-Ion Hold-Up Pack vs. 3 V Coin Cell (`CR2032`)

Several Drobo motherboards (such as the **`DroboPro MB V3.1`** used in the **B800fs / ProFS / DroboPro / B800i**) have **TWO totally separate batteries** inside — and people frequently confuse them. **The coin cell is NOT the same as the Li-ion battery pack:**

| Property | **1. Rechargeable Li-Ion Hold-Up Pack (`3.6–3.7 V`)** | **2. Non-Rechargeable Coin Cell (`3.0 V` `CR2032` / `BR2032`)** |
|---|---|---|
| **Exact Hardware** | `5N`/`5N2`/`5D`/`5D3`: 1× `18650` (`668-00008-001` / `668-00009-001`, `~2000–2150 mAh`)<br>`B800fs`/`DroboPro`: 3× `18650` parallel (`55-002011-01`, `7500 mAh / 27.75 Wh`, plugged into `CON5`) | Standard replaceable **`3.0 V` `CR2032`** lithium primary cell:<br>• **`B800fs`/`ProFS`/`DroboPro`/`B800i`:** vertical holder beside `CON5` on `DroboPro MB V3.1`<br>• **`DroboShare`:** flat holder **`BT1`** beside **NXP `PCF8563T`** I²C RTC `U15` + `32.768 kHz` crystal `Y1` |
| **Which Models Have It?** | All real BeyondRAID Drobos (**NOT** `DroboShare`) | **`MV78200` (`B800fs`/`ProFS`/`DroboPro`/`B800i`) & `DroboShare`** *(Armada XP **`5N`/`5N2`/`5D` have NO separate coin cell** — time syncs via NTP or Dashboard `Sync Clock` `CmdID 82`!)* |
| **What It Powers** | **High-current SoC + RAM hold-up (`45–90 s`)** managed by the TI `MSP430` PMU so `tHibernate` can flush DRAM write caches & BeyondRAID journals (`hibHdr`, `J1`, `J2`) to flash/disks during an AC outage | **ONLY the micro-amp hardware Real-Time Clock (RTC) chip** so wall-clock date/time survives AC unplugging (e.g., `The current hardware RTC time is: 12/25/2026 20:20:35` on B800fs `J2`, and `/sbin/drclock` on DroboShare) |
| **Can It Save Data on Power Loss?** | **Yes** — that is its sole purpose | **NO** — a `CR2032` supplies microamps; it cannot power the CPU, RAM, or SATA drives |
| **What Happens When It Dies?** | No power-fail DRAM flush, AND on stock `MSP430` PMU firmware a dying Li-ion pack causes **brownout flash corruption / self-bricking** (`0xF32C = 0x0000` on 5N/5D; `Info B` corruption on B800fs) | **100% Harmless (NEVER bricks the unit!)** — the hardware clock simply resets to `1970-01-01` / `2000-01-01` until NTP or Dashboard updates it. Swap in any fresh `CR2032` if you want accurate offline crashlog/file timestamps! |

> See [`devices/pmu/oem-batteries.md`](../../devices/pmu/oem-batteries.md) for OEM Li-ion pack photos/part numbers and [`devices/drobo-b800fs/hardware-teardown/README.md`](../../devices/drobo-b800fs/hardware-teardown/README.md) for macro photos showing both the `CON5` Li-ion header and the adjacent vertical `CR2032` RTC holder on the `DroboPro MB V3.1` mainboard.

---

## 2. BeyondRAID: In Principle vs. In Practice

| Aspect | BeyondRAID **In Principle** (The Concept / Marketing) | BeyondRAID **In Practice** (Verified Binary & On-Disk Reality from `runesa.vxe`!) |
|---|---|---|
| **Mixed Drive Sizes** | *"Pop in any mix of drive sizes and get maximum protected capacity automatically — no RAID levels to pick!"* | Divides every physical disk into fixed **64 MiB Regions** (`RMMD`). `ZoneManager::SelectRegions` combines regions from different disks into **Zones** whose stripe width adapts to the number of drives still having free space at that capacity tier (e.g., 5-wide on bottom tiers, 3-wide on middle tiers, 2-wide mirrors on top tiers!). |
| **Thin Provisioning** | *"Presents one giant 16 TiB or 64 TiB drive that grows seamlessly when you swap in bigger disks."* | A flat, two-level indirect block map (**`CATLooku`** → 7-byte **`CATEntry`** per 4 KiB cluster: `18-bit ZoneNum` + `18-bit ClusterOffset`) translates any host LBA across the `64 TiB` LUN to a physical zone/cluster — unallocated clusters return zeros without consuming disk space. |
| **1-Drive & 2-Drive Redundancy (SDR / DDR)** | *"Survives any 1 or 2 drive failures automatically."* | **All 16 ARM Drobo models compile ZERO Reed-Solomon / Galois-Field math!** Single-disk redundancy uses Mirrors (`Mirrored`, `MStripe4`/`MStripe8`) + Horizontal XOR (`HStripe3..9`). Dual-disk redundancy uses 3-way mirrors (`Mirrored3`) + Corbett et al. **Row-Diagonal Parity (`XOR2DWindow`: `DRStripe4/5/6/8/10`)** using pure XOR (`mvXor`). **ONLY the MIPS64 `B1200i` compiles real `GF(2^8)` Reed-Solomon `PQStripe4..10`!** |
| **Why It Stops at 2 Drives (Even on 8-Bay & 12-Bay!)** | *"Double Disk Redundancy is the maximum."* | Hard architectural ceilings: `XOR2DWindow` RDP mathematically caps at `t = 2`, Marvell `mvXor` silicon has no GF multiplier, `ZoneTableEntry` only has a 1-bit SDR/DDR flag, and `t ≥ 3` requires ≥ 4–5 equal top-tier drives ([`why-two-drive-redundancy-limit.md`](why-two-drive-redundancy-limit.md)). |
| **Instant SDR ↔ DDR & Background Expansion** | *"Click Dual Disk Redundancy and keep working!"* | **Lazy background relayout (`LayoutManager::RelayoutDiskFull`):** Toggling DDR flips the pack policy immediately so *new* zones allocate as DDR, while existing SDR zones migrate slowly in the background (producing mixed-mode packs where old `HStripe5` and new `DRStripe5` zones coexist!). |
| **Self-Healing & Data Scrubbing** | *"Automatically heals bad sectors while idle."* | `DataScrubber` reads zones, reconstructs unreadable sectors from parity, and executes `WriteData → Flush → ReadData` to force the HDD's firmware to reallocate pending bad sectors (replicated standalone in [`tools/hdd_sector_healer.py`](../../tools/hdd_sector_healer.py)!). |
| **Free-Space Reclamation (`ClusterScavenger`)** | *"Deleting files automatically frees capacity in BeyondRAID!"* | **Double-edged sword!** `runesa.vxe` actually parses your host filesystem's allocation bitmaps (`ext4` block bitmaps, `NTFS` `$Bitmap`, `HFS+` Allocation File) directly from below (`ClusterScavenger::ScavengeFromDSTs` + `Abub`) and unmaps freed clusters **in place** — which is why putting a pack back into a live Drobo after accidental deletion permanently destroys deleted files! |
| **mSATA Accelerator Cache (`5N`/`5N2`/`5D`/`Mini`)** | *"Hot Data Cache accelerates reads and writes."* | Our RE of `1,777` `BFC-rmrh` symbols ([`msata-bfc-cache.md`](msata-bfc-cache.md)) proved the mSATA SSD is **strictly read-accelerating / write-invalidated** — user data is **never** stranded exclusively on the mSATA SSD! (On 5D, its `DIS` sits at 4K-aligned `LBA 8`.) |
| **DAS vs. NAS Compatibility** | *"Move disk packs only between approved Drobo models."* | `99.65%` of BeyondRAID C++ code is identical across models! DAS adds an 8-sector (`4 KiB`) host LBA offset (**`TI0Z-MA`**) so GPT aligns cleanly, while `DiskPackManager::understandLayout()` artificially locks packs by `(LayoutMajor, LayoutMinor)` — which our **SuperCompatible** patch safely unlocks! |

---

## 3. How BeyondRAID & Drobo Software Change Across Every Model

| Model Family | Layout `Major/Minor` | Host FS | Max LUN | Parity Algorithms Compiled | `TI0Z-MA` Shift? | Management Software Wire Protocol |
|---|---|---|---|---|:---:|---|
| **`Drobo Gen2` / `Drobo S`** | `0 / 2..15` | `NTFS` / `HFS+` / `exFAT` | `2–16 TiB` | Mirrors + `HStripe` + `VStripe` + `DRStripe` (0 `PQStripe`) | Legacy / Yes | USB/FW/eSATA SCSI Mode Page `0x3A` + `0xEA` SysOp |
| **`DroboPro` / `B800i` / `B810i`** | `0 / 24` · `1 / 0..30` | Multi-LUN `NTFS`/`VMFS`/`HFS+` | `16–64 TiB` × LUNs | Mirrors + `HStripe3..9` + `DRStripe4..8` (0 `PQStripe`) | Yes (`0x3A`) | iSCSI (`TCP 3260`) + SCSI `0x3A` / `0x35` |
| **`Drobo FS` / `ProFS` / `B800fs`** | `2 / 6..12` | `ext4` (1–2× `16 TiB` vols) | `16 TiB` × 2 | Mirrors + `HStripe3..9` + `DRStripe4..8` + `MStripe8` (0 `PQStripe`) | No (NAS) | LAN `UDP 5002` + `TCP 5000` (XML `DRINASD`) + `TCP 5001` (**36-opcode binary `SledCommandThread` `0x03`/`0x04`**!) |
| **`Drobo 5N` / `5N2` / `B810n`** | `2 / 18` (`5N`), `2 / 19` (`5N2`), `2 / 21` (`B810n`) | `ext4` (`64 TiB` thin LUN) | `64 TiB` | Mirrors + `HStripe3..9` + `DRStripe4..8` (0 `PQStripe`) | No (NAS) | LAN `UDP 5002` + `TCP 5000` + `TCP 5001` (`104` `<CmdID>`s) + `rsync` DroboDR (`873`) |
| **`Drobo 5D` / `5D3` / `Mini` / `5C` / `Gen3` / `8D`** | `0 / 34..38` | `NTFS` / `HFS+` / `APFS` / `exFAT` | `64 TiB` | Mirrors + `HStripe3..9` + `DRStripe4..8` (0 `PQStripe`) | **Yes (+8 sectors)** | USB 3.0 / TB SCSI Mode Page `0x3A` (24 subpages incl. `0x35` SMART temp/wear/RPM) + `0xEA` |
| **`Drobo B1200i` (`Gort`, MIPS64 BE)** | **`3 / 1` & `3 / 2`** | Multi-LUN SAN | `64 TiB` × LUNs | **ONLY Drobo with hardware `GF(2^8)` Reed-Solomon `PQStripe4..10`** (`cvmrc_raid6_recover_2datablocks`) + `DRStripe10`! | SAN LUN | iSCSI (`TCP 3260`) + Mgmt LAN |
| **`DroboShare` (`Sled`)** | *(Passthrough — no BeyondRAID!)* | Mounts attached USB Drobo (`NTFS`/`HFS+`/`ext3`) via `ufsd.ko` | Inherits USB Drobo | None (pure Linux bridge) | N/A | Binary `DRINETTM` v1 (`UDP 5002` + `TCP 5000`/`5001`, dropped in Official Dashboard `2.5.3`!) |

### How Official Drobo Software Worked (All 4 Layers)
1. **`DDService.exe` / `DDService64d` (Background System Service):** Runs as `SYSTEM`/`root`, handles raw USB/TB SCSI (`TrustedDataSCSIDriver.kext` / `DroboTBT.kext` on macOS, `IOCTL_SCSI_PASS_THROUGH_DIRECT` on Windows) and LAN `UDP 5002` ↔ `294 B` `DRINASD` callbacks → `TCP 5000/5001`, and serves the Qt/WPF GUI over localhost `TCP 127.0.0.1:50005` (`SkyPCManager`). See [`drobo-dashboard-complete-re.md`](../stock-firmware-analysis/drobo-dashboard-complete-re.md).
2. **`nasd` / `nasd-fugi` (On-Box NAS Daemon):** Bridges `TCP 5000/5001` XML `<TMCmd>` commands to Core 0 VxWorks over `SHMQueue` and manages Samba, AFP, DroboApps, and DroboDR (`rsync --daemon` on TCP `873`).
3. **`DroboApps` & `DroboAccess`:** `tgz` bundles extracted onto `/mnt/DroboFS/Shares/DroboApps` with `service.sh` lifecycle hooks; `DroboAccess` bundled OwnCloud `9.1.8` + `myDrobo` (`libpagekite.so` cloud tunnel, now permanently shut down).
4. **OpenDrobo Replacements:** Our [**OpenDrobo Web Dashboard + Android App**](../../dashboard/README.md) replace Official Drobo Dashboard across **every** model (including DroboShare!), with zero cloud phone-home and full support for both physical Drobos and our emulators!

---

## 4. Evolution Into OpenBeyondRAID: `Legacy BeyondRAID` → `OBR1` → `OBR2`

Understanding everything Drobo got **right** (effortless mixed-size pooling, bay-order independence, thin provisioning, hot-swap growth) AND everything Drobo got **wrong** (proprietary closed format, no end-to-end data checksums against silent bit-rot, in-place metadata updates needing a fragile Li-ion battery, 2-drive DDR ceiling even on 8/12-bay boxes, and `ClusterScavenger` hazards) leads directly to our clean **3-tier storage layout under `beyondraid/`**:

| Specification | Folder | Purpose & Design Philosophy | Key Technical Specs |
|---|---|---|---|
| **Original Legacy BeyondRAID** | [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) | **Read-only preservation & rescue** of real Drobo hardware disk packs ([Data Recovery Handbook](../guides/data-recovery.md)) | Parses real `DIS v19`, `RMMD`, `ZoneTabl`, `CATLooku`, `TI0Z-MA`, `HStripe`, `DRStripe` RDP, `hibHdr`/`J1`/`J2`, native `ext4`/`NTFS`/`HFS+`/`exFAT`, `R:\`/Finder/NBD mounting (`91/91` live hardware verified). |
| **`OBR1` (`OpenBeyondRAID v1`)** | [`beyondraid/open_beyondraid/`](../../beyondraid/open_beyondraid/README.md) | **Our clean-room open-source answer to classic BeyondRAID** (zero-dependency Python 3 + Virtual Drobo Playground; byte-compatible with Rust!) | Mixed-size free-space-weighted CoW allocation, A/B `OBR1SB01` superblocks (survives sudden AC pulls with **zero battery required!**), per-block `CRC32C` silent bit-rot self-healing, `GF(2^8)` RS `P+Q` (SDR/DDR), live atomic `SDR ↔ DDR` relayout, `TRIM`, R/W NBD (`250`-cycle chaos tested). |
| **`OBR2` (`OpenBeyondRAID v2`)** | [`beyondraid/open_beyondraid/OBR2/`](../../beyondraid/open_beyondraid/OBR2/README.md) → [`rust/`](../../rust/README.md) *(created by [`@ricotrevisan`](https://github.com/ricotrevisan))* | **Our next-gen build/take on how BeyondRAID *should* be engineered today** — breaking every hardware, speed, capacity, and redundancy ceiling of both Legacy BeyondRAID and `OBR1`! | Native Rust (`13.8 GB/s` hardware `CRC32C`, `6.4 GB/s` `SSSE3` SIMD `GF(2^8)`), **configurable `t = 1..=4` Cauchy RS (`SDR`/`DDR`/`TDR`/`QDR` surviving up to 4 dead drives!)**, `zstd`-compressed replicated CoW metadata trees with multi-chunk **`OBR2MFS2`** manifests scaling past `>100 TB`, cross-platform Linux/macOS/Windows positional I/O & advisory locking, R/W NBD & `ublk`, plus the strictly read-only 5D daemon & native GPUI Hardware Bench! |

---

## See Also
- [**Hardware-Free Data Recovery Handbook (`docs/guides/data-recovery.md`)**](../guides/data-recovery.md)
- [**BeyondRAID On-Disk Format (Byte-Verified Spec)**](on-disk-format.md) & [**Algorithms & Complete Math**](algorithms-and-math.md)
- [**Generative Allocation, Relayout & `ClusterScavenger` Internals**](allocation-relayout-and-scavenger-internals.md)
- [**Why Legacy BeyondRAID Capped at 2 Drive Failures**](why-two-drive-redundancy-limit.md)
- [**`OpenBeyondRAID v1` Spec (`open-beyondraid-v1-spec.md`)**](open-beyondraid-v1-spec.md) · [**`OpenBeyondRAID v2` Formal Spec (`open-beyondraid-v2-spec.md`)**](open-beyondraid-v2-spec.md) 🆕 & [**Running `OpenBeyondRAID` on Modern NAS Platforms**](../guides/openbeyondraid-nas-and-appliance.md)
