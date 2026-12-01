#!/usr/bin/env python3
"""Drobo 5N Self-Service Interactive Control & Light-Show Menu.

Zero-dependency, plain-English menu launcher for your Drobo 5N ("Shockwave").
Just run:
    py tools/drobo5n-leds/drobo5n_menu.py
    # or:
    python3 tools/drobo5n-leds/drobo5n_menu.py 192.168.0.112

It asks for your Drobo 5N IP address, auto-detects v1 (`CmdID 51`), v2 (`ledtest bays`
5-bay drive LEDs), and Linux Admin SSH (TCP 22), and lets you run light shows, paint
custom static LEDs, run hardware diagnostics, open an interactive VxWorks console, or
launch an Admin SSH session with plain numbered choices.
"""

from __future__ import annotations

import argparse
import html
import os
import shutil
import subprocess
import sys
from pathlib import Path

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

import drobo5n_leds as leds  # noqa: E402

_PRESET_LIST = list(leds.PRESET_DESCRIPTIONS.keys())


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        raw = input(f"{prompt}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""
    return raw if raw else default


def _ask_int(prompt: str, default: int, lo: int, hi: int) -> int:
    while True:
        val_s = _ask(prompt, str(default))
        if not val_s:
            return default
        try:
            v = int(val_s, 0)
            if lo <= v <= hi:
                return v
        except ValueError:
            pass
        print(f"  Please enter a whole number between {lo} and {hi}.")


def _ask_float(prompt: str, default: float, lo: float, hi: float) -> float:
    while True:
        val_s = _ask(prompt, str(default))
        if not val_s:
            return default
        try:
            v = float(val_s)
            if lo <= v <= hi:
                return v
        except ValueError:
            pass
        print(f"  Please enter a number between {lo} and {hi}.")


def _ask_color(prompt: str, default: str = "green") -> str:
    while True:
        val = _ask(f"{prompt} (green / amber / red / off)", default).lower()
        try:
            return leds._norm_color(val)
        except ValueError:
            print("  Invalid color — choose: green, amber (or yellow), red, or off.")


def probe_drobo(host: str) -> dict[str, object]:
    """Connect once over LAN and detect model, firmware, v1 CmdID 51, v2 5-bay LEDs, and SSH."""
    status: dict[str, object] = {
        "host": host,
        "reachable": False,
        "model": "Drobo 5N",
        "name": "",
        "serial": "",
        "firmware": "",
        "cmd51": False,
        "v2_bays": False,
        "ssh_open": leds.probe_tcp_port(host, 22, timeout=1.5),
        "error": "",
    }
    try:
        with leds.DroboNetClient(host, timeout=5.0) as client:
            status["reachable"] = True
            info = client.device_info
            status["model"] = info.get("model", "Drobo 5N")
            status["name"] = info.get("name", "")
            status["serial"] = client.esaid or info.get("serial", "")
            status["firmware"] = info.get("firmware", "")
            esa_resp = client.send_tmcmd(51, "<Params><ESACommand>ledman</ESACommand></Params>")
            cmd51_ok = (
                "showLEDCommandHandler" in esa_resp
                or "LEDMan" in esa_resp
                or "<Result>0</Result>" in esa_resp
            )
            status["cmd51"] = cmd51_ok
            if cmd51_ok:
                lt_resp = client.send_tmcmd(51, "<Params><ESACommand>ledtest</ESACommand></Params>")
                lt_txt = leds.extract_result_details(lt_resp)
                status["v3_hardened"] = "[v3]" in lt_txt
                status["v2_bays"] = ("[v2]" in lt_txt) or ("[v3]" in lt_txt)
    except Exception as exc:  # noqa: BLE001
        status["error"] = str(exc)
    return status


def _print_banner(status: dict[str, object] | None) -> None:
    print()
    print("=" * 72)
    print("   OpenDroboProject — Drobo 5N Self-Service Control & Light-Show Menu")
    print("=" * 72)
    if status is None:
        print("  Target : OFFLINE PREVIEW MODE (no Drobo IP set)")
        print("=" * 72)
        return

    host = status["host"]
    if status["reachable"]:
        print(
            f"  Drobo  : {status['model']} ({status['name'] or 'Drobo'}) @ {host}"
        )
        print(
            f"  Info   : Serial {status['serial'] or '?'} | Firmware {status['firmware'] or '?'}"
        )
        c51 = "UNLOCKED (v3 Hardened!)" if status.get("v3_hardened") else ("UNLOCKED (v1+)" if status["cmd51"] else "BLOCKED (Stock FW)")
        bays = (
            "UNLOCKED (v3 Hardened — ALL 17 LEDs + Boot Cylon + UPS/SSH!)"
            if status.get("v3_hardened")
            else (
                "UNLOCKED (v2 — ALL 5 Drive Bays + 10 Blue + Power + PWM!)"
                if status["v2_bays"]
                else ("v1 only (10 Blue + Power + PWM; flash v3 for all 17 LEDs)" if status["cmd51"] else "Locked")
            )
        )
        ssh = f"OPEN (ssh root@{host})" if status["ssh_open"] else "Closed"
        print(f"  LAN C51: {c51}")
        print(f"  LEDs   : {bays}")
        print(f"  SSH 22 : {ssh}")
    else:
        print(f"  Drobo  : {host} — UNREACHABLE over LAN TCP 5000/5001 ({status['error']})")
        if status["ssh_open"]:
            print(f"  SSH 22 : OPEN (ssh root@{host})")
    print("=" * 72)


def _run_show(host: str, preset: str, status: dict[str, object]) -> None:
    if not status.get("cmd51"):
        print("\n  CmdID 51 is currently blocked on this Drobo.")
        print("  Flash Custom Firmware v1 or v2 via Drobo Dashboard Manual Update first!")
        return
    cycles = _ask_int("How many cycles? (0 = loop forever until Ctrl+C)", 3, 0, 9999)
    speed = _ask_float("Speed multiplier (0.5 = chill, 1.0 = normal, 3.0 = fast, 5.0 = turbo)", 1.0, 0.25, 5.0)
    argv = [
        "show",
        preset,
        "--mode",
        "net",
        "--host",
        host,
        "--cycles",
        str(cycles),
        "--speed",
        str(speed),
    ]
    if speed > 2.0:
        argv.append("--allow-fast")
    if status.get("v2_bays"):
        argv.append("--bays-v2")
    print()
    leds.main(argv)


def _menu_pick_preset(host: str, status: dict[str, object], preview_only: bool = False) -> None:
    print("\nAvailable Light-Show Presets:")
    for idx, name in enumerate(_PRESET_LIST, 1):
        desc = leds.PRESET_DESCRIPTIONS[name]
        print(f"  {idx:2d}. {name:<13s} — {desc[:78]}")
    choice = _ask_int("Pick a preset number (0 to cancel)", 1, 0, len(_PRESET_LIST))
    if choice == 0:
        return
    preset = _PRESET_LIST[choice - 1]
    if preview_only:
        cycles = _ask_int("Preview cycles (0 = forever until Ctrl+C)", 1, 0, 999)
        speed = _ask_float("Speed multiplier (0.5 = chill .. 5.0 = turbo)", 1.0, 0.25, 5.0)
        argv = ["show", preset, "--preview", "--cycles", str(cycles), "--speed", str(speed)]
        if speed > 2.0:
            argv.append("--allow-fast")
        leds.main(argv)
    else:
        _run_show(host, preset, status)


def _menu_static_painter(host: str, status: dict[str, object]) -> None:
    if not status.get("cmd51"):
        print("\n  CmdID 51 is blocked — flash v1/v2 firmware first!")
        return
    print("\nPaint Custom Static Front-Panel LEDs:")
    argv = ["set", "--mode", "net", "--host", host]
    if status.get("v2_bays"):
        print("  Choose colors for the 5 vertical Drive Bays (Top -> Bottom):")
        quick = _ask("Quick fill all 5 bays with one color, or type 'custom'", "custom").lower()
        if quick != "custom":
            c = leds._norm_color(quick)
            bays = [c] * 5
        else:
            bays = [_ask_color(f"  Bay {i} ({'Top' if i == 1 else 'Bottom' if i == 5 else 'Middle'})", "green") for i in range(1, 6)]
        argv.extend(["--bays", *bays])
    else:
        print("  (Skipping 5 Drive Bays — v1 firmware detected; flash v2 to control drive bays!)")

    blue = _ask("Blue capacity bar (e.g. 50%, 100%, 0%, 0x155, or blank to skip)", "50%")
    if blue:
        argv.extend(["--blue", blue])
    pwr = _ask_color("Power LED color", "green")
    argv.extend(["--power", pwr])
    if status.get("v2_bays"):
        act = _ask("Data Activity LED (on / off)", "on").lower()
        if act in ("on", "off"):
            argv.extend(["--activity", act])
    br = _ask("Master brightness 0..31 (blank to keep current)", "26")
    if br:
        argv.extend(["--brightness", br])

    print("\nApplying static LEDs...")
    leds.main(argv)


def _menu_brightness_night_blink(host: str, status: dict[str, object]) -> None:
    print("\nBrightness, Night Mode & Identify Blink:")
    print("  1. Blink Identify Lights (works even on stock firmware!)")
    print("  2. Toggle Night Mode (CmdID 76 — works even on stock firmware!)")
    print("  3. Set LED Brightness Level (1..64 via CmdID 51 ledLevel)")
    print("  0. Back")
    sub = _ask_int("Select option", 0, 0, 3)
    if sub == 1:
        sec = _ask_int("Blink for how many seconds?", 10, 1, 120)
        leds.main(["net-cmd", "--host", host, "--identify", str(sec)])
    elif sub == 2:
        leds.main(["net-cmd", "--host", host, "--night-mode"])
        print("  Toggled Night Mode.")
    elif sub == 3:
        if not status.get("cmd51"):
            print("  Requires v1/v2 firmware (CmdID 51).")
            return
        lvl = _ask_int("Brightness level (1 = dimmest .. 64 = brightest, 50 = default)", 50, 1, 64)
        leds.main(["esa-cmd", "--mode", "net", "--host", host, "ledLevel", str(lvl)])


def _menu_diagnostics(host: str, status: dict[str, object]) -> None:
    if not status.get("cmd51"):
        print("\n  Diagnostics over LAN require Custom Firmware v1 or v2 (CmdID 51).")
        return
    diag_items = [
        ("showBattState", "AC rail & internal backup battery voltage (mV)"),
        ("showPMUTemps", "Board, CPU, PMU & per-bay drive temperatures + fan speed"),
        ("batVoltHistory", "Historical internal battery voltage log"),
        ("cpuTempHistory", "Historical CPU core temperature log"),
        ("listSlots", "Physical drive bay slot status"),
        ("SmartStatus", "S.M.A.R.T. health summary across inserted drives"),
        ("ledman", "Current LEDMan state & slot color registers"),
        ("version", "Firmware & BeyondRAID build versions"),
        ("help", "List all 276 built-in VxWorks commands (note: showPMUState prints to UART0 serial only)"),
    ]
    while True:
        print("\nHardware Diagnostics (CPU 0 VxWorks over LAN TCP 5001):")
        for idx, (cmd, desc) in enumerate(diag_items, 1):
            print(f"  {idx}. {cmd:<14s} — {desc}")
        print("  0. Back")
        pick = _ask_int("Select diagnostic", 0, 0, len(diag_items))
        if pick == 0:
            return
        cmd_name = diag_items[pick - 1][0]
        print(f"\n--- Running `{cmd_name}` on {host} ---")
        try:
            with leds.DroboNetClient(host, timeout=8.0) as client:
                resp = client.send_tmcmd(51, f"<Params><ESACommand>{html.escape(cmd_name)}</ESACommand></Params>")
                print(leds.extract_result_details(resp) or "(empty reply)")
        except Exception as exc:  # noqa: BLE001
            print(f"  ERROR: {exc}")


def _menu_open_ssh(host: str, status: dict[str, object]) -> None:
    print(f"\nLinux Admin SSH -> root@{host}:22")
    if not status.get("ssh_open"):
        print("  WARNING: TCP port 22 did not respond during the last probe.")
        print("  If you haven't flashed Custom Firmware v2 yet, flash `custom_5n_421_v2_leds_ssh.tdf` first,")
        print("  or use `drobo5n_leds.py wake-ssh` during the 10-second boot window on stock firmware.")
        cont = _ask("Try connecting anyway? (y/n)", "n").lower()
        if cont != "y":
            return

    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        print("  No `ssh` client found in PATH. Install OpenSSH Client or PuTTY and connect to:")
        print(f"    ssh root@{host}")
        print("  Default v2 password: opendrobo (change with `passwd && cp /etc/shadow /var/dropbear/shadow.override`)")
        return

    print("  Default v2 root password : opendrobo")
    print("  Tip 1: Once logged in, type `vxsh` for an interactive VxWorks CPU 0 console!")
    print("  Tip 2: Home (`~`) is `/mnt/DroboFS` (empty when diskless) — run `cd / && ls` to browse Linux!")
    print("  Launching SSH now (type `exit` in SSH to return to this menu)...\n")
    try:
        subprocess.run([ssh_bin, f"root@{host}"], check=False)
    except KeyboardInterrupt:
        print()


def _menu_restore(host: str, status: dict[str, object]) -> None:
    if not status.get("cmd51"):
        print("\n  CmdID 51 is blocked — nothing to stop.")
        return
    print("\nRestoring normal stock Drobo 5N LEDs...")
    argv = ["show", "restore", "--mode", "net", "--host", host]
    if status.get("v2_bays"):
        argv.append("--bays-v2")
    leds.main(argv)


def run_menu(initial_host: str = "") -> int:
    """Main interactive self-service menu loop."""
    host = initial_host.strip() or os.environ.get("DROBO_HOST", "").strip()
    if not host:
        print("\nWelcome to the OpenDroboProject Drobo 5N Self-Service Controller!")
        host = _ask(
            "Enter your Drobo 5N IP address (e.g. 192.168.0.112, or 'preview' for offline demo)",
            "192.168.0.112",
        )
    if not host:
        return 0

    status: dict[str, object] | None
    if host.lower() == "preview":
        status = None
    else:
        print(f"\nConnecting to Drobo 5N at {host} (UDP 5002 -> TCP 5000/5001 + SSH probe)...")
        status = probe_drobo(host)

    while True:
        _print_banner(status)
        print("  1. Run the APESHIT Light Show!        (6-act multi-color full-panel show)")
        print("  2. Pick Any Light Show Preset         (Cylon, VU-Meter, Rainbow, Disco, Breathe...)")
        print("  3. Paint Custom Static Lights         (Set individual Bay, Blue, Power & Brightness)")
        print("  4. Brightness, Night Mode & Blink     (Dimmer, Night Mode, Identify Blink)")
        print("  5. Terminal Preview (Offline Demo)    (Preview any show right here in terminal)")
        print("  6. Hardware Diagnostics               (PMU, Battery, Temps, Bays, S.M.A.R.T.)")
        print("  7. Interactive VxWorks Console (LAN)  (Run any of 276 runesa.vxe commands — no SSH!)")
        print("  8. Open Linux Admin SSH (root@Drobo)  (Persistent Dropbear root shell + `vxsh`)")
        print("  9. Restore Normal Stock Drobo LEDs    (Stop shows & refresh real bay health LEDs)")
        print(" 10. Change Drobo IP / Re-check Status")
        print("  0. Exit")
        print()

        choice = _ask("Select an option (0-10)", "1")
        if choice == "0" or choice.lower() in ("q", "quit", "exit"):
            print("Goodbye!")
            return 0

        if choice == "5":
            _menu_pick_preset(host, status or {}, preview_only=True)
            continue

        if choice == "10":
            new_host = _ask("Enter Drobo 5N IP address (or 'preview')", host)
            if new_host:
                host = new_host
                if host.lower() == "preview":
                    status = None
                else:
                    print(f"\nConnecting to Drobo 5N at {host}...")
                    status = probe_drobo(host)
            continue

        if status is None:
            print("\n  You are in offline preview mode — pick option 10 to enter your Drobo 5N IP first!")
            continue

        if choice == "1":
            _run_show(host, "apeshit", status)
        elif choice == "2":
            _menu_pick_preset(host, status, preview_only=False)
        elif choice == "3":
            _menu_static_painter(host, status)
        elif choice == "4":
            _menu_brightness_night_blink(host, status)
        elif choice == "6":
            _menu_diagnostics(host, status)
        elif choice == "7":
            if not status.get("cmd51"):
                print("\n  Requires Custom Firmware v1 or v2 (CmdID 51).")
            else:
                print()
                leds.main(["vxsh", "--host", host])
        elif choice == "8":
            _menu_open_ssh(host, status)
        elif choice == "9":
            _menu_restore(host, status)
        else:
            print(f"  Unknown choice {choice!r} — please pick 0 to 10.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="drobo5n_menu.py",
        description="Friendly self-service interactive menu for Drobo 5N LED light shows, diagnostics, VxWorks console & Admin SSH.",
    )
    parser.add_argument("host", nargs="?", default="", help="Optional Drobo 5N IP address (prompts interactively if omitted)")
    args = parser.parse_args(argv)
    return run_menu(initial_host=args.host)


if __name__ == "__main__":
    raise SystemExit(main())
