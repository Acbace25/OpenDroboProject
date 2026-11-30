# Drobo 5N Hardware Map

Verified hardware documentation for the **Drobo 5N** (internal codename **"Shockwave"**, mainboard `100-00041-001 Rev 3.0`, assembly `200-00038-005`; backplane `200-00023-005` labeled `"Bumblebee & Shockwave BP V4.0"`).

*Primary verified sources: [`custom-linux/george-debian-drobo-5n/research/`](custom-linux/george-debian-drobo-5n/research/hardware.md), unstripped `vxWorks` ELF symbols (`bspConfigureI2CTable`, `I2CExpanderTableBumblebee`), and [`logs/Serial_LOG3.txt`](logs/Serial_LOG3.txt).*

---

## 1. Core Compute & Memory

| Subsystem | Verified Specification |
|---|---|
| **SoC** | Marvell Armada XP **MV78460** (`MW78460-B0`, U-Boot reports `MV88F7846`) |
| **CPU** | Quad-core ARMv7-A **PJ4B** @ **1.2 GHz**, L2 cache @ 600 MHz, TCLK 250 MHz *(Note: 5N2 "Baymax 1.0" and 5D3 "Marvin" clock `MV88F7846 Rev 2` at **1.6 GHz** / L2 800 MHz)* |
| **RAM** | **2 GB DDR3** 64-bit non-ECC (4 × SK hynix `H5TQ4G63MFR`) mapped at `0x00000000` |
| **Shared Platform Family** | `bspCheckPlatformIs5Slot` shares platform code across **Bumblebee (5D)**, **Shockwave (5N, chassis `DRDS4A`)**, **Marvin (5D3)**, **Baymax (5N2, chassis `DRDS5A`)**, and **Bev** |
| **Thermal Trip Point** | Crashlog critical CPU junction shutdown at **`Tj = 104 °C`** (`ALERT: CPU Temp is CRITICAL!!!`) |
| **Power Supply** | 12 V / 8.33 A (100 W), 6.5 × 3.0 mm barrel jack; bare board draws ~10–15 W |

### Critical SoC & Memory Quirks (Hardware-Verified)
1. **Internal Register Window at `0xD0000000`:** Stock U-Boot leaves Armada XP internal registers mapped at **`0xD0000000`**, NOT the mainline Linux/DTB default of `0xF1000000`.
2. **Low-RAM `< 16 MB` Write Hang:** Under custom/mainline boot, **any write to physical RAM below `0x01000000` (16 MB) hangs the board immediately** (even rewriting `0x600000` with its own existing value; root cause TBD). Mainline Linux works around this cleanly by loading at `0x01208000` (16 MB + `TEXT_OFFSET=0x208000`), leaving 1.98 GB usable RAM.
3. **PCIe Bus Probing:** Only PCIe ports **`pcie@8,0` (PEX 1.3)** and **`pcie@9,0` (PEX 2.0)** are populated on the 5N. Enabling the other 6 SoC PEX ports hangs PCIe probing.
4. **Hardware Crypto (CESA):** Fails kernel hash self-tests on mainline Linux 6.12 and must be disabled/blacklisted.

---

## 2. On-Board Storage & Flash

| Device | Hardware | Size | Role |
|---|---|---:|---|
| **SPI Flash** | Macronix **MX25L6405D** | 8 MB | Primary bootloader (`UBSW.bin` / `kwbimage` U-Boot), U-Boot environment at `0x0D0000`, Drobo `TDF` region at `0x200000–0x2CFFFF`. |
| **NOR Flash Chip 0** | Spansion **S29GL512** (CFI) @ `0xD8000000` | 64 MB | Stock Linux rootfs partitions: `nor_hdr` (1 MB), `var` (3 MB JFFS2 RW), `rfs0` (30 MB JFFS2 slot A), `rfs1` (30 MB JFFS2 slot B). |
| **NOR Flash Chip 1** | Spansion **S29GL512** (CFI) @ `0xDC000000` | 64 MB | `mtd4`, mostly erased/unused. *(Note: U-Boot `flinfo` crashes probing a nonexistent 3rd chip at `0xDD000000`!)* |
| **Internal USB Disk-on-Module (eUSB DOM)** | Apacer `"USB DISK MODULE"` (`1005:b155`) | ~981 MB | Internal 2.0 mm-pitch USB 2.0 header on the mainboard (**not** the underside accelerator cache SSD!). MBR + single FAT16 partition starting at sector 8064. Holds A/B pairs of `vxWorks`, `runesa.vxe`, `LxImage`, headers (`hdr`/`LxHdr`/`rtphdr`), `UBSW.bin`/`UBSW.hdr`, `ENVY.bin`, `eventLog`, `userEventLog`, `Crashlogs/`, and VxWorks hibernation dumps (`/bd0/J1`, `/bd0/J2`, etc.). |

