"""Tests for the read-only B-logical status tool."""
from pathlib import Path
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

SIM = Path(__file__).resolve().parents[1]
CHIPS = SIM / "chips"
for path in (str(CHIPS), str(SIM)):
    if path not in sys.path:
        sys.path.insert(0, path)

import full_machine_netlist  # noqa: E402
import machine_netlist  # noqa: E402
import tools.b_logical_status as b_status  # noqa: E402


def _snapshot_tree(paths):
    """Capture file mtimes/sizes for files under paths, ignoring __pycache__."""
    snapshot = {}
    for base in paths:
        base = Path(base)
        if not base.exists():
            snapshot[str(base)] = None
            continue
        for root, dirs, files in os.walk(base):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            for name in files:
                full = Path(root) / name
                rel = str(full.relative_to(SIM))
                try:
                    st = full.stat()
                except FileNotFoundError:
                    snapshot[rel] = None
                else:
                    snapshot[rel] = (st.st_size, st.st_mtime_ns)
    return snapshot


class BLogicalStatusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.status = b_status.collect()
        cls.report = b_status.report(cls.status)
        cls.mn = machine_netlist.summary()
        cls.fm = full_machine_netlist.summary()

    def test_collect_is_deterministic(self):
        first = b_status.collect()
        second = b_status.collect()
        self.assertEqual(first, second)
        self.assertEqual(b_status.report(first), b_status.report(second))

    def test_report_is_deterministic(self):
        self.assertEqual(b_status.report(self.status), self.report)
        self.assertEqual(b_status.report(), b_status.report())

    def test_explicit_netlists_and_totals_from_real_registries(self):
        status = self.status
        self.assertEqual(status["explicit_netlists"]["count"], self.mn["blocks"])
        self.assertEqual(status["explicit_netlists"]["circuits"], self.mn["circuits"])
        self.assertEqual(status["explicit_netlists"]["status_counts"], self.mn["status_counts"])
        self.assertEqual(status["explicit_netlists"]["timing_status"], "unknown")
        self.assertIs(status["explicit_netlists"]["verified"], False)
        totals = status["machine_netlist_totals"]
        self.assertEqual(totals["blocks"], self.mn["blocks"])
        self.assertEqual(totals["circuits"], self.mn["circuits"])
        self.assertEqual(totals["nand_gates"], self.mn["nand_gates"])
        self.assertEqual(totals["packages"], self.mn["packages"])
        self.assertEqual(totals["unused_nand_sections"], self.mn["unused_nand_sections"])
        self.assertEqual(totals["max_logic_depth"], self.mn["max_logic_depth"])
        self.assertEqual(totals["status_counts"], self.mn["status_counts"])

    def test_coverage_mapping_v2_and_exceptions_are_precise(self):
        status = self.status
        eligible = status["b_logical_eligible"]
        gap = self.fm["gap_detail"]
        coverage = self.fm["netlist_coverage"]
        self.assertEqual(eligible["coverage_mapping"], "v2")
        self.assertEqual(eligible["covered"], len(gap["covered_by_explicit_netlist"]))
        self.assertEqual(eligible["uncovered"], len(gap["uncovered_without_explicit_netlist"]))
        self.assertEqual(eligible["total_gaps"], gap["count"])
        self.assertEqual(eligible["covered_ids"], gap["covered_by_explicit_netlist"])
        self.assertEqual(eligible["uncovered_ids"], gap["uncovered_without_explicit_netlist"])
        self.assertEqual(eligible["pairs"], coverage["pairs"])
        self.assertEqual(status["exceptions_without_own_netlist"],
                         gap["uncovered_without_explicit_netlist"])
        # Actual registry facts (be precise): 21 covered, 14 uncovered, 35 gaps.
        self.assertEqual(eligible["covered"], 21)
        self.assertEqual(eligible["uncovered"], 14)
        self.assertEqual(eligible["total_gaps"], 35)
        self.assertEqual(len(status["exceptions_without_own_netlist"]), 14)

    def test_report_contains_required_status_lines(self):
        text = self.report
        self.assertIn("B-verified: BLOCKED", text)
        self.assertIn("timing_status=unknown/verified=False", text)
        self.assertIn("B-logical eligible covered: 16/16", text)
        self.assertIn("coverage mapping v2", text.lower())
        self.assertIn("Exceptions/uncovered logical-no-netlist without own netlist:", text)
        for block_id in self.status["exceptions_without_own_netlist"]:
            self.assertIn(f"- {block_id}", text)
        self.assertIn("Machine netlist totals (machine_netlist.summary):", text)
        self.assertIn(f"nand_gates={self.mn['nand_gates']}", text)
        self.assertIn(f"packages={self.mn['packages']}", text)

    def test_no_file_writes_during_collect_report_and_cli(self):
        watch = [SIM / "tools", SIM / "tests", SIM / "chips", SIM / "docs"]
        before = _snapshot_tree(watch)
        # collect/report
        status = b_status.collect()
        _ = b_status.report(status)
        _ = b_status.report()
        # CLI main in text and json modes
        buf = io.StringIO()
        with redirect_stdout(buf):
            b_status.main([])
        text_out = buf.getvalue()
        self.assertIn("B-verified: BLOCKED", text_out)
        buf = io.StringIO()
        with redirect_stdout(buf):
            b_status.main(["--json"])
        json_out = json.loads(buf.getvalue())
        self.assertEqual(json_out["schema"], b_status.SCHEMA)
        after = _snapshot_tree(watch)
        self.assertEqual(before, after)

    def test_json_output_is_deterministic(self):
        buf1 = io.StringIO()
        buf2 = io.StringIO()
        with redirect_stdout(buf1):
            b_status.main(["--json"])
        with redirect_stdout(buf2):
            b_status.main(["--json"])
        self.assertEqual(buf1.getvalue(), buf2.getvalue())
        payload = json.loads(buf1.getvalue())
        self.assertEqual(payload, self.status)


if __name__ == "__main__":
    unittest.main()
