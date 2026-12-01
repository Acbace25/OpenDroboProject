# Drobo 5N Custom Firmware `v2` — Full 5-Bay LED Control + Persistent Admin SSH & `vxsh` (`4.2.1`)

- **Firmware File:** [`custom_5n_421_v2_leds_ssh.tdf`](./custom_5n_421_v2_leds_ssh.tdf) (`53,589,509 bytes` — exact stock file size)
- **Base Official Firmware:** Drobo 5N [`4.2.1-8.123.114095`](../../firmware/4.2.1/README.md) (`release.Drobo5N.4-2-1.tdf`, `build_tag = 0x007BBDAF`)
- **SHA-256:** `ef223a73fe3a0c10eb621920d98154d57b3d6794e9484d044d6d6f4980f10ed3`
- **Verification Status:** ✅ **LIVE-HARDWARE VERIFIED!**
  - Accepted by standard **Drobo Dashboard Manual Update**, flashed cleanly onto a physical **Drobo 5N** (`4.2.1-8.123.114095`), rebooted cleanly onto LAN, and live-verified across **all 3 features**:
    1. **CmdID 51 + ALL 5 Drive-Bay Bi-Color LEDs (`ledtest bays`)** animated live across the full front panel (5 Bays + 10 Blue + Power + PWM) via `drobo5n_menu.py` and restored cleanly on `Ctrl+C`.
    2. **Persistent Dropbear `v2018.76` Linux Admin SSH (TCP 22)** auto-started from our pure-Python JFFS2 append in `EB #239`, generated ECDSA host keys in `/var/dropbear/`, and logged into `root` (`Drobo5N:~ #`) with our glibc `$6$` SHA-512-crypt hash (`opendrobo`).
    3. **Interactive VxWorks Console Bridge (`/usr/local/bin/vxsh`)** executed live CPU 0 `runesa.vxe` diagnostics (`showPMUState`, `showBattState`, `showPMUTemps`) directly from inside the SSH session!
  - U-Boot (`UBSW`), TI MSP430 PMU, `VXI2`, and `LXKI` are **never touched** (`VXI2` & `LXKI` bit-for-bit identical to stock `4.2.1`). Always keep a verified backup of your removable eUSB DOM (`/bd0`) and test diskless first.

---

## 1. What `v2` Adds Over `v1`

| Feature | `v1` | `v2` | How It Works |
|---|---|---|---|
| **LAN `CmdID 51` (`eCmdRunESACommand`) Unlock** | ✅ Live-verified | ✅ Included | Surgical 1-byte `0x1A` → `0xEA` at `runesa.vxe` `0x001255C3` (`HAManager::systemOperation`). |
| **10 Blue LEDs + Power LED + MSP430 PWM Dimming** | ✅ Live-verified | ✅ Included | `ledseq capacity`, `ledtest power`, `ledLevel 1..64`. |
| **ALL 5 Individual Drive-Bay Bi-Color LEDs over LAN!** | ❌ VxWorks-owned | ✅ **NEW (`ledtest bays <hex10>`)** | 21-word ARM32 patch inside `ledTestCommandHandler` (`0x00492d54`) writes `LEDMan.slotsColor1` & `slotsColor2` (`0x0073b268 + 0x0C/0x10`) and calls null-safe `semGive(wakeSem)` → immediate `ioctl 0x54440021` to the PCA9555 (`i2c-1 @ 0x20`)! Green, Amber, Red, and Off per bay in full sync with the 10 Blue LEDs! |
| **Persistent Linux Admin SSH (CPUs 1–3, TCP 22)** | ❌ Boot-window only | ✅ **NEW (Dropbear `v2018.76`)** | Pure-Python JFFS2 append (`5,148 B` in `EB #239` free `0xFF` space) starts `/usr/local/sbin/dropbear.sh start &` automatically in `/etc/init.d/rcS.2` and sets a glibc `$6$` `root` password in `/etc/shadow` (default: **`opendrobo`**). Works even diskless! |
| **Persistent Password & Authorized-Key Overrides** | ❌ | ✅ **NEW (`/var/dropbear/`)** | Because `/` is read-only and `/etc` is a RAM AUFS overlay, `rcS.2` checks persistent NAND `/var/dropbear/shadow.override` and `/var/dropbear/authorized_keys` on every boot so password changes & SSH keys survive reboots without reflashing! |
| **Dual-OS Console Access (`vxsh` on Linux + LAN)** | LAN `esa-cmd` | ✅ **NEW (`/usr/local/bin/vxsh` + `drobo5n_leds.py vxsh`)** | Inside Linux SSH (`ssh root@<IP>`), run **`vxsh`** for an interactive `vxworks> ` prompt across all **276 `runesa.vxe` CPU 0 commands** (`help`, `ledman`, `ledtest`, `showPMUState`, `listSlots`, `SmartStatus`, `readonly`, …) — or run `drobo5n_leds.py vxsh --host <IP>` straight over LAN! |
| **Self-Service Interactive Menu** | CLI only | ✅ **NEW (`drobo5n_menu.py`)** | Plain-English numbered menu (`py tools/drobo5n-leds/drobo5n_menu.py`) — asks for your Drobo IP, auto-detects `v1`/`v2`/SSH, runs `apeshit` & all 14 presets, paints custom static bay/blue/power LEDs, runs diagnostics, opens VxWorks console, and launches SSH! |

