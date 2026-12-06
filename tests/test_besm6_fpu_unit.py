"""Equivalence test for the retimed pipeline FPU unit.

Compiles sv/tb/besm6_fpu_unit_tb.sv with sv/rtl/cpu/besm6_fpu_unit.sv and the
package oracle.  The TB compares every architectural FPU opcode against the
combinational ``fpu_exec`` oracle over a deterministic vector cross-product
(zero, all-ones, saturation, maximum exponent, negative mantissa, the 2^39
exact-divisor shortcut, zero divisor and tiny divisor), then checks the
busy/result-valid/ack/clear handshake.

The simulator is located through tools/rtl_sim.py so IVERILOG_BIN and the
portable Icarus layout are honoured; when no simulator is present the test
skips cleanly.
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
    RTL / "besm6_pkg.sv",
    RTL / "besm6_fpu_unit.sv",
    TB / "besm6_fpu_unit_tb.sv",
]


def locate_icarus() -> tuple[Path, Path] | None:
    sys.path.insert(0, str(TOOLS))
    try:
        import rtl_sim  # type: ignore
    except ImportError:  # pragma: no cover - broken repo layout
        return None
    return rtl_sim.locate_simulator()


class FpuUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = locate_icarus()

    def test_fpu_unit_equivalence(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_fpu_unit_") as tmp:
            out = Path(tmp) / "besm6_fpu_unit_tb.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-s", "besm6_fpu_unit_tb",
                "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
            ]
            compiled = subprocess.run(
                compile_cmd, cwd=ROOT, capture_output=True, text=True,
                timeout=90,
            )
            self.assertEqual(
                compiled.returncode, 0, compiled.stdout + compiled.stderr
            )
            run = subprocess.run(
                [str(vvp), str(out)], cwd=ROOT, capture_output=True,
                text=True, timeout=180,
            )
            output = run.stdout + run.stderr
            self.assertEqual(run.returncode, 0, output)
            self.assertIn("FPU_UNIT_TB PASS", run.stdout, output)
            self.assertNotIn("FPU_UNIT_TB FAIL", run.stdout)
            print(run.stdout.strip())


if __name__ == "__main__":
    unittest.main()
