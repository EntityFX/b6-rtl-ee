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
import gate_microsequence as MS  # noqa: E402
import gate_alu52 as ALU  # noqa: E402
import gate_dram_control as DRAM  # noqa: E402
import gate_guest_io as GUEST  # noqa: E402
import gate_arch_address as ARCH  # noqa: E402
import gate_composite as COMP  # noqa: E402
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
            # Every NAND is assigned to one named block.  This prevents a
            # package/budget report from silently merging separate logical
            # owners (registers/control/ALU/device boundary).
            blocks = manifest["blocks"]
            self.assertEqual([row["index"] for row in blocks],
                             list(range(len(spec.circuits))))
            self.assertEqual(sum(row["gates"] for row in blocks),
                             manifest["format"]["nand_gates"])
            self.assertEqual(sum(row["packages"] for row in blocks),
                             manifest["format"]["packages"])
            self.assertEqual(manifest["slice"]["front_blocks"],
                             getattr(spec, "front_blocks", 1))
            self.assertEqual(manifest["slice"]["early_blocks"],
                             getattr(spec, "early_blocks", 0))
            self.assertEqual(manifest["format"]["early_links"],
                             sum(kind == "early" for kind, _, _ in spec.links))
            if spec.kind == "composite":
                names = {row["name"] for row in blocks}
                self.assertIn("alu_arith", names)
                self.assertIn("alu_exp", names)
                self.assertGreater(next(row["gates"] for row in blocks
                                        if row["name"] == "alu_arith"), 0)
                self.assertGreater(next(row["gates"] for row in blocks
                                        if row["name"] == "alu_exp"), 0)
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

    def _trace(self, spec, reference, inputs_for_step, initial):
        state = initial
        trace = []
        for step in range(self.steps):
            state = reference(spec, inputs_for_step(step), state)
            trace.append(CIN.state_hash(state))
        return trace

    def _assert_cross_language(self, spec, expected, directory_name, final_hash):
        report, manifest = self._run_csharp(spec, directory_name)
        self.assertEqual(report["stateTrace"], expected)
        self.assertEqual(report["stateSha256"], expected[-1])
        self.assertEqual(expected[-1], final_hash)
        self.assertEqual(
            report["machine"]["binarySha256"],
            manifest["format"]["binary_sha256"],
        )
        self.assertEqual(manifest["slice"]["front_blocks"],
                         getattr(spec, "front_blocks", 1))

    def test_microsequence_python_matches_csharp(self):
        spec = MS.build_microsequence_slice()
        initial = tuple(MS.INITIAL_LEVELS[record["initial"]]
                        for record in spec.dff)
        expected = self._trace(
            spec, MS.microsequence_reference, MS.microsequence_inputs, initial)
        self._assert_cross_language(
            spec, expected, "microsequence-netlist",
            "f921373126f991e9565d72dd6e0b7efed41cf17357cf0736a13eecaae140e49e")

    def test_alu52_python_matches_csharp(self):
        spec = ALU.build_alu52_slice()
        expected = self._trace(
            spec, ALU.alu52_reference, ALU.alu52_inputs,
            ALU.alu52_initial_state(spec))
        self._assert_cross_language(
            spec, expected, "alu52-netlist",
            "41f1bf8f73b8eb0ef5b3e94c02d8ef5336354b6cca5b9457319e4662a240d362")

    def test_dram_control_python_matches_csharp(self):
        spec = DRAM.build_dram_control_slice()
        expected = self._trace(
            spec, DRAM.dram_control_reference, DRAM.dram_control_inputs,
            DRAM.initial_state(spec))
        self._assert_cross_language(
            spec, expected, "dram-control-netlist",
            "85b80fcf1cd5aa0604d76072cc0a2f83389c359fb5788c392fd9254ca99006ea")

    def test_guest_io_python_matches_csharp(self):
        spec = GUEST.build_guest_io_slice()
        expected = self._trace(
            spec, GUEST.guest_io_reference, GUEST.guest_io_inputs,
            GUEST.guest_io_initial_state(spec))
        self._assert_cross_language(
            spec, expected, "guest-io-netlist",
            "61ea28f953fd7d7d73298a4e9ebe592d0e85366d4826c27befcefa1491a25f03")

    def test_arch_address_python_matches_csharp(self):
        spec = ARCH.build_arch_address_slice()
        expected = self._trace(
            spec, ARCH.arch_address_reference, ARCH.arch_address_inputs,
            ARCH.arch_address_initial_state(spec))
        self._assert_cross_language(
            spec, expected, "arch-address-netlist",
            "762af90fb02c014bee012e5b74bbca8e916346483749df5802ff420cc3adc95a")

    def test_full_composite_python_matches_csharp(self):
        spec = COMP.build_composite_slice()
        initial = tuple({0: Logic.ZERO, 1: Logic.ONE, 2: Logic.X, 3: Logic.Z}[record["initial"]]
                        for record in spec.dff)
        expected = []
        state = initial
        for step in range(self.steps):
            state = COMP.composite_reference(
                spec, COMP.composite_inputs(step, spec), state)
            expected.append(CIN.state_hash(state))
        report, manifest = self._run_csharp(spec, "composite-netlist")
        self.assertEqual(report["stateTrace"], expected)
        self.assertEqual(report["stateSha256"], expected[-1])
        self.assertEqual(expected[-1],
                         "5313595fa9e35a412fba56431b8bd00f83bd6b7a8bb8128139723f0c61222f8e")
        self.assertEqual(report["machine"]["binarySha256"],
                         "acfbff8240252f2d4d8bb0f7c391977299e9e394d4fbd5092b0093403a150b29")
        self.assertEqual(report["machine"]["binarySha256"],
                         manifest["format"]["binary_sha256"])
        self.assertEqual(report["machine"]["frontBlocks"], 18)
        self.assertEqual(manifest["slice"]["front_blocks"], 18)
        self.assertEqual(report["machine"]["earlyBlocks"], 13)
        self.assertEqual(manifest["slice"]["early_blocks"], 13)
        self.assertEqual(report["guestExecution"], "none")


if __name__ == "__main__":
    unittest.main()
