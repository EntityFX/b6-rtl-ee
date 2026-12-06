#!/usr/bin/env python3
"""Report the worst critical path from a nextpnr-himbaechel --report JSON.

nextpnr writes ``critical_paths`` as ``{from, to, path, delay}`` objects.  The
cell names are Yosys-autonamed chains (the original signal plus techmap
suffixes); the leading component before the first ``_LUT``/``_DFF``/``_ALU``/
``_MUX`` marker is usually the RTL signal.  This tool prints the endpoints, the
total delay, the longest logic stages and the Yosys source locations so the
limiting RTL can be identified without a GUI.

This is a reporting helper, not a timing sign-off tool.  It reads the same
``--report`` JSON that ``tools/pnr_report.py`` summarises.

Examples
--------
    python tools/pnr_critical_path.py --report r.json
    python tools/pnr_critical_path.py --report r.json --clock clk_soc --top 3
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# Strip the techmap suffix chain to recover the leading RTL-ish signal name.
_SUFFIX_RE = re.compile(r"_(?:LUT[0-9]|DFF|ALU|MUX2_LUT[0-9]|SUM|COUT|CIN).*$")


def _short(name: str, limit: int = 160) -> str:
    return name if len(name) <= limit else name[: limit - 3] + "..."


def _rtl_hint(cell: str) -> str:
    """Best-effort RTL signal hint from an autonamed cell name."""
    if not cell:
        return ""
    # Drop a leading top prefix such as "dut.".
    m = _SUFFIX_RE.search(cell)
    base = cell[: m.start()] if m else cell
    return base


def _fmt_delay(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.3f}"
    return "?"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", required=True, type=Path, help="nextpnr --report JSON")
    ap.add_argument("--clock", default=None, help="only show paths whose clock contains this")
    ap.add_argument("--top", type=int, default=3, help="number of paths to print (default 3)")
    ap.add_argument("--md", action="store_true", help="emit Markdown")
    args = ap.parse_args(argv)

    report = json.loads(args.report.read_text(encoding="utf-8"))

    fmax = report.get("fmax")
    if isinstance(fmax, dict):
        for clock, item in fmax.items():
            if isinstance(item, dict):
                print(
                    f"fmax {clock}: achieved={item.get('achieved')} "
                    f"constraint={item.get('constraint')}"
                )
            else:
                print(f"fmax {clock}: {item}")

    paths = report.get("critical_paths") or []
    if not isinstance(paths, list) or not paths:
        print("no critical_paths in report", file=sys.stderr)
        return 1

    def score(path: dict[str, Any]) -> float:
        delay = path.get("delay")
        return float(delay) if isinstance(delay, (int, float)) else 0.0

    paths = sorted(paths, key=score, reverse=True)
    shown = 0
    for path in paths:
        clock = str(path.get("clock") or path.get("to") or "")
        if args.clock and args.clock not in clock:
            continue
        shown += 1
        entries = path.get("path") or []
        logic = [e for e in entries if e.get("type") in ("logic", "setup")]
        print()
        if args.md:
            print(f"### Path {shown}: {clock}")
            print()
            print(f"- total delay: {_fmt_delay(path.get('delay'))} ns")
        else:
            print(f"=== path {shown}: clock={clock} delay={_fmt_delay(path.get('delay'))} ns ===")
            print(f"  from: {_short(str(path.get('from')))}")
            print(f"  to:   {_short(str(path.get('to')))}")
            print(f"  segments={len(entries)} logic/setup={len(logic)}")

        longest = sorted(logic, key=score, reverse=True)[:6]
        if args.md:
            print()
            print("| logic delay (ns) | cell / RTL hint |")
            print("|---:|---|")
        for entry in longest:
            cell = str((entry.get("to") or {}).get("cell", ""))
            if args.md:
                print(f"| {_fmt_delay(entry.get('delay'))} | `{_short(cell, 120)}` |")
            else:
                print(f"  logic {_fmt_delay(entry.get('delay'))} ns: {_short(cell)}")
                hint = _rtl_hint(cell)
                if hint and hint != cell:
                    print(f"      rtl hint: {hint}")
            for src in (entry.get("sources") or [])[:2]:
                print(f"      source: {src}")

        if entries:
            first, last = entries[0], entries[-1]
            print()
            print(f"  start cell: {_short(str((first.get('from') or {}).get('cell', '')), 200)}")
            print(f"  end cell:   {_short(str((last.get('to') or {}).get('cell', '')), 200)}")

        if shown >= max(1, args.top):
            break

    if shown == 0:
        print("no matching critical path", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
