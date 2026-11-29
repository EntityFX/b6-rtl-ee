"""Synthetic-trace tests for the retire-boundary differential comparer.

The C# comparer is built into a temporary opt-in CLI.  No gate machine, guest
executor, Functional S7 executor or host math service is involved: these tests
feed explicitly constructed samples into the independent comparer and check
that it reports both real agreement and real disagreement.
"""
from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "tools"))

import gate_retire_compare as GRC  # noqa: E402


def word50(left: int = 0xABCDEF, right: int = 0x123456,
           control48: bool = True, control49: bool = False) -> int:
    return (left << 24) | right | (int(control48) << 48) | (int(control49) << 49)


def make_boundary(boundary_id: str = "retire:7", retire_index: int = 7,
                  step: int = 140) -> dict:
    return {
        "id": boundary_id,
        "step": step,
        "retireIndex": retire_index,
        "clock": 2,
        "slice": "retire",
        "half": 0,
        "retired": True,
        "registers": {
            "k": 0o123,
            "a": 0x112233445566,
            "y": 0x665544332211,
            "r": 5,
            "c": 0o17,
            "applyC": True,
            "h": False,
            "m": [0, 11, 22, 33, 44, 55, 66, 77, 88, 99, 110, 121, 132, 143, 154, 165],
        },
        "word": {
            "value50": word50(),
            "leftHalf": 0xABCDEF,
            "rightHalf": 0x123456,
            "control48": True,
            "control49": False,
            "half": 0,
            "selectedHalf": 0xABCDEF,
        },
        "memory": {
            "logicalAddress": 0o123,
            "physicalAddress": 0x2345,
            "bank": 1,
            "page": 2,
            "offset": 3,
            "pageMapEntry": 2,
            "crossesBank": False,
            "crossesPage": False,
            "selectionSource": "identity-page-map",
        },
        "carry": {"carryIn": True, "carryOut": False, "slice": 0, "clock": 2},
        "hazards": {
            "available": True,
            "selfModification": False,
            "storeToFetchWindow": False,
            "interruptPending": False,
            "preempted": False,
            "interruptVector": None,
            "boundaryKind": "ordinary",
        },
        "events": [
            {"kind": "RPK", "step": step - 4, "sequence": 0},
            {"kind": "PVR", "step": step - 3, "sequence": 1},
            {"kind": "SPOP", "step": step - 2, "sequence": 2},
            {"kind": "IZOP", "step": step - 1, "sequence": 3},
            {"kind": "MEMORY_WRITE", "step": step - 1, "sequence": 4},
            {"kind": "RETIRE", "step": step, "sequence": 5},
        ],
    }


def set_path(document: dict, path: str, value) -> None:
    parts = path.split(".")
    current = document
    for part in parts[:-1]:
        current = current[int(part)] if part.isdigit() else current[part]
    last = parts[-1]
    if last.isdigit():
        current[int(last)] = value
    else:
        current[last] = value


class GateRetireComparerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not installed")
        try:
            cls.executable, cls.dll = GRC.prepare_cli(cls.dotnet)
        except RuntimeError as error:
            raise unittest.SkipTest(f"C# comparer build failed: {error}") from error
        cls.temp = tempfile.TemporaryDirectory()
        cls.counter = itertools.count()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def compare(self, gate_boundaries, oracle_boundaries):
        gate = {"schema": GRC.SOURCE.name, "source": "synthetic-gate",
                "boundaries": gate_boundaries}
        oracle = {"schema": "besm6-retire-trace-v1", "source": "synthetic-oracle",
                  "boundaries": oracle_boundaries}
        index = next(self.counter)
        gate_path = Path(self.temp.name) / f"gate-{index}.json"
        oracle_path = Path(self.temp.name) / f"oracle-{index}.json"
        gate_path.write_text(json.dumps(gate), encoding="utf-8")
        oracle_path.write_text(json.dumps(oracle), encoding="utf-8")
        return GRC.compare_files(gate_path, oracle_path, self.dotnet)

    def test_complete_synthetic_boundaries_verify_without_readiness_change(self):
        _, verdict = self.compare([make_boundary()], [make_boundary()])
        self.assertEqual(verdict["status"], "verified")
        self.assertTrue(verdict["verified"])
        self.assertEqual(verdict["counts"]["verifiedBoundaries"], 1)
        self.assertEqual(verdict["mismatches"], [])
        self.assertFalse(verdict["hardwareOsBootProven"])
        self.assertEqual(verdict["timingStatus"], "unknown")
        self.assertEqual(verdict["readiness"]["beforePercent"], 38.4)
        self.assertEqual(verdict["readiness"]["afterPercent"], 38.4)

    def test_field_mismatches_produce_structured_records(self):
        mutations = (
            ("registers.a", 0x112233445568, "Registers", "registers.a"),
            ("registers.m.3", 999, "Registers", "registers.m3"),
            ("word.control49", True, "Word", "word.control49.gateConsistency"),
            ("word.rightHalf", 0x999999, "Word", "word.rightHalf.gateConsistency"),
            ("word.half", 1, "Word", "word.half"),
            ("memory.physicalAddress", 0x9999, "MemorySelection", "memory.physicalAddress"),
            ("memory.bank", 2, "MemorySelection", "memory.bank"),
            ("carry.carryOut", True, "Carry", "carry.carryOut"),
            ("hazards.selfModification", True, "Hazards", "hazards.selfModification"),
            ("hazards.interruptPending", True, "Hazards", "hazards.interruptPending"),
            ("events.0.kind", "IZOP", "Events", "events[0].kind"),
            ("events.2.kind", "MEMORY_WRITE", "Events", "events[2].kind"),
        )
        for path, value, dimension, field in mutations:
            with self.subTest(path=path):
                gate = make_boundary()
                set_path(gate, path, value)
                comparison, verdict = self.compare([gate], [make_boundary()])
                self.assertEqual(verdict["status"], "mismatch")
                self.assertFalse(verdict["verified"])
                self.assertTrue(any(
                    item["dimension"] == dimension and item["field"] == field
                    for item in verdict["mismatches"]), verdict["mismatches"])
                self.assertTrue(any(
                    boundary["verdict"] == "Mismatch"
                    for boundary in comparison["boundaries"]))

    def test_irq_preemption_and_trap_halt_boundary_can_verify(self):
        gate = make_boundary("retire:8", 8, 148)
        oracle = make_boundary("retire:8", 8, 148)
        for boundary in (gate, oracle):
            boundary["hazards"].update({
                "selfModification": True,
                "storeToFetchWindow": True,
                "interruptPending": True,
                "preempted": True,
                "interruptVector": 0o140,
                "boundaryKind": "irq-preempt",
            })
            boundary["events"] = [
                {"kind": "RPK", "sequence": 0},
                {"kind": "TRAP", "sequence": 1},
                {"kind": "IRQ", "sequence": 2},
                {"kind": "PREEMPT", "sequence": 3},
                {"kind": "HALT", "sequence": 4},
                {"kind": "RETIRE", "sequence": 5},
            ]
        _, verdict = self.compare([gate], [oracle])
        self.assertEqual(verdict["status"], "verified")

        gate["hazards"]["preempted"] = False
        _, verdict = self.compare([gate], [oracle])
        self.assertEqual(verdict["status"], "mismatch")
        self.assertTrue(any(item["field"] == "hazards.preempted"
                            for item in verdict["mismatches"]))

    def test_missing_required_evidence_is_executed_not_verified(self):
        gate = make_boundary()
        oracle = make_boundary()
        oracle["carry"] = None
        _, verdict = self.compare([gate], [oracle])
        self.assertEqual(verdict["status"], "executed")
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["counts"]["verifiedBoundaries"], 0)
        self.assertTrue(any(item["dimension"] == "Carry"
                            for item in verdict["unknownDimensions"]))

    def test_unpaired_boundary_is_not_verified(self):
        _, verdict = self.compare(
            [make_boundary("retire:7", 7), make_boundary("retire:9", 9)],
            [make_boundary("retire:7", 7)])
        self.assertEqual(verdict["status"], "mismatch")
        self.assertTrue(any(item["field"] == "gateOnly" for item in verdict["mismatches"]))

    def test_hash_only_evidence_is_unknown(self):
        index = next(self.counter)
        gate_path = Path(self.temp.name) / f"hash-gate-{index}.json"
        oracle_path = Path(self.temp.name) / f"hash-oracle-{index}.json"
        gate_path.write_text(json.dumps({
            "schema": "besm6-gate-machine-run-v1",
            "stateSha256": "5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e",
            "stateTrace": ["a"] * 20,
            "verified": False,
        }), encoding="utf-8")
        oracle_path.write_text(json.dumps({
            "memorySha256": "0" * 64,
            "cpu": {"k": 1},
        }), encoding="utf-8")
        _, verdict = GRC.compare_files(gate_path, oracle_path, self.dotnet)
        self.assertEqual(verdict["status"], "unknown")
        self.assertFalse(verdict["verified"])
        self.assertEqual(verdict["counts"]["pairedBoundaries"], 0)
        self.assertTrue(any("hash-only" in note for note in verdict["notes"]))

    def test_known_exports_normalise_without_false_verification(self):
        gate_report = {
            "schema": "besm6-gate-machine-run-v1",
            "retired": 1,
            "cpuTrace": [{
                "step": 12, "retired": 1, "k": 0o123, "h": False,
                "a": 0x112233445566, "y": 0x665544332211, "r": 5,
                "fdOp": 1, "fdW": "0xABCDEF", "hw": "0x123456",
                "fdEa": 0o123, "memAddr": 0o123, "memPhys": 2,
                "memDout": hex(word50()), "rpk": "One", "spop": "Zero",
                "retire": "One", "trap": "Zero", "halted": "Zero",
            }],
            "stateSha256": "c" * 64,
        }
        oracle_record = {
            "step": 1,
            "k": 0o123,
            "word": hex(word50()),
            "cpu": {
                "k": 0o123, "a": 0x112233445566, "y": 0x665544332211,
                "r": 5, "c": 0o17, "applyC": True, "rightHalf": False,
                "m": [0] + [i for i in range(1, 16)],
            },
        }
        index = next(self.counter)
        gate_path = Path(self.temp.name) / f"report-{index}.json"
        oracle_path = Path(self.temp.name) / f"oracle-records-{index}.json"
        gate_path.write_text(json.dumps(gate_report), encoding="utf-8")
        oracle_path.write_text(json.dumps(oracle_record), encoding="utf-8")
        normalized_gate = GRC.normalize_trace(gate_report, "gate")
        self.assertEqual(len(normalized_gate["boundaries"]), 1)
        self.assertIsNone(normalized_gate["boundaries"][0]["carry"])
        self.assertIsNone(normalized_gate["boundaries"][0]["events"])
        _, verdict = GRC.compare_files(gate_path, oracle_path, self.dotnet)
        self.assertEqual(verdict["status"], "executed")
        self.assertFalse(verdict["verified"])
        self.assertTrue(any(item["dimension"] == "Events"
                            for item in verdict["unknownDimensions"]))

    def test_csharp_self_test_reports_pass_and_mismatch(self):
        output = GRC.self_test(self.dotnet)
        self.assertEqual(output["passStatus"], "Verified")
        self.assertEqual(output["mismatchStatus"], "Mismatch")

    def test_cli_writes_machine_readable_verdict(self):
        gate = {"schema": "besm6-retire-trace-v1", "boundaries": [make_boundary()]}
        oracle = {"schema": "besm6-retire-trace-v1", "boundaries": [make_boundary()]}
        index = next(self.counter)
        gate_path = Path(self.temp.name) / f"cli-gate-{index}.json"
        oracle_path = Path(self.temp.name) / f"cli-oracle-{index}.json"
        verdict_path = Path(self.temp.name) / f"cli-verdict-{index}.json"
        gate_path.write_text(json.dumps(gate), encoding="utf-8")
        oracle_path.write_text(json.dumps(oracle), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(SIM / "tools" / "gate_retire_compare.py"),
             str(gate_path), str(oracle_path), "--dotnet", self.dotnet,
             "--verdict-out", str(verdict_path), "--json"],
            capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr)
        emitted = json.loads(result.stdout)
        on_disk = json.loads(verdict_path.read_text(encoding="utf-8"))
        self.assertEqual(emitted, on_disk)
        self.assertEqual(emitted["status"], "verified")
        self.assertFalse(emitted["hardwareOsBootProven"])


if __name__ == "__main__":
    unittest.main()
