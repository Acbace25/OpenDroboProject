#!/usr/bin/env python3
"""OpenDrobo Modern Protocol Kit — Zero-Dependency Directory-to-WebDAV Bridge.

Exposes any mounted legacy Drobo directory (DroboShare, Drobo FS, B800fs, or local
recovery folder) over modern HTTP/1.1 + RFC-4918 WebDAV with HTTP `Range:` streaming
so Windows 11 24H2+, macOS Sequoia, and Linux clients can browse/stream files without
enabling insecure SMBv1 on the workstation.

Security defaults:
  - Binds to `127.0.0.1` by default; non-loopback `--bind` requires a Bearer token
    (auto-generated if omitted) unless `--no-auth` is explicitly passed.
  - Strictly enforces path-traversal containment inside `--root`.
  - Defaults to `--read-only` (blocks PUT/DELETE/MKCOL/MOVE unless `--read-write`).

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import argparse
import hmac
import html
import mimetypes
import os
import secrets
import sys
import urllib.parse
from datetime import datetime, timezone
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape


def _resolve_contained(root: Path, url_path: str) -> Path | None:
    rel = urllib.parse.unquote(url_path.split("?", 1)[0]).lstrip("/")
    cand = (root / rel).resolve()
    try:
        cand.relative_to(root.resolve())
    except ValueError:
        return None
    return cand


def _fmt_iso8601(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_bridge_server(
    root: Path,
    *,
    bind: str = "127.0.0.1",
    port: int = 8088,
    read_only: bool = True,
    token: str | None = None,
) -> ThreadingHTTPServer:
    root_resolved = root.resolve()

    class BridgeHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: object) -> None:
            return

        def _check_auth(self) -> bool:
            if not token:
                return True
            auth = self.headers.get("Authorization", "")
            expected = f"Bearer {token}"
            if hmac.compare_digest(auth.encode("utf-8"), expected.encode("utf-8")):
                return True
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Bearer realm="OpenDrobo-WebDAV"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        def _send_bytes(self, status: int, body: bytes, ctype: str, extra: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if extra:
                for k, v in extra.items():
                    self.send_header(k, v)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def do_OPTIONS(self) -> None:
            if not self._check_auth():
                return
            allow = "OPTIONS, GET, HEAD, PROPFIND" if read_only else "OPTIONS, GET, HEAD, PROPFIND, PUT, DELETE, MKCOL"
            self._send_bytes(200, b"", "text/plain", {"DAV": "1", "Allow": allow, "MS-Author-Via": "DAV"})

        def do_PROPFIND(self) -> None:
            if not self._check_auth():
                return
            target = _resolve_contained(root_resolved, self.path)
            if target is None or not target.exists():
                self._send_bytes(404, b"Not Found", "text/plain")
                return
            depth = self.headers.get("Depth", "1").strip()
            entries = [target]
            if target.is_dir() and depth != "0":
                entries.extend(sorted(target.iterdir(), key=lambda p: p.name.lower()))
            parts = ['<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:">']
            for ent in entries:
                rel = ent.relative_to(root_resolved).as_posix()
                href = "/" + urllib.parse.quote(rel)
                if ent.is_dir() and not href.endswith("/"):
                    href += "/"
                st = ent.stat()
                rtype = "<D:collection/>" if ent.is_dir() else ""
                clen = "" if ent.is_dir() else f"<D:getcontentlength>{st.st_size}</D:getcontentlength>"
                parts.append(
                    f"<D:response><D:href>{xml_escape(href)}</D:href>"
                    f"<D:propstat><D:prop>"
                    f"<D:displayname>{xml_escape(ent.name or '/')}</D:displayname>"
                    f"<D:resourcetype>{rtype}</D:resourcetype>"
                    f"{clen}"
                    f"<D:getlastmodified>{formatdate(st.st_mtime, usegmt=True)}</D:getlastmodified>"
                    f"<D:creationdate>{_fmt_iso8601(st.st_mtime)}</D:creationdate>"
                    f"</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
                )
            parts.append("</D:multistatus>")
            body = "".join(parts).encode("utf-8")
            self._send_bytes(207, body, "application/xml; charset=utf-8")

        def do_HEAD(self) -> None:
            self._serve_get(head_only=True)

        def do_GET(self) -> None:
            self._serve_get(head_only=False)

        def _serve_get(self, *, head_only: bool) -> None:
            if not self._check_auth():
                return
            target = _resolve_contained(root_resolved, self.path)
            if target is None or not target.exists():
                self._send_bytes(404, b"Not Found", "text/plain")
                return
            if target.is_dir():
                items = []
                for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                    rel = child.relative_to(root_resolved).as_posix()
                    href = "/" + urllib.parse.quote(rel) + ("/" if child.is_dir() else "")
                    label = html.escape(child.name + ("/" if child.is_dir() else ""))
                    items.append(f'<li><a href="{href}">{label}</a></li>')
                page = (
                    "<!doctype html><html><head><meta charset='utf-8'><title>OpenDrobo WebDAV Bridge</title></head>"
                    f"<body><h2>OpenDrobo Modern Bridge — {html.escape(self.path)}</h2><ul>{''.join(items)}</ul></body></html>"
                ).encode("utf-8")
                self._send_bytes(200, b"" if head_only else page, "text/html; charset=utf-8")
                return

            st = target.stat()
            size = st.st_size
            ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            start, end = 0, size - 1
            status = 200
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes=") and size > 0:
                spec = rng[6:].split(",", 1)[0].strip()
                if "-" in spec:
                    a, b = spec.split("-", 1)
                    try:
                        start = int(a) if a else max(0, size - int(b))
                        end = int(b) if (a and b) else size - 1
                        if 0 <= start <= end < size:
                            status = 206
                        else:
                            self._send_bytes(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                            return
                    except ValueError:
                        pass
            length = max(0, end - start + 1) if size > 0 else 0
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Last-Modified", formatdate(st.st_mtime, usegmt=True))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if head_only or length == 0:
                return
            with target.open("rb") as fh:
                fh.seek(start)
                rem = length
                while rem > 0:
                    chunk = fh.read(min(65536, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)

        def do_PUT(self) -> None:
            if not self._check_auth():
                return
            if read_only:
                self._send_bytes(405, b"Read-Only Bridge", "text/plain")
                return
            target = _resolve_contained(root_resolved, self.path)
            if target is None:
                self._send_bytes(403, b"Forbidden", "text/plain")
                return
            clen = int(self.headers.get("Content-Length", "0"))
            data = self.rfile.read(clen) if clen > 0 else b""
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            self._send_bytes(201, b"", "text/plain")

    return ThreadingHTTPServer((bind, port), BridgeHandler)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="OpenDrobo Modern Protocol Kit — Directory-to-WebDAV Bridge")
    ap.add_argument("--root", required=True, type=Path, help="Mounted legacy Drobo directory to expose")
    ap.add_argument("--bind", default="127.0.0.1", help="Bind IP (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8088, help="TCP port (default 8088)")
    ap.add_argument("--read-write", action="store_true", help="Allow PUT uploads (default read-only)")
    ap.add_argument("--token", default="", help="Bearer auth token (auto-generated on non-loopback bind)")
    ap.add_argument("--no-auth", action="store_true", help="Explicitly disable token auth on non-loopback bind")
    args = ap.parse_args(argv)

    token: str | None = args.token or None
    if args.bind not in ("127.0.0.1", "localhost", "::1") and not token and not args.no_auth:
        token = secrets.token_urlsafe(24)
        print(f"[SECURITY] Generated Bearer token for non-loopback bind: {token}")

    srv = make_bridge_server(args.root, bind=args.bind, port=args.port, read_only=not args.read_write, token=token)
    print(f"[OK] OpenDrobo Modern WebDAV Bridge serving {args.root.resolve()} on http://{args.bind}:{args.port} "
          f"({'RW' if args.read_write else 'RO'})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
