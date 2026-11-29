# DroboPro (8-Bay) — Queued

8-Bay enterprise/prosumer Drobo unit (iSCSI / FireWire 800 / USB 2.0).

- **Hardware Ownership:** Physical unit owned by **Acbace25** — queued for firmware analysis and BeyondRAID on-disk format comparison after Drobo 5N and Drobo 5D recovery verification.
- **Key Open Questions (TBD):**
  - Exact CPU/SoC architecture and firmware container format (earlier generation than Armada XP 5N/5D).
  - Exact `DIS` version, `RMMD` region geometry, `ZoneTableEntry` stride, and `CAT` format compared to 5N `DIS v19` / Global Metadata `2/18`.
  - Support for up to 8 bays (`HStripe7`, `HStripe9`, `DRStripe8`, `MStripe8`, `DRStripe6`, etc.) in [`beyondraid/recovery/`](../../beyondraid/recovery/).
- **Planned Contents:**
  - `firmware/<version>/` — DroboPro firmware releases & unpacked binaries
  - `hardware.md` — DroboPro hardware map
  - Multi-bay (up to 8-drive) BeyondRAID recovery tests
