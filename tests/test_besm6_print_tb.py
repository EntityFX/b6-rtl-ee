"""Focused Icarus run of the committed ``tb_besm6_print`` line-buffer testbench.

The testbench checks the C# ``HostedPrintService`` E64 line-buffer/emit
semantics (dirty-line emit, overprint backslash, CR/NEWLINE double flush,
EOLN/REPEAT non-overwrite, finish flush and the finish skip count) in addition
to the committed formatter vectors.  It is skipped when Icarus is absent.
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


class PrintServiceIcarus(unittest.TestCase):
    def test_print_line_buffer_vectors(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_print_"))
        vvp_file = tmp / "tb_besm6_print.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-I", str(RTL), "-s", "tb_besm6_print",
             "-o", str(vvp_file),
             str(RTL / "besm6_print.sv"), str(TB / "tb_besm6_print.sv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertIn("TB_BESM6_PRINT PASS", run.stdout)
        self.assertNotIn("TB_BESM6_PRINT FAIL", run.stdout)
        self.assertNotIn("FAIL ", run.stdout)
        # Exact streams for the lifecycle cases: single-call finish, deferred
        # finish across calls, and finish_now_i mid-buffer (byte stream and
        # OUT length header).
        for label, stream in {
            "finish_flush": "2d42fe",
            "finish_reset": "2021fe2223fe",
            "dirty_emit": "2021fe2223fe",
            "finish_now_mid": "2425262728fe",
            "finish_now_again": "2425262728fe",   # idempotent second pulse
            "finish_now_resume": "2425262728fe2d42fe",
            "finish_now_two": "2021fe2223fe",
            "finish_now_sep": "2021fe2223fe",
            "gost_end_byte0": "202122232425fe",
        }.items():
            self.assertIn(
                f"OUT {label} {len(stream) // 2} {stream}", run.stdout,
                f"unexpected stream for {label}",
            )


if __name__ == "__main__":
    unittest.main()
