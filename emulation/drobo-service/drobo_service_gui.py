#!/usr/bin/env python3
"""OpenDrobo Legacy Hardware & BeyondRAID Service — Cross-Platform Desktop GUI (Win/macOS/Linux).

Provides a clean visual front-panel controller for authentic legacy Drobo hardware & Legacy
BeyondRAID packs (separate from OpenBeyondRAID, Virtual Drobo Emulator, and Rust Hardware Bench).

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

_THIS_DIR = Path(__file__).resolve().parent
if str(_THIS_DIR) not in sys.path:
    sys.path.insert(0, str(_THIS_DIR))

from drobo_svc import LegacyDroboService  # noqa: E402
from models import LEGACY_DROBO_MODELS  # noqa: E402


class DroboLegacyServiceApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("OpenDrobo Legacy Hardware & BeyondRAID Service")
        self.geometry("860x600")
        self.configure(bg="#111827")

        self.svc: LegacyDroboService | None = None
        self.model_var = tk.StringVar(value="5n")
        self.proto_var = tk.BooleanVar(value=False)
        self.live_hw_var = tk.BooleanVar(value=False)
        self.brightness_var = tk.IntVar(value=25)
        self.status_var = tk.StringVar(value="Stopped — select any of the 24 Drobo models and start service.")

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        top = tk.Frame(self, bg="#1f2937", padx=12, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="OpenDrobo Legacy Hardware & BeyondRAID Service", fg="#f9fafb", bg="#1f2937", font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(top, text="Authentic Legacy BeyondRAID (Strictly RO) + Mainline Linux I2C/GPIO/MSP430 Hardware Control — All 24 Profiles (19 Released + 5 Unreleased)", fg="#9ca3af", bg="#1f2937", font=("Segoe UI", 9)).pack(anchor="w")

        ctrl = tk.Frame(self, bg="#111827", padx=12, pady=8)
        ctrl.pack(fill="x")
        tk.Label(ctrl, text="Drobo Model:", fg="#e5e7eb", bg="#111827").grid(row=0, column=0, sticky="w", padx=4)
        model_box = ttk.Combobox(ctrl, textvariable=self.model_var, values=list(LEGACY_DROBO_MODELS.keys()), width=14, state="readonly")
        model_box.grid(row=0, column=1, padx=4)
        tk.Checkbutton(ctrl, text="Expose Drobo LAN Protocol (UDP 5002 / TCP 5000-5001)", variable=self.proto_var, fg="#e5e7eb", bg="#111827", selectcolor="#1f2937").grid(row=0, column=2, padx=8)
        tk.Checkbutton(ctrl, text="Live Drobo Linux Hardware (I2C/GPIO/UART2)", variable=self.live_hw_var, fg="#e5e7eb", bg="#111827", selectcolor="#1f2937").grid(row=0, column=3, padx=8)

        btns = tk.Frame(self, bg="#111827", padx=12, pady=4)
        btns.pack(fill="x")
        tk.Button(btns, text="Start Service", command=self._start, bg="#2563eb", fg="white", padx=12).pack(side="left", padx=4)
        tk.Button(btns, text="Stop Service", command=self._stop, bg="#dc2626", fg="white", padx=12).pack(side="left", padx=4)
        tk.Button(btns, text="Load Legacy Pack (.img)", command=self._load_pack, bg="#059669", fg="white", padx=10).pack(side="left", padx=4)
        tk.Button(btns, text="Auto-Detect Physical Drives (RO)", command=self._auto_detect, bg="#0d9488", fg="white", padx=10).pack(side="left", padx=4)
        tk.Button(btns, text="Boot Cylon", command=self._cylon, bg="#4f46e5", fg="white", padx=10).pack(side="left", padx=4)
        tk.Button(btns, text="Night Mode", command=self._night_mode, bg="#374151", fg="white", padx=10).pack(side="left", padx=4)

        self.canvas = tk.Canvas(self, width=820, height=130, bg="#0b1020", highlightthickness=1, highlightbackground="#374151")
        self.canvas.pack(padx=12, pady=8)

        self.log = tk.Text(self, bg="#0f172a", fg="#e2e8f0", font=("Consolas", 9), height=16)
        self.log.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        tk.Label(self, textvariable=self.status_var, fg="#93c5fd", bg="#111827", anchor="w", padx=12).pack(fill="x", pady=(0, 6))
        self._draw_panel()

    def _append(self, msg: str) -> None:
        self.log.insert("end", msg + "\n")
        self.log.see("end")

    def _start(self) -> None:
        self._stop()
        try:
            self.svc = LegacyDroboService(
                self.model_var.get(),
                allow_live_hardware=self.live_hw_var.get(),
                enable_drobo_protocol=self.proto_var.get(),
            )
            port = self.svc.start(run_cylon=True)
            p = self.svc.hal.profile
            self.status_var.set(f"Running: {p.display_name} ({p.codename}, {p.bays} bays) | API http://127.0.0.1:{port}/api/status")
            self._append(f"[START] {p.display_name} ({p.soc}, PMU={p.pmu_mcu}, live_hw={self.svc.hal.state.live_hardware})")
            self._draw_panel()
        except Exception as ex:
            messagebox.showerror("Start Error", str(ex))

    def _stop(self) -> None:
        if self.svc is not None:
            self.svc.stop()
            self.svc = None
            self.status_var.set("Stopped.")
            self._append("[STOP] Legacy Drobo Service stopped cleanly.")
            self._draw_panel()

    def _load_pack(self) -> None:
        if self.svc is None:
            self._start()
        files = filedialog.askopenfilenames(title="Select Legacy BeyondRAID Disk Image(s) (Strictly Read-Only)")
        if files and self.svc is not None:
            snap = self.svc.pack_host.load_pack_paths(list(files))
            self._append(f"[PACK] loaded={snap.loaded} layout={snap.layout_major}/{snap.layout_minor} redundancy={snap.redundancy} fs={snap.filesystem_hint} err={snap.error}")
            self._draw_panel()

    def _auto_detect(self) -> None:
        if self.svc is None:
            self._start()
        if self.svc is not None:
            snap = self.svc.pack_host.auto_detect_physical_pack()
            self._append(f"[AUTO-DETECT] loaded={snap.loaded} zones={snap.active_zones}/{snap.zone_count} err={snap.error}")
            self._draw_panel()

    def _cylon(self) -> None:
        if self.svc is not None:
            self.svc.hal.run_boot_cylon(cycles=1, step_delay_s=0.02)
            self._append("[LED] Executed 10-blue Boot Cylon sweep.")
            self._draw_panel()

    def _night_mode(self) -> None:
        if self.svc is not None:
            nm = not self.svc.hal.state.night_mode
            self.svc.hal.set_brightness(self.brightness_var.get(), night_mode=nm)
            self._append(f"[LED] Night Mode = {nm}")
            self._draw_panel()

    def _draw_panel(self) -> None:
        self.canvas.delete("all")
        color_map = {"green": "#22c55e", "yellow": "#facc15", "red": "#ef4444", "off": "#1f2937"}
        if self.svc is None:
            self.canvas.create_text(410, 65, text="Front Panel Offline — Click 'Start Service'", fill="#64748b", font=("Segoe UI", 12))
            return
        hw = self.svc.hal.to_dict()
        self.canvas.create_text(20, 22, text=f"{hw['display_name']}  |  PMU: {hw['pmu_version']}  |  Fan: FT{hw['fan_pwm']}  |  SoC: {hw['soc_temp_c']}°C", anchor="w", fill="#e2e8f0", font=("Segoe UI", 10, "bold"))
        # Power LED + 10 Blue Capacity LEDs
        self.canvas.create_oval(24, 86, 44, 106, fill=color_map.get(str(hw["power_led"]), "#22c55e"), outline="#475569")
        self.canvas.create_text(34, 118, text="PWR", fill="#94a3b8", font=("Segoe UI", 7))
        lit = int(hw["blue_lit_count"])
        for i in range(10):
            x = 74 + i * 32
            fill = "#38bdf8" if (i < lit and not hw["night_mode"]) else "#1e293b"
            self.canvas.create_rectangle(x, 90, x + 22, 104, fill=fill, outline="#334155")
        # Bay LEDs
        bays = list(hw["bay_colors"])
        for idx, col in enumerate(bays[:12]):
            x = 450 + (idx % 6) * 58
            y = 42 + (idx // 6) * 44
            self.canvas.create_rectangle(x, y, x + 46, y + 26, fill=color_map.get(col, "#1f2937"), outline="#475569")
            self.canvas.create_text(x + 23, y + 13, text=f"B{idx + 1}", fill="#0f172a" if col != "off" else "#94a3b8", font=("Segoe UI", 8, "bold"))

    def _on_close(self) -> None:
        self._stop()
        self.destroy()


if __name__ == "__main__":
    DroboLegacyServiceApp().mainloop()
