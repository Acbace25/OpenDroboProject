# Running Custom Mainline Linux (Debian 13) on the Drobo 5N

The Drobo 5N can ditch its end-of-life dual-OS stack (VxWorks 6.8 + Linux 3.2.96) entirely and boot **modern mainline Linux across all 4 ARMv7 cores** with full Gigabit Ethernet, 5 SATA bays, and fan control — thanks to the open-source **`george-debian-drobo-5n`** kit by **[georgestephanis/drobo-5n](https://github.com/georgestephanis/drobo-5n)** (archived snapshot included right inside [`george-debian-drobo-5n/`](./george-debian-drobo-5n/README.md); please check the upstream GitHub repo for the latest updates!).

---

## 1. How the Mainline Boot Chain Works

Because stock U-Boot `2009.08` only supports ATAGs (no Device Tree), has an 8 MB gzip unpack limit, leaves internal SoC registers at `0xD0000000`, and hangs on any RAM write below `16 MB`, `george-debian-drobo-5n` uses a clean trampoline chain:

1. **Disable Dual-OS Override:** Set `amp_enable=no` in U-Boot (either via UART0 `JP3` or headlessly via `ENVY.bin` on the internal FAT16 eUSB stick).
2. **Kernel Packaging (`kit/mkdrobokernel` + `kit/make-boot-files.py`):**
   - Extracts raw uncompressed `Image` from Debian 13 (`trixie`, `armhf` `armmp-lpae`) `vmlinuz`.
   - Prepends the custom ARM assembly trampoline **`kit/stub.bin`** (built from `kit/stub.S`, patching image length at `"DRBOLEN0"`).
   - Splits the payload into **five 7 MiB (`0x700000`) gzip `standalone` uImages** (`autostart=no`) to stay under U-Boot's 8 MB `inflate()` ceiling.
   - Patches `initrd` addresses (`0x04000000`) into `/chosen` of the compiled Device Tree (`drobo5n-base.dts` + `drobo5n-fixups.dtsi`), loaded at `0x03F00000`.
3. **U-Boot Execution:** Unpacks the 5 uImage chunks via `bootm` to `0x08000000+`, executes **`usb stop`**, then **`go 0x08000000`**.
4. **Trampoline (`kit/stub.S`):**
   - Logs CPU/CP15/L2 state on UART0 (`0xD0012000`), disables IRQ/FIQ, flushes L1 D-cache, cleans & disables Aurora L2 (`0xD0008100`/`0xD00087FC`), disables MMU/caches, invalidates TLB/I-cache.
   - Asserts reset on **CPUs 1–3** (`0xD0020808/10/18 = 1`) so secondary cores aren't executing in overwritten memory.
   - Halts all 3 EHCI USB controllers (`0xD0050140/51140/52140`), copies `Image` to **`0x01208000`** (safely above the `<16 MB` hang region!), flushes I-cache, and jumps to Linux (`r0=0, r1=~0, r2=0x03F00000`).

---

## 2. Included Hardware Services (`kit/`)

- **Staggered Drive-Bay Power (`drobo-bays.sh` + `drobo-bays.service`):** Uses `libgpiod` against `TWSI1 0x23` PCA9555 (`bayN-detect`, `bayN-power`) to spin up populated bays sequentially with a **4-second stagger** (`GAP=4`) so PSU inrush stays safe.
- **PMU Fan Daemon (`drobo-fand.sh` + `drobo-fan.service` + `drobo-pmu.sh`):** Serializes UART2 (`/dev/ttyS2`, 38400 8N1) access with `flock` and refreshes `FTnn` **every 30 seconds** (countering the PMU's 1-minute auto-decay), ramping linearly from floor `16` up to `31` based on SoC (`50–75 °C`) and disk (`35–50 °C`) temperatures.
- **DTB Hardware Fixups (`drobo5n-fixups.dtsi`):** Keeps internal regs at `0xD0000000`, exposes only populated PCIe `pcie@8,0` and `pcie@9,0` (2 × Marvell 88SE9122), blacklists broken CESA crypto, defines `TWSI1` `0x20`/`0x23` GPIO expanders, and hogs SoC GPIO 66 high for mSATA power.

---

## 3. Phase 5 Goals — Completing 100% Hardware Support ("North Star")

> **✅ NEW — [OpenDrobo Enhanced Mainline Debian 13 Kit (`opendrobo-debian-kit/`)](./opendrobo-debian-kit/README.md) & [`emulation/drobo-service/`](../../../emulation/drobo-service/README.md):**
> Our local snapshot of [`george-debian-drobo-5n/`](./george-debian-drobo-5n/README.md) is synced to upstream commit **`a64cdd2`** (mSATA `79s` boot, pinhole rescue boot, live front-panel LEDs, `K`/`S` power button, and `drobo-webui v0.4.3`), and our companion **[`opendrobo-debian-kit/`](./opendrobo-debian-kit/README.md)** solves every remaining pain point:
> - **100% Solderless `ENVY.bin` Setup ([`generate_solderless_envy.py`](./opendrobo-debian-kit/generate_solderless_envy.py)):** Zero `J2` UART soldering + early `pmu K` right inside U-Boot + `--msata-boot` + `--rescue-button` + 1-file `--restore-stock`!
> - **Front-Panel LED Brightness & Night Mode ([`drobo-brightness.sh`](./opendrobo-debian-kit/drobo-brightness.sh)):** Drives the MSP430 PMU master PWM rail (`LT00`–`LT31`) over `/dev/ttyS2`!
> - **Drobo 5N2 (`Baymax 1.0`) Dual-GbE Overlay ([`drobo5n2-fixups.dtsi`](./opendrobo-debian-kit/drobo5n2-fixups.dtsi)):** Enables both live-verified Gigabit ports (`eth0` PHY 0 + `eth1` PHY 1)!
> - **Immortal PMU (`v124`) Pre-Check + Strictly-RO Legacy BeyondRAID + Official/OpenDrobo Dashboard LAN Protocol ([`emulation/drobo-service/`](../../../emulation/drobo-service/README.md)):**
> ```bash
> sudo bash emulation/drobo-service/systemd/install_debian_drobo5n.sh 5n
> ```
> *(Includes live-verified active-HIGH LED polarity, `K` `pmuCpuAwake` boot handshake, `GPIO 32` AC power-fail detection, `U13`/`U15` `[3, 2, 1, 0, 4]` bay bit order, and 30s PMU fan keepalive!)*

What `george-debian-drobo-5n` left unfinished — and what we have now **completely reverse-engineered from unstripped `vxWorks` & `runesa.vxe`** (full register/GPIO tables and Linux `i2cset` commands in **[`../leds-and-i2c.md`](../leds-and-i2c.md)** and **[`../pmu-msp430-protocol.md`](../pmu-msp430-protocol.md)**):

1. **Front-Panel LED Control (Project "North Star") — ✅ Live-Verified on Real 5N Silicon:**
   - **5 Drive Bay LEDs (`TWSI1 0x20`, Backplane `U13`):** **Active-HIGH (`1 = ON`)**, even bit (`line A`) = Green, odd bit (`line B`) = Red (`0 = Off`, `1 = Green`, `2 = Red`, `3 = Yellow`), slot order `(3, 2, 1, 0, 4)`.
   - **10 Blue Capacity-Gauge LEDs (`TWSI0 0x21`):** PCA9555 driving all 10 blue LEDs (**active-HIGH**) via `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`.
   - **Power & Activity LEDs:** Active-HIGH SoC `GPIO 28` (Power **Red**), `GPIO 35` (Power **Green**), and `GPIO 26` (Activity LED), with master brightness PWM via PMU `LT00`–`LT31` (`25` default; [`drobo-brightness.sh`](./opendrobo-debian-kit/drobo-brightness.sh)).
2. **Power Button, AC-Fail Battery Shutdown & Real Hardware Power-Off — ✅ Live-Verified on Real 5N Silicon:**
   - Send **`K\n`** (`pmuCpuAwake`) to `/dev/ttyS2` at boot (via U-Boot `pmu K`, [`initramfs-pmu-awake`](./opendrobo-debian-kit/initramfs-pmu-awake), or `opendrobo-legacy.service`) → monitor **`GPIO 40`** (`PMU PowerDownReq`, active-HIGH) & **`GPIO 32`** (`PMU Panic`, active-LOW on AC power loss) → run clean `systemctl poweroff` → cut bay power (`i2c-1 0x23` P0 = `0x00`) → send **`S\n`** on `/dev/ttyS2` (`38400 8N1`).
3. **mSATA & I²C Chips — ✅ Solved:**
   - `TWSI0 0x21` = 10 Blue Capacity LEDs; `TWSI0 0x50` = 8 KiB Boot SEEPROM (read-only!); `TWSI0 0x6E` = IDT/ICS SMBus reference clock generator (leave untouched); mSATA verified booting Debian 13 in ~79 s (`GPIO 66` power, `GPIO 56` detect).
4. **Drobo 5N2 ("Baymax 1.0") Support — ✅ Dual-GbE DTB Overlay Ready ([`drobo5n2-fixups.dtsi`](./opendrobo-debian-kit/drobo5n2-fixups.dtsi)):**
   - Enables both live-verified Gigabit ports (`ethernet@70000` `PHY 0` + `ethernet@74000` `PHY 1`) on `MV88F7846 Rev 2` (`1.6 GHz / L2 800 MHz`).
5. **Stock Kernel Module Reference (`droboports/kernel-drobo5n`):**
   - For building out-of-tree kernel modules targeting the stock `3.2.x` AMP kernel (rather than mainline Debian 13), [`github.com/droboports/kernel-drobo5n`](https://github.com/droboports/kernel-drobo5n) archives official stock Drobo 5N `3.2.27` kernel configs (`3.1.1`–`3.3.0`) and documents the required ARM long-call flag: `make modules ARCH=arm CROSS_COMPILE=${HOST}- CFLAGS_MODULE="-DMODULE -mlong-calls"`.
