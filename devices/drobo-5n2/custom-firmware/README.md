# Drobo 5N2 Custom Firmware Releases (`devices/drobo-5n2/custom-firmware/`)

OpenDrobo custom `.tdf` firmware releases for the **Drobo 5N2 ("Baymax")**, built strictly from **known-good official `4.2.2`** (**NEVER pulled/bad `4.3.0`/`4.3.1`**) and verified with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py).

## Quick Decision Guide — Which Drobo 5N2 Firmware Should I Flash?

| Release / Folder | Base FW | Immortal PMU (`v123`) | SuperCompatible (Cross-Model Packs) | Extra Features | Verification Status |
|---|---|:---:|:---:|---|---|
| **[`pmu/`](../pmu/README.md)** *(PMU Fix Only)* | `4.2.2` | ✅ **Yes** | — | 100% stock `4.2.2` + unbrickable PMU *(also safely downgrades a `4.3.1` DOM back to `4.2.2`!)* | ✅ **LIVE-VERIFIED ON 2 PHYSICAL 5N2 UNITS** (`2026-12-07`–`2026-12-08`) |
| **[`stock/`](./stock/README.md)** *(Stock + Immortal + SuperCompatible)* | `4.2.2` | ✅ **Yes** | ✅ **Yes (`--preserve-dis`)** | Stock `4.2.2` + **Immortal PMU `v123`** + **SuperCompatible** (`drobo_5n2_422_stock_immortal_supercompat.tdf`) — accepts `5N`/`FS`/`B810n`/`5D` packs without rewriting foreign `DIS` headers! | 🧪 **Byte-Verified — Ready for Live Bench Test** |
| **[`v2/`](./v2/README.md)** ⭐ *(SSH + `vxsh` + `CmdID 51` + Immortal + SuperCompatible!)* | `4.2.2` | ✅ **Yes** | ✅ **Yes (`--preserve-dis`)** | **`drobo_5n2_422_v2_ssh_immortal_supercompat.tdf`** — adds persistent **Dropbear Admin SSH** (`root`/`opendrobo`), **`/usr/local/bin/vxsh`**, and **`CmdID 51`** so you can mount even **Drobo 5D (`NTFS`)** packs as **`R:\`** in Windows Explorer over Ethernet! | 🧪 **Byte-Verified & JFFS2 Readback Verified — Ready for Live Bench Test!** |

*(See our [**Complete SuperCompatible Cross-Model & Explorer Bridge Guide**](../../../docs/guides/supercompatible-cross-model-guide.md) for step-by-step `5N ↔ 5N2 ↔ 5D` testing instructions!)*

## Related Links
- [**Drobo 5N2 `v2` SSH + Immortal + SuperCompatible (`v2/`)**](./v2/README.md) · [**Drobo 5N2 Stock + Immortal + SuperCompatible (`stock/`)**](./stock/README.md) · [**Drobo 5N2 Immortal PMU (`pmu/`)**](../pmu/README.md) · [**Drobo 5N2 SuperCompatible Technical Details**](../supercompatible/README.md)
- [**Drobo 5N2 Device Hub**](../README.md) · [**Drobo 5N2 Hardware Recovery Hub**](../hardware-recovery/README.md)
