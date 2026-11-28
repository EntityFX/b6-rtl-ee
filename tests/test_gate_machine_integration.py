"""Cross-language v2 integration for the parallel address/register slices.

The Python references use the shared ``_evaluate_linked`` link-phase evaluator,
whereas the C# runner parses the exported binary.  Matching state hashes check
the exporter as well as the runner.  These are isolated logical slices: no
instruction execution, guest boot, DRAM timing or electrical qualification.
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

import cpu_internal_netlist as CIN  # noqa: E402
import export_gate_machine as EGM  # noqa: E402
import gate_address_bridge as AB  # noqa: E402
import gate_register_file as RF  # noqa: E402
from netlist import Logic  # noqa: E402


class GateMachineIntegrationTests(unittest.TestCase):
    steps = 20

    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not installed")
        project = SIM / "tools" / "GateSimCSharp"
        build = subprocess.run(
            [cls.dotnet, "build", str(project), "-c", "Release", "--nologo"],
            capture_output=True, text=True, timeout=300,
        )
        if build.returncode != 0:
            raise unittest.SkipTest(f"GateSimCSharp build failed: {build.stderr[-1000:]}")

    def _run_csharp(self, spec, directory_name):
        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / directory_name)
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["slice"]["kind"], spec.kind)
            self.assertEqual(manifest["slice"]["width"], spec.width)
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(self.steps), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["machine"]["kind"], spec.kind)
            self.assertEqual(report["machine"]["width"], spec.width)
            self.assertEqual(report["machine"]["gates"],
                             sum(len(circuit.gates) for _, circuit in spec.circuits))
            self.assertEqual(report["machine"]["links"], len(spec.links))
            self.assertEqual(report["machine"]["dff"], spec.width)
            self.assertEqual(len(report["finalState"]), spec.width)
            self.assertEqual(report["steps"], self.steps)
            self.assertFalse(report["hardwareOsBootProven"])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")
            return report, manifest

    def test_address_bridge_python_matches_csharp(self):
        spec = AB.build_address_bridge_slice()
        state = AB.address_bridge_initial_state(spec)
        expected = []
        for step in range(self.steps):
            state = AB.address_bridge_reference(
                spec, AB.address_bridge_inputs(step), state)
            expected.append(CIN.state_hash(state))

        report, manifest = self._run_csharp(spec, "address-bridge-netlist")
        self.assertEqual(report["stateTrace"], expected)
        self.assertEqual(report["stateSha256"], expected[-1])
        self.assertEqual(
            report["machine"]["binarySha256"],
            manifest["format"]["binary_sha256"],
        )
        self.assertEqual(expected[-1],
                         "bd6f1785fc0de5879dd62824966cdddf2b58712ebc3b26558351dec797620f7c")

    def test_register_file_python_matches_csharp(self):
        spec = RF.build_register_file_slice()
        levels = {0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X}
        state = tuple(levels[record["initial"]] for record in spec.dff)
        expected = []
        for step in range(self.steps):
            state = RF.register_file_reference(
                spec, RF.register_file_inputs(step), state)
            expected.append(CIN.state_hash(state))

        report, manifest = self._run_csharp(spec, "register-file-netlist")
        self.assertEqual(report["stateTrace"], expected)
        self.assertEqual(report["stateSha256"], expected[-1])
        self.assertEqual(
            report["machine"]["binarySha256"],
            manifest["format"]["binary_sha256"],
        )
        self.assertEqual(expected[-1],
                         "d2b6d32df6970e5293345423d93023cdcc090117da3c86d96431752b44ccb6a3")


if __name__ == "__main__":
    unittest.main()
