# Drobo 5N Custom Firmware Releases (`devices/drobo-5n/custom-firmware/`)

Community-engineered, reproducible custom `.tdf` firmware builds for the **Drobo 5N ("Shockwave")**, packed and signed with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) (`imageKey = 0x18812005`, IEEE CRC-32) — **never touching U-Boot (`UBSW`) or the TI MSP430 PMU**.

> **Golden Rule Before Flashing ANY Custom `.tdf`:** Always keep a verified backup of your internal removable eUSB Flash DOM (`/bd0` FAT16) and test with **no irreplaceable data drives inserted** first!

| Release | Base Official FW | Verification Status | What It Adds / Changes |
|---|---|---|---|
| **[`v1/`](./v1/README.md)** | Stock `4.2.1` (`build_tag 0x007BBDAF`) | ✅ **LIVE-HARDWARE VERIFIED** on physical Drobo 5N (`4.2.1-8.123.114095`) via standard Drobo Dashboard manual update! | **Surgical 1-byte `CmdID 51` (`eCmdRunESACommand`) LAN unlock** (`0x1A` → `0xEA` in `HAManager::systemOperation`), unlocking all **276 internal `runesa.vxe` VxWorks console commands** (`ledseq`, `ledtest`, `ledLevel`, `ledman`, `toggleNightMode`, `showPMUState`, `showBattState`, `showPMUTemps`, `readonly`, `flash`, `help`, …) directly over Ethernet TCP `5001` — zero SSH, zero serial cable! |
| **[`v2/`](./v2/README.md)** | Stock `4.2.1` (`build_tag 0x007BBDAF`) | ✅ **LIVE-HARDWARE VERIFIED** on physical Drobo 5N (`4.2.1-8.123.114095`) — full 5-Bay LED shows + Dropbear Admin SSH (`root`) + live `vxsh`! | Everything in `v1` **PLUS:**<br>1. **Full 5-Drive-Bay Bi-Color LED control over LAN** (`ledtest bays <hex10>` in `ledTestCommandHandler` — Green/Amber/Red/Off per bay synced with the 10 Blue LEDs, Power LED & PWM dimmer!)<br>2. **Persistent Linux Admin SSH (Dropbear `v2018.76`, TCP 22)** via pure-Python JFFS2 append in `EB #239` (default `root` / `opendrobo`, persistent `/var/dropbear/shadow.override` & `authorized_keys` hooks)<br>3. **Interactive VxWorks Console Bridge (`/usr/local/bin/vxsh`)** inside SSH + self-service menu (`tools/drobo5n-leds/drobo5n_menu.py`)! |

---

## Related Documentation

- [**Drobo 5N Custom Firmware Feasibility & `.tdf` Pipeline**](../custom-firmware-feasibility.md)
- [**Drobo 5N Front-Panel LED Light-Show Controller & Wiki (`tools/drobo5n-leds/`)**](../../../tools/drobo5n-leds/README.md)
- [**Drobo 5N Internal eUSB DOM Backup & Rollback Reference**](../dom/README.md)
