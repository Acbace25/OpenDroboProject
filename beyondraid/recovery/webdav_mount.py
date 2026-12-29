"""Stage 4A — Zero-driver strictly Read-Only WebDAV Virtual Drive server.

Exposes any recovered BeyondRAID `ext4` or `NTFS` volume over localhost HTTP/WebDAV
(RFC 4918) using 100% Python stdlib — allowing Windows 10/11 File Explorer to mount even
a Linux `ext4` Drobo 5N pack (or `NTFS` Drobo 5D pack!) as a **native read-only drive
letter (`R:\\`)** with ZERO third-party drivers, ZERO WSL, and ZERO Administrator rights:

    net use R: http://127.0.0.1:8089/

Also works cleanly in macOS Finder (`Cmd+K -> http://127.0.0.1:8089/`), Linux (`davfs2` /
`gio mount dav://127.0.0.1:8089/`), and any web browser (read-only HTML index + Range streaming).

ALL write/modify HTTP/WebDAV verbs (`PUT`, `DELETE`, `MKCOL`, `MOVE`, `COPY`, `PROPPATCH`)
are strictly rejected with `403 Forbidden`.
"""

from __future__ import annotations

import html
import mimetypes
import posixpath
import sys
import threading
import urllib.parse
from datetime import datetime, timezone
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from xml.sax.saxutils import escape as xml_escape

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    __package__ = "beyondraid.recovery"

from .exfat import ExFatVolume
from .ext4 import Ext4Volume
from .hfsplus import HfsPlusVolume
from .ntfs import NtfsVolume

_EPOCH_HTTP = formatdate(0, usegmt=True)


def _norm_dav_path(raw_path: str) -> str:
    parsed = urllib.parse.urlsplit(raw_path).path
    decoded = urllib.parse.unquote(parsed)
    norm = posixpath.normpath("/" + decoded.lstrip("/"))
    if not norm.startswith("/"):
        norm = "/"
    return norm


def _href_for(path: str, is_dir: bool) -> str:
    parts = [urllib.parse.quote(p, safe="") for p in path.split("/") if p]
    href = "/" + "/".join(parts)
    if is_dir and not href.endswith("/"):
        href += "/"
    return href