> **Honest Dual-OS Scope Note (VxWorks CPU 0 vs. Linux CPUs 1–3):**
> On the Drobo 5N, Ethernet (`eth0`) is owned by Linux (CPUs 1–3), so `ssh root@<5N_IP>` lands in a full **`root` shell on Linux** with Dropbear `v2018.76`. From there, typing **`vxsh`** (or `esa vxcmd <cmd>`) bridges directly over the Marvell intercore IPC channel into **CPU 0 VxWorks `runesa.vxe`**, exposing all 276 built-in BeyondRAID / PMU / LED / SMART commands interactively. Only the raw VxWorks kernel C-interpreter shell (`[vxWorks *]#`, below `runesa.vxe`) still requires a physical 3.3 V UART adapter on internal header `JP3` (`UART0`).

---

## 2. Exact Technical Diff vs. Official Stock `4.2.1`

Compared byte-for-byte against official [`release.Drobo5N.4-2-1.tdf`](../../firmware/4.2.1/release.Drobo5N.4-2-1.tdf):

| Component | Status | Exact Details |
|---|---|---|
| **U-Boot (`UBSW`)** | ✅ **100% Untouched** | Not present in `4.2.1` `.tdf` — bootloader is never written |
| **TI MSP430 PMU Firmware** | ✅ **100% Untouched** | PMU flash is never modified |
| **`VXI2` (`vxWorks`)** | ✅ **100% Identical** | `7,696,633 B`, CRC-32 `0xecf43ae6` |
| **`LXKI` (`LxImage`)** | ✅ **100% Identical** | `3,199,632 B`, CRC-32 `0xd1ad3771` |
| **`RTPI` (`runesa.vxe`)** | 🔧 **119 Bytes Changed** | `11,235,408 B`, new CRC-32 `0x794bbf93`:<br>1. **1 byte @ `0x001255C3`** (`HAManager::systemOperation`): `0x1A` → `0xEA` (`CmdID 51` unlock, identical to `v1`).<br>2. **21 ARM32 words @ `0x00492D8C..0x00492DC4` & `0x00492EB4..0x00492EC8`** (`ledTestCommandHandler`): keeps `ledtest power <col>` 100% untouched, replaces unused `bladefault`/`sysfault` dispatch with `ledtest bays <hex10>` (`_Stoul(argv[2], 0, 16)` → `LEDMan.slotsColor1` `[+0x0C]` & `slotsColor2` `[+0x10]` → null-safe `semGive([+0x04])`).<br>3. **2 strings in `.rodata`**: `"bladefault\0"` (`0x00627FCC`) → `"bays\0..."`; `" requires 2 arguments: <led-name> <color>\0"` (`0x00628088`) → `" [v2]: power <col> | bays <hex10>\0"` (lets `drobo5n_leds.py` auto-detect `v2` safely with zero LED flicker!). |
| **`LXFS` (`rootfs.jffs2`)** | 🔧 **5,148 B Appended** | Exact same `31,457,280 B` (`240 × 128 KiB`), new CRC-32 `0xdeb43a37`. Bytes `0x0000000..0x1DED4B7` are **100% bit-for-bit identical** to stock `4.2.1`! Only `5,148 B` of valid uncompressed JFFS2 `INODE`/`DIRENT` nodes are appended into the `76,616 B` of pure `0xFF` free space at the end of `EB #239` (`71,468 B` pure `0xFF` still free):<br>• **`/etc/init.d/rcS.2`** (`ino=417`, `ver=2`, `4,052 B`, single atomic page `<= 4096 B`): loads optional `/var/dropbear/shadow.override` & `/var/dropbear/authorized_keys`, then starts `/usr/local/sbin/dropbear.sh start &`.<br>• **`/etc/shadow`** (`ino=349`, `ver=2`, `272 B`): sets `root` glibc `$6$` SHA-512-crypt password (`opendrobo`).<br>• **`/usr/local/bin/vxsh`** (`ino=1181`, `ver=1`, `575 B`, `0755`, dirent in `/usr/local/bin` `pino=1148`, `ver=1157`): interactive VxWorks console bridge wrapping `/bin/esa vxcmd`. |
| **`TDIH` 556-Byte Header** | 🔧 **Updated** | Payload CRC-32 `0xa5b1ac4d` · Header Sig `0xbe7a823e` (`imageKey = 0x18812005`) · Header CRC-32 `0x5fe4dfb1` |

