# Drobo B800fs / ProFS ("Fugitoid") — Dual-CPU Serial Consoles (`J2`/`J3`), U-Boot `1.1.4`, `VxWorks 6.3` & Full `64 MiB` CFI NOR Map

Live hardware reverse-engineering dossier captured on **Acbace25's Drobo B800fs (`DroboPro MB V3.1`, `FW 2.1.8`)** on `2026-12-26` — proving **both interactive dual-CPU UART consoles**, **U-Boot `1.1.4` (`DRI v0.55`)**, **`VxWorks 6.3` (`WIND 2.9`) `tShell0`**, **all 512 sectors (`64 MiB`) of the Spansion `S29GL512P11TFI01` CFI NOR flash**, and a **296-byte zero-teardown full-NOR backup method**!

> [!TIP]
> **ZERO-TEARDOWN FULL `64 MiB` NOR BACKUP AVAILABLE!**
> You do **NOT** even need to open the chassis or wire UART just to back up the entire `64 MiB` Spansion CFI NOR flash (including U-Boot `1.1.4`, U-Boot env, `0xBEEFCAFE` factory tokens, Bank #1, Bank #2, `TFFS`, and `/var`)! Follow [`access/README.md`](access/README.md) (PR #13 by `@iGino`) to get root SSH, then run [`tools/b800fs_dump_nor.py`](../../tools/b800fs_dump_nor.py) — strictly read-only (`O_RDONLY` + `mmap2(PROT_READ)` on `/dev/mem`), zero flash writes, zero reboot!

---

## 1. Physically Verified Debug Header Pinouts (`DroboPro MB V3.1`)

All three headers below were continuity-verified cold against silicon and live-verified on a running B800fs (`115200 8N1`, `3.3 V` logic strictly — **NEVER use 5 V!**):

### A. Dual 3.3 V UART Headers (`J3` & `J2` — Beside `J15`/`J16` & Black Foam Pad)

Looking at the top of `DroboPro MB V3.1` with the gold backplane edge fingers pointing down and `J3` on the left / `J2` on the right (counting **Pins `1` → `4` left-to-right**, starting at the decoupling caps `C19` / `C18`):

| Header | Pin 1 *(Left, beside `C19`/`C18`)* | Pin 2 | Pin 3 | Pin 4 *(Right)* | Live Console Role (`115200 8N1`) |
|---|---|---|---|---|---|
| **`J3`** *(Left)* | `+3.3 V` *(**LEAVE UNPLUGGED!**)* | **B800fs `RX`** | **B800fs `TX`** | **`GND`** | **CPU 1 (`UART1 @ 0xF1012100`, `ttyS0`):** U-Boot `1.1.4` (`Marvell>>`) + **Linux `2.6.22.18` passwordless root shell (`#`)!** |
| **`J2`** *(Right)* | `+3.3 V` *(**LEAVE UNPLUGGED!**)* | **B800fs `RX`** | **B800fs `TX`** | **`GND`** | **CPU 0 (`UART0 @ 0xF1012000`):** U-Boot `1.1.4` + **`VxWorks 6.3` (`WIND 2.9`) + live interactive `tShell0` (`->`)!** |

- **Step-by-Step USB-to-TTL Connection (3 Wires Only!):**
  1. **NEVER connect Pin 1 (`+3.3 V`)** or your USB-TTL adapter's red `+5 V` wire! Leave both completely unplugged/insulated.
  2. Connect **Adapter `GND` (Black)** → Header **Pin 4 (`GND`)**.
  3. Connect **Adapter `RXD` (White)** → Header **Pin 3 (`B800fs TX`)** *(cross-over: B800fs TX feeds adapter RX)*.
  4. Connect **Adapter `TXD` (Green)** → Header **Pin 2 (`B800fs RX`)** *(cross-over: adapter TX feeds B800fs RX)*.
  5. Open PuTTY / `screen` / `minicom` at **`115200` baud, `8N1`, Flow Control = `None`** *before* flipping the rear mains rocker ON. (If the screen stays blank, swap Pins 2 and 3 — safe because both are 3.3 V UART signals.)
- **Safe Closed-Chassis Routing Tip:** The B800fs rear panel reuses the DroboPro metal shell and has **two unused FireWire 800 / USB knockouts** beside the RJ45 jacks. Female-to-female Dupont jumper leads routed neatly through those knockouts (leaving Pin 1 `+3.3 V` disconnected!) give permanent safe access to both UARTs with the high-voltage `FSP180-1H01` PSU completely enclosed!
- **Watchdog Note When Pausing U-Boot on `J3`:** CPU 0 boots independently and runs a hardware watchdog — if you hold CPU 1 at `Marvell>>` for too long while CPU 0 continues booting `VxWorks`, CPU 0 will eventually reset the SoC. Interrupting `J3` briefly to run `printenv` / `tdlayout` / `tdinfo` / `flinfo` works cleanly.

### B. `J13` (`U47` `TI MSP430F2132` Spy-Bi-Wire Header — Front Edge Beside `MT4`)

Continuity-verified directly to **`U47` (`TI MSP430F2132`, 28-pin TSSOP)** (counting **Pins `1` → `4` left-to-right** starting beside `MT4`):

| `J13` Pin | Direct Continuity on `U47` (`MSP430F2132`) | Signal | Measured Cold Ohms (Unplugged) & Live Bench Finding |
|---:|---|---|---|
| **Pin 1** *(left, by `MT4`)* | **Pin 4** (`DVSS`) + Chassis GND | **`GND`** | `0 Ω` to chassis ground |
| **Pin 2** | **Pin 7** (`RST / NMI / SBWTDIO`) | **`SBWTDIO`** | `716 Ω` to Pin 4 (`VCC`); `~2.98 V` when powered on |
| **Pin 3** | **Pin 1** (`TEST / SBWTCK`) | **`SBWTCK`** | `493 Ω` to Pin 1 (`GND`) |
| **Pin 4** *(right)* | **Pin 2** (`DVCC`) | **`VCC`** | `0.00 V` when rear mains rocker is OFF; **`2.972 V`** when powered ON |

> [!NOTE]
> **Why Plug-In `TI MSP-FET430UIF` Returns `err=5 (Unknown device)` on `J13`:**
> Unlike the Armada XP `5N`/`5N2`/`5D` boards (which provide a removable 2-pin Blue Isolation Jumper on `RST`), `DroboPro MB V3.1` hard-loads `J13` (`716 Ω` on `RST/SBWTDIO`, `493 Ω` on `TEST/SBWTCK`, plus `C485`/`U39`). Pulling `J13` Pin 2 low cleanly resets `U47` (powering off the B800fs main rails until released!), proving `RST` reaches `U47`, **but** the low-impedance board loading flattens fast `350 kHz` Spy-Bi-Wire edges (`err=5`). Do **not** desolder 0402 parts on a working B800fs — the complete `MSP430F2132` firmware (`1.009.00192`, `0xE000..0xF3F3`) is already embedded inside `Fugitoid.release.bin` (see Section 5 below!).

---

## 2. Live-Verified Dual-CPU AMP Architecture (`MV78200`)

Captured verbatim from `J3` (CPU 1) and `J2` (CPU 0) on `FW 2.1.8`:

- **SoC:** Marvell Discovery Innovation **`MV78200`** (`DB-MV78200-A-BP LE`), **CPU @ `1200 MHz`**, **L2 @ `600 MHz`**, **SysClk = `400 MHz`**, **TClk = `200 MHz`**, **`512 MiB` DDR2-800** (`64-bit`, CAS `5`, `0x00000000`–`0x1FFFFFFF`).
- **U-Boot:** `U-Boot 1.1.4 (May 22 2013 - 16:46:17) Marvell version: 3.3.5 - (DroboNAS Dual CPU) DRI version: 0.55` (`arch_number = 0x210`).
- **Hardware Resource Split (`cpu_res`):**
  - **CPU 0 (`VxWorks 6.3`, `KERNEL: WIND 2.9`, `BSP 2.0/2.3.1`, `ARMv5TE`, `7,108` symbols, `128 MiB` DRAM slice + `/romfs/runesa.vxe`):** Owns `eth2, eth3, pcie0, pcie1, sata, nand, spi, usb0, usb1, usb2, tdm` — drives both **Marvell `88SX7042`** PCIe SATA-II controllers (`PEX3 Link X1` & `PEX7 Link X1` = 8 native SATA bays!), `U47` PMU, I²C LEDs, and the BeyondRAID storage engine!
  - **CPU 1 (`Linux 2.6.22.18`, `188,800 KiB` slice):** Owns `eth0, eth1, nor, xor` — drives both rear Gigabit Ethernet ports (`Marvell 88E1121R`, `bonding v3.1.3`), the `64 MiB` Spansion CFI NOR flash, `dri_dnas v0.1.0 [20090720]` (presenting `DROBO DroboPro 1.00` as `/dev/sda`), Samba, Netatalk AFP, DroboSync, DroboApps, and `nasd-fugi`.
- **Inter-Core Shared Memory Map (`shared_mem.ko`):**
  - `SHJ1` (`phys 0x1BBFF000`, `64 MiB`), `HLRC` (`phys 0x159FF000`, `96 MiB`), `SGLD` (`phys 0x154FF000`, `1 MiB`), `SHLX` (`phys 0x157FF000`, `2 MiB`), `SHVX` (`phys 0x155FF000`, `2 MiB`), and **`SHMQ` (`phys 0x1B9FF000`, `2 MiB`)**.

---

## 3. Complete `64 MiB` Spansion `S29GL512P11TFI01` CFI NOR Flash Map (Bit-Verified!)

Verified directly from **`tdlayout`**, **`tdinfo`**, **`flinfo`**, and a bit-perfect **`67,108,864`-byte** full NOR dump (`LXKI` and `VXIM` in Bank #1 matched official `FW 2.1.8` `release.Fugitoid.tdf` with **0 byte differences**!):

| File Offset (`64 MiB`) | Physical Address (`DEV_BOOCS`) | Sectors (`128 KiB`) | Size | Verified Contents & Format |
|---|---|---:|---:|---|
| `0x0000000` | `0xF8000000` | `0` | `128 KiB` | Unused (`0xFF`) |
| `0x0020000` | `0xF8020000` | `1` | `128 KiB` | **`Header 1`** — `556 B` **`TDIH v5`** header for Bank #1 (`Fugitoid`, `FW 2.1.8`, `v38.78171.0`, `seq=2`) |
| `0x0040000` | `0xF8040000` | `2` | `128 KiB` | **`Header 2`** — `556 B` **`TDIH v5`** header for Bank #2 (`Fugitoid`, `v32.64324.0`, `seq=1`) |
| `0x0060000` | `0xF8060000` | `3` | `128 KiB` | **`BootCount 1`** — 4-byte Bank #1 boot-failure counter (`driClearBootCountEarly` clears to `0x00000000`) |
| `0x0080000` | `0xF8080000` | `4` | `128 KiB` | **`BootCount 2`** — 4-byte Bank #2 boot-failure counter |
| `0x00A0000` | `0xF80A0000` | `5` | `128 KiB` | **`UBootLayout` (`64 B`)** — Magic **`"TDUB"` (`0x54445542`)**, version `0x37` (`DRI v0.55`), big-endian flash map table |
| `0x00C0000` | `0xF80C0000` | `6` | `128 KiB` | **`Board Info` (`86 B`)** — Magic **`0xBEEFCAFE`** (`LE`), `count=3` factory TLV tokens: `id=0x1` Serial (`TDB...`), `id=0x2` `eth1`/iSCSI MAC, `id=0x3` `eth0`/VxWorks MAC! |
| `0x00E0000` | `0xF80E0000` | `7` | `128 KiB` | Unused (`0xFF`) |
| `0x0100000`–`0x1C305B2` | `0xF8100000`–`0xF9C305B2` | `8..225` | `~27.2 MiB` | **Firmware Bank #1 (Active — `FW 2.1.8`):** `LXKI` (`0x100000`, `3 MiB`, `mtd0`) · `LXFS` (`0x400000`, `21 MiB`, `mtd1`) · `VXIM` (`0x1900000`, `3.3 MiB`) |
| `0x1DC0000`–`0x38F03C9` | `0xF9DC0000`–`0xFB8F03C9` | `238..455` | `~27.2 MiB` | **Firmware Bank #2 (Inactive Backup — `v32.64324.0`):** `LXKI` (`0x1DC0000`) · `LXFS` (`0x20C0000`) · `VXIM` (`0x35C0000`) — *both banks live inside the `56 MiB` (`0x3800000`) Image Region!* |
| `0x3900000`–`0x3AFFFFF` | `0xFB900000`–`0xFBAFFFFF` | `456..471` | `2 MiB` | **`TFFS` (VxWorks TrueFFS `/RFA/`)** — stores `EVENTLOG`, `TDCrashDiag`, & `/RFA/FlashConfigData` |
| `0x3B00000`–`0x3CFFFFF` | `0xFBB00000`–`0xFBCFFFFF` | `472..487` | `2 MiB` | **Linux `/var` JFFS2 (`mtd2`)** |
| `0x3D00000`–`0x3F5FFFF` | `0xFBD00000`–`0xFBF5FFFF` | `488..506` | `2.375 MiB` | Unused (`0xFF`) |
| `0x3F60000`–`0x3F7FFFF` | `0xFBF60000`–`0xFBF7FFFF` | `507` `(RO)` | `128 KiB` | **U-Boot Environment** (`131,068 B` + IEEE CRC-32 header; hardware write-protected sector!) |
| `0x3F80000`–`0x3FFFFFF` | `0xFBF80000`–`0xFBFFFFFF` | `508..511` | `512 KiB` | **`U-Boot 1.1.4` (`DRI v0.55`) ARM Binary** (`0xFBF80000` `(RO)` vector table + code + reset vector at top of flash) |

### Key Drobo Custom U-Boot Commands (`Marvell>>`)
- `tdlayout` — Prints the `TDUB` `0x37` flash map table.
- `tdinfo` — Validates CRCs & sequence numbers of both firmware banks (`Image #1` and `Image #2`).
- `flashboot` / `netboot` — Boots active bank from flash or TFTP.
- `tdflashimg` — TFTPs a `.tdf` image and flashes Bank #1 or both banks (built-in unbrickable recovery!).

---

## 4. Zero-Teardown Full `64 MiB` NOR Backup (`tools/b800fs_dump_nor.py`)

Because stock Linux only exposes `mtd0..2` (`26 MiB`) and 32-bit BusyBox `dd` cannot seek `/dev/mem` past `2 GiB`, we built **[`tools/b800fs_dump_nor.py`](../../tools/b800fs_dump_nor.py)** — a **296-byte pure-ARMv5TE EABI helper** (`open("/dev/mem", O_RDONLY)` + `mmap2(PROT_READ)` in `1 MiB` chunks across `0xF8000000..0xFBFFFFFF`). It runs purely in `/tmp` RAM with **zero flash writes** and **zero reboot**!

### Option A — Over Serial (`J3` `#`) + Built-In `/usr/bin/nc` (Live-Verified!)
1. **On your PC:**
   ```powershell
   python tools/b800fs_dump_nor.py serve -o B800fs_full_64MB_NOR.bin
   ```
2. **On the B800fs `#` root shell** (replace `<PC_IP>` with your PC's LAN IP):
   ```sh
   nc <PC_IP> 9998 > /tmp/dump_nor
   chmod +x /tmp/dump_nor
   /tmp/dump_nor | nc <PC_IP> 9999
   ```
Transfers all **`67,108,864` bytes (`64.00 MiB`)** in ~10 seconds and automatically verifies `Header 1/2`, `TDUB`, `0xBEEFCAFE` tokens, Bank #1/#2 `uImage`s, and `U-Boot 1.1.4`!

### Option B — Zero-Teardown Over `@iGino`'s Reversible SSH ([`access/README.md`](access/README.md))
```sh
python3 tools/b800fs_dump_nor.py emit-elf -o dump_nor_b800fs
ssh drobo-b800fs 'cat > /tmp/dump_nor && chmod +x /tmp/dump_nor' < dump_nor_b800fs
ssh drobo-b800fs '/tmp/dump_nor' > B800fs_full_64MB_NOR.bin
python3 tools/b800fs_dump_nor.py verify B800fs_full_64MB_NOR.bin
```

---

## 5. Live `VxWorks 6.3` (`J2`) & `TI MSP430F2132` PMU Findings

- **Live `VxWorks 6.3` (`tShell0` `->`) Verified Symbols:**
  - **PMU Driver:** `sysPmuInit` (`0x57400`), `getPmuVersion` (`0x55510`), `getPmuVersions` (`0x55DE4`), `getPmuState` (`0x55784`), `getPmuTemps` (`0x55ABC`), `sendPmuVerCmd` (`0x56F18`), `sendPmuStateCmd` (`0x574DC`), `sendPmuTempCmd` (`0x5788C`), `sendPmuShutdown` (`0x56210`), `clearPmuCounts` (`0x55EBC`), `clearPmuFlags` (`0x56AE0`), `PMUCommsSc` (`0x65AB8`).
  - **LED / I²C Drivers:** `bspRedGrnLedI2CInit` (`0x60D38`), `bspBlueLedI2CInit` (`0x61BA8`), `mvBoardRedGrnLedTwsiAddrGet` (`0x19A00`), `mvBoardBlueLedTwsiAddrGet` (`0x19A30`), `viLedLibInit` (`0x1A5CE0`).
- **Battery-Backed PSRAM `J2` Journal Behavior (Verified Live With Battery Removed!):**
  - On boot without the aged `55-002011-01` Li-ion pack (`bat OFF`), `VxWorks 6.3` logs:
    `KERNEL BOOTUP: usrAppInit: WARN: Wiping J1/J2 because bootup with backup battery OFF` (`Wiping J1 [0xF0600000..0xF0FFFFFF]`, `Wiping J2 [0xFD10F000..0xFD50EFFF]`), cleanly re-initializes all 8 NVRAM journals (`0x4A323043`), and boots completely normally!
- **Live Silicon Proof of `Info B` Corruption & Tier 1 Immortal PMU (`devices/drobo-b800fs/pmu/README.md`):**
  - Running `-> sendPmuVerCmd`, `-> sendPmuStateCmd`, and `-> sendPmuTempCmd` live on `J2` (`VxWorks 6.3` `tShell0`) confirmed **`PMU Firmware Version 1.009.00192 [2]`** (`MVT`), all **10 thermal sensors** (`Slot 0..7` + `Ambient 0 & 1` via `2 × LM95234` @ I²C `0x18`/`0x4E`), AND caught **live `Info B (0x1080)` flash corruption** on real silicon: `Longest/Accumulated battery backup time = 7158278:49:30` (`0xFFFFFFFF × 6 s`) and **`65535 Failed cycles` (`0xFFFF`)**!
  - Pointer-table extraction from `Fugitoid.release.bin` (`VA 0x0077F61C`) recovered the authentic **338-line `MVT 1.009.00192`** S-Record ([`pmu/B800fs_PMU_v1.009.00192.srec`](pmu/B800fs_PMU_v1.009.00192.srec), `0xE000..0xF4F7`, `5,368 B`, `writeInfoB @ 0xE876`, `eraseSegment @ 0xF40C`).
  - Both stock `1.009.00192` (`2× FCTL3` unlocks on `'C'`) and our 8-byte Immortal patch (`0xE876 -> 4C43 A152 0000 3041`, **`0` `FCTL3` unlocks!**) are live-verified in our Tier 1 simulator (`python emulation/msp430_sim.py --chip f2132 --immortal`). See **[`pmu/README.md`](pmu/README.md)** for the full disassembly, UART protocol table, and why flashing modified `MSP430F2132` S-Records to silicon remains gated on dumping `Failsafe_v2` (`0xF600..0xFFFF`)!
  - **Practical Safety Advice:** Always shut down a B800fs cleanly (or protect it with an external AC UPS) rather than yanking AC power!

---

## 6. Reproducing B800fs in Tier 4 QEMU `9.2.0` (`-M drobo-mv78200`)

Our custom QEMU `9.2.0` board **`-M drobo-mv78200`** ([`emulation/qemu/hw/arm/drobo_armada_xp.c`](../../emulation/qemu/hw/arm/drobo_armada_xp.c)) models the live-verified `MV78200` hardware (`ARM926EJ-S` Feroceon `MIDR 0x41159260`, `512 MiB` DDR2, `INTER_REGS @ 0xF1000000`, `PEX0 DevID 0x782011AB`, `board_id = 0x210`, `64 MiB` Spansion `S29GL512P` NOR @ `0xF8000000`, `UART0`/`UART1`/`UART2`):

```bash
# Boot unmodified B800fs VxWorks 6.3 (Fugitoid.release.bin @ 0x00010000) through DB-MV78200-A-BP sysHwInit():
qemu-system-arm -M drobo-mv78200 -m 512M -display none -monitor none \
  -drive if=pflash,format=raw,file=B800fs_full_64MB_NOR.bin,snapshot=on \
  -device loader,file=B800fs_VXIM_decompressed.bin,addr=0x00010000,cpu-num=0,force-raw=on \
  -serial stdio -serial null -serial null
```

Live-verified output reaches `Detected board DB-MV78200-A-BP`, `TWSI init Channel 0`, `Eth unit init... Done.`, `Detected DRAM size 128MB`, `Marvell Controller initialization Done.`, and `Boot Flash baseAddr: 0xf8000000` (completing `sysHwInit()`!). Unmodified B800fs `Linux 2.6.22.18` (`LXKI`) also decompresses at `0x08008000`, passes Feroceon `MIDR 0x41159260` detection, and enables the MMU (`VA 0x8831DF28`). Full post-`sysHwInit` kernel boot on `MV78200` only requires adding a dedicated MV78200 Main IRQ controller at `+0x20200` (separate from Armada XP's `+0x20A00` MPIC).
