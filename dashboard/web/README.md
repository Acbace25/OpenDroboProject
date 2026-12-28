# OpenDrobo Web Dashboard (`dashboard/web/`)

> [!NOTE]
> **Which OpenDrobo App Should I Use?**
> - **Dashboard (THIS APP — `dashboard/web/` + [`dashboard/android/`](../android/README.md)):** Full unified control center for **ALL Drobos — real hardware (`5N`, `5N2`, `5D`, `5D3`, `Mini`, `5C`, `B800fs`, `B810n`, `DroboShare`) AND both emulators** — including 17-LED Studio, VxWorks console, Power/Standby/Reboot, DroboDR Sync, Lifetime Stats, Custom `.tdf` Builder/Verifier, Android APK, and Virtual Drobo / `OBR1` Playground.
> - **Emulators ([`emulation/`](../../emulation/README.md)):** Two clear emulators — **Emulator #1 ([`emulation/drobo-service/`](../../emulation/drobo-service/README.md))** for pure classic Drobo hardware & Legacy BeyondRAID (`george-debian-drobo-5n` + Win/macOS/Linux), and **Emulator #2 ([`emulation/virtual_drobo_gui.py`](../../emulation/README.md) + [`emulation/qemu/`](../../emulation/qemu/README.md))** for the new `OpenBeyondRAID` (`OBR1`) Virtual Drobo & real-firmware QEMU `9.2.0`.
> - **Native Rust `OBR2` Bench ([`rust/opendrobo-app`](../../rust/opendrobo-app/README.md)):** Native macOS/Linux GPUI workbench by `@ricotrevisan` for high-speed Rust `OpenBeyondRAID` (`OBR1`/`OBR2`, 1–4 drive `SDR`/`DDR`/`TDR`/`QDR`) and strictly-RO remote 5D monitoring over Tailscale.

A **full-featured, zero-dependency, self-hosted web control center** for **BOTH Drobo 5N/5N2/B800fs/DroboShare (LAN)** and **Drobo 5D / 5D3 / Mini / 5C / Gen3 (Local USB 3.0 / Thunderbolt DAS)** using Python 3's standard library — **no `pip install`, no Docker, no Drobo cloud servers, and no external CDN scripts!**

> [!TIP]
> **100% Compatible with Official Drobo Dashboard:** OpenDrobo Web Dashboard (`v2.1`) and OpenDrobo Custom Firmware (`*-ODP-CF-*`) run cleanly side-by-side with the official Drobo Dashboard app without interfering with it!

### What's New in Web Dashboard `v2.1`
- **Dynamic 4 / 5 / 8 / 12-Bay Front Panels & BeyondRAID Profiles:** Automatically adapts the interactive front panel and drive table for 4-bay (`Mini`/`Gen3`), 5-bay (`5N`/`5N2`/`5D`/`5D3`/`5C`), 8-bay (`B800fs`/`B810n`/`B810i`/`8D`), and 12-bay (`B1200i` Layout `3/2` hardware `PQStripe` RAID-6) units — with live offline **Demo: Drobo B810n (8-Bay)** and **Demo: Drobo B1200i (12-Bay SAN)** modes!
- **1-Click Deep Firmware Preflight Audit (`/api/firmware/audit`):** Inspects any local repo or archive `.tdf` in Tab 6 (`SSH & Firmware`) — verifying TDIH header & segment CRCs, checking the pulled `4.3.0`/`4.3.1` blocklist, and running our **Tier 2 Little-Endian & Big-Endian JFFS2** auditor (`Zero Phone-Home /etc/hosts`, `/etc/opendrobo-release`, Boot Cylon script, and B1200i `/vxWorks` + `/usr/bin/iSCSITgt.out`) directly in the browser!
- **Issue #9 (`Linux 3.2.96` / `dri_dnas`) Sustained-Write Mitigation Card:** 1-click copyable `/var/opendrobo/rc.local` sysctl & queue-depth mitigation in Tab 3 (`Power & Safety`) for multi-TB SMB workloads on 5N / 5N2 / B810n.
- **Complete Local `.tdf` Inventory:** Automatically lists all shipped `5N`, `5N2`, and `5D` custom firmware and PMU `.tdf` images alongside stock bases.

---

## Drobo 5D / DAS Direct USB 3.0 & Thunderbolt Support (`drobo_das.py`)

