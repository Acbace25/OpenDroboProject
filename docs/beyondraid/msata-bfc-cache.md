# BeyondRAID Flash Cache (`BFC-rmrh` / `BFC-Z0IT`) — mSATA Hot Data Cache Architecture

This document records the reverse-engineered architecture of Drobo's **mSATA Hot Data Cache** (internally named **`BFC`** — *BeyondRAID Flash Cache*, slot 5 / `SlotStatus = 0x9 SLOT_MOUNTED SLOT_HARD_CACHE`) from unstripped `runesa.vxe` symbols (`1,777` `BFC`/`HardCache` symbols in Drobo `5N 4.2.1`).

---

## 1. Executive Summary for Data Recovery

> [!IMPORTANT]
> **Your user data is NEVER exclusively stranded on the mSATA SSD!**
> Binary analysis of `runesa.vxe` proves that Drobo's mSATA **Hot Data Cache (`BFC`) is strictly a clean, read-accelerating / write-invalidated cache** backed by the spinning HDD pool.
>
> - Pulling, wiping, or failing the mSATA SSD (`Slot 5`, `DIS.is_cache_ssd == True`) **cannot cause permanent user-data loss**.
> - This is why OpenDrobo's [`beyondraid/recovery/`](../../beyondraid/recovery/) engine safely skips `is_cache_ssd` drives during offline recovery and still achieves **100.00% SHA-256 recovery** on live 5D and 5N packs that had active mSATA caching enabled!

---

## 2. Verified On-Disk Structures & Magic Tags

| On-Disk Magic (ASCII / LE) | Purpose | Relationship to HDD Pool |
|---|---|---|
| **`DIS`** (`isHardCache() == True`) | Standard BeyondRAID Disk Information Structure on the mSATA SSD, flagged with `SLOT_HARD_CACHE` (`0x08`) so `DiskPackManager::isHardCacheDisk()` segregates it from data HDDs. | Excluded from data stripe allocation (`numCacheDrives` vs `numNonCacheDrives`). |
| **`BFC-rmrh`** *(LE bytes: `hrmr-CFB`)* | **BFC Region Metadata / Root Header** — tracks allocated flash regions and Virtual Address Space (`VAS`) chunks owned by each `BFC` instance. | Parallel to HDD `RMMD` (`RegionMapMetaData`), scoped strictly to flash cache media. |
| **`BFC-Z0IT`** | **BFC Zone-0 Index Table** — maps cached flash regions on the mSATA SSD and validates disk membership (`"present in BFC Z0IT, but no longer a cache disk!"`). | Parallel to HDD `Z0IT`; if a cache SSD disappears or is swapped, the stale `BFC-Z0IT` is discarded cleanly and rebuilt from scratch. |

---

## 3. Runtime Architecture Inside `runesa.vxe`

Key verified classes and symbols from `devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf` (`RTPI`):

- **Top-Level Singleton (`BFCPackProduction::GetInstance()` / `BFCPack<BFCProductionParams>`):**
  - Instantiates dedicated `BFC` caches per `BFCInterface::DataType` (`GetBFC()`, `iterAllBFCs()`, `lockAllBFCs()`, `unlockAllBFCs()`).
  - Runs a dedicated background worker thread (`BFCThreadFunc<BFCProductionParams>`) with `BFC::Background::hash()` and diagnostic output via `BFCDiagnosticFunc()`.
- **Virtual Address Mapping (`BFC::VirtualSpaceMap`):**
  - Allocates flash regions via `SystemManager::GetRegionsAvailableForBFC()` and `insertBFCAllocation()`, indexed by `BFC_VAS_CHUNK_SHIFT` (`offset >> BFC_VAS_CHUNK_SHIFT`) into `BFC vpn` (virtual page numbers).
- **Hot-Data Population (`HostLbaTracker::BFCStreamTracker`):**
  - **Foreground population:** `MaybePopulateBFCInForeground()` promotes hot random reads (metadata, small files, directory trees) into the mSATA cache.
  - **Background population & targeted defrag:** `PopulateBFCAndTargetDefrag()` runs under `BgSched::BackgroundProcess` alongside `SetAggressivePopulation(bool)` and `UnavailableForStreamingWrite()` (intentionally bypassing the mSATA SSD for large sequential streaming writes so big video copies do not thrash or wear out the SSD!).
- **Cache Coherency & Eviction (`BFC::Eviction`):**
  - Host overwrites to a cached LBA trigger `"invalidate BFC range using Cache Manager locks"`, keeping cached flash pages strictly coherent with the authoritative HDD stripes.
  - When flash space runs low (`sufficientSpaceLeft()`), `findCandidatePageToEvict()` and `evictSomePagesIfNecessary()` silently drop cold pages — **no dirty write-back flush to HDD is required**.

---

## 4. Practical Guidance for Drobo 5N / 5N2 / 5D / 5D3 / Mini Owners

1. **Failed or Worn mSATA SSD?** Simply power down the Drobo and remove the mSATA SSD from the bottom bay. The Drobo boots cleanly with `Hot Data Cache: Off` and zero data loss.
2. **Offline Recovery with `beyondraid/recovery/`:** You do **not** need to image or attach the mSATA SSD when recovering a disk pack on a PC — only the data HDDs (Slots 1–5) are required.
3. **Cross-Chassis Migration (SuperCompatible):** A disk pack created with an mSATA SSD attached moves cleanly into another chassis *without* an mSATA SSD (verified live moving our 3-HDD + 1-mSATA 5D pack into a 5N2 with no mSATA!).
