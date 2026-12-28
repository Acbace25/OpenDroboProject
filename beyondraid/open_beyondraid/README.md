# OpenBeyondRAID (`beyondraid/open_beyondraid/`) — `OBR1` (Python) & `OBR2` (Native Rust)

Clean-room, patent-free, Copy-on-Write mixed-drive-size storage engines inspired by Drobo's BeyondRAID ease of use — cleanly organized into two distinct specs:

- **Original Legacy BeyondRAID (Real Drobo Disks, Strictly Read-Only):** [`beyondraid/recovery/`](../recovery/README.md) · [**Hardware-Free Data Recovery Handbook**](../../docs/guides/data-recovery.md)
- **`OBR1` — Clean-Room Open-Source BeyondRAID v1 (THIS FOLDER, Pure Python 3):** Zero-dependency reference engine matching classic SDR/DDR mixed-size pooling while adding A/B CoW superblocks (`OBR1SB01`), per-block `CRC32C` self-healing, `GF(2^8)` Reed-Solomon `P+Q`, `TRIM`, live `SDR ↔ DDR` relayout, and R/W NBD!
- **`OBR2` — Next-Gen OpenBeyondRAID v2 ([`OBR2/README.md`](OBR2/README.md) → [`rust/`](../../rust/README.md)):** Our next-generation native Rust engine (originally created by **Rico Trevisan [`@ricotrevisan`](https://github.com/ricotrevisan)** in PR #8) breaking every legacy ceiling — `13.8 GB/s` CRC32C, `6.4 GB/s` `SSSE3` SIMD `GF(2^8)`, **configurable `t = 1..=4` Cauchy RS (`SDR`/`DDR`/`TDR`/`QDR`)**, `zstd`-compressed CoW metadata with multi-chunk **`OBR2MFS2`** manifests (`>100 TB` scale), Linux/macOS/Windows I/O, R/W NBD & `ublk`, strictly read-only Linux 5D daemon, and 11-theme GPUI desktop app!

- **How Drobo Hardware & BeyondRAID Actually Work (`Legacy → OBR1 → OBR2`):** [`docs/beyondraid/how-drobo-and-beyondraid-work.md`](../../docs/beyondraid/how-drobo-and-beyondraid-work.md) 🆕
- **Full `OBR1` Specification:** [`docs/beyondraid/open-beyondraid-v1-spec.md`](../../docs/beyondraid/open-beyondraid-v1-spec.md)
- **Modern NAS Deployment & Virtual Drobo Guide:** [`docs/guides/openbeyondraid-nas-and-appliance.md`](../../docs/guides/openbeyondraid-nas-and-appliance.md) *(TrueNAS SCALE, Unraid, OpenMediaVault, Proxmox, Debian/Ubuntu, plus [`emulation/virtual_drobo.py`](../../emulation/virtual_drobo.py)!)*
- **Automated Unit, Durability & Chaos Tests:**
  - [`beyondraid/tests/test_open_beyondraid.py`](../tests/test_open_beyondraid.py)
  - [`beyondraid/tests/test_open_beyondraid_chaos.py`](../tests/test_open_beyondraid_chaos.py) *(250-cycle simulated power-cut chaos torture test, `OBR1SB01` durability/fencing/cross-process locking, and full R/W NBD protocol suite!)*

## Capabilities (Stage 4C/4D)

- **Mixed-Size Free-Space-Weighted CoW Allocation** across arbitrary unequal disk sizes (`Mirror2`, `Mirror3`, `XOR`, and **`GF(2^8)` Reed-Solomon `P+Q`** dual-parity across any stripe width).
- **Bay-Order Independence:** Open pools with member disks in any order, even with 1–2 disks missing.
- **Mountable Read/Write NBD Server (`nbd_rw.py`):** Exposes any `OBR1` pool over standard NBD fixed-newstyle (`NBD_CMD_READ`, `NBD_CMD_WRITE`, `NBD_CMD_FLUSH`, `NBD_CMD_TRIM`, `NBD_CMD_WRITE_ZEROES`) so Linux/WSL2 can `mkfs.ext4` and mount it live!
- **Crash-Safe Atomic Live Relayout (`SDR ↔ DDR`), Rebuild & Rebalance:** Copy-on-Write chunk migration ensures a sudden power cut at any byte leaves the pool 100% consistent (verified across **250 simulated power-cut cycles** including torn superblock writes!).
- **End-to-End `CRC32C` Scrub & Self-Healing (`scrub(repair=True)`):** Detects and heals silent bit-rot automatically from mirror or parity.

## Quick CLI Usage

```bash
# Create a 3-disk mixed-size SDR pool
python -m beyondraid.open_beyondraid create --redundancy 1 disk0.img disk1.img disk2.img

# Inspect pool state in ANY bay order
python -m beyondraid.open_beyondraid inspect disk2.img disk0.img disk1.img

# Crash-safe live upgrade from SDR -> DDR (requires >= 3 healthy disks)
python -m beyondraid.open_beyondraid relayout --redundancy 2 disk0.img disk1.img disk2.img

# Scrub & auto-heal any silent bit-rot
python -m beyondraid.open_beyondraid scrub disk0.img disk1.img disk2.img

# Serve as a live Read/Write NBD block device (mount in Linux/WSL2!)
python -m beyondraid.open_beyondraid serve-nbd --port 10810 disk0.img disk1.img disk2.img
```
