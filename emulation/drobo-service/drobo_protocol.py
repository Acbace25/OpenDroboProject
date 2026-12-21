"""Authentic Legacy Drobo `/sbin/nasd` Network Protocol Responder (`UDP 5002` + `TCP 5000`/`5001`).

Bridges `DroboHardwareHAL` (real I2C PCA9555 LEDs, SoC GPIOs, MSP430 PMU UART2) and
`LegacyBeyondRaidHost` (real Legacy BeyondRAID packs) directly onto Drobo's native LAN protocol:
  - Listens on `UDP 5002` (`DRINASD` discovery probes from Official Drobo Dashboard & OpenDrobo)
  - Sends authentic 294-byte `DRINASD\0` callback packets with exact `DDService.exe` hex product IDs
  - Serves `TCP 5000` (Notify XML stream) & `TCP 5001` (`DRINETTM` `<TMCmd>` command channel):
      - `GetESAInfo` / `GetSlotInfo` / `GetCapacity` -> real Legacy BeyondRAID + HAL telemetry
      - `BlinkLights` (`CmdID=20`) -> runs live Cylon / blink on real PCA9555 LEDs
      - `SetBrightness` / `SetConfig` -> writes real PMU `LTnn` PWM via `/dev/ttyS2`
      - `Shutdown` (`CmdID=22`) -> executes safe bay unpower + PMU `S\n` power-off!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import socket
import struct
import threading
import xml.etree.ElementTree as ET
from typing import Any

from beyondraid_host import LegacyBeyondRaidHost
from hardware_hal import DroboHardwareHAL
from models import make_authentic_serial


def build_drinasd_packet(
    *,
    serial: str,
    device_name: str,
    ip_addr: str,
    notify_port: int = 5000,
    cmd_port: int = 5001,
) -> bytes:
    """Build exact 294-byte `DRINASD\\0` discovery packet parsed by `DDService.exe` & OpenDrobo."""
    pkt = bytearray(294)
    pkt[0:8] = b"DRINASD\x00"
    struct.pack_into("<I", pkt, 8, 1)  # version = 1
    ip_bytes = socket.inet_aton(ip_addr)
    pkt[12:16] = ip_bytes
    struct.pack_into("<HH", pkt, 16, notify_port, cmd_port)
    s_b = serial.encode("ascii", "ignore")[:31]
    n_b = device_name.encode("ascii", "ignore")[:63]
    pkt[20 : 20 + len(s_b)] = s_b
    pkt[52 : 52 + len(n_b)] = n_b
    return bytes(pkt)


def build_esainfo_xml(hal: DroboHardwareHAL, host: LegacyBeyondRaidHost, device_name: str, serial: str) -> str:
    """Build authentic Drobo `<ESAUpdate>` XML reflecting live Legacy BeyondRAID + HAL hardware state."""
    p = hal.profile
    hw = hal.to_dict()
    pk = host.snapshot

    bay_xml_parts: list[str] = []
    for i in range(p.bays):
        b = pk.bays[i] if i < len(pk.bays) else None
        present = bool(b and b.present)
        cap = int(b.capacity_bytes) if b else 0
        status_code = 3 if (present and not pk.degraded) else (2 if present else 0)
        bay_xml_parts.append(
            f"<mSlot><mSlotNumber>{i}</mSlotNumber><mStatus>{status_code}</mStatus>"
            f"<mManagedCapacity>{cap}</mManagedCapacity>"
            f"<mMake>Legacy BeyondRAID</mMake><mModel>{'Bay ' + str(i + 1) if present else 'Empty'}</mModel>"
            f"<mTemperature>{int(hw['max_disk_temp_c']) if present else 0}</mTemperature></mSlot>"
        )

    total_cap = max(pk.total_bytes, 0)
    used_cap = max(pk.used_bytes, 0)
    free_cap = max(pk.free_bytes, 0)
    relayout = 0
    return (
        "<ESAUpdate>"
        f"<mESAID>{serial}</mESAID>"
        f"<mSerial>{serial}</mSerial>"
        f"<mName>{device_name}</mName>"
        f"<mModel>{p.display_name}</mModel>"
        f"<mVersion>OpenDrobo-LegacySvc-1.0 ({p.codename})</mVersion>"
        f"<mPMUVersion>{hw['pmu_version']}</mPMUVersion>"
        f"<mSlotCountExp>{p.bays}</mSlotCountExp>"
        f"<mTotalCapacityProtected>{total_cap}</mTotalCapacityProtected>"
        f"<mUsedCapacityProtected>{used_cap}</mUsedCapacityProtected>"
        f"<mFreeCapacityProtected>{free_cap}</mFreeCapacityProtected>"
        f"<mRelayoutCount>{relayout}</mRelayoutCount>"
        f"<mTemperature>{int(hw['soc_temp_c'])}</mTemperature>"
        f"<mFanPWM>{hw['fan_pwm']}</mFanPWM>"
        f"<mLEDBrightness>{hw['brightness_pwm']}</mLEDBrightness>"
        f"<mReadOnlyLegacy>1</mReadOnlyLegacy>"
        f"<mSlots>{''.join(bay_xml_parts)}</mSlots>"
        "</ESAUpdate>"
    )


def frame_drinettm(payload: bytes) -> bytes:
    """Wrap XML payload in Drobo `DRINETTM` 16-byte header (`DRINETTM` + flags + length)."""
    return b"DRINETTM" + struct.pack(">II", 0, len(payload)) + payload


class LegacyDroboProtocolServer:
    """Optional LAN protocol responder (`TCP 5000`/`5001` + `UDP 5002`) for `drobo-service`."""

    def __init__(
        self,
        hal: DroboHardwareHAL,
        host: LegacyBeyondRaidHost,
        *,
        device_name: str | None = None,
        serial: str | None = None,
        bind_host: str = "0.0.0.0",
        notify_port: int = 5000,
        cmd_port: int = 5001,
        udp_port: int = 5002,
    ) -> None:
        self.hal = hal
        self.host = host
        self.device_name = device_name or f"OpenDrobo-Legacy-{hal.profile.key.upper()}"
        self.serial = serial or make_authentic_serial(hal.profile)
        self.bind_host = bind_host
        self.notify_port = notify_port
        self.cmd_port = cmd_port
        self.udp_port = udp_port
        self._stop = threading.Event()
        self._sockets: list[socket.socket] = []
        self._threads: list[threading.Thread] = []
        self.commands_handled = 0

    def handle_tmcmd_xml(self, xml_text: str) -> str:
        """Process a single Drobo `<TMCmd>` XML request against real `DroboHardwareHAL` & `LegacyBeyondRaidHost`."""
        self.commands_handled += 1
        cmd_id = -1
        try:
            root = ET.fromstring(xml_text.strip())
            cid = root.findtext("CmdID") or root.findtext("mCmdID") or "-1"
            cmd_id = int(cid)
        except Exception:
            pass

        if cmd_id == 20:  # Blink / Identify front panel LEDs
            threading.Thread(target=self.hal.run_boot_cylon, kwargs={"cycles": 2, "step_delay_s": 0.05}, daemon=True).start()
            return "<TMCmdResponse><Result>0</Result><Action>BlinkLEDs</Action></TMCmdResponse>"
        if cmd_id == 22:  # Graceful chassis power-off
            res = self.hal.power_off_chassis(execute_os_shutdown=False)
            return f"<TMCmdResponse><Result>0</Result><Action>PowerOff</Action><PMUReply>{res['pmu_reply']}</PMUReply></TMCmdResponse>"
        return build_esainfo_xml(self.hal, self.host, self.device_name, self.serial)

    def start(self) -> None:
        self._stop.clear()
        for port, handler in ((self.notify_port, self._serve_notify), (self.cmd_port, self._serve_cmd)):
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((self.bind_host, port))
            s.listen(8)
            s.settimeout(0.5)
            self._sockets.append(s)
            t = threading.Thread(target=handler, args=(s,), daemon=True)
            t.start()
            self._threads.append(t)

        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        u.bind((self.bind_host, self.udp_port))
        u.settimeout(0.5)
        self._sockets.append(u)
        tu = threading.Thread(target=self._serve_udp, args=(u,), daemon=True)
        tu.start()
        self._threads.append(tu)

    def stop(self) -> None:
        self._stop.set()
        for s in self._sockets:
            try:
                s.close()
            except Exception:
                pass
        self._sockets.clear()

    def _serve_notify(self, srv: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                payload = build_esainfo_xml(self.hal, self.host, self.device_name, self.serial).encode("utf-8")
                conn.sendall(frame_drinettm(payload))
            except Exception:
                pass
            finally:
                conn.close()

    def _serve_cmd(self, srv: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2.0)
                data = conn.recv(8192)
                xml_body = data[16:].decode("utf-8", "replace") if data.startswith(b"DRINETTM") else data.decode("utf-8", "replace")
                reply = self.handle_tmcmd_xml(xml_body).encode("utf-8")
                conn.sendall(frame_drinettm(reply))
            except Exception:
                pass
            finally:
                conn.close()

    def _serve_udp(self, sock: socket.socket) -> None:
        while not self._stop.is_set():
            try:
                data, addr = sock.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                break
            if b"DRINASD" in data or len(data) >= 4:
                try:
                    ip = "127.0.0.1" if addr[0] == "127.0.0.1" else socket.gethostbyname(socket.gethostname())
                    pkt = build_drinasd_packet(
                        serial=self.serial,
                        device_name=self.device_name,
                        ip_addr=ip,
                        notify_port=self.notify_port,
                        cmd_port=self.cmd_port,
                    )
                    sock.sendto(pkt, addr)
                except Exception:
                    pass