def _format_timestamps(mtime: int) -> tuple[str, str]:
    """Return `(iso8601_utc, rfc1123_http)` strings for a Unix epoch timestamp."""
    if not mtime or mtime < 0:
        return ("1970-01-01T00:00:00Z", _EPOCH_HTTP)
    try:
        iso = datetime.fromtimestamp(mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return (iso, formatdate(mtime, usegmt=True))
    except (OverflowError, OSError, ValueError):
        return ("1970-01-01T00:00:00Z", _EPOCH_HTTP)


def _dav_response_xml(path: str, name: str, is_dir: bool, size: int, ino: int, mtime: int = 0) -> str:
    href = xml_escape(_href_for(path, is_dir))
    disp = xml_escape(name or "OpenDrobo")
    etag = xml_escape(f'"{ino}-{size}-{mtime}"')
    iso_ts, http_ts = _format_timestamps(mtime)
    win32_attr = "00000011" if is_dir else "00000001"
    if is_dir:
        res_type = "<D:resourcetype><D:collection/></D:resourcetype>"
        len_xml = ""
        ctype_xml = ""
    else:
        res_type = "<D:resourcetype/>"
        len_xml = f"<D:getcontentlength>{size}</D:getcontentlength>"
        ctype, _ = mimetypes.guess_type(name)
        ctype_xml = f"<D:getcontenttype>{xml_escape(ctype or 'application/octet-stream')}</D:getcontenttype>"
    return (
        "<D:response>"
        f"<D:href>{href}</D:href>"
        "<D:propstat><D:prop>"
        f"<D:displayname>{disp}</D:displayname>"
        f"{res_type}{len_xml}{ctype_xml}"
        f"<D:creationdate>{iso_ts}</D:creationdate>"
        f"<D:getlastmodified>{http_ts}</D:getlastmodified>"
        f"<D:getetag>{etag}</D:getetag>"
        "<D:ishidden>0</D:ishidden>"
        "<D:isreadonly>1</D:isreadonly>"
        f'<Z:Win32FileAttributes xmlns:Z="urn:schemas-microsoft-com:">{win32_attr}</Z:Win32FileAttributes>'
        "</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat>"
        "</D:response>"
    )


class ReadOnlyWebDavServer:
    """Thread-safe zero-driver Read-Only WebDAV virtual drive for BeyondRAID volumes."""

    def __init__(
        self,
        volume: Ext4Volume | NtfsVolume | HfsPlusVolume | ExFatVolume,
        *,
        host: str = "127.0.0.1",
        port: int = 8089,
        volume_label: str = "OpenDrobo",
        log_cb: Callable[[str], None] | None = None,
    ) -> None:
        self.volume = volume
        self.host = host
        self.requested_port = port
        self.volume_label = volume_label
        self.log_cb = log_cb
        self._vol_lock = threading.Lock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.bound_port: int = 0
        self.bytes_served: int = 0

    def _log(self, msg: str) -> None:
        if self.log_cb is not None:
            self.log_cb(msg)

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.bound_port}/"

    def _read_file_slice(self, inode: Any, start: int, end_inclusive: int) -> bytes:
        """Read `[start..end_inclusive]` directly via O(log N)/extent seeking under lock."""
        want = end_inclusive - start + 1
        if want <= 0:
            return b""
        range_fn = getattr(self.volume, "read_file_range", None)
        if callable(range_fn):
            with self._vol_lock:
                return range_fn(inode, start, want)
        out = bytearray()
        pos = 0
        with self._vol_lock:
            for chunk in self.volume.iter_file_chunks(inode):
                clen = len(chunk)
                c_end = pos + clen
                if c_end <= start:
                    pos = c_end
                    continue
                if pos > end_inclusive:
                    break
                s_off = max(0, start - pos)
                e_off = min(clen, end_inclusive - pos + 1)
                out.extend(chunk[s_off:e_off])
                pos = c_end
                if len(out) >= want:
                    break
        return bytes(out)

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        parent = self

        class _DavHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def handle(self) -> None:
                try:
                    super().handle()
                except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
                    pass

            def log_message(self, fmt: str, *args: Any) -> None:
                pass

            def _send_readonly_denied(self) -> None:
                body = b"OpenDrobo Virtual Drive is strictly READ-ONLY.\n"
                self.send_response(403, "Forbidden")
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_PUT(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_DELETE(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_MKCOL(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_MOVE(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_COPY(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_PROPPATCH(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_LOCK(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_UNLOCK(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_POST(self) -> None:  # noqa: N802
                self._send_readonly_denied()

            def do_OPTIONS(self) -> None:  # noqa: N802
                self.send_response(200, "OK")
                self.send_header("DAV", "1")
                self.send_header("Allow", "OPTIONS, GET, HEAD, PROPFIND")
                self.send_header("MS-Author-Via", "DAV")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_PROPFIND(self) -> None:  # noqa: N802
                clen = int(self.headers.get("Content-Length") or 0)
                if clen > 0:
                    _ = self.rfile.read(min(clen, 1024 * 1024))

                norm = _norm_dav_path(self.path)
                depth = (self.headers.get("Depth") or "1").strip().lower()
                if depth not in ("0", "1"):
                    depth = "1"

                try:
                    with parent._vol_lock:
                        inode = parent.volume.resolve_path(norm)
                        items: list[str] = [
                            _dav_response_xml(
                                norm,
                                parent.volume_label if norm == "/" else posixpath.basename(norm),
                                inode.is_dir,
                                0 if inode.is_dir else inode.size,
                                inode.ino,
                                getattr(inode, "mtime", 0),
                            )
                        ]
                        if inode.is_dir and depth == "1":
                            children = sorted(parent.volume.read_dir(inode.ino), key=lambda e: e.name.lower())
                            for ent in children:
                                try:
                                    c_ino = parent.volume.read_inode(ent.ino)
                                except Exception:
                                    continue
                                c_path = posixpath.join(norm, ent.name)
                                items.append(
                                    _dav_response_xml(
                                        c_path,
                                        ent.name,
                                        c_ino.is_dir,
                                        0 if c_ino.is_dir else c_ino.size,
                                        c_ino.ino,
                                        getattr(c_ino, "mtime", 0),
                                    )
                                )
                except FileNotFoundError:
                    self.send_response(404, "Not Found")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                except Exception as exc:
                    err = f"BeyondRAID read error: {exc}\n".encode("utf-8")
                    self.send_response(500, "Internal Server Error")
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(err)))
                    self.end_headers()
                    self.wfile.write(err)
                    return

                xml_body = (
                    '<?xml version="1.0" encoding="utf-8"?>'
                    '<D:multistatus xmlns:D="DAV:">'
                    + "".join(items)
                    + "</D:multistatus>"
                ).encode("utf-8")
                self.send_response(207, "Multi-Status")
                self.send_header("Content-Type", "application/xml; charset=utf-8")
                self.send_header("Content-Length", str(len(xml_body)))
                self.end_headers()
                self.wfile.write(xml_body)

            def _serve_get_or_head(self, send_body: bool) -> None:
                norm = _norm_dav_path(self.path)
                try:
                    with parent._vol_lock:
                        inode = parent.volume.resolve_path(norm)
                        if inode.is_dir:
                            children = sorted(parent.volume.read_dir(inode.ino), key=lambda e: e.name.lower())
                            rows = []
                            if norm != "/":
                                parent_p = posixpath.dirname(norm.rstrip("/")) or "/"
                                rows.append(f'<li><a href="{html.escape(_href_for(parent_p, True))}">../</a></li>')
                            for ent in children:
                                try:
                                    c_ino = parent.volume.read_inode(ent.ino)
                                except Exception:
                                    continue
                                c_path = posixpath.join(norm, ent.name)
                                href = html.escape(_href_for(c_path, c_ino.is_dir))
                                label = html.escape(ent.name + ("/" if c_ino.is_dir else ""))
                                sz_txt = "" if c_ino.is_dir else f" <small>({c_ino.size:,} B)</small>"
                                rows.append(f'<li><a href="{href}">{label}</a>{sz_txt}</li>')
                            page = (
                                f"<!doctype html><html><head><meta charset='utf-8'>"
                                f"<title>OpenDrobo Read-Only — {html.escape(norm)}</title>"
                                f"<style>body{{font-family:system-ui,sans-serif;background:#0d121c;color:#e6edf7;padding:24px;}}"
                                f"a{{color:#38bdf8;text-decoration:none;}}a:hover{{text-decoration:underline;}}"
                                f"li{{margin:6px 0;}}</style></head><body>"
                                f"<h2>OpenDrobo Read-Only Virtual Drive: {html.escape(norm)}</h2>"
                                f"<ul>{''.join(rows)}</ul></body></html>"
                            ).encode("utf-8")
                            self.send_response(200, "OK")
                            self.send_header("Content-Type", "text/html; charset=utf-8")
                            self.send_header("Content-Length", str(len(page)))
                            self.end_headers()
                            if send_body:
                                self.wfile.write(page)
                            return
                except FileNotFoundError:
                    self.send_response(404, "Not Found")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                size = inode.size
                _, last_mod_http = _format_timestamps(getattr(inode, "mtime", 0))
                ctype, _ = mimetypes.guess_type(norm)
                ctype = ctype or "application/octet-stream"
                range_hdr = self.headers.get("Range")

                if range_hdr and range_hdr.lower().startswith("bytes=") and size > 0:
                    spec = range_hdr[6:].split(",", 1)[0].strip()
                    s_part, _, e_part = spec.partition("-")
                    try:
                        if s_part == "":
                            suffix = int(e_part)
                            start = max(0, size - suffix)
                            end = size - 1
                        else:
                            start = int(s_part)
                            end = int(e_part) if e_part else size - 1
                        if start < 0 or end < start or start >= size:
                            raise ValueError("Invalid range")
                        end = min(end, size - 1)
                    except ValueError:
                        self.send_response(416, "Range Not Satisfiable")
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return

                    part_len = end - start + 1
                    self.send_response(206, "Partial Content")
                    self.send_header("Content-Type", ctype)
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.send_header("Content-Length", str(part_len))
                    self.send_header("Last-Modified", last_mod_http)
                    self.end_headers()
                    if send_body:
                        data = parent._read_file_slice(inode, start, end)
                        self.wfile.write(data)
                        parent.bytes_served += len(data)
                    return

                self.send_response(200, "OK")
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(size))
                self.send_header("Last-Modified", last_mod_http)
                self.end_headers()
                if send_body and size > 0:
                    with parent._vol_lock:
                        for chunk in parent.volume.iter_file_chunks(inode):
                            self.wfile.write(chunk)
                            parent.bytes_served += len(chunk)

            def do_HEAD(self) -> None:  # noqa: N802
                self._serve_get_or_head(send_body=False)

            def do_GET(self) -> None:  # noqa: N802
                self._serve_get_or_head(send_body=True)

        return _DavHandler

    def start(self) -> int:
        httpd = ThreadingHTTPServer((self.host, self.requested_port), self._make_handler())
        httpd.daemon_threads = True
        self._httpd = httpd
        self.bound_port = int(httpd.server_address[1])
        self._thread = threading.Thread(target=httpd.serve_forever, name="OpenDrobo-WebDAV", daemon=True)
        self._thread.start()
        self._log(f"Read-only WebDAV virtual drive listening at {self.url}")
        return self.bound_port

    def stop(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def __enter__(self) -> ReadOnlyWebDavServer:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()