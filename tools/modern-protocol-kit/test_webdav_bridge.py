#!/usr/bin/env python3
"""Unit tests for tools/modern-protocol-kit/opendrobo_webdav_bridge.py."""

from __future__ import annotations

import http.client
import sys
import tempfile
import threading
import unittest
from pathlib import Path

_KIT_DIR = Path(__file__).resolve().parent
if str(_KIT_DIR) not in sys.path:
    sys.path.insert(0, str(_KIT_DIR))

import opendrobo_webdav_bridge as bridge  # noqa: E402


class TestModernWebDavBridge(unittest.TestCase):
    def test_propfind_range_auth_and_readonly_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "hello.bin").write_bytes(b"0123456789ABCDEF")
            srv = bridge.make_bridge_server(root, bind="127.0.0.1", port=0, read_only=True, token="secret123")
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                # 1. Missing token -> 401
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/hello.bin")
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 401)
                conn.close()

                hdrs = {"Authorization": "Bearer secret123"}

                # 2. PROPFIND -> 207 with hello.bin
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("PROPFIND", "/", headers={**hdrs, "Depth": "1"})
                r = conn.getresponse()
                body = r.read()
                self.assertEqual(r.status, 207)
                self.assertIn(b"hello.bin", body)
                conn.close()

                # 3. Range GET -> 206 exact slice
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/hello.bin", headers={**hdrs, "Range": "bytes=4-9"})
                r = conn.getresponse()
                body = r.read()
                self.assertEqual(r.status, 206)
                self.assertEqual(body, b"456789")
                conn.close()

                # 4. Path traversal -> 404
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/../../etc/passwd", headers=hdrs)
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 404)
                conn.close()

                # 5. PUT blocked on read-only -> 405
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("PUT", "/new.txt", body=b"abc", headers=hdrs)
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 405)
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()
                t.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
