# OpenDrobo Emulation Cookbook, Presets & "Do I Need Physical UART?" Guide

Complete hands-on reference for emulating **any Drobo model in any configuration** — covering all **21+ Drobo models**, **14 turnkey scenario presets**, **custom bay sizes & JSON configs**, **Stock vs. `ODP-CF` firmware tiers**, **Official Drobo Dashboard `3.5.0` LAN discovery**, **RFC 3720 iSCSI (`TCP 3260`)**, **Dead-Chassis Legacy BeyondRAID (RO)**, **Classic Drobo Service (`emulation/drobo-service/`)**, and **Live Real-Firmware QEMU `9.2.0` (`emulation/qemu/`)**.

---

## 1. Honest Answer: Do You Still Need Physical UART (`5N` / `5N2` / `5D` / `B800fs`)?

Short answer: **95% of development, firmware patching, and testing can now be done completely in emulation with ZERO soldering and ZERO physical UART cables** — across **all** Drobo models!

| What You Want To Do | Can Emulation Do It? | Do You Need Physical UART? | Exact Tool / Command |
|---|:---:|:---:|---|
| Verify custom `.tdf`/`.tds` CRCs, signatures & `4.3.x` blocklist | ✅ **100%** | ❌ No | `python tools/test_firmware_preflight.py -v` |
| Prove `MSP430F2252` / `F2272` / `F2132` Immortal PMU (`stay-off`, `'V'`, `0` `FCTL3` unlocks) | ✅ **100%** | ❌ No | `python emulation/msp430_sim.py --immortal --power-on stay-off` |
| Boot custom `5N` / `5N2` / `B800fs` Linux `LXFS.jffs2` (`/etc/hosts`, `rcS`, SSH, scripts) | ✅ **100%** | ❌ No | `python emulation/qemu/run_tier4_qemu.py verify-custom` |
| Test cross-compiled `5N` / `5N2` kernel `.ko` modules (`fuse.ko`, `ntfs.ko`, `hfsplus.ko`) | ✅ **100%** | ❌ No | `emulation/qemu/run_tier4_qemu.py linux` (`insmod`) |
| Test U-Boot `2009.08` + live `UART2 ↔ MSP430` handshake (`"1.0.0x307C"`) | ✅ **100%** | ❌ No | `python emulation/qemu/run_tier4_qemu.py uboot --with-pmu` |
| Boot Simultaneous Dual-OS AMP (`5N` `VxWorks 6.8` + `Linux 3.2.96-3` in 1 VM) | ✅ **100%** | ❌ No | `python emulation/qemu/run_tier4_qemu.py amp` |
| Boot B800fs `VxWorks 6.3` (`WIND 2.9`) + `Linux 2.6.22.18` + verify patched `LXFS` | ✅ **100%** | ❌ No | `python emulation/qemu/run_tier4_qemu.py b800fs --tdf <tdf>` |
| Prove Drobo 5D `runesa.vxe` patches have `0` `.rela.text` relocation hazards across arbitrary RTP bases | ✅ **100%** | ❌ No | `python -m unittest tools/test_5d_custom_tdf.py -v` |
| Install custom `.tdf` OR mainline Debian 13 (`ENVY.bin`) on **Drobo `5N` / `5N2`** | ✅ **100%** | ❌ **No!** *(Dashboard `.tdf` + solderless `ENVY.bin` + removable eUSB DOM!)* | [`generate_solderless_envy.py`](../../devices/drobo-5n/custom-linux/opendrobo-debian-kit/generate_solderless_envy.py) |
| Test Official Dashboard `3.5.0`, Web/Android Dashboard, iSCSI `3260`, DroboShare `sledd`, mixed drives, bit-rot, 1–2 drive drops | ✅ **100%** | ❌ No | `emulation/virtual_drobo.py` / `virtual_drobo_gui.py` |
| **First-ever silicon flash of a new `VxWorks`-only code patch on Drobo `5D` (no SSH!)** | ⚠️ **95%** *(QEMU + 3-base relocation proof first!)* | 💡 **Helpful safety net** *(5D also has a removable eUSB DOM you can restore on any PC in 30s!)* | Live crashlog visibility if real `PCA9555`/`USB3380` silicon behaves differently |
| **Unbricking a dead `MSP430` board (`0xF32C = 0x0000`) or dumping an unarchived NOR/boot ROM** | ❌ Hardware-only | 🔧 **Hardware (`SBW` / `J2`/`J3` / `CON5`)** | [`tools/msp430-pmu/`](../../tools/msp430-pmu/README.md) · [`tools/b800fs_dump_nor.py`](../../tools/b800fs_dump_nor.py) |

