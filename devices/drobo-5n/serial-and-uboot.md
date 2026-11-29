# Drobo 5N Serial Console & U-Boot Guide

Verified hardware-debugging and bootloader guide, synthesized from [`custom-linux/george-debian-drobo-5n/research/consoles-and-u-boot.md`](custom-linux/george-debian-drobo-5n/research/consoles-and-u-boot.md), community U-Boot bring-up notes (including Daniel Parnell's posts), and [`logs/Serial_LOG3.txt`](logs/Serial_LOG3.txt).

---

## 1. Serial Console Wiring (`JP3` & `JP2`)

Use a **3.3 V TTL** USB-to-UART adapter (never 5 V!). Settings: **115200 baud, 8N1, no flow control**.

| Header | UART | Console Role | Pinout / Requirements |
|---|---|---|---|
| **`JP3`** (front 4-pin header) | **UART0** (`0xD0012000`) | BootROM, **U-Boot**, **VxWorks** (`[vxWorks *]#`), and mainline Linux (`ttyS0`) | **Pin 2** = Board RX (connect adapter TX), **Pin 3** = Board TX (connect adapter RX), **Pin 4** = GND. **CRITICAL: Jumper `J3` MUST be seated or board RX is silently dropped!** |
| **`JP2`** (rear unpopulated 4-pin footprint) | **UART1** (`0xD0012100`) | Stock **Linux 3.2.96** console (`shockwave:/ #` passwordless root shell) | Solder header or use pogo pins if debugging stock Linux side. |

### U-Boot Serial Input Pacing Quirk
The Armada XP U-Boot (`2009.08`, Marvell `2.3.4`, `shockwave-uboot-2.18`) has only a **16-byte UART RX FIFO** without hardware flow control. Pasting long command lines at full speed drops characters — pace terminal paste at **~10–20 ms per character** (or use `ENVY.bin` below!).

---

## 2. Headless U-Boot Environment Updates via `ENVY.bin`

Before autoboot, Drobo U-Boot runs:
```text
usb start; fatload usb 0 2000000 ENVY.bin
```
(controlled by env var `vxEnvUpdateFile`).

If `ENVY.bin` exists in the root of the internal FAT16 eUSB stick, U-Boot parses plain-text `set NAME VALUE` lines and **automatically saves any changed environment variables to SPI flash**! This lets you configure U-Boot cleanly from a PC by editing the eUSB stick without needing to type over serial.

---

## 3. Critical U-Boot Behaviors & Brick Traps

> **WARNING — AVOID THESE KNOWN U-BOOT TRAPS**
>
> 1. **NEVER run `flinfo`:** Triggers a data abort at `0xDD000000` probing a nonexistent NOR flash bank and immediately powers off the Drobo.
> 2. **NEVER run `tdsetup`:** Wipes factory U-Boot configuration and can brick the unit.
> 3. **Be wary of `tdflashimg` (observed on Drobo FS):** Even when requesting flash bank `1`, `tdflashimg` has been observed overwriting bank `2` as well, removing your A/B rollback safety net.
> 4. **Dual-OS watchdog freeze:** If you break into only the Linux console/U-Boot while VxWorks continues booting, VxWorks will detect the Linux side missing and freeze/reset the board after ~30 seconds. Always break U-Boot on UART0 (`JP3`) first!

### Useful Verified U-Boot Facts
- **Disabling stock dual-OS boot:** While `amp_enable=yes`, U-Boot automatically overwrites `bootcmd=amp_boot` on every boot. You **must** set `amp_enable=no` (`setenv amp_enable no; saveenv`) to persist a custom `bootcmd`.
- **Debug password:** `td_debug` password is `qwer`.
- **Filesystem commands:** Stock U-Boot supports `fatload` (read-only, no `fatwrite`) and `ext2load` (no `ext4`), ATAGs only (no FDT `bootm` support), and enforces an **8 MB gzip decompression limit** (`inflate() returned -5`).
- **Expected harmless boot warning:** `## Unknown FLASH on Bank 1 - Size = 0x00000000 = 0 MB` is normal (confirmed by Douglas, ex-Drobo Engineering Lead).
- **Changing serial number / model byte:** Requires `saveenv` **plus** `updateFlashToken` (only touch if intentionally re-identifying a board; always back up SPI flash & env first!).
