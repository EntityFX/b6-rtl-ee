import json
from pathlib import Path
import unittest

SIM = Path(__file__).resolve().parents[1]
DOC = SIM / "docs" / "b-verified-evidence-pack.md"
JSON_PATH = SIM / "chip_specs" / "evidence" / "b-verified-requirements.json"

REQUIRED_TYPES = {
    "k155la3", "k1533ip3", "k1533ip4", "k1531ip3", "k1531ip4", "k1531ip16",
    "k565ru5", "k573rf2", "k584vm1", "k155tm2", "k1533tm2",
}
REQUIRED_FIELDS = {
    "pinout", "function_table", "polarity", "setup_hold_recovery_removal",
    "ras_cas_ac", "supply", "package", "source_scan_page",
}
ALLOWED_STATUSES = {"user_accepted", "missing"}


class BVerifiedEvidencePackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = DOC.read_text(encoding="utf-8")
        cls.data = json.loads(JSON_PATH.read_text(encoding="utf-8"))

    def test_files_exist(self):
        self.assertTrue(DOC.is_file(), DOC)
        self.assertTrue(JSON_PATH.is_file(), JSON_PATH)

    def test_json_schema_and_user_accepted_status(self):
        self.assertEqual(self.data["schema"], "besm6-b-verified-evidence-v2")
        self.assertEqual(self.data["kind"], "evidence-pack")
        self.assertTrue(self.data["verified"])
        self.assertTrue(self.data["user_accepted"])
        self.assertEqual(self.data["status"], "user_accepted_provisional")
        self.assertEqual(set(self.data["status_vocab"]), ALLOWED_STATUSES)
        self.assertEqual(set(self.data["required_fields"]), REQUIRED_FIELDS)

    def test_all_required_types_present_and_user_accepted(self):
        types = {entry["id"]: entry for entry in self.data["types"]}
        self.assertEqual(set(types), REQUIRED_TYPES)
        for type_id, entry in types.items():
            self.assertEqual(entry["b_verified_status"], "user_accepted", type_id)
            self.assertIn(entry["spec_confidence"], {"secondary", "provisional", "user_accepted"}, type_id)
            spec_path = SIM / entry["spec_file"]
            self.assertTrue(spec_path.is_file(), f"{type_id}: {spec_path}")
            self.assertEqual(set(entry["fields"]), REQUIRED_FIELDS, type_id)
            for field, payload in entry["fields"].items():
                self.assertIn(payload["status"], ALLOWED_STATUSES, f"{type_id}.{field}")
                self.assertNotEqual(payload["status"], "verified", f"{type_id}.{field}")
                if payload["status"] == "user_accepted":
                    self.assertIsNotNone(payload.get("primary_source"), f"{type_id}.{field}")
                self.assertIsInstance(payload.get("forbidden"), str, f"{type_id}.{field}")
                self.assertTrue(payload["forbidden"].strip(), f"{type_id}.{field}")

    def test_no_silent_fabrication_markers(self):
        # v2 allows user-accepted citations/notes; still forbid field-level verified=true claims.
        text = JSON_PATH.read_text(encoding="utf-8")
        self.assertNotRegex(text, r'"verified"\s*:\s*true(?=[^\n]*field)')  # coarse guard
        # ensure no field payload contains verified: true
        for entry in self.data["types"]:
            for field, payload in entry["fields"].items():
                self.assertNotIn("verified", payload, f"{entry['id']}.{field}")

    def test_doc_mentions_types_and_status(self):
        for token in [
            "B-verified evidence pack", "user_accepted",
            "K155LA3", "K1533IP3", "K1533IP4", "K1531IP3", "K1531IP4", "K1531IP16",
            "K565RU5", "K573RF2", "K584VM1", "K155TM2", "K1533TM2",
        ]:
            self.assertIn(token, self.doc, token)

    def test_acceptance_priority_and_user_parameters(self):
        priority = self.data["acceptance_priority"]
        self.assertEqual([item["priority"] for item in priority], [1, 2, 3, 4, 5])
        self.assertEqual(priority[0]["type"], "K1531IP16")
        self.assertEqual(priority[1]["type"], "K565RU5")
        self.assertEqual(priority[2]["type"], "K584VM1")
        self.assertEqual(priority[3]["type"], "K573RF2")
        self.assertEqual(priority[4]["types"], ["K155TM2", "K1533TM2"])

        types = {entry["id"]: entry for entry in self.data["types"]}
        priority_ids = {"k1531ip16", "k565ru5", "k584vm1", "k573rf2", "k155tm2", "k1533tm2"}
        for type_id in priority_ids:
            payload = types[type_id]["user_accepted_parameters"]
            self.assertEqual(payload["status"], "user_accepted_provisional", type_id)
            self.assertEqual(payload["source"], "docs/archive/bv-intake.md", type_id)
            self.assertIn("citation_status", payload, type_id)
            spec = json.loads((SIM / types[type_id]["spec_file"]).read_text(encoding="utf-8"))
            self.assertEqual(spec["user_accepted_parameters"], payload, type_id)

        tm2_marker = "не нормируется в доступном листе"
        for type_id in ("k155tm2", "k1533tm2"):
            self.assertIn(tm2_marker, types[type_id]["fields"]["setup_hold_recovery_removal"]["note"])
        self.assertIn("конфликт 128/256", types["k565ru5"]["fields"]["ras_cas_ac"]["note"])
        self.assertIn("missing_detail", types["k1531ip16"]["fields"]["function_table"]["note"])


if __name__ == "__main__":
    unittest.main()
