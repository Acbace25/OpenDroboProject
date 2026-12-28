#!/usr/bin/env python3
"""
drobo_vitals.py -- read vitals from a DroboNAS (5N) over the LAN.

Protocol confirmed from a live Drobo Dashboard <-> Drobo 5N (fw 4.3.1) capture:

  * Command channel  : TCP <device>:5001, frames magic "DRINETTM"
  * Notify channel   : TCP <device>:5000, frames magic "DRINASD\\0" (device pushes)
  * Frame header (16 bytes), big-endian length:
        [0..7]  magic
        [8]     cmd        (0x0A=TMCmd request, 0x8A=reply; 0x09/0x89=keepalive;
                            0x01 on the DRINASD push)
        [9]     0x01 version
        [10]    sub / status
        [11]    pad
        [12..15] payload length (BE32)
  * Request payload  : XML  <TMCmd><CmdID>N</CmdID>...<ESAID>..</ESAID></TMCmd>
                       -- the XML MUST be NUL-terminated; the device parses it as
                       a C string and returns an empty result without the \\0.
  * NO password/authentication is needed to read vitals.

Cold-start handshake a fresh client must perform (verified live against the 5N,
reproduced byte-for-byte from a Dashboard capture):
  1. UDP "discovery" broadcast to :5002 (a 306-byte "DRINETTM" packet). This
     registers the client IP so the device stops RST-ing its 5001 connections.
  2. Open the 5000 notify channel and KEEP IT OPEN -- the device ties a 5001
     command session to a live 5000 connection from the same client.
  3. On 5001, send a cmd 0x07 login frame (the ESAID in two 20-byte NUL-padded
     fields, then zero padding to 220 bytes); the device replies cmd 0x87.
  4. Then send TMCmds (cmd 0x0A) and read cmd 0x8A replies.

CmdIDs observed:
  30 = GetConfig (+ <Params><Network>Network</Network></Params> -> network cfg)
  61 = GetSysInfo  -> <SysInfo><UpTime>..</UpTime><Temperature>..</Temperature>
  77 = GetUpdate   -> triggers full <ESATMUpdate> push on the 5000 notify channel
  82 = SetTime (<Params><Time>epoch</Time><GMTOffset>min</GMTOffset></Params>)

Usage:
  python3 drobo_vitals.py 192.168.1.77
  python3 drobo_vitals.py --replay drobo.pcap          # offline self-test
"""

import argparse
import socket
import struct
import sys
import xml.etree.ElementTree as ET

MAGIC_CMD = b"DRINETTM"
MAGIC_NOTIFY = b"DRINASD\x00"
HDR = 16
PORT_CMD = 5001
PORT_NOTIFY = 5000
PORT_DISCOVERY = 5002

CMD_TMCMD = 0x0A
CMD_LOGIN = 0x07
CMDID_SYSINFO = 61
CMDID_GETUPDATE = 77
CMDID_GETCONFIG = 30

DISCOVERY_LEN = 306  # fixed-size "DRINETTM" announce struct

# Per-disk health. Authoritative mapping from Drobo Dashboard
# DDUtils::GetDiskState(uint): the label is selected by the LOW NIBBLE of
# mDiskState (state & 0x0F); the upper bits are flags that don't change the
# label. Verified against the live unit (16->Good, 17->Healed).
DISK_HEALTH = {0: "Good", 1: "Healed", 2: "Warning", 3: "Failed"}

def disk_state_label(state_raw: str, status_raw: str) -> str:
    # mStatus bit 0x80 (value 128) marks an empty/absent slot; Dashboard tests
    # this before mapping the disk state.
    try:
        if int(status_raw) & 0x80:
            return "empty"
    except (ValueError, TypeError):
        pass
    try:
        return DISK_HEALTH.get(int(state_raw) & 0x0F, f"Unknown({state_raw})")
    except (ValueError, TypeError):
        return f"Unknown({state_raw})"


# Disk states that are concerning. Good AND Healed are healthy/green in
# Dashboard (a Healed drive recovered and is fine -- the unit still reports
# system Health "Good"), so only Warning/Failed escalate.
_ESCALATE = {"Failed": "AT RISK", "Warning": "ATTENTION"}
_LEVELS = ["OK", "ATTENTION", "AT RISK"]

