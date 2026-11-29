# Drobo 5D ("Bumblebee") — Queued

5-Bay **Direct-Attached Storage (DAS)** unit (USB 3.0 + dual Thunderbolt + underside mSATA Accelerator Cache slot).

- **Hardware Ownership:** Physical unit owned by **Acbace25** — queued for hardware teardown, firmware extraction, and BeyondRAID disk-pack testing once Drobo 5N data recovery v0.1 is complete.
- **Known Platform Overlap:** Unstripped Drobo 5N `vxWorks` symbols (`bspCheckPlatformIs5Slot`, `I2CExpanderTableBumblebee`) and shared backplane labeling (`"Bumblebee & Shockwave BP V4.0"`) indicate the Drobo 5D shares the 5-slot Marvell Armada XP hardware family with the Drobo 5N, while presenting raw block volumes (typically NTFS on Windows or HFS+ on macOS) over USB 3.0 / Thunderbolt instead of an embedded Linux NAS ext4 share.
- **Planned Contents:**
  - `firmware/<version>/` — Drobo 5D `.tdf` releases, unpacked binaries & symbol dumps
  - `hardware.md` — 5D board differences (USB3/Thunderbolt controllers vs. 5N Ethernet/dual-OS)
  - Disk-pack validation tests (NTFS / HFS+ volumes + `beyondraid/recovery/` compatibility)
