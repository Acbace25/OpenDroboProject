# Drobo B800fs / ProFS ("Fugitoid", 8-Bay NAS) — Static Firmware RE & Full Physical Teardown

8-Bay Gigabit Ethernet **Network-Attached Storage (NAS)** unit (**2 × 1 GbE with Linux link bonding**, dual-OS Marvell `MV78200`), owned by **Acbace25** — both **static firmware reverse engineering (`FW 2.1.8`)** AND **complete physical teardown + 50 MP silicon BOM verification** are now **complete**!

- 🔧 **[Complete Step-by-Step Hardware Teardown Guide, Screw Map & Verified Silicon BOM (48 EXIF-Stripped Photos)](hardware-teardown/README.md)** 🆕 — Full disassembly, high-voltage internal PSU safety warning (`FSP180-1H01`), `55-002011-01` 3-cell battery removal, `DroboPro MB V3.1` & `BP V3.1` silicon BOM, and `J2`/`J3` UART + `CON1` JTAG + `J13` header guide!

---

## 1. Verified Hardware & Firmware Architecture (`FW 2.1.8`, `release.Fugitoid.tdf`)

Unpacked and statically analyzed from official `Drobo-B800fs-ProFS-firmware-2.1.8.zip` → `Drobo-B800fs-Firmware-2.1.8.tdz` (standard ZIP wrapping `release.Fugitoid.tdf`, `28,510,175` bytes):

| Property | Verified Hardware & Static RE Finding |
|---|---|
| **Model & Codename** | **Drobo B800fs** (also sold as **DroboPro FS**), chassis P/N `913-20001-001`, TDIH model = **`Fugitoid`** |
| **PCB Revisions (Verified)** | Mainboard **`DroboPro MB V3.1`** (`Data Robotics 200-00021-004` / `100-00032-001`) · Backplane **`DroboPro BP V3.1`** (`200-00022-004`) |
| **Container Format** | `.tdz` (standard ZIP) wrapping **`TDIH v5`** (`556`-byte header, identical `imageKey = 0x18812005` XOR signature and IEEE CRC-32 as 5N/5N2/5D!) |
| **Bays & SATA Silicon** | 8 × 3.5" SATA front bays driven by **2 × Marvell `88SX7042-BDU1`** (`U24`, `U25` — **8 dedicated native PCIe SATA-II lanes, zero port multipliers!**) |
| **Network Silicon** | **2 × Gigabit Ethernet** (`eth0` + `eth1` via **Marvell `88E1121R-TFE1`** dual RGMII PHY `U46`, supports Linux `bond0` via `/sbin/ifenslave bond0 eth0 eth1` when `/var/network/bonding` exists) |
| **SoC, RAM & Dual-OS AMP** | Marvell **`MV78200`** Discovery Innovation dual-core ARMv5TE AMP + **`512 MiB` DDR2-800** (`4 × SK hynix H5PS1G63JFR-S5C`) — **Core 0 runs VxWorks 5.5** (`Fugitoid.release.bin`) and **Core 1 runs Linux `2.6.22.18`** (`nasd-fugi`, Samba, AFP, Dropbear SSH, DroboSync, DroboApps), over `/lib/modules/shared_mem.ko` |
| **Flash (`U5`, Verified)** | **Spansion `S29GL512P11TFI01`** (**`64 MiB` parallel CFI NOR**, TSOP-56, paired with TI `SN74ALVCH162260` buffer `U4`) — 100% confirms `@iGino`'s Issue #10 live `mtdparts=cfi_flash_0:3m@1m(kernel),21m@4m(root_fs),2m@59m(var)` & dual U-Boot banks (`flashboot 1` / `flashboot 2`) |
| **PMU & Power (Verified)** | **TI `MSP430F2132`** (`U47`, 28-pin TSSOP) · Internal **FSP `FSP180-1H01`** (`+12 V === 15 A`, `180 W`) PSU · **`55-002011-01` Rev. 01** (`3.7 V 7500 mAh / 27.75 Wh` 3-cell 18650 pack on `CON5`) + `CR2032`/`BR2032` RTC cell |
| **Backplane Silicon** | **`2 × NXP PCA9555`** (`U19`, `U21` I²C GPIO expanders) · **`2 × TI/National LM95234`** (`U18`, `U20` 4-channel SMBus thermal sensors) · **`16 × Fairchild FDS4435BZ`** (`U2`–`U17` per-bay `+12 V`/`+5 V` MOSFETs) |
| **Debug Headers (Verified)** | **`J2` & `J3`** (populated 4-pin 3.3 V dual UARTs: Linux + VxWorks) · **`CON1`** (unpopulated 20-pin ARM JTAG) · **`J13`** (populated 4-pin front-edge candidate `MSP430F2132` SBW header — verify continuity first) |
| **BeyondRAID Layout** | **NAS (Major `2`, `ext4`, up to two 16 TiB volumes: `/mnt/DroboFS` & `/mnt/DroboFS1`)** — supports **6- to 8-bay** SDR and DDR stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`; static RE proved **zero `PQStripe`** compiled!) |

### `release.Fugitoid.tdf` Segment Map (`TDIH v5`)

| Segment | Offset (`payload+`) | Size | Format & Verified Contents |
|---|---:|---:|---|
| **`LXKI`** | `0x000000` | `1,630,088` B | U-Boot `uImage` (`Linux-2.6.22.18`), decompresses to `3,341,908` B `vmlinux`: `Linux version 2.6.22.18 (root@jwinfield01) (gcc version 4.2.0 20070413 (prerelease)) #1 Thu Nov 19 15:41:43 PST 2015` |
| **`LXFS`** | `0x300000` | `22,020,096` B (`21 MiB`) | **Little-endian JFFS2** (`0x1985` magic, `620` dirents; `8,903` zlib + `454` raw + `2` rtime data nodes) — complete Linux root filesystem |
| **`VXIM`** | `0x1800000` | `3,343,795` B | U-Boot `uImage` wrapping gzipped **`Fugitoid.release.bin`** (`8,007,584` B uncompressed ARM32 `VxWorks 5.5`, GCC `4.1.2`, `924` ARM `bx lr` returns) |

