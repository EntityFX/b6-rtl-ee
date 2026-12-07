"""TMDS encoder + HDMI/DVI TX wrapper directed Icarus test.

The test is simulation-only: it proves the 8b/10b encoder, the control
symbols, the running-disparity updates and the wrapper lane/control
mapping.  It does not prove the Gowin OSER10/ELVDS physical layer, board
timing or monitor output; those need Gowin EDA and hardware.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

SOURCES = [
    RTL / "besm6_tmds_encoder.sv",
    RTL / "besm6_hdmi_tx.sv",
    TB / "tb_besm6_hdmi_tx.sv",
]


def find_iverilog() -> tuple[Path, Path] | None:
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


class HdmiTxIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_tmds_encoder_and_wrapper(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_hdmi_tx.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_hdmi_tx",
               "-I", str(RTL), "-o", str(out), *map(str, SOURCES)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)],
                             cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("PASS: besm6 HDMI/DVI TX encoder + wrapper",
                      run.stdout, run.stdout)
        self.assertNotIn("FAIL:", run.stdout, run.stdout)

    def test_cst_uses_the_dock_tmds_pins(self):
        cst = (ROOT / "fpga" / "tang60k" / "tang60k_hdmi.cst").read_text(
            encoding="utf-8")
        for expected in (
            'IO_LOC "tmds_d_p_o[0]" J14,H14;',
            'IO_LOC "tmds_d_p_o[1]" J15,H15;',
            'IO_LOC "tmds_d_p_o[2]" K17,J17;',
            'IO_LOC "tmds_clk_p_o" G15,G16;',
            'IO_LOC "hpd_en_o" K13;',
            "IO_TYPE=LVCMOS33D",
            "BANK_VCCIO=3.3",
        ):
            self.assertIn(expected, cst)

    def test_docs_state_not_board_tested(self):
        # HDMI bring-up guidance was consolidated into the board document.
        doc = (ROOT / "docs" / "boards.md").read_text(encoding="utf-8")
        self.assertIn("не проверено на реальной плате", doc.lower())
        self.assertIn("VCCX", doc)
        self.assertIn("DVI TX IP", doc)
        self.assertIn("OSER10", doc)
        self.assertIn("ELVDS_OBUF", doc)


if __name__ == "__main__":
    unittest.main()