> **Practical Rule:** On **Drobo `5N` and `5N2`**, you **never** need to wire UART for custom firmware or Debian 13 (both have removable eUSB DOMs, Dashboard `.tdf` updates, SSH, and solderless `ENVY.bin`). On **Drobo `5D`**, emulation proves relocation safety and `VxWorks` boot ahead of time, and the removable eUSB DOM lets you recover on a PC in 30 seconds — wiring UART0 on 5D is purely an optional luxury for watching live crashlogs during first-time silicon bring-up of new `runesa.vxe` patches.

---

## 2. All 14 Built-In Turnkey Scenario Presets (`--preset <name>`)

List all 21 models or all 14 presets anytime:
```bash
python emulation/virtual_drobo.py --list-models
python emulation/virtual_drobo.py --list-presets
```

| Preset Name (`--preset`) | Model | Bays (MiB) | RAID | Firmware Tier | Protocols Enabled | Best For |
|---|---|---|---:|---|---|---|
| **`5n-home-sdr`** | Drobo 5N | `2,3,4,6` | SDR (1) | `virtual` | Official LAN + WebDAV `8089` | Instant Official Dashboard `3.5.0` demo |
| **`5n-full-ddr`** | Drobo 5N | `4,4,6,8,8` | **DDR (2)** | `extras` | Official LAN + NBD `10810` + WebDAV `8089` | 5-bay 2-drive-failure & R/W NBD testing |
| **`5n-stock-fw`** | Drobo 5N | `2,3,4,6` | SDR (1) | **`stock`** | Official LAN + WebDAV `8089` | Testing Web/Android Stock FW feature-locking (`CmdID 51` blocked!) |
| **`5n2-drobodr`** | Drobo 5N2 | `3,4,4,6,8` | **DDR (2)** | `extras` | Official LAN + WebDAV `8089` | Dual-GbE 5N2 + DroboDR testing |
| **`5d-usb-msata`** | Drobo 5D | `2,4,4,6,8` | **DDR (2)** | `supercompatible` | Web Dash + SCSI `0x3A`/`0x35` + **iSCSI `3260`** | Testing 5D DAS telemetry, Subpage `0x35` & SuperCompatible |
| **`5d3-tb3-ddr`** | Drobo 5D3 | `4,4,6,6,8` | **DDR (2)** | `supercompatible` | Web Dash + WebDAV `8089` | 5D3 TB3 DAS profile |
| **`mini-4bay-ssd`** | Drobo Mini | `2,2,4,4` | SDR (1) | `virtual` | Web Dash + WebDAV `8089` | Compact 4-bay front panel & 4-drive SDR/DDR |
| **`5c-usbc-sdr`** | Drobo 5C | `2,3,4,4` | SDR (1) | `immortal` | Web Dash + WebDAV `8089` | Family B `MSP430F2272` profile |
| **`b800fs-8bay-ddr`** | **Drobo B800fs** | `2,2,3,3,4,4,6,6` | **DDR (2)** | `extras` | **Official LAN** + WebDAV `8089` | 8-bay `MV78200` + `MSP430F2132` Official Dashboard demo |
| **`b810n-8bay-nas`** | **Drobo B810n** | `2,3,4,4,6,6,8,8` | **DDR (2)** | `extras` | **Official LAN** + WebDAV `8089` | 8-bay modern NAS Official Dashboard demo |
| **`b810i-8bay-iscsi`** | **Drobo B810i** | `2,3,4,4,6,6` | **DDR (2)** | `virtual` | Web Dash + **RFC 3720 iSCSI `3260`** | 8-bay iSCSI SAN testing |
| **`b1200i-12bay-san`** | **Drobo B1200i** | `2,2,2,3,3,3,4,4,4,6,6,6` | **DDR (2)** | `virtual` | Web Dash + **RFC 3720 iSCSI `3260`** | 12-bay MIPS64 rack SAN front panel & iSCSI |
| **`droboshare-sled`** | **DroboShare** | `2,3` | SDR (1) | `extras` | Native binary `sledd` v1.1.2 (Zero PMU) | Testing `tools/droboshare_client.py` & Web Dash OTA `.tds` |
| **`gen2-legacy-4bay`** | Drobo Gen2 | `2,2,4,4` | SDR (1) | `stock` | Web Dash + WebDAV `8089` | Legacy 4-bay Gen2 simulation |

