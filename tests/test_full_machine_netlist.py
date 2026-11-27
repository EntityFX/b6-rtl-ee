"""Tests for the full-machine block registry (explicit + logical + gaps)."""
from pathlib import Path
import copy
import json
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import full_machine_netlist as registry  # noqa: E402
import machine_netlist  # noqa: E402
import register_netlist  # noqa: E402
from netlist import Circuit  # noqa: E402

# Measured explicit rows: nand, packages, depth, circuits, status.
EXPLICIT = {
    "decode": (33, 9, 3, 1, "integrated"),
    "supervisor": (261, 66, 12, 1, "integrated"),
    "pipeline": (35, 9, 10, 1, "integrated"),
    "microcode": (93, 24, 18, 1, "observe-only"),
    "uvu": (534, 134, 16, 1, "observe-only"),
    "alu": (468, 117, 108, 1, "integrated"),
    "memory_mapping": (563, 141, 11, 1, "integrated"),
    "address": (300, 75, 40, 1, "integrated"),
    "fetch": (303, 77, 38, 2, "integrated"),
    "sequential_register6": (32, 8, 5, 1, "separate"),
    "floating": (1129, 284, 31, 3, "separate"),
    "control_store_decoder_netlist": (12006, 3002, 32, 1, "separate"),
    "protection_decision_netlist": (1122, 281, 38, 1, "separate"),
    "memory_arbiter_netlist": (496, 124, 136, 1, "separate"),
    "interrupt_delivery_netlist": (332, 83, 18, 1, "separate"),
    "extracode_decode_netlist": (648, 162, 34, 1, "separate"),
    "instruction_event_netlist": (3830, 958, 125, 1, "separate"),
    "interrupt_controller_netlist": (3025, 757, 47, 1, "separate"),
    "pipeline_control_netlist": (830, 208, 39, 1, "separate"),
    "memory_refresh_netlist": (233, 59, 35, 1, "separate"),
    "clock_reset_netlist": (335, 84, 41, 1, "separate"),
    "error_control_netlist": (1345, 337, 43, 1, "separate"),
    "timer_block_netlist": (706, 177, 49, 1, "separate"),
    "console_io_netlist": (1888, 472, 30, 1, "separate"),
    "memory_buffers_netlist": (1198, 300, 83, 1, "separate"),
    "panel_block_netlist": (1824, 456, 78, 1, "separate"),
    "hardware_io_path_netlist": (1657, 415, 40, 1, "separate"),
    "event_loop_netlist": (547, 137, 49, 1, "separate"),
    "extracode_dispatch_netlist": (1312, 328, 38, 1, "separate"),
    "mass_storage_netlist": (1657, 415, 78, 1, "separate"),
    "uvu_transfer_netlist": (2094, 524, 56, 1, "separate"),
    "floating_arithmetic_netlist": (2733, 684, 194, 1, "separate"),
    "vcore_netlist": (4384, 1096, 132, 1, "separate"),
}
EXPECTED_TOTAL_NAND = 47953
EXPECTED_TOTAL_PACKAGES = 12003
EXPECTED_UNUSED_SECTIONS = 59
EXPECTED_MAX_DEPTH = 194
EXPECTED_CIRCUITS = 36

EXPLICIT_STATUS_COUNTS = {
    "integrated": 7,
    "observe-only": 2,
    "separate": 24,
}
STATUS_COUNTS = {
    "integrated": 7,
    "observe-only": 2,
    "separate": 24,
    "logical": 19,
    "no-netlist": 16,
}

LOGICAL_IDS = {
    "uvu_transfer",
    "block_io",
    "decoder",
    "floating_arithmetic",
    "register_map",
    "machine_core",
    "drum",
    "vcore",
    "candidate_models",
    "timer_block",
    "clock_reset",
    "error_control",
    "memory_refresh",
    "pipeline_control",
    "console_io",
    "disk_format",
    "memory_buffers",
    "panel_block",
    "hardware_io_path",
    "event_loop",
    "interrupt_controller",
    "extracode_dispatch",
    "dub_coverage",
    "control_store",
    "control_store_equivalence",
    "instruction_event",
    "protection",
    "memory_subsystem",
    "mass_storage",
    "control_store_equivalence",
    "protection_equivalence",
    "memory_subsystem_equivalence",
    "instruction_event_equivalence",
    "hardware_io_profile",
    "interrupt_delivery",
    "full_machine_netlist",
}
EXPECTED_IDS = set(EXPLICIT) | LOGICAL_IDS

