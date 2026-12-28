#!/usr/bin/env python3
"""OpenDroboProject One-Command Pre-Push Verification Runner.

Runs every automated test & audit gate locally BEFORE pushing to GitHub:
  1. BeyondRAID Recovery, HFS+/exFAT, OpenBeyondRAID Chaos & Durability tests
  2. Tools, Emulation Tiers 1-4, Virtual Drobo & Firmware Preflight Ship-Gate
     (boots every shipped custom .tdf's MSP430F2252 S-Record, audits every JFFS2/TDS
      rootfs, and verifies stock LXKI kernel integrity + SuperCompatible ARM32 patches)
  3. OpenDrobo Web Dashboard v2.1 REST API & feature-gating unit tests
  4. Repository hygiene, large-file (<100 MiB) guard & Markdown link audit
  5. Rust workspace tests (`cargo test --workspace`) when `cargo` is installed locally
  6. Launcher shell syntax (`bash -n`) when `bash` is available

Usage:
    python tools/run_prepush_checks.py
    python tools/run_prepush_checks.py --require-rust

Optional Git pre-push hook installation:
    Copy or invoke `python tools/run_prepush_checks.py` from `.git/hooks/pre-push`
    so every `git push` is automatically gated locally!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

BASH_SCRIPTS = [
    "beyondraid/recovery/launchers/recover_linux.sh",
    "beyondraid/recovery/launchers/recover_macos.sh",
    "beyondraid/recovery/launchers/recover_macos.command",
    "dashboard/web/launch_linux.sh",
    "dashboard/web/launch_macos.command",
    "emulation/launchers/launch_linux.sh",
    "emulation/launchers/launch_macos.command",
    "emulation/drobo-service/launchers/launch_linux.sh",
    "emulation/drobo-service/launchers/launch_macos.command",
    "emulation/drobo-service/systemd/install_debian_drobo5n.sh",
    "emulation/linux-nas-appliance/install_linux_nas.sh",
    "devices/drobo-5n/custom-linux/opendrobo-debian-kit/drobo-brightness.sh",
    "devices/drobo-5n/custom-linux/opendrobo-debian-kit/drobo-debian-health.sh",
    "devices/drobo-5n/custom-linux/opendrobo-debian-kit/initramfs-pmu-awake",
    "devices/drobo-5n/custom-firmware/opendrobo-boot-show.sh",
    "rust/opendrobo-app/macos/package.sh",
]


def _run_step(title: str, cmd: list[str], cwd: Path = REPO_ROOT) -> bool:
    print(f"\n{'=' * 72}\n[PRE-PUSH] {title}\n  $ {' '.join(cmd)}\n{'=' * 72}")
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(cwd))
    dt = time.perf_counter() - t0
    if proc.returncode == 0:
        print(f"[PASS] {title} ({dt:.2f}s)")
        return True
    print(f"[FAIL] {title} (exit={proc.returncode}, {dt:.2f}s)")
    return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run all OpenDroboProject pre-push verification gates.")
    parser.add_argument(
        "--require-rust",
        action="store_true",
        help="Fail if `cargo` is not installed locally (default: run when installed, warn otherwise).",
    )
    parser.add_argument(
        "--fast-preflight",
        action="store_true",
        help="Run only the Firmware Preflight Ship-Gate + repo CI audit (quick firmware check).",
    )
    args = parser.parse_args(argv)

    py = sys.executable
    steps: list[tuple[str, list[str], Path]] = []

    if args.fast_preflight:
        steps.append(("Firmware Preflight Ship-Gate (All 12 Custom .tdf/.tds)", [py, "-W", "error", "tools/test_firmware_preflight.py", "-v"], REPO_ROOT))
        steps.append(("Repository Hygiene & Markdown Link Audit", [py, "tools/ci_audit.py"], REPO_ROOT))
    else:
        steps.append(("BeyondRAID Recovery, HFS+/exFAT, OpenBeyondRAID Chaos & NBD Tests", [py, "-W", "error", "-m", "unittest", "discover", "-s", "beyondraid/tests", "-p", "test_*.py", "-v"], REPO_ROOT))
        steps.append(("Tools, Emulation Tiers 1-4 & Firmware Preflight Ship-Gate", [py, "-W", "error", "-m", "unittest", "discover", "-s", "tools", "-p", "test_*.py", "-v"], REPO_ROOT))
        steps.append(("OpenDrobo Web Dashboard v2.1 API Unit Tests", [py, "-W", "error", "-m", "unittest", "discover", "-s", "dashboard/web", "-p", "test_*.py", "-v"], REPO_ROOT))
        steps.append(("OpenDrobo Classic / Legacy Drobo Service Tests (emulation/drobo-service/)", [py, "-W", "error", "-m", "unittest", "discover", "-s", "emulation/drobo-service", "-p", "test_*.py", "-v"], REPO_ROOT))
        steps.append(("Universal Linux NAS Appliance Tests (emulation/linux-nas-appliance/)", [py, "-W", "error", "-m", "unittest", "discover", "-s", "emulation/linux-nas-appliance", "-p", "test_*.py", "-v"], REPO_ROOT))
        steps.append(("Repository Hygiene & Markdown Link Audit", [py, "tools/ci_audit.py"], REPO_ROOT))

    t_start = time.perf_counter()
    failures: list[str] = []

    for title, cmd, cwd in steps:
        if not _run_step(title, cmd, cwd):
            failures.append(title)

    # Rust workspace gate (runs automatically whenever cargo is installed; CI enforces on Linux + macOS)
    cargo = shutil.which("cargo")
    rust_dir = REPO_ROOT / "beyondraid" / "open_beyondraid" / "OBR2" / "rust"
    if cargo and (rust_dir / "Cargo.toml").is_file():
        if not _run_step("Rust Workspace Tests (OBR1/OBR2 + daemon + app core)", [cargo, "test", "--workspace"], rust_dir):
            failures.append("Rust Workspace Tests")
    elif args.require_rust:
        print("\n[FAIL] --require-rust set, but `cargo` was not found in PATH.")
        failures.append("Rust Workspace Tests (cargo missing)")
    else:
        print("\n[SKIP] Rust `cargo test --workspace` skipped locally (`cargo` not installed; enforced automatically in GitHub Actions CI).")

    # Bash syntax check on Linux/macOS/Git-Bash hosts
    bash = shutil.which("bash")
    if bash and sys.platform != "win32":
        for rel in BASH_SCRIPTS:
            p = REPO_ROOT / rel
            if p.is_file():
                if not _run_step(f"Bash syntax check: {rel}", [bash, "-n", str(p)], REPO_ROOT):
                    failures.append(f"bash -n {rel}")

    total_dt = time.perf_counter() - t_start
    print(f"\n{'=' * 72}")
    if failures:
        print(f"PRE-PUSH CHECKS FAILED ({len(failures)} gate(s) failed in {total_dt:.2f}s):")
        for f in failures:
            print(f"  - {f}")
        print("=" * 72)
        return 1

    print(f"ALL PRE-PUSH VERIFICATION GATES PASSED! ({total_dt:.2f}s) — Safe to push.")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
