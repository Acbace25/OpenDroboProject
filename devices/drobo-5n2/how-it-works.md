# How the Drobo 5N2 ("Baymax") Actually Works

> **Need to recover files from a dead Drobo 5N2 right now?** Follow our [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md) — `5N2` uses the exact same `ext4` + BeyondRAID on-disk format as `5N`!
> **Big-picture cross-model architecture:** See [**How Drobo Hardware, Multi-OS CPUs & BeyondRAID Actually Work**](../../docs/beyondraid/how-drobo-and-beyondraid-work.md).

---

## 1. Architecture — A Faster, Dual-GbE Evolution of the Drobo 5N

The **Drobo 5N2 (`Baymax 1.0`)** uses the exact same **3-CPU / Dual-OS AMP** architecture as the Drobo 5N, upgraded for dual-Gigabit networking, faster clock speed, and `DroboDR` disaster recovery:

```mermaid
flowchart LR
    HOST["LAN Clients & DroboDR Peer\n(2x 1 GbE Bonding / Failover)"] <-- "eth0 + eth1" --> LX
    subgraph SOC["Marvell Armada XP (Quad-Core ARMv7 @ 1.6 GHz)"]
        LX["Cores 1-3: Linux 3.2.96-3\n• Dual mvneta GbE (PHY 0 & PHY 1)\n• 60 MiB JFFS2 Rootfs (2x 5N!)\n• Samba, AFP, nasd, DroboDR (rsyncd 873)"]
        SHM["SHARED_MEM Ring (0x7BFFC000)\n• dri_dnas.ko virtual SCSI (/dev/sda)\n• /bin/esa vxcmd IPC"]
        VX["Core 0: Wind River VxWorks 6.8\n• runesa.vxe (BeyondRAID RTP)\n• mvSata EDMA (5 bays + mSATA)\n• mvXor HW XOR + PCA9555 LEDs"]
        LX <--> SHM <--> VX
    end
    VX <-- "UART2 (38400 8N1)" --> PMU["3rd CPU: TI MSP430F2252 (U30)\n• 100.000% byte-identical PMU FW to 5N & 5D!\n• 18650 Battery + Power Button + PWM"]
```

### Key Hardware & Firmware Deltas vs. Drobo 5N
| Component | Drobo 5N (`Shockwave`) | Drobo 5N2 (`Baymax`) |
|---|---|---|
| **CPU Speed** | `1.2 GHz` Armada XP | **`1.6 GHz` Armada XP** |
| **Network Interfaces** | `1 × 1 GbE` (`eth0`) | **`2 × 1 GbE`** (`eth0` + `eth1` outer NIC, link aggregation/failover) |
| **Linux Rootfs (`LXFS`)** | `30 MiB` JFFS2 (`240` eraseblocks) | **`60 MiB` JFFS2** (`480` eraseblocks — double the room!) |
| **Replication** | Hidden/disabled `drobosync` | **Built-in `DroboDR`** (standard `rsync --daemon` over TCP `873`!) |
| **TI `MSP430F2252` PMU** | `PMU_Full_v307a.txt` (`U30`) | **`0 / 10,144` byte-identical `PMU_Full_v307a.txt`** (`U30` + 1×4 `SBW` + Blue Jumper!) |
| **BeyondRAID Layout Tag** | `2 / 18` (`ext4`, `64 TiB`) | **`2 / 19`** (`ext4`, `64 TiB` — identical on-disk structures, only minor tag bumped!) |

---

## 2. How BeyondRAID & Software Run on the 5N2

- **Exact Same `runesa.vxe` Engine:** Uses Mirrors (`Mirrored`/`Mirrored3`/`MStripe4`), `HStripe3/4/5`, and `DRStripe4/5` Row-Diagonal Parity (`0` `PQStripe`), plus read-only `BFC-rmrh` mSATA caching.
- **Artificial `2/18` vs `2/19` Pack Lock:** Stock 5N refuses a 5N2 (`2/19`) disk pack solely because of `DiskPackManager::understandLayout()`. Our **SuperCompatible** firmwares (`5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE*`) unlock **6/6 live-proven** cross-chassis swaps across `5N ↔ 5N2 ↔ 5D` while keeping `DIS` intact (`--preserve-dis`)!
- **Same `MSP430F2252` Brownout Brick Risk:** Both of Acbace25's dead 5N2 boards died from the exact same `0xF32C = 0x0000` + aborted `Info C` bug and were revived via [`hardware-recovery/README.md`](hardware-recovery/README.md) and permanently protected with [**Immortal PMU `v124`**](pmu/README.md).
- **Emulation & Modern Alternatives:** Test with `python emulation/virtual_drobo.py --preset 5n2-drobodr --with-web-dashboard`, live-boot in QEMU `9.2.0` (`run_tier4_qemu.py verify-custom`), or explore [`OBR1` / `OBR2`](../../beyondraid/open_beyondraid/README.md).
