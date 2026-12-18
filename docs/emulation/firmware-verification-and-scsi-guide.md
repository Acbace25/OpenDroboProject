# 4-Tier Emulator-Powered Firmware Verification & Native Drobo SCSI / iSCSI Guide

This guide explains **how our 4-tier emulation stack directly accelerates firmware engineering, catches brick bugs *before* flashing silicon, and emulates all 21 Drobo models across every native transport** (LAN `DRINASD`, DroboShare `sledd`, and **Native SCSI Mode Page `0x3A` / RFC 3720 iSCSI `TCP 3260`**).

---

## 1. Pre-Flash 4-Tier Firmware Verification (`emulation/firmware_verifier.py`)

Before flashing ANY custom `.tdf` or `.tds` onto real hardware — or shipping a release — run [`emulation/firmware_verifier.py`](../../emulation/firmware_verifier.py):

```bash
# Verify EVERY custom .tdf & .tds across the entire repository in ~6 seconds:
python emulation/firmware_verifier.py --all-custom

# Verify a single custom or stock .tdf and print machine-readable JSON:
python emulation/firmware_verifier.py devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf --json
```

### What It Executes Live (Real CPU + Real MMIO + Real Rootfs)

1. **Stage 1 — Cryptographic Container & Safety Guard (`TDIH` / `DSIH`):**
   - Verifies header CRC-32, `imageKey = 0x18812005` signature, payload CRC-32, every individual segment CRC-32, and asserts **no U-Boot (`UBSW`/`UBBB`/`UBWH`)** flash segment is bundled.
   - For DroboShare `.tds`: validates `DSIH v1` header, Linux `uImage` magic `0x27051956`, `rootfs.tar.gz` integrity, and 16 MiB NOR size limit.
2. **Stage 2 — Tier 1 Real TI `MSP430F2252` / `F2272` CPU Execution:**
   - Extracts the embedded `Pmu_DVT_Firmware` Motorola S1-Record stream directly from `VXI2` / `VXIM`.
   - Overlays it onto the real Failsafe bootloader, boots from reset vector `0xFFFE` inside [`emulation/msp430_sim.py`](../../emulation/msp430_sim.py), proves App CRC-16 passes and jumps to `0xE5F0`, queries UART `'V\r'` & `'S\r'`, and counts every `FCTL3` flash-unlock instruction!
3. **Stage 3 — Tier 2 JFFS2 / `tar.gz` Security & Hardening Audit:**
   - Extracts `/etc/hosts` and `/etc/opendrobo-release` to prove **Zero Phone-Home** telemetry blackholing.
   - On DroboShare `UNIVERSAL_DAS` builds: verifies `usr/sbin/sledd @ 0x4E410 == 0xE1A00000` (ARM32 `NOP` unlocking all Data Robotics `19b9:*` USB Drobos!).
4. **Stage 4 — Tier 4 Armada XP `+0x20000` MBus Dynamic Remap & MPIC IRQ 43 Proof:**
   - Remaps [`ArmadaXpMmioBus`](../../emulation/tier4_armada_xp.py) live via `+0x20080` from `0xD0000000` → `0xF1000000`, enables **MPIC IRQ 43 (`UART2`)** at `+0x20A30`, transmits `'V\r'` through `0xF1012200`, and asserts `MPIC IACK (+0x218B4) == 43`!

### Verified Benchmark — Stock `5N 4.2.1` vs OpenDrobo Immortal PMU Custom Firmware

| Metric Measured Live in Emulation | Stock `release.Drobo5N.4-2-1.tdf` | OpenDrobo `5N/5N2/5D-ODP-CF-IMMORTAL_PMU*.tdf` |
|---|---|---|
| Extracted MSP430 App Version | `122` (`1.0.0x307A`) | **`124` (`1.0.0x307C`)** |
| Real Failsafe CRC-16 → App Entry (`0xE5F0`) | ✅ Passed | ✅ Passed |
| **`FCTL3` Flash Unlocks Executed on Boot** | ⚠️ **`6` unlocks (`111` flash events — brick risk!)** | ✅ **`0` unlocks (`0` flash events — IMMORTAL!)** |
| Tier 4 `+0x20080` Remap (`0xD0000000 → 0xF1000000`) + MPIC IRQ 43 | ✅ Verified | ✅ Verified |
| Tier 2 JFFS2 Zero Phone-Home `/etc/hosts` | ❌ Stock (phones home) | ✅ **Blocked (`127.0.0.1`)** |

