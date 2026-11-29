"""KR1554 (КР1554) element-base transition for functional NAND counting."""
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "chips"))

import bom  # noqa: E402
import bom_json  # noqa: E402
import frontend  # noqa: E402
import gate_extracode_control  # noqa: E402
import machine_netlist  # noqa: E402
import netlist_report  # noqa: E402
import timing_json  # noqa: E402
from netlist import FUNCTIONAL_PART, build_adder  # noqa: E402
from twin_model import load_specs  # noqa: E402

PART = "KR1554LA3"


class Kr1554TransitionTests(unittest.TestCase):
    def test_default_functional_part_everywhere(self):
        circuit = build_adder(3)
        self.assertEqual(FUNCTIONAL_PART, PART)
        self.assertEqual(bom.DEFAULT_PART, PART)
        self.assertEqual(bom.bom_for_circuit(circuit)["part"], PART)
        self.assertEqual(frontend.PackageNetlist(circuit).part, PART)
        self.assertEqual(machine_netlist.PACKAGE_PART, PART)
        self.assertEqual(gate_extracode_control.PART, PART)
        report = netlist_report.report("adder15")
        self.assertEqual(report["bom"]["part"], PART)
        self.assertEqual(report["packages"]["part"], PART)

    def test_four_sections_are_unchanged_by_the_part_switch(self):
        circuit = build_adder(15)
        resources = circuit.resources()
        self.assertEqual(resources["nand_gates"], 15 * 9)
        self.assertEqual(resources["quad_nand_packages"], 34)
        self.assertEqual(machine_netlist.SECTIONS_PER_PACKAGE, 4)
        self.assertEqual(gate_extracode_control.SECTIONS_PER_PACKAGE, 4)

    def test_bom_document_uses_kr1554_and_keeps_k155_as_history(self):
        document = bom_json.build_bom()
        item = document["items"][0]
        self.assertEqual(item["part"], PART)
        self.assertEqual(item["designation"], "КР1554ЛА3")
        self.assertEqual(item["sections_per_package"], 4)
        text = json.dumps(document, ensure_ascii=False)
        self.assertIn("KR1554LA3", text)
        self.assertIn("K155LA3", text)  # explicit historical comparison

    def test_timing_unknowns_do_not_reuse_k155_delays(self):
        text = " ".join(timing_json._unknowns([]))
        self.assertIn("KR1554LA3", text)
        self.assertIn("remain null", text)
        self.assertIn("not reused", text)
        self.assertIn("not merged or attached", text)
        self.assertIn("timingStatus stays unknown", text)

    def test_spec_has_secondary_pin_classes_but_no_attached_delay(self):
        spec = {item.id: item for item in load_specs(ROOT / "chip_specs")}["kr1554la3"]
        self.assertEqual(spec.sections, 4)
        self.assertEqual(spec.confidence, "provisional")
        self.assertEqual(spec.status, "provisional-secondary")
        self.assertEqual(len(spec.pins), 14)
        self.assertTrue(all("CLASS_ONLY" in pin["name"]
                            for pin in spec.pins if pin["direction"] != "power"))
        self.assertEqual(spec.delays["tplh_ns"]["max"], None)
        self.assertEqual(spec.delays["tphl_ns"]["max"], None)
        self.assertFalse(spec.can_generate_netlist)
        secondary = spec.raw["secondary_reported_timing"]
        self.assertFalse(secondary["applied_to_netlist"])
        self.assertEqual(secondary["timing_status"], "unknown")
        sources = " ".join(spec.raw["sources"])
        for url in ("bitran.ru", "eandc.ru", "texnic.ru", "lib.qrz.ru", "riostat.ru"):
            self.assertIn(url, sources)


if __name__ == "__main__":
    unittest.main()
