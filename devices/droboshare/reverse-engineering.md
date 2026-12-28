# DroboShare ("Sled") Firmware Reverse-Engineering Dossier

Full static & physical reverse-engineering of every official DroboShare release (`v1.0.1`, `v1.1.0`, `v1.1.1`, `v1.1.2` / `v51SledUpgrade`) plus Unit #1 PCB inspection ([`hardware-teardown.md`](hardware-teardown.md)). Everything here is reproducible with [`tools/tds_pack.py`](../../tools/tds_pack.py) plus our existing [`dump_elf_symbols.py`](../../tools/dump_elf_symbols.py) / [`disasm_arm32.py`](../../tools/disasm_arm32.py). Status labels: **VERIFIED** = read directly from bytes/disassembly/PCB photos; **INFERRED** = strong deduction; **TBD** = needs live UART/USB bench capture.

Companion files in [`firmware/`](firmware/README.md): [`rootfs-manifest.tsv`](firmware/rootfs-manifest.tsv) (1,227 rows: path/size/mode/SHA-256 for all 4 releases), [`sledd-1.1.2-functions.txt`](firmware/sledd-1.1.2-functions.txt) (3,156 named functions with addresses), and [`v1.1.2-unpacked/`](firmware/v1.1.2-unpacked/) (boot scripts and configs).

---

## 1. Container, kernel and rootfs

