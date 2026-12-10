# `5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE` — Drobo 5N2 Immortal PMU + SuperCompatible + LEDs/Boot Cylon

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5N2 ONLY** (NEVER flash onto a 5N or 5D!) |
| **Base Firmware** | Stock `4.2.2-13.45.114559` |
| **Firmware File** | [`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`](5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf) (`85,046,701 B`) |
| **SHA-256** | `4faaa76e59309854259599ac2e16902312522fd922a8fa1fa92ed263c8974f9f` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) · JFFS2 **EB `239`** (`< 30 MiB`) CRCs verified |

## Included Features
- **Immortal PMU (`v123`):** Brownout-proof `MSP430F2252` PMU protection.
- **Zero Phone-Home Security Hardening (Built In):** Permanently disables Drobo/Google Analytics telemetry scripts, null-routes dead Drobo/DataRobotics/Analytics domains in `/etc/hosts`, and removes stock Drobo's unauthenticated UDP port `4999` SSH backdoor.
- **SuperCompatible (`--preserve-dis`):** Removes BeyondRAID's artificial `DiskPackManager::understandLayout()` chassis lockout (`0x00090474`) while keeping `DIS` metadata non-destructive (`0x0008c698`), enabling cross-chassis disk pack loading (`5N` / `5N2` / `5D`).
- **Full 17-LED Hardware Control + LAN `ESACommand` Unlock + 60-Second Boot Cylon Light Show** (stored in **EB `239`**).

## Note on Reading Drobo 5D (NTFS) Packs Inside a 5N2
To mount a **5D (NTFS)** pack read-only as `R:\` in Windows Explorer via [`tools/drobo_5n_remote_mount.py`](../../../../tools/drobo_5n_remote_mount.py), use [`../5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`](../5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) which includes SSH!
