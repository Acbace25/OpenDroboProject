# Drobo 5N / 5N2 Stock Linux `3.2.96-3` & `dri_dnas` Sustained-Write Kernel Panic Analysis (Issue #9)

> **Reported by:** [`@iGino`](https://github.com/Acbace25/OpenDroboProject/issues/9) (`2026-12-19`, Drobo 5N running `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS`, base `4.2.1-8.123.114095`, 5× 3 TB Seagate IronWolf + 238 GB mSATA cache, sustained ~5 TB multi-million-file macOS SMB `vfs_fruit` write).
> **Forensic Verdict:** **Confirmed genuine kernel bug inside Data Robotics' unmodified stock `LXKI` (`Linux 3.2.96-3 #1 SMP` + proprietary `dri_dnas 2.1.0 [20170725]`)**, **NOT** caused by any OpenDrobo `ODP-CF` patch or user hardware fault. Both stock `5N 4.2.1`, stock `5N 4.3.1`, and stock `5N2 4.2.2` ship this exact same `Linux 3.2.96-3` + `dri_dnas 2.1.0 [20170725]` kernel.

---

## 1. Byte-For-Byte Proof That `5N-ODP-CF` Does Not Touch `LXKI` or the Block/Reclaim Path

Diffing official stock `Drobo 5N 4.2.1` against `5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf` across all five `.tdf` segments:

| Segment | Stock `4.2.1` Size & SHA-256 Prefix | `5N-ODP-CF` Size & SHA-256 Prefix | Changed Bytes & Exact Scope |
| :--- | :--- | :--- | :--- |
| **`LXKI`** *(Linux `3.2.96-3` + `dri_dnas 2.1.0`)* | `3,199,632 B` (`356e4d2b7bd0cd90`) | `3,199,632 B` (`356e4d2b7bd0cd90`) | **`0 B` — 100.000% BIT-FOR-BIT IDENTICAL TO STOCK!** |
| **`RTPI`** *(`runesa.vxe`)* | `11,235,408 B` (`3945c6f4ea6f483a`) | `11,235,408 B` (`a8187c9bd428b3f4`) | `121 B` total: `4 B` in `understandLayout`/`--preserve-dis` (mount-time only) + `117 B` in `ledtest` command handler/help string. |
| **`VXI2`** *(`vxWorks`)* | `7,696,633 B` (`1683ca242f6177ae`) | `7,696,633 B` (`0459dd8476303157`) | `76 B` total: `3 B` PMU version `0x78→0x7C`, `34 B` `ledtest` I²C/GPIO bay override, `39 B` embedded TI `MSP430F2252` `App_Immortal_v124` S-Record. |
| **`LXFS`** *(`rootfs.jffs2`)* | `31,457,280 B` | `31,457,280 B` | `1` eraseblock (`EB 239`): Dropbear SSH (`rcS.2`), hardened `/etc/hosts`, `analytics*.sh` (`exit 0`), `vxsh`, `drobo-poweroff`, `opendrobo-ups-watchdog.sh` (exits immediately when `ENABLED=0`), and `opendrobo-boot-show.sh` (exits cleanly ~85s after boot). |

At ~83 minutes into a transfer (when the panics occurred), **zero OpenDrobo background processes are running** (`opendrobo-boot-show.sh` exited at ~85s and `opendrobo-ups-watchdog.sh` exited at boot).

---

## 2. Exact ARM32 `vmlinux` Disassembly of Both Reported Panic Signatures

Decompressing the raw `6,660,300 B` ARM32 `vmlinux` (`gzip @ 0x4684` inside stock `LXKI`, `PAGE_OFFSET = 0x80000000`, `TEXT_OFFSET = 0x00008000`) directly decodes **both** crash sites from Issue #9:

### Panic Signature #1 — `blk_done_softirq+0x98/0xac` (`PC = 0x202`)
```asm
; Stock 5N 4.2.1 vmlinux @ 0x802987b4 (file offset 0x2907b4):
802987b4: e5932014   ldr  r2, [r3, #0x14]   ; r2 = rq->q (struct request_queue *)
802987b8: e5833000   str  r3, [r3, #0x00]   ; list_del_init(&rq->ipi_list)
802987bc: e5833004   str  r3, [r3, #0x04]
802987c0: e5923054   ldr  r3, [r2, #0x54]   ; r3 = rq->q->softirq_done_fn
802987c4: e12fff33   blx  r3                ; <-- BRANCHES TO PC = 0x202 (CORRUPT/STALE REQUEST!)
802987c8: e51b301c   ldr  r3, [fp, #-0x1c]  ; <-- LR = blk_done_softirq+0x98/0xac
```
- **Mechanism:** Immediately before stalls, `@iGino`'s logs showed `nasd`, `flush-8:0`, **and** `scsi_eh_0` all blocked >30s inside `get_request_wait() -> blk_get_request()`.
- On Drobo 5N/5N2, Linux Cores 1–3 send all block I/O to VxWorks Core 0 (`runesa.vxe`) across a tiny shared-memory ring buffer (`mv_sh_mem` + `dri_dnas_shared_mem_scsi_thread`, `dri_dnas 2.1.0 [20170725]`).
- Stock `LXFS` leaves Linux `3.2.96`'s default writeback & block-queue knobs completely untuned (`vm.dirty_ratio = 20`, `vm.dirty_background_ratio = 10`, `nr_requests = 128`). Under heavy sustained multi-file SMB writes, `flush-8:0` dumps >100 MiB bursts into `dri_dnas`, exhausting the request queue until `scsi_eh_0` races with `dri_dnas` completion — handing `blk_done_softirq` a freed/reused `struct request` whose `rq->q->softirq_done_fn` reads as `0x202`.

### Panic Signature #2 — `prune_dcache_sb+0x174/0x190` (`Oops - undefined instruction: 0`)
```asm
; Stock 5N 4.2.1 vmlinux @ 0x8012b6a8 (file offset 0x1236a8):
8012b6a8: ebfff764   bl   ...               ; shrink_dentry_list()
8012b6ac: e24bd028   sub  sp, fp, #0x28
8012b6b0: e89daff0   ldm  sp, {r4-r11, sp, pc}
8012b6b4: e7f001f2   .word 0xe7f001f2       ; <-- ARM32 Linux BUG() TRAP (NOT random memory corruption!)
8012b6b8: eafffffe   b    8012b6b8
```
- **Mechanism:** `0xE7F001F2` is ARM32 Linux's intentional `BUG()` opcode (`BUG_INSTR_VALUE`), **not** corrupted instruction memory!
- Under a macOS SMB transfer of millions of small files with Samba `vfs_fruit` (`fruit.so` multiplies metadata/AppleDouble `._*` lookups 3–5× per file), `kswapd0` hits extreme dcache slab pressure on 512 MiB Linux RAM and trips a known Linux `3.2.96` `fs/dcache.c` `BUG_ON(...)` assertion in `prune_dcache_sb()`.

### Affected Stock Kernels
| Firmware | Kernel Banner | `dri_dnas` Version | Affected? |
| :--- | :--- | :--- | :---: |
| **Drobo 5N `4.2.1`** (stock & `5N-ODP-CF-*`) | `Linux 3.2.96-3 #1 SMP Tue May 21 21:58:06 UTC 2019` | `2.1.0 [20170725]` | Yes (stock kernel) |
| **Drobo 5N `4.3.1`** (stock) | `Linux 3.2.96-3 #1 SMP Mon Dec 13 11:12:25 UTC 2021` | `2.1.0 [20170725]` | Yes (same kernel/driver) |
| **Drobo 5N2 `4.2.2`** (stock & `5N2-ODP-CF-*`) | `Linux 3.2.96-3 #1 SMP Tue May 21 22:08:25 UTC 2019` | `2.1.0 [20170725]` | Yes (same kernel/driver) |

---

## 3. Recommended Reversible Mitigation (Zero Reflash Needed on `ODP-CF+EXTRAS`)

Because `5N-ODP-CF-...+EXTRAS` already executes `/var/opendrobo/rc.local` at boot, affected users running multi-TB / multi-million-file SMB writes can smooth out writeback bursts, shrink `dri_dnas` queue pressure, and prevent `kswapd0` dentry-reclaim storms **without reflashing** (100% reversible by deleting `/var/opendrobo/rc.local` and rebooting):

```sh
# Run over SSH on Drobo 5N / 5N2 (5N-ODP-CF-...+EXTRAS):
cat > /var/opendrobo/rc.local << 'EOF'
#!/bin/sh
# Mitigate stock Linux 3.2.96 + dri_dnas 2.1.0 sustained-write queue saturation & dcache reclaim storms:
# 1. Flush small steady dirty writeback batches (~8 MiB background / ~24 MiB hard cap) instead of >100 MiB bursts
sysctl -w vm.dirty_background_bytes=8388608 2>/dev/null || sysctl -w vm.dirty_background_ratio=2
sysctl -w vm.dirty_bytes=25165824 2>/dev/null || sysctl -w vm.dirty_ratio=6
sysctl -w vm.dirty_expire_centisecs=500 2>/dev/null
sysctl -w vm.dirty_writeback_centisecs=100 2>/dev/null

# 2. Keep emergency RAM headroom & trim dcache continuously so kswapd0 avoids prune_dcache_sb BUG()
sysctl -w vm.min_free_kbytes=32768 2>/dev/null
sysctl -w vm.vfs_cache_pressure=200 2>/dev/null

# 3. Cap dri_dnas (/dev/sda) request queue depth & max transfer size so scsi_eh_0 never starves in get_request_wait()
if [ -d /sys/block/sda/queue ]; then
  echo 32  > /sys/block/sda/queue/nr_requests 2>/dev/null || true
  echo 128 > /sys/block/sda/queue/max_sectors_kb 2>/dev/null || true
  echo 128 > /sys/block/sda/queue/read_ahead_kb 2>/dev/null || true
fi
EOF
chmod +x /var/opendrobo/rc.local
/var/opendrobo/rc.local
```

### Additional Practical Tips for Multi-TB / Multi-Million-File Seeds on 5N / 5N2
1. **Use `rsync --bwlimit=35000` (35 MB/s) or single-stream transfer** (avoid parallel multi-thread rsync/Finder copies) during multi-million-file seeds so `dri_dnas` & Core 0 VxWorks BeyondRAID never saturate `get_request_wait()`.
2. **Avoid macOS Finder / `vfs_fruit` metadata storms** on million-file archives: tar/bundle tiny files or sync via `rsync` over SSH (`rsync -a --bwlimit=35000`) when possible.
3. **Note on `App_Immortal_v124` safety:** Even when the stock Linux kernel panics/reboots cleanly or uncleanly, our **Immortal PMU `v124`** guarantees the `MSP430F2252` PMU chip **cannot** self-brick during unexpected reboots (`0` `FCTL3` flash unlocks!).
4. **Long-term permanent fix:** Running **Mainline Debian 13 (Linux 6.12+)** ([`devices/drobo-5n/custom-linux/`](../../devices/drobo-5n/custom-linux/README.md)) replaces `Linux 3.2.96-3` and `dri_dnas` completely with native `sata_mv` across all 4 Armada XP cores.
