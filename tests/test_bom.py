from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from bom import bom_for_circuit, count_packages  # noqa: E402
from netlist import build_adder  # noqa: E402


class BomTests(unittest.TestCase):
    def test_package_rounding_and_spare(self):
        self.assertEqual(count_packages(0, 4)["packages"], 0)
        self.assertEqual(count_packages(1, 4)["packages"], 1)
        self.assertEqual(count_packages(4, 4)["packages"], 1)
        self.assertEqual(count_packages(5, 4)["packages"], 2)
        self.assertEqual(count_packages(5, 4, 3)["packages"], 2)
        self.assertEqual(count_packages(5, 4, 4)["packages"], 3)

    def test_adder15_from_real_nand_nodes(self):
        report = bom_for_circuit(build_adder(15), sections_per_package=4)
        self.assertEqual(report["nand_gates"], 135)
        self.assertEqual(report["packages"], 34)
        self.assertEqual(report["unused_sections"], 1)
        self.assertEqual(report["confidence"], "provisional")

    def test_invalid_counts_are_rejected(self):
        for args in ((-1,), (0, 0), (0, 4, -1)):
            with self.assertRaises(ValueError):
                count_packages(*args)


if __name__ == "__main__":
    unittest.main()
