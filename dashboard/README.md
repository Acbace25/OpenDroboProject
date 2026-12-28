# Open Drobo Dashboard (`dashboard/`)

Open-source cross-platform companion & replacement for the discontinued Drobo Dashboard application — with **full unified support for ALL Drobos (both real physical hardware AND both of our emulators inside [`emulation/`](../emulation/README.md))**, talking directly over our byte-verified LAN protocol (**UDP 5002 `DRINETTM` announce → TCP 5000 `<ESATMUpdate>` → TCP 5001 `<TMCmd>` XML**) AND local USB 3.0 / Thunderbolt SCSI (**Mode Page `0x3A` + `0xEA` SysOps**) with **zero Drobo cloud servers required**!

> [!TIP]
> **How OpenDroboProject's Apps Fit Together:**
> - **Dashboard (`dashboard/`, THIS FOLDER):** One unified control center (Web + Android) for **all Drobos** — real hardware (`5N`/`5N2`/`5D`/`5D3`/`Mini`/`5C`/`B800fs`/`B810n`/`DroboShare`) **and** both emulators.
> - **Emulators (`emulation/`):** Two clean emulators — **Emulator #1 ([`emulation/drobo-service/`](../emulation/drobo-service/README.md))** for **classic/legacy Drobo hardware & BeyondRAID** (including `george-debian-drobo-5n` Debian 13), and **Emulator #2 ([`emulation/virtual_drobo_gui.py`](../emulation/README.md) + [`emulation/qemu/`](../emulation/qemu/README.md))** for the **new `OpenBeyondRAID` (`OBR1`) Virtual Drobo** & real-firmware QEMU `9.2.0`.
> - **Recovery & `OBR2` Rust Bench:** [**Hardware-Free Data Recovery Handbook**](../docs/guides/data-recovery.md) ([`beyondraid/recovery/`](../beyondraid/recovery/README.md)) and [`rust/opendrobo-app/`](../rust/opendrobo-app/README.md) (native Rust `OBR1`/`OBR2` workbench by `@ricotrevisan`).

> [!NOTE]
> **100% Compatible with Official Drobo Dashboard:** Both the OpenDrobo Web Dashboard and OpenDrobo Custom Firmware (`v1`/`v2`/`v3`) run cleanly **side-by-side** with the official Drobo Dashboard app without replacing, breaking, or interfering with it!

<img width="1901" height="936" alt="image" src="https://github.com/user-attachments/assets/fdb36c84-aca6-4925-af02-ce3d904e61ef" />
<img width="1882" height="945" alt="image" src="https://github.com/user-attachments/assets/0fbb7b10-e7d6-4685-83d5-791b332d5507" />
<img width="1894" height="916" alt="image" src="https://github.com/user-attachments/assets/7a2ed5f0-2851-4942-b470-214657bdf166" />




---

## Included Applications

| App | Platform & Stack | What It Does | Quick Start |
|---|---|---|---|
| **[`web/`](./web/README.md)** | **Windows / macOS / Linux / Mobile Browser**<br>*(Zero-dependency Python 3 stdlib + offline HTML/JS)* | **Full 9-tab self-hosted `v2.1+` Control Center for BOTH Drobo NAS (`5N`/`5N2`/`B800fs`/`DroboShare`) & Drobo `5D`/DAS (USB 3.0 / Thunderbolt — Windows, Linux & native macOS `IOKit`)!** Includes **Multi-Drobo Fleet Switcher**, built-in **DroboDR (`rsyncd`) Sync Manager & Target Generator**, **NAS Boot LED / Samba / Issue #9 Tuning (`/api/nas/tune`)**, **Lifetime Biography `.zip` Uploader**, **Deep Firmware Preflight Audit (`/api/firmware/audit`)**, live clickable 4/5/8/12-bay front panel, **17-LED Light Show Studio (`5x` turbo)**, AC/Battery/CPU sparklines, VxWorks Console + Raw `<TMCmd>`/`0x3A` Explorers, and `.tdf` CRC Verifier & Builder (`4.3.0`/`4.3.1` permanently blocked)! | Double-click [`web/launch_windows.bat`](./web/launch_windows.bat)<br>*(Right-click → Run as administrator for local USB/TB Drobo 5D DAS SCSI!)*<br>or run:<br>`py dashboard/web/opendrobo_web.py` |
| **[`android/`](./android/README.md)** | **Native Android 8.0+ (API 26–35)**<br>*(Kotlin + Jetpack Compose Material 3)* | **Standalone native Android app (`v2.4`, auto-built `.apk` on every GitHub push & release!)** — talks **directly** over Wi-Fi straight to your Drobo `5N` / `5N2` / `B810n` / Virtual Drobo Emulator OR via PC Relay to USB/TB `5D`/`5D3`/`8D` & DroboShare! Features **4th bottom-nav Fleet Switcher tab (`Probe All` + 1-tap switch)**, **dynamic 4/5/8/12-bay front panel**, `VIRTUAL OBR1` & `ODP-CF` auto-detection, Status/Battery/Temps, Stock Clock Sync (`CmdID 82`), **17-LED Studio (`5x` turbo)**, VxWorks Console, and 5-bay/8-bay Demo modes! | Download **`OpenDrobo-Dashboard-android.apk`** from GitHub Releases (or build in Android Studio — see [`android/README.md`](./android/README.md)) |
| **[`reference/tsak/`](./reference/tsak/README.md)** | Python 3 CLI (`drobo_vitals.py`) | Community reference LAN vitals CLI & offline pcap replay parser (credit: `github.com/tsak`). | `py dashboard/reference/tsak/drobo_vitals.py <5N_IP>` |

---

## Related Documentation

- [**Drobo LAN Management Protocol (`docs/protocols/network-protocol.md`)**](../docs/protocols/network-protocol.md)
- [**DroboApps (52 Apps) & Dashboard 104-`<CmdID>` Catalog**](../docs/protocols/droboapps-and-dashboard-catalog.md)
- [**Drobo 5N Custom Firmware `v3` (Hardened + 60s Boot Cylon + UPS/SSH + All 17 LEDs)**](../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)
- [**Drobo 5N Modding & Extending Guide (`MODDING-GUIDE.md`)**](../devices/drobo-5n/custom-firmware/MODDING-GUIDE.md)
