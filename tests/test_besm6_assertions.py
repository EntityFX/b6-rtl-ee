"""Run the directed protocol checkers and their deliberate negative controls."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"
SOURCES = [
    *(RTL / name for name in (
        "besm6_bus.sv", "besm6_mem_controller.sv", "besm6_mmu.sv",
        "besm6_irq_ctrl.sv", "besm6_boot_rom.sv",
    )),
    TB / "besm6_checkers.sv",
    TB / "tb_besm6_assertions.sv",
]


class AssertionTests(unittest.TestCase):
    def test_protocol_checkers_and_negative_controls(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_assertions_") as tmp:
            out = Path(tmp) / "assertions.vvp"
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-s", "tb_besm6_assertions",
                 "-I", str(RTL), "-o", str(out), *map(str, SOURCES)],
                cwd=ROOT, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=60)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("TB_BESM6_ASSERTIONS PASS", output)
        self.assertNotIn("ASSERT_FAIL", output)
        for block in ("bus", "mmu", "irq", "boot"):
            self.assertIn(f"CHECKER {block} errors=0", output)
            match = re.search(rf"NEG_CHECKER {block} errors=(\d+)", output)
            self.assertIsNotNone(match, output)
            self.assertGreater(int(match.group(1)), 0, output)
        # $error is intentional only in the four negative-control instances.
        error_scopes = re.findall(r"Scope: ([^\r\n]+)", output)
        self.assertTrue(error_scopes, output)
        self.assertTrue(all(scope.endswith("_checker_neg") for scope in error_scopes), output)


if __name__ == "__main__":
    unittest.main()