def overall_health(update: dict) -> str:
    """One-line health summary synthesized from authoritative sub-signals:
    per-disk health (DDUtils::GetDiskState, where Good/Healed are healthy) and
    the device's own capacity thresholds (mYellowThreshold/mRedThreshold).
    NOTE: this is not Dashboard's exact mStatus-bit string; it is a faithful
    roll-up of the fields we decode directly."""
    reasons = []
    level = "OK"

    def bump(to):
        nonlocal level
        if _LEVELS.index(to) > _LEVELS.index(level):
            level = to

    slots_list = update.get("slots", [])
    has_msata_slot = len(slots_list) == 6
    for s in slots_list:
        label = disk_state_label(s["disk_state"], s["status"])
        if label in _ESCALATE:
            slot_num = int(s["slot"])
            bay_name = "mSATA SSD" if (has_msata_slot and slot_num == 5) else f"Bay {slot_num + 1}"
            bump(_ESCALATE[label]); reasons.append(f"{bay_name} {label}")

    total = update.get("cap_total", 0)
    used = update.get("cap_used", 0)
    if total:
        permille = used * 10000 // total
        red = update.get("red_permille") or 9500
        yellow = update.get("yellow_permille") or 8500
        if permille >= red:
            bump("AT RISK"); reasons.append(f"capacity {permille/100:.0f}% >= red {red/100:.0f}%")
        elif permille >= yellow:
            bump("ATTENTION"); reasons.append(f"capacity {permille/100:.0f}% >= yellow {yellow/100:.0f}%")

    if update.get("relayout_count", 0) > 0:
        bump("ATTENTION"); reasons.append("relayout in progress")

    if level == "OK":
        return "Good"
    return f"{level}: " + ", ".join(reasons)


def pack_tmcmd(cmd_id: int, esaid: str, params_xml: str = "") -> bytes:
    # The trailing \0 is required: the device parses the body as a C string.
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<TMCmd><CmdID>{cmd_id}</CmdID>{params_xml}<ESAID>{esaid}</ESAID></TMCmd>\x00"
    ).encode("utf-8")
    hdr = MAGIC_CMD + bytes([CMD_TMCMD, 0x01, 0x00, 0x00]) + struct.pack(">I", len(xml))
    return hdr + xml


def read_frame(sock):
    """Read one 16-byte-header framed message (either magic). Returns (magic,cmd,sub,body) or None."""
    hdr = _recv_exact(sock, HDR)
    if hdr is None:
        return None
    magic = hdr[0:8]
    if magic not in (MAGIC_CMD, MAGIC_NOTIFY):
        raise ProtocolError(f"unknown frame magic {magic!r}")
    cmd, _ver, sub = hdr[8], hdr[9], hdr[10]
    length = struct.unpack(">I", hdr[12:16])[0]
    body = _recv_exact(sock, length) if length else b""
    if body is None:
        raise ProtocolError("connection closed mid-body")
    return magic, cmd, sub, body


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        try:
            c = sock.recv(n - len(buf))
        except socket.timeout:
            return None
        if not c:
            return None if not buf else buf
        buf += c
    return buf


class ProtocolError(Exception):
    pass


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------

def _text(root, path, default=""):
    el = root.find(path)
    return el.text if (el is not None and el.text is not None) else default


def parse_sysinfo(body: bytes) -> dict:
    """CmdID 61 reply: SysInfo is XML-escaped inside <ResultDetails>.

    The inner payload carries its own <?xml?> declaration (and may have leading
    whitespace), so a plain ET.fromstring is unreliable -- pull the two fields
    out of the unescaped text directly.
    """
    import html
    import re
    text = html.unescape(body.decode("utf-8", "replace"))
    if "<SysInfo" not in text:
        return {}
    up = re.search(r"<UpTime>\s*(\d+)\s*</UpTime>", text)
    tp = re.search(r"<Temperature>\s*(-?\d+)\s*</Temperature>", text)
    out = {}
    if up:
        out["uptime_s"] = up.group(1)
    if tp:
        out["temperature_C"] = tp.group(1)
    return out


