#!/usr/bin/env python3
"""Drobo 5N Front-Panel LED Light-Show Controller & Lab-Mode `.tdf` Builder.

Dedicated zero-dependency Python 3 utility for the Drobo 5N ("Shockwave") front panel:
  - 5 vertical bi-color Drive-Bay LEDs (Green / Amber / Red / Off) — `i2c-1 @ 0x20`
  - 10 horizontal Blue Capacity-Gauge LEDs (left -> right)         — `i2c-0 @ 0x21`
  - Power LED (Green / Amber / Red / Off)                          — SoC GPIO 28 & 35
  - Drive Activity LED (On / Off)                                  — SoC GPIO 26
  - Master PWM Brightness Dimmer (0..31 / 1..64)                   — TI MSP430 UART2

Running with NO subcommand launches the default **`apeshit`** 6-act multi-color,
multi-pattern, brightness-modulated light show (smooth 160 ms non-epileptic cadence).

Supported Backends (`--mode`):
  1. `i2c` (Mainline Debian 13 on Drobo 5N — locally or remotely via `--ssh root@<ip>`):
     Full 100% control of all 5 Drive Bay LEDs, all 10 Blue LEDs, Power LED, Activity LED,
     and MSP430 PMU brightness PWM (`/dev/ttyS2`).
  2. `esa` (Stock Dual-OS Drobo 5N — locally over SSH or remotely via `--ssh root@<ip>`):
     Drives the built-in VxWorks `tLedSeq` hardware sequencer (`esa vxcmd ledseq capacity`
     with arbitrary 10-bit hex bitmasks `0..3ff`, `esa vxcmd ledseq power`, and `ledLevel`).
  3. `net` (Stock Dual-OS Drobo 5N over LAN TCP 5001 — zero SSH required!):
     Performs verified UDP 5002 discovery + TCP 5000 notify + TCP 5001 `<TMCmd>` framing
     for `CmdID 26` (Identify / Blink Lights), `CmdID 8` (Set Dimming), `CmdID 76` (Night
     Mode), and `CmdID 51` (`eCmdRunESACommand` — unlocked by our 8-byte Lab-Mode `.tdf`).

Quick Examples:
    # Preview the default "apeshit" light show live in your terminal (works on Windows/macOS/Linux!):
    python tools/drobo5n-leds/drobo5n_leds.py --preview --cycles 1

    # Run the default "apeshit" light show on Mainline Debian 13 (locally or over SSH):
    python tools/drobo5n-leds/drobo5n_leds.py --mode i2c --cycles 0
    python tools/drobo5n-leds/drobo5n_leds.py --mode i2c --ssh root@192.168.1.50 --cycles 2

    # Run the "apeshit" light show on Stock Dual-OS 5N (SSH or LAN Lab-Mode TCP 5001):
    python tools/drobo5n-leds/drobo5n_leds.py --mode esa --ssh root@192.168.1.50 --cycles 2
    python tools/drobo5n-leds/drobo5n_leds.py --mode net --host 192.168.1.50 --cycles 2

    # Build & verify a Custom FW v2 .tdf from known-good official 4.2.1 (safe offline build):
    python tools/drobo5n-leds/drobo5n_leds.py build-tdf \\
        --variant v2 \\
        --base devices/drobo-5n/firmware/4.2.1/release.Drobo5N.4-2-1.tdf \\
        --out custom_5n_421_v2_leds_ssh.tdf

    # Trigger stock 5N boot-time Dropbear SSH on UDP 4999:
    python tools/drobo5n-leds/drobo5n_leds.py wake-ssh --host 192.168.1.50

See `tools/drobo5n-leds/README.md` for the full hardware wiki, show guide, safety notes,
and complete option/variable/passthrough reference.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import os
import re
import shlex
import socket
import struct
import subprocess
import sys
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

# Allow importing sibling tools/tdf_pack.py whether invoked directly or as a module
_THIS_DIR = Path(__file__).resolve().parent
_TOOLS_DIR = _THIS_DIR.parent
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))
import tdf_pack  # noqa: E402

# ---------------------------------------------------------------------------
# Verified Hardware Constants & Firmware Offsets (Drobo 5N "Shockwave")
# ---------------------------------------------------------------------------

# Known PULLED / VERIFIED BAD Drobo 5N firmware releases — REFUSE to build custom images on these!
# Drobo pulled 4.3.0 and 4.3.1 after verified bugs; ALWAYS use known-good 4.2.1!
PULLED_BAD_TDF_BUILD_TAGS: dict[int, str] = {
    0x007DCA98: "Drobo 5N 4.3.0 (PULLED BY DROBO — VERIFIED BAD)",
    0x007ECAF9: "Drobo 5N 4.3.1 (PULLED BY DROBO — VERIFIED BAD)",
}

# Verified surgical 1-byte `RunEsaCommand` gate in `HAManager::systemOperation` (`runesa.vxe` `RTPI` / ROMFS):
#   Drobo 5N (12 B): `cmp r0, #0; bne +0x38; mov r0, r7`  (`000050e3 0e00001a 0700a0e1` -> `...0e0000ea...`)
#   Drobo 5D (12 B): `cmp r0, #0; bne +0x38; mov r0, r6`  (`000050e3 0e00001a 0600a0e1` -> `...0e0000ea...`)
#   ONLY 1 SINGLE BYTE changes (`0x1A` -> `0xEA`), unlocking `CmdID 51` (5N LAN) or SCSI `0xEA` `SYSOP 0x0A`
#   (5D USB 3.0 / Thunderbolt) without touching any of the 200+ other `InLabMode()` QA assertion sites!
RUNESA_GATE_ORIGINAL = bytes.fromhex("000050e30e00001a0700a0e1")
RUNESA_GATE_PATCHED = bytes.fromhex("000050e30e0000ea0700a0e1")
RUNESA_5D_GATE_ORIGINAL = bytes.fromhex("000050e30e00001a0600a0e1")
RUNESA_5D_GATE_PATCHED = bytes.fromhex("000050e30e0000ea0600a0e1")
KNOWN_RUNESA_GATE_OFFSETS: dict[str, int] = {
    "4.2.1": 0x001255BC,
    "5D-4.2.3": 0x00139A8C,
}

# Optional full-Lab-Mode `InLabMode()` prologue (only used if `--full-labmode` is explicitly passed):
#   Original prologue: `mov r12, sp; push {r4, r5, r6, r11, r12, lr, pc}`
#   Patched prologue : `mov r0, #1; bx lr`
INLABMODE_ORIGINAL = bytes.fromhex("0dc0a0e170d82de9")
INLABMODE_PATCHED = bytes.fromhex("0100a0e31eff2fe1")
KNOWN_INLABMODE_OFFSETS: dict[str, int] = {
    "4.2.1": 0x002AD05C,
}

# Verified `bspBlueLedMap` (vxWorks 4.2.1 @ 0x013a1fb8) for PCA9555 on i2c-0 @ 0x21 (active-HIGH)
BLUE_LED_MAP: tuple[int, ...] = (0, 4, 1, 5, 2, 6, 3, 7, 8, 9)

# Verified active-LOW 2-bit color truth table for PCA9555 on i2c-1 @ 0x20 (odd=Red_n, even=Green_n)
BAY_COLOR_BITS: dict[str, int] = {
    "amber": 0b00,
    "yellow": 0b00,
    "red": 0b01,
    "green": 0b10,
    "off": 0b11,
}

# Verified Armada XP SoC GPIOs (active-LOW: 0 = ON, 1 = OFF)
POWER_LED_GPIOS: dict[str, tuple[int, int]] = {
    # color -> (GPIO 28 Green_n, GPIO 35 Red_n)
    "amber": (0, 0),
    "yellow": (0, 0),
    "red": (1, 0),
    "green": (0, 1),
    "off": (1, 1),
}
GPIO_ACTIVITY = 26  # Active-LOW: 0 = ON, 1 = OFF
GPIO_POWER_GREEN = 28
GPIO_POWER_RED = 35

# Verified `LEDCtlList` (vxWorks 4.2.1 @ 0x013a25e0) hex IDs for `esa vxcmd ledseq`
ESA_LED_IDS: dict[str, str] = {
    "power": "power",          # 0x0001 -> bspSetPowerLED
    "capacity": "capacity",    # 0x0010 -> bspSetCapLED (accepts 10-bit hex mask 0..3ff!)
    "dim": "1000",             # 0x1000 -> bspSetDim (raw hex ID accepted by _Stoul base 16!)
    "sysfault": "sysfault",    # 0x0004
    "powerwait": "powerwait",  # 0x0002
    "bladefault": "bladefault",  # 0x0008
    "expfault": "expfault",    # 0x0040
    "fanfault": "fanfault",    # 0x0020
}

# Default timing (160 ms = ~6.25 fps: lively, fluid, and safely non-epileptic)
DEFAULT_DELAY_SEC = 0.16
MIN_SAFE_DELAY_SEC = 0.08  # Guardrail unless --allow-fast is passed

# Canonical color names accepted everywhere
VALID_COLORS = ("off", "green", "amber", "yellow", "red")


def _norm_color(col: str) -> str:
    c = col.strip().lower()
    if c == "yellow":
        return "amber"
    if c not in ("off", "green", "amber", "red"):
        raise ValueError(f"Unsupported LED color {col!r} (expected: off, green, amber/yellow, red)")
    return c


# ---------------------------------------------------------------------------
# Light-Show Frame Model & Preset Choreography
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LedFrame:
    """One visual snapshot of the entire Drobo 5N front panel."""

    blue_mask: int                        # 10-bit mask: bit 0 (left) .. bit 9 (right)
    bays: tuple[str, str, str, str, str]  # Bay 0 (Top) .. Bay 4 (Bottom)
    power: str = "green"                  # Power LED: off / green / amber / red
    activity: bool = False                # Activity LED (next to blue gauge)
    brightness: int | None = None         # MSP430 PMU brightness 0..31 (None = unchanged)
    delay_scale: float = 1.0              # Multiplier on base frame delay
    label: str = ""                       # Optional act/cue name for --preview / --dry-run


PRESET_DESCRIPTIONS: dict[str, str] = {
    "apeshit": (
        "DEFAULT — 6-act multi-color, multi-pattern, brightness-modulated light show using "
        "every LED on the 5N front panel (comet sweep, plasma burst, stereo VU-meter + stacked "
        "bay peaks, marquee cascade, smooth MSP430 PWM breathing, and finale curtain-call)."
    ),
    "cylon": "Smooth 3-LED glowing blue Knight-Rider comet sweeping left <-> right + trailing bay glow.",
    "vu-meter": "Bouncing 10-LED horizontal blue audio equalizer + vertical Green->Amber->Red bay peak meter.",
    "rainbow-wave": "Rolling Green -> Amber -> Red wave down Bays 0..4 paired with a travelling blue ripple.",
    "marquee": "Rotating 2-on/2-off theater marquee chase across the 10 blue LEDs + alternating bay colors.",
    "center-burst": "Expanding/contracting diamond burst from the center of the blue bar + symmetric bays.",
    "cascade": "Waterfall raindrop fill down all 5 bays and across all 10 blue LEDs.",
    "breathe": "Calm slow MSP430 PWM brightness fade (5 <-> 31) across a full vibrant color palette.",
    "traffic": "Classic vertical Green -> Amber -> Red traffic-light cascade down Bays 0..4.",
    "disco": "Upbeat alternating multi-color bay weave + interlocking blue checkerboard (non-epileptic).",
    "heartbeat": "Relaxed double-pulse 'lub-dub' green/blue heartbeat with gentle brightness swell.",
    "all-on": "Static test: all 10 blue LEDs ON, all 5 bays AMBER, Power GREEN, Activity ON, brightness 28.",
    "all-off": "Blackout: turns off all 10 blue LEDs, all 5 bays, Power LED, and Activity LED.",
    "restore": "Restores clean healthy Drobo defaults (5 bays GREEN, Power GREEN, blue OFF, brightness 25).",
}


def _blue_bar(count: int) -> int:
    """Return 10-bit mask with the leftmost `count` (0..10) blue LEDs lit."""
    n = max(0, min(10, count))
    return (1 << n) - 1


def _blue_comet(center: int, width: int = 3) -> int:
    """Return a 10-bit mask for a glowing comet centered at `center`."""
    mask = 0
    half = width // 2
    for i in range(center - half, center + half + 1):
        if 0 <= i < 10:
            mask |= 1 << i
    return mask


def _vu_bays(level_0_to_10: int) -> tuple[str, str, str, str, str]:
    """Map a 0..10 level onto the 5 vertical bays (Bay 4 bottom = Green -> Bay 0 top = Red)."""
    # Bay 4 (bottom) lights at >=2, Bay 3 at >=4, Bay 2 at >=6, Bay 1 at >=8, Bay 0 (top) at >=9
    thresholds = (9, 8, 6, 4, 2)
    palette = ("red", "amber", "amber", "green", "green")
    return tuple(
        palette[i] if level_0_to_10 >= thresholds[i] else "off"
        for i in range(5)
    )  # type: ignore[return-value]


def build_preset_frames(preset: str) -> list[LedFrame]:
    """Generate the exact ordered sequence of `LedFrame` objects for a named preset."""
    p = preset.strip().lower()

    if p == "cylon":
        path = list(range(10)) + list(range(8, 0, -1))
        bay_cycle = ["green", "amber", "red", "amber", "green"]
        frames: list[LedFrame] = []
        for idx, pos in enumerate(path):
            active_bay = pos // 2
            bays = tuple(
                bay_cycle[b] if b == active_bay else "off"
                for b in range(5)
            )
            frames.append(
                LedFrame(
                    blue_mask=_blue_comet(pos, width=3),
                    bays=bays,  # type: ignore[arg-type]
                    power="green" if pos < 5 else "amber",
                    activity=(idx % 2 == 0),
                    brightness=26,
                    label="Cylon Comet",
                )
            )
        return frames

    if p == "vu-meter":
        levels = [2, 5, 8, 10, 9, 6, 3, 7, 10, 8, 5, 9, 10, 7, 4, 2]
        frames = []
        for idx, lvl in enumerate(levels):
            pwr = "red" if lvl >= 9 else ("amber" if lvl >= 6 else "green")
            bright = 14 + int((lvl / 10) * 17)  # 14..31 proportional to peak
            frames.append(
                LedFrame(
                    blue_mask=_blue_bar(lvl),
                    bays=_vu_bays(lvl),
                    power=pwr,
                    activity=(lvl >= 7),
                    brightness=bright,
                    label="VU-Meter Equalizer",
                )
            )
        return frames

    if p == "rainbow-wave":
        ring = ("green", "green", "amber", "red", "amber")
        frames = []
        for step in range(15):
            bays = tuple(ring[(b + step) % len(ring)] for b in range(5))
            # Smooth 4-LED travelling blue wave wrapping around 10 LEDs
            mask = 0
            for k in range(4):
                mask |= 1 << ((step + k) % 10)
            pwr = ("green", "amber", "red")[step % 3]
            frames.append(
                LedFrame(
                    blue_mask=mask,
                    bays=bays,  # type: ignore[arg-type]
                    power=pwr,
                    activity=(step % 3 == 0),
                    brightness=26,
                    label="Rainbow Wave",
                )
            )
        return frames

    if p == "marquee":
        patterns = [0b1100110011, 0b0110011001, 0b0011001100, 0b1001100110]
        bay_sets = [
            ("green", "amber", "red", "amber", "green"),
            ("amber", "red", "green", "red", "amber"),
            ("red", "green", "amber", "green", "red"),
            ("green", "red", "amber", "red", "green"),
        ]
        frames = []
        for i in range(12):
            frames.append(
                LedFrame(
                    blue_mask=patterns[i % 4],
                    bays=bay_sets[i % 4],
                    power=("green", "amber", "red", "amber")[i % 4],
                    activity=(i % 2 == 0),
                    brightness=27,
                    label="Theater Marquee",
                )
            )
        return frames

    if p == "center-burst":
        masks = [
            0b0000110000,  # center 2
            0b0001111000,  # center 4
            0b0011111100,  # center 6
            0b0111111110,  # center 8
            0b1111111111,  # all 10
            0b1111001111,  # hollow out
            0b1110000111,
            0b1100000011,
            0b1000000001,
            0b1100000011,
            0b0111111110,
            0b0011111100,
            0b0001111000,
        ]
        bay_frames = [
            ("off", "off", "green", "off", "off"),
            ("off", "amber", "green", "amber", "off"),
            ("red", "amber", "green", "amber", "red"),
            ("amber", "red", "amber", "red", "amber"),
            ("green", "amber", "red", "amber", "green"),
            ("red", "green", "amber", "green", "red"),
            ("amber", "green", "off", "green", "amber"),
            ("red", "off", "off", "off", "red"),
            ("amber", "off", "green", "off", "amber"),
            ("green", "amber", "green", "amber", "green"),
            ("amber", "red", "amber", "red", "amber"),
            ("off", "amber", "green", "amber", "off"),
            ("off", "off", "green", "off", "off"),
        ]
        frames = []
        for idx, (bm, bf) in enumerate(zip(masks, bay_frames)):
            frames.append(
                LedFrame(
                    blue_mask=bm,
                    bays=bf,
                    power=("green", "amber", "red")[idx % 3],
                    activity=(bm == 0x3FF),
                    brightness=22 + (idx % 4) * 3,
                    label="Center Plasma Burst",
                )
            )
        return frames

    if p == "cascade":
        frames = []
        for step in range(1, 11):
            bays_lit = min(5, (step + 1) // 2)
            col = "green" if step <= 4 else ("amber" if step <= 7 else "red")
            bays = tuple(col if b < bays_lit else "off" for b in range(5))
            frames.append(
                LedFrame(
                    blue_mask=_blue_bar(step),
                    bays=bays,  # type: ignore[arg-type]
                    power=col,
                    activity=True,
                    brightness=18 + step,
                    label="Cascade Fill",
                )
            )
        for step in range(9, -1, -1):
            bays_lit = min(5, (step + 1) // 2)
            col = "amber" if step >= 5 else "green"
            bays = tuple(col if b >= (5 - bays_lit) else "off" for b in range(5))
            frames.append(
                LedFrame(
                    blue_mask=((0x3FF << (10 - step)) & 0x3FF) if step else 0,
                    bays=bays,  # type: ignore[arg-type]
                    power=col if step else "green",
                    activity=(step > 0),
                    brightness=18 + step,
                    label="Cascade Drain",
                )
            )
        return frames

    if p == "breathe":
        ramp = [31, 27, 23, 19, 15, 11, 7, 5, 7, 11, 15, 19, 23, 27, 31]
        palettes = [
            ("green", "green", "amber", "amber", "red"),
            ("red", "amber", "green", "amber", "red"),
        ]
        frames = []
        for idx, br in enumerate(ramp):
            pal = palettes[0] if idx < 8 else palettes[1]
            frames.append(
                LedFrame(
                    blue_mask=0x3FF,
                    bays=pal,
                    power="green" if br >= 15 else "amber",
                    activity=(br >= 23),
                    brightness=br,
                    delay_scale=1.25,
                    label="MSP430 PWM Breathe",
                )
            )
        return frames

    if p == "traffic":
        bays_seq = [
            ("green", "off", "off", "off", "off"),
            ("amber", "green", "off", "off", "off"),
            ("red", "amber", "green", "off", "off"),
            ("off", "red", "amber", "green", "off"),
            ("off", "off", "red", "amber", "green"),
            ("off", "off", "off", "red", "amber"),
            ("off", "off", "off", "off", "red"),
            ("off", "off", "off", "off", "off"),
        ]
        return [
            LedFrame(
                blue_mask=_blue_bar(min(10, (i + 1) * 2)) if i < 5 else _blue_bar(max(0, (7 - i) * 3)),
                bays=bf,
                power=("green", "amber", "red")[i % 3],
                activity=(i % 2 == 0),
                brightness=25,
                delay_scale=1.15,
                label="Traffic Waterfall",
            )
            for i, bf in enumerate(bays_seq)
        ]

    if p == "disco":
        combos = [
            (0x155, ("green", "amber", "red", "amber", "green"), "green", True, 29),
            (0x2AA, ("red", "green", "amber", "green", "red"), "amber", False, 24),
            (0x1B6, ("amber", "red", "green", "red", "amber"), "red", True, 30),
            (0x249, ("green", "red", "amber", "green", "amber"), "amber", False, 25),
            (0x333, ("red", "amber", "green", "amber", "red"), "green", True, 31),
            (0x0CC, ("amber", "green", "red", "green", "amber"), "red", False, 22),
        ]
        return [
            LedFrame(bm, bf, pwr, act, br, delay_scale=1.1, label="Disco Weave")
            for bm, bf, pwr, act, br in combos * 2
        ]

    if p == "heartbeat":
        seq = [
            (0b0000110000, ("off", "off", "green", "off", "off"), "green", False, 14, 1.0),
            (0b0011111100, ("off", "green", "green", "green", "off"), "green", True, 28, 0.9),
            (0b0000110000, ("off", "off", "green", "off", "off"), "green", False, 16, 0.9),
            (0b1111111111, ("green", "green", "amber", "green", "green"), "amber", True, 31, 1.0),
            (0b0011111100, ("off", "green", "green", "green", "off"), "green", False, 20, 1.1),
            (0b0000110000, ("off", "off", "green", "off", "off"), "green", False, 12, 1.5),
            (0b0000000000, ("off", "off", "off", "off", "off"), "green", False, 10, 2.0),
        ]
        return [
            LedFrame(bm, bf, pwr, act, br, delay_scale=ds, label="Heartbeat")
            for bm, bf, pwr, act, br, ds in seq
        ]

    if p == "all-on":
        return [LedFrame(0x3FF, ("amber",) * 5, "green", True, 28, label="All ON")]

    if p == "all-off":
        return [LedFrame(0x000, ("off",) * 5, "off", False, 25, label="All OFF")]

    if p == "restore":
        return [LedFrame(0x000, ("green",) * 5, "green", False, 25, label="Restore Healthy Default")]

    if p == "apeshit":
        # 6-Act Choreographed Master Light Show (smooth 160 ms baseline — energetic, colorful, non-epileptic!)
        show: list[LedFrame] = []

        # Act 1: Cylon Comet + Opposing Rising Bay Wave (12 frames)
        act1_path = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 7, 5, 3, 1]
        ring = ("green", "amber", "red", "amber", "green")
        for idx, pos in enumerate(act1_path):
            bays = tuple(ring[(4 - b + idx) % len(ring)] for b in range(5))
            show.append(
                LedFrame(
                    blue_mask=_blue_comet(pos, width=3),
                    bays=bays,  # type: ignore[arg-type]
                    power=("green", "amber", "red")[idx % 3],
                    activity=(idx % 2 == 0),
                    brightness=22 + (idx % 5) * 2,
                    label="Act 1/6: Comet + Bay Wave",
                )
            )

        # Act 2: Center-Out Plasma Burst + Multi-Color Bay Clash (10 frames)
        for f in build_preset_frames("center-burst")[:10]:
            show.append(
                LedFrame(
                    f.blue_mask, f.bays, f.power, f.activity, f.brightness, 1.0,
                    label="Act 2/6: Center Plasma Burst",
                )
            )

        # Act 3: Stereo VU-Meter Bounce + Vertical Bay Peak Meter + Dynamic PWM (12 frames)
        for f in build_preset_frames("vu-meter")[:12]:
            show.append(
                LedFrame(
                    f.blue_mask, f.bays, f.power, f.activity, f.brightness, 1.0,
                    label="Act 3/6: VU-Meter & Bay Peaks",
                )
            )

        # Act 4: Interlocking Disco / Marquee Chase (10 frames)
        for f in build_preset_frames("disco")[:10]:
            show.append(
                LedFrame(
                    f.blue_mask, f.bays, f.power, f.activity, f.brightness, 1.05,
                    label="Act 4/6: Marquee Disco Weave",
                )
            )

        # Act 5: Smooth MSP430 PWM Dimmer Breathing Glow (9 frames)
        for f in build_preset_frames("breathe")[::2]:
            show.append(
                LedFrame(
                    f.blue_mask, f.bays, f.power, f.activity, f.brightness, 1.2,
                    label="Act 5/6: MSP430 PWM Breathe",
                )
            )

        # Act 6: Pincer Curtain-Call Finale Sweep (8 frames)
        pincer = [
            (0b1000000001, ("red", "off", "off", "off", "red"), "red", 24),
            (0b1100000011, ("amber", "red", "off", "red", "amber"), "amber", 26),
            (0b1110000111, ("green", "amber", "red", "amber", "green"), "amber", 28),
            (0b1111001111, ("green", "green", "amber", "green", "green"), "green", 30),
            (0b1111111111, ("amber", "amber", "amber", "amber", "amber"), "amber", 31),
            (0b1111111111, ("green", "green", "green", "green", "green"), "green", 28),
            (0b0111111110, ("green", "green", "green", "green", "green"), "green", 25),
            (0b0011111100, ("green", "green", "green", "green", "green"), "green", 25),
        ]
        for bm, bf, pwr, br in pincer:
            show.append(
                LedFrame(bm, bf, pwr, True, br, 1.15, label="Act 6/6: Finale Sweep")
            )
        return show

    raise ValueError(f"Unknown preset {preset!r}. Choose from: {', '.join(PRESET_DESCRIPTIONS)}")


# ---------------------------------------------------------------------------
# Hardware Encoders (PCA9555 I2C, Armada XP GPIO, MSP430 PMU, TCP 5001)
# ---------------------------------------------------------------------------

def encode_blue_leds(logical_mask: int) -> tuple[int, int]:
    """Convert a 10-bit logical LED mask (bit 0 = left .. bit 9 = right) to PCA9555 (port0, port1)."""
    hw_mask = 0
    for logical_idx, hw_bit in enumerate(BLUE_LED_MAP):
        if (logical_mask >> logical_idx) & 1:
            hw_mask |= 1 << hw_bit
    return hw_mask & 0xFF, (hw_mask >> 8) & 0x03


def encode_bay_leds(bay_colors: Sequence[str]) -> tuple[int, int]:
    """Convert 5 bay color names (`off`/`green`/`red`/`amber`) to active-LOW PCA9555 (port0, port1)."""
    if len(bay_colors) != 5:
        raise ValueError("Expected exactly 5 bay color entries (Bay 0 Top .. Bay 4 Bottom)")
    c = [BAY_COLOR_BITS[_norm_color(col)] for col in bay_colors]
    # Bay 0 -> bits 7:6, Bay 1 -> bits 5:4, Bay 2 -> bits 3:2, Bay 3 -> bits 1:0, Bay 4 -> Port 1 bits 1:0
    port0 = (c[0] << 6) | (c[1] << 4) | (c[2] << 2) | c[3]
    port1 = c[4] & 0x03
    return port0, port1


def encode_bay_leds_vxworks(bay_colors: Sequence[str], activity: bool | None = None) -> int:
    """Convert 5 bay colors (Bay 0 Top .. Bay 4 Bottom) + optional Activity LED to a VxWorks `LEDMan` mask.

    Verified from `LEDMan::SetSlotLed` (`0x00493458`), `LEDMan::Initialize` (`0x0049364c`),
    and `esaRegisterDeviceIoctl` (`0x54440021`):
      - Bits 0..9  : 2 bits/bay, active-LOW (`0=amber`, `1=red`, `2=green`, `3=off`)
                     Bay 0 (Top)=bits 1:0 .. Bay 4 (Bottom)=bits 9:8
      - Bits 10..11: unused slot 5 kept `0b11` (`0xC00`), matching `LEDMan::Initialize()`
      - Bit 12     : `v2` Activity LED (`⇌`, GPIO 26) override enable (`0` = stock untouched, `1` = apply bit 13)
      - Bit 13     : `v2` Activity LED state (`1` = ON, `0` = OFF via `bspSetHDActivity`)
      - Examples   : All Green = `0xEAA` (act untouched), `0x1EAA` (act OFF), `0x3EAA` (act ON).
    """
    if len(bay_colors) != 5:
        raise ValueError("Expected exactly 5 bay color entries (Bay 0 Top .. Bay 4 Bottom)")
    mask = 0xC00  # Keep unused slot 5 bits (11:10) = 0b11 (OFF), matching LEDMan::Initialize()
    for slot_idx, col in enumerate(bay_colors):
        mask |= BAY_COLOR_BITS[_norm_color(col)] << (slot_idx * 2)
    if activity is not None:
        mask |= 0x1000  # Bit 12: enable v2 Activity LED override in vxWorks ioctl 0x54440021
        if activity:
            mask |= 0x2000  # Bit 13: bspSetHDActivity(1) -> Activity LED ON
    return mask


def extract_result_details(xml_resp: str) -> str:
    """Extract and XML-unescape `<ResultDetails>...</ResultDetails>` from a `<TMCmd>` reply."""
    if not xml_resp:
        return ""
    m = re.search(r"<ResultDetails>(.*?)</ResultDetails>", xml_resp, re.DOTALL)
    return html.unescape(m.group(1)).strip() if m else xml_resp.strip()


def probe_tcp_port(host: str, port: int = 22, timeout: float = 1.5) -> bool:
    """Return True if a TCP port (e.g. Dropbear Admin SSH on port 22) accepts connections."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def encode_pmu_brightness(level_0_to_31: int, immediate: bool = False) -> bytes:
    """Format a verified MSP430 UART2 PWM brightness command (`LTnn\\n` or `LAnn\\n`, 2-digit decimal)."""
    lvl = max(0, min(31, int(level_0_to_31)))
    prefix = "LA" if immediate else "LT"
    return f"{prefix}{lvl:02d}\n".encode("ascii")


