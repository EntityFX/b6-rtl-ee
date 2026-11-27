import json
from pathlib import Path
import sys
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
from twin_model import ChipSpec, load_spec, load_specs, validate_spec  # noqa: E402

SPEC_DIR = SIM / "chip_specs"


class TwinModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.specs = {spec.id: spec for spec in load_specs(SPEC_DIR)}

    def test_all_candidate_types_load(self):
        self.assertEqual(set(self.specs), {
            "k155la3", "k155tm2", "k155ip3", "k584vm1", "k565ru5", "k573-rom",
            "k573rf2", "k1533ip3", "k1533ip4", "k1533tm2", "k1533la3",
            "k1533ir22", "k1531ip3", "k1531ip4", "k1531ip16", "k1531im6",
            "k1531tm2", "k1531la3", "k1531ir22",
        })
        self.assertEqual(len(self.specs), 19)
        self.assertTrue(all(spec.confidence in {"provisional", "secondary"}
                            for spec in self.specs.values()))
        self.assertGreaterEqual(
            sum(spec.confidence == "secondary" for spec in self.specs.values()), 10)

    def test_known_functions_and_sections(self):
        self.assertEqual(self.specs["k155la3"].sections, 4)
        self.assertEqual(self.specs["k155la3"].raw["functions"][0]["name"], "NAND2")
        self.assertEqual(self.specs["k155tm2"].sections, 2)
        self.assertEqual(self.specs["k565ru5"].raw["functions"][0]["organization"], "65536x1")
        self.assertEqual(self.specs["k1533ip3"].raw["functions"][0]["name"], "ALU4")
        self.assertEqual(self.specs["k1533ip4"].raw["functions"][0]["name"], "CLA4")
        self.assertEqual(self.specs["k1531ip16"].raw["functions"][0]["name"], "CLA32")
        self.assertEqual(self.specs["k1531im6"].raw["functions"][0]["analog_class"], "74F283")

    def test_register_and_buffer_functions(self):
        for spec_id, analog_class in (
            ("k1533la3", "74ALS00"), ("k1531la3", "74F00"),
            ("k1533ir22", "74ALS373"), ("k1531ir22", "74F373"),
        ):
            spec = self.specs[spec_id]
            self.assertEqual(spec.raw["functions"][0]["analog_class"], analog_class, spec_id)
            self.assertEqual(spec.sections, spec.raw["functions"][0]["sections"], spec_id)
        for spec_id in ("k1533la3", "k1531la3"):
            spec = self.specs[spec_id]
            self.assertEqual(spec.raw["functions"][0]["name"], "NAND2", spec_id)
            self.assertEqual(spec.sections, 4, spec_id)
        for spec_id in ("k1533ir22", "k1531ir22"):
            spec = self.specs[spec_id]
            self.assertEqual(spec.raw["functions"][0]["name"], "LATCH8", spec_id)
            self.assertEqual(spec.raw["functions"][0]["bits"], 8, spec_id)
            self.assertEqual(spec.raw["functions"][0]["control"], "level-sensitive", spec_id)
            self.assertEqual(spec.sections, 1, spec_id)

    def test_no_spec_can_generate_netlist_without_pins_and_delays(self):
        for spec in self.specs.values():
            self.assertFalse(spec.can_generate_netlist, spec.id)
            self.assertTrue(any(path.startswith("package.pin_count") or
                                path.startswith("pins") or
                                path.startswith("delays")
                                for path in spec.unknowns()), spec.id)

    def test_verified_claim_without_pins_is_rejected(self):
        raw = json.loads((SPEC_DIR / "k155la3.json").read_text(encoding="utf-8"))
        raw["confidence"] = "verified"
        with self.assertRaisesRegex(ValueError, "verified spec"):
            validate_spec(raw)

    def test_duplicate_pin_numbers_are_rejected(self):
        raw = json.loads((SPEC_DIR / "k155la3.json").read_text(encoding="utf-8"))
        raw["pins"] = [{"number": 1, "name": "A"}, {"number": 1, "name": "B"}]
        with self.assertRaisesRegex(ValueError, "duplicate pin"):
            validate_spec(raw)

    def test_functions_cannot_exceed_package_sections(self):
        raw = json.loads((SPEC_DIR / "k155la3.json").read_text(encoding="utf-8"))
        raw["functions"][0]["sections"] = 5
        with self.assertRaisesRegex(ValueError, "exceed"):
            validate_spec(raw)

    def test_bad_schema_sections_and_sources_are_rejected(self):
        base = json.loads((SPEC_DIR / "k155la3.json").read_text(encoding="utf-8"))
        for field, value in (("schema", "wrong"), ("sections", 0), ("sources", [])):
            raw = dict(base)
            raw[field] = value
            with self.assertRaises(ValueError):
                validate_spec(raw)

    def test_duplicate_ids_are_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("a.json", "b.json"):
                raw = json.loads((SPEC_DIR / "k155la3.json").read_text(encoding="utf-8"))
                (root / name).write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate"):
                load_specs(root)

    def test_unknown_cycle_is_not_mistaken_for_gate_delay(self):
        raw = self.specs["k584vm1"].raw
        self.assertNotIn("cycle_ns", raw["delays"])
        self.assertTrue(any("operand_to_result_ns" in path for path in self.specs["k584vm1"].unknowns()))


if __name__ == "__main__":
    unittest.main()
