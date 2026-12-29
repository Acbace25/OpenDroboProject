# DroboShare ("Sled") — OpenDrobo Custom Firmwares (`.tds`)

All custom firmwares below are built cleanly from the final official stock **DroboShare `v1.1.2.tds`** (`DSIH` v1) using [`tools/tds_pack.py`](../../../tools/tds_pack.py).

- **100% Bit-for-Bit Identical Stock Kernel:** Every build keeps the exact stock `v1.1.2` `uImage` (`Linux-2.6.12.6-arm1`) untouched — only the rootfs `.tar.gz` is patched.
- **Hardening Included in Every Build:** Locks the stock empty-password `user::500:500:` account (`user:!:500:500:`), sets a known `root` MD5-crypt password (`opendrobo`), null-routes dead Drobo / Data Robotics / Google Analytics domains in `/etc/hosts`, and writes `/etc/opendrobo-release`.
- **Reliable First-Boot SSH:** Starts Dropbear (`SSH-2.0-dropbear_0.48`) right after `mdev -s` in `/etc/init.sh` (guaranteeing `/dev/urandom` and `/dev/ptmx` already exist before Dropbear binds port 22).

---

## Choose Your Build

| Build Folder | Included Features | Best For | Size & SHA-256 |
|---|---|---|---|
| [**`DS-ODP-CF-SSH+HARDENED`**](DS-ODP-CF-SSH+HARDENED/README.md) | Hardened Stock `v1.1.2` + Persistent Admin SSH (`root` / `opendrobo`) + Zero Phone-Home `/etc/hosts` + Locked empty `user` account | Stock Gen1/Gen2 DroboShare owners wanting safe SSH access & flash-dumping capability without modifying `sledd` | `8,623,877 B` · `c0cc2b6b...29f16d17` |
| [**`DS-ODP-CF-SSH+UNIVERSAL_DAS`**](DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) | Everything above **PLUS 2-spot Universal Drobo DAS patch** (`usr/sbin/sledd` @ `0x4E410` `bne → NOP` + `0x92BD4` `"drobo\0" → "robo\0\0"`) unlocking **all `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) — **LIVE-VERIFIED on Drobo 5D `64 TiB` NTFS!** | Running a Drobo 5D / Mini / Gen3 / 5C / 5D3 / S / Pro on DroboShare over USB 2.0 + Gigabit Ethernet! | `8,623,878 B` · `5480b820...1cd013cb` |

---

## How to Flash (NO Old Drobo Dashboard 1.6.8 Needed!)

Official Drobo Dashboard `3.x` removed DroboShare support, and legacy `1.6.8` often fails on Windows 11 due to firewall rules & standalone discovery flags. **OpenDrobo flashes DroboShare natively over LAN (TCP 5000/5001 + UDP 5002 `flags=0x03`) with full pre-flight `DSIH` & `uImage` CRC verification:**

### Option A — 1-Click via OpenDrobo Web Dashboard (Recommended!)
1. Launch **OpenDrobo Web Dashboard** (`dashboard/web/launch_windows.bat` or `python dashboard/web/opendrobo_web.py`).
2. Enter your DroboShare's IP (e.g., `192.168.0.3`) and click **Connect** (or click **Scan LAN**).
3. Open the **SSH & Firmware** tab → select `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` (or `DS-ODP-CF-SSH+HARDENED.tds`) → click **OTA Flash Selected .tds to DroboShare**!
4. Wait ~45 seconds for DroboShare to flash & auto-reboot (**do NOT unplug power**).

### Option B — Direct CLI (`tools/droboshare_client.py`)
```powershell
# 1. Inspect live DroboShare serial, firmware & config
py tools\droboshare_client.py info 192.168.0.3

# 2. Validate & OTA-flash Universal DAS + SSH + Hardened firmware!
py tools\droboshare_client.py flash 192.168.0.3 --tds devices\droboshare\custom-firmware\DS-ODP-CF-SSH+UNIVERSAL_DAS\DS-ODP-CF-SSH+UNIVERSAL_DAS.tds --yes
```

## Important Safety Note Before Flashing

> **Single-Slot Kernel Flash Warning:** `sledd`'s upgrade routine writes the kernel directly to `/dev/mtdblock0` with no A/B fallback slot. **Do not unplug power during the ~30-second upgrade reboot.** If you have a 3.3 V USB-TTL adapter, capture a backup via the populated **`CON5` 2×5 UART0 header** first (see [`hardware-teardown.md`](../hardware-teardown.md#4-complete-brick-risk-analysis-droboshare-vs-drobo-5n--5n2--5d)).

## Connecting via SSH (Modern Windows 11 / macOS / Linux)

Because DroboShare ships **`SSH-2.0-dropbear_0.48`** (2006), modern OpenSSH clients require legacy KEX, RSA host-key, CBC cipher, and SHA-1 MAC compatibility flags:

```bash
ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 -o HostKeyAlgorithms=+ssh-rsa -o PubkeyAcceptedAlgorithms=+ssh-rsa -o Ciphers=+aes128-cbc -o MACs=+hmac-sha1 root@<DROBOSHARE_IP>
# Default password: opendrobo  (change immediately with `passwd` or rebuild with `--root-password`)
```

## Build Your Own Custom Password / Image

```powershell
py tools\tds_pack.py patch `
  --base v1.1.2.tds `
  --enable-ssh --harden --universal-das `
  --root-password "YOUR_NEW_PASSWORD" `
  --out my_custom_droboshare.tds
```

---

## Related Links
- [**DroboShare Physical PCB Teardown & Brick-Risk Analysis (`hardware-teardown.md`)**](../hardware-teardown.md)
- [**DroboShare Device Hub (`README.md`)**](../README.md)
- [**DroboShare Static Reverse-Engineering Dossier (`reverse-engineering.md`)**](../reverse-engineering.md)
- [**`tools/tds_pack.py`**](../../../tools/tds_pack.py)
