# Drobo 5N / 5N2 / B810n Pre-Built Kernel Modules (`Linux 3.2.96-3 SMP mod_unload ARMv7`)

Pre-compiled, debug-stripped, **live-QEMU-verified** ARMv7 Linux kernel modules for unmodified stock and OpenDrobo `*-ODP-CF-*` firmwares on **Drobo 5N (`4.2.1`)**, **Drobo 5N2 (`4.2.2`)**, and **Drobo B810n (`4.2.2`)** — all three models ship the exact same `Linux 3.2.96-3 #1 SMP` ARMv7 kernel (`vermagic=3.2.96-3 SMP mod_unload ARMv7 `, `# CONFIG_MODVERSIONS is not set`).

These modules enable **native on-box mounting of foreign Windows NTFS (`Drobo 5D / 5D3 / 5C / Gen3 / 8D / Mini`) and macOS HFS+ disk packs** directly inside a SuperCompatible Drobo 5N / 5N2 / B810n without needing a PC!

---

## Included Modules (`305 KiB` Total)

| Module | Size | Vermagic | Purpose | Live `insmod` Proof |
|---|---:|---|---|---|
| [`fuse.ko`](./fuse.ko) | `88,492 B` | `3.2.96-3 SMP mod_unload ARMv7 ` | Filesystem in Userspace (`API version 7.17`) for `ntfs-3g` / `sshfs` / custom FUSE mounts | ✅ Verified live inside unmodified Drobo 5N `LXKI.zImage` in QEMU `9.2.0` |
| [`ntfs.ko`](./ntfs.ko) | `123,984 B` | `3.2.96-3 SMP mod_unload ARMv7 ` | Kernel Read-Only NTFS driver (`2.1.30 [Flags: R/O MODULE]`) — zero-risk read-only Windows pack mount | ✅ Verified live inside unmodified Drobo 5N `LXKI.zImage` in QEMU `9.2.0` |
| [`hfsplus.ko`](./hfsplus.ko) | `92,424 B` | `3.2.96-3 SMP mod_unload ARMv7 ` | Kernel macOS HFS+ driver — mount Mac-formatted Drobo DAS packs read-only (`-o ro`) | ✅ Verified live inside unmodified Drobo 5N `LXKI.zImage` in QEMU `9.2.0` |

### Live QEMU `9.2.0` Verification Output (Unmodified Drobo 5N `Linux 3.2.96-3` Kernel)
```text
/ # insmod /tmp/ko/fuse.ko
[  172.036818] fuse init (API version 7.17)
/ # insmod /tmp/ko/ntfs.ko
[  172.058778] NTFS driver 2.1.30 [Flags: R/O MODULE].
/ # insmod /tmp/ko/hfsplus.ko
/ # cat /proc/modules
hfsplus 75747 0 - Live 0x7f050000 (O)
ntfs 98977 0 - Live 0x7f024000 (O)
fuse 66947 0 - Live 0x7f000000 (O)
/ # grep -E 'fuse|ntfs|hfsplus' /proc/filesystems
        fuseblk
nodev   fuse
nodev   fusectl
        ntfs
        hfsplus
```

---

## Quick Usage on a SuperCompatible Drobo 5N / 5N2 / B810n (SSH)

```sh
# 1. Copy the modules to /var/opendrobo/modules/ on your Drobo:
scp -O devices/drobo-5n/kernel-modules/*.ko root@<DROBO_IP>:/var/opendrobo/modules/

# 2. Load the desired module(s) over SSH:
ssh root@<DROBO_IP>
insmod /var/opendrobo/modules/ntfs.ko
insmod /var/opendrobo/modules/hfsplus.ko
insmod /var/opendrobo/modules/fuse.ko
cat /proc/modules

# 3. Mount a foreign Windows NTFS or macOS HFS+ DAS pack STRICTLY READ-ONLY:
mkdir -p /mnt/foreign_ro
mount -t ntfs -o ro,nls=utf8 /dev/sda1 /mnt/foreign_ro
# (or for macOS HFS+: mount -t hfsplus -o ro /dev/sda2 /mnt/foreign_ro)
```

> [!WARNING]
> Always mount foreign DAS packs with **`-o ro`** (read-only) first and verify `SuperCompatible` (`--preserve-dis`) is active before inserting a foreign disk pack into a NAS chassis!

---

## Rebuilding From Scratch

Reproduce all three `.ko` binaries deterministically using [`tools/extract_nas_kernel_kit.py`](../../../tools/extract_nas_kernel_kit.py) against any stock Drobo 5N `4.2.1` / 5N2 `4.2.2` / B810n `4.2.2` `.tdf`:

```bash
python tools/extract_nas_kernel_kit.py \
  --tdf devices/drobo-5n/custom-firmware/5N-ODP-CF-IMMORTAL_PMU/5N-ODP-CF-IMMORTAL_PMU.tdf \
  --out-dir build/nas_ntfs_kit
```
