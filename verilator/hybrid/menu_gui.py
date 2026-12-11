#!/usr/bin/env python3
"""Fast GUI harness: hybrid Verilator CPU + tabbed registers/dumps/АЦПУ/terminal.

Tabs:
  * Запуск/Лог  -- dub_regression output and status;
  * Регистры     -- final RTL/C# state (A,Y,K,H,R,C,M14, M0..M14, diffs);
  * Дампы        -- memory compare summary + rtl-memory.hex + artifact list;
  * АЦПУ         -- RTL printer stream (*64 GOST by default, KOI-7 for games),
                    decoded and code-rendered;
  * Терминал     -- csharp-output.txt / rtl-output.txt / rtl.log;
  * Производительность -- cycles/s and % of the real-machine SoC clock.

The CPU stays on the fast hybrid model; no pixel RTL is simulated.  The SD/FAT
menu RTL remains the signoff path (tools/prove_menu_job_run.py).

Run:  python -X utf8 verilator/hybrid/menu_gui.py
"""
from __future__ import annotations

import json
import queue
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

ROOT = Path(__file__).resolve().parents[2]
HYBRID_DIR = ROOT / "verilator" / "hybrid"
sys.path.insert(0, str(HYBRID_DIR))
import menu_runner as mr  # noqa: E402

TABS = ("Запуск/Лог", "Регистры", "Дампы", "АЦПУ", "Терминал", "Производительность")
PROFILES = {
    "10 MHz (10m)": 10_000_000,      # original BESM-6 clock baseline
    "8.333 MHz (8m33)": 8_333_333,
    "12.5 MHz (12m5)": 12_500_000,
    "16.667 MHz (16m67)": 16_666_667,
    "25 MHz (25m)": 25_000_000,
    "33.333 MHz (PLLA)": 33_333_333,
    "66.667 MHz (PLLA)": 66_666_667,
}
# The original BESM-6 ran at ~10 MHz; that is the reference for model-time
# scaling.  8.33/12.5/16.67/25/33.33/66.67 are FPGA PLL profiles, not the
# original machine.
DEFAULT_PROFILE = "10 MHz (10m)"
DEFAULT_CLK_HZ = PROFILES[DEFAULT_PROFILE]  # original BESM-6 reference clock
# GUI label -> menu_runner.decode_chr_text mode.  GOST stays the default so
# existing *64 jobs render as before; 2048 and the other games print KOI-7.
DECODE_LABELS = {"GOST": "gost", "KOI-7": "koi7", "auto": "auto"}
DEFAULT_DECODE = "GOST"

# Two run modes.  ``hosted`` runs a .dub image on the hybrid RTL CPU and
# compares with the C# reference (no OS).  ``os`` boots the real Dubna MONSYS
# through the SD/FAT menu (prove_menu_job_run) and runs the selected job as the
# guest OS would, decoding the guest *64 output.
MODES = {
    "Hosted .dub (vs C#)": "hosted",
    "OS Dubna (MONSYS boot)": "os",
}
DEFAULT_MODE = "Hosted .dub (vs C#)"


