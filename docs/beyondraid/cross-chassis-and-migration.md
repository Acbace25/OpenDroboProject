# Cross-Chassis Disk Pack Migration & Universal Recovery Study

Why Drobo officially locks disk packs into strict model silos — **proven directly from machine code across all 8 modern ARM32 models** — alongside Drobo's official migration charts, technical format cutoffs, and **three concrete ways OpenDroboProject breaks that lock safely**.

---

## 1. Official Drobo Disk-Pack Migration Matrices (Historical Baseline)

Drobo divided its entire product line into **three isolated silos** — **DAS** (USB/Thunderbolt/FireWire), **NAS** (Ethernet), and **iSCSI SAN** — and blocked cross-silo (and backward) disk-pack moves:

### Direct-Attached Storage (DAS — Layout Major `0`)
![Official Drobo DAS Migration Matrix](images/drobo-migration-das.png)

### Network-Attached Storage (NAS — Layout Major `2`)
![Official Drobo NAS Migration Matrix](images/drobo-migration-nas.png)

### iSCSI SAN (Layout Major `1`)
![Official Drobo iSCSI SAN Migration Matrix](images/drobo-migration-iscsi.png)

### Technical Rules & Format Cutoffs (From Official Drobo Migration Guides)
1. **Strict 3-Silo Isolation (`0/xx` DAS ≠ `1/xx` iSCSI SAN ≠ `2/xx` NAS):** Even when two models share the exact same Marvell Armada XP board and backplane (e.g., Drobo 5N and Drobo 5D), Drobo rejects cross-silo packs immediately. Likewise, **DroboPro → DroboElite** is blocked because DroboPro is treated as DAS/single-initiator (`0/24`) while Elite/B800i/B810i are SAN (`1/xx`).
2. **Gen1 Firmware Cutoff (`≤ v1.03` vs. `≥ v1.10` / `≥ v1.1.2` — Footnote `²`):** Gen1 packs created under firmware `≤ v1.03` (or `< v1.1.2` targeting Drobo 5C) cannot direct-migrate to Drobo S, DroboPro, or 5C. Packs formatted on `≥ v1.10` (`≥ v1.1.2` for 5C) can.
3. **Gen2 `1.4.0` Metadata Bump:** Packs created/updated on Gen2 `1.4.0` cannot move into Drobo S `≤ 2.1.1` or DroboPro `≤ 1.2.1` due to an on-disk metadata schema bump.
4. **NAS `16 TiB` (`ext3`) vs. `64 TiB` (`ext4`) Cutoff:** Packs created on **Drobo FS** or **Drobo 5N `< 3.5.0`** are formatted as **`16 TiB` `ext3`**. Migrating them into a 5N (`≥ 3.5.0`) or 5N2 permanently caps the volume at `16 TiB` and reduces read/write throughput to **~75%** compared to a fresh `64 TiB` `ext4` pack.
5. **All Official Upward Migrations Are One-Way:** Moving a pack to a newer model permanently rewrites LBA 0 `DIS` (`updating pack layout from ...` → `DiskPackManager::updateDis()`), locking out the older chassis forever.
6. **Isolated "Island" Models:** **Drobo Mini**, **Drobo B810n**, and **Drobo B1200i** only accept packs from their own exact model.
7. **Official Chart vs. PDF Discrepancy Caught by Disassembly:** `DAS Chart.png` shows a checkmark for **DroboPro → Drobo 8D**, while Drobo's written *8D Migration Guide* says DroboPro is unsupported — our ARM32 disassembly below proves **`0/24` IS explicitly present inside Drobo 8D `4.2.3`'s `understandLayout()` whitelist**!

---

## 2. Machine-Code Proof: `DiskPackManager::understandLayout()` Across All 8 Modern ARM32 Models

Disassembling `_ZNK15DiskPackManager16understandLayoutEv` across all 8 modern Armada XP Drobo firmwares (`runesa.vxe`) proves **the exact hardcoded whitelist behind every checkmark and grey dot in the charts above**:

