#!/usr/bin/env python3
"""OpenDrobo Virtual Drobo Desktop GUI (`emulation/virtual_drobo_gui.py`).

Cross-platform, zero-dependency Tkinter Desktop GUI (Windows / macOS / Linux;
packable to `.exe` / `.app` / Linux binary via PyInstaller) that lets you:
  1. Launch an emulated **Drobo 5N**, **Drobo 5N2**, or **Drobo 5D** with one click.
  2. Discover and view it live inside **Official Drobo Dashboard 3.5.0** (`DDService.exe`)
     AND **OpenDrobo Web Dashboard** (`127.0.0.1`)!
  3. Watch a **live animated Drobo Front Panel** (5 bay LEDs + 10 blue capacity LEDs +
     power LED — even blinks live when you click "Blink Lights" in Official Drobo Dashboard!).
  4. Switch between **Virtual `OpenBeyondRAID v1` (`OBR1` R/W Playground)** and
     **Dead-Chassis Legacy BeyondRAID Auto-Detect / `.img` Clones (STRICTLY READ-ONLY)**.
  5. Exercise live `OBR1` bit-rot injection, CRC32C self-healing scrubs, online mixed-bay
     expansion, drive pull/rebuild, `SDR <-> DDR` relayout, and live Tier 1 `MSP430F2252`
     PMU UART `'V'` queries!

License: GNU GPL-3.0 (OpenDroboProject)
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

# Ensure repo root & emulation dir are importable
_THIS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _THIS_DIR.parent
for _p in (str(_REPO_ROOT), str(_THIS_DIR), str(_REPO_ROOT / "tools" / "msp430-pmu")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from beyondraid.open_beyondraid.pool import OpenBeyondRaidPool  # noqa: E402
from beyondraid.recovery.live_disks import format_live_scan_report, scan_live_beyondraid_disks  # noqa: E402
from beyondraid.recovery.pack import BeyondRaidPack  # noqa: E402
from emulation.virtual_drobo import (  # noqa: E402
    FIRMWARE_TIERS,
    MODEL_PROFILES,
    SCENARIO_PRESETS,
    VirtualDroboServer,
    load_emulator_config,
    parse_bay_sizes_spec,
    prepare_virtual_pool,
    save_emulator_config,
)


def _fmt_bytes(n: int) -> str:
    val = float(max(0, int(n)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1000.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1000.0
    return f"{val:.1f} TB"


def launch_gui() -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    root.title("OpenDrobo Virtual Drobo Emulator — All 21 Drobo Models + 14 Presets + VxWorks + Tier 4")
    root.geometry("1100x790")
    root.minsize(960, 700)
    root.configure(bg="#0b1120")

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("TFrame", background="#0b1120")
    style.configure("Card.TFrame", background="#111827")
    style.configure("TLabel", background="#0b1120", foreground="#e2e8f0", font=("Segoe UI", 10))
    style.configure("Card.TLabel", background="#111827", foreground="#e2e8f0", font=("Segoe UI", 10))
    style.configure("Header.TLabel", background="#0b1120", foreground="#38bdf8", font=("Segoe UI", 15, "bold"))
    style.configure("Sub.TLabel", background="#0b1120", foreground="#94a3b8", font=("Segoe UI", 9))
    style.configure("CardTitle.TLabel", background="#111827", foreground="#93c5fd", font=("Segoe UI", 11, "bold"))
    style.configure("TButton", font=("Segoe UI", 9, "bold"), padding=6)
    style.configure("Start.TButton", background="#16a34a", foreground="#ffffff")
    style.configure("Stop.TButton", background="#dc2626", foreground="#ffffff")
    style.configure("TRadiobutton", background="#111827", foreground="#e2e8f0", font=("Segoe UI", 9))
    style.configure("TCheckbutton", background="#111827", foreground="#e2e8f0", font=("Segoe UI", 9))

    log_q: queue.Queue[str] = queue.Queue()
    state: dict[str, Any] = {
        "server": None,
        "pool": None,
        "legacy_pack": None,
        "legacy_files": [],
        "blink_phase": False,
        "web_server": None,
        "web_port": 8085,
    }

    def enqueue_log(msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        log_q.put(f"[{ts}] {msg}")

    # --- Top Header ---
    hdr = ttk.Frame(root, padding=(14, 10, 14, 6))
    hdr.pack(fill="x")
    ttk.Label(hdr, text="OpenDrobo Virtual Drobo Emulator", style="Header.TLabel").pack(side="left")
    status_pill = tk.Label(
        hdr,
        text="STOPPED",
        bg="#334155",
        fg="#f8fafc",
        font=("Segoe UI", 9, "bold"),
        padx=10,
        pady=3,
    )
    status_pill.pack(side="right")

    sub = ttk.Frame(root, padding=(14, 0, 14, 8))
    sub.pack(fill="x")
    ttk.Label(
        sub,
        text=(
            "Speaks real Drobo /sbin/nasd UDP 5002 -> TCP DRINASD callback + TCP 5000/5001 so Official Drobo Dashboard 3.5.0 "
            "AND OpenDrobo Web Dashboard discover it live! (Pick Drobo 5N/5N2 for zero-driver Official Dashboard discovery.)"
        ),
        style="Sub.TLabel",
        wraplength=990,
    ).pack(anchor="w")

    # --- Main Two-Column Body ---
    body = ttk.Frame(root, padding=(14, 4, 14, 12))
    body.pack(fill="both", expand=True)
    body.columnconfigure(0, weight=0)
    body.columnconfigure(1, weight=1)
    body.rowconfigure(0, weight=1)

    # LEFT COLUMN: Virtual Drobo Front Panel + Config
    left = ttk.Frame(body)
    left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))

    # Front Panel Canvas
    panel_card = ttk.Frame(left, style="Card.TFrame", padding=12)
    panel_card.pack(fill="x", pady=(0, 10))
    ttk.Label(panel_card, text="Live Virtual Drobo Front Panel", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

    canvas = tk.Canvas(panel_card, width=320, height=220, bg="#090d16", highlightthickness=1, highlightbackground="#334155")
    canvas.pack()

    # Draw static bezel
    canvas.create_rectangle(14, 12, 306, 208, fill="#111318", outline="#475569", width=2)
    canvas.create_text(135, 72, text="drobo", fill="#cbd5e1", font=("Segoe UI", 24, "bold"))
    panel_model_text = canvas.create_text(135, 110, text="Drobo 5N (Stopped)", fill="#64748b", font=("Segoe UI", 10))
    panel_pmu_text = canvas.create_text(135, 134, text="PMU: TI MSP430F2252 Tier 1", fill="#475569", font=("Segoe UI", 8))

    bay_leds: list[int] = []
    bay_items: list[int] = []
    current_slot_draw = {"count": -1}

    def _rebuild_bay_leds(slot_count: int) -> None:
        if current_slot_draw["count"] == slot_count:
            return
        for item in bay_items:
            canvas.delete(item)
        bay_items.clear()
        bay_leds.clear()
        current_slot_draw["count"] = slot_count

        if slot_count <= 0:
            # DroboShare ("Sled") USB-to-LAN adapter faceplate
            t1 = canvas.create_text(266, 70, text="SLED", fill="#38bdf8", font=("Segoe UI", 9, "bold"))
            t2 = canvas.create_text(266, 90, text="USB->LAN", fill="#64748b", font=("Segoe UI", 8))
            led = canvas.create_oval(259, 108, 273, 122, fill="#1e293b", outline="#334155", width=1)
            bay_items.extend([t1, t2, led])
            bay_leds.append(led)
            return

        if slot_count <= 5:
            step = 26
            start_y = 32 if slot_count == 5 else 44
            for i in range(slot_count):
                y = start_y + i * step
                lbl = canvas.create_text(250, y + 6, text=f"Bay {i}", fill="#64748b", font=("Segoe UI", 8))
                led = canvas.create_oval(276, y, 290, y + 14, fill="#1e293b", outline="#334155", width=1)
                bay_items.extend([lbl, led])
                bay_leds.append(led)
        elif slot_count <= 8:
            for i in range(slot_count):
                y = 22 + i * 18
                lbl = canvas.create_text(252, y + 5, text=f"B{i}", fill="#64748b", font=("Segoe UI", 7))
                led = canvas.create_oval(276, y, 288, y + 12, fill="#1e293b", outline="#334155", width=1)
                bay_items.extend([lbl, led])
                bay_leds.append(led)
        else:
            # 12-bay rack layout (Drobo B1200i: 2 columns x 6 rows)
            for i in range(slot_count):
                col = i // 6
                row = i % 6
                x = 242 + col * 34
                y = 26 + row * 22
                lbl = canvas.create_text(x - 10, y + 5, text=str(i), fill="#64748b", font=("Segoe UI", 7))
                led = canvas.create_oval(x, y, x + 12, y + 12, fill="#1e293b", outline="#334155", width=1)
                bay_items.extend([lbl, led])
                bay_leds.append(led)

    _rebuild_bay_leds(5)

    power_led_id = canvas.create_oval(28, 178, 44, 194, fill="#1e293b", outline="#334155", width=1)
    canvas.create_text(36, 169, text="PWR", fill="#64748b", font=("Segoe UI", 7))

    blue_leds: list[int] = []
    for i in range(10):
        x = 64 + i * 22
        led = canvas.create_rectangle(x, 181, x + 14, 191, fill="#1e293b", outline="#334155")
        blue_leds.append(led)

    # Configuration Card
    cfg_card = ttk.Frame(left, style="Card.TFrame", padding=12)
    cfg_card.pack(fill="both", expand=True)
    ttk.Label(cfg_card, text="Emulator Configuration", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

    preset_var = tk.StringVar(value="5n-home-sdr")
    model_var = tk.StringVar(value="5n")
    bays_var = tk.StringVar(value="2,3,4,6")
    red_var = tk.StringVar(value="SDR (1)")
    fw_tier_var = tk.StringVar(value="virtual")
    iscsi_var = tk.BooleanVar(value=False)

    def _apply_preset(_evt: Any = None) -> None:
        key = preset_var.get()
        pre = SCENARIO_PRESETS.get(key)
        if not pre:
            return
        model_var.set(str(pre["model"]))
        bays_var.set(",".join(str(x) for x in pre["bay_sizes"]))
        red_var.set("DDR (2)" if int(pre["redundancy"]) == 2 else "SDR (1)")
        fw_tier_var.set(str(pre["firmware_tier"]))
        nbd_var.set(pre.get("nbd_port") is not None)
        iscsi_var.set(pre.get("iscsi_port") is not None)
        pmu_var.set(bool(pre.get("pmu_sim", True)))
        _rebuild_bay_leds(int(MODEL_PROFILES[model_var.get()].get("slot_count", 5)))
        enqueue_log(f"[PRESET] Loaded '{key}': {pre['title']}")

    row_p = ttk.Frame(cfg_card, style="Card.TFrame")
    row_p.pack(fill="x", pady=2)
    ttk.Label(row_p, text="Quick Preset:", style="Card.TLabel", width=14).pack(side="left")
    preset_cb = ttk.Combobox(
        row_p,
        textvariable=preset_var,
        values=list(SCENARIO_PRESETS.keys()),
        state="readonly",
        width=18,
    )
    preset_cb.pack(side="left", fill="x", expand=True)
    preset_cb.bind("<<ComboboxSelected>>", _apply_preset)

    row_m = ttk.Frame(cfg_card, style="Card.TFrame")
    row_m.pack(fill="x", pady=2)
    ttk.Label(row_m, text="Model Profile:", style="Card.TLabel", width=14).pack(side="left")
    model_cb = ttk.Combobox(
        row_m,
        textvariable=model_var,
        values=list(MODEL_PROFILES.keys()),
        state="readonly",
        width=18,
    )
    model_cb.pack(side="left", fill="x", expand=True)
    model_cb.bind(
        "<<ComboboxSelected>>",
        lambda _e: _rebuild_bay_leds(int(MODEL_PROFILES[model_var.get()].get("slot_count", 5))),
    )

    row_b = ttk.Frame(cfg_card, style="Card.TFrame")
    row_b.pack(fill="x", pady=2)
    ttk.Label(row_b, text="Bay Sizes (MiB):", style="Card.TLabel", width=14).pack(side="left")
    ttk.Entry(row_b, textvariable=bays_var, width=18).pack(side="left", fill="x", expand=True)

    row_rf = ttk.Frame(cfg_card, style="Card.TFrame")
    row_rf.pack(fill="x", pady=2)
    ttk.Label(row_rf, text="RAID / FW Tier:", style="Card.TLabel", width=14).pack(side="left")
    ttk.Combobox(row_rf, textvariable=red_var, values=("SDR (1)", "DDR (2)"), state="readonly", width=8).pack(side="left", padx=(0, 4))
    ttk.Combobox(row_rf, textvariable=fw_tier_var, values=FIRMWARE_TIERS, state="readonly", width=12).pack(side="left", fill="x", expand=True)

    mode_var = tk.StringVar(value="obr1")
    ttk.Label(cfg_card, text="Storage Backend:", style="Card.TLabel").pack(anchor="w", pady=(6, 2))
    ttk.Radiobutton(cfg_card, text="OBR1 Virtual Pool (R/W + Live Playground)", variable=mode_var, value="obr1").pack(anchor="w")
    ttk.Radiobutton(cfg_card, text="Legacy BeyondRAID Auto-Detect (Dead Chassis RO!)", variable=mode_var, value="legacy-auto").pack(anchor="w")
    ttk.Radiobutton(cfg_card, text="Legacy BeyondRAID .img Clones (Dead Chassis RO!)", variable=mode_var, value="legacy-files").pack(anchor="w")

    pool_dir_var = tk.StringVar(value=str((Path.home() / "OpenDroboVirtualPool").resolve()))
    row_d = ttk.Frame(cfg_card, style="Card.TFrame")
    row_d.pack(fill="x", pady=(8, 3))
    ttk.Label(row_d, text="OBR1 Pool Dir:", style="Card.TLabel", width=14).pack(side="left")
    ttk.Entry(row_d, textvariable=pool_dir_var, width=20).pack(side="left", fill="x", expand=True, padx=(0, 4))

    def _browse_dir() -> None:
        chosen = filedialog.askdirectory(initialdir=pool_dir_var.get() or str(Path.home()))
        if chosen:
            pool_dir_var.set(chosen)

    ttk.Button(row_d, text="...", width=3, command=_browse_dir).pack(side="left")

    legacy_lbl_var = tk.StringVar(value="No legacy .img files selected")

    def _pick_legacy_imgs() -> None:
        files = filedialog.askopenfilenames(
            title="Select Legacy BeyondRAID .img Disk Clones (Strictly Read-Only)",
            filetypes=[("Disk Images", "*.img *.bin *.raw"), ("All Files", "*.*")],
        )
        if files:
            state["legacy_files"] = list(files)
            mode_var.set("legacy-files")
            legacy_lbl_var.set(f"{len(files)} legacy image(s) selected (RO)")
            enqueue_log(f"Selected {len(files)} legacy BeyondRAID .img file(s) strictly READ-ONLY.")

    row_lg = ttk.Frame(cfg_card, style="Card.TFrame")
    row_lg.pack(fill="x", pady=3)
    ttk.Button(row_lg, text="Pick Legacy .img Clones...", command=_pick_legacy_imgs).pack(side="left")
    ttk.Label(row_lg, textvariable=legacy_lbl_var, style="Card.TLabel").pack(side="left", padx=6)

    nbd_var = tk.BooleanVar(value=False)
    pmu_var = tk.BooleanVar(value=True)
    web_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(cfg_card, text="Enable NBD Block Export (10810 R/W or 10809 RO)", variable=nbd_var).pack(anchor="w", pady=(5, 1))
    ttk.Checkbutton(cfg_card, text="Enable RFC 3720 iSCSI Target (TCP 3260 + SCSI 0x3A/0x35)", variable=iscsi_var).pack(anchor="w", pady=1)
    ttk.Checkbutton(cfg_card, text="Boot Real Tier 1 MSP430 Immortal PMU CPU", variable=pmu_var).pack(anchor="w", pady=1)
    ttk.Checkbutton(cfg_card, text="Auto-Host OpenDrobo Web Dashboard (127.0.0.1:8085)", variable=web_var).pack(anchor="w", pady=1)

    def _save_cfg_dialog() -> None:
        dest = filedialog.asksaveasfilename(title="Save Emulator Config JSON", defaultextension=".json", filetypes=[("JSON", "*.json")])
        if not dest:
            return
        try:
            bs = list(parse_bay_sizes_spec(bays_var.get()))
            cfg_out = {
                "model": model_var.get(),
                "bay_sizes": bs,
                "redundancy": 2 if "2" in red_var.get() else 1,
                "firmware_tier": fw_tier_var.get(),
                "dir": pool_dir_var.get(),
                "nbd_port": 10810 if nbd_var.get() else None,
                "iscsi_port": 3260 if iscsi_var.get() else None,
                "webdav_port": 8089,
                "pmu_sim": bool(pmu_var.get()),
            }
            save_emulator_config(Path(dest), cfg_out)
            enqueue_log(f"[CONFIG] Saved emulator config -> {dest}")
        except Exception as exc:
            messagebox.showerror("Save Config Error", str(exc))

    def _load_cfg_dialog() -> None:
        src = filedialog.askopenfilename(title="Load Emulator Config JSON", filetypes=[("JSON", "*.json"), ("All Files", "*.*")])
        if not src:
            return
        try:
            data = load_emulator_config(Path(src))
            if "model" in data:
                model_var.set(str(data["model"]))
                _rebuild_bay_leds(int(MODEL_PROFILES[model_var.get()].get("slot_count", 5)))
            if "bay_sizes" in data:
                bays_var.set(",".join(str(x) for x in data["bay_sizes"]))
            if "redundancy" in data:
                red_var.set("DDR (2)" if int(data["redundancy"]) == 2 else "SDR (1)")
            if "firmware_tier" in data:
                fw_tier_var.set(str(data["firmware_tier"]))
            if "dir" in data:
                pool_dir_var.set(str(data["dir"]))
            nbd_var.set(data.get("nbd_port") is not None)
            iscsi_var.set(data.get("iscsi_port") is not None)
            if "pmu_sim" in data:
                pmu_var.set(bool(data["pmu_sim"]))
            enqueue_log(f"[CONFIG] Loaded emulator config <- {src}")
        except Exception as exc:
            messagebox.showerror("Load Config Error", str(exc))

    cfg_btn_row = ttk.Frame(cfg_card, style="Card.TFrame")
    cfg_btn_row.pack(fill="x", pady=(4, 2))
    ttk.Button(cfg_btn_row, text="Load JSON Config...", command=_load_cfg_dialog).pack(side="left", fill="x", expand=True, padx=(0, 4))
    ttk.Button(cfg_btn_row, text="Save JSON Config...", command=_save_cfg_dialog).pack(side="left", fill="x", expand=True)

    # Start / Stop Buttons
    btn_row = ttk.Frame(cfg_card, style="Card.TFrame")
    btn_row.pack(fill="x", pady=(10, 4))
    btn_start = ttk.Button(btn_row, text="▶ Start Emulated Drobo", style="Start.TButton")
    btn_stop = ttk.Button(btn_row, text="■ Stop", style="Stop.TButton", state="disabled")
    btn_start.pack(side="left", fill="x", expand=True, padx=(0, 6))
    btn_stop.pack(side="left", fill="x", expand=True)

    def _ensure_web_dashboard_running() -> int:
        if state["web_server"] is not None:
            return int(state["web_port"])
        # Ensure dashboard/web modules are on sys.path (works in source & PyInstaller bundle)
        for p in (
            _REPO_ROOT / "dashboard" / "web",
            _REPO_ROOT / "tools",
            _REPO_ROOT / "tools" / "drobo5n-leds",
            _REPO_ROOT / "dashboard" / "reference" / "tsak",
        ):
            if str(p) not in sys.path:
                sys.path.insert(0, str(p))
        try:
            import opendrobo_web as web_mod  # noqa: E402

            wsrv = web_mod.create_server(bind="127.0.0.1", port=8085)
            port = int(wsrv.server_address[1])
            state["web_server"] = wsrv
            state["web_port"] = port
            threading.Thread(target=wsrv.serve_forever, name="OpenDrobo-Embedded-Web", daemon=True).start()
            enqueue_log(f"[WEB] Hosting embedded OpenDrobo Web Dashboard at http://127.0.0.1:{port}")
            return port
        except OSError:
            # Port 8085 already in use (user already running opendrobo_web.py separately!)
            enqueue_log("[WEB] Port 8085 is already active — reusing existing OpenDrobo Web Dashboard.")
            return 8085
        except Exception as exc:
            enqueue_log(f"[WARN] Could not start embedded Web Dashboard: {exc}")
            return 8085

    def _open_web_dash() -> None:
        port = _ensure_web_dashboard_running()
        url = f"http://127.0.0.1:{port}"
        webbrowser.open(url)
        enqueue_log(f"[WEB] Opened {url} — enter 127.0.0.1 and click Connect!")

    def _open_virtual_share() -> None:
        srv: VirtualDroboServer | None = state["server"]
        if srv is None or not srv.webdav_port:
            messagebox.showinfo("Virtual Share", "Start the Emulated Drobo first to browse its Virtual File Share!")
            return
        url = f"http://127.0.0.1:{srv.webdav_port}/"
        webbrowser.open(url)
        enqueue_log(f"[SHARE] Opened Virtual File Share at {url}")

    open_row = ttk.Frame(cfg_card, style="Card.TFrame")
    open_row.pack(fill="x", pady=(4, 0))
    ttk.Button(open_row, text="Web Dashboard (8085)", command=_open_web_dash).pack(side="left", fill="x", expand=True, padx=(0, 4))
    ttk.Button(open_row, text="Virtual Share (8089)", command=_open_virtual_share).pack(side="left", fill="x", expand=True)

    # RIGHT COLUMN: Live Telemetry + Interactive Playground + Event Log
    right = ttk.Frame(body)
    right.grid(row=0, column=1, sticky="nsew")
    right.rowconfigure(2, weight=1)
    right.columnconfigure(0, weight=1)

    # Telemetry Summary Card
    tel_card = ttk.Frame(right, style="Card.TFrame", padding=12)
    tel_card.grid(row=0, column=0, sticky="ew", pady=(0, 10))
    ttk.Label(tel_card, text="Live Telemetry & Official Drobo Dashboard Status", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

    tel_vars = {
        "model": tk.StringVar(value="Model: —"),
        "cap": tk.StringVar(value="Capacity: —"),
        "pmu": tk.StringVar(value="Tier 1 MSP430 PMU: —"),
        "dash": tk.StringVar(value="Official Dashboard Callbacks: 0 | Connected Clients: 0"),
    }
    for v in tel_vars.values():
        ttk.Label(tel_card, textvariable=v, style="Card.TLabel").pack(anchor="w", pady=1)

    # Interactive Playground Card
    pg_card = ttk.Frame(right, style="Card.TFrame", padding=12)
    pg_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
    ttk.Label(pg_card, text="Interactive OBR1 Playground & Tier 1 PMU Controls", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))

    pg_buttons: list[ttk.Button] = []

    def _run_pg_cmd(cmd: str) -> None:
        srv: VirtualDroboServer | None = state["server"]
        if srv is None:
            messagebox.showinfo("Emulator Stopped", "Start the Emulated Drobo first!")
            return
        out = srv.execute_console_command(cmd)
        enqueue_log(f"> {cmd}\n{out}")

    grid_pg = ttk.Frame(pg_card, style="Card.TFrame")
    grid_pg.pack(fill="x")
    actions = [
        ("Inject 1B Bit-Rot", "inject-bitrot", True),
        ("Scrub & Self-Heal", "scrub", True),
        ("+ Add Bay (4 MiB)", "add-bay 4", True),
        ("Pull Bay 0", "pull-bay 0", True),
        ("Reinsert Bay 0", "reinsert-bay 0", True),
        ("Rebuild Degraded", "rebuild", True),
        ("Switch to DDR (2)", "relayout 2", True),
        ("Switch to SDR (1)", "relayout 1", True),
        ("Query MSP430 ('V')", "pmu V", False),
        ("List Bays / Slots", "listSlots", False),
    ]
    for idx, (label, cmd, is_write) in enumerate(actions):
        b = ttk.Button(grid_pg, text=label, command=lambda c=cmd: _run_pg_cmd(c), state="disabled")
        b.grid(row=idx // 5, column=idx % 5, sticky="ew", padx=3, pady=3)
        grid_pg.columnconfigure(idx % 5, weight=1)
        b._is_write = is_write  # type: ignore[attr-defined]
        pg_buttons.append(b)

    # Interactive VxWorks 6.8 + Tier 4 Armada XP Command Bar
    vx_row = ttk.Frame(pg_card, style="Card.TFrame")
    vx_row.pack(fill="x", pady=(8, 0))
    ttk.Label(vx_row, text="vxworks>", style="Card.TLabel", width=9).pack(side="left")
    vx_cmd_var = tk.StringVar(value="i")
    vx_entry = ttk.Entry(vx_row, textvariable=vx_cmd_var)
    vx_entry.pack(side="left", fill="x", expand=True, padx=(0, 4))

    def _run_vx_entry(_evt: Any = None) -> None:
        cmd = vx_cmd_var.get().strip()
        if cmd:
            _run_pg_cmd(cmd)

    vx_entry.bind("<Return>", _run_vx_entry)
    b_vx_run = ttk.Button(vx_row, text="Run", width=6, command=_run_vx_entry, state="disabled")
    b_vx_run.pack(side="left", padx=(0, 3))
    b_vx_run._is_write = False  # type: ignore[attr-defined]
    pg_buttons.append(b_vx_run)
    for lbl, qcmd in (("Tasks (i)", "i"), ("lkup pmu", "lkup pmu"), ("MMIO LSR", "mmio read 0xF1012214")):
        qb = ttk.Button(vx_row, text=lbl, command=lambda c=qcmd: _run_pg_cmd(c), state="disabled")
        qb.pack(side="left", padx=(0, 3))
        qb._is_write = False  # type: ignore[attr-defined]
        pg_buttons.append(qb)

    # Event Log Card
    log_card = ttk.Frame(right, style="Card.TFrame", padding=12)
    log_card.grid(row=2, column=0, sticky="nsew")
    ttk.Label(log_card, text="Live Protocol, Official Drobo Dashboard & Playground Log", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 6))
    log_box = scrolledtext.ScrolledText(
        log_card,
        bg="#020617",
        fg="#93c5fd",
        insertbackground="#f8fafc",
        font=("Consolas", 9),
        relief="flat",
        height=14,
    )
    log_box.pack(fill="both", expand=True)

    # --- Start / Stop Server Logic ---

    def _stop_emulator() -> None:
        srv = state["server"]
        pool = state["pool"]
        legacy = state["legacy_pack"]
        state["server"] = None
        state["pool"] = None
        state["legacy_pack"] = None
        if srv is not None:
            try:
                srv.stop()
            except Exception as exc:
                enqueue_log(f"[WARN] Stop error: {exc}")
        if pool is not None:
            try:
                pool.close()
            except Exception:
                pass
        if legacy is not None:
            try:
                legacy.close()
            except Exception:
                pass
        btn_start.config(state="normal")
        btn_stop.config(state="disabled")
        for b in pg_buttons:
            b.config(state="disabled")
        status_pill.config(text="STOPPED", bg="#334155")
        enqueue_log("Emulator stopped cleanly.")

    def _start_emulator() -> None:
        if state["server"] is not None:
            return
        btn_start.config(state="disabled")
        status_pill.config(text="STARTING...", bg="#d97706")
        sel_model = model_var.get()
        sel_mode = mode_var.get()
        sel_bays_raw = bays_var.get()
        sel_red = 2 if "2" in red_var.get() else 1
        sel_fw_tier = fw_tier_var.get()
        pdir = Path(pool_dir_var.get())
        use_nbd = nbd_var.get()
        use_iscsi = iscsi_var.get()
        use_pmu = pmu_var.get()
        legacy_files = list(state["legacy_files"])

        def _worker() -> None:
            pool: OpenBeyondRaidPool | None = None
            legacy: BeyondRaidPack | None = None
            try:
                if sel_mode == "legacy-auto":
                    enqueue_log("Scanning physical drives strictly READ-ONLY for Legacy BeyondRAID packs...")
                    rep = scan_live_beyondraid_disks()
                    enqueue_log(format_live_scan_report(rep))
                    if not rep.packs:
                        raise RuntimeError(
                            "No plugged-in Legacy BeyondRAID physical disks found. "
                            "Run as Administrator/sudo or pick .img clones instead."
                        )
                    legacy = BeyondRaidPack(rep.packs[0].all_disk_paths)
                elif sel_mode == "legacy-files":
                    if not legacy_files:
                        raise RuntimeError("No Legacy BeyondRAID .img files selected. Click 'Pick Legacy .img Clones...' first.")
                    enqueue_log(f"Opening {len(legacy_files)} Legacy BeyondRAID disk image(s) strictly READ-ONLY...")
                    legacy = BeyondRaidPack(legacy_files)
                else:
                    bay_sizes = parse_bay_sizes_spec(sel_bays_raw)
                    enqueue_log(f"Preparing OpenBeyondRAID v1 (OBR1) pool in {pdir} (bays={bay_sizes}, red={sel_red}) ...")
                    pool, paths = prepare_virtual_pool(pdir, bay_sizes_mib=bay_sizes, redundancy=sel_red)
                    enqueue_log(f"OBR1 pool ready ({len(paths)} bays, {'DDR' if sel_red == 2 else 'SDR'}).")

                nbd_port = (10809 if legacy is not None else 10810) if use_nbd else None
                iscsi_port = 3260 if use_iscsi else None
                if use_pmu:
                    enqueue_log("Booting Tier 1 TI MSP430 Immortal PMU firmware from 0xFFFE...")

                srv = VirtualDroboServer(
                    pool=pool,
                    legacy_pack=legacy,
                    pool_dir=pdir if pool is not None else None,
                    model_key=sel_model,
                    host="0.0.0.0",
                    notify_port=5000,
                    cmd_port=5001,
                    discovery_port=5002,
                    nbd_port=nbd_port,
                    webdav_port=8089,
                    iscsi_port=iscsi_port,
                    firmware_tier=sel_fw_tier,
                    enable_pmu_sim=use_pmu,
                    log_cb=enqueue_log,
                )
                srv.start()
                state["pool"] = pool
                state["legacy_pack"] = legacy
                state["server"] = srv
                if web_var.get():
                    _ensure_web_dashboard_running()

                def _on_started() -> None:
                    btn_stop.config(state="normal")
                    is_ro = srv.is_legacy_ro
                    status_pill.config(
                        text="RUNNING (LEGACY RO)" if is_ro else f"RUNNING ({srv.profile['model']})",
                        bg="#059669" if is_ro else "#16a34a",
                    )
                    for b in pg_buttons:
                        allow = (not is_ro) or (not getattr(b, "_is_write", False))
                        b.config(state="normal" if allow else "disabled")
                    if not srv.profile.get("official_lan", False):
                        enqueue_log(
                            f"[NOTE] {srv.profile['model']} (hex ID {srv.profile.get('hex_id')}) is a {srv.profile.get('role')}. "
                            "Official Drobo Dashboard 3.5.0's DNASAutoDiscoveryThread ONLY accepts the 8 NAS models over LAN "
                            "(5n, 5n2, b810n, b800fs, fs, profs, 8n, b820n) — use OpenDrobo Web Dashboard (127.0.0.1:8085) "
                            "for USB/TB DAS, iSCSI SAN, and DroboShare profiles!"
                        )
                    else:
                        enqueue_log(
                            f"TIP: {srv.profile['model']} (hex ID {srv.profile.get('hex_id')}) is natively accepted by "
                            "Official Drobo Dashboard 3.5.0 over LAN AND OpenDrobo Web Dashboard (127.0.0.1:8085)!"
                        )

                root.after(0, _on_started)
            except Exception as exc:
                if pool is not None:
                    pool.close()
                if legacy is not None:
                    legacy.close()
                err_txt = str(exc)
                enqueue_log(f"[ERROR] Failed to start: {err_txt}")

                def _on_fail() -> None:
                    btn_start.config(state="normal")
                    status_pill.config(text="ERROR", bg="#dc2626")
                    messagebox.showerror("OpenDrobo Emulator Error", err_txt)

                root.after(0, _on_fail)

        threading.Thread(target=_worker, daemon=True).start()

    btn_start.config(command=_start_emulator)
    btn_stop.config(command=_stop_emulator)

    # --- Periodic UI Refresh (Front-Panel LEDs + Log + Telemetry) ---

    def _tick() -> None:
        while True:
            try:
                line = log_q.get_nowait()
            except queue.Empty:
                break
            log_box.insert("end", line + "\n")
            log_box.see("end")

        srv: VirtualDroboServer | None = state["server"]
        state["blink_phase"] = not state["blink_phase"]

        if srv is not None:
            pg = srv.get_playground_status()
            is_ro = bool(pg.get("read_only"))
            blinking = bool(pg.get("blinking"))
            night = bool(pg.get("night_mode"))
            canvas.itemconfig(panel_model_text, text=f"{srv.profile['model']} ({'LEGACY RO' if is_ro else 'OBR1 LIVE'})")
            canvas.itemconfig(panel_pmu_text, text=f"PMU: {srv.pmu_version} | FCTL3 unlocks={srv.pmu_fctl3_unlocks}")

            # Power LED
            if blinking and state["blink_phase"]:
                pwr_col = "#f59e0b"
            elif night:
                pwr_col = "#064e3b"
            else:
                pwr_col = "#22c55e"
            canvas.itemconfig(power_led_id, fill=pwr_col)

            # Drive Bay LEDs (dynamically sized for 4 / 5 / 8 / 12 bays or DroboShare Sled!)
            slot_count = int(srv.profile.get("slot_count", 5))
            _rebuild_bay_leds(slot_count)
            bays_by_slot = {b["slot"]: b for b in pg.get("bays", [])}
            if slot_count <= 0:
                canvas.itemconfig(bay_leds[0], fill="#f59e0b" if (blinking and state["blink_phase"]) else "#38bdf8")
            else:
                for i in range(len(bay_leds)):
                    b = bays_by_slot.get(i)
                    if blinking and state["blink_phase"]:
                        col = "#f59e0b"
                    elif b is None:
                        col = "#1e293b"
                    elif b["state"] == "pulled":
                        col = "#ef4444"
                    else:
                        col = "#065f46" if night else "#22c55e"
                    canvas.itemconfig(bay_leds[i], fill=col)

            # 10 Blue Capacity LEDs
            total = int(pg.get("usable_capacity") or 0)
            used = int(pg.get("used_capacity") or 0)
            lit = max(1, round((used / total) * 10)) if total > 0 else 0
            for i in range(10):
                if blinking and state["blink_phase"]:
                    bcol = "#38bdf8"
                elif i < lit:
                    bcol = "#1d4ed8" if night else "#38bdf8"
                else:
                    bcol = "#1e293b"
                canvas.itemconfig(blue_leds[i], fill=bcol)

            tel_vars["model"].set(f"Model: {srv.profile['model']}  |  Name: {srv.name}  |  Serial: {srv.serial}")
            red_txt = f"Legacy BeyondRAID RO ({pg.get('layout')})" if is_ro else pg.get("redundancy_name", "")
            tel_vars["cap"].set(
                f"Capacity: {_fmt_bytes(total)} usable / {_fmt_bytes(used)} used  |  {red_txt}"
            )
            tel_vars["pmu"].set(
                f"Tier 1 MSP430 PMU: {srv.pmu_version} (UART S='{srv.pmu_state}', FCTL3 unlocks={srv.pmu_fctl3_unlocks})"
            )
            tel_vars["dash"].set(
                f"Official Dashboard Callbacks: {pg.get('discovery_callbacks_sent', 0)}  |  "
                f"Connected: {pg.get('connected_dashboards', 0)}  |  "
                f"Share: {srv.webdav_port or 'off'}  |  NBD: {pg.get('nbd_port') or 'off'}"
            )
        else:
            sel_prof = MODEL_PROFILES[model_var.get()]
            _rebuild_bay_leds(int(sel_prof.get("slot_count", 5)))
            canvas.itemconfig(panel_model_text, text=f"{sel_prof['model']} (Stopped)")
            canvas.itemconfig(panel_pmu_text, text=f"Arch: {sel_prof.get('arch', 'ArmMarvell')} | PMU: {sel_prof.get('pmu_chip', 'msp430f2252')}")
            canvas.itemconfig(power_led_id, fill="#1e293b")
            for led in bay_leds + blue_leds:
                canvas.itemconfig(led, fill="#1e293b")

        root.after(450, _tick)

    def _on_close() -> None:
        _stop_emulator()
        wsrv = state["web_server"]
        state["web_server"] = None
        if wsrv is not None:
            try:
                wsrv.shutdown()
                wsrv.server_close()
            except Exception:
                pass
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", _on_close)
    enqueue_log("Ready! Pick a Drobo model (5N/5N2 for Official Drobo Dashboard) and click 'Start Emulated Drobo'.")
    root.after(200, _tick)
    root.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    if argv and "--cli" in argv:
        from emulation.virtual_drobo import main as cli_main
        return cli_main([a for a in argv if a != "--cli"])
    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
