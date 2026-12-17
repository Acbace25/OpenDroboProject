# OpenDrobo Emulation Hub — Complete Guide for All 18 Drobo Models

**Emulate every Drobo ever built** — from the 4-bay **Drobo Gen2 / Mini / Gen3**, 5-bay **5N / 5N2 / 5D / 5D3 / 5C / FS / S**, 8-bay **8D / B800fs / B800i / B810n / B810i / DroboPro**, and 12-bay **MIPS64 B1200i**, to the **DroboShare ("Sled")** USB-to-NAS bridge — completely free, cross-platform (**Windows, macOS, Linux, Docker**), and with **zero external Python dependencies**.

- **Desktop GUI & Launchers:** [`emulation/README.md`](../../emulation/README.md)
- **VxWorks 6.8 & Tier 4 Armada XP Deep Dive:** [`vxworks-and-tier4-guide.md`](vxworks-and-tier4-guide.md)
- **Engineering Feasibility & 4-Tier Matrix:** [`../research/emulation-feasibility.md`](../research/emulation-feasibility.md)
- **Modern NAS / `OpenBeyondRAID` Appliance Guide:** [`../guides/openbeyondraid-nas-and-appliance.md`](../guides/openbeyondraid-nas-and-appliance.md)

---

## 1. Architecture — How All 5 Emulation Layers Fit Together

```mermaid
flowchart TB
    subgraph Clients["Real & Open-Source Management Clients"]
        OD["Official Drobo Dashboard 3.5.0<br/>(DDService.exe — Windows / macOS)"]
        WEB["OpenDrobo Web Dashboard<br/>(Auto-Hosted 127.0.0.1:8085)"]
        AND["OpenDrobo Android App"]
        DSC["tools/droboshare_client.py<br/>(Native sledd v1.1.2 Binary)"]
        BRW["Browser / Virtual Share<br/>(127.0.0.1:8089) + NBD"]
    end

    subgraph Emu["OpenDrobo Emulation Suite (emulation/)"]
        VD["VirtualDroboServer (18 Models)<br/>UDP 5002 -> 294B DRINASD TCP Callback<br/>TCP 5000 ESATMUpdate / TCP 5001 TMCmd"]
        VX["VxWorks 6.8 + runesa.vxe Shell<br/>(emulation/vxworks_emu.py)<br/>VXI2 27,921 syms + RTPI 10,464 syms"]
        T4["Tier 4 Armada XP (MV78460) MMIO Bus<br/>(emulation/tier4_armada_xp.py)<br/>UART0, UART2, TWSI0/1 PCA9555, GPIO, mvSata"]
        T1["Tier 1 TI MSP430F2252 & MSP430F2272 CPU<br/>(emulation/msp430_sim.py)<br/>Real PMU Machine Code (0xFFFE, USCI_A0 ISR)"]
        T2["Tier 2 Linux JFFS2 + qemu-arm-static<br/>(emulation/tier2_rootfs_harness.py)"]
        T3["Tier 3 ARM32 runesa.vxe Unicorn Oracle<br/>(emulation/tier3_unicorn_oracle.py)"]
    end

    subgraph Storage["Strictly Separated Storage Backends"]
        OBR["Mode A: OpenBeyondRAID v1 (OBR1)<br/>R/W Mixed-Drive CoW + CRC32C Playground"]
        LEG["Mode B: Legacy BeyondRAID (Dead Chassis)<br/>STRICTLY READ-ONLY Physical / .img Recovery"]
    end

    OD <--> VD
    WEB <--> VD
    AND <--> VD
    DSC <--> VD
    BRW <--> VD
    VD --> VX
    VX --> T4
    T4 -- "UART2 0xF1012200 <-> USCI_A0" --> T1
    VD --> OBR
    VD --> LEG
```

---

## 2. Complete 18-Model Emulation Matrix (Every Drobo Ever Made!)

Every model below is selectable in **both** the Desktop GUI (`emulation/virtual_drobo_gui.py`) and CLI (`python emulation/virtual_drobo.py --model <key>`):

