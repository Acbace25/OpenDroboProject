"""Offline unit tests for Stage 4A: Read-Only NBD server, WebDAV virtual drive, and live-disk grouping."""

from __future__ import annotations

import io
import queue
import struct
import threading
import unittest

from beyondraid.recovery.live_disks import LiveBeyondRaidDisk, format_live_scan_report, group_live_disks
from beyondraid.recovery.models import DisHeader, RmmdHeader
from beyondraid.recovery.nbd import (
    IHAVEOPT,
    NBDMAGIC,
    NBD_CMD_DISC,
    NBD_CMD_FLUSH,
    NBD_CMD_READ,
    NBD_CMD_TRIM,
    NBD_CMD_WRITE,
    NBD_EPERM,
    NBD_FLAG_FIXED_NEWSTYLE,
    NBD_FLAG_NO_ZEROES,
    NBD_FLAG_READ_ONLY,
    NBD_INFO_EXPORT,
    NBD_OK,
    NBD_OPT_GO,
    NBD_OPT_LIST,
    NBD_REP_ACK,
    NBD_REP_INFO,
    NBD_REP_MAGIC,
    NBD_REP_SERVER,
    NBD_REQUEST_MAGIC,
    NBD_SIMPLE_REPLY_MAGIC,
    ReadOnlyNbdServer,
    _recv_exact,
)
from beyondraid.recovery.ntfs import NtfsVolume
from beyondraid.recovery.webdav_mount import ReadOnlyWebDavServer
from beyondraid.tests.test_ntfs import _MemPack, _build_synthetic_ntfs


class _DummyLunPack:
    """Minimal read-only BeyondRaidPack stub for fast NBD protocol unit testing."""

    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self.model = "Drobo 5N"
        self.pack_uuid = bytes.fromhex("0123456789abcdef")

        class _Lun:
            size_bytes = len(payload)

        self.luns = {0: _Lun()}

    def read_lun(self, offset: int, length: int, lun_index: int = 0) -> bytes:
        assert lun_index == 0
        return self._payload[offset : offset + length]


class _MemSocketEnd:
    """In-memory bidirectional socket-like endpoint (zero TCP ports needed)."""

    def __init__(self, rx: queue.Queue[bytes], tx: queue.Queue[bytes]) -> None:
        self._rx = rx
        self._tx = tx
        self._buf = bytearray()

    def setsockopt(self, *_args) -> None:
        pass

    def sendall(self, data: bytes) -> None:
        if data:
            self._tx.put(bytes(data))

    def recv(self, n: int) -> bytes:
        while not self._buf:
            chunk = self._rx.get(timeout=5.0)
            if not chunk:
                return b""
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def close(self) -> None:
        self._tx.put(b"")


def _mem_socketpair() -> tuple[_MemSocketEnd, _MemSocketEnd]:
    q1: queue.Queue[bytes] = queue.Queue()
    q2: queue.Queue[bytes] = queue.Queue()
    return _MemSocketEnd(q1, q2), _MemSocketEnd(q2, q1)


