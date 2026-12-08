"""Directed test for the fetch-redirect stale-response bug.

The OS Dubna 0o103 path branches (VJM) while an instruction fetch for the
abandoned sequential half is still in flight.  The bus used to pulse ready for
that old address; the IF accepted its data as the branch target, so 0o363's
word was executed at PC 0o366 and the routine eventually hit STOP 52525.

``sv/tb/tb_besm6_fetch_redirect.sv`` runs the real
``besm6_pipe_if`` + ``besm6_fetch_fifo`` + ``besm6_bus`` +
``besm6_mem_controller`` + ``besm6_mem_bsram`` chain.  It forces the redirect
exactly one cycle after the abandoned fetch is issued and checks that the first
FIFO push after the redirect is the branch target, not the old sequential word.
"""
from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot

RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

sys.path.insert(0, str(ROOT / "tools"))

import rtl_sim  # noqa: E402


SOURCES = [
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_mem_bsram.sv",
    RTL / "besm6_fetch_fifo.sv",
    RTL / "besm6_pipe_if.sv",
    TB / "tb_besm6_fetch_redirect.sv",
]


class FetchRedirectStaleResponse(unittest.TestCase):
    def test_redirect_discards_inflight_fetch(self) -> None:
        sim = rtl_sim.locate_simulator()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_fetch_redirect_") as tmp:
            out = Path(tmp) / "tb_besm6_fetch_redirect.vvp"
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-s", "tb_besm6_fetch_redirect",
                 "-o", str(out)] + [str(p) for p in SOURCES],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                                 capture_output=True, text=True)
            self.assertIn("TB_BESM6_FETCH_REDIRECT PASS", run.stdout, run.stdout)
            self.assertNotIn("FAIL", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