| Model (`TDIH` ID) | Firmware Inspected | Native Layout (`major/minor`) | Complete Accepted Whitelist in `understandLayout()` |
|---|---|---|---|
| **Drobo Gen3 / 5C** (`4D`) | `4.2.3` | **`0/36`** | `0/23`, `0/26`, `0/30`, `0/32`, `0/36` |
| **Drobo 5D / Mini** (`5D/Mini`) | `4.2.3` | **`0/34`** | `0/23`, `0/26`, `0/27`, `0/30`, `0/31`, `0/32`, `0/33`, `0/34`, `0/36` |
| **Drobo 5D3** (`Marvin`) | `4.2.3` | **`0/37`** | `0/30`, `0/32`, `0/34`, `0/36`, `0/37` |
| **Drobo 8D** (`Gerty`) | `4.2.3` | **`0/38`** | `0/24`, `0/30`, `0/32`, `0/34`, `0/35`, `0/36`, `0/37`, `0/38` |
| **Drobo 5N** (`5N`) | `4.2.1` / `4.3.1` | **`2/18`** | `2/3`, `2/5`, `2/9`, `2/11`, `2/12`, `2/14`, `2/15`, `2/18` |
| **Drobo 5N2** (`5N2`) | `4.3.1` | **`2/19`** | `2/3`, `2/5`, `2/9`, `2/11`, `2/12`, `2/14`, `2/15`, `2/16`, `2/18`, `2/19` |
| **Drobo B810n** (`Kryten`) | `4.3.1` | `2/xx` *(board-keyed)* | `board==0xb`: `2/13`, `2/14`, `2/15`, `2/16`, `2/17`, `2/18`, `2/19`, `2/21` · other: `2/13`, `2/17` |
| **Drobo B810i** (`Heatwave`) | `2.0.1` | `1/xx` *(board-keyed)* | `board==0xd`: `1/0` · other: `1/3`, `1/5`, `1/6` |

### Proof That the Underlying BeyondRAID Format Is Identical Across Families
Tracing every single caller of `DiskPackManager::getPackLayoutVersion()` in `5D 4.2.3` and `5N 4.2.1` `runesa.vxe` reveals there are **only two call sites in the entire 11.9 MB storage engine** — both inside `RegionManager::InternalLoadDiskPack()` (`0x001dfc24` & `0x001dffb0` on 5D; `0x001b7e34` & `0x001b81c4` on 5N):
- The **only** branch on `layout_version` checks `if (rmmd_version <= 6 || (major == 0 && minor == 0x17))` — purely for ancient **Drobo Gen1/Gen2 (`0/23`, RMMD v6)** legacy padding!
- For **every modern pack** (`5N 2/18`, `5N2 2/19`, `5D 0/34`, `5C/Gen3 0/36`, `5D3 0/37`, `8D 0/38`, `B810n`, `B810i`), `RegionManager`, `ZoneManager`, `CATLookupTable`, and all SDR/DDR parity solvers treat them **identically** (`99.65%` shared C++ symbols between 5N and 5D!).

---

## 3. Breaking the Lock: Using ANY Working Drobo Chassis to Recover a Dead Drobo's Pack

> [!CAUTION]
> **Best Practice for Real Data Recovery:** Always make read-only sector-by-sector `.img` clones first (using [`tools/dump_drobo_disks.py`](../../tools/dump_drobo_disks.py) or `ddrescue`) before touching original drives. **NEVER hex-edit `DIS` layout bytes directly on original user drives** — software-side or firmware-side read-only recovery is infinitely safer!

### Path 1 — Stock Hardware Read-Only Lock (`Ctrl+Alt+Shift+R` or `/bd0/FlashConfigData`, Zero Firmware Patching!)
Two built-in ways exist to put even an **unmodified stock Drobo** into hardware-enforced read-only mode (verified across **Drobo 5N `4.2.1`, Drobo 5N2 `4.3.1`, and Drobo 5D `4.2.3`**):
1. **Hidden Drobo Dashboard Hotkey (`Ctrl+Alt+Shift+R`):**
   - Shut down the Drobo cleanly → eject all drives so they do not touch the backplane → power the empty Drobo on → wait for Drobo Dashboard to connect → press **`Ctrl+Alt+Shift+R`** (`"Read-only state updated successfully"` popup confirms toggle!) → power off, reinsert drives, and copy data off read-only.