| CLI `--model` | Drobo Hardware | Bays | CPU / OS Architecture | TI MSP430 PMU | Default Firmware | Wire Protocol / Notes |
|---|---|---:|---|---|---|---|
| **`5n`** | **Drobo 5N** (`Shockwave`) | 5 | Armada XP `MV78460` (`VxWorks 6.8` + `Linux 3.2.96`) | `MSP430F2252` (16 KiB) | `4.2.1-8.123.114095` | **✅ Live-verified in Official Drobo Dashboard `3.5.0`** (`DRINASD` + `ESATMUpdate` + `TMCmd`) |
| **`5n2`** | **Drobo 5N2** (`Shockwave2`) | 5 | Armada XP `MV78460` Dual-GbE + DroboDR | `MSP430F2252` (16 KiB) | `4.2.2-13.45.114559` | **✅ Native Official Drobo Dashboard `3.5.0` LAN discovery** |
| **`5d`** | **Drobo 5D** (`Tinkerbell`) | 5 | Armada XP `MV78460` USB 3.0 / TB1 (`VxWorks 6.8`) | `MSP430F2252` (16 KiB) | `4.2.3-8.125.114320` | Virtual LAN bridge (OpenDrobo Web Dashboard + VxWorks console + `OBR1`/Legacy RO) |
| **`5d3`** | **Drobo 5D3** (`Marvin`) | 5 | Armada XP `MV78460` USB-C / TB3 (`VxWorks 6.8`) | `MSP430F2252` (16 KiB) | `4.2.3-8.125.114320` | Byte-identical `MSP430F2252` PMU to `5D` + virtual LAN bridge |
| **`mini`** | **Drobo Mini** | 4 | Armada XP `MV78460` 4×2.5" + mSATA (`VxWorks 6.8`) | `MSP430F2252` (16 KiB) | `3.5.5-8.95.85483` | 4-bay dynamic front panel + virtual LAN bridge |
| **`5c`** | **Drobo 5C** (`4D`) | 5 | Armada XP USB-C (`VxWorks 6.8`) | **`MSP430F2272`** (32 KiB) | `4.2.3-8.125.114320` | Family B 32 KiB PMU (`0x8000`) + 5-bay virtual LAN bridge |
| **`gen3`** | **Drobo Gen3** (4-Bay USB3) | 4 | Armada XP USB 3.0 (`VxWorks 6.8`) | **`MSP430F2272`** (32 KiB) | `4.2.3-8.125.114320` | Family B 32 KiB PMU + 4-bay front panel |
| **`8d`** | **Drobo 8D** (`Gerty`) | 8 | Armada XP 8-Bay TB3 (`VxWorks 6.8`) | **`MSP430F2272`** (32 KiB) | `4.2.3-8.125.114320` | 8-bay dynamic front panel + `<mSlotCountExp>8</mSlotCountExp>` |
| **`b810n`** | **Drobo B810n** (`Kryten`) | 8 | Armada XP 8-Bay Dual-GbE NAS + DroboDR | **`MSP430F2272`** (32 KiB) | `4.2.2-13.45.114559` | 8-bay NAS (`DRINASD` + Official/OpenDrobo Dashboard) |
| **`b810i`** | **Drobo B810i** (`Heatwave`) | 8 | Armada XP 8-Bay Dual-GbE iSCSI SAN | **`MSP430F2272`** (32 KiB) | `2.0.1-13.10.95027` | 8-bay iSCSI SAN profile |
| **`b800fs`** | **Drobo B800fs** (`Fugitoid`) | 8 | Marvell `MV78200` (`VxWorks 5.5` + `Linux 2.6.22`) | Legacy MSP430 | `2.1.8-7.14.92218` | 8-bay NAS (`<mSlotCountExp>8</mSlotCountExp>`) |
| **`b800i`** | **Drobo B800i** | 8 | Marvell `MV78200` 8-Bay iSCSI SAN | Legacy MSP430 | `2.1.5-7.12.74292` | 8-bay iSCSI SAN profile |
| **`b1200i`** | **Drobo B1200i** | **12** | **MIPS64 Cavium Octeon** 12-Bay iSCSI SAN | Legacy MSP430 | `2.6.2-5.102.79055` | **12-bay 2×6 rack front panel** + `<mSlotCountExp>12</mSlotCountExp>` |
| **`fs`** | **Drobo FS** | 5 | Marvell `MV78100` 5-Bay Legacy NAS | Legacy MSP430 | `1.2.7-4.53.60092` | 5-bay legacy NAS profile |
| **`pro`** | **DroboPro** | 8 | Marvell ARM 8-Bay USB/FW800/iSCSI | Legacy MSP430 | `1.2.2-11.27.36792` | 8-bay DroboPro profile |
| **`s`** | **Drobo S** | 5 | ARM + FPGA (`VxWorks 6.3`) USB3/eSATA/FW800 | Legacy MSP430 | `2.1.5-10.17.56791` | 5-bay Drobo S profile |
| **`gen2`** | **Drobo Gen2** | 4 | ARM (`VxWorks 5.5`) 4-Bay USB2/FW800 | Legacy MSP430 | `1.4.2-1.252.45966` | 4-bay classic Drobo Gen2 profile |
| **`droboshare`** | **DroboShare ("Sled")** | 0* | Marvell `88F5182` (`Linux 2.6.12.6-arm1`, `sledd`) | **None** (immune!) | `1.1.2` | **Exact 7,539 B binary `ESAINFO` + `sledd` v1.1.2 TCP `5001`** (`GetConfig 0x0B`, `SetTime 0x11`, safe `.tds` dry-run!) |

