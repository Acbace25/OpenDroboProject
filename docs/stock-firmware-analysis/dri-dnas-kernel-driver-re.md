# Drobo 5N / 5N2 / B810n Linux Kernel `dri_dnas` & `mv_sh_mem` Driver Reverse Engineering

> **Status:** Complete static & **Ghidra `12.2` C decompilation** of the stock Drobo 5N `4.2.1` Linux `3.2.96-3` kernel (`vmlinux`, `6,660,300 B`, `ARM:LE:32:v7`, base `0x80008000`, `dri_dnas 2.1.0 [20170725]`).
> **Applies To:** Drobo 5N (`4.2.1` / `4.3.x`), Drobo 5N2 (`4.2.2` / `4.3.x`), and Drobo B810n (`4.2.2` / `4.3.x`) — all three ship the exact same `dri_dnas` (`20170725`) driver compiled into `LXKI`.

---

## 1. Architecture: How Linux Talks to VxWorks Over `mv_sh_mem`

On Marvell Armada XP (`MV78460`) NAS units, **CPU Core 0 runs VxWorks 6.8 + `runesa.vxe`** (owning all SATA bays, mSATA cache, I²C LEDs, and MSP430 PMU), while **CPU Cores 1–3 run Linux `3.2.96-3`** (owning Ethernet, Samba, AFP, `nasd`, and DroboApps).

Linux has **zero direct access to the SATA drives**. Instead, `LXKI` embeds two tightly coupled proprietary kernel drivers:

1. **`shared_mem` (`mv_sh_mem=base:size`):** Maps a reserved **1 MiB physical DDR shared-memory ring** (`SHMQueue`) between Core 0 (VxWorks) and Cores 1–3 (Linux), plus a character device (`/dev/shm` / `shared_mem_open` — *"We only support two opens at a time"*) and `remap_pfn_range` mmap for `/bin/esa` and `/sbin/nasd`.
2. **`dri_dnas` (Virtual SCSI Host Bus Adapter, `dri_dnas 2.1.0 [20170725]`):** Registers a virtual Linux SCSI HBA (`dri_dnas_fake_bus`, `dri_dnas_host_0`) that presents BeyondRAID's thin-provisioned 64 TiB LUN as `/dev/sda` (`major 8, minor 0`). Every Linux ext4 block read/write turns into a `struct scsi_cmnd` queued across `mv_sh_mem` to VxWorks!

---

## 2. Complete Verified `dri_dnas` Kernel Function & Data Map (`vmlinux_5n_421.bin`)

Located via ARM32 literal-pool cross-references from `vmlinux` (`0x80008000` load base):

| Kernel Symbol / Thread | Virtual Address (`5N 4.2.1`) | Role & Internals |
|---|---:|---|
| `dri_dnas_abort` | `0x80300e08` | **Ghidra-decompiled below!** Detaches `tag->sc = NULL` and unconditionally returns `SUCCESS (0x2002)` without canceling VxWorks I/O! |
| `dri_dnas_send_resp` | `0x80300e94` | Completes a `struct scsi_cmnd` with SCSI/host status byte and invokes `sc->scsi_done(sc)` |
| `dri_dnas_queuecommand_lck` | `0x80301174` | **Ghidra-decompiled below!** Main SCSI HBA submission entry point (`kmem_cache_alloc` from `dnas_tag_cache`, appends to `req_list`, wakes request thread) |
| `dri_dnas_ioctl` | `~0x80301d00` (pool `0x80301e04`) | Handles `NASDriverIoctlThread` / `esa` pass-through control ioctls (`SG_IO` / vendor mode pages) |
| `dri_dnas_shared_mem_resource_thread` | `0x803042e4` | Manages shared-memory buffer pool credits & page allocation between Linux and VxWorks |
| `dri_dnas_shared_mem_scsi_thread` | `0x803049f8` | Polls/handles incoming VxWorks SCSI completion rings over `mv_sh_mem` and calls `dri_dnas_send_resp` |
| `dri_dnas_scsi_request_thread` | `0x803052a8` | Drains `dnas_dev->req_list` (`+0x154`) and serializes outbound SCSI CDBs + SGL physical addresses into `mv_sh_mem` |
| `dri_dnas_shared_mem_comms_thread` | `0x80306244` | Handles non-block control messages (`nasd`, `esa vxcmd`, LUN resize/hotplug events) |
| `dri_dnas_scsi_init` | `0x8060c960` | `__init` registration: creates `dnas_core_ctrl_cache`, `dnas_tag_cache`, `dnas_xfer_wq`, `dri_dnas_fake_bus`, and `dri_dnas_host_0` |