def pmu_to_esa_ledlevel(level_0_to_31: int) -> int:
    """Scale MSP430 PWM brightness (0..31) to stock `esa vxcmd ledLevel` scale (1..64)."""
    lvl = max(0, min(31, int(level_0_to_31)))
    return max(1, min(64, round(1 + (lvl / 31.0) * 63.0)))


def build_tmcmd_frame(cmd_id: int, inner_xml: str = "", esaid: str = "") -> bytes:
    """Build a 16-byte DRINETTM TCP 5001 `<TMCmd>` frame matching live Drobo Dashboard captures."""
    esa_tag = f"<ESAID>{esaid}</ESAID>" if esaid else ""
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f"<TMCmd><CmdID>{cmd_id}</CmdID>{inner_xml}{esa_tag}</TMCmd>\x00"
    ).encode("utf-8")
    return struct.pack(">8sBBBBI", b"DRINETTM", 0x0A, 0x01, 0x00, 0x00, len(xml)) + xml


def build_discovery_packet(service_id: str | None = None) -> bytes:
    """Build the verified 306-byte UDP 5002 `DRINETTM` announce packet (live pcap exact match)."""
    pkt = bytearray(306)
    pkt[0:8] = b"DRINETTM"
    pkt[12] = 0xC0
    sid_txt = service_id if service_id is not None else f"{0x76801A8C0:x}-{int(time.time())}"
    sid = sid_txt.encode("ascii")[:32]
    pkt[17 : 17 + len(sid)] = sid
    return bytes(pkt)


def build_login_frame(esaid: str) -> bytes:
    """Build the verified 220-byte TCP 5001 `cmd=0x07` login payload (ESAID at [0..19] and [20..39])."""
    payload = bytearray(220)
    raw_id = esaid.encode("ascii")[:20]
    payload[0 : len(raw_id)] = raw_id
    payload[20 : 20 + len(raw_id)] = raw_id
    return struct.pack(">8sBBBBI", b"DRINETTM", 0x07, 0x01, 0x00, 0x00, len(payload)) + bytes(payload)


def parse_blue_spec(spec: str) -> int:
    """Parse a blue LED specification: `50%`, `0x155`, `0b1010101010`, or integer `0..1023`."""
    s = spec.strip().lower()
    if s.endswith("%"):
        pct = max(0, min(100, int(s[:-1])))
        return _blue_bar((pct + 5) // 10)
    val = int(s, 0)
    if not (0 <= val <= 0x3FF):
        raise ValueError(f"Blue LED mask must be 0..0x3FF (10 bits), got {spec!r}")
    return val


# ---------------------------------------------------------------------------
# Lab-Mode `.tdf` Patch Builder (`InLabMode` 8-Byte Patch in `RTPI`)
# ---------------------------------------------------------------------------

def _find_elf_symbol(runesa_elf: bytes, sym_name: bytes) -> tuple[int, int]:
    """Return `(vaddr, file_offset)` of an exact symbol in an unstripped ARM32 ELF."""
    if runesa_elf[:4] != b"\x7fELF":
        raise ValueError("RTPI segment is not an ELF binary")
    e_shoff = struct.unpack_from("<I", runesa_elf, 0x20)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", runesa_elf, 0x2E)
    shdrs = [
        struct.unpack_from("<IIIIIIIIII", runesa_elf, e_shoff + i * e_shentsize)
        for i in range(e_shnum)
    ]
    shstr_off = shdrs[e_shstrndx][4]
    secs = {}
    for s in shdrs:
        end = runesa_elf.index(b"\x00", shstr_off + s[0])
        secs[runesa_elf[shstr_off + s[0] : end].decode("ascii", "replace")] = s
    if ".symtab" not in secs or ".strtab" not in secs:
        raise ValueError("runesa.vxe is stripped (.symtab missing); cannot locate symbols safely")
    symtab, strtab = secs[".symtab"], secs[".strtab"]
    for off in range(symtab[4], symtab[4] + symtab[5], symtab[9]):
        st_name, st_value, _st_size, *_ = struct.unpack_from("<IIIBBH", runesa_elf, off)
        if st_name:
            end = runesa_elf.index(b"\x00", strtab[4] + st_name)
            if runesa_elf[strtab[4] + st_name : end] == sym_name:
                for s in shdrs:
                    if s[3] and s[3] <= st_value < s[3] + s[5] and s[1] != 8:
                        return st_value, s[4] + (st_value - s[3])
    raise ValueError(f"Symbol `{sym_name.decode('ascii', 'replace')}` not found in RTPI ELF")


def _find_elf_symbol_vaddr(elf_bytes: bytes, sym_name: bytes) -> tuple[int, int]:
    """Return `(st_value, st_size)` for any symbol (including `.bss` `SHT_NOBITS`) in an unstripped ELF32."""
    if len(elf_bytes) < 0x34 or elf_bytes[:4] != b"\x7fELF":
        raise ValueError("Invalid ELF32 image")
    e_shoff = struct.unpack_from("<I", elf_bytes, 0x20)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf_bytes, 0x2E)
    shdrs = [
        struct.unpack_from("<IIIIIIIIII", elf_bytes, e_shoff + i * e_shentsize)
        for i in range(e_shnum)
    ]
    shstr_off = shdrs[e_shstrndx][4]
    secs = {}
    for s in shdrs:
        end = elf_bytes.index(b"\x00", shstr_off + s[0])
        secs[elf_bytes[shstr_off + s[0] : end].decode("ascii", "replace")] = s
    if ".symtab" not in secs or ".strtab" not in secs:
        raise ValueError("ELF is stripped (.symtab missing)")
    symtab, strtab = secs[".symtab"], secs[".strtab"]
    for off in range(symtab[4], symtab[4] + symtab[5], symtab[9]):
        st_name, st_value, st_size, *_ = struct.unpack_from("<IIIBBH", elf_bytes, off)
        if st_name:
            end = elf_bytes.index(b"\x00", strtab[4] + st_name)
            if elf_bytes[strtab[4] + st_name : end] == sym_name:
                return st_value, st_size
    raise ValueError(f"Symbol `{sym_name.decode('ascii', 'replace')}` not found in ELF")


def find_inlabmode_offset(runesa_elf: bytes) -> int:
    """Locate the exact file offset of `InLabMode` in an unstripped ARM32 `runesa.vxe` ELF."""
    _va, fo = _find_elf_symbol(runesa_elf, b"InLabMode")
    return fo


def find_runesa_cmd51_gate_offset(runesa_elf: bytes) -> int:
    """Locate the unique `HAManager::systemOperation` `RunEsaCommand` gate (verified `BL InLabMode` + `cmp; bne; mov`)."""
    inlab_va, inlab_fo = _find_elf_symbol(runesa_elf, b"InLabMode")
    va_delta = inlab_va - inlab_fo  # .text vaddr - file_offset (0 on Drobo 5N runesa.vxe)

    matches: list[int] = []
    pos = 0
    while True:
        hit = runesa_elf.find(RUNESA_GATE_ORIGINAL, pos)
        if hit == -1:
            break
        pos = hit + 4
        if hit < 4 or hit + 20 > len(runesa_elf):
            continue
        # Verify the immediately preceding ARM32 instruction is literally `BL InLabMode`!
        bl_word, = struct.unpack_from("<I", runesa_elf, hit - 4)
        if (bl_word >> 24) != 0xEB:
            continue
        imm = bl_word & 0xFFFFFF
        if imm & 0x800000:
            imm -= 0x1000000
        bl_pc = (hit - 4) + va_delta
        target_va = (bl_pc + 8 + (imm << 2)) & 0xFFFFFFFF
        # Also confirm `mov r2, #0xa` (`strlen("proc uboot")`) follows at hit + 16!
        len_word, = struct.unpack_from("<I", runesa_elf, hit + 16)
        if target_va == inlab_va and len_word == 0xE3A0200A:
            matches.append(hit)

    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly 1 verified `BL InLabMode` RunEsaCommand gate in RTPI ELF, "
            f"found {len(matches)}: {[hex(m) for m in matches]}"
        )
    return matches[0]


def patch_runesa_cmd51_gate(runesa_elf: bytes) -> tuple[bytes, int]:
    """Surgically patch ONLY the 1-byte `bne -> b` (`0x1A -> 0xEA`) gate for `CmdID 51` (`RunEsaCommand`)."""
    fo = find_runesa_cmd51_gate_offset(runesa_elf)
    patched = bytearray(runesa_elf)
    patched[fo : fo + len(RUNESA_GATE_PATCHED)] = RUNESA_GATE_PATCHED
    return bytes(patched), fo


def patch_runesa_labmode(runesa_elf: bytes) -> tuple[bytes, int]:
    """Patch global `InLabMode()` in `runesa.vxe` to `mov r0, #1; bx lr`, verifying original bytes."""
    fo = find_inlabmode_offset(runesa_elf)
    actual = runesa_elf[fo : fo + len(INLABMODE_ORIGINAL)]
    if actual != INLABMODE_ORIGINAL:
        raise ValueError(
            f"Unexpected prologue at InLabMode (file+0x{fo:06x}): "
            f"got {actual.hex()}, expected {INLABMODE_ORIGINAL.hex()}"
        )
    patched = bytearray(runesa_elf)
    patched[fo : fo + len(INLABMODE_PATCHED)] = INLABMODE_PATCHED
    return bytes(patched), fo


def _assert_safe_base_tdf(base_tdf: Path, hdr: bytes) -> None:
    """Hard safety block: REFUSE to build custom firmware on pulled/bad 4.3.0 or 4.3.1 images."""
    btag, = struct.unpack_from(">I", hdr, 0x00C)
    if btag in PULLED_BAD_TDF_BUILD_TAGS:
        raise ValueError(
            f"REFUSED: {base_tdf.name} is {PULLED_BAD_TDF_BUILD_TAGS[btag]} (build_tag=0x{btag:08x}). "
            "NEVER build or flash Drobo 4.3.0 / 4.3.1! Use known-good Drobo 5N 4.2.1 (`release.Drobo5N.4-2-1.tdf`) instead."
        )
    low = base_tdf.name.lower()
    if any(tok in low for tok in ("4-3-0", "4.3.0", "4-3-1", "4.3.1")):
        raise ValueError(
            f"REFUSED: {base_tdf.name} appears to be pulled/bad firmware 4.3.0 or 4.3.1! "
            "Use known-good Drobo 5N 4.2.1 (`release.Drobo5N.4-2-1.tdf`) instead."
        )


def build_labmode_tdf(
    base_tdf: Path,
    out_tdf: Path,
    build_tag: int | None = None,
    full_labmode: bool = False,
) -> dict[str, object]:
    """Build and self-verify a custom `.tdf` from known-good Drobo 5N `4.2.1` `.tdf`.

    Refuses pulled/bad `4.3.0` and `4.3.1` base images.
    Default (`full_labmode=False`) applies the surgical **1-byte** `RunEsaCommand` gate patch
    (`0x1A -> 0xEA` in `HAManager::systemOperation`), unlocking LAN TCP 5001 `CmdID 51`
    without enabling QA debug assertions across BeyondRAID. Pass `full_labmode=True` only if
    you specifically want global `InLabMode() == 1`.
    """
    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    _assert_safe_base_tdf(base_tdf, hdr)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]
    rtpi_seg = next((s for s in segs if s[0] == "RTPI"), None)
    if rtpi_seg is None:
        raise ValueError(f"{base_tdf.name} has no RTPI segment (requires Drobo 5N 4.1.2+)")
    _, rel_off, size, *_ = rtpi_seg
    runesa_orig = payload[rel_off : rel_off + size]
    if full_labmode:
        runesa_patched, patch_off = patch_runesa_labmode(runesa_orig)
        patch_kind = "full-labmode"
        orig_hex, new_hex = INLABMODE_ORIGINAL.hex(), INLABMODE_PATCHED.hex()
    else:
        runesa_patched, patch_off = patch_runesa_cmd51_gate(runesa_orig)
        patch_kind = "cmd51-1byte"
        orig_hex, new_hex = RUNESA_GATE_ORIGINAL.hex(), RUNESA_GATE_PATCHED.hex()

    new_segs: list[tuple[str, bytes, int, int]] = []
    for tag, seg_off, seg_sz, flags, seg_bt, _crc in segs:
        if tag == "RTPI":
            new_segs.append((tag, runesa_patched, flags, seg_bt))
        else:
            new_segs.append((tag, payload[seg_off : seg_off + seg_sz], flags, seg_bt))

    rebuilt = tdf_pack.rebuild_tdf(hdr, new_segs, build_tag=build_tag)
    ok, report = tdf_pack.verify_tdf_bytes(rebuilt)
    if not ok:
        raise RuntimeError("Self-verification failed:\n" + "\n".join(report))
    out_tdf.parent.mkdir(parents=True, exist_ok=True)
    out_tdf.write_bytes(rebuilt)
    return {
        "patch_kind": patch_kind,
        "patch_offset": patch_off,
        "orig_hex": orig_hex,
        "new_hex": new_hex,
        "output_size": len(rebuilt),
        "verify_lines": report,
    }


# ---------------------------------------------------------------------------
# Custom Firmware v2 Builders (5-Bay LED `ledtest bays` + Persistent JFFS2 SSH)
# ---------------------------------------------------------------------------

_SHA512_CRYPT_B64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_SHA512_CRYPT_ORDER = (
    (0, 21, 42, 4), (22, 43, 1, 4), (44, 2, 23, 4), (3, 24, 45, 4),
    (25, 46, 4, 4), (47, 5, 26, 4), (6, 27, 48, 4), (28, 49, 7, 4),
    (50, 8, 29, 4), (9, 30, 51, 4), (31, 52, 10, 4), (53, 11, 32, 4),
    (12, 33, 54, 4), (34, 55, 13, 4), (56, 14, 35, 4), (15, 36, 57, 4),
    (37, 58, 16, 4), (59, 17, 38, 4), (18, 39, 60, 4), (40, 61, 19, 4),
    (62, 20, 41, 4),
)

JFFS2_MAGIC_BITMASK = 0x1985
JFFS2_NODETYPE_DIRENT = 0xE001
JFFS2_NODETYPE_INODE = 0xE002
JFFS2_COMPR_NONE = 0
JFFS2_COMPR_ZLIB = 6
JFFS2_EB_SIZE = 131072  # 128 KiB NAND eraseblock on Drobo 5N (Armada XP / mtdblock0)

VXSH_SCRIPT = """#!/bin/sh
# OpenDrobo 5N Custom Firmware v2 — Interactive VxWorks Console Bridge (CPU 0 runesa.vxe)
if [ $# -gt 0 ]; then
  exec /bin/esa vxcmd "$@"
fi
echo "OpenDrobo 5N v2 — VxWorks Console Bridge (CPU 0 runesa.vxe via /bin/esa vxcmd)"
echo "Try: help | ledman | ledtest | showPMUState | showBattState | showPMUTemps | listSlots | SmartStatus"
echo "Type 'exit' or press Ctrl+D to return to Linux root shell."
while true; do
  printf "vxworks> "
  IFS= read -r cmd || break
  case "$cmd" in
    "") continue ;;
    exit|quit) break ;;
  esac
  /bin/esa vxcmd $cmd
done
"""

_RCS2_SSH_SNIPPET = """# OpenDrobo v2: persistent Admin SSH
if [ -s /var/dropbear/shadow.override ]; then
  cp /var/dropbear/shadow.override /etc/shadow && chmod 600 /etc/shadow
fi
if [ -s /var/dropbear/authorized_keys ]; then
  mkdir -p /mnt/DroboFS/.ssh && chmod 700 /mnt/DroboFS/.ssh
  cp /var/dropbear/authorized_keys /mnt/DroboFS/.ssh/authorized_keys && chmod 600 /mnt/DroboFS/.ssh/authorized_keys
fi
/usr/local/sbin/dropbear.sh start &"""

# ---------------------------------------------------------------------------
# Custom Firmware v3 Assets (Hardened + 60s Boot Cylon @ Full Brightness + UPS)
# ---------------------------------------------------------------------------

_V3_ANALYTICS_STUB = """#!/bin/sh
# OpenDrobo v3 Hardening: stock Drobo/Google-Analytics telemetry permanently disabled.
exit 0
"""

_V3_HARDENED_HOSTS = """## OpenDrobo v3 Hardened /etc/hosts — dead Drobo/DataRobotics/Analytics domains null-routed.
## Add custom entries in /var/hosts and run '/sbin/networking/update_hosts.sh'.

127.0.0.1\tlocalhost localhost.localdomain
127.0.1.1\tDrobo # hostname

# OpenDrobo v3: block dead Drobo cloud phone-home & analytics domains
127.0.0.1\tdrobo.com www.drobo.com updates.drobo.com myproducts.drobo.com reg.drobo.com
127.0.0.1\tdashboard.drobo.com ftp.drobo.com droboports.com www.droboports.com
127.0.0.1\tdatarobotics.com www.datarobotics.com updates.datarobotics.com
127.0.0.1\tssl.google-analytics.com www.google-analytics.com

::1\tip6-localhost ip6-loopback
fe00::0\tip6-localnet
ff00::0\tip6-mcastprefix
ff02::1\tip6-allnodes
ff02::2\tip6-allrouters
"""

_V3_POWEROFF_SCRIPT = """#!/bin/sh
# OpenDrobo v3 — Safe BeyondRAID Shutdown (for UPS masters: UnRAID, Synology, NUT, Pi, SSH)
# Usage over key-auth SSH: ssh -o BatchMode=yes root@<DROBO_IP> /usr/local/bin/drobo-poweroff
logger -t drobo-poweroff -p "local0.info" "OpenDrobo v3 safe shutdown requested."
sync
exec /sbin/poweroff
"""

_V3_UPS_WATCHDOG_SCRIPT = """#!/bin/sh
# OpenDrobo v3 — Optional Built-In Ping Watchdog for Cheap/Non-Networked UPS Units
# Edit /var/opendrobo/ups_watchdog.conf (set ENABLED=1 & TARGET_IP=<mains-powered router/Pi>)
export PATH=/usr/local/sbin:/usr/local/bin:/bin:/sbin
CONF="/var/opendrobo/ups_watchdog.conf"
mkdir -p /var/opendrobo
if [ ! -f "$CONF" ]; then
  cat > "$CONF" << 'EOF'
# OpenDrobo v3 Built-In UPS Ping Watchdog (disabled by default)
# Set ENABLED=1 and TARGET_IP to a device on wall mains (NOT on your UPS).
# If TARGET_IP fails to answer pings FAIL_COUNT times in a row, Drobo cleanly shuts down.
ENABLED=0
TARGET_IP=192.168.0.1
INTERVAL_SEC=60
FAIL_COUNT=5
EOF
fi
. "$CONF"
[ "${ENABLED:-0}" = "1" ] || exit 0
logger -t ups-watchdog "Enabled: monitoring ${TARGET_IP} every ${INTERVAL_SEC}s (threshold=${FAIL_COUNT})"
fails=0
while true; do
  sleep "${INTERVAL_SEC:-60}"
  if ping -c 1 -w 2 "${TARGET_IP}" >/dev/null 2>&1; then
    fails=0
  else
    fails=$((fails + 1))
    logger -t ups-watchdog "Ping miss ${fails}/${FAIL_COUNT} for ${TARGET_IP}"
    if [ "$fails" -ge "${FAIL_COUNT:-5}" ]; then
      logger -t ups-watchdog "Threshold reached — initiating safe drobo-poweroff!"
      /usr/local/bin/drobo-poweroff
      exit 0
    fi
  fi
done
"""


