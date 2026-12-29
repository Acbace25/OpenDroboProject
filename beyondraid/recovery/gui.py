"""Zero-dependency desktop GUI for OpenDroboProject read-only BeyondRAID data recovery.

Built with Python's built-in `tkinter` + `ttk` (no third-party packages required on Windows,
macOS, or Linux). Supports both Drobo 5N (ext4) and Drobo 5D (NTFS, including `TI0Z-MA`
AlignmentManager and 64 TiB thin volumes), degraded drive simulation (`--drop-ld`),
interactive folder browsing, SHA-256 verification, and background streaming file recovery.

Launch with:
    python -m beyondraid.recovery gui
    python -m beyondraid.recovery.gui
"""

from __future__ import annotations

import queue
import sys
import threading
import time
from pathlib import Path
from typing import Any

# Support both `python -m beyondraid.recovery gui` and direct `python beyondraid/recovery/gui.py`
if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parents[2])
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)
    __package__ = "beyondraid.recovery"

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .cli import _fmt_size, _layout_family_name, _open_volume, _try_open_fs
from .ext4 import Ext4Volume
from .live_disks import scan_live_beyondraid_disks
from .nbd import ReadOnlyNbdServer
from .ntfs import NtfsVolume, parse_partitions
from .pack import BeyondRaidError, BeyondRaidPack
from .webdav_mount import ReadOnlyWebDavServer
from .win_mount import (
    get_webclient_file_size_limit_bytes,
    map_windows_drive,
    normalize_drive_letter,
    unmap_windows_drive,
)

_PLACEHOLDER_TAG = "__placeholder__"


def discover_image_files(folder: Path) -> list[Path]:
    """Recursively find candidate raw disk images (`.img`, `.dd`, `.raw`, `.bin`) in a folder."""
    exts = {".img", ".dd", ".raw", ".bin"}
    found = [p for p in sorted(folder.rglob("*")) if p.is_file() and p.suffix.lower() in exts]
    return found


