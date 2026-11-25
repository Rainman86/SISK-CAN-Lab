"""SISK CAN Laboratory v2.3 - desktop GUI for two XIAO ESP32-C3 nodes.

Run: python can_gui.py
Demo without hardware: python can_gui.py --demo
Dependency for physical COM ports: pip install pyserial
"""

from __future__ import annotations

import argparse
import csv
import queue
import random
import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from protocol import can_start, decode_line, make_send_command, parse_filter_id, parse_id, parse_payload, ready_mask_to_bools, race_summary


BG = "#101928"
PANEL = "#192638"
PANEL_LIGHT = "#223249"
TEXT = "#e9f1ff"
MUTED = "#a1b2c9"
ACCENT = "#55a7ff"
GREEN = "#39d19a"
RED = "#ff6e79"
YELLOW = "#ffcb72"


class SerialLink:
    """Background reader; all UI updates happen on the Tk main thread."""

    def __init__(self, port: str, incoming: queue.Queue):
        try:
            import serial  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError("Brakuje pyserial. Wykonaj w CMD: py -m pip install pyserial") from exc
        self.incoming = incoming
        self.stop_event = threading.Event()
        self.serial = serial.Serial(port=port, baudrate=115200, timeout=0.2, write_timeout=1)
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._reader, name="SISK-serial", daemon=True)
        self.thread.start()

    def _reader(self):
        while not self.stop_event.is_set():
            try:
                raw = self.serial.readline()
                if not raw:
                    continue
                item = decode_line(raw)
                if item:
                    self.incoming.put(item)
                else:
                    self.incoming.put({"type": "event", "message": "Niepoprawna linia USB (pominięta)"})
            except Exception as exc:
                if not self.stop_event.is_set():
                    self.incoming.put({"type": "disconnect", "message": str(exc)})
                return

    def send(self, text: str):
        with self.lock:
            self.serial.write((text + "\n").encode("ascii"))

    def close(self):
        self.stop_event.set()
        if self.serial.is_open:
            self.serial.close()


class DemoLink:
    """Clearly marked deterministic UI simulation; no physical CAN operations."""

    def __init__(self, root: tk.Tk, incoming: queue.Queue):
        self.root, self.incoming = root, incoming
        self.node, self.can_id, self.mode, self.rate = 1, 0x100, "normal", 250000
        self.ready = False
        self.others_ready = [False, False]
        self.ids = [0x100, 0x200]
        self.arb_count = 0
        self.round_no = 0
        self.race_active = False
        self._alive = True
        self.root.after(550, self._seed_peers)
        self.root.after(1200, self._simulate_traffic)

    def _seed_peers(self):
        if not self._alive:
            return
        self.others_ready = [False, True]
        self.send("STATUS")

    def _emit(self, data: dict):
        if self._alive:
            self.incoming.put(data)

    def _status(self):
        self.others_ready[self.node - 1] = self.ready
        self.ids[self.node - 1] = self.can_id
        mask = sum(1 << i for i, val in enumerate(self.others_ready) if val)
        self._emit({
            "type": "status", "node": self.node, "id": self.can_id,
            "bitrate": self.rate, "mode": self.mode, "state": "RUNNING",
            "ready": self.ready, "ready_mask": mask, "ids": list(self.ids), "race_active": self.race_active,
            "arb_lost": self.arb_count, "tec": 0, "rec": 0, "bus_error": 0,
            "tx_failed": 0, "rx_missed": 0, "tx_pending": 0, "rx_pending": 0,
            "tx_queued": 12, "tx_reject": 0, "rx_total": 160,
        })

    def _simulate_traffic(self):
        if not self._alive:
            return
        for node, can_id in enumerate(self.ids, 1):
            if random.random() < 0.75:
                self._emit({"type": "frame", "id": can_id, "dlc": 4, "ext": False,
                            "rtr": False, "data": f"C3 {node:02X} 00 2A",
                            "ts_ms": int(time.monotonic() * 1000) % 10_000_000})
        self.root.after(550, self._simulate_traffic)

    def send(self, text: str):
        parts = text.strip().upper().split()
        if not parts:
            return
        cmd = parts[0]
        if cmd == "HELLO":
            self._emit({"type": "hello", "version": "DEMO", "node": self.node, "id": self.can_id})
        elif cmd == "NODE" and len(parts) == 2:
            self.node = int(parts[1]); self.can_id = [0x100, 0x200][self.node - 1]
            self.ready = False
        elif cmd == "ID" and len(parts) == 2:
            self.can_id = int(parts[1], 16); self.ready = False
        elif cmd == "READY" and len(parts) == 2:
            self.ready = parts[1] == "ON"
        elif cmd == "BITRATE" and len(parts) == 2:
            self.rate = int(parts[1]) * 1000; self.ready = False
        elif cmd == "MODE" and len(parts) == 2:
            self.mode = parts[1].lower(); self.ready = False
        elif cmd == "START":
            mask = sum(1 << i for i, val in enumerate(self.others_ready) if val)
            if self.race_active or not can_start(mask, self.ids, self.mode, self.node):
                self._emit({"type": "error", "message": "DEMO: START na ECU 1; oba ECU READY z różnymi ID"})
                return
            self.round_no += 1
            self.race_active = True
            self._emit({"type": "race_start", "round": self.round_no, "coordinator": self.node})
            self.root.after(550, self._demo_results)
        elif cmd in {"SEND", "PERIOD", "BURST", "MONITOR", "RECOVER"}:
            self._emit({"type": "event", "message": "DEMO: " + text})
        self._status()

    def _demo_results(self):
        if not self._alive:
            return
        if not self.race_active:
            return
        winner = min((self.ids[i], i + 1) for i in range(2))[1]
        for n in range(1, 3):
            lost = 24 if n != winner else 0
            self._emit({"type": "race_result", "round": self.round_no,
                        "node": n, "id": self.ids[n - 1], "arb_lost_delta": lost,
                        "tx_failed_delta": 0, "competitor": True,
                        "queued": True, "complete": True, "clean": True,
                        "peer_rx": 24, "expected": 24})
        self.arb_count += 24 if self.node != winner else 0
        self.race_active = False
        self._status()

    def close(self):
        self._alive = False