2. **Direct eUSB DOM Override (`/bd0/FlashConfigData` — works even without Dashboard!):**
   - Stock `runesa.vxe` parses plain-text `key value` lines from **`/bd0/FlashConfigData`** (`39` references in `5N`/`5N2`/`5D`), supporting **32 runtime flags** including:
     ```text
     readonly 1
     hreadonly 1
     noscavenging 1
     nobgthreads 1
     encryptdiag 0
     ```
   - Blocks disk writes, `ClusterScavenger`, disk scrubbing, and background relayouts on stock firmware.

### Path 2 — Working Drobo 5N Booted Into Mainline Debian 13 (Safest Universal 5-Bay Recovery Dock!)
If you own a dead **5D, 5C, 5D3, 5N, 5N2, Gen3, Drobo S, or FS** and have **any working Drobo 5N** (no 5-bay USB SATA enclosure needed!):
1. Boot the working 5N from a spare USB stick into **Mainline Debian 13** via `ENVY.bin` ([`devices/drobo-5n/custom-linux/`](../../devices/drobo-5n/custom-linux/README.md)) — the 5N's original internal eUSB DOM stays **100% untouched**.
2. Mainline Linux exposes **all 5 SATA bays directly as raw read-only block devices (`/dev/sda`–`/dev/sde`)** without running VxWorks or BeyondRAID at all!
3. Run `python3 -m beyondraid.recovery` straight over `/dev/sd*` (read-only — supports **both `ext4` and `NTFS`**, SDR and DDR!) to inspect/extract files over Gigabit Ethernet, or stream sector-by-sector backups to another NAS/PC — **zero writes ever touch the drives** and **zero extra 5-bay dock hardware is required**.

### Path 3 — OpenDrobo "SuperCompatible" Firmware (Immortal PMU + SuperCompatible `.tdf` Bundles — ✅ LIVE-PROVEN!)
Because **17/17 Drobo models** use unsigned `.tdf` packages (`imageKey = 0x18812005`, zero RSA — see [`devices/README.md`](../../devices/README.md)), **OpenDrobo SuperCompatible** breaks the model whitelist directly inside `runesa.vxe` across **Drobo 5N (`4.2.1`)**, **Drobo 5N2 (`4.2.2`)**, and **Drobo 5D (`4.2.3`)** — bundled together with our live-verified **Immortal PMU (`App_Immortal_v123`)** so a dead or removed battery can never brick the chassis!

