#!/usr/bin/env python3
"""Summarise a nextpnr-himbaechel Gowin place-and-route run as Markdown.

The input is the JSON written by ``--report`` plus the matching nextpnr log
(``--log``).  nextpnr's JSON report contains the utilisation buckets and the
per-clock fmax; the log is used for the device string, warning/error counts and
a fallback fmax if a report has no timing section.

This is a reporting helper, not a timing sign-off tool.  A positive/negative
``WNS`` is simply the difference between the JSON constraint period and the
JSON achieved period; read ``docs/pnr-flow.md`` for the flow caveats.

Examples::

    python tools/pnr_report.py --report report.json --log pnr.log \
        --device GW5AT-LV60PG484AC1/I0 --seed 1 --beta 0.8

    python tools/pnr_report.py \
        --report r05.json --log l05.log --beta 0.5 \
        --report r08.json --log l08.log --beta 0.8 \
        --seed 1 --device GW5AST-LV138PG484AC1/I0 --out summary.md
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable


# Canonical table name -> candidate nextpnr JSON utilisation keys.  The first
# key that is present with used > 0 wins; otherwise the first present key is
# used (so a real 0/3 PLL still shows as 0, not as "n/a").
UTIL_BUCKETS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("LUT4", ("LUT4",)),
    ("DFF", ("DFF", "DFFCE", "DFFPE")),
    ("BSRAM", ("BSRAM", "SP", "SPX9")),
    ("ALU", ("ALU",)),
    ("IOB", ("IOB",)),
    # GW5AST-138C uses MULTALU27X18 / MULT12X12 names; older reports may use
    # DSP or MULT18X18D.
    ("DSP", ("DSP", "MULTALU27X18", "MULT18X18D", "MULT18X18", "MULT12X12")),
    ("BUFG", ("BUFG", "DCC")),
    ("PLL", ("PLL", "PLLA", "PLLVR")),
)

DEVICE_RE = re.compile(r"Using uarch 'gowin' for device '([^']+)'")
LOG_FMAX_RE = re.compile(
    r"Max frequency for clock '([^']+)':\s*([0-9.]+)\s*MHz\s*"
    r"\((?:PASS|FAIL) at ([0-9.]+)\s*MHz\)"
)


def _as_float(value: Any) -> float | None:
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _fmt_int(value: float | None) -> str:
    if value is None:
        return "n/a"
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}"
    return f"{value:,.1f}"


def _fmt_util(bucket: tuple[float | None, float | None, str | None]) -> str:
    used, available, _alias = bucket
    if used is None and available is None:
        return "n/a"
    if used is None:
        return f"? / {_fmt_int(available)}"
    if available is None or available == 0:
        return _fmt_int(used)
    return f"{_fmt_int(used)} / {_fmt_int(available)} ({100.0 * used / available:.1f}%)"


def _pick_bucket(
    utilization: dict[str, Any], aliases: Iterable[str]
) -> tuple[float | None, float | None, str | None]:
    # nextpnr is case-sensitive for these keys, but being tolerant costs little.
    lookup = {str(key).upper(): (str(key), value) for key, value in utilization.items()}
    first_present: tuple[float | None, float | None, str | None] | None = None

    for alias in aliases:
        entry = lookup.get(alias.upper())
        if entry is None:
            continue
        key, raw = entry
        if not isinstance(raw, dict):
            continue
        used = _as_float(raw.get("used"))
        available = _as_float(raw.get("available"))
        candidate = (used, available, key)
        if first_present is None:
            first_present = candidate
        if used is not None and used > 0:
            return candidate

    return first_present or (None, None, None)


def _timing_from_report(report: dict[str, Any]) -> dict[str, Any] | None:
    fmax = report.get("fmax")
    entries: list[dict[str, Any]] = []
    if isinstance(fmax, dict):
        for clock, item in fmax.items():
            if not isinstance(item, dict):
                continue
            achieved = _as_float(item.get("achieved"))
            constraint = _as_float(item.get("constraint"))
            if achieved is None or constraint is None:
                continue
            if achieved <= 0 or constraint <= 0:
                continue
            entries.append(
                {
                    "clock": str(clock),
                    "fmax": achieved,
                    "target": constraint,
                    "wns": 1000.0 / constraint - 1000.0 / achieved,
                }
            )
    if not entries:
        return None
    return min(entries, key=lambda entry: entry["wns"])


def _timing_from_log(text: str) -> dict[str, Any] | None:
    # nextpnr can print intermediate timing after placement and again after
    # routing.  The last match is the final routed result.
    last: dict[str, Any] | None = None
    for match in LOG_FMAX_RE.finditer(text):
        clock, achieved_s, target_s = match.groups()
        achieved = float(achieved_s)
        target = float(target_s)
        if achieved <= 0 or target <= 0:
            continue
        last = {
            "clock": clock,
            "fmax": achieved,
            "target": target,
            "wns": 1000.0 / target - 1000.0 / achieved,
        }
    return last


def _log_counts(text: str) -> tuple[int, int, int]:
    warnings = 0
    errors = 0
    hold_lines = 0
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"(?i)^warning\b", stripped):
            warnings += 1
        elif re.match(r"(?i)^error\b", stripped):
            errors += 1
        if re.search(r"(?i)\bhold\b", stripped):
            hold_lines += 1
    return warnings, errors, hold_lines


def _split_values(value: str | None, count: int) -> list[str]:
    if not value:
        return [""] * count
    parts = [part.strip() for part in value.split(",") if part.strip()]
    if not parts:
        return [""] * count
    if len(parts) == 1:
        return parts * count
    if len(parts) < count:
        return parts + [""] * (count - len(parts))
    return parts[:count]


def _fmt_num(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _fmt_signed(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.2f}"


def _critical_path(report: dict[str, Any]) -> str:
    paths = report.get("critical_paths")
    if not isinstance(paths, list) or not paths:
        return ""
    first = paths[0]
    if not isinstance(first, dict):
        return ""
    start = first.get("from")
    end = first.get("to")
    if start and end:
        return f"{start} -> {end}"
    return ""


def build_summary(
    reports: list[Path],
    logs: list[Path | None],
    *,
    device: str = "",
    seeds: str = "",
    betas: str = "",
    title: str = "nextpnr-himbaechel P&R report",
) -> tuple[str, list[dict[str, Any]]]:
    if not reports:
        raise ValueError("at least one --report is required")

    seed_values = _split_values(seeds, len(reports))
    beta_values = _split_values(betas, len(reports))

    # Pad missing logs with None.  Extra logs are ignored.
    log_values: list[Path | None] = list(logs) + [None] * len(reports)
    log_values = log_values[: len(reports)]

    rows: list[dict[str, Any]] = []
    notes: list[str] = []

    for index, report_path in enumerate(reports):
        report_path = Path(report_path)
        if not report_path.is_file():
            raise FileNotFoundError(f"report JSON not found: {report_path}")
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read report JSON {report_path}: {exc}") from exc
        if not isinstance(report, dict):
            raise ValueError(f"report JSON is not an object: {report_path}")

        log_path = log_values[index]
        log_text = ""
        if log_path is not None and Path(log_path).is_file():
            log_text = Path(log_path).read_text(encoding="utf-8", errors="replace")

        utilization = report.get("utilization")
        if not isinstance(utilization, dict):
            utilization = {}

        buckets = {
            name: _pick_bucket(utilization, aliases)
            for name, aliases in UTIL_BUCKETS
        }

        timing = _timing_from_report(report)
        if timing is None and log_text:
            timing = _timing_from_log(log_text)

        warnings: int | None = None
        errors: int | None = None
        hold_lines = 0
        log_device = ""
        if log_text:
            warnings, errors, hold_lines = _log_counts(log_text)
            match = DEVICE_RE.search(log_text)
            if match:
                log_device = match.group(1)

        row = {
            "device": device or log_device or "n/a",
            "seed": seed_values[index] or "n/a",
            "beta": beta_values[index] or "n/a",
            "buckets": buckets,
            "timing": timing,
            "warnings": warnings,
            "errors": errors,
            "hold_lines": hold_lines,
            "critical_path": _critical_path(report),
            "report": str(report_path),
            "log": str(log_path) if log_path is not None else "",
        }
        rows.append(row)

        if hold_lines:
            notes.append(
                f"`{report_path.name}`: {hold_lines} log line(s) mention hold; "
                "see the nextpnr log and `docs/pnr-flow.md` caveats."
            )
        if row["critical_path"]:
            notes.append(f"`{report_path.name}` worst path: {row['critical_path']}")

    header = (
        "| Device | Seed | Beta | LUT4 | DFF | BSRAM | ALU | IOB | DSP | BUFG | PLL "
        "| fmax (MHz) | Target (MHz) | WNS (ns) | Warnings | Errors |"
    )
    separator = (
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    )

    lines = [f"## {title}", "", header, separator]
    for row in rows:
        timing = row["timing"] or {}
        util_cells = [
            _fmt_util(row["buckets"][name]) for name, _aliases in UTIL_BUCKETS
        ]
        lines.append(
            "| "
            + " | ".join(
                [
                    str(row["device"]),
                    str(row["seed"]),
                    str(row["beta"]),
                    *util_cells,
                    _fmt_num(timing.get("fmax")),
                    _fmt_num(timing.get("target")),
                    _fmt_signed(timing.get("wns")),
                    "n/a" if row["warnings"] is None else str(row["warnings"]),
                    "n/a" if row["errors"] is None else str(row["errors"]),
                ]
            )
            + " |"
        )

    lines.extend(
        [
            "",
            "- `fmax` is the worst achieved clock in the JSON report; "
            "`WNS = 1000 / target - 1000 / fmax` (ns).",
            "- `n/a` means the bucket is absent from this report/device, or no log was supplied.",
            "- `Warnings`/`Errors` count log lines beginning with `Warning:`/`ERROR:`.",
            "- GW5AST-138C DSP buckets may be reported as `MULTALU27X18` or `MULT12X12`; "
            "the table uses the first populated candidate.",
        ]
    )
    if notes:
        lines.append("")
        lines.extend(f"- {note}" for note in notes)

    return "\n".join(lines) + "\n", rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report",
        action="append",
        required=True,
        type=Path,
        help="nextpnr --report JSON (repeat for a beta/seed sweep)",
    )
    parser.add_argument(
        "--log",
        action="append",
        default=[],
        type=Path,
        help="matching nextpnr --log file (repeat in the same order)",
    )
    parser.add_argument("--device", default="", help="device string for the table")
    parser.add_argument(
        "--seed", default="", help="seed or comma-separated seeds for each report"
    )
    parser.add_argument(
        "--beta", default="", help="beta or comma-separated betas for each report"
    )
    parser.add_argument("--title", default="nextpnr-himbaechel P&R report")
    parser.add_argument("--out", type=Path, default=None, help="write Markdown here")
    args = parser.parse_args(argv)

    try:
        markdown, _rows = build_summary(
            list(args.report),
            list(args.log),
            device=args.device,
            seeds=args.seed,
            betas=args.beta,
            title=args.title,
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(markdown, encoding="utf-8", newline="\n")
        print(f"wrote {args.out}")
    else:
        print(markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
