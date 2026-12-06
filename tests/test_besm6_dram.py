"""Focused Icarus run of the standalone ``tb_besm6_dram`` testbench.

The bench pairs ``besm6_dram_ctrl`` with an abstract four-bank DRAM model that
decodes RAS/CAS/WE, enforces tRCD/tRAS/tRP/tCAS, inserts rdy_i wait states and
counts commands and refresh bursts.  It covers reset, row activate/read/write/
precharge traffic, CSR-programmed timings, refresh injection and retention,
CPU/DMA arbitration with DMA starvation promotion, and a deliberately illegal
pin sequence on a second model instance to prove timing violations are caught.

The run is skipped when Icarus is absent.  No other RTL or test file is built.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"


def find_iverilog() -> tuple[Path, Path] | None:
    """Return (iverilog, vvp) from PATH, IVERILOG_BIN or a local portable copy."""
    candidates = []
    env_bin = os.environ.get("IVERILOG_BIN")
    if env_bin:
        candidates.append(Path(env_bin))
    which = shutil.which("iverilog")
    if which:
        candidates.append(Path(which).parent)
    candidates += [
        Path(tempfile.gettempdir()) / "iverilog-portable" / "app" / "bin",
        Path("C:/iverilog/bin"),
    ]
    for directory in candidates:
        iverilog = directory / ("iverilog.exe" if os.name == "nt" else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class DramIcarus(unittest.TestCase):
    def test_dram_controller_directed(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_dram_"))
        vvp_file = tmp / "tb_besm6_dram.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_dram",
             "-o", str(vvp_file),
             str(RTL / "besm6_dram_ctrl.sv"), str(TB / "tb_besm6_dram.sv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("TB_BESM6_DRAM PASS", run.stdout)
        self.assertNotIn("TB_BESM6_DRAM FAIL", run.stdout)
        self.assertNotIn("FAIL ", run.stdout)
        # The controller itself must never violate a DRAM timing; only the
        # deliberately abused second model instance prints DRAM_BAD_VIOL.
        self.assertNotIn("DRAM_VIOL", run.stdout)

        bad = re.search(r"DRAM_BAD_CHECKS violations=(\d+)", run.stdout)
        self.assertIsNotNone(bad, run.stdout)
        self.assertGreaterEqual(int(bad.group(1)), 5)

        line = re.search(
            r"TB_BESM6_DRAM PASS checks=(\d+) refresh=(\d+) "
            r"act=(\d+) rd=(\d+) wr=(\d+) pre=(\d+)",
            run.stdout,
        )
        self.assertIsNotNone(line, run.stdout)
        checks, refresh, act, rd, wr, pre = (int(g) for g in line.groups())
        self.assertGreaterEqual(checks, 50)
        self.assertGreaterEqual(refresh, 4)   # at least one 4-bank burst
        self.assertEqual(act, 20)             # 10 writes + 10 reads
        self.assertEqual(pre, 20)             # one precharge per transaction
        self.assertEqual(rd, 10)
        self.assertEqual(wr, 10)


if __name__ == "__main__":
    unittest.main()
