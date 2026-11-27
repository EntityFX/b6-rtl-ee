"""Tests for the generated ``bom.json`` (schema ``besm6-bom-v1``)."""
from pathlib import Path
import json
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))

import bom_json  # noqa: E402
import machine_netlist  # noqa: E402
import register_netlist  # noqa: E402

EXPECTED_NAND = 47953
EXPECTED_PACKAGES = 12003
EXPECTED_SPARE = 59
CONFIDENCE = {"verified", "secondary", "provisional"}
SOURCE_QUALITY = {"primary", "secondary", "analog", "estimate", "not_specified"}
ITEM_FIELDS = {
    "part", "designation", "package", "quantity", "sections_used",
    "sections_per_package", "spare_sections", "boards", "power_mw",
    "confidence", "source_quality", "sources", "notes",
}


def _walk(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key, child
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


class BomDocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bom = bom_json.build_bom()
        cls.main = cls.bom["items"][0]
        cls.alternatives = {alt["id"]: alt for alt in cls.bom["alternatives"]}

    def test_schema_and_required_sections(self):
        self.assertEqual(self.bom["schema"], "besm6-bom-v1")
        self.assertEqual(self.bom["design"], "besm6-k155")
        self.assertTrue(
            self.bom["generated_from"].startswith("machine_netlist"))
        for key in ("items", "subsystems", "registers", "totals",
                    "alternatives", "unknowns", "assumptions", "sources"):
            self.assertIn(key, self.bom)

    def test_main_item_has_every_required_field(self):
        self.assertEqual(len(self.bom["items"]), 1)
        self.assertLessEqual(ITEM_FIELDS, set(self.main))
        self.assertTrue(self.main["part"])
        self.assertTrue(self.main["designation"])
        self.assertTrue(self.main["package"])
        self.assertIsInstance(self.main["boards"], list)
        self.assertTrue(self.main["notes"])
        self.assertTrue(self.main["sources"])
        self.assertIn(self.main["confidence"], CONFIDENCE)
        self.assertIn(self.main["source_quality"], SOURCE_QUALITY)
        self.assertEqual(self.main["source_quality"], "primary")

    def test_totals_are_the_explicit_nand_allocation(self):
        totals = self.bom["totals"]
        self.assertEqual(totals["packages"], EXPECTED_PACKAGES)
        self.assertEqual(totals["sections_used"], EXPECTED_NAND)
        self.assertEqual(totals["spare_sections"], EXPECTED_SPARE)
        self.assertEqual(
            self.main["quantity"], EXPECTED_PACKAGES)
        self.assertEqual(self.main["sections_used"], EXPECTED_NAND)
        self.assertEqual(self.main["sections_per_package"], 4)
        self.assertEqual(self.main["spare_sections"], EXPECTED_SPARE)
        self.assertEqual(
            self.main["quantity"] * self.main["sections_per_package"]
            - self.main["sections_used"],
            self.main["spare_sections"])

    def test_totals_match_machine_netlist_collect(self):
        blocks = machine_netlist.collect()
        self.assertEqual(
            self.bom["totals"]["sections_used"],
            sum(entry["nand_gates"] for entry in blocks))
        self.assertEqual(
            self.bom["totals"]["packages"],
            sum(entry["packages"] for entry in blocks))
        self.assertEqual(
            sum(item["quantity"] for item in self.bom["items"]),
            self.bom["totals"]["packages"])

    def test_do_not_exceed_12003_packages(self):
        self.assertEqual(self.main["part"], machine_netlist.PACKAGE_PART)
        self.assertLessEqual(self.main["quantity"], EXPECTED_PACKAGES)
        self.assertEqual(self.main["quantity"], EXPECTED_PACKAGES)

    def test_register_storage_is_not_a_package_count(self):
        rows = register_netlist.collect()
        registers = self.bom["registers"]
        self.assertEqual(registers["count"], len(rows))
        self.assertEqual(
            registers["storage_bits"],
            sum(row["storage_bits"] for row in rows))
        self.assertEqual(registers["packages"], 0)
        self.assertFalse(registers["counted_in_totals"])
        self.assertEqual(registers["items"][0]["package"], None)
        self.assertEqual(
            len(registers["items"]), len(rows))
        # The only packaged part in ``items`` is the explicit NAND package.
        parts = {item["part"] for item in self.bom["items"]}
        self.assertEqual(parts, {machine_netlist.PACKAGE_PART})
        self.assertEqual(
            sum(item["quantity"] for item in self.bom["items"]),
            EXPECTED_PACKAGES)

    def test_subsystems_sum_to_the_same_total(self):
        self.assertTrue(self.bom["subsystems"])
        self.assertEqual(
            sum(row["packages"] for row in self.bom["subsystems"]),
            EXPECTED_PACKAGES)
        for row in self.bom["subsystems"]:
            self.assertIn("name", row)
            self.assertIn("items", row)
            self.assertIsInstance(row["packages"], int)


class AlternativesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bom = bom_json.build_bom()
        cls.alternatives = {alt["id"]: alt for alt in cls.bom["alternatives"]}

    def test_alu_and_memory_alternatives_are_separate(self):
        domains = {alt["domain"] for alt in self.alternatives.values()}
        self.assertEqual(domains, {"alu", "memory"})
        self.assertIn("alu_k1533", self.alternatives)
        self.assertIn("alu_k1531", self.alternatives)
        self.assertIn("memory_k565ru5", self.alternatives)

    def test_k1533_alu_counts(self):
        alt = self.alternatives["alu_k1533"]
        items = {item["part"]: item for item in alt["items"]}
        self.assertEqual(items["K1533IP3"]["quantity"], 13)
        self.assertEqual(items["K1533IP4"]["quantity"], 5)
        self.assertEqual(alt["package_total"], 18)

    def test_k1531_alu_and_memory_counts(self):
        k1531 = self.alternatives["alu_k1531"]
        parts = {item["part"]: item["quantity"]
                 for item in k1531["items"]}
        self.assertEqual(parts.get("K1531IP3"), 26)
        memory = self.alternatives["memory_k565ru5"]
        parts = {item["part"]: item["quantity"]
                 for item in memory["items"]}
        self.assertEqual(parts.get("K565RU5"), 50)
        self.assertEqual(memory["package_total"], 50)

    def test_alternatives_are_never_summed_into_totals(self):
        self.assertEqual(self.bom["totals"]["packages"], EXPECTED_PACKAGES)
        self.assertTrue(self.alternatives)
        self.assertGreater(
            sum(alt["package_total"] for alt in self.alternatives.values()), 0)
        for alt in self.alternatives.values():
            self.assertFalse(alt["counted_in_totals"])
            self.assertEqual(
                alt["package_total"],
                sum(item["quantity"] for item in alt["items"]))

    def test_alternative_items_carry_no_verified_status(self):
        for alt in self.alternatives.values():
            self.assertIn(alt["status"], {"secondary", "provisional"})
            for item in alt["items"]:
                self.assertIn(item["confidence"], CONFIDENCE)
                self.assertNotEqual(item["confidence"], "verified")
                self.assertIn(item["source_quality"], SOURCE_QUALITY)
                self.assertNotEqual(item["source_quality"], "primary")
                self.assertIsNone(item["power_mw"])
                self.assertTrue(item["sources"])


class StatusAndSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bom = bom_json.build_bom()

    def test_no_fake_verified_value(self):
        for key, value in _walk(self.bom):
            if key == "confidence":
                self.assertIn(value, CONFIDENCE)
                self.assertNotEqual(value, "verified")
            if key == "source_quality":
                self.assertIn(value, SOURCE_QUALITY)
                self.assertNotEqual(value, "verified")
        self.assertNotIn("verified", json.dumps(
            self.bom, ensure_ascii=False).lower())

    def test_no_power_without_a_passport(self):
        self.assertIsNone(self.bom["totals"]["power_w"])
        self.assertEqual(self.bom["totals"]["power_status"], "not_specified")
        for item in self.bom["items"]:
            self.assertIsNone(item["power_mw"])
        for alt in self.bom["alternatives"]:
            for item in alt["items"]:
                self.assertIsNone(item["power_mw"])

    def test_no_manual_cost(self):
        self.assertEqual(self.bom["totals"]["cost_status"], "not_specified")
        self.assertEqual(
            self.bom["totals"]["cost_rub"],
            {"min": None, "typ": None, "max": None})
        for key, value in _walk(self.bom):
            lowered = key.lower()
            if "cost" in lowered or "price" in lowered:
                self.assertFalse(
                    isinstance(value, (int, float))
                    and not isinstance(value, bool),
                    f"numeric cost/price at {key}: {value}")

    def test_register_statuses_are_registry_statuses(self):
        allowed = set(register_netlist.STATUSES)
        for row in self.bom["registers"]["items"]:
            self.assertIn(row["status"], allowed)
        for status in self.bom["registers"]["status_counts"]:
            self.assertIn(status, allowed)

    def test_unknowns_assumptions_and_sources_are_explicit(self):
        unknowns = self.bom["unknowns"]
        assumptions = self.bom["assumptions"]
        sources = self.bom["sources"]
        self.assertTrue(unknowns)
        self.assertTrue(assumptions)
        self.assertTrue(sources)
        self.assertTrue(all(isinstance(text, str) and text
                            for text in unknowns))
        self.assertTrue(all(isinstance(text, str) and text
                            for text in assumptions))
        self.assertTrue(all(isinstance(text, str) and text
                            for text in sources))
        self.assertEqual(len(sources), len(set(sources)))
        self.assertTrue(any("K565RU5" in text for text in unknowns))
        self.assertTrue(any("register" in text.lower() for text in unknowns))
        self.assertTrue(any("12003" in text for text in assumptions))
        self.assertTrue(any("11913" in text for text in assumptions))
        self.assertTrue(any("machine_netlist" in text for text in sources))

    def test_build_is_fresh(self):
        first = bom_json.build_bom()
        first["items"][0]["quantity"] = -1
        second = bom_json.build_bom()
        self.assertEqual(second["items"][0]["quantity"], EXPECTED_PACKAGES)
        self.assertEqual(first["schema"], second["schema"])


class ExportTests(unittest.TestCase):
    def test_create_only_deterministic_without_timestamp(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nested" / "bom.json"
            returned = bom_json.export(path)
            self.assertEqual(returned, path)
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("timestamp", text.lower())
            self.assertNotIn("generated_at", text.lower())
            document = json.loads(text)
            self.assertEqual(document["schema"], "besm6-bom-v1")
            self.assertEqual(
                document["totals"]["packages"], EXPECTED_PACKAGES)
            self.assertEqual(
                document["totals"]["sections_used"], EXPECTED_NAND)

            with self.assertRaises(FileExistsError):
                bom_json.export(path)
            self.assertEqual(path.read_text(encoding="utf-8"), text)

            other = Path(folder) / "bom-copy.json"
            bom_json.export(other)
            self.assertEqual(other.read_text(encoding="utf-8"), text)

    def test_export_matches_a_fresh_build(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bom.json"
            bom_json.export(path)
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(document, bom_json.build_bom())


if __name__ == "__main__":
    unittest.main()
