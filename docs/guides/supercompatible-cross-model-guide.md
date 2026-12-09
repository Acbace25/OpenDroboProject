# OpenDrobo "SuperCompatible" — Complete Cross-Model Disk-Pack & Explorer Bridge Guide (`5N` ↔ `5N2` ↔ `5D`)

**WORLD FIRST (Live-Proven `2026-12-08`):** Break Drobo's artificial model-silo locks forever! Insert a **Drobo 5D (`NTFS`)** disk pack into a **Drobo 5N or 5N2**, insert a **Drobo 5N / 5N2 (`ext4`)** disk pack into a **Drobo 5D (USB 3.0 / Thunderbolt)**, or swap packs freely between **Drobo 5N ↔ Drobo 5N2** — **without ever overwriting your drives' original `DIS` headers (`--preserve-dis`)** — and browse every file right inside **Windows File Explorer (`R:\`)** or your web browser!

![WORLD FIRST: Drobo 5D NTFS disk pack loaded inside a SuperCompatible Drobo 5N and mounted live as R:\ in Windows 11 File Explorer + http://127.0.0.1:8089/](../beyondraid/images/supercompatible_5d_in_5n_explorer_r_drive.jpg)

> **LIVE HARDWARE PROOFS (`2026-12-08`–`2026-12-09`) — ALL THREE DIRECTIONS PROVEN ON PHYSICAL HARDWARE!**
> 1. **`Drobo 5D (0/34)` → `Drobo 5N (2/18)` (`2026-12-08`):** Above, Acbace25's **Drobo 5D (`0/34` DAS, NTFS, 3× 500 GB HDD + 250 GB Samsung 860 EVO mSATA cache)** disk pack ran inside an **11-year-old Drobo 5N (`DRB144401A00550`)** flashed with [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) — **all 3 drives + mSATA cache mounted solid GREEN** in BeyondRAID, and every NTFS folder & file (`Recovery_Test/`, `Powercut/`, `.mp4` videos, `.mp3`s, `.png`s) mounted live into **Windows 11 File Explorer (`R:\`)** over Ethernet via [`tools/drobo_5n_remote_mount.py`](../../tools/drobo_5n_remote_mount.py)!
> 2. **`Drobo 5N2 (2/19)` → `Drobo 5D (0/34)` (`2026-12-09`):** A live **Drobo 5N2 (`2/19` NAS, `ext4` + 4 GB swap)** 3-drive + mSATA pack was inserted straight into Acbace25's SuperCompatible **Drobo 5D** (`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`). All 3 drive bays lit **solid GREEN** (`769.81 GB Total`, `64 TB` LUN), and Windows exposed both GPT partitions (`E:` = `64 TiB ext4` data, `G:` = `4 GB` Linux Swap — **never format them!**).
> 3. **That Exact Same `Drobo 5N2 (2/19)` Pack → `Drobo 5N (2/18)` (`2026-12-09`):** Moved straight out of the 5D into Acbace25's **Drobo 5N (`DRB144401A00550`)**! Thanks to `--preserve-dis` (logged directly in decrypted `EventLog.bin`: `DPM::packViable: numDisks=3, missing=0, hard-cache=1, update NOT NEEDED` + `SM: PMU reprogram skipped - still running ver 1.000.0007b`!), the 5N loaded the 5N2 pack to **`Health: Good`**, **`Hot Data Cache: On`**, and mounted **`Y: Public (\\Drobo5N2)`** natively over SMB!

![WORLD FIRST: Drobo 5N2 (2/19) disk pack running live inside a SuperCompatible Drobo 5D with 3 solid green bays and 64 TB LUN exposed as E: and G:](../beyondraid/images/supercompatible_5n2_in_5d_volumes.jpg)

![WORLD FIRST: Same Drobo 5N2 (2/19) pack moved straight from 5D into SuperCompatible Drobo 5N — Health Good, Hot Data Cache On](../beyondraid/images/supercompatible_5n2_in_5n_status_good.jpg)

![WORLD FIRST: Drobo 5N2 (2/19) pack inside SuperCompatible Drobo 5N mounting Y:Public natively over SMB](../beyondraid/images/supercompatible_5n2_in_5n_smb_connected.jpg)

---

## 1. Why Stock Drobos Block Cross-Model Drives — And How SuperCompatible Solves It

Even though Drobo's modern Armada XP models (**5N, 5N2, 5D, 5D3, 5C, Gen3, Mini, 8D**) share **`99.65%` identical BeyondRAID C++ storage code**, Drobo deliberately locked each model into a narrow silo using two checks inside `runesa.vxe`:

1. **`DiskPackManager::understandLayout()`** — checks a tiny hardcoded whitelist of `(Major/Minor)` disk-pack layout IDs (for example, stock 5N rejects `5N2 2/19` and all `DAS 0/*` packs with `NO LOADABLE DISK PACK FOUND`; stock 5D rejects `5D3 0/37` and all `NAS 2/*` packs).
2. **`DiskPackManager::diskPackLoadStatus()` (`updateDis`)** — when a newer model *does* accept an older model's pack (e.g., `5N 2/18` → `5N2 2/19`), stock firmware permanently overwrites LBA 0 `DIS` on every drive so you can never move the drives back!

### What Every OpenDrobo SuperCompatible `.tdf` Patches (Just 8 Bytes Total in `runesa.vxe`!)
Built by [`tools/patch_supercompatible.py`](../../tools/patch_supercompatible.py) and **bundled together with our live-verified Immortal PMU (`App_Immortal_v123`)** so a dead or removed battery can never brick your board:

| Model (`Base FW`) | Ready-to-Flash `.tdf` (Includes Immortal PMU `v123` + SuperCompatible!) | Patch 1: `understandLayout()` (`mov r7, #1`) | Patch 2: `--preserve-dis` (`beq → b` skips `updateDis`) | Live Status |
|---|---|---:|---:|---|
| **Drobo 5N (`4.2.1`)** | [**`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`**](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐ *(or without Extras: [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md))* | `RTPI` `0x09042C`: `13A07000` → `E3A07001` | `RTPI` `0x08C650`: `0A0000D1` → `EA0000D1` | ✅ **LIVE-PROVEN (`2026-12-08`–`09`)** — loaded **5D** (`R:\` Explorer!) AND **5N2** (`Y:Public` native SMB!) |
| **Drobo 5N2 (`4.2.2`)** | [**`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/`**](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) ⭐ *(with **EB 239 SSH fix** + 17-LED & Boot Cylon! Or [`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md))* | `RTPI` `0x09048C`: `13A07000` → `E3A07001` | `RTPI` `0x08C698`: `0A0000D1` → `EA0000D1` | 🧪 EB `239` SSH + LEDs + Cylon + SuperCompat verified — ready for bench re-test! |
| **Drobo 5D (`4.2.3`)** | [**`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/`**](../../devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) ⭐ *(100% position-independent!)* | `VXIM` `0x399150`: `13A07000` → `E3A07001` | `VXIM` `0x3A2674`: `0A0000D2` → `EA0000D2` | ✅ **LIVE-PROVEN (`2026-12-09`)** — loaded **5N2 (`2/19`)** pack straight to 3 green bays (`769.81 GB`)! |

> **Why `--preserve-dis` Matters:** Because Patch 2 skips `updateDis()`, your drives' LBA 0 `DIS` headers (`0/34` 5D, `2/18` 5N, `2/19` 5N2) are **never silently rewritten** — you can safely move a pack into a different Drobo chassis and move it straight back to its original Drobo later!

---

## 2. Quick Matrix — Which Method Do I Use for My Combination?

| Chassis You Put Drives Into | Foreign Pack Inserted | BeyondRAID Load | Native OS Access | OpenDrobo Explorer Bridge (`R:\` + Browser) |
|---|---|---|---|---|
| **Drobo 5N** (`v2`/`v3` + SuperCompat) | **Drobo 5D / 5D3 / Mini / 5C (`NTFS`)** | ✅ Solid GREEN (`sda1` MSR + `sda2` NTFS) | Dashboard shows `Mount Failed` *(5N Linux `3.2.96` only has `ext4` compiled in)* — **do NOT click Format!** | ✅ **`py tools\drobo_5n_remote_mount.py mount --host <5N_IP> --drive R:`** |
| **Drobo 5N2** (`v2` SSH + SuperCompat) | **Drobo 5D / 5D3 / Mini / 5C (`NTFS`)** | ✅ Solid GREEN (`sda1` MSR + `sda2` NTFS) | Same as 5N — **do NOT click Format!** | ✅ **`py tools\drobo_5n_remote_mount.py mount --host <5N2_IP> --drive R:`** |
| **Drobo 5N** ↔ **Drobo 5N2** | **Drobo 5N2 (`2/19`) / 5N (`2/18`) / FS / B810n (`ext4`)** | ✅ Solid GREEN | ✅ **Native SMB / AFP shares work immediately!** (`--preserve-dis` allows safe round-trip!) | Optional (`--host <IP>` also works read-only!) |
| **Drobo 5D** (`stock` + SuperCompat, USB 3.0 / TB) | **Drobo 5N / 5N2 / FS / B810n (`ext4`)** | ✅ Solid GREEN (exposes raw `\\.\PhysicalDriveN` over USB 3.0 / TB!) | ⚠️ **Windows pops up "Format disk" — CLICK CANCEL!** (Linux/WSL2 mounts `ext4` natively) | ✅ **Admin PowerShell:** **`py tools\drobo_5n_remote_mount.py mount --das-auto --drive R:`** *(zero Linux/WSL needed!)* |
| **Drobo 5D** (`stock` + SuperCompat, USB 3.0 / TB) | **Drobo 5D3 / Mini / 5C / Gen3 / 8D ≤5 drives (`NTFS`/`HFS+`)** | ✅ Solid GREEN | ✅ **Native Windows / macOS drive letter immediately!** | Optional (`--das-auto` also works strictly read-only!) |

---

## 3. Mandatory Safety Checklist (Before ANY Cross-Model Swap!)

> [!CAUTION]
> 1. **ALWAYS enable Hardware Read-Only Mode (`Ctrl+Alt+Shift+R`) FIRST** when testing or recovering a foreign pack:
>    - Power on the **empty** Drobo → wait for Drobo Dashboard to connect → press **`Ctrl+Alt+Shift+R`** (*"Read-only state updated successfully"*) → shut down → insert the foreign drives → power on!
>    - This prevents BeyondRAID's background `ClusterScavenger`, relayouts, or host OS probes from writing anything to the foreign pack.
> 2. **NEVER click "Format" OR "Drobo Repair"** if Drobo Dashboard (`5N`/`5N2` showing `Mount Failed` on an `NTFS` pack) or Windows Explorer (`5D` showing an `ext4` LUN) offers to format or repair!
>    - **PROVEN FROM `/sbin/fix_fs` (`2026-12-08`):** On a 5N/5N2, **"Drobo Repair"** runs **`mkswap /dev/sda2` + `swapon /dev/sda2`** (assuming `sda2` is the 5N's 4 GB Linux swap partition!) before running `e2fsck -y /dev/sda1`. On a **Drobo 5D** pack, `/dev/sda2` IS your **NTFS data partition**, so clicking "Drobo Repair" overwrites the NTFS boot sector (first 4 KiB of `sda2`) with a Linux `SWAPSPACE2` signature! *(Details & NTFS backup-boot-sector note in [`features-and-quirks.md §5`](../beyondraid/features-and-quirks.md#5-what-drobo-repair-cmdid-16--sbinfix_fs--etcinitdenable_swap-actually-do-critical-cross-model-trap)!)*
> 3. **Keep a backup** of your eUSB DOM and irreplaceable files before testing. Provided **AS-IS** under GNU GPL-3.0.

---

## 4. Step-by-Step Guide A — Reading a Drobo 5D (`NTFS`) Pack Inside a Drobo 5N or 5N2

### Step 1: Flash the SSH-Enabled Immortal + SuperCompatible `.tdf`
- **Drobo 5N (`4.2.1`):** Flash [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) via **Drobo Dashboard → Tools → Manual Update** (allow ~5 minutes for the update + PMU upgrade reboot).
- **Drobo 5N2 (`4.2.2`):** Flash [`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf`](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) via **Drobo Dashboard → Tools → Manual Update** (allow ~5 minutes).

### Step 2: Insert Your Drobo 5D Drives (and Optional mSATA Cache!)
1. Shut down the 5N / 5N2 cleanly.
2. Insert the Drobo 5D's HDDs (any bay order!) and, if the 5D had one, its underside mSATA SSD.
3. Power on! Within ~60–90 seconds, all populated drive bays turn **solid GREEN** — confirming Core 0 VxWorks (`runesa.vxe`) loaded the 5D BeyondRAID array!
   - *(Note: After ~1 minute, Drobo Dashboard will switch from `"Health: Good"` to `"Mount Failed"` because stock 5N/5N2 Linux `3.2.96` has only `ext4` compiled in and `0` NTFS/FUSE drivers. **Do NOT click Format or Repair!** Your live 64 TiB BeyondRAID block device is sitting right at `/dev/sda` -> `/dev/sda2`!)*

### Step 3: Mount Into Windows File Explorer (`R:\`) & Browser Over Ethernet!
Run in PowerShell on your PC (replace `192.168.0.21` with your 5N or 5N2's IP; enter SSH password **`opendrobo`** when prompted):

```powershell
# 1. Mount as a read-only Windows Explorer drive letter (R:\) AND open http://127.0.0.1:8089/ in your browser:
py tools\drobo_5n_remote_mount.py mount --host 192.168.0.21 --drive R:

# 2. Or quickly list root folders in PowerShell (~2 seconds):
py tools\drobo_5n_remote_mount.py ls --host 192.168.0.21 /

# 3. Or copy an entire folder / huge >50 MB video straight to your PC (no Windows WebDAV 50 MB limit!):
py tools\drobo_5n_remote_mount.py extract --host 192.168.0.21 /Recovery_Test D:\Recovered5D
```

### Real Live Verification Output From `DRB144401A00550` (`2026-12-08`)
```text
Tertiary-Drobo:/ # cat /proc/partitions
major minor  #blocks  name
   8        0 68719476736 sda      <-- 64 TiB BeyondRAID thin LUN from Drobo 5D!
   8        1      16367 sda1      <-- 16 MiB Windows Microsoft Reserved (MSR)
   8        2 68719460332 sda2     <-- Live Drobo 5D NTFS data partition!

vxworks> listSlots
mSystemState:           2 (VALID DISK PACK)
mDiskSetLoaded:         LOADED
numCacheDrives:         1   (Slot 5: SLOT_MOUNTED SLOT_HARD_CACHE)
numNonCacheDrives:      3   (Slots 0, 2, 4: LED=GreenOn SLOT_MOUNTED)
```

---

## 5. Step-by-Step Guide B — Reading a Drobo 5N or 5N2 (`ext4`) Pack Inside a Drobo 5D (USB 3.0 / Thunderbolt)

Your Drobo 5D is the **fastest universal Drobo hardware reader** (~300 MB/s over USB 3.0 / Thunderbolt) because it exports the BeyondRAID pool straight to your PC as a raw block disk (`\\.\PhysicalDriveN`)!

### Step 1: Flash Drobo 5D Immortal + SuperCompatible `.tdf`
- Flash [`5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf`](../../devices/drobo-5d/custom-firmware/5D-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE/README.md) via **Drobo Dashboard → Tools → Manual Update** (✅ **live-proven loading a 5N2 pack `2026-12-09`!**).

### Step 2: Enable Read-Only Mode & Insert Your 5N / 5N2 Drives
1. With the 5D empty and connected in Drobo Dashboard, press **`Ctrl+Alt+Shift+R`** (*Read-Only Mode ON*).
2. Shut down the 5D, insert your **Drobo 5N (`2/18`)** or **Drobo 5N2 (`2/19`)** drives, and power on.
3. **CRITICAL WINDOWS POPUP ("2 Phantom Drives"):** A Drobo 5N / 5N2 GPT disk has **two Linux partitions** — Partition 1 (`64 TiB` `ext4` data) and Partition 2 (`4 GB` Linux Swap) — so Windows assigns **two unformatted drive letters** (e.g. `E:` and `G:`) and may pop up *"You need to format the disk"* — **CLICK CANCEL IMMEDIATELY!!**

### Step 3: Mount Your 5N / 5N2 `ext4` Files Into Windows File Explorer (`R:\`)!
Open **PowerShell as Administrator** (required by Windows to open raw `\\.\PhysicalDriveN` read-only):

```powershell
# 1. Confirm Windows sees the Drobo 5D raw USB/TB disk:
py tools\drobo_5n_remote_mount.py list-das

# 2. Auto-detect the Drobo 5D and mount the 5N/5N2 ext4 pack as R:\ in File Explorer + Browser (strictly read-only!):
py tools\drobo_5n_remote_mount.py mount --das-auto --drive R:

# 3. Or list root folders / copy an entire NAS share straight to your PC at USB 3.0 speed:
py tools\drobo_5n_remote_mount.py ls --das-auto /
py tools\drobo_5n_remote_mount.py extract --das-auto /Shares/Public D:\Recovered5N
```

*(Alternative on Linux or Windows WSL2: run `wsl --mount \\.\PhysicalDriveN --bare` and `sudo mount -t ext4 -o ro,noload /dev/sdX1 /mnt/drobo`!)*

---

## 6. Step-by-Step Guide C — Swapping Drives Between Drobo 5N ↔ Drobo 5N2 (`ext4` Native SMB!)

Because both Drobo 5N and Drobo 5N2 use `ext4` + Samba/AFP:
1. Flash [`5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`](../../devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) (or `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE`) on your **5N**, and [`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`](../../devices/drobo-5n2/custom-firmware/5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS/README.md) on your **5N2**.
2. Shut down cleanly, move the drives between the 5N and 5N2, and power on.
3. Both units load the BeyondRAID array **AND auto-mount your `ext4` shares natively over SMB/AFP!** *(✅ Live-proven `2026-12-09`: `Drobo 5N2` pack mounted `Y: Public` natively inside `Drobo 5N`!)*
4. Thanks to **`--preserve-dis`**, moving a `5N` (`2/18`) pack into a `5N2` does **NOT** permanently upgrade its `DIS` to `2/19` — so you can move it right back into even an unmodified stock Drobo 5N afterward!

---

## 7. Troubleshooting & FAQ

- **Why does Windows Explorer refuse to copy a file >50 MB from `R:\`?**
  - Windows' built-in `WebClient` service defaults to a 50 MB file-size limit (`FileSizeLimitInBytes`) on WebDAV drives. **Two instant workarounds (no registry edits needed!):**
    1. Click/download the large video right inside the **Browser tab (`http://127.0.0.1:8089/`)** — supports full streaming & unlimited file sizes!
    2. Use **`py tools\drobo_5n_remote_mount.py extract ...`** — streams directly to local disk at full speed with zero size limit!
- **Why did OpenDrobo Web Dashboard time out on `CmdID 91` / `83` while testing?**
  - Close official **Drobo Dashboard (`DDService.exe`)** on the same PC when using OpenDrobo Web Dashboard — Drobo 5N only allows **one TCP `5000`/`5001` session per client IP**.
- **How do I check what partitions/slots are active via SSH on my 5N or 5N2?**
  - Run `ssh root@<IP>` (password `opendrobo`), then `cat /proc/partitions` (shows `sda`, `sda1`, `sda2`) and `vxsh` → `listSlots` and `capacity`!
- **Will a future 5N/5N2 firmware mount 5D `NTFS` natively over SMB without needing the PC bridge?**
  - Yes! Because `LXKI` (`LxImage`) is unsigned (`imageKey = 0x18812005`), building an Armada XP `Linux 3.2.96` kernel with `CONFIG_FUSE_FS=y` / `CONFIG_NTFS_FS=y` + `ntfs-3g` in `LXFS` is on our roadmap — while `tools/drobo_5n_remote_mount.py` already gives you instant, strictly read-only Windows Explorer access today!

---

## Related Links
- [**Cross-Chassis Migration Charts & `understandLayout()` Whitelists**](../beyondraid/cross-chassis-and-migration.md)
- [**Drobo 5N Custom Firmware Hub**](../../devices/drobo-5n/custom-firmware/README.md) · [**Drobo 5N2 Custom Firmware Hub**](../../devices/drobo-5n2/custom-firmware/README.md) · [**Drobo 5D Custom Firmware Hub**](../../devices/drobo-5d/custom-firmware/README.md)
- [**OpenDrobo Universal Explorer Bridge (`tools/drobo_5n_remote_mount.py`)**](../../tools/drobo_5n_remote_mount.py) · [**SuperCompatible Patcher (`tools/patch_supercompatible.py`)**](../../tools/patch_supercompatible.py)
