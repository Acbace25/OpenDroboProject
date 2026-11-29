# Drobo Devices (`devices/`)

Drobo firmware, hardware architecture, internal boot OS, and host interfaces **differ significantly by device model**. Every model has its own dedicated folder here so hardware maps, per-version firmware releases, internal Disk-on-Module (DOM) dumps, and custom-OS work stay cleanly separated from device-independent BeyondRAID code (`../beyondraid/`).

## Device Model Directory

| Folder | Model | Bays & Interface | SoC / OS Architecture | Host Filesystem | Status |
|---|---|---|---|---|---|
| [`drobo-5n/`](drobo-5n/README.md) | **Drobo 5N** ("Shockwave") | 5 × 3.5" SATA + underside mSATA cache, 1 GbE NAS | Marvell Armada XP MV78460 (quad ARMv7), Dual-OS VxWorks 6.8 + Linux 3.2.96, MSP430F1611 PMU, ~981 MB internal eUSB DOM | GPT + ext4 (`64 TiB` thin LUN) | ✅ **Active / Primary Test Unit** (`FW 3.1.1`–`4.3.1` archived & unpacked; `4.2.1` live recovery verified) |
| [`drobo-5d/`](drobo-5d/README.md) | **Drobo 5D** ("Bumblebee") | 5 × 3.5" SATA + underside mSATA cache, USB 3.0 + 2 × Thunderbolt DAS | Shared 5-slot Armada XP family (`bspCheckPlatformIs5Slot`) | Host-formatted (NTFS / HFS+ / ext4) | ⏳ **Owned by Acbace25 — Queued** (after 5N recovery v0.1) |
| [`drobo-pro/`](drobo-pro/README.md) | **DroboPro** | 8 × 3.5" SATA, iSCSI / FireWire 800 / USB 2.0 | Distinct older Drobo generation (TBD hardware/firmware teardown) | Host-formatted (NTFS / HFS+ / ext4) | ⏳ **Owned by Acbace25 — Queued** |

*(Additional models such as Drobo 5N2, 5D3, FS, S, and B800i can be added as their own `devices/<model>/` folders as firmware and disk-pack samples become available.)*
