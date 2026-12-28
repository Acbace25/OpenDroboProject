# Emulator #1 — Classic / Legacy Drobo Hardware & BeyondRAID Service (`emulation/drobo-service/`)

A standalone, zero-dependency, cross-platform (**Linux / Debian 13 ARMv7 on real Drobo hardware**, **Windows**, and **macOS**) native service & GUI built **purely around authentic classic/legacy Drobo hardware and Legacy BeyondRAID** — sitting inside [`emulation/`](../README.md) alongside Emulator #2 (our new `OpenBeyondRAID` Virtual Drobo)!

---

## How OpenDroboProject's Apps Divide Clearly

| App | Folder | What It Does |
|---|---|---|
| **Dashboard** *(Web + Android)* | [`dashboard/`](../../dashboard/README.md) | **One unified dashboard** with full support for **all Drobos — both real hardware AND both of our emulators**! |
| **Emulator #1 — Classic / Legacy Drobo (THIS APP)** | **`emulation/drobo-service/`** | **Pure classic Drobo stuff (zero `OpenBeyondRAID`):** Drives real mainline-Linux Drobo hardware (`george-debian-drobo-5n` I²C `PCA9555` 17-LEDs, staggered bay power, 30s PMU fan keepalive, `GPIO 40` power button), hosts strictly-RO Legacy BeyondRAID packs, and speaks Official Drobo LAN protocol across all 24 profiles! |
| **Emulator #2 — `OpenBeyondRAID` Virtual Drobo (+ Tier 1–4 QEMU)** | [`emulation/`](../README.md) & [`emulation/qemu/`](../qemu/README.md) | **Next-gen `OpenBeyondRAID` (`OBR1`) Virtual Drobo** R/W Playground (all 21 models, Official Dashboard `3.5.0` discovery) + **Tier 1–4 Real-Firmware QEMU `9.2.0`** booting real stock & custom Drobo firmware binaries! |
| **Recovery GUI/CLI & Rust `OBR2` Bench** | [`beyondraid/recovery/`](../../beyondraid/recovery/README.md) · [`rust/opendrobo-app/`](../../rust/opendrobo-app/README.md) | Dedicated one-shot dead-chassis data extraction ([Data Recovery Handbook](../../docs/guides/data-recovery.md)) & `@ricotrevisan`'s native Rust `OBR1`/`OBR2` workbench. |

---

## What It Supports Across All 24 Drobo Models (`19` Released + `5` Unreleased)

1. **Mainline Linux Real Drobo Hardware Driver (`hardware_hal.py` — Built for [`george-debian-drobo-5n`](../../devices/drobo-5n/custom-linux/README.md) & [`opendrobo-debian-kit`](../../devices/drobo-5n/custom-linux/opendrobo-debian-kit/README.md)):**
   - **5 Drive Bay LEDs (`TWSI1 /dev/i2c-1 @ 0x20`, Backplane `U13` `PCA9555`, live-verified active-HIGH):** Exact physical slot order `(3, 2, 1, 0, 4)` and 2-bit encoding (`0=Off`, `1=Green`, `2=Red`, `3=Yellow`).
   - **10 Blue Capacity-Gauge LEDs (`TWSI0 /dev/i2c-0 @ 0x21`, `PCA9555`, active-HIGH):** Exact `VXI2` `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`.
   - **Staggered SATA Bay Power & Presence (`TWSI1 /dev/i2c-1 @ 0x23`, Backplane `U15` `PCA9555`):** 4-second staggered bay spin-up (`0x08 → 0x0C → 0x0E → 0x0F → 0x1F`) + active-LOW SATA Pin 6 presence detect (`reg 0x01`).
   - **Power & Activity LEDs (live-verified active-HIGH):** SoC `GPIO 28` (Power **Red**), `GPIO 35` (Power **Green**), `GPIO 26` (Activity LED).
   - **TI MSP430 PMU `UART2` (`/dev/ttyS2 @ 38400 8N1`, `flock`-serialized):** Sends **`K`** (`pmuCpuAwake`) at boot, plus `V` (version), `Y` (status), `LT00`–`LT31` (master brightness PWM / Night Mode), 30-second **`FT16`–`FT31` fan keepalive** (countering PMU 1-min decay), and **`S`** clean rail power-off.
   - **`GPIO 40` Power Button & `GPIO 32` AC-Fail Watchdog:** Polls active-HIGH `GPIO 40` (`PMU PowerDownReq`) & active-LOW `GPIO 32` (`PMU Panic` on AC loss / battery backup) → unpowers drive bays (`i2c-1 0x23 = 0x00`) → sends PMU `S` → invokes `systemctl poweroff`.
   - **Automatic Safe Dry-Run Fallback:** On non-Drobo Linux, Windows, or macOS hosts, hardware registers run safely in-memory without touching host I²C/GPIO hardware!
2. **Pure Legacy BeyondRAID Pack Host (`beyondraid_host.py` — Strictly Read-Only):**
   - Auto-detects physical Legacy BeyondRAID drives (`DIS`/`RMMD`/`ZoneTabl`/`CAT`/`J1`/`J2`/`hibHdr`, Layout Major `1`/`2`/`3`, `HStripe` + `DRStripe` RDP) or opens raw `.img` clones strictly read-only and mirrors real fill percentage & bay health onto the front-panel LEDs.
3. **Authentic Drobo LAN Protocol Responder (`drobo_protocol.py` — `UDP 5002` + `TCP 5000`/`5001`) + Local JSON API (`127.0.0.1:8095`):**
   - Exposes your mainline-Debian Drobo 5N (or any host PC holding a Legacy BeyondRAID pack) to **both Official Drobo Dashboard and OpenDrobo Web/Android Dashboards** with real bay status, capacity, PMU version, Blink Lights (`CmdID 20`), Brightness, and Graceful Power-Off (`CmdID 22`).

---

## Quick Start

### 1. Install on Mainline Debian 13 (Real Drobo 5N / 5N2 Hardware)

> **Haven't installed Debian 13 on your Drobo 5N / 5N2 yet?**
> Start with our [**OpenDrobo Enhanced Solderless Mainline Debian 13 Kit (`opendrobo-debian-kit/`)**](../../devices/drobo-5n/custom-linux/opendrobo-debian-kit/README.md) (extending [`george-debian-drobo-5n`](../../devices/drobo-5n/custom-linux/george-debian-drobo-5n/README.md)):
> - **Solderless `ENVY.bin` U-Boot setup** ([`generate_solderless_envy.py`](../../devices/drobo-5n/custom-linux/opendrobo-debian-kit/generate_solderless_envy.py)) — zero `J2` UART soldering, early `pmu K`, optional `--msata-boot` & `--rescue-button`, and 1-file `--restore-stock` revert!
> - **Drobo 5N2 (`Baymax 1.0`) Dual-GbE overlay** ([`drobo5n2-fixups.dtsi`](../../devices/drobo-5n/custom-linux/opendrobo-debian-kit/drobo5n2-fixups.dtsi)), **LED brightness / Night Mode** ([`drobo-brightness.sh`](../../devices/drobo-5n/custom-linux/opendrobo-debian-kit/drobo-brightness.sh)), and **Immortal PMU (`v124`)** pre-flash safety guide!

Once Debian 13 is running on your Drobo 5N or 5N2, install and enable this service with one command:
```bash
sudo bash emulation/drobo-service/systemd/install_debian_drobo5n.sh 5n   # or `5n2` for Drobo 5N2!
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