def _make_v3_boot_show_script(default_enabled: bool = True, default_duration: int = 60) -> str:
    en = "1" if default_enabled else "0"
    dur = max(5, min(600, int(default_duration)))
    return f"""#!/bin/sh
# OpenDrobo v3 — Standalone Boot-Time Speed-5 Cylon Light Show @ Full Brightness (Zero PC Required!)
# Configure persistently without reflashing in /var/opendrobo/boot_show.conf
# Commands: opendrobo-boot-show.sh [now|stop]   |   Log: /tmp/opendrobo-boot-show.log
export PATH=/usr/local/sbin:/usr/local/bin:/bin:/sbin
CONF="/var/opendrobo/boot_show.conf"
PIDFILE="/tmp/opendrobo-boot-show.pid"
RESTORED=0

uptime_sec() {{
  read u _ < /proc/uptime
  echo "${{u%%.*}}"
}}

log() {{
  echo "[up=$(uptime_sec)s] $*"
}}

restore_leds() {{
  [ "$RESTORED" = "1" ] && return 0
  RESTORED=1
  log "Restoring normal BeyondRAID stock LEDs..."
  /bin/esa vxcmd ledseq capacity stop >/dev/null 2>&1 || true
  /bin/esa vxcmd ledseq power stop >/dev/null 2>&1 || true
  /bin/esa vxcmd ledLevel 50 >/dev/null 2>&1 || true
  /bin/esa vxcmd ledtest bays 1fff >/dev/null 2>&1 || true
  /bin/esa vxcmd toggleNightMode >/dev/null 2>&1 || true
  sleep 1
  /bin/esa vxcmd toggleNightMode >/dev/null 2>&1 || true
  rm -f "$PIDFILE"
  log "Stock LEDs restored."
}}

if [ "${{1:-}}" = "stop" ]; then
  if [ -f "$PIDFILE" ]; then
    kill "$(cat "$PIDFILE")" 2>/dev/null || true
    sleep 1
  fi
  restore_leds
  exit 0
fi

mkdir -p /var/opendrobo
if [ ! -f "$CONF" ]; then
  cat > "$CONF" << 'EOF'
# OpenDrobo v3 Boot-Time Speed-5 Cylon Light Show Settings (persists across reboots!)
ENABLED={en}
DURATION={dur}
BRIGHTNESS=64
START_DELAY=0
FRAME_US=15000
EOF
fi
. "$CONF"
[ "${{ENABLED:-1}}" = "1" ] || {{ log "Disabled via $CONF"; exit 0; }}

if [ "${{1:-}}" != "now" ]; then
  log "Waiting for CPU 0 VxWorks intercore (esa vxver)..."
  i=0
  while [ "$i" -lt 60 ]; do
    /bin/esa vxver >/dev/null 2>&1 && break
    sleep 1
    i=$((i + 1))
  done

  # Starts immediately as soon as CPU 0 intercore is ready (while the disk pack loads!).
  # Set START_DELAY=<seconds> in /var/opendrobo/boot_show.conf only if you prefer a manual delay.
  delay="${{START_DELAY:-0}}"
  if [ "$delay" -gt 0 ]; then
    log "Waiting START_DELAY=${{delay}}s (configured in $CONF)..."
    sleep "$delay"
  fi
fi

# Re-read config in case user edited it during boot delay
[ -f "$CONF" ] && . "$CONF"
[ "${{ENABLED:-1}}" = "1" ] || {{ log "Disabled via $CONF"; exit 0; }}

echo $$ > "$PIDFILE"
trap 'restore_leds; exit 0' INT TERM

/bin/esa vxcmd ledLevel "${{BRIGHTNESS:-64}}" >/dev/null 2>&1 || true
# Use monotonic /proc/uptime (NEVER date +%s — immune to ntpd / CmdID 82 clock jumps!)
START_UP="$(uptime_sec)"
END_UP=$((START_UP + ${{DURATION:-60}}))
log "Starting Speed-5 Cylon for ${{DURATION:-60}}s @ brightness=${{BRIGHTNESS:-64}} (up ${{START_UP}} -> ${{END_UP}}s)"

# 18-step Speed-5 full-panel Cylon comet sweep (Blue + 5 Drive Bays + Power + Activity LED)
FRAMES="003:3ffe:green 007:1ffe:green 00e:3ff3:green 01c:1ff3:green 038:3fdf:green 070:1fdf:green 0e0:3f3f:amber 1c0:1f3f:amber 380:3eff:amber 300:1eff:amber 380:3eff:amber 1c0:1f3f:amber 0e0:3f3f:amber 070:1fdf:green 038:3fdf:green 01c:1ff3:green 00e:3ff3:green 007:1ffe:green"

last_pwr=""
frames_done=0
while [ "$(uptime_sec)" -lt "$END_UP" ]; do
  for fr in $FRAMES; do
    [ "$(uptime_sec)" -lt "$END_UP" ] || break
    bm="${{fr%%:*}}"
    rest="${{fr#*:}}"
    bay="${{rest%%:*}}"
    pwr="${{rest#*:}}"
    /bin/esa vxcmd ledtest bays "$bay" >/dev/null 2>&1
    /bin/esa vxcmd ledseq capacity default "$bm" >/dev/null 2>&1
    if [ "$pwr" != "$last_pwr" ]; then
      /bin/esa vxcmd ledtest power "$pwr" >/dev/null 2>&1
      last_pwr="$pwr"
    fi
    frames_done=$((frames_done + 1))
    if [ "${{FRAME_US:-15000}}" -gt 0 ]; then
      /bin/usleep "${{FRAME_US:-15000}}" 2>/dev/null || true
    fi
  done
done

log "Finished Cylon show ($frames_done frames)."
restore_leds
"""


_RCS2_V3_SSH_SNIPPET = """# OpenDrobo v3: Hardened persistent Admin SSH (stock unauthenticated UDP 4999 removed)
mkdir -p /var/opendrobo /var/dropbear
if [ -s /var/dropbear/shadow.override ]; then
  cp /var/dropbear/shadow.override /etc/shadow && chmod 600 /etc/shadow
fi
if [ -s /var/dropbear/authorized_keys ]; then
  mkdir -p /mnt/DroboFS/.ssh && chmod 700 /mnt/DroboFS/.ssh
  cp /var/dropbear/authorized_keys /mnt/DroboFS/.ssh/authorized_keys && chmod 600 /mnt/DroboFS/.ssh/authorized_keys
fi
/usr/local/sbin/dropbear.sh start &"""

_RCS2_V3_POST_NASD_SNIPPET = """# OpenDrobo v3: launch Boot Cylon, UPS Watchdog & user rc.local AFTER nasd starts (analytics disabled)
setsid /usr/local/bin/opendrobo-boot-show.sh >/tmp/opendrobo-boot-show.log 2>&1 &
setsid /usr/local/bin/opendrobo-ups-watchdog.sh >/tmp/opendrobo-ups-watchdog.log 2>&1 &
if [ -x /var/opendrobo/rc.local ]; then
  setsid /var/opendrobo/rc.local >/tmp/opendrobo-rclocal.log 2>&1 &
fi"""


def _b64_from_24bit(b2: int, b1: int, b0: int, n: int) -> str:
    w = (b2 << 16) | (b1 << 8) | b0
    out = []
    for _ in range(n):
        out.append(_SHA512_CRYPT_B64[w & 0x3F])
        w >>= 6
    return "".join(out)