def _run_webdav_request(
    handler_cls: type,
    method: str,
    path: str,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    """Execute one HTTP/WebDAV request directly against `_DavHandler` in memory."""
    hdrs = dict(headers or {})
    if body and "Content-Length" not in hdrs:
        hdrs["Content-Length"] = str(len(body))
    req_lines = [f"{method} {path} HTTP/1.1", "Host: 127.0.0.1"]
    for k, v in hdrs.items():
        req_lines.append(f"{k}: {v}")
    raw_req = ("\r\n".join(req_lines) + "\r\n\r\n").encode("utf-8") + body

    in_stream = io.BytesIO(raw_req)
    out_stream = io.BytesIO()

    class _FakeReq:
        def makefile(self, mode: str, *_args, **_kwargs):
            return in_stream if "r" in mode else out_stream

        def sendall(self, b: bytes) -> None:
            out_stream.write(b)

    class _FakeServer:
        server_name = "127.0.0.1"
        server_port = 8089

    handler_cls(_FakeReq(), ("127.0.0.1", 12345), _FakeServer())
    raw_resp = out_stream.getvalue()
    head_b, _, resp_body = raw_resp.partition(b"\r\n\r\n")
    head_lines = head_b.decode("iso-8859-1").split("\r\n")
    status = int(head_lines[0].split(" ", 2)[1])
    resp_hdrs: dict[str, str] = {}
    for line in head_lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            resp_hdrs[k.strip().lower()] = v.strip()
    return status, resp_hdrs, resp_body


class Stage4AVirtualMountTests(unittest.TestCase):
    def test_nbd_readonly_protocol_handshake_read_and_write_denied(self) -> None:
        payload = bytes((i * 37) & 0xFF for i in range(65536))
        stub_pack = _DummyLunPack(payload)
        srv = ReadOnlyNbdServer(stub_pack, host="127.0.0.1", port=0, lun_index=0, export_name="drobo")
        c_end, s_end = _mem_socketpair()

        t = threading.Thread(target=srv._handle_client, args=(s_end, ("127.0.0.1", 9999)), daemon=True)
        t.start()
        try:
            # 1. Server handshake
            m1, m2, hflags = struct.unpack(">QQH", _recv_exact(c_end, 18))
            self.assertEqual(m1, NBDMAGIC)
            self.assertEqual(m2, IHAVEOPT)
            self.assertTrue(hflags & NBD_FLAG_FIXED_NEWSTYLE)
            c_end.sendall(struct.pack(">I", NBD_FLAG_FIXED_NEWSTYLE | NBD_FLAG_NO_ZEROES))

            # 2. NBD_OPT_LIST
            c_end.sendall(struct.pack(">QII", IHAVEOPT, NBD_OPT_LIST, 0))
            rep_m, rep_opt, rep_t, rep_l = struct.unpack(">QIII", _recv_exact(c_end, 20))
            self.assertEqual((rep_m, rep_opt, rep_t), (NBD_REP_MAGIC, NBD_OPT_LIST, NBD_REP_SERVER))
            srv_info = _recv_exact(c_end, rep_l)
            (nlen,) = struct.unpack_from(">I", srv_info, 0)
            self.assertEqual(srv_info[4 : 4 + nlen], b"drobo")
            rep_m, rep_opt, rep_t, rep_l = struct.unpack(">QIII", _recv_exact(c_end, 20))
            self.assertEqual(rep_t, NBD_REP_ACK)

            # 3. NBD_OPT_GO
            go_name = b"drobo"
            go_body = struct.pack(">I", len(go_name)) + go_name + struct.pack(">H", 0)
            c_end.sendall(struct.pack(">QII", IHAVEOPT, NBD_OPT_GO, len(go_body)) + go_body)
            saw_export = False
            while True:
                rep_m, rep_opt, rep_t, rep_l = struct.unpack(">QIII", _recv_exact(c_end, 20))
                self.assertEqual(rep_m, NBD_REP_MAGIC)
                body = _recv_exact(c_end, rep_l) if rep_l else b""
                if rep_t == NBD_REP_INFO:
                    (itype,) = struct.unpack_from(">H", body, 0)
                    if itype == NBD_INFO_EXPORT:
                        exp_sz, tflags = struct.unpack_from(">QH", body, 2)
                        self.assertEqual(exp_sz, len(payload))
                        self.assertTrue(tflags & NBD_FLAG_READ_ONLY)
                        saw_export = True
                elif rep_t == NBD_REP_ACK:
                    break
            self.assertTrue(saw_export)

            # 4. NBD_CMD_READ exact match
            c_end.sendall(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_READ, 101, 4096, 8192))
            rm, rerr, rhandle = struct.unpack(">IIQ", _recv_exact(c_end, 16))
            self.assertEqual((rm, rerr, rhandle), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 101))
            got = _recv_exact(c_end, 8192)
            self.assertEqual(got, payload[4096 : 4096 + 8192])

            # 5. NBD_CMD_WRITE strictly rejected with NBD_EPERM
            c_end.sendall(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_WRITE, 102, 0, 512) + b"X" * 512)
            rm, rerr, rhandle = struct.unpack(">IIQ", _recv_exact(c_end, 16))
            self.assertEqual((rm, rerr, rhandle), (NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, 102))

            # 6. NBD_CMD_TRIM strictly rejected with NBD_EPERM
            c_end.sendall(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_TRIM, 103, 0, 4096))
            rm, rerr, rhandle = struct.unpack(">IIQ", _recv_exact(c_end, 16))
            self.assertEqual((rm, rerr, rhandle), (NBD_SIMPLE_REPLY_MAGIC, NBD_EPERM, 103))

            # 7. NBD_CMD_FLUSH + clean NBD_CMD_DISC
            c_end.sendall(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_FLUSH, 104, 0, 0))
            rm, rerr, rhandle = struct.unpack(">IIQ", _recv_exact(c_end, 16))
            self.assertEqual((rm, rerr, rhandle), (NBD_SIMPLE_REPLY_MAGIC, NBD_OK, 104))
            c_end.sendall(struct.pack(">IHHQQI", NBD_REQUEST_MAGIC, 0, NBD_CMD_DISC, 105, 0, 0))
        finally:
            c_end.close()
            t.join(timeout=3.0)

        self.assertEqual(srv.read_ops, 1)
        self.assertEqual(srv.bytes_read, 8192)

    def test_webdav_readonly_virtual_drive_propfind_get_range_and_write_denied(self) -> None:
        img, expected_files = _build_synthetic_ntfs(part_offset=0, raw_spc=32)
        vol = NtfsVolume(_MemPack(img), 0)  # type: ignore[arg-type]
        srv = ReadOnlyWebDavServer(vol, host="127.0.0.1", port=0, volume_label="DroboTest")
        handler_cls = srv._make_handler()

        # 1. OPTIONS advertises DAV: 1 read-only
        st, hdrs, _ = _run_webdav_request(handler_cls, "OPTIONS", "/")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("dav"), "1")
        self.assertIn("PROPFIND", hdrs.get("allow", ""))

        # 2. PROPFIND Depth: 1 lists files in root
        st, _hdrs, body = _run_webdav_request(handler_cls, "PROPFIND", "/", headers={"Depth": "1"})
        self.assertEqual(st, 207)
        xml_body = body.decode("utf-8")
        self.assertIn("<D:multistatus", xml_body)
        self.assertIn("hello.txt", xml_body)

        # 3. GET full file matches exact bytes
        target_path, target_bytes = next(iter(expected_files.items()))
        st, _hdrs, got = _run_webdav_request(handler_cls, "GET", target_path)
        self.assertEqual(st, 200)
        self.assertEqual(got, target_bytes)

        # 4. GET with Range header returns 206 Partial Content
        st, hdrs, part = _run_webdav_request(handler_cls, "GET", target_path, headers={"Range": "bytes=2-9"})
        self.assertEqual(st, 206)
        self.assertEqual(part, target_bytes[2:10])
        self.assertIn("bytes 2-9/", hdrs.get("content-range", ""))

        # 5. Browser HTML directory index works on GET /
        st, _hdrs, page_b = _run_webdav_request(handler_cls, "GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("OpenDrobo Read-Only Virtual Drive", page_b.decode("utf-8"))

        # 6. All write verbs strictly rejected with 403 Forbidden
        for verb in ("PUT", "DELETE", "MKCOL", "MOVE", "COPY", "PROPPATCH"):
            st, _hdrs, _ = _run_webdav_request(handler_cls, verb, "/forbidden.bin", body=b"no-writes")
            self.assertEqual(st, 403, f"WebDAV verb {verb} must return 403 Forbidden")

    def test_live_disk_grouping_and_degraded_reporting(self) -> None:
        from beyondraid.tests.test_beyondraid_recovery import _make_dis

        uid = 0xCF7240D4
        uuid = bytes.fromhex("1d9fed1b4ae8e366")
        d0 = DisHeader.parse(_make_dis(pack_id=uid, ld=0, zm_replicas=[(0, 1)], pack_uuid=uuid, model="Drobo 5D"))
        d1 = DisHeader.parse(_make_dis(pack_id=uid, ld=1, zm_replicas=[(0, 1)], pack_uuid=uuid, model="Drobo 5D"))
        d3 = DisHeader.parse(
            _make_dis(pack_id=uid, ld=3, zm_replicas=[(0, 1)], pack_uuid=uuid, model="Drobo 5D", disk_flags=0x02000000)
        )
        rm = RmmdHeader(8, 12, 87360, 10, 1024, 8, 100, True)
        report = group_live_disks(
            "Linux",
            [
                LiveBeyondRaidDisk("/dev/sdb", 500 * 10**9, "Hitachi", "S0", d0, 0, rm),
                LiveBeyondRaidDisk("/dev/sdc", 1000 * 10**9, "WD", "S1", d1, 0, rm),
                LiveBeyondRaidDisk("/dev/sdd", 250 * 10**9, "Samsung 860", "SC", d3, 8, rm),
            ],
            scanned_devices=4,
        )
        self.assertEqual(len(report.packs), 1)
        grp = report.packs[0]
        # active_ld_mask in _make_dis is 0x0F (LDs 0,1,2,3) -> LD #2 is missing!
        self.assertEqual(grp.missing_lds, [2])
        self.assertEqual(grp.data_disk_paths, ["/dev/sdb", "/dev/sdc"])
        txt = format_live_scan_report(report)
        self.assertIn("DIS@LBA8", txt)
        self.assertIn("MISSING LD(s): [2]", txt)

    def test_das_ddr_capacity_inference(self) -> None:
        from dashboard.web.drobo_das import infer_ddr_from_capacity

        # Live Drobo 5D 4.2.3 mixed-size 4-HDD DDR snapshot (872.7 GB usable on 500+500+1000+2000)
        slots = [
            {"slot": "0", "capacity": 500_107_862_016},
            {"slot": "1", "capacity": 500_107_862_016},
            {"slot": "2", "capacity": 1_000_204_886_016},
            {"slot": "3", "capacity": 0},
            {"slot": "4", "capacity": 2_000_398_934_016},
            {"slot": "5", "capacity": 250_059_350_016},
        ]
        self.assertTrue(infer_ddr_from_capacity(slots, 872_738_979_840, flag_ddr=False))
        # SDR on the same 4 drives yields ~1.85 TB usable
        self.assertFalse(infer_ddr_from_capacity(slots, 1_850_000_000_000, flag_ddr=False))

    def test_win_mount_drive_letter_normalization_and_cli_folder_arg(self) -> None:
        from beyondraid.recovery.cli import build_parser
        from beyondraid.recovery.win_mount import normalize_drive_letter

        self.assertEqual(normalize_drive_letter("r"), "R:")
        self.assertEqual(normalize_drive_letter('"R:\\"'), "R:")
        self.assertEqual(normalize_drive_letter(""), "R:")
        with self.assertRaises(ValueError):
            normalize_drive_letter("BAD:")

        p = build_parser()
        args = p.parse_args(["mount", "--folder", "D:/DroboDump", "--drive", "R:"])
        self.assertEqual(args.folder, "D:/DroboDump")
        self.assertEqual(args.drive, "R:")
        g_args = p.parse_args(["gui", "--live-disks"])
        self.assertTrue(g_args.live_disks)

    def test_strict_readonly_explorer_write_denial_and_zero_disk_mutation(self) -> None:
        """Prove BeyondRaidPack opens disk handles strictly 'rb' and Explorer/WebDAV write attempts cause 0 disk mutation."""
        import hashlib

        from beyondraid.recovery.pack import BeyondRaidPack
        from beyondraid.tests.test_beyondraid_recovery import TestSyntheticPackRecovery

        synth = TestSyntheticPackRecovery("runTest")
        synth.setUp()
        try:
            paths = list(synth.disk_paths)
            before_hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}

            with BeyondRaidPack(paths) as pack:
                # Every underlying file descriptor MUST be strictly binary read-only ('rb')
                self.assertGreater(len(pack.disks), 0)
                for dh in pack.disks.values():
                    self.assertEqual(getattr(dh.fh, "mode", None), "rb")
                    self.assertFalse(dh.fh.writable())

                # Simulate Windows Explorer / macOS Finder trying to create desktop.ini / Thumbs.db / .DS_Store
                img, _files = _build_synthetic_ntfs(part_offset=0, raw_spc=32)
                vol = NtfsVolume(_MemPack(img), 0)  # type: ignore[arg-type]
                srv = ReadOnlyWebDavServer(vol, host="127.0.0.1", port=0, volume_label="DroboRO")
                handler_cls = srv._make_handler()
                for target in ("/desktop.ini", "/Thumbs.db", "/.DS_Store"):
                    for verb in ("PUT", "PROPPATCH", "LOCK", "UNLOCK", "POST", "MKCOL", "DELETE"):
                        st, _hdrs, _ = _run_webdav_request(handler_cls, verb, target, body=b"[.ShellClassInfo]\r\n")
                        self.assertEqual(st, 403, f"Explorer write attempt {verb} {target} must be denied with 403")

                # Perform normal LUN reads
                _ = pack.read_lun(0, 4096)

            after_hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
            self.assertEqual(before_hashes, after_hashes)
        finally:
            synth.tearDown()


if __name__ == "__main__":
    unittest.main()
