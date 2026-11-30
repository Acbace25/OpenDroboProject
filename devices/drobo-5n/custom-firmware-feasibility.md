# Drobo 5N Custom Firmware Feasibility Study (`.tdf` vs. DOM vs. Mainline Linux)

Byte-verified feasibility analysis of building custom Drobo 5N firmware — focusing on **hardened security** and **easy root login on both OSes (Linux & VxWorks)** — proven directly from unstripped Drobo 5N `4.2.1` `vxWorks` and `4.2.1`/`4.3.1` `rootfs.jffs2` (`LXFS`).

---

## 1. Executive Verdict: YES — `.tdf` Firmware Is Completely Unsigned!

Disassembling `flashCheckHeader` (`0x01289bfc`) and `flashCheckSignature` (`0x01289dfc`) in unstripped Drobo 5N `4.2.1` [`vxWorks`](firmware/4.2.1/README.md) proves that the Drobo 5N has **NO RSA, NO ECDSA, NO SHA-256 HMAC, and NO hardware secure boot**.

The entire `.tdf` (`TDIH` 556-byte header) validation is just **IEEE CRC-32 + three XORs with one hardcoded 32-bit constant (`imageKey = 0x18812005` @ `0x013b1e24`)**:

```python
# Exact flashCheckSignature @ 0x01289dfc (verified 5/5 on 3.1.1, 4.1.2, 4.2.1, 4.3.0, 4.3.1):
IMAGE_KEY    = 0x18812005
payload_size = len(payload)                                  # stored BE u32 at 0x02C
payload_crc  = zlib.crc32(payload) & 0xFFFFFFFF              # stored BE u32 at 0x030
header_sig   = IMAGE_KEY ^ payload_crc ^ payload_size ^ build_tag  # stored BE u32 at 0x138
# Header CRC-32 (stored BE u32 at 0x134):
#   zlib.crc32(hdr_556_bytes with [0x134:0x138] zeroed)
# Per-segment CRC-32 (each 24-byte entry starting at 0x16C, +0x14):
#   zlib.crc32(segment_bytes)
```

| Official Release | `build_tag` (`0x00C`) | `payload_size` (`0x02C`) | `payload_crc` (`0x030`) | `header_sig` (`0x138`) | Formula Exact Match? |
|---|---|---|---|---|---|
| `3.1.1` | `0x0023002d` | `50,099,367` | `0xb0fd47c9` | `0xaaa31346` | ✅ **EXACT** |
| `4.1.2` | `0x00739c98` | `53,367,133` | `0xd1a992d2` | `0xca757f12` | ✅ **EXACT** |
| `4.2.1` | `0x007bbdaf` | `53,588,953` | `0xa7f8f416` | `0xbc33da65` | ✅ **EXACT** |
| `4.3.0` | `0x007dca98` | `53,607,167` | `0x154a9e36` | `0x0e878e54` | ✅ **EXACT** |
| `4.3.1` | `0x007ecaf9` | `53,607,167` | `0xca5f185a` | `0xd1910859` | ✅ **EXACT** |

**What this means:** Our zero-dependency Python packer **[`tools/tdf_pack.py`](../../tools/tdf_pack.py)** is **built and verified** — it reproduces **all 5 official Drobo 5N `.tdf` releases (`3.1.1`–`4.3.1`) AND Drobo 5D releases (`4.1.3` & `4.2.3`) byte-for-byte with identical SHA-256 hashes**, can replace individual segments (such as `LXFS` = `rootfs.jffs2`, 240 × `128 KiB` LE JFFS2 eraseblocks = `30 MiB`), and blocks U-Boot (`UBSW` / `UBBB` / `UBWH`) modifications unless `--allow-uboot` is explicitly supplied! The exact same `imageKey = 0x18812005` formula has also been confirmed on Drobo 5D/Mini, Drobo 5D3 (`Marvin`), Drobo 5N2, and DroboPro ([`devices/README.md`](../README.md)).

---

## 1.5. Cross-Compiling Native Binaries for Stock Drobo 5N Linux (`scarpazza/crossdrobo`)

When building updated userspace binaries (modern Dropbear/OpenSSH, OpenSSL, Samba, or lightweight utilities) to drop into either `/mnt/DroboFS/Shares/DroboApps/` or a custom `LXFS` (`rootfs.jffs2`) image, you must match the stock Drobo 5N Linux ABI exactly:

- **Target Triple & ABI:** `armv7l-unknown-linux-gnueabi` (ARMv7 Little-Endian, **EABI5 soft-float**, `Marvell PJ4Bv7`)
- **Stock Kernel & C Library:** **Linux `3.2.96-3`** headers + **`glibc 2.25`**

