import sys
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from netlist_report import report  # noqa: E402


class NetlistReportTests(unittest.TestCase):
    def test_adder15_exact_packages_and_unknown_ns(self):
        data = report("adder15")
        self.assertEqual(data["gates"], 135)
        self.assertEqual(data["bom"]["packages"], 34)
        self.assertEqual(data["packages"]["packages"], 34)
        self.assertIsNone(data["timing"]["worst_path_ns"])
        self.assertEqual(data["timing"]["logic_depth"], 34)
        self.assertEqual(data["timing"]["delay_source"].split(":")[0], "unknown")

    def test_control_checker_exact_packages(self):
        data = report("control-checker")
        self.assertEqual(data["gates"], 197)
        self.assertEqual(data["bom"]["packages"], 50)
        self.assertEqual(data["packages"]["unused_sections"], 3)
        self.assertIsNone(data["timing"]["worst_path_ns"])

    def test_wide_adders_scale(self):
        for name, gates in (("adder48", 432), ("adder52", 468)):
            data = report(name)
            self.assertEqual(data["gates"], gates)
            self.assertEqual(data["bom"]["packages"], (gates + 3) // 4)

    def test_unknown_circuit_is_rejected(self):
        with self.assertRaises(ValueError):
            report("unknown")


if __name__ == "__main__":
    unittest.main()
