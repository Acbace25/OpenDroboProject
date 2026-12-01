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

    # Build & verify an 8-byte Lab-Mode custom .tdf from official 4.3.1 (safe offline build):
    python tools/drobo5n-leds/drobo5n_leds.py build-tdf \\
        --base devices/drobo-5n/firmware/4.3.1/release.Drobo5N.4-3-1.tdf \\
        --out custom_5n_431_labmode.tdf

    # Trigger stock 5N boot-time Dropbear SSH on UDP 4999:
    python tools/drobo5n-leds/drobo5n_leds.py wake-ssh --host 192.168.1.50

See `tools/drobo5n-leds/README.md` for the full hardware wiki, show guide, safety notes,
and complete option/variable/passthrough reference.
"""

from __future__ import annotations

import argparse
import os
import re
import shlex
import socket
import struct
import subprocess
import sys
import time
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

# Verified surgical 1-byte `RunEsaCommand` gate in `HAManager::systemOperation` (`runesa.vxe` `RTPI`):
#   Original (12 B): `cmp r0, #0; bne +0x38; mov r0, r7`  (`000050e3 0e00001a 0700a0e1`)
#   Patched  (12 B): `cmp r0, #0; b   +0x38; mov r0, r7`  (`000050e3 0e0000ea 0700a0e1`)
#   ONLY 1 SINGLE BYTE changes (`0x1A` -> `0xEA`), unlocking TCP 5001 `CmdID 51` (`eCmdRunESACommand`)
#   without touching any of the 211 other `InLabMode()` QA assertion sites in BeyondRAID!
RUNESA_GATE_ORIGINAL = bytes.fromhex("000050e30e00001a0700a0e1")
RUNESA_GATE_PATCHED = bytes.fromhex("000050e30e0000ea0700a0e1")
KNOWN_RUNESA_GATE_OFFSETS: dict[str, int] = {
    "4.2.1": 0x001255BC,
    "4.3.1": 0x00126634,
}

# Optional full-Lab-Mode `InLabMode()` prologue (only used if `--full-labmode` is explicitly passed):
#   Original prologue: `mov r12, sp; push {r4, r5, r6, r11, r12, lr, pc}`
#   Patched prologue : `mov r0, #1; bx lr`
INLABMODE_ORIGINAL = bytes.fromhex("0dc0a0e170d82de9")
INLABMODE_PATCHED = bytes.fromhex("0100a0e31eff2fe1")
KNOWN_INLABMODE_OFFSETS: dict[str, int] = {
    "4.2.1": 0x002AD05C,
    "4.3.1": 0x002AE9E8,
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


def build_labmode_tdf(
    base_tdf: Path,
    out_tdf: Path,
    build_tag: int | None = None,
    full_labmode: bool = False,
) -> dict[str, object]:
    """Build and self-verify a custom `.tdf` from a stock Drobo 5N `4.x` `.tdf`.

    Default (`full_labmode=False`) applies the surgical **1-byte** `RunEsaCommand` gate patch
    (`0x1A -> 0xEA` in `HAManager::systemOperation`), unlocking LAN TCP 5001 `CmdID 51`
    without enabling QA debug assertions across BeyondRAID. Pass `full_labmode=True` only if
    you specifically want global `InLabMode() == 1`.
    """
    raw = base_tdf.read_bytes()
    hdr, segs = tdf_pack.parse_tdf(raw)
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
# Visual ASCII / ANSI Front-Panel Previewer (Works on Any OS!)
# ---------------------------------------------------------------------------

_ANSI_COLOR = {
    "green": "\033[92m●\033[0m",
    "amber": "\033[93m●\033[0m",
    "red": "\033[91m●\033[0m",
    "off": "\033[90m○\033[0m",
}
_PLAIN_COLOR = {"green": "G", "amber": "A", "red": "R", "off": "."}


def render_front_panel(frame: LedFrame, use_ansi: bool = True) -> str:
    """Render an accurate visual front-panel diagram of the Drobo 5N for `--preview`."""
    cmap = _ANSI_COLOR if use_ansi else _PLAIN_COLOR
    blue_on = "\033[94m■\033[0m" if use_ansi else "#"
    blue_off = "\033[90m·\033[0m" if use_ansi else "."
    act_on = "\033[92m◆\033[0m" if use_ansi else "*"
    act_off = "\033[90m◇\033[0m" if use_ansi else "."

    blue_bar = " ".join(
        blue_on if (frame.blue_mask >> i) & 1 else blue_off
        for i in range(10)
    )
    pwr_glyph = cmap[frame.power]
    act_glyph = act_on if frame.activity else act_off
    br_val = frame.brightness if frame.brightness is not None else 25
    br_pct = int(round((br_val / 31.0) * 100))
    bays_glyph = [cmap[c] for c in frame.bays]

    lines = [
        f"  ┌───────────────────────────┐   {frame.label}",
        f"  │          drobo            │   Blue Mask : 0x{frame.blue_mask:03X}  (PWM {br_val:2d}/31 = {br_pct:3d}%)",
        f"  │                      [{bays_glyph[0]}]  │   Bay 0 (Top): {frame.bays[0]}",
        f"  │                      [{bays_glyph[1]}]  │   Bay 1      : {frame.bays[1]}",
        f"  │                      [{bays_glyph[2]}]  │   Bay 2      : {frame.bays[2]}",
        f"  │                      [{bays_glyph[3]}]  │   Bay 3      : {frame.bays[3]}",
        f"  │                      [{bays_glyph[4]}]  │   Bay 4 (Bot): {frame.bays[4]}",
        f"  │  {pwr_glyph} {act_glyph}  {blue_bar} │   Power: {frame.power:<5s} | Activity: {'ON' if frame.activity else 'OFF'}",
        "  └───────────────────────────┘",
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


def build_esa_chunk_commands(frames: Sequence[LedFrame], base_delay_sec: float) -> list[tuple[list[str], float]]:
    """Translate `LedFrame` sequences into stock 5N `esa vxcmd` commands in 4-step hardware batches.

    Verified from `runesa.vxe` `ledSeqTestCommandHandler` (`0x00492698`):
      - `ledseq capacity loop 1 <hex0> <ms0> ... <hex3> <ms3>` accepts up to 4 arbitrary
        10-bit hex masks (`0..3ff`) per call and drives `bspSetCapLED` directly in hardware!
      - `ledseq power loop 1 <color0> <ms0> ... <color3> <ms3>` drives `bspSetPowerLED`!
      - `ledLevel <1..64>` updates master MSP430 PWM brightness!
    """
    batches: list[tuple[list[str], float]] = []
    for i in range(0, len(frames), 4):
        chunk = frames[i : i + 4]
        cap_args = ["ledseq", "capacity", "loop", "1"]
        pwr_args = ["ledseq", "power", "loop", "1"]
        chunk_sec = 0.0
        for fr in chunk:
            ms = max(80, int(round(base_delay_sec * fr.delay_scale * 1000)))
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
                    header = f"Drobo 5N LED Show Preview — preset='{args.preset}' | cycle {cycle_idx} | frame {idx}/{len(frames)}"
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
        if args.preset == "restore":
            runner.run_sh("esa vxcmd ledseq capacity stop && esa vxcmd ledseq power stop && esa vxcmd ledLevel 50")
            return 0
        batches = build_esa_chunk_commands(frames, delay)
        cycle_idx = 0
        try:
            while cycles == 0 or cycle_idx < cycles:
                cycle_idx += 1
                for cmds, dur in batches:
                    runner.run_sh(" && ".join(f"esa vxcmd {c}" for c in cmds))
                    if not args.dry_run:
                        time.sleep(dur)
        except KeyboardInterrupt:
            print("\nInterrupted — stopping stock VxWorks LED sequencers.")
            runner.run_sh("esa vxcmd ledseq capacity stop && esa vxcmd ledseq power stop && esa vxcmd ledLevel 50")
        return 0

    if args.mode == "net":
        if not args.host:
            raise ValueError("--host <DROBO_5N_IP> (or DROBO_HOST env var) is required for --mode net")
        batches = build_esa_chunk_commands(frames, delay)
        with DroboNetClient(args.host, esaid=args.esaid, dry_run=args.dry_run) as client:
            if not args.dry_run:
                info = client.device_info
                print(
                    f"Connected to {info.get('model', 'Drobo 5N')} ({client.esaid or args.host}, "
                    f"FW {info.get('firmware', '?')}) — streaming '{args.preset}' show over LAN TCP 5001 "
                    "(Ctrl+C to stop & restore)..."
                )
            if args.preset == "restore":
                for c in ("ledseq capacity stop", "ledseq power stop", "ledLevel 50"):
                    client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
                return 0
            cycle_idx = 0
            try:
                while cycles == 0 or cycle_idx < cycles:
                    cycle_idx += 1
                    for cmds, dur in batches:
                        for c in cmds:
                            resp = client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
                            if resp and "not found" in resp.lower():
                                print(f"WARNING from 5N on `{c}`: {resp[:200]}", file=sys.stderr)
                        if not args.dry_run:
                            time.sleep(dur)
            except KeyboardInterrupt:
                print("\nInterrupted — stopping remote LED sequencers.")
                for c in ("ledseq capacity stop", "ledseq power stop", "ledLevel 50"):
                    client.send_tmcmd(51, f"<Params><ESACommand>{c}</ESACommand></Params>")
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
                    print(resp)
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
                print(resp)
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
                print(resp)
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
            print(f"  CmdID 61 (GetSysInfo) OK ({len(sys_resp)} B reply)")
        esa_resp = client.send_tmcmd(51, "<Params><ESACommand>ledman</ESACommand></Params>")
        if args.dry_run:
            return 0
        if (
            "showLEDCommandHandler" in esa_resp
            or "LEDMan" in esa_resp
            or "<Result>0</Result>" in esa_resp
        ):
            print("  CmdID 51 (eCmdRunESACommand): UNLOCKED! Ready to run light shows with `--mode net`!")
            m = re.search(r"<ResultDetails>(.*?)</ResultDetails>", esa_resp, re.DOTALL)
            if m:
                preview = m.group(1).strip().splitlines()[:6]
                for ln in preview:
                    print(f"    {ln}")
        else:
            print("  CmdID 51 (eCmdRunESACommand): Blocked by stock RunEsaCommand gate (or returned error).")
            print("  -> Flash your 1-byte patched `.tdf` (`build-tdf`) via Drobo Dashboard to unlock LAN light shows!")
            if esa_resp:
                print(f"  Raw CmdID 51 reply: {esa_resp[:240]}")
    return 0


def cmd_build_tdf(args: argparse.Namespace) -> int:
    info = build_labmode_tdf(
        args.base,
        args.out,
        build_tag=args.build_tag,
        full_labmode=args.full_labmode,
    )
    label = "Full Lab-Mode (8 B)" if info["patch_kind"] == "full-labmode" else "Surgical 1-Byte CmdID 51 Unlock"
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
            "Drobo 5N Front-Panel LED Light-Show Controller & Lab-Mode .tdf Builder. "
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
    p_tdf = sub.add_parser("build-tdf", help="Build & self-verify the surgical 1-byte CmdID 51 custom .tdf (4.2.1 / 4.3.1)")
    p_tdf.add_argument("--base", required=True, type=Path, help="Official stock Drobo 5N 4.x .tdf file")
    p_tdf.add_argument("--out", required=True, type=Path, help="Destination custom .tdf path")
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
    p_nc.add_argument("--esa-command", default=None, metavar="CMD", help="Shortcut: CmdID 51 eCmdRunESACommand (Lab-Mode .tdf)")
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

    # 9. test-net (verify live LAN handshake + CmdID 51 status before/after flashing!)
    p_tn = sub.add_parser("test-net", help="Test live LAN UDP 5002 / TCP 5000 / TCP 5001 handshake and check if CmdID 51 is unlocked")
    _add_transport_args(p_tn)
    p_tn.set_defaults(func=cmd_test_net)

    # 10. list-presets
    p_ls = sub.add_parser("list-presets", help="List all built-in LED light-show presets and frame counts")
    p_ls.set_defaults(func=cmd_list_presets)

    return parser


_KNOWN_SUBCMDS = {
    "show", "animate", "set", "build-tdf", "esa-seq",
    "esa-cmd", "net-cmd", "pmu", "wake-ssh", "test-net", "list-presets",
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
