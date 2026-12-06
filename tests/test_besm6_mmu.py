"""Focused Icarus run of the standalone ``tb_besm6_mmu`` testbench.

The testbench checks the self-contained page map/protection block: reset
entries, mapped read/write/fetch, write/read/execute protection, supervisor
pages and supervisor permission bypass, the configured ROM write window, the
bring-up identity bypass and the documented address-0 behaviour (the MMU does
not implement the CPU zero-operand rule).  It is skipped when Icarus is absent.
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


class MmuIcarus(unittest.TestCase):
    def test_mmu_directed_vectors(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_mmu_"))
        vvp_file = tmp / "tb_besm6_mmu.vvp"
        compiled = subprocess.run(
            [str(iverilog), "-g2012", "-s", "tb_besm6_mmu",
             "-o", str(vvp_file),
             str(RTL / "besm6_mmu.sv"), str(TB / "tb_besm6_mmu.sv")],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        run = subprocess.run([str(vvp), str(vvp_file)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("TB_BESM6_MMU PASS", run.stdout)
        self.assertNotIn("TB_BESM6_MMU FAIL", run.stdout)
        self.assertNotIn("FAIL ", run.stdout)


if __name__ == "__main__":
    unittest.main()
