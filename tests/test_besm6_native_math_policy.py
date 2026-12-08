"""Directed native E50..E56 math sub-op hardware policy test.

The wrapper is built with the native default mask (sqrt + RTC).  sqrt stays in
``besm6_math``; trig/log/exp/format/value sub-ops must take the guest vector
``0500+opcode`` and must not start the math service or write A.  The runtime
mask can disable sqrt (and the RTC group) without a rebuild.
"""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from tests.rtl_paths import RtlRoot
from tests.test_besm6_native_dispatch import (
    MEDIA_STUB,
    compile_run,
    find_iverilog,
)


ROOT = Path(__file__).resolve().parents[1]
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"


class NativeMathPolicyIcarus(unittest.TestCase):
    def test_native_sqrt_rtc_and_vector_policy(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_native_math_policy_"))
        stub = tmp / "besm6_media_stub.sv"
        stub.write_text(MEDIA_STUB, encoding="utf-8")
        sources = [
            RTL / "besm6_pkg.sv",
            RTL / "besm6_supervisor.sv",
            RTL / "besm6_service_dispatch.sv",
            RTL / "besm6_math.sv",
            RTL / "besm6_print.sv",
            stub,
            RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
            TB / "tb_besm6_native_math_policy.sv",
        ]
        output = compile_run(iverilog, vvp, sources,
                             "tb_besm6_native_math_policy",
                             tmp / "tb_besm6_native_math_policy.vvp",
                             extra=["-DBESM6_MATH_HW_MASK=6'b100001"])
        self.assertIn("TB_BESM6_NATIVE_MATH_POLICY PASS", output)
        self.assertNotIn("TB_BESM6_NATIVE_MATH_POLICY FAIL", output)
        self.assertNotIn("MATH_POLICY_FAIL", output)
        for line in (
            "MATH_POLICY_SVC op=50 ea=0 service=1",        # E50 000 sqrt
            "MATH_POLICY_VEC op=50 ea=1 vec=550",          # E50 001 sin -> 0x168
            "MATH_POLICY_VEC op=50 ea=7 vec=550",          # floor -> guest
            "MATH_POLICY_VEC op=50 ea=17 vec=550",         # octal 017 format
            "MATH_POLICY_VEC op=51 ea=0 vec=551",          # E51 sin -> 0x169
            "MATH_POLICY_VEC op=56 ea=0 vec=556",          # E56 exp -> 0x16E
            "MATH_POLICY_SVC op=50 ea=67 service=1",       # E50 067 DATE
        ):
            self.assertIn(line, output)


if __name__ == "__main__":
    unittest.main()
