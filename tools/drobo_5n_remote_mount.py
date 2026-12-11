#!/usr/bin/env python3
"""OpenDrobo SuperCompatible Universal Explorer Bridge — 5N, 5N2 & 5D (Strictly Read-Only, Zero Dependencies).

Browse and mount ANY foreign Drobo disk pack (`NTFS` or `ext4`!) directly in Windows File
Explorer (`R:\\`) or your browser (`http://127.0.0.1:8089/`) — across ALL THREE models:

  1. Drobo 5N or 5N2 (NAS, over Ethernet SSH — `--host <IP>`):
       Insert a Drobo 5D (`NTFS`) pack into your SuperCompatible 5N (`v2`/`v3`) or 5N2 (`v2`),
       then stream `/dev/sda` strictly read-only over SSH straight into Windows File Explorer `R:\\`!

  2. Drobo 5D (DAS, over USB 3.0 / Thunderbolt — `--das-auto` or `--local-file \\\\.\\PhysicalDriveN`):
       Insert a Drobo 5N or 5N2 (`ext4`) pack into your SuperCompatible 5D, click CANCEL on
       Windows' format prompt, then run Admin PowerShell with `--das-auto` to mount your 5N/5N2's
       `ext4` files directly into Windows File Explorer `R:\\` at USB 3.0 speed (~300 MB/s) —
       ZERO Linux, ZERO WSL2, and ZERO third-party drivers required!

Quick Start (Windows / macOS / Linux):
  # Drobo 5N or 5N2 holding a Drobo 5D (NTFS) pack:
  python tools/drobo_5n_remote_mount.py mount --host 192.168.0.21 --drive R:

  # Drobo 5D (USB 3.0 / TB) holding a Drobo 5N or 5N2 (ext4) pack (Run PowerShell as Admin!):
  python tools/drobo_5n_remote_mount.py list-das
  python tools/drobo_5n_remote_mount.py mount --das-auto --drive R:

  # Copy any file or whole folder straight to your PC (no 50 MB Windows WebDAV limit!):
  python tools/drobo_5n_remote_mount.py extract --host 192.168.0.21 /Recovery_Test D:\\Recovered
  python tools/drobo_5n_remote_mount.py extract --das-auto /Public D:\\Recovered5N

Provided AS-IS under GNU GPL-3.0 with NO warranty. Strictly read-only — never writes to disks.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import platform
import shlex
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

_TOOLS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _TOOLS_DIR.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from beyondraid.recovery.exfat import EXFAT_OEM_ID, ExFatVolume  # noqa: E402
from beyondraid.recovery.ext4 import Ext4Volume  # noqa: E402
from beyondraid.recovery.hfsplus import HFS_PLUS_SIG, HFS_WRAPPER_SIG, HFSX_SIG, HfsPlusVolume  # noqa: E402
from beyondraid.recovery.models import SECTOR_BYTES  # noqa: E402
from beyondraid.recovery.ntfs import NTFS_OEM_ID, NtfsVolume, parse_partitions  # noqa: E402
from beyondraid.recovery.pack import BeyondRaidError  # noqa: E402
from beyondraid.recovery.webdav_mount import ReadOnlyWebDavServer  # noqa: E402
from beyondraid.recovery import macos_mount, win_mount  # noqa: E402

READY_MARKER = b"READY_OPENDROBO_BLK\n"
DEFAULT_BLOCK_SIZE = 65536  # 64 KiB -> 64 TiB fits inside 32-bit block index!
DEFAULT_CACHE_BLOCKS = 1024  # 64 MiB in-memory LRU cache on PC


class RemoteBlockReader:
    """Thread-safe LRU-cached read-only block device adapter matching `BeyondRaidPack.read_lun()`."""

    def __init__(
        self,
        *,
        host: str | None = None,
        user: str = "root",
        device: str = "/dev/sda",
        port: int = 22,
        local_file: Path | None = None,
        block_size: int = DEFAULT_BLOCK_SIZE,
        cache_blocks: int = DEFAULT_CACHE_BLOCKS,
        ssh_bin: str = "ssh",
    ) -> None:
        self.host = host
        self.user = user
        self.device = device
        self.port = port
        self.local_file = local_file
        self.block_size = block_size
        self.cache_blocks = cache_blocks
        self.ssh_bin = ssh_bin

        self._lock = threading.Lock()
        self._cache: collections.OrderedDict[int, bytes] = collections.OrderedDict()
        self._proc: subprocess.Popen[bytes] | None = None
        self._fh = None
        self.remote_reads = 0
        self.cache_hits = 0

    def open(self) -> None:
        if self.local_file is not None:
            raw_path = str(self.local_file)
            is_raw_dev = raw_path.startswith("\\\\.\\") or raw_path.startswith("//./") or raw_path.startswith("/dev/rdisk")
            try:
                # Windows raw \\.\PhysicalDriveN and macOS /dev/rdiskN require unbuffered sector-aligned reads
                self._fh = open(raw_path, "rb", buffering=0 if is_raw_dev else -1)
            except PermissionError as exc:
                hint = (
                    "Run with `sudo` on macOS/Linux"
                    if platform.system() != "Windows"
                    else "Right-click PowerShell -> 'Run as administrator'"
                )
                raise PermissionError(
                    f"Access denied opening {raw_path!r}. {hint} "
                    "to read a raw Drobo 5D USB/Thunderbolt disk!"
                ) from exc
            return
        if not self.host:
            raise ValueError("Provide --host <5N_or_5N2_IP>, --das-auto (Drobo 5D USB/TB), or --local-file <path>")

        # Validate device path strictly (prevent shell injection)
        if not self.device.startswith("/dev/") or any(c in self.device for c in ";|&$`\"' \t\r\n"):
            raise ValueError(f"Refusing unsafe remote device path: {self.device!r}")

        remote_cmd = (
            f"echo READY_OPENDROBO_BLK; "
            f"while read s c; do "
            f"dd if={shlex.quote(self.device)} bs={self.block_size} skip=$s count=$c 2>/dev/null; "
            f"done"
        )
        cmd = [
            self.ssh_bin,
            "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ServerAliveInterval=15",
            "-p", str(self.port),
            f"{self.user}@{self.host}",
            remote_cmd,
        ]
        print(f"Connecting via SSH to {self.user}@{self.host}:{self.port} (reading {self.device} strictly read-only)...")
        print("(If prompted, enter your Drobo 5N SSH password — default on v2/v3 is 'opendrobo')")
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        assert self._proc.stdout is not None
        # Drain any pre-ready lines until READY_OPENDROBO_BLK
        deadline = time.monotonic() + 90.0
        buf = bytearray()
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"SSH exited early with code {self._proc.returncode}")
            ch = self._proc.stdout.read(1)
            if not ch:
                raise RuntimeError("SSH stream closed before READY banner (check password / SSH enabled)")
            buf += ch
            if buf.endswith(READY_MARKER):
                return
            if len(buf) > 16384:
                del buf[:-64]
        raise TimeoutError("Timed out waiting for SSH remote block reader READY banner")

    def close(self) -> None:
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
        if self._proc is not None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
            except OSError:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None

    def __enter__(self) -> RemoteBlockReader:
        self.open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _read_exact(self, n: int) -> bytes:
        assert self._proc is not None and self._proc.stdout is not None
        chunks = bytearray()
        while len(chunks) < n:
            part = self._proc.stdout.read(n - len(chunks))
            if not part:
                break
            chunks += part
        return bytes(chunks)

    def _fetch_blocks_locked(self, start_blk: int, count: int) -> list[bytes]:
        if self._fh is not None:
            self._fh.seek(start_blk * self.block_size)
            raw = self._fh.read(count * self.block_size)
        else:
            assert self._proc is not None and self._proc.stdin is not None
            if self._proc.poll() is not None:
                raise RuntimeError(f"SSH connection lost (exit code {self._proc.returncode})")
            req = f"{start_blk} {count}\n".encode("ascii")
            self._proc.stdin.write(req)
            self._proc.stdin.flush()
            raw = self._read_exact(count * self.block_size)

        self.remote_reads += 1
        blocks: list[bytes] = []
        for i in range(count):
            off = i * self.block_size
            blk = raw[off:off + self.block_size]
            if len(blk) < self.block_size:
                blk = blk + b"\x00" * (self.block_size - len(blk))
            blocks.append(blk)
            bidx = start_blk + i
            self._cache[bidx] = blk
            self._cache.move_to_end(bidx)
            while len(self._cache) > self.cache_blocks:
                self._cache.popitem(last=False)
        return blocks

    def read_lun(self, offset: int, length: int, lun_index: int = 0) -> bytes:
        """Duck-typed `BeyondRaidPack.read_lun()` interface for `NtfsVolume` & `Ext4Volume`."""
        _ = lun_index
        if length <= 0:
            return b""
        if offset < 0:
            raise BeyondRaidError(f"Negative offset {offset}")

        bs = self.block_size
        first_blk = offset // bs
        last_blk = (offset + length - 1) // bs

        out = bytearray()
        with self._lock:
            cur = first_blk
            while cur <= last_blk:
                if cur in self._cache:
                    blk = self._cache[cur]
                    self._cache.move_to_end(cur)
                    self.cache_hits += 1
                    cur_blocks = [blk]
                    next_cur = cur + 1
                else:
                    # Coalesce contiguous cache misses (up to 16 blocks = 1 MiB per SSH round-trip!)
                    run_end = cur
                    while run_end <= last_blk and run_end not in self._cache and (run_end - cur) < 16:
                        run_end += 1
                    cur_blocks = self._fetch_blocks_locked(cur, run_end - cur)
                    next_cur = run_end

                for i, blk in enumerate(cur_blocks):
                    bidx = cur + i
                    s = (offset - bidx * bs) if bidx == first_blk else 0
                    e = ((offset + length) - bidx * bs) if bidx == last_blk else bs
                    out += blk[s:e]
                cur = next_cur
        return bytes(out)


def discover_drobo_das_drives() -> list[dict[str, Any]]:
    """Strictly read-only detection of connected Drobo DAS (5D/5D3/Mini/5C/Gen3) USB/TB raw disks.

    Uses native Win32 `IOCTL_STORAGE_QUERY_PROPERTY` (`dashboard/web/drobo_das.py`) so discovery
    completes in <50 ms without PowerShell/WMI `Get-CimInstance` hanging on 64 TiB unformatted LUNs!
    """
    dash_web_dir = str(_REPO_ROOT / "dashboard" / "web")
    if dash_web_dir not in sys.path:
        sys.path.insert(0, dash_web_dir)
    try:
        import drobo_das  # type: ignore[import-not-found]

        raw_list = drobo_das.scan_local_das_drobos()
        found: list[dict[str, Any]] = []
        for entry in raw_list:
            dev = str(entry.get("raw_path") or entry.get("path") or "").replace("das://", "")
            if not dev:
                continue
            model = str(entry.get("model") or "Drobo DAS").strip()
            fw = str(entry.get("firmware") or "")
            label = f"{model} (FW {fw})" if fw and fw != "?" else model
            found.append({
                "device_id": dev,
                "model": label,
                "interface": "USB/Thunderbolt DAS",
                "size": 0,
            })
        return found
    except Exception:
        pass

    # macOS native diskutil discovery for USB/Thunderbolt Drobo DAS units
    if platform.system() == "Darwin":
        return macos_mount.discover_macos_drobo_das_drives()

    # Fallback: PowerShell WMI (only if drobo_das module is unavailable)
    if platform.system() != "Windows":
        return []
    ps_cmd = (
        "Get-CimInstance Win32_DiskDrive | "
        "Select-Object DeviceID, Model, InterfaceType, Size, MediaType | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_cmd],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return []
    parsed = json.loads(proc.stdout)
    rows = parsed if isinstance(parsed, list) else [parsed]
    found_ps: list[dict[str, Any]] = []
    for r in rows:
        model = str(r.get("Model") or "")
        dev = str(r.get("DeviceID") or "")
        if not dev:
            continue
        if "drobo" in model.lower() or "trusted mass storage" in model.lower():
            found_ps.append({
                "device_id": dev,
                "model": model.strip(),
                "interface": str(r.get("InterfaceType") or ""),
                "size": int(r.get("Size") or 0),
            })
    return found_ps


AnyRemoteVolume = NtfsVolume | Ext4Volume | HfsPlusVolume | ExFatVolume


def _probe_fs_at(reader: RemoteBlockReader, offset: int, loc_label: str) -> tuple[AnyRemoteVolume, str] | None:
    head = reader.read_lun(offset, 2048)
    if len(head) >= 512 and head[3:11] == NTFS_OEM_ID:
        vol = NtfsVolume(reader, offset)  # type: ignore[arg-type]
        return vol, f"NTFS ({loc_label}, label={vol.volume_label or 'unnamed'})"
    if len(head) >= 512 and head[3:11] == EXFAT_OEM_ID:
        vol_x = ExFatVolume(reader, offset)  # type: ignore[arg-type]
        return vol_x, f"exFAT ({loc_label}, label={vol_x.volume_label or 'unnamed'})"
    if len(head) >= 1024 + 0x3A and int.from_bytes(head[1024 + 0x38 : 1024 + 0x3A], "little") == 0xEF53:
        vol_e = Ext4Volume(reader, offset)  # type: ignore[arg-type]
        return vol_e, f"ext4 ({loc_label}, label={vol_e.volume_label or 'unnamed'})"
    if len(head) >= 1026 and head[1024:1026] in (HFS_PLUS_SIG, HFSX_SIG, HFS_WRAPPER_SIG):
        try:
            vol_h = HfsPlusVolume(reader, offset)  # type: ignore[arg-type]
            return vol_h, f"{vol_h.fs_type} ({loc_label}, label={vol_h.volume_label or 'unnamed'})"
        except BeyondRaidError:
            pass
    return None


def open_remote_volume(reader: RemoteBlockReader) -> tuple[AnyRemoteVolume, str]:
    """Auto-detect NTFS, ext4, HFS+/HFSX, or exFAT at offset 0 or via GPT/MBR (`/dev/sda`)."""
    direct = _probe_fs_at(reader, 0, "direct partition")
    if direct is not None:
        return direct

    parts = parse_partitions(reader)  # type: ignore[arg-type]
    for p in parts:
        found = _probe_fs_at(reader, p.start_byte, f"part #{p.index} @ LBA {p.first_lba}")
        if found is not None:
            return found

    raise BeyondRaidError(
        "No NTFS, ext4, HFS+/HFSX, or exFAT filesystem found! Try --device /dev/sda2 (5D) or --device /dev/sda (whole disk)."
    )


def _fmt_size(n: int) -> str:
    f = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if f < 1024.0 or unit == "TiB":
            return f"{f:6.1f} {unit}" if unit != "B" else f"{int(f):6d} B"
        f /= 1024.0
    return f"{n} B"


def _extract_recursive(vol: NtfsVolume | Ext4Volume, remote_path: str, dest: Path) -> tuple[int, int]:
    """Copy a file or entire folder tree strictly read-only to local disk."""
    inode = vol.resolve_path(remote_path)
    if inode.is_file:
        dest.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with open(dest, "wb") as fh:
            for chunk in vol.iter_file_chunks(inode):
                fh.write(chunk)
                written += len(chunk)
        print(f"  [FILE] {remote_path} -> {dest} ({_fmt_size(written).strip()})")
        return 1, written

    if inode.is_dir:
        dest.mkdir(parents=True, exist_ok=True)
        files_n, bytes_n = 0, 0
        for ent in vol.read_dir(inode.ino):
            if ent.name in (".", "..") or ent.name.startswith("$"):
                continue
            sub_r = (remote_path.rstrip("/") + "/" + ent.name) if remote_path != "/" else ("/" + ent.name)
            f_add, b_add = _extract_recursive(vol, sub_r, dest / ent.name)
            files_n += f_add
            bytes_n += b_add
        return files_n, bytes_n

    return 0, 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="OpenDrobo SuperCompatible Universal Explorer Bridge (5N / 5N2 over SSH + 5D over USB 3.0 / TB!)"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list-das", help="List connected Drobo 5D / DAS USB/Thunderbolt raw disks on Windows")

    def _add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--host", type=str, help="Drobo 5N or 5N2 IP address (e.g. 192.168.0.21)")
        p.add_argument("--user", type=str, default="root", help="SSH username (default: root)")
        p.add_argument("--port", type=int, default=22, help="SSH port (default: 22)")
        p.add_argument("--device", type=str, default="/dev/sda", help="Remote block device on 5N/5N2 (default: /dev/sda auto-detects GPT NTFS/ext4)")
        p.add_argument("--das-auto", action="store_true", help="Auto-detect a connected Drobo 5D USB/Thunderbolt raw disk on Windows (Run as Admin!)")
        p.add_argument("--local-file", type=Path, help="Local raw image or Windows raw disk (e.g. \\\\.\\PhysicalDrive4)")

    p_ls = sub.add_parser("ls", help="List folders and files on the Drobo disk pack")
    _add_common(p_ls)
    p_ls.add_argument("path", nargs="?", default="/", help="Folder path to list (default: /)")

    p_ex = sub.add_parser("extract", help="Copy a file or folder tree to your PC (no 50 MB WebDAV limit!)")
    _add_common(p_ex)
    p_ex.add_argument("remote_path", help="File or folder path inside the pack (e.g. /Recovery_Test or /Public)")
    p_ex.add_argument("dest", type=Path, help="Local destination file or folder path")

    p_mt = sub.add_parser("mount", help="Mount read-only in Windows Explorer (R:\\), macOS Finder (/Volumes/OpenDrobo), + Browser!")
    _add_common(p_mt)
    p_mt.add_argument("--drive", type=str, default="R:", help="Windows drive letter (default: R:, or 'none' for browser-only)")
    p_mt.add_argument("--mount-point", type=str, default="auto", help="macOS Finder mount path (default: auto -> /Volumes/OpenDrobo, or 'none')")
    p_mt.add_argument("--http-port", type=int, default=8089, help="Localhost WebDAV/HTTP port (default: 8089)")
    p_mt.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")

    args = parser.parse_args(argv)

    if args.cmd == "list-das":
        found = discover_drobo_das_drives()
        if not found:
            print("No connected Drobo DAS (5D/5D3/Mini/5C) USB/Thunderbolt raw disks detected.")
            print("(Ensure your Drobo 5D is powered on with a pack loaded; click CANCEL if Windows asks to format!)")
            return 1
        print("Detected Drobo DAS Raw Disk(s):")
        for d in found:
            print(f"  {d['device_id']:<20}  {d['model']:<30}  [{d['interface']}]  {_fmt_size(d['size']).strip()}")
        return 0

    local_target = args.local_file
    if args.das_auto:
        found = discover_drobo_das_drives()
        if not found:
            print("ERROR: No connected Drobo 5D / DAS USB/Thunderbolt disk detected!", file=sys.stderr)
            print("Tip: plug in your SuperCompatible 5D, click CANCEL on any Windows format popup, and re-run as Admin.", file=sys.stderr)
            return 2
        local_target = Path(found[0]["device_id"])
        print(f"Auto-detected Drobo DAS: {found[0]['device_id']} ({found[0]['model']}, {_fmt_size(found[0]['size']).strip()})")

    with RemoteBlockReader(
        host=args.host,
        user=args.user,
        device=args.device,
        port=args.port,
        local_file=local_target,
    ) as reader:
        vol, desc = open_remote_volume(reader)
        print(f"[OK] Mounted strictly READ-ONLY: {desc}")

        if args.cmd == "ls":
            target_inode = vol.resolve_path(args.path)
            entries = vol.read_dir(target_inode.ino)
            print(f"\nContents of {args.path}:")
            for ent in entries:
                if ent.name in (".", ".."):
                    continue
                try:
                    ino = vol.read_inode(ent.ino)
                    kind = "<DIR> " if ino.is_dir else "      "
                    sz = "" if ino.is_dir else _fmt_size(ino.size)
                except Exception:
                    kind, sz = "      ", ""
                print(f"  {kind} {sz:>12}  {ent.name}")
            return 0

        if args.cmd == "extract":
            t0 = time.monotonic()
            fn, bn = _extract_recursive(vol, args.remote_path, args.dest)
            dt = max(0.01, time.monotonic() - t0)
            print(f"\n[DONE] Copied {fn:,} file(s) ({_fmt_size(bn).strip()}) in {dt:.1f}s ({(bn/1048576)/dt:.1f} MiB/s)")
            return 0

        if args.cmd == "mount":
            label = f"Drobo5N-Remote ({vol.volume_label or '5D-Pack'})"
            srv = ReadOnlyWebDavServer(vol, host="127.0.0.1", port=args.http_port, volume_label=label, log_cb=print)
            srv.start()
            mapped_drive: str | None = None
            macos_mp: str | None = None
            try:
                if platform.system() == "Windows" and args.drive.lower() != "none":
                    dl = win_mount.normalize_drive_letter(args.drive)
                    ok_wc, wc_msg = win_mount.ensure_webclient_running()
                    print(f"WebClient: {wc_msg}")
                    if ok_wc:
                        ok_m, m_msg = win_mount.map_windows_drive(dl, srv.url)
                        print(m_msg)
                        if ok_m:
                            mapped_drive = dl
                            try:
                                os.startfile(dl + "\\")  # type: ignore[attr-defined]
                            except Exception:
                                pass
                    else:
                        print(f"(Tip: start Windows 'WebClient' service or run as Admin to map {dl}; browser works immediately!)")
                elif platform.system() == "Darwin" and args.mount_point.lower() != "none":
                    req_mp = None if args.mount_point.lower() in ("", "auto") else args.mount_point
                    ok_mac, mp_used, mac_msg = macos_mount.mount_macos_webdav(srv.url, req_mp, open_finder=True)
                    print(mac_msg)
                    if ok_mac:
                        macos_mp = mp_used
                print(f"\n>>> Browse in Browser (no 50 MB limit for videos!): {srv.url}")
                if mapped_drive:
                    print(f">>> Browse in Windows File Explorer (Read-Only):   {mapped_drive}\\")
                if macos_mp:
                    print(f">>> Browse in macOS Finder (Read-Only):            {macos_mp}")
                print(">>> Press Ctrl+C when done to cleanly unmount and disconnect.\n")
                if not args.no_browser:
                    webbrowser.open(srv.url)
                while True:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                print("\nStopping read-only server and unmounting...")
            finally:
                if mapped_drive and platform.system() == "Windows":
                    win_mount.unmap_windows_drive(mapped_drive)
                if macos_mp and platform.system() == "Darwin":
                    macos_mount.unmount_macos_webdav(macos_mp)
                srv.stop()
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
