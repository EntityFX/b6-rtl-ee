"""First integrated SoC smoke test: CPU -> bus -> memory controller -> SRAM.

Source checks always run.  Icarus compile/run checks are skipped when Icarus is
not available.  This is deliberately a short fixture test, not MONSYS boot.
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
FIXTURES = TB / "fixtures"

SOC_TOP = RTL / "besm6_soc_top.sv"
TB_TOP = TB / "tb_besm6_soc.sv"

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


class SocSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(SOC_TOP.is_file(), f"missing {SOC_TOP}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")
        self.source = SOC_TOP.read_text(encoding="utf-8")

    def test_module_and_blocks(self):
        self.assertRegex(self.source, r"module\s+besm6_soc_top\s*\(")
        for block in ("besm6_cpu_top u_cpu", "besm6_boot_rom u_boot",
                      "besm6_bus u_bus", "besm6_mem_controller u_mc",
                      "besm6_irq_ctrl u_irq", "besm6_supervisor u_sup",
                      "besm6_mmu u_mmu"):
            self.assertIn(block, self.source)
        for unwanted in ("besm6_math", "besm6_print", "besm6_media",
                         "besm6_dram_ctrl"):
            self.assertNotIn(unwanted, self.source)

    def test_bus_and_controller_wiring(self):
        self.assertRegex(self.source, r"fetch_addr_i\(\{9'd0,\s*cpu_fetch_addr\}\)")
        self.assertRegex(self.source, r"data_addr_i\(\{9'd0,\s*cpu_mem_addr\}\)")
        self.assertRegex(self.source, r"mc_src_o\(mc_src\)")
        self.assertRegex(self.source, r"mc_src ==\s*MC_SRC_FETCH")
        self.assertRegex(self.source, r"mem_req_o\(sram_req_o\)")
        self.assertRegex(self.source, r"page_write_protect_i\(1'b0\)")
        self.assertRegex(self.source, r"boot_overlay_en_i && boot_ov_hit")
        self.assertRegex(self.source, r"ov_addr_i\(boot_ov_addr\)")
        self.assertNotIn("bus_fetch_ready   = bus_fetch_ready", self.source)

    def test_irq_supervisor_mmu_integration(self):
        # The controller is the only driver of the CPU IRQ ports.
        self.assertRegex(self.source, r"\.irq_i\(cpu_irq\)")
        self.assertRegex(self.source, r"\.irq_vector_i\(cpu_irq_vector\)")
        self.assertRegex(self.source, r"\.irq_ack_i\(irq_ack_o\)")
        self.assertRegex(self.source, r"\.irq_o\(cpu_irq\)")
        self.assertRegex(self.source, r"\.irq_vector_o\(cpu_irq_vector\)")
        self.assertRegex(self.source, r"\.irq_supervisor_o\(irq_supervisor_o\)")

        # Supervisor is status/observability only: hosted-by-default, live
        # service bitmap, no connection into the xc service path.
        self.assertRegex(self.source, r"\.profile_we_i\(1'b1\)")
        self.assertRegex(self.source, r"\.service_present_we_i\(1'b1\)")
        self.assertRegex(self.source, r"\.profile_hosted_i\(sup_profile_hosted_i\)")
        self.assertRegex(self.source, r"\.service_present_i\(sup_service_present_i\)")
        self.assertNotRegex(self.source, r"xc_done_i\s*=\s*sup_")

        # MMU is present but bypass-only and outside the address path.
        self.assertRegex(self.source, r"\.bypass_i\(mmu_bypass_i\)")
        self.assertRegex(self.source, r"assign mmu_active_o = !mmu_bypass_i")
        self.assertNotRegex(self.source, r"mc_addr\s*=\s*mmu_")
        self.assertNotRegex(self.source, r"cpu_(fetch|mem)_addr\s*=\s*mmu_")

    def test_no_simulation_tasks_in_rtl(self):
        for token in ("$readmemh", "$value$plusargs", "$display", "$fopen"):
            self.assertNotIn(token, self.source)


class SocIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_elaboration(self):
        iverilog, _ = self._require_sim()
        out = Path(tempfile.gettempdir()) / "besm6_soc_top_elab.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_soc_top",
               "-I", str(RTL), "-o", str(out), *map(str, SOURCES)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

    def test_short_fixtures_through_bus(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_soc.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc",
               "-I", str(RTL), "-o", str(out),
               *map(str, SOURCES), str(TB_TOP)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        scenarios = [
            ("smoke.mem", 3, ("A=123456789abc", "MEM1=123456789abc")),
            ("hello.mem", 2, ("A=000000000000",)),
            ("zero.mem", 3, ("A=123456789abc", "MEM0=000000000000",
                             "MEM1=000000000000")),
        ]
        for fixture, retired, expected in scenarios:
            run = subprocess.run(
                [str(vvp), str(out), f"+MEM={FIXTURES / fixture}"],
                cwd=ROOT, capture_output=True, text=True,
            )
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("SOC_TOP_BOOT_VECTOR K=2010 H=0 overlay=0",
                          run.stdout, run.stdout)
            self.assertIn("SOC_TOP_HALT", run.stdout, run.stdout)
            self.assertIn(f"retired={retired}", run.stdout, run.stdout)
            self.assertIn(f"commits={retired}", run.stdout, run.stdout)
            self.assertIn("K=1001 H=1", run.stdout, run.stdout)
            self.assertIn("sram_cycles=", run.stdout, run.stdout)
            self.assertIn("page_fault=0 write_error=0", run.stdout, run.stdout)
            for text in expected:
                self.assertIn(text, run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
