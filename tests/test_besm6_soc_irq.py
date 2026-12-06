"""Directed SoC interrupt integration test.

The fixture programs a UJ self-loop at 0x200 and an IJ reg=3 return at 0x300,
asserts a source through the SoC IRQ CSR ports, and checks that besm6_irq_ctrl
selects the vector, the CPU enters the handler, and IJ reg=3 returns.  Compile
and run checks are skipped when Icarus is not available.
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

SOC_TOP = RTL / "besm6_soc_top.sv"
TB_IRQ = TB / "tb_besm6_soc_irq.sv"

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
    RTL / "besm6_boot_rom.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    SOC_TOP,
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


class SocIrqSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(TB_IRQ.is_file(), f"missing {TB_IRQ}")
        self.source = SOC_TOP.read_text(encoding="utf-8")

    def test_irq_csr_boundary(self):
        for port in (
            "irq_src_i",
            "irq_mask_i",
            "irq_vector_base_i",
            "irq_ack_o",
            "irq_pending_o",
            "irq_index_o",
            "irq_valid_o",
            "irq_supervisor_o",
        ):
            self.assertIn(port, self.source)
        self.assertIn("besm6_irq_ctrl u_irq", self.source)
        self.assertRegex(self.source, r"\.irq_ack_i\(irq_ack_o\)")


class SocIrqIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_entry_ack_and_ij_return(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_soc_irq.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc_irq",
               "-I", str(RTL), "-o", str(out),
               *map(str, SOURCES), str(TB_IRQ)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_SOC_IRQ PASS", run.stdout, run.stdout)
        self.assertIn("ack=1", run.stdout, run.stdout)
        self.assertNotIn("SOC_IRQ_ERROR", run.stdout, run.stdout)
        self.assertNotIn("TIMEOUT", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
