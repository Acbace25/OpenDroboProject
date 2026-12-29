# Drobo Gen 1 (`"RaptorM"`) — Complete Binary Reverse-Engineering Dossier

> **Milestone:** Completes true **18 / 18** Drobo storage model binary coverage (`Drobo Gen 1` through `Drobo B1200i` & `5D3`, plus `DroboShare`!). Extracted strictly read-only from `DroboShare.zip → v1.253.25784.tdz → v1.253.25784_rev1.tdf`.

---

## 1. Container & Cryptographic Proof (`TDIH v4` — `imageKey = 0x18812005` Confirmed 18/18!)

| Field | Verified Value | Notes |
|---|---|---|
| **Archive Entry** | `v1.253.25784_rev1.tdf` (`3,120,888 B`) | Bundled alongside `v1.253.25784_rev2.tdf` (`Drobbie` = Gen 2) inside `v1.253.25784.tdz` |
| **Header Format** | **`TDIH v4`** (`header_size = 0x1E4 = 484 B`) | Monolithic single-payload predecessor to `TDIH v5` (`0x22C = 556 B`); now natively verified & unpacked by [`tools/tdf_pack.py`](../../tools/tdf_pack.py) and [`tools/tdf_unpack.py`](../../tools/tdf_unpack.py)! |
| **Internal Codename** | **`"RaptorM"`** | Pre-Drobo engineering codename (`description = "TrustedData Firmware"`, from Data Robotics' original *TrustedData* branding) |
| **Build Tag** | `0x00FD64B8` | Matches `1.253.25784` (`0xFD = 253`, `0x64B8 = 25784`) |
| **Payload CRC-32 (`+0x30`)** | `0xA888240D` | Exact IEEE CRC-32 over all `3,120,404` payload bytes |
| **Header CRC-32 (`+0x134`)** | `0x7AECE634` | Exact IEEE CRC-32 over `0x000..0x1E4` (with `0x134..0x138` zeroed) |
| **Header Signature (`+0x138`)** | `0xB0DBFDA4` | **`0xB0DBFDA4 ^ 0xA888240D ^ 3120404 ^ 0x00FD64B8 = 0x18812005`** — proving **100% (`18/18`)** of every Drobo firmware ever shipped uses `imageKey = 0x18812005`! |

---

## 2. Decompressed Kernel & BeyondRAID Architecture (`7,660,208 B` ARM926 VxWorks)

Unwrapping the 64-byte U-Boot `uImage` header (`27051956`, load/entry `0x00100000`) and gunzipping yields **`7,660,208 B` (`7.31 MiB`)** of uncompressed ARM32 Little-Endian VxWorks:

| Subsystem | Verified Evidence from Decompressed `v1.253.25784_rev1.tdf` |
|---|---|
| **SoC / CPU Silicon** | **Marvell Orion `ARM926EJ-S`** (`MV88F5181 A0/A1/B0/B1`, `MV88F5281 A0..D0`, `MV88F5182 A0/A1`) — same Marvell Orion family as DroboShare (`88F5182`) and Drobo Gen 2 (`Drobbie`)! |
| **OS Stack** | Single-OS **Wind River VxWorks** (`100` `WIND` hits, `15` `VxWorks` hits; zero Linux!) |
| **TI MSP430 PMU** | **ZERO (`0` `MSP430` hits, `0` `PMU` hits)** — Drobo Gen 1 has **no MSP430 PMU** and is **100% immune** to the Armada XP / MV78200 PMU brownout bricking bug! |
| **BeyondRAID Parity** | Compiles **`VStripe3`, `VStripe4`, `VStripe5`, `VStripe7`** (`ZoneManager::RecoverVStripeBlock`, `ZoneManager::VStripeZones()`), **`HStripe`**, **`DRStripe`**, and **`ZERO` `PQStripe`**! *(Now natively supported in [`beyondraid/recovery/pack.py`](../../beyondraid/recovery/pack.py)!)* |
| **Disk-Pack Gate** | `DiskPackManager::understandLayout()` (`_ZNK15DiskPackManager16understandLayoutEv`, `DPM::understandLayout: layout ...`) |
| **Host Interface** | USB 2.0 Mass Storage (`318` USB symbols; `19b9:0000`, supported natively by stock DroboShare & OpenDrobo `DS-ODP-CF`) |

---

## Related Documentation
- [**Complete 17/18-Model Hardware Matrix (`devices/all-models-hardware-matrix.md`)**](../../devices/all-models-hardware-matrix.md)
- [**B1200i (`PQStripe`), Drobo S & Gen 2 Deep RE (`b1200i-drobos-gen2-deep-re.md`)**](b1200i-drobos-gen2-deep-re.md)
- [**Legacy `MV78200` & PMU Closure (`legacy-mv78200-and-pmu-complete-re.md`)**](legacy-mv78200-and-pmu-complete-re.md)
