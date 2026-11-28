"""Cross-language gate-level sequential slice: Python reference vs C# runner.

This is a small CPU-internal NAND datapath (adder -> load/hold/clear register)
with explicit DFF capture and explicit inter-block links.  It is not a complete
CPU, not guest execution and not an electrical/gate-boot proof.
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


class GateMachineTests(unittest.TestCase):
    steps = 8
    width = 4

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

    def test_slice_structure_is_explicit(self):
        spec = CIN.build_slice(self.width)
        self.assertEqual([name for name, _ in spec.circuits], ["adder", "reg"])
        self.assertEqual(len(spec.dff), self.width)
        links = {kind: 0 for kind in ("pre", "mid", "post")}
        for kind, _, _ in spec.links:
            links[kind] += 1
        self.assertEqual(links, {"pre": 8, "mid": 4, "post": 4})
        self.assertTrue(all(not record["q"].startswith("reg.") for record in spec.dff))

    def test_export_is_deterministic(self):
        spec = CIN.build_slice(self.width)
        with tempfile.TemporaryDirectory() as left, tempfile.TemporaryDirectory() as right:
            a = EGM.export_slice(spec, Path(left) / "a")
            b = EGM.export_slice(spec, Path(right) / "b")
            self.assertEqual(a.binary.read_bytes(), b.binary.read_bytes())
            manifest_a = json.loads(a.manifest.read_text(encoding="utf-8"))
            manifest_b = json.loads(b.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest_a["format"]["binary_sha256"],
                             manifest_b["format"]["binary_sha256"])
            self.assertEqual(manifest_a["schema"], "besm6-gate-machine-netlist-v2")
            self.assertFalse(manifest_a["verified"])
            self.assertEqual(manifest_a["timing_status"], "unknown")
            self.assertEqual(manifest_a["format"]["pre_links"], 8)
            self.assertEqual(manifest_a["format"]["mid_links"], 4)
            self.assertEqual(manifest_a["format"]["post_links"], 4)

    def test_csharp_matches_python_state_trace(self):
        reference = CIN.GateMachineReference(CIN.build_slice(self.width))
        expected = []
        for _ in range(self.steps):
            reference.step()
            expected.append(CIN.state_hash(reference.state()))
        self.assertEqual(len(expected), self.steps)

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(CIN.build_slice(self.width),
                                      Path(directory) / "netlist")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(self.steps), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["schema"], "besm6-gate-machine-run-v1")
            self.assertEqual(report["machine"]["version"], 2)
            self.assertEqual(report["machine"]["gates"], 58)
            self.assertEqual(report["machine"]["links"], 16)
            self.assertEqual(report["machine"]["dff"], self.width)
            self.assertEqual(report["steps"], self.steps)
            self.assertEqual(report["stateTrace"], expected)
            self.assertEqual(report["stateSha256"], expected[-1])
            self.assertTrue(all(value in "01XZ" for value in report["finalState"]))
            self.assertEqual(report["guestExecution"], "none")
            self.assertFalse(report["hardwareOsBootProven"])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")

    def test_csharp_rejects_tampered_manifest_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(CIN.build_slice(self.width),
                                      Path(directory) / "netlist")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            manifest["format"]["binary_sha256"] = "0" * 64
            export.manifest.write_text(json.dumps(manifest), encoding="utf-8")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory), "--machine-steps", "1"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("hash mismatch", run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