---

## 3. Copy-Paste Configuration Recipes (Mix & Match Anything!)

### A. One-Command Preset Launches (With Auto-Hosted Web Dashboard)
```bash
# 1. Drobo 5N with 5 mixed bays, DDR (survives 2 dead drives), R/W NBD + Web Dashboard on :8085:
python emulation/virtual_drobo.py --preset 5n-full-ddr --with-web-dashboard

# 2. 8-Bay Drobo B800fs appearing LIVE in Official Drobo Dashboard 3.5.0:
python emulation/virtual_drobo.py --preset b800fs-8bay-ddr --with-web-dashboard

# 3. 12-Bay Drobo B1200i SAN with live RFC 3720 iSCSI on TCP 3260:
python emulation/virtual_drobo.py --preset b1200i-12bay-san --with-web-dashboard

# 4. Drobo 5N Stock Official Firmware (locks CmdID 51 to test Stock vs Custom UI gating):
python emulation/virtual_drobo.py --preset 5n-stock-fw --with-web-dashboard

# 5. Native Binary DroboShare ("Sled") — then query it with droboshare_client.py in a second terminal!
python emulation/virtual_drobo.py --preset droboshare-sled --host 127.0.0.1
python tools/droboshare_client.py info 127.0.0.1
```

### B. Custom Bay Geometries (`--bay-sizes` Shorthand & Overrides)
Every preset can be overridden with any CLI flag, and `--bay-sizes` accepts comma lists (`2,3,4,6`), multipliers (`8x4`), or mixed multipliers (`4x2,4x8`, `2M,4M,8M`):
```bash
# Eight identical 4 MiB bays on a Drobo B810n in DDR mode:
python emulation/virtual_drobo.py --model b810n --bay-sizes 8x4 --redundancy ddr --name "Lab-B810n-8x4"

# Wildly mixed 12-bay B1200i with iSCSI + NBD + Virtual Share:
python emulation/virtual_drobo.py --model b1200i --bay-sizes 4x2,4x4,4x8 --redundancy ddr --iscsi-port 3260 --nbd-port 10810 --webdav-port 8089

# Run TWO virtual Drobos side-by-side on custom ports (for Multi-Drobo Fleet Switcher testing!):
python emulation/virtual_drobo.py --preset 5n-home-sdr  --notify-port 5000 --cmd-port 5001 --discovery-port 5002
python emulation/virtual_drobo.py --preset b800fs-8bay-ddr --notify-port 5100 --cmd-port 5101 --discovery-port -1 --webdav-port 8090
```

### C. Save & Reuse Custom JSON Configurations (`--save-config` / `--config`)
Save any complex setup once (or via **Save / Load JSON Config...** inside `virtual_drobo_gui.py`):
```bash
# Save a custom B800fs config to disk:
python emulation/virtual_drobo.py --preset b800fs-8bay-ddr --bay-sizes 4x3,4x6 --name "My-B800fs-Lab" --save-config my_b800fs.json

# Relaunch that exact config anytime:
python emulation/virtual_drobo.py --config my_b800fs.json --with-web-dashboard
```

Example `my_b800fs.json`:
```json
{
  "bay_sizes": [3, 3, 3, 3, 6, 6, 6, 6],
  "cmd_port": 5001,
  "dir": "virtual_drobo_b800fs_lab",
  "discovery_port": 5002,
  "firmware_tier": "extras",
  "host": "0.0.0.0",
  "iscsi_port": null,
  "model": "b800fs",
  "name": "My-B800fs-Lab",
  "nbd_port": 10810,
  "notify_port": 5000,
  "pmu_sim": true,
  "redundancy": 2,
  "serial": null,
  "webdav_port": 8089
}
```