When running on the same **Windows, Linux, or macOS** machine your Drobo 5D (or other DAS Drobo) is plugged into:
- **Click `Scan USB/TB (5D/DAS)`** in the top bar (or enter `das://\\.\PhysicalDriveN` on Windows, `das:///dev/sgX` on Linux, or `iokit:///dev/diskN` on macOS).
- **Windows Note:** Detecting plugged-in Drobo DAS drives works as a standard user (`IOCTL_STORAGE_QUERY_PROPERTY`), while live SCSI pass-through (`IOCTL_SCSI_PASS_THROUGH_DIRECT`, Mode Page `0x3A`/`0x35` + `0xEA` SysOps) requires **Administrator privileges** — simply **right-click [`launch_windows.bat`](./launch_windows.bat) → Run as administrator** (or launch PowerShell as Administrator)!
- **macOS Note:** Native zero-dependency **`IOKit` `SCSITaskDeviceInterface` ctypes bridge** (`_MacOsIOKitScsiSession` + `ioreg -r -c IOSCSIPeripheralDeviceNub -l` discovery) is built directly into [`drobo_das.py`](./drobo_das.py) for Apple Silicon & Intel Macs (pending final physical-Mac live hardware verification!).
- **Supported Live 5D / DAS Features:** Protected BeyondRAID Capacity bar, Drive Bays (`1–5` health, model, capacity, FW + **Subpage `0x35` SMART temp, SSD wear % & RPM**), Uptime & Backplane Temp (`Subpage 0x33`), Blink Identify (`SysOp 0x06`), Night Mode (`SysOp 0x08`), LED Dimming (`SysOp 0x18`), Clock Sync (`MODE SELECT Subpage 0x05`), Standby (`0x0D`), Safe Reboot (`0x03`), Safe Shutdown (`0x17`), User Event Log (`0x22`), **Raw SCSI Mode Page `0x3A` Explorer**, and JSON Export!
- Try **`Demo: Drobo 5D (USB 3.0 / TB DAS)`** in the Demo dropdown to preview DAS mode offline!

---

## Automatic Firmware Tier Detection & Feature Gating

When you connect to your Drobo 5N / 5N2, the dashboard automatically probes whether your unit is running **Stock Official Firmware**, **`*-ODP-CF-IMMORTAL_PMU`** (Hardened + 17-LED/Cylon), **`*-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE`**, or **`*-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`** (Full 17-LED + SuperCompatible + SSH/vxsh/UPS, plus legacy `v1`/`v2`/`v3` custom builds) — clearly badges the detected tier in the header & left rail, and strictly enables/locks features both visually in the UI **and** on the backend REST API (HTTP `403`):

| Feature | Stock Official FW | Custom FW `v1` | Custom FW `v2` (5-Bay) | Custom FW `v2` (Full 17-LED + SSH) |
|---|:---:|:---:|:---:|:---:|
| **Live Vitals, Capacity Bar, Drive Bays (1–5), Network (`CmdID 30`), Shares (`CmdID 81`), DroboApps (`CmdID 77`)** | ✓ | ✓ | ✓ | ✓ |
| **LAN Auto-Discovery Scanner (`UDP 5002` + `TCP 5000`) & Auto-Refresh (`5s/15s/30s`)** | ✓ | ✓ | ✓ | ✓ |
| **Stock Actions: Blink Identify (`26`), Night Mode (`76`), Stock Dimming (`8`), Sync Clock (`82`), Standby (`22`), Reboot (`21`), Shutdown (`23`), Event Logs (`91`/`83`), Raw `<TMCmd>` Explorer, JSON Export** | ✓ | ✓ | ✓ | ✓ |
| **10 Blue + Power + PWM Light Shows (`0.25x–5.0x` Turbo) & Live Battery/PMU/Thermal Sparklines** | 🔒 Locked | ✓ | ✓ | ✓ |
| **VxWorks Interactive Console (`CmdID 51`) & CLI Read-Only Mode (`readonly on/off`)** | 🔒 Locked | ✓ | ✓ | ✓ |
| **All 5 Drive Bay LED Control (`ledtest bays`)** | 🔒 Locked | 🔒 Locked | ✓ | ✓ |
| **17th Data Activity LED (`⇌`, GPIO 26 `hex14`)** | 🔒 Locked | 🔒 Locked | 🔒 Locked | ✓ |
| **Persistent Linux Admin SSH (`TCP 22` + `vxsh`)** | 🔒 Locked | 🔒 Locked | ✓ *(if SSH enabled)* | ✓ *(if SSH enabled)* |
| **Offline `.tdf` CRC Verifier & Custom `v1`/`v2` Firmware Builder** | ✓ *(local PC)* | ✓ *(local PC)* | ✓ *(local PC)* | ✓ *(local PC)* |

---

