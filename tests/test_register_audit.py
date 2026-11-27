"""Audit tests: canonical ids, factual statuses, evidence and read-only report."""
import json
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

from address_unit import IntCell  # noqa: E402
from register_map import REGISTERS, RegisterBank  # noqa: E402
import register_audit as audit_mod  # noqa: E402
from machine_netlist import BLOCKS_WITHOUT_NETLIST  # noqa: E402


EXPECTED_IDS = (
    "A", "Y", "K", "H", "C", "ApplyC",
    *(f"M{i}" for i in range(16)),
    "R", "M17", "M23", "M26", "M27", "M28", "M29",
    "RK", "RR", "PR", "VR",
    "BAK", "BRCH", "BRS", "BAS", "BRZ", "BAZ", "RZ", "RP",
    "GRP", "IRQ_MASK", "PRP", "PRP_MASK", "UCOMMAND",
)

EXPECTED_NOT_READY = {
    "BRCH", "BRS", "BAS", "IRQ_MASK", "VR",
    "PRP", "PRP_MASK", "UCOMMAND",
}


def rows_by_id(rows=None):
    if rows is None:
        rows = audit_mod.audit()
    return {row["id"]: row for row in rows}


def walk_keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from walk_keys(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from walk_keys(item)


class RegisterAuditTests(unittest.TestCase):
    def setUp(self):
        self.rows = audit_mod.audit()
        self.by_id = rows_by_id(self.rows)

    def test_audit_covers_exactly_the_46_canonical_ids_in_order(self):
        self.assertEqual(len(self.rows), 46)
        self.assertEqual(tuple(row["id"] for row in self.rows), EXPECTED_IDS)
        self.assertEqual(tuple(spec.id for spec in REGISTERS), EXPECTED_IDS)

    def test_no_duplicate_ids_or_aliases(self):
        ids = [row["id"] for row in self.rows]
        self.assertEqual(len(ids), len(set(ids)))
        aliases = []
        for row in self.rows:
            aliases.extend(row["aliases"])
            self.assertIsInstance(row["aliases"], list)
        self.assertEqual(len(aliases), len(set(aliases)))
        self.assertFalse(set(aliases) & set(ids))
        self.assertEqual(self.by_id["C"]["aliases"], ["M16"])
        self.assertEqual(self.by_id["M17"]["aliases"], ["controlFlags"])

    def test_summary_counts_and_gap_lists(self):
        summary = audit_mod.summary(self.rows)
        self.assertEqual(summary["total"], 46)
        self.assertEqual(summary["ready"], 38)
        self.assertEqual(summary["partial"], 4)
        self.assertEqual(summary["missing"], 0)
        self.assertEqual(summary["status_counts"], {
            "ready": 38,
            "partial": 4,
            "observe-only": 4,
            "allocated-not-connected": 0,
            "missing": 0,
        })
        self.assertEqual(sum(summary["status_counts"].values()), 46)
        self.assertEqual(summary["missing_ids"], [])
        self.assertEqual(set(summary["gaps"]), EXPECTED_NOT_READY)
        self.assertEqual(len(summary["gaps"]), 8)

    def test_only_vr_rz_rp_irq_mask_and_new_buffers_are_reflected(self):
        expected = {
            "VR": ("cu.decode", 48, 1, "observe-only"),
            "RZ": ("memory.mapping", 32, 1, "ready"),
            "RP": ("memory.mapping", 5, 32, "ready"),
            "IRQ_MASK": ("interrupt.main", 48, 1, "partial"),
            "BRCH": ("memory.operand", 50, 4, "partial"),
            "BRS": ("memory.instruction", 50, 4, "partial"),
            "BAS": ("memory.instruction", 15, 4, "partial"),
            "BRZ": ("memory.store", 50, 8, "ready"),
            "BAZ": ("memory.store", 15, 8, "ready"),
        }
        for register_id, (block, bits, count, status) in expected.items():
            with self.subTest(register_id=register_id):
                row = self.by_id[register_id]
                self.assertEqual(
                    (row["block"], row["bits"], row["count"], row["status"]),
                    (block, bits, count, status))
                self.assertTrue(row["has_cells"])
                self.assertTrue(row["has_owner_logic"])
                self.assertTrue(row["evidence"]["bank_test"])

        for register_id in ("VR", "RZ", "RP", "IRQ_MASK"):
            with self.subTest(register_id=register_id):
                self.assertTrue(self.by_id[register_id]["has_nand"])
                self.assertTrue(self.by_id[register_id]["netlist_blocks"])

        for register_id in ("BRCH", "BRS", "BAS"):
            with self.subTest(register_id=register_id):
                row = self.by_id[register_id]
                self.assertFalse(row["has_nand"])
                self.assertEqual(row["netlist_blocks"], [])
                self.assertIsNone(row["netlist_status"])
                self.assertTrue(any(
                    "no netlist" in ref
                    for ref in row["evidence"]["netlist"]))

    def test_ucommand_is_never_reported_ready(self):
        row = self.by_id["UCOMMAND"]
        self.assertEqual(row["status"], "observe-only")
        self.assertNotEqual(row["status"], "ready")
        self.assertTrue(row["has_cells"])
        self.assertTrue(row["has_owner_logic"])
        self.assertTrue(row["has_nand"])
        self.assertEqual(row["netlist_status"], "observe-only")
        self.assertIn("microcode", " ".join(row["evidence"]["netlist"]))
        self.assertTrue(row["status_reason"])
        self.assertTrue(row["status_evidence"])
        self.assertIn("UCOMMAND", audit_mod.report(self.rows)["gaps"]["not_ready"])
        # PRP/PRP_MASK share the observe-only integration path, not ready status.
        for register_id in ("PRP", "PRP_MASK"):
            with self.subTest(register_id=register_id):
                self.assertEqual(self.by_id[register_id]["status"], "observe-only")

    def test_a_y_k_h_are_ready_on_shared_cells(self):
        for register_id in ("A", "Y", "K", "H"):
            with self.subTest(register_id=register_id):
                row = self.by_id[register_id]
                self.assertEqual(row["status"], "ready")
                self.assertTrue(row["has_cells"])
                self.assertTrue(row["has_owner_logic"])
                self.assertTrue(row["has_shared_bank_test"])
                self.assertTrue(row["evidence"]["logic"])
                self.assertTrue(row["evidence"]["bank_test"])

    def test_vr_and_irq_mask_semantics_are_not_overclaimed(self):
        vr = self.by_id["VR"]
        self.assertEqual(vr["status"], "observe-only")
        self.assertTrue(vr["has_cells"])
        self.assertTrue(vr["has_owner_logic"])
        self.assertTrue(vr["status_reason"])
        self.assertTrue(vr["status_evidence"])
        self.assertIn("tests/test_decode_block.py",
                      " ".join(vr["status_evidence"]))

        mask = self.by_id["IRQ_MASK"]
        self.assertEqual(mask["status"], "partial")
        self.assertNotEqual(mask["status"], "ready")
        self.assertTrue(mask["status_reason"])
        self.assertTrue(mask["status_evidence"])
        self.assertIn("tests/test_supervisor_block.py",
                      " ".join(mask["status_evidence"]))

    def test_owner_logic_and_bank_evidence_are_factual_references(self):
        for register_id in ("C", "ApplyC", "M15", "R", "VR", "RZ", "RP",
                            "GRP", "IRQ_MASK", "UCOMMAND"):
            with self.subTest(register_id=register_id):
                row = self.by_id[register_id]
                self.assertTrue(row["has_owner_logic"])
                self.assertTrue(row["evidence"]["logic"])
                for reference in row["evidence"]["logic"]:
                    relative, _, line = reference.rpartition(":")
                    self.assertTrue((SIM / relative).is_file(), reference)
                    self.assertGreater(int(line), 0)
                for reference in row["evidence"]["bank_test"]:
                    relative, _, line = reference.rpartition(":")
                    self.assertTrue((SIM / relative).is_file(), reference)
                    self.assertGreater(int(line), 0)

    def test_blocks_without_netlist_are_listed_once(self):
        blocks = audit_mod.summary(self.rows)["blocks_without_netlist"]
        ids = [item["id"] for item in blocks]
        self.assertEqual(len(ids), len(set(ids)))
        expected_ids = ({item["id"] for item in BLOCKS_WITHOUT_NETLIST}
                        | {"memory_buffers"})
        self.assertEqual(set(ids), expected_ids)
        self.assertIn("memory_buffers", ids)
        self.assertIn("register_map", ids)
        self.assertIn("machine_core", ids)
        memory_buffers = next(item for item in blocks
                              if item["id"] == "memory_buffers")
        self.assertEqual(memory_buffers["owner_blocks"],
                         ["memory.instruction", "memory.operand"])
        for item in blocks:
            self.assertTrue(item.get("module"))
            self.assertTrue(item.get("notes"))

    def test_report_is_deterministic_json_and_has_no_timestamp(self):
        first = audit_mod.report(self.rows)
        second = audit_mod.report(audit_mod.audit())
        self.assertEqual(first, second)
        text = json.dumps(first, ensure_ascii=False)
        self.assertNotIn("timestamp", text.lower())
        self.assertNotIn("generated_at", text.lower())
        for key in walk_keys(first):
            self.assertNotIn(key.lower(), {"timestamp", "generated_at",
                                           "created", "date", "time"})
        self.assertEqual(first["schema"], audit_mod.SCHEMA)
        self.assertEqual(first["totals"]["registers"], 46)
        self.assertEqual(first["status_counts"], audit_mod.summary()["status_counts"])

    def test_report_does_not_mutate_the_bank(self):
        bank = RegisterBank(IntCell)
        bank.clock({
            ("A", 0): 0xA,
            ("Y", 0): 0xB,
            ("K", 0): 0xC,
            ("R", 0): 0x11,
            ("M3", 0): 0x33,
            ("VR", 0): 0x123456789ABC,
            ("RZ", 0): 0x80000001,
            ("RP", 7): 0x1F,
            ("IRQ_MASK", 0): 0x0123456789AB,
            ("UCOMMAND", 0): 0xDEADBEEF,
        })
        before = bank.snapshot()
        identities = {
            (block, name, index): id(cell)
            for block, entries in bank.blocks.items()
            for name, cells in entries.items()
            for index, cell in enumerate(cells)
        }
        rows = audit_mod.audit(bank=bank)
        report = audit_mod.report(rows)
        summary = audit_mod.summary(rows)
        self.assertEqual(bank.snapshot(), before)
        for block, entries in bank.blocks.items():
            for name, cells in entries.items():
                for index, cell in enumerate(cells):
                    self.assertEqual(id(cell), identities[(block, name, index)])
        self.assertEqual(report["status_counts"], summary["status_counts"])
        self.assertEqual(report["totals"]["registers"], 46)

    def test_every_row_has_complete_evidence(self):
        for row in self.rows:
            with self.subTest(register_id=row["id"]):
                evidence = row["evidence"]
                self.assertEqual(set(evidence), {
                    "source", "cells", "logic", "bank_test", "netlist"})
                self.assertTrue(evidence["source"])
                self.assertTrue(evidence["cells"].startswith(
                    "chips/register_map.py:"))
                self.assertTrue(evidence["netlist"])
                for reference in evidence["logic"] + evidence["bank_test"]:
                    self.assertIsInstance(reference, str)
                    self.assertIn(":", reference)
                for reference in row["status_evidence"]:
                    relative, _, suffix = reference.rpartition(":")
                    self.assertTrue((SIM / relative).is_file(), reference)
                    self.assertTrue(suffix)
                    if suffix.isdigit():
                        self.assertGreater(int(suffix), 0)


if __name__ == "__main__":
    unittest.main()
