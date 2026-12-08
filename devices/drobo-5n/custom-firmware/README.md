# Drobo 5N Custom Firmware Releases (`devices/drobo-5n/custom-firmware/`)

All OpenDrobo custom `.tdf` firmware releases for the **Drobo 5N ("Shockwave")** are built strictly from **known-good official `4.2.1`** (`build_tag 0x007BBDAF`, **NEVER `4.3.0`/`4.3.1`**), packed with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) (`imageKey = 0x18812005`, IEEE CRC-32), and **never touch U-Boot (`UBSW`)**.

> **100% Side-by-Side Compatible with Official Drobo Dashboard:** Every OpenDrobo build preserves stock Drobo Dashboard (`UDP 5002`, `TCP 5000/5001`), BeyondRAID, Samba/AFP, and manual updates — **official Drobo Dashboard and OpenDrobo Web Dashboard work cleanly together!**

---

## Quick Decision Guide — Which Drobo 5N Firmware Should I Flash?

| Release / Folder | Base FW | Immortal PMU (`v123`) | SuperCompatible (Cross-Model Packs) | Extra Features (`v1`/`v2`/`v3`) | Verification Status |
|---|---|:---:|:---:|---|---|
| **[`pmu/`](../pmu/README.md)** *(PMU Fix Only)* | `4.2.1` | ✅ **Yes** | — | None (100% stock `4.2.1` + unbrickable PMU!) | ✅ **LIVE-VERIFIED** on physical 5N (`2026-12-07`) |
| **[`v1/`](./v1/README.md)** | `4.2.1` | *(Stock PMU)* | — | 1-byte `CmdID 51` LAN VxWorks console unlock (`276` commands, zero SSH) | ✅ **LIVE-VERIFIED** on physical 5N |
| **[`v2/`](./v2/README.md)** | `4.2.1` | *(Stock PMU)* | — | `v1` + **all 17 front-panel LEDs** (`GPIO 26`) + **Dropbear Admin SSH** + `vxsh` | ✅ **LIVE-VERIFIED** on physical 5N |
| **[`v3/`](./v3/README.md)** | `4.2.1` | *(Stock PMU)* | — | `v1` + `v2` + **60s Boot Cylon** + **Zero Phone-Home** + **No UDP `4999`** + **UPS Auto-Shutdown** | ✅ **LIVE-VERIFIED** on physical 5N |
| **[`v4/`](./v4/README.md)** ⭐ *(All-in-One Bundles — 4 Choices!)* | `4.2.1` | ✅ **Yes** | ✅ **Yes (`--preserve-dis`)** | **Pick any of 4 ready-to-flash `.tdf`s:** **`v4-Stock`**, **`v4-v1`**, **`v4-v2`**, or **`v4-v3 Hardened`**! | 🧪 **Byte-Verified — Ready for Live Bench Test** |

> **Golden Rule Before Flashing ANY Custom `.tdf`:** Back up your internal eUSB Flash DOM (`/bd0` FAT16) and irreplaceable data first, **NEVER use `4.3.0`/`4.3.1`**, and **never unplug wall power during the first reboot** when installing an Immortal PMU (`v123`) build!

---

## Related Documentation

- [**Drobo 5N `v4` All-in-One Bundles (`v4/`)**](./v4/README.md) — Ready-to-flash Stock / `v1` / `v2` / `v3` + Immortal PMU + SuperCompatible `.tdf`s!
- [**Drobo 5N Custom Firmware Modding & Extending Guide (`MODDING-GUIDE.md`)**](./MODDING-GUIDE.md) — Adding custom startup scripts, SSH keys, Samba tweaks & repacking your own `.tdf`
- [**Drobo 5N SuperCompatible Technical Details**](../supercompatible/README.md) · [**Drobo 5N Immortal PMU Guide**](../pmu/README.md)
- [**Drobo 5N Front-Panel LED Light-Show Controller (`tools/drobo5n-leds/`)**](../../../tools/drobo5n-leds/README.md)
- [**Drobo 5N Internal eUSB DOM Backup & Rollback Reference**](../dom/README.md)
