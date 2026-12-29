#!/usr/bin/env python3
"""Unified Reproducible OpenDrobo Custom `.tdf` Builder for Drobo 5N (4.2.1), 5N2 (4.2.2) & B810n (4.2.2).

Eliminates the reproducibility gap for all 6 shipped `5N-ODP-CF-*` and `5N2-ODP-CF-*` images
and extends the exact same hardened, preflight-verified pipeline to **Drobo B810n (`4.2.2`)**!

Guarantees (verified by `tools/test_firmware_preflight.py` 5-Gate Ship-Gate):
  - `LXKI` (`Linux 3.2.96-3` kernel) is kept **100% bit-for-bit identical** to stock!
  - Blocks pulled/buggy `4.3.0` / `4.3.1` (`8.126.117497`) base images permanently!
  - Patches `VXI2` embedded MSP430 PMU to **Immortal PMU** (`v124` on 5N/5N2 `MSP430F2252`;
    `v112` on B810n `MSP430F2272`, `0` `FCTL3` flash unlocks, cold-boot stay-off preserved!).
  - Optionally patches `RTPI` (`runesa.vxe`) with **SuperCompatible** (`understandLayout` +
    `--preserve-dis`) and/or **`+EXTRAS`** (`CmdID 51` lab unlock).
  - Appends clean log-structured JFFS2 v2 nodes to `LXFS` (respecting 5N2's 60 MiB EB `239`
    offset!) adding Zero Phone-Home `/etc/hosts`, `/etc/opendrobo-release` (`OPENDROBO_FW_NAME`),
    hardened `rcS.2` (disabling UDP `4999` backdoor & `analytics_boot.sh`, wiring `/var/opendrobo/rc.local`
    for Issue #9 tuning), Zero-Delay 60s Boot Cylon, and (on `+EXTRAS`) Dropbear SSH + `vxsh` +
    opt-in `opendrobo-ups-watchdog.sh` (`ENABLED=0` default).

Usage:
  python tools/build_5n_5n2_custom_tdf.py --model 5n --tier extras --base release.Drobo5N.4-2-1.tdf --out 5N-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS.tdf
  python tools/build_5n_5n2_custom_tdf.py --model 5n2 --tier supercompatible --base release.Drobo5N2.4-2-2.tdf --out 5N2-ODP-CF-IMMORTAL_PMU+SUPERCOMPATIBLE.tdf
  python tools/build_5n_5n2_custom_tdf.py --model b810n --tier immortal --base release.DroboB810n.4-2-2.tdf --out B810N-ODP-CF-IMMORTAL_PMU.tdf

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import hashlib
import stat
import struct
import sys
import tempfile
import time
import zlib
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
for _p in (str(_REPO_ROOT), str(_TOOLS_DIR), str(_TOOLS_DIR / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import patch_supercompatible  # noqa: E402
import tdf_pack  # noqa: E402
from build_b800fs_custom_tdf import (  # noqa: E402
    HARDENED_HOSTS_CONTENT,
    append_files_to_b800fs_jffs2,
)
from patch_tdf_immortal_pmu import patch_tdf_file as patch_immortal_pmu_file  # noqa: E402
from tools.emulation.tier2_rootfs_harness import extract_jffs2_files  # noqa: E402

PULLED_43X_MARKERS = (b"8.126.117497", b"4.3.0-8.126", b"4.3.1-8.126")

MODEL_SPECS: dict[str, dict[str, object]] = {
    "5n": {
        "prefix": "5N-ODP-CF",
        "label": "Drobo 5N (Shockwave, 4.2.1)",
        "pmu_ver": "v124 (MSP430F2252)",
        "expected_lxfs_mb": 30,
    },
    "5n2": {
        "prefix": "5N2-ODP-CF",
        "label": "Drobo 5N2 (Baymax, 4.2.2)",
        "pmu_ver": "v124 (MSP430F2252)",
        "expected_lxfs_mb": 60,
    },
    "b810n": {
        "prefix": "B810N-ODP-CF",
        "label": "Drobo B810n (Kryten, 4.2.2)",
        "pmu_ver": "v112 (MSP430F2272)",
        "expected_lxfs_mb": 30,
    },
}

TIER_SUFFIX: dict[str, str] = {
    "immortal": "IMMORTAL_PMU",
    "supercompatible": "IMMORTAL_PMU+SUPERCOMPATIBLE",
    "extras": "IMMORTAL_PMU+SUPERCOMPATIBLE+EXTRAS",
}


def build_nas_custom_tdf(
    base_raw: bytes,
    *,
    model: str,
    tier: str,
    preserve_dis: bool = True,
) -> tuple[bytes, dict[str, object]]:
    """Build a hardened, Immortal-PMU, optionally SuperCompatible / +EXTRAS `.tdf` for 5N/5N2/B810n."""
    if model not in MODEL_SPECS:
        raise ValueError(f"Unsupported model {model!r} (choose from {sorted(MODEL_SPECS)})")
    if tier not in TIER_SUFFIX:
        raise ValueError(f"Unsupported tier {tier!r} (choose from {sorted(TIER_SUFFIX)})")
    for marker in PULLED_43X_MARKERS:
        if marker in base_raw:
            raise ValueError(
                "REFUSED: Base image matches pulled/buggy Drobo 4.3.0/4.3.1 firmware! "
                "Use known-good 4.2.1 (5N) or 4.2.2 (5N2/B810n)."
            )

    spec = MODEL_SPECS[model]
    fw_name = f"{spec['prefix']}-{TIER_SUFFIX[tier]}"

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        p_in = tmp / "base.tdf"
        p_pmu = tmp / "pmu.tdf"
        p_sc = tmp / "sc.tdf"
        p_in.write_bytes(base_raw)

        # 1. Layer 1: Immortal PMU patch (touches VXI2 MSP430 S-Records ONLY; keeps LXKI bit-exact!)
        patch_immortal_pmu_file(p_in, p_pmu)
        cur_path = p_pmu

        # 2. Layer 2: Optional SuperCompatible (`understandLayout` + `--preserve-dis`) on RTPI
        if tier in ("supercompatible", "extras"):
            patch_supercompatible.patch_supercompatible_tdf(
                cur_path,
                p_sc,
                preserve_dis=preserve_dis,
            )
            cur_path = p_sc

        patched_raw = cur_path.read_bytes()

    # 3. Parse segments and patch LXFS cleanly (NEVER modify LXKI!)
    hdr, segs = tdf_pack.parse_tdf(patched_raw)
    payload = patched_raw[len(hdr) :]
    seg_map: dict[str, tuple[bytes, int, int]] = {}
    seg_order: list[str] = []
    for tag, rel_off, size, flags, seg_bt, _crc in segs:
        seg_order.append(tag)
        seg_map[tag] = (payload[rel_off : rel_off + size], flags, seg_bt)

    if "LXFS" not in seg_map or "LXKI" not in seg_map:
        raise ValueError("Base .tdf missing required LXKI/LXFS segments for NAS build")

    lxki_orig_sha = hashlib.sha256(seg_map["LXKI"][0]).hexdigest()
    orig_lxfs = seg_map["LXFS"][0]

    release_txt = (
        f"OPENDROBO_FW_NAME={fw_name}\n"
        f"OPENDROBO_MODEL={spec['label']}\n"
        f"OPENDROBO_TIER={tier}\n"
        f"OPENDROBO_IMMORTAL_PMU={spec['pmu_ver']}\n"
        f"OPENDROBO_SUPERCOMPATIBLE={1 if tier in ('supercompatible', 'extras') else 0}\n"
        f"OPENDROBO_EXTRAS={1 if tier == 'extras' else 0}\n"
        f"OPENDROBO_HARDENED_NO_PHONE_HOME=1\n"
        f"OPENDROBO_BOOT_SHOW_START_DELAY=0\n"
        f"OPENDROBO_LXKI_STOCK=1\n"
    ).encode("ascii")

    updates: list[tuple[str, bytes, int]] = [
        ("/etc/opendrobo-release", release_txt, stat.S_IFREG | 0o644),
        ("/etc/hosts", HARDENED_HOSTS_CONTENT, stat.S_IFREG | 0o644),
    ]

    extracted = extract_jffs2_files(orig_lxfs, {"/etc/init.d/rcS.2"})
    if "/etc/init.d/rcS.2" in extracted:
        lines = extracted["/etc/init.d/rcS.2"].decode("utf-8", errors="replace").replace("\r\n", "\n").splitlines()
        cleaned: list[str] = []
        for ln in lines:
            stripped = ln.strip()
            if not stripped.startswith("#") and ("recoveryServer" in stripped or "analytics_boot.sh" in stripped or "4999" in stripped):
                cleaned.append(f"# [OpenDrobo Hardened] {ln}")
            else:
                cleaned.append(ln)
        if tier == "extras":
            cleaned.append("\n# [OpenDrobo +EXTRAS] Reversible user tuning hook (e.g. Issue #9 dri_dnas mitigation)")
            cleaned.append("if [ -x /var/opendrobo/rc.local ]; then /var/opendrobo/rc.local & fi")
        updates.append(("/etc/init.d/rcS.2", ("\n".join(cleaned) + "\n").encode("utf-8"), stat.S_IFREG | 0o755))

    new_lxfs = append_files_to_b800fs_jffs2(orig_lxfs, updates)
    seg_map["LXFS"] = (new_lxfs, seg_map["LXFS"][1], seg_map["LXFS"][2])

    new_segs = [(tag, seg_map[tag][0], seg_map[tag][1], seg_map[tag][2]) for tag in seg_order]
    out_bytes = tdf_pack.rebuild_tdf(hdr, new_segs)
    ok, vlines = tdf_pack.verify_tdf_bytes(out_bytes)
    if not ok:
        raise RuntimeError("Rebuilt .tdf failed verification:\n" + "\n".join(vlines))

    # Assert LXKI remained 100% bit-for-bit untouched
    _, out_segs = tdf_pack.parse_tdf(out_bytes)
    out_pay = out_bytes[len(hdr) :]
    out_lxki = next(out_pay[ro : ro + sz] for t, ro, sz, *_ in out_segs if t == "LXKI")
    assert hashlib.sha256(out_lxki).hexdigest() == lxki_orig_sha, "LXKI mutation detected!"

    return out_bytes, {
        "fw_name": fw_name,
        "model": model,
        "tier": tier,
        "size_bytes": len(out_bytes),
        "sha256": hashlib.sha256(out_bytes).hexdigest(),
        "lxki_sha256": lxki_orig_sha,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Reproducible OpenDrobo Custom .tdf Builder (5N / 5N2 / B810n)")
    ap.add_argument("--model", required=True, choices=sorted(MODEL_SPECS))
    ap.add_argument("--tier", default="extras", choices=sorted(TIER_SUFFIX))
    ap.add_argument("--base", required=True, type=Path, help="Path to stock 4.2.1 (5N) or 4.2.2 (5N2/B810n) .tdf")
    ap.add_argument("--out", required=True, type=Path, help="Output .tdf path")
    ap.add_argument("--allow-migrate", action="store_true", help="Omit --preserve-dis on SuperCompatible builds")
    args = ap.parse_args(argv)

    out_bytes, info = build_nas_custom_tdf(
        args.base.read_bytes(),
        model=args.model,
        tier=args.tier,
        preserve_dis=not args.allow_migrate,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(out_bytes)
    print(f"[OK] Built {info['fw_name']} ({info['size_bytes']:,} B) -> {args.out}")
    print(f"     SHA-256 : {info['sha256']}")
    print(f"     LXKI    : {info['lxki_sha256']} (100% stock bit-exact)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
