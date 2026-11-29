"""C#-owned NetList structural verification.

Python is used only as the toolchain: it exports the deterministic composite
binary and invokes the C# verifier.  The structural checks and the repeatable
state evaluation happen inside ``MachineNetlistVerifier``/``GateMachine``; no
Python evaluator participates in the verification decision.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))

import export_gate_machine as EGM  # noqa: E402
import gate_composite as COMP  # noqa: E402


class GateCSharpNetlistVerifyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not available")
        cls.temp = tempfile.TemporaryDirectory()
        cls.netlist_dir = Path(cls.temp.name) / "composite"
        EGM.export_slice(COMP.build_composite_slice(), cls.netlist_dir)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def _run(self, *extra: str) -> dict:
        result = subprocess.run(
            [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
             "-c", "Release", "--no-build", "--",
             "--machine-dir", str(self.netlist_dir), *extra],
            capture_output=True, text=True, timeout=600,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_csharp_verifier_accepts_composite_and_is_repeatable(self):
        report = self._run("--machine-verify", "--machine-verify-steps", "24")
        verification = report["netlistVerification"]
        self.assertTrue(verification["ok"], verification["errors"])
        self.assertEqual(verification["kind"], "composite")
        self.assertEqual(verification["executedSteps"], 24)
        self.assertRegex(verification["binarySha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(verification["repeatableStateSha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(verification["reportSha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(verification["errors"], [])

    def test_csharp_verifier_keeps_non_guest_claims(self):
        report = self._run("--machine-verify", "--machine-verify-steps", "8")
        self.assertEqual(report["guestExecution"], "none")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timingStatus"], "unknown")


if __name__ == "__main__":
    unittest.main()