### `ledtest bays <hex>` 12-Bit Mask Reference

Verified from `LEDMan::SetSlotLed` (`0x00493458`) and `LEDMan::Initialize` (`0x0049364C`):
- **2 bits per bay (active-LOW):** `0` (`00`) = **Amber**, `1` (`01`) = **Red**, `2` (`10`) = **Green**, `3` (`11`) = **Off**.
- **Bit positions:** Bay 0 (Top) = bits `1:0`, Bay 1 = bits `3:2`, Bay 2 = bits `5:4`, Bay 3 = bits `7:6`, Bay 4 (Bottom) = bits `9:8`, unused slot 5 = bits `11:10` (`0b11` = `0xC00`).
- **Quick examples:**
  - `ledtest bays eaa` → All 5 bays **Green**
  - `ledtest bays c00` → All 5 bays **Amber**
  - `ledtest bays d55` → All 5 bays **Red**
  - `ledtest bays fff` → All 5 bays **Off**
  - **Restore real disk health colors:** Run `toggleNightMode` twice (done automatically by `drobo5n_leds.py show restore` and `Ctrl+C`!).

---

## 3. Reproducing (or Customizing Your Own Root Password!) From Scratch

You can reproduce this exact binary (`SHA-256: ef223a73fe3a0c10eb621920d98154d57b3d6794e9484d044d6d6f4980f10ed3`) — **or bake your own custom root SSH password** (or even build for `4.3.1`!) in 1 command:

```powershell
# Reproduce exact archived v2 (default password 'opendrobo'):
python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v2 `
    --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
    --out devices/drobo-5n/custom-firmware/v2/custom_5n_421_v2_leds_ssh.tdf

# Or build with your own custom root SSH password baked straight into flash:
python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v2 `
    --root-password "YourStrongPasswordHere" `
    --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
    --out my_custom_5n_v2.tdf

