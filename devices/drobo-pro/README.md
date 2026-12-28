# DroboPro (`DRPR1-A`, 8-Bay) — Hardware & Firmware Baseline (Community / Future Target)

> - 🧠 **[How the DroboPro & B800i Actually Work (`how-it-works.md`)](how-it-works.md)** 🆕 — Shared `DroboPro MB V3.1` Dual-OS `MV78200` AMP (`VxWorks 6.3` + `Linux 2.6.22.18` `iscsiTgt`), `MSP430F2132` & Layout `0/24`!
> - 🚨 **Dead DroboPro / B800i?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md)!

8-Bay enterprise/prosumer Direct-Attached / single-initiator iSCSI unit (**iSCSI / FireWire 800 / USB 2.0**) — shares the `MV78200` dual-OS motherboard family with **Drobo B800fs / ProFS** (community dumps & contributions welcome; Acbace25's owned 8-bay unit is a [**Drobo B800fs**](../drobo-b800fs/README.md)).

---

## 1. Verified Firmware & Architecture Facts

| Property | Verified Finding |
|---|---|
| **Hardware Model Code** | **`DRPR1-A`** (serial number 5th-from-last digit = **`4`**; DroboPro FS = **`A`**) |
| **SoC / Dual-OS Architecture** | Marvell **`MV78200`** (`TD78200-A0`) dual-core AMP — **one core runs VxWorks** (BeyondRAID engine) and **one core runs Linux `2.6.22.18`** (iSCSI target on DroboPro; SMB/NAS UI on DroboPro FS). Shares the same motherboard with **DroboPro FS** (DroboPro populates 1 GbE NIC + USB + FireWire 800; DroboPro FS populates 2 NICs). |
| **Firmware `1.2.3` (`TDIH`)** | `release.Drobo_pro1.tdf` (`22,278,440 B`, `model='DroboPro'`) — **verified to use the exact same unsigned `imageKey = 0x18812005` XOR signature** as 5N and 5D! Uses flash-aligned segments: `LXKI` @ `0x0` (`2.84 MB` `Linux-2.6.22.18` `uImage`), `LXFS` @ `0x400000` (`14.68 MB`), `VXIM` @ `0x1200000` (`3.40 MB` `TD78200-A0:DROBOPRO` `uImage`). |
| **BeyondRAID Layout Family** | **`0/24`** (DAS / single-initiator iSCSI — distinct from SAN `1/xx` DroboElite/B800i/B810i; see [`cross-chassis-and-migration.md`](../../docs/beyondraid/cross-chassis-and-migration.md)). |
| **Rootfs (`LXFS`) & Security Findings** | Stock `/etc/passwd` ships with hardcoded empty-salt MD5-crypt password **`root`** (`$1$$oCLuEVgI1iAqOA8pwkzAg1`), shared across `DroboPro`, `Drobo FS`, `B800fs`, and `B800i`. Stock `/etc/init.d/rcS` intentionally comments out `#/etc/init.d/enable_var` (*"may be causing us some problems with kernel crashes"*) and starts `/usr/bin/iscsiTgt &`. **Physically verified `U47 = TI MSP430F2132` PMU** on the shared `DroboPro MB V3.1` PCB (different chip from Armada XP's `MSP430F2252`, but shares its own `Info B` wear risk — see [`../drobo-b800fs/pmu/README.md`](../drobo-b800fs/pmu/README.md)). See [`complete-18-model-source-archive-re.md`](../../docs/stock-firmware-analysis/complete-18-model-source-archive-re.md). |

---

## 2. Serial Console & Dual Flash-Bank Recovery (Community-Verified)

Sourced from Daniel Parnell's DroboPro / DroboPro FS hardware work and Drobo FS dual-bank analyses:

- **Two 4-Pin TTL UART Headers (`115200 8N1`):** One header connects to the **Linux** core's U-Boot/shell (providing a root Linux shell on boot) and the other connects to the **VxWorks** core's U-Boot/console. `GND` is at the end **opposite the white silkscreen mark**, with `TX`/`RX` crossed.
- **Dual Flash-Bank Recovery (`flashboot 1` / `flashboot 2`):**
  - DroboPro / DroboPro FS / Drobo FS / B800fs store **two firmware banks in flash**, but can fail to auto-failover cleanly when Bank 1 corrupts.
  - To recover: interrupt the **Linux** Marvell U-Boot within 2 seconds, run **`flashboot 2`** (or `flashboot 1`), then run **`boot`** on the VxWorks serial console. Once Drobo Dashboard reconnects, reflash full firmware to repair the damaged bank.
  - *(Note: On older dual-U-Boot units, interrupting only one core triggers a ~30-second watchdog freeze/reset; interrupt **both** U-Boot prompts to hold cleanly. Never run `tdsetup` — it wipes factory board env vars — and note `tdflashimg` on Linux U-Boot overwrites BOTH banks!)*
- **Cross-Flashing DroboPro → DroboPro FS (Historical Note):** Because both share the same motherboard and unsigned `TDIH` header, patching the 12-byte model/CRC/signature fields lets a DroboPro boot DroboPro FS firmware over USB (`drobo-utils`), though Dashboard 2.x filters by the serial number's 5th-from-last digit (`4` vs. `A`).

---

## 3. Queued Community Hardware Validation

- [x] **Unpacked & analyzed `release.Drobo_pro1.tdf` (`1.2.3`)** — `VXIM` (`TD78200-A0`) & `LXFS` (`14.68 MiB`, `Linux 2.6.22.18`) documented in [`docs/stock-firmware-analysis/legacy-models-firmware-dossier.md`](../../docs/stock-firmware-analysis/legacy-models-firmware-dossier.md)!
- [ ] Document exact `DIS` version, `RMMD` region geometry, `ZoneTableEntry` stride, and `CAT` format vs. 5N/5D `DIS v19` from a real DroboPro disk pack.
- [ ] Test up to 8-bay stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`) in [`beyondraid/recovery/`](../../beyondraid/recovery/) on real DroboPro disk-pack dumps.
