# IP, Patent Status & StorCentric / Drobo Bankruptcy Records

Factual summary of intellectual property records, bankruptcy filings, and vendor outreach archived right inside [`docs/legal/`](./) (for informational and preservation context; not legal advice).

---

## 1. StorCentric / Drobo Chapter 11 Bankruptcy Summary

Verified from court filings archived in `docs/legal/bankruptcy/` (*In re StorCentric, Inc., et al.*, **Case No. 22-50515 (MEH)**, U.S. Bankruptcy Court, Northern District of California, San Jose Division):

- **Jointly Administered Debtors (7 entities):** StorCentric, Inc.; **Drobo, Inc.**; Nexsan Technologies Incorporated; Nexsan Corporation; Connected Data, Inc.; Retrospect, Inc.; VS Acquisition Company, LLC.
- **Asset Sale Outcome (`Doc. 276`, Sept 28, 2022):** Following the Bidding Procedures Order (`Dkt. 141`, July 22, 2022) and Sept 27, 2022 bid deadline, **no competing Qualified Bids** were received. The auction was cancelled and Stalking Horse Bidder **Serene Investment Management, LLC** (DIP lender affiliate) was designated Winning Bidder (Sale Hearing Sept 29, 2022).
- **Community Open-Source Outreach ([`outreach/serene-nexsan-outreach.txt`](outreach/serene-nexsan-outreach.txt)):** Project founder `Acbace25` contacted Serene Investment Management / Nexsan giving notice of this hobby open-source hardware-preservation effort and requesting open-sourcing of defunct Drobo firmware and BeyondRAID IP; no interest was shown.

---

## 2. Core BeyondRAID Patents (Archived PDFs in `docs/legal/patents/`)

All four foundational BeyondRAID patents are archived directly inside `docs/legal/patents/` as searchable full-text USPTO PDFs:

| Patent # | PDF | Title | Filing Date (Priority) | Grant Date | Status (20-Year Utility Term) |
|---|---|---|---|---|---|
| **US 7,814,272 B2** | [`US7814272.pdf`](patents/US7814272.pdf) | *Dynamically Upgradeable Fault-Tolerant Storage System Permitting Variously Sized Storage Devices and Method* (Barrall & Terry) | Nov 4, 2005 (prov. Nov 5, 2004) | Oct 12, 2010 (+65d PTA) | **Expired** (~Jan 2026) — Covers replacing drives with larger ones, replicating redundant data across mixed drives, Pattern 1/2/3 mirroring & striping. |
| **US 7,814,273 B2** | [`US7814273.pdf`](patents/US7814273.pdf) | *Dynamically Expandable and Contractible Fault-Tolerant Storage System Permitting Variously Sized Storage Devices and Method* (Barrall) | Nov 4, 2005 (prov. Nov 5, 2004) | Oct 12, 2010 (terminal disclaimer) | **Expired** (Nov 2025) — Covers dynamic layout reconfiguration as heterogeneous drives are added/removed, hash compression, freeing unused blocks. |
| **US 8,156,303 B2** | [`US8156303.pdf`](patents/US8156303.pdf) | *Storage System Condition Indicator and Method* (Barrall) | Oct 18, 2010 (cont. of Nov 4, 2005) | Apr 10, 2012 (terminal disclaimer) | **Expired** (Nov 2025) — Covers per-bay LED condition indicator logic telling users which drive to add/replace. |
| **US 7,873,782 B2** | [`US7873782.pdf`](patents/US7873782.pdf) | *Filesystem-Aware Block Storage System, Apparatus, and Method* (Terry, Clarkson, Barrall) | May 3, 2007 (CIP of Nov 4, 2005) | Jan 18, 2011 (+2d PTA) | **Expires ~May 2027** — Covers peeking into host partition tables & filesystem bitmaps (e.g., NTFS `$Bitmap`, BLT/BBUB/DST) to reclaim freed blocks. *(Note: Phase 4 clean-room engine intentionally avoids this approach in favor of standard OS `TRIM`/`DISCARD`!)* |

---

## 3. Open-Source Preservation Goals

1. **Interoperability & Hardware-Free Data Recovery (Active Focus):** Openly document BeyondRAID and publish free, GPL-3.0 recovery tools so owners of dead Drobo hardware can recover their own data without proprietary hardware or steep commercial license fees.
2. **Clean-Room Open Engine (Future Phase 4):** Build an open-source heterogeneous zone-RAID engine cleanly from scratch using expired foundational concepts + modern open storage design (CoW versioned metadata, standard `TRIM`/`DISCARD`, standard Reed-Solomon/XOR).
