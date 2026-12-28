# OpenDrobo Enhanced Mainline Debian 13 Kit (Drobo 5N & Drobo 5N2)

Companion toolkit extending **[`github.com/georgestephanis/drobo-5n`](../george-debian-drobo-5n/README.md)** (synced to upstream commit `a64cdd2`) to solve every remaining limitation of running mainline Debian 13 (`trixie`, Linux `6.12`) on **Drobo 5N (`Shockwave 1.0`)** and **Drobo 5N2 (`Baymax 1.0`)** hardware!

---

## 1. What George's Kit Already Solves vs. What OpenDroboProject Adds

| Feature / Pain Point | `georgestephanis/drobo-5n` (`a64cdd2`) | **OpenDroboProject Enhancement (THIS KIT)** |
|---|---|---|
| **Opening case & soldering `J2` UART + typing 35 U-Boot lines** | Required on initial install | ✅ **100% Solderless [`generate_solderless_envy.py`](./generate_solderless_envy.py):** Generates U-Boot `ENVY.bin` (`UBSW.bin` `vxEnvUpdateFile` @ `0x622E94`) — drop it on the FAT16 eUSB stick (via USB adapter or `5N-ODP-CF EXTRAS` SSH) and U-Boot auto-applies & saves every variable! |
| **MSP430F2252 Brownout Brick Risk on Aging 18650 Battery** | Runs stock vulnerable `App_v122` (`0x307A`) | ✅ **Pre-Flash [OpenDrobo Immortal PMU (`v124`)](../../pmu/README.md)** via Drobo Dashboard FIRST — permanently eliminates the 5-for-5 proven `0xF32C = 0x0000` brick bug even with the 18650 battery removed! |
| **Front-Panel LED Brightness & Night Mode** | Notes `"PCA9555 has no PWM, so brightness can't be set"` | ✅ **[`drobo-brightness.sh`](./drobo-brightness.sh):** Drives the MSP430 PMU's master front-panel PWM rail (`LT00`–`LT31`, `night` / `day` / `max` / `status`) over `/dev/ttyS2`! |
| **Power Button Hard-Cuts Power During Early Boot** | Safe only after systemd starts `drobo-powerbtn` | ✅ **Early `pmu K` (`pmuCpuAwake`):** Sent right inside U-Boot `dbsel` (`ENVY.bin`) AND [`initramfs-pmu-awake`](./initramfs-pmu-awake) (`init-top`), protecting the entire 80–150 s boot window! |
| **Reading Old Drobo BeyondRAID Packs Under Debian 13** | `"Drobo's BeyondRAID disk packs are not readable"` | ✅ **[`emulation/drobo-service/`](../../../../emulation/drobo-service/README.md) + [`beyondraid/recovery/`](../../../../beyondraid/recovery/README.md):** Mount & recover Legacy BeyondRAID packs strictly read-only right on the box (plus [`OpenBeyondRAID`](../../../../beyondraid/open_beyondraid/README.md) for modern mixed-drive R/W pools)! |
| **Official Drobo Dashboard & OpenDrobo Web/Android Dashboard** | Uses standalone PHP `drobo-webui` | ✅ **[`emulation/drobo-service/`](../../../../emulation/drobo-service/README.md)** exposes your Debian 13 5N/5N2 natively over `UDP 5002` + `TCP 5000`/`5001`! |
| **Drobo 5N2 (`Baymax 1.0`, Dual-GbE `1.6 GHz`) Support** | 5N single-GbE only | ✅ **[`drobo5n2-fixups.dtsi`](./drobo5n2-fixups.dtsi):** Enables BOTH live-verified Gigabit ports (`ethernet@70000` `PHY 0` + `ethernet@74000` `PHY 1`)! |

---

## 2. Quick Start — Solderless `ENVY.bin` Setup (Zero UART Required!)

### Step 0 — Immunize Your PMU FIRST (Strongly Recommended!)
While still running stock Drobo OS, install our stock-plus-Immortal-PMU `.tdf` via Drobo Dashboard (zero soldering, ~5 minutes):
- **Drobo 5N:** [`devices/drobo-5n/pmu/stock_5N_421_immortal_pmu_v124.tdf`](../../pmu/README.md)
- **Drobo 5N2:** [`devices/drobo-5n2/pmu/stock_5N2_422_immortal_pmu_v124.tdf`](../../../drobo-5n2/pmu/README.md)

