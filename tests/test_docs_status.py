"""Documentation status contract.

``docs/status.json`` is the single source for the documented status numbers.
The generated ``docs/status.md`` and the README status block must match it, and
the documentation lints (root-doc budget, decision ledger, documented run
counts) must pass.

These tests are pure Python and belong to the fast CI subset.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import docs_lint  # noqa: E402
import docs_status  # noqa: E402

LEVEL_VOCABULARY = (
    "verified",
    "measured",
    "estimate",
    "projection",
    "not claimed",
)


class GeneratedStatusTests(unittest.TestCase):
    def test_status_files_are_current(self):
        stale = docs_status.stale_files(ROOT)
        self.assertEqual(
            stale, [],
            "generated status is stale; run: "
            "python -X utf8 tools/docs_status.py --write")

    def test_readme_markers_are_present(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(docs_status.BEGIN, readme)
        self.assertIn(docs_status.END, readme)

    def test_status_json_uses_documented_levels(self):
        data = docs_status.load(ROOT)
        levels = {
            "functional_gate": data["functional_gate"]["level"],
            "pipeline": data["pipeline"]["level"],
            "paged_mmu": data["paged_mmu"]["level"],
            "area": data["area"]["level"],
            "formal": data["formal"]["level"],
            "verilator_lint": data["verilator_lint"]["level"],
            "tests.full": data["tests"]["full"]["level"],
        }
        for name, level in levels.items():
            self.assertTrue(
                level.startswith(LEVEL_VOCABULARY),
                f"{name}: level {level!r} is outside the evidence vocabulary")

    def test_functional_gate_is_13_of_13(self):
        gate = docs_status.load(ROOT)["functional_gate"]
        self.assertEqual(gate["passed"], gate["total"])


class DocsLintTests(unittest.TestCase):
    def test_root_doc_budget_is_frozen(self):
        self.assertEqual(docs_lint.budget_problems(ROOT), [])

    def test_decision_ledger_is_consistent(self):
        self.assertEqual(docs_lint.decision_problems(ROOT), [])

    def test_documented_run_counts_are_known(self):
        self.assertEqual(docs_lint.run_count_problems(ROOT), [])


if __name__ == "__main__":
    unittest.main()