---

## 2. Key Linux Rootfs (`LXFS`) Reverse-Engineering Findings

1. **Zero Cloud Telemetry / Zero Google Analytics (Cleanest Stock Drobo NAS!):**
   - Unlike `Drobo 5N` (`4.2.1`) and `Drobo 5N2` (`4.2.2`), `B800fs 2.1.8` **`LXFS` contains ZERO `google-analytics.com` tracking, ZERO `UA-18066430-6` beacons, ZERO `updates.drobo.com` FTP fetchers, and ZERO UDP `4999` backdoor daemons!**
   - The only outbound network contact in stock `LXFS` is `/etc/init.d/ntp_config` querying `pool.ntp.org` via `/bin/ntpclient`. The only `drobo.com` strings in `/usr/bin/nasd-fugi` are static localized help messages referencing `http://www.drobo.com/migration`.
2. **Built-in Dropbear SSH Server (`/etc/init.d/enable_dropbear`):**
   - Stock `LXFS` already ships `/sbin/dropbear` and `/bin/dropbearkey` (generating `/etc/dropbear/dropbear_rsa_host_key`), plus Avahi mDNS service files (`ssh.service`, `sftp-ssh.service`, `afpd.service`).
   - `/etc/passwd` contains `root:$1$$oCLuEVgI1iAqOA8pwkzAg1:0:0:root:/mnt/DroboFS:/bin/sh` (`nobody` and `avahi` have `/bin/false`).
   - `/etc/init.d/rcS` even has a built-in developer override: creating `/static` or `/static.eth0`/`/static.eth1` skips DHCP reconfiguration on boot.
3. **Built-in `DroboSync` (= Direct Predecessor of `DroboDR`!):**
   - `B800fs` ships `/etc/init.d/start_sync`, `/etc/init.d/start_sync_daemon`, `/etc/init.d/sync_common.inc`, and `/etc/.default_sync_target_config.conf` (`DRIShareConfig` v11).
   - Just like `DroboDR` on the `5N2`/`B810n` (see [`docs/DroboDR/protocol-and-architecture.md`](../../docs/DroboDR/protocol-and-architecture.md)), `DroboSync` is **standard unencrypted `rsync --daemon` over TCP 873**, running:
     ```sh
     /sbin/rsync -axXhh --delete --stats --password-file=$PASSWD_FILE_PATH \
       --exclude-from=$VOL1_EXCLUDE_FILE_PATH /mnt/DroboFS/Shares/ \
       --log-file=$LOG_FILE_PATH $USERNAME@$TARGET_IP::$VOL1_TARGET_NAME
     ```
     and replicating **both** `/mnt/DroboFS/Shares/` (Volume 1) and `/mnt/DroboFS1/Shares/` (Volume 2), plus `/mnt/DroboFS/System/DNAS/configs/` and `/mnt/DroboFS/home/`!
