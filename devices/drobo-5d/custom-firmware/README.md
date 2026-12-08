# Drobo 5D Custom Firmware Releases (`devices/drobo-5d/custom-firmware/`)

OpenDrobo custom `.tdf` firmware releases for the **Drobo 5D ("Bumblebee")**, built strictly from **known-good official `4.2.3`** and verified with [`tools/tdf_pack.py`](../../../tools/tdf_pack.py).

## Quick Decision Guide — Which Drobo 5D Firmware Should I Flash?

| Release / Folder | Base FW | Immortal PMU (`v123`) | SuperCompatible (Cross-Model Packs) | Extra Features / Safety Notes | Verification Status |
|---|---|:---:|:---:|---|---|
| **[`pmu/`](../pmu/README.md)** *(PMU Fix Only)* | `4.2.3` | ✅ **Yes** | — | 100% stock `4.2.3` + unbrickable PMU (even survived a live battery-less mid-copy AC pull!) | ✅ **LIVE-VERIFIED** on physical 5D (`2026-12-07`–`2026-12-08`) |
| **[`stock/`](./stock/README.md)** ⭐ *(Universal USB/TB Pack Reader!)* | `4.2.3` | ✅ **Yes** | ✅ **Yes (`--preserve-dis`)** | Stock `4.2.3` + **Immortal PMU `v123`** + **100% Position-Independent SuperCompatible** (`drobo_5d_423_stock_immortal_supercompat.tdf`) — reads `Mini`, `5D3`, `5C`, `Gen3`, `5N`, and `5N2` packs over USB 3.0 / Thunderbolt without overwriting foreign `DIS` headers! *(ZERO `0xCF101000` RTP relocation hazard!)* | ✅ **LIVE-FLASHED & BOOTED** (`2026-12-08`) |
| **[`v3/`](./v3/README.md)** *(Paused LED Show)* | `4.2.3` | — | — | Experimental LED show / `SYSOP 0x0A` console — **safely paused** after VxWorks RTP `0xCF101000` literal-pool relocation crash (`.tdf` removed; awaiting PC-relative rewrite over UART0). | ⏸️ **PAUSED (Post-Mortem)** |

## Related Links
- [**Drobo 5D Stock + Immortal + SuperCompatible (`stock/`)**](./stock/README.md) · [**Drobo 5D Immortal PMU (`pmu/`)**](../pmu/README.md) · [**Drobo 5D SuperCompatible Technical Details**](../supercompatible/README.md)
- [**Drobo 5D Device Hub**](../README.md) · [**Drobo 5D DOM Backup & Recovery Guide**](../dom/README.md)