### Key `shared_mem` Module Parameters & Constraints (Verified Strings)
- Kernel command-line parameter: `mv_sh_mem=base:size` (warning if malformed: `AMP: No delimiter in shared memory string %s. use format mv_sh_mem=base:size`).
- Module parameters: `shared_mem.shared_mem_major`, `shared_mem.shared_mem_checksum_messages`.
- Character-device concurrency hard limit: `SHARED_MEM: shared_mem_open: Driver already open. We only support two opens at a time` (one handle for `nasd`, one transient handle for `/bin/esa`!).

---

## 3. Ghidra `12.2` C Decompilation of `dri_dnas_queuecommand_lck` (`0x80301174`)

Decompiling `0x80301174` reveals the exact submission hot path for every single ext4 read/write on a Drobo 5N / 5N2 / B810n:

```c
// Reconstructed from Ghidra 12.2 decompilation of vmlinux_5n_421.bin @ 0x80301174
int dri_dnas_queuecommand_lck(struct Scsi_Host *shost, struct scsi_cmnd *sc)
{
    unsigned long flags = spin_lock_irqsave(shost->host_lock);
    scsi_cmd_get_serial(shost, sc);

    struct scsi_device *sdev = sc->device;
    if (!sdev || !sdev->host || !sdev->host->hostt || !sdev->host->hostdata)
        BUG(); // software_udf(0x12) — fatal kernel panic if any pointer NULL!

    struct dnas_dev *dev = *(struct dnas_dev **)(sdev->host + 0xf8);

    // Reject commands targeting the host adapter's own SCSI ID
    if (sdev->id == sdev->host->this_id) {
        int rc = dri_dnas_send_resp(sc, 0, 0, sc->scsi_done, DID_NO_CONNECT << 16);
        spin_unlock_irqrestore(shost->host_lock, flags);
        return rc;
    }

    dev->cmd_count++; // *(dev + 0x208)
    sc->result = 0;

    // Allocate in-flight tag from dnas_tag_cache with GFP_ATOMIC (0x20)
    struct dnas_tag *tag = kmem_cache_alloc(dev->tag_cache, GFP_ATOMIC);
    if (!tag) {
        printk(KERN_ERR "%s: tag alloc failed at line %d\n", __func__, 0x8d8);
        dump_stack();
        spin_unlock_irqrestore(shost->host_lock, flags);
        return -ENOMEM; // 0xfffffff4 — causes SCSI midlayer retry storm!
    }

    spin_lock_init(&tag->lock);     // +0x14
    tag->done = sc->scsi_done;      // +0x10
    tag->sc   = sc;                 // +0x04
    do_gettimeofday(&tag->ts);      // +0x08..+0x0c
    sc->host_scribble = (void *)tag; // sc[0x22]

    // Enqueue tag onto dev->req_list (+0x154) under req_lock (+0x170)
    unsigned long rflags = spin_lock_irqsave(&dev->req_lock);
    list_add_tail(&tag->list, &dev->req_list);
    spin_unlock_irqrestore(&dev->req_lock, rflags);

    // Wake dri_dnas_scsi_request_thread if sleeping on semaphore (+0x160)
    if (dev->req_thread_waiting) {  // *(dev + 0x15c)
        dev->req_thread_waiting = 0;
        up(&dev->req_sem);          // +0x160
    }

    spin_unlock_irqrestore(shost->host_lock, flags);
    return 0;
}
```

