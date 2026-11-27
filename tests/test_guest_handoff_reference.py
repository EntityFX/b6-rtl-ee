"""Read-only guest-handoff reference vectors and comparison contract.

These tests never execute guest code and never start the target machine.  They
read the already exported C# fixture/reference directories and verify that the
reference annotates exactly what those exports can authorize.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tools"))

import guest_handoff_reference as G  # noqa: E402

FIXTURES = Path(os.environ.get("BESM6_FIXTURES_ROOT", SIM / "reports"))
FIXTURE = FIXTURES / "csharp-fortran"
REFERENCE = FIXTURES / "csharp-fortran-reference"
HELLO = FIXTURES / "csharp-hello"

BOOTSTRAP_WORDS = [
    0x1A7FFB038602, 0x0080FF000608, 0x0080F3000040, 0xFA5701090000,
    0x138608090000, 0x1F840C02200F, 0x0001CE0381CF, 0x00800F02000E,
    0xE0000200B601, 0x00000F008600, 0xE00000DA03BB, 0xFC0000090000,
]
BOOTSTRAP_TABLE = [
    183533445462124, 8, 141562122145921, 65536, 824633790471,
    69632, 824633790472, 69633, 824633790493,
]
FINAL_M = [
    0, 1213, 8336, 0, 8336, 8342, 15885, 527, 1375, 0,
    513, 1178, 1458, 279, 0, 22273,
]


def _tree_hashes(root: Path) -> dict[str, str]:
    result = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            result[str(path.relative_to(root))] = hashlib.sha256(
                path.read_bytes()).hexdigest()
    return result


class GuestHandoffReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if "BESM6_FIXTURES_ROOT" not in os.environ and (
                not FIXTURE.exists() or not REFERENCE.exists()):
            raise unittest.SkipTest("C# handoff fixtures not installed; see docs/monsys-bootstrap.md")
        cls.expected = G.collect(FIXTURE, REFERENCE)
        cls.expected_same_dir = G.collect(FIXTURE, FIXTURE)
        cls.load = cls.expected["vectors"][0]
        cls.stop = cls.expected["vectors"][1]

    # ---------------------------------------------------------------- load
    def test_load_boundary_is_exact_and_unexecuted(self):
        self.assertEqual(self.expected["schema"], "guest-handoff-reference-v1")
        self.assertEqual(self.expected["origin"]["kind"], "functional_hosted")
        self.assertFalse(self.expected["origin"]["hardwareOsBootProven"])
        self.assertEqual(self.expected["source"]["load_kind"],
                         "hosted-monsys-bootstrap")
        self.assertEqual(self.expected["source"]["requested_instruction_limit"],
                         1500000)
        self.assertEqual(self.load["id"], "load")
        self.assertEqual(self.load["boundary"], "prepared")
        self.assertEqual(self.load["result"]["status"], "not_started")
        self.assertEqual(self.load["counters"]["normalized_step"], 0)

        expected_registers = {
            "K": 1032, "H": 0, "A": 0, "Y": 0, "R": 0, "C": 0,
            "ApplyC": 0, "M14": 0,
        }
        for name, value in expected_registers.items():
            with self.subTest(register=name):
                self.assertEqual(self.load["registers"][name]["value"], value)
                self.assertEqual(self.load["registers"][name]["status"],
                                 "available")
        for name in ("M23", "M26", "M27"):
            with self.subTest(register=name):
                self.assertEqual(self.load["registers"][name]["status"],
                                 "not_applicable")
                self.assertIsNone(self.load["registers"][name]["value"])
        self.assertEqual(self.load["m_bank"], [0] * 16)

        self.assertEqual(self.load["memory"]["words"], 32768)
        self.assertEqual(self.load["memory"]["format"], "word48-be6")
        self.assertEqual(self.load["memory"]["sha256"],
                         "86d1184237a55ba232194a002ae689d597bea8c4d9985f5b45708b65d1ae5c71")
        self.assertEqual(self.load["output"]["value"], "")
        self.assertEqual(self.load["output"]["length"], 0)
        self.assertEqual(self.load["media"]["status"], "available")
        self.assertEqual(
            [(item["kind"], item["unit"], item["readOnly"], item["sha256"])
             for item in self.load["media"]["items"]],
            [("Disk", 24, True,
              "e26a2036011bc33a2671b052ea63eaa60b6f577235cfe7080837978d1df1118b"),
             ("Drum", 1, False,
              "124f66de0c9fd4b53863b3f17fb0b10ec6ccf6ab8470c366d15cb1f8bd12235d")])

    def test_unavailable_fields_are_explicit(self):
        fields = {entry["field"]: entry for entry in self.expected["unavailable"]}
        self.assertEqual(set(fields), {
            "M23", "M26", "M27", "trace.per_step", "media.final",
        })
        self.assertEqual(fields["trace.per_step"]["status"], "absent")
        self.assertEqual(fields["media.final"]["status"], "not_exported")
        self.assertEqual(self.stop["media"]["status"], "not_exported")
        self.assertEqual(self.stop["media"]["items"], [])
        self.assertIn("no post-run", self.stop["media"]["reason"])

    # ---------------------------------------------------------------- stop
    def test_stop_boundary_is_exact(self):
        self.assertEqual(self.stop["id"], "stop")
        self.assertEqual(self.stop["boundary"], "stop_completed")
        expected_registers = {
            "K": 280, "H": 0, "A": 0, "Y": 0, "R": 6, "C": 516,
            "ApplyC": 0, "M14": 0,
        }
        for name, value in expected_registers.items():
            with self.subTest(register=name):
                self.assertEqual(self.stop["registers"][name]["value"], value)
        for name in ("M23", "M26", "M27"):
            self.assertEqual(self.stop["registers"][name]["status"],
                             "not_exported")
        self.assertEqual(self.stop["m_bank"], FINAL_M)
        self.assertEqual(self.stop["m_bank"][14],
                         self.stop["registers"]["M14"]["value"])
        # The 0o53401 bootstrap address survives in M15, not in M14.
        self.assertEqual(self.stop["m_bank"][15], 22273)

        self.assertEqual(self.stop["memory"]["sha256"],
                         "0ea15d00ddf4b2c69af57822f236490d68a686e9f8804b72e935e80f153c1fe1")
        self.assertEqual(self.stop["output"]["length"], 2502)
        self.assertTrue(self.stop["output"]["value"].endswith(
            "\n≠\nHELLO, WORLD!\n"))
        result = self.stop["result"]["value"]
        self.assertEqual(result, {
            "success": True, "stopped": True, "k": 280,
            "instructions": 1365276, "errorMessage": None,
            "limitExceeded": False,
        })

    def test_counters_are_normalized_explicitly(self):
        counters = self.stop["counters"]
        self.assertEqual(counters["csharp_instructions"], 1365276)
        self.assertEqual(counters["python_step"], 1365277)
        self.assertEqual(counters["normalized_step"], 1365277)
        self.assertEqual(counters["python_step"],
                         counters["csharp_instructions"] + 1)
        self.assertIn("exclude final STOP", counters["convention"])

    def test_reference_copies_agree_except_requested_limit(self):
        self.assertEqual(self.expected_same_dir["vectors"], self.expected["vectors"])
        self.assertEqual(self.expected_same_dir["origin"], self.expected["origin"])
        self.assertEqual(
            self.expected_same_dir["source"]["requested_instruction_limit"],
            2000000)
        self.assertEqual(G.compare(self.expected_same_dir, self.expected), [])

    # ------------------------------------------------------------ compare
    def test_compare_clean_snapshot_has_no_diffs(self):
        self.assertEqual(G.compare(self.expected, self.expected), [])

    def test_compare_reports_valueAndMissing_diffs(self):
        actual = deepcopy(self.expected)
        actual["vectors"][1]["registers"]["K"]["value"] = 281
        actual["vectors"][1]["registers"]["H"]["value"] = 1
        actual["vectors"][1]["registers"]["M14"]["value"] = 22274
        actual["vectors"][1]["m_bank"][0] = 1
        actual["vectors"][1]["memory"]["data"][280] = 0
        actual["vectors"][1]["output"]["value"] += "X"
        del actual["vectors"][1]["registers"]["C"]
        diffs = G.compare(actual, self.expected)
        indexed = {(item["path"], item["kind"]): item for item in diffs}
        self.assertIn(("vectors[stop].registers.K", "value"), indexed)
        self.assertIn(("vectors[stop].registers.H", "value"), indexed)
        self.assertIn(("vectors[stop].registers.M14", "value"), indexed)
        self.assertIn(("vectors[stop].registers.C", "missing"), indexed)
        self.assertIn(("vectors[stop].m_bank[0]", "value"), indexed)
        self.assertTrue(any(item["path"].startswith("vectors[stop].memory.word[")
                            and item["kind"] == "value" for item in diffs))
        self.assertIn(("vectors[stop].output", "value"), indexed)
        self.assertEqual(indexed[("vectors[stop].registers.M14", "value")]["expected"],
                         0)
        self.assertEqual(indexed[("vectors[stop].registers.M14", "value")]["actual"],
                         22274)

    def test_compare_rejects_claims_for_unavailable_fields(self):
        actual = deepcopy(self.expected)
        actual["vectors"][1]["registers"]["M23"] = {
            "value": 0, "status": "available", "reason": None,
        }
        actual["vectors"][1]["media"] = {
            "status": "available",
            "items": [{"kind": "Drum", "unit": 1, "sha256": "made-up"}],
        }
        actual["vectors"].append({"id": "trace-step-1", "registers": {}})
        actual["trace"] = [{"step": 1, "k": 1032}]
        diffs = G.compare(actual, self.expected)
        indexed = {(item["path"], item["kind"]) for item in diffs}
        self.assertIn(("vectors[stop].registers.M23", "unverifiable_claim"),
                      indexed)
        self.assertIn(("vectors[stop].media", "unverifiable_claim"), indexed)
        self.assertIn(("vectors[trace-step-1]", "unverifiable_claim"), indexed)
        self.assertIn(("trace.per_step", "unverifiable_claim"), indexed)

    def test_compare_rejects_native_claim_over_hosted_reference(self):
        actual = deepcopy(self.expected)
        actual["origin"] = {
            "kind": "native_guest", "hardwareOsBootProven": True,
        }
        diffs = G.compare(actual, self.expected)
        indexed = {(item["path"], item["kind"]) for item in diffs}
        self.assertIn(("origin.kind", "origin_mismatch"), indexed)
        self.assertIn(("origin.hardwareOsBootProven", "origin_mismatch"), indexed)

    def test_compare_accepts_explicit_counter_normalization(self):
        actual = deepcopy(self.expected)
        actual["vectors"][1]["counters"] = {
            "csharp_instructions": 1365276, "step": 1365277,
        }
        self.assertEqual(G.compare(actual, self.expected), [])

        actual = deepcopy(self.expected)
        actual["vectors"][1]["counters"] = {"instructions": 1365275}
        diffs = G.compare(actual, self.expected)
        indexed = {(item["path"], item["kind"]): item for item in diffs}
        self.assertIn(("vectors[stop].counters.normalized_step", "value"), indexed)
        self.assertEqual(
            indexed[("vectors[stop].counters.normalized_step", "value")]["actual"],
            1365276)

    # ----------------------------------------------------------- evidence
    def test_bootstrap_words_and_empty_initial_vector_area(self):
        initial = self.load["memory"]["data"]
        final = self.stop["memory"]["data"]
        self.assertEqual(initial[1032:1044], BOOTSTRAP_WORDS)
        self.assertEqual(initial[1536:1545], BOOTSTRAP_TABLE)
        self.assertEqual([address for address in range(0x140, 0x180)
                          if initial[address]], [])
        self.assertEqual(final[0x168], 0xDA016A00817A)
        self.assertEqual(final[0x178], 0x8)

    def test_hello_raw_program_fixture_uses_same_contract(self):
        if not HELLO.exists() and "BESM6_FIXTURES_ROOT" not in os.environ:
            self.skipTest("C# hello fixture not installed; see docs/monsys-bootstrap.md")
        hello = G.collect(HELLO, HELLO)
        self.assertEqual(hello["source"]["load_kind"], "raw-program")
        self.assertEqual(hello["vectors"][0]["registers"]["K"]["value"], 512)
        self.assertEqual(len(hello["vectors"][0]["media"]["items"]), 1)
        self.assertEqual(hello["vectors"][0]["media"]["items"][0]["kind"],
                         "Drum")
        stop = hello["vectors"][1]
        self.assertEqual(stop["registers"]["K"]["value"], 513)
        self.assertEqual(stop["registers"]["H"]["value"], 1)
        self.assertEqual(stop["registers"]["R"]["value"], 4)
        self.assertEqual(stop["m_bank"][14], 514)
        self.assertEqual(stop["output"]["value"], "HI\n")
        self.assertEqual(stop["result"]["value"]["instructions"], 2)
        self.assertEqual(stop["counters"]["normalized_step"], 3)
        self.assertEqual(stop["memory"]["sha256"],
                         hello["vectors"][0]["memory"]["sha256"])
        self.assertEqual(G.compare(hello, hello), [])

    def test_tool_is_read_only_and_non_executing(self):
        source_path = SIM / "tools" / "guest_handoff_reference.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = set()
        calls = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls.add(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    calls.add(node.func.attr)
        self.assertFalse(imports & {
            "subprocess", "os", "shutil", "tempfile", "socket",
            "chips", "harness", "machine_core", "dotnet",
        })
        self.assertFalse(calls & {
            "write", "write_text", "write_bytes", "mkdir", "unlink",
            "rmdir", "remove", "system", "Popen", "run", "call",
            "check_output", "execute_half", "Step", "Mach",
        })

        before = _tree_hashes(FIXTURE)
        before.update(_tree_hashes(REFERENCE))
        G.collect(FIXTURE, REFERENCE)
        after = _tree_hashes(FIXTURE)
        after.update(_tree_hashes(REFERENCE))
        self.assertEqual(before, after)

    def test_bad_manifest_and_missing_reference_fail_explicitly(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "fixture.json").write_text(json.dumps({
                "schema": "besm6-csharp-fixture-v1",
                "physicalControlBits": "invented-control-bits",
                "execution": "not-executed",
                "hardwareOsBootProven": False,
                "loadKind": "raw-program",
            }), encoding="utf-8")
            with self.assertRaises(ValueError):
                G.collect(root, root)
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(FileNotFoundError):
                G.collect(FIXTURE, temporary)


if __name__ == "__main__":
    unittest.main()
