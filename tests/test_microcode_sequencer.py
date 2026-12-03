"""Icarus run of archive/microcode/tb/besm6_microsequencer_tb.sv.

The test skips cleanly when Icarus is absent.  It checks the exact scenario
cycle counts and the self-checking PASS lines: linear sequence, conditional
branch taken/not taken, nested CALL/RET, WAIT-until-DONE and WAIT timeout.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SEQ_RTL = ROOT / "archive" / "microcode" / "rtl" / "besm6_microsequencer.sv"
SEQ_TB = ROOT / "archive" / "microcode" / "tb" / "besm6_microsequencer_tb.sv"

# Existing simulator helpers.  tools/rtl_sim.py owns the canonical search;
# tests/test_besm6_service_fabric.py is the other committed find_iverilog.
try:
    from tools.rtl_sim import locate_simulator
except Exception:  # pragma: no cover - defensive for odd import paths
    locate_simulator = None

try:
    from tests.test_besm6_service_fabric import find_iverilog
except Exception:  # pragma: no cover - defensive for odd import paths
    find_iverilog = None


def locate() -> tuple[Path, Path] | None:
    if locate_simulator is not None:
        return locate_simulator(os.environ.get("IVERILOG_BIN"))
    if find_iverilog is not None:
        return find_iverilog()
    return None


class MicrosequencerIcarus(unittest.TestCase):
    def test_microsequencer_scenarios(self):
        sim = locate()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim

        with tempfile.TemporaryDirectory(prefix="besm6_microseq_") as tmp:
            out = Path(tmp) / "microsequencer.vvp"
            compiled = subprocess.run(
                [
                    str(iverilog), "-g2012",
                    "-s", "besm6_microsequencer_tb",
                    "-o", str(out),
                    str(SEQ_RTL), str(SEQ_TB),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(
                compiled.returncode, 0,
                compiled.stdout + compiled.stderr,
            )
            run = subprocess.run(
                [str(vvp), str(out)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=20,
            )

        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("MICROSEQUENCER_TB PASS", output)
        self.assertNotIn("FAIL", output)

        expected_cycles = {
            "sequence": 4,
            "branch_taken": 4,
            "branch_not_taken": 4,
            "call_ret": 9,
            "wait_done": 8,
            "wait_timeout": 6,
            "call_overflow": 6,
            "ret_underflow": 2,
        }
        for name, cycles in expected_cycles.items():
            match = re.search(
                rf"SCENARIO {re.escape(name)} cycles=(\d+)",
                output,
            )
            self.assertIsNotNone(match, output)
            self.assertEqual(int(match.group(1)), cycles, output)

        self.assertIn(
            "SCENARIO wait_timeout cycles=6 trace=5 fault=1",
            output,
        )
        self.assertIn(
            "SCENARIO call_overflow cycles=6 trace=5 fault=2",
            output,
        )
        self.assertIn(
            "SCENARIO ret_underflow cycles=2 trace=1 fault=3",
            output,
        )
        for marker in (
            "PASS sequence op trace",
            "PASS branch taken pc trace",
            "PASS branch not taken pc trace",
            "PASS call/ret pc trace",
            "PASS wait done repeated WAIT",
            "PASS wait timeout fault code",
            "PASS call overflow fault code",
            "PASS ret underflow fault code",
            "PASS fault pulse is one cycle",
        ):
            self.assertIn(marker, output)


if __name__ == "__main__":
    unittest.main()