> **✅ WORLD-FIRST LIVE HARDWARE PROOF (`2026-12-08`):** Flashed `drobo_5n_421_v3_hardened_immortal_supercompat.tdf` onto physical Drobo 5N `DRB144401A00550` and inserted a **Drobo 5D (`0/34` DAS, NTFS) 3-HDD + mSATA pack** — `runesa.vxe` accepted the 5D pack to **solid GREEN ("Health: Good", Hot Data Cache ON)** AND exported `/dev/sda2` live, which we then mounted **directly into Windows 11 File Explorer (`R:\`) and Chrome (`http://127.0.0.1:8089/`)** over Ethernet via [`tools/drobo_5n_remote_mount.py`](../../tools/drobo_5n_remote_mount.py)! See [**`docs/guides/supercompatible-cross-model-guide.md`**](../guides/supercompatible-cross-model-guide.md) for the full screenshot, methods & `5N`/`5N2`/`5D` step-by-step guides!

Built and verified by [`tools/patch_supercompatible.py`](../../tools/patch_supercompatible.py) (`3/3` unit tests PASS in [`tools/test_supercompatible.py`](../../tools/test_supercompatible.py)) using **only two 4-byte, 100% position-independent ARM32 patches** (ZERO `0xCF101000` RTP relocation hazards on Drobo 5D!):

| Model (`FW`) | Segment | Patch 1: `understandLayout()` (`movne r7,#0` → `mov r7,#1`) | Patch 2 (`--preserve-dis` ON): `diskPackLoadStatus()` (`beq` → `b` skips `updateDis`) | Ready-to-Flash `.tdf` Guide |
|---|---|---:|---:|---|
| **Drobo 5N (`4.2.1`)** | `RTPI` (`runesa.vxe`) | `0x09042C`: `13A07000` → **`E3A07001`** | `0x08C650`: `0A0000D1` → **`EA0000D1`** | [**5N Custom FW Hub (`stock`/`v1`/`v2`/`v3` ✅)**](../../devices/drobo-5n/custom-firmware/README.md) · [SuperCompatible Guide](../guides/supercompatible-cross-model-guide.md) |
| **Drobo 5N2 (`4.2.2`)** | `RTPI` (`runesa.vxe`) | `0x09048C`: `13A07000` → **`E3A07001`** | `0x08C698`: `0A0000D1` → **`EA0000D1`** | [**5N2 `v2/` (SSH + `vxsh` + Immortal + SuperCompat)**](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) · [`stock/`](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) |
| **Drobo 5D (`4.2.3`)** | `VXIM` (`runesa.vxe` @ `+0x303278`) | `0x399150`: `13A07000` → **`E3A07001`** | `0x3A2674`: `0A0000D2` → **`EA0000D2`** | [**5D `stock/` (Immortal + SuperCompat — ✅ Booted Live!)**](../../devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) · [`--das-auto` Explorer Guide](../guides/supercompatible-cross-model-guide.md#5-step-by-step-guide-b--reading-a-drobo-5n-or-5n2-ext4-pack-inside-a-drobo-5d-usb-30--thunderbolt) |

#### What to Expect When Swapping Disk Packs Across Models (Honest Filesystem Matrix)
1. **NAS ↔ NAS (`5N` ↔ `5N2` / `FS` / `B810n` ≤5 bays, `ext4`):** Seamless! `runesa.vxe` loads the pack, Linux auto-mounts `ext4` + SMB/AFP shares natively, and `--preserve-dis` guarantees the original `DIS` layout (`2/18` vs `2/19`) is **never overwritten**, letting you safely move a pack back and forth!
2. **NAS (`5N`/`5N2` `ext4`) → DAS (`Drobo 5D` USB 3.0 / Thunderbolt):** The **ultimate ~300 MB/s universal hardware reader!** The 5D exposes the 5N/5N2's raw `64 TiB` GPT + `ext4` block LUN straight over USB 3.0 / Thunderbolt!
   - **Mandatory Safety Rules:** Turn on **Drobo Dashboard Read-Only Mode (`Ctrl+Alt+Shift+R`)** FIRST, and **ALWAYS CLICK CANCEL if Windows pops up *"You need to format the disk before you can use it"*** (Windows does not natively read `ext4` — mount read-only on Linux or Windows WSL2 via `wsl --mount --bare`).
3. **DAS (`5D`/`5D3`/`Mini`/`5C`/`Gen3` `NTFS`/`HFS+`) → DAS (`Drobo 5D`):** Native! Loads the BeyondRAID pack and mounts `NTFS`/`HFS+`/`exFAT` normally on your host OS with `--preserve-dis` protecting the original `DIS`.
4. **DAS (`5D` `NTFS`/`HFS+`) → NAS (`Drobo 5N` / `5N2`):** `runesa.vxe` **accepts and loads the 5D BeyondRAID pack** (solid green bay LEDs instead of rejecting it!), **however** stock 5N/5N2 Linux `3.2.96` (`nasd`) only auto-mounts `ext4` shares (no built-in NTFS/HFS+ SMB auto-mount). **Do NOT click Format in Drobo Dashboard!** Use `5N v4-v2`/`v4-v3` SSH for raw block inspection, boot **Path 2 (Mainline Debian 13)** on the 5N, or recover directly on your PC with `beyondraid.recovery`!
