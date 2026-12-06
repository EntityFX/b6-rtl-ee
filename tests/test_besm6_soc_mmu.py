"""Directed Icarus test for the MMU-in-the-address-path SoC top.

Source checks always run.  Simulation is skipped when Icarus is absent.

The DUT is ``besm6_soc_mmu_top``: CPU -> fetch MMU / data MMU -> bus ->
memory controller -> SRAM.  The testbench exercises identity bypass, an
identity page map, a data-page remap (load and store), and read/write
protection faults reaching the CPU trap path.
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

SOC_TOP = RTL / "besm6_soc_mmu_top.sv"
TB_TOP = TB / "tb_besm6_soc_mmu.sv"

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
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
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


class SocMmuSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(SOC_TOP.is_file(), f"missing {SOC_TOP}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")
        self.source = SOC_TOP.read_text(encoding="utf-8")

    def test_module_and_reused_blocks(self):
        self.assertRegex(self.source, r"module\s+besm6_soc_mmu_top\s*\(")
        for block in ("besm6_cpu_top u_cpu", "besm6_bus u_bus",
                      "besm6_mem_controller u_mc",
                      "besm6_mmu u_mmu_fetch", "besm6_mmu u_mmu_data"):
            self.assertIn(block, self.source)
        # Comments may mention neighbouring tops; reject actual instances only.
        self.assertNotRegex(
            self.source, r"(?m)^\s*besm6_soc_top\s+u_")
        for unwanted in ("besm6_boot_rom u_", "besm6_math u_",
                         "besm6_print u_", "besm6_media u_",
                         "besm6_dram_ctrl u_"):
            self.assertNotIn(unwanted, self.source)

    def test_two_page_tables_receive_same_csr_write(self):
        for index in range(self.source.count("besm6_mmu u_mmu_")):
            self.assertIn(".csr_we_i(mmu_csr_we_i)", self.source)
        self.assertEqual(self.source.count(".csr_we_i(mmu_csr_we_i)"), 2)
        self.assertEqual(self.source.count(".csr_addr_i(mmu_csr_addr_i)"), 2)
        self.assertEqual(self.source.count(".csr_wdata_i(mmu_csr_wdata_i)"), 2)

    def test_fetch_and_data_translation_in_address_path(self):
        # Fetch lookup is always AK_FETCH and uses the CPU K output.
        self.assertRegex(self.source, r"\.vaddr_i\(cpu_fetch_addr\)")
        self.assertRegex(self.source, r"\.access_i\(AK_FETCH\)")
        # Data lookup follows mem_write.
        self.assertRegex(self.source, r"\.vaddr_i\(cpu_mem_addr\)")
        self.assertRegex(
            self.source,
            r"\.access_i\(cpu_mem_write \? AK_WRITE : AK_READ\)",
        )
        # Bus addresses come from the translated MMU paddr, not the CPU address.
        self.assertRegex(
            self.source, r"fetch_addr_i\(\{9'd0,\s*fetch_mmu_paddr\}\)"
        )
        self.assertRegex(
            self.source, r"data_addr_i\(\{9'd0,\s*data_mmu_paddr\}\)"
        )
        # Faults feed the CPU error inputs through the registered fault-seen
        # response (a level loop through fault_i would hang the control unit).
        self.assertRegex(
            self.source,
            r"cpu_fetch_error\s*=\s*fetch_fault_seen_q\s*\|\s*bus_fetch_error",
        )
        self.assertRegex(
            self.source,
            r"cpu_mem_error\s*=\s*data_fault_seen_q\s*\|\s*bus_data_error",
        )

    def test_control_defaults_and_observability(self):
        self.assertRegex(
            self.source, r"input\s+logic\s+mmu_bypass_i\s*=\s*1'b1"
        )
        for port in ("mmu_fetch_fault_o", "mmu_data_fault_o",
                     "mmu_last_fault_o", "mmu_last_fault_code_o",
                     "mmu_active_o"):
            self.assertIn(port, self.source)
        # The faulted request must be answered locally (registered ready+error)
        # and must not reach the bus.
        self.assertRegex(
            self.source,
            r"cpu_mem_ready\s*=\s*data_fault_seen_q\s*\|\s*bus_data_ready",
        )
        self.assertRegex(
            self.source,
            r"bus_data_req\s*=\s*cpu_mem_req\s*&\s*~data_fault_now",
        )
        self.assertIn("~data_fault_seen_q", self.source)

    def test_no_simulation_tasks_in_rtl(self):
        for token in ("$readmemh", "$value$plusargs", "$display", "$fopen"):
            self.assertNotIn(token, self.source)


class SocMmuIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_elaboration(self):
        iverilog, _ = self._require_sim()
        out = Path(tempfile.gettempdir()) / "besm6_soc_mmu_top_elab.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_soc_mmu_top",
               "-I", str(RTL), "-o", str(out), *map(str, SOURCES)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

    def test_directed_mmu_path(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_soc_mmu.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc_mmu",
               "-I", str(RTL), "-o", str(out),
               *map(str, SOURCES), str(TB_TOP)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("TB_BESM6_SOC_MMU PASS", run.stdout, run.stdout)
        self.assertNotIn("TB_BESM6_SOC_MMU FAIL", run.stdout, run.stdout)
        self.assertNotIn("FAIL ", run.stdout, run.stdout)
        for marker in ("BYPASS", "TRANSLATED", "REMAP",
                       "READ_FAULT", "WRITE_FAULT"):
            self.assertIn(f"TB_BESM6_SOC_MMU {marker}", run.stdout, run.stdout)
        self.assertIn("A=123456789abc", run.stdout, run.stdout)
        self.assertIn("MEM[C00]=112233445566", run.stdout, run.stdout)
        self.assertIn("code=5", run.stdout, run.stdout)
        self.assertIn("code=4", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
