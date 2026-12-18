# Stock Drobo Firmware Analysis (`docs/stock-firmware-analysis/`)

Machine-code and rootfs forensic studies of **official stock Drobo firmwares** across all analyzed models (**Drobo 5N `3.1.1`–`4.3.1`**, **Drobo 5N2 `4.2.2`**, **Drobo 5D `4.1.3`–`4.2.3`**, **DroboShare `v1.0.1`–`v1.1.2`**, and **Drobo Dashboard `3.5.0`**).

Every finding in this section is verified directly from unpacked JFFS2 rootfs scripts, unstripped ARM32 binaries (`nasd`, `sledd`, `runesa.vxe`, `vxWorks`), and live hardware logs.

---

## Documents in This Section

| Document | What It Covers |
|---|---|
| [**Telemetry, Analytics, Phone-Home & Stock Security Audit (`telemetry-and-phone-home.md`)**](telemetry-and-phone-home.md) | Complete forensic breakdown of **what** stock Drobo firmware records, **exact payloads** sent to `ssl.google-analytics.com` (`UA-18066430-6`), **every external domain & IP** contacted (`updates.drobo.com`, `files.drobo.com`, `pool.ntp.org`, `8.8.8.8`/`8.8.4.4`), **why** stock Drobos phone home, **modern security risks** (dead domains, unsigned FTP `wget`, unauthenticated UDP `4999` backdoor), and how **OpenDrobo `ODP-CF`** neutralizes every vector! |
| [**Built-In Email Alerts & SMTP Engine (`email-alerts.md`)**](email-alerts.md) | Exact `/sbin/nasd` RE proving Drobo NAS uses an embedded **IP\*Works! SSL (`FileMailerS` / `AlertMailer`) + OpenSSL** direct-to-SMTP client (**zero Drobo cloud relay!**), why Gmail alerts still work on hardened custom firmware, dual persistence (`/var/network/emailalert.conf` + `/mnt/DroboFS/System/DNAS/configs/emailalert.conf`), XML schema, and how to disable/wipe credentials. |
| [**Complete 52-App DroboApps, Companion Apps & `DroboLock.tda` Forensic Audit (`drobo-companion-apps-and-drobolock.md`)**](drobo-companion-apps-and-drobolock.md) | Forensic inventory of **ALL 52 archived DroboApps `.tgz` packages** (`790+ MiB`, exact versions, dependencies, ports, `incron` hooks, modern replacements), critical **`nfs.tgz` `libexec/dlmod.sh` cleartext-FTP → `/sbin/insmod` Ring-0 RCE**, `myDrobo` / `DroboAccess` (ownCloud `9.1.8`) / `DroboPix` / `QuikFynd` tunnel audits, and `DroboLock.tda` (`56 B` QA fixture)! |
| [**All-Models BeyondRAID Internals, Unowned-Unit Emulation Proofs & Hardware Boundaries (`all-models-beyondraid-and-internals-discoveries.md`)**](all-models-beyondraid-and-internals-discoveries.md) | 17-family BeyondRAID stripe & feature matrix (proving `B800fs` has **zero `PQStripe`** — only `HStripe` + `DRStripe`, proving Google Analytics exists ONLY on `5N`/`5N2`/`B810n`, proving stock `5D3` & `Mini` execute `6` `FCTL3` flash unlocks on boot in Tier 1 emulation), 4/5/8/12-bay virtual disk benchmark results, and an honest Emulation vs. Physical Hardware boundary table! |
| [**All-Models Firmware, SoC Silicon & Protocol RE Atlas (`all-models-firmware-and-soc-re-atlas.md`)**](all-models-firmware-and-soc-re-atlas.md) | Master 21-model ground-truth table swept from all 18 official firmware families + `DDService.exe` `0x004cf0e0`: universal `imageKey = 0x18812005`, `TDIH` codenames (`Drobbie`, `Drobo3`, `Fugitoid`, `Voltron`, `4D`, `Marvin`, `Gerty`, `Kryten`, `Heatwave`), SoC lineage (`88F5182` → `MV78100` → `MV78130`–`460` → `OCTEON`), `understandLayout` universality across all 16 ARM models, and full Armada XP `+0x20000` MBus/MPIC dynamic remap register map! |
| [**Legacy Pre-Armada-XP 7-Model Firmware Dossier (`legacy-models-firmware-dossier.md`)**](legacy-models-firmware-dossier.md) | Complete binary analysis of **`Gen2`, `Drobo S` (`FPGA` + `VxWorks 6.3`), `DroboPro`, `Drobo FS`, `B800fs`, `B800i-Elite`, and MIPS64 Big-Endian `B1200i`** — proving `imageKey = 0x18812005`, legacy MSP430 `0xE000..0xF4F7` S-Records, and completing **17 / 17 Drobo model coverage**! |

## Cross-References to Related Firmware Deep-Dives
- [**DroboDR (Drobo Disaster Recovery) Reverse Engineering (`../DroboDR/README.md`)**](../DroboDR/README.md) — How stock `5N2`/`B810n` (and hidden `5N`!) replication actually works under the hood.
- [**Drobo & BeyondRAID Features, Self-Healing & Quirks (`../beyondraid/features-and-quirks.md`)**](../beyondraid/features-and-quirks.md) — `DataScrubber` self-healing, Data Protection / Relayout, 5D auto-standby, `85%`/`95%` Slow Mode, "Drobo Repair" `/sbin/fix_fs`, and Disk-Pack vs. Chassis settings map.
- [**DroboApps & Dashboard Protocol Catalog (`../protocols/droboapps-and-dashboard-catalog.md`)**](../protocols/droboapps-and-dashboard-catalog.md) — All `104` `<CmdID>` commands, `21` SCSI Mode Page `0x3A` subpages, and `DDService.exe` behavior.
- [**DroboShare Static Reverse-Engineering Dossier (`../../devices/droboshare/reverse-engineering.md`)**](../../devices/droboshare/reverse-engineering.md) — `sledd`, `damd`, and unsigned `.tds` (`DSIH` v1) analysis.
