#!/usr/bin/env python3
"""Documentation governance checks for the BESM-6 RTL tree.

Three checks keep ``docs/`` honest without rewriting it:

* **root-doc budget** — the set of ``docs/*.md`` is frozen in
  ``docs/doc-budget.json``.  A new per-milestone report must be merged into the
  canonical layer and the budget updated deliberately.
* **decision ledger** — every ``D<n>`` row in ``docs/roadmap.md`` §15 has a
  unique id, a known status and evidence links that resolve.
* **documented run counts** — every ``<n> ran`` claim in the root docs is one
  of the runs recorded in ``docs/status.json`` (typos and stale copies fail).

Usage::

    python -X utf8 tools/docs_lint.py --check
    python -X utf8 tools/docs_lint.py --write-budget   # after a merge/rename

Exit code 0 means all checks pass.  This is documentation plumbing; it does not
claim verification, synthesis or timing closure.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]

BUDGET = Path("docs") / "doc-budget.json"
ROADMAP = Path("docs") / "roadmap.md"
STATUS = Path("docs") / "status.json"

DECISION_ROW = re.compile(r"^\|\s*(D\d+)\s*\|")
DECISION_LINK = re.compile(r"\]\(([^)]+)\)")
RAN_COUNT = re.compile(r"(?<![\d.,])(\d[\d ]{0,5})\s+ran\b")
ALLOWED_STATUS = ("принято", "provisional", "отложено", "отклонено", "заменено")


def _root_docs(root: Path) -> list[str]:
    return sorted(path.name for path in (root / "docs").glob("*.md"))


def budget_problems(root: Path = ROOT) -> list[str]:
    path = root / BUDGET
    if not path.is_file():
        return [f"{BUDGET} missing; run tools/docs_lint.py --write-budget"]
    data = json.loads(path.read_text(encoding="utf-8"))
    expected = set(data.get("files", []))
    actual = set(_root_docs(root))
    problems: list[str] = []
    for name in sorted(actual - expected):
        problems.append(
            f"docs/{name}: new root document is not in {BUDGET}; merge it into "
            f"a canonical layer or add it to the budget deliberately")
    for name in sorted(expected - actual):
        problems.append(
            f"docs/{name}: listed in {BUDGET} but missing; update the budget "
            f"after the merge/delete")
    return problems


def decision_problems(root: Path = ROOT) -> list[str]:
    path = root / ROADMAP
    if not path.is_file():
        return [f"{ROADMAP} missing"]
    problems: list[str] = []
    seen: set[str] = set()
    rows = 0
    for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1):
        match = DECISION_ROW.match(line)
        if not match:
            continue
        rows += 1
        decision_id = match.group(1)
        cells = line.split("|")
        if len(cells) < 6:
            problems.append(
                f"roadmap.md:{number}: {decision_id} row has fewer than 5 columns")
            continue
        status = cells[3].strip()
        evidence = cells[5].strip()
        if decision_id in seen:
            problems.append(f"roadmap.md:{number}: duplicate decision id {decision_id}")
        seen.add(decision_id)
        if not status.startswith(ALLOWED_STATUS):
            problems.append(
                f"roadmap.md:{number}: {decision_id} has unknown status {status!r}")
        for raw in DECISION_LINK.findall(evidence):
            link = raw.strip()
            if link.startswith(("http://", "https://", "#")):
                continue
            target = link.split("#", 1)[0]
            candidates = ((root / "docs" / target), (root / target))
            if not any(candidate.is_file() for candidate in candidates):
                problems.append(
                    f"roadmap.md:{number}: {decision_id} evidence link does not "
                    f"resolve: {link}")
    if rows == 0:
        problems.append("roadmap.md: no decision rows (D<n>) found in §15")
    return problems


def run_count_problems(root: Path = ROOT) -> list[str]:
    data = json.loads((root / STATUS).read_text(encoding="utf-8"))
    known = {int(value) for value in data["tests"]["known_ran_values"]}
    paths = [root / "README.md", root / "AGENTS.md"]
    paths.extend(sorted((root / "docs").glob("*.md")))
    problems: list[str] = []
    for path in paths:
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), start=1):
            for raw in RAN_COUNT.findall(line):
                value = int(raw.replace(" ", ""))
                if value not in known:
                    problems.append(
                        f"{relative}:{number}: undocumented run count "
                        f"{value} ran; add it to docs/status.json "
                        f"tests.known_ran_values or fix the number")
    return problems


def write_budget(root: Path = ROOT) -> list[str]:
    path = root / BUDGET
    data = {
        "canonical_target": 14,
        "note": (
            "Заморозка корневого набора docs/*.md. Новый root-документ "
            "допустим только после слияния в канонический слой; если файл "
            "добавляется намеренно, обновите этот список в том же коммите. "
            "Цель — 14 канонических слоёв, см. docs/README.md."),
        "files": _root_docs(root),
    }
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
    return list(data["files"])


def all_problems(root: Path = ROOT) -> list[str]:
    return (budget_problems(root) + decision_problems(root)
            + run_count_problems(root))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="run all checks (default)")
    parser.add_argument("--write-budget", action="store_true",
                        help="snapshot the current docs/*.md set into "
                             "docs/doc-budget.json")
    args = parser.parse_args(argv)

    if args.write_budget:
        files = write_budget()
        print(f"wrote {BUDGET} with {len(files)} root documents")
        return 0

    problems = all_problems()
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        print(f"docs lint: {len(problems)} problem(s)", file=sys.stderr)
        return 1
    print("docs lint: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