REQUIRED_FIELDS = {
    "id", "owner", "gates", "packages", "status", "tests", "unmodelled",
    "covered_by", "covers",
}

# Deterministic row-order: follows collect() logical-row order.
EXPECTED_COVERAGE = {
    "uvu_transfer": "uvu_transfer_netlist",
    "floating_arithmetic": "floating_arithmetic_netlist",
    "vcore": "vcore_netlist",
    "timer_block": "timer_block_netlist",
    "clock_reset": "clock_reset_netlist",
    "error_control": "error_control_netlist",
    "memory_refresh": "memory_refresh_netlist",
    "pipeline_control": "pipeline_control_netlist",
    "console_io": "console_io_netlist",
    "memory_buffers": "memory_buffers_netlist",
    "panel_block": "panel_block_netlist",
    "hardware_io_path": "hardware_io_path_netlist",
    "event_loop": "event_loop_netlist",
    "interrupt_controller": "interrupt_controller_netlist",
    "extracode_dispatch": "extracode_dispatch_netlist",
    "control_store": "control_store_decoder_netlist",
    "instruction_event": "instruction_event_netlist",
    "protection": "protection_decision_netlist",
    "memory_subsystem": "memory_arbiter_netlist",
    "mass_storage": "mass_storage_netlist",
    "interrupt_delivery": "interrupt_delivery_netlist",
}


def _resource_packages(resources):
    if "packages" in resources:
        return resources["packages"]
    return resources["quad_nand_packages"]


