# OpenDrobo Web Dashboard (`dashboard/web/`)

A **zero-dependency, self-hosted web dashboard** that runs on any Windows, macOS, or Linux PC using Python 3's standard library — **no `pip install`, no Docker, no Drobo cloud servers, and no external CDN scripts!**

> **Works on Stock Firmware, Custom FW `v1`, AND Custom FW `v2`!**
> - **Stock Drobo 5N:** Live capacity, drive bay health/temps/serials, uptime, network info, DroboApps list, **Blink Identify** (`CmdID 26`), and **Toggle Night Mode** (`CmdID 76`).
> - **Custom FW `v1` / `v2`:** Adds live **AC & Backup Battery Voltage (`showBattState`)** with dead-battery alerts, **CPU/PMU/slot thermistors (`showPMUTemps`)**, full **17-LED Light Show Studio** (`apeshit` + 14 presets + `0.25x–5.0x` turbo speed + click-to-paint front panel!), and an **Interactive VxWorks Console (`vxsh`)** right in the browser!

---

## Quick Start on Windows (1 Click or 1 Command)

- **Double-click:** [`launch_windows.bat`](./launch_windows.bat)
- **Or from PowerShell / Terminal:**
  ```powershell
  # Local PC browser only (auto-opens http://127.0.0.1:8085):
  py dashboard/web/opendrobo_web.py

  # Also allow your Android/iOS phone on the same private home Wi-Fi to open it!
  py dashboard/web/opendrobo_web.py --lan --port 8085
  ```
- Click **Demo Mode** in the top bar to test every widget, light show, and console command offline with zero Drobo hardware!

---

## REST JSON API (Included for Scripting / Home Assistant)

| Method & Endpoint | JSON Body | Purpose |
|---|---|---|
| `GET /api/info` | *(none)* | Lists all 14 LED presets and active light-show state |
| `POST /api/status` | `{"host": "192.168.0.112"}` | Full live `<ESATMUpdate>`, `CmdID 61/30/77`, `v1`/`v2`/SSH probe, battery & temps (or `"demo"`) |
| `POST /api/show/start` | `{"host": "...", "preset": "apeshit", "speed": 2.0, "cycles": 0}` | Starts non-blocking background light show (`0.25x`–`5.0x` turbo!) |
| `POST /api/show/stop` | `{"host": "..."}` | Stops active light show & restores stock Drobo LEDs |
| `POST /api/leds/set` | `{"host": "...", "bays": [...], "blue_mask": 31, "power": "green", "activity": true, "brightness": 26}` | Paints custom static colors across all 17 front-panel LEDs |
| `POST /api/action` | `{"host": "...", "action": "identify"\|"night_mode"\|"dim"\|"restore", "value": 10}` | Sends stock/v2 quick actions |
| `POST /api/vxcmd` | `{"host": "...", "command": "showBattState"}` | Runs any of the 276 VxWorks `runesa.vxe` commands via `CmdID 51` |

> **Security Note:** Only use `--lan` on a private trusted home/lab network — never port-forward the dashboard or Drobo ports `5000–5002` to the public internet. Provided AS-IS under GNU GPL-3.0 with no warranty.