def parse_networkconfig(body: bytes) -> dict:
    """CmdID 30 + <Params><Network>Network</Network></Params> reply.
    The DRINasNetworkConfig is well-formed XML inside <ResultDetails>."""
    text = body.decode("utf-8", "replace")
    start = text.find("<DRINasNetworkConfig")
    end = text.find("</DRINasNetworkConfig>")
    if start < 0 or end < 0:
        return {}
    try:
        nc = ET.fromstring(text[start:end + len("</DRINasNetworkConfig>")])
    except ET.ParseError:
        return {}
    def t(path):
        el = nc.find(path)
        return el.text if (el is not None and el.text) else ""
    out = {
        "IP Address": t("IPConfig/IP"),
        "MAC Address": t("MACAddress"),
        "Port Speed": t("PortSpeed"),
        "Port Duplex": t("PortDuplex"),
        "Subnet Mask": t("IPConfig/Subnet"),
        "Default Gateway": t("IPConfig/Gateway"),
        "DNS Server 1": t("IPConfig/DNS1"),
        "DNS Server 2": t("IPConfig/DNS2"),
    }
    return {k: v for k, v in out.items() if v}


def parse_droboapps(body: bytes) -> list:
    """CmdID 77 reply on 5001: the installed DroboApps catalog (well-formed XML
    inside <DroboApps>). Returns a list of app dicts."""
    text = body.decode("utf-8", "replace")
    start = text.find("<DroboApps")
    end = text.find("</DroboApps>")
    if start < 0 or end < 0:
        return []
    try:
        root = ET.fromstring(text[start:end + len("</DroboApps>")])
    except ET.ParseError:
        return []
    apps = []
    for a in root.findall("App"):
        apps.append({
            "name": _text(a, "Name"),
            "version": _text(a, "Version"),
            "description": _text(a, "Description"),
            # <Stopped>0</Stopped> means the daemon is running
            "running": _text(a, "Stopped") == "0",
        })
    return apps


def parse_esaupdate(body: bytes) -> dict:
    xml = body.decode("utf-8", "replace")
    start = xml.find("<ESATMUpdate>")
    end = xml.find("</ESATMUpdate>")
    if start < 0 or end < 0:
        return {}
    root = ET.fromstring(xml[start:end + len("</ESATMUpdate>")])
    info = {
        "model": _text(root, "mModel"),
        "name": _text(root, "mName") or _text(root, "mDroboName"),
        "serial": _text(root, "mSerial"),
        "firmware": _text(root, "mVersion"),
        "released": _text(root, "mReleaseDate"),
        "status_raw": _text(root, "mStatus"),
        "dnas_status": _text(root, "DNASStatus"),
        "cap_total": _int(_text(root, "mTotalCapacityProtected")),
        "cap_used": _int(_text(root, "mUsedCapacityProtected")),
        "cap_free": _int(_text(root, "mFreeCapacityProtected")),
        # device's own capacity thresholds, per-mille of total (8500 = 85%)
        "yellow_permille": _int(_text(root, "mYellowThreshold")),
        "red_permille": _int(_text(root, "mRedThreshold")),
        "relayout_count": _int(_text(root, "mRelayoutCount")),
        "slots": [],
    }
    slots_el = root.find("mSlotsExp")
    if slots_el is not None:
        for n in slots_el:
            info["slots"].append({
                "slot": _text(n, "mSlotNumber"),
                "status": _text(n, "mStatus"),
                "disk_state": _text(n, "mDiskState"),
                "errors": _text(n, "mErrorCount"),
                "temp_C": _text(n, "mTemperature"),
                "make": _text(n, "mMake").strip(),
                "fw": _text(n, "mDiskFwRev"),
                "serial": _text(n, "mSerial"),
                "capacity": _int(_text(n, "mPhysicalCapacity")),
                "ssd_life": _text(n, "SSDLifeRemaining"),
                "disk_type": _text(n, "mDiskType"),
                "rpm": _text(n, "RotationalSpeed"),
            })
    # Legacy NAS daemons (e.g. Drobo B800fs nasd-fugi FW 2.1.8) omit <mModel> in <ESATMUpdate>;
    # infer exact model from firmware build line, serial prefix & slot count so 8-bay units never misidentify as 5N.
    raw_model = (info["model"] or "").strip()
    if not raw_model or raw_model.lower() in ("drobo", "drobo nas"):
        fw_s = (info["firmware"] or "").strip()
        ser_u = (info["serial"] or "").strip().upper()
        n_slots = len(info["slots"])
        if any(tag in fw_s for tag in ("7.38.", "7.32.", "7.29.")) or (n_slots == 8 and ser_u.startswith(("TDB", "0DB"))):
            info["model"] = "Drobo B800fs"
        elif n_slots == 12:
            info["model"] = "Drobo B1200i"
        elif n_slots == 8:
            info["model"] = "Drobo B810n" if fw_s.startswith(("3.", "4.")) else "Drobo B800fs"
        elif n_slots == 6:
            info["model"] = "Drobo 5N2" if fw_s.startswith(("4.2.2", "4.1.2", "4.0.")) else "Drobo 5N"
    return info


