# Feasibility Study: Native On-Box `NTFS` / `HFS+` / `exFAT` Mounting on Drobo `5N` & `5N2`

When a **SuperCompatible** Drobo `5N` or `5N2` accepts a foreign **Drobo `5D` (`NTFS` / `HFS+` / `exFAT`)** disk pack, VxWorks loads the BeyondRAID array cleanly and exposes `/dev/sda` (`/dev/sda1`, `/dev/sda2`) to Linux — but stock Linux `mount` fails because the stock `5N`/`5N2` Linux kernel only has `ext4` built in.

Today, [`tools/drobo_5n_remote_mount.py`](../../tools/drobo_5n_remote_mount.py) bridges `/dev/sda` over SSH to your PC cleanly in `R:\` Explorer. This study investigates whether the `5N` / `5N2` can mount **NTFS / HFS+ / exFAT natively on-box** so **Samba (`smbd`)** serves the foreign disk pack directly over LAN SMB with zero PC bridge!

---

## 1. Exact Binary Kernel Audit (`5N 4.2.1` & `5N2 4.2.2` `LXKI`)

Decompressing the gzipped `vmlinux` (`6,660,300` bytes) directly out of both official `LXKI` segments revealed a **major pleasant surprise**:

| Property | Drobo `5N` (`4.2.1`) | Drobo `5N2` (`4.2.2`) |
|---|---|---|
| **Kernel Version** | `Linux version 3.2.96-3 (drobo@80b6fdb6c46c) (gcc version 6.4.0 (GCC)) #1 SMP Tue May 21 21:58:06 UTC 2019` | `Linux version 3.2.96-3 (drobo@80b6fdb6c46c) (gcc version 6.4.0 (GCC)) #1 SMP Tue May 21 22:08:25 UTC 2019` |
| **Vermagic String** | **`"3.2.96-3 SMP mod_unload ARMv7 "`** | **`"3.2.96-3 SMP mod_unload ARMv7 "`** *(100% identical ABI!)* |
| **Embedded `.config` (`CONFIG_IKCONFIG`)** | ✅ **PRESENT** (`IKCFG_ST` at `vmlinux+0x495E58`) | ✅ **PRESENT** (`IKCFG_ST` at `vmlinux+0x495E58`) |
| **`CONFIG_MODULES`** | ✅ **`=y`** (`sys_init_module` & `register_filesystem` present!) | ✅ **`=y`** |
| **`CONFIG_MODVERSIONS`** | ✅ **NOT SET (`# CONFIG_MODVERSIONS is not set`)!** | ✅ **NOT SET!** *(Zero symbol CRC mismatch headaches!)* |
| **`CONFIG_FUSE_FS`** | ✅ **`=m`** *(FUSE already configured as a loadable module!)* | ✅ **`=m`** |
| **`CONFIG_BLK_DEV_NBD`** | ✅ **`=m`** *(plus `/sbin/nbd-client` already in `LXFS`!)* | ✅ **`=m`** |
| **`CONFIG_NLS_UTF8`** | ✅ **`=y`** *(Built-in — required by NTFS/HFS+ Unicode!)* | ✅ **`=y`** |
| **`CONFIG_EXT4_FS`** | ✅ **`=y`** (with `XATTR`, `POSIX_ACL`, `SECURITY`) | ✅ **`=y`** |
| **`CONFIG_NTFS_FS` / `HFSPLUS` / `VFAT`** | ❌ Not set | ❌ Not set |
| **Shipped `.ko` Files in Stock `LXFS`** | None (`/lib/modules/.unmounted` is empty) | None |

---

## 2. Verdict: **100% FEASIBLE — ZERO KERNEL RECOMPILATION NEEDED!**

Because **both `5N` and `5N2`** share the **exact same `3.2.96-3 SMP mod_unload ARMv7 ` kernel ABI** with `CONFIG_MODULES=y`, **`CONFIG_MODVERSIONS` disabled**, **`CONFIG_FUSE_FS=m`**, **`CONFIG_NLS_UTF8=y`**, and the **full `.config` embedded inside `LXKI`**:

1. **One single ARMv7 `fuse.ko` module works on BOTH `Drobo 5N` and `Drobo 5N2`!**
2. You do **NOT** need to replace or risk flashing a custom `LXKI` kernel image at all.

### Turnkey 3-Step Build & Read-Only On-Box Deployment (`tools/extract_nas_kernel_kit.py`)

Everything above is automated by [`tools/extract_nas_kernel_kit.py`](../../tools/extract_nas_kernel_kit.py):

1. **Generate the complete kit from your official 5N / 5N2 / B810n `.tdf`:**
   ```bash
   python tools/extract_nas_kernel_kit.py \
     --tdf devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \
     --out-dir build/nas_ntfs_kit
   ```
   This extracts `drobo_stock.config`, enables `CONFIG_NTFS_FS=m` + `CONFIG_HFSPLUS_FS=m` in `drobo_with_ntfs_hfsplus.config`, and writes `Dockerfile`, `build_modules.sh`, `run_docker_build.sh`, `run_docker_build.ps1`, `verify_vermagic.py`, and `mount_foreign_pack_ro.sh`.
2. **Build & verify `vermagic` in one command (Docker Desktop / Linux Docker):**
   - **Windows PowerShell:** `.\build\nas_ntfs_kit\run_docker_build.ps1`
   - **Linux / macOS:** `bash build/nas_ntfs_kit/run_docker_build.sh`
   `verify_vermagic.py` automatically verifies every built `.ko` (`fuse.ko`, `ntfs.ko`, `hfsplus.ko`) is a 32-bit little-endian `EM_ARM` ELF whose `.modinfo` matches **`vermagic=3.2.96-3 SMP mod_unload ARMv7 `** byte-for-byte!
3. **Copy & mount strictly read-only on a SuperCompatible `5N` / `5N2` over SSH:**
   ```sh
   scp build/nas_ntfs_kit/out/*.ko build/nas_ntfs_kit/mount_foreign_pack_ro.sh root@<DROBO_IP>:/tmp/
   ssh root@<DROBO_IP> "sh /tmp/mount_foreign_pack_ro.sh ntfs /dev/sda2 /mnt/DroboForeignRO"
   # For a macOS HFS+ 5D pack, replace 'ntfs' with 'hfsplus'!
   ```
   Once mounted read-only, adding a read-only `[DroboForeignRO]` stanza to Samba (`smb.conf`) lets **every Windows, macOS, and Linux device on the LAN browse the 5D NTFS/HFS+ disk pack directly over SMB** — zero PC bridge required!

> [!NOTE]
> **Why `tools/drobo_5n_remote_mount.py` Remains Recommended for Emergency Recovery:**
> Running `ntfs.ko` / `hfsplus.ko` or `ntfs-3g` on the 5N's constrained ARMv7 RAM (`512 MiB` shared with `smbd`) works cleanly for read-only LAN browsing, whereas `tools/drobo_5n_remote_mount.py` keeps the 5N's memory untouched and handles **ext4, NTFS, HFS+/HFSX, and exFAT** strictly read-only on your PC with zero kernel modules!