def format_performance(result: dict, clk_hz: int) -> str:
    """Emulation-speed counter: cycles/s and % of the selected real clock."""
    timings = result.get("timings") or {}
    rtl_s = timings.get("rtl")
    cycles = result.get("cycles")
    retired = result.get("retired")
    lines = [
        f"status       {result.get('status')}",
        f"cycles       {cycles}",
        f"retired      {retired}",
        f"rtl wall     {rtl_s} s" if isinstance(rtl_s, (int, float))
        else "rtl wall     ?",
        f"reference    {clk_hz / 1e6:.3f} MHz (selected profile; original BESM-6 = 10 MHz)",
        "",
        f"{'metric':26s} {'value':>18s}",
    ]
    if isinstance(cycles, int) and isinstance(rtl_s, (int, float)) and rtl_s > 0:
        emu = cycles / rtl_s
        real_s = cycles / clk_hz
        pct = 100.0 * real_s / rtl_s
        slow = rtl_s / real_s if real_s else 0.0
        lines += [
            f"{'emulated cycles/s':26s} {emu:>18,.0f}",
            f"{'emulated MHz':26s} {emu / 1e6:>18.3f}",
            f"{'real-machine seconds':26s} {real_s:>18.6f}",
            f"{'speed vs real':26s} {pct:>17.3f}%",
            f"{'slowdown':26s} {slow:>17.1f}x",
        ]
    if (isinstance(retired, int) and isinstance(rtl_s, (int, float))
            and rtl_s > 0):
        lines.append(
            f"{'hybrid IPS (retired/s)':26s} {retired / rtl_s:>18,.0f}")
        if isinstance(cycles, int) and retired:
            cpi = cycles / retired
            lines.append(
                f"{'CPI (cycles/retired)':26s} {cpi:>18.3f}")
            lines.append(
                f"{'real-machine IPS':26s} {clk_hz / cpi:>18,.0f}")
            lines.append(
                f"{'real-machine MIPS':26s} {clk_hz / cpi / 1e6:>18.3f}")
    lines += [
        "",
        "speed = (cycles / real_clk) / rtl_wall * 100%.",
        "The hybrid machine model runs at its own clock; this compares the",
        "same cycle count against the selected real-machine SoC clock.",
    ]
    return "\n".join(lines) + "\n"


def _fmt_num(key: str, value) -> str:
    if not isinstance(value, int):
        return str(value)
    if key in ("k", "c", "r"):
        return f"{value} (0o{value:o})"
    return f"0x{value:x}"


def format_registers(result: dict) -> str:
    st = result.get("state") or {}
    rtl = st.get("rtl") or {}
    cs = st.get("csharp") or {}
    lines = [
        f"status   {result.get('status')}",
        f"retired  {result.get('retired')}   cycles {result.get('cycles')}   "
        f"rtl_s {result.get('rtl_s')}",
        f"reason   {result.get('reason')}",
        "",
        f"{'field':6s} {'RTL':>26s} {'C#':>26s}",
    ]
    for key in ("a", "y", "k", "h", "r", "c", "m14"):
        lines.append(
            f"{key:6s} {_fmt_num(key, rtl.get(key)):>26s} "
            f"{_fmt_num(key, cs.get(key)):>26s}")
    mflat = rtl.get("mFlat")
    if mflat:
        lines += ["", f"mFlat {mflat}"]
        try:
            value = int(str(mflat).replace("0x", ""), 16)
            for i in range(15):
                word = (value >> (15 * (14 - i))) & 0x7FFF
                lines.append(f"M{i:<2d}   {word:05o}  (0x{word:04x})")
        except ValueError:
            pass
    diffs = st.get("diffs") or []
    mdiffs = st.get("mDiffs") or []
    lines += [
        "",
        f"diffs  {diffs if diffs else 'none'}",
        f"mDiffs {mdiffs if mdiffs else 'none'}",
    ]
    return "\n".join(lines) + "\n"


def format_dumps(result: dict, job_dir: Path) -> str:
    lines = []
    mem = result.get("memory") or {}
    lines.append(
        f"memory: csharpWords={mem.get('csharpWords')} "
        f"rtlWords={mem.get('rtlWords')} "
        f"mismatches={mem.get('mismatches')} "
        f"stateExact={mem.get('stateExact')}")
    for diff in (mem.get("first") or [])[:32]:
        lines.append(f"  addr {diff.get('address')}: "
                     f"csharp={diff.get('csharp')} rtl={diff.get('rtl')}")
    lines.append("")
    memory_hex = job_dir / "rtl-memory.hex"
    if memory_hex.is_file():
        lines.append(f"--- {memory_hex.name} ({memory_hex.stat().st_size} B) ---")
        lines.append(memory_hex.read_text(encoding="utf-8", errors="replace"))
    else:
        lines.append("rtl-memory.hex not found")
    lines.append("")
    lines.append("--- artifacts ---")
    for path in sorted(job_dir.iterdir()):
        if path.is_file():
            lines.append(f"{path.name:28s} {path.stat().st_size:>10d} B")
    return "\n".join(lines) + "\n"