def _int(s):
    try:
        return int(s)
    except (ValueError, TypeError):
        return 0


def _gb(n):
    return f"{n / 1e9:.1f} GB" if n else "-"


def _row(label, value):
    print(f"    {label:<16} {value}")


def _fmt_uptime(secs):
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return f"{d} days: {h:02d}:{m:02d}"


def _drive_type(s):
    # mDiskType 0 = HDD; a non-rotational disk / SSD-life field marks SSD.
    if s.get("disk_type") not in ("", "0", None):
        return "SSD"
    return "HDD" if _int(s.get("rpm")) == 0 and s.get("disk_type") == "0" else "HDD"


def print_vitals(update: dict, sysinfo: dict, network: dict | None = None,
                 apps: list | None = None):
    bar = "=" * 62

    # ---- System Information ----
    if update:
        print(bar)
        print("  System Information")
        print(bar)
        _row("Name", update["name"])
        _row("Serial Number", update["serial"].upper())
        _row("Health", overall_health(update))
        _row("Firmware", update["firmware"])
        if sysinfo.get("uptime_s") is not None:
            _row("Uptime", _fmt_uptime(_int(sysinfo["uptime_s"])))
        if sysinfo.get("temperature_C") is not None:
            _row("Temperature", f"{sysinfo['temperature_C']} C")
        _row("Capacity", f"{_gb(update['cap_used'])} used / {_gb(update['cap_total'])} "
                         f"({_gb(update['cap_free'])} free)")
        _row("Model", update["model"])

    # ---- Drive Information (per bay) ----
    if update and update["slots"]:
        print(bar)
        print("  Drive Information")
        print(bar)
        for s in update["slots"]:
            if disk_state_label(s["disk_state"], s["status"]) == "empty":
                print(f"    Bay {s['slot']}: (empty)")
                continue
            make = s["make"].split(None, 1)
            vendor = make[0] if make else ""
            product = make[1].strip() if len(make) > 1 else ""
            print(f"    Bay {s['slot']}")
            _row("  Vendor ID", vendor)
            _row("  Product ID", product)
            _row("  Serial Number", s["serial"])
            _row("  Firmware", s["fw"])
            _row("  Health", disk_state_label(s["disk_state"], s["status"]))
            _row("  Capacity", _gb(s["capacity"]))
            _row("  Drive Type", _drive_type(s))
            if _int(s["errors"]):
                _row("  Error Count", s["errors"])

    # ---- Network Information ----
    print(bar)
    print("  Network Information")
    print(bar)
    if network:
        for k in ("IP Address", "MAC Address", "Port Speed", "Port Duplex",
                  "Subnet Mask", "Default Gateway", "DNS Server 1", "DNS Server 2"):
            if network.get(k):
                _row(k, network[k])
    else:
        _row("IP Address", (network or {}).get("IP Address", "(connected host)"))
        print("    (full network info needs the 5001 command channel -- see note)")

    # ---- Installed Apps (DroboApps) ----
    if apps:
        print(bar)
        print("  Installed Apps")
        print(bar)
        for a in apps:
            state = "running" if a["running"] else "stopped"
            _row(f"{a['name']} {a['version']}".strip(), state)
            if a.get("description"):
                print(f"    {'':<16} {a['description']}")
    print(bar)