### D. Dead-Chassis Legacy BeyondRAID Mode (STRICTLY READ-ONLY)
Plug surviving drives from a dead Drobo into a USB/SATA dock (or point at `.img` clones) to bring your dead unit back into Official & OpenDrobo Dashboards + Read-Only NBD with zero writes possible:
```bash
# Auto-detect plugged-in physical BeyondRAID disks (Admin / sudo):
python emulation/virtual_drobo.py --legacy-auto --nbd-port 10809 --webdav-port 8089 --with-web-dashboard

# Mount .img clones strictly READ-ONLY:
python emulation/virtual_drobo.py --legacy-disks D:\DroboDump\disk0.img D:\DroboDump\disk1.img D:\DroboDump\disk2.img --nbd-port 10809
```

### E. Emulator #1 — Classic / Legacy Drobo Hardware Service (`emulation/drobo-service/`)
Pure classic Drobo daemon (zero `OpenBeyondRAID`) for **mainline Debian 13 on real Drobo 5N/5N2 hardware (`george-debian-drobo-5n`)** or Desktop GUI across all 24 profiles:
```bash
# Launch Classic Drobo Service Desktop GUI:
python emulation/drobo-service/drobo_service_gui.py

# Headless daemon on real Drobo 5N running Debian 13 (I2C PCA9555 LEDs + PMU fan + GPIO 40):
sudo bash emulation/drobo-service/systemd/install_debian_drobo5n.sh
```

### F. Tiers 1–4 Real-Firmware Verification & Live QEMU `9.2.0` Boots
```bash
# Tier 1: Boot real MSP430F2252 (5N/5N2/5D), MSP430F2272 (5C/8D/B810n), or MSP430F2132 (B800fs) PMU code:
python emulation/msp430_sim.py --immortal --power-on stay-off
python emulation/msp430_sim.py --chip f2132 --immortal

# 4-Tier Pre-Flash Verifier on ANY stock or custom .tdf / .tds:
python emulation/firmware_verifier.py devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf

# Tier 4 QEMU 9.2.0 — List all 25 SoC/machine profiles:
python emulation/qemu/run_tier4_qemu.py list-models

# Tier 4 QEMU 9.2.0 — Automated 4-stage live proof (5N Linux + VxWorks 6.8 + U-Boot↔MSP430 + Simultaneous Dual-OS AMP):
python emulation/qemu/run_tier4_qemu.py verify-all

# Tier 4 QEMU 9.2.0 — Live-boot ALL 4 custom ODP-CF firmwares (5N, 5N2, B800fs VxWorks 6.3 + Linux + JFFS2 mount, AND 5D!):
python emulation/qemu/run_tier4_qemu.py verify-custom

# Tier 4 QEMU 9.2.0 — Boot B800fs directly from ANY .tdf (zero hardware NOR dump needed!):
python emulation/qemu/run_tier4_qemu.py b800fs --os vxworks --tdf devices/drobo-b800fs/custom-firmware/B800FS-ODP-CF-SSH+HARDENED/B800FS-ODP-CF-SSH+HARDENED.tdf
python emulation/qemu/run_tier4_qemu.py b800fs --os linux   --tdf devices/drobo-b800fs/custom-firmware/B800FS-ODP-CF-SSH+HARDENED/B800FS-ODP-CF-SSH+HARDENED.tdf

# Tier 4 QEMU 9.2.0 — Boot Simultaneous Dual-OS AMP (VxWorks 6.8 UART0 + Linux 3.2.96-3 UART1 in one VM!):
python emulation/qemu/run_tier4_qemu.py amp --seconds 12
```

### G. Automated All-21-Model Torture & Unowned-Models Labs
```bash
# Run all 8 automated disk torture experiments across all 21 Drobo models (~6 seconds):
python emulation/all_drobos_disk_experiments.py

# Run exhaustive C(n,2) double-disk RDP proof across Mini (6), 5D (10), B800fs (28), & B1200i (6) + 17 unowned protocols:
python emulation/unowned_models_lab.py
```
