#!/usr/bin/env python3
"""Fast interactive .dub menu for the hybrid Verilator machine.

The full 640x480 video RTL is a screenshot path, not an interactive test loop.
This runner keeps the CPU on the fast hybrid Verilator model, lets the user
pick a .dub from a text menu, runs it through tools/dub_regression.py
(--hybrid-exe), and renders the RTL *64 printer stream to a PNG "АЦПУ"
printout.  The menu/display is code-rendered text, not pixel RTL.

The SD/FAT menu RTL remains the signoff path (tools/prove_menu_job_run.py);
this runner is the fast CPU/test cycle.

Examples::

    python -X utf8 verilator/hybrid/menu_runner.py
    python -X utf8 verilator/hybrid/menu_runner.py --job assem
    python -X utf8 verilator/hybrid/menu_runner.py --list
    python -X utf8 verilator/hybrid/menu_runner.py --job assem --decode auto

The interactive games in ``examples/games`` (``2048`` and friends) read
keyboard input and never halt, so they are deliberately not part of
``DEFAULT_JOBS``.  When the hybrid keyboard path lands they run through the
same ``--job`` option; their text (E71/unit 54, KOI-7) needs ``--decode koi7``
(or ``auto``).  The board-top SD/FAT card is built with
``verilator/fpga_like/make_card.py``.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
import gost_decode  # noqa: E402
import koi7_decode  # noqa: E402

# Text-stream decoders for the .chr / АЦПУ stream.  ``gost`` is the *64
# printer default; ``koi7`` is the E71/unit-54 terminal path used by the
# interactive games in examples/games (2048 and friends); ``auto`` picks one
# per stream (see koi7_decode.detect_encoding).
DECODE_CHOICES = ("gost", "koi7", "auto")

DEFAULT_JOBS = [
    "examples/assem.dub",
    "examples/algol.dub",
    "examples/forex.dub",
    "examples/fortran.dub",
    "examples/pascal.dub",
    "examples/ftn.dub",
    "examples/bemsh.dub",
    "examples/b/hello.dub",
    "examples/b/fibonacci.dub",
    "examples/dhrystone-baseline.dub",
    "examples/dhrystone-baseline-ftn.dub",
    "examples/dhrystone-num1-ftn.dub",
    "examples/dhrystone-num10-ftn.dub",
]


def default_hybrid() -> Path:
    local = ROOT / "verilator" / "hybrid" / "dist" / "Vbesm6_machine_tb.exe"
    if local.is_file():
        return local
    return Path(tempfile.gettempdir()) / "opencode" / "vlmachine" / "hybrid-D" / \
        "build" / "Vbesm6_machine_tb.exe"


def decode_chr_text(data: bytes, decode: str = "gost") -> tuple[str, str]:
    """Decode a raw ``char_o`` stream; return ``(text, resolved_mode)``.

    *decode* is ``gost`` (default, ``*64`` printer), ``koi7`` (E71/unit 54
    terminal, used by ``examples/games/2048.dub``) or ``auto`` (per-stream
    heuristic).  Invalid modes raise ``ValueError``.
    """
    mode = (decode or "gost").strip().lower()
    if mode not in DECODE_CHOICES:
        raise ValueError(f"unknown decode mode {decode!r}; "
                         f"expected one of {', '.join(DECODE_CHOICES)}")
    if mode == "auto":
        mode = koi7_decode.detect_encoding(data)
    if mode == "koi7":
        return koi7_decode.decode_bytes(data), mode
    return gost_decode.decode_bytes(data), "gost"


def render_chr(chr_path: Path, png_path: Path,
               decode: str = "gost") -> tuple[Path, str]:
    from PIL import Image, ImageDraw, ImageFont

    text, mode = decode_chr_text(chr_path.read_bytes(), decode)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
    for old, new in {"\u2260": "!=", "\u2019": "'", "\u2032": "'",
                     "\u25c7": "?", "\ufeff": "", "\u00a0": " "}.items():
        text = text.replace(old, new)
    lines = text.split("\n")
    while lines and lines[-1] == "":
        lines.pop()
    if not lines:
        lines = [""]
    maxlen = max(len(line) for line in lines)
    font = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 16)
    header_font = ImageFont.truetype(r"C:\Windows\Fonts\consolab.ttf", 18)
    footer_font = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", 12)
    cw = int(font.getlength("M"))
    lh = 21
    margin = 34
    header_h = 54
    width = margin * 2 + cw * max(maxlen, 40)
    height = margin * 2 + header_h + lh * len(lines) + 24
    img = Image.new("RGB", (width, height), (252, 252, 248))
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, width - 1, height - 1), outline=(180, 180, 170))
    draw.text((margin, margin - 4),
              "БЭСМ-6 · АЦПУ · hybrid Verilator · code-rendered",
              font=header_font, fill=(20, 20, 20))
    y = margin + header_h
    for line in lines:
        draw.text((margin, y), line, font=font, fill=(10, 10, 10))
        y += lh
    draw.text((margin, height - margin + 2),
              f"{chr_path.name} · {len(lines)} строк · {len(text)} символов"
              f" · {mode.upper()}",
              font=footer_font, fill=(110, 110, 110))
    png_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(png_path)
    return png_path, text


def find_results(run_root: Path, stem: str) -> tuple[Path | None, Path | None]:
    runs = sorted(run_root.glob("run-*"), key=lambda p: p.stat().st_mtime)
    if not runs:
        return None, None
    run = runs[-1]
    for candidate in (run / stem, run / f"examples_{stem}"):
        if candidate.is_dir():
            return candidate / "result.json", candidate / "rtl-output.chr"
    for result in run.glob("*/result.json"):
        if stem.lower() in str(result).lower():
            return result, result.parent / "rtl-output.chr"
    return None, None


def run_job(job: str, hybrid: Path, maxc: int, decode: str = "gost") -> int:
    stem = Path(job).stem
    out_root = Path(tempfile.gettempdir()) / "opencode" / (
        f"fast-menu-{time.strftime('%Y%m%d-%H%M%S')}-{stem}")
    cmd = [
        sys.executable, "-X", "utf8", str(TOOLS / "dub_regression.py"),
        "--out-root", str(out_root),
        "--hybrid-exe", str(hybrid),
        "--only", stem,
        "--jobs", "1",
        "--maxc", str(maxc),
    ]
    print("+ " + " ".join(cmd))
    print(f"running {job} ...", flush=True)
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode not in (0, 1):
        print(f"runner failed: exit {proc.returncode}", file=sys.stderr)
        return proc.returncode

    result_path, chr_path = find_results(out_root, stem)
    if result_path is None or not result_path.is_file():
        print("result.json not found", file=sys.stderr)
        return 2
    result = json.loads(result_path.read_text(encoding="utf-8"))
    print("\n--- result ---")
    for key in ("status", "cycles", "retired", "rtl_s", "peak_mb",
                "reason", "state", "mem", "dout"):
        if key in result:
            print(f"{key:10s} {result[key]}")
    print(f"run dir    {result_path.parent}")

    if chr_path is not None and chr_path.is_file():
        png = ROOT / "reports" / f"fast-menu-{stem}.png"
        render_chr(chr_path, png, decode=decode)
        print(f"АЦПУ       {png}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hybrid-exe", default=str(default_hybrid()))
    parser.add_argument("--job", default=None,
                        help="run one job (stem or path) and exit")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--decode", choices=DECODE_CHOICES, default="gost",
                        help="АЦПУ text decoder: gost (default, *64 printer), "
                             "koi7 (E71/unit 54, e.g. 2048) or auto")
    parser.add_argument("--maxc", type=int, default=40_000_000)
    args = parser.parse_args(argv)

    hybrid = Path(args.hybrid_exe)
    if not hybrid.is_file():
        print(f"hybrid exe not found: {hybrid}", file=sys.stderr)
        return 2
    if args.list:
        for i, job in enumerate(DEFAULT_JOBS, 1):
            print(f"{i:2d}  {job}")
        return 0
    if args.job:
        return run_job(args.job, hybrid, args.maxc, decode=args.decode)

    while True:
        print("\n=== BESM-6 fast test menu (hybrid Verilator, CPU-only) ===")
        for i, job in enumerate(DEFAULT_JOBS, 1):
            print(f"{i:2d}  {job}")
        print(" q  exit")
        choice = input("select: ").strip().lower()
        if choice in ("q", "quit", "exit", ""):
            return 0
        try:
            index = int(choice) - 1
        except ValueError:
            print("enter a number")
            continue
        if not 0 <= index < len(DEFAULT_JOBS):
            print("out of range")
            continue
        run_job(DEFAULT_JOBS[index], hybrid, args.maxc, decode=args.decode)


if __name__ == "__main__":
    raise SystemExit(main())
