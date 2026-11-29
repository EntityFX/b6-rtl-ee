"""Cross-language check for the composite name-based input driver.

This tiny slice does not include the large composite yet.  It checks that the
Python ``composite_input_level`` and C# ``GateMachine.CompositeInput`` produce
the same levels for every root port pattern before the full integration.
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
import gate_composite as GC  # noqa: E402
from netlist import Circuit  # noqa: E402


class CompositeDriverTests(unittest.TestCase):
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

    def test_composite_name_driver_matches_csharp(self):
        io = Circuit("io")
        probe = io.input("probe0")
        io.output("probe", probe)
        spec = CIN.SliceSpec(
            width=1,
            circuits=(("io", io),),
            links=(("post", "io.probe", "d0"),),
            dff=({
                "name": "q0", "d": "d0", "q": "q0",
                "load": "io.$one", "hold": "io.$zero", "clear": "io.$zero",
                "initial": 0,
            },),
            external_inputs=("io.probe0",),
            kind=GC.SLICE_KIND,
        )
        expected = []
        levels = {0: CIN.Logic.ZERO, 1: CIN.Logic.ONE, 2: CIN.Logic.X}
        q = tuple(levels[record["initial"]] for record in spec.dff)
        for step in range(self.steps):
            q = GC.composite_reference(spec, GC.composite_inputs(step, spec), q)
            expected.append(CIN.state_hash(q))

        with tempfile.TemporaryDirectory() as directory:
            export = EGM.export_slice(spec, Path(directory) / "composite-driver")
            manifest = json.loads(export.manifest.read_text(encoding="utf-8"))
            self.assertEqual(manifest["slice"]["kind"], "composite")
            run = subprocess.run(
                [self.dotnet, "run", "--project", str(SIM / "tools" / "GateSimCSharp"),
                 "-c", "Release", "--no-build", "--",
                 "--machine-dir", str(export.directory),
                 "--machine-steps", str(self.steps), "--machine-trace"],
                capture_output=True, text=True, timeout=300,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["stateTrace"], expected)
            self.assertEqual(report["stateSha256"], expected[-1])
            self.assertFalse(report["verified"])
            self.assertEqual(report["timingStatus"], "unknown")


if __name__ == "__main__":
    unittest.main()