---

## 3. Networking & SATA Topology

- **Ethernet:** Single 1 Gbps port wired to SoC `mvneta` (`ethernet@70000`) via a **Marvell 88E1318S** PHY at MDIO address `0`. The other 3 SoC Ethernet MACs are unwired.
- **SATA Controllers (6 ports total: 5 × 3.5" bays + 1 × mSATA):**
  - **SoC Internal `sata_mv` (`d00a0000.sata`, 3 Gbps):** 2 ports — **Bay 0 (top)** and **mSATA Accelerator slot** (port 1, TBD hardware confirmation under mainline Linux).
  - **PCIe `pcie@9,0` (`02:00.0`):** **Marvell 88SE9122** AHCI 6 Gbps 2-port controller (`1b4b:9122`) — **Bay 1** & **Bay 2**.
  - **PCIe `pcie@8,0` (`01:00.0`):** **Marvell 88SE9122** AHCI 6 Gbps 2-port controller (`1b4b:9122`) — **Bay 3** & **Bay 4 (bottom)**.

---

## 4. Backplane, Drive Bays, I²C & GPIOs

### I²C Buses *(Full bit-level tables in [`leds-and-i2c.md`](leds-and-i2c.md))*
- **`TWSI0` (`0xD0011000`, `i2c-0`):**
  - **`0x21` (PCA9555 16-bit I²C GPIO expander):** **All 10 Blue Capacity-Gauge LEDs** (`mvBoardBlueLedTwsiAddrGet`, `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`, **active-HIGH**).
  - **`0x50` (8 KiB AT24C64-class SEEPROM):** Board ID / serial / config EEPROM using **2-byte** offset addressing (`seepromInstalledList`: `addrWidth=2, size=0x2000`).
  - `0x6E`: Unreferenced by `vxWorks` (zero `mvTwsiRead`/`mvTwsiWrite` callers; likely an SMBus clock buffer or power/charger IC).
- **`TWSI1` (`0xD0011100`, `i2c-1`):** Only responds when backplane is attached:
  - **`0x20` (PCA9555 16-bit I²C GPIO expander):** **5 Drive-Bay Bi-Color Red/Green LEDs** — **active-LOW (`0 = ON`)**: even bit = Green_n, odd bit = Red_n (`0 = Yellow`, `1 = Red`, `2 = Green`, `3 = Off`).
  - **`0x23` (PCA9555 16-bit I²C GPIO expander):** Port 0 (`reg 0x02`) = **Bay Power (active-HIGH, all bays OFF at boot)**; Port 1 (`reg 0x01`) = **Disk Detect (active-LOW, `0` = drive inserted)**.

### Verified Bay-to-Hardware Mapping

| Bay | LEDs (`TWSI1 0x20`, Green_n / Red_n) | Power (`TWSI1 0x23` P0) | Detect (`TWSI1 0x23` P1) | SATA Controller & Port |
|---|---|---|---|---|
| **Bay 0 (top)** | Port 0 bits 6, 7 | bit 3 (`0x08`) | bit 3 | SoC `sata_mv` (`d00a0000.sata`) port 0 (3 Gbps) |
| **Bay 1** | Port 0 bits 4, 5 | bit 2 (`0x04`) | bit 2 | 88SE9122 `pcie@9,0` (`02:00.0`) port 0 (6 Gbps) |
| **Bay 2** | Port 0 bits 2, 3 | bit 1 (`0x02`) | bit 1 | 88SE9122 `pcie@9,0` (`02:00.0`) port 1 (6 Gbps) |
| **Bay 3** | Port 0 bits 0, 1 | bit 0 (`0x01`) | bit 0 | 88SE9122 `pcie@8,0` (`01:00.0`) port 0 (6 Gbps) |
| **Bay 4 (bot)** | Port 1 bits 0, 1 | bit 4 (`0x10`) | bit 4 | 88SE9122 `pcie@8,0` (`01:00.0`) port 1 (6 Gbps) |
| **mSATA** | *(none)* | **SoC GPIO 66** (bank 2, line 2, active-HIGH) | **SoC GPIO 56** (bank 1, bit 24, active-LOW) | Expected `sata_mv` port 1 *(TBD verify under Debian 13)* |

*Note: Power bays up sequentially (e.g., 4-second stagger) to avoid 12 V spin-up inrush tripping the PSU.*

### SoC GPIOs & Interrupts (Verified from `vxWorks`, `george-debian-drobo-5n` & `Serial_LOG3.txt`)
- **GPIO 26:** Front-panel Activity LED (output, **active-LOW**, `bspSetHDActivity`)
- **GPIO 28:** Power LED — Green channel (output, **active-LOW**, `bspSetPowerLED`)
- **GPIO 29:** Disk Detected interrupt
- **GPIO 32:** PMU Panic interrupt
- **GPIO 35:** Power LED — Red channel (output, **active-LOW**, `bspSetPowerLED`)
- **GPIO 40:** Front Power Button / `PMU PowerDownReq` interrupt (input, **active-HIGH**, `bspIsPowerDownReq`)
- **GPIO 56:** mSATA Accelerator SSD Present Detect (input, **active-LOW**, `bspIsMsataPresent`)
- **GPIO 57:** PMU OverTemp interrupt
- **GPIO 65:** Rear pinhole Reset / Clear Disk Button (input, **active-LOW**, `0xD0018190` bit 1, `bspGetClearDiskButtonState`)
- **GPIO 66:** mSATA SSD power enable (output, **active-HIGH**, `0xD00181AC` / `0xD00181B0`)

---

## 5. UARTs, PMU, Fan, Power Button & Unpopulated Headers

| Interface | Location / Address | Specs & Function |
|---|---|---|
| **UART0 (`JP3`)** | Front 4-pin header (`0xD0012000`) | 3.3 V, **115200 8N1**. BootROM, U-Boot, VxWorks (`[vxWorks *]#`), mainline Linux `ttyS0`. Pin 2 = Board RX, Pin 3 = Board TX, Pin 4 = GND. **Jumper `J3` MUST be seated or board RX is silently dropped.** |
| **UART1 (`JP2`)** | Rear 4-pin unpopulated footprint (`0xD0012100`) | 3.3 V, **115200 8N1**. Stock Linux 3.2.96 console (`shockwave:/ #` passwordless root shell). |
| **UART2** | Internal (`0xD0012200`, `ttyS2`, VxWorks `/tyCo/2`) | **38400 8N1**. Connected directly to the **TI MSP430F1611IPM** PMU microcontroller (see [`pmu-msp430-protocol.md`](pmu-msp430-protocol.md)). |
| **Fan (`J7`)** | 2 active wires (voltage-controlled by PMU; no tach/PWM) | Stock Sunon MagLev `MEC0251V3-0000-A99` (12 V, 1.9 W). Minimum reliable speed setting `FT16` (below that bearings can stall). |
| **Power Button** | 3-wire harness | Red = LED (~1.8 V ramping); White & Blue (~3.17 V standby, neither is GND; pressing button shorts them together to signal PMU). |
| **Internal Backup Battery** | Li-ion cell with small protection PCB inside shrink wrap | Keeps DRAM/cache alive during power loss so VxWorks can hibernate J1/J2 caches to eUSB `/bd0`. A flat/dead battery is the known root cause of MSP430 PMU flash corruption on shutdown. |
| **Unpopulated Headers** | `J6` (2×5 ARM JTAG?), `J9`/`J10` + `U23` (USB 3.0 footprint), `J15` (60-pin mezzanine), `J19` (underside 2×4 2.0 mm under mSATA cover) | Reserved / factory debug or shared-board options (`5D`/`5D3`). |

---

## 6. Hardware Research Status (Phase 5)

- [x] **Decoded all front-panel LEDs & I²C chips ([`leds-and-i2c.md`](leds-and-i2c.md)):** 10 Blue capacity-gauge LEDs (`TWSI0 0x21`, active-HIGH), 8 KiB 2-byte SEEPROM (`TWSI0 0x50`), 5 Drive-Bay Red/Green LEDs (`TWSI1 0x20`, active-LOW), Power/Activity LEDs (`GPIO 26/28/35`, active-LOW), mSATA Detect (`GPIO 56`), and MSP430 PMU dimming + power-off (`S\n` on `/dev/ttyS2`).
- [ ] Hardware-verify mainline Linux LED scripts, `GPIO 40` + `S\n` power-off hook, and `sata_mv` port 1 mSATA under Debian 13.
- [ ] Map 5N vs **5N2** hardware deltas (dual-GbE, internal SSD dump differences).
