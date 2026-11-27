import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from alu_options import (  # noqa: E402
    SLICES, WORD_BITS, compare, options,
)
from twin_model import load_specs  # noqa: E402


class AluOptionsTests(unittest.TestCase):
    def setUp(self):
        self.report = compare()
        self.by_id = {item["id"]: item for item in self.report["options"]}

    def test_52_bits_are_covered_by_13_slices(self):
        self.assertEqual(WORD_BITS, 52)
        self.assertEqual(SLICES, 13)
        self.assertEqual(SLICES * 4, 52)
        self.assertEqual(self.report["slices_for_52_bits"], 13)

    def test_three_options_and_recommendations(self):
        self.assertEqual(set(self.by_id), {
            "k1533_lookahead", "k1531_carry_select", "k1500_ecl"})
        self.assertEqual(self.report["recommended"]["10_mhz_baseline"],
                         "k1533_lookahead")
        self.assertEqual(self.report["recommended"]["20_mhz_stretch"],
                         "k1531_carry_select")
        self.assertEqual(self.report["recommended"]["ecl_fallback"],
                         "k1500_ecl")

    def test_package_counts_are_structural_assumptions(self):
        self.assertEqual(self.by_id["k1533_lookahead"]["package_estimate"], 18)
        self.assertEqual(self.by_id["k1531_carry_select"]["alu_packages"], 26)
        self.assertEqual(self.by_id["k1531_carry_select"]["mux_packages"], 13)
        self.assertEqual(self.by_id["k1531_carry_select"]["package_estimate"], 39)
        self.assertIsNone(self.by_id["k1500_ecl"]["package_estimate"])

    def test_no_option_claims_timing_or_verified_status(self):
        for item in self.by_id.values():
            self.assertEqual(item["confidence"], "provisional")
            self.assertIn("unknown", item["timing_status"])
            self.assertFalse(any(key.endswith("_ns") for key in item))
        self.assertIn("not a BOM", self.report["timing_status"])

    def test_candidate_parts_exist_as_provisional_specs(self):
        specs = {spec.id: spec for spec in load_specs(SIM / "chip_specs")}
        for part_id in ("k1531ip3", "k1531ip4", "k1531ip16",
                        "k1531im6", "k1533ip3", "k1533ip4"):
            self.assertIn(part_id, specs)
            self.assertIn(specs[part_id].confidence, {"provisional", "secondary"})
            self.assertFalse(specs[part_id].can_generate_netlist)

    def test_options_are_immutable_reports(self):
        first = options()[0].report()
        second = options()[0].report()
        self.assertEqual(first, second)
        self.assertIsNot(first, second)


if __name__ == "__main__":
    unittest.main()
