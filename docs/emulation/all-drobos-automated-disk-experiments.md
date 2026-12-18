# All-Models Automated Virtual Disk & Torture Experiment Suite (`emulation/all_drobos_disk_experiments.py`)

> **Why this exists:** Early in OpenDroboProject, testing bad-sector self-healing, drive pulls, rebuilds, dirty power cuts, near-full behavior, and cross-chassis pack swaps required hours of physically swapping drives and pulling power cords on live hardware — and couldn't even be run on models we didn't physically own. Now, [`emulation/all_drobos_disk_experiments.py`](../../emulation/all_drobos_disk_experiments.py) runs **all 8 hands-on disk experiments automatically across all 21 Drobo models in ~6 seconds**!

---

## 1. Quick Start (Cross-Platform: Windows, macOS, Linux)

```bash
# Run all 8 automated experiments across all 21 Drobo models:
python emulation/all_drobos_disk_experiments.py

# Export full machine-readable JSON telemetry report:
python emulation/all_drobos_disk_experiments.py --json-out all_drobos_report.json
```

---

## 2. Live Execution Results (`8/8 PASS` in `6.188s`)

| # | Experiment | Scope Tested | Verified Results | Elapsed |
| :---: | :--- | :--- | :--- | :---: |
| **1** | **Mixed-Size Pool, XML, SCSI `0x3A` & VxWorks Shell** | **All 21 models** (`gen2`, `mini`, `gen3`, `s`, `fs`, `5n`, `5n2`, `5d`, `5c`, `5d3`, `pro`, `profs`, `b800fs`, `b800i`, `b810n`, `b810i`, `8d`, `8n`, `b820n`, `b1200i`, `droboshare`) | All 21 models boot with native 4/5/8/12-bay mixed-size pools, emit exact `<mSlotCountExp>`, pass SCSI Mode Sense `0x3A` (`22 B`), and answer VxWorks `i` task inspection. | `1.498s` |
| **2** | **Silent Bit-Rot Injection & Self-Healing Scrub** | 4-bay `Mini`, 5-bay `5N/5D`, 8-bay `B810n/8D`, 12-bay `B1200i` | Injected 64-byte raw corruption into populated data arena (`0x21000` on largest allocated bay). Transparent read-time recovery succeeded; `scrub(repair=True)` detected `1/1` bit-rot & healed `1/1`; 2nd scrub reported `0` errors across `128` chunks. | `1.028s` |
| **3** | **Hot Drive Pull, Degraded R/W, Replacement & Rebuild** | 4-bay `Gen3`, 5-bay `5N2`, 8-bay `B800fs`, 12-bay `B1200i` | Pulled bay 0, verified degraded read of `192 KiB`, wrote `96 KiB` NEW data while degraded, inserted larger `8 MiB` replacement, rebuilt & scrubbed (`72` stripes / `144` chunks, `0` errors). | `1.218s` |
| **4** | **Live SDR → DDR Relayout, Double-Drive Pull & 3-Drive Limit** | 5-bay `5D3`, 8-bay `8D/B810n`, 12-bay `B1200i` | Live-migrated `48` stripes from SDR → DDR (`0` skipped). Pulled **2 active largest drives simultaneously** — 100% data survival on 5/8/12-bay! Pulled **3 active largest drives** on 8-bay DDR — experimentally confirmed the exact 2-drive DDR ceiling! | `0.581s` |
| **5** | **Dirty Power-Cut Mid-Write + Immortal PMU Survival** | 5-bay pool + Tier 1 MSP430F2252 Immortal PMU (`v124`) | Injected `SimulatedPowerCutError` on the 3rd disk write mid-overwrite. Cold reopen verified **`0` torn 4 KiB blocks** and `0` bit-rot/read errors on scrub. Simultaneously ran Tier 1 MSP430F2252 Immortal PMU CPU (`stay-off`, `full-lockdown`): **`0` `FCTL3` flash unlocks**! | `0.273s` |
| **6** | **Live Mixed-Drive Capacity Expansion & Rebalance** | 5-bay (`3 → 5` drives) & 8-bay (`4 → 8` drives) | 5-bay grew `4.74 MiB → 14.48 MiB` (`40` stripes rebalanced); 8-bay grew `6.61 MiB → 26.10 MiB` (`40` stripes rebalanced); 100% data intact. | `0.327s` |
| **7** | **Full-Pool `ENOSPC` Boundary & `TRIM` Reclamation** | 4-bay `[2, 2, 2, 2] MiB` (`32 KiB` blocks) | Filled cleanly to physical `ENOSPC` (`3,866,624 B` written on 2-copy SDR), verified zero corruption of existing stripes, `TRIM`med `59` stripes (`3.87 MB → 1.93 MB`), and verified new writes immediately succeeded again. | `0.544s` |
| **8** | **Cross-Chassis Legacy Pack Migration & `DATA PROTECT`** | `Mini → 5D3`, `5D → 5N2`, `B800fs → B810n`, `B1200i → B1200i` | Synthesized authentic Legacy BeyondRAID packs (`HStripe` + `DRStripe4/5/8/10`), mounted each inside the target virtual chassis, proved SCSI `WRITE(10)` returns `CHECK CONDITION` + Sense Key `0x07` (`DATA PROTECT`), and verified 100% byte-for-byte `HStripe` & `DRStripe` reads! | `0.481s` |

