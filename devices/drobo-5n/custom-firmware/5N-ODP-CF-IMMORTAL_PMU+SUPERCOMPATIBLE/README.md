# `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE` — Drobo 5N Immortal PMU + SuperCompatible + LEDs/Boot Cylon

| Field | Value |
|---|---|
| **Target Device** | **Drobo 5N ONLY** (NEVER flash onto a 5N2 or 5D!) |
| **Base Firmware** | Stock `4.2.1-8.123.114095` |
| **Firmware File** | [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`](5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf) (`53,589,509 B`) |
| **SHA-256** | `36b9920c5a766c5c596e670e54aaf75787fa7ee8cc70b1652b80e6a07a6ff96e` |
| **TDIH Integrity** | Verified OK (`tools/tdf_pack.py verify`) · JFFS2 EB `239` CRCs verified |

## Included Features
- **Immortal PMU (`v123`):** Brownout-proof `MSP430F2252` PMU protection.
- **Zero Phone-Home Security Hardening (Built In):** Permanently disables Drobo/Google Analytics telemetry scripts, null-routes dead Drobo/DataRobotics/Analytics domains in `/etc/hosts`, and removes stock Drobo's unauthenticated UDP port `4999` SSH backdoor.
- **SuperCompatible (`--preserve-dis`):** Removes BeyondRAID's artificial `DiskPackManager::understandLayout()` chassis-compatibility lockout while keeping `DIS` metadata non-destructive (`preserve_dis`), letting this Drobo 5N load disk packs from **Drobo 5N2** (mounts native SMB shares!) and **Drobo 5D** (loads BeyondRAID block device!). See [**SuperCompatible Cross-Model Guide**](../../../../docs/guides/supercompatible-cross-model-guide.md).
- **Full 17-LED Hardware Control + LAN `ESACommand` Unlock + 60-Second Boot Cylon Light Show.**

## Note on Reading Drobo 5D (NTFS) Packs Inside a 5N
To browse a **5D (NTFS)** disk pack over the LAN from Windows Explorer (`R:\` via [`tools/drobo_5n_remote_mount.py`](../../../../tools/drobo_5n_remote_mount.py)), you need **SSH enabled** — use [`../5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`](../5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) instead! *(For **5N2 → 5N** migration, native SMB works directly without SSH!)*

## How to Flash
**Drobo Dashboard → Tools → Manual Update** → select `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf` → wait ~5 minutes for the update + automatic PMU `v123` reboot.
