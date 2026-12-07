"""Directed liveness test for the pipeline fetch path.

Runs ``sv/tb/tb_besm6_fetch_stream.sv``: the real ``besm6_pipe_if`` +
``besm6_fetch_fifo`` + ``besm6_bus`` + ``besm6_mem_controller`` +
``besm6_mem_bsram`` with a consumer that pops every cycle.  Straight-line
fetches must keep progressing; the old no-reissue latch in ``besm6_bus``
combined with an IF request that is never dropped deadlocked after the first
response (1 accepted fetch in 200 cycles).

The test is skipped when Icarus is not installed, like the other RTL
simulation tests.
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
    TB / "tb_besm6_fetch_stream.sv",
]


class FetchStreamLiveness(unittest.TestCase):
    def test_straight_line_fetch_progress(self) -> None:
        sim = rtl_sim.locate_simulator()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_fetch_stream_") as tmp:
            out = Path(tmp) / "tb_besm6_fetch_stream.vvp"
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-s", "tb_besm6_fetch_stream",
                 "-o", str(out)] + [str(p) for p in SOURCES],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                                 capture_output=True, text=True)
            self.assertIn("TB_BESM6_FETCH_STREAM PASS", run.stdout, run.stdout)
            self.assertNotIn("FAIL", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
