# Drobo B800fs / ProFS ("Fugitoid", 8-Bay NAS) — Static Firmware RE & Full Physical Teardown

8-Bay Gigabit Ethernet **Network-Attached Storage (NAS)** unit (**2 × 1 GbE with Linux link bonding**, dual-OS Marvell `MV78200`), owned by **Acbace25** — both **static firmware reverse engineering (`FW 2.1.8`)** AND **complete physical teardown + 50 MP silicon BOM verification** are now **complete**!

- 🧠 **[How the Drobo B800fs Actually Works (`how-it-works.md`)](how-it-works.md)** 🆕 — Dual-Core `MV78200` AMP (`VxWorks 6.3` + `Linux 2.6.22.18`), 8 native SATA-II lanes, `64 MiB` NOR & `MSP430F2132`!
- 🚨 **Dead Drobo B800fs?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md)!
- 📡 **[Complete 36-Opcode Binary `DRINETTM` Protocol & `nasd-fugi` RE (`protocol-and-nasd-re.md`)](protocol-and-nasd-re.md)** 🆕 — Full ARM32 disassembly of `nasd-fugi` (`2.1.8`) & `Drobo FS` (`1.2.7`) `SledCommandThread` (`0x03` 33 ops + `0x04` 3 ops: Identify `0x00`, Standby `0x04`, Safe Shutdown `0x22`, Safe Restart `0x23`, SetDim `0x26`, RunESACommand `0x2B`, SetTime `0x04/0x11`, Network/Shares/Apps XML!) — wired natively into OpenDrobo Web Dashboard!
- 🔌 **[Dual-CPU Serial Consoles (`J3`/`J2`), U-Boot `1.1.4`, `VxWorks 6.3` & Full `64 MiB` NOR Map (`serial-and-uboot.md`)](serial-and-uboot.md)** 🆕 — Live-verified `J3` (CPU 1 U-Boot + Linux `#`) & `J2` (CPU 0 `VxWorks 6.3` `tShell0` `->`) pinouts, `tdlayout`/`printenv`/`flinfo`, `0xBEEFCAFE` factory tokens, complete 512-sector `64 MiB` flash map, full QEMU `-M drobo-mv78200` `VxWorks 6.3` (`WIND 2.9`) & `Linux 2.6.22.18` boots, and zero-teardown [`tools/b800fs_dump_nor.py`](../../tools/b800fs_dump_nor.py) backup!
- 🛡️ **[Hardened `LXFS`-Only Custom Firmware Builder (`custom-firmware/README.md`)](custom-firmware/README.md)** 🆕 — Zero-dependency [`tools/build_b800fs_custom_tdf.py`](../../tools/build_b800fs_custom_tdf.py) adding persistent Dropbear `v0.52` RSA SSH, zero-phone-home `/etc/hosts`, `/etc/opendrobo-release`, & `/usr/bin/opendrobo-status` while leaving `LXKI` and `VXIM` (`MSP430F2132`) **100% bit-for-bit stock**, plus our automated 6–9 bay pack recovery test suite ([`beyondraid/tests/test_b800fs_8bay_packs.py`](../../beyondraid/tests/test_b800fs_8bay_packs.py))!
- ⚡ **[TI `MSP430F2132` PMU Dossier & Tier 1 Immortal Proof (`pmu/README.md`)](pmu/README.md)** 🆕 — Live silicon proof of `Info B (0x1080)` flash corruption (`65535 Failed cycles` / `7158278h`), extracted 338-line `MVT 1.009.00192` S-Record, `writeInfoB @ 0xE876` disassembly, `2× LM95234` I²C (`0x18`/`0x4E`) 10-sensor thermal map, and Tier 1 Immortal PMU (`0` `FCTL3` unlocks)!
- 🔐 **[Reversible Root SSH (`Dropbear v0.52`) & Zero-Teardown Active-Bank Flash Backup (`access/README.md`)](access/README.md)** 🆕 *(PR #13 by [`@iGino`](https://github.com/iGino), live-verified on `FW 2.1.8`!)* — Non-destructive, fully reversible DroboApp recipe to get root SSH and `dd` back up the active CFI NOR bank (`/dev/mtd0`, `mtd1`, `mtd2`) **before opening the chassis or flashing anything**!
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
| **SoC, RAM & Dual-OS AMP** | Marvell **`MV78200`** Discovery Innovation dual-core ARMv5TE AMP (`1200 MHz` CPU, `600 MHz` L2) + **`512 MiB` DDR2-800** (`4 × SK hynix H5PS1G63JFR-S5C`) — **Core 0 runs `VxWorks 6.3`** (`WIND 2.9`, `/romfs/runesa.vxe`) and **Core 1 runs Linux `2.6.22.18`** (`nasd-fugi`, Samba, AFP, Dropbear SSH, DroboSync, DroboApps), over `/lib/modules/shared_mem.ko` |
| **Flash (`U5`, Verified)** | **Spansion `S29GL512P11TFI01`** (**`64 MiB` parallel CFI NOR**, `512 × 128 KiB` sectors @ `0xF8000000`–`0xFBFFFFFF`, bit-verified full dump!) — Bank #1 @ `0xF8100000`, Bank #2 @ `0xF9DC0000`, `TFFS` @ `0xFB900000`, `/var` @ `0xFBB00000`, `U-Boot 1.1.4` (`DRI v0.55`) @ `0xFBF80000` (`env` @ `0xFBF60000` `(RO)`), `0xBEEFCAFE` factory tokens @ `0xF80C0000` |
| **PMU & Power (Verified)** | **TI `MSP430F2132`** (`U47`, live `PMU FW 1.009.00192 [2]`) · Internal **FSP `FSP180-1H01`** (`+12 V === 15 A`, `180 W`) PSU · **`55-002011-01` Rev. 01** (`3.7 V 7500 mAh / 27.75 Wh` 3-cell 18650 pack on `CON5`) + `CR2032`/`BR2032` RTC cell |
| **Backplane Silicon** | **`2 × NXP PCA9555`** (`U19`, `U21` I²C GPIO expanders) · **`2 × TI/National LM95234`** (`U18`, `U20` 4-channel SMBus thermal sensors) · **`16 × Fairchild FDS4435BZ`** (`U2`–`U17` per-bay `+12 V`/`+5 V` MOSFETs) |
| **Debug Headers (Live-Verified)** | **`J3`** = CPU 1 `UART1` (`U-Boot 1.1.4` + Linux `#` root shell, `115200 8N1`: `1=+3.3V, 2=RX, 3=TX, 4=GND`) · **`J2`** = CPU 0 `UART0` (`VxWorks 6.3` `tShell0` `->`, same pinout!) · **`CON1`** = 20-pin ARM JTAG · **`J13`** = `U47` `MSP430F2132` SBW (`1=GND, 2=SBWTDIO, 3=SBWTCK, 4=VCC`, hard-loaded `716 Ω`/`493 Ω`) — see [`serial-and-uboot.md`](serial-and-uboot.md)! |
| **BeyondRAID Layout** | **NAS (Major `2`, `ext4`, up to two 16 TiB volumes: `/mnt/DroboFS` & `/mnt/DroboFS1`)** — supports **6- to 8-bay** SDR and DDR stripes (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`; static RE proved **zero `PQStripe`** compiled!) |

### `release.Fugitoid.tdf` Segment Map (`TDIH v5`)

| Segment | Offset (`payload+`) | Size | Format & Verified Contents |
|---|---:|---:|---|
| **`LXKI`** | `0x000000` | `1,630,088` B | U-Boot `uImage` (`Linux-2.6.22.18`), decompresses to `3,341,908` B `vmlinux`: `Linux version 2.6.22.18 (root@jwinfield01) (gcc version 4.2.0 20070413 (prerelease)) #1 Thu Nov 19 15:41:43 PST 2015` |
| **`LXFS`** | `0x300000` | `22,020,096` B (`21 MiB`) | **Little-endian JFFS2** (`0x1985` magic, `620` dirents; `8,903` zlib + `454` raw + `2` rtime data nodes) — complete Linux root filesystem |
| **`VXIM`** | `0x1800000` | `3,343,795` B | U-Boot `uImage` wrapping gzipped **`Fugitoid.release.bin`** (`8,007,584` B uncompressed ARM32 **`VxWorks 6.3`** `WIND 2.9` + `/romfs/runesa.vxe`, GCC `4.1.2`, `7,108` symbols) |

---

## 2. Key Linux Rootfs (`LXFS`) Reverse-Engineering Findings

1. **Zero Cloud Telemetry / Zero Google Analytics (Cleanest Stock Drobo NAS!):**
   - Unlike `Drobo 5N` (`4.2.1`) and `Drobo 5N2` (`4.2.2`), `B800fs 2.1.8` **`LXFS` contains ZERO `google-analytics.com` tracking, ZERO `UA-18066430-6` beacons, ZERO `updates.drobo.com` FTP fetchers, and ZERO UDP `4999` backdoor daemons!**
   - The only outbound network contact in stock `LXFS` is `/etc/init.d/ntp_config` querying `pool.ntp.org` via `/bin/ntpclient`. The only `drobo.com` strings in `/usr/bin/nasd-fugi` are static localized help messages referencing `http://www.drobo.com/migration`.
2. **Built-in Dropbear `v0.52` SSH Server — Stock Closed, Reversible DroboApp Unlock Proven Live (`PR #13` by `@iGino`):**
   - Stock `LXFS` ships `/sbin/dropbear` (**`v0.52`**, ~2008) and `/bin/dropbearkey`, plus Avahi mDNS service files (`ssh.service`, `sftp-ssh.service`, `afpd.service`), **but stock boot never starts Dropbear (`tcp/22` is closed)**.
   - `/etc/passwd` contains `root:$1$$oCLuEVgI1iAqOA8pwkzAg1:0:0:root:/mnt/DroboFS:/bin/sh` (`$1$$...` = MD5-crypt with an empty salt for the literal password `root`; `nobody` and `avahi` have `/bin/false`).
   - **Live-verified `v0.52` quirks & fixes (see [`access/README.md`](access/README.md) by `@iGino`):**
     - Supports **RSA/DSS keys ONLY** (`KexAlgorithms +diffie-hellman-group1-sha1`, `HostKeyAlgorithms +ssh-rsa`, `PubkeyAcceptedAlgorithms +ssh-rsa`) — `ed25519`/`ecdsa` keys silently fail with `Permission denied`, and the `MV78200` takes **~90 s** after boot to generate the RSA host key!
     - The stock community Dropbear DroboApp silently breaks on B800fs for two reasons, both fixed in [`access/`](access/README.md): (1) it generated an unsupported ECDSA host key; (2) `service.sh` unconditionally ran `. "${prog_dir}/service.subr"` (missing file, and `.` is a POSIX special built-in that aborts the shell before `start_service` when B800fs `/etc/service.subr` leaves `FRAMEWORK_VERSION` unset!).
     - macOS users copying `dropbear.tgz` to the `DroboApps` SMB share should prefix `COPYFILE_DISABLE=1` so Finder/cp doesn't leave a `._dropbear.tgz` AppleDouble file.
     - Active-bank CFI NOR (`/dev/mtd0` kernel `3 MiB`, `/dev/mtd1` root_fs `21 MiB`, `/dev/mtd2` var `2 MiB`) can be cleanly dumped via `dd` over SSH (verified with on-box `md5sum`, since `sha256sum` and `fw_printenv` are absent from stock `LXFS`).
   - `/etc/init.d/rcS` also has a built-in developer override: creating `/static` or `/static.eth0`/`/static.eth1` skips DHCP reconfiguration on boot.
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
  - That **100% matches** the pointer-tabled `MVT 1.009.00192` `MSP430F2132` S-Record embedded inside `Fugitoid.release.bin` (`VA 0x0077F61C`, `338` lines, `0xE000..0xF4F7`, `5,368 B`, extracted to [`pmu/B800fs_PMU_v1.009.00192.srec`](pmu/B800fs_PMU_v1.009.00192.srec); plus an older `EVT 1.007.00167` image at `VA 0x0077F110`)!
  - **LIVE SILICON CORRUPTION & TIER 1 IMMORTAL PROOF (`2026-12-26`, see [`pmu/README.md`](pmu/README.md)):** Live `J2` `-> sendPmuStateCmd` caught **`65535 Failed cycles` (`0xFFFF`)** and **`7158278:49:30` (`0xFFFFFFFF × 6 s`)** directly on silicon — live proof of brownout-corrupted `Info B (0x1080)` flash from `writeInfoB @ 0xE876` (`eraseSegment @ 0xF40C`). Our 8-byte Immortal patch (`0xE876 -> 4C43 A152 0000 3041`) is Tier 1 CPU-verified (`2 → 0` `FCTL3` unlocks in `emulation/msp430_sim.py --chip f2132 --immortal`), while silicon flashing remains safely gated on dumping `Failsafe_v2` (`0xF600..0xFFFF`)!
  - **CRITICAL:** Do **NOT** flash `PMU_Full_v307a.txt` or `patch_tdf_immortal_pmu.py` (designed for `MSP430F2252`/`F2272`) to a `B800fs`! Continuity testing confirmed `J13` connects to `U47` (`1=GND, 2=SBWTDIO, 3=SBWTCK, 4=VCC`) but is hard-loaded (`716 Ω`/`493 Ω`), blocking plug-in SBW (`err=5`). See [`serial-and-uboot.md`](serial-and-uboot.md).
- **BeyondRAID Layout & Disk-Pack Compatibility:**
  - `Fugitoid.release.bin` contains `DiskPackManager::understandLayout`, `DiskPackManager::diskPackLoadStatus`, and `"updating pack layout from "` strings using the same conceptual state machine as modern Armada XP units (`understandLayout` pattern candidates at `VXIM_uncompressed+0x1128CC` and `+0x13E890`, pending live UART/symbol confirmation before patching).

---

## 4. Physical Teardown Status & Next Hardware Milestones

1. **✅ Reversible Root SSH (`Dropbear v0.52`) & Active-Bank CFI NOR Backup — COMPLETED (`2026-12-22`, PR #13 by `@iGino`):**
   - Zero-teardown, fully reversible DroboApp SSH recipe (fixing both community-app `v0.52` bugs) + live active-bank `/dev/mtd{0,1,2}` `dd` backup guide published in **[`access/README.md`](access/README.md)** — verified on live `FW 2.1.8` including survival across a factory reset!
2. **✅ Physical Teardown, Screw Map & Silicon BOM — COMPLETED (`2026-12-22`, Acbace25):**
   - Full step-by-step disassembly guide, 4-group screw map, `FSP180-1H01` high-voltage safety warnings, `55-002011-01` battery removal, and 48 EXIF-stripped photos (37 step photos + 11 silicon macro close-ups) published in **[`hardware-teardown/README.md`](hardware-teardown/README.md)**!
3. **✅ Dual UART (`J3`/`J2`), U-Boot `1.1.4` (`printenv`/`tdlayout`), `VxWorks 6.3` `tShell0` & Full `64 MiB` CFI NOR Backup — COMPLETED (`2026-12-26`, Acbace25):**
   - Live-verified both `J3` (CPU 1 U-Boot + Linux `#`) and `J2` (CPU 0 `VxWorks 6.3` `tShell0` `->`), captured full `printenv`/`flinfo`/`tdlayout`/`tdinfo`/`bdinfo`, mapped all 512 sectors (`64 MiB`), and pulled a bit-verified **`67,108,864`-byte full CFI NOR backup** (Bank #1 `LXKI` & `VXIM` 100% bit-identical to `FW 2.1.8`, plus Bank #2 `v32.64324.0`, `TFFS`, `0xBEEFCAFE` tokens, & `U-Boot 1.1.4`) using our new zero-teardown [`tools/b800fs_dump_nor.py`](../../tools/b800fs_dump_nor.py) — full guide in **[`serial-and-uboot.md`](serial-and-uboot.md)**!
4. **Live 6- to 8-Bay BeyondRAID Recovery Verification (Coordinating with `@iGino` on Issue #10):**
   - Validate 6-, 7-, and 8-bay SDR & DDR disk-pack dumps (`HStripe7`, `HStripe9`, `DRStripe6`, `DRStripe8`, `MStripe8`) and prove 100% SHA-256 recovery + **Stage 4A Plug-and-Play External Caddy Recovery (`R:\` WebDAV & `/dev/nbd0` NBD)** directly on 8-bay B800fs packs!
5. **Custom OpenDrobo B800fs Firmware:**
   - Enable persistent Dropbear SSH on boot via `/etc/init.d/rcS`, add OpenDrobo Web Dashboard telemetry support, investigate dedicated `MSP430F2132` `Info B` PMU hardening, and verify `.tdf` round-trip repacking with [`tools/tdf_pack.py`](../../tools/tdf_pack.py) (safe to test now that we have a full `64 MiB` NOR backup & U-Boot `tdflashimg` recovery!).