---

## 2. Native Drobo SCSI (`Mode Page 0x3A`) & RFC 3720 iSCSI Target (`TCP 3260`)

Because Official Drobo Dashboard `3.5.0`'s `DNASAutoDiscoveryThread @ 0x00548d75` only accepts the **8 NAS models** over LAN (`5N`, `5N2`, `B810n`, `B800fs`, `FS`, `ProFS`, `8N`, `B820n`), all **12 DAS & iSCSI SAN models** (`5D`, `5D3`, `5C`, `Mini`, `Gen3`, `Gen2`, `S`, `8D`, `Pro`, `B800i`, `B810i`, `B1200i`) speak **Drobo Vendor SCSI Mode Page `0x3A`** (over USB/Thunderbolt or **RFC 3720 iSCSI `TCP 3260`**).

[`emulation/drobo_scsi_iscsi.py`](../../emulation/drobo_scsi_iscsi.py) implements both layers in pure stdlib Python — wired straight into [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py):

```bash
# Emulate a Drobo B810i (8-bay iSCSI SAN) on RFC 3720 TCP 3260 + OpenDrobo Web Dashboard:
python emulation/virtual_drobo.py --model b810i --iscsi-port 3260 --webdav-port 8089

# Emulate a 12-bay Cavium OCTEON Drobo B1200i on TCP 3260:
python emulation/virtual_drobo.py --model b1200i --iscsi-port 3260
```

### Supported Native SCSI & iSCSI Commands

- **RFC 3720 iSCSI PDUs:** `Login Request (0x03)` (`AuthMethod=None`, Discovery & Normal), `Text Request (0x04)` (`SendTargets=All` returning `iqn.2005-06.com.datarobotics:drobo.<serial>`), `SCSI Command (0x01)` → `Data-In (0x25)` + `SCSI Response (0x21)`, `NOP-Out (0x00)` → `NOP-In (0x20)`, `Logout (0x06)`.
- **Standard SCSI CDBs:** `TEST UNIT READY (0x00)`, `REQUEST SENSE (0x03)`, `INQUIRY (0x12)` (standard 36B `TRUSTED` + VPD `0x80` serial + VPD `0x83` IQN), `REPORT LUNS (0xA0)`, `READ CAPACITY(10/16)`, `READ(10/16)`, `WRITE(10/16)` (strictly returns `DATA PROTECT / WRITE PROTECTED` on Legacy RO packs!).
- **Byte-Verified Drobo `MODE SENSE(10) (0x5A)` Page `0x3A` (`0x7A` SPF):** Subpages `0x01` (`ESAConfigurationInfo`), `0x02` (`ESACapacityInfo`), `0x03` (`ESASlotInfo`, 72 B stride), `0x05` (`ESASystemSettings`), `0x08` (`ESAFirmwareInfo`), `0x09` (`ESAStatusInfo`), `0x0B` (`ESAOptions2`), and `0x33` (`ESASysStatus`) — 100% round-trip verified with [`dashboard/web/drobo_das.py`](../../dashboard/web/drobo_das.py)!
- **Drobo Vendor Unique (`0xEA`, `HAManager::systemOperation`):** `SYSOP_IDENTIFY (0x06)`, `SYSOP_SET_DIM_LEVEL (0x18)`, `SYSOP_GET_DIM_LEVEL (0x21)`, and `SYSOP_RUN_ESA_COMMAND (0x0A)` routed live into [`emulation/vxworks_emu.py`](../../emulation/vxworks_emu.py)!

---

## 3. Multi-SoC QEMU `9.2.0` Suite (`emulation/qemu/`)

Our upgraded upstream QEMU `9.2.0` board suite in [`emulation/qemu/`](../../emulation/qemu/README.md) now builds **8 modular Marvell C drivers** inside one binary and registers **three complete Drobo SoC machines** with live `+0x20080` dynamic MMIO base remapping (`0xD0000000 ↔ 0xF1000000`):

- **`-M drobo-armada-xp`** (`MV78460`): Drobo `5N`, `5N2`, `5D`, `5D3`, `8N`, `B820n`
- **`-M drobo-armada-385`** (`88F6820`): Drobo `Mini`, `5C`, `Gen3`, `8D`, `B810n`, `B810i`
- **`-M drobo-kirkwood`** (`88F6281`/`88F5182`): Drobo `FS`, `ProFS`, `B800fs`, `B800i`, `Pro`, `S`, `Gen2`, `DroboShare`
