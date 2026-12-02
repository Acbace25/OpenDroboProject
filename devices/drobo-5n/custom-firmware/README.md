# Drobo 5N Custom Firmware Releases (`devices/drobo-5n/custom-firmware/`)

Community-engineered, reproducible custom `.tdf` firmware builds for the **Drobo 5N ("Shockwave")**, packed and signed with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) (`imageKey = 0x18812005`, IEEE CRC-32) — **never touching U-Boot (`UBSW`) or the TI MSP430 PMU**.

> **100% Compatible with Official Drobo Dashboard:** All OpenDrobo custom firmware builds (`v1`, `v2`, `v3`) preserve the full stock Drobo Dashboard network protocol (`UDP 5002`, `TCP 5000/5001`), BeyondRAID storage engine, Samba file sharing, and manual update path — **official Drobo Dashboard and OpenDrobo Web Dashboard run cleanly side-by-side!**

> **Golden Rule Before Flashing ANY Custom `.tdf`:** Always keep a verified backup of your internal removable eUSB Flash DOM (`/bd0` FAT16), **NEVER use pulled/bad `4.3.0` or `4.3.1`** (always build on known-good `4.2.1`!), and test with **no irreplaceable data drives inserted** first!

| Release | Base Official FW | Verification Status | What It Adds / Changes |
|---|---|---|---|
| **[`v1/`](./v1/README.md)** | Stock `4.2.1` (`build_tag 0x007BBDAF`) | ✅ **LIVE-HARDWARE VERIFIED** on physical Drobo 5N (`4.2.1-8.123.114095`) via standard Drobo Dashboard manual update! | **Surgical 1-byte `CmdID 51` (`eCmdRunESACommand`) LAN unlock** (`0x1A` → `0xEA` in `HAManager::systemOperation`), unlocking all **276 internal `runesa.vxe` VxWorks console commands** (`ledseq`, `ledtest`, `ledLevel`, `ledman`, `toggleNightMode`, `showPMUState`, `showBattState`, `showPMUTemps`, `readonly`, `flash`, `help`, …) directly over Ethernet TCP `5001` — zero SSH, zero serial cable! |
| **[`v2/`](./v2/README.md)** | Stock `4.2.1` (`build_tag 0x007BBDAF`) | ✅ **LIVE-HARDWARE VERIFIED** on physical Drobo 5N (`4.2.1-8.123.114095`) — all 17 LEDs + Dropbear Admin SSH (`root`) + live `vxsh`! | Everything in `v1` **PLUS:**<br>1. **All 17 front-panel LEDs over LAN** (5 Drive Bays via `ledtest bays <hex14>` + 17th Data Activity LED `⇌` (`GPIO 26`) + 10 Blue LEDs + Power LED & PWM dimmer!)<br>2. **Persistent Linux Admin SSH (Dropbear `v2018.76`, TCP 22)** via pure-Python JFFS2 append in `EB #239` (default `root` / `opendrobo`, persistent `/var/dropbear/shadow.override` & `authorized_keys` hooks)<br>3. **Interactive VxWorks Console Bridge (`/usr/local/bin/vxsh`)** inside SSH + self-service menu (`tools/drobo5n-leds/drobo5n_menu.py`)! |
| **[`v3/`](./v3/README.md)** ⭐ | Stock `4.2.1` (`build_tag 0x007BBDAF`) | ✅ **CONFIRMED WORKING LIVE** on our physical Drobo 5N (`4.2.1-8.123.114095`) *(results may vary on other units — always back up DOM/data first!)* | Everything in `v1` + `v2` **PLUS:**<br>1. **Standalone 60-Second Boot-Time Speed-5 Cylon Show @ Full Brightness (`ledLevel 64`)** — runs natively on the Drobo after boot with ZERO PC connected, then restores stock LEDs (`/var/opendrobo/boot_show.conf`)!<br>2. **Security Hardening & Zero Phone-Home** — null-routes all dead `*.drobo.com` / `datarobotics.com` / `droboports.com` / `google-analytics.com` domains, disables all 3 stock telemetry scripts, removes stock unauthenticated UDP `4999` debug backdoor!<br>3. **Built-In UPS Auto-Shutdown** — `/usr/local/bin/drobo-poweroff` (1-command SSH shutdown from UnRAID/NUT/Pi, zero DroboApps!) + optional autonomous Ping Watchdog (`/var/opendrobo/ups_watchdog.conf`) + persistent `/var/opendrobo/rc.local` hook! |

---

## Related Documentation

- [**Drobo 5N Custom Firmware Modding & Extending Guide (`MODDING-GUIDE.md`)**](./MODDING-GUIDE.md) — Adding custom startup scripts, programs/binaries, SSH keys, Samba tweaks & packing your own `.tdf`
- [**Drobo 5N Custom Firmware Feasibility & `.tdf` Pipeline**](../custom-firmware-feasibility.md)
- [**Drobo 5N Front-Panel LED Light-Show Controller & Wiki (`tools/drobo5n-leds/`)**](../../../tools/drobo5n-leds/README.md)
- [**Drobo 5N Internal eUSB DOM Backup & Rollback Reference**](../dom/README.md)
