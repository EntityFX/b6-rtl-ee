"""Tests for the read-only physical/procurement BOM delta tool."""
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

import chip_budget  # noqa: E402
import tools.physical_bom_delta as delta  # noqa: E402


def _snapshot_tree(paths):
    """Capture file sizes/mtimes under paths, ignoring __pycache__."""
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


def _planning_total(include_assoc: bool) -> int:
    rows = chip_budget.machine_blocks(include_assoc=include_assoc, ram_words=32768)
    logic = sum(x[1] for x in rows)
    ffs = sum(x[2] for x in rows)
    alu = sum(x[3] for x in rows)
    ram = sum(x[5] for x in rows)
    rom = sum(x[6] for x in rows)
    chips = chip_budget.pack(logic, ffs, alu, 32768, ram, rom)
    return sum(chips.values())


class PhysicalBomDeltaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not delta.BOM_JSON.exists():
            raise unittest.SkipTest("generated reports/bom.json not installed")
        cls.status = delta.collect()
        cls.report = delta.report(cls.status)

    def test_collect_is_deterministic(self):
        self.assertEqual(delta.collect(), self.status)
        self.assertEqual(delta.collect(), delta.collect())

    def test_report_is_deterministic(self):
        self.assertEqual(delta.report(self.status), self.report)
        self.assertEqual(delta.report(), delta.report())

    def test_explicit_nand_bom_numbers_and_sources(self):
        explicit = self.status["explicit_nand_bom"]
        self.assertEqual(explicit["source"], "reports/bom.json")
        self.assertEqual(explicit["sections_used"], 47953)
        self.assertEqual(explicit["packages"], 12003)
        self.assertEqual(explicit["spare_sections"], 59)
        self.assertEqual(explicit["explicit_netlist_blocks"], 33)
        self.assertEqual(len(explicit["explicit_netlist_block_ids"]), 33)
        self.assertEqual(explicit["package_part"], "K155LA3")
        self.assertEqual(explicit["sections_per_package"], 4)
        self.assertIn("reports/bom.json", self.report)
        for number in ("47953", "12003", "59", "33"):
            self.assertIn(number, self.report)

    def test_planning_estimates_with_sources(self):
        planning = self.status["planning_full_machine_estimates"]
        self.assertEqual(planning["source_primary"], "chips/chip_budget.py")
        self.assertEqual(planning["source_doc"], "docs/archive/bom-planning.md")
        modes = {m["id"]: m for m in planning["modes"]}
        self.assertEqual(modes["no_assoc"]["total_packages"], 5789)
        self.assertEqual(modes["with_assoc_buffers"]["total_packages"], 8380)
        # Cross-check against live chip_budget computation (same sourced logic).
        self.assertEqual(modes["no_assoc"]["total_packages"], _planning_total(False))
        self.assertEqual(
            modes["with_assoc_buffers"]["total_packages"], _planning_total(True)
        )
        for mode in planning["modes"]:
            self.assertIn("chips/chip_budget.py", mode["source"])
        self.assertIn("5789", self.report)
        self.assertIn("8380", self.report)
        self.assertIn("chips/chip_budget.py", self.report)
        self.assertIn("docs/archive/bom-planning.md", self.report)

    def test_missing_for_physical_categories_present_and_sourced(self):
        missing = self.status["missing_for_physical_bom"]
        titles = [item["title"] for item in missing]
        self.assertIn("Паспорта/pinout и B-verified evidence", titles)
        self.assertIn(
            "Register storage package selection (2027 bits inventory-only)", titles
        )
        self.assertIn("ROM type/contents", titles)
        self.assertIn("Carry-select mux", titles)
        self.assertIn("Connectors / power / cooling / PCB", titles)
        self.assertIn("Clock tree / fan-out", titles)
        self.assertIn("D4 host-free hardware", titles)
        for item in missing:
            self.assertTrue(item["source"])
            self.assertIn("docs/archive/bom-planning.md", item["source"])
        self.assertIn("docs/d4-hardware-os-boot-groundwork.md", self.report)
        self.assertIn("Missing for physical/procurement BOM", self.report)

    def test_no_new_numbers_policy_and_scope(self):
        self.assertIn("not a physical/procurement BOM", self.status["scope"])
        self.assertIn("reports/bom.json", self.status["no_new_numbers_policy"])
        self.assertIn("chips/chip_budget.py", self.status["no_new_numbers_policy"])

    def test_no_file_writes_during_collect_report_and_cli(self):
        watch = [SIM / "tools", SIM / "tests", SIM / "chips", SIM / "docs", SIM / "reports"]
        before = _snapshot_tree(watch)
        status = delta.collect()
        _ = delta.report(status)
        _ = delta.report()
        buf = io.StringIO()
        with redirect_stdout(buf):
            delta.main([])
        text_out = buf.getvalue()
        self.assertIn("47953", text_out)
        self.assertIn("5789", text_out)
        buf = io.StringIO()
        with redirect_stdout(buf):
            delta.main(["--json"])
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload["schema"], delta.SCHEMA)
        after = _snapshot_tree(watch)
        self.assertEqual(before, after)

    def test_json_output_is_deterministic(self):
        buf1 = io.StringIO()
        buf2 = io.StringIO()
        with redirect_stdout(buf1):
            delta.main(["--json"])
        with redirect_stdout(buf2):
            delta.main(["--json"])
        self.assertEqual(buf1.getvalue(), buf2.getvalue())
        payload = json.loads(buf1.getvalue())
        self.assertEqual(payload, self.status)


if __name__ == "__main__":
    unittest.main()
