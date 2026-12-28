# OpenDrobo Android Dashboard App (`dashboard/android/`)

A **native Kotlin + Jetpack Compose (Material 3) Android app** (Android 8.0+ / API 26–35) that talks **directly from your Android phone over Wi-Fi straight to your Drobo 5N** — **zero PC server and zero Drobo cloud required!**

> **Want to use your phone RIGHT NOW without compiling an APK?**
> Run the zero-dependency Web Dashboard on your Windows PC (`py dashboard/web/opendrobo_web.py --lan`) and open `http://<YOUR_PC_IP>:8085` in Android Chrome! This native app is for when you want a standalone Android APK with no PC running.

---

## What It Includes

- **Direct Native Wire Protocol (`DroboProtocol.kt`):**
  - Exact 306-byte UDP `5002` `DRINETTM` announce + TCP `5000` `<ESATMUpdate>` XML parser + TCP `5001` `cmd=0x07` login + `cmd=0x0A` `<TMCmd>` XML framing (`CmdID 26` Identify Blink, `CmdID 76` Night Mode, `CmdID 82` Clock Sync, `CmdID 61` SysInfo, and `CmdID 51` `eCmdRunESACommand`), plus TCP `22` Admin SSH probe!
- **Automatic Firmware Tier & Model Detection (`FirmwareTier`):**
  - Detects **Stock Official Firmware (`STOCK`)**, **OpenDrobo `ODP-CF` (`IMMORTAL`, `SUPERCOMPATIBLE`, `EXTRAS`)**, and **`VIRTUAL OBR1` (OpenDrobo Virtual Drobo Emulator)**!
  - Displays a color-coded firmware tier badge in the top bar and strictly locks/disables custom LED painting, the 17-LED Studio, Battery/PMU telemetry, and VxWorks Console when connected to **Stock Official Firmware** — while keeping live Monitoring, Drive Bays, Blink Identify, Night Mode, and **Sync Clock (`CmdID 82`)** working on Stock!
- **PC/5D LAN Relay Mode (`v2.2+`, Control USB/TB Drobo `5D`/`5D3`/`8D`, DroboShare & Virtual Drobos From Your Phone!):**
  - Tap **`PC/5D Relay`** (or enter `http://<PC_IP>:8085`) to connect through a PC running `opendrobo_web.py --lan` — automatically discovers your USB/Thunderbolt **Drobo 5D** (or append `#<NAS_IP>` for any LAN unit, DroboShare, or Virtual Drobo) and lets you monitor bays/capacity, Blink, Night Mode, Sync Clock, and run console commands from Android!
- **Multi-Drobo Fleet Switcher Tab (`v2.4` 🆕):**
  - Dedicated 4th bottom-navigation **`Fleet`** tab (`FleetSection`) lets you save multiple Drobos (LAN `5N`/`5N2`/`B810n`/`B800fs`, Virtual Drobo, or `http://<PC_IP>:8085` PC/5D Relays), run live **`Probe All`** reachability & status checks across your entire fleet, and switch active units with one tap!
- **Interactive Dark Material 3 UI (`MainActivity.kt`):**
  - **Dynamic 4 / 5 / 8 / 12-Bay Visual Drobo Front Panel:** Automatically renders 4-bay (`Mini`/`Gen3`/`Gen2`), 5-bay (`5N`/`5N2`/`5D`/`5C`/`5D3`), 8-bay (`B800fs`/`B810n`/`B810i`/`8D`), or 12-bay (`B1200i`) drive bays from `<mSlotCountExp>` — tap any drive bay, 10 blue LEDs, Power LED, or Activity LED `⇌` to paint custom colors directly!
  - **4 Bottom-Nav Tabs:** **Status** (detected firmware tier, Model, Serial, Firmware, Uptime, AC/Battery Voltage `showBattState`, CPU/PMU/Fan temps `showPMUTemps`, capability badges, Drive Bays), **17-LED Studio** (one-tap **APESHIT** + presets, `0.25x–5.0x` Turbo Speed, brightness, painter — cleanly locked on Stock), **VxWorks Console** (276 `runesa.vxe` commands — cleanly locked on Stock), and **Fleet** (saved multi-Drobo list, live `Probe All`, 1-tap switch).
  - **Offline Demo Switcher:** Tap **`Virtual 8-Bay`** (`Drobo B810n` `OBR1` + `DRStripe8`), **`ODP-CF 5N`**, or **`Demo Stock`** to preview unlocked vs locked UI states without hardware connected.

---

## 1-Click Download & Install (No Android Studio Needed!)

Every push to `main` and every tagged release automatically builds a **ready-to-install `OpenDrobo-Dashboard-android.apk`** via GitHub Actions ([`.github/workflows/android-apk.yml`](../../.github/workflows/android-apk.yml) & [`.github/workflows/release.yml`](../../.github/workflows/release.yml)):

1. Open the repository's **GitHub Releases** page (either the latest `v1.56+` release or the rolling **`android-latest`** auto-build).
2. Download **`OpenDrobo-Dashboard-android.apk`** directly onto your Android phone (Android 8.0+ / API 26+).
3. Tap the `.apk` to install (allow *"Install unknown apps"* if prompted — signed cleanly with Gradle's debug keystore for zero-friction sideloading).
4. Connect your phone to the **same private Wi-Fi subnet** as your Drobo `5N` or `5N2`, enter its IP, and tap **Connect**! *(Now recognizes `[ODP-CF*]` custom firmwares on both `5N` and `5N2`!)*

---

## How to Build Locally (Android Studio)

1. Install **Android Studio** (Ladybug / 2024.2+ with JDK 17 & Android SDK 35).
2. Choose **File → Open…** and select `open-drobo-project/dashboard/android/`.
3. Let Gradle sync automatically (downloads Compose BOM & Coroutines from Maven Central).
4. Connect your Android phone via USB (with USB Debugging enabled) and click **Run ▶** — or choose **Build → Build Bundle(s) / APK(s) → Build APK(s)** to produce `app/build/outputs/apk/debug/app-debug.apk`.
5. Make sure your phone is connected to the **same private Wi-Fi subnet** as your Drobo 5N, enter your Drobo 5N IP (e.g. `192.168.0.112`), and tap **Connect**!

> **Build Verification Status (`v2.4`):** Compiled and published automatically on every push & tagged release via GitHub Actions (`JDK 17` + `Gradle 8.9` + `Android SDK 35`). `v2.1` fixed the Kotlin `return@repeat` `Read timed out` connection bug + Wi-Fi UDP 5002 binding; `v2.2` added **PC/5D LAN Relay Mode** (`http://<PC_IP>:8085`); `v2.3` added **dynamic 4/5/8/12-bay front panels**, `VIRTUAL OBR1` + modern `ODP-CF` badges, and an 8-bay Virtual Drobo B810n demo; **`v2.4`** adds the 4th bottom-nav **Fleet Switcher** tab (`Probe All` + 1-tap unit switch)! Provided AS-IS under GNU GPL-3.0 with NO WARRANTY.
