"""Checks for the SoC bus / memory-controller split.

Two kinds of checks:

* source checks that the new synthesizable modules contain no ``initial``
  block and no ``$readmemh`` (comment text is stripped before scanning);
* an Icarus Verilog run of ``sv/tb/tb_besm6_bus.sv``, which covers bus
  arbitration (refresh > fetch > data > service), the starvation promotion,
  held requests under backpressure, no re-issue of a stuck request, error
  propagation, the controller write queue (8 entries, full/backpressure,
  store-to-load forwarding), fetch priority over queue drain and the
  page/refresh/error hooks.  The simulation test is skipped when Icarus is
  absent, like the other RTL simulation tests.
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

SOURCES = (RTL / "besm6_bus.sv", RTL / "besm6_mem_controller.sv")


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


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


class BusRtlSource(unittest.TestCase):
    def test_sources_exist(self):
        for path in SOURCES:
            self.assertTrue(path.is_file(), f"missing RTL source: {path.name}")

    def test_no_initial_or_readmemh(self):
        for path in SOURCES:
            code = strip_comments(path.read_text(encoding="utf-8"))
            self.assertNotRegex(code, r"\binitial\b",
                                f"{path.name} contains an initial block")
            self.assertNotIn("$readmemh", code,
                             f"{path.name} contains $readmemh")


class BusUnitTestIcarus(unittest.TestCase):
    def test_bus_and_memory_controller_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_bus_"))
        vvp_file = tmp / "tb_besm6_bus.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_bus",
             "-o", str(vvp_file),
             str(RTL / "besm6_bus.sv"),
             str(RTL / "besm6_mem_controller.sv"),
             str(TB / "tb_besm6_bus.sv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertIn("TB_BESM6_BUS PASS", run.stdout)
        self.assertNotIn("TB_BESM6_BUS FAIL", run.stdout)
        self.assertNotIn("FAIL ", run.stdout)


if __name__ == "__main__":
    unittest.main()
