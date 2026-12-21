# Drobo & BeyondRAID Engineering FAQ (Real-World Deep Dives)

Answers to the most interesting — and previously undocumented — hardware, performance, and BeyondRAID behavior questions uncovered while reverse-engineering and testing real Drobo units (**5N**, **5D**, **5N2**, **5D3**, **DroboPro**).

---

## 1. Why Is the Drobo 5D (~300 MB/s) So Much Faster Than the Drobo 5N (~60–120 MB/s)?

Two compounding hardware and OS differences separate the 5D ("Bumblebee") from its near-twin 5N ("Shockwave"):

1. **Physical Wire Ceiling:** The Drobo 5N only has a **1 Gigabit Ethernet** port, which physically caps at `125 MB/s` raw line rate (~`112–118 MB/s` usable after TCP/IP + SMB headers). The Drobo 5D attaches directly over **5 Gbps USB 3.0** (`PLX Technology USB3380` PCIe target, ~400 MB/s usable) or **10 Gbps Thunderbolt**.
2. **Single-OS VxWorks vs. Dual-OS `SHMQueue` + Linux Overhead (Why the 5N Dips to 60–70 MB/s):**
   - On the **Drobo 5N**, every single read/write block traverses **five stages**:
     `SATA HDD → VxWorks 6.8 (CPU 0) → 1 MiB SHMQueue shared-memory bounce (mv_sh_mem) → Linux 3.2.96 block driver + ext4 → Samba userspace SMB daemon + TCP/IP → 1 GbE NIC`.
   - On the **Drobo 5D**, there is **NO Linux OS, NO `SHMQueue` inter-core bounce, NO ext4, and NO Samba/TCP stack**: monolithic VxWorks DMA-streams raw SCSI blocks straight over PCIe to the USB 3.0 / Thunderbolt target controller!

---

## 2. Could VxWorks on the 5N Bypass Linux Networking ("Split-Tunnel" Ethernet) to Run Faster?

