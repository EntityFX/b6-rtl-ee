"""Tests for the evidence-backed canonical register netlist status report."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import register_netlist as RN  # noqa: E402
from register_map import BLOCKS, REGISTERS  # noqa: E402

EXPECTED_IDS = {
    "A", "Y", "K", "H", "C", "ApplyC", "M0",
    *(f"M{index}" for index in range(1, 16)),
    "R", "M17", "M23", "M26", "M27", "M28", "M29",
    "RK", "RR", "PR", "VR",
    "BAK", "BRCH", "BRS", "BAS", "BRZ", "BAZ",
    "RZ", "RP", "GRP", "IRQ_MASK", "PRP", "PRP_MASK", "UCOMMAND",
}

EXPECTED_STATUS = {
    "A": "partial",
    "Y": "partial",
    "K": "partial",
    "H": "partial",
    "C": "integrated",
    "ApplyC": "integrated",
    "M0": "integrated",
    "R": "integrated",
    "M17": "integrated",
    "M23": "integrated",
    "M26": "integrated",
    "M27": "integrated",
    "M28": "integrated",
    "M29": "integrated",
    "RK": "integrated",
    "RR": "integrated",
    "PR": "integrated",
    "VR": "observe-only",
    "BAK": "integrated",
    "BRCH": "partial",
    "BRS": "partial",
    "BAS": "partial",
    "BRZ": "integrated",
    "BAZ": "integrated",
    "RZ": "integrated",
    "RP": "integrated",
    "GRP": "integrated",
    "IRQ_MASK": "partial",
    "PRP": "observe-only",
    "PRP_MASK": "observe-only",
    "UCOMMAND": "observe-only",
}
EXPECTED_STATUS.update({f"M{index}": "integrated" for index in range(1, 16)})

EXPECTED_STORAGE_BITS = 2027
EXPECTED_STATUS_COUNTS = {
    "integrated": 34,
    "partial": 8,
    "observe-only": 4,
    "allocated-not-connected": 0,
    "missing": 0,
}
EXPECTED_STATUS_BITS = {
    "integrated": 1263,
    "partial": 620,
    "observe-only": 144,
    "allocated-not-connected": 0,
    "missing": 0,
}


def registry_snapshot():
    return tuple(
        (spec.id, spec.title, spec.bits, spec.count, spec.block, spec.rack,
         spec.source, spec.certainty, spec.aliases, spec.hardwired)
        for spec in REGISTERS
    )


def blocks_snapshot():
    return tuple(
        (block.id, block.unit, block.title, block.role)
        for block in BLOCKS.values()
    )


class RegisterNetlistTests(unittest.TestCase):
    def setUp(self):
        self.rows = RN.collect()
        self.by_id = {row["id"]: row for row in self.rows}
        self.specs = {spec.id: spec for spec in REGISTERS}

    # --- inventory and identities -----------------------------------------
    def test_all_46_canonical_ids_exactly_once(self):
        self.assertEqual(len(EXPECTED_IDS), 46)
        self.assertEqual(len(REGISTERS), 46)
        ids = [row["id"] for row in self.rows]
        self.assertEqual(len(ids), 46)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), EXPECTED_IDS)
        self.assertEqual(set(ids), set(self.specs))

    def test_aliases_never_add_duplicate_rows_or_storage(self):
        aliases = {alias for spec in REGISTERS for alias in spec.aliases}
        self.assertTrue(aliases)
        self.assertFalse(aliases & set(self.by_id))
        self.assertEqual(self.by_id["C"]["id"], "C")
        self.assertEqual(self.by_id["M17"]["id"], "M17")
        self.assertNotIn("M16", self.by_id)
        self.assertNotIn("controlFlags", self.by_id)
        for row in self.rows:
            self.assertEqual(row["aliases"],
                             list(self.specs[row["id"]].aliases))

    def test_ids_and_metadata_match_the_registry(self):
        for row in self.rows:
            spec = self.specs[row["id"]]
            with self.subTest(register=row["id"]):
                self.assertEqual(row["bits"], spec.bits)
                self.assertEqual(row["count"], spec.count)
                self.assertEqual(row["storage_bits"], spec.storage_bits)
                self.assertEqual(row["block"], spec.block)
                self.assertEqual(row["rack"], spec.rack)
                self.assertEqual(row["owner"], spec.block)
                self.assertIn(row["owner"], BLOCKS)
                self.assertEqual(row["owner_unit"], BLOCKS[spec.block].unit)
                self.assertEqual(row["owner_title"], BLOCKS[spec.block].title)
                self.assertEqual(row["certainty"], spec.certainty)
                self.assertIs(row["hardwired"], spec.hardwired)
                self.assertEqual(row["source"], spec.source)

    def test_m0_is_wired_zero_and_all_other_storage_is_positive(self):
        self.assertTrue(self.by_id["M0"]["hardwired"])
        self.assertEqual(self.by_id["M0"]["storage_bits"], 0)
        self.assertEqual(self.by_id["M0"]["status"], "integrated")
        for row in self.rows:
            if row["id"] == "M0":
                continue
            self.assertFalse(row["hardwired"])
            self.assertGreater(row["storage_bits"], 0)

    # --- netlist status ----------------------------------------------------
    def test_statuses_are_allowed_and_cover_the_expected_named_rows(self):
        for row in self.rows:
            with self.subTest(register=row["id"]):
                self.assertIn(row["status"], RN.STATUSES)
        self.assertEqual({row["id"]: row["status"] for row in self.rows},
                         EXPECTED_STATUS)
        # The recently changed registers must not be promoted from allocation
        # alone.  RZ/RP are genuinely wired into PageMap; the others are not
        # full implementations.
        self.assertEqual(self.by_id["VR"]["status"], "observe-only")
        self.assertEqual(self.by_id["RZ"]["status"], "integrated")
        self.assertEqual(self.by_id["RP"]["status"], "integrated")
        self.assertEqual(self.by_id["IRQ_MASK"]["status"], "partial")
        for name in ("BRCH", "BRS", "BAS"):
            self.assertEqual(self.by_id[name]["status"], "partial")
        self.assertEqual(self.by_id["UCOMMAND"]["status"], "observe-only")
        for name in ("PRP", "PRP_MASK"):
            self.assertEqual(self.by_id[name]["status"], "observe-only")

    def test_each_row_has_real_module_test_and_evidence(self):
        for row in self.rows:
            with self.subTest(register=row["id"]):
                self.assertTrue(row["module"])
                self.assertTrue(row["test"])
                self.assertTrue(row["evidence"])
                self.assertGreaterEqual(len(row["modules"]), 1)
                self.assertGreaterEqual(len(row["tests"]), 1)
                self.assertIn(row["module"], row["modules"])
                self.assertIn(row["test"], row["tests"])
                for module in row["modules"]:
                    self.assertTrue((SIM / module).is_file(), module)
                for test in row["tests"]:
                    self.assertTrue((SIM / test).is_file(), test)

    # --- totals and summary ------------------------------------------------
    def test_storage_total_equals_the_registry_total(self):
        total = sum(row["storage_bits"] for row in self.rows)
        self.assertEqual(total, EXPECTED_STORAGE_BITS)
        self.assertEqual(total, sum(spec.storage_bits for spec in REGISTERS))
        self.assertEqual(
            total,
            sum((0 if spec.hardwired else spec.bits * spec.count)
                for spec in REGISTERS),
        )

    def test_summary_counts_and_bits_by_status_and_owner(self):
        summary = RN.summary(self.rows)
        self.assertEqual(summary["registers"], 46)
        self.assertEqual(summary["total_registers"], 46)
        self.assertEqual(summary["total_storage_bits"], EXPECTED_STORAGE_BITS)
        self.assertEqual(summary["storage_bits"], EXPECTED_STORAGE_BITS)
        self.assertEqual(summary["status_counts"], EXPECTED_STATUS_COUNTS)
        self.assertEqual(summary["counts_by_status"], EXPECTED_STATUS_COUNTS)
        self.assertEqual(summary["storage_bits_by_status"], EXPECTED_STATUS_BITS)
        self.assertEqual(sum(summary["status_counts"].values()), 46)
        self.assertEqual(sum(summary["storage_bits_by_status"].values()),
                         EXPECTED_STORAGE_BITS)

        expected_owners = {block: 0 for block in BLOCKS}
        expected_owner_bits = {block: 0 for block in BLOCKS}
        for spec in REGISTERS:
            expected_owners[spec.block] += 1
            expected_owner_bits[spec.block] += spec.storage_bits
        self.assertEqual(summary["owner_counts"], expected_owners)
        self.assertEqual(summary["counts_by_owner"], expected_owners)
        self.assertEqual(summary["storage_bits_by_owner"], expected_owner_bits)
        self.assertEqual(sum(summary["owner_counts"].values()), 46)
        self.assertEqual(sum(summary["storage_bits_by_owner"].values()),
                         EXPECTED_STORAGE_BITS)

    def test_summary_open_list_is_complete_and_deterministic(self):
        summary = RN.summary()
        expected_open = [spec.id for spec in REGISTERS
                         if EXPECTED_STATUS[spec.id] != "integrated"]
        self.assertEqual(summary["open"], expected_open)
        self.assertEqual(summary["open_ids"], expected_open)
        self.assertEqual(summary["open_count"], len(expected_open))
        self.assertEqual(summary["open_count"], 12)
        self.assertEqual(
            [entry["id"] for entry in summary["open_registers"]],
            expected_open,
        )
        self.assertNotIn("M1", summary["open"])
        self.assertIn("VR", summary["open"])
        self.assertIn("BRCH", summary["open"])
        self.assertIn("IRQ_MASK", summary["open"])
        self.assertTrue(summary["unmodelled"])
        self.assertIn("allocation", summary["scope"])

    # --- export ------------------------------------------------------------
    def test_export_is_create_only_and_has_no_timestamp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "register_netlist.json"
            returned = RN.export(path)
            self.assertEqual(returned, path)
            self.assertTrue(path.is_file())
            text = path.read_text(encoding="utf-8")
            document = json.loads(text)
            self.assertEqual(document["schema"], RN.SCHEMA)
            self.assertEqual(len(document["registers"]), 46)
            self.assertEqual(document["summary"]["registers"], 46)
            self.assertNotIn("timestamp", text.lower())
            self.assertNotIn("generated_at", text.lower())
            self.assertNotIn("created_at", text.lower())
            before = path.read_bytes()
            with self.assertRaises(FileExistsError):
                RN.export(path)
            self.assertEqual(path.read_bytes(), before)

    def test_export_does_not_overwrite_a_preexisting_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "keep.json"
            path.write_text("keep-me", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                RN.export(path)
            self.assertEqual(path.read_text(encoding="utf-8"), "keep-me")

    def test_export_is_deterministic_between_calls(self):
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.json"
            second = Path(directory) / "second.json"
            RN.export(first)
            RN.export(second)
            self.assertEqual(first.read_bytes(), second.read_bytes())

    # --- no side effects ---------------------------------------------------
    def test_report_does_not_mutate_registry_or_blocks(self):
        before = registry_snapshot()
        before_blocks = blocks_snapshot()
        with tempfile.TemporaryDirectory() as directory:
            RN.export(Path(directory) / "report.json")
        RN.summary()
        RN.collect()
        self.assertEqual(registry_snapshot(), before)
        self.assertEqual(blocks_snapshot(), before_blocks)
        self.assertIsInstance(REGISTERS, tuple)
        self.assertIsInstance(BLOCKS, dict)

    def test_each_collect_call_returns_detached_rows(self):
        first = RN.collect()
        second = RN.collect()
        self.assertIsNot(first, second)
        first[0]["status"] = "invented"
        first[0]["modules"].append("invented.py")
        self.assertNotEqual(first[0]["status"], second[0]["status"])
        self.assertNotIn("invented.py", second[0]["modules"])
        self.assertIn(second[0]["status"], RN.STATUSES)


if __name__ == "__main__":
    unittest.main()
