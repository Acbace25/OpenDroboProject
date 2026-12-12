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
| RAM & Flash | **Hynix `HY5DU121622DTP` (`64 MiB` DDR-400 SDRAM)** at `U11` + **Spansion `S29GL128P11TFI01` (`16 MiB` Parallel CFI NOR Flash)** at `U14` + TI `ALVCH162260` latch at `U13` (**VERIFIED** from PCB photos; `mem=32M` in `vmlinux` is only the Marvell dev-board fallback cmdline overridden by U-Boot!). |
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
| `SledNotifyThread` / `SledESAListener` | Push notifications to hosts (TCP 5000 in later Drobos; same split here, port **TBD** by packet capture). |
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

## 4. Security observations (VERIFIED, relevant for hardening)

- Console shell is unauthenticated (`exec /bin/sh`).
- `/etc/passwd`: `root:$1$$J8Ji9LlFpF1EaoKKlkeGO/` (MD5-crypt, **empty salt**) and `user::500:500:` (**empty password**). Same hash in every release; likely crackable offline, not yet attempted (low value: console needs no login).
- `/etc/dropbear/dropbear_rsa_host_key` is **baked into the image**: every DroboShare shares one SSH host key. Regenerate it if you enable SSH.
- `telnetd`, `inetd`, `httpd` and the old Marvell CGI web UI exist in the image but are not launched by `init.sh` (the CGI scripts are Marvell SDK demo pages, e.g. `create_raid.cgi`).
- Samba runs `security = user`, `map to guest = bad password`, `force user = root`: shares are effectively open guest root.
- Management protocol: `AuthenticateHost` (`0x00015ebc`, VERIFIED) uses a `129`-byte `/dev/urandom` challenge + `32`-byte response over `DRINETTM` validated by `SledConfigureInterface::checkUserAuthentication` (`0x00030914`); compare with the modern `DRINETTM` login at [`dashboard/reference/tsak/drobo_vitals.py`](../../dashboard/reference/tsak/drobo_vitals.py).

---

## 5. Custom firmware & Universal Drobo DAS Patch (VERIFIED!)

### Universal Drobo DAS 4-Byte Patch (`PNPManager::buildESAID` @ `0x00056410`, VERIFIED by ARM32 Disassembly)
- `PNPManager::isESA()` (`0x000557d8`) checks `/sys/block/sdX/device/vendor` for `"TRUSTED"` / `"DROBO"` — **already passes for every Drobo DAS model**.
- `PNPManager::buildESAID()` (`0x000563c0..0x00056414`, file offset `0x4E3C0..0x4E414`) verifies `idVendor == "19b9"` and then rejects any `idProduct` other than `"0000"` (Gen1) or `"4d10"` (Gen2) at **`0x00056410` (file offset `0x0004E410`): `1A000059` (`bne 0x0005657c`)**.
- **No `ESA_FEATURE_SUPPORTS_DROBOSHARE` (`0x200`) check blocks enumeration** (audited all `getFeatureTable` callers — only bit `0x400` `SUPPORTS_NEW_LUNINFO2` is tested).
- Patching **`0x0004E410` → `E1A00000` (`NOP`)** accepts **all Data Robotics `19b9:*` USB Drobo DAS models** (`5D`, `5D3`, `5C`, `Gen3`, `Mini`, `8D`, `S`, `Pro`, `Gen2`, `Gen1`) while keeping the `19b9` VID gate intact!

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
5. ~~Does the sled block modern USB Drobos (5D / Mini / Gen3) in software?~~ **SOLVED (VERIFIED by ARM32 disassembly):** blocked ONLY by one `idProduct` branch (`0x00056410` in `sledd`); patched in `DS-ODP-CF-SSH+UNIVERSAL_DAS.tds` — **next live bench test: verify whether 2008 `ufsd.ko` mounts a `64 TiB` Drobo 5D NTFS volume or needs HFS+/ext3!**
6. Can the second unit run a newer kernel (Marvell `88F5182` mainline Linux / Orion LSP source is public) for modern ext4/exFAT/NTFS3?

## Related
[DroboShare hub](README.md) · [Physical PCB Teardown](hardware-teardown.md) · [Custom Firmwares](custom-firmware/README.md) · [firmware inventory](firmware/README.md) · [`tools/tds_pack.py`](../../tools/tds_pack.py)
