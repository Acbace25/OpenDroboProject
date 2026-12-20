# Contributing to OpenDroboProject

Thank you for helping preserve Drobo hardware and build free, open-source BeyondRAID recovery tools for everyone!

## High-Impact Ways to Contribute

1. **Test on Additional Drobo Models & Firmware Versions:**
   - Run `python -m beyondraid.recovery inspect <disk1.img> <disk2.img> ...` against read-only clones of your Drobo pack (5N, 5N2, 5D, 5D3, DroboPro, S, FS, B800i, etc.) and open an issue with the output and your exact model + firmware version.
2. **Share Metadata-Only Samples (Zero Personal Data!):**
   - If `inspect` fails on a different `DIS` version (e.g. older DroboPro / Gen2 / `DIS < 19`), small metadata-only captures (LBA 0 `DIS`, LBA 1152 `RMMD`, and the `ZoneTabl` header) contain **no personal files** and let us add support quickly.
3. **Add Dual-Redundancy `Q` Parity, Journal Replay, or Filesystem Support:**
   - Implement 2-disk degraded `DRStripe*` diagonal `Q` recovery (`ZoneManager::RecoverDRStripeBlockSecondary` @ `0x004F1AC8` in 5N `4.2.1` `runesa.vxe`).
   - Implement `J1`/`J2` journal replay and dirty mSATA cache (`BFC-rmrh`) overlay for unclean-shutdown packs.
   - Add a read-only NBD/FUSE virtual block device server or built-in NTFS/HFS+ readers for DAS Drobos (`5D`, `Pro`).
4. **Hardware & Custom Linux Support (`devices/`):**
   - Document hardware maps, GPIO/I²C findings, firmware container diffs, and mainline Linux LED/PMU drivers under the matching `devices/<model>/` folder.

## Repository Conventions

- **Keep BeyondRAID separate from device hardware:** Put device-independent RAID/recovery code in `beyondraid/` and model-specific hardware/firmware/DOM files in `devices/<model>/`.
- **Verify every claim:** Clearly mark anything observed on real disks or disassembled from firmware vs. anything still `TBD`. Include exact firmware version, binary name, and symbol/address when documenting RE findings.
- **Run all pre-push verification gates before submitting PRs or pushing:**
  ```powershell
  python tools/run_prepush_checks.py
  ```
  This single command runs BeyondRAID recovery & `OBR1` chaos tests, **all 5 automated Firmware Preflight Ship-Gate checks across every shipped `.tdf`/`.tds`** (`tools/test_firmware_preflight.py`), Web Dashboard API tests, the Markdown link & 100 MB hygiene audit (`tools/ci_audit.py`), and `cargo test --workspace` (when `cargo` is installed). See [**`docs/guides/firmware-preflight-testing.md`**](docs/guides/firmware-preflight-testing.md) for optional `.git/hooks/pre-push` installation.
- **GitHub 100 MB single-file limit:** Do not commit multi-hundred-MB `.img`/`.vhd` disk images directly to Git (`.gitignore` excludes `*.img`/`*.vhd`). Firmware `.tdf` packages, unpacked binaries, symbol dumps, and extracted DOM OS files under 100 MB belong under `devices/<model>/firmware/<version>/` or `devices/<model>/dom/`.
- **License:** All original code and documentation contributed to this repository are licensed under **GNU GPL-3.0** (see [`LICENSE`](LICENSE)).