def format_terminal(job_dir: Path) -> str:
    parts = []
    for name in ("csharp-output.txt", "rtl-output.txt", "rtl.log"):
        path = job_dir / name
        if path.is_file():
            parts.append(f"--- {name} ({path.stat().st_size} B) ---\n"
                         + path.read_text(encoding="utf-8", errors="replace"))
    return "\n\n".join(parts) + "\n" if parts else "no terminal/log artifacts\n"


# ---------------------------------------------------------------------------
# OS Dubna (menu -> MONSYS) formatters.  The artifacts come from
# tools/prove_menu_job_run.py: result.json (parsed menu/stop/reg), the menu
# transcript, and the guest *64 char stream (rtl-output.chr).
# ---------------------------------------------------------------------------
def format_os_registers(result: dict) -> str:
    parsed = result.get("parsed") or {}
    reg = parsed.get("reg") or {}
    stop = parsed.get("stop") or {}
    lines = [
        "mode     OS Dubna (menu -> MONSYS)",
        f"job      {result.get('job')}",
        f"tbpass   {parsed.get('rawPass')}",
        "",
    ]
    for key in ("reason", "retired", "cycles", "K", "H", "op"):
        if key in stop:
            lines.append(f"{key:9s} {stop[key]}")
    lines += ["", f"{'field':6s} value"]
    for key in ("A", "Y", "K", "H", "R", "C", "MFLAT"):
        if key in reg:
            lines.append(f"{key:6s} {reg[key]}")
    checks = result.get("checks") or {}
    if checks:
        lines += ["", "checks:"]
        for key, value in checks.items():
            lines.append(f"  {key:14s} {value}")
    return "\n".join(lines) + "\n"


def format_os_dumps(result: dict, out: Path) -> str:
    parsed = result.get("parsed") or {}
    lines = [
        "menu scan: " + json.dumps(parsed.get("scan") or {}),
        "menu done: " + json.dumps(parsed.get("done") or {}),
        "card:      " + json.dumps(parsed.get("card") or {}),
        "memory:    " + json.dumps(result.get("memory")),
        "",
        "--- artifacts ---",
    ]
    try:
        for path in sorted(out.iterdir()):
            if path.is_file():
                lines.append(f"{path.name:26s} {path.stat().st_size:>10d} B")
    except OSError as exc:
        lines.append(str(exc))
    return "\n".join(lines) + "\n"


def format_os_terminal(transcript: str, log: str) -> str:
    parts = []
    if transcript:
        parts.append("--- menu transcript ---\n"
                     + transcript.replace("\r\r\n", "\r\n").replace(
                         "\r\n", "\n"))
    markers = [line for line in log.splitlines()
               if line.startswith(("MENU_JOB", "TB_BESM6", "card:", "result:",
                                   "wall:", "json:"))]
    if markers:
        parts.append("--- run markers ---\n" + "\n".join(markers))
    return "\n\n".join(parts) + "\n" if parts else "no OS output\n"