## Quick Start — Windows, macOS, Linux & Docker

- **Windows (1 click):** Double-click [`launch_windows.bat`](./launch_windows.bat) *(Right-click → Run as administrator for local USB/TB Drobo 5D DAS SCSI!)*
- **macOS (1 click, Apple Silicon & Intel):** Double-click [`launch_macos.command`](./launch_macos.command) *(first time: right-click → Open)* or download `OpenDrobo-Web-Dashboard-macos-arm64.zip` from GitHub Releases!
- **PowerShell / Terminal (Windows, macOS, Linux):**
  ```bash
  # Local browser only (auto-opens http://127.0.0.1:8085):
  python3 dashboard/web/opendrobo_web.py

  # Also allow your Android/iOS phone (or Android App 5D Relay Mode!) on private home Wi-Fi:
  python3 dashboard/web/opendrobo_web.py --lan --port 8085
  ```
- **Docker (Linux / UnRAID / Synology / Homelab 24/7):**
  - Physical Drobo fleet dashboard ([`Dockerfile`](./Dockerfile) + [`docker-compose.yml`](./docker-compose.yml)):
    ```bash
    docker compose -f dashboard/web/docker-compose.yml up -d --build
    ```
  - **Software-Defined Virtual Drobo 5N + Dashboard Appliance** ([`Dockerfile.virtual-drobo`](./Dockerfile.virtual-drobo) + [`docker-compose.virtual-drobo.yml`](./docker-compose.virtual-drobo.yml)):
    ```bash
    docker compose -f dashboard/web/docker-compose.virtual-drobo.yml up -d --build
    ```
- **Tab 9 — Virtual / `OBR1` Playground & Legacy Dead-Chassis RO View:** Connects to `emulation/virtual_drobo.py` (`127.0.0.1` or `demo-virtual` / auto-hosted from `emulation/virtual_drobo_gui.py`)) for interactive bit-rot injection, CRC32C self-healing scrubs, mixed-drive online bay expansion, simulated drive pull & rebuild, live `SDR ↔ DDR` relayout, live Tier 1 `MSP430F2252` UART queries, AND strictly read-only inspection of dead-Drobo Legacy BeyondRAID packs (`--legacy-auto`)!
- Use the **Demo Modes…** switcher in the header (**Demo: Custom v2**, **Demo: Custom v1**, **Demo: Stock Official FW**, **Demo: Drobo 5D DAS**) to preview every tab and test feature gating offline with zero hardware connected!

---

## 6 Built-In Tabs

1. **Overview & Storage:** Vitals grid, Protected BeyondRAID Capacity bar, Drive Bays table (Slots 1–5), inline SVG **Battery mV** & **CPU °C** sparklines (`v1+`), Network (`CmdID 30`), SMB/AFP Shares (`CmdID 81`), and DroboApps (`CmdID 77`).
2. **17-LED Studio:** Locked upgrade banner on Stock FW (keeping Stock Blink, Night Mode & Stock Dimming `CmdID 8` working!). On `v1`/`v2`: **LAUNCH APESHIT SHOW**, 14 clickable presets, `0.25x–5.0x` Turbo slider, PWM brightness slider, and Quick-Painter for bays, blue bar, power, and Activity `⇌`.
3. **Power & Safety:** Blink Identify (`5s`/`10s`/`30s`), Night Mode, Sync Clock (`CmdID 82`), Stock Dimming (`CmdID 8`), Standby (`22`), confirm-guarded Safe Reboot (`21`) & Safe Shutdown (`23`), `v1`/`v2`-gated Hardware Read-Only mode (`readonly on/off`), `wake-ssh` (`UDP 4999`), and **Download Full Diagnostics JSON Bundle**.
4. **Diagnostics & Logs:** Stock User Event Log (`CmdID 91`), System Event Log (`CmdID 83`), Firmware/OS metadata (`32`/`69`), plus `v1`/`v2`-gated one-click hardware diagnostics (`showBattState`, `showPMUTemps`, `batVoltHistory`, `cpuTempHistory`, `listSlots`, `SmartStatus`, `ledman`, `ledtest`, `version`).
5. **Console & `<TMCmd>`:** Interactive VxWorks Console (`CmdID 51`, Up/Down arrow history, locked on Stock) + **Raw `<TMCmd>` Explorer (`CmdID 0–103`)** with 12 verified presets.
6. **SSH & Firmware:** Live TCP 22 Admin SSH status & copyable commands (`ssh root@<IP>`, `vxsh`, `drobo-poweroff`, persistent `passwd`), **17-Device Auto-Selecting Firmware Catalog & CRC Verifier** (scans repo + local `DroboApps_Full` archive, permanently blocks pulled `4.3.0`/`4.3.1`), and an offline **Custom `v1`/`v2`/`v3 Hardened` `.tdf` Builder** (with 60s Boot-Time Speed-5 Cylon toggle; saves to `dashboard/web/builds/`, **never auto-flashes!**).