class RecoveryGuiApp:
    """Read-only BeyondRAID file browser and extractor desktop GUI."""

    def __init__(
        self,
        root: tk.Tk,
        initial_disks: list[str] | None = None,
        *,
        auto_scan_live: bool = False,
    ) -> None:
        self.root = root
        self.root.title("OpenDroboProject — BeyondRAID Read-Only Recovery (Stage 4A)")
        self.root.geometry("1120x740")
        self.root.minsize(860, 560)

        self.disk_paths: list[Path] = []
        self.pack: BeyondRaidPack | None = None
        self.volume: Ext4Volume | NtfsVolume | None = None
        self.fs_kind: str = ""
        self.drop_vars: dict[int, tk.BooleanVar] = {}
        self.tree_paths: dict[str, tuple[str, bool]] = {}  # item_id -> (remote_path, is_dir)
        self._dav_srv: ReadOnlyWebDavServer | None = None
        self._nbd_srv: ReadOnlyNbdServer | None = None
        self._mapped_drive: str = ""

        self._worker_busy = False
        self._cancel_event = threading.Event()
        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()

        self._build_ui()
        if initial_disks:
            self._add_disk_paths([Path(p) for p in initial_disks])
        elif auto_scan_live:
            self.root.after(150, self._on_scan_live_caddy)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(80, self._poll_queue)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        for theme in ("vista", "xpnative", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break

        # Top safety notice banner
        banner = ttk.Frame(self.root, padding=(10, 6))
        banner.pack(fill=tk.X)
        ttk.Label(
            banner,
            text=(
                "STRICTLY READ-ONLY RECOVERY — Always dump original Drobo drives to .img clones first "
                "(tools/dump_drobo_disks.py) and recover only from the .img copies."
            ),
            foreground="#8a4b00",
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT)

        # Disk selection frame
        disk_frame = ttk.LabelFrame(self.root, text="1. Select BeyondRAID Disk Images (.img)", padding=8)
        disk_frame.pack(fill=tk.X, padx=10, pady=(2, 6))

        btn_row = ttk.Frame(disk_frame)
        btn_row.pack(fill=tk.X, pady=(0, 6))
        ttk.Button(btn_row, text="Add Disk Images...", command=self._on_add_files).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_row, text="Add Dump Folder...", command=self._on_add_folder).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(
            btn_row, text="Scan Plugged-In Caddy (Live)", command=self._on_scan_live_caddy
        ).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_row, text="Remove Selected", command=self._on_remove_selected).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btn_row, text="Clear All", command=self._on_clear_disks).pack(side=tk.LEFT, padx=(0, 14))

        self.open_btn = ttk.Button(btn_row, text="Open Disk Pack (Read-Only)", command=self._on_open_pack)
        self.open_btn.pack(side=tk.RIGHT)

        list_wrap = ttk.Frame(disk_frame)
        list_wrap.pack(fill=tk.X)
        self.disk_listbox = tk.Listbox(list_wrap, height=4, selectmode=tk.EXTENDED, font=("Consolas", 9))
        disk_scroll = ttk.Scrollbar(list_wrap, orient=tk.VERTICAL, command=self.disk_listbox.yview)
        self.disk_listbox.configure(yscrollcommand=disk_scroll.set)
        self.disk_listbox.pack(side=tk.LEFT, fill=tk.X, expand=True)
        disk_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # Pack summary & degraded simulation row
        info_frame = ttk.LabelFrame(self.root, text="2. Detected Pack Summary & Degraded Testing", padding=8)
        info_frame.pack(fill=tk.X, padx=10, pady=(0, 6))

        self.summary_var = tk.StringVar(value="No disk pack loaded yet. Add .img files above and click 'Open Disk Pack'.")
        ttk.Label(info_frame, textvariable=self.summary_var, font=("Segoe UI", 9)).pack(anchor=tk.W)

        opt_row = ttk.Frame(info_frame)
        opt_row.pack(fill=tk.X, pady=(4, 2))
        ttk.Label(opt_row, text="LUN:").pack(side=tk.LEFT, padx=(0, 4))
        self.lun_var = tk.IntVar(value=0)
        self.lun_spin = ttk.Spinbox(opt_row, from_=0, to=15, width=4, textvariable=self.lun_var)
        self.lun_spin.pack(side=tk.LEFT, padx=(0, 10))

        ttk.Label(opt_row, text="Partition:").pack(side=tk.LEFT, padx=(0, 4))
        self.part_var = tk.StringVar(value="Auto")
        self.part_combo = ttk.Combobox(opt_row, textvariable=self.part_var, width=22, state="readonly", values=["Auto"])
        self.part_combo.pack(side=tk.LEFT, padx=(0, 12))

        self.tolerate_errors_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt_row, text="Tolerate bad sectors (zero-fill)", variable=self.tolerate_errors_var).pack(side=tk.LEFT, padx=(0, 10))

        self.backup_zt_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opt_row, text="Backup ZoneTable", variable=self.backup_zt_var).pack(side=tk.LEFT, padx=(0, 10))

        self.drop_frame = ttk.Frame(info_frame)
        self.drop_frame.pack(fill=tk.X, pady=(4, 0))

        # File browser frame
        browser_frame = ttk.LabelFrame(self.root, text="3. Browse & Recover Files (ext4 / NTFS / HFS+ / exFAT)", padding=8)
        browser_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 6))

        cols = ("type", "size", "path")
        self.tree = ttk.Treeview(browser_frame, columns=cols, show="tree headings", selectmode="browse")
        self.tree.heading("#0", text="Name", anchor=tk.W)
        self.tree.heading("type", text="Type", anchor=tk.W)
        self.tree.heading("size", text="Size", anchor=tk.E)
        self.tree.heading("path", text="Full Path", anchor=tk.W)
        self.tree.column("#0", width=340, minwidth=180)
        self.tree.column("type", width=70, minwidth=60, stretch=False)
        self.tree.column("size", width=120, minwidth=90, anchor=tk.E, stretch=False)
        self.tree.column("path", width=460, minwidth=160)

        ysb = ttk.Scrollbar(browser_frame, orient=tk.VERTICAL, command=self.tree.yview)
        xsb = ttk.Scrollbar(browser_frame, orient=tk.HORIZONTAL, command=self.tree.xview)
        self.tree.configure(yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        self.tree.bind("<<TreeviewOpen>>", self._on_tree_expand)

        self.tree.grid(row=0, column=0, sticky="nsew")
        ysb.grid(row=0, column=1, sticky="ns")
        xsb.grid(row=1, column=0, sticky="ew")
        browser_frame.rowconfigure(0, weight=1)
        browser_frame.columnconfigure(0, weight=1)

        # Action & progress bar frame
        action_frame = ttk.Frame(self.root, padding=(10, 4, 10, 10))
        action_frame.pack(fill=tk.X)

        self.recover_sel_btn = ttk.Button(
            action_frame, text="Recover Selected to Local Disk...", command=self._on_recover_selected, state=tk.DISABLED
        )
        self.recover_sel_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.recover_all_btn = ttk.Button(
            action_frame, text="Recover Entire Volume...", command=self._on_recover_all, state=tk.DISABLED
        )
        self.recover_all_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.hash_btn = ttk.Button(
            action_frame, text="Verify SHA-256 (Selected)", command=self._on_hash_selected, state=tk.DISABLED
        )
        self.hash_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.mount_btn = ttk.Button(
            action_frame, text="Mount Virtual Drive (4A)", command=self._on_toggle_mount, state=tk.DISABLED
        )
        self.mount_btn.pack(side=tk.LEFT, padx=(0, 6))

        self.cancel_btn = ttk.Button(action_frame, text="Cancel", command=self._on_cancel, state=tk.DISABLED)
        self.cancel_btn.pack(side=tk.LEFT, padx=(0, 12))

        self.progress = ttk.Progressbar(action_frame, mode="determinate", length=220)
        self.progress.pack(side=tk.RIGHT)

        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(action_frame, textvariable=self.status_var, anchor=tk.W).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10)
        )

    # ------------------------------------------------------------------
    # Disk List Management
    # ------------------------------------------------------------------

    @staticmethod
    def _is_raw_device_path(p: Path) -> bool:
        s = str(p)
        return s.startswith("\\\\.\\") or s.startswith("//./") or s.startswith("/dev/")

    def _add_disk_paths(self, paths: list[Path]) -> None:
        existing = {str(p) if self._is_raw_device_path(p) else str(p.resolve()) for p in self.disk_paths}
        added = 0
        for p in paths:
            is_raw = self._is_raw_device_path(p)
            key = str(p) if is_raw else str(p.resolve())
            if key not in existing and (is_raw or p.is_file()):
                self.disk_paths.append(p)
                self.disk_listbox.insert(tk.END, str(p))
                existing.add(key)
                added += 1
        if added:
            self.status_var.set(f"Added {added} disk source(s) ({len(self.disk_paths)} total).")

    def _on_scan_live_caddy(self) -> None:
        if self._worker_busy:
            return
        self.status_var.set("Scanning plugged-in USB/SATA caddy drives (read-only)...")
        self.root.update_idletasks()
        report = scan_live_beyondraid_disks()
        if not report.packs:
            msg = "No live BeyondRAID physical drives were detected."
            if report.permission_errors:
                msg += (
                    "\n\nPermission denied on some drives — run OpenDrobo Recovery as Administrator "
                    "(Windows) or with sudo (Linux) to scan live plugged-in caddies."
                )
            messagebox.showinfo("Live Caddy Scan", msg)
            self.status_var.set("Live caddy scan: 0 BeyondRAID packs detected.")
            return
        pack0 = report.packs[0]
        self._add_disk_paths([Path(p) for p in pack0.all_disk_paths])
        miss_note = f"\nMissing LD(s): {pack0.missing_lds} (degraded reconstruction will activate!)" if pack0.missing_lds else ""
        messagebox.showinfo(
            "Live BeyondRAID Pack Detected (Read-Only)",
            f"Detected {len(pack0.disks)} live drive(s) for {pack0.model!r}\n"
            f"Pack UUID: {pack0.pack_uuid.hex()}{miss_note}\n\n"
            "Click 'Open Disk Pack (Read-Only)' to browse or mount them safely.\n"
            "(Tip: For failing drives, clone them to .img files first via tools/dump_drobo_disks.py.)",
        )
        self.status_var.set(f"Loaded {len(pack0.disks)} live drive(s) from {pack0.model!r}.")

    def _on_add_files(self) -> None:
        files = filedialog.askopenfilenames(
            title="Select BeyondRAID Disk Images",
            filetypes=[("Disk Images", "*.img *.dd *.raw *.bin"), ("All Files", "*.*")],
        )
        if files:
            self._add_disk_paths([Path(f) for f in files])

    def _on_add_folder(self) -> None:
        folder = filedialog.askdirectory(title="Select Folder Containing Drobo Disk Images")
        if not folder:
            return
        found = discover_image_files(Path(folder))
        if not found:
            messagebox.showinfo("No Disk Images Found", f"No .img / .dd / .raw / .bin files found in:\n{folder}")
            return
        self._add_disk_paths(found)

    def _on_remove_selected(self) -> None:
        idxs = list(self.disk_listbox.curselection())
        for idx in reversed(idxs):
            self.disk_listbox.delete(idx)
            del self.disk_paths[idx]

    def _on_clear_disks(self) -> None:
        if self._worker_busy:
            return
        self._close_pack()
        self.disk_paths.clear()
        self.disk_listbox.delete(0, tk.END)
        self.summary_var.set("No disk pack loaded yet. Add .img files above and click 'Open Disk Pack'.")
        self._clear_tree()
        self.status_var.set("Cleared.")

    # ------------------------------------------------------------------
    # Pack Opening & Tree Population
    # ------------------------------------------------------------------

    def _stop_virtual_mount(self) -> None:
        if self._mapped_drive:
            try:
                unmap_windows_drive(self._mapped_drive)
            except Exception:
                pass
            self._mapped_drive = ""
        if self._dav_srv is not None:
            try:
                self._dav_srv.stop()
            except Exception:
                pass
            self._dav_srv = None
        if self._nbd_srv is not None:
            try:
                self._nbd_srv.stop()
            except Exception:
                pass
            self._nbd_srv = None
        if hasattr(self, "mount_btn"):
            self.mount_btn.configure(text="Mount Virtual Drive (4A)")

    def _on_toggle_mount(self) -> None:
        import platform

        if self._dav_srv is not None or self._nbd_srv is not None:
            self._stop_virtual_mount()
            self.status_var.set("Read-only Virtual Drive stopped and unmounted.")
            return
        if self.pack is None or self.volume is None:
            return
        try:
            selected_lun = int(self.lun_var.get()) if hasattr(self, "lun_var") else 0
            label = self.volume.volume_label or f"{self.pack.model}-{self.fs_kind}"
            self._dav_srv = ReadOnlyWebDavServer(self.volume, host="127.0.0.1", port=8089, volume_label=label)
            dav_port = self._dav_srv.start()
            self._nbd_srv = ReadOnlyNbdServer(
                self.pack, host="127.0.0.1", port=10809, lun_index=selected_lun, export_name="drobo"
            )
            nbd_port = self._nbd_srv.start()
        except Exception as exc:
            self._stop_virtual_mount()
            messagebox.showerror("Virtual Mount Failed", str(exc))
            return

        url = f"http://127.0.0.1:{dav_port}/"
        win_note = ""
        if platform.system() == "Windows":
            drv_in = simpledialog.askstring(
                "Mount Read-Only Drive Letter",
                "Enter Windows drive letter to map in File Explorer (leave blank to skip drive letter):",
                initialvalue="R:",
                parent=self.root,
            )
            if drv_in:
                try:
                    drv = normalize_drive_letter(drv_in)
                    ok, err = map_windows_drive(drv, url)
                    if ok:
                        self._mapped_drive = drv
                        win_note = f"   [OK] Mounted {drv}\\ directly in Windows File Explorer!\n"
                        lim = get_webclient_file_size_limit_bytes()
                        if lim is not None and lim <= 100 * 1024 * 1024:
                            win_note += (
                                f"   (Note: Windows WebClient limit is {lim // (1024*1024)} MB — for larger files, "
                                "use 'Recover Selected' in this GUI!)\n"
                            )
                    else:
                        win_note = f"   [Note] Could not auto-map {drv} ({err}). Open {url} in browser instead.\n"
                except ValueError as exc:
                    win_note = f"   [Note] {exc}\n"

        self.mount_btn.configure(text="Stop Virtual Drive (4A)")
        drv_banner = f"{self._mapped_drive}\\ + " if self._mapped_drive else ""
        self.status_var.set(f"Read-Only Virtual Drive LIVE: {drv_banner}WebDAV {url} | NBD 127.0.0.1:{nbd_port}")
        messagebox.showinfo(
            "Stage 4A — Read-Only Virtual Drive Active",
            f"Your BeyondRAID {self.fs_kind} pack is now served STRICTLY READ-ONLY!\n\n"
            f"1) Zero-Driver Virtual Drive (Windows / macOS / Browser):\n"
            f"{win_note}"
            f"   URL: {url}\n"
            f"   macOS Finder:  Cmd+K -> {url}\n\n"
            f"2) Raw Read-Only NBD Block Device (127.0.0.1:{nbd_port}):\n"
            f"   Linux:   sudo nbd-client 127.0.0.1 {nbd_port} /dev/nbd0 -r -N drobo\n"
            f"   Windows: wnbd-client map OpenDrobo 127.0.0.1 --port {nbd_port} --read-only\n\n"
            "Click 'Stop Virtual Drive (4A)' (or close this window) to unmount cleanly.",
        )

    def _close_pack(self) -> None:
        self._stop_virtual_mount()
        if self.pack is not None:
            try:
                self.pack.close()
            except Exception:
                pass
            self.pack = None
        self.volume = None
        self.fs_kind = ""
        self._set_action_state(loaded=False)

    def _set_action_state(self, *, loaded: bool, busy: bool = False) -> None:
        self._worker_busy = busy
        st = tk.NORMAL if (loaded and not busy) else tk.DISABLED
        self.recover_sel_btn.configure(state=st)
        self.recover_all_btn.configure(state=st)
        self.hash_btn.configure(state=st)
        self.mount_btn.configure(state=st)
        self.open_btn.configure(state=tk.DISABLED if busy else tk.NORMAL)
        self.cancel_btn.configure(state=tk.NORMAL if busy else tk.DISABLED)

    def _clear_tree(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.tree_paths.clear()

    def _on_open_pack(self, *, preserve_drops: bool = False) -> None:
        if self._worker_busy:
            return
        if not self.disk_paths:
            messagebox.showwarning("No Disks Selected", "Add one or more BeyondRAID .img files first.")
            return

        drop_lds = [ld for ld, var in self.drop_vars.items() if var.get()] if preserve_drops else []
        selected_lun = int(self.lun_var.get()) if hasattr(self, "lun_var") else 0
        tolerate_err = bool(self.tolerate_errors_var.get()) if hasattr(self, "tolerate_errors_var") else False
        use_bkp_zt = bool(self.backup_zt_var.get()) if hasattr(self, "backup_zt_var") else False
        part_choice = self.part_var.get() if hasattr(self, "part_var") else "Auto"
        self._close_pack()
        self._clear_tree()
        self.status_var.set(f"Opening BeyondRAID disk pack (LUN {selected_lun}, read-only)...")
        self.root.update_idletasks()

        try:
            pack = BeyondRaidPack(
                self.disk_paths,
                drop_lds=drop_lds,
                tolerate_read_errors=tolerate_err,
                use_backup_zone_table=use_bkp_zt,
            )
            parts = parse_partitions(pack, lun_index=selected_lun)
            part_labels = ["Auto"] + [
                f"Part {p.index}: {p.scheme} ({_fmt_size(p.size_bytes)}) {p.name}".strip()
                for p in parts
            ]
            if hasattr(self, "part_combo"):
                self.part_combo.configure(values=part_labels)
                if part_choice not in part_labels:
                    part_choice = "Auto"
                    self.part_var.set("Auto")
            opened_kind = ""
            vol: Any = None
            forced_part: int | None = None
            if part_choice.startswith("Part "):
                try:
                    forced_part = int(part_choice.split(":", 1)[0].split()[1])
                except ValueError:
                    forced_part = None
            if forced_part is not None:
                p_sel = next((p for p in parts if p.index == forced_part), None)
                if p_sel is not None:
                    res = _try_open_fs(pack, p_sel.start_byte, selected_lun)
                    if res is not None:
                        opened_kind, vol = res
            if vol is None:
                for p in parts:
                    res = _try_open_fs(pack, p.start_byte, selected_lun)
                    if res is not None:
                        opened_kind, vol = res
                        break
            if vol is None:
                vol = _open_volume(pack, selected_lun, forced_part)
                opened_kind = getattr(vol, "fs_type", "NTFS" if isinstance(vol, NtfsVolume) else "ext4")
        except Exception as exc:
            messagebox.showerror("Failed to Open Disk Pack", str(exc))
            self.status_var.set(f"Error: {exc}")
            return

        self.pack = pack
        self.volume = vol
        self.fs_kind = opened_kind

        # Build pack summary banner
        first_dis = next(iter(pack.disks.values())).dis
        fam = _layout_family_name(first_dis.global_meta_major)
        layout = f"{first_dis.global_meta_major}/{first_dis.global_meta_minor} ({fam})"
        active_zones = sum(1 for z in pack.zone_table.entries.values() if z.has_regions)
        drop_note = f" | SIMULATED FAILED LDs: {drop_lds}" if drop_lds else ""
        am_note = " | TI0Z-MA Aligned" if pack.alignment_tables.get(selected_lun) else ""
        self.summary_var.set(
            f"Model: {pack.model} | LUN {selected_lun} | Layout: {layout} | UUID: {pack.pack_uuid.hex()} | "
            f"Zones: {active_zones} | FS: {opened_kind} ({vol.volume_label or 'unlabeled'}, bs={vol.block_size})"
            f"{am_note}{drop_note}"
        )

        # Rebuild simulated-failure checkboxes (unless preserving existing drop checkboxes)
        if not preserve_drops:
            for child in self.drop_frame.winfo_children():
                child.destroy()
            self.drop_vars.clear()
            ttk.Label(self.drop_frame, text="Simulate Failed Drive:").pack(side=tk.LEFT, padx=(0, 8))
            for ld in sorted(pack.disks):
                d = pack.disks[ld]
                var = tk.BooleanVar(value=False)
                self.drop_vars[ld] = var
                cb = ttk.Checkbutton(
                    self.drop_frame,
                    text=f"Drop LD #{ld} ({_fmt_size(d.size_bytes)})",
                    variable=var,
                    command=lambda: self._on_open_pack(preserve_drops=True),
                )
                cb.pack(side=tk.LEFT, padx=(0, 10))

        # Populate root node "/"
        root_id = self.tree.insert("", tk.END, text="/", values=("DIR", "", "/"), open=True)
        self.tree_paths[root_id] = ("/", True)
        self._populate_dir_node(root_id, "/")
        self._set_action_state(loaded=True)
        self.status_var.set(f"Loaded {pack.model} ({opened_kind}) read-only. Select any file or folder to recover.")

    def _populate_dir_node(self, node_id: str, dir_path: str) -> None:
        if self.volume is None:
            return
        # Remove placeholder children
        for child in self.tree.get_children(node_id):
            self.tree.delete(child)
        try:
            ino = self.volume.resolve_path(dir_path)
            entries = sorted(self.volume.read_dir(ino.ino), key=lambda e: e.name.lower())
        except Exception as exc:
            messagebox.showerror("Read Error", f"Could not list {dir_path}:\n{exc}")
            return

        # Sort directories first, then files
        rows = []
        for ent in entries:
            try:
                c = self.volume.read_inode(ent.ino)
            except Exception:
                continue
            rows.append((0 if c.is_dir else 1, ent.name.lower(), ent.name, c))
        rows.sort(key=lambda r: (r[0], r[1]))

        base = dir_path.rstrip("/")
        for _, _, name, c in rows:
            full_path = f"{base}/{name}" if base else f"/{name}"
            kind = "DIR" if c.is_dir else ("LINK" if c.is_symlink else "FILE")
            sz_str = "" if c.is_dir else _fmt_size(c.size)
            cid = self.tree.insert(node_id, tk.END, text=name, values=(kind, sz_str, full_path))
            self.tree_paths[cid] = (full_path, c.is_dir)
            if c.is_dir:
                self.tree.insert(cid, tk.END, text="Loading...", tags=(_PLACEHOLDER_TAG,))

    def _on_tree_expand(self, _event: Any) -> None:
        node_id = self.tree.focus()
        if not node_id or node_id not in self.tree_paths:
            return
        children = self.tree.get_children(node_id)
        if len(children) == 1 and _PLACEHOLDER_TAG in self.tree.item(children[0], "tags"):
            path, is_dir = self.tree_paths[node_id]
            if is_dir:
                self._populate_dir_node(node_id, path)

    # ------------------------------------------------------------------
    # Background Recovery & SHA-256 Workers
    # ------------------------------------------------------------------

    def _selected_remote_path(self) -> str | None:
        sel = self.tree.selection()
        if not sel:
            return None
        info = self.tree_paths.get(sel[0])
        return info[0] if info else None

    def _on_recover_selected(self) -> None:
        remote = self._selected_remote_path()
        if remote is None:
            messagebox.showinfo("Nothing Selected", "Click a file or folder in the tree first.")
            return
        self._start_recovery(remote)

    def _on_recover_all(self) -> None:
        self._start_recovery("/")

    def _start_recovery(self, remote_path: str) -> None:
        if self.volume is None or self._worker_busy:
            return
        dest = filedialog.askdirectory(title=f"Choose Local Destination Folder for {remote_path}")
        if not dest:
            return

        dest_path = Path(dest)
        self._cancel_event.clear()
        self._set_action_state(loaded=True, busy=True)
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.status_var.set(f"Recovering {remote_path} -> {dest_path} ...")

        vol = self.volume

        def _worker() -> None:
            t0 = time.perf_counter()
            files_done = 0
            bytes_done = 0
            try:
                target = vol.resolve_path(remote_path)
                if target.is_file:
                    dest_path.mkdir(parents=True, exist_ok=True)
                    out_f = dest_path / Path(remote_path).name
                    written = 0
                    with out_f.open("wb") as f:
                        for chunk in vol.iter_file_chunks(target):
                            if self._cancel_event.is_set():
                                raise RuntimeError("Cancelled by user.")
                            f.write(chunk)
                            written += len(chunk)
                            bytes_done += len(chunk)
                            pct = (100.0 * written / target.size) if target.size else 100.0
                            self._ui_queue.put(("progress", (pct, f"Recovering {remote_path} ({pct:.1f}%)")))
                    files_done = 1
                elif target.is_dir:
                    base_prefix = remote_path.rstrip("/")
                    for cur_path, ino in vol.walk(remote_path):
                        if self._cancel_event.is_set():
                            raise RuntimeError("Cancelled by user.")
                        rel = cur_path[len(base_prefix) :].lstrip("/")
                        out_p = dest_path / Path(*rel.split("/")) if rel else dest_path
                        if ino.is_dir:
                            out_p.mkdir(parents=True, exist_ok=True)
                        elif ino.is_file:
                            out_p.parent.mkdir(parents=True, exist_ok=True)
                            written = 0
                            with out_p.open("wb") as f:
                                for chunk in vol.iter_file_chunks(ino):
                                    if self._cancel_event.is_set():
                                        raise RuntimeError("Cancelled by user.")
                                    f.write(chunk)
                                    written += len(chunk)
                                    bytes_done += len(chunk)
                                    if ino.size >= 4 * 1024 * 1024:
                                        pct = 100.0 * written / ino.size
                                        self._ui_queue.put(("progress", (pct, f"Recovering {cur_path} ({pct:.1f}%)")))
                            files_done += 1
                            self._ui_queue.put(("status", f"Recovered {files_done} file(s): {cur_path}"))
                dt = time.perf_counter() - t0
                rate = (bytes_done / 1048576) / dt if dt > 0 else 0.0
                self._ui_queue.put(
                    (
                        "done",
                        f"Recovered {files_done} file(s) ({_fmt_size(bytes_done)}) in {dt:.1f}s ({rate:.1f} MiB/s) -> {dest_path}",
                    )
                )
            except Exception as exc:
                self._ui_queue.put(("error", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_hash_selected(self) -> None:
        remote = self._selected_remote_path()
        if remote is None or self.volume is None or self._worker_busy:
            return
        self._cancel_event.clear()
        self._set_action_state(loaded=True, busy=True)
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        self.status_var.set(f"Computing SHA-256 of {remote} ...")
        vol = self.volume

        def _worker() -> None:
            try:
                ino = vol.resolve_path(remote)
                if not ino.is_file:
                    raise BeyondRaidError("Select a single file to compute its SHA-256 hash.")
                digest = vol.sha256_file(ino)
                self._ui_queue.put(("hash_done", (remote, ino.size, digest)))
            except Exception as exc:
                self._ui_queue.put(("error", str(exc)))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_cancel(self) -> None:
        self._cancel_event.set()
        self.status_var.set("Cancelling...")

    def _poll_queue(self) -> None:
        try:
            while True:
                kind, payload = self._ui_queue.get_nowait()
                if kind == "status":
                    self.status_var.set(payload)
                elif kind == "progress":
                    pct, msg = payload
                    self.progress.stop()
                    self.progress.configure(mode="determinate", value=pct)
                    self.status_var.set(msg)
                elif kind == "done":
                    self.progress.stop()
                    self.progress.configure(mode="determinate", value=100)
                    self._set_action_state(loaded=True, busy=False)
                    self.status_var.set(payload)
                    messagebox.showinfo("Recovery Complete", payload)
                elif kind == "hash_done":
                    remote, sz, digest = payload
                    self.progress.stop()
                    self.progress.configure(mode="determinate", value=100)
                    self._set_action_state(loaded=True, busy=False)
                    self.status_var.set(f"SHA-256 {remote}: {digest}")
                    messagebox.showinfo("SHA-256 Verified", f"File: {remote}\nSize: {sz:,} bytes\nSHA-256:\n{digest}")
                elif kind == "error":
                    self.progress.stop()
                    self.progress.configure(mode="determinate", value=0)
                    self._set_action_state(loaded=self.volume is not None, busy=False)
                    self.status_var.set(f"Stopped: {payload}")
                    messagebox.showerror("Recovery Stopped", payload)
        except queue.Empty:
            pass
        self.root.after(80, self._poll_queue)

    def _on_close(self) -> None:
        self._cancel_event.set()
        self._close_pack()
        self.root.destroy()


def launch_gui(initial_disks: list[str] | None = None, *, auto_scan_live: bool = False) -> int:
    """Launch the desktop Tkinter recovery GUI."""
    root = tk.Tk()
    RecoveryGuiApp(root, initial_disks=initial_disks, auto_scan_live=auto_scan_live)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raw_args = sys.argv[1:]
    scan_live = "--live-disks" in raw_args
    disks = [a for a in raw_args if a != "--live-disks"]
    raise SystemExit(launch_gui(disks, auto_scan_live=scan_live))
