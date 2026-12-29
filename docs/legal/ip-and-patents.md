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

## 3. Broader Drobo / Data Robotics US Patent Landscape (`US 8,215,727` – `US 11,182,258`) & `OBR2` Clean-Room Analysis

Beyond the four foundational BeyondRAID patents archived in `docs/legal/patents/`, Data Robotics / Drobo, Inc. obtained ~40 follow-on US utility patents between 2012 and 2021 (`US 8,215,727` through `US 11,182,258`) across six technical families. Because **OpenBeyondRAID v2 (`OBR2`)** is a **100% clean-room storage engine** built strictly on textbook computer science and open standards, none of Drobo's proprietary/unexpired mechanisms are used:

| Patent Family (Representative Grants) | Core Proprietary Drobo Claim Scope | How `OBR2` Clean-Room Design Avoids All Unexpired Claims |
|---|---|---|
| **Foundational Heterogeneous Zone-RAID (`US 7,814,272`, `US 7,814,273`, `US 8,156,303`)** | Mixed-size drive mirroring/striping, dynamic relayout on disk swap, bay condition LEDs | **Expired (Nov 2025 – Jan 2026)** (20-year utility term from Nov 2005 priority). |
| **Host Filesystem Peeking / Bitmap Scraping (`US 7,873,782`, `US 8,380,944`, `US 8,775,747`)** | Reaching inside guest NTFS `$Bitmap` / HFS+ allocation files / ext4 bitmaps (`BLT`/`BBUB`/`DST`) from a block array | **Explicitly NOT implemented in `OBR2`!** `OBR2` uses standard OS `TRIM` / `UNMAP` / `DISCARD` and pure block-layer CoW allocation only. |
| **Dual-Redundancy RDP / Diagonal Parity Layouts (`US 8,244,965`, `US 8,650,432`)** | Drobo's specific `DRStripe` Row-Diagonal Parity (`RDP`) zone-packing layout | **`OBR2` uses standard textbook Cauchy Reed-Solomon (`GF(2^8)`, `t = 1..4`)** and **Locally Repairable Codes (`LRC`)**, completely distinct from RDP. |
| **Proprietary mSATA Hot-Data Tiering & Battery-Backed Write-Cache (`US 8,510,515`, `US 9,141,547`, `US 9,465,541`)** | Drobo's `BFC` mSATA accelerator & 18650 battery-backed NVRAM commit window | **`OBR2` uses strict Copy-on-Write (`CoW`) generation barriers** (zero battery required!) and standard RAM ARC/L2ARC + optional WAL/SLOG intent logging. |
| **DroboDR / Cloud / Mobile Dashboard Relay (`US 9,535,771`, `US 10,209,908`, `US 11,182,258`)** | Proprietary Drobo cloud relay (`myDrobo`), DroboDR block-diff appliance pairing, chassis-bound sync | **`OBR2` uses standard self-hosted ZFS-style `send`/`receive` snapshot streams**, standard **NBD / iSCSI / S3**, and **zero cloud relays**. |
| **Physical Enclosure / Carrierless Bay Latch & Magnetic Faceplate (`US 8,215,727`, `US 8,593,799`, `US 9,207,722`)** | Mechanical drive-bay latch geometry, magnetic bezel, and hardware chassis airflow | Purely mechanical hardware patents — irrelevant to open-source software engines (`OBR1`/`OBR2`). |

*(Informational engineering summary for clean-room hygiene; not formal legal advice.)*

---

## 4. Open-Source Preservation Goals

1. **Interoperability & Hardware-Free Data Recovery (Active Focus):** Openly document BeyondRAID and publish free, GPL-3.0 recovery tools so owners of dead Drobo hardware can recover their own data without proprietary hardware or steep commercial license fees.
2. **Clean-Room Open Engine (`OBR2`, Shipped in `rust/openbeyondraid`):** Build an open-source heterogeneous zone-RAID engine cleanly from scratch using expired foundational concepts + modern open storage design (CoW versioned metadata, standard `TRIM`/`DISCARD`, standard Cauchy Reed-Solomon `t=1..4` & LRC, AEAD encryption, snapshots, and standard NBD/iSCSI/S3).
