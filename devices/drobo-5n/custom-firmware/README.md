# Drobo 5N Custom Firmware Releases (`devices/drobo-5n/custom-firmware/`)

Community-engineered, reproducible custom `.tdf` firmware builds for the **Drobo 5N ("Shockwave")**, packed and signed with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) (`imageKey = 0x18812005`, IEEE CRC-32) — **never touching U-Boot (`UBSW`) or the TI MSP430 PMU**.

> **Golden Rule Before Flashing ANY Custom `.tdf`:** Always keep a verified backup of your internal removable eUSB Flash DOM (`/bd0` FAT16) and test with **no irreplaceable data drives inserted** first!

| Release | Base Official FW | Verification Status | What It Adds / Changes |
|---|---|---|---|
| **[`v1/`](./v1/README.md)** | Stock `4.2.1` (`build_tag 0x007BBDAF`) | ✅ **LIVE-HARDWARE VERIFIED** on physical Drobo 5N (`4.2.1-8.123.114095`) via standard Drobo Dashboard manual update! | **Surgical 1-byte `CmdID 51` (`eCmdRunESACommand`) LAN unlock** (`0x1A` → `0xEA` in `HAManager::systemOperation`), unlocking all **276 internal `runesa.vxe` VxWorks console commands** (`ledseq`, `ledtest`, `ledLevel`, `ledman`, `toggleNightMode`, `showPMUState`, `showBattState`, `showPMUTemps`, `readonly`, `flash`, `help`, …) directly over Ethernet TCP `5001` — zero SSH, zero serial cable! |
| `v2/` *(Planned)* | `4.2.1` / `4.3.1` | 🔜 Planned | Individual 5-bay Drive LED control over LAN + persistent hardened Dropbear SSH (`LXFS`) + SMB2+ enforcement (`server min protocol = SMB2`). |

---

## Related Documentation

- [**Drobo 5N Custom Firmware Feasibility & `.tdf` Pipeline**](../custom-firmware-feasibility.md)
- [**Drobo 5N Front-Panel LED Light-Show Controller & Wiki (`tools/drobo5n-leds/`)**](../../../tools/drobo5n-leds/README.md)
- [**Drobo 5N Internal eUSB DOM Backup & Rollback Reference**](../dom/README.md)