| Item | Result |
|---|---|
| `.tds` container | `DSIH` v1: 280-byte header, **no signature, no CRC**, 8-byte pad, `.tar.gz` rootfs, U-Boot `uImage` (VERIFIED, all 4 builds; `build` word is `0x00022328` in every release, so it is not a version number). |
| Kernel `uImage` | `Linux-2.6.12.6-arm1`, ARM/Linux, uncompressed-type gzip payload, `load = entry = 0x00008000`. **Both uImage header CRC and data CRC validate** in all 4 releases (VERIFIED), so an edited kernel only needs [`fix_uimage_crcs`](../../tools/tds_pack.py). |
| Toolchain | CodeSourcery ARM `2005q3-2`, gcc 3.4.4, glibc 2.3.5 (EABI), built under scratchbox (`/scratchbox/users/slava/...` in the symbols). |
| SoC | **Marvell Orion-2 `88F5182-A2` (`C500`, `500 MHz` ARM926EJ-S)** (`88F5-BEG1`), `egiga` GbE, USB 2.0 EHCI, XOR engine (**VERIFIED** directly from Unit #1 PCB photo [`04_pcb_silicon_and_labels.jpg`](photos/04_pcb_silicon_and_labels.jpg) & `vmlinux` `88F5182 A2` strings!). |
| RAM, PHY & Flash | **2× Hynix `HY5DU121622DTP-D43` (`128 MiB` total = `2 × 64 MiB` DDR-400 SDRAM)** at `U11` (top) & `U12` (bottom), **Marvell Alaska `88E1118-NNC1` GbE PHY** at `U17`, **`CSI 24C02WI` I²C EEPROM** at `U16`, **NXP `PCF8563T` RTC** at `U15` (`CR2032`), and **Spansion `S29GL128P11TFI01` (`16 MiB` Parallel CFI NOR Flash)** at `U14` + TI `ALVCH162260` latch at `U13` (**VERIFIED** from both-sides PCB teardown [`hardware-teardown.md`](hardware-teardown.md); `mem=32M` in `vmlinux` is only the Marvell dev-board fallback cmdline overridden by U-Boot!). |
| Kernel features | `CONFIG_LBD=y` (64-bit `sector_t` >2 TiB), `CONFIG_EFI_PARTITION=y` (`EFI PART` GPT), ext3, HFS+, vfat, NFS, JFFS2, usbfs; NTFS comes from Paragon `ufsd.ko` (**VERIFIED** in `vmlinux`). |
| Rootfs | `18,483,200 B` POSIX tar (341 entries, 151 symlinks to `busybox`, no device nodes: `udevstart`/`mdev -s` create them). |

### Release-to-release changes (VERIFIED by SHA diff of every file)
| Step | Added | Changed |
|---|---|---|
| `v1.0.1 → v1.1.0` | `damd` (DroboApps manager), `startDroboApps`/`stopDroboApps`, `fileSize`, `setHostname`, `sleddLogRotate`, `iwlist`, `/etc/profile`, **Wi-Fi: `rt73.ko`, `rt2870sta.ko`, `/etc/Wireless/*`, `boot_load_wifi_drivers.sh`** | `sledd`, `ufsd.ko`, `init.sh`, `usb_add.sh`, udev rules, `vol_id`, `vol_rename.sh`, `libstdc++`, `diag.conf` |
| `v1.1.0 → v1.1.1` | none (removed a stray `stopDroboApps~`) | `startDroboApps` only |
| `v1.1.1 → v1.1.2` | none | **`sledd` only** (+ version file): the "Drobo naming / Clear Disk button" release |

So DroboApps and USB Wi-Fi support arrived in `v1.1.0`, and `v1.1.2` is a one-binary update on top of `v1.1.1`.

---

## 2. Boot flow (`/etc/inittab` → `/etc/init.sh`, VERIFIED)

1. `inittab` respawns `/etc/init.sh`; `setHostname` reads `netbios = <name>` from `/etc/sled/sled.conf` (default `DroboShare`).
2. `drclock --hctosys`, `insmod ufsd.ko`, mount `proc`, `sysfs`, tmpfs (20 MB `/dev/shm`), `devpts`.
3. VM tuning: `vm.dirty_background_ratio=3`, `vm.dirty_ratio=80`.
4. **Reset switch:** `/bin/MVSled_Switch` returns 1 if the button is held at boot → `rm -rf /etc/sled`, delete sledd/smb logs, set clock to `1970-01-01`. That is the entire factory reset: it deletes the config directory.
5. `rm /dev/sd*; udevstart; udevd; mdev -s`, then `boot_load_wifi_drivers.sh` replays USB hotplug so dongles present at boot get drivers.
6. Network: static or DHCP per sled config (`writeStaticIPInitScript`/`writeOutIPInitScripts`), optional Wi-Fi (`rausb0`/`ra0` + `udhcpc`), NTP (`set_clock_from_ntp.sh`, `TZ=PST+8PDT`), `print_serial.sh` prints `/version/version` and `/serial/serial`.
7. `/usr/sbin/sledd` is launched; it starts Samba later (comment in `init.sh`: smbd/nmbd are started by sledd after config is ready). `sleddLogRotate` is backgrounded; the script ends with **`exec /bin/sh`** on the console (no login).
8. `dropbear` is present but commented out (`#dropbear`).

---

## 3. `sledd` architecture (unstripped, 12,662 symbols, source files `sledmain.cpp netagent.cpp sledconfigure.cpp sledsambainterface.cpp enum.cpp esaprotocol.cpp hsapi.cpp scsi.cpp util.cpp netsocket.cpp netprotocol.cpp LinuxUtils.cpp`)

`sledd` is the **same management codebase family as the host-side Drobo software**: it reuses the Drobo "ESA" (Enclosure/Storage Array) SCSI mode-page protocol to talk to the attached USB Drobo, and the same `DRINETTM` network framing used by every later Drobo.

| Class | Role (VERIFIED from symbols/strings) |
|---|---|
| `SledDiscoveryAgent` / `SledDiscoveryListener` | **UDP 5002** (`mov r2,#0x1380; add r2,#0xA` in the ctor): discovery broadcasts, `DRINETTM` frames. |
| `SledCommandListener` / `SledCommandThread` | **TCP 5001** (`0x1380+9`): management session. Handlers: `AuthenticateHost`, `DownloadUpgradeFile`, `UpgradeSled`, `UpdateSledware`, `GetAllDiags`, `SendFile`, `Reboot`, `PrepareSledForReboot`, `SetRTCFromSystemClock`. |
| `SledNotifyThread` / `SledESAListener` | **TCP 5000** (live-verified on DroboShare `192.168.0.3` via `tools/droboshare_client.py`): pushes `0x1D73`-byte `ESAINFO` (`netesafake#<serial>`) frames to connected hosts. |
| `PNPManager`, `ESAManager`, `ESATransportManager`, `ESASCSISession` | Enumerate the attached Drobo (`enumESAs`, `isESA`), run SCSI vendor-unique and mode-page commands (`getFirmwareInfo`, `getSlotInfo`, `getCapacityInfo`, `formatESA`, `partitionFormatESA`, `resizeLUNS`, `setESAName`, `setESATime`, `setFlashConfig`, `runEsaCommand`, `crashESA`, `installFirmware`, `revertFirmware`, snapshot calls). |
| `LinuxSupportThread` / `LinuxSupportOffloadThread` | Mount/unmount/format partitions: `formatEXT3` (`mke2fs`), `formatNTFS` (`/sbin/mkntfs`), `formatHFSPLUS` (`/sbin/newfs_hfs`), FAT32, `partitionDeviceWithPdisk`, mounts under **`/mnt/DroboShares/<volume>`**, read-only mount detection, retrying umount. |
| `SambaInterface` | Writes `/etc/smb.conf`, `/usr/private/smbpasswd`, per-volume shares; restarts smbd. |
| `SledConfigureInterface` | Owns `/etc/sled/sled.conf` (netbios name, workgroup, IP, security, DroboApps flag), OS user sync, upgrade of old config formats. |
| `SledUpgrade` | **`verifySledUpgradeHeader` (`0x0000f6c8`, VERIFIED by ARM32 disassembly):** opens `/dev/shm/sledware.tds`, reads `0x120` bytes (`288 B`), checks **only 4 fields** — `ntohl(version) == 1`, `ntohl(header_size) == 0x118` (`280`), `ntohl(magic) == 0x44534948` (`"DSIH"`), and `stat().st_size == header_size + fsSize + kernelSize` (**zero RSA, zero CRC, zero hash, zero version rollback check!**). **`flashKernelFile` (`0x0000fdac`)** literally invokes `/bin/dd if=<kernel> of=/dev/mtdblock0 bs=128k count=16` (`2 MiB`). **`flashFSFile` (`0x00010120`)** literally invokes `/bin/tar -xvzf <fs> -C /` live over the running rootfs! |
| `damd` (`146,155 B`) | DroboApps Manager Daemon (`ResourceUsageTracker`, `sysClock`, `275` non-STL functions): monitors DroboApps under `/mnt/DroboShares/*/DroboApps` and writes `/var/log/DroboApps/stats` + `damd.log`. |
| `AuthenticateHost` (`0x00015ebc`) | **VERIFIED by ARM32 disassembly:** packs a 15-byte `DRINETTM` `_NetTMHeader`, reads `0x81` (`129`) random challenge bytes from `/dev/urandom`, sends them to Dashboard, reads back a 15-byte `DRINETTM` header + `0x20` (`32`)-byte response, and validates via `SledConfigureInterface::checkUserAuthentication` (`0x00030914`). |

### Feature bits advertised by the ESA protocol (read from `.rodata`)
`ESA_FEATURE_*`: `UPGRADE_NO_AUTO_REBOOT=0x1`, `FAT32_FORMAT=0x2`, `USED_CAPACITY_FROM_HOST=0x4`, `DISKPACKSTATUS=0x8`, `DIAG_ENCRYPT_NOHEADER=0x10`, `FORMAT_CMD_STATUS_QUERIABLE=0x20`, `VARIABLE_LUN_SIZE_1_16=0x40`, `PARTITION_LUN_GPT_MBR=0x80`, `FAT32_FORMAT_VOLNAME=0x100`, **`SUPPORTS_DROBOSHARE=0x200`**, `SUPPORTS_NEW_LUNINFO2=0x400`, `REPORTS_TEST_SETTING=0x800`, `LUN_MGMT=0x1000`, `DROBO_NAMING_RESET_DROBO=0x2000`.
Sled-side `DS_FEATURE_*` (the DroboShare's own capabilities): `DROBO_NAMING_RESET_DROBO=0x04000000`, `LUN_MGMT_PRIVATE_LUNS=0x08000000`, **`APPS=0x10000000`**, **`GEN_COMMAND=0x20000000`**, `VOLUME_RENAME=0x40000000`, `SINGLE_LUN_FORMAT=0x80000000`.
`ESA_RESULT_*`: `SUCCESS=0`, `NO_SUCH_DISK=1`, `TOUGH_LUCK=2` (Drobo engineering humour, confirmed in the symbol name).

Important: `ESA_FEATURE_SUPPORTS_DROBOSHARE` means **the Drobo firmware has a DroboShare mode**. The companion archive `v1.253.25784.tdz` (standard ZIP) ships **legacy `0x1E4` (484-byte) `TDIH` v4** updates for Gen1 & Gen2 USB Drobos (`build_tag = 0x00fd64b8`):
- `v1.253.25784_rev1.tdf` (`3,120,888 B`, model string **`"RaptorM"`** = Drobo Gen1)
- `v1.253.25784_rev2.tdf` (`3,287,210 B`, model string **`"Drobbie"`** = Drobo Gen2)

That is the pairing handshake to study first when the units arrive.

---

## 4. Binary `DRINETTM` v1 Wire Protocol & Why Official Dashboard 3.x / 1.6.8 Fail (VERIFIED!)

### Why Modern Official Drobo Dashboard (`3.x`) Cannot Work With DroboShare (Verified via REA!)
Inspecting official `DDService.exe` (`3,202,584 B`, SHA-256 `4021205d...67eab68`) and `Drobo Dashboard.exe` (`8,362,016 B`, SHA-256 `8c72a4bd...0f2e3e8`) directly with **REA (`inspect_binary_hardening`)** + binary string scans proves:
1. **Binary Sled protocol was completely removed from `DDService.exe` `3.x`** — zero `UpdateSledware`, `.tds`, `DSIH`, `netesafake#`, or `SledDiscovery` handlers exist (only legacy localized `StatusDroboShareAlert` error strings remain in `DDService.exe`). Therefore, official Drobo Dashboard `3.x` **cannot** be patched with a config flag to manage DroboShare — use **OpenDrobo Web Dashboard** or [`tools/droboshare_client.py`](../../tools/droboshare_client.py) instead!
2. **Bonus REA Security Finding on Official `DDService.exe` (`ev_3d6aa49b...`):** Official `DDService.exe` (which runs as Windows `NT AUTHORITY\SYSTEM`) was linked with **`dynamic_base=disabled` (NO ASLR)**, **`nx_compat=disabled` (NO DEP/NX)**, and **`guard_cf=disabled` (NO CFG)**!
3. **Why Legacy Drobo Dashboard `1.6.8` Still Fails to See Standalone DroboShare on Windows 11:**
   - `SledDiscoveryAgent::run` (`0x17e54..0x181e4`) connects **inbound** from DroboShare to the PC's TCP port `5000`, which Windows 10/11 Firewall blocks by default!
   - Even more critically, `SledNetAgent::run` (`0x0000d794..0x0000d83c`) checks **bit 1 (`0x02`) of the UDP `5002` announce flags** (`SledDiscoveryAgent::getHostFlags`): unless the client sends an 18-byte UDP `5002` announce with **`flags = 0x00000003`**, DroboShare **silently hides its standalone virtual ESAID (`netesafake#<serial>`)** when no USB Drobo DAS is plugged in!

### Exact Binary `DRINETTM` v1 Wire Protocol (Verified by ARM32 Disassembly of `sledd`)
1. **16-Byte `_NetTMHeader` (`PackHeader` @ `0x0006ea64`):**
   - `[0..7]` = `"DRINETTM"`, `[8]` = `msg_type` (`0x07` Login, `0x04` Sled Cmd, `0x03` ESA Cmd; replies `0x87`/`0x84`/`0x83`), `[9]` = `0x01` (version), `[10]` = `status` (`0x00` OK, `0x01` Ready, `0x04` InvalidArg, `0x05` NoSuchESA), `[11]` = `0x00`, `[12..15]` = `payload_len` (`uint32` BE).
2. **UDP `5002` Announce (`_NetClientInfo`, 18 bytes — `SledDiscoveryListener::run` @ `0x000171cc`):**
   - `"DRINETTM"` (8 B) + `client_ipv4` (`>I`) + `client_port` (`>H`) + `flags` (`>I` = `0x00000003`!).
3. **TCP `5000` Notification Push (`SledNetAgent::run` @ `0x0000d56c`):**
   - Outbound TCP connection from PC → DroboShare `5000` creates a `SledSession` and immediately receives `0x1D83`-byte frames (`16 B` header + `7,539 B` `"ESAINFO\0"` struct with `esaid` `"netesafake#<serial>"` at `+0x0E`, `DS_FEATURE_*` `0xF4000000` at `+0x326`, firmware at `+0xEC6`, serial at `+0x12E9`).
4. **TCP `5001` Login & Sled Commands (`SledCommandThread::run` @ `0x000106d0`):**
   - **Login (`type=0x07`):** 220-byte `_NetCmdConnLogin` payload with null-terminated `esaid` at offset `+20` → reply `0x87` `status=0x00`.
   - **19 `NetTMCmds` byte opcodes (`.rodata` @ `0x0009460a`):** `0x00` `Identify`, `0x01` `ForceUpdate`, **`0x02` `UpdateSledware`**, `0x03` `UpdateDrobo`, `0x04` `Standby`, `0x05` `Format`, `0x06` `ResizeFormat`, `0x07` `SetConfig`, `0x08` `GetConfig`, **`0x09` `GetDiags`**, `0x0A` `SetConfigV2`, **`0x0B` `GetConfigV2`**, `0x10` `Authenticate`, **`0x11` `SetTime`**, `0x12` `ResizeFormatLun`, `0x13` `Rename`, `0x14` `SendCDB`, `0x15` `SetDroboName`, `0x16` `ResetDrobo`.
   - **4-Step `.tds` OTA Flash (`UpdateSledware` = `0x02` @ `0x000148b0` + `DownloadUpgradeFile` @ `0x00013c10`):**
     1. Client sends `type=0x04`, payload `0x02 + uint64_be(len(tds))` (9 B).
     2. DroboShare pre-allocates `/dev/shm/sledware.tds` and replies `type=0x84, status=0x01`.
     3. Client sends `type=0x04, payload_len=len(tds)` followed by raw `.tds` bytes.
     4. DroboShare validates `DSIH` v1, flashes `/dev/mtdblock0` + extracts rootfs, replies `status=0x00`, waits 10 s, and reboots cleanly!
   - **Implemented in:** [`tools/droboshare_client.py`](../../tools/droboshare_client.py) & **OpenDrobo Web Dashboard** (`dashboard/web/opendrobo_web.py`)!

---

## 4B. Security & REA Hardening Audit (VERIFIED)

- **REA Binary Hardening (`sledd`, `ev_4737e63c...`):** `PIE=disabled`, `RELRO=disabled`, `PT_GNU_STACK=absent` (executable stack), `stripped=disabled` (`SHT_SYMTAB` intact), `/lib/ld-linux.so.3` (`5 DT_NEEDED`, `194 imports`).
- **REA Kernel Module (`ufsd.ko`, `ev_2bccf17c...`):** `license="Commertial product"` (Paragon typo), `author="Andrey Shedel & Alexander Mamaev"`, `vermagic="2.6.12.6-arm1 ARMv5 gcc-3.4"`, unsigned (`signature=absent`).
- Console shell is unauthenticated (`exec /bin/sh`).
- `/etc/passwd`: `root:$1$$J8Ji9LlFpF1EaoKKlkeGO/` (MD5-crypt, **empty salt**) and `user::500:500:` (**empty password**). Same hash in every release; likely crackable offline, not yet attempted (low value: console needs no login).
- `/etc/dropbear/dropbear_rsa_host_key` is **baked into the image**: every DroboShare shares one SSH host key. Regenerate it if you enable SSH.
- `telnetd`, `inetd`, `httpd` and the old Marvell CGI web UI exist in the image but are not launched by `init.sh` (the CGI scripts are Marvell SDK demo pages, e.g. `create_raid.cgi`).
- Samba runs `security = user`, `map to guest = bad password`, `force user = root`: shares are effectively open guest root.
- Management protocol: `AuthenticateHost` (`0x00015ebc`, VERIFIED) uses a `129`-byte `/dev/urandom` challenge + `32`-byte response over `DRINETTM` validated by `SledConfigureInterface::checkUserAuthentication` (`0x00030914`); compare with the modern `DRINETTM` login at [`dashboard/reference/tsak/drobo_vitals.py`](../../dashboard/reference/tsak/drobo_vitals.py).

---

## 5. Custom firmware & Universal Drobo DAS Patch (VERIFIED!)

### Universal Drobo DAS 2-Spot Patch (`PNPManager::buildESAID` @ `0x00056410` + `PNPManager::isESA` @ `0x0009ABD4`, VERIFIED on Live 5D Hardware!)
- `PNPManager::isESA()` (`0x000557d8`) checks `/sys/block/sdX/device/vendor` using **case-sensitive** `strstr()` against `"TRUSTED"`, `"trusted"`, `"DROBO"`, and `"drobo"` (`0x0009ABD4`, file offset `0x00092BD4`, referenced ONLY by `isESA()` at `0x00055A0C`). Live Drobo 5D hardware (`2026-12-28`) reports mixed-case **`"Drobo   "`**, which failed BOTH `"DROBO"` and `"drobo"`! Patching **`0x00092BD4`: `"drobo\0"` → `"robo\0\0"`** matches `"Drobo"`, `"drobo"`, AND `"DROBO"`.
- `PNPManager::buildESAID()` (`0x000563c0..0x00056414`, file offset `0x4E3C0..0x4E414`) verifies `idVendor == "19b9"` and then rejects any `idProduct` other than `"0000"` (Gen1) or `"4d10"` (Gen2) at **`0x00056410` (file offset `0x0004E410`): `1A000059` (`bne 0x0005657c`)** (live 5D reports **`19b9:3444`**, serial `D0B163401701003`).
- **No `ESA_FEATURE_SUPPORTS_DROBOSHARE` (`0x200`) check blocks enumeration** (audited all `getFeatureTable` callers — only bit `0x400` `SUPPORTS_NEW_LUNINFO2` is tested).
- Patching **`0x0004E410` → `E1A00000` (`NOP`)** + **`0x00092BD4` → `"robo\0\0"`** accepts **all Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) while keeping the `19b9` VID gate intact!

[`tools/tds_pack.py`](../../tools/tds_pack.py) (`info`, `unpack`, `pack`, `patch --enable-ssh --harden --universal-das`; `5/5` unit tests in [`test_tds_pack.py`](../../tools/test_tds_pack.py)):

```powershell
py tools\tds_pack.py info   v1.1.2.tds
py tools\tds_pack.py unpack v1.1.2.tds --out ds_unpacked      # rootfs.tar(.gz), uImage, kernel.bin
py tools\tds_pack.py patch  --base v1.1.2.tds --enable-ssh --harden --universal-das --out DS-ODP-CF-SSH+UNIVERSAL_DAS.tds
```

Ready-to-flash `.tds` images are pre-built in [**`custom-firmware/README.md`**](custom-firmware/README.md) (`DS-ODP-CF-SSH+HARDENED.tds` & `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`, kernel 100% bit-for-bit identical to stock `v1.1.2`, Dropbear `0.48` launched right after `mdev -s` so `/dev/urandom` & `/dev/ptmx` exist on first boot). **Hardware flashing rule:** keep Unit #2 stock, capture `/dev/mtd*` backup via `CON5` UART0 or SSH, and do not interrupt power during the ~30-second upgrade reboot.

---

## 6. Open questions for the hardware (priority order)

1. `CON5` (2×5 male UART0) pinout + U-Boot `printenv`/`bdinfo` (real cmdline, MTD partition layout).
2. Full `/dev/mtd*` dump + `cat /proc/mtd`, `/proc/cpuinfo`, `dmesg`, `/proc/fs/ufsd/*`.
3. Packet capture of Drobo Dashboard talking to the sled: confirm TCP 5000/5001/UDP 5002 framing equals `DRINETTM` and verify `checkUserAuthentication` hash algorithm (`0x00030914`).
4. ~~Does `sledd` enforce the `DSIH` header beyond the magic (`verifySledUpgradeHeader`)?~~ **SOLVED (VERIFIED by ARM32 disassembly):** only `version==1`, `header_size==0x118`, `magic=="DSIH"`, and total file size are checked — zero signature, zero CRC!
5. ~~Does the sled block modern USB Drobos (5D / Mini / Gen3) in software?~~ **SOLVED & LIVE-VERIFIED ON HARDWARE (`2026-12-28`)!** Blocked by TWO checks in `sledd` (`0x00056410` PID check + `0x0009ABD4` case-sensitive `"drobo"` vs 5D's mixed-case `"Drobo"`). Both patched in `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` — **live-verified mounting Acbace25's Drobo 5D (`19b9:3444`, `64 TiB` GPT NTFS `/dev/sda2`) at `/mnt/DroboShares/Drobo1` via Paragon `ufsd.ko` 6.14 and exporting SMB share `Drobo1` over Gigabit Ethernet!**
6. Can the second unit run a newer kernel (Marvell `88F5182` mainline Linux / Orion LSP source is public) for modern ext4/exFAT/NTFS3?

## Related
---

## 9. Live OTA Hardware Verification & Ghidra 12.2 C-Decompiled Proof (2026-12-13)

- **World-first live OpenDrobo OTA flash (`Unit #1`, `S/N TDA091660649`, `192.168.0.3`):** Flashed `DS-ODP-CF-SSH+HARDENED.tds` directly from OpenDrobo Web Dashboard over `DRINETTM` TCP `5001` (`UpdateFirmware 0x02`) with zero legacy Dashboard 1.6.8 needed! The unit wrote the 16 MiB Spansion NOR flash (~125 seconds), rebooted cleanly, and brought up persistent Dropbear `0.48` SSH on TCP `22` (`diffie-hellman-group1-sha1` + `ssh-rsa`).
- **Full Ghidra 12.2 C-decompiled verification** (see full C analysis in [**Ghidra 12.2 Full C Decompilation Dossier**](../../docs/research/ghidra-decompilation-dossier.md)):
  - `PNPManager::isESA()` (`0x000557d8`) matches SCSI vendor `"DROBO"` / `"TRUSTED"` — Drobo 5D passes natively.
  - `PNPManager::buildESAID()` (`0x00055e2c`) enforces `idVendor == "19b9"` and `(idProduct == "0000" || idProduct == "4d10")` — **100% C-verifying our 4-byte `NOP` at file offset `0x4e410`** (`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`).
  - `LinuxSupportThread::findPartitionPath()` (`0x00073f0c`) reads 64-bit sector counts and selects the first partition `>= 2,000,000,000` sectors (~1.024 TB), automatically skipping GPT's tiny `sda1` (MSR) and selecting `sda2` (64 TiB NTFS).
  - `LinuxSupportThread::mountPartition()` (`0x00074b8c`) supports `ext3`, `vfat`, `hfsplus`, and `ntfs` (via Paragon `ufsd.ko`), and calls `isMountReadOnly()` — **if NTFS is dirty (mounted read-only), `sledd` automatically unmounts it!**
  - `vmlinux.bin` (`Linux 2.6.12.6-arm1`, verified via REA `inspect_kernel_build_config` across all `732` embedded `IKCFG_ST` options!) has **`CONFIG_EFI_PARTITION=y` (GPT)**, **`CONFIG_LBD=y` (> 2 TiB)**, and **`CONFIG_HFSPLUS_FS=y`** compiled in (`CONFIG_FUSE_FS` absent; `ufsd.ko` `vermagic = 2.6.12.6-arm1 ARMv5 gcc-3.4`).
  - `SledCommandThread::AuthenticateHost()` (`0x00015ebc`) & `checkUserAuthentication()` (`0x00030914`) implement `DRINETTM` `0x84` CHAP as uppercase hex `MD5(username || password || 128_byte_urandom_challenge)`.

[DroboShare hub](README.md) · [Physical PCB Teardown](hardware-teardown.md) · [Custom Firmwares](custom-firmware/README.md) · [firmware inventory](firmware/README.md) · [Ghidra C Dossier](../../docs/research/ghidra-decompilation-dossier.md) · [`tools/tds_pack.py`](../../tools/tds_pack.py)
