# Stock Drobo Firmware Analysis (`docs/stock-firmware-analysis/`)

Machine-code and rootfs forensic studies of **official stock Drobo firmwares** across all analyzed models (**Drobo 5N `3.1.1`–`4.3.1`**, **Drobo 5N2 `4.2.2`**, **Drobo 5D `4.1.3`–`4.2.3`**, **DroboShare `v1.0.1`–`v1.1.2`**, and **Drobo Dashboard `3.5.0`**).

Every finding in this section is verified directly from unpacked JFFS2 rootfs scripts, unstripped ARM32 binaries (`nasd`, `sledd`, `runesa.vxe`, `vxWorks`), and live hardware logs.

---

## Documents in This Section

| Document | What It Covers |
|---|---|
| [**Telemetry, Analytics, Phone-Home & Stock Security Audit (`telemetry-and-phone-home.md`)**](telemetry-and-phone-home.md) | Complete forensic breakdown of **what** stock Drobo firmware records, **exact payloads** sent to `ssl.google-analytics.com` (`UA-18066430-6`), **every external domain & IP** contacted (`updates.drobo.com`, `files.drobo.com`, `pool.ntp.org`, `8.8.8.8`/`8.8.4.4`), **why** stock Drobos phone home, **modern security risks** (dead domains, unsigned FTP `wget`, unauthenticated UDP `4999` backdoor), and how **OpenDrobo `ODP-CF`** neutralizes every vector! |
| [**Companion Apps & `DroboLock.tda` RE (`drobo-companion-apps-and-drobolock.md`)**](drobo-companion-apps-and-drobolock.md) | Forensic audit of `DroboLock.tda` (56-byte QA fixture), `DroboAccess.tgz` (rebranded EOL `ownCloud 9.1.8` + `*.mydrobo.com` relay + `incron` adapter), and `DroboPix.1.0.8.apk` — plus safe modern LAN/WireGuard replacements! |

## Cross-References to Related Firmware Deep-Dives
- [**DroboDR (Drobo Disaster Recovery) Reverse Engineering (`../DroboDR/README.md`)**](../DroboDR/README.md) — How stock `5N2`/`B810n` (and hidden `5N`!) replication actually works under the hood.
- [**Drobo & BeyondRAID Features, Self-Healing & Quirks (`../beyondraid/features-and-quirks.md`)**](../beyondraid/features-and-quirks.md) — `DataScrubber` self-healing, Data Protection / Relayout, 5D auto-standby, `85%`/`95%` Slow Mode, "Drobo Repair" `/sbin/fix_fs`, and Disk-Pack vs. Chassis settings map.
- [**DroboApps & Dashboard Protocol Catalog (`../protocols/droboapps-and-dashboard-catalog.md`)**](../protocols/droboapps-and-dashboard-catalog.md) — All `104` `<CmdID>` commands, `21` SCSI Mode Page `0x3A` subpages, and `DDService.exe` behavior.
- [**DroboShare Static Reverse-Engineering Dossier (`../../devices/droboshare/reverse-engineering.md`)**](../../devices/droboshare/reverse-engineering.md) — `sledd`, `damd`, and unsigned `.tds` (`DSIH` v1) analysis.
