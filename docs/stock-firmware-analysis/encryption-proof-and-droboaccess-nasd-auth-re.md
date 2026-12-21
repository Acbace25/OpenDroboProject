# 18-Model Encryption-at-Rest Proof, `HAManager` / `nasd` Auth & `DroboAccess` / `myDrobo` Tunnel Dissection

> **Forensic Source:** Full binary & decompressed-payload sweep across **all 18 Drobo firmware families** (including both `TDIH v2` `.tdf`, legacy `TDIH v1` `.tdz`, and `DroboShare` `.tds` archives), Ghidra `12.2` C decompilation of **`HAManager::AdminLogin @ 0x11d8a0`** and **`HAManager::SetCHAPPassword @ 0x11d340`** in `runesa_5d_423.vxe`, static dissection of `5N` `/sbin/nasd` (`1,534,216 B`), and full archive inspection of **`DroboAccess.tgz` (`34.5 MB`, `12,156` files)** and **`myDrobo.tgz` (`128` files)**.

---

## Executive Summary

1. **Definitive 18/18 Model Proof: ZERO Native BeyondRAID Volume Encryption at Rest Exists.** No Drobo model ever implemented firmware-level disk-pack encryption (`dm-crypt`, `LUKS`, `AES-XTS`, or proprietary block-layer encryption). Every BeyondRAID recovery pack is stored in **plaintext** (or host-OS-encrypted only if the user created a BitLocker / FileVault / VeraCrypt / LUKS container inside the exported LUN). Every single `Encrypt*` string in Drobo firmware belongs strictly to **`FlashConfigData::EncryptDiag` / `encryptData`** (diagnostic log obfuscation), plus two verified false-positive non-BeyondRAID hits explained in Section 1.2 below.
2. **Broken "Encryption" in `HAManager::AdminLogin` & `SetCHAPPassword`:** Ghidra `12.2` decompilation proves that BOTH `AdminLogin` (username & password) and `SetCHAPPassword` (iSCSI CHAP secret) obfuscate credentials using the **exact same hardcoded static Numerical Recipes LCG keystream** (`SEED = 0x348A7D74`, `MULT = 0x0019660D`, `INC = 0x3C6EF35F`) with **zero nonce, zero salt, and zero per-session entropy** — and `SetCHAPPassword` then stores the plaintext CHAP password directly into `LunInfoRecord` on disk!
3. **`DroboAccess` + `myDrobo` Architecture Fully Mapped:** `DroboAccess` (`9.1.8.127`) is white-labeled **OwnCloud** running locally on Apache (syncing `admin.conf` and `shares.conf` via `incron` → `ocadapter`), while **`myDrobo` (`1.1.1.121`)** exposes it to the public internet via **`libpagekite.so` (`PageKite` reverse-proxy tunnel)** connected to `fe.mydrobo.com` with automated Let's Encrypt (`lego` / `lerunner`) TLS certificates and `monit` supervision.

---

## 1. Definitive 18-Model Encryption-at-Rest Sweep

Every official stock firmware package across all 18 Drobo models was unpacked (including `TDIH v2` segments `VXIM`/`VXI2`/`RTPI`/`LXKI`/`LXFS`, `TDIH v1` `.tdz` embedded gzip payloads, and `DroboShare` `.tds` gzip rootfs/kernel images) and scanned for `dm-crypt`, `cryptsetup`, `LUKS`, `AES-XTS`, `VolumeEncrypt`, `DiskEncrypt`, `FullDiskEncrypt`, `EncryptDiag`, `encryptData`, and `"DataRobotics Encrypted Data File"`:

