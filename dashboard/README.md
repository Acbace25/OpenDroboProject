# Open Drobo Dashboard (`dashboard/`)

Open-source cross-platform replacement for the discontinued Drobo Dashboard application, talking directly over our byte-verified LAN protocol (**UDP 5002 `DRINETTM` announce → TCP 5000 `<ESATMUpdate>` → TCP 5001 `<TMCmd>` XML**) with **zero Drobo cloud servers required**!

---

## Included Applications

| App | Platform & Stack | What It Does | Quick Start |
|---|---|---|---|
| **[`web/`](./web/README.md)** | **Windows / macOS / Linux / Mobile Browser**<br>*(Zero-dependency Python 3 stdlib + offline HTML/JS)* | **Self-hosted local Web Dashboard!** Live visual clickable Drobo 5N front panel, live capacity & drive bays, AC & backup battery health (`showBattState` dead-battery alert!), CPU/PMU/slot temps, **17-LED Light Show Studio (`apeshit` + 14 presets + `5x` turbo + click-to-paint!)**, Blink Identify, Night Mode, **Interactive VxWorks Console**, and **Demo Mode**! | Double-click [`web/launch_windows.bat`](./web/launch_windows.bat)<br>or run:<br>`py dashboard/web/opendrobo_web.py`<br>*(add `--lan` to open from your phone on Wi-Fi!)* |
| **[`android/`](./android/README.md)** | **Native Android 8.0+ (API 26–35)**<br>*(Kotlin + Jetpack Compose Material 3)* | **Standalone native Android app** — talks **directly** over Wi-Fi straight to your Drobo 5N (no PC server needed!) with raw UDP `5002` + TCP `5000`/`5001` sockets, live tap-to-paint Drobo 5N front panel, Status/Battery/Temps tab, **17-LED Studio (`5x` turbo)**, VxWorks Console tab, and offline Demo Mode! | Open `dashboard/android/` in **Android Studio** and click **Run ▶** (see [`android/README.md`](./android/README.md)) |
| **[`reference/tsak/`](./reference/tsak/README.md)** | Python 3 CLI (`drobo_vitals.py`) | Community reference LAN vitals CLI & offline pcap replay parser (credit: `github.com/tsak`). | `py dashboard/reference/tsak/drobo_vitals.py <5N_IP>` |

---

## Related Documentation

- [**Drobo LAN Management Protocol (`docs/protocols/network-protocol.md`)**](../docs/protocols/network-protocol.md)
- [**DroboApps (52 Apps) & Dashboard 104-`<CmdID>` Catalog**](../docs/protocols/droboapps-and-dashboard-catalog.md)
- [**Drobo 5N Custom Firmware `v2` (All 17 LEDs + Persistent Admin SSH & `vxsh`)**](../devices/drobo-5n/custom-firmware/v2/README.md)
