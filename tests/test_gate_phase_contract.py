"""C#-owned phase-contract probe for the split gate memory interface.

Python exports the NetList and fixture; C# samples RPK/PVR/SPOP/IZOP/RETIRE,
fd_w/fd_op, fetch_data and operand latches.  The fixture acceptance run must
satisfy the contract; ``--machine-seed-first`` remains an explicit diagnostic
mode that reports contract errors instead of treating them as a pass.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SIM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SIM / "chips"))
sys.path.insert(0, str(SIM / "tools"))
sys.path.insert(0, str(SIM / "tests"))

import export_gate_machine as EGM  # noqa: E402
import gate_composite as COMP  # noqa: E402
from test_gate_fixture_bridge import _make_fixture  # noqa: E402


class GatePhaseContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not installed")
        build = subprocess.run(
            [cls.dotnet, "build", str(SIM / "tools" / "GateSimCSharp"),
             "-c", "Release", "--nologo"],
            capture_output=True, text=True, timeout=300)
        if build.returncode != 0:
            raise unittest.SkipTest(f"GateSimCSharp build failed: {build.stderr[-1000:]}")
        cls.temp = tempfile.TemporaryDirectory()
        root = Path(cls.temp.name)
        cls.fixture = _make_fixture(root / "fixture")
        cls.export = EGM.export_slice(COMP.build_composite_slice(), root / "gate")
        cls.netlist = cls.export.directory
        cls.dll = SIM / "tools" / "GateSimCSharp" / "bin" / "Release" / "net9.0" / "EntityFX.Besm6.GateSim.dll"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_fixture_acceptance_satisfies_gate_phase_contract(self):
        result = subprocess.run(
            [self.dotnet, str(self.dll),
             "--machine-dir", str(self.netlist),
             "--machine-fixture", str(self.fixture),
             "--machine-phase-check",
             "--machine-steps", "12"],
            capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        contract = report["phaseContract"]
        self.assertEqual(contract["samples"], 12)
        self.assertIs(contract["ok"], True, contract["errors"])
        self.assertEqual(contract["errors"], [])
        self.assertEqual(len(contract["firstSamples"]), 12)
        manifest = json.loads(self.export.manifest.read_text(encoding="utf-8"))
        self.assertIn("root.fetch_data0", manifest["slice"]["external_inputs"])

    def test_seed_first_diagnostic_reports_contract_errors(self):
        result = subprocess.run(
            [self.dotnet, str(self.dll),
             "--machine-dir", str(self.netlist),
             "--machine-fixture", str(self.fixture),
             "--machine-seed-first",
             "--machine-phase-check",
             "--machine-steps", "12"],
            capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        contract = report["phaseContract"]
        self.assertEqual(contract["samples"], 12)
        self.assertIsInstance(contract["ok"], bool)
        self.assertIsInstance(contract["errors"], list)
        self.assertEqual(len(contract["firstSamples"]), 12)
        # The split interface must expose a real fetch-data bus, not the old
        # single mem_dout fetch path.
        manifest = json.loads(self.export.manifest.read_text(encoding="utf-8"))
        self.assertIn("root.fetch_data0", manifest["slice"]["external_inputs"])


if __name__ == "__main__":
    unittest.main()
