# OpenBeyondRAID v1 (`beyondraid/open_beyondraid/`)

**Phase 4, Stage 4B/4C Clean-Room Prototype** — a zero-dependency, patent-clean, Copy-on-Write mixed-drive-size storage engine inspired by BeyondRAID's ease of use while fixing legacy Drobo reliability flaws.

- **Full Specification:** [`docs/beyondraid/open-beyondraid-v1-spec.md`](../../docs/beyondraid/open-beyondraid-v1-spec.md)
- **Automated Unit Tests:** [`beyondraid/tests/test_open_beyondraid.py`](../tests/test_open_beyondraid.py)

## What Works in This Stage 4B/4C Prototype
- **Mixed-Size Free-Space-Weighted CoW Allocation** across arbitrary unequal disk sizes (`Mirror2`, `Mirror3`, `XOR`, and **`GF(2^8)` Reed-Solomon `P+Q`** dual-parity across any stripe width!).
- **Bay-Order Independence:** Open pools with member disks in any order, even with 1–2 disks missing.
- **End-to-End `CRC32C` Silent Bit-Rot Detection & Self-Healing:** Corrupt bytes on a surviving disk are caught automatically and regenerated cleanly from mirror or parity.
- **Crash-Safe Alternating A/B CoW Superblocks:** Torn/corrupted newest superblocks cleanly roll back to the previous intact generation.
- **Standard OS `TRIM`/`DISCARD`** (`trim_stripe`) & **Online Drive Expansion** (`add_disk`).
