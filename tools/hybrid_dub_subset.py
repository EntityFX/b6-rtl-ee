#!/usr/bin/env python3
"""Bounded hosted-hybrid ``.dub`` regression: render a table, optionally re-run.

Two modes:

* **render (default)** — read one or more ``summary.json`` files produced by
  ``tools/dub_regression.py`` and print a ``program / status / retired / cycles
  / CPI`` markdown table.  This is fully reproducible without re-simulating.
* **run (``--run``)** — invoke ``tools/dub_regression.py`` for a *bounded*
  subset against a prebuilt Verilator hybrid executable, then render the table
  from the resulting summary.

Scope and honesty notes:

* This is the **hosted** hybrid harness (full RTL CPU/bus/MMU + C++ media
  model).  It is **not** the native Dubna SoC and **not** a native OS boot.
* ``cycles`` from the hybrid path are **not cycle-accurate** (the DPI media
  service is a functional model), so ``CPI`` here is indicative only.
* Not media signoff: the Icarus full-RTL run remains the reference.

Usage::

    # Render the docs table from existing runs (no simulation):
    python -X utf8 tools/hybrid_dub_subset.py \\
        --summary runA/summary.json --summary runB/summary.json \\
        --markdown-out docs-fragment.md

    # Bounded re-run of a single job (keep the subset small):
    python -X utf8 tools/hybrid_dub_subset.py --run \\
        --hybrid-exe "%TEMP%\\opencode\\vlmachine\\hybrid-D\\build\\Vbesm6_machine_tb.exe" \\
        --only examples/assem.dub --sim-timeout 900 \\
        --out-root "%TEMP%\\opencode\\bg-hybrid-dub"

Exit code is 0 when every rendered job is PASS (or WITHIN_TOLERANCE); the
render-only mode returns 0 as long as the summaries parse.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DUB_REGRESSION = ROOT / "tools" / "dub_regression.py"
ACCEPTED = ("PASS", "WITHIN_TOLERANCE")


def _fingerprint(exe: Path) -> str | None:
    """Return the build fingerprint recorded next to the executable."""
    candidates = (exe.parent / "fingerprint.txt", exe.with_suffix(".fingerprint"))
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip() or None
    return None


def _load(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "jobs" not in data:
        raise ValueError(f"{path}: not a dub_regression summary (no 'jobs')")
    return data


def _cpi(retired, cycles) -> str:
    try:
        retired = int(retired)
        cycles = int(cycles)
    except (TypeError, ValueError):
        return "—"
    if retired <= 0 or cycles <= 0:
        return "—"
    return f"{cycles / retired:.3f}"


def _provenance(summary: dict, record: dict) -> str:
    run_dir = Path(summary.get("runDir", "?"))
    stamp = str(summary.get("generatedAt", "")).replace("T", " ")[:19]
    exe = (summary.get("config") or {}).get("hybridExe") or ""
    fp = _fingerprint(Path(exe)) if exe else None
    bits = [run_dir.name or "?", stamp or "?"]
    if fp:
        bits.append(f"fp={fp}")
    return " · ".join(bits)


def render(summaries: list[tuple[Path, dict]], with_provenance: bool) -> str:
    header = "| Программа | Статус | retired | cycles | CPI |"
    rule = "|---|---|---:|---:|---:|"
    if with_provenance:
        header += " Источник |"
        rule += "---|"
    lines = [header, rule]
    all_pass = True
    for _path, summary in summaries:
        for record in summary.get("jobs", []):
            status = str(record.get("status", "?"))
            if status not in ACCEPTED:
                all_pass = False
            row = (
                f"| `{record.get('dub') or record.get('name') or '?'}` "
                f"| **{status}** "
                f"| {record.get('retired', '—')} "
                f"| {record.get('cycles', '—')} "
                f"| {_cpi(record.get('retired'), record.get('cycles'))} |"
            )
            if with_provenance:
                row += f" {_provenance(summary, record)} |"
            lines.append(row)
    if not all_pass:
        lines.append("")
        lines.append("> Один или несколько прогонов не PASS — см. столбец «Статус».")
    return "\n".join(lines)


def run_subset(args: argparse.Namespace) -> Path:
    if not args.hybrid_exe:
        raise SystemExit("--run requires --hybrid-exe")
    exe = Path(args.hybrid_exe)
    if not exe.is_file():
        raise SystemExit(f"hybrid executable not found: {exe}")
    if not args.only:
        raise SystemExit("--run requires at least one --only <job>")
    if not args.out_root:
        raise SystemExit("--run requires --out-root")

    command = [
        sys.executable, "-X", "utf8", str(DUB_REGRESSION),
        "--out-root", str(args.out_root),
        "--hybrid-exe", str(exe),
        "--jobs", "1",
        "--sim-timeout", str(args.sim_timeout),
    ]
    if args.run_id:
        command += ["--run-id", args.run_id]
    for only in args.only:
        command += ["--only", only]
    for plusarg in args.plusarg or []:
        command += ["--plusarg", plusarg]

    print("run:", " ".join(command))
    process = subprocess.run(command, cwd=str(ROOT), text=True,
                             encoding="utf-8", errors="replace")
    if process.returncode not in (0, 1):
        raise SystemExit(f"dub_regression failed with exit {process.returncode}")
    # The summary path is printed as the last "summary: <path>" line.
    summary_path = None
    for line in reversed((process.stdout or "").splitlines()):
        if line.startswith("summary: "):
            summary_path = Path(line[len("summary: "):].strip())
            break
    if summary_path is None or not summary_path.is_file():
        raise SystemExit("could not locate summary.json from dub_regression output")
    return summary_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--summary", action="append", type=Path, default=[],
                        help="existing summary.json to render (repeatable)")
    parser.add_argument("--run", action="store_true",
                        help="run a bounded subset before rendering")
    parser.add_argument("--hybrid-exe", type=Path, default=None,
                        help="prebuilt Verilator hybrid executable")
    parser.add_argument("--only", action="append", default=[],
                        help="job filter passed to dub_regression (repeatable)")
    parser.add_argument("--out-root", type=Path, default=None,
                        help="root directory for a new run")
    parser.add_argument("--run-id", default=None, help="run directory name")
    parser.add_argument("--sim-timeout", type=float, default=900.0,
                        help="per-job RTL simulation timeout, seconds")
    parser.add_argument("--plusarg", action="append", default=[],
                        help="extra +plusarg for the RTL harness (repeatable)")
    parser.add_argument("--no-provenance", action="store_true",
                        help="omit the source column")
    parser.add_argument("--markdown-out", type=Path, default=None,
                        help="write the rendered table to this file")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    summaries: list[tuple[Path, dict]] = []

    if args.run:
        produced = run_subset(args)
        summaries.append((produced, _load(produced)))
    for path in args.summary:
        summaries.append((path, _load(path)))

    if not summaries:
        raise SystemExit("nothing to render: pass --summary and/or --run")
    if not args.out_root and not args.run and len(summaries) == 1:
        # suffix hint for the provenance column
        pass

    table = render(summaries, with_provenance=not args.no_provenance)
    print()
    print(table)
    if args.markdown_out:
        args.markdown_out.write_text(table + "\n", encoding="utf-8", newline="\n")
        print(f"\nmarkdown: {args.markdown_out}")

    failed = any(
        str(record.get("status")) not in ACCEPTED
        for _p, summary in summaries for record in summary.get("jobs", []))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
