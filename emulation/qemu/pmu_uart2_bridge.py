#!/usr/bin/env python3
"""QEMU UART2 <-> Tier 1 TI MSP430F2252 Live TCP Serial Bridge (`emulation/qemu/pmu_uart2_bridge.py`).

Listens on TCP `127.0.0.1:4302` so `qemu-system-arm -M drobo-armada-xp -serial tcp:127.0.0.1:4302`
plugs its virtual Armada XP `UART2` straight into our Tier 1 `Msp430F2252Sim` CPU running
real `App_Immortal_v124` firmware!

Every byte written by ARM32 VxWorks / U-Boot / Linux to `0xD0012200` arrives here over TCP,
triggers real TI MSP430 `USCI_A0` RX/TX interrupts, and streams the real PMU firmware reply
(`1.0.0x307C`, `s`, etc.) straight back into QEMU `UART2`!
"""

from __future__ import annotations

import argparse
import socket
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "emulation"), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from build_immortal_pmu import DEFAULT_STOCK_TXT, build_immortal_memory, parse_ti_txt  # noqa: E402
from emulation.msp430_sim import Msp430F2252Sim, SR_GIE  # noqa: E402


def boot_pmu() -> Msp430F2252Sim:
    stock = parse_ti_txt(DEFAULT_STOCK_TXT)
    mem, _ = build_immortal_memory(stock, layer="app-only", power_on="stay-off", version=124)
    sim = Msp430F2252Sim(mem)
    sim.run_until(max_steps=450_000, stop_pcs={0xE5F0})
    sim.run_until(max_steps=60_000, stop_fn=lambda m: bool(m.r[2] & SR_GIE))
    sim.drain_uart_tx()
    return sim


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Live TCP serial bridge: QEMU UART2 <-> Tier 1 MSP430F2252 PMU")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4302)
    args = ap.parse_args(argv)

    sim = boot_pmu()
    print(f"[PMU-BRIDGE] TI MSP430F2252 App_Immortal_v124 booted -> listening on {args.host}:{args.port}")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as srv:
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind((args.host, args.port))
        srv.listen(2)
        while True:
            conn, addr = srv.accept()
            print(f"[PMU-BRIDGE] QEMU UART2 connected from {addr[0]}:{addr[1]}")
            with conn:
                while True:
                    chunk = conn.recv(64)
                    if not chunk:
                        break
                    for b in chunk:
                        sim.feed_uart(bytes([b]))
                        sim.run_until(max_steps=60_000 if b in (0x0D, 0x0A) else 4_000)
                        reply = sim.drain_uart_tx()
                        if reply:
                            conn.sendall(reply)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