4. **File Sharing & DroboApps:**
   - Ships Samba (`/sbin/smbd`, `/etc/init.d/init_samba`), Netatalk AFP (`/etc/netatalk/afpd.conf` with DHX2 UAM), and `/usr/bin/DroboApps.sh`.

---

## 3. VxWorks (`VXIM`) & Physically Verified `TI MSP430F2132` PMU Findings

- **Physically Verified `U47 = TI MSP430F2132` PMU (Matches `Fugitoid.release.bin` 100%!):**
  - `B800fs` does **NOT** use the `5N`/`5N2`/`5D`/`5D3` `MSP430F2252` `Pmu_DVT_Firmware` (`0xC000..0xE7FE`) or `5C`/`8D`/`B810n` `MSP430F2272` (`0x8000..0xDFFE`).
  - Our 50 MP mainboard teardown ([`hardware-teardown/README.md`](hardware-teardown/README.md)) physically confirmed **`U47 = Texas Instruments MSP430F2132`** (`M430F2132`, 28-pin TSSOP, `8 KiB` main flash `0xE000..0xFFFF` + `256 B` Info Flash + `512 B` RAM).
  - That **100% matches** the earlier-generation MSP430 S-Record image embedded inside `Fugitoid.release.bin` (`657` lines: `S0070000436F6D6D6C` `"Comm"`, `S1` code across **`0xE000..0xF4F7`**, `S9131000...` Info D header) using Drobo's signature PIC epilogue (`A1 52 00 00 30 41` = `ADD #4, 0(SP); RET`)!
  - **CRITICAL:** Do **NOT** flash `PMU_Full_v307a.txt` or `patch_tdf_immortal_pmu.py` (designed for `MSP430F2252`/`F2272`) to a `B800fs`! Dedicated `MSP430F2132` disassembly & Info-segment analysis should be done after dumping `U47` (candidate header `J13` — verify continuity to `U47` pins 1/2/3/4/5 first).
- **BeyondRAID Layout & Disk-Pack Compatibility:**
  - `Fugitoid.release.bin` contains `DiskPackManager::understandLayout`, `DiskPackManager::diskPackLoadStatus`, and `"updating pack layout from "` strings using the same conceptual state machine as modern Armada XP units (`understandLayout` pattern candidates at `VXIM_uncompressed+0x1128CC` and `+0x13E890`, pending live UART/symbol confirmation before patching).

---

## 4. Physical Teardown Status & Next Hardware Milestones

1. **✅ Physical Teardown, Screw Map & Silicon BOM — COMPLETED (`2026-12-22`):**
   - Full step-by-step disassembly guide, 4-group screw map, `FSP180-1H01` high-voltage safety warnings, `55-002011-01` battery removal, and 48 EXIF-stripped photos (37 step photos + 11 silicon macro close-ups) published in **[`hardware-teardown/README.md`](hardware-teardown/README.md)**!
2. **Next Bench Step — Dual UART (`J2`/`J3`), U-Boot `printenv` & Full `64 MiB` CFI NOR Backup:**
   - Connect a **3.3 V USB-TTL adapter** (GND + TX + RX only — never connect VCC!) to `J2` and `J3` (`115200 8N1`) to capture both Linux `2.6.22.18` and VxWorks `5.5` boot consoles, record U-Boot `printenv` (`flashboot 1` / `flashboot 2`), and back up the full `64 MiB` Spansion `S29GL512P11TFI01` (`U5`) CFI NOR flash before any custom `.tdf` flashing.
   - Continuity-check `J13` (4-pin front-edge header) against `U47` (`MSP430F2132`) `SBWTCK`/`SBWTDIO`/`VCC`/`GND` to confirm whether `J13` is a plug-in Spy-Bi-Wire PMU backup header.
3. **Live 6- to 8-Bay BeyondRAID Recovery Verification (Coordinating with `@iGino` on Issue #10):**
   - Validate 6-, 7-, and 8-bay SDR & DDR disk-pack dumps (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`) and prove 100% SHA-256 recovery + **Stage 4A Plug-and-Play External Caddy Recovery (`R:\` WebDAV & `/dev/nbd0` NBD)** directly on 8-bay B800fs packs!
4. **Custom OpenDrobo B800fs Firmware:**
   - Enable persistent Dropbear SSH on boot via `/etc/init.d/rcS`, add OpenDrobo Web Dashboard telemetry support, investigate dedicated `MSP430F2132` PMU hardening once `U47` is dumped, and verify `.tdf` round-trip repacking with [`tools/tdf_pack.py`](../../tools/tdf_pack.py).
