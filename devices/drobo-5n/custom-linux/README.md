# Running Custom Mainline Linux (Debian 13) on the Drobo 5N

The Drobo 5N can ditch its end-of-life dual-OS stack (VxWorks 6.8 + Linux 3.2.96) entirely and boot **modern mainline Linux across all 4 ARMv7 cores** with full Gigabit Ethernet, 5 SATA bays, and fan control — thanks to the open-source **`george-debian-drobo-5n`** kit included right inside [`george-debian-drobo-5n/`](george-debian-drobo-5n/README.md).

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

## 3. Phase 4 Goals — Completing 100% Hardware Support (`firmware/custom-os/`)

What `george-debian-drobo-5n` leaves unfinished — and what we will solve using our unstripped `vxWorks` DWARF symbols & MSP430 PMU firmware:

1. **Front-Panel LED Control (Project "North Star"):**
   - Map exact `TWSI1 0x20` PCA9555 bay LED color/blink lines (green, yellow, red, alternating) + identify control of the 10 blue capacity-gauge LEDs & activity/power LEDs.
2. **Power Button & Real Hardware Power-Off:**
   - Decode VxWorks's `ISR: PMU PowerDownReq` (GPIO 40) + PMU shutdown UART2 command sequence so pressing the front power button triggers clean Linux `shutdown -h now` and actually cuts chassis power.
3. **mSATA Verification & Unknown I²C Chips:**
   - Verify `sata_mv` port 1 + GPIO 66 with a real mSATA SSD under Debian 13.
   - Identify `TWSI0` devices at `0x21` and `0x6E`.
4. **Drobo 5N2 Exploration:**
   - Compare 5N vs 5N2 internal SSD dumps (`LxImage`, `vxWorks`, `runesa.vxe`) to evaluate extending mainline Linux to the dual-GbE 5N2.