def sha512_crypt(password: str, salt: str = "OpenDrobo5Nv2", rounds: int = 5000) -> str:
    """Pure-Python glibc SHA-512-crypt (`$6$`) matching Ulrich Drepper's reference specification."""
    pw = password.encode("utf-8")
    sa = salt.encode("ascii")[:16]
    if not sa or any(ch not in _SHA512_CRYPT_B64 for ch in sa.decode("ascii")):
        raise ValueError(f"Invalid SHA-512-crypt salt {salt!r} (must use [./0-9A-Za-z], 1..16 chars)")
    rounds_custom = rounds != 5000
    rounds = max(1000, min(999999999, int(rounds)))

    b_digest = hashlib.sha512(pw + sa + pw).digest()
    a = hashlib.sha512()
    a.update(pw)
    a.update(sa)
    pl = len(pw)
    while pl > 64:
        a.update(b_digest)
        pl -= 64
    a.update(b_digest[:pl])
    i = len(pw)
    while i > 0:
        a.update(b_digest if (i & 1) else pw)
        i >>= 1
    a_digest = a.digest()

    dp = hashlib.sha512()
    for _ in range(len(pw)):
        dp.update(pw)
    dp_digest = dp.digest()
    p_bytes = (dp_digest * (len(pw) // 64 + 1))[: len(pw)]

    ds = hashlib.sha512()
    for _ in range(16 + a_digest[0]):
        ds.update(sa)
    ds_digest = ds.digest()
    s_bytes = (ds_digest * (len(sa) // 64 + 1))[: len(sa)]

    c = a_digest
    for r in range(rounds):
        h = hashlib.sha512()
        h.update(p_bytes if (r & 1) else c)
        if r % 3:
            h.update(s_bytes)
        if r % 7:
            h.update(p_bytes)
        h.update(c if (r & 1) else p_bytes)
        c = h.digest()

    enc = "".join(_b64_from_24bit(c[i2], c[i1], c[i0], n) for i2, i1, i0, n in _SHA512_CRYPT_ORDER)
    enc += _b64_from_24bit(0, 0, c[63], 2)
    sa_s = sa.decode("ascii")
    prefix = f"$6$rounds={rounds}${sa_s}$" if rounds_custom else f"$6${sa_s}$"
    return prefix + enc


def _arm_b(pc: int, target: int, cond: int = 0xE, link: bool = False) -> int:
    delta = target - (pc + 8)
    if (delta & 3) != 0 or not (-0x2000000 <= delta <= 0x1FFFFFC):
        raise ValueError(f"ARM32 branch out of range: pc=0x{pc:x} -> target=0x{target:x}")
    return (cond << 28) | ((0xB if link else 0xA) << 24) | ((delta >> 2) & 0xFFFFFF)


def _arm_ldr_pc(pc: int, rd: int, pool_va: int) -> int:
    delta = pool_va - (pc + 8)
    if abs(delta) > 0xFFF:
        raise ValueError(f"ARM32 PC-relative LDR out of range: pc=0x{pc:x} -> pool=0x{pool_va:x}")
    u = 1 if delta >= 0 else 0
    return 0xE51F0000 | (u << 23) | (rd << 12) | (abs(delta) & 0xFFF)


def patch_runesa_v2_bays(runesa_elf: bytes, fw_tag: str = "v2") -> tuple[bytes, dict[str, object]]:
    """Patch `ledTestCommandHandler` in `runesa.vxe` (4.2.1 & 4.3.1) to add `ledtest bays <hex14>`.

    Preserves `ledtest power <off|red|green|amber>` 100% intact and replaces the unused
    `bladefault`/`sysfault` dispatch branch with direct `LEDMan` slot mask control:
      - `ledtest bays <hex>` parses hex via `_Stoul(argv[2], 0, 16)`
      - Stores mask into `LEDMan.slotsColor1` (`[r3, #0x0C]`) and `slotsColor2` (`[r3, #0x10]`)
      - Wakes `LEDMan::LEDLoop` via null-safe `semGive([r3, #0x04])` -> immediate PCA9555 I2C update!
      - Updates usage line to `ledtest [v2]: power <col> | bays <hex14>` (or `[v3]` on v3) for clean LAN detection.
    """
    fn_va, fn_fo = _find_elf_symbol(runesa_elf, b"_Z21ledTestCommandHandleriPPcRSo")
    strcmp_va, _ = _find_elf_symbol(runesa_elf, b"strcmp")
    stoul_va, _ = _find_elf_symbol(runesa_elf, b"_Stoul")
    semgive_va, _ = _find_elf_symbol(runesa_elf, b"semGive")
    va_delta = fn_va - fn_fo

    # Verify exact stock ARM32 instructions before patching anything
    exp_mid = bytes.fromhex("80119fe5000050e30400a0e1")
    exp_epi = bytes.fromhex("0000a0e328d04be2f0af9de8")
    if runesa_elf[fn_fo + 0x38 : fn_fo + 0x44] != exp_mid:
        raise ValueError(f"Unexpected bytes at ledTestCommandHandler+0x38 (fo=0x{fn_fo + 0x38:x})")
    if runesa_elf[fn_fo + 0x180 : fn_fo + 0x18C] != exp_epi:
        raise ValueError(f"Unexpected epilogue at ledTestCommandHandler+0x180 (fo=0x{fn_fo + 0x180:x})")

    pool_bf_va = fn_va + 0x1C8
    pool_ledman_va = fn_va + 0x1EC
    bf_va, = struct.unpack_from("<I", runesa_elf, fn_fo + 0x1C8)
    ledman_va, = struct.unpack_from("<I", runesa_elf, fn_fo + 0x1EC)
    bf_fo = bf_va - va_delta
    if runesa_elf[bf_fo : bf_fo + 11] != b"bladefault\x00":
        raise ValueError(f"Expected 'bladefault\\0' at 0x{bf_fo:x}, got {runesa_elf[bf_fo : bf_fo + 11]!r}")

    # Decode literal pool pointer for `" requires 2 arguments: <led-name> <color>\0"` at +0x154
    ldr_req, = struct.unpack_from("<I", runesa_elf, fn_fo + 0x154)
    if (ldr_req & 0xFFFFF000) != 0xE59F1000:
        raise ValueError(f"Unexpected LDR at ledTestCommandHandler+0x154: 0x{ldr_req:08x}")
    req_pool_fo = fn_fo + 0x154 + 8 + (ldr_req & 0xFFF)
    req_va, = struct.unpack_from("<I", runesa_elf, req_pool_fo)
    req_fo = req_va - va_delta
    orig_usage = b" requires 2 arguments: <led-name> <color>\x00"
    if runesa_elf[req_fo : req_fo + len(orig_usage)] != orig_usage:
        raise ValueError(f"Unexpected usage string at 0x{req_fo:x}: {runesa_elf[req_fo : req_fo + len(orig_usage)]!r}")

    tag_clean = "v3" if fw_tag == "v3" else "v2"
    new_usage = f" [{tag_clean}]: power <col> | bays <hex14>\x00".encode("ascii")
    assert len(new_usage) <= len(orig_usage)
    new_usage_padded = new_usage.ljust(len(orig_usage), b"\x00")

    patched = bytearray(runesa_elf)
    patched[bf_fo : bf_fo + 11] = b"bays\x00\x00\x00\x00\x00\x00\x00"
    patched[req_fo : req_fo + len(orig_usage)] = new_usage_padded

    # Patch 1: +0x38..+0x70 (15 words) — preserve `power`, add `bays <hex10>`
    patch_main = [
        (0x38, 0xE3500000),                                            # cmp r0, #0 (power?)
        (0x3C, 0x01A08003),                                            # moveq r8, r3 (0x54440004)
        (0x40, _arm_b(fn_va + 0x40, fn_va + 0x74, cond=0x0)),          # beq +0x74 (stock power handler)
        (0x44, 0xE1A00004),                                            # mov r0, r4 (argv[1])
        (0x48, _arm_ldr_pc(fn_va + 0x48, 1, pool_bf_va)),              # ldr r1, ="bays"
        (0x4C, _arm_b(fn_va + 0x4C, strcmp_va, cond=0xE, link=True)),  # bl strcmp
        (0x50, 0xE3500000),                                            # cmp r0, #0 (bays?)
        (0x54, _arm_b(fn_va + 0x54, fn_va + 0x148, cond=0x1)),         # bne +0x148 (usage help)
        (0x58, 0xE5960008),                                            # ldr r0, [r6, #8] (argv[2])
        (0x5C, 0xE3A01000),                                            # mov r1, #0
        (0x60, 0xE3A02010),                                            # mov r2, #16 (base 16 hex)
        (0x64, _arm_b(fn_va + 0x64, stoul_va, cond=0xE, link=True)),   # bl _Stoul
        (0x68, _arm_ldr_pc(fn_va + 0x68, 3, pool_ledman_va)),          # ldr r3, =LEDMan singleton
        (0x6C, 0xE583000C),                                            # str r0, [r3, #0x0C] (slotsColor1)
        (0x70, _arm_b(fn_va + 0x70, fn_va + 0x164, cond=0xE)),         # b +0x164 (tail)
    ]
    # Patch 2: +0x160..+0x174 (6 words) — clean usage exit + slotsColor2 + null-safe semGive
    patch_tail = [
        (0x160, _arm_b(fn_va + 0x160, fn_va + 0x180, cond=0xE)),             # b +0x180 (usage exit -> return 0)
        (0x164, 0xE5830010),                                                 # str r0, [r3, #0x10] (slotsColor2)
        (0x168, 0xE5930004),                                                 # ldr r0, [r3, #0x04] (LEDMan.wakeSem)
        (0x16C, 0xE3500000),                                                 # cmp r0, #0
        (0x170, _arm_b(fn_va + 0x170, semgive_va, cond=0x1, link=True)),     # blne semGive
        (0x174, _arm_b(fn_va + 0x174, fn_va + 0x180, cond=0xE)),             # b +0x180 (return 0)
    ]
    for rel, word in patch_main + patch_tail:
        struct.pack_into("<I", patched, fn_fo + rel, word)

    return bytes(patched), {
        "ledtest_va": fn_va,
        "ledtest_fo": fn_fo,
        "ledman_va": ledman_va,
        "bladefault_fo": bf_fo,
        "usage_fo": req_fo,
        "words_patched": len(patch_main) + len(patch_tail),
    }


def patch_vxworks_v2_activity(vxworks_elf: bytes) -> tuple[bytes, dict[str, object]]:
    """Patch `esaRegisterDeviceIoctl` (`0x54440021`) in `vxWorks` (`VXI2`/`VXIM`) to drive the Activity LED.

    Symbol-driven — verified identical layout on Drobo 5N `4.2.1`, Drobo 5N `4.3.1`, and Drobo 5D `4.2.3`!
      - Stock `LEDMan` only writes bits `0..11` into `0x54440021` (bit 12 is always `0`), so normal
        SATA/host activity LED blinking is 100% untouched.
      - When bit 12 (`0x1000`) is set in `ledtest bays <hex>`, `case 0x21` updates all 5 Drive Bay LEDs
        AND immediately calls `bspSetHDActivity((val >> 13) & 1)` (GPIO 26 `⇌` Activity LED) in one ioctl!
      - Uses 4 words of the unused `case 0x22` (`0x54440022`, `bladefault`) cave and redirects `jt[0x22]`
        to the clean `semGive; return 0` exit.
    """
    ioctl_va, ioctl_fo = _find_elf_symbol(vxworks_elf, b"esaRegisterDeviceIoctl")
    mask_va, _ = _find_elf_symbol(vxworks_elf, b"bspGetLEDMask")
    each_va, _ = _find_elf_symbol(vxworks_elf, b"bspSetEachDriveLEDColors")
    act_va, _ = _find_elf_symbol(vxworks_elf, b"bspSetHDActivity")
    va_delta = ioctl_va - ioctl_fo

    jt_fo = ioctl_fo + 0xA4
    exit_va, = struct.unpack_from("<I", vxworks_elf, jt_fo + 0x00 * 4)
    c21_va, c22_va = struct.unpack_from("<II", vxworks_elf, jt_fo + 0x21 * 4)
    c21_fo = c21_va - va_delta
    c22_fo = c22_va - va_delta

    # Strict byte verification before patching a single byte of vxWorks!
    exp_c21_mid = bytes.fromhex("00a0a0e100e09be50eb0c0e10b00a0e1")
    exp_c22_head = bytes.fromhex("0020dbe5000052e30f00000a010052e3")
    if vxworks_elf[c21_fo + 4 : c21_fo + 20] != exp_c21_mid:
        raise ValueError(f"Unexpected bytes at esaRegisterDeviceIoctl case 0x21 (fo=0x{c21_fo:x})")
    if vxworks_elf[c22_fo : c22_fo + 16] != exp_c22_head:
        raise ValueError(f"Unexpected bytes at esaRegisterDeviceIoctl case 0x22 (fo=0x{c22_fo:x})")

    patched = bytearray(vxworks_elf)
    # Redirect jump-table entry 0x22 to clean exit (returns 0 safely if ever called)
    struct.pack_into("<I", patched, jt_fo + 0x22 * 4, exit_va)

    patch_c21 = [
        (0x00, _arm_b(c21_va + 0x00, mask_va, cond=0xE, link=True)),  # bl bspGetLEDMask
        (0x04, 0xE59BA000),                                           # ldr r10, [r11, #0]
        (0x08, 0xE1C0000A),                                           # bic r0, r0, r10
        (0x0C, _arm_b(c21_va + 0x0C, each_va, cond=0xE, link=True)),  # bl bspSetEachDriveLEDColors
        (0x10, 0xE31A0A01),                                           # tst r10, #0x1000
        (0x14, _arm_b(c21_va + 0x14, c22_va, cond=0x1)),              # bne c22_va (Activity tail)
        (0x18, _arm_b(c21_va + 0x18, exit_va, cond=0xE)),             # b exit_va
    ]
    patch_c22 = [
        (0x00, 0xE1A006AA),                                           # mov r0, r10, lsr #13
        (0x04, 0xE2000001),                                           # and r0, r0, #1
        (0x08, _arm_b(c22_va + 0x08, act_va, cond=0xE, link=True)),   # bl bspSetHDActivity
        (0x0C, _arm_b(c22_va + 0x0C, exit_va, cond=0xE)),             # b exit_va
    ]
    for rel, word in patch_c21:
        struct.pack_into("<I", patched, c21_fo + rel, word)
    for rel, word in patch_c22:
        struct.pack_into("<I", patched, c22_fo + rel, word)

    return bytes(patched), {
        "ioctl_va": ioctl_va,
        "case21_va": c21_va,
        "case22_va": c22_va,
        "act_va": act_va,
        "exit_va": exit_va,
        "words_patched": len(patch_c21) + len(patch_c22) + 1,
    }


def jffs2_crc32(buf: bytes) -> int:
    """Exact Linux JFFS2 CRC-32 (`crc32(0, buf, len)` with no pre/post inversion)."""
    return (zlib.crc32(buf, 0xFFFFFFFF) ^ 0xFFFFFFFF) & 0xFFFFFFFF


def jffs2_pack_inode(
    *,
    ino: int,
    version: int,
    mode: int,
    data: bytes,
    uid: int = 0,
    gid: int = 0,
    mtime: int = 1700000000,
    isize: int | None = None,
    offset: int = 0,
) -> bytes:
    """Serialize one uncompressed (`COMPR_NONE`) 4-byte-aligned Linux JFFS2 inode node."""
    if len(data) > 4096:
        raise ValueError("Single JFFS2 inode node payload must be <= 4096 bytes")
    total_size = len(data) if isize is None else isize
    totlen = 68 + len(data)
    hdr0 = struct.pack("<HHI", JFFS2_MAGIC_BITMASK, JFFS2_NODETYPE_INODE, totlen)
    hcrc = jffs2_crc32(hdr0)
    body = struct.pack(
        "<I IIIHH IIII III BBH",
        hcrc,
        ino,
        version,
        mode,
        uid,
        gid,
        total_size,
        mtime,
        mtime,
        mtime,
        offset,
        len(data),
        len(data),
        JFFS2_COMPR_NONE,
        0,
        0,
    )
    prefix60 = hdr0 + body
    assert len(prefix60) == 60
    dcrc = jffs2_crc32(data)
    ncrc = jffs2_crc32(prefix60)
    node = prefix60 + struct.pack("<II", dcrc, ncrc) + data
    pad = ((totlen + 3) & ~3) - totlen
    return node + (b"\xff" * pad)


def jffs2_pack_dirent(
    *,
    pino: int,
    version: int,
    ino: int,
    name: bytes,
    ftype: int = 8,
    mctime: int = 1700000000,
) -> bytes:
    """Serialize one 4-byte-aligned Linux JFFS2 dirent node (`ftype=8` for regular file `DT_REG`)."""
    if not name or len(name) > 255:
        raise ValueError(f"Invalid JFFS2 dirent name length: {len(name)}")
    totlen = 40 + len(name)
    hdr0 = struct.pack("<HHI", JFFS2_MAGIC_BITMASK, JFFS2_NODETYPE_DIRENT, totlen)
    hcrc = jffs2_crc32(hdr0)
    body = struct.pack("<I IIII BBH", hcrc, pino, version, ino, mctime, len(name), ftype, 0)
    prefix32 = hdr0 + body
    assert len(prefix32) == 32
    ncrc = jffs2_crc32(prefix32)
    name_crc = jffs2_crc32(name)
    node = prefix32 + struct.pack("<II", ncrc, name_crc) + name
    pad = ((totlen + 3) & ~3) - totlen
    return node + (b"\xff" * pad)


def jffs2_scan(fs_bytes: bytes, eb_size: int = JFFS2_EB_SIZE, verify_all_crcs: bool = False) -> dict[str, object]:
    """Scan a raw little-endian JFFS2 image, verifying header CRCs and returning directory/inode maps."""
    if len(fs_bytes) == 0 or (len(fs_bytes) % eb_size) != 0:
        raise ValueError(f"JFFS2 image size {len(fs_bytes)} is not a multiple of eraseblock {eb_size}")
    num_eb = len(fs_bytes) // eb_size
    inodes: dict[int, list[tuple[int, int, int, int, int, int, int, int, int, int]]] = {}
    dirents: dict[int, list[tuple[int, int, int, str, int]]] = {}
    max_ino = 0
    last_eb_end = (num_eb - 1) * eb_size

    for eb in range(num_eb):
        off = eb * eb_size
        end = off + eb_size
        while off + 12 <= end:
            magic, ntype, totlen, hcrc = struct.unpack_from("<HHII", fs_bytes, off)
            if magic == 0xFFFF:
                break
            if magic != JFFS2_MAGIC_BITMASK:
                raise ValueError(f"Invalid JFFS2 magic 0x{magic:04x} at offset 0x{off:x}")
            if jffs2_crc32(fs_bytes[off : off + 8]) != hcrc:
                raise ValueError(f"JFFS2 hdr_crc mismatch at offset 0x{off:x}")
            if off + totlen > end:
                raise ValueError(f"JFFS2 node at 0x{off:x} exceeds eraseblock boundary")
            if ntype == JFFS2_NODETYPE_DIRENT:
                pino, ver, ino, _mct, nsize, ftype, _u, ncrc, name_crc = struct.unpack_from("<IIIIBBHII", fs_bytes, off + 12)
                raw_name = fs_bytes[off + 40 : off + 40 + nsize]
                if verify_all_crcs:
                    if jffs2_crc32(fs_bytes[off : off + 32]) != ncrc:
                        raise ValueError(f"JFFS2 dirent node_crc mismatch at 0x{off:x}")
                    if jffs2_crc32(raw_name) != name_crc:
                        raise ValueError(f"JFFS2 dirent name_crc mismatch at 0x{off:x}")
                dirents.setdefault(pino, []).append((ver, ino, ftype, raw_name.decode("utf-8", "replace"), off))
                if ino > max_ino:
                    max_ino = ino
            elif ntype == JFFS2_NODETYPE_INODE:
                (
                    ino, ver, mode, uid, gid, isize, _at, _mt, _ct, foff, csize, dsize, compr, _uc, _fl, dcrc, ncrc
                ) = struct.unpack_from("<IIIHHIIIIIIIBBHII", fs_bytes, off + 12)
                if verify_all_crcs:
                    if jffs2_crc32(fs_bytes[off : off + 60]) != ncrc:
                        raise ValueError(f"JFFS2 inode node_crc mismatch at 0x{off:x}")
                    if jffs2_crc32(fs_bytes[off + 68 : off + 68 + csize]) != dcrc:
                        raise ValueError(f"JFFS2 inode data_crc mismatch at 0x{off:x}")
                inodes.setdefault(ino, []).append((ver, mode, uid, gid, isize, foff, csize, dsize, compr, off))
                if ino > max_ino:
                    max_ino = ino
            nxt = off + ((totlen + 3) & ~3)
            if eb == num_eb - 1:
                last_eb_end = nxt
            off = nxt

    trailing = fs_bytes[last_eb_end:]
    trailing_all_ff = trailing == (b"\xff" * len(trailing))
    return {
        "num_eb": num_eb,
        "inodes": inodes,
        "dirents": dirents,
        "max_ino": max_ino,
        "last_eb_end": last_eb_end,
        "free_bytes": len(fs_bytes) - last_eb_end,
        "trailing_all_ff": trailing_all_ff,
    }


def jffs2_resolve_ino(scan: dict[str, object], path: str) -> int:
    dirents: dict[int, list[tuple[int, int, int, str, int]]] = scan["dirents"]  # type: ignore[assignment]
    cur = 1
    for part in [p for p in path.split("/") if p]:
        hits = [d for d in dirents.get(cur, []) if d[3] == part]
        if not hits:
            raise FileNotFoundError(f"Path {path!r} not found in JFFS2 image (missing {part!r})")
        hits.sort(key=lambda x: x[0])
        cur = hits[-1][1]
        if cur == 0:
            raise FileNotFoundError(f"Path {path!r} was unlinked in JFFS2 image")
    return cur


def jffs2_read_file(fs_bytes: bytes, scan: dict[str, object], path: str) -> tuple[int, bytes, int, int]:
    """Read a regular file from a scanned JFFS2 image, returning `(ino, data, max_ver, mode)`."""
    ino = jffs2_resolve_ino(scan, path)
    inodes: dict[int, list[tuple[int, int, int, int, int, int, int, int, int, int]]] = scan["inodes"]  # type: ignore[assignment]
    recs = inodes.get(ino)
    if not recs:
        raise FileNotFoundError(f"Inode {ino} ({path!r}) has no data nodes")
    recs_by_ver = sorted(recs, key=lambda x: x[0])
    latest = recs_by_ver[-1]
    isize = latest[4]
    mode = latest[1]
    out = bytearray(isize)
    for _ver, _mode, _uid, _gid, _sz, foff, csize, dsize, compr, off in recs_by_ver:
        raw = fs_bytes[off + 68 : off + 68 + csize]
        if compr == JFFS2_COMPR_NONE:
            dec = raw
        elif compr == JFFS2_COMPR_ZLIB:
            dec = zlib.decompress(raw)
        else:
            raise ValueError(f"Unsupported JFFS2 compression type {compr} in {path!r}")
        if foff < isize:
            take = min(len(dec), isize - foff)
            out[foff : foff + take] = dec[:take]
    return ino, bytes(out), latest[0], mode


def _pack_file_inodes(ino: int, start_ver: int, mode: int, content: bytes, mtime: int = 1700000000) -> bytes:
    """Pack arbitrary-length file bytes into 4096-byte uncompressed JFFS2 inode nodes."""
    if not content:
        return jffs2_pack_inode(ino=ino, version=start_ver, mode=mode, data=b"", isize=0, offset=0, mtime=mtime)
    chunks = bytearray()
    ver = start_ver
    for foff in range(0, len(content), 4096):
        part = content[foff : foff + 4096]
        chunks.extend(
            jffs2_pack_inode(
                ino=ino,
                version=ver,
                mode=mode,
                data=part,
                isize=len(content),
                offset=foff,
                mtime=mtime,
            )
        )
        ver += 1
    return bytes(chunks)


def patch_rootfs_jffs2_ssh(
    rootfs_bytes: bytes,
    root_password: str = "opendrobo",
    root_salt: str = "OpenDrobo5Nv2",
) -> tuple[bytes, dict[str, object]]:
    """Append verified JFFS2 nodes into `EB #239` free space to enable persistent Admin SSH + `vxsh`.

    Modifies/adds ONLY 3 files without changing the `31,457,280 B` partition size:
      1. `/etc/init.d/rcS.2`: launches `/usr/local/sbin/dropbear.sh start &` after networking + loads
         optional `/var/dropbear/shadow.override` and `/var/dropbear/authorized_keys`.
      2. `/etc/shadow`: sets a glibc SHA-512-crypt (`$6$`) hash for `root`.
      3. `/usr/local/bin/vxsh`: interactive VxWorks console bridge (`esa vxcmd`) for SSH sessions.
    """
    scan = jffs2_scan(rootfs_bytes)
    if not scan["trailing_all_ff"]:
        raise ValueError("Trailing bytes of final JFFS2 eraseblock are not pure 0xFF; refusing to append")

    rcs2_ino, rcs2_orig, rcs2_ver, rcs2_mode = jffs2_read_file(rootfs_bytes, scan, "/etc/init.d/rcS.2")
    rcs2_text = rcs2_orig.decode("utf-8")
    if "dropbear.sh rcs_start" not in rcs2_text:
        raise ValueError("Expected `dropbear.sh rcs_start` in /etc/init.d/rcS.2")
    rcs2_new = rcs2_text.replace("dropbear.sh rcs_start", _RCS2_SSH_SNIPPET, 1).encode("utf-8")

    shadow_ino, shadow_orig, shadow_ver, shadow_mode = jffs2_read_file(rootfs_bytes, scan, "/etc/shadow")
    shadow_lines = shadow_orig.decode("utf-8").splitlines(keepends=True)
    root_hash = sha512_crypt(root_password, root_salt)
    replaced_root = False
    new_shadow_lines: list[str] = []
    for ln in shadow_lines:
        if ln.startswith("root:"):
            parts = ln.split(":")
            parts[1] = root_hash
            new_shadow_lines.append(":".join(parts))
            replaced_root = True
        else:
            new_shadow_lines.append(ln)
    if not replaced_root:
        raise ValueError("No `root:` entry found in /etc/shadow")
    shadow_new = "".join(new_shadow_lines).encode("utf-8")

    bin_ino = jffs2_resolve_ino(scan, "/usr/local/bin")
    dirents: dict[int, list[tuple[int, int, int, str, int]]] = scan["dirents"]  # type: ignore[assignment]
    bin_max_ver = max((d[0] for d in dirents.get(bin_ino, [])), default=0)
    vxsh_ino = int(scan["max_ino"]) + 1  # type: ignore[arg-type]
    vxsh_bytes = VXSH_SCRIPT.encode("utf-8")

    appended = bytearray()
    appended.extend(_pack_file_inodes(rcs2_ino, rcs2_ver + 1, rcs2_mode, rcs2_new))
    appended.extend(_pack_file_inodes(shadow_ino, shadow_ver + 1, shadow_mode, shadow_new))
    appended.extend(
        jffs2_pack_dirent(
            pino=bin_ino,
            version=bin_max_ver + 1,
            ino=vxsh_ino,
            name=b"vxsh",
            ftype=8,
        )
    )
    appended.extend(_pack_file_inodes(vxsh_ino, 1, 0o100755, vxsh_bytes))

    append_off = int(scan["last_eb_end"])  # type: ignore[arg-type]
    free_bytes = int(scan["free_bytes"])  # type: ignore[arg-type]
    if len(appended) > free_bytes:
        raise ValueError(f"Appended JFFS2 nodes ({len(appended)} B) exceed final eraseblock free space ({free_bytes} B)")

    out = bytearray(rootfs_bytes)
    out[append_off : append_off + len(appended)] = appended
    out_bytes = bytes(out)

    # Strict self-verification: full re-scan + CRC check on every node + byte-exact file readback!
    verify_scan = jffs2_scan(out_bytes, verify_all_crcs=True)
    _, chk_rcs2, _, _ = jffs2_read_file(out_bytes, verify_scan, "/etc/init.d/rcS.2")
    _, chk_shadow, _, _ = jffs2_read_file(out_bytes, verify_scan, "/etc/shadow")
    _, chk_vxsh, _, chk_vxsh_mode = jffs2_read_file(out_bytes, verify_scan, "/usr/local/bin/vxsh")
    if chk_rcs2 != rcs2_new or chk_shadow != shadow_new or chk_vxsh != vxsh_bytes or chk_vxsh_mode != 0o100755:
        raise RuntimeError("JFFS2 self-verification readback mismatch after append!")

    return out_bytes, {
        "append_offset": append_off,
        "appended_bytes": len(appended),
        "free_bytes_remaining": free_bytes - len(appended),
        "rcs2_ino": rcs2_ino,
        "rcs2_size": len(rcs2_new),
        "shadow_ino": shadow_ino,
        "vxsh_ino": vxsh_ino,
        "root_hash": root_hash,
    }


def build_v2_tdf(
    base_tdf: Path,
    out_tdf: Path,
    *,
    root_password: str = "opendrobo",
    root_salt: str = "OpenDrobo5Nv2",
    build_tag: int | None = None,
    full_labmode: bool = False,
    enable_ssh: bool = True,
) -> dict[str, object]:
    """Build & self-verify Drobo 5N Custom Firmware v2 (`CmdID 51` + 5-Bay & Activity LEDs + Admin SSH).

    Refuses pulled/bad `4.3.0` and `4.3.1` base images — use known-good `4.2.1` only!
    Never touches U-Boot (`UBSW`) or the MSP430 PMU. Leaves `LXKI` (`LxImage`) bit-for-bit identical.
    """
    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    _assert_safe_base_tdf(base_tdf, hdr)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]

    rtpi_seg = next((s for s in segs if s[0] == "RTPI"), None)
    if rtpi_seg is None:
        raise ValueError(f"{base_tdf.name} has no RTPI segment (requires Drobo 5N 4.1.2+)")
    runesa_orig = payload[rtpi_seg[1] : rtpi_seg[1] + rtpi_seg[2]]

    if full_labmode:
        runesa_step1, gate_off = patch_runesa_labmode(runesa_orig)
        patch_kind = "v2-full-labmode"
    else:
        runesa_step1, gate_off = patch_runesa_cmd51_gate(runesa_orig)
        patch_kind = "v2-leds-ssh" if enable_ssh else "v2-leds-only"

    runesa_patched, bays_meta = patch_runesa_v2_bays(runesa_step1)

    activity_meta: dict[str, object] | None = None
    ssh_meta: dict[str, object] | None = None
    new_segs: list[tuple[str, bytes, int, int]] = []
    for tag, seg_off, seg_sz, flags, seg_bt, _crc in segs:
        seg_data = payload[seg_off : seg_off + seg_sz]
        if tag in ("VXI2", "VXIM"):
            vx_patched, activity_meta = patch_vxworks_v2_activity(seg_data)
            new_segs.append((tag, vx_patched, flags, seg_bt))
        elif tag == "RTPI":
            new_segs.append((tag, runesa_patched, flags, seg_bt))
        elif tag == "LXFS" and enable_ssh:
            lxfs_patched, ssh_meta = patch_rootfs_jffs2_ssh(
                seg_data,
                root_password=root_password,
                root_salt=root_salt,
            )
            new_segs.append((tag, lxfs_patched, flags, seg_bt))
        else:
            new_segs.append((tag, seg_data, flags, seg_bt))

    rebuilt = tdf_pack.rebuild_tdf(hdr, new_segs, build_tag=build_tag)
    ok, report = tdf_pack.verify_tdf_bytes(rebuilt)
    if not ok:
        raise RuntimeError("Self-verification failed:\n" + "\n".join(report))

    out_tdf.parent.mkdir(parents=True, exist_ok=True)
    out_tdf.write_bytes(rebuilt)
    return {
        "patch_kind": patch_kind,
        "cmd51_gate_offset": gate_off,
        "bays_meta": bays_meta,
        "activity_meta": activity_meta,
        "ssh_meta": ssh_meta,
        "output_size": len(rebuilt),
        "sha256": hashlib.sha256(rebuilt).hexdigest(),
        "verify_lines": report,
    }


def patch_rootfs_jffs2_v3(
    rootfs_bytes: bytes,
    *,
    root_password: str = "opendrobo",
    root_salt: str = "OpenDrobo5Nv3",
    boot_cylon: bool = True,
    boot_cylon_secs: int = 60,
) -> tuple[bytes, dict[str, object]]:
    """Append verified JFFS2 nodes into `EB #239` for OpenDrobo Custom Firmware v3 (Hardened + Boot Cylon + UPS/SSH).

    Preserves 100% compatibility with official Drobo Dashboard and BeyondRAID while adding:
      - Persistent Dropbear Admin SSH (password + `/var/dropbear/authorized_keys` + `shadow.override`) + `vxsh`
      - Disables unauthenticated stock UDP 4999 backdoor (`dropbear.sh rcs_start`)
      - Hardens `/etc/hosts` (null-routes dead `*.drobo.com` / `*.datarobotics.com` / Google Analytics domains)
      - Replaces `/usr/local/bin/analytics.sh`, `/usr/local/bin/analytics_boot.sh` & `/bin/DroboAppsAnalytics.sh` with no-ops
      - Adds `/usr/local/bin/opendrobo-boot-show.sh` (standalone 60s Speed-5 Cylon @ full brightness, user-configurable)
      - Adds `/usr/local/bin/drobo-poweroff` (zero-hack root SSH UPS shutdown) & `/usr/local/bin/opendrobo-ups-watchdog.sh`
      - Runs user-editable `/var/opendrobo/rc.local` hook on every boot & writes `/etc/opendrobo-release`
    """
    scan = jffs2_scan(rootfs_bytes)
    if not scan["trailing_all_ff"]:
        raise ValueError("Trailing bytes of final JFFS2 eraseblock are not pure 0xFF; refusing to append")

    rcs2_ino, rcs2_orig, rcs2_ver, rcs2_mode = jffs2_read_file(rootfs_bytes, scan, "/etc/init.d/rcS.2")
    rcs2_text = rcs2_orig.decode("utf-8")
    if "dropbear.sh rcs_start" not in rcs2_text:
        raise ValueError("Expected `dropbear.sh rcs_start` in /etc/init.d/rcS.2")
    if "setsid analytics_boot.sh &" not in rcs2_text:
        raise ValueError("Expected `setsid analytics_boot.sh &` in /etc/init.d/rcS.2")
    rcs2_text = rcs2_text.replace("dropbear.sh rcs_start", _RCS2_V3_SSH_SNIPPET, 1)
    rcs2_new = rcs2_text.replace("setsid analytics_boot.sh &", _RCS2_V3_POST_NASD_SNIPPET, 1).encode("utf-8")

    shadow_ino, shadow_orig, shadow_ver, shadow_mode = jffs2_read_file(rootfs_bytes, scan, "/etc/shadow")
    root_hash = sha512_crypt(root_password, root_salt)
    new_shadow_lines: list[str] = []
    replaced_root = False
    for ln in shadow_orig.decode("utf-8").splitlines(keepends=True):
        if ln.startswith("root:"):
            parts = ln.split(":")
            parts[1] = root_hash
            new_shadow_lines.append(":".join(parts))
            replaced_root = True
        else:
            new_shadow_lines.append(ln)
    if not replaced_root:
        raise ValueError("No `root:` entry found in /etc/shadow")
    shadow_new = "".join(new_shadow_lines).encode("utf-8")

    hosts_ino, _, hosts_ver, hosts_mode = jffs2_read_file(rootfs_bytes, scan, "/etc/hosts")
    hosts_new = _V3_HARDENED_HOSTS.encode("utf-8")
    stub_bytes = _V3_ANALYTICS_STUB.encode("utf-8")

    appended = bytearray()
    appended.extend(_pack_file_inodes(rcs2_ino, rcs2_ver + 1, rcs2_mode, rcs2_new))
    appended.extend(_pack_file_inodes(shadow_ino, shadow_ver + 1, shadow_mode, shadow_new))
    appended.extend(_pack_file_inodes(hosts_ino, hosts_ver + 1, hosts_mode, hosts_new))

    # Neutralize all 3 stock phone-home analytics scripts in place
    for afp in ("/usr/local/bin/analytics.sh", "/usr/local/bin/analytics_boot.sh", "/bin/DroboAppsAnalytics.sh"):
        a_ino, _, a_ver, a_mode = jffs2_read_file(rootfs_bytes, scan, afp)
        appended.extend(_pack_file_inodes(a_ino, a_ver + 1, a_mode, stub_bytes))

    dirents: dict[int, list[tuple[int, int, int, str, int]]] = scan["dirents"]  # type: ignore[assignment]
    bin_ino = jffs2_resolve_ino(scan, "/usr/local/bin")
    etc_ino = jffs2_resolve_ino(scan, "/etc")
    bin_ver = max((d[0] for d in dirents.get(bin_ino, [])), default=0)
    etc_ver = max((d[0] for d in dirents.get(etc_ino, [])), default=0)
    next_ino = int(scan["max_ino"]) + 1  # type: ignore[arg-type]

    boot_show_bytes = _make_v3_boot_show_script(boot_cylon, boot_cylon_secs).encode("utf-8")
    release_bytes = (
        f"OPENDROBO_FW_VARIANT=v3\n"
        f"OPENDROBO_BASE=4.2.1\n"
        f"OPENDROBO_HARDENED=1\n"
        f"OPENDROBO_BOOT_CYLON={'1' if boot_cylon else '0'}\n"
        f"OPENDROBO_BOOT_CYLON_SECS={int(boot_cylon_secs)}\n"
    ).encode("utf-8")

    new_bin_files: list[tuple[str, bytes, int]] = [
        ("vxsh", VXSH_SCRIPT.encode("utf-8"), 0o100755),
        ("drobo-poweroff", _V3_POWEROFF_SCRIPT.encode("utf-8"), 0o100755),
        ("opendrobo-boot-show.sh", boot_show_bytes, 0o100755),
        ("opendrobo-ups-watchdog.sh", _V3_UPS_WATCHDOG_SCRIPT.encode("utf-8"), 0o100755),
    ]
    for fname, content, fmode in new_bin_files:
        bin_ver += 1
        appended.extend(jffs2_pack_dirent(pino=bin_ino, version=bin_ver, ino=next_ino, name=fname.encode("ascii"), ftype=8))
        appended.extend(_pack_file_inodes(next_ino, 1, fmode, content))
        next_ino += 1

    etc_ver += 1
    appended.extend(jffs2_pack_dirent(pino=etc_ino, version=etc_ver, ino=next_ino, name=b"opendrobo-release", ftype=8))
    appended.extend(_pack_file_inodes(next_ino, 1, 0o100644, release_bytes))
    next_ino += 1

    append_off = int(scan["last_eb_end"])  # type: ignore[arg-type]
    free_bytes = int(scan["free_bytes"])  # type: ignore[arg-type]
    if len(appended) > free_bytes:
        raise ValueError(f"v3 JFFS2 nodes ({len(appended)} B) exceed EB #239 free space ({free_bytes} B)")

    out = bytearray(rootfs_bytes)
    out[append_off : append_off + len(appended)] = appended
    out_bytes = bytes(out)

    # Full CRC verification & exact file readback on every single added/modified file!
    vscan = jffs2_scan(out_bytes, verify_all_crcs=True)
    for chk_path, expected in (
        ("/etc/init.d/rcS.2", rcs2_new),
        ("/etc/shadow", shadow_new),
        ("/etc/hosts", hosts_new),
        ("/usr/local/bin/analytics.sh", stub_bytes),
        ("/usr/local/bin/analytics_boot.sh", stub_bytes),
        ("/bin/DroboAppsAnalytics.sh", stub_bytes),
        ("/usr/local/bin/vxsh", VXSH_SCRIPT.encode("utf-8")),
        ("/usr/local/bin/drobo-poweroff", _V3_POWEROFF_SCRIPT.encode("utf-8")),
        ("/usr/local/bin/opendrobo-boot-show.sh", boot_show_bytes),
        ("/usr/local/bin/opendrobo-ups-watchdog.sh", _V3_UPS_WATCHDOG_SCRIPT.encode("utf-8")),
        ("/etc/opendrobo-release", release_bytes),
    ):
        _, got, _, _ = jffs2_read_file(out_bytes, vscan, chk_path)
        if got != expected:
            raise RuntimeError(f"v3 JFFS2 self-verification readback mismatch on {chk_path}!")

    return out_bytes, {
        "append_offset": append_off,
        "appended_bytes": len(appended),
        "free_bytes_remaining": free_bytes - len(appended),
        "root_hash": root_hash,
        "boot_cylon": boot_cylon,
        "boot_cylon_secs": int(boot_cylon_secs),
    }


def build_v3_tdf(
    base_tdf: Path,
    out_tdf: Path,
    *,
    root_password: str = "opendrobo",
    root_salt: str = "OpenDrobo5Nv3",
    build_tag: int | None = None,
    full_labmode: bool = False,
    boot_cylon: bool = True,
    boot_cylon_secs: int = 60,
) -> dict[str, object]:
    """Build & self-verify Drobo 5N Custom Firmware v3 (All 17 LEDs + Boot Cylon + Hardening + UPS/SSH).

    Refuses pulled/bad `4.3.0` and `4.3.1` base images — ONLY known-good `4.2.1` is permitted!
    Never touches U-Boot (`UBSW`), MSP430 PMU, or `LXKI` (`LxImage`). 100% compatible with official Drobo Dashboard.
    """
    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    _assert_safe_base_tdf(base_tdf, hdr)
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]

    rtpi_seg = next((s for s in segs if s[0] == "RTPI"), None)
    if rtpi_seg is None:
        raise ValueError(f"{base_tdf.name} has no RTPI segment (requires Drobo 5N 4.2.1)")
    runesa_orig = payload[rtpi_seg[1] : rtpi_seg[1] + rtpi_seg[2]]

    if full_labmode:
        runesa_step1, gate_off = patch_runesa_labmode(runesa_orig)
    else:
        runesa_step1, gate_off = patch_runesa_cmd51_gate(runesa_orig)
    runesa_patched, bays_meta = patch_runesa_v2_bays(runesa_step1, fw_tag="v3")

    activity_meta: dict[str, object] | None = None
    v3_meta: dict[str, object] | None = None
    new_segs: list[tuple[str, bytes, int, int]] = []
    for tag, seg_off, seg_sz, flags, seg_bt, _crc in segs:
        seg_data = payload[seg_off : seg_off + seg_sz]
        if tag in ("VXI2", "VXIM"):
            vx_patched, activity_meta = patch_vxworks_v2_activity(seg_data)
            new_segs.append((tag, vx_patched, flags, seg_bt))
        elif tag == "RTPI":
            new_segs.append((tag, runesa_patched, flags, seg_bt))
        elif tag == "LXFS":
            lxfs_patched, v3_meta = patch_rootfs_jffs2_v3(
                seg_data,
                root_password=root_password,
                root_salt=root_salt,
                boot_cylon=boot_cylon,
                boot_cylon_secs=boot_cylon_secs,
            )
            new_segs.append((tag, lxfs_patched, flags, seg_bt))
        else:
            new_segs.append((tag, seg_data, flags, seg_bt))

    rebuilt = tdf_pack.rebuild_tdf(hdr, new_segs, build_tag=build_tag)
    ok, report = tdf_pack.verify_tdf_bytes(rebuilt)
    if not ok:
        raise RuntimeError("Self-verification failed:\n" + "\n".join(report))

    out_tdf.parent.mkdir(parents=True, exist_ok=True)
    out_tdf.write_bytes(rebuilt)
    return {
        "patch_kind": "v3-hardened-cylon-ups-ssh",
        "cmd51_gate_offset": gate_off,
        "bays_meta": bays_meta,
        "activity_meta": activity_meta,
        "v3_meta": v3_meta,
        "output_size": len(rebuilt),
        "sha256": hashlib.sha256(rebuilt).hexdigest(),
        "verify_lines": report,
    }


# ---------------------------------------------------------------------------
# Drobo 5D ("Bumblebee") Custom Firmware v3 Builder (4.2.3 Monolithic VxWorks)
# ---------------------------------------------------------------------------

# Exact 18-frame Speed-5 Cylon table matching Drobo 5N v3 (`opendrobo-boot-show.sh`):
#   (blue_mask_10bit, bay_activity_mask_14bit, power_color: 2=green, 3=amber)
DROBO_5D_CYLON_FRAMES: tuple[tuple[int, int, int], ...] = (
    (0x003, 0x3FFE, 2),
    (0x007, 0x1FFE, 2),
    (0x00E, 0x3FF3, 2),
    (0x01C, 0x1FF3, 2),
    (0x038, 0x3FDF, 2),
    (0x070, 0x1FDF, 2),
    (0x0E0, 0x3F3F, 3),
    (0x1C0, 0x1F3F, 3),
    (0x380, 0x3EFF, 3),
    (0x300, 0x1EFF, 3),
    (0x380, 0x3EFF, 3),
    (0x1C0, 0x1F3F, 3),
    (0x0E0, 0x3F3F, 3),
    (0x070, 0x1FDF, 2),
    (0x038, 0x3FDF, 2),
    (0x01C, 0x1FF3, 2),
    (0x00E, 0x3FF3, 2),
    (0x007, 0x1FFE, 2),
)


def find_embedded_romfs_runesa(vxworks_elf: bytes) -> tuple[int, int]:
    """Locate the uncompressed `runesa.vxe` ELF embedded inside Drobo 5D monolithic `vxWorks` ROMFS.

    Verifies the VxWorks ROMFS directory entry (`runesa.vxe\\0...<be32_size>`), ELF32 header magic,
    and ensures `offset + size` lies cleanly inside `vxworks_elf`.
    """
    marker = b"runesa.vxe\x00"
    pos = 0
    while True:
        idx = vxworks_elf.find(marker, pos)
        if idx == -1:
            raise ValueError("Embedded ROMFS `runesa.vxe` not found inside Drobo 5D `vxWorks`")
        pos = idx + len(marker)
        elf_off = vxworks_elf.find(b"\x7fELF", idx, idx + 0x80)
        if elf_off == -1 or elf_off < 4:
            continue
        # VxWorks ROMFS header places the 32-bit big-endian file size right before file payload
        size_be, = struct.unpack_from(">I", vxworks_elf, elf_off - 4)
        if 1_000_000 <= size_be <= len(vxworks_elf) - elf_off:
            return elf_off, size_be


def find_runesa_5d_sysop0a_gate_offset(runesa_elf: bytes) -> int:
    """Locate the unique `HAManager::systemOperation` `SYSOP_RUN_ESA_COMMAND (0x0A)` gate in 5D `runesa.vxe`."""
    inlab_va, inlab_fo = _find_elf_symbol(runesa_elf, b"InLabMode")
    va_delta = inlab_va - inlab_fo

    matches: list[int] = []
    pos = 0
    while True:
        hit = runesa_elf.find(RUNESA_5D_GATE_ORIGINAL, pos)
        if hit == -1:
            break
        pos = hit + 4
        if hit < 4 or hit + 20 > len(runesa_elf):
            continue
        bl_word, = struct.unpack_from("<I", runesa_elf, hit - 4)
        if (bl_word >> 24) != 0xEB:
            continue
        imm = bl_word & 0xFFFFFF
        if imm & 0x800000:
            imm -= 0x1000000
        bl_pc = (hit - 4) + va_delta
        target_va = (bl_pc + 8 + (imm << 2)) & 0xFFFFFFFF
        len_word, = struct.unpack_from("<I", runesa_elf, hit + 16)
        if target_va == inlab_va and len_word == 0xE3A0200A:
            matches.append(hit)

    if len(matches) != 1:
        raise ValueError(
            f"Expected exactly 1 verified `BL InLabMode` SYSOP 0x0A gate in 5D runesa.vxe, "
            f"found {len(matches)}: {[hex(m) for m in matches]}"
        )
    return matches[0]


def patch_runesa_5d_sysop0a_gate(runesa_elf: bytes) -> tuple[bytes, int]:
    """Surgically patch ONLY 1 byte (`0x1A -> 0xEA`) to unlock USB/TB SCSI `0xEA` `SYSOP 0x0A` (`RunEsaCommand`)."""
    fo = find_runesa_5d_sysop0a_gate_offset(runesa_elf)
    patched = bytearray(runesa_elf)
    patched[fo : fo + len(RUNESA_5D_GATE_PATCHED)] = RUNESA_5D_GATE_PATCHED
    return bytes(patched), fo


def patch_runesa_5d_boot_cylon(
    runesa_elf: bytes,
    *,
    boot_cylon_secs: int = 60,
    start_delay_secs: int = 0,
    brightness: int = 64,
) -> tuple[bytes, dict[str, object]]:
    """Inject a standalone native ARM32 VxWorks 60s Boot-Time Speed-5 Cylon task (`tODShow`) into 5D `runesa.vxe`.

    100% symbol-verified & AAPCS 8-byte stack-aligned:
      - Lives inside the 8,188-byte dead unit-test function `BFCPack<BFCUnitTestParams>::CreateAndLoadBFCs`
        (never executed in production; uses ~568 bytes).
      - Uses 12 bytes of dead unit-test zero-initialized `.bss` (`od_spawned`, `od_cylon_active`, `od_tid`).
      - Hooks `LEDMan::Initialize` exit (1 word) to spawn low-priority (`180`) `tODShow` once `open("/ESA_REGISTER")` succeeds.
      - Hooks `LEDMan::LEDLoop` (1 word) with a 6-instruction zero-glitch guard while `od_cylon_active == 1`.
      - Waits `start_delay_secs` (default `40s`, works both with drives & diskless!), pauses `DiskUtilizationDaemon` +
        `LEDMan::LEDLoop`, sets Full Brightness (`64/64`), sweeps all 17 LEDs (10 Blue + 5 Bays + Power + 17th Activity LED)
        for `boot_cylon_secs` monotonic seconds (`tickGet`), then cleanly restores stock brightness (`50/64`), restarts
        `DiskUtilizationDaemon`, clears `od_cylon_active`, and wakes `LEDMan::LEDLoop` so exact BeyondRAID LEDs return!
    """
    duration_s = max(1, min(600, int(boot_cylon_secs)))
    delay_s = max(0, min(300, int(start_delay_secs)))
    bright = max(1, min(64, int(brightness)))

    # Resolve every single symbol dynamically from runesa.vxe .symtab
    cave_va, cave_fo = _find_elf_symbol(
        runesa_elf,
        b"_ZN7BFCPackI17BFCUnitTestParamsE17CreateAndLoadBFCsEbbPN7BgSched17BackgroundProcessE",
    )
    state_va, state_sz = _find_elf_symbol_vaddr(
        runesa_elf,
        b"_ZN13SlabAllocatorIN3BFCI17BFCUnitTestParamsE14RangeListEntryINS2_12PhysicalAddrEEEE7perCoreE",
    )
    if state_sz < 12:
        raise ValueError(f"Unit-test .bss state slot too small ({state_sz} B)")

    led_init_va, led_init_fo = _find_elf_symbol(runesa_elf, b"_ZN6LEDMan10InitializeEv")
    led_loop_va, led_loop_fo = _find_elf_symbol(runesa_elf, b"_ZN6LEDMan7LEDLoopEv")
    upd_pwr_va, _ = _find_elf_symbol(runesa_elf, b"_ZN6LEDMan14UpdatePowerLEDEv")
    led_get_va, _ = _find_elf_symbol(runesa_elf, b"_ZN6LEDMan11GetInstanceEv")
    led_seq_def_va, _ = _find_elf_symbol(runesa_elf, b"_ZN6LEDMan16SetLEDSeqDefaultEii")
    led_cap_off_va, _ = _find_elf_symbol(runesa_elf, b"_ZN6LEDMan11capMeterOffEv")
    dud_get_va, _ = _find_elf_symbol(runesa_elf, b"_ZN21DiskUtilizationDaemon11GetInstanceEv")
    dud_stop_va, _ = _find_elf_symbol(runesa_elf, b"_ZN21DiskUtilizationDaemon24StopManagingCapacityLEDsEv")
    dud_start_va, _ = _find_elf_symbol(runesa_elf, b"_ZN21DiskUtilizationDaemon25StartManagingCapacityLEDsEv")
    dud_wake_va, _ = _find_elf_symbol(runesa_elf, b"_ZN21DiskUtilizationDaemon7WakeDUDEv")
    thread_create_va, _ = _find_elf_symbol(runesa_elf, b"vxworks_thread_create")
    clk_rate_va, _ = _find_elf_symbol(runesa_elf, b"sysClkRateGet")
    tick_get_va, _ = _find_elf_symbol(runesa_elf, b"tickGet")
    task_delay_va, _ = _find_elf_symbol(runesa_elf, b"taskDelay")
    ioctl_va, _ = _find_elf_symbol(runesa_elf, b"ioctl")
    syscall_va, _ = _find_elf_symbol(runesa_elf, b"syscall")
    sem_give_va, _ = _find_elf_symbol(runesa_elf, b"semGive")

    # Strict byte verification at BOTH hook points before touching anything!
    init_hook_rel = 0xC8  # LEDMan::Initialize + 0xC8: `mov r0, r5` (`e1a00005`), followed by `ldmib sp, {r4-r6,fp,sp,pc}`
    loop_hook_rel = 0x60  # LEDMan::LEDLoop + 0x60: `bl UpdatePowerLED` (`ebffff9e`), skip target = +0x98, cont = +0x64
    init_hook_va = led_init_va + init_hook_rel
    init_hook_fo = led_init_fo + init_hook_rel
    loop_hook_va = led_loop_va + loop_hook_rel
    loop_hook_fo = led_loop_fo + loop_hook_rel

    exp_init = bytes.fromhex("0500a0e170a89de9")  # mov r0, r5; ldmib sp, {r4,r5,r6,fp,sp,pc}
    if runesa_elf[init_hook_fo : init_hook_fo + 8] != exp_init:
        raise ValueError(
            f"Unexpected bytes at LEDMan::Initialize+0xC8 (fo=0x{init_hook_fo:x}): "
            f"{runesa_elf[init_hook_fo : init_hook_fo + 8].hex()}"
        )
    exp_loop_bl = _arm_b(loop_hook_va, upd_pwr_va, cond=0xE, link=True)
    got_loop_bl, = struct.unpack_from("<I", runesa_elf, loop_hook_fo)
    if got_loop_bl != exp_loop_bl:
        raise ValueError(
            f"Unexpected word at LEDMan::LEDLoop+0x60 (fo=0x{loop_hook_fo:x}): "
            f"got 0x{got_loop_bl:08x}, expected 0x{exp_loop_bl:08x}"
        )
    if struct.unpack_from("<I", runesa_elf, led_loop_fo + 0x98)[0] != 0xE5941018:
        raise ValueError("Unexpected instruction at LEDMan::LEDLoop+0x98 skip target")

    # Two-pass mini ARM32 assembler with automatic label & PC-relative literal pool resolution
    insns: list[object] = []
    labels: dict[str, int] = {}

    def emit(w: int) -> None:
        insns.append(w)

    def label(name: str) -> None:
        labels[name] = len(insns) * 4

    def emit_b(target: str | int, cond: int = 0xE, link: bool = False) -> None:
        insns.append(("B", target, cond, link))

    def emit_ldr_pool(rd: int, pool_name: str) -> None:
        insns.append(("LDRP", rd, pool_name))

    # --- Routine 1: od_ledloop_guard (zero-glitch guard during 60s Cylon) ---
    label("od_ledloop_guard")
    emit_ldr_pool(3, "pool_state")                         # ldr r3, =state_va
    emit(0xE5933004)                                       # ldr r3, [r3, #4] (od_cylon_active)
    emit(0xE3530000)                                       # cmp r3, #0
    emit_b(led_loop_va + 0x98, cond=0x1, link=False)       # bne LEDLoop+0x98 (skip UpdatePowerLED + ioctl)
    emit_b(upd_pwr_va, cond=0xE, link=True)                # bl UpdatePowerLED
    emit_b(led_loop_va + 0x64, cond=0xE, link=False)       # b LEDLoop+0x64 (resume stock ioctl)

    # --- Routine 2: od_maybe_spawn_boot_show (called once from LEDMan::Initialize) ---
    label("od_maybe_spawn_boot_show")
    emit(0xE92D4070)                                       # push {r4, r5, r6, lr}
    emit(0xE24DD008)                                       # sub sp, sp, #8
    emit_ldr_pool(6, "pool_state")                         # ldr r6, =state_va
    emit(0xE5960000)                                       # ldr r0, [r6, #0] (od_spawned)
    emit(0xE3500000)                                       # cmp r0, #0
    emit_b("spawn_done", cond=0x1)                         # bne spawn_done
    emit(0xE5D4001E)                                       # ldrb r0, [r4, #0x1e] (initialized?)
    emit(0xE3500000)                                       # cmp r0, #0
    emit_b("spawn_done", cond=0x0)                         # beq spawn_done
    emit(0xE5940008)                                       # ldr r0, [r4, #8] (fd)
    emit(0xE3700001)                                       # cmn r0, #1
    emit_b("spawn_done", cond=0x0)                         # beq spawn_done
    emit(0xE3A00001)                                       # mov r0, #1
    emit(0xE5860000)                                       # str r0, [r6, #0] (od_spawned = 1)
    emit(0xE3A000B4)                                       # mov r0, #180 (low background prio)
    emit(0xE58D0000)                                       # str r0, [sp, #0] (arg5: prio)
    emit(0xE2860008)                                       # add r0, r6, #8 (arg1: &od_tid)
    emit_ldr_pool(1, "pool_tname")                         # ldr r1, ="tODShow"
    emit_ldr_pool(2, "pool_thread")                        # ldr r2, =od_boot_cylon_thread
    emit(0xE3A03000)                                       # mov r3, #0 (arg4: NULL)
    emit_b(thread_create_va, cond=0xE, link=True)          # bl vxworks_thread_create
    label("spawn_done")
    emit(0xE28DD008)                                       # add sp, sp, #8
    emit(0xE8BD4070)                                       # pop {r4, r5, r6, lr}
    emit(0xE1A00005)                                       # mov r0, r5 (displaced LEDMan::Initialize insn)
    emit(0xE12FFF1E)                                       # bx lr

    # --- Routine 3: od_boot_cylon_thread(void *arg) ---
    label("od_boot_cylon_thread")
    emit(0xE92D4FF0)                                       # push {r4-r11, lr}
    emit(0xE24DD024)                                       # sub sp, sp, #36 (total 72 B = 8-byte aligned)

    # 1. Read kernel clock rate hz & choose Speed-5 frame step_ticks (~30-33 ms)
    emit_b(clk_rate_va, cond=0xE, link=True)               # bl sysClkRateGet
    emit(0xE3500000)                                       # cmp r0, #0
    emit(0x03A0003C)                                       # moveq r0, #60
    emit(0xE1A0A000)                                       # mov r10, r0 (hz)
    emit(0xE3A07002)                                       # mov r7, #2 (60 Hz -> 33.3 ms)
    emit(0xE35A0050)                                       # cmp r10, #80
    emit(0xA3A07003)                                       # movge r7, #3 (100 Hz -> 30.0 ms)
    emit(0xE35A0F7D)                                       # cmp r10, #500
    emit(0xA3A07021)                                       # movge r7, #33 (1000 Hz -> 33.0 ms)

    # 2. Sleep START_DELAY_SECS so stock 5D boot animation & drives/diskless settle cleanly
    emit_ldr_pool(1, "pool_delay_s")                       # ldr r1, =delay_s
    emit(0xE3510000)                                       # cmp r1, #0
    emit_b("skip_delay", cond=0x0)                         # beq skip_delay
    emit(0xE000019A)                                       # mul r0, r10, r1 (hz * delay_s)
    emit_b(task_delay_va, cond=0xE, link=True)             # bl taskDelay
    label("skip_delay")

    # 3. Get LEDMan singleton & /ESA_REGISTER fd
    emit_b(led_get_va, cond=0xE, link=True)                # bl LEDMan::GetInstance
    emit(0xE1A04000)                                       # mov r4, r0
    emit(0xE3540000)                                       # cmp r4, #0
    emit_b("exit_clean", cond=0x0)                         # beq exit_clean
    emit(0xE5945008)                                       # ldr r5, [r4, #8] (fd)
    emit(0xE3750001)                                       # cmn r5, #1
    emit_b("exit_clean", cond=0x0)                         # beq exit_clean

    # Compute duration_ticks = hz * duration_s into r6
    emit_ldr_pool(1, "pool_dur_s")                         # ldr r1, =duration_s
    emit(0xE006019A)                                       # mul r6, r10, r1

    # Get DiskUtilizationDaemon singleton into r10
    emit_b(dud_get_va, cond=0xE, link=True)                # bl DiskUtilizationDaemon::GetInstance
    emit(0xE1A0A000)                                       # mov r10, r0

    # 4. Pause LEDMan::LEDLoop + DiskUtilizationDaemon + clear boot capacity meter
    emit_ldr_pool(11, "pool_state")                        # ldr r11, =state_va
    emit(0xE3A00001)                                       # mov r0, #1
    emit(0xE58B0004)                                       # str r0, [r11, #4] (od_cylon_active = 1)
    emit(0xE35A0000)                                       # cmp r10, #0
    emit(0x11A0000A)                                       # movne r0, r10
    emit_b(dud_stop_va, cond=0x1, link=True)               # blne DUD::StopManagingCapacityLEDs
    emit(0xE1A00004)                                       # mov r0, r4
    emit_b(led_cap_off_va, cond=0xE, link=True)            # bl LEDMan::capMeterOff

    # 5. Set Full Brightness (64/64) via exact LEDLevelCommandHandler syscall
    emit(0xE3A00000)                                       # mov r0, #0
    emit(0xE58D0000)                                       # str r0, [sp, #0]
    emit(0xE58D0004)                                       # str r0, [sp, #4]
    emit(0xE58D0008)                                       # str r0, [sp, #8]
    emit(0xE58D000C)                                       # str r0, [sp, #12]
    emit_ldr_pool(0, "pool_sysc_no")                       # ldr r0, =0x1a54
    emit(0xE58D0010)                                       # str r0, [sp, #16]
    emit(0xE3A00007)                                       # mov r0, #7
    emit_ldr_pool(1, "pool_bright")                        # ldr r1, =brightness (64)
    emit(0xE3A02000)                                       # mov r2, #0
    emit(0xE3A03000)                                       # mov r3, #0
    emit_b(syscall_va, cond=0xE, link=True)                # bl syscall

    # 6. Monotonic 60-second Speed-5 Cylon loop across all 17 LEDs
    emit_b(tick_get_va, cond=0xE, link=True)               # bl tickGet
    emit(0xE0806006)                                       # add r6, r0, r6 (end_tick)
    emit_ldr_pool(9, "pool_frames")                        # ldr r9, =cylon_frames
    emit(0xE3A08000)                                       # mov r8, #0 (frame_idx)

    label("cylon_loop")
    emit_b(tick_get_va, cond=0xE, link=True)               # bl tickGet
    emit(0xE0400006)                                       # sub r0, r0, r6
    emit(0xE3500000)                                       # cmp r0, #0
    emit_b("cylon_done", cond=0xA)                         # bge cylon_done

    # 6a. 10 Blue Capacity LEDs
    emit(0xE0893188)                                       # add r3, r9, r8, lsl #3
    emit(0xE1D320B0)                                       # ldrh r2, [r3, #0] (blue_mask)
    emit(0xE1A00004)                                       # mov r0, r4 (LEDMan *)
    emit(0xE3A01010)                                       # mov r1, #0x10 (capacity)
    emit_b(led_seq_def_va, cond=0xE, link=True)            # bl LEDMan::SetLEDSeqDefault

    # 6b. All 5 Drive Bays + 17th Activity LED (GPIO 26)
    emit(0xE0893188)                                       # add r3, r9, r8, lsl #3
    emit(0xE1D300B2)                                       # ldrh r0, [r3, #2] (bay_act_mask)
    emit(0xE3A01000)                                       # mov r1, #0
    emit(0xE58D0018)                                       # str r0, [sp, #24]
    emit(0xE58D101C)                                       # str r1, [sp, #28]
    emit(0xE1A00005)                                       # mov r0, r5 (fd)
    emit_ldr_pool(1, "pool_ioc_bay")                       # ldr r1, =0x54440021
    emit(0xE28D2018)                                       # add r2, sp, #24
    emit_b(ioctl_va, cond=0xE, link=True)                  # bl ioctl

    # 6c. Power LED
    emit(0xE0893188)                                       # add r3, r9, r8, lsl #3
    emit(0xE5D30004)                                       # ldrb r0, [r3, #4] (pwr_color)
    emit(0xE5CD0018)                                       # strb r0, [sp, #24]
    emit(0xE1A00005)                                       # mov r0, r5 (fd)
    emit_ldr_pool(1, "pool_ioc_pwr")                       # ldr r1, =0x54440004
    emit(0xE28D2018)                                       # add r2, sp, #24
    emit_b(ioctl_va, cond=0xE, link=True)                  # bl ioctl

    # 6d. Frame delay & advance
    emit(0xE1A00007)                                       # mov r0, r7 (step_ticks)
    emit_b(task_delay_va, cond=0xE, link=True)             # bl taskDelay
    emit(0xE2888001)                                       # add r8, r8, #1
    emit(0xE3580012)                                       # cmp r8, #18
    emit(0xA3A08000)                                       # movge r8, #0
    emit_b("cylon_loop", cond=0xE)                         # b cylon_loop

    # 7. Clean Automatic Restore of Stock BeyondRAID LEDs!
    label("cylon_done")
    emit(0xE3A00000)                                       # mov r0, #0
    emit(0xE58D0000)                                       # str r0, [sp, #0]
    emit(0xE58D0004)                                       # str r0, [sp, #4]
    emit(0xE58D0008)                                       # str r0, [sp, #8]
    emit(0xE58D000C)                                       # str r0, [sp, #12]
    emit_ldr_pool(0, "pool_sysc_no")                       # ldr r0, =0x1a54
    emit(0xE58D0010)                                       # str r0, [sp, #16]
    emit(0xE3A00007)                                       # mov r0, #7
    emit(0xE3A01032)                                       # mov r1, #50 (stock brightness)
    emit(0xE3A02000)                                       # mov r2, #0
    emit(0xE3A03000)                                       # mov r3, #0
    emit_b(syscall_va, cond=0xE, link=True)                # bl syscall

    # Turn OFF Activity LED (0x1fff) & clear Blue override (0x000)
    emit_ldr_pool(0, "pool_act_off")                       # ldr r0, =0x1fff
    emit(0xE3A01000)                                       # mov r1, #0
    emit(0xE58D0018)                                       # str r0, [sp, #24]
    emit(0xE58D101C)                                       # str r1, [sp, #28]
    emit(0xE1A00005)                                       # mov r0, r5
    emit_ldr_pool(1, "pool_ioc_bay")                       # ldr r1, =0x54440021
    emit(0xE28D2018)                                       # add r2, sp, #24
    emit_b(ioctl_va, cond=0xE, link=True)                  # bl ioctl

    emit(0xE1A00004)                                       # mov r0, r4
    emit(0xE3A01010)                                       # mov r1, #0x10
    emit(0xE3A02000)                                       # mov r2, #0
    emit_b(led_seq_def_va, cond=0xE, link=True)            # bl LEDMan::SetLEDSeqDefault

    # Clear od_cylon_active = 0 (re-enables LEDMan::LEDLoop)
    emit(0xE3A00000)                                       # mov r0, #0
    emit(0xE58B0004)                                       # str r0, [r11, #4]

    # Restart DiskUtilizationDaemon capacity LEDs & wake it
    emit(0xE35A0000)                                       # cmp r10, #0
    emit(0x11A0000A)                                       # movne r0, r10
    emit_b(dud_start_va, cond=0x1, link=True)              # blne DUD::StartManagingCapacityLEDs
    emit(0xE35A0000)                                       # cmp r10, #0
    emit(0x11A0000A)                                       # movne r0, r10
    emit_b(dud_wake_va, cond=0x1, link=True)               # blne DUD::WakeDUD

    # Wake LEDMan::LEDLoop via semGive(ledman->wakeSem) -> immediately redraws live Bays & Power LED!
    emit(0xE5940004)                                       # ldr r0, [r4, #4]
    emit(0xE3500000)                                       # cmp r0, #0
    emit_b(sem_give_va, cond=0x1, link=True)               # blne semGive

    label("exit_clean")
    emit(0xE3A00000)                                       # mov r0, #0
    emit(0xE28DD024)                                       # add sp, sp, #36
    emit(0xE8BD8FF0)                                       # pop {r4-r11, pc}

    # --- Literal Pool + "tODShow\0" + 18-Frame Cylon Table ---
    code_bytes_len = len(insns) * 4
    pool_order = [
        "pool_state",
        "pool_tname",
        "pool_thread",
        "pool_delay_s",
        "pool_dur_s",
        "pool_sysc_no",
        "pool_bright",
        "pool_frames",
        "pool_ioc_bay",
        "pool_ioc_pwr",
        "pool_act_off",
    ]
    pool_va_map = {name: cave_va + code_bytes_len + idx * 4 for idx, name in enumerate(pool_order)}
    tname_va = cave_va + code_bytes_len + len(pool_order) * 4
    tname_bytes = b"tODShow\x00"  # 8 bytes (4-byte aligned)
    frames_va = tname_va + len(tname_bytes)

    pool_values = {
        "pool_state": state_va,
        "pool_tname": tname_va,
        "pool_thread": cave_va + labels["od_boot_cylon_thread"],
        "pool_delay_s": delay_s,
        "pool_dur_s": duration_s,
        "pool_sysc_no": 0x1A54,
        "pool_bright": bright,
        "pool_frames": frames_va,
        "pool_ioc_bay": 0x54440021,
        "pool_ioc_pwr": 0x54440004,
        "pool_act_off": 0x00001FFF,
    }

    blob = bytearray()
    for idx, item in enumerate(insns):
        pc = cave_va + idx * 4
        if isinstance(item, int):
            word = item
        elif item[0] == "B":  # type: ignore[index]
            _, tgt, cond, link = item  # type: ignore[misc]
            tgt_va = (cave_va + labels[tgt]) if isinstance(tgt, str) else int(tgt)
            word = _arm_b(pc, tgt_va, cond=cond, link=link)
        elif item[0] == "LDRP":  # type: ignore[index]
            _, rd, pname = item  # type: ignore[misc]
            word = _arm_ldr_pc(pc, rd, pool_va_map[pname])
        else:
            raise RuntimeError(f"Unknown asm op: {item!r}")
        blob.extend(struct.pack("<I", word))

    for pname in pool_order:
        blob.extend(struct.pack("<I", pool_values[pname]))
    blob.extend(tname_bytes)
    for blue_m, bay_m, pwr_c in DROBO_5D_CYLON_FRAMES:
        blob.extend(struct.pack("<HHBBBB", blue_m, bay_m, pwr_c, 0, 0, 0))

    if len(blob) > 8188:
        raise RuntimeError(f"5D Boot Cylon blob ({len(blob)} B) exceeds 8,188 B unit-test cave!")

    patched = bytearray(runesa_elf)
    patched[cave_fo : cave_fo + len(blob)] = blob
    # Install the two 1-word hooks (`LEDMan::Initialize` & `LEDMan::LEDLoop`)
    struct.pack_into(
        "<I",
        patched,
        init_hook_fo,
        _arm_b(init_hook_va, cave_va + labels["od_maybe_spawn_boot_show"], cond=0xE, link=True),
    )
    struct.pack_into(
        "<I",
        patched,
        loop_hook_fo,
        _arm_b(loop_hook_va, cave_va + labels["od_ledloop_guard"], cond=0xE, link=False),
    )

    return bytes(patched), {
        "cave_va": cave_va,
        "cave_fo": cave_fo,
        "blob_bytes": len(blob),
        "state_va": state_va,
        "guard_va": cave_va + labels["od_ledloop_guard"],
        "spawn_va": cave_va + labels["od_maybe_spawn_boot_show"],
        "thread_va": cave_va + labels["od_boot_cylon_thread"],
        "init_hook_va": init_hook_va,
        "loop_hook_va": loop_hook_va,
        "boot_cylon_secs": duration_s,
        "start_delay_secs": delay_s,
        "brightness": bright,
    }


def build_5d_v3_tdf(
    base_tdf: Path,
    out_tdf: Path,
    *,
    boot_cylon: bool = True,
    boot_cylon_secs: int = 60,
    start_delay_secs: int = 0,
    build_tag: int | None = None,
    full_labmode: bool = False,
    allow_experimental_5d: bool = False,
) -> dict[str, object]:
    """Build & self-verify experimental Drobo 5D Custom Firmware v3 (PAUSED — DO NOT FLASH YET!).

    WARNING: Paused after live testing on 2026-12-04 hit an RTP relocation Data Abort (`0xCF101000`
    load base vs un-relocated literal pool) inside `tODShow`. Requires `--allow-experimental-5d`
    (or `allow_experimental_5d=True`) until rewritten PC-relative and live-verified over UART0 after
    MSP-FET430UIF PMU board rescue! See `devices/drobo-5d/custom-firmware/v3/README.md`.
    """
    if not allow_experimental_5d:
        raise ValueError(
            "REFUSED: Drobo 5D Custom FW v3 is PAUSED after a live-test RTP relocation crash (`0xCF101000`). "
            "Do NOT flash until rewritten with PC-relative addressing and verified over UART0! "
            "See devices/drobo-5d/custom-firmware/v3/README.md."
        )
    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
    _assert_safe_base_tdf(base_tdf, hdr)
    model = hdr[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", errors="replace")
    if "5D" not in model.upper():
        raise ValueError(f"{base_tdf.name} is model {model!r}, expected Drobo 5D (`5D/Mini`)")
    payload = raw[tdf_pack.TDIH_HEADER_SIZE :]

    vxim_seg = next((s for s in segs if s[0] in ("VXIM", "VXI2")), None)
    if vxim_seg is None:
        raise ValueError(f"{base_tdf.name} has no VXIM segment")

    vx_orig = payload[vxim_seg[1] : vxim_seg[1] + vxim_seg[2]]
    romfs_off, romfs_sz = find_embedded_romfs_runesa(vx_orig)
    runesa_orig = vx_orig[romfs_off : romfs_off + romfs_sz]

    # 1. Patch vxWorks kernel: 17th Activity LED (GPIO 26) inside `esaRegisterDeviceIoctl`
    vx_step1, activity_meta = patch_vxworks_v2_activity(vx_orig)

    # 2. Patch embedded ROMFS `runesa.vxe`:
    #    2a. 1-byte USB/TB SCSI `0xEA` `SYSOP_RUN_ESA_COMMAND (0x0A)` unlock
    if full_labmode:
        runesa_step1, gate_off = patch_runesa_labmode(runesa_orig)
    else:
        runesa_step1, gate_off = patch_runesa_5d_sysop0a_gate(runesa_orig)
    #    2b. `ledtest bays <hex14>` + `[v3]` probe tag
    runesa_step2, bays_meta = patch_runesa_v2_bays(runesa_step1, fw_tag="v3")
    #    2c. Optional Standalone 60s Boot-Time Speed-5 Cylon @ Full Brightness (native ARM32 task `tODShow`)
    cylon_meta: dict[str, object] | None = None
    if boot_cylon and boot_cylon_secs > 0:
        runesa_final, cylon_meta = patch_runesa_5d_boot_cylon(
            runesa_step2,
            boot_cylon_secs=boot_cylon_secs,
            start_delay_secs=start_delay_secs,
            brightness=64,
        )
    else:
        runesa_final = runesa_step2

    if len(runesa_final) != len(runesa_orig):
        raise RuntimeError("Patched embedded runesa.vxe changed size!")

    vx_final = bytearray(vx_step1)
    vx_final[romfs_off : romfs_off + romfs_sz] = runesa_final

    new_segs: list[tuple[str, bytes, int, int]] = []
    for tag, seg_off, seg_sz, flags, seg_bt, _crc in segs:
        if tag in ("VXIM", "VXI2"):
            new_segs.append((tag, bytes(vx_final), flags, seg_bt))
        else:
            new_segs.append((tag, payload[seg_off : seg_off + seg_sz], flags, seg_bt))

    rebuilt = tdf_pack.rebuild_tdf(hdr, new_segs, build_tag=build_tag)
    ok, report = tdf_pack.verify_tdf_bytes(rebuilt)
    if not ok:
        raise RuntimeError("Self-verification failed:\n" + "\n".join(report))

    out_tdf.parent.mkdir(parents=True, exist_ok=True)
    out_tdf.write_bytes(rebuilt)
    return {
        "patch_kind": "5d-v3-cylon-17led-sysop0a",
        "model": model,
        "romfs_runesa_offset": romfs_off,
        "romfs_runesa_size": romfs_sz,
        "sysop0a_gate_offset": gate_off,
        "sysop0a_vxworks_offset": romfs_off + gate_off,
        "bays_meta": bays_meta,
        "activity_meta": activity_meta,
        "cylon_meta": cylon_meta,
        "output_size": len(rebuilt),
        "sha256": hashlib.sha256(rebuilt).hexdigest(),
        "verify_lines": report,
    }


# ---------------------------------------------------------------------------
# Visual ASCII / ANSI Front-Panel Previewer (Works on Any OS!)
# ---------------------------------------------------------------------------

_ANSI_COLOR = {
    "green": "\033[92m●\033[0m",
    "amber": "\033[93m●\033[0m",
    "red": "\033[91m●\033[0m",
    "off": "\033[90m○\033[0m",
}
_PLAIN_COLOR = {"green": "G", "amber": "A", "red": "R", "off": "."}


def _stdout_supports_unicode() -> bool:
    """Return True when sys.stdout can safely encode Unicode box-drawing glyphs."""
    enc = getattr(sys.stdout, "encoding", None) or ""
    if not enc:
        return False
    try:
        "┌─┐│└┘—●○■·◆◇".encode(enc)
        return True
    except (LookupError, UnicodeEncodeError):
        return False


def render_front_panel(frame: LedFrame, use_ansi: bool = True) -> str:
    """Render an accurate visual front-panel diagram of the Drobo 5N for `--preview`."""
    unicode_ok = _stdout_supports_unicode()
    use_rich = use_ansi and unicode_ok
    cmap = _ANSI_COLOR if use_rich else _PLAIN_COLOR
    blue_on = "\033[94m■\033[0m" if use_rich else "#"
    blue_off = "\033[90m·\033[0m" if use_rich else "."
    act_on = "\033[92m◆\033[0m" if use_rich else "*"
    act_off = "\033[90m◇\033[0m" if use_rich else "."

    blue_bar = " ".join(
        blue_on if (frame.blue_mask >> i) & 1 else blue_off
        for i in range(10)
    )
    pwr_glyph = cmap[frame.power]
    act_glyph = act_on if frame.activity else act_off
    br_val = frame.brightness if frame.brightness is not None else 25
    br_pct = int(round((br_val / 31.0) * 100))
    bays_glyph = [cmap[c] for c in frame.bays]

    top = "┌───────────────────────────┐" if unicode_ok else "+---------------------------+"
    bar = "│" if unicode_ok else "|"
    bot = "└───────────────────────────┘" if unicode_ok else "+---------------------------+"

    lines = [
        f"  {top}   {frame.label}",
        f"  {bar}          drobo            {bar}   Blue Mask : 0x{frame.blue_mask:03X}  (PWM {br_val:2d}/31 = {br_pct:3d}%)",
        f"  {bar}                      [{bays_glyph[0]}]  {bar}   Bay 0 (Top): {frame.bays[0]}",
        f"  {bar}                      [{bays_glyph[1]}]  {bar}   Bay 1      : {frame.bays[1]}",
        f"  {bar}                      [{bays_glyph[2]}]  {bar}   Bay 2      : {frame.bays[2]}",
        f"  {bar}                      [{bays_glyph[3]}]  {bar}   Bay 3      : {frame.bays[3]}",
        f"  {bar}                      [{bays_glyph[4]}]  {bar}   Bay 4 (Bot): {frame.bays[4]}",
        f"  {bar}  {pwr_glyph}  {blue_bar}  {act_glyph} {bar}   Power: {frame.power:<5s} | Activity: {'ON' if frame.activity else 'OFF'}",
        f"  {bot}",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Transport & Backend Execution (`i2c`, `esa`, `net`, `pmu`, `wake-ssh`)
# ---------------------------------------------------------------------------

class ShellRunner:
    """Runs commands locally or over SSH (or prints in `--dry-run` mode)."""

    def __init__(self, ssh_target: str | None = None, dry_run: bool = False) -> None:
        self.ssh_target = ssh_target
        self.dry_run = dry_run

    def run_sh(self, shell_cmd: str) -> None:
        if self.ssh_target:
            argv = ["ssh", "-o", "BatchMode=yes", self.ssh_target, shell_cmd]
        else:
            argv = ["sh", "-c", shell_cmd]
        if self.dry_run:
            prefix = f"[dry-run ssh:{self.ssh_target}]" if self.ssh_target else "[dry-run]"
            print(f"{prefix} {shell_cmd}")
            return
        subprocess.run(argv, check=True)


def _local_ip_for(host: str) -> str:
    """Return the local NIC IP used to reach `host` (keeps UDP 5002 & TCP 5000/5001 consistent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, 5002))
        return str(s.getsockname()[0])
    except OSError:
        return ""
    finally:
        s.close()


class DroboNetClient:
    """Zero-dependency LAN TCP 5001 (`DRINETTM`) + UDP 5002 + TCP 5000 client for stock 5N.

    Reproduces the exact live-verified Drobo Dashboard cold-start handshake (`drobo_vitals.py`):
      1. 4x UDP 5002 `DRINETTM` announce (bound to local NIC IP) to broadcast + subnet + unicast.
      2. Persistent TCP 5000 `DRINASD\\0` notify socket (kept open; auto-reads `<mSerial>` / info).
      3. TCP 5001 `cmd=0x07` 220-byte login frame -> `cmd=0x87` ack.
      4. TCP 5001 `cmd=0x0A` NUL-terminated `<TMCmd>` XML frames -> `cmd=0x8A` replies.
    """

    def __init__(
        self,
        host: str,
        esaid: str = "",
        timeout: float = 6.0,
        dry_run: bool = False,
    ) -> None:
        self.host = host
        self.esaid = esaid
        self.timeout = timeout
        self.dry_run = dry_run
        self.device_info: dict[str, str] = {}
        self._notify_sock: socket.socket | None = None
        self._cmd_sock: socket.socket | None = None

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("Connection closed by Drobo")
            buf.extend(chunk)
        return bytes(buf)

    def _read_frame(self, sock: socket.socket) -> tuple[bytes, int, int, bytes]:
        hdr = self._recv_exact(sock, 16)
        magic, cmd, _ver, status, _pad, plen = struct.unpack(">8sBBBBI", hdr)
        payload = self._recv_exact(sock, plen) if plen else b""
        return magic, cmd, status, payload

    def connect(self) -> None:
        if self.dry_run:
            if not self.esaid:
                self.esaid = "DRB000000000000"
            print(f"[dry-run net] UDP 5002 announce (4x) -> {self.host}; TCP 5000 notify + TCP 5001 login (ESAID={self.esaid})")
            return

        src_ip = _local_ip_for(self.host)

        # 1. UDP 5002 announce (4x to 255.255.255.255, subnet broadcast, and unicast host)
        pkt = build_discovery_packet()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            if src_ip:
                udp.bind((src_ip, 0))
            subnet_bcast = src_ip.rsplit(".", 1)[0] + ".255" if src_ip else "192.168.1.255"
            for _ in range(4):
                for dst in ("255.255.255.255", subnet_bcast, self.host):
                    try:
                        udp.sendto(pkt, (dst, 5002))
                    except OSError:
                        pass
                time.sleep(0.2)

        # 2. TCP 5000 persistent notify stream (gives us <mSerial> / ESAID, model, firmware)
        src_addr = (src_ip, 0) if src_ip else None
        ns = socket.create_connection((self.host, 5000), timeout=self.timeout, source_address=src_addr)
        self._notify_sock = ns
        for _ in range(6):
            _magic, _cmd, _st, payload = self._read_frame(ns)
            text = payload.decode("utf-8", "ignore")
            if "<ESATMUpdate>" in text:
                for key, tag in (("serial", "mSerial"), ("model", "mModel"), ("name", "mName"), ("firmware", "mVersion")):
                    m = re.search(rf"<{tag}>([^<]+)</{tag}>", text)
                    if m:
                        self.device_info[key] = m.group(1).strip()
                if not self.esaid and "serial" in self.device_info:
                    self.esaid = self.device_info["serial"]
                break

        # 3. TCP 5001 command socket + cmd=0x07 login (wait for cmd=0x87 ack)
        cs = socket.create_connection((self.host, 5001), timeout=self.timeout, source_address=src_addr)
        self._cmd_sock = cs
        cs.sendall(build_login_frame(self.esaid))
        for _ in range(4):
            _magic, cmd, _st, _payload = self._read_frame(cs)
            if cmd == 0x87:
                break

    def is_legacy_binary_nas(self) -> bool:
        """Return True for Drobo B800fs / ProFS (FW 2.1.x) & Drobo FS (FW 1.2.x), which speak
        XML `<ESATMUpdate>` on TCP 5000 but binary `SledCommandThread` (`0x03`/`0x04`) on TCP 5001."""
        m = (self.device_info.get("model") or "").lower()
        fw = (self.device_info.get("firmware") or "").strip()
        ser = (self.esaid or self.device_info.get("serial") or "").upper()
        return (
            "b800fs" in m
            or "profs" in m
            or "drobo fs" in m
            or "7.38." in fw
            or "7.32." in fw
            or "7.29." in fw
            or fw.startswith(("2.1.", "1.2."))
            or (not m and ser.startswith(("TDB", "0DB")))
        )

    def send_legacy_binary_cmd(
        self,
        msg_type: int,
        payload: bytes,
        *,
        expect_reply: bool = True,
        reply_timeout: float | None = None,
    ) -> tuple[int, bytes]:
        """Send a binary `DRINETTM` v1 command (`msg_type=0x03` ESA/NAS or `0x04` Sled) to B800fs / Drobo FS."""
        frame = b"DRINETTM" + bytes([msg_type & 0xFF, 0x01, 0x00, 0x00]) + struct.pack(">I", len(payload)) + payload
        if self.dry_run:
            print(f"[dry-run binary -> {self.host}:5001] type=0x{msg_type:02x} op=0x{payload[0]:02x} len={len(payload)}")
            return 0, b""
        assert self._cmd_sock is not None
        prev_to = self._cmd_sock.gettimeout()
        if reply_timeout is not None:
            self._cmd_sock.settimeout(reply_timeout)
        try:
            self._cmd_sock.sendall(frame)
            if not expect_reply:
                return 0, b""
            want = (msg_type | 0x80) & 0xFF
            for _ in range(6):
                _magic, cmd, status, body = self._read_frame(self._cmd_sock)
                if cmd == want:
                    return status, body
            return -1, b""
        finally:
            if reply_timeout is not None:
                try:
                    self._cmd_sock.settimeout(prev_to)
                except OSError:
                    pass

    def send_tmcmd(self, cmd_id: int, inner_xml: str = "") -> str:
        frame = build_tmcmd_frame(cmd_id, inner_xml=inner_xml, esaid=self.esaid)
        if self.dry_run:
            xml_preview = frame[16:].rstrip(b"\x00").decode("utf-8", "replace")
            print(f"[dry-run net -> {self.host}:5001] {xml_preview}")
            return ""
        assert self._cmd_sock is not None
        self._cmd_sock.sendall(frame)
        for _ in range(6):
            _magic, cmd, _st, payload = self._read_frame(self._cmd_sock)
            if cmd == 0x8A:
                text = payload.rstrip(b"\x00").decode("utf-8", "replace")
                if text:
                    return text
        return ""

    def close(self) -> None:
        for sock in (self._cmd_sock, self._notify_sock):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self._cmd_sock = None
        self._notify_sock = None

    def __enter__(self) -> "DroboNetClient":
        self.connect()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def wake_stock_ssh(
    host: str,
    port: int = 4999,
    count: int = 10,
    interval: float = 0.5,
    dry_run: bool = False,
) -> None:
    """Send UDP packets to port 4999 to trigger stock 5N `dropbear.sh _rcs_start` during boot."""
    for i in range(count):
        if dry_run:
            print(
                f"[dry-run] UDP -> {host}:{port} packet {i + 1}/{count} "
                "(triggers /usr/local/sbin/dropbear.sh start during 10 s boot window)"
            )
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.sendto(b"open-drobo-ssh\n", (host, port))
        if i + 1 < count:
            time.sleep(interval)


def _i2c_init_commands(blue_bus: int, blue_addr: int, bay_bus: int, bay_addr: int, force: bool) -> list[str]:
    f = "-f " if force else ""
    return [
        f"i2cset -y {f}{blue_bus} 0x{blue_addr:02x} 0x06 0x00",
        f"i2cset -y {f}{blue_bus} 0x{blue_addr:02x} 0x07 0x00",
        f"i2cset -y {f}{bay_bus} 0x{bay_addr:02x} 0x06 0x00",
        f"i2cset -y {f}{bay_bus} 0x{bay_addr:02x} 0x07 0x00",
    ]


def _i2c_frame_shell_cmd(
    frame: LedFrame,
    *,
    blue_bus: int,
    blue_addr: int,
    bay_bus: int,
    bay_addr: int,
    force_i2c: bool,
    gpio_method: str,
    pmu_dev: str | None,
    use_pwm: bool,
) -> str:
    """Compile one `LedFrame` into a single compound Linux shell command (low latency even over SSH!)."""
    f = "-f " if force_i2c else ""
    bp0, bp1 = encode_blue_leds(frame.blue_mask)
    dp0, dp1 = encode_bay_leds(frame.bays)
    parts = [
        f"i2cset -y {f}{blue_bus} 0x{blue_addr:02x} 0x02 0x{bp0:02x}",
        f"i2cset -y {f}{blue_bus} 0x{blue_addr:02x} 0x03 0x{bp1:02x}",
        f"i2cset -y {f}{bay_bus} 0x{bay_addr:02x} 0x02 0x{dp0:02x}",
        f"i2cset -y {f}{bay_bus} 0x{bay_addr:02x} 0x03 0x{dp1:02x}",
    ]

    if gpio_method != "none":
        g_val, r_val = POWER_LED_GPIOS[frame.power]
        a_val = 0 if frame.activity else 1
        if gpio_method == "gpioset":
            # Marvell Armada XP: bank 0 = gpiochip0 (0..31), bank 1 = gpiochip1 (32..63 -> 35 = line 3)
            parts.append(f"gpioset gpiochip0 {GPIO_ACTIVITY}={a_val} {GPIO_POWER_GREEN}={g_val}")
            parts.append(f"gpioset gpiochip1 {GPIO_POWER_RED - 32}={r_val}")
        elif gpio_method == "sysfs":
            for num, val in ((GPIO_ACTIVITY, a_val), (GPIO_POWER_GREEN, g_val), (GPIO_POWER_RED, r_val)):
                parts.append(
                    f"[ -d /sys/class/gpio/gpio{num} ] || echo {num} > /sys/class/gpio/export; "
                    f"echo out > /sys/class/gpio/gpio{num}/direction; "
                    f"echo {val} > /sys/class/gpio/gpio{num}/value"
                )

    if use_pwm and pmu_dev and frame.brightness is not None:
        cmd_txt = encode_pmu_brightness(frame.brightness).decode("ascii").strip()
        parts.append(f"printf '%s\\n' {shlex.quote(cmd_txt)} > {shlex.quote(pmu_dev)}")

    return " && ".join(parts)


def build_esa_chunk_commands(
    frames: Sequence[LedFrame],
    base_delay_sec: float,
    allow_fast: bool = False,
) -> list[tuple[list[str], float]]:
    """Translate `LedFrame` sequences into stock 5N `esa vxcmd` commands in 4-step hardware batches.

    Verified from `runesa.vxe` `ledSeqTestCommandHandler` (`0x00492698`):
      - `ledseq capacity loop 1 <hex0> <ms0> ... <hex3> <ms3>` accepts up to 4 arbitrary
        10-bit hex masks (`0..3ff`) per call and drives `bspSetCapLED` directly in hardware!
      - `ledseq power loop 1 <color0> <ms0> ... <color3> <ms3>` drives `bspSetPowerLED`!
      - `ledLevel <1..64>` updates master MSP430 PWM brightness!
    """
    min_ms = 20 if allow_fast else 80
    batches: list[tuple[list[str], float]] = []
    for i in range(0, len(frames), 4):
        chunk = frames[i : i + 4]
        cap_args = ["ledseq", "capacity", "loop", "1"]
        pwr_args = ["ledseq", "power", "loop", "1"]
        chunk_sec = 0.0
        for fr in chunk:
            ms = max(min_ms, int(round(base_delay_sec * fr.delay_scale * 1000)))
            chunk_sec += ms / 1000.0
            cap_args.extend([f"{fr.blue_mask:x}", str(ms)])
            pwr_args.extend([fr.power, str(ms)])
        cmds = [" ".join(cap_args), " ".join(pwr_args)]
        first_br = next((fr.brightness for fr in chunk if fr.brightness is not None), None)
        if first_br is not None:
            cmds.append(f"ledLevel {pmu_to_esa_ledlevel(first_br)}")
        batches.append((cmds, chunk_sec))
    return batches


# ---------------------------------------------------------------------------
# Subcommand Handlers
# ---------------------------------------------------------------------------

def _resolve_delay(args: argparse.Namespace) -> float:
    raw_delay = args.delay / max(0.1, args.speed)
    if raw_delay < MIN_SAFE_DELAY_SEC and not args.allow_fast:
        print(
            f"NOTE: Clamping frame delay from {raw_delay:.3f}s to {MIN_SAFE_DELAY_SEC:.3f}s "
            "(smooth non-epileptic guardrail; pass --allow-fast to override).",
            file=sys.stderr,
        )
        return MIN_SAFE_DELAY_SEC
    return raw_delay


def _apply_brightness_override(frames: list[LedFrame], fixed_brightness: int | None, no_pwm: bool) -> list[LedFrame]:
    if no_pwm:
        return [LedFrame(f.blue_mask, f.bays, f.power, f.activity, None, f.delay_scale, f.label) for f in frames]
    if fixed_brightness is not None:
        br = max(0, min(31, fixed_brightness))
        return [LedFrame(f.blue_mask, f.bays, f.power, f.activity, br, f.delay_scale, f.label) for f in frames]
    return frames


def detect_v2_bays_net(client: DroboNetClient) -> bool:
    """Probe `ledtest` (0 args) via CmdID 51; returns True if ODP-CF / v2 / v3 `ledtest bays` is installed."""
    if client.dry_run:
        return False
    resp = client.send_tmcmd(51, "<Params><ESACommand>ledtest</ESACommand></Params>")
    txt = extract_result_details(resp)
    return ("[ODP-CF" in txt) or ("bays <hex" in txt) or ("[v2]" in txt) or ("[v3]" in txt)


def restore_stock_leds_net(client: DroboNetClient, restore_bays: bool = True) -> None:
    """Stop active sequencers, restore default brightness, clear Activity LED, and refresh stock bay LEDs."""
    for c in ("ledseq capacity stop", "ledseq power stop", "ledLevel 50"):
        client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
    if restore_bays:
        # Turn off v2 Activity LED (bit 12=1, bit 13=0 -> 0x1fff), then toggle Night Mode twice to restore real bay health!
        client.send_tmcmd(51, "<Params><ESACommand>ledtest bays 1fff</ESACommand></Params>")
        client.send_tmcmd(51, "<Params><ESACommand>toggleNightMode</ESACommand></Params>")
        if not client.dry_run:
            time.sleep(0.15)
        client.send_tmcmd(51, "<Params><ESACommand>toggleNightMode</ESACommand></Params>")


def _stream_frames_v2_net(
    client: DroboNetClient,
    frames: Sequence[LedFrame],
    delay: float,
    cycles: int,
    dry_run: bool,
    allow_fast: bool = False,
) -> None:
    """Stream frame-synced ALL 17 LEDs (5 Bays + Activity + 10 Blue + Power + PWM) over LAN TCP 5001 (v2)."""
    min_frame_s = 0.02 if allow_fast else MIN_SAFE_DELAY_SEC
    last_bay_mask: int | None = None
    last_blue_mask: int | None = None
    last_power: str | None = None
    last_level: int | None = None
    cycle_idx = 0
    while cycles == 0 or cycle_idx < cycles:
        cycle_idx += 1
        for fr in frames:
            t0 = time.monotonic()
            bay_mask = encode_bay_leds_vxworks(fr.bays, activity=fr.activity)
            cmds: list[str] = []
            if bay_mask != last_bay_mask:
                cmds.append(f"ledtest bays {bay_mask:x}")
                last_bay_mask = bay_mask
            if fr.blue_mask != last_blue_mask:
                cmds.append(f"ledseq capacity default {fr.blue_mask:x}")
                last_blue_mask = fr.blue_mask
            if fr.power != last_power:
                cmds.append(f"ledtest power {fr.power}")
                last_power = fr.power
            if fr.brightness is not None:
                lvl = pmu_to_esa_ledlevel(fr.brightness)
                if lvl != last_level:
                    cmds.append(f"ledLevel {lvl}")
                    last_level = lvl
            for c in cmds:
                resp = client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
                if resp and "not found" in resp.lower():
                    print(f"WARNING from 5N on `{c}`: {extract_result_details(resp)[:200]}", file=sys.stderr)
            if not dry_run:
                target_s = max(min_frame_s, delay * fr.delay_scale)
                rem = target_s - (time.monotonic() - t0)
                if rem > 0:
                    time.sleep(rem)


def cmd_show(args: argparse.Namespace) -> int:
    frames = _apply_brightness_override(
        build_preset_frames(args.preset),
        args.brightness,
        args.no_pwm,
    )
    delay = _resolve_delay(args)
    cycles = args.cycles  # 0 = infinite until Ctrl+C

    if args.preview:
        use_ansi = sys.stdout.isatty() and not args.no_color
        cycle_idx = 0
        try:
            while cycles == 0 or cycle_idx < cycles:
                cycle_idx += 1
                for idx, fr in enumerate(frames, 1):
                    if use_ansi and (cycle_idx > 1 or idx > 1):
                        sys.stdout.write("\033[2J\033[H")
                    dash = "—" if _stdout_supports_unicode() else "-"
                    header = f"Drobo 5N LED Show Preview {dash} preset='{args.preset}' | cycle {cycle_idx} | frame {idx}/{len(frames)}"
                    print(header)
                    print(render_front_panel(fr, use_ansi=use_ansi))
                    sys.stdout.flush()
                    if not args.dry_run:
                        time.sleep(delay * fr.delay_scale)
        except KeyboardInterrupt:
            print("\nStopped preview.")
        return 0

    if args.mode == "i2c":
        runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
        init_cmds = _i2c_init_commands(
            args.blue_bus, args.blue_addr, args.bay_bus, args.bay_addr, args.force_i2c
        )
        runner.run_sh(" && ".join(init_cmds))
        if not args.no_pwm and args.pmu_dev:
            runner.run_sh(f"stty -F {shlex.quote(args.pmu_dev)} {args.pmu_baud} raw -echo -echoe -echok")

        cycle_idx = 0
        try:
            while cycles == 0 or cycle_idx < cycles:
                cycle_idx += 1
                for fr in frames:
                    sh_cmd = _i2c_frame_shell_cmd(
                        fr,
                        blue_bus=args.blue_bus,
                        blue_addr=args.blue_addr,
                        bay_bus=args.bay_bus,
                        bay_addr=args.bay_addr,
                        force_i2c=args.force_i2c,
                        gpio_method="none" if args.no_gpio else args.gpio_method,
                        pmu_dev=args.pmu_dev,
                        use_pwm=not args.no_pwm,
                    )
                    runner.run_sh(sh_cmd)
                    if not args.dry_run:
                        time.sleep(delay * fr.delay_scale)
        except KeyboardInterrupt:
            print("\nInterrupted — restoring healthy LED defaults.")
            restore = build_preset_frames("restore")[0]
            runner.run_sh(
                _i2c_frame_shell_cmd(
                    restore,
                    blue_bus=args.blue_bus,
                    blue_addr=args.blue_addr,
                    bay_bus=args.bay_bus,
                    bay_addr=args.bay_addr,
                    force_i2c=args.force_i2c,
                    gpio_method="none" if args.no_gpio else args.gpio_method,
                    pmu_dev=args.pmu_dev,
                    use_pwm=not args.no_pwm,
                )
            )
        return 0

    if args.mode == "esa":
        runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
        use_v2_bays = bool(getattr(args, "bays_v2", False)) and not bool(getattr(args, "no_bays", False))
        restore_sh = "esa vxcmd ledseq capacity stop && esa vxcmd ledseq power stop && esa vxcmd ledLevel 50"
        if use_v2_bays:
            restore_sh += " && esa vxcmd ledtest bays 1fff && esa vxcmd toggleNightMode && sleep 1 && esa vxcmd toggleNightMode"
        if args.preset == "restore":
            runner.run_sh(restore_sh)
            return 0
        cycle_idx = 0
        try:
            if use_v2_bays:
                while cycles == 0 or cycle_idx < cycles:
                    cycle_idx += 1
                    for fr in frames:
                        bay_mask = encode_bay_leds_vxworks(fr.bays, activity=fr.activity)
                        parts = [
                            f"esa vxcmd ledtest bays {bay_mask:x}",
                            f"esa vxcmd ledseq capacity default {fr.blue_mask:x}",
                            f"esa vxcmd ledtest power {fr.power}",
                        ]
                        if fr.brightness is not None:
                            parts.append(f"esa vxcmd ledLevel {pmu_to_esa_ledlevel(fr.brightness)}")
                        runner.run_sh(" && ".join(parts))
                        if not args.dry_run:
                            time.sleep(delay * fr.delay_scale)
            else:
                batches = build_esa_chunk_commands(frames, delay, allow_fast=args.allow_fast)
                while cycles == 0 or cycle_idx < cycles:
                    cycle_idx += 1
                    for cmds, dur in batches:
                        runner.run_sh(" && ".join(f"esa vxcmd {c}" for c in cmds))
                        if not args.dry_run:
                            time.sleep(dur)
        except KeyboardInterrupt:
            print("\nInterrupted — restoring stock VxWorks LED state.")
            runner.run_sh(restore_sh)
        return 0

    if args.mode == "net":
        if not args.host:
            raise ValueError("--host <DROBO_5N_IP> (or DROBO_HOST env var) is required for --mode net")
        with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
            if getattr(args, "no_bays", False):
                use_v2_bays = False
            elif getattr(args, "bays_v2", False):
                use_v2_bays = True
            else:
                use_v2_bays = detect_v2_bays_net(client)

            if args.preset == "restore":
                restore_stock_leds_net(client, restore_bays=use_v2_bays or bool(getattr(args, "bays_v2", False)))
                if not args.dry_run:
                    print("Restored normal Drobo 5N LEDs.")
                return 0

            if not args.dry_run:
                info = client.device_info
                bay_note = "ALL 17 LEDs (5 Drive Bays + Activity + 10 Blue + Power + PWM!)" if use_v2_bays else "10 Blue + Power + PWM (v1)"
                print(
                    f"Connected to {info.get('model', 'Drobo 5N')} ({client.esaid or args.host}, "
                    f"FW {info.get('firmware', '?')}) — streaming '{args.preset}' show [{bay_note}] "
                    "over LAN TCP 5001 (Ctrl+C to stop & restore)..."
                )

            try:
                if use_v2_bays:
                    _stream_frames_v2_net(client, frames, delay, cycles, args.dry_run, allow_fast=args.allow_fast)
                else:
                    batches = build_esa_chunk_commands(frames, delay, allow_fast=args.allow_fast)
                    cycle_idx = 0
                    while cycles == 0 or cycle_idx < cycles:
                        cycle_idx += 1
                        for cmds, dur in batches:
                            for c in cmds:
                                resp = client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
                                if resp and "not found" in resp.lower():
                                    print(f"WARNING from 5N on `{c}`: {extract_result_details(resp)[:200]}", file=sys.stderr)
                            if not args.dry_run:
                                time.sleep(dur)
            except KeyboardInterrupt:
                print("\nInterrupted — restoring normal Drobo 5N LEDs...")
                restore_stock_leds_net(client, restore_bays=use_v2_bays)
            else:
                if use_v2_bays and args.preset not in ("all-on", "all-off"):
                    restore_stock_leds_net(client, restore_bays=True)
        return 0

    raise ValueError(f"Unsupported mode: {args.mode}")


def cmd_set(args: argparse.Namespace) -> int:
    blue_mask = parse_blue_spec(args.blue) if args.blue is not None else 0x000
    bays = tuple(_norm_color(c) for c in args.bays) if args.bays else ("green",) * 5
    power = _norm_color(args.power)
    activity = args.activity == "on"
    frame = LedFrame(blue_mask, bays, power, activity, args.brightness, label="Static Set")  # type: ignore[arg-type]

    if args.preview:
        print(render_front_panel(frame, use_ansi=sys.stdout.isatty() and not args.no_color))
        return 0

    if args.mode == "i2c":
        runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
        init_cmds = _i2c_init_commands(
            args.blue_bus, args.blue_addr, args.bay_bus, args.bay_addr, args.force_i2c
        )
        runner.run_sh(" && ".join(init_cmds))
        runner.run_sh(
            _i2c_frame_shell_cmd(
                frame,
                blue_bus=args.blue_bus,
                blue_addr=args.blue_addr,
                bay_bus=args.bay_bus,
                bay_addr=args.bay_addr,
                force_i2c=args.force_i2c,
                gpio_method="none" if args.no_gpio else args.gpio_method,
                pmu_dev=args.pmu_dev,
                use_pwm=args.brightness is not None,
            )
        )
        return 0

    cmds: list[str] = []
    if args.bays is not None or args.activity == "on":
        cmds.append(f"ledtest bays {encode_bay_leds_vxworks(bays, activity=activity):x}")
    if args.blue is not None:
        cmds.append(f"ledseq capacity default {blue_mask:x}")
    if args.power is not None:
        cmds.append(f"ledtest power {power}")
    if args.brightness is not None:
        cmds.append(f"ledLevel {pmu_to_esa_ledlevel(args.brightness)}")

    if args.mode == "esa":
        runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
        runner.run_sh(" && ".join(f"esa vxcmd {c}" for c in cmds))
        return 0

    if args.mode == "net":
        if not args.host:
            raise ValueError("--host <DROBO_5N_IP> is required for --mode net")
        with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
            for c in cmds:
                resp = client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
                if resp:
                    details = extract_result_details(resp)
                    if details:
                        print(details)
        return 0
    return 0


def cmd_esa_cmd(args: argparse.Namespace) -> int:
    raw_cmd = " ".join(args.vxcmd)
    if args.mode == "net":
        if not args.host:
            raise ValueError("--host <DROBO_5N_IP> is required when using --mode net")
        with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
            resp = client.send_tmcmd(51, f"<Params><ESACommand>{raw_cmd}</ESACommand></Params>")
            if resp:
                print(extract_result_details(resp))
        return 0
    runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
    runner.run_sh(f"esa vxcmd {raw_cmd}")
    return 0


def cmd_esa_seq(args: argparse.Namespace) -> int:
    led_token = ESA_LED_IDS.get(args.led, args.led)
    if args.stop:
        vxcmd = f"ledseq {led_token} stop"
    elif args.default is not None:
        vxcmd = f"ledseq {led_token} default {args.default}"
    else:
        vxcmd = f"ledseq {led_token} loop {args.loops} {' '.join(args.pattern)}"

    if args.mode == "net":
        if not args.host:
            raise ValueError("--host <DROBO_5N_IP> is required for --mode net")
        with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
            resp = client.send_tmcmd(51, f"<Params><ESACommand>{vxcmd}</ESACommand></Params>")
            if resp:
                print(extract_result_details(resp))
        return 0

    runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
    runner.run_sh(f"esa vxcmd {vxcmd}")
    return 0


def cmd_net_cmd(args: argparse.Namespace) -> int:
    if not args.host:
        raise ValueError("--host <DROBO_5N_IP> (or DROBO_HOST) is required")
    if args.identify is not None:
        cmd_id, inner = 26, f"<Params><IdentifyInterval>{args.identify}</IdentifyInterval></Params>"
    elif args.dim is not None:
        cmd_id, inner = 8, f"<Params><Dim>{args.dim}</Dim></Params>"
    elif args.night_mode:
        cmd_id, inner = 76, ""
    elif args.esa_command:
        cmd_id, inner = 51, f"<Params><ESACommand>{args.esa_command}</ESACommand></Params>"
    elif args.cmd_id is not None:
        cmd_id, inner = args.cmd_id, args.params_xml
    else:
        raise ValueError("Specify --identify, --dim, --night-mode, --esa-command, or --cmd-id")

    with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
        resp = client.send_tmcmd(cmd_id, inner)
        if resp:
            print(resp)
    return 0


def cmd_pmu(args: argparse.Namespace) -> int:
    if args.brightness is not None:
        raw_str = encode_pmu_brightness(args.brightness, immediate=args.immediate).decode("ascii").strip()
    elif args.query_version:
        raw_str = "V"
    elif args.query_state:
        raw_str = "Y"
    elif args.query_temps:
        raw_str = "D"
    elif args.send:
        raw_str = args.send
    else:
        raise ValueError("Specify --brightness, --query-version, --query-state, --query-temps, or --send")

    runner = ShellRunner(ssh_target=args.ssh, dry_run=args.dry_run)
    dev = shlex.quote(args.pmu_dev)
    runner.run_sh(
        f"stty -F {dev} {args.pmu_baud} raw -echo -echoe -echok && "
        f"printf '%s\\n' {shlex.quote(raw_str)} > {dev}"
    )
    return 0


def cmd_test_net(args: argparse.Namespace) -> int:
    if not args.host:
        raise ValueError("--host <DROBO_5N_IP> (or DROBO_HOST env var) is required")
    with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
        info = client.device_info
        print(f"Connected to Drobo 5N at {args.host}!")
        if info:
            print(
                f"  Model={info.get('model', '?')} | Name={info.get('name', '?')!r} | "
                f"Serial/ESAID={client.esaid or '?'} | Firmware={info.get('firmware', '?')}"
            )
        sys_resp = client.send_tmcmd(61)
        if sys_resp:
            print(f"  CmdID 61 (GetSysInfo)       : OK ({len(sys_resp)} B reply)")
        esa_resp = client.send_tmcmd(51, "<Params><ESACommand>ledman</ESACommand></Params>")
        if args.dry_run:
            return 0
        cmd51_ok = (
            "showLEDCommandHandler" in esa_resp
            or "LEDMan" in esa_resp
            or "<Result>0</Result>" in esa_resp
        )
        if cmd51_ok:
            print("  CmdID 51 (eCmdRunESACommand): UNLOCKED! (v1+ LAN light shows & VxWorks commands ready)")
            lt_resp = client.send_tmcmd(51, "<Params><ESACommand>ledtest</ESACommand></Params>")
            lt_txt = extract_result_details(lt_resp)
            if "[v3]" in lt_txt:
                act_tag = " + Activity ⇌" if "hex14" in lt_txt else ""
                print(f"  Custom FW v3 (Hardened)     : UNLOCKED! (ALL 5 Drive Bays{act_tag} + 10 Blue + Power + PWM + Boot Cylon + UPS!)")
            elif "[v2]" in lt_txt:
                act_tag = " + Activity ⇌" if "hex14" in lt_txt else ""
                print(f"  v2 LEDs (ledtest bays)      : UNLOCKED! (ALL 5 Drive Bays{act_tag} + 10 Blue + Power + PWM live!)")
            else:
                print("  v2/v3 LEDs (ledtest bays)   : Not present (v1 firmware — flash v3 for 17-LED + Hardening + Boot Cylon + SSH)")
        else:
            print("  CmdID 51 (eCmdRunESACommand): Blocked by stock RunEsaCommand gate (or returned error).")
            print("  -> Flash custom firmware v1 or v2 (`build-tdf --variant v2`) via Drobo Dashboard to unlock!")
            if esa_resp:
                print(f"  Raw CmdID 51 reply: {esa_resp[:240]}")

        ssh_open = probe_tcp_port(args.host, 22, timeout=1.5)
        if ssh_open:
            print(f"  Linux Admin SSH (TCP 22)    : OPEN! Connect with `ssh root@{args.host}` (then run `vxsh` for VxWorks)")
        else:
            print("  Linux Admin SSH (TCP 22)    : Closed (flash Custom Firmware v2 for persistent root SSH)")
    return 0


def cmd_vxsh(args: argparse.Namespace) -> int:
    """Interactive VxWorks `runesa.vxe` console directly over LAN TCP 5001 (`CmdID 51`)."""
    if not args.host:
        raise ValueError("--host <DROBO_5N_IP> (or DROBO_HOST env var) is required for vxsh")
    with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
        info = client.device_info
        print(
            f"OpenDrobo 5N VxWorks LAN Console — {info.get('model', 'Drobo 5N')} "
            f"({client.esaid or args.host}, FW {info.get('firmware', '?')})"
        )
        print("Try: help | ledman | ledtest | showPMUState | showBattState | showPMUTemps | listSlots | SmartStatus")
        print("Type 'exit' or Ctrl+C to disconnect.\n")
        if args.dry_run:
            return 0
        while True:
            try:
                line = input(f"vxworks@{args.host}> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not line:
                continue
            if line.lower() in ("exit", "quit"):
                break
            resp = client.send_tmcmd(51, f"<Params><ESACommand>{html.escape(line)}</ESACommand></Params>")
            out = extract_result_details(resp)
            if out:
                print(out)
    return 0


def cmd_menu(args: argparse.Namespace) -> int:
    """Launch the interactive self-service menu (`drobo5n_menu.py`)."""
    if str(_THIS_DIR) not in sys.path:
        sys.path.insert(0, str(_THIS_DIR))
    import drobo5n_menu  # noqa: E402

    return drobo5n_menu.run_menu(initial_host=args.host or "")


def cmd_build_tdf(args: argparse.Namespace) -> int:
    # Auto-detect Drobo 5D base image when --variant v3 or --variant 5d-v3 is requested!
    is_5d = args.variant == "5d-v3"
    if not is_5d and args.variant == "v3" and args.base.exists():
        try:
            _hdr, _segs = tdf_pack.parse_tdf(args.base.read_bytes())
            _model = _hdr[0x010:0x02C].split(b"\x00", 1)[0].decode("ascii", errors="replace")
            if "5D" in _model.upper():
                is_5d = True
        except Exception:
            pass

    if is_5d:
        info = build_5d_v3_tdf(
            args.base,
            args.out,
            boot_cylon=not args.no_boot_cylon,
            boot_cylon_secs=args.boot_cylon_secs,
            start_delay_secs=args.boot_delay_secs,
            build_tag=args.build_tag,
            full_labmode=args.full_labmode,
        )
        print(f"Built verified Drobo 5D Custom Firmware v3 ({info['patch_kind']}) -> {args.out} ({info['output_size']:,} B)")
        print(f"  SHA-256           : {info['sha256']}")
        print(f"  ROMFS runesa.vxe  : VXIM+0x{info['romfs_runesa_offset']:06x} ({info['romfs_runesa_size']:,} B)")
        print(
            f"  USB/TB SYSOP 0x0A : runesa+0x{info['sysop0a_gate_offset']:06x} "
            f"(VXIM+0x{info['sysop0a_vxworks_offset']:06x}, 1-byte unlock)"
        )
        bm = info["bays_meta"]  # type: ignore[assignment]
        print(f"  17-LED Bays/Probe : ledTestCommandHandler @ 0x{bm['ledtest_va']:08x} ({bm['words_patched']} words, [v3])")  # type: ignore[index]
        am = info["activity_meta"]  # type: ignore[assignment]
        print(f"  Activity LED Hook : case 0x21 @ 0x{am['case21_va']:08x} -> bspSetHDActivity ({am['words_patched']} words)")  # type: ignore[index]
        cm = info["cylon_meta"]
        if cm is not None:
            print(
                f"  Standalone Cylon  : tODShow @ 0x{cm['cave_va']:08x} ({cm['blob_bytes']} B in 8,188 B cave) | "  # type: ignore[index]
                f"{cm['boot_cylon_secs']}s Speed-5 @ Brightness {cm['brightness']}/64 after {cm['start_delay_secs']}s settle"  # type: ignore[index]
            )
        else:
            print("  Standalone Cylon  : Disabled (--no-boot-cylon)")
        for ln in info["verify_lines"]:  # type: ignore[union-attr]
            print(" ", ln)
        return 0

    if args.variant == "v3":
        info = build_v3_tdf(
            args.base,
            args.out,
            root_password=args.root_password,
            root_salt=args.root_salt if args.root_salt != "OpenDrobo5Nv2" else "OpenDrobo5Nv3",
            build_tag=args.build_tag,
            full_labmode=args.full_labmode,
            boot_cylon=not args.no_boot_cylon,
            boot_cylon_secs=args.boot_cylon_secs,
        )
        print(f"Built verified Drobo 5N Custom Firmware v3 ({info['patch_kind']}) -> {args.out} ({info['output_size']:,} B)")
        print(f"  SHA-256          : {info['sha256']}")
        print(f"  RTPI CmdID 51    : file+0x{info['cmd51_gate_offset']:06x} (1-byte unlock)")
        bm = info["bays_meta"]  # type: ignore[assignment]
        print(f"  RTPI 5-Bay LEDs  : ledTestCommandHandler @ 0x{bm['ledtest_va']:08x} ({bm['words_patched']} words)")  # type: ignore[index]
        am = info["activity_meta"]
        if am is not None:
            print(f"  VXI2 Activity LED: case 0x21 @ 0x{am['case21_va']:08x} -> bspSetHDActivity ({am['words_patched']} words)")  # type: ignore[index]
        vm = info["v3_meta"]
        if vm is not None:
            print(
                f"  LXFS v3 Hardened : appended {vm['appended_bytes']:,} B @ 0x{vm['append_offset']:07x} "  # type: ignore[index]
                f"({vm['free_bytes_remaining']:,} B free remaining in EB #239)"  # type: ignore[index]
            )
            print(
                f"  v3 Features      : Zero Phone-Home (/etc/hosts + analytics off) | No UDP 4999 | "
                f"Boot Cylon={'ON (' + str(vm['boot_cylon_secs']) + 's @ Full)' if vm['boot_cylon'] else 'OFF'} | "  # type: ignore[index]
                f"UPS (/usr/local/bin/drobo-poweroff + ups-watchdog) | Root SSH + vxsh"
            )
        for ln in info["verify_lines"]:  # type: ignore[union-attr]
            print(" ", ln)
        return 0

    if args.variant == "v2":
        info = build_v2_tdf(
            args.base,
            args.out,
            root_password=args.root_password,
            root_salt=args.root_salt,
            build_tag=args.build_tag,
            full_labmode=args.full_labmode,
            enable_ssh=not args.no_ssh,
        )
        print(f"Built verified Drobo 5N Custom Firmware v2 ({info['patch_kind']}) -> {args.out} ({info['output_size']:,} B)")
        print(f"  SHA-256          : {info['sha256']}")
        print(f"  RTPI CmdID 51    : file+0x{info['cmd51_gate_offset']:06x} (1-byte unlock)")
        bm = info["bays_meta"]  # type: ignore[assignment]
        print(
            f"  RTPI 5-Bay LEDs  : ledTestCommandHandler @ 0x{bm['ledtest_va']:08x} "  # type: ignore[index]
            f"({bm['words_patched']} ARM32 words + LEDMan @ 0x{bm['ledman_va']:08x})"  # type: ignore[index]
        )
        am = info["activity_meta"]
        if am is not None:
            print(
                f"  VXI2 Activity LED: esaRegisterDeviceIoctl case 0x21 @ 0x{am['case21_va']:08x} "  # type: ignore[index]
                f"-> bspSetHDActivity @ 0x{am['act_va']:08x} ({am['words_patched']} words)"  # type: ignore[index]
            )
        sm = info["ssh_meta"]
        if sm is not None:
            print(
                f"  LXFS Admin SSH   : appended {sm['appended_bytes']:,} B @ 0x{sm['append_offset']:07x} "  # type: ignore[index]
                f"({sm['free_bytes_remaining']:,} B free remaining in EB #239)"  # type: ignore[index]
            )
            print(f"  LXFS root login  : user='root' | password={args.root_password!r} | helper=/usr/local/bin/vxsh")
        for ln in info["verify_lines"]:  # type: ignore[union-attr]
            print(" ", ln)
        return 0

    info = build_labmode_tdf(
        args.base,
        args.out,
        build_tag=args.build_tag,
        full_labmode=args.full_labmode,
    )
    label = "Full Lab-Mode (8 B)" if info["patch_kind"] == "full-labmode" else "Surgical 1-Byte CmdID 51 Unlock (v1)"
    print(f"Built verified {label} .tdf -> {args.out} ({info['output_size']:,} B)")
    print(
        f"Patched RTPI @ file+0x{info['patch_offset']:06x} "
        f"({info['orig_hex']} -> {info['new_hex']})"
    )
    for ln in info["verify_lines"]:  # type: ignore[union-attr]
        print(" ", ln)
    return 0


def cmd_list_presets(_args: argparse.Namespace) -> int:
    print("=== DROBO 5N LED SHOW PRESETS (default: 'apeshit') ===")
    for name, desc in PRESET_DESCRIPTIONS.items():
        frames = build_preset_frames(name)
        print(f"  {name:<14s} ({len(frames):2d} frames)  {desc}")
    return 0


# ---------------------------------------------------------------------------
# Argument Parser (Supports Defaulting Directly to `show apeshit`!)
# ---------------------------------------------------------------------------

def _env_int(name: str, default: int) -> int:
    val = os.environ.get(name)
    return int(val, 0) if val else default


def _add_transport_args(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--mode",
        choices=["i2c", "esa", "net"],
        default=os.environ.get("DROBO_MODE", "i2c"),
        help="Execution backend: i2c (Mainline Debian 13), esa (Stock 5N SSH/local), net (Stock 5N LAN TCP 5001)",
    )
    p.add_argument(
        "--ssh",
        default=os.environ.get("DROBO_SSH"),
        help="Run commands remotely via SSH (e.g. root@192.168.1.50; env: DROBO_SSH)",
    )
    p.add_argument(
        "--host",
        default=os.environ.get("DROBO_HOST"),
        help="Drobo 5N IP address for --mode net (env: DROBO_HOST)",
    )
    p.add_argument(
        "--esaid",
        default=os.environ.get("DROBO_ESAID", ""),
        help="Override Drobo serial/ESAID for TCP 5001 (auto-detected from TCP 5000 if omitted; env: DROBO_ESAID)",
    )
    p.add_argument("--blue-bus", type=int, default=_env_int("DROBO_I2C_BLUE_BUS", 0), help="I2C bus for 10 blue LEDs (default: 0)")
    p.add_argument("--blue-addr", type=lambda x: int(x, 0), default=_env_int("DROBO_I2C_BLUE_ADDR", 0x21), help="I2C addr for blue LEDs (default: 0x21)")
    p.add_argument("--bay-bus", type=int, default=_env_int("DROBO_I2C_BAY_BUS", 1), help="I2C bus for 5 bay LEDs (default: 1)")
    p.add_argument("--bay-addr", type=lambda x: int(x, 0), default=_env_int("DROBO_I2C_BAY_ADDR", 0x20), help="I2C addr for bay LEDs (default: 0x20)")
    p.add_argument("--force-i2c", action="store_true", help="Pass -f to i2cset (needed when kernel pca953x owns the expander)")
    p.add_argument(
        "--gpio-method",
        choices=["gpioset", "sysfs", "none"],
        default=os.environ.get("DROBO_GPIO_METHOD", "gpioset"),
        help="How --mode i2c toggles Power/Activity SoC GPIOs 26/28/35 (default: gpioset)",
    )
    p.add_argument("--no-gpio", action="store_true", help="Skip Power & Activity SoC GPIO writes in --mode i2c")
    p.add_argument("--pmu-dev", default=os.environ.get("DROBO_PMU_DEV", "/dev/ttyS2"), help="MSP430 UART2 serial device (default: /dev/ttyS2)")
    p.add_argument("--pmu-baud", type=int, default=_env_int("DROBO_PMU_BAUD", 38400), help="MSP430 UART2 baud rate (default: 38400)")
    p.add_argument("--dry-run", action="store_true", help="Print every command/frame without executing")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="drobo5n_leds.py",
        description=(
            "Drobo 5N Front-Panel LED Light-Show Controller, VxWorks LAN Console & Custom .tdf Builder. "
            "With no subcommand, automatically runs the default 'apeshit' multi-stage light show!"
        ),
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # 1. show (default!) / animate alias
    p_show = sub.add_parser(
        "show",
        aliases=["animate"],
        help="Run a choreographed front-panel LED light show (default preset: apeshit)",
    )
    p_show.add_argument(
        "preset",
        nargs="?",
        default="apeshit",
        choices=list(PRESET_DESCRIPTIONS.keys()),
        help="Light-show preset name (default: apeshit)",
    )
    _add_transport_args(p_show)
    p_show.add_argument("--cycles", type=int, default=2, help="Number of full cycles (0 = loop forever until Ctrl+C; default: 2)")
    p_show.add_argument(
        "--delay",
        type=float,
        default=float(os.environ.get("DROBO_DEFAULT_DELAY", str(DEFAULT_DELAY_SEC))),
        help=f"Base seconds per frame (default: {DEFAULT_DELAY_SEC}s — lively & non-epileptic)",
    )
    p_show.add_argument("--speed", type=float, default=1.0, help="Speed multiplier (e.g. 1.5 = faster, 0.5 = slower; default: 1.0)")
    p_show.add_argument("--brightness", type=int, default=None, help="Lock constant MSP430 brightness (0..31) instead of show breathing")
    p_show.add_argument("--no-pwm", action="store_true", help="Disable MSP430 PWM brightness dimming commands")
    p_show.add_argument("--bays-v2", action="store_true", help="Force v2 5-bay LED streaming (`ledtest bays`) in --mode net / --mode esa")
    p_show.add_argument("--no-bays", action="store_true", help="Disable v2 5-bay LED streaming even when v2 firmware is detected")
    p_show.add_argument("--allow-fast", action="store_true", help="Allow delays below 0.08s safety guardrail")
    p_show.add_argument("--preview", action="store_true", help="Render live front-panel animation right in the terminal (no Drobo required!)")
    p_show.add_argument("--no-color", action="store_true", help="Disable ANSI color codes in --preview")
    p_show.set_defaults(func=cmd_show)

    # 2. set (static front-panel state)
    p_set = sub.add_parser("set", help="Set static colors/mask/brightness on the front-panel LEDs")
    _add_transport_args(p_set)
    p_set.add_argument("--blue", default=None, help="10-bit blue mask or percent (e.g. 50%%, 0x155, 0x3FF)")
    p_set.add_argument("--bays", nargs=5, metavar=("B0", "B1", "B2", "B3", "B4"), help="5 drive bay colors Top->Bottom (off/green/amber/red)")
    p_set.add_argument("--power", default="green", choices=list(VALID_COLORS), help="Power LED color (default: green)")
    p_set.add_argument("--activity", choices=["on", "off"], default="off", help="Activity LED state (default: off)")
    p_set.add_argument("--brightness", type=int, default=None, help="Master MSP430 brightness level (0..31)")
    p_set.add_argument("--preview", action="store_true", help="Render static front-panel state in terminal")
    p_set.add_argument("--no-color", action="store_true", help="Disable ANSI color codes in --preview")
    p_set.set_defaults(func=cmd_set)

    # 3. build-tdf
    p_tdf = sub.add_parser("build-tdf", help="Build & self-verify Custom Firmware v1/v2/v3 (5N 4.2.1) or 5D v3 (5D 4.2.3)")
    p_tdf.add_argument("--base", required=True, type=Path, help="Official stock Drobo 5N 4.2.1 or Drobo 5D 4.2.3 .tdf file (4.3.0/4.3.1 refused)")
    p_tdf.add_argument("--out", required=True, type=Path, help="Destination custom .tdf path")
    p_tdf.add_argument(
        "--variant",
        choices=["v1", "v2", "v3", "5d-v3"],
        default="v1",
        help="v1 = CmdID 51; v2 = +17 LEDs + SSH; v3 = 5N Hardened+Cylon+UPS+SSH (auto-detects 5D -> 5d-v3!); 5d-v3 = Drobo 5D 4.2.3 17-LED + USB/TB SYSOP 0x0A + 60s Boot Cylon",
    )
    p_tdf.add_argument("--root-password", default="opendrobo", help="Linux root SSH password for 5N v2/v3 (default: opendrobo)")
    p_tdf.add_argument("--root-salt", default="OpenDrobo5Nv2", help="SHA-512-crypt salt for 5N v2/v3")
    p_tdf.add_argument("--no-ssh", action="store_true", help="For --variant v2: patch LEDs only (leave LXFS rootfs untouched)")
    p_tdf.add_argument("--no-boot-cylon", action="store_true", help="For --variant v3 / 5d-v3: disable the 60s standalone boot-time Cylon show")
    p_tdf.add_argument("--boot-cylon-secs", type=int, default=60, help="For --variant v3 / 5d-v3: duration in seconds for boot-time Cylon show (default: 60)")
    p_tdf.add_argument("--boot-delay-secs", type=int, default=40, help="For --variant 5d-v3: boot settle delay in seconds before starting Cylon (default: 40)")
    p_tdf.add_argument("--build-tag", type=lambda x: int(x, 0), default=None, help="Optional override TDIH build_tag (hex or int)")
    p_tdf.add_argument(
        "--full-labmode",
        action="store_true",
        help="Patch global InLabMode() (affects 212 QA sites) instead of the safer 1-byte RunEsaCommand gate",
    )
    p_tdf.set_defaults(func=cmd_build_tdf)

    # 4. esa-seq
    p_seq = sub.add_parser("esa-seq", help="Direct builder for stock 5N `esa vxcmd ledseq` hardware sequencer")
    _add_transport_args(p_seq)
    p_seq.add_argument("--led", default="power", help="LED target: power, capacity, dim (0x1000), sysfault, or raw hex ID")
    p_seq.add_argument("--loops", type=int, default=5, help="Loop count (-1 = infinite; default: 5)")
    p_seq.add_argument("--pattern", nargs="+", default=["green", "300", "amber", "300", "red", "300"], help="Alternating <color|hexmask> <ms> pairs (max 4 pairs)")
    p_seq.add_argument("--default", default=None, help="Set LED default value instead of looping (e.g. 'green' or '3ff')")
    p_seq.add_argument("--stop", action="store_true", help="Stop active sequence on this LED")
    p_seq.set_defaults(func=cmd_esa_seq)

    # 5. esa-cmd (raw passthrough!)
    p_ec = sub.add_parser("esa-cmd", help="Raw passthrough to any `esa vxcmd <...>` (via local, --ssh, or --mode net CmdID 51)")
    _add_transport_args(p_ec)
    p_ec.add_argument("vxcmd", nargs="+", help="Exact runesa.vxe CLI command and args (e.g. showPMUState, ledLevel 50, readonly on)")
    p_ec.set_defaults(func=cmd_esa_cmd)

    # 6. net-cmd (raw TCP 5001 passthrough!)
    p_nc = sub.add_parser("net-cmd", help="Send a verified LAN TCP 5001 `<TMCmd>` frame directly to stock 5N")
    _add_transport_args(p_nc)
    p_nc.add_argument("--identify", type=int, default=None, metavar="SEC", help="Shortcut: CmdID 26 Blink Lights for N seconds")
    p_nc.add_argument("--dim", type=int, default=None, metavar="LEVEL", help="Shortcut: CmdID 8 Set LED Dimming level")
    p_nc.add_argument("--night-mode", action="store_true", help="Shortcut: CmdID 76 Toggle Night Mode")
    p_nc.add_argument("--esa-command", default=None, metavar="CMD", help="Shortcut: CmdID 51 eCmdRunESACommand (v1/v2 .tdf)")
    p_nc.add_argument("--cmd-id", type=int, default=None, help="Raw numeric <CmdID> (0..103)")
    p_nc.add_argument("--params-xml", default="", help="Optional raw inner XML payload (e.g. '<Params><Network>Network</Network></Params>')")
    p_nc.set_defaults(func=cmd_net_cmd)

    # 7. pmu (raw MSP430 UART2 passthrough!)
    p_pmu = sub.add_parser("pmu", help="Send a verified MSP430 PMU ASCII command to /dev/ttyS2 (Mainline Debian 13)")
    _add_transport_args(p_pmu)
    p_pmu.add_argument("--brightness", type=int, default=None, help="Set master LED PWM brightness (0..31 -> LTnn / LAnn)")
    p_pmu.add_argument("--immediate", action="store_true", help="Use LA (immediate) instead of LT (smooth ramp)")
    p_pmu.add_argument("--query-version", action="store_true", help="Send 'V' (PMU firmware version)")
    p_pmu.add_argument("--query-state", action="store_true", help="Send 'Y' (PMU state word & counters)")
    p_pmu.add_argument("--query-temps", action="store_true", help="Send 'D' (Disk/CPU/PMU temperatures)")
    p_pmu.add_argument("--send", default=None, help="Raw MSP430 ASCII command (e.g. LT25, FT20, LD25)")
    p_pmu.set_defaults(func=cmd_pmu)

    # 8. wake-ssh
    p_wake = sub.add_parser("wake-ssh", help="Trigger stock 5N UDP 4999 boot-time Dropbear SSH listener")
    p_wake.add_argument("--host", required=True, help="Drobo 5N IP address")
    p_wake.add_argument("--port", type=int, default=4999, help="UDP port (default: 4999)")
    p_wake.add_argument("--count", type=int, default=10, help="Number of UDP packets to send (default: 10)")
    p_wake.add_argument("--interval", type=float, default=0.5, help="Seconds between packets (default: 0.5)")
    p_wake.add_argument("--dry-run", action="store_true", help="Print packets without sending")
    p_wake.set_defaults(func=lambda a: (wake_stock_ssh(a.host, a.port, a.count, a.interval, a.dry_run), 0)[1])

    # 9. test-net (verify live LAN handshake + CmdID 51 + v2 bays + SSH status!)
    p_tn = sub.add_parser("test-net", help="Test live LAN handshake and detect v1 CmdID 51, v2 5-bay LEDs, and Admin SSH")
    _add_transport_args(p_tn)
    p_tn.set_defaults(func=cmd_test_net)

    # 10. vxsh (interactive VxWorks console over LAN TCP 5001)
    p_vx = sub.add_parser("vxsh", help="Open an interactive VxWorks `runesa.vxe` console directly over LAN TCP 5001")
    _add_transport_args(p_vx)
    p_vx.set_defaults(func=cmd_vxsh)

    # 11. menu (friendly self-service interactive menu)
    p_menu = sub.add_parser("menu", help="Launch the interactive self-service Drobo 5N Control & Light-Show Menu")
    p_menu.add_argument("--host", default=os.environ.get("DROBO_HOST", ""), help="Optional Drobo 5N IP address")
    p_menu.set_defaults(func=cmd_menu)

    # 12. list-presets
    p_ls = sub.add_parser("list-presets", help="List all built-in LED light-show presets and frame counts")
    p_ls.set_defaults(func=cmd_list_presets)

    return parser


_KNOWN_SUBCMDS = {
    "show", "animate", "set", "build-tdf", "esa-seq",
    "esa-cmd", "net-cmd", "pmu", "wake-ssh", "test-net",
    "vxsh", "menu", "list-presets",
}


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # If invoked with no subcommand (e.g. `drobo5n_leds.py` or `drobo5n_leds.py --preview`),
    # default directly to the `show apeshit` light show!
    if not raw_argv or (raw_argv[0] not in _KNOWN_SUBCMDS and raw_argv[0] not in ("-h", "--help")):
        raw_argv = ["show", "apeshit", *raw_argv]

    parser = build_parser()
    args = parser.parse_args(raw_argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, ConnectionError, OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
