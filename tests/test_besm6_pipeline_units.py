"""Icarus unit test for the pipeline FIFO, IF and hazard helpers.

Compiles and runs sv/tb/besm6_pipe_units_tb.sv.  The full core is exercised by
the lockstep tests instead.  The simulator is located
through tools/rtl_sim.py so IVERILOG_BIN and the portable Icarus layout are
honoured; when no simulator is present the test skips cleanly.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

SOURCES = [
    RTL / "besm6_fetch_fifo.sv",
    RTL / "besm6_pipe_if.sv",
    RTL / "besm6_pipe_hazard.sv",
    TB / "besm6_pipe_units_tb.sv",
]


def locate_icarus() -> tuple[Path, Path] | None:
    sys.path.insert(0, str(TOOLS))
    try:
        import rtl_sim  # type: ignore
    except ImportError:  # pragma: no cover - only when the repo layout is broken
        return None
    return rtl_sim.locate_simulator()


class PipelineUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = locate_icarus()

    def test_pipe_units_tb(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_pipe_units_") as tmp:
            out = Path(tmp) / "besm6_pipe_units_tb.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-s", "besm6_pipe_units_tb",
                "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
            ]
            compiled = subprocess.run(
                compile_cmd, cwd=ROOT, capture_output=True, text=True,
                timeout=25,
            )
            self.assertEqual(
                compiled.returncode, 0, compiled.stdout + compiled.stderr
            )
            run = subprocess.run(
                [str(vvp), str(out)], cwd=ROOT, capture_output=True,
                text=True, timeout=25,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("PIPE_UNITS_TB PASS", run.stdout, run.stdout)
            self.assertNotIn(": FAIL", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
