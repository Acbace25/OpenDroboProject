# Open Drobo Dashboard (`dashboard/`)

Open-source cross-platform companion & replacement for the discontinued Drobo Dashboard application, talking directly over our byte-verified LAN protocol (**UDP 5002 `DRINETTM` announce → TCP 5000 `<ESATMUpdate>` → TCP 5001 `<TMCmd>` XML**) AND local USB 3.0 / Thunderbolt SCSI (**Mode Page `0x3A` + `0xEA` SysOps**) with **zero Drobo cloud servers required**!

> [!NOTE]
> **100% Compatible with Official Drobo Dashboard:** Both the OpenDrobo Web Dashboard and OpenDrobo Custom Firmware (`v1`/`v2`/`v3`) run cleanly **side-by-side** with the official Drobo Dashboard app without replacing, breaking, or interfering with it!

<img width="1901" height="936" alt="image" src="https://github.com/user-attachments/assets/fdb36c84-aca6-4925-af02-ce3d904e61ef" />
<img width="1882" height="945" alt="image" src="https://github.com/user-attachments/assets/0fbb7b10-e7d6-4685-83d5-791b332d5507" />
<img width="1894" height="916" alt="image" src="https://github.com/user-attachments/assets/7a2ed5f0-2851-4942-b470-214657bdf166" />




---

## Included Applications

| App | Platform & Stack | What It Does | Quick Start |
|---|---|---|---|
| **[`web/`](./web/README.md)** | **Windows / macOS / Linux / Mobile Browser**<br>*(Zero-dependency Python 3 stdlib + offline HTML/JS)* | **Full 6-tab self-hosted Control Center for BOTH Drobo 5N (LAN) & Drobo 5D / DAS (USB 3.0 / Thunderbolt)!** Auto-detects **Stock vs Custom `v1` vs `v2`/`v3` vs Local DAS SCSI (`Mode Page 0x3A`)** and strictly gates features; LAN + local USB/TB scanner, live clickable front panel, capacity & drive bays (incl. `mSATA SSD`), SMB/AFP Shares (`81`), DroboApps (`77`), AC/Battery & CPU thermal sparklines, **17-LED Light Show Studio (`5x` turbo)**, Power/Clock/Read-Only/Export-JSON controls, Event Logs + Diagnostics, VxWorks Console + Raw `<TMCmd>` & **SCSI Mode Page `0x3A` Explorers**, Admin SSH & UPS guide, and **17-Device Auto-Selecting `.tdf` CRC Verifier & Custom `v1`/`v2`/`v3` Builder** (`4.3.0`/`4.3.1` permanently blocked)! | Double-click [`web/launch_windows.bat`](./web/launch_windows.bat)<br>*(Right-click → Run as administrator for local USB/TB Drobo 5D DAS SCSI!)*<br>or run:<br>`py dashboard/web/opendrobo_web.py` |
| **[`android/`](./android/README.md)** | **Native Android 8.0+ (API 26–35)**<br>*(Kotlin + Jetpack Compose Material 3)* | **Standalone native Android app** — talks **directly** over Wi-Fi straight to your Drobo 5N (no PC server needed!) with automatic **Stock vs `v1` vs `v2`/`v3`** firmware-tier detection & feature gating, live tap-to-paint Drobo 5N front panel, Status/Battery/Temps, Stock Clock Sync (`CmdID 82`), **17-LED Studio (`5x` turbo)**, VxWorks Console, and Demo v2 / Demo Stock switcher! | Open `dashboard/android/` in **Android Studio** and click **Run ▶** (see [`android/README.md`](./android/README.md)) |
| **[`reference/tsak/`](./reference/tsak/README.md)** | Python 3 CLI (`drobo_vitals.py`) | Community reference LAN vitals CLI & offline pcap replay parser (credit: `github.com/tsak`). | `py dashboard/reference/tsak/drobo_vitals.py <5N_IP>` |

---

## Related Documentation

- [**Drobo LAN Management Protocol (`docs/protocols/network-protocol.md`)**](../docs/protocols/network-protocol.md)
- [**DroboApps (52 Apps) & Dashboard 104-`<CmdID>` Catalog**](../docs/protocols/droboapps-and-dashboard-catalog.md)
- [**Drobo 5N Custom Firmware `v3` (Hardened + 60s Boot Cylon + UPS/SSH + All 17 LEDs)**](../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md)
- [**Drobo 5N Modding & Extending Guide (`MODDING-GUIDE.md`)**](../devices/drobo-5n/custom-firmware/MODDING-GUIDE.md)
