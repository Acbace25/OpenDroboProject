"""Drobo Hardware Abstraction Layer (HAL) — Real Mainline Linux I2C/GPIO/PMU + Safe Cross-Platform Dry-Run.

Implements 100% of our reverse-engineered Drobo 5N/5N2/5D front-panel & power hardware controls
for mainline Linux (e.g., `george-debian-drobo-5n` Debian 13 ARMv7) while cleanly falling back
to an in-memory hardware state model on desktop Linux / Windows / macOS hosts:

  - 5 Drive Bay LEDs (`TWSI1 /dev/i2c-1 @ 0x20`, PCA9555 `U13`, live-verified active-HIGH):
      Even bit (line A) = Green, Odd bit (line B) = Red (0b00=Off, 0b01=Green, 0b10=Red, 0b11=Yellow)
  - 10 Blue Capacity-Gauge LEDs (`TWSI0 /dev/i2c-0 @ 0x21`, PCA9555, active-HIGH):
      Mapped via exact VXI2 `bspBlueLedMap = [0, 4, 1, 5, 2, 6, 3, 7, 8, 9]`
  - Staggered Drive-Bay Power (`TWSI1 /dev/i2c-1 @ 0x23`, PCA9555 `U15`, 4-second stagger)
  - Power & Activity LEDs (live-verified active-HIGH: SoC `GPIO 28` Power Red, `GPIO 35` Power Green, `GPIO 26` Activity)
  - Power Button & AC-Loss Watchdog (sends `K` `pmuCpuAwake` at boot; watches `GPIO 40` `PowerDownReq` + `GPIO 32` `PMU Panic` active-LOW)
  - TI MSP430F2252/F2272 PMU UART2 (`/dev/ttyS2` @ 38400 8N1, `flock`-serialized):
      `K` (CPU awake), `V` (version), `Y` (status), `LT00`..`LT31` (LED PWM), `FT16`..`FT31` (30s fan keepalive), `S` (power-off)

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from models import BSP_BLUE_LED_MAP, LegacyDroboHardwareProfile, get_profile

# Live-verified active-HIGH encoding on real Drobo 5N backplane U13 (0x20) under Debian 13
# (credit: github.com/georgestephanis/drobo-5n live bench mapping + github.com/xsrf/Drobo5N pinout):
#   even bit (line A) = Green, odd bit (line B) = Red; both HIGH = Yellow, both LOW = Off.
BAY_COLOR_BITS: dict[str, int] = {
    "off":    0b00,  # Green=0, Red=0 (both OFF)
    "green":  0b01,  # Green=1, Red=0 (Green ON)
    "red":    0b10,  # Green=0, Red=1 (Red ON)
    "yellow": 0b11,  # Green=1, Red=1 (both ON -> Yellow/Amber)
}

# Physical Drobo 5N/5N2 backplane pin order on TCA9555 U13 (0x20 LEDs) & U15 (0x23 Power/Detect):
# Logical bay 0 (top) -> pin 3 (P06/P07 LED, P03 power 0x08, P13 detect 0x08),
# bay 1 -> pin 2, bay 2 -> pin 1, bay 3 -> pin 0, bay 4 (bottom) -> pin 4 (P10/P11 LED, P04 power 0x10).
# Independently verified via VXI2 disassembly (`leds-and-i2c.md`), live Debian 13 (`georgestephanis/drobo-5n`),
# and physical PCB/PulseView traces (`github.com/xsrf/Drobo5N`).
BAY_5N_PIN_MAP: tuple[int, ...] = (3, 2, 1, 0, 4, 5, 6, 7)


def encode_bay_leds_pca9555(colors: list[str]) -> tuple[int, int]:
    """Encode up to 8 drive bay colors into PCA9555 U13 Port 0 (reg 0x02) & Port 1 (reg 0x03) bytes.

    Matches live-verified Drobo 5N/5N2 `TWSI1 0x20` active-HIGH bit pairs (even=Green, odd=Red)
    using physical backplane slot order: Bay 0=P06/P07, Bay 1=P04/P05, Bay 2=P02/P03, Bay 3=P00/P01, Bay 4=P10/P11.
    """
    word = 0x0000
    for idx, col in enumerate(colors[:8]):
        bits = BAY_COLOR_BITS.get(col.lower(), 0b00)
        pin_idx = BAY_5N_PIN_MAP[idx]
        shift = pin_idx * 2
        word = (word & ~(0b11 << shift)) | (bits << shift)
    return (word & 0xFF, (word >> 8) & 0xFF)


def decode_bay_presence_pca9555(port1_byte: int, bay_count: int = 5) -> list[bool]:
    """Decode active-LOW drive presence bits from PCA9555 U15 (`TWSI1 0x23` Port 1, reg 0x01).

    Verified live via 1 MHz PulseView I2C trace (`github.com/xsrf/Drobo5N`):
    `R 23 01 :: 0xF7` / `0x17` (bit 3 LOW) indicates a disk inserted in Slot 0 (top bay).
    """
    n = min(max(1, bay_count), 8)
    return [not bool((port1_byte >> BAY_5N_PIN_MAP[i]) & 1) for i in range(n)]


def encode_blue_gauge_pca9555(lit_count: int) -> tuple[int, int]:
    """Encode 0..10 lit blue capacity LEDs via VXI2 `bspBlueLedMap` (TWSI0 0x21, active-HIGH)."""
    lit = max(0, min(10, int(lit_count)))
    word = 0x0000
    for i in range(lit):
        word |= 1 << BSP_BLUE_LED_MAP[i]
    return (word & 0xFF, (word >> 8) & 0xFF)


def compute_fan_pwm(soc_temp_c: float, max_disk_temp_c: float, floor: int = 16, ceiling: int = 31) -> int:
    """Compute Drobo PMU `FTnn` fan target (16..31) matching george-debian-drobo-5n thermal curve.

    SoC ramps linearly from 50..75 C; drives ramp linearly from 35..50 C. Highest demand wins.
    """
    def _ramp(temp: float, lo: float, hi: float) -> float:
        if temp <= lo:
            return 0.0
        if temp >= hi:
            return 1.0
        return (temp - lo) / (hi - lo)

    demand = max(_ramp(soc_temp_c, 50.0, 75.0), _ramp(max_disk_temp_c, 35.0, 50.0))
    return int(round(floor + demand * (ceiling - floor)))


@dataclass
class HardwareState:
    live_hardware: bool = False
    bay_colors: list[str] = field(default_factory=lambda: ["off"] * 5)
    blue_lit_count: int = 0
    power_led: str = "green"        # "green", "yellow", "red", "off"
    activity_led: bool = False
    brightness_pwm: int = 25        # LT00..LT31
    fan_pwm: int = 18               # FT16..FT31
    night_mode: bool = False
    bay_power_mask: int = 0x1F
    soc_temp_c: float = 42.0
    max_disk_temp_c: float = 34.0
    pmu_version: str = "1.0.0x307C (simulated)"
    pmu_status: str = "0x0180,0:00.00,0,0,0"
    pmu_cpu_awake_sent: bool = False
    power_button_pressed: bool = False
    ac_power_lost: bool = False
    last_shutdown_reason: str = ""
    msata_present: bool = False
    last_i2c_ops: list[tuple[int, int, int, int]] = field(default_factory=list)
    last_pmu_cmds: list[str] = field(default_factory=list)


class DroboHardwareHAL:
    """Unified hardware controller for mainline Linux on real Drobo boards + safe cross-platform mode."""

    def __init__(self, model_key: str = "5n", *, allow_live_hardware: bool = False) -> None:
        self.profile: LegacyDroboHardwareProfile = get_profile(model_key)
        self._lock = threading.RLock()
        self.state = HardwareState(
            bay_colors=["off"] * self.profile.bays,
            bay_power_mask=(1 << min(self.profile.bays, 8)) - 1,
        )
        self.state.live_hardware = allow_live_hardware and self.detect_real_drobo_linux_host()

    @staticmethod
    def detect_real_drobo_linux_host() -> bool:
        """Return True ONLY when running on Linux with real Drobo I2C/PMU device nodes present."""
        if platform.system() != "Linux":
            return False
        dt_model = Path("/proc/device-tree/model")
        if dt_model.is_file():
            try:
                txt = dt_model.read_bytes().decode("ascii", "replace").lower()
                if "drobo" in txt or "armada-xp" in txt or "shockwave" in txt or "baymax" in txt:
                    return Path("/dev/i2c-0").exists() or Path("/dev/i2c-1").exists()
            except Exception:
                pass
        return False

    def _i2c_write_byte(self, bus: int, addr: int, reg: int, val: int) -> None:
        val &= 0xFF
        with self._lock:
            self.state.last_i2c_ops.append((bus, addr, reg, val))
            if len(self.state.last_i2c_ops) > 64:
                self.state.last_i2c_ops = self.state.last_i2c_ops[-64:]
        if not self.state.live_hardware:
            return
        i2cset = shutil.which("i2cset")
        if i2cset:
            subprocess.run(
                [i2cset, "-y", str(bus), f"0x{addr:02x}", f"0x{reg:02x}", f"0x{val:02x}"],
                check=False, capture_output=True, timeout=3,
            )

    def _gpio_write(self, pin: int, value: int) -> None:
        if not self.state.live_hardware:
            return
        val_path = Path(f"/sys/class/gpio/gpio{pin}/value")
        try:
            if not val_path.exists():
                Path("/sys/class/gpio/export").write_text(str(pin), encoding="ascii")
                Path(f"/sys/class/gpio/gpio{pin}/direction").write_text("out", encoding="ascii")
            val_path.write_text("1" if value else "0", encoding="ascii")
        except Exception:
            pass

    def _gpio_read(self, pin: int) -> int:
        if not self.state.live_hardware:
            if pin == self.profile.gpio_power_btn:
                return 1 if self.state.power_button_pressed else 0
            if pin == self.profile.gpio_pmu_panic:
                return 0 if self.state.ac_power_lost else 1  # active-LOW: 0 = AC failed, on battery
            return 0
        val_path = Path(f"/sys/class/gpio/gpio{pin}/value")
        try:
            if val_path.exists():
                return int(val_path.read_text(encoding="ascii").strip() or "0")
        except Exception:
            pass
        return 0

    def pmu_command(self, cmd: str) -> str:
        """Send a serialized UART2 command to the TI MSP430 PMU (`V`, `Y`, `LTnn`, `FTnn`, `S`)."""
        cmd_clean = cmd.strip()
        with self._lock:
            self.state.last_pmu_cmds.append(cmd_clean)
            if len(self.state.last_pmu_cmds) > 64:
                self.state.last_pmu_cmds = self.state.last_pmu_cmds[-64:]
        if not self.state.live_hardware or self.profile.pmu_mcu == "None":
            if cmd_clean == "K":
                self.state.pmu_cpu_awake_sent = True
                return "k"
            if cmd_clean == "V":
                return self.state.pmu_version
            if cmd_clean == "Y":
                return self.state.pmu_status
            if cmd_clean == "S":
                return "s"
            return "OK"

        # Real Linux /dev/ttyS2 transaction (flock-protected so fan daemon & CLI never collide)
        dev = Path(self.profile.pmu_uart_dev)
        if not dev.exists():
            return "ERR_NO_UART2"
        try:
            import fcntl
            import termios

            lock_fd = os.open("/run/opendrobo-pmu.lock", os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX)
                fd = os.open(str(dev), os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
                try:
                    attrs = termios.tcgetattr(fd)
                    baud = getattr(termios, f"B{self.profile.pmu_uart_baud}", termios.B38400)
                    attrs[4] = baud
                    attrs[5] = baud
                    termios.tcsetattr(fd, termios.TCSANOW, attrs)
                    os.write(fd, (cmd_clean + "\n").encode("ascii"))
                    time.sleep(0.12)
                    try:
                        reply = os.read(fd, 128).decode("ascii", "replace").strip()
                    except BlockingIOError:
                        reply = ""
                    return reply
                finally:
                    os.close(fd)
            finally:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
                os.close(lock_fd)
        except Exception as ex:
            return f"ERR:{ex}"

    def set_bay_leds(self, colors: list[str]) -> tuple[int, int]:
        """Update drive bay LEDs (`green`, `yellow`, `red`, `off`) on PCA9555 TWSI1 @ 0x20."""
        normalized = [c.lower() for c in colors[: self.profile.bays]]
        while len(normalized) < self.profile.bays:
            normalized.append("off")
        p0, p1 = encode_bay_leds_pca9555(normalized)
        with self._lock:
            self.state.bay_colors = normalized
        # Configure PCA9555 ports as outputs (regs 0x06/0x07 = 0x00) and write P0/P1 (0x02/0x03)
        self._i2c_write_byte(self.profile.i2c_bay_led_bus, self.profile.i2c_bay_led_addr, 0x06, 0x00)
        self._i2c_write_byte(self.profile.i2c_bay_led_bus, self.profile.i2c_bay_led_addr, 0x07, 0x00)
        self._i2c_write_byte(self.profile.i2c_bay_led_bus, self.profile.i2c_bay_led_addr, 0x02, p0)
        self._i2c_write_byte(self.profile.i2c_bay_led_bus, self.profile.i2c_bay_led_addr, 0x03, p1)
        return (p0, p1)

    def set_blue_capacity_bar(self, lit_count: int) -> tuple[int, int]:
        """Update 0..10 blue capacity LEDs on PCA9555 TWSI0 @ 0x21 via `bspBlueLedMap`."""
        lit = max(0, min(10, int(lit_count)))
        p0, p1 = encode_blue_gauge_pca9555(lit)
        with self._lock:
            self.state.blue_lit_count = lit
        self._i2c_write_byte(self.profile.i2c_blue_led_bus, self.profile.i2c_blue_led_addr, 0x06, 0x00)
        self._i2c_write_byte(self.profile.i2c_blue_led_bus, self.profile.i2c_blue_led_addr, 0x07, 0x00)
        self._i2c_write_byte(self.profile.i2c_blue_led_bus, self.profile.i2c_blue_led_addr, 0x02, p0)
        self._i2c_write_byte(self.profile.i2c_blue_led_bus, self.profile.i2c_blue_led_addr, 0x03, p1)
        return (p0, p1)

    def set_power_and_activity_leds(self, power_color: str = "green", activity: bool = False) -> None:
        """Set live-verified active-HIGH SoC GPIO 28 (Power Red), GPIO 35 (Power Green), GPIO 26 (Activity)."""
        col = power_color.lower()
        with self._lock:
            self.state.power_led = col
            self.state.activity_led = bool(activity)
        red_hi = 1 if col in ("red", "yellow") else 0
        green_hi = 1 if col in ("green", "yellow") else 0
        act_hi = 1 if activity else 0
        self._gpio_write(self.profile.gpio_power_red, red_hi)
        self._gpio_write(self.profile.gpio_power_green, green_hi)
        self._gpio_write(self.profile.gpio_activity_led, act_hi)

    def set_brightness(self, pwm: int, *, night_mode: bool = False) -> str:
        """Set master front-panel PWM brightness (`LT00`..`LT31`) via MSP430 PMU UART2."""
        clamped = 0 if night_mode else max(0, min(31, int(pwm)))
        with self._lock:
            self.state.night_mode = night_mode
            if not night_mode:
                self.state.brightness_pwm = clamped
        return self.pmu_command(f"LT{clamped:02d}")

    def update_fan_from_temps(self, soc_temp_c: float | None = None, max_disk_temp_c: float | None = None) -> int:
        """Refresh PMU fan speed `FT16`..`FT31` (must run every <=30s on live 5N to beat PMU 1-min decay)."""
        if soc_temp_c is None:
            soc_temp_c = self._read_linux_soc_temp()
        if max_disk_temp_c is None:
            max_disk_temp_c = self.state.max_disk_temp_c
        pwm = compute_fan_pwm(soc_temp_c, max_disk_temp_c)
        with self._lock:
            self.state.soc_temp_c = soc_temp_c
            self.state.max_disk_temp_c = max_disk_temp_c
            self.state.fan_pwm = pwm
        self.pmu_command(f"FT{pwm:02d}")
        return pwm

    def _read_linux_soc_temp(self) -> float:
        if not self.state.live_hardware:
            return self.state.soc_temp_c
        for p in sorted(Path("/sys/class/thermal").glob("thermal_zone*/temp")):
            try:
                mv = int(p.read_text(encoding="ascii").strip())
                if mv > 1000:
                    return mv / 1000.0
            except Exception:
                pass
        return self.state.soc_temp_c

    def stagger_power_on_bays(self, bay_count: int | None = None, delay_s: float = 0.0) -> int:
        """Power up drive bays sequentially via `TWSI1 0x23` U15 PCA9555 (4s stagger on real 5N PSU).

        Uses verified physical U15 Port 0 bit order (Slot 0=0x08, Slot 1=0x04, Slot 2=0x02, Slot 3=0x01, Slot 4=0x10)
        and configures Port 1 bits 0..4 (`0x1F`) as active-LOW disk presence inputs.
        """
        n = min(bay_count or self.profile.bays, 8)
        mask = 0
        self._i2c_write_byte(self.profile.i2c_bay_pwr_bus, self.profile.i2c_bay_pwr_addr, 0x06, 0x00)
        self._i2c_write_byte(self.profile.i2c_bay_pwr_bus, self.profile.i2c_bay_pwr_addr, 0x07, 0x1F)
        for i in range(n):
            mask |= 1 << BAY_5N_PIN_MAP[i]
            self._i2c_write_byte(self.profile.i2c_bay_pwr_bus, self.profile.i2c_bay_pwr_addr, 0x02, mask)
            if delay_s > 0:
                time.sleep(delay_s)
        with self._lock:
            self.state.bay_power_mask = mask
        return mask

    def power_off_chassis(self, *, execute_os_shutdown: bool = False) -> dict[str, object]:
        """Safe Drobo power-off sequence: cut bay power (`TWSI1 0x23 = 0x00`) -> send PMU `S`."""
        self.set_power_and_activity_leds("yellow", activity=False)
        self._i2c_write_byte(self.profile.i2c_bay_pwr_bus, self.profile.i2c_bay_pwr_addr, 0x02, 0x00)
        with self._lock:
            self.state.bay_power_mask = 0x00
        pmu_reply = self.pmu_command("S")
        if execute_os_shutdown and self.state.live_hardware:
            subprocess.run(["systemctl", "poweroff"], check=False)
        return {"bay_power_mask": "0x00", "pmu_reply": pmu_reply, "os_shutdown_invoked": execute_os_shutdown and self.state.live_hardware}

    def poll_power_button(self, on_press: Callable[[], None] | None = None) -> bool:
        """Check SoC `GPIO 40` (`PMU PowerDownReq`, active-HIGH) & `GPIO 32` (`PMU Panic`, active-LOW AC fail).

        Note: On real Drobo 5N/5N2 hardware, `pmu_command("K")` (`pmuCpuAwake`) MUST be sent at boot
        so the MSP430 raises `GPIO 40` instead of cutting power immediately on button press.
        """
        pressed = bool(self._gpio_read(self.profile.gpio_power_btn))
        ac_failed = self._gpio_read(self.profile.gpio_pmu_panic) == 0
        with self._lock:
            self.state.power_button_pressed = pressed
            self.state.ac_power_lost = ac_failed
            if pressed:
                self.state.last_shutdown_reason = "ac_power_loss_battery" if ac_failed else "power_button"
        if pressed and on_press is not None:
            on_press()
        return pressed

    def run_boot_cylon(self, cycles: int = 1, step_delay_s: float = 0.02) -> None:
        """Sweep 10 blue capacity LEDs back and forth (authentic OpenDrobo boot confirmation)."""
        for _ in range(max(1, cycles)):
            for idx in list(range(1, 11)) + list(range(9, 0, -1)):
                self.set_blue_capacity_bar(idx)
                if step_delay_s > 0:
                    time.sleep(step_delay_s)
        self.set_blue_capacity_bar(self.state.blue_lit_count)

    def to_dict(self) -> dict[str, object]:
        with self._lock:
            return {
                "model": self.profile.key,
                "display_name": self.profile.display_name,
                "codename": self.profile.codename,
                "bays": self.profile.bays,
                "soc": self.profile.soc,
                "pmu_mcu": self.profile.pmu_mcu,
                "live_hardware": self.state.live_hardware,
                "bay_colors": list(self.state.bay_colors),
                "blue_lit_count": self.state.blue_lit_count,
                "power_led": self.state.power_led,
                "activity_led": self.state.activity_led,
                "brightness_pwm": self.state.brightness_pwm,
                "fan_pwm": self.state.fan_pwm,
                "night_mode": self.state.night_mode,
                "bay_power_mask": f"0x{self.state.bay_power_mask:02X}",
                "soc_temp_c": round(self.state.soc_temp_c, 1),
                "max_disk_temp_c": round(self.state.max_disk_temp_c, 1),
                "pmu_version": self.state.pmu_version,
                "pmu_status": self.state.pmu_status,
                "pmu_cpu_awake_sent": self.state.pmu_cpu_awake_sent,
                "power_button_pressed": self.state.power_button_pressed,
                "ac_power_lost": self.state.ac_power_lost,
                "last_shutdown_reason": self.state.last_shutdown_reason,
            }