def format_os_perf(result: dict, log: str) -> str:
    import re
    parsed = result.get("parsed") or {}
    stop = parsed.get("stop") or {}
    out = result.get("output") or {}
    wall = next((line.split(":", 1)[1].strip() for line in log.splitlines()
                 if line.startswith("wall:")), "?")
    # ``retired`` is not in parsed.stop; take it from the STOP marker line.
    retired = stop.get("retired")
    cycles = stop.get("cycles")
    match = re.search(
        r"MENU_JOB_STOP reason=(\w+) ret=(\d+) cycles=(\d+)", log)
    if match:
        if retired is None:
            retired = match.group(2)
        if cycles is None:
            cycles = match.group(3)
    lines = [
        f"wall          {wall}",
        f"cycles        {cycles}",
        f"retired       {retired}",
        f"chars         {out.get('chars')}",
    ]
    try:
        cyc = int(cycles)
        ret = int(retired)
        if ret:
            lines.append(f"CPI           {cyc / ret:.3f}")
        wall_match = re.search(r"wall:\s*([0-9.]+)\s*s", log)
        if wall_match and cyc:
            wsec = float(wall_match.group(1))
            if wsec > 0:
                lines.append(
                    f"speed         {cyc / wsec / 1e3:,.1f} kcycles/s "
                    f"({cyc / wsec / 1e6:.3f} MHz)")
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    lines += ["", "OS Dubna boot via SD/FAT menu -> real MONSYS; not a board/P&R claim."]
    return "\n".join(lines) + "\n"



