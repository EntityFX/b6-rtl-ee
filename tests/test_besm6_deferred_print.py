"""Check deferred E64 output through the wrapper, including idle flush."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog
from tests.rtl_paths import RtlRoot

ROOT = Path(__file__).resolve().parents[1]
RTL = RtlRoot(ROOT / "sv" / "rtl")


class DeferredPrintTests(unittest.TestCase):
    def test_idle_finish_reaches_output(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        with tempfile.TemporaryDirectory(prefix="besm6_deferred_print_") as tmp:
            out = Path(tmp) / "test.vvp"
            files = ["besm6_pkg.sv", "besm6_math.sv", "besm6_print.sv",
                     "besm6_media.sv", "besm6_rtc.sv", "besm6_xc_wrapper.sv"]
            build = subprocess.run(
                [str(sim[0]), "-g2012", "-s", "tb_besm6_deferred_print", "-I",
                 str(RTL), "-o", str(out),
                 *(str(RTL / f) for f in files),
                 str(ROOT / "sv/tb/tb_besm6_deferred_print.sv")],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            run = subprocess.run([str(sim[1]), str(out)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=60)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("DEFERRED_WRAPPER_PRINT PASS", output)


if __name__ == "__main__":
    unittest.main()
