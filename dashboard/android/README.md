# OpenDrobo Android Dashboard App (`dashboard/android/`)

A **native Kotlin + Jetpack Compose (Material 3) proof-of-concept Android app** (Android 8.0+ / API 26–35) that talks **directly from your Android phone over Wi-Fi straight to your Drobo 5N** — **zero PC server and zero Drobo cloud required!**

> **Want to use your phone RIGHT NOW without compiling an APK?**
> Run the zero-dependency Web UI on your Windows PC (`py dashboard/web/opendrobo_web.py --lan`) and open `http://<YOUR_PC_IP>:8085` in Android Chrome! This native app is for when you want a standalone Android APK with no PC running.

---

## What It Includes

- **Direct Native Wire Protocol (`DroboProtocol.kt`):**
  - Exact 306-byte UDP `5002` `DRINETTM` announce + TCP `5000` `<ESATMUpdate>` XML parser + TCP `5001` `cmd=0x07` login + `cmd=0x0A` `<TMCmd>` XML framing (`CmdID 26` Identify Blink, `CmdID 76` Night Mode, `CmdID 61` SysInfo, and `CmdID 51` `eCmdRunESACommand`), plus TCP `22` Admin SSH probe!
- **Interactive Dark Material 3 UI (`MainActivity.kt`):**
  - **Live Visual Drobo 5N Front Panel:** Tap any of the 5 vertical drive bays, 10 blue LEDs, Power LED, or right-hand Data Activity LED (`⇌`) to paint custom colors directly!
  - **Status Tab:** Model, Serial, Firmware, Uptime, AC/Battery Voltage (`showBattState` with red low-battery alert!), CPU/PMU/Fan temps (`showPMUTemps`), capability badges, and Drive Bays list.
  - **17-LED Studio Tab:** One-tap **APESHIT** show + presets (`cylon`, `vu-meter`, `rainbow-wave`, `disco`, `breathe`), **`0.25x–5.0x` Turbo Speed slider**, brightness slider, Apply Painted LEDs, and Stop & Restore Stock LEDs.
  - **VxWorks Console Tab:** Quick diagnostic chips + custom command runner for all 276 `runesa.vxe` commands.
  - **Offline Demo Mode:** Tap **Demo** to explore the full app without a Drobo connected.

---

## How to Build the `.apk` (Android Studio — Easiest)

1. Install **Android Studio** (Ladybug / 2024.2+ with JDK 17 & Android SDK 35).
2. Choose **File → Open…** and select `open-drobo-project/dashboard/android/`.
3. Let Gradle sync automatically (downloads Compose BOM & Coroutines from Maven Central).
4. Connect your Android phone via USB (with USB Debugging enabled) and click **Run ▶** — or choose **Build → Build Bundle(s) / APK(s) → Build APK(s)** to produce `app/build/outputs/apk/debug/app-debug.apk`.
5. Make sure your phone is connected to the **same private Wi-Fi subnet** as your Drobo 5N, enter your Drobo 5N IP (e.g. `192.168.0.112`), and tap **Connect**!

> **Build Verification Status:** Proof-of-concept Kotlin/Compose source aligned 1:1 with the live-verified Python protocol (`tools/drobo5n-leds/drobo5n_leds.py` & `dashboard/reference/tsak/drobo_vitals.py`). Gradle APK compilation requires Android Studio / Android SDK 35 (not pre-installed in this offline environment). Provided AS-IS under GNU GPL-3.0 with no warranty.
