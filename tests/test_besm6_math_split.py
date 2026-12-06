"""Compatibility checks for the hosted-math floating-core extraction.

These checks cover standalone Icarus compilation and source boundaries. They
do not replace bit-exact mathematical regression or mapped synthesis.
"""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

from tests.test_besm6_rtl import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
CORE = RTL / "services" / "besm6_fp_core.sv"
MATH = RTL / "services" / "besm6_math.sv"
FACADE = RTL / "besm6_math.sv"
CORDIC_TABLE = RTL / "services" / "math" / "besm6_math_cordic_table.svh"
DECIMAL_FUNCTIONS = RTL / "services" / "math" / "besm6_math_decimal_functions.svh"


class MathSplitSourceTests(unittest.TestCase):
    def test_floating_core_has_one_owner_and_guard(self):
        core = CORE.read_text(encoding="utf-8")
        math = MATH.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"(?m)^module\s+besm6_fp_core\b", core)), 1)
        self.assertNotRegex(math, r"(?m)^module\s+besm6_fp_core\b")
        self.assertIn('`include "services/besm6_fp_core.sv"', math)
        self.assertIn("`ifndef BESM6_FP_CORE_SV", core)
        self.assertIn("`define BESM6_FP_CORE_SV", core)
        self.assertEqual(len(re.findall(r"(?m)^module\s+besm6_math\b", math)), 1)

    def test_legacy_facade_still_points_to_service(self):
        self.assertIn('`include "services/besm6_math.sv"',
                      FACADE.read_text(encoding="utf-8"))

    def test_local_math_functions_remain_in_service_scope(self):
        math = MATH.read_text(encoding="utf-8")
        for path in (CORDIC_TABLE, DECIMAL_FUNCTIONS):
            with self.subTest(path=path.name):
                directive = f'`include "services/math/{path.name}"'
                self.assertEqual(math.count(directive), 1)
                fragment = path.read_text(encoding="utf-8")
                self.assertNotRegex(fragment, r"(?m)^\s*module\s+")
                self.assertNotIn("`ifndef", fragment)
        self.assertIn("atan_tab(", CORDIC_TABLE.read_text(encoding="utf-8"))
        decimal = DECIMAL_FUNCTIONS.read_text(encoding="utf-8")
        for name in ("pow10_192", "pow10_p16", "pow10_k36",
                     "dec_digits192", "dec_digits8", "dec_scale"):
            self.assertRegex(decimal, rf"\b{name}\s*\(")


class MathSplitIcarusTests(unittest.TestCase):
    def test_standalone_and_shared_compilation(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("Icarus not found; set IVERILOG_BIN")
        iverilog, _ = sim
        cases = (
            ("besm6_fp_core", [CORE]),
            ("besm6_math", [MATH]),
            ("besm6_math", [CORE, MATH]),
            ("besm6_math", [MATH, CORE]),
            ("besm6_math", [CORE, FACADE]),
        )
        with tempfile.TemporaryDirectory(prefix="besm6_math_split_") as tmp:
            for index, (top, sources) in enumerate(cases):
                with self.subTest(top=top, sources=[p.name for p in sources]):
                    cmd = [str(iverilog), "-g2012", "-I", str(RTL), "-s", top,
                           "-o", str(Path(tmp) / f"case-{index}.vvp"),
                           *(str(source) for source in sources)]
                    result = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                            text=True, errors="replace", timeout=60)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