### Critical Design Flaws Exposed by `dri_dnas_queuecommand_lck`
1. **Unbounded `GFP_ATOMIC` Slab Allocation:** `dri_dnas` allocates a new `dnas_tag_cache` object with `GFP_ATOMIC` (`0x20`) for every queued command without enforcing an explicit in-flight cap matched to the 1 MiB `mv_sh_mem` ring — relying solely on Linux's block queue `nr_requests` (stock default `128`).
2. **Hard `BUG()` Traps:** Any unexpected null pointer triggers an immediate unrecoverable `software_udf(0x12)` kernel panic.

---

## 4. Ghidra `12.2` C Decompilation of `dri_dnas_abort` (`0x80300e08`) — The Smoking Gun for Issue #9!

Decompiling `0x80300e08` exposes the **exact kernel bug** behind the `scsi_eh_0` → `blk_done_softirq` panic analyzed in [Issue #9 (`5n-linux-kernel-dri-dnas-panic-analysis.md`)](5n-linux-kernel-dri-dnas-panic-analysis.md):

```c
// Reconstructed from Ghidra 12.2 decompilation of vmlinux_5n_421.bin @ 0x80300e08
int dri_dnas_abort(struct scsi_cmnd *sc)
{
    struct dnas_tag *tag = (struct dnas_tag *)sc->host_scribble; // sc[0x22]
    spinlock_t *lock = &dev->abort_lock;                         // +0x128

    spin_lock(lock);
    printk("%s: aborting cmd=%02x sc=%p tag=%p\n", __func__, sc->cmnd[0], sc, tag);

    if (tag != NULL) {
        spin_lock(&tag->lock);   // tag + 0x14
        tag->sc = NULL;          // *(tag + 4) = 0  <-- DETACHES scsi_cmnd!
        spin_unlock(&tag->lock);
    }

    spin_unlock(lock);
    return SUCCESS; // 0x2002 — LIES TO LINUX SCSI MIDLAYER!
}
```

### Why This Causes Kernel Panics Under Heavy Sustained Writes (Issue #9)
1. Under multi-terabyte writes with stock untuned Linux dirty writeback (`vm.dirty_ratio = 20`, `nr_requests = 128`), `flush-8:0` floods `dri_dnas` faster than Core 0 (VxWorks BeyondRAID) can commit stripes and journals.
2. When an in-flight command exceeds the SCSI timeout, Linux's `scsi_eh_0` error handler invokes **`dri_dnas_abort(sc)`**.
3. **`dri_dnas_abort` NEVER notifies VxWorks over `mv_sh_mem` to cancel the hardware transfer!** It merely zeroes `tag->sc = NULL` and returns **`SUCCESS (0x2002)`**, telling the Linux block layer it is safe to immediately free/requeue `sc` and its `struct request`!
4. Meanwhile, VxWorks Core 0 is STILL executing the original DMA/SHM request and subsequently raises a completion interrupt to `dri_dnas_shared_mem_scsi_thread`, racing with reused tags / freed `struct request` pointers in `blk_done_softirq+0x98/0xac` (`blx r3` jumping to a corrupted `rq->q->softirq_done_fn`, e.g. `PC = 0x202`)!
5. **Why OpenDrobo's `vm.dirty_ratio` / `nr_requests` Sysctl Mitigation Works:** By capping dirty writeback (`vm.dirty_background_ratio = 3`, `vm.dirty_ratio = 8`, `nr_requests = 32`, `vfs_cache_pressure = 200`) in OpenDrobo's `EXTRAS` firmware, `mv_sh_mem` never saturates for >30 seconds, preventing `scsi_eh_0` from ever calling the buggy `dri_dnas_abort()` path!