---

## REST JSON API (Scripting / Home Assistant)

| Method & Endpoint | JSON Body | Purpose |
|---|---|---|
| `GET /api/info` | *(none)* | Lists 14 LED presets, common `<TMCmd>` presets, local `.tdf` files & active show state |
| `POST /api/status` | `{"host": "192.168.0.112"}` | Full telemetry + `firmware_info` tier & feature gates (also accepts `"demo"`, `"demo-v1"`, `"demo-stock"`) |
| `POST /api/discover` | `{"subnet_hint": "192.168.0.112"}` | Fast parallel `/24` LAN scan (`UDP 5002` + `TCP 5000`) for Drobo 5N/5N2 NAS units |
| `POST /api/discover-das` | `{}` | Scans locally attached USB 3.0 / Thunderbolt Drobo DAS drives (5D, 5D3, Mini, 5C) |
| `POST /api/das/modepage` | `{"host": "das://\\\\.\\PhysicalDrive3", "subpage": 8}` | Reads any raw SCSI Mode Page `0x3A` subpage (`0x01`–`0x3A`) as hex + ASCII dump |
| `POST /api/show/start` | `{"host": "...", "preset": "apeshit", "speed": 2.0, "cycles": 0}` | Starts non-blocking background light show (`403 locked` on Stock FW) |
| `POST /api/show/stop` | `{"host": "..."}` | Stops active light show & restores stock Drobo LEDs |
| `POST /api/leds/set` | `{"host": "...", "bays": [...], "blue_mask": 31, "power": "green", "activity": true, "brightness": 26}` | Paints custom static LEDs (`403 locked` on Stock FW) |
| `POST /api/action` | `{"host": "...", "action": "identify"\|"night_mode"\|"stock_dim"\|"dim"\|"sync_time"\|"standby"\|"reboot"\|"shutdown"\|"wake_ssh"\|"readonly_on"\|"readonly_off"\|"restore", "value": 10}` | Sends Stock or `v1`/`v2` actions (`readonly_*` returns `403 locked` on Stock FW) |
| `POST /api/vxcmd` | `{"host": "...", "command": "showBattState"}` | Runs any of the 276 VxWorks commands via `CmdID 51` (`403 locked` on Stock FW) |
| `POST /api/tmcmd` | `{"host": "...", "cmd_id": 61, "params_xml": ""}` | Sends any raw TCP 5001 `<TMCmd>` (`CmdID 0–103`; blocks `51` on Stock FW) |
| `POST /api/export` | `{"host": "..."}` | Returns full JSON diagnostics bundle (`status` + `vxworks_diags`) |
| `POST /api/firmware/verify` | `{"rel_path": "devices/drobo-5n/...tdf"}` | Runs `tdf_pack.verify_tdf_bytes()` on a local repository `.tdf` |
| `POST /api/firmware/audit` | `{"rel_path": "devices/drobo-5n/...tdf"}` | Deep preflight audit: TDIH CRCs, `4.3.x` blocklist, & Tier 2 LE/BE JFFS2 hardening check |
| `POST /api/nas/tune` | `{"host": "...", "boot_preset": "cylon", "boot_duration": 60, "smb_max_protocol": "SMB2", "macos_fruit": true, "issue9_mitigation": true}` | Generates copyable `/var/opendrobo/boot_show.conf`, Samba `smb.conf` tuning (`SMB2`/`SMB3`/`vfs_fruit`), & Issue #9 `dri_dnas` `rc.local` + SSH command |
| `POST /api/firmware/build` | `{"device_id": "5n", "base_version": "4.2.1", "variant": "v3", "root_password": "opendrobo", "boot_cylon": true, "boot_cylon_secs": 60}` | Offline builds & verifies custom `v1`/`v2`/`v3` `.tdf` on known-good `4.2.1` ONLY (refuses non-5N and pulled/bad `4.3.0`/`4.3.1`!) into `dashboard/web/builds/` |

> **Security & Liability Notice:** Only use `--lan` on a private trusted home/lab network — never port-forward the dashboard or Drobo ports `5000–5002` to the public internet. The firmware builder only writes local `.tdf` files and never auto-flashes your device. Provided AS-IS under GNU GPL-3.0 with NO WARRANTY.