class SiskApp:
    def __init__(self, root: tk.Tk, demo: bool = False):
        self.root = root
        root.title("SISK CAN Laboratory v2.3 TEST | AGH EiT")
        root.geometry("1120x790")
        root.minsize(920, 650)
        root.configure(bg=BG)
        self.events: queue.Queue = queue.Queue()
        self.link = None
        self.demo_requested = demo
        self.status: dict = {}
        self._device_config: dict = {}
        self.messages = deque(maxlen=3000)
        self.current_round = None
        self.race_results = {}
        self.race_generation = 0
        self.filter_id = None
        self.paused = False
        self._last_poll = time.monotonic()
        self._make_styles()
        self._build()
        self._refresh_ports()
        self.root.after(80, self._process_events)
        self.root.after(900, self._poll_status)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if demo:
            self.port_combo.set("DEMO (bez sprzętu)")
            root.after(250, self._connect)

    def _make_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 21, "bold"))
        style.configure("Status.TLabel", background=PANEL, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("TButton", background=PANEL_LIGHT, foreground=TEXT, padding=(12, 8), borderwidth=0)
        style.map("TButton", background=[("active", "#304965"), ("disabled", "#253248")],
                  foreground=[("disabled", "#73869b")])
        style.configure("Primary.TButton", background="#176dd5", foreground="white", font=("Segoe UI", 10, "bold"))
        style.map("Primary.TButton", background=[("active", "#358cff"), ("disabled", "#253248")])
        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL_LIGHT, foreground=MUTED, padding=(15, 9))
        style.map("TNotebook.Tab", background=[("selected", "#2b4665")], foreground=[("selected", "white")])
        style.configure("Treeview", background=PANEL, foreground=TEXT, fieldbackground=PANEL,
                        rowheight=28, borderwidth=0, font=("Consolas", 10))
        style.configure("Treeview.Heading", background="#2b3f58", foreground=TEXT, padding=7,
                        font=("Segoe UI", 9, "bold"))
        style.map("Treeview", background=[("selected", "#2e5b88")])
        style.configure("TEntry", fieldbackground="#edf2f9", foreground="#142238")
        style.configure("TCombobox", fieldbackground="#edf2f9", foreground="#142238")

    def _build(self):
        header = ttk.Frame(self.root)
        header.pack(fill="x", padx=20, pady=(16, 10))
        ttk.Label(header, text="SISK  CAN LABORATORY", style="Title.TLabel").pack(side="left")
        self.banner = tk.Label(header, text="  ROZŁĄCZONO  ", bg="#5f2932", fg="white",
                               font=("Segoe UI", 10, "bold"), padx=13, pady=6)
        self.banner.pack(side="right")

        bar = ttk.Frame(self.root)
        bar.pack(fill="x", padx=20, pady=(0, 10))
        ttk.Label(bar, text="Port USB:").pack(side="left")
        self.port_combo = ttk.Combobox(bar, width=27, state="normal")
        self.port_combo.pack(side="left", padx=7)
        ttk.Button(bar, text="Odśwież", command=self._refresh_ports).pack(side="left", padx=3)
        self.port_warning = ttk.Label(bar, text="", style="Muted.TLabel")
        self.port_warning.pack(side="left", padx=(5, 0))
        self.connect_button = ttk.Button(bar, text="Połącz", command=self._connect, style="Primary.TButton")
        self.connect_button.pack(side="left", padx=6)
        self.overview_label = ttk.Label(bar, text="ECU —  |  ID —  |  CAN —", style="Muted.TLabel")
        self.overview_label.pack(side="right")

        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill="both", expand=True, padx=20, pady=(0, 8))
        self._tab_monitor()
        self._tab_transmission()
        self._tab_arbitration()
        self._tab_diagnostics()

        log_area = ttk.Frame(self.root)
        log_area.pack(fill="x", padx=20, pady=(0, 13))
        ttk.Label(log_area, text="Zdarzenia i komunikaty", style="Muted.TLabel").pack(anchor="w")
        self.log = tk.Text(log_area, height=5, bg=PANEL, fg=MUTED, insertbackground=TEXT,
                           relief="flat", highlightthickness=0, font=("Consolas", 9), padx=12, pady=9)
        self.log.pack(fill="x", pady=(5, 0))
        self.log.configure(state="disabled")

    def _frame(self):
        frame = ttk.Frame(self.tabs)
        frame.configure(padding=12)
        return frame

    def _tab_monitor(self):
        tab = self._frame()
        self.tabs.add(tab, text="  Monitor CAN  ")
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 10))
        self.monitor_btn = ttk.Button(top, text="Wyłącz monitor", command=self._toggle_monitor)
        self.monitor_btn.pack(side="left")
        self.pause_btn = ttk.Button(top, text="Pauza", command=self._toggle_pause)
        self.pause_btn.pack(side="left", padx=6)
        ttk.Label(top, text="Filtr ID (HEX):").pack(side="left", padx=(18, 4))
        self.filter_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.filter_var, width=11).pack(side="left")
        ttk.Button(top, text="Zastosuj", command=self._set_filter).pack(side="left", padx=5)
        ttk.Button(top, text="Eksport CSV", command=self._export_csv).pack(side="right")

        cols = ("time", "id", "format", "dlc", "data")
        self.monitor_table = ttk.Treeview(tab, columns=cols, show="headings")
        for key, name, width in [("time", "Czas [ms]", 130), ("id", "CAN ID", 115),
                                 ("format", "Format", 80), ("dlc", "DLC", 60), ("data", "Dane [HEX]", 390)]:
            self.monitor_table.heading(key, text=name)
            self.monitor_table.column(key, width=width, minwidth=60, anchor="w")
        self.monitor_table.pack(fill="both", expand=True)
        self.monitor_table.tag_configure("even", background=PANEL)
        self.monitor_table.tag_configure("odd", background="#1e2e43")
        self.frame_count_label = ttk.Label(tab, text="0 ramek | filtrowanie tylko wyświetlania", style="Muted.TLabel")
        self.frame_count_label.pack(anchor="w", pady=(9, 0))

    def _tab_transmission(self):
        tab = self._frame()
        self.tabs.add(tab, text="  Nadawanie  ")
        ttk.Label(tab, text="Pojedyncza ramka CAN", font=("Segoe UI", 14, "bold")).pack(anchor="w", pady=(0, 12))
        row = ttk.Frame(tab)
        row.pack(fill="x")
        ttk.Label(row, text="ID (HEX)").grid(row=0, column=0, sticky="w", padx=(0, 10))
        ttk.Label(row, text="Dane [HEX, maks. 8 bajtów]").grid(row=0, column=1, sticky="w")
        self.manual_id_var = tk.StringVar(value="123")
        self.manual_payload_var = tk.StringVar(value="01 02 03 04")
        ttk.Entry(row, textvariable=self.manual_id_var, width=14).grid(row=1, column=0, sticky="w", padx=(0, 10), pady=6)
        ttk.Entry(row, textvariable=self.manual_payload_var, width=34).grid(row=1, column=1, sticky="w", pady=6)
        ttk.Button(row, text="Wyślij ramkę", style="Primary.TButton", command=self._send_manual).grid(row=1, column=2, padx=14)
        ttk.Separator(tab).pack(fill="x", pady=20)
        ttk.Label(tab, text="Generator ruchu", font=("Segoe UI", 14, "bold")).pack(anchor="w", pady=(0, 12))
        periodic = ttk.Frame(tab)
        periodic.pack(anchor="w", pady=6)
        ttk.Label(periodic, text="Okres [ms]:").pack(side="left")
        self.period_var = tk.StringVar(value="100")
        ttk.Entry(periodic, textvariable=self.period_var, width=12).pack(side="left", padx=8)
        ttk.Button(periodic, text="Start cyklicznie", command=self._start_period).pack(side="left", padx=4)
        ttk.Button(periodic, text="Stop", command=lambda: self._send("PERIOD OFF")).pack(side="left")
        burst = ttk.Frame(tab)
        burst.pack(anchor="w", pady=15)
        ttk.Label(burst, text="Seria ramek:").pack(side="left")
        self.burst_var = tk.StringVar(value="100")
        ttk.Entry(burst, textvariable=self.burst_var, width=12).pack(side="left", padx=8)
        ttk.Button(burst, text="Wyślij serię", command=self._start_burst).pack(side="left", padx=4)
        ttk.Button(burst, text="Anuluj", command=lambda: self._send("BURST STOP")).pack(side="left")
        ttk.Label(tab, text="Uwaga: umieszczenie ramki w kolejce nie oznacza zakończenia transmisji.",
                  style="Muted.TLabel").pack(anchor="w", pady=16)

    def _tab_arbitration(self):
        tab = self._frame()
        self.tabs.add(tab, text="  Arbitraż  ")
        ttk.Label(tab, text="Eksperyment arbitrażu CAN", font=("Segoe UI", 15, "bold")).pack(anchor="w", pady=(0, 5))
        ttk.Label(tab, text="Dwa ECU READY. START na ECU 1. Oba ECU nadają po 24 ramki.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 14))

        settings = ttk.Frame(tab)
        settings.pack(fill="x", pady=(0, 13))
        ttk.Label(settings, text="ID mojego ECU (HEX):").pack(side="left")
        self.race_id_var = tk.StringVar(value="100")
        self.race_id_entry = ttk.Entry(settings, textvariable=self.race_id_var, width=12)
        self.race_id_entry.pack(side="left", padx=8)
        ttk.Button(settings, text="Ustaw ID", command=self._set_race_id).pack(side="left")
        self.ready_button = ttk.Button(settings, text="Ustaw READY", command=self._toggle_ready, style="Primary.TButton")
        self.ready_button.pack(side="right")

        columns = ("ecu", "canid", "priority", "state")
        self.peer_table = ttk.Treeview(tab, columns=columns, show="headings", height=2)
        for key, name, width in [("ecu", "Węzeł", 100), ("canid", "CAN ID", 120),
                                 ("priority", "Priorytet ID", 160), ("state", "Gotowość", 180)]:
            self.peer_table.heading(key, text=name)
            self.peer_table.column(key, width=width, anchor="center")
        self.peer_table.tag_configure("ready", foreground=GREEN)
        self.peer_table.tag_configure("waiting", foreground=YELLOW)
        self.peer_table.pack(fill="x")
        for i in range(1, 3):
            self.peer_table.insert("", "end", iid=f"ecu{i}", values=(f"ECU {i}", "—", "—", "WAITING"), tags=("waiting",))

        start_line = ttk.Frame(tab)
        start_line.pack(fill="x", pady=12)
        self.ready_label = ttk.Label(start_line, text="0/2 READY", style="Muted.TLabel")
        self.ready_label.pack(side="left")
        self.start_button = ttk.Button(start_line, text="▶ START ARBITRAŻU", style="Primary.TButton", command=self._start_race)
        self.start_button.pack(side="right")
        self.start_button.configure(state="disabled")
        ttk.Separator(tab).pack(fill="x", pady=5)
        ttk.Label(tab, text="Wyniki ostatniej próby", font=("Segoe UI", 12, "bold")).pack(anchor="w", pady=(8, 8))
        result_cols = ("ecu", "id", "queued", "complete", "rx", "lost", "failed")
        self.result_table = ttk.Treeview(tab, columns=result_cols, show="headings", height=2)
        for key, name, width in [("ecu", "ECU", 70), ("id", "ID", 80),
                                 ("queued", "TX kolejka", 100), ("complete", "TX zakończone", 115),
                                 ("rx", "RX od peer", 110), ("lost", "Utrata arbitrażu Δ", 145),
                                 ("failed", "TX failed Δ", 100)]:
            self.result_table.heading(key, text=name)
            self.result_table.column(key, width=width, anchor="center")
        self.result_table.pack(fill="x")
        self.race_summary_label = ttk.Label(tab, text="Ustaw różne ID i READY na obu ECU.", wraplength=850)
        self.race_summary_label.pack(anchor="w", pady=(12, 4))
        ttk.Label(tab, text="Monitor pojedynczych ramek jest chwilowo wstrzymany w czasie próby. RX i liczniki TWAI działają.",
                  style="Muted.TLabel", wraplength=850).pack(anchor="w", pady=(4, 0))

    def _tab_diagnostics(self):
        tab = self._frame()
        self.tabs.add(tab, text="  Diagnostyka i ustawienia  ")
        status_box = ttk.Frame(tab)
        status_box.pack(fill="x", pady=(0, 15))
        self.stats_vars = {}
        labels = [("state", "Kontroler"), ("arb_lost", "Utracone arbitraże"),
                  ("tec", "TEC"), ("rec", "REC"), ("bus_error", "Błędy magistrali"),
                  ("tx_failed", "Nieudane TX"), ("tx_queued", "Ramki w kolejce TX"),
                  ("tx_reject", "Odrzucone próby TX"), ("rx_total", "Odebrane ramki"),
                  ("rx_missed", "RX missed"), ("tx_pending", "TX pending"),
                  ("rx_pending", "RX pending")]
        for idx, (key, label) in enumerate(labels):
            var = tk.StringVar(value="—")
            self.stats_vars[key] = var
            block = ttk.Frame(status_box)
            block.grid(row=idx // 3, column=idx % 3, sticky="ew", padx=(0, 12), pady=5)
            ttk.Label(block, text=label, style="Muted.TLabel").pack(anchor="w")
            ttk.Label(block, textvariable=var, font=("Segoe UI", 14, "bold")).pack(anchor="w")
        for i in range(3):
            status_box.columnconfigure(i, weight=1)
        ttk.Separator(tab).pack(fill="x", pady=10)
        controls = ttk.Frame(tab)
        controls.pack(fill="x", pady=7)
        ttk.Label(controls, text="Numer ECU:").grid(row=0, column=0, sticky="w", pady=5)
        self.node_var = tk.StringVar(value="1")
        self.node_combo = ttk.Combobox(controls, textvariable=self.node_var, values=["1", "2"],
                                       width=7, state="readonly")
        self.node_combo.grid(row=0, column=1, padx=8)
        ttk.Button(controls, text="Zapisz ECU", command=self._set_node).grid(row=0, column=2)
        ttk.Label(controls, text="CAN bitrate:").grid(row=1, column=0, sticky="w", pady=5)
        self.bitrate_var = tk.StringVar(value="250")
        self.bitrate_combo = ttk.Combobox(controls, textvariable=self.bitrate_var, values=["125", "250", "500"],
                                          width=7, state="readonly")
        self.bitrate_combo.grid(row=1, column=1, padx=8)
        ttk.Button(controls, text="Ustaw bitrate", command=lambda: self._send(f"BITRATE {self.bitrate_var.get()}")) \
            .grid(row=1, column=2)
        ttk.Label(controls, text="Tryb:").grid(row=2, column=0, sticky="w", pady=5)
        self.mode_var = tk.StringVar(value="NORMAL")
        self.mode_combo = ttk.Combobox(controls, textvariable=self.mode_var, values=["NORMAL", "LISTEN"],
                                       width=10, state="readonly")
        self.mode_combo.grid(row=2, column=1, padx=8)
        ttk.Button(controls, text="Ustaw tryb", command=lambda: self._send(f"MODE {self.mode_var.get()}")) \
            .grid(row=2, column=2)
        ttk.Button(tab, text="Recovery po BUS_OFF", command=lambda: self._send("RECOVER")).pack(anchor="w", pady=14)
        ttk.Label(tab, text="Zmiana bitrate i trybu reinstaluje kontroler TWAI i zeruje READY.",
                  style="Muted.TLabel").pack(anchor="w")

    def _refresh_ports(self):
        """Discover USB serial devices, with Windows registry as a fallback."""
        current = self.port_combo.get().strip()
        ports = []
        error = None
        try:
            from serial.tools.list_ports import comports  # type: ignore[import-untyped]
            ports = [p.device for p in comports()]
        except ImportError:
            error = "Brak pyserial: py -m pip install pyserial"
        except Exception as exc:
            error = f"Błąd listy portów: {exc}"

        # Windows often knows about COM ports even if pyserial isn't installed.
        if not ports:
            try:
                import winreg  # available only on Windows
                reg_path = r"HARDWARE\DEVICEMAP\SERIALCOMM"
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as key:
                    for index in range(winreg.QueryInfoKey(key)[1]):
                        name, value, kind = winreg.EnumValue(key, index)
                        if isinstance(value, str) and value.upper().startswith("COM"):
                            ports.append(value)
            except (ImportError, OSError):
                pass

        # Sorting COM9 / COM10 / COM11 by port number is more intuitive.
        ports = sorted(set(ports), key=lambda v: (0, int(v[3:])) if v.upper().startswith("COM") and v[3:].isdigit() else (1, v))
        names = ports + ["DEMO (bez sprzętu)"]
        if current and current not in names:
            names.insert(0, current)  # preserve manually entered COM10 etc.
        self.port_combo["values"] = names
        if not current:
            self.port_combo.set(ports[0] if ports else "DEMO (bez sprzętu)")
        self.port_warning.configure(text=error or ("Nie znaleziono portów – można wpisać COM ręcznie" if not ports else ""))

    def _connect(self):
        if self.link is not None:
            self.link.close()
            self.link = None
            self.status = {}
            self._device_config.clear()
            self.race_generation += 1
            self.overview_label.configure(text="ECU —  |  ID —  |  CAN —")
            self.connect_button.configure(text="Połącz")
            self.banner.configure(text="  ROZŁĄCZONO  ", bg="#5f2932")
            self.start_button.configure(state="disabled")
            self._log("Rozłączono USB")
            return
        port = self.port_combo.get().strip()
        self.events = queue.Queue()
        self.status = {}
        self._device_config.clear()
        self.current_round = None
        self.race_generation += 1
        self.race_results.clear()
        for row in self.result_table.get_children():
            self.result_table.delete(row)
        self.race_summary_label.configure(text="Ustaw różne ID i READY na obu ECU.")
        try:
            self.link = DemoLink(self.root, self.events) if port.startswith("DEMO") else SerialLink(port, self.events)
        except Exception as exc:
            messagebox.showerror("Błąd połączenia", str(exc))
            return
        is_demo = isinstance(self.link, DemoLink)
        self.banner.configure(text="  TRYB DEMO  " if is_demo else "  USB CONNECTED  ",
                              bg="#7a5225" if is_demo else "#1d7558")
        self.connect_button.configure(text="Rozłącz")
        self._log(f"Połączono: {port}" + (" (SYMULACJA)" if is_demo else ""))
        self._send("HELLO")
        self._send("MONITOR ON")
        self.monitor_btn.configure(text="Wyłącz monitor")
        self.paused = False
        self.pause_btn.configure(text="Pauza")
        link = self.link
        self.root.after(1700, lambda: self._send("HELLO") if self.link is link else None)

    def _send(self, command: str):
        if self.link is None:
            self._log("Najpierw połącz XIAO przez USB.")
            return
        try:
            self.link.send(command)
            if command != "STATUS":
                self._log("USB → " + command)
        except Exception as exc:
            self._log("Błąd wysyłania: " + str(exc))

    def _log(self, message: str):
        stamp = time.strftime("%H:%M:%S")
        self.log.configure(state="normal")
        self.log.insert("end", f"[{stamp}] {message}\n")
        self.log.see("end")
        if int(self.log.index("end-1c").split(".")[0]) > 170:
            self.log.delete("1.0", "40.0")
        self.log.configure(state="disabled")

    def _process_events(self):
        # A malformed event or Tk widget exception must not kill the receive loop.
        try:
            for _ in range(100):
                try:
                    item = self.events.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._dispatch_event(item)
                except Exception as exc:
                    self._log(f"Błąd GUI ({item.get('type', '?')}): {type(exc).__name__}: {exc}")
        finally:
            self.root.after(80, self._process_events)

    def _dispatch_event(self, item):
        tp = item.get("type")
        if tp == "status":
            self.status = item
            self._refresh_status(item)
        elif tp == "hello":
            self._log(f"Firmware {item.get('version', '?')}; ECU {item.get('node', '?')}")
        elif tp == "frame":
            self._add_frame(item)
        elif tp == "race_start":
            self._race_started(item)
        elif tp == "race_result":
            self._race_result(item)
        elif tp == "disconnect":
            self._log("Zerwano połączenie: " + str(item.get("message", "")))
            if self.link:
                self._connect()
        elif tp in ("event", "error"):
            if tp == "error" and ("Race" in str(item.get("message")) or "START" in str(item.get("message"))):
                self.race_summary_label.configure(text=str(item.get("message", "")))
            self._log(("BŁĄD: " if tp == "error" else "") + str(item.get("message", "")))

    def _poll_status(self):
        if self.link is not None:
            self._send("STATUS")
        self.root.after(900, self._poll_status)

    def _refresh_status(self, status: dict):
        node = int(status.get("node", 0))
        local_id = int(status.get("id", 0))
        mask = int(status.get("ready_mask", 0))
        ids = status.get("ids", [0, 0])
        compatible = isinstance(ids, list) and len(ids) == 2 and "race_active" in status
        if not compatible:
            ids = [0, 0]
        flags = ready_mask_to_bools(mask)
        ranks = {canid: rank for rank, canid in enumerate(sorted(set(ids)), 1)}
        for i in range(2):
            state = "READY" if flags[i] else "WAITING"
            self.peer_table.item(f"ecu{i+1}", values=(f"ECU {i+1}", f"0x{ids[i]:03X}" if flags[i] else "—",
                                                    str(ranks[ids[i]]) if flags[i] else "—", state),
                                 tags=("ready" if flags[i] else "waiting",))
        count = sum(flags)
        active = bool(status.get("race_active"))
        if not compatible:
            info = "Wgraj firmware v2.3 na oba XIAO"
        elif active:
            info = "Próba w toku…"
        elif count == 2 and ids[0] == ids[1]:
            info = "2/2 READY — ID muszą być różne"
        elif node == 2:
            info = f"{count}/2 READY — START na ECU 1"
        else:
            info = f"{count}/2 READY"
        self.ready_label.configure(text=info)
        local_ready = bool(status.get("ready", False))
        self.ready_button.configure(text="Cofnij READY" if local_ready else "Ustaw READY", state="disabled" if active or not compatible else "normal")
        can_go = (self.link is not None and status.get("state") == "RUNNING"
                  and compatible and not active and not status.get("tx_pending", 0)
                  and can_start(mask, ids, status.get("mode", ""), node))
        self.start_button.configure(state="normal" if can_go else "disabled")
        self.overview_label.configure(text=f"ECU {node or '— (ustaw numer)'}  |  ID 0x{local_id:03X}  |  {status.get('bitrate', 0)//1000} kbit/s")
        # Only synchronize on a change reported by the device, not every poll.
        # Never use focus_get(): native ttk popdowns are Tcl-only widgets.
        fields = {
            "node": (node, self.node_var, str(node if 1 <= node <= 2 else 1)),
            "id": (local_id, self.race_id_var, f"{local_id:03X}"),
            "bitrate": (status.get("bitrate", 250000), self.bitrate_var, str(status.get("bitrate", 250000) // 1000)),
            "mode": (status.get("mode", "normal"), self.mode_var, str(status.get("mode", "normal")).upper()),
        }
        for key, (actual, var, text) in fields.items():
            if key not in self._device_config or self._device_config[key] != actual:
                var.set(text)
                self._device_config[key] = actual
        for key, var in self.stats_vars.items():
            var.set(str(status.get(key, "—")))

    def _add_frame(self, item: dict):
        self.messages.append(item)
        canid = int(item.get("id", 0))
        if self.paused or (self.filter_id is not None and canid != self.filter_id):
            return
        row = (item.get("ts_ms", 0), f"0x{canid:08X}" if item.get("ext") else f"0x{canid:03X}",
               "EXT" if item.get("ext") else "STD", item.get("dlc", 0),
               "RTR" if item.get("rtr") else item.get("data", ""))
        row_index = len(self.monitor_table.get_children())
        self.monitor_table.insert("", "end", values=row, tags=("even" if row_index % 2 == 0 else "odd",))
        if row_index >= 450:
            self.monitor_table.delete(self.monitor_table.get_children()[0])
        self.frame_count_label.configure(text=f"{len(self.messages)} ramek w pamięci (maks. 3000) | filtr tylko wyświetlania")

    def _toggle_monitor(self):
        showing = self.monitor_btn.cget("text") == "Wyłącz monitor"
        self._send("MONITOR OFF" if showing else "MONITOR ON")
        self.monitor_btn.configure(text="Włącz monitor" if showing else "Wyłącz monitor")

    def _toggle_pause(self):
        self.paused = not self.paused
        self.pause_btn.configure(text="Wznów" if self.paused else "Pauza")

    def _set_filter(self):
        if not self.filter_var.get().strip():
            self.filter_id = None
            self._log("Filtr wyświetlania: wszystkie ID")
            return
        try:
            self.filter_id = parse_filter_id(self.filter_var.get())
        except ValueError as exc:
            messagebox.showwarning("Nieprawidłowy filtr", str(exc))
            return
        self._log(f"Filtr wyświetlania: 0x{self.filter_id:03X}")

    def _export_csv(self):
        if not self.messages:
            messagebox.showinfo("CSV", "Brak odebranych ramek do zapisania.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="sisk_can_capture.csv")
        if not path:
            return
        with Path(path).open("w", encoding="utf-8-sig", newline="") as fp:
            writer = csv.writer(fp, delimiter=";")
            writer.writerow(["timestamp_ms", "can_id_hex", "extended", "rtr", "dlc", "data_hex"])
            for item in self.messages:
                writer.writerow([item.get("ts_ms"), f"0x{int(item.get('id', 0)):X}",
                                 int(bool(item.get("ext"))), int(bool(item.get("rtr"))),
                                 item.get("dlc"), item.get("data", "")])
        self._log(f"Zapisano CSV: {path}")

    def _send_manual(self):
        try:
            canid = parse_id(self.manual_id_var.get())
            payload = parse_payload(self.manual_payload_var.get())
        except ValueError as exc:
            messagebox.showwarning("Błędne dane ramki", str(exc))
            return
        self._send(make_send_command(canid, payload))

    def _start_period(self):
        try:
            interval = int(self.period_var.get())
            if not 10 <= interval <= 60000:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Okres", "Podaj 10–60000 ms.")
            return
        self._send(f"PERIOD {interval}")

    def _start_burst(self):
        try:
            count = int(self.burst_var.get())
            if not 1 <= count <= 1000:
                raise ValueError
        except ValueError:
            messagebox.showwarning("Burst", "Podaj 1–1000 ramek.")
            return
        self._send(f"BURST {count}")

    def _set_race_id(self):
        try:
            canid = parse_id(self.race_id_var.get())
        except ValueError as exc:
            messagebox.showwarning("CAN ID", str(exc))
            return
        self._send(f"ID {canid:03X}")

    def _toggle_ready(self):
        if not 1 <= int(self.status.get("node", 0)) <= 2:
            messagebox.showwarning("Numer ECU", "Najpierw wybierz numer 1–2 i kliknij Zapisz ECU w zakładce Diagnostyka i ustawienia.")
            return
        is_ready = bool(self.status.get("ready"))
        self._send("READY OFF" if is_ready else "READY ON")

    def _start_race(self):
        self.start_button.configure(state="disabled")
        self._send("START")

    def _race_started(self, item: dict):
        round_no = item.get("round")
        self.current_round = round_no
        self.race_generation += 1
        generation = self.race_generation
        self.race_results.clear()
        self.race_summary_label.configure(text=f"Próba #{round_no}: oczekiwanie na wyniki…")
        self.start_button.configure(state="disabled")
        for row in self.result_table.get_children():
            self.result_table.delete(row)
        self._log(f"Próba #{round_no}, koordynator ECU {item.get('coordinator')}: START")
        def check_missing():
            if self.race_generation == generation and set(self.race_results) != {1, 2}:
                self.race_summary_label.configure(text="Brak pełnych wyników obu ECU — sprawdź diagnostykę i ponów próbę.")
        self.root.after(3000, check_missing)

    def _race_result(self, item: dict):
        round_no = item.get("round")
        if self.current_round is not None and round_no != self.current_round:
            return
        node = int(item.get("node", 0))
        if node not in (1, 2) or self.current_round is None:
            return
        self.race_results[node] = item
        row = (f"ECU {node}", f"0x{int(item.get('id', 0)):03X}",
               "24/24" if item.get("queued") else "NIE",
               "TAK" if item.get("complete") else "NIE",
               f"{item.get('peer_rx', 0)}/{item.get('expected', 24)}", item.get("arb_lost_delta", 0),
               item.get("tx_failed_delta", 0))
        key = f"node{node}"
        if self.result_table.exists(key):
            self.result_table.item(key, values=row)
        else:
            self.result_table.insert("", "end", iid=key, values=row)
        self.race_summary_label.configure(text=race_summary(self.race_results))

    def _set_node(self):
        self._send(f"NODE {self.node_var.get()}")

    def _on_close(self):
        if self.link:
            self.link.close()
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser(description="SISK CAN Laboratory - desktop GUI")
    parser.add_argument("--demo", action="store_true", help="show UI simulation without hardware")
    options = parser.parse_args()
    root = tk.Tk()
    SiskApp(root, demo=options.demo)
    root.mainloop()


if __name__ == "__main__":
    main()
