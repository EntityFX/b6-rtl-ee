"""Tests for the explicit netlist registry of the BESM-6 machine blocks."""
from pathlib import Path
import copy
import json
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import machine_netlist as registry  # noqa: E402
from netlist import Circuit  # noqa: E402

EXPECTED = {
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
EXPECTED_STATUS_COUNTS = {
    "integrated": 7,
    "observe-only": 2,
    "separate": 24,
}


def _resource_packages(resources):
    if "packages" in resources:
        return resources["packages"]
    return resources["quad_nand_packages"]


class RegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blocks = registry.collect()
        cls.by_id = {entry["id"]: entry for entry in cls.blocks}

    def test_expected_block_ids(self):
        self.assertEqual(set(self.by_id), set(EXPECTED))
        self.assertEqual(len(self.blocks), len(EXPECTED))

    def test_real_counts_match_expected_guards(self):
        for block_id, (nand, packages, depth, circuits, status) in EXPECTED.items():
            with self.subTest(block=block_id):
                entry = self.by_id[block_id]
                self.assertEqual(entry["nand_gates"], nand)
                self.assertEqual(entry["packages"], packages)
                self.assertEqual(entry["depth"], depth)
                self.assertEqual(len(entry["circuits"]), circuits)
                self.assertEqual(entry["status"], status)

    def test_counts_match_block_resources(self):
        for entry in self.blocks:
            with self.subTest(block=entry["id"]):
                resources = entry["block"].resources()
                self.assertEqual(entry["nand_gates"], resources["nand_gates"])
                self.assertEqual(entry["packages"], _resource_packages(resources))
                self.assertEqual(entry["depth"], resources["max_logic_depth"])

    def test_counts_are_derived_from_actual_circuits(self):
        for entry in self.blocks:
            with self.subTest(block=entry["id"]):
                self.assertTrue(entry["circuits"])
                for circuit in entry["circuits"]:
                    self.assertIsInstance(circuit, Circuit)
                parts = [circuit.resources() for circuit in entry["circuits"]]
                self.assertEqual(
                    entry["nand_gates"],
                    sum(part["nand_gates"] for part in parts))
                self.assertEqual(
                    entry["packages"],
                    sum(part["quad_nand_packages"] for part in parts))
                self.assertEqual(
                    entry["depth"],
                    max(part["max_logic_depth"] for part in parts))
                self.assertEqual(
                    entry["unused_nand_sections"],
                    entry["packages"] * registry.SECTIONS_PER_PACKAGE
                    - entry["nand_gates"])

    def test_totals_and_status_counts(self):
        summary = registry.summary(self.blocks)
        self.assertEqual(summary["nand_gates"], EXPECTED_TOTAL_NAND)
        self.assertEqual(summary["packages"], EXPECTED_TOTAL_PACKAGES)
        self.assertEqual(summary["blocks"], len(EXPECTED))
        self.assertEqual(summary["circuits"], 36)
        self.assertEqual(summary["status_counts"], EXPECTED_STATUS_COUNTS)
        self.assertEqual(summary["max_logic_depth"], 194)
        self.assertEqual(
            summary["nand_gates"],
            sum(entry["nand_gates"] for entry in self.blocks))
        self.assertEqual(
            summary["packages"],
            sum(entry["packages"] for entry in self.blocks))

    def test_no_duplicate_ids_or_circuit_instances(self):
        ids = [entry["id"] for entry in self.blocks]
        self.assertEqual(len(ids), len(set(ids)))
        circuits = [id(circuit) for entry in self.blocks
                    for circuit in entry["circuits"]]
        self.assertEqual(len(circuits), len(set(circuits)))

    def test_entry_structure_and_statuses(self):
        allowed = set(registry.STATUSES)
        for entry in self.blocks:
            with self.subTest(block=entry["id"]):
                self.assertIn(entry["status"], allowed)
                self.assertTrue(entry["title"])
                self.assertTrue(entry["module"].startswith("chips."))
                self.assertTrue(entry["builder_name"])
                self.assertTrue(callable(entry["builder"]))
                self.assertIsInstance(entry["owners"], tuple)
                self.assertTrue(entry["notes"])
                self.assertIsInstance(entry["circuit"], Circuit
                                      if len(entry["circuits"]) == 1 else tuple)

    def test_blocks_without_netlist_are_explicit(self):
        ids = [item["id"] for item in registry.BLOCKS_WITHOUT_NETLIST]
        self.assertIn("uvu_transfer", ids)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(registry.BLOCKS_WITHOUT_NETLIST)
        for item in registry.BLOCKS_WITHOUT_NETLIST:
            self.assertTrue(item["module"].startswith("chips."))
            self.assertTrue(item["kind"])
            self.assertTrue(item["notes"])

    def test_collect_is_fresh_and_does_not_mutate_module_state(self):
        without_before = copy.deepcopy(registry.BLOCKS_WITHOUT_NETLIST)
        first = registry.collect()
        first_summary = registry.summary(first)
        # Mutating a returned row must not leak into static metadata or a
        # subsequent collection.
        first[0]["nand_gates"] = -1
        first[0]["owners"] = ("tampered",)
        second = registry.collect()
        self.assertEqual(registry.summary(second), first_summary)
        self.assertEqual(registry.BLOCKS_WITHOUT_NETLIST, without_before)
        for left, right in zip(first, second):
            self.assertIsNot(left["circuit"], right["circuit"])
            for a, b in zip(left["circuits"], right["circuits"]):
                self.assertIsNot(a, b)

    def test_import_does_not_build_circuits(self):
        built = [value for value in vars(registry).values()
                 if isinstance(value, Circuit)]
        self.assertEqual(built, [])
        # Only callables may be stored as builders at import time.
        for spec in registry.BLOCK_SPECS:
            self.assertTrue(callable(spec.builder))


class SummaryTests(unittest.TestCase):
    def test_summary_matches_collected_blocks(self):
        blocks = registry.collect()
        summary = registry.summary(blocks)
        self.assertEqual(summary["nand_gates"],
                         sum(entry["nand_gates"] for entry in blocks))
        self.assertEqual(summary["packages"],
                         sum(entry["packages"] for entry in blocks))
        self.assertEqual(summary["per_block"],
                         [{"id": entry["id"], "status": entry["status"],
                           "nand_gates": entry["nand_gates"],
                           "packages": entry["packages"],
                           "depth": entry["depth"]}
                          for entry in blocks])
        self.assertEqual(sum(summary["status_counts"].values()), len(blocks))

    def test_summary_lists_no_netlist_blocks(self):
        summary = registry.summary(registry.collect())
        listed = {item["id"] for item in summary["blocks_without_netlist"]}
        self.assertIn("uvu_transfer", listed)
        self.assertNotIn("decode", listed)
        self.assertEqual(
            summary["unused_nand_sections"],
            summary["packages"] * registry.SECTIONS_PER_PACKAGE
            - summary["nand_gates"])


class ExportTests(unittest.TestCase):
    def test_create_only_json_without_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "registry.json"
            returned = registry.export(path)
            self.assertEqual(returned, path)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("timestamp", text.lower())
            self.assertNotIn("generated_at", text.lower())
            document = json.loads(text)
            self.assertEqual(document["schema"], registry.SCHEMA)
            self.assertEqual(document["totals"]["nand_gates"],
                             EXPECTED_TOTAL_NAND)
            self.assertEqual(document["totals"]["packages"],
                             EXPECTED_TOTAL_PACKAGES)
            self.assertEqual(document["status_counts"], EXPECTED_STATUS_COUNTS)
            self.assertEqual(len(document["blocks"]), len(EXPECTED))
            self.assertEqual(
                {block["id"] for block in document["blocks"]}, set(EXPECTED))
            for block in document["blocks"]:
                self.assertIn("circuits", block)
                self.assertTrue(block["circuits"])
                self.assertEqual(
                    block["nand_gates"],
                    sum(part["nand_gates"]
                        for part in block["circuits"]))
            with self.assertRaises(FileExistsError):
                registry.export(path)
            self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_export_matches_summary_and_does_not_mutate(self):
        blocks = registry.collect()
        expected = registry.summary(blocks)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "registry.json"
            registry.export(path, blocks)
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(document["totals"], {
                key: expected[key] for key in (
                    "blocks", "circuits", "nand_gates", "packages",
                    "unused_nand_sections", "max_logic_depth")
            })
            self.assertEqual(document["status_counts"],
                             expected["status_counts"])
        self.assertEqual(registry.summary(blocks), expected)


class ReportTests(unittest.TestCase):
    def test_report_contains_structure_and_totals(self):
        report = registry.report(registry.collect())
        self.assertIn("BESM-6 explicit netlist registry", report)
        self.assertIn(str(EXPECTED_TOTAL_NAND), report)
        self.assertIn(str(EXPECTED_TOTAL_PACKAGES), report)
        self.assertIn("integrated=7", report)
        self.assertIn("observe-only=2", report)
        self.assertIn("separate=24", report)
        for block_id in EXPECTED:
            self.assertIn(block_id, report)
        self.assertIn("Blocks without explicit netlist", report)
        self.assertIn("uvu_transfer", report)
        self.assertNotIn("timestamp", report.lower())
        self.assertTrue(report.endswith("\n"))


if __name__ == "__main__":
    unittest.main()