| # | Model | Firmware Audited | Container / Segments | BeyondRAID Volume Encryption? | Exact Crypto / Encrypt Hits Found |
|---|---|---|---|---|---|
| 1 | **Drobo Gen2** | `1.4.2` | `TDIH v1` `.tdz` (`8.04 MB` gzip VxWorks) | ❌ **NONE** | `EncryptDiag` (3), `encryptData` (1), `"DataRobotics Encrypted Data File"` (diag logs only) |
| 2 | **Drobo S** | `2.1.5` | `FPGA` + `VXIM` | ❌ **NONE** | `EncryptDiag`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 3 | **DroboPro** | `1.2.3` | `LXKI` + `LXFS` + `VXIM` | ❌ **NONE** | `EncryptDiag`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 4 | **Drobo FS** | `1.2.7` | `TDIH v1` `.tdz` (`LXKI` + `LXFS` + `VXIM`) | ❌ **NONE** | `EncryptDiag` (3), `"DataRobotics Encrypted Data File"` (diag logs only) |
| 5 | **Drobo B800fs** | `2.1.8` | `TDIH v1` `.tdz` (`LXKI` + `LXFS` + `VXIM`) | ❌ **NONE** | `EncryptDiag` (3), `"DataRobotics Encrypted Data File"` (diag logs only) |
| 6 | **Drobo B800i** | `2.0.6` | `TDIH v1` `.tdz` (`LXKI` + `LXFS` + `VXIM`) | ❌ **NONE** | `EncryptDiag` (3) + stock Linux `drivers/md/dm-crypt.c` unused kernel module string *(see §1.2)* |
| 7 | **Drobo B1200i** | `1.3.7` | `LXKI` + `LXFS` (MIPS64 BE) | ❌ **NONE** | **Zero** hits in `LXKI` or `LXFS` |
| 8 | **Drobo Mini** | `3.5.5` | `VXIM` | ❌ **NONE** | `EncryptDiag`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 9 | **Drobo Gen3** | `4.2.3` | `VXIM` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 10 | **Drobo 5C** | `4.2.3` | `VXIM` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 11 | **Drobo 5D** | `4.2.3` | `VXIM` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 12 | **Drobo 5D3** | `4.2.3` | `VXIM` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 13 | **Drobo 8D** | `4.2.3` | `VXIM` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` (diag logs only) |
| 14 | **Drobo 5N** | `4.2.1` | `VXI2` + `RTPI` + `LXKI` + `LXFS` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` in `RTPI` (diag logs only) |
| 15 | **Drobo 5N2** | `4.2.2` | `VXI2` + `RTPI` + `LXKI` + `LXFS` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` in `RTPI` (diag logs only) |
| 16 | **Drobo B810n** | `4.2.2` | `VXI2` + `RTPI` + `LXKI` + `LXFS` | ❌ **NONE** | `EncryptDiag`, `encryptData`, `"DataRobotics Encrypted Data File"` in `RTPI` (diag logs only) |
| 17 | **Drobo B810i** | `2.0.1` | `VXI2` + `RTPI` + `LXKI` + `LXFS` | ❌ **NONE** | `EncryptDiag`/`encryptData` in `RTPI` + 1 random zlib false-positive `"LUKS"` *(see §1.2)* |
| 18 | **DroboShare** | `1.1.2` | `.tds` (gzip ext2 rootfs + uImage) | ❌ **NONE** | `libblkid` magic probe strings (`LUKS\xba\xbecrypto_LUKS`) only *(see §1.2)* |

### 1.2 Forensic Accounting of Every Non-`EncryptDiag` Keyword Hit

To leave zero doubt in the recovery community, every single hit for `LUKS` or `dm-crypt` across all 18 images was inspected at the exact byte offset:

1. **Drobo B810i (`2.0.1`) `LXFS` offset `0x2b3c53` (`"LUKS"`):** Raw bytes surrounding `0x2b3c53` (`...L..&Q._.g...LUKS.\@.{.....1WP...`) are **high-entropy zlib-compressed JFFS2 data**, not ASCII text! Extracting all `767` files from B810i `LXFS` confirms **zero** `cryptsetup`, `luks`, or `dm-crypt` binaries or scripts exist.
2. **Drobo B800i (`2.0.6`) `LXKI` (`"dm-crypt"` × 2):** Located in the Marvell Kirkwood Linux `2.6` iSCSI-target kernel (`drivers/md/dm-crypt.c`, `ocf_rd_cb: crp is NULL!!`) inherited from Marvell's stock OCF (OpenBSD Cryptographic Framework) defconfig. No `cryptsetup` userland exists in `LXFS`, and BeyondRAID itself runs strictly inside VxWorks (`VXIM`) with zero disk encryption.
3. **DroboShare (`1.1.2`) `.tds` ext2 rootfs (`"LUKS"` × 12):** Literally the standard `e2fsprogs` / `libblkid` filesystem-magic detection table (`ocfs2`, `crypt_LUKS`, `LUKS\xba\xbe`, `romfs`, `sysv`, `xenix`, `minix`, `vxfs`) used when probing USB-attached filesystems.

### 1.3 Recovery Implication

**No BeyondRAID pack is ever locked by a hidden Drobo volume key.** If a recovered Drobo virtual volume appears unreadable after BeyondRAID reconstruction in [`beyondraid/recovery/`](../../beyondraid/recovery/), the encryption is strictly **host-OS-level** (Windows BitLocker, macOS FileVault / CoreStorage, Linux LUKS, or VeraCrypt) inside the exported LUN, which unlocks normally with the user's own OS password/recovery key once the raw LUN is mounted read-only!

---

## 2. `HAManager` Credential Obfuscation Dissection (Ghidra `12.2`)

Decompiling `HAManager::AdminLogin @ 0x11d8a0` and `HAManager::SetCHAPPassword @ 0x11d340` in `runesa_5d_423.vxe` uncovers the exact wire obfuscation shared by Drobo Dashboard and firmware:

### 2.1 The Hardcoded Numerical Recipes LCG Keystream

Both `AdminLogin` and `SetCHAPPassword` use the **exact same deterministic 32-bit Linear Congruential Generator** (constants extracted directly from `.rodata` at `0x11dc38`–`0x11dc40`):

```python
def drobo_ham_xor_keystream(length: int) -> bytes:
    """Exact static keystream used by HAManager::AdminLogin & HAManager::SetCHAPPassword."""
    state = 0x348A7D74  # @ 0x11dc38 (881,491,316)
    out = bytearray()
    for _ in range(length):
        state = (state * 0x0019660D + 0x3C6EF35F) & 0xFFFFFFFF  # Numerical Recipes LCG
        out.append(state & 0xFF)
    return bytes(out)

# First 16 bytes (identical to SetCHAPPassword's unrolled XOR immediates!):
# 43 C6 6D E8 27 5A F1 9C 4B 2E B5 90 AF 42 B9 C4
```

### 2.2 `HAManager::AdminLogin @ 0x11d8a0`

- **Wire Payload (`0xA7` = `167` bytes):**
  - `[0..4]`: 5-byte command header
  - `[5..0x55]` (`81` bytes): Username XORed with `drobo_ham_xor_keystream(81)` (forced NUL at `+0x55`)
  - `[0x56..0xA6]` (`81` bytes): Password XORed with the **exact same reset keystream** `drobo_ham_xor_keystream(81)` (forced NUL at `+0xA6`)
- **Verification:** Compares decrypted strings via `strcmp(ham + 0x99E, user)` and `strcmp(ham + 0x9EF, pass)`; returns `0` on match or `0x22` on failure. Because both fields reuse the same static keystream, `ct_user ^ ct_pass == pt_user ^ pt_pass` directly on the wire even without knowing the seed!

### 2.3 `HAManager::SetCHAPPassword @ 0x11d340`

- **Wire Payload (`0x17` = `23` bytes):**
  - `[0..4]`: 5-byte header
  - `[5]`: Target LUN index (`0..15`; rejects `> 15` with status `0x20`)
  - `[6..21]` (`16` bytes): iSCSI CHAP secret XORed in-place with the GCC-unrolled static 16-byte pad `43 C6 6D E8 27 5A F1 9C 4B 2E B5 90 AF 42 B9 C4` (byte-for-byte identical to the first 16 outputs of the `AdminLogin` LCG!)
  - `[22]`: Forced NUL terminator (`0x00`)
- **Storage:** Calls `LunInfoManager::ReadRecord(lun)` → `strcpy(record + 0x46, plaintext_chap)` → `LunInfoManager::WriteRecord(lun)`, persisting the CHAP secret in plaintext inside the LUN metadata record.

---

## 3. `/sbin/nasd` Authentication Architecture (`5N` / `5N2` / `B810n`)

Static analysis of `5N` `/sbin/nasd` (`1,534,216 B`) confirms how NAS authentication differs from DAS/iSCSI:

| Surface | Port / File | Mechanism & Security Notes |
|---|---|---|
| **Dashboard Command Channel** | TCP `5000` (notify) / TCP `5001` (`TMCmd`) | Plaintext binary/XML `DRINASD\0` framing; login packet checked by `Command Conn login` (`DNASAuthenticate`); **no TLS** on ports `5000`/`5001`! |
| **Admin & Share Config Store** | `/mnt/DroboFS/System/DNAS/configs/admin.conf`, `shares.conf` | XML documents maintained by `DNASConfig` (with `.tmp.backup` & `/tmp/nasd/*.scratch` atomic swap); password hashes also synced to `/etc/passwd` + `/etc/shadow` for Samba/AFP. |
| **Share Deletion Safety Gate** | `DNAS::ValidateShareDeleteConfirmation` | Requires an explicit delete-confirmation token in `DNASSetAllConfig` to guard against accidental share deletion. |
| **SMTP Alert Client (`libcurl`)** | Outbound TCP `25`/`465`/`587` | Supports `AUTH PLAIN`, `LOGIN`, `CRAM-MD5`, `DIGEST-MD5`, `NTLM`, `GSSAPI`, `XOAUTH2`, and SSL/TLS (via `libcurl` + OpenSSL linked into `nasd`). |
| **Internal `UCrypto` Helper** | `UCrypto::ProcessData()` | 128-byte block buffer helper used for diagnostic encryption (`EncryptDiag`), not volume encryption. |

---

## 4. `DroboAccess` (`9.1.8.127`) & `myDrobo` (`1.1.1.121`) Cloud-Tunnel Dissection

Unpacking both official DroboApps (`DroboAccess.tgz` and `myDrobo.tgz`) resolves how Drobo's cloud remote-access stack actually operated — and why it stopped working after Drobo Inc.'s bankruptcy:

### 4.1 `DroboAccess` (OwnCloud `9.1.8.127` Local Web App)

- **Engine:** Full OwnCloud `9.1.8.127` PHP web app (`12,156` files, `34.5 MB`) styled with a custom Drobo theme (`app/themes/drobo/`), served locally through the Drobo Apache app (`/DroboAccess` alias, local backend port `18060`).
- **Live NAS User & Share Sync (`DroboAccess.incron`):**
  ```text
  /mnt/DroboFS/System/DNAS/configs/admin.conf  IN_CREATE,IN_DELETE,IN_CLOSE_WRITE  flock .../incron.lock .../ocadapter sync -a
  /mnt/DroboFS/System/DNAS/configs/shares.conf IN_CREATE,IN_DELETE,IN_CLOSE_WRITE  flock .../incron.lock .../ocadapter sync -a
  ```
  Whenever Drobo Dashboard adds/edits a NAS user or share, `incron` fires `ocadapter` to mirror the account and share permissions into OwnCloud's local database.

### 4.2 `myDrobo` (`1.1.1.121` — `libpagekite.so` Reverse-Proxy Cloud Tunnel)

`myDrobo` was **not** a bespoke VPN protocol — it bundled open-source **PageKite (`libpagekite.so.1.0.0`)** supervised by `monit` (`etc/monitrc`) and paired with **Let's Encrypt (`libexec/lego`)**:

| Component | Path inside `myDrobo.tgz` | Exact Role |
|---|---|---|
| **Reverse Tunnel Library** | `lib/libpagekite.so.1.0.0` + `libexec/pkrunner` + `libexec/pkadapter` | Connects outbound TLS tunnel to **`fe.mydrobo.com`** and publishes `*.mydrobo.com` subdomains for supported DroboApps (`etc/pk/DroboAccess`, `etc/pk/koken`, `etc/pk/wordpress`) |
| **Account / Domain Registration** | `libexec/droboreg` + `bin/myDrobo.sh` | Registers the Drobo's 15-character serial number (`host_uid.txt`) and claims `<name>.mydrobo.com`; watches `admin.conf` via `myDrobo.incron` |
| **TLS Certificate Automation** | `libexec/lego` + `libexec/lerunner` + `libexec/leadapter` + `libexec/renewcerts.sh` | Automated ACME HTTP-01 (`webroot/.well-known/acme-challenge`) Let's Encrypt certificate provisioning & renewal |
| **Process Supervisor** | `libexec/monit` + `etc/monitrc` | Keeps `pkrunner` and `lerunner` alive and checks relay reachability via `dig` → `ping` → `curl https://<relay>/` → `pkrunner status` (4-bit status mask `0..15`) |
| **Dead Cloud Dependency** | `PAGEKITE_RELAY='fe.mydrobo.com'` | Since Drobo Inc.'s servers (`fe.mydrobo.com`, `myproducts.drobo.com`) are defunct, `myDrobo` can never register or connect unless pointed at a self-hosted PageKite frontend — or replaced cleanly by modern WireGuard / Tailscale / reverse-proxy access on your LAN router. |

> [!TIP]
> **Security Recommendation:** Do **not** run `DroboAccess` (OwnCloud `9.1.8` from 2017 on PHP 5/7) or `myDrobo` exposed to the public internet. Use an **OpenDrobo Hardened Firmware (`ODP-CF`)** with `/etc/hosts` blackholing all defunct `*.drobo.com` domains, keep ports `5000`/`5001` strictly on a trusted LAN, and use a modern router-side VPN (WireGuard/Tailscale) if you need remote access.
