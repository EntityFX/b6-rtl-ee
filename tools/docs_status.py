#!/usr/bin/env python3
"""Generate the status page and the README status block from docs/status.json.

``docs/status.json`` is the single source of truth for the numbers that used to
be copied into ``README.md``, ``AGENTS.md``, ``docs/verification.md`` and
``docs/release-checklist.md``.  This tool renders the human-readable view.

Usage::

    python -X utf8 tools/docs_status.py --check   # CI: fail if stale
    python -X utf8 tools/docs_status.py --write   # regenerate files

Only stdlib is used.  ``--write`` preserves the line endings of every file it
touches and rewrites only the block between the markers.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]

BEGIN = ("<!-- docs-status:begin: generated from docs/status.json by "
         "tools/docs_status.py; do not edit by hand -->")
END = "<!-- docs-status:end -->"

STATUS_JSON = Path("docs") / "status.json"
STATUS_MD = Path("docs") / "status.md"
README = Path("README.md")


class MarkerError(RuntimeError):
    """The README markers are missing or out of order."""


def load(root: Path = ROOT) -> dict:
    return json.loads((root / STATUS_JSON).read_text(encoding="utf-8"))


def fmt_int(value: int) -> str:
    return f"{int(value):,}".replace(",", " ")


def fmt_mhz(value: float) -> str:
    text = f"{float(value):.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",")


def fmt_mm2(value: float) -> str:
    return f"{float(value):.3f}".replace(".", ",")


def _newline(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _replace_block(text: str, inner: str) -> str:
    start = text.find(BEGIN)
    end = text.find(END)
    if start < 0 or end < 0 or end < start:
        raise MarkerError(
            f"README markers not found or out of order: {BEGIN!r} ... {END!r}")
    newline = _newline(text)
    block = (BEGIN + newline + inner.replace("\n", newline)
             + newline + END)
    return text[:start] + block + text[end + len(END):]


def render_readme_block(data: dict) -> str:
    gate = data["functional_gate"]
    pipeline = data["pipeline"]
    mmu = data["paged_mmu"]
    ooc138 = next(item for item in data["ooc"] if item["device"] == "GW5AST-138C")
    timing = data["timing"]
    area = data["area"]
    by_config = {item["config"].split(" (")[0]: item for item in timing}
    baseline = by_config["baseline FPU"]
    two_stage = by_config["2-stage FPU fast path"]
    fifo = by_config["+ index-order fetch FIFO"]
    grouped = by_config["+ grouped slow FPU"]
    branches = "; ".join(f"**{gate['passed']}/{gate['total']}** на {b}"
                         for b in pipeline["branches"][1:])
    return "\n".join([
        "| Направление | Статус |",
        "|---|---|",
        f"| Hosted `.dub` (golden) | **{gate['passed']}/{gate['total']} PASS exact** |",
        f"| Pipeline `.dub` | **{gate['passed']}/{gate['total']} PASS exact** "
        f"({pipeline['branches'][0]}); {branches} |",
        f"| Paged MMU | {mmu['checks']} проверок + directed FPGA smoke |",
        f"| FPGA-профили | {data['profiles']} |",
        f"| OOC fit pipeline-ядра (OSS) | **{fmt_mhz(ooc138['fmax_mhz'])} МГц**, "
        f"{fmt_int(ooc138['lut4'])} LUT4, {fmt_int(ooc138['ff'])} FF на "
        f"{ooc138['device']} ({ooc138['scope']}, экспериментальный CST; **не** golden Tang top) |",
        f"| Timing ECP5-85F | **{fmt_mhz(baseline['fmax_mhz'])}** baseline; "
        f"**{fmt_mhz(two_stage['fmax_mhz'])}** 2-stage FPU; "
        f"**{fmt_mhz(fifo['fmax_mhz'])}** index-order FIFO; "
        f"**{fmt_mhz(grouped['fmax_mhz'])} МГц** grouped slow FPU¹ |",
        f"| Площадь Sky130 HD | **{fmt_mm2(area['mm2'])} мм²**, "
        f"{fmt_int(area['cells'])} cells (без timing) |",
        f"| 33 / 77 МГц | **цели**, не достигнуты |",
        f"| Native OS boot | **{data['native_os_boot']}** |",
    ])


def render_status_md(data: dict) -> str:
    gate = data["functional_gate"]
    pipeline = data["pipeline"]
    mmu = data["paged_mmu"]
    tests = data["tests"]
    full = tests["full"]
    fast = tests["fast_ci"]
    area = data["area"]
    formal = data["formal"]
    lint = data["verilator_lint"]
    lines: list[str] = [
        "# Статус (сгенерировано)",
        "",
        "> **Не редактировать вручную.** Файл собирает `tools/docs_status.py` из",
        "> [`status.json`](status.json). Правка: изменить JSON, затем",
        "> `python -X utf8 tools/docs_status.py --write`. CI проверяет",
        "> соответствие через `python -X utf8 tools/docs_status.py --check`.",
        "",
        f"**Снимок:** {data['snapshot_date']}.",
        f"`verified={str(data['verified']).lower()}`, "
        f"`hardwareOsBootProven={str(data['hardware_os_boot_proven']).lower()}`, "
        f"`timingStatus={data['timing_status']}`.",
        "",
        "Метки уровней: verified / measured / estimate / projection / not claimed.",
        "",
        "## Функциональный гейт",
        "",
        "| Проверка | Результат | Уровень | Источник |",
        "|---|---:|---|---|",
        f"| {gate['suite']} | **{gate['passed']}/{gate['total']} PASS exact** "
        f"({gate['date']}) | {gate['level']} | `{gate['reference']}` |",
        f"| Pipeline `.dub` | **{gate['passed']}/{gate['total']}** "
        f"({pipeline['branches'][0]}, {pipeline['branches'][1]}, "
        f"{pipeline['branches'][2]}); CPI {pipeline['cpi_pre_fpu_split']} / "
        f"{pipeline['cpi_fpu_div_pack']} | {pipeline['level']} | "
        f"`{pipeline['reference']}` |",
        f"| Paged MMU | **{mmu['checks']}** проверок + **{mmu['pytest']}** pytest | "
        f"{mmu['level']} | `{mmu['reference']}` |",
        "",
        "## Тесты",
        "",
        "| Прогон | Результат | Дата | Источник |",
        "|---|---:|---|---|",
        f"| Полный `unittest discover` | **{full['ran']} ran, {full['status']}, "
        f"{full['skipped']} skipped**, {full['failures']} failures, "
        f"{full['duration_s']} с | {full['date']} | `docs/verification.md` §0.1 |",
        f"| Fast CI | **{fast['ran']} ran, {fast['skipped']} skipped** | "
        f"{fast.get('date', '—')} | `{fast.get('source', 'AGENTS.md')}` |",
        "",
        "> Полный прогон — датированный документированный снимок; fast CI —",
        "> измеренный локальный прогон `tools/ci_run.py --mode fast`.",
        "> Исторические прогоны (348/345 ran, старый fast CI 24 ran) сохраняются",
        "> в документах как датированные снимки и не являются текущим статусом.",
        "",
        "## Частота (ECP5-85F, block-level OOC)",
        "",
        "| Конфигурация | fmax | Уровень |",
        "|---|---:|---|",
    ]
    for item in data["timing"]:
        value = f"**{fmt_mhz(item['fmax_mhz'])} МГц**"
        if "range_mhz" in item:
            value += f" ({item['range_mhz']})"
        lines.append(f"| {item['config']} | {value} | measured |")
    lines += [
        "",
        "33 МГц и 77 МГц — **цели**, не результаты. Board fmax не измерен.",
        "",
        "## OOC fit ядра",
        "",
        "| Scope | LUT4 | FF | fmax | Уровень |",
        "|---|---:|---:|---:|---|",
    ]
    for item in data["ooc"]:
        lines.append(
            f"| {item['device']} {item['scope']} | {fmt_int(item['lut4'])} | "
            f"{fmt_int(item['ff'])} | **{fmt_mhz(item['fmax_mhz'])} МГц** | "
            f"{item['level']} |")
    lines += [
        "",
        "## Площадь и формальные проверки",
        "",
        "| Метрика | Значение | Уровень |",
        "|---|---|---|",
        f"| {area['scope']} | **{fmt_mm2(area['mm2'])} мм²**, "
        f"{fmt_int(area['cells'])} cells | {area['level']} |",
        f"| Formal | {formal['tasks']} задач: {formal['pass']} PASS, "
        f"{formal['unknown']} UNKNOWN, {formal['expected_fail']} ожидаемых FAIL | "
        f"{formal['level']} |",
        f"| Verilator lint | **{lint['warnings']}** предупреждений | "
        f"{lint['level']} |",
        "",
        "## Что не заявляется",
        "",
    ]
    lines += [f"- {item}" for item in data["non_claims"]]
    lines += [
        "",
        "Полные границы и evidence — [`verification.md`](verification.md) §0 и",
        "[`README.md`](../README.md).",
        "",
    ]
    return "\n".join(lines)


def expected_readme(root: Path, data: dict) -> str:
    text = (root / README).read_bytes().decode("utf-8")
    return _replace_block(text, render_readme_block(data))


def expected_status_md(data: dict) -> str:
    return render_status_md(data)


def stale_files(root: Path = ROOT) -> list[str]:
    data = load(root)
    stale: list[str] = []
    status_path = root / STATUS_MD
    expected = expected_status_md(data)
    current = (status_path.read_bytes().decode("utf-8")
               if status_path.is_file() else None)
    if current != expected:
        stale.append(str(STATUS_MD).replace("\\", "/"))
    try:
        if expected_readme(root, data) != (root / README).read_bytes().decode("utf-8"):
            stale.append("README.md")
    except MarkerError as exc:
        stale.append(f"README.md ({exc})")
    return stale


def write(root: Path = ROOT) -> list[str]:
    data = load(root)
    changed: list[str] = []

    status_path = root / STATUS_MD
    expected = expected_status_md(data)
    current = (status_path.read_bytes().decode("utf-8")
               if status_path.is_file() else None)
    if current != expected:
        status_path.write_bytes(expected.encode("utf-8"))
        changed.append(str(STATUS_MD).replace("\\", "/"))

    readme_path = root / README
    readme = readme_path.read_bytes().decode("utf-8")
    updated = expected_readme(root, data)
    if updated != readme:
        readme_path.write_bytes(updated.encode("utf-8"))
        changed.append("README.md")
    return changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true",
                       help="fail if generated files are stale (default)")
    group.add_argument("--write", action="store_true",
                       help="regenerate docs/status.md and the README block")
    args = parser.parse_args(argv)

    if args.write:
        changed = write()
        if changed:
            print("updated: " + ", ".join(changed))
        else:
            print("status files already current")
        return 0

    stale = stale_files()
    if stale:
        print("stale generated status: " + ", ".join(stale), file=sys.stderr)
        print("run: python -X utf8 tools/docs_status.py --write", file=sys.stderr)
        return 1
    print("docs status: current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
