"""Directed native IRQ entry/return test for besm6_cpu_top."""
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
    RTL / "besm6_pkg.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_extracode.sv",
    RTL / "besm6_core.sv",
    RTL / "besm6_cpu_top.sv",
    TB / "tb_besm6_irq_native.sv",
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


class NativeIrqIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_entry_return_and_single_ack(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_irq_native.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_irq_native",
               "-I", str(RTL), "-o", str(out), *map(str, SOURCES)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_IRQ_NATIVE PASS", run.stdout, run.stdout)
        self.assertIn("ack=1", run.stdout, run.stdout)
        self.assertNotIn("IRQ_NATIVE_ERROR", run.stdout, run.stdout)


class NativeIrqLevelContractTests(unittest.TestCase):
    """External IRQ acceptance is qualified by the still-asserted level.

    SIMH's main loop tests `GRP & MGRP` at every instruction boundary; it has
    no edge latch that survives a blocked window.  The OS Dubna monitor
    sometimes consumes a GRP cause by polling (the 0o1224 -> 0o4076 imitation
    fast path) before PSW БлПр is cleared, so an edge-only accept would later
    inject a spurious 0o501 entry with the cause already cleared.  This guard
    keeps the fix that makes `irq_take` require `irq_i` (the controller level)
    in place, while `irq_pending_q` still captures a short pulse.
    """

    def test_pipe_irq_take_requires_current_level(self):
        src = (RTL / "besm6_core_pipe.sv").read_text(encoding="utf-8")
        compact = " ".join(src.split())
        self.assertRegex(
            compact,
            r"assign irq_take = irq_pending_q && retire && !irq_block && irq_i;",
            "besm6_core_pipe irq_take must be level-qualified (SIMH GRP & MGRP)")


if __name__ == "__main__":
    unittest.main()
