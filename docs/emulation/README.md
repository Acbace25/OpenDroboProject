# OpenDrobo Emulation Hub — Complete Guide for All 21 Drobo Models

**Emulate every Drobo ever built** — from the 4-bay **Drobo Gen2 / Mini / Gen3**, 5-bay **5N / 5N2 / 5D / 5D3 / 5C / FS / S**, 8-bay **8D / 8N / B800fs / B800i / B810n / B810i / B820n / DroboPro / ProFS**, and 12-bay **MIPS64 B1200i**, to the **DroboShare ("Sled")** USB-to-NAS bridge — completely free, cross-platform (**Windows, macOS, Linux, Docker**), and with **zero external Python dependencies**.

- **Desktop GUI & Launchers:** [`emulation/README.md`](../../emulation/README.md)
- **Emulation Cookbook, 14 Turnkey Presets, JSON Configs & "Do I Need UART?" Guide:** [`cookbook-and-configs.md`](cookbook-and-configs.md) 🆕
- **All-Models Automated Virtual Disk & Torture Experiment Suite (`8/8 PASS` across 21 Models):** [`all-drobos-automated-disk-experiments.md`](all-drobos-automated-disk-experiments.md)
- **4-Tier Pre-Flash Firmware Verifier & Native SCSI / iSCSI (`TCP 3260`) Guide:** [`firmware-verification-and-scsi-guide.md`](firmware-verification-and-scsi-guide.md)
- **Unowned-Models Experimental Lab & QEMU GCC Verification Report:** [`unowned-models-experimental-lab.md`](unowned-models-experimental-lab.md)
- **VxWorks 6.8 & Tier 4 Armada XP (`+0x20000` MBus/MPIC + QEMU) Deep Dive:** [`vxworks-and-tier4-guide.md`](vxworks-and-tier4-guide.md)
- **All-Models Firmware & SoC RE Atlas (21 Models):** [`../stock-firmware-analysis/all-models-firmware-and-soc-re-atlas.md`](../stock-firmware-analysis/all-models-firmware-and-soc-re-atlas.md)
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
        VD["VirtualDroboServer (21 Models)<br/>UDP 5002 -> 294B DRINASD TCP Callback<br/>TCP 5000 ESATMUpdate / TCP 5001 TMCmd"]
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

## 2. Complete 21-Model Emulation Matrix (Verified from `DDService.exe` `0x004cf0e0`!)

Disassembling Official Drobo Dashboard `3.5.0` (`DDService.exe` `0x004afcf0` + switch table `0x004cf0e0` + `DNASAutoDiscoveryThread @ 0x00548d75`) proved two critical facts:
1. `DDService.exe` parses chars `[7..9]` of every 15-char serial via `strtol(..., 16)` to determine the exact Drobo hardware model.
2. **`DNASAutoDiscoveryThread` hard-whitelists ONLY the 8 NAS models below over LAN (`DRINASD`)** — Official Drobo Dashboard physically ignores USB/Thunderbolt DAS (`5D`, `5D3`, `Mini`, `5C`, `Gen3`, `8D`, `S`, `Gen2`) and iSCSI SAN (`B800i`, `B810i`, `B1200i`, `DroboPro`) over LAN `DRINASD`. Those 13 models work natively via **OpenDrobo Web Dashboard (`127.0.0.1:8085`)**, **`tools/droboshare_client.py`**, **Virtual Share (`8089`)**, and **`vxworks>`**!

| CLI `--model` | Drobo Hardware | Exact `DDService` Hex ID | Official Dashboard `3.5.0` LAN? | Bays | TI MSP430 PMU | Default Firmware |
|---|---|---:|---|---:|---|---|
| **`5n`** | **Drobo 5N** | `01A` | ✅ **Native LAN** | 5 | `MSP430F2252` | `4.2.1-8.123.114095` |
| **`5n2`** | **Drobo 5N2** | `023` | ✅ **Native LAN** | 5 | `MSP430F2252` | `4.2.2-13.45.114559` |
| **`b810n`** | **Drobo B810n** | `020` | ✅ **Native LAN** | 8 | **`MSP430F2272`** | `4.2.2-13.45.114559` |
| **`b800fs`** | **Drobo B800fs** | `00C` | ✅ **Native LAN** | 8 | Legacy MSP430 | `2.1.8-7.14.92218` |
| **`fs`** | **Drobo FS** | `007` | ✅ **Native LAN** | 5 | Legacy MSP430 | `1.2.7-4.53.60092` |
| **`profs`** | **DroboPro FS** | `009` | ✅ **Native LAN** | 8 | Legacy MSP430 | `1.2.7-4.53.60092` |
| **`8n`** | **Drobo 8N** *(rare/unreleased!)* | `024` | ✅ **Native LAN** | 8 | **`MSP430F2272`** | `4.2.2-13.45.114559` |
| **`b820n`** | **Drobo B820n** *(unreleased!)* | `027` | ✅ **Native LAN** | 8 | **`MSP430F2272`** | `4.2.2-13.45.114559` |
| **`5d`** | **Drobo 5D** | `017` | OpenDrobo Web Dash *(USB/TB DAS)* | 5 | `MSP430F2252` | `4.2.3-8.125.114320` |
| **`5d3`** | **Drobo 5D3** | `026` | OpenDrobo Web Dash *(USB-C/TB3 DAS)* | 5 | `MSP430F2252` | `4.2.3-8.125.114320` |
| **`mini`** | **Drobo Mini** | `019` | OpenDrobo Web Dash *(USB/TB DAS)* | 4 | `MSP430F2252` | `3.5.5-8.95.85483` |
| **`5c`** | **Drobo 5C** | `021` | OpenDrobo Web Dash *(USB-C DAS)* | 5 | **`MSP430F2272`** | `4.2.3-8.125.114320` |
| **`gen3`** | **Drobo Gen3** | `01D` | OpenDrobo Web Dash *(USB3 DAS)* | 4 | **`MSP430F2272`** | `4.2.3-8.125.114320` |
| **`8d`** | **Drobo 8D** | `022` | OpenDrobo Web Dash *(TB3 DAS)* | 8 | **`MSP430F2272`** | `4.2.3-8.125.114320` |
| **`b810i`** | **Drobo B810i** | `01C` | OpenDrobo Web Dash *(iSCSI SAN)* | 8 | **`MSP430F2272`** | `2.0.1-13.10.95027` |
| **`b800i`** | **Drobo B800i** | `00B` | OpenDrobo Web Dash *(iSCSI SAN)* | 8 | Legacy MSP430 | `2.1.5-7.12.74292` |
| **`b1200i`** | **Drobo B1200i** (`MIPS64`) | `010` | OpenDrobo Web Dash *(12-Bay SAN)* | **12** | Legacy MSP430 | `2.6.2-5.102.79055` |
| **`pro`** | **DroboPro** | `004` | OpenDrobo Web Dash *(USB/FW/iSCSI)* | 8 | Legacy MSP430 | `1.2.2-11.27.36792` |
| **`s`** | **Drobo S** | `005` | OpenDrobo Web Dash *(USB/eSATA/FW)* | 5 | Legacy MSP430 | `2.1.5-10.17.56791` |
| **`gen2`** | **Drobo Gen2** | `002` | OpenDrobo Web Dash *(USB2/FW800)* | 4 | Legacy MSP430 | `1.4.2-1.252.45966` |
| **`droboshare`** | **DroboShare ("Sled")** | `TDA` | `droboshare_client.py` + Web Dash | 0* | **None** | `1.1.2` (`sledd` binary) |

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
