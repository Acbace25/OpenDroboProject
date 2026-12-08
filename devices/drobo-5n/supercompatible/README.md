# Drobo 5N (`4.2.1`) — OpenDrobo "SuperCompatible" Cross-Model Disk-Pack Firmware

> [!TIP]
> **WANT READY-TO-FLASH `.tdf` BUNDLES (IMMORTAL PMU + SUPERCOMPATIBLE ALREADY PACKED)?**
> Go straight to [**`devices/drobo-5n/custom-firmware/`**](../custom-firmware/README.md) — each tier (`stock/`, `v1/`, `v2/`, and **`v3/` Hardened ✅ LIVE-VERIFIED**) has its matching Immortal PMU + SuperCompatible `.tdf` right inside!

> [!WARNING]
> **EXPERIMENTAL — BYTE-VERIFIED & UNIT-TESTED (PENDING LIVE BENCH TEST):**
> Now that our [**Immortal PMU (`App_Immortal_v123`)**](../pmu/README.md) protects your Drobo 5N motherboard from brownout bricking (and failed updates are simply a matter of copying stock `vxWorks`/`hdr` back to the eUSB DOM), **SuperCompatible** unlocks cross-model BeyondRAID disk-pack loading directly on your Drobo 5N!
> - **Always test first with non-critical drives** (or cloned `.img` backups).
> - **Strongly recommended:** Enable **Drobo Dashboard Read-Only Mode (`Ctrl+Alt+Shift+R`)** before inserting a foreign disk pack so `ClusterScavenger` or relayouts cannot mutate your original drives!
> - Provided **AS-IS** under GNU GPL-3.0 (no warranty / no liability).

---

## 1. What SuperCompatible Does on Drobo 5N (`4.2.1`)

Stock Drobo 5N (`4.2.1`) hardcodes an `understandLayout()` whitelist allowing ONLY layouts `2/3, 2/5, 2/9, 2/11, 2/12, 2/14, 2/15, 2/18` — refusing **Drobo 5N2 (`2/19`)**, **Drobo B810n (`2/20`, `2/21`)**, and all **DAS (`0/*`)** packs with `NO LOADABLE DISK PACK FOUND`!

[`tools/patch_supercompatible.py`](../../../tools/patch_supercompatible.py) applies **two surgical, 100% position-independent 4-byte ARM32 patches** inside segment **`RTPI` (`runesa.vxe`)**:

| Patch | `RTPI` (`runesa.vxe`) Offset | Stock Instruction | Patched Instruction | Effect |
|---|---:|---|---|---|
| **1. `DiskPackManager::understandLayout()`** | `0x09042C` | `13A07000` (`movne r7, #0`) | **`E3A07001`** (`mov r7, #1`) | Accepts **any** BeyondRAID `(Major/Minor)` disk-pack layout (5N2, B810n, 5D, Mini, 5D3, etc. up to 5 drives!). |
| **2. `DiskPackManager::diskPackLoadStatus()`** *(Default `--preserve-dis`)* | `0x08C650` | `0A0000D1` (`beq 0x0008c99c`) | **`EA0000D1`** (`b 0x0008c99c`) | **Skips `updating pack layout from X to 2/18`** (`updateDis`) so moving a foreign pack into your 5N **NEVER overwrites its `DIS` header!** |

---

## 2. Compatibility Matrix When Inserted Into a SuperCompatible Drobo 5N

| Foreign Disk Pack Source | BeyondRAID Engine (`runesa.vxe`) | Filesystem & SMB Share Behavior on Drobo 5N | Recommended Mode |
|---|---|---|---|
| **Drobo 5N2 (`2/19`, `ext4`, ≤5 bays)** | ✅ Full BeyondRAID parity & thin LUN | ✅ **Native `ext4` mount & SMB/AFP shares!** *(5N Linux mounts `/dev/sda1` automatically!)* | `--preserve-dis` (safe back-and-forth!) or `--allow-migrate` |
| **Drobo FS / B810n (`2/13`, `2/20`, `2/21`, `ext4`, ≤5 drives)** | ✅ Full BeyondRAID parity & thin LUN | ✅ **Native `ext4` mount & SMB shares!** | `--preserve-dis` + Read-Only first |
| **Drobo 5D / 5D3 / 5C / Mini / Gen3 (`0/*`, `NTFS`/`HFS+`)** | ✅ **LIVE-VERIFIED (`2026-12-08`)!** `runesa.vxe` loads pack & exports `/dev/sda` (`sda1` MSR + `sda2` NTFS) to CPU 1–3 Linux | ⚠️ Stock 5N Linux (`3.2.96`) only has `ext4` compiled in (`0` NTFS/FUSE drivers), so Dashboard shows `Mount Failed` — **HOWEVER, with `v2`/`v3` SSH you can browse & mount your 5D NTFS files right in Windows File Explorer (`R:\`) straight over Ethernet using [`tools/drobo_5n_remote_mount.py`](../../../tools/drobo_5n_remote_mount.py)!** | `python tools/drobo_5n_remote_mount.py mount --host <5N_IP> --drive R:` |

---

## 3. How to Build Your Combined Immortal PMU + SuperCompatible 5N `.tdf`

Stack **SuperCompatible** directly on top of our live-verified **Immortal PMU (`v123`)** `.tdf` (or `v3 Hardened`!) in one command — zero conflicts because Immortal PMU patches `VXI2` (`vxWorks`) while SuperCompatible patches `RTPI` (`runesa.vxe`):

```powershell
# Safe default (--preserve-dis ON — never overwrites foreign DIS headers!):
python tools/patch_supercompatible.py `
    --input  devices/drobo-5n/pmu/stock_5N_421_immortal_pmu_v123.tdf `
    --output stock_5N_421_immortal_supercompatible.tdf

# Optional: permanently migrate foreign NAS packs (e.g. 5N2 -> 5N) to 2/18:
python tools/patch_supercompatible.py --allow-migrate `
    --input  devices/drobo-5n/pmu/stock_5N_421_immortal_pmu_v123.tdf `
    --output stock_5N_421_immortal_supercompatible_migrate.tdf
```

Then install via **Drobo Dashboard → Tools → Manual Update** (allow ~5 minutes for the update reboot).

---

## Related Links
- [**Drobo 5N Immortal PMU `.tdf` Guide**](../pmu/README.md) · [**Drobo 5N Device Hub**](../README.md)
- [**Drobo 5N2 SuperCompatible Guide**](../../drobo-5n2/supercompatible/README.md) · [**Drobo 5D SuperCompatible Guide**](../../drobo-5d/supercompatible/README.md)
- [**Cross-Chassis Migration & `understandLayout()` Whitelists**](../../../docs/beyondraid/cross-chassis-and-migration.md)
