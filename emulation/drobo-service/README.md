# Emulator #1 — Classic / Legacy Drobo Hardware & BeyondRAID Service (`emulation/drobo-service/`)

A standalone, zero-dependency, cross-platform (**Linux / Debian 13 ARMv7 on real Drobo hardware**, **Windows**, and **macOS**) native service & GUI built **purely around authentic classic/legacy Drobo hardware and Legacy BeyondRAID** — sitting inside [`emulation/`](../README.md) alongside Emulator #2 (our new `OpenBeyondRAID` Virtual Drobo)!

---

## How OpenDroboProject's Apps Divide Clearly

| App | Folder | What It Does |
|---|---|---|
| **Dashboard** *(Web + Android)* | [`dashboard/`](../../dashboard/README.md) | **One unified dashboard** with full support for **all Drobos — both real hardware AND both of our emulators**! |
| **Emulator #1 — Classic / Legacy Drobo (THIS APP)** | **`emulation/drobo-service/`** | **Pure classic Drobo stuff (zero `OpenBeyondRAID`):** Drives real mainline-Linux Drobo hardware (`george-debian-drobo-5n` I²C `PCA9555` 17-LEDs, staggered bay power, 30s PMU fan keepalive, `GPIO 40` power button), hosts strictly-RO Legacy BeyondRAID packs, and speaks Official Drobo LAN protocol across all 24 profiles! |
| **Emulator #2 — `OpenBeyondRAID` Virtual Drobo (+ Tier 1–4 QEMU)** | [`emulation/`](../README.md) & [`emulation/qemu/`](../qemu/README.md) | **Next-gen `OpenBeyondRAID` (`OBR1`) Virtual Drobo** R/W Playground (all 21 models, Official Dashboard `3.5.0` discovery) + **Tier 1–4 Real-Firmware QEMU `9.2.0`** booting real stock & custom Drobo firmware binaries! |
| **Recovery GUI/CLI & Rust Bench** | [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) · [`rust/opendrobo-app/`](../../rust/opendrobo-app/README.md) | Dedicated one-shot dead-chassis data extraction & `@ricotrevisan`'s native Rust `OBR1`/`OBR2` workbench. |

---

## What It Supports Across All 24 Drobo Models (`19` Released + `5` Unreleased)

1. **Mainline Linux Real Drobo Hardware Driver (`hardware_hal.py` — Built for [`george-debian-drobo-5n`](../../devices/drobo-5n/custom-linux/README.md)):**
   - **5 Drive Bay LEDs (`TWSI1 /dev/i2c-1 @ 0x20`, `PCA9555`, active-LOW):** Exact 2-bit encoding (`0=Yellow`, `1=Red`, `2=Green`, `3=Off`).
   - **10 Blue Capacity-Gauge LEDs (`TWSI0 /dev/i2c-0 @ 0x21`, `PCA9555`, active-HIGH):** Exact `VXI2` `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`.
   - **Staggered SATA Bay Power (`TWSI1 /dev/i2c-1 @ 0x23`, `PCA9555`):** 4-second staggered bay spin-up protecting the PSU.
   - **Power & Activity LEDs:** SoC `GPIO 28` (Power Green_n), `GPIO 35` (Power Red_n), `GPIO 26` (Activity LED_n).
   - **TI MSP430 PMU `UART2` (`/dev/ttyS2 @ 38400 8N1`, `flock`-serialized):** `V` (version), `Y` (status), `LT00`–`LT31` (master brightness PWM / Night Mode), 30-second **`FT16`–`FT31` fan keepalive** (countering PMU 1-min decay), and **`S`** clean rail power-off.
   - **`GPIO 40` Power Button Watchdog:** Polls active-HIGH `PMU PowerDownReq` → unpowers drive bays (`i2c-1 0x23 = 0x00`) → sends PMU `S` → invokes `systemctl poweroff`.
   - **Automatic Safe Dry-Run Fallback:** On non-Drobo Linux, Windows, or macOS hosts, hardware registers run safely in-memory without touching host I²C/GPIO hardware!
2. **Pure Legacy BeyondRAID Pack Host (`beyondraid_host.py` — Strictly Read-Only):**
   - Auto-detects physical Legacy BeyondRAID drives (`DIS`/`RMMD`/`ZoneTabl`/`CAT`/`J1`/`J2`/`hibHdr`, Layout Major `1`/`2`/`3`, `HStripe` + `DRStripe` RDP) or opens raw `.img` clones strictly read-only and mirrors real fill percentage & bay health onto the front-panel LEDs.
3. **Authentic Drobo LAN Protocol Responder (`drobo_protocol.py` — `UDP 5002` + `TCP 5000`/`5001`) + Local JSON API (`127.0.0.1:8095`):**
   - Exposes your mainline-Debian Drobo 5N (or any host PC holding a Legacy BeyondRAID pack) to **both Official Drobo Dashboard and OpenDrobo Web/Android Dashboards** with real bay status, capacity, PMU version, Blink Lights (`CmdID 20`), Brightness, and Graceful Power-Off (`CmdID 22`).

---

## Quick Start

### 1. Install on Mainline Debian 13 (`george-debian-drobo-5n` Real Drobo 5N/5N2 Hardware)
```bash
sudo bash emulation/drobo-service/systemd/install_debian_drobo5n.sh 5n
# Verify live status:
systemctl status opendrobo-legacy.service
curl -s http://127.0.0.1:8095/api/status
```

### 2. Cross-Platform CLI (Windows / macOS / Linux)
```bash
# List all 24 supported Drobo hardware profiles (released + unreleased):
python emulation/drobo-service/drobo_svc.py list-models

# Run cross-platform service with auto-detected Legacy BeyondRAID pack & REST API:
python emulation/drobo-service/drobo_svc.py run --model 5n --auto-detect-pack --http-port 8095

# Inspect a Legacy BeyondRAID .img pack strictly read-only:
python emulation/drobo-service/drobo_svc.py status --model 5d --disks disk0.img disk1.img disk2.img
```

### 3. Cross-Platform Desktop GUI (Windows / macOS / Linux)
```bash
python emulation/drobo-service/drobo_service_gui.py
```
Or double-click the platform launcher inside [`emulation/drobo-service/launchers/`](./launchers/):
- **Windows:** `launch_windows.bat`
- **macOS:** `launch_macos.command`
- **Linux:** `launch_linux.sh`