# --------------------------------------------------------------------------
# Live fetch
# --------------------------------------------------------------------------

NETWORK_PARAMS = "<Params><Network>Network</Network></Params>"


def _local_ip_for(host):
    """Source IP this machine uses to reach `host` (picks the right NIC on a
    multihomed box). Used to bind the discovery broadcast and the TCP sessions
    so the device sees one consistent client address."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, PORT_DISCOVERY))
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def _discovery_packet():
    """The 306-byte "DRINETTM" announce. Only the magic and a serviceID string
    ("%x-%d": a handle and a unix timestamp) are meaningful; the rest of the
    real packet is uninitialised stack memory, so zeros work fine."""
    import time
    p = bytearray(DISCOVERY_LEN)
    p[0:8] = MAGIC_CMD
    p[12] = 0xC0  # fixed flag byte seen in every capture
    sid = f"{0x76801a8c0:x}-{int(time.time())}".encode()
    p[17:17 + len(sid)] = sid
    return bytes(p)


def _send_discovery(src_ip, host):
    """Announce ourselves so the device will accept our 5001 connection."""
    import time
    pkt = _discovery_packet()
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        if src_ip:
            u.bind((src_ip, 0))
        subnet_bcast = src_ip.rsplit(".", 1)[0] + ".255" if src_ip else "192.168.1.255"
        for _ in range(4):
            for dst in ("255.255.255.255", subnet_bcast, host):
                try:
                    u.sendto(pkt, (dst, PORT_DISCOVERY))
                except OSError:
                    pass
            time.sleep(0.2)
    finally:
        u.close()


def _login_frame(esaid):
    """cmd 0x07 register/login: ESAID in two 20-byte NUL-padded fields, then
    zero padding to 220 bytes total."""
    body = bytearray(220)
    e = esaid.encode("ascii", "ignore")
    body[0:len(e)] = e
    body[20:20 + len(e)] = e
    return MAGIC_CMD + bytes([CMD_LOGIN, 0x01, 0x00, 0x00]) + struct.pack(">I", len(body)) + bytes(body)


def _ask(sock, cmd_id, esaid, params="", want=None):
    """Send one NUL-terminated TMCmd and read 0x8A replies until one whose body
    contains `want` (or the first non-empty reply); return that body or None."""
    sock.sendall(pack_tmcmd(cmd_id, esaid, params))
    for _ in range(6):
        fr = read_frame(sock)
        if fr is None:
            return None
        body = fr[3]
        if want is not None:
            if want in body:
                return body
        elif body:
            return body
    return None


def fetch_live(host, esaid="", timeout=8.0):
    update, sysinfo, network, apps = {}, {}, {}, []
    src_ip = _local_ip_for(host)

    # 1) Announce ourselves so the device accepts our 5001 session.
    try:
        _send_discovery(src_ip, host)
    except OSError:
        pass

    src = (src_ip, 0) if src_ip else None

    # 2) Notify channel (5000): the device pushes the full ESATMUpdate here, and
    #    it must stay OPEN for the 5001 command session to be served.
    notify = socket.create_connection((host, PORT_NOTIFY), timeout=timeout, source_address=src)
    notify.settimeout(timeout)
    try:
        fr = read_frame(notify)
        if fr:
            update = parse_esaupdate(fr[3])
            if not esaid:
                esaid = update.get("serial", "")
    except (ProtocolError, OSError):
        pass

    # 3) Command channel (5001): login (0x07 -> 0x87), then SysInfo + Network.
    try:
        cmd = socket.create_connection((host, PORT_CMD), timeout=timeout, source_address=src)
        cmd.settimeout(timeout)
        cmd.sendall(_login_frame(esaid))
        read_frame(cmd)  # expect the 0x87 login ack
        body = _ask(cmd, CMDID_SYSINFO, esaid, want=b"<CmdID>61<")
        if body:
            sysinfo = parse_sysinfo(body) or sysinfo
        body = _ask(cmd, CMDID_GETCONFIG, esaid, NETWORK_PARAMS, want=b"<DRINasNetworkConfig")
        if body:
            network = parse_networkconfig(body) or network
        body = _ask(cmd, CMDID_GETUPDATE, esaid, want=b"<DroboApps")
        if body:
            apps = parse_droboapps(body) or apps
        cmd.close()
    except (ProtocolError, OSError):
        pass

    # if the push hadn't arrived yet, give the notify channel one more read
    if not update:
        try:
            fr = read_frame(notify)
            if fr:
                update = parse_esaupdate(fr[3])
        except (ProtocolError, OSError):
            pass

    notify.close()
    return update, sysinfo, network, apps


# --------------------------------------------------------------------------
# Offline self-test against a capture
# --------------------------------------------------------------------------

def replay(pcap_path):
    import collections
    data = open(pcap_path, "rb").read()
    off = 24
    pkts = []
    while off + 16 <= len(data):
        _ts, _tu, incl, _orig = struct.unpack("<IIII", data[off:off+16]); off += 16
        pkts.append(data[off:off+incl]); off += incl
    streams = collections.defaultdict(dict)
    for pkt in pkts:
        if len(pkt) < 14 or struct.unpack(">H", pkt[12:14])[0] != 0x0800:
            continue
        ip = pkt[14:]; ihl = (ip[0] & 0xf) * 4
        if ip[9] != 6:
            continue
        sip = ".".join(map(str, ip[12:16])); dip = ".".join(map(str, ip[16:20]))
        tcp = ip[ihl:]; sp, dp, seq = struct.unpack(">HHI", tcp[0:8]); doff = (tcp[12] >> 4) * 4
        tot = struct.unpack(">H", ip[2:4])[0]; pl = tcp[doff:tot-ihl]
        if pl:
            streams[(sip, sp, dip, dp)].setdefault(seq, pl)

    def iter_frames(blob):
        i = 0
        while i + HDR <= len(blob):
            mg = blob[i:i+8]
            if mg not in (MAGIC_CMD, MAGIC_NOTIFY):
                i += 1; continue
            ln = struct.unpack(">I", blob[i+12:i+16])[0]
            yield mg, blob[i+8], blob[i+16:i+16+ln]
            i += HDR + ln

    update, sysinfo, network, apps = {}, {}, {}, []
    for key, segs in streams.items():
        blob = b"".join(segs[s] for s in sorted(segs))
        for mg, cmd, body in iter_frames(blob):
            if b"<ESATMUpdate>" in body:
                update = parse_esaupdate(body) or update
            elif b"<DRINasNetworkConfig" in body:
                network = parse_networkconfig(body) or network
            elif b"<DroboApps" in body:
                apps = parse_droboapps(body) or apps
            elif b"<SysInfo" in body or b"<CmdID>61<" in body:
                sysinfo = parse_sysinfo(body) or sysinfo
    print_vitals(update, sysinfo, network, apps)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Read DroboNAS (5N) vitals")
    ap.add_argument("host", nargs="?", help="device IP")
    ap.add_argument("--esaid", default="",
                    help="device ESAID/serial; optional -- auto-learned from the "
                         "notify push. Only pass it if your firmware rejects a blank one.")
    ap.add_argument("--replay", metavar="PCAP", help="offline: parse vitals out of a capture")
    args = ap.parse_args(argv)

    if args.replay:
        replay(args.replay); return
    if not args.host:
        ap.error("need HOST (or use --replay PCAP)")
    update, sysinfo, network, apps = fetch_live(args.host, args.esaid)
    if not update and not sysinfo:
        print("no vitals received (check host/esaid/ports 5000-5002)", file=sys.stderr)
        sys.exit(1)
    # Fall back to the IP we connected to if the network query came back blank.
    network = network or {"IP Address": args.host}
    print_vitals(update, sysinfo, network, apps)


if __name__ == "__main__":
    main()
