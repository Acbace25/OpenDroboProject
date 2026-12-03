# Drobo B800fs / ProFS ("Fugitoid", 8-Bay NAS) — Owned Hardware (Queued After 5N & 5D)

8-Bay Gigabit Ethernet **Network-Attached Storage (NAS)** unit (**2 × 1 GbE**, dual-OS Marvell `MV78200`), owned by **Acbace25** — queued as the third hardware milestone right after completing Drobo 5N and Drobo 5D teardowns & custom firmware!

---

## 1. Verified Firmware & Architecture Baseline

| Property | Verified Finding |
|---|---|
| **Model & Codename** | **Drobo B800fs** (also sold as **DroboPro FS**), codename **`Fugitoid`** |
| **Bays & Interface** | 8 × 3.5" SATA front bays, 2 × Gigabit Ethernet (NAS, SMB/AFP, `ext4`) |
| **SoC / Dual-OS Architecture** | Marvell **`MV78200`** dual-core ARM AMP — **Core 0 runs VxWorks** (BeyondRAID engine) and **Core 1 runs Linux `2.6.22.18`** (Samba, AFP, DroboApps, management daemons). *(Legacy pre-Armada-XP platform — does **not** embed the 5N's TI MSP430 `Pmu_DVT_Firmware` image.)* |
| **Firmware `2.1.8` (`TDIH`)** | Distributed as `.tdz` (standard ZIP wrapping `.tdf`, `model='Fugitoid'`) — **already verified to use the exact same unsigned `imageKey = 0x18812005` XOR signature** as Drobo 5N & 5D! Uses flash-aligned segments: `LXKI` (`Linux 2.6.22.18` `uImage`) + `LXFS` (rootfs) + `VXIM` (VxWorks). |
| **Dual Flash Banks** | Stores **two firmware banks in flash** (`flashboot 1` / `flashboot 2` via Linux U-Boot serial console — same family as Drobo FS / DroboPro). |
| **BeyondRAID Layout Family** | **NAS (Major `2`, `ext4`)** — supports **6- to 8-bay** SDR and DDR stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`, and potentially `PQStripe*`). |

---

## 2. Planned Work (Right After Drobo 5N & 5D Are 100% Complete)

1. **Firmware Deep Dive (`FW 2.1.6` – `2.1.8`):**
   - Unpack `Fugitoid` `.tdz`/`.tdf` (`LXKI`, `LXFS`, `VXIM`), verify byte-for-byte round-trip with [`tools/tdf_pack.py`](../../tools/tdf_pack.py), and compare `DIS`/region/zone structures against modern Armada XP (`5N`/`5D`).
2. **Live 6- to 8-Bay BeyondRAID Recovery Verification:**
   - Capture live 6-, 7-, and 8-bay SDR & DDR disk-pack dumps and prove 100% SHA-256 recovery (including 2-disk failure on **`DRStripe6`**, **`DRStripe8`**, **`HStripe7`**, **`HStripe9`**, **`MStripe8`**, and **`PQStripe*`** if emitted!).
   - Test our **Stage 4A Plug-and-Play External Caddy Recovery (`R:\` WebDAV & `/dev/nbd0` NBD)** directly on 8-bay B800fs packs!
3. **Full Teardown, Flash Backup, Serial UART & Custom Hardened Firmware:**
   - High-resolution PCB & silicon photos (`photos/`), dual-UART header pinout verification, flash backup, and a custom hardened `.tdf` (SSH, zero dead-company phone-home, LED/console control).
