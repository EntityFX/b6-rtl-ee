import json
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
for path in (str(SIM),):
    if path not in sys.path:
        sys.path.insert(0, path)

import tools.chip_spec_evidence_lint as lint  # noqa: E402

EVIDENCE = SIM / "chip_specs" / "evidence" / "b-verified-requirements.json"


class ChipSpecEvidenceLintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(EVIDENCE.read_text(encoding="utf-8"))

    def test_normal_file_passes(self):
        issues = lint.lint_file(EVIDENCE)
        self.assertEqual(issues, [])

    def test_deterministic(self):
        first = lint.lint_file(EVIDENCE)
        second = lint.lint_file(EVIDENCE)
        self.assertEqual(first, second)
        self.assertEqual(first, [])

        data_copy = json.loads(json.dumps(self.data))
        self.assertEqual(lint.lint_data(data_copy, source="mem"), lint.lint_data(data_copy, source="mem"))

    def test_catches_bad_v2_contract(self):
        bad = json.loads(json.dumps(self.data))
        bad["verified"] = False
        bad["user_accepted"] = False
        bad["status"] = "blocked"
        bad["types"][0]["b_verified_status"] = "blocked"
        bad["types"][0]["fields"]["pinout"]["status"] = "bogus"
        bad["types"][0]["fields"]["pinout"]["primary_source"] = None
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "bad-evidence.json"
            path.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")
            issues = lint.lint_file(path)

        joined = "\n".join(issues)
        self.assertTrue(issues)
        self.assertIn("top-level verified must be true for v2 user-accepted pack", joined)
        self.assertIn("top-level user_accepted must be true for v2", joined)
        self.assertIn("b_verified_status must be 'user_accepted'", joined)
        self.assertIn("status must be one of", joined)

    def test_catches_verified_claim_in_field(self):
        bad = json.loads(json.dumps(self.data))
        bad["types"][0]["fields"]["pinout"]["verified"] = True
        issues = lint.lint_data(bad, source="fixture")
        self.assertTrue(any("verified claims are forbidden" in i for i in issues))


if __name__ == "__main__":
    unittest.main()