*\*DroboShare has no internal bays — it bridges USB Drobo DAS units onto LAN.*

---

## 3. Worked Examples & Methods (Copy-Paste Ready)

### Example 1 — Launch Desktop GUI & See Your Emulated Drobo in Official Drobo Dashboard `3.5.0`
```powershell
# Windows (1-click):
emulation\launchers\launch_windows.bat

# macOS (1-click):
open emulation/launchers/launch_macos.command

# Linux (Desktop GUI, auto-falls back to CLI if headless):
./emulation/launchers/launch_linux.sh
```
1. Pick **`5n`** (or **`5n2`** / **`b810n`** / **`b800fs`**) from **Model Profile** and click **`▶ Start Emulated Drobo`**.
2. Open **Official Drobo Dashboard `3.5.0`** → your virtual Drobo appears automatically via UDP `5002` → 294-byte `DRINASD\0` TCP callback!
3. Click **`Web Dashboard (8085)`** to open the auto-hosted OpenDrobo Web Dashboard, OR click **`Virtual Share (8089)`** to browse live `OBR1` pool metadata & stripes in your browser!
4. Use the **`vxworks>`** command bar right inside the GUI (`i`, `lkup pmu`, `pmu V`, `setWatermarks 8000 9200`, `mmio read 0xF1012214`).

### Example 2 — Emulate Any Specific Model Headless from CLI (with NBD + Virtual File Share)
```bash
# 12-bay Drobo B1200i with live R/W NBD (port 10810) and HTTP Virtual Share (port 8089):
python emulation/virtual_drobo.py --model b1200i --dir ./b1200i_pool --bay-sizes 2,3,4,6,4,6 --nbd-port 10810 --webdav-port 8089

# Native binary DroboShare ("Sled") emulator — test tools/droboshare_client.py with ZERO hardware!
python emulation/virtual_drobo.py --model droboshare --host 127.0.0.1 --no-pmu-sim
# In a second terminal:
python tools/droboshare_client.py info 127.0.0.1
```

### Example 3 — Dead-Chassis Legacy BeyondRAID Auto-Detect (STRICTLY READ-ONLY)
If your physical Drobo died, plug the surviving drives into any SATA/USB dock (or pass `.img` clones) and expose them inside **both** Official Drobo Dashboard and OpenDrobo Web Dashboard with **zero writes possible**:
```bash
# Auto-detect plugged-in physical BeyondRAID disks (run as Admin / sudo):
python emulation/virtual_drobo.py --legacy-auto --nbd-port 10809 --webdav-port 8089

# Or from disk .img clones:
python emulation/virtual_drobo.py --legacy-disks disk0.img disk1.img disk2.img --nbd-port 10809
```

### Example 4 — Tier 1 `MSP430F2252` & `MSP430F2272` PMU Firmware Verification
```bash
# Verify Stock v122 (auto-boots, 2 FCTL3 unlocks) vs Immortal PMU v124 (stays OFF, 0 unlocks, live UART 'V' = 1.0.0x307C):
python emulation/msp430_sim.py --image devices/drobo-5n/firmware/pmu/PMU_Full_v307a.txt
python emulation/msp430_sim.py --immortal --power-on stay-off

# Python API for Family B (MSP430F2272: 5C / Gen3 / 8D / B810n / B810i — 32 KiB 0x8000 + 1 KiB SRAM):
python -c "from emulation.msp430_sim import Msp430F2252Sim, parse_srec_bytes; print('Family A & B ready!')"
```

### Example 5 — Tier 2 Linux Rootfs Audit & Tier 3 ARM32 `runesa.vxe` Oracle
```bash
# Tier 2: Audit 30 MiB LXFS (rootfs.jffs2) inside any 5N/5N2 .tdf in ~40 ms + generate qemu-arm-static Docker kit:
python emulation/tier2_rootfs_harness.py devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf --out-dir ./tier2_kit

# Tier 3: Resolve 10,464 real ARM32 runesa.vxe symbols & verify understandLayout / InLabMode prologues:
python emulation/tier3_unicorn_oracle.py devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf
```

### Example 6 — VxWorks 6.8 Shell & Tier 4 Armada XP Dual-CPU Co-Emulation
See [**`vxworks-and-tier4-guide.md`**](vxworks-and-tier4-guide.md) for the complete VxWorks 6.8 + Tier 4 Armada XP walkthrough, register map, and QEMU C board compilation guide!

---

## 4. Automated Verification Suite

Every tier and protocol feature is covered by automated zero-dependency tests in CI:
```bash
python -W error -m unittest tools/test_msp430_sim.py tools/test_virtual_drobo.py tools/test_emulation_tiers.py tools/test_tier4_armada_xp.py tools/test_vxworks_emu.py -v
```
