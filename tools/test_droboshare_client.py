"""Offline loopback tests for `tools/droboshare_client.py` (exact `sledd` v1.1.2 binary wire protocol)."""
from __future__ import annotations

import gzip
import io
import socket
import struct
import sys
import tarfile
import threading
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import droboshare_client as ds
import tds_pack as tp


def _make_valid_tds() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        data = b"#!/bin/sh\ndropbear\n"
        ti = tarfile.TarInfo("etc/init.sh")
        ti.size = len(data)
        ti.mode = 0o755
        tf.addfile(ti, io.BytesIO(data))
    rootfs_gz = gzip.compress(buf.getvalue(), 9, mtime=0)
    kbody = b"FAKE_LINUX_KERNEL" * 64
    hdr = bytearray(64)
    struct.pack_into(
        ">IIIIIIIBBBB",
        hdr,
        0,
        0x27051956,
        0,
        0,
        len(kbody),
        0x8000,
        0x8000,
        zlib.crc32(kbody) & 0xFFFFFFFF,
        5,
        2,
        2,
        0,
    )
    hdr[32:51] = b"Linux-2.6.12.6-arm1"
    struct.pack_into(">I", hdr, 4, zlib.crc32(bytes(hdr)) & 0xFFFFFFFF)
    return tp.build_tds(rootfs_gz, bytes(hdr) + kbody)


def _build_mock_esainfo(serial: str = "TDA091660649", firmware: str = "1.1.2") -> bytes:
    buf = bytearray(ds.ESAINFO_LEN)
    buf[0:7] = b"ESAINFO"
    struct.pack_into("<IH", buf, 8, 4, ds.ESAINFO_LEN)
    esaid = f"netesafake#{serial}".encode("ascii")
    buf[0x0E : 0x0E + len(esaid)] = esaid
    struct.pack_into("<I", buf, 0x326, 0xF4000000)
    fw_b = firmware.encode("ascii")
    buf[0xEC6 : 0xEC6 + len(fw_b)] = fw_b
    ser_b = serial.encode("ascii")
    buf[0x12E9 : 0x12E9 + len(ser_b)] = ser_b
    return bytes(buf)


