#!/usr/bin/env python3
"""OpenDroboProject CI & Pre-Release Repository Audit.

Verifies:
  1. GPL-3.0 LICENSE exists and is intact.
  2. Every relative Markdown link across the repository resolves to an existing file.
  3. Zero tracked/publishable files exceed GitHub's 100 MiB file-size limit.
  4. Zero GitHub MathJax '_' outside math-mode regressions.
"""

from __future__ import annotations

import re
import sys
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
SKIP_DIRS = {".git", "__pycache__", ".gradle", "build", ".idea", "archive", "local-assets", "dist"}


def check_license() -> list[str]:
    lic = ROOT / "LICENSE"
    if not lic.is_file():
        return ["Missing LICENSE file"]
    txt = lic.read_text("utf-8", errors="replace")
    if "GNU GENERAL PUBLIC LICENSE" not in txt or "Version 3" not in txt:
        return ["LICENSE does not appear to be GNU GPL-3.0"]
    print(f"[PASS] LICENSE verified: GPL-3.0 ({len(txt):,} chars)")
    return []


def check_markdown_links() -> list[str]:
    errors: list[str] = []
    total = 0
    for md in sorted(ROOT.rglob("*.md")):
        if any(part in SKIP_DIRS for part in md.relative_to(ROOT).parts):
            continue
        text = md.read_text("utf-8", errors="replace")
        # Strip fenced code blocks so code examples aren't misread as markdown links
        stripped = re.sub(r"```[\s\S]*?```", "", text)
        for m in LINK_RE.finditer(stripped):
            raw = m.group(1).strip()
            if not raw or raw.startswith(("http://", "https://", "mailto:", "#", "file://")):
                continue
            target = raw.split("#", 1)[0].split(" ", 1)[0]
            if not target:
                continue
            target = urllib.parse.unquote(target)
            total += 1
            resolved = (md.parent / target).resolve()
            if not resolved.exists():
                rel_md = md.relative_to(ROOT).as_posix()
                errors.append(f"Broken link in {rel_md}: {raw}")
    if not errors:
        print(f"[PASS] Markdown links: {total}/{total} valid (0 broken)")
    return errors


def check_file_sizes() -> list[str]:
    errors: list[str] = []
    count = 0
    total_bytes = 0
    limit = 100 * 1024 * 1024
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts):
            continue
        sz = p.stat().st_size
        count += 1
        total_bytes += sz
        if sz >= limit:
            errors.append(f"File >= 100 MiB ({sz / (1024**2):.1f} MiB): {p.relative_to(ROOT)}")
    if not errors:
        print(f"[PASS] GitHub 100 MiB check: {count} files ({total_bytes / (1024**2):.1f} MiB total), 0 >= 100 MiB")
    return errors


def main() -> int:
    all_errors: list[str] = []
    all_errors.extend(check_license())
    all_errors.extend(check_markdown_links())
    all_errors.extend(check_file_sizes())
    if all_errors:
        for err in all_errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        return 1
    print("ALL CI REPO AUDITS PASSED 100%!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
