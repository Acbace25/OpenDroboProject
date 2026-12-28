# How the DroboShare ("Sled") Actually Works

> **Important Distinction:** **DroboShare does NOT run BeyondRAID and does NOT have VxWorks or an MSP430 PMU!** It is a pure single-OS embedded Linux network bridge that sits underneath a USB 2.0 Drobo DAS (Gen1/Gen2 — or any USB Drobo via our Universal DAS patch!) and shares that Drobo's USB drive over Gigabit Ethernet.
>
> **Need to recover files from the USB Drobo attached to a dead DroboShare?** Simply unplug the Drobo's USB cable from the DroboShare and plug it into a PC — or if the Drobo itself died, follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md)!

---

## 1. Single-OS Embedded Linux Bridge (Zero VxWorks, Zero PMU Battery!)

```mermaid
flowchart LR
    NET["LAN Clients & OpenDrobo Web Dash\n(SMB/CIFS, SSH, Binary DRINETTM v1)"] <-- "1 GbE" --> SOC
    subgraph SOC["Marvell Orion-2 88F5182-A2 (500 MHz ARMv5TE, 128 MiB DDR, 16 MiB NOR)"]
        LX["Embedded Linux 2.6.12.6-arm1 (NO VxWorks!)\n• Paragon ufsd.ko (Native R/W NTFS & HFS+!)\n• Samba smbd/nmbd + damd (DroboApps)\n• /usr/sbin/sledd (UDP 5002 / TCP 5000-5001)\n• Zero MSP430 PMU / Zero 18650 Battery!"]
    end
    SOC <-- "USB 2.0 Host\n(PID 19b9:4d10 stock;\n19b9:* with Universal DAS!)" --> DAS["Attached USB Drobo DAS\n(Runs BeyondRAID inside the Drobo itself!)"]
```

### How Data & Control Flow Through a DroboShare
1. **Boot (`U-Boot 1.1.1`/`1.1.4` → `Linux 2.6.12.6-arm1`):** Boots directly out of the `16 MiB` Spansion `S29GL128P` parallel CFI NOR flash (`U14`) into **`128 MiB` (`2 × 64 MiB` `U11`+`U12`) DDR-400 SDRAM**, talking Ethernet through a **Marvell `88E1118-NNC1` GbE PHY (`U17`)**. Only a standard `BT1` `CR2032` 3 V coin cell + **NXP `PCF8563T`** (`U15`) exists for the RTC — **100% immune to MSP430 brownout bricking!**
2. **USB Drobo Discovery (`sledd`):** When you plug a USB Drobo into DroboShare, `/usr/sbin/sledd` (`PNPManager::buildESAID @ 0x56410`) checks the USB Vendor/Product ID (stock locks it strictly to **`19b9:4d10`** — Gen1/Gen2 only — even though Linux `2.6.12.6-arm1` has `CONFIG_LBD=y` and `CONFIG_EFI_PARTITION=y`!). Our 4-byte ARM32 `NOP` at `0x4E410` in [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) unlocks ALL `19b9:*` Drobo USB DAS units!
3. **Filesystem Mounting (`ufsd.ko`):** DroboShare loads proprietary **Paragon `ufsd.ko`** to mount the USB Drobo's `NTFS`, `HFS+`, `ext3`, or `FAT32` volume read/write and exports it over LAN via Samba (`smbd`).
4. **Why Modern Official Drobo Dashboard Can't See It:** DroboShare speaks legacy **binary `DRINETTM` v1** (`UDP 5002` `flags=0x03` + `TCP 5000` `0x1D73` B `ESAINFO` + `TCP 5001` binary commands). Data Robotics deleted `NetESAManager` between Official Dashboard `1.8.4` and `2.5.3`! Our [**OpenDrobo Web Dashboard**](../../dashboard/web/README.md) and [`tools/droboshare_client.py`](../../tools/droboshare_client.py) restore full modern detection, telemetry, and 1-click `.tds` OTA flashing!

---

## 2. Optional Physical Bench Checklist (What's Left on Acbace25's 2 Units)

Static RE, PCB teardown photos ([`hardware-teardown.md`](hardware-teardown.md)), live `.tds` OTA flashing, emulation (`--preset droboshare-sled`), and custom `.tds` builds are **100% done**. Only two quick, low-risk physical checks remain on Unit #1 (keep Unit #2 stock!):
1. **Live Universal DAS Test (Zero Soldering!):** Flash [`DS-ODP-CF-SSH+UNIVERSAL_DAS.tds`](custom-firmware/DS-ODP-CF-SSH+UNIVERSAL_DAS/README.md) via OpenDrobo Web Dashboard, plug your **Drobo 5D** into DroboShare's USB 2.0 port, and verify whether `sledd` + `ufsd.ko` mounts the 5D's NTFS volume over SMB!
2. **Full `16 MiB` NOR Backup Over SSH (Zero Soldering!):** Once SSH is up (`ssh -o KexAlgorithms=+diffie-hellman-group1-sha1 root@<IP>`), dump `/dev/mtd0..` via `dd` (and optionally capture `CON5` 3.3 V UART0 boot log if you want U-Boot `1.1.1`/`1.1.4` archived).