# Optional: build v2 with 5-bay LEDs ONLY (leaving LXFS rootfs 100% untouched):
python tools/drobo5n-leds/drobo5n_leds.py build-tdf --variant v2 --no-ssh `
    --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf `
    --out my_custom_5n_v2_leds_only.tdf
```

---

## 4. Flashing, Using the Self-Service Menu & Admin SSH

### Step 1: Flash via Drobo Dashboard
1. Keep a verified backup of your internal removable **eUSB DOM (`/bd0`)** safe on your PC, and test **diskless** first!
2. Open **Drobo Dashboard → Tools → Manual Update** and select `custom_5n_421_v2_leds_ssh.tdf`.
3. Wait for the Drobo 5N to update and reboot (first boot generates RSA/DSS/ECDSA SSH host keys in persistent `/var/dropbear/`, which takes ~10–25 seconds in the background while networking is already up!).

### Step 2: Launch the Self-Service Menu!
```powershell
python tools/drobo5n-leds/drobo5n_menu.py
```
Just type your Drobo 5N IP (e.g. `192.168.0.112`) and choose from the plain-English menu:
- **Option 1:** Full **APESHIT** light show across **ALL 5 Drive Bays + ALL 10 Blue LEDs + Power LED + PWM Brightness**!
- **Option 2 / 3:** Pick any of the 14 presets or paint custom static colors per bay!
- **Option 6 / 7:** Live hardware diagnostics (`showPMUState`, `showBattState`, `showPMUTemps`, `SmartStatus`) or interactive VxWorks LAN console!
- **Option 8:** Open Linux Admin SSH (`ssh root@<5N_IP>`)!
- **Option 9:** Restore normal stock Drobo LEDs anytime!

Or test straight from CLI:
```powershell
python tools/drobo5n-leds/drobo5n_leds.py test-net --host 192.168.0.112
python tools/drobo5n-leds/drobo5n_leds.py --mode net --host 192.168.0.112 --cycles 5
```

### Step 3: Admin SSH (Linux Root + Interactive VxWorks `vxsh`)
```powershell
ssh root@192.168.0.112
# Default password: opendrobo
```
Once logged in:
- **Change your root password persistently across reboots (without reflashing!):**
  ```sh
  passwd && cp /etc/shadow /var/dropbear/shadow.override
  ```
- **Install your SSH public key persistently across reboots:**
  ```sh
  cat >> /var/dropbear/authorized_keys << 'EOF'
  ssh-rsa AAAA... your-key-here
  EOF
  chmod 600 /var/dropbear/authorized_keys
  ```
- **Enter the interactive VxWorks CPU 0 console from Linux SSH:**
  ```sh
  vxsh
  # vxworks> showPMUState
  # vxworks> ledtest bays eaa
  # vxworks> help
  # vxworks> exit
  ```

---

## 5. Returning to 100% Stock Firmware (Rollback)

- **Over Network (Easiest):** Flash official [`release.Drobo5N.4-2-1.tdf`](../../firmware/4.2.1/release.Drobo5N.4-2-1.tdf) (or `4.3.1`) via Drobo Dashboard Manual Update. (Optionally remove `/var/dropbear/shadow.override` over SSH first if you created one.)
- **Offline Emergency Rollback:** Pull the internal removable eUSB Flash DOM (`/bd0` FAT16) and restore your backup image (or swap `*_prev` files on `/bd0`). Because U-Boot and the MSP430 PMU are **never modified**, recovery via DOM backup is always possible!

---

## Security Notice

1. **Change the default SSH password (`opendrobo`) immediately** after verifying SSH login (`passwd && cp /etc/shadow /var/dropbear/shadow.override`), or build your own `.tdf` with `--root-password`.
2. **Trusted LAN only:** Because `v2` unlocks unauthenticated `CmdID 51` over TCP `5001` AND exposes Dropbear SSH on TCP `22`, run `v2` **strictly on a private trusted home/lab LAN** — never port-forward Drobo ports `22` or `5000–5002` to the public internet!
