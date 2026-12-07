#!/usr/bin/env python3
"""Fast GUI harness: hybrid Verilator CPU + code-rendered АЦПУ + keyboard.

The full 640x480 pixel RTL is a screenshot path.  This window keeps the CPU on
the fast hybrid model and renders the RTL *64 printer stream as text/graphics
(code, not pixel RTL).  Select a .dub with the keyboard, press Enter, and the
hybrid run is executed in a background thread; the printer output is decoded
and shown in the right pane.

The SD/FAT/menu RTL remains the signoff path (tools/prove_menu_job_run.py).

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


class App:
    def __init__(self, root: tk.Tk, hybrid: Path) -> None:
        self.root = root
        self.hybrid = hybrid
        self.jobs = list(mr.DEFAULT_JOBS)
        self.q: queue.Queue = queue.Queue()

        root.title("BESM-6 fast harness — hybrid CPU, code-rendered АЦПУ")
        root.geometry("1180x760")
        root.minsize(900, 560)

        outer = ttk.Frame(root, padding=8)
        outer.pack(fill=tk.BOTH, expand=True)

        left = ttk.LabelFrame(outer, text=".dub (Up/Down, Enter)", padding=6)
        left.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 8))
        self.listbox = tk.Listbox(left, width=42, font=("Consolas", 11),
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

        self.text = tk.Text(right, wrap=tk.NONE, font=("Consolas", 12),
                            background="#101010", foreground="#e8e8e8",
                            insertbackground="#e8e8e8")
        self.text.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        tx = ttk.Scrollbar(right, orient=tk.HORIZONTAL,
                           command=self.text.xview)
        tx.pack(fill=tk.X)
        ty = ttk.Scrollbar(right, orient=tk.VERTICAL,
                           command=self.text.yview)
        ty.pack(side=tk.RIGHT, fill=tk.Y)
        self.text.config(xscrollcommand=tx.set, yscrollcommand=ty.set)
        self.text.insert("1.0",
                         "Fast harness: hybrid Verilator CPU, no pixel RTL.\n"
                         "The RTL *64 printer stream is decoded and rendered "
                         "here as code graphics.\n\n"
                         "Up/Down select, Enter/Double-click run.  "
                         "F1..F3 quick-run first three jobs.\n")
        self.text.config(state=tk.DISABLED)

        root.bind("<F1>", lambda _e: self.quick(0))
        root.bind("<F2>", lambda _e: self.quick(1))
        root.bind("<F3>", lambda _e: self.quick(2))
        root.after(100, self.poll)

    def quick(self, index: int) -> None:
        if index < len(self.jobs):
            self.listbox.selection_clear(0, tk.END)
            self.listbox.selection_set(index)
            self.listbox.see(index)
            self.run_selected()

    def set_text(self, text: str) -> None:
        self.text.config(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        self.text.insert("1.0", text)
        self.text.config(state=tk.DISABLED)

    def run_selected(self) -> None:
        sel = self.listbox.curselection()
        if not sel:
            return
        job = self.jobs[sel[0]]
        self.run_button.config(state=tk.DISABLED)
        self.status.set(f"running {job} ...")
        threading.Thread(target=self.worker, args=(job,), daemon=True).start()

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
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                  text=True)
        except OSError as exc:
            self.q.put(("error", str(exc)))
            return
        result_path, chr_path = mr.find_results(out_root, stem)
        if result_path is None or not result_path.is_file():
            self.q.put(("error",
                        "result.json not found\n" + proc.stdout[-2000:] +
                        proc.stderr[-2000:]))
            return
        result = json.loads(result_path.read_text(encoding="utf-8"))
        text = ""
        png = None
        if chr_path is not None and chr_path.is_file():
            png, text = mr.render_chr(
                chr_path, ROOT / "reports" / f"gui-{stem}.png")
        self.q.put(("done", result, text, png))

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
        _, result, text, png = item
        status = result.get("status", "?")
        cycles = result.get("cycles", "?")
        retired = result.get("retired", "?")
        rtl_s = result.get("rtl_s", "?")
        self.status.set(
            f"{status}  cycles={cycles}  retired={retired}  rtl_s={rtl_s}"
            + (f"  АЦПУ={png}" if png else ""))
        self.set_text(text if text else "(no printer output)")
        self.root.after(100, self.poll)


def main() -> int:
    hybrid = mr.default_hybrid()
    if not hybrid.is_file():
        print(f"hybrid exe not found: {hybrid}", file=sys.stderr)
        return 2
    root = tk.Tk()
    App(root, hybrid)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