### Step 1 — Generate `ENVY.bin` (No `J2` UART Soldering Needed!)
```bash
# Standard eUSB stick Debian 13 boot (with early `pmu K` + trial/prev fallback):
python3 devices/drobo-5n/custom-linux/opendrobo-debian-kit/generate_solderless_envy.py \
  --model 5n --out ENVY.bin

# Fast mSATA SSD boot (~79s) + GPIO 65 pinhole rescue boot + Drobo 5N2 Dual-GbE overlay:
python3 devices/drobo-5n/custom-linux/opendrobo-debian-kit/generate_solderless_envy.py \
  --model 5n2 --msata-boot --rescue-button \
  --eth0-mac 00:1a:62:12:34:56 --eth1-mac 00:1a:62:12:34:57 \
  --out ENVY.bin --dtsi-out drobo5n2-fixups.dtsi

# One-file revert back to stock Drobo OS (`amp_boot`):
python3 devices/drobo-5n/custom-linux/opendrobo-debian-kit/generate_solderless_envy.py \
  --restore-stock --out ENVY_restore_stock.bin
```
Drop `ENVY.bin` onto the root of the FAT16 eUSB DOM (either via a 2.0 mm USB header adapter on your PC, or over SSH on `5N-ODP-CF EXTRAS`) and reboot once — U-Boot reads `ENVY.bin` automatically before autoboot, prints `Changing Value from ... to ...`, and saves the environment to SPI flash!

### Step 2 — Install LED Brightness (`LT00`–`LT31`) & Early Initramfs `pmu K` on Debian 13
```bash
sudo install -m 755 drobo-brightness.sh /usr/local/sbin/drobo-brightness
sudo install -m 755 initramfs-pmu-awake /etc/initramfs-tools/scripts/init-top/drobo-pmu-awake
sudo update-initramfs -u

# Dim all 17 front-panel LEDs or toggle Night Mode instantly:
sudo drobo-brightness night     # LT00 (completely dark!)
sudo drobo-brightness 10        # LT10 (subtle bedroom glow)
sudo drobo-brightness day       # LT25 (stock brightness)

# Verify MSP430 PMU ('V' -> 1.0.0x307C), GPIO 40 power button, mSATA Port 1, PCA9555 0x20/0x21 & drobo-service:
sudo bash drobo-debian-health.sh
```

---

## 3. Forensic Analysis of the Remaining Two Kernel Quirks (`< 16 MB` Hang & `marvell_cesa`)

1. **Why Writing Below `16 MB` (`0x00600000`) Hangs Early in Boot:**
   - Binary analysis of stock `UBSW.bin` (`kwbimage v1`, `dest = 0x00600000`, `exec = 0x006B0000`, stack top `0x005FFFFC`) paired with `kit/stub.S` reveals two compounding causes:
     - First, U-Boot's live exception vectors (`0x00600000`), stack (`0x005FFFFC`), `malloc` arena, EHCI QHs/qTDs, **and `egiga0` (`mvneta @ 0xD0070000`) RX DMA descriptor rings** all reside inside `< 16 MB` RAM. While `stub.S` halts the three EHCI USB controllers (`0xD0050140/51140/52140`), **it does not halt `egiga0` (`MVNETA_RXQ_CMD` @ `0xD0072680` / `PORT_SERIAL_CTRL0` @ `0xD0072C00`)** — leaving live Ethernet RX DMA targeting low RAM after any `tftpboot` whenever broadcast LAN packets arrive!
     - Second, `stub.S`'s `T6B` write-back test ran *before* `cpsid aif`, I-cache/L2 flush, CPU 1–3 parking, and VBAR relocation.
   - Keeping `DEST = 0x01208000` (16 MB offset) sacrifices only `0.78%` of 2 GiB RAM (`1.98 GiB` usable) and remains the safest, zero-risk workaround; any future `stub.S` rebuild should also halt `mvneta` `0xD0070000` (and `0xD0074000` on 5N2) alongside EHCI before copying.
2. **Why `blacklist marvell_cesa` Is Actually Optimal on Debian `6.12`:**
   - Upstream Linux `6.12` `marvell_cesa` suffers from known Armada XP `armmp-lpae` / `testmgr` partial-block hash self-test failures (`alg: ahash: mv-sha1 / mv-sha256`), and Linux ≥ `5.9` `dm-crypt` intentionally bypasses async `marvell_cesa` due to upstream `GFP_ATOMIC` deadlock hazards. On 4× `1.2`–`1.6 GHz` ARMv7 PJ4B cores, software `aes-arm` / `sha256-arm` is faster and avoids CESA TDMA interrupt overhead — keeping `blacklist marvell_cesa` is confirmed best practice.