Great question — we checked the unstripped 5N `vxWorks` binary (`27,921` symbols) to verify:
- **Hard ceiling first:** Even with zero software overhead, 1 GbE Ethernet can never exceed ~`118 MB/s` (still far below 5D's `300 MB/s` USB 3.0).
- **Why VxWorks can't serve SMB directly:** Although `vxWorks` has a Marvell `neta1` NIC driver compiled in, **VxWorks has NO SMB/CIFS file server and NO ext4 filesystem driver** — those live exclusively on the Linux side (`LXFS`). If VxWorks took direct ownership of `eth0`, it could only speak raw block iSCSI (like a DroboPro/B810i), not Windows/macOS SMB shares.
- **What *does* eliminate the 60–70 MB/s dips on a 5N:** Running **Mainline Debian 13 (Linux 6.12)** across all 4 Armada XP cores ([`devices/drobo-5n/custom-linux/`](../../devices/drobo-5n/custom-linux/README.md)) removes VxWorks and the 1 MiB `SHMQueue` inter-core bottleneck completely, letting modern Linux Samba 4.22 saturate 1 GbE steadily at ~`115 MB/s`!

---

## 3. Why Does the Drobo 5D Ask You to Format After a Reset When the 5N Formats Automatically?

- **Drobo 5N (NAS):** Embedded Linux owns and mounts the single internal `64 TiB` **ext4** volume itself and shares it over the network via SMB/AFP. Because the host PC never touches the raw block device, the 5N always auto-formats ext4 without asking.
- **Drobo 5D (DAS):** The 5D exposes raw thin-provisioned SCSI block LUN(s) directly to whichever computer is plugged in. Because Windows needs **NTFS**, macOS needs **HFS+/APFS**, and Linux uses **ext4**, Drobo Dashboard has to ask which filesystem and maximum thin-volume size (`2 TB / 16 TB / 64 TB`) you want!

---

## 4. Why Did Adding a 5th Drive or Toggling Dual Disk Redundancy Finish "Instantly"?

Users often expect a classic RAID-5/6 hours-long rebuild bar when adding a drive or toggling Dual Disk Redundancy (DDR), yet Drobo Dashboard frequently accepts the change almost immediately (especially on a mostly empty pack):
- **Thin Zone Allocation:** BeyondRAID only tracks **allocated 1 GiB zones**. On a pack with only ~4 GiB of user data, only a handful of data zones (`6`–`12` zones) and metadata zones (`~128` zones) actually exist on disk.
- **Lazy / Background Relayout:** Adding a new drive updates `DIS` immediately so capacity expands on the spot; existing zones keep their current layout (`Mirrored3` / `DRStripe5` / `MStripe4`) while **newly written zones** immediately use the wider layout (`HStripe5` / `DRStripe5`), and `LayoutManager` gradually relayouts older zones in the background without blocking host access! That is why our live 5N 5-bay SDR pack naturally contained a healthy mix of `HStripe5`, `DRStripe5`, `MStripe4`, and `Mirrored3` zones simultaneously! *(For the full Ghidra `12.2` C decompilation of `ZoneManager::AllocateZone`, the 24-region reserve, `RelayoutDiskFull`, and `ClusterScavenger`, see [**Allocation, Relayout & `ClusterScavenger` Internals**](allocation-relayout-and-scavenger-internals.md).)*

---

## 5. Why Do Drobo 5N and Drobo 5D Refuse Each Other's Disk Packs ("Incompatible Pack")?

Even though their `runesa.vxe` BeyondRAID C++ code is **`99.65%` identical** (`10,397 / 10,433` shared symbols) and they share the same Armada XP board & backplane:
- Every pack stamps a 32-bit `layout_version = (major << 16) | minor` in LBA 0 `DIS` (`+0x74`):
  - **`0/xx` = DAS** (`5D = 0/34`, `5C/Gen3 = 0/36`, `5D3 = 0/37`, `8D = 0/38`)
  - **`1/xx` = iSCSI SAN** (`B810i = 1/0..6`)
  - **`2/xx` = NAS** (`5N = 2/18`, `5N2 = 2/19`, `B810n = 2/13..21`)
- `DiskPackManager::understandLayout()` strictly rejects any foreign `major` family — even though `RegionManager` treats all modern layouts identically! See [**Cross-Chassis Migration Charts & Universal Recovery Study**](cross-chassis-and-migration.md) for the complete 8-model table and 3 safe ways to bypass this lock.

> **Also wondering why even 8-bay & 12-bay Drobos cap at 2 drive failures (DDR) and never added 3-drive redundancy?** See our dedicated binary-evidenced deep dive: [**Why BeyondRAID Caps at 2 Drive Failures (`why-two-drive-redundancy-limit.md`)**](why-two-drive-redundancy-limit.md)!

---

## 6. How Does Drobo's Hidden Read-Only Mode Work?

Drobo engineers built **two ways** to enable hardware-enforced Read-Only mode on a working chassis (verified inside `5N 4.2.1`, `5N2 4.3.1`, and `5D 4.2.3` `runesa.vxe`):

1. **Hidden Drobo Dashboard Hotkey (`Ctrl+Alt+Shift+R`) — Official Secret Sequence:**
   1. Safely shut down the Drobo.
   2. Eject all drives so none touch the backplane.
   3. Power the empty Drobo back on and wait for Drobo Dashboard to connect.
   4. Press **`Ctrl+Alt+Shift+R`** inside Drobo Dashboard — a popup confirms `"Read-only state updated successfully"` (toggles read-only on/off).
   5. Shut down, re-insert your disk pack, and boot read-only to copy data off safely!
2. **Direct Internal eUSB DOM Config (`/bd0/FlashConfigData` — Works Even Without Dashboard!):**
   - Put a plain-text file named `FlashConfigData` on the FAT16 internal eUSB DOM containing:
     ```text
     readonly 1
     hreadonly 1
     noscavenging 1
     nobgthreads 1
     ```
   - See [`devices/drobo-5n/dom/README.md`](../../devices/drobo-5n/dom/README.md#5-undocumented-runtime-config-override-bd0flashconfigdata) for all 32 supported keys (including `encryptdiag 0` for plaintext diagnostics!).

---

## 7. How Does BeyondRAID Handle Mixed Drive Sizes (e.g., `500 GB + 1 TB + 2 TB`)?

See the exact tier math in [**Algorithms & Math (`algorithms-and-math.md`)**](algorithms-and-math.md#1-mixed-drive-size-tiered-capacity-algebra). On our real **Drobo 5D `500 GB + 1 TB + 2 TB`** pack (`FW 4.2.3`, SDR):
- BeyondRAID placed all **`126` `Mirrored` zones strictly on the two largest drives** (`1 TB` + `2 TB`) — leaving the smallest `500 GB` drive free for 3-way **`HStripe3`** stripes (`6` zones across all 3 drives)!
- The top `931.50 GiB` of the `2 TB` drive (above the `1 TB` drive's ceiling) has no second drive to mirror against, so it stays **"Reserved for expansion"** until another large drive is inserted.

---

## 8. Why Are There Three Different Storage Layers Inside a Drobo 5N / 5D?

Owners frequently mix these up during repairs or recovery:
1. **Front 3.5" SATA Drive Bays (Bays 0–4):** Hold your **BeyondRAID user disk pack** (`DIS`, `RMMD`, `ZoneTabl`, `CAT`, user files).
2. **Underside mSATA SSD Slot (Bay 5):** Optional **Hot Data Cache** (`LD` with `disk_flags & 0x02000000`, `hard-cache=1`). Clean shutdown flushes dirty writes back to the HDDs so recovery succeeds without the SSD; unclean power loss can leave unwritten cache blocks (`BFC-rmrh`) on the SSD.
3. **Internal ~1 GB Apacer USB 2.0 Disk-on-Module (eUSB DOM, `/bd0`) + SPI/NOR Flash:** Plugged into an internal 2.0 mm header on the motherboard. Holds **the Drobo's own operating system** (`vxWorks`, `runesa.vxe`, `LxImage`, `hibHdr`, `eventLog`, `FlashConfigData`) — **NOT** user data!

---

## 9. Why Should You Clone Drives First and Never Re-Insert Failing Drives Into a Live Drobo?

1. **`ClusterScavenger`:** When files are deleted (or a filesystem appears damaged), BeyondRAID's background scavenger (`BgSched 0x0C`, waking every 10 seconds) reads host filesystem allocation bitmaps (`Abub` hot-segment tracker + `Ext2VolParser`/`NtfsVolParser`/`HfsPlusVolParser`) and permanently **unmaps/reclaims** clusters from `CAT` — making deleted-file recovery impossible once it runs. *(See [**Allocation, Relayout & `ClusterScavenger` Internals**](allocation-relayout-and-scavenger-internals.md#3-clusterscavenger-how-thin-provisioned-free-space-is-reclaimed).)*
2. **Automatic One-Way `DIS` Upgrades & Relayouts:** Inserting a pack into a newer model permanently rewrites LBA 0 `DIS` (`updateDis()`), and degraded packs immediately start intense relayout writes that can finish killing a weak drive.
3. **Golden Rule:** Clone every drive sector-by-sector read-only (`tools/dump_drobo_disks.py` on Windows or `ddrescue` on Linux), disconnect the originals, and run **`beyondraid/recovery/`** (CLI or GUI!) strictly against the `.img` copies!
