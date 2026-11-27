"""B-logical closure guard (wave 11, owner F).

Read-only registry assertions for the full-machine B-logical boundary:
- all netlist-eligible logical/no-netlist blocks covered by explicit netlists
  are closed through the factual LOGICAL_NETLIST_COVERAGE mapping;
- coverage/gap summary numbers are the registry source of truth;
- explicit machine-netlist rows carry no timing/verified/passport claims;
- logical rows remain inventory (gates/packages/depth/circuits are null).
"""
from pathlib import Path
import json
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import full_machine_netlist as registry  # noqa: E402
import machine_netlist  # noqa: E402


def _walk_strings(value):
    """Yield every string in a JSON-like structure, skipping live objects."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _walk_strings(child)


class BLogicalClosureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = registry.collect()
        cls.by_id = {row["id"]: row for row in cls.rows}
        cls.summary = registry.summary(cls.rows)
        cls.coverage = cls.summary["netlist_coverage"]
        cls.gap_detail = cls.summary["gap_detail"]
        cls.machine_rows = machine_netlist.collect()
        cls.machine_by_id = {row["id"]: row for row in cls.machine_rows}

    def test_netlist_eligible_coverage_mapping_is_closed(self):
        # Factual mapping from full_machine_netlist v2 registry.
        mapping = registry.LOGICAL_NETLIST_COVERAGE
        self.assertEqual(len(mapping), 21)
        # Summary pairs follow collect() row order; mapping content must match.
        pairs = self.coverage["pairs"]
        self.assertEqual(len(pairs), 21)
        self.assertEqual(
            {pair["logical"]: pair["netlist"] for pair in pairs},
            dict(mapping),
        )
        self.assertEqual(self.coverage["covered_logical_blocks"], 21)
        self.assertEqual(self.coverage["uncovered_logical_blocks"], 14)

        # Every mapped pair is bidirectional and keeps logical rows non-explicit.
        for logical_id, netlist_id in mapping.items():
            with self.subTest(logical=logical_id, netlist=netlist_id):
                self.assertIn(logical_id, self.by_id)
                self.assertIn(netlist_id, self.by_id)
                logical = self.by_id[logical_id]
                netlist = self.by_id[netlist_id]

                self.assertFalse(logical["has_netlist"])
                self.assertEqual(logical["netlist"], "none")
                self.assertEqual(logical["covered_by"], netlist_id)
                self.assertIsNone(logical["covers"])
                self.assertIsNone(logical["gates"])
                self.assertIsNone(logical["nand_gates"])
                self.assertIsNone(logical["packages"])
                self.assertIsNone(logical["depth"])
                self.assertIsNone(logical["unused_nand_sections"])
                self.assertEqual(logical["circuits"], ())

                self.assertTrue(netlist["has_netlist"])
                self.assertEqual(netlist["netlist"], "explicit")
                self.assertEqual(netlist["covers"], logical_id)
                self.assertIsNone(netlist["covered_by"])
                self.assertIn(netlist_id, self.machine_by_id)

    def test_gaps_are_documented_exceptions_not_silent_hardware(self):
        self.assertEqual(self.summary["blocks"], 68)
        self.assertEqual(self.summary["explicit_blocks"], 33)
        self.assertEqual(self.summary["logical_blocks"], 35)
        self.assertEqual(self.summary["netlist_counts"],
                         {"explicit": 33, "none": 35})
        self.assertEqual(self.summary["status_counts"], {
            "integrated": 7,
            "observe-only": 2,
            "separate": 24,
            "logical": 19,
            "no-netlist": 16,
        })

        gaps = self.summary["gaps"]
        self.assertEqual(len(gaps), 35)
        self.assertEqual(set(gaps), set(self.gap_detail[
            "blocks_without_explicit_netlist"]))
        self.assertEqual(
            set(self.gap_detail["covered_by_explicit_netlist"]),
            set(registry.LOGICAL_NETLIST_COVERAGE.keys()),
        )
        self.assertEqual(len(self.gap_detail["covered_by_explicit_netlist"]), 21)
        self.assertEqual(self.gap_detail["uncovered_without_explicit_netlist"], [
            "block_io",
            "decoder",
            "register_map",
            "machine_core",
            "drum",
            "candidate_models",
            "disk_format",
            "dub_coverage",
            "control_store_equivalence",
            "protection_equivalence",
            "memory_subsystem_equivalence",
            "instruction_event_equivalence",
            "hardware_io_profile",
            "full_machine_netlist",
        ])
        self.assertEqual(
            len(self.gap_detail["covered_by_explicit_netlist"])
            + len(self.gap_detail["uncovered_without_explicit_netlist"]),
            self.gap_detail["count"],
        )
        # B-logical closure meaning: all netlist-eligible mapped blocks are
        # covered (21), remaining 14 uncovered gaps stay documented exceptions.
        self.assertEqual(set(gaps) - set(registry.LOGICAL_NETLIST_COVERAGE),
                         set(self.gap_detail[
                             "uncovered_without_explicit_netlist"]))

    def test_explicit_netlists_have_no_timing_or_verified_claims(self):
        # machine_netlist is the explicit-netlist registry; its rows carry
        # status/notes/resources only, no timing_status/verified/passport fields.
        for row in self.machine_rows:
            with self.subTest(block=row["id"]):
                self.assertNotIn("timing_status", row)
                self.assertNotIn("verified", row)
                self.assertNotIn("passport", row)
                self.assertIn(row["status"], machine_netlist.STATUSES)

        for row in self.rows:
            with self.subTest(block=row["id"]):
                self.assertNotIn("verified", row)
                self.assertNotIn("timing_status", row)
                self.assertNotEqual(row["status"], "verified")
                self.assertIn(row["status"], registry.STATUSES)
                # No verified claim leaks through string fields.
                for text in _walk_strings({
                    k: v for k, v in row.items() if k != "circuits"
                }):
                    self.assertNotIn("verified", text.lower())

        self.assertNotIn('"verified": true', json.dumps(
            self.summary, ensure_ascii=False).lower())
        self.assertNotIn("verified", json.dumps(
            self.summary, ensure_ascii=False).lower())


if __name__ == "__main__":
    unittest.main()
