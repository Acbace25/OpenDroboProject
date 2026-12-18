# OpenBeyondRAID v1 (`beyondraid/open_beyondraid/`)

**Phase 4, Stage 4C/4D Clean-Room Engine** — a zero-dependency, patent-clean, Copy-on-Write mixed-drive-size storage engine inspired by BeyondRAID's ease of use while fixing legacy Drobo reliability flaws.

- **Full Specification:** [`docs/beyondraid/open-beyondraid-v1-spec.md`](../../docs/beyondraid/open-beyondraid-v1-spec.md)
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
