"""Windows WebDAV virtual-drive mounting helpers (UAC split-token safe + WebClient checks).

Handles the three real-world Windows 10/11 quirks discovered on live hardware:
  1. UAC split-token visibility: when running as Administrator (required to read raw
     `\\\\.\\PhysicalDriveN` caddy drives), mapping `R:` via `net use` only exposes it to
     elevated processes. Using `runas /trustlevel:0x20000` maps `R:` in the standard
     desktop token so Windows File Explorer sees `R:\\` immediately!
  2. Built-in `WebClient` service: often stopped (Manual) by default on Windows 10/11;
     starts it automatically when elevated so `net use R: http://127.0.0.1:8089/` succeeds.
  3. Windows WebClient `FileSizeLimitInBytes`: defaults to 50 MB in Explorer unless raised;
     checked read-only so we can warn clearly before copying large files over `R:\\`.
"""

from __future__ import annotations

import ctypes
import platform
import subprocess


def is_windows_admin() -> bool:
    if platform.system() != "Windows":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def normalize_drive_letter(raw: str, default: str = "R:") -> str:
    cleaned = (raw or "").strip().strip('"').strip("'").rstrip("\\").upper()
    if not cleaned:
        cleaned = default
    if len(cleaned) == 1 and cleaned.isalpha():
        cleaned += ":"
    if len(cleaned) != 2 or not cleaned[0].isalpha() or cleaned[1] != ":":
        raise ValueError(f"Invalid Windows drive letter: {raw!r} (expected e.g. R:)")
    return cleaned


def ensure_webclient_running() -> tuple[bool, str]:
    """Ensure the built-in Windows `WebClient` service is running (best effort)."""
    if platform.system() != "Windows":
        return False, "Not running on Windows"
    try:
        q = subprocess.run(["sc", "query", "WebClient"], capture_output=True, text=True, timeout=8)
        if "RUNNING" in (q.stdout or "").upper():
            return True, "WebClient service already running"
        st = subprocess.run(["sc", "start", "WebClient"], capture_output=True, text=True, timeout=12)
        out = f"{st.stdout} {st.stderr}".strip()
        if st.returncode == 0 or "RUNNING" in out.upper() or "1056" in out:
            return True, "Started Windows WebClient service"
        return False, out or f"sc start WebClient exited {st.returncode}"
    except Exception as exc:
        return False, str(exc)


def get_webclient_file_size_limit_bytes() -> int | None:
    """Read `WebClient\\Parameters\\FileSizeLimitInBytes` (read-only) on Windows."""
    if platform.system() != "Windows":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Services\WebClient\Parameters",
            0,
            winreg.KEY_READ,
        ) as key:
            val, _rtype = winreg.QueryValueEx(key, "FileSizeLimitInBytes")
            return int(val)
    except Exception:
        return None


def map_windows_drive(drive_letter: str, url: str) -> tuple[bool, str]:
    """Map a read-only WebDAV URL to a Windows drive letter visible in File Explorer."""
    if platform.system() != "Windows":
        return False, "Drive-letter mapping is Windows-only"
    drv = normalize_drive_letter(drive_letter)
    ensure_webclient_running()

    # Clear any stale mapping first so re-mounting never fails with Error 85
    unmap_windows_drive(drv)

    errors: list[str] = []
    # When running elevated, map in the non-elevated desktop token so File Explorer sees R:\
    if is_windows_admin():
        unpriv = subprocess.run(
            ["runas", "/trustlevel:0x20000", f"cmd.exe /c net use {drv} {url}"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if unpriv.returncode == 0:
            # Also map in elevated token silently so admin terminals can access it too
            subprocess.run(["net", "use", drv, url], capture_output=True, text=True, timeout=10)
            return True, ""
        msg = (unpriv.stderr or unpriv.stdout or "").strip()
        if msg:
            errors.append(f"desktop-token: {msg}")

    res = subprocess.run(["net", "use", drv, url], capture_output=True, text=True, timeout=15)
    if res.returncode == 0:
        return True, ""
    msg = (res.stderr or res.stdout or "").strip()
    if msg:
        errors.append(msg)
    return False, "; ".join(errors) or f"net use {drv} failed (code {res.returncode})"


def unmap_windows_drive(drive_letter: str) -> None:
    """Cleanly remove a mapped Windows WebDAV drive letter from both UAC tokens."""
    if platform.system() != "Windows":
        return
    try:
        drv = normalize_drive_letter(drive_letter)
    except ValueError:
        return
    if is_windows_admin():
        try:
            subprocess.run(
                ["runas", "/trustlevel:0x20000", f"cmd.exe /c net use {drv} /delete /y"],
                capture_output=True,
                text=True,
                timeout=10,
            )
        except Exception:
            pass
    try:
        subprocess.run(["net", "use", drv, "/delete", "/y"], capture_output=True, text=True, timeout=10)
    except Exception:
        pass
