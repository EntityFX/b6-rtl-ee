"""C# software-memory device attached to the gate CPU window.

The gate NetList owns the CPU and an 8-word window.  Python is toolchain only:
it exports the composite and a real CSharpBridge-shaped fixture.  C# owns the
32K x 48 software memory, the window refill and the gate run.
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


class GateSoftwareMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dotnet = shutil.which("dotnet")
        if cls.dotnet is None:
            raise unittest.SkipTest("dotnet is not installed")
        project = SIM / "tools" / "GateSimCSharp"
        build = subprocess.run(
            [cls.dotnet, "build", str(project), "-c", "Release", "--nologo"],
            capture_output=True, text=True, timeout=300)
        if build.returncode != 0:
            raise unittest.SkipTest(f"GateSimCSharp build failed: {build.stderr[-1000:]}")
        cls.dll = project / "bin" / "Release" / "net9.0" / "EntityFX.Besm6.GateSim.dll"

    def test_fixture_loads_full_software_memory_and_refills_window(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = _make_fixture(root / "fixture")
            export = EGM.export_slice(COMP.build_composite_slice(), root / "gate")
            result = subprocess.run(
                [self.dotnet, str(self.dll),
                 "--machine-dir", str(export.directory),
                 "--machine-fixture", str(fixture),
                 "--machine-seed-first",
                 "--machine-steps", "13"],
                capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        memory = report["softwareMemory"]
        self.assertEqual(memory["words"], 32768)
        self.assertEqual(memory["windowWords"], 8)
        self.assertGreaterEqual(memory["reads"], 13)
        self.assertEqual(memory["writes"], 0)
        self.assertEqual(memory["memorySha256"],
                         report["fixture"]["memorySha256"])
        self.assertEqual(report["guestExecution"], "none")
        self.assertFalse(report["hardwareOsBootProven"])
        self.assertFalse(report["verified"])
        self.assertEqual(report["timingStatus"], "unknown")


if __name__ == "__main__":
    unittest.main()