class App:
    def __init__(self, root: tk.Tk, hybrid: Path,
                 clk_hz: int = DEFAULT_CLK_HZ,
                 profile: str = DEFAULT_PROFILE,
                 decode: str = DEFAULT_DECODE) -> None:
        self.root = root
        self.hybrid = hybrid
        self.clk_hz = clk_hz
        self.profile = profile
        self.decode = DECODE_LABELS.get(decode, "gost")
        self.last_result: dict | None = None
        self.jobs = list(mr.DEFAULT_JOBS)
        self.q: queue.Queue = queue.Queue()

        root.title("BESM-6 fast harness — hybrid CPU, tabs: registers/dumps/АЦПУ/terminal")
        root.geometry("1320x820")
        root.minsize(980, 560)

        outer = ttk.Frame(root, padding=8)
        outer.pack(fill=tk.BOTH, expand=True)

        left = ttk.LabelFrame(outer, text=".dub (Up/Down, Enter)", padding=6)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
        self.listbox = tk.Listbox(left, width=40, font=("Consolas", 11),
                                  exportselection=False, activestyle="dotbox")
        self.listbox.pack(side=tk.LEFT, fill=tk.Y, expand=True)
        scroll = ttk.Scrollbar(left, orient=tk.VERTICAL,
                               command=self.listbox.yview)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.listbox.config(yscrollcommand=scroll.set)
        for job in self.jobs:
            self.listbox.insert(tk.END, job)
        self.listbox.selection_set(0)
        self.listbox.bind("<Return>", lambda _e: self.run_selected())
        self.listbox.bind("<Double-Button-1>", lambda _e: self.run_selected())

        right = ttk.Frame(outer)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        bar = ttk.Frame(right)
        bar.pack(fill=tk.X)
        self.run_button = ttk.Button(bar, text="Run (Enter)",
                                     command=self.run_selected)
        self.run_button.pack(side=tk.LEFT)
        ttk.Button(bar, text="Quit", command=root.destroy).pack(
            side=tk.LEFT, padx=6)
        self.status = tk.StringVar(value="select a job and press Enter")
        ttk.Label(bar, textvariable=self.status).pack(side=tk.LEFT, padx=10)
        ttk.Label(bar, text="профиль:").pack(side=tk.RIGHT, padx=(6, 0))
        self.profile_var = tk.StringVar(value=profile)
        self.profile_box = ttk.Combobox(
            bar, textvariable=self.profile_var, values=list(PROFILES),
            state="readonly", width=20)
        self.profile_box.pack(side=tk.RIGHT)
        self.profile_box.bind("<<ComboboxSelected>>", self.on_profile)
        self.decode_var = tk.StringVar(
            value=decode if decode in DECODE_LABELS else DEFAULT_DECODE)
        self.decode_box = ttk.Combobox(
            bar, textvariable=self.decode_var, values=list(DECODE_LABELS),
            state="readonly", width=8)
        self.decode_box.pack(side=tk.RIGHT)
        self.decode_box.bind("<<ComboboxSelected>>", self.on_decode)
        ttk.Label(bar, text="кодек:").pack(side=tk.RIGHT, padx=(8, 0))

        # Run-mode switch: hosted .dub vs C#, or OS Dubna (MONSYS boot).
        self.mode = MODES[DEFAULT_MODE]
        self.mode_var = tk.StringVar(value=DEFAULT_MODE)
        self.mode_box = ttk.Combobox(
            bar, textvariable=self.mode_var, values=list(MODES),
            state="readonly", width=24)
        self.mode_box.pack(side=tk.RIGHT)
        self.mode_box.bind("<<ComboboxSelected>>", self.on_mode)
        ttk.Label(bar, text="режим:").pack(side=tk.RIGHT, padx=(8, 0))

        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        self.texts: dict[str, tk.Text] = {}
        for name in TABS:
            frame = ttk.Frame(self.notebook)
            text = tk.Text(frame, wrap=tk.NONE, font=("Consolas", 11),
                           background="#101010", foreground="#e8e8e8",
                           insertbackground="#e8e8e8", undo=False)
            scroll_y = ttk.Scrollbar(frame, orient=tk.VERTICAL,
                                     command=text.yview)
            scroll_x = ttk.Scrollbar(frame, orient=tk.HORIZONTAL,
                                     command=text.xview)
            text.config(yscrollcommand=scroll_y.set,
                        xscrollcommand=scroll_x.set)
            text.grid(row=0, column=0, sticky="nsew")
            scroll_y.grid(row=0, column=1, sticky="ns")
            scroll_x.grid(row=1, column=0, sticky="ew")
            frame.rowconfigure(0, weight=1)
            frame.columnconfigure(0, weight=1)
            self.texts[name] = text
            self.notebook.add(frame, text=name)

        self.set_tab(TABS[0],
                     "Fast harness: hybrid Verilator CPU, no pixel RTL.\n"
                     "Up/Down select, Enter/Double-click run.  "
                     "F1..F3 quick-run first three jobs.\n\n"
                     "Tables are populated after the run.\n")
        for name in TABS[1:]:
            self.set_tab(name, "")

        root.bind("<F1>", lambda _e: self.quick(0))
        root.bind("<F2>", lambda _e: self.quick(1))
        root.bind("<F3>", lambda _e: self.quick(2))
        root.after(100, self.poll)

    def set_tab(self, name: str, text: str) -> None:
        widget = self.texts[name]
        widget.config(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", text)
        widget.config(state=tk.DISABLED)

    def quick(self, index: int) -> None:
        if index < len(self.jobs):
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(index)
            self.listbox.see(index)
            self.run_selected()

    def _speed_text(self, result: dict) -> str:
        timings = result.get("timings") or {}
        rtl_s = timings.get("rtl")
        cycles = result.get("cycles")
        if (isinstance(cycles, int) and isinstance(rtl_s, (int, float))
                and rtl_s > 0):
            emu = cycles / rtl_s
            pct = 100.0 * (cycles / self.clk_hz) / rtl_s
            return f"  emu={emu / 1e3:,.1f}k/s  real={pct:.2f}%"
        return ""

    def on_profile(self, _event=None) -> None:
        self.clk_hz = PROFILES.get(self.profile_var.get(), self.clk_hz)
        if self.last_result is not None:
            self.set_tab(TABS[5],
                         format_performance(self.last_result, self.clk_hz))
            rtl_s = (self.last_result.get("timings") or {}).get("rtl")
            self.status.set(
                f"{self.last_result.get('status', '?')}  "
                f"cycles={self.last_result.get('cycles')}  "
                f"retired={self.last_result.get('retired')}  rtl_s={rtl_s}"
                + self._speed_text(self.last_result))

    def on_decode(self, _event=None) -> None:
        self.decode = DECODE_LABELS.get(self.decode_var.get(), "gost")
        self.status.set(f"кодек={self.decode} — применится к следующему запуску")

    def on_mode(self, _event=None) -> None:
        self.mode = MODES.get(self.mode_var.get(), "hosted")
        self.status.set(
            f"режим={self.mode} — применится к следующему запуску")

    def dispatch(self, job: str, mode: str) -> None:
        if mode == "os":
            self.worker_os(job)
        else:
            self.worker(job)

    def run_selected(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        job = self.jobs[sel[0]]
        self.run_button.config(state=tk.DISABLED)
        mode = self.mode
        self.status.set(f"running {job} [{mode}] ...")
        self.set_tab(TABS[0], f"running {job} [{mode}] ...\n")
        threading.Thread(target=self.dispatch, args=(job, mode),
                         daemon=True).start()

    def worker(self, job: str) -> None:
        stem = Path(job).stem
        out_root = Path(tempfile.gettempdir()) / "opencode" / (
            f"fast-gui-{time.strftime('%Y%m%d-%H%M%S')}-{stem}")
        cmd = [
            sys.executable, "-X", "utf8",
            str(ROOT / "tools" / "dub_regression.py"),
            "--out-root", str(out_root),
            "--hybrid-exe", str(self.hybrid),
            "--only", stem,
            "--jobs", "1",
            "--maxc", "40000000",
        ]
        try:
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        except OSError as exc:
            self.q.put(("error", str(exc)))
            return
        result_path, chr_path = mr.find_results(out_root, stem)
        if result_path is None or not result_path.is_file():
            self.q.put(("error", "result.json not found\n"
                        + proc.stdout[-3000:] + proc.stderr[-3000:]))
            return
        result = json.loads(result_path.read_text(encoding="utf-8"))
        job_dir = result_path.parent
        printer = ""
        png = None
        if chr_path is not None and chr_path.is_file():
            png, printer = mr.render_chr(
                chr_path, ROOT / "reports" / f"gui-{stem}.png",
                decode=self.decode)
        registers = format_registers(result)
        dumps = format_dumps(result, job_dir)
        terminal = format_terminal(job_dir)
        performance = format_performance(result, self.clk_hz)
        log = (proc.stdout or "") + "\n" + (proc.stderr or "")
        self.q.put(("done", result, printer, registers, dumps, terminal,
                    log, png, performance))

    def _menu_exe(self) -> Path:
        """Locate (or build once) the Verilator menu->MONSYS executable."""
        base = Path(tempfile.gettempdir()) / "opencode"
        for name in ("vmenu-job", "vmenu-tb"):
            exe = base / name / "Vtb_besm6_menu_job_run.exe"
            if exe.is_file():
                return exe
        out = base / "vmenu-job"
        script = ROOT / "verilator" / "menu" / "build_menu_job.ps1"
        proc = subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(script), "-Force",
             "-OutDir", str(out)],
            cwd=ROOT, capture_output=True, text=True)
        exe = out / "Vtb_besm6_menu_job_run.exe"
        if not exe.is_file():
            raise RuntimeError(
                "menu Verilator build failed\n"
                + (proc.stdout or "")[-2000:] + (proc.stderr or "")[-2000:])
        return exe

    def worker_os(self, job: str) -> None:
        """OS Dubna variant: menu/SD/FAT -> real MONSYS -> selected .dub."""
        stem = Path(job).stem
        out = Path(tempfile.gettempdir()) / "opencode" / (
            f"os-gui-{time.strftime('%Y%m%d-%H%M%S')}-{stem}")
        try:
            exe = self._menu_exe()
        except Exception as exc:  # noqa: BLE001 - surface any build failure
            self.q.put(("os_error", str(exc)))
            return
        cmd = [
            sys.executable, "-X", "utf8",
            str(ROOT / "tools" / "prove_menu_job_run.py"),
            "--job", job,
            "--out", str(out),
            "--verilator-exe", str(exe),
            "--maxc", "40000000",
        ]
        try:
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                  text=True)
        except OSError as exc:
            self.q.put(("os_error", str(exc)))
            return
        log = (proc.stdout or "") + (proc.stderr or "")
        result: dict = {}
        result_path = out / "result.json"
        if result_path.is_file():
            result = json.loads(result_path.read_text(encoding="utf-8"))
        printer = ""
        png = None
        chr_path = out / "rtl-output.chr"
        if chr_path.is_file():
            png, printer = mr.render_chr(
                chr_path, ROOT / "reports" / f"os-gui-{stem}.png",
                decode=self.decode)
        transcript = ""
        tpath = out / "transcript.txt"
        if tpath.is_file():
            transcript = tpath.read_bytes().decode("latin-1")
        self.q.put(("os", job, result, log, printer, png, transcript, out))

    def _show_os(self, job: str, result: dict, log: str, printer: str,
                 png, transcript: str, out: Path) -> None:
        parsed = result.get("parsed") or {}
        stop = parsed.get("stop") or {}
        reason = stop.get("reason", "?")
        retired = stop.get("retired", "?")
        cycles = stop.get("cycles", "?")
        tbpass = "PASS" if parsed.get("rawPass") else "?"
        self.last_result = None
        self.status.set(
            f"OS Dubna: {reason} ret={retired} cycles={cycles} TB={tbpass}"
            + (f"  АЦПУ={png}" if png else ""))
        self.set_tab(TABS[0], log)
        self.set_tab(TABS[1], format_os_registers(result))
        self.set_tab(TABS[2], format_os_dumps(result, out))
        self.set_tab(TABS[3], printer if printer else "(no printer output)")
        self.set_tab(TABS[4], format_os_terminal(transcript, log))
        self.set_tab(TABS[5], format_os_perf(result, log))

    def poll(self) -> None:
        try:
            item = self.q.get_nowait()
        except queue.Empty:
            self.root.after(100, self.poll)
            return
        self.run_button.config(state=tk.NORMAL)
        if item[0] == "error":
            self.status.set("failed")
            messagebox.showerror("fast harness", item[1])
            self.root.after(100, self.poll)
            return
        if item[0] == "os_error":
            self.status.set("OS Dubna boot failed")
            messagebox.showerror("OS Dubna", item[1])
            self.root.after(100, self.poll)
            return
        if item[0] == "os":
            (_, job, result, log, printer, png, transcript, out) = item
            self._show_os(job, result, log, printer, png, transcript, out)
            self.root.after(100, self.poll)
            return
        (_, result, printer, registers, dumps, terminal, log, png,
         performance) = item
        self.last_result = result
        status = result.get("status", "?")
        timings = result.get("timings") or {}
        rtl_s = timings.get("rtl")
        speed = self._speed_text(result)
        self.status.set(
            f"{status}  cycles={result.get('cycles')}  "
            f"retired={result.get('retired')}  rtl_s={rtl_s}"
            + speed
            + (f"  АЦПУ={png}" if png else ""))
        self.set_tab(TABS[0], log)
        self.set_tab(TABS[1], registers)
        self.set_tab(TABS[2], dumps)
        self.set_tab(TABS[3], printer if printer else "(no printer output)")
        self.set_tab(TABS[4], terminal)
        self.set_tab(TABS[5], performance)
        self.root.after(100, self.poll)


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--profile", choices=list(PROFILES),
                    default=DEFAULT_PROFILE,
                    help="reference real-machine profile for the speed counter")
    ap.add_argument("--clk-hz", type=float, default=None,
                    help="override the reference clock (Hz)")
    ap.add_argument("--decode", choices=list(DECODE_LABELS),
                    default=DEFAULT_DECODE,
                    help="АЦПУ text decoder (GOST default; KOI-7 for 2048)")
    args = ap.parse_args()
    clk_hz = int(args.clk_hz) if args.clk_hz else PROFILES[args.profile]
    hybrid = mr.default_hybrid()
    if not hybrid.is_file():
        print(f"hybrid exe not found: {hybrid}", file=sys.stderr)
        return 2
    root = tk.Tk()
    App(root, hybrid, clk_hz, args.profile, args.decode)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
