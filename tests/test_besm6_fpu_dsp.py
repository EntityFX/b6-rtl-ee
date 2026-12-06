"""Equivalence test for the DSP-mapped FPU multiplier.

Compiles ``besm6_fpu_unit.sv`` with ``BESM6_GOWIN_DSP`` and a behavioral
GW5A ``MULT12X12`` model (the vendor primitive is a combinational unsigned
12x12 multiply when its register parameters are BYPASS).  The same
``besm6_fpu_unit_tb`` used by ``test_besm6_fpu_unit`` then compares every
architectural FPU opcode against the package-level ``fpu_exec`` oracle,
including the deterministic random sweep that stresses the multiplier.

This proves the DSP decomposition (41x41 magnitude product + sign tail) is
bit-exact with the original ``me_multiply`` implementation.  A second test
compares ``besm6_fpu_mul`` directly against ``me_multiply`` over 300,000
deterministic-random operand pairs.  The synthesis side (nine MULT12X12, no
LUT4 multiplier) is checked separately by the Gowin flow.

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
    TB / "besm6_gowin_mult12x12_model.sv",
]


def locate_icarus() -> tuple[Path, Path] | None:
    sys.path.insert(0, str(TOOLS))
    try:
        import rtl_sim  # type: ignore
    except ImportError:  # pragma: no cover - broken repo layout
        return None
    return rtl_sim.locate_simulator()


class FpuDspTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = locate_icarus()

    def _compile_and_run(self, top: str, tb: Path) -> str:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        iverilog, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_fpu_dsp_") as tmp:
            out = Path(tmp) / f"{top}.vvp"
            compile_cmd = [
                str(iverilog), "-g2012", "-s", top,
                "-DBESM6_GOWIN_DSP",
                "-I", str(RTL), "-o", str(out), *map(str, SOURCES), str(tb),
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
            return output

    def test_fpu_unit_dsp_equivalence(self) -> None:
        output = self._compile_and_run(
            "besm6_fpu_unit_tb", TB / "besm6_fpu_unit_tb.sv"
        )
        self.assertIn("FPU_UNIT_TB PASS", output)
        self.assertNotIn("FPU_UNIT_TB FAIL", output)
        print(output.strip())

    def test_dsp_multiplier_equivalence(self) -> None:
        output = self._compile_and_run(
            "besm6_fpu_mul_equiv_tb", TB / "besm6_fpu_mul_equiv_tb.sv"
        )
        self.assertIn("MUL_EQUIV_TB PASS", output)
        self.assertNotIn("MUL_EQUIV_TB FAIL", output)
        print(output.strip())


if __name__ == "__main__":
    unittest.main()
