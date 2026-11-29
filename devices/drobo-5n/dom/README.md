# Drobo 5N Internal USB Disk-on-Module (`devices/drobo-5n/dom/`)

The Drobo 5N boots its dual-OS software stack from an **internal ~981 MB Apacer USB 2.0 Disk-on-Module (`1005:b155`)** plugged into a 2.0 mm-pitch header on the mainboard.

> **Do Not Confuse With the Underside Cache SSD:** This internal USB Disk-on-Module holds the Drobo 5N's operating systems (`vxWorks`, `runesa.vxe`, `LxImage`), bootloader backup (`UBSW.bin`), headers, and crashlogs. It is **not** part of any BeyondRAID user disk pack.

## Layout & Contents (`live-files/`)

Extracted directly from our working test Drobo 5N (Serial `DRB134201A01182`, Firmware `4.2.1-8.123.114095`):

- **Partition Layout:** Standard MBR + single FAT16 partition starting at LBA `8064` (`internal-drive-dump.img`, `980.00 MiB` raw sector dump, SHA-256 prefix `BDCFB7764AEDA4BE` — kept outside standard Git due to GitHub's 100 MB single-file limit; all individual files from inside that filesystem are included here in `live-files/`!).
- **A/B OS Binaries:**
  - `vxWorks` / `vxWorks_prev` + `hdr` / `hdr_prev` — VxWorks 6.8 ARM32 kernel (Core 0, unstripped with DWARF `.debug_info`).
  - `runesa.vxe` / `runesa_prev.vxe` + `rtphdr` / `rtphdr_prev` — BeyondRAID Real-Time Process (Core 0, unstripped with 10,573 C++ symbols).
  - `LxImage` / `LxImage_prev` + `LxHdr` / `LxHdr_prev` — Linux 3.2.96 `uImage` (Cores 1–3).
- **Bootloader Backup:** `UBSW.bin` (`kwbimage v1` U-Boot) + `UBSW.hdr`.
- **Logs & Telemetry:** `eventLog`, `userEventLog`, `amitLog`, `bootCount`, `hibHdr`, `hibLog`, `RebootReason`, `NoCrashMsg`, and 15 historical crashlogs under `live-files/Crashlogs/` (2021–2026).
