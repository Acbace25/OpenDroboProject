# Drobo 5N Custom Firmware Releases (`devices/drobo-5n/custom-firmware/`)

All OpenDrobo custom `.tdf` firmware releases for the **Drobo 5N ("Shockwave")** are built strictly from **known-good official `4.2.1`** (`build_tag 0x007BBDAF`, **NEVER `4.3.0`/`4.3.1`**), packed with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py) (`imageKey = 0x18812005`, IEEE CRC-32), and **never touch U-Boot (`UBSW`)**.

> **100% Side-by-Side Compatible with Official Drobo Dashboard:** Every OpenDrobo build preserves stock Drobo Dashboard (`UDP 5002`, `TCP 5000/5001`), BeyondRAID, Samba/AFP, and manual updates — **official Drobo Dashboard and OpenDrobo Web Dashboard work cleanly together!**

---

## Quick Decision Guide — Which Drobo 5N Firmware Should I Flash?

Each feature tier has its **own clean folder** (`stock/`, `v1/`, `v2/`, `v3/`), and every tier includes an **Immortal PMU (`v123`) + SuperCompatible (`--preserve-dis`)** `.tdf` right inside that folder!

| Folder / Tier | Base FW | Ready-to-Flash `.tdf` Files Inside | Extra Features | Live Status |
|---|---|---|---|---|
| **[`pmu/`](../pmu/README.md)** *(PMU Fix Only)* | `4.2.1` | `stock_5N_421_immortal_pmu_v123.tdf` | 100% stock `4.2.1` + unbrickable Immortal PMU only | ✅ **LIVE-VERIFIED** (`2026-12-07`) |
| **[`stock/`](./stock/README.md)** | `4.2.1` | `drobo_5n_421_stock_immortal_supercompat.tdf` | Stock `4.2.1` + **Immortal PMU `v123`** + **SuperCompatible** | 🧪 Byte-Verified |
| **[`v1/`](./v1/README.md)** | `4.2.1` | `drobo_5n_421_v1_immortal_supercompat.tdf` *(+ classic `v1`)* | 1-byte `CmdID 51` LAN VxWorks console unlock (`276` commands, zero SSH) | ✅ **LIVE-VERIFIED** |
| **[`v2/`](./v2/README.md)** | `4.2.1` | `drobo_5n_421_v2_immortal_supercompat.tdf` *(+ classic `v2`)* | `v1` + **all 17 front-panel LEDs** (`GPIO 26`) + **Dropbear Admin SSH** + `vxsh` | ✅ **LIVE-VERIFIED** |
| **[`v3/`](./v3/README.md)** ⭐ *(Recommended!)* | `4.2.1` | **`drobo_5n_421_v3_hardened_immortal_supercompat.tdf`** *(+ classic `v3`)* | `v1` + `v2` + **60s Boot Cylon** + **Zero Phone-Home** + **No UDP `4999`** + **UPS Shutdown** + **Immortal PMU** + **SuperCompatible**! | ✅ **LIVE-VERIFIED (`2026-12-08`)** — Booted Cylon + SSH + loaded 5D pack to solid GREEN! |

> **Golden Rule Before Flashing ANY Custom `.tdf`:** Back up your internal eUSB Flash DOM (`/bd0` FAT16) and irreplaceable data first, **NEVER use `4.3.0`/`4.3.1`**, and **never unplug wall power during the first reboot** when installing an Immortal PMU (`v123`) build!

---

## Related Documentation

- [**Drobo 5N `v3 Hardened` + Immortal PMU + SuperCompatible (`v3/`)**](./v3/README.md) — Recommended all-in-one build!
- [**Drobo 5N Custom Firmware Modding & Extending Guide (`MODDING-GUIDE.md`)**](./MODDING-GUIDE.md) — Adding custom startup scripts, SSH keys, Samba tweaks & repacking your own `.tdf`
- [**Drobo 5N SuperCompatible Technical Details**](../supercompatible/README.md) · [**Drobo 5N Immortal PMU Guide**](../pmu/README.md)
- [**Drobo 5N Front-Panel LED Light-Show Controller (`tools/drobo5n-leds/`)**](../../../tools/drobo5n-leds/README.md)
- [**Drobo 5N Internal eUSB DOM Backup & Rollback Reference**](../dom/README.md)
