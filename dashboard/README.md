# Open Drobo Dashboard (`dashboard/`)

Open-source cross-platform replacement for the discontinued Drobo Dashboard application, talking directly over our byte-verified LAN protocol (**UDP 5002 `DRINETTM` announce → TCP 5000 `<ESATMUpdate>` → TCP 5001 `<TMCmd>` XML**) with **zero Drobo cloud servers required**!

---

## Included Applications

| App | Platform & Stack | What It Does | Quick Start |
|---|---|---|---|
| **[`web/`](./web/README.md)** | **Windows / macOS / Linux / Mobile Browser**<br>*(Zero-dependency Python 3 stdlib + offline HTML/JS)* | **Full 6-tab self-hosted Control Center!** Auto-detects **Stock vs Custom `v1` vs `v2`** firmware and strictly locks/enables features; LAN Drobo scanner, live clickable Drobo 5N front panel, capacity & drive bays, SMB/AFP Shares (`CmdID 81`), DroboApps (`CmdID 77`), AC/Battery & CPU thermal sparklines, **17-LED Light Show Studio (`5x` turbo)**, Power/Clock/Read-Only/Export-JSON controls, Event Logs + Diagnostics, VxWorks Console + Raw `<TMCmd>` Explorer, Admin SSH guide, and built-in offline `.tdf` Verifier & `v1`/`v2` Builder! | Double-click [`web/launch_windows.bat`](./web/launch_windows.bat)<br>or run:<br>`py dashboard/web/opendrobo_web.py`<br>*(add `--lan` to open from your phone on Wi-Fi!)* |
| **[`android/`](./android/README.md)** | **Native Android 8.0+ (API 26–35)**<br>*(Kotlin + Jetpack Compose Material 3)* | **Standalone native Android app** — talks **directly** over Wi-Fi straight to your Drobo 5N (no PC server needed!) with automatic **Stock vs `v1` vs `v2`** firmware-tier detection & feature gating, live tap-to-paint Drobo 5N front panel, Status/Battery/Temps, Stock Clock Sync (`CmdID 82`), **17-LED Studio (`5x` turbo)**, VxWorks Console, and Demo v2 / Demo Stock switcher! | Open `dashboard/android/` in **Android Studio** and click **Run ▶** (see [`android/README.md`](./android/README.md)) |
| **[`reference/tsak/`](./reference/tsak/README.md)** | Python 3 CLI (`drobo_vitals.py`) | Community reference LAN vitals CLI & offline pcap replay parser (credit: `github.com/tsak`). | `py dashboard/reference/tsak/drobo_vitals.py <5N_IP>` |

---

## Related Documentation

- [**Drobo LAN Management Protocol (`docs/protocols/network-protocol.md`)**](../docs/protocols/network-protocol.md)
- [**DroboApps (52 Apps) & Dashboard 104-`<CmdID>` Catalog**](../docs/protocols/droboapps-and-dashboard-catalog.md)
- [**Drobo 5N Custom Firmware `v2` (All 17 LEDs + Persistent Admin SSH & `vxsh`)**](../devices/drobo-5n/custom-firmware/v2/README.md)
