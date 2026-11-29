# Open Drobo Dashboard (`dashboard/`)

Open-source cross-platform replacement for the discontinued Drobo Dashboard application (Phase 5), extending the verified LAN protocol documented in [`docs/protocols/network-protocol.md`](../docs/protocols/network-protocol.md) and `Tsak`'s [`reference/tsak/drobo_vitals.py`](reference/tsak/drobo_vitals.py).

## Planned Capabilities

- Zero-auth LAN discovery (UDP 5002), live `<ESATMUpdate>` telemetry (TCP 5000), and `<TMCmd>` control (TCP 5001).
- Complete `CmdID` support reverse-engineered from `LXFS` (`nasd`) and Windows `Drobo Dashboard.exe` / `DDService.exe` (blink lights, drive health/SMART, diagnostics download + built-in v2 decryption, clean shutdown/reboot, share/settings management).