class _MockSleddServer:
    """Faithful in-process mock of `sledd` UDP 5002 + TCP 5000 + TCP 5001."""

    def __init__(self, serial: str = "TDA091660649", firmware: str = "1.1.2") -> None:
        self.serial = serial
        self.firmware = firmware
        self.expected_esaid = f"netesafake#{serial}"
        self.stop_evt = threading.Event()
        self.udp_flags: int = 0
        self.flashed_bytes: bytes = b""
        self.set_time_ts: int | None = None

        self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_sock.bind(("127.0.0.1", 0))
        self.udp_port = self.udp_sock.getsockname()[1]

        self.notify_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.notify_srv.bind(("127.0.0.1", 0))
        self.notify_srv.listen(4)
        self.notify_port = self.notify_srv.getsockname()[1]

        self.cmd_srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.cmd_srv.bind(("127.0.0.1", 0))
        self.cmd_srv.listen(4)
        self.cmd_port = self.cmd_srv.getsockname()[1]

        self.threads = [
            threading.Thread(target=self._udp_loop, daemon=True),
            threading.Thread(target=self._notify_loop, daemon=True),
            threading.Thread(target=self._cmd_loop, daemon=True),
        ]
        for t in self.threads:
            t.start()

    def close(self) -> None:
        self.stop_evt.set()
        for s in (self.udp_sock, self.notify_srv, self.cmd_srv):
            try:
                s.close()
            except OSError:
                pass

    def _udp_loop(self) -> None:
        self.udp_sock.settimeout(0.2)
        while not self.stop_evt.is_set():
            try:
                data, _ = self.udp_sock.recvfrom(64)
            except OSError:
                continue
            if len(data) >= 18 and data[:8] == ds.MAGIC:
                _ip, _port, flags = struct.unpack(">IHI", data[8:18])
                self.udp_flags = flags

    def _notify_loop(self) -> None:
        self.notify_srv.settimeout(0.2)
        while not self.stop_evt.is_set():
            try:
                conn, _ = self.notify_srv.accept()
            except OSError:
                continue
            try:
                # Mirror real `SledNetAgent::run` (0x0d834): only push `netesafake#` if UDP flags bit 1 was set!
                if self.udp_flags & 0x02:
                    esainfo = _build_mock_esainfo(self.serial, self.firmware)
                    conn.sendall(ds.pack_header(0x01, len(esainfo)) + esainfo)
                conn.settimeout(1.0)
                while not self.stop_evt.is_set():
                    try:
                        if not conn.recv(16):
                            break
                    except socket.timeout:
                        continue
            except OSError:
                pass
            finally:
                conn.close()

    def _cmd_loop(self) -> None:
        self.cmd_srv.settimeout(0.2)
        while not self.stop_evt.is_set():
            try:
                conn, _ = self.cmd_srv.accept()
            except OSError:
                continue
            threading.Thread(target=self._handle_cmd_conn, args=(conn,), daemon=True).start()

    def _handle_cmd_conn(self, conn: socket.socket) -> None:
        conn.settimeout(3.0)
        try:
            # 1. Expect Login (type=0x07, len=220)
            mtype, _ver, _st, plen = ds.unpack_header(ds._recv_exact(conn, ds.HDR_LEN))
            body = ds._recv_exact(conn, plen)
            esaid = body[20:].split(b"\x00", 1)[0].decode("ascii", errors="ignore")
            if mtype != ds.MSG_LOGIN or plen < 220 or esaid != self.expected_esaid:
                conn.sendall(ds.pack_header(ds.MSG_REPLY_LOGIN, 0, status=0x05))
                return
            conn.sendall(ds.pack_header(ds.MSG_REPLY_LOGIN, 0, status=0x00))

            # 2. Command dispatch loop
            while not self.stop_evt.is_set():
                try:
                    hdr = ds._recv_exact(conn, ds.HDR_LEN)
                except (OSError, ds.DroboShareError):
                    break
                mtype, _ver, _st, plen = ds.unpack_header(hdr)
                payload = ds._recv_exact(conn, plen) if plen else b""
                if mtype != ds.MSG_SLED_CMD or not payload:
                    conn.sendall(ds.pack_header(ds.MSG_REPLY_SLED, 0, status=0x04))
                    continue
                cmd = payload[0]
                if cmd in (ds.CMD_GET_CONFIG_V2, ds.CMD_GET_CONFIG):
                    cfg = (
                        struct.pack(">IBB4B4B4B", 0, 2, 0, 192, 168, 0, 3, 255, 255, 255, 0, 192, 168, 0, 1)
                        + b"\x00DroboShare\x00WORKGROUP\x00"
                    )
                    conn.sendall(ds.pack_header(ds.MSG_REPLY_ESA, len(cfg), status=0x00) + cfg)
                elif cmd == ds.CMD_SET_TIME and len(payload) >= 7:
                    ts, _tz = struct.unpack(">IH", payload[1:7])
                    self.set_time_ts = ts
                    conn.sendall(ds.pack_header(ds.MSG_REPLY_ESA, 0, status=0x00))
                elif cmd == ds.CMD_UPDATE_SLEDWARE and len(payload) >= 9:
                    fsize = struct.unpack(">Q", payload[1:9])[0]
                    # Ready header (`type=0x84`, `status=0x01`)
                    conn.sendall(ds.pack_header(ds.MSG_REPLY_SLED, 0, status=0x01))
                    # Receive file xfer header + exact raw `.tds` bytes
                    _ft, _fv, _fs, xlen = ds.unpack_header(ds._recv_exact(conn, ds.HDR_LEN))
                    if xlen != fsize:
                        conn.sendall(ds.pack_header(ds.MSG_REPLY_ESA, 0, status=0x04))
                        continue
                    self.flashed_bytes = ds._recv_exact(conn, xlen)
                    # Verify DSIH header just like `verifySledUpgradeHeader`!
                    tp.parse_tds(self.flashed_bytes)
                    conn.sendall(ds.pack_header(ds.MSG_REPLY_ESA, 0, status=0x00))
                else:
                    conn.sendall(ds.pack_header(ds.MSG_REPLY_SLED, 0, status=0x04))
        finally:
            conn.close()


class TestDroboShareClient(unittest.TestCase):
    def test_full_protocol_connect_config_set_time_and_ota_tds_flash(self) -> None:
        srv = _MockSleddServer(serial="TDA091660649", firmware="1.1.2")
        self.addCleanup(srv.close)

        tds_raw = _make_valid_tds()
        progress_steps: list[int] = []
        with ds.DroboShareClient(
            "127.0.0.1",
            notify_port=srv.notify_port,
            cmd_port=srv.cmd_port,
            udp_port=srv.udp_port,
            timeout=2.0,
        ) as cli:
            assert cli.info is not None
            self.assertEqual(cli.info.esaid, "netesafake#TDA091660649")
            self.assertEqual(cli.info.serial, "TDA091660649")
            self.assertEqual(cli.info.firmware, "1.1.2")
            self.assertIn("DROBOAPPS", cli.info.ds_feature_names)
            self.assertEqual(cli.info.config.get("ip"), "192.168.0.3")
            self.assertEqual(cli.info.config.get("netbios_name"), "DroboShare")

            cli.set_time(1797156000)
            self.assertEqual(srv.set_time_ts, 1797156000)

            res = cli.flash_tds(tds_raw, progress_cb=lambda s, _t, _m: progress_steps.append(s))
            self.assertTrue(res["ok"])
            self.assertEqual(res["bytes_flashed"], len(tds_raw))
            self.assertEqual(srv.flashed_bytes, tds_raw)
            self.assertGreaterEqual(len(progress_steps), 3)

    def test_flash_rejects_corrupt_uimage_before_network(self) -> None:
        bad = bytearray(_make_valid_tds())
        bad[-10] ^= 0xFF  # Corrupt uImage payload CRC!
        cli = ds.DroboShareClient("127.0.0.1")
        with self.assertRaises(ds.DroboShareError):
            cli.flash_tds(bytes(bad))


if __name__ == "__main__":
    unittest.main()
