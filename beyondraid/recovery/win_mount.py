"""Windows WebDAV virtual-drive mounting helpers (UAC split-token safe + WebClient checks).

Handles the three real-world Windows 10/11 quirks discovered on live hardware:
  1. UAC split-token visibility: when running as Administrator (required to read raw
     `\\\\.\\PhysicalDriveN` caddy drives), mapping `R:` via `net use` only exposes it to
     elevated processes. Running `net use` synchronously in the interactive desktop
     user's token (`/IT` scheduled task with `runas /trustlevel:0x20000` fallback) and
     calling `SHChangeNotify` makes `R:\\` appear in File Explorer immediately!
  2. Built-in `WebClient` service: often stopped (Manual) by default on Windows 10/11;
     starts it automatically when elevated so `net use R: http://127.0.0.1:8089/` succeeds.
  3. Windows WebClient `FileSizeLimitInBytes`: defaults to 50 MB in Explorer unless raised;
     checked read-only so we can warn clearly before copying large files over `R:\\`.
"""

from __future__ import annotations

import ctypes
import os
import platform
import subprocess
import time
import urllib.request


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
            time.sleep(0.5)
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


def _wait_for_server_ready(url: str, timeout: float = 5.0) -> None:
    """Ensure the local WebDAV server is accepting HTTP requests before `net use`."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            req = urllib.request.Request(url, method="OPTIONS")
            with urllib.request.urlopen(req, timeout=1.0):
                return
        except Exception:
            time.sleep(0.15)


def _get_interactive_username() -> str:
    """Resolve the logged-in desktop user (`DOMAIN\\User` or `User`) owning explorer.exe."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_ComputerSystem).UserName"],
            capture_output=True,
            text=True,
            timeout=6,
        )
        user = (out.stdout or "").strip()
        if user:
            return user
    except Exception:
        pass
    domain = os.environ.get("USERDOMAIN", "")
    user = os.environ.get("USERNAME", "")
    return f"{domain}\\{user}" if domain and user else user


def _run_in_desktop_session(cmd_line: str, timeout: float = 12.0) -> tuple[bool, str]:
    """Execute a command inside the non-elevated interactive desktop session and wait for it."""
    user = _get_interactive_username()
    if user:
        task_name = f"OpenDroboMount_{os.getpid()}"
        try:
            create = subprocess.run(
                [
                    "schtasks",
                    "/Create",
                    "/F",
                    "/TN",
                    task_name,
                    "/TR",
                    cmd_line,
                    "/SC",
                    "ONCE",
                    "/ST",
                    "00:00",
                    "/RU",
                    user,
                    "/IT",
                ],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if create.returncode == 0:
                run_res = subprocess.run(
                    ["schtasks", "/Run", "/TN", task_name],
                    capture_output=True,
                    text=True,
                    timeout=8,
                )
                deadline = time.monotonic() + timeout
                while time.monotonic() < deadline:
                    q = subprocess.run(
                        ["schtasks", "/Query", "/TN", task_name, "/FO", "LIST"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    if "Running" not in (q.stdout or ""):
                        break
                    time.sleep(0.25)
                subprocess.run(
                    ["schtasks", "/Delete", "/F", "/TN", task_name],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if run_res.returncode == 0:
                    return True, ""
        except Exception:
            try:
                subprocess.run(
                    ["schtasks", "/Delete", "/F", "/TN", task_name],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
            except Exception:
                pass

    # Fallback: runas /trustlevel:0x20000 (launches asynchronously, so wait briefly for completion)
    try:
        unpriv = subprocess.run(
            ["runas", "/trustlevel:0x20000", cmd_line],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if unpriv.returncode == 0:
            time.sleep(1.5)
            return True, ""
        return False, (unpriv.stderr or unpriv.stdout or "").strip()
    except Exception as exc:
        return False, str(exc)


def _notify_explorer_drive_change(drv: str, added: bool = True) -> None:
    """Broadcast SHChangeNotify so open File Explorer windows refresh immediately."""
    try:
        shell32 = ctypes.windll.shell32
        SHCNE_DRIVEADD = 0x00000100
        SHCNE_DRIVEREMOVED = 0x00000080
        SHCNF_PATHW = 0x0005
        event = SHCNE_DRIVEADD if added else SHCNE_DRIVEREMOVED
        shell32.SHChangeNotify(event, SHCNF_PATHW, ctypes.c_wchar_p(f"{drv}\\"), None)
    except Exception:
        pass


def map_windows_drive(drive_letter: str, url: str) -> tuple[bool, str]:
    """Map a read-only WebDAV URL to a Windows drive letter visible in File Explorer."""
    if platform.system() != "Windows":
        return False, "Drive-letter mapping is Windows-only"
    drv = normalize_drive_letter(drive_letter)
    ensure_webclient_running()
    _wait_for_server_ready(url)

    # Clear any stale mapping first so re-mounting never fails with Error 85
    unmap_windows_drive(drv)

    errors: list[str] = []
    # When running elevated, map in the non-elevated desktop token so File Explorer sees R:\
    if is_windows_admin():
        ok_desk, msg = _run_in_desktop_session(f"cmd.exe /c net use {drv} {url} /persistent:no")
        if not ok_desk and msg:
            errors.append(f"desktop-token: {msg}")

    # Also map in current token (handles non-admin runs AND lets admin terminals access R:\)
    res = subprocess.run(["net", "use", drv, url, "/persistent:no"], capture_output=True, text=True, timeout=15)
    if res.returncode == 0:
        _notify_explorer_drive_change(drv, added=True)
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
        _run_in_desktop_session(f"cmd.exe /c net use {drv} /delete /y", timeout=6.0)
    try:
        subprocess.run(["net", "use", drv, "/delete", "/y"], capture_output=True, text=True, timeout=10)
    except Exception:
        pass
    _notify_explorer_drive_change(drv, added=False)