def _walk_strings(value):
    """Yield every string in a JSON-like structure, skipping live Circuits."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _walk_strings(child)


class CollectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = registry.collect()
        cls.by_id = {row["id"]: row for row in cls.rows}

    def test_all_expected_blocks_exactly_once(self):
        self.assertEqual(len(self.rows), len(EXPECTED_IDS))
        self.assertEqual(set(self.by_id), EXPECTED_IDS)
        ids = [row["id"] for row in self.rows]
        self.assertEqual(len(ids), len(set(ids)))
        modules = [row["module"] for row in self.rows]
        self.assertEqual(len(modules), len(set(modules)))

    def test_explicit_counts_match_expected_guards(self):
        for block_id, (nand, packages, depth, circuits, status) in EXPLICIT.items():
            with self.subTest(block=block_id):
                row = self.by_id[block_id]
                self.assertTrue(row["has_netlist"])
                self.assertEqual(row["netlist"], "explicit")
                self.assertEqual(row["gates"], nand)
                self.assertEqual(row["nand_gates"], nand)
                self.assertEqual(row["packages"], packages)
                self.assertEqual(row["depth"], depth)
                self.assertEqual(len(row["circuits"]), circuits)
                self.assertEqual(row["status"], status)

    def test_explicit_rows_use_real_fresh_circuits(self):
        for block_id in EXPLICIT:
            with self.subTest(block=block_id):
                row = self.by_id[block_id]
                self.assertTrue(row["circuits"])
                for circuit in row["circuits"]:
                    self.assertIsInstance(circuit, Circuit)
                parts = [circuit.resources() for circuit in row["circuits"]]
                self.assertEqual(
                    row["gates"], sum(part["nand_gates"] for part in parts))
                self.assertEqual(
                    row["packages"],
                    sum(_resource_packages(part) for part in parts))
                self.assertEqual(
                    row["depth"], max(part["max_logic_depth"] for part in parts))
                self.assertEqual(
                    row["unused_nand_sections"],
                    row["packages"] * registry.SECTIONS_PER_PACKAGE
                    - row["gates"])

    def test_explicit_totals_match_machine_netlist(self):
        explicit = [row for row in self.rows if row["has_netlist"]]
        self.assertEqual(len(explicit), len(EXPLICIT))
        self.assertEqual(
            sum(row["gates"] for row in explicit), EXPECTED_TOTAL_NAND)
        self.assertEqual(
            sum(row["packages"] for row in explicit),
            EXPECTED_TOTAL_PACKAGES)
        source = machine_netlist.collect()
        self.assertEqual(len(source), len(explicit))
        self.assertEqual(
            sum(entry["nand_gates"] for entry in source), EXPECTED_TOTAL_NAND)
        self.assertEqual(
            sum(entry["packages"] for entry in source),
            EXPECTED_TOTAL_PACKAGES)

    def test_logical_rows_hold_no_gate_data(self):
        logical = [row for row in self.rows if not row["has_netlist"]]
        self.assertEqual(len(logical), len(LOGICAL_IDS))
        for row in logical:
            with self.subTest(block=row["id"]):
                self.assertEqual(row["netlist"], "none")
                self.assertFalse(row["has_netlist"])
                self.assertIsNone(row["gates"])
                self.assertIsNone(row["nand_gates"])
                self.assertIsNone(row["packages"])
                self.assertIsNone(row["depth"])
                self.assertIsNone(row["unused_nand_sections"])
                self.assertEqual(row["circuits"], ())
                self.assertIn(row["status"], {"logical", "no-netlist"})

    def test_rows_have_required_fields_and_evidence(self):
        for row in self.rows:
            with self.subTest(block=row["id"]):
                self.assertLessEqual(REQUIRED_FIELDS, set(row))
                self.assertIsInstance(row["id"], str)
                self.assertTrue(row["id"])
                self.assertIsInstance(row["owner"], str)
                self.assertTrue(row["owner"])
                self.assertIsInstance(row["tests"], list)
                self.assertTrue(row["tests"])
                self.assertIsInstance(row["unmodelled"], list)
                self.assertTrue(row["unmodelled"])
                self.assertTrue(row["notes"])
                self.assertTrue(row["title"])
                self.assertIn(row["status"], registry.STATUSES)
                self.assertIn(row["netlist"], registry.NETLIST_KINDS)
                self.assertIsInstance(row["has_netlist"], bool)
                self.assertTrue(row["covered_by"] is None
                                or isinstance(row["covered_by"], str))
                self.assertTrue(row["covers"] is None
                                or isinstance(row["covers"], str))

    def test_owner_lists_are_consistent(self):
        for row in self.rows:
            with self.subTest(block=row["id"]):
                self.assertIsInstance(row["owners"], list)
                self.assertTrue(row["owners"])
                if row["has_netlist"]:
                    source = {entry["id"]: entry
                              for entry in machine_netlist.collect()}[row["id"]]
                    expected = (list(source["owners"]) if source["owners"]
                                else ["reference"])
                    self.assertEqual(row["owners"], expected)
                    self.assertEqual(row["owner"], expected[0])
                else:
                    self.assertEqual(row["owners"], [row["owner"]])

    def test_modules_and_tests_exist_on_disk(self):
        for row in self.rows:
            with self.subTest(block=row["id"]):
                module_path = SIM / (row["module"].replace(".", "/") + ".py")
                self.assertTrue(module_path.is_file(), module_path)
                for test in row["tests"]:
                    self.assertTrue((SIM / test).is_file(), test)

    def test_statuses_are_declared_and_never_verified(self):
        for row in self.rows:
            with self.subTest(block=row["id"]):
                self.assertIn(row["status"], registry.STATUSES)
                self.assertNotEqual(row["status"], "verified")
                self.assertNotIn("verified", row)
                for text in _walk_strings(row):
                    self.assertNotIn("verified", text.lower())

    def test_collect_is_fresh_and_does_not_mutate_module_state(self):
        without_before = copy.deepcopy(machine_netlist.BLOCKS_WITHOUT_NETLIST)
        first = registry.collect()
        first[0]["gates"] = -1
        first[0]["nand_gates"] = -1
        first[0]["packages"] = -1
        first[0]["tests"].append("tests/tampered.py")
        second = registry.collect()
        self.assertEqual(second[0]["gates"], 33)
        self.assertEqual(second[0]["packages"], 9)
        self.assertEqual(second[0]["tests"], ["tests/test_decode_block.py",
                                              "tests/test_block_integration.py"])
        self.assertEqual(
            machine_netlist.BLOCKS_WITHOUT_NETLIST, without_before)
        self.assertEqual(registry.summary(second)["nand_gates"],
                         EXPECTED_TOTAL_NAND)

    def test_machine_netlist_is_not_modified_by_collection(self):
        before = machine_netlist.summary()
        registry.collect()
        after = machine_netlist.summary()
        self.assertEqual(after, before)

    def test_floating_ids_are_disambiguated(self):
        explicit = self.by_id["floating"]
        logical = self.by_id["floating_arithmetic"]
        self.assertEqual(explicit["module"], "chips.floating_block")
        self.assertEqual(logical["module"], "chips.floating")
        self.assertEqual(logical["source_id"], "floating")
        self.assertTrue(explicit["has_netlist"])
        self.assertFalse(logical["has_netlist"])


class SummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = registry.collect()
        cls.summary = registry.summary(cls.rows)

    def test_totals_are_the_explicit_netlist_only(self):
        self.assertEqual(self.summary["nand_gates"], EXPECTED_TOTAL_NAND)
        self.assertEqual(self.summary["total_nand_gates"],
                         EXPECTED_TOTAL_NAND)
        self.assertEqual(self.summary["packages"], EXPECTED_TOTAL_PACKAGES)
        self.assertEqual(self.summary["total_packages"],
                         EXPECTED_TOTAL_PACKAGES)
        self.assertEqual(
            self.summary["unused_nand_sections"], EXPECTED_UNUSED_SECTIONS)
        self.assertEqual(self.summary["max_logic_depth"], EXPECTED_MAX_DEPTH)
        self.assertEqual(self.summary["circuits"], EXPECTED_CIRCUITS)
        self.assertEqual(self.summary["blocks"], len(EXPECTED_IDS))
        self.assertEqual(self.summary["explicit_blocks"], len(EXPLICIT))
        self.assertEqual(self.summary["logical_blocks"], len(LOGICAL_IDS))

    def test_totals_equal_manual_sum_of_explicit_rows(self):
        explicit = [row for row in self.rows if row["has_netlist"]]
        self.assertEqual(
            self.summary["nand_gates"],
            sum(row["gates"] for row in explicit))
        self.assertEqual(
            self.summary["packages"],
            sum(row["packages"] for row in explicit))
        # Logical rows contribute no numeric gate or package field at all.
        self.assertTrue(all(row["gates"] is None
                            for row in self.rows if not row["has_netlist"]))

    def test_status_counts_cover_every_block(self):
        self.assertEqual(self.summary["status_counts"], STATUS_COUNTS)
        self.assertEqual(sum(self.summary["status_counts"].values()),
                         len(self.rows))
        self.assertEqual(self.summary["explicit_status_counts"],
                         EXPLICIT_STATUS_COUNTS)
        self.assertEqual(
            sum(self.summary["explicit_status_counts"].values()),
            len(EXPLICIT))

    def test_netlist_counts(self):
        self.assertEqual(self.summary["netlist_counts"],
                         {"explicit": 33, "none": 35})

    def test_gaps_list_every_non_netlist_block(self):
        self.assertEqual(len(self.summary["gaps"]), len(LOGICAL_IDS))
        self.assertEqual(set(self.summary["gaps"]), LOGICAL_IDS)
        detail = self.summary["gap_detail"]
        self.assertEqual(detail["count"], len(LOGICAL_IDS))
        self.assertEqual(set(detail["blocks_without_explicit_netlist"]),
                         LOGICAL_IDS)
        self.assertEqual(detail["no_test_blocks"], [])
        self.assertGreater(detail["unmodelled_count"], 0)
        self.assertEqual(detail["register_open"],
                         self.summary["register_storage"]["open"])

    def test_unmodelled_aggregate_is_unique_and_honest(self):
        texts = self.summary["unmodelled"]
        self.assertTrue(texts)
        self.assertEqual(texts, sorted(set(texts)))
        self.assertTrue(all(isinstance(text, str) and text
                            for text in texts))
        self.assertNotIn("verified", json.dumps(
            {"unmodelled": texts}, ensure_ascii=False).lower())

    def test_register_storage_is_not_a_package_count(self):
        rows = register_netlist.collect()
        section = self.summary["register_storage"]
        self.assertEqual(section["count"], len(rows))
        self.assertEqual(section["storage_bits"],
                         sum(row["storage_bits"] for row in rows))
        self.assertIsNone(section["packages"])
        self.assertIsNone(section["gates"])
        self.assertFalse(section["counted_in_totals"])
        self.assertEqual(sum(section["status_counts"].values()), len(rows))
        self.assertEqual(
            set(section["status_counts"]), set(register_netlist.STATUSES))
        self.assertEqual(
            section["open"],
            [row["id"] for row in rows
             if row["status"] != register_netlist.CLOSED_STATUS])

    def test_summary_is_repeatable_and_accepts_rows(self):
        self.assertEqual(registry.summary(self.rows), self.summary)
        self.assertEqual(registry.summary(), self.summary)


class CoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = registry.collect()
        cls.by_id = {row["id"]: row for row in cls.rows}
        cls.summary = registry.summary(cls.rows)

    def test_coverage_mapping_matches_expected(self):
        actual = {
            row["id"]: row["covered_by"]
            for row in self.rows
            if row.get("covered_by") is not None
        }
        self.assertEqual(actual, EXPECTED_COVERAGE)
        reverse = {
            row["id"]: row["covers"]
            for row in self.rows
            if row.get("covers") is not None
        }
        self.assertEqual(reverse, {v: k for k, v in EXPECTED_COVERAGE.items()})

    def test_covered_rows_remain_honest_non_explicit_inventory(self):
        for logical_id, netlist_id in EXPECTED_COVERAGE.items():
            with self.subTest(logical=logical_id, netlist=netlist_id):
                logical = self.by_id[logical_id]
                netlist = self.by_id[netlist_id]
                self.assertFalse(logical["has_netlist"])
                self.assertEqual(logical["netlist"], "none")
                self.assertIsNone(logical["gates"])
                self.assertIsNone(logical["nand_gates"])
                self.assertIsNone(logical["packages"])
                self.assertIsNone(logical["depth"])
                self.assertIsNone(logical["unused_nand_sections"])
                self.assertEqual(logical["circuits"], ())
                self.assertEqual(logical["covered_by"], netlist_id)
                self.assertIsNone(logical["covers"])
                self.assertIn(logical["status"], {"logical", "no-netlist"})

                self.assertTrue(netlist["has_netlist"])
                self.assertEqual(netlist["netlist"], "explicit")
                self.assertIsNotNone(netlist["gates"])
                self.assertIsNotNone(netlist["packages"])
                self.assertEqual(netlist["covers"], logical_id)
                self.assertIsNone(netlist["covered_by"])

    def test_uncovered_rows_have_null_coverage_fields(self):
        covered = set(EXPECTED_COVERAGE)
        covering = set(EXPECTED_COVERAGE.values())
        for row in self.rows:
            with self.subTest(block=row["id"]):
                if row["id"] in covered:
                    self.assertIsInstance(row["covered_by"], str)
                else:
                    self.assertIsNone(row["covered_by"])
                if row["id"] in covering:
                    self.assertIsInstance(row["covers"], str)
                else:
                    self.assertIsNone(row["covers"])

    def test_covered_rows_still_count_as_gaps_not_hardware(self):
        gaps = set(self.summary["gaps"])
        for logical_id in EXPECTED_COVERAGE:
            self.assertIn(logical_id, gaps)
            self.assertFalse(self.by_id[logical_id]["has_netlist"])
        detail = self.summary["gap_detail"]
        self.assertEqual(detail["covered_by_explicit_netlist"],
                         list(EXPECTED_COVERAGE.keys()))
        self.assertEqual(
            set(detail["uncovered_without_explicit_netlist"]),
            set(gaps) - set(EXPECTED_COVERAGE))
        self.assertEqual(
            len(detail["covered_by_explicit_netlist"])
            + len(detail["uncovered_without_explicit_netlist"]),
            detail["count"])

    def test_summary_netlist_coverage_section(self):
        coverage = self.summary["netlist_coverage"]
        self.assertEqual(
            coverage["pairs"],
            [{"logical": k, "netlist": v} for k, v in EXPECTED_COVERAGE.items()])
        self.assertEqual(coverage["covered_logical_blocks"],
                         len(EXPECTED_COVERAGE))
        self.assertEqual(
            coverage["uncovered_logical_blocks"],
            len(LOGICAL_IDS) - len(EXPECTED_COVERAGE))
        # Coverage metadata must not change explicit totals.
        self.assertEqual(self.summary["nand_gates"], EXPECTED_TOTAL_NAND)
        self.assertEqual(self.summary["packages"], EXPECTED_TOTAL_PACKAGES)

    def test_coverage_targets_exist_and_are_bidirectional(self):
        ids = set(self.by_id)
        for logical_id, netlist_id in EXPECTED_COVERAGE.items():
            self.assertIn(logical_id, ids)
            self.assertIn(netlist_id, ids)
            self.assertIs(self.by_id[logical_id]["has_netlist"], False)
            self.assertIs(self.by_id[netlist_id]["has_netlist"], True)
            self.assertEqual(self.by_id[logical_id]["covered_by"], netlist_id)
            self.assertEqual(self.by_id[netlist_id]["covers"], logical_id)


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = registry.collect()
        cls.summary = registry.summary(cls.rows)

    def test_create_only_deterministic_without_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "nested" / "full-machine.json"
            returned = registry.export(path)
            self.assertEqual(returned, path)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("timestamp", text.lower())
            self.assertNotIn("generated_at", text.lower())
            self.assertNotIn("verified", text.lower())
            document = json.loads(text)
            self.assertEqual(document["schema"], registry.SCHEMA)
            self.assertEqual(document["totals"]["nand_gates"],
                             EXPECTED_TOTAL_NAND)
            self.assertEqual(document["totals"]["packages"],
                             EXPECTED_TOTAL_PACKAGES)
            self.assertEqual(document["totals"]["blocks"], len(EXPECTED_IDS))
            self.assertEqual(document["totals"]["explicit_blocks"],
                             len(EXPLICIT))
            self.assertEqual(document["totals"]["logical_blocks"],
                             len(LOGICAL_IDS))
            self.assertEqual(document["status_counts"], STATUS_COUNTS)
            self.assertEqual(document["netlist_counts"],
                             {"explicit": 33, "none": 35})
            self.assertEqual(
                document["netlist_coverage"]["covered_logical_blocks"],
                len(EXPECTED_COVERAGE))
            self.assertEqual(len(document["blocks"]), len(EXPECTED_IDS))
            self.assertEqual({block["id"] for block in document["blocks"]},
                             EXPECTED_IDS)
            with self.assertRaises(FileExistsError):
                registry.export(path)
            self.assertEqual(path.read_text(encoding="utf-8"), text)

            other = root / "copy.json"
            registry.export(other)
            self.assertEqual(other.read_text(encoding="utf-8"), text)

    def test_export_matches_build_document(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "full-machine.json"
            registry.export(path)
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(document, registry.build_document(self.rows))

    def test_export_logical_rows_are_null_not_zero(self):
        document = registry.build_document(self.rows)
        logical = [block for block in document["blocks"]
                   if not block["has_netlist"]]
        self.assertEqual(len(logical), len(LOGICAL_IDS))
        for block in logical:
            with self.subTest(block=block["id"]):
                self.assertIsNone(block["gates"])
                self.assertIsNone(block["nand_gates"])
                self.assertIsNone(block["packages"])
                self.assertIsNone(block["depth"])
                self.assertIsNone(block["unused_nand_sections"])
                self.assertEqual(block["circuits"], [])
                self.assertIn(block["status"], {"logical", "no-netlist"})

    def test_export_does_not_mutate_rows_or_summary(self):
        expected = registry.summary(self.rows)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "full-machine.json"
            registry.export(path, self.rows)
        self.assertEqual(registry.summary(self.rows), expected)
        self.assertEqual(self.rows[0]["gates"], 33)


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = registry.collect()
        cls.text = registry.report(cls.rows)

    def test_report_contains_totals_status_and_gaps(self):
        text = self.text
        self.assertIn("BESM-6 full-machine block registry", text)
        self.assertIn(registry.SCHEMA, text)
        self.assertIn(str(EXPECTED_TOTAL_NAND), text)
        self.assertIn(str(EXPECTED_TOTAL_PACKAGES), text)
        self.assertIn("integrated=7", text)
        self.assertIn("observe-only=2", text)
        self.assertIn("separate=24", text)
        self.assertIn("logical=19", text)
        self.assertIn("no-netlist=16", text)
        self.assertIn("explicit=33", text)
        self.assertIn("none=35", text)
        self.assertIn("coverage:", text)
        self.assertIn(f"covered={len(EXPECTED_COVERAGE)}", text)
        self.assertIn("Gaps:", text)
        for block_id in ("uvu_transfer", "panel_block", "dub_coverage"):
            self.assertIn(block_id, text)
        self.assertIn("covered_by=uvu_transfer_netlist", text)
        self.assertIn("covers=uvu_transfer", text)
        self.assertIn("[covered_by uvu_transfer_netlist]", text)
        self.assertIn("[uncovered]", text)
        self.assertIn("Register storage inventory", text)
        self.assertIn("Unmodelled statements", text)
        self.assertIn("not zero-gate hardware", text)
        self.assertNotIn("timestamp", text.lower())
        self.assertNotIn("verified", text.lower())
        self.assertTrue(text.endswith("\n"))

    def test_report_accepts_supplied_rows(self):
        self.assertEqual(registry.report(self.rows), self.text)


if __name__ == "__main__":
    unittest.main()