A ready-made community cross-compiler matching this exact ABI is maintained at [**`github.com/scarpazza/crossdrobo`**](https://github.com/scarpazza/crossdrobo) (pre-built for macOS x86_64 — `GCC 7.2.0`, `binutils 2.34`, `glibc 2.25`, `Linux 3.2.96` kernel headers):

```sh
# Example from github.com/scarpazza/crossdrobo (macOS host -> Drobo 5N target):
armv7l-unknown-linux-gnueabi-gcc hello.c --sysroot /opt/local/crossdrobo -L/opt/local/crossdrobo/lib -l:libc-2.25.so -o hello
```

*(Because the upstream binary tarball is ~61 MiB and macOS-specific, we credit and link [`github.com/scarpazza/crossdrobo`](https://github.com/scarpazza/crossdrobo) rather than mirroring the binary archive inside Git. On Linux/Windows-WSL build hosts, the same `armv7l-unknown-linux-gnueabi` / `Linux 3.2.96` / `glibc 2.25` — or static `musl` targeting Linux 3.2 syscalls — target specification can be built cleanly with `crosstool-ng`.)*

---

## 2. Root Access on Both OSes — What Already Exists Inside Stock `4.2.1` / `4.3.1`

### A. Linux OS (CPUs 1–3, `LXFS` / `rootfs.jffs2` — **Easy & Clean**)
Inspecting stock `4.2.1` and `4.3.1` `rootfs.jffs2` revealed that Drobo's own engineers left **Dropbear SSH** already built into the firmware:
- **`/etc/init.d/rcS` (lines 24–25):**
  ```sh
  # Uncomment the following line to enable a debug SSH connection on boot.
  # /usr/local/sbin/dropbear.sh start &
  ```
- **`/usr/local/sbin/dropbear.sh`:** Generates RSA/ECDSA host keys in `/var/dropbear` (persisted on writable 3 MiB NOR `/var`), starts `dropbear`, monitors it with `monit`, and even contains a hidden `_rcs_start()` that waits 10 seconds at boot for a UDP packet on port `4999` (`nc -v -l -u -p 4999 -w 10 -e /usr/local/sbin/dropbear.sh start verbose &`).
- **`/etc/shadow`:** Ships with `root:!*:...` (password locked).
- **`/etc/inittab`:** Runs `::respawn:-/bin/sh` — giving a passwordless root shell on rear `UART1` (`JP2`).

**In a custom `LXFS` rootfs (`30 MiB` JFFS2):**
1. Uncomment `/usr/local/sbin/dropbear.sh start &` in `/etc/init.d/rcS` (or ship a modern statically linked Dropbear / OpenSSH with modern Ed25519 / ChaCha20-Poly1305 ciphers).
2. Enable SSH public-key auth (`authorized_keys` persisted on `/var/dropbear` or `/mnt/DroboFS/System/`) and/or set a strong hashed `root` password in `/etc/shadow`.
3. Remove the unauthenticated UDP port `4999` debug hook (`_rcs_start`) and tighten exposed services.

### B. VxWorks OS (CPU 0, `vxWorks` + `runesa.vxe` — **Hardware Split Constraint**)
On the Drobo 5N's dual-OS AMP split ([`dual-os-amp.md`](dual-os-amp.md)):
- **Linux (CPUs 1–3)** owns the physical Gigabit Ethernet jack (**`eth0`**) and `UART1` (`JP2`).
- **VxWorks (CPU 0)** owns SATA, PMU, I²C LEDs, USB DOM, and **`UART0` (`JP3`)** — it does **not** directly own `eth0`; it talks to Linux over a 1 MiB shared-memory IPC ring (`mv_sh_mem=0x80000000:0x100000`, `intercoreDrv`).

Therefore, getting root/shell access on VxWorks has two paths:
1. **Immediate (No VxWorks Binary Patch Needed):** Connect a 3.3 V USB-TTL adapter to front header `JP3` (`J3` seated, `115200 8N1`) for full `[vxWorks *]#` + `td_debug` (`qwer`) shell access.
2. **Over the Network via Linux SSH (Custom `.tdf` Phase 5 Research):** Because `vxWorks` is completely unstripped (27,921 symbols + DWARF) and shares `intercoreDrv` with Linux, we can add a lightweight VxWorks shell proxy / virtual console bridged across `mv_sh_mem` (accessible **only** after authenticating as `root` over SSH on Linux — never exposed directly to the LAN!).

---

## 3. Security Reality Check: What `.tdf` Can and Cannot Fix

| Security / Feature Goal | Patched `.tdf` (Stock `LxImage` 3.2.96 + Custom `LXFS`) | Mainline Debian 13 (Linux 6.12 on All 4 Cores) |
|---|---|---|
| **Keeps 100% Stock BeyondRAID (`runesa.vxe`)** | ✅ **Yes** (works immediately with existing disk packs!) | ❌ No *(uses `mdadm`/ZFS/Btrfs until Phase 4 Open BeyondRAID)* |
| **Root SSH Login (Ed25519 keys, modern ciphers)** | ✅ **Yes** (uncomment `dropbear.sh` + drop in modern static Dropbear/OpenSSH) | ✅ **Yes** (standard Debian `openssh-server`) |
| **Disable SMBv1 / Enforce SMB2 & SMB3** | ✅ **Yes** (`4.2.1` has Samba `4.4.16`; `4.3.1` has Samba `4.10.6`; `/etc/samba/smb.conf` loads `/mnt/DroboFS/System/samba/data/custom.conf`) | ✅ **Yes** (modern Debian Samba 4.22+, full SMB3.1.1) |
| **Modern Patched Samba / OpenSSL Userspace** | ⚠️ **Partial** — possible via static ARMv7 cross-compile (musl/uclibc targeting Linux 3.2 syscalls), constrained by 30 MiB JFFS2 NOR slot | ✅ **Full** (`apt upgrade` security updates) |
| **Modern Linux Kernel Security (TCP/IP stack CVEs)** | ❌ **Limited** — stock `LxImage` is **Linux 3.2.96** (2012); upgrading the AMP kernel requires forward-porting Marvell's proprietary `mv_ipc` / `intercore` drivers | ✅ **Full** (Mainline Linux 6.12+) |
| **Reversibility / Brick Safety** | ✅ **High** — `rfs0`/`rfs1` (NOR A/B) and `*_prev` (eUSB DOM A/B) provide rollback, **provided you back up NOR & DOM first and never touch U-Boot (`UBSW`)** | ✅ **High** — boots from spare USB stick via `ENVY.bin`, original DOM untouched |

---

## 4. Recommended Safe Roadmap for Custom `.tdf` Development

1. **Before flashing ANY custom `.tdf`:**
   - Pull the internal eUSB DOM and keep a byte-for-byte backup image safe (already done!).
   - Back up NOR `mtd0`–`mtd3` (`nor_hdr`, `var`, `rfs0`, `rfs1`) over `JP2` serial/network (`cat /dev/mtdN | nc ...`), and **never include a `UBSW` (U-Boot) segment** in custom `.tdf` builds so U-Boot stays 100% untouched!
2. **Milestone 1 — Minimal "Root & Security" Custom `.tdf` (`4.2.1` or `4.3.1` base):**
   - ✅ **[`tools/tdf_pack.py`](../../tools/tdf_pack.py) built & 5/5 SHA-256 round-trip verified** on `3.1.1`, `4.1.2`, `4.2.1`, `4.3.0`, and `4.3.1` (covered by [`tools/test_tdf_pack.py`](../../tools/test_tdf_pack.py)).
   - Next: Unpack `rootfs.jffs2`, enable hardened `dropbear` SSH with Ed25519 key auth + root password, enforce `server min protocol = SMB2` (disabling SMBv1), strip UDP `4999`, repack with `mkfs.jffs2 -l -e 0x20000 --pad=0x1e00000`, patch `LXFS` via `tools/tdf_pack.py patch`, and test safely in the inactive A/B slot (`rfs0`/`rfs1`).
3. **Milestone 2 — VxWorks Intercore Console Bridge & Front-Panel LEDs:**
   - ✅ **All front-panel LEDs, 10 Blue capacity-gauge LEDs, buttons & PMU dimming/power-off completely decoded** from unstripped `vxWorks` & `runesa.vxe` — see [`leds-and-i2c.md`](leds-and-i2c.md) and [`pmu-msp430-protocol.md`](pmu-msp430-protocol.md).
   - Next: Explore bridging `[vxWorks *]#` over `intercoreDrv` so an SSH root session on Linux can inspect/control VxWorks & BeyondRAID live with no serial cable!
4. **Long-Term Maximum Security:** Pair **Mainline Debian 13 (Linux 6.12)** ([`custom-linux/`](custom-linux/README.md)) with our front-panel LED/PMU daemons and (ultimately) the Phase 4 clean-room Open BeyondRAID engine.
