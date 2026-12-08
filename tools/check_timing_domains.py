#!/usr/bin/env python3
"""Fail-closed per-domain timing gate for a nextpnr-himbaechel run.

Reads the nextpnr ``--report`` JSON and the matching ``--log`` and checks the
profile's expected clock table:

  * every required domain is present exactly once (missing/ambiguous -> fail);
  * the applied constraint period matches the profile (a global ``--freq``
    fallback shows the wrong period -> fail);
  * achieved fmax is reported for each domain (absent -> NOT CHECKED -> fail
    for the gate);
  * unexpected clock objects are listed for review.

Because nextpnr-himbaechel implements only ``create_clock`` (no generated
clocks, no clock groups), these clocks are independent: intra-domain paths are
checked with the declared period, inter-domain phase relationships are NOT
modeled.  The tool prints both sections separately.

Usage:
    python tools/check_timing_domains.py \
        --report r.json --log run.log --profile 8m33 --freq 8.333
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

# name, required period (ns), report/log name substrings
PROFILES: dict[str, list[tuple[str, float, tuple[str, ...]]]] = {
    "8m33": [
        ("clk_50m", 20.0, ("clk_50m",)),
        ("clk_pix", 40.0, ("pix_clk_q", "clk_pix")),
        ("clk_soc", 120.0, ("soc_clk_q", "clk_soc")),
    ],
    "16m67": [
        ("clk_50m", 20.0, ("clk_50m",)),
        ("clk_pix", 40.0, ("pix_clk_q", "clk_pix")),
        ("clk_soc", 60.0, ("soc_clk_q", "clk_soc")),
    ],
    "6m25": [
        ("clk_50m", 20.0, ("clk_50m",)),
        ("clk_pix", 40.0, ("pix_clk_q", "clk_pix")),
        ("clk_soc", 160.0, ("soc_clk_q", "clk_soc")),
    ],
    "5m": [
        ("clk_50m", 20.0, ("clk_50m",)),
        ("clk_pix", 40.0, ("pix_clk_q", "clk_pix")),
        ("clk_soc", 200.0, ("soc_clk_q", "clk_soc")),
    ],
    "25m": [
        ("clk_50m", 20.0, ("clk_50m",)),
        ("clk_pix_soc", 40.0, ("pix_clk_q", "clk_pix", "clk_soc")),
    ],
}

LOG_CLOCK_RE = re.compile(
    r"Max frequency for clock\s+'([^']+)':\s*([0-9.]+)\s*MHz\s*\((PASS|FAIL)\s+at\s+([0-9.]+)\s*MHz\)"
)


def _fmt(x: float | None) -> str:
    return "?" if x is None else f"{x:.3f}"


def _report_clocks(report: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    fmax = report.get("fmax")
    if isinstance(fmax, dict):
        for name, item in fmax.items():
            if isinstance(item, dict):
                achieved = item.get("achieved")
                constraint = item.get("constraint")
            else:
                achieved, constraint = item, None
            out.append({"name": str(name), "achieved": achieved, "constraint": constraint, "source": "report"})
    return out


def _log_clocks(log: str) -> list[dict[str, Any]]:
    out = []
    for m in LOG_CLOCK_RE.finditer(log):
        out.append(
            {
                "name": m.group(1),
                "achieved": float(m.group(2)),
                "constraint": float(m.group(4)),
                "source": "log",
            }
        )
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--report", required=True, type=Path)
    ap.add_argument("--log", type=Path, default=None)
    ap.add_argument("--profile", required=True, choices=sorted(PROFILES))
    ap.add_argument("--freq", type=float, default=None, help="nextpnr --freq fallback (MHz)")
    args = ap.parse_args(argv)

    log_text = ""
    if args.log and args.log.is_file():
        log_text = args.log.read_text(encoding="utf-8", errors="replace")
    report = json.loads(args.report.read_text(encoding="utf-8"))
    clocks = _report_clocks(report)
    if log_text:
        clocks += _log_clocks(log_text)
    if not clocks:
        print("ERROR: no clocks in report/log", file=sys.stderr)
        return 1

    table = PROFILES[args.profile]
    used: set[int] = set()
    failures = 0
    rows = []
    for domain, period, matches in table:
        hits = [c for c in clocks if any(s in c["name"] for s in matches)]
        # Merge report/log duplicates by name.  The report stores
        # 8.333333 and the log prints 8.33, so exact (name, constraint)
        # dedup would mark the same clock "ambiguous".  Prefer the entry
        # with a numeric constraint, and the report over the log.
        uniq: dict[str, dict] = {}
        for c in hits:
            prev = uniq.get(c["name"])
            if prev is None:
                uniq[c["name"]] = c
                continue
            def _score(x: dict) -> tuple[bool, bool]:
                return (isinstance(x.get("constraint"), (int, float)),
                        x.get("source") == "report")
            if _score(c) > _score(prev):
                uniq[c["name"]] = c
        hits = list(uniq.values())
        for c in hits:
            used.add(id(c))
        if not hits:
            rows.append((domain, period, None, None, None, "NOT CHECKED", "domain absent"))
            failures += 1
            continue
        if len(hits) > 1:
            rows.append((domain, period, None, None, None, "NOT CHECKED", "ambiguous: " + ", ".join(c["name"] for c in hits)))
            failures += 1
            continue
        c = hits[0]
        constr = c["constraint"]
        achieved = c["achieved"]
        applied_period = 1000.0 / constr if isinstance(constr, (int, float)) and constr else None
        if applied_period is None:
            rows.append((domain, period, None, achieved, None, "NOT CHECKED", "no applied constraint"))
            failures += 1
            continue
        if abs(applied_period - period) > 0.01:
            why = f"constraint {_fmt(applied_period)} ns != {period} ns"
            if args.freq and abs(constr - args.freq) < 1e-6:
                why += " (--freq fallback)"
            rows.append((domain, period, applied_period, achieved, None, "NOT CHECKED", why))
            failures += 1
            continue
        if not isinstance(achieved, (int, float)) or achieved <= 0:
            rows.append((domain, period, applied_period, None, None, "NOT CHECKED", "no achieved fmax"))
            failures += 1
            continue
        slack = applied_period - 1000.0 / achieved
        verdict = "PASS" if slack >= 0 else "FAIL"
        if verdict == "FAIL":
            failures += 1
        rows.append((domain, period, applied_period, achieved, slack, verdict, ""))

    extra = [
        c
        for c in clocks
        if not any(any(s in c["name"] for s in matches) for _, _, matches in table)
    ]
    print(f"profile {args.profile}: expected domains {len(table)}")
    print()
    print("| Domain | Required period (ns) | Applied constraint (ns) | Routed fmax (MHz) | Slack (ns) | Verdict | Note |")
    print("|---|---:|---:|---:|---:|---|---|")
    for domain, period, applied, achieved, slack, verdict, note in rows:
        print(f"| {domain} | {period:.3f} | {_fmt(applied)} | {_fmt(achieved)} | {_fmt(slack)} | {verdict} | {note} |")
    print()
    print("Inter-domain / extra clock objects (phase relationship NOT modeled by create_clock):")
    if extra:
        seen = set()
        for c in extra:
            key = (c["name"], c["constraint"])
            if key in seen:
                continue
            seen.add(key)
            print(f"  - {c['name']}: achieved={_fmt(c['achieved'])} constraint={_fmt(c['constraint'])} MHz")
    else:
        print("  - none")
    hold_count = 0
    if log_text:
        m = re.search(r"Info:\s+(\d+)\s+Hold/min time violations", log_text)
        if m:
            hold_count = int(m.group(1))
    print()
    print(f"hold/min violations: {hold_count}")
    if hold_count:
        failures += 1
    print(f"gate: {'FAIL' if failures else 'PASS'} ({failures} failure(s))")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