---

## 3. Concrete Technical Findings Surfaced by Automated Torture Testing

Running these experiments automatically surfaced **three real engineering findings** that would have taken hours to discover manually:

1. **Top-Down Largest-Disk Allocation Behavior (Exp 2 & Exp 4):** Like real BeyondRAID's space-balancing allocator, `OpenBeyondRaidPool` places new stripes onto the largest-free-space drives first (`bay3` in `[2, 3, 4, 6]`, `bay7` in `[2, 2, 3, 3, 4, 4, 6, 6]`). Consequently, pulling 3 *lightly-used* small bays can appear to survive even in DDR, whereas pulling the **3 active largest bays** deterministically hits the exact `t = 2` DDR mathematical ceiling (see [why-two-drive-redundancy-limit.md](../beyondraid/why-two-drive-redundancy-limit.md)).
2. **`OBR1SB01` 64 KiB JSON Superblock Ceiling (Exp 7):** Filling a `4 × 2 MiB` pool with `4 KiB` blocks hit `ValueError: Superblock state exceeds 64 KiB slot (65947 B)` at ~400 allocated stripes (~`1.6 MiB` @ `4 KiB` blocks; `12.8 MiB` @ `32 KiB` blocks). Using `32 KiB` blocks lets small test pools hit clean physical `ENOSPC` and reclaim space via `TRIM`, while flagging **zlib-compressed / B-tree superblock metadata** as a high-value `OBR2` scaling upgrade for multi-terabyte production pools.
3. **Strict `DATA PROTECT` (`0x07`) Enforcement on Migrated Legacy Packs (Exp 8):** Confirmed across all 4 cross-chassis migrations (`Mini → 5D3`, `5D → 5N2`, `B800fs → B810n`, `B1200i → B1200i`) that `VirtualDroboServer` + `DroboScsiDevice` blocks every SCSI `WRITE(10)` attempt before a single byte can touch a legacy BeyondRAID disk image.

---

## See Also
- [unowned-models-experimental-lab.md](unowned-models-experimental-lab.md) — Exhaustive `C(n,2)` RDP proofs (`28/28` B800fs pairs) & WSL2 GCC native QEMU C driver tests
- [why-two-drive-redundancy-limit.md](../beyondraid/why-two-drive-redundancy-limit.md) — Why BeyondRAID caps at 2 drive failures even on 8-bay & 12-bay units
- [emulation/README.md](../../emulation/README.md) — Cross-platform GUI & CLI launchers for Windows, macOS, and Linux
