"""Check CPU asynchronous reset and synchronous clear timing."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog

ROOT = Path(__file__).resolve().parents[1]


class ResetSemanticsTests(unittest.TestCase):
    def test_reset_and_clear(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        with tempfile.TemporaryDirectory(prefix="besm6_reset_") as tmp:
            out = Path(tmp) / "test.vvp"
            cmd = [str(sim[0]), "-g2012", "-s", "tb_besm6_reset_semantics",
                   "-I", str(ROOT / "sv/rtl"), "-o", str(out),
                   *(str(ROOT / p) for p in ("sv/rtl/common/besm6_pkg.sv",
                     "sv/rtl/cpu/besm6_memory_if.sv", "sv/rtl/cpu/besm6_control.sv",
                     "sv/tb/tb_besm6_reset_semantics.sv"))]
            build = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(sim[1]), str(out)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=30)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("RESET_SEMANTICS PASS", output)

    def test_fpu_normalisation(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        with tempfile.TemporaryDirectory(prefix="besm6_fpu_") as tmp:
            out = Path(tmp) / "test.vvp"
            build = subprocess.run(
                [str(sim[0]), "-g2012", "-s", "tb_besm6_fpu_norm", "-o", str(out),
                 str(ROOT / "sv/rtl/cpu/besm6_fpu.sv"), str(ROOT / "sv/tb/tb_besm6_fpu_norm.sv")],
                cwd=ROOT, capture_output=True, text=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(sim[1]), str(out)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=30)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("FPU_NORM PASS", output)


if __name__ == "__main__":
    unittest.main()
