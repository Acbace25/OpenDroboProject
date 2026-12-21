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

> **✅ READY TO INSTALL — [`emulation/drobo-service/`](../../../emulation/drobo-service/README.md) (`systemd` Turnkey Installer Included!):**
> You can now install our standalone **Classic / Legacy Drobo Hardware & BeyondRAID Service** directly onto `george-debian-drobo-5n` with one command:
> ```bash
> sudo bash emulation/drobo-service/systemd/install_debian_drobo5n.sh 5n
> ```
> It drives the real `PCA9555` 5-bay & 10-blue capacity LEDs, staggers drive-bay power (`TWSI1 0x23`), refreshes PMU fan speed `FT16`–`FT31` every 30s on `/dev/ttyS2`, monitors `GPIO 40` power button for clean bay unpower + `S\n` power-off, mounts Legacy BeyondRAID packs strictly read-only, and responds natively to Official & OpenDrobo Dashboards!

What `george-debian-drobo-5n` left unfinished — and what we have now **completely reverse-engineered from unstripped `vxWorks` & `runesa.vxe`** (full register/GPIO tables and Linux `i2cset` commands in **[`../leds-and-i2c.md`](../leds-and-i2c.md)** and **[`../pmu-msp430-protocol.md`](../pmu-msp430-protocol.md)**):

1. **Front-Panel LED Control (Project "North Star") — ✅ Reverse-Engineered (Ready for Live Debian 13 Testing):**
   - **5 Drive Bay LEDs (`TWSI1 0x20`):** Active-LOW (`0 = ON`), even bit = Green_n, odd bit = Red_n (`0 = Yellow`, `1 = Red`, `2 = Green`, `3 = Off`).
   - **10 Blue Capacity-Gauge LEDs (`TWSI0 0x21`):** Mystery `0x21` chip **SOLVED** — it is a PCA9555 driving all 10 blue LEDs (**active-HIGH**) via `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`!
   - **Power & Activity LEDs:** SoC `GPIO 28` (Power Green_n), `GPIO 35` (Power Red_n), and `GPIO 26` (Activity LED_n) — all active-LOW, with master brightness PWM via PMU `LT00`–`LT31` (`25` default).
2. **Power Button & Real Hardware Power-Off — ✅ Reverse-Engineered (Ready for Live Debian 13 Testing):**
   - Monitor SoC **`GPIO 40`** (`PMU PowerDownReq`, active-HIGH) → run clean `systemctl poweroff` → power down drive bays (`i2c-1 0x23` P0 = `0x00`) → send **`S\n`** on `/dev/ttyS2` (`38400 8N1`, `pmuShutdownNow` expecting `'s'`) to cut chassis power cleanly!
3. **mSATA Verification & I²C Chips:**
   - `TWSI0 0x21` = **Solved** (10 Blue Capacity LEDs); `TWSI0 0x50` = **Solved** (8 KiB 2-byte-addressed AT24C64 SEEPROM); `TWSI0 0x6E` = unreferenced by `vxWorks` (not needed for LEDs/storage/power).
   - mSATA Present Detect = SoC `GPIO 56` (active-LOW); Power Enable = SoC `GPIO 66` (active-HIGH). Next: verify `sata_mv` port 1 with a real mSATA SSD under Debian 13.
4. **Drobo 5N2 ("Baymax 1.0") Exploration:**
   - Live 5N2 DOM dump confirmed `MV88F7846 Rev 2` clocked at **1.6 GHz / L2 800 MHz** (vs. 5N's 1.2 GHz), `60 MiB` `LXFS` rootfs, and dual-GbE bridging ([`../dom/README.md`](../dom/README.md#6-drobo-5n2-baymax-10-internal-eusb-dom-deltas-vs-5n)) — strong candidate for extending `george-debian-drobo-5n` via a 5N2 DTB overlay.
5. **Stock Kernel Module Reference (`droboports/kernel-drobo5n`):**
   - For building out-of-tree kernel modules targeting the stock `3.2.x` AMP kernel (rather than mainline Debian 13), [`github.com/droboports/kernel-drobo5n`](https://github.com/droboports/kernel-drobo5n) archives official stock Drobo 5N `3.2.27` kernel configs (`3.1.1`–`3.3.0`) and documents the required ARM long-call flag: `make modules ARCH=arm CROSS_COMPILE=${HOST}- CFLAGS_MODULE="-DMODULE -mlong-calls"`.
