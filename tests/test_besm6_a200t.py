"""A200T profile source checks and directed Icarus smoke tests.

Covers:
* the BRAM + SD zone store backend (memory-backed block device);
* the paged-MMU CSR integration through the 0xFF0800 math window;
* elaboration of the board top.

The physical SD card, Vivado, STA and a bitstream are out of scope.  Tests skip
when Icarus is not available.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "sv" / "rtl"
TB = ROOT / "sv" / "tb"
FPGA = ROOT / "fpga" / "a200t"

A200T_TOP = FPGA / "besm6_a200t_top.sv"
COMPLETE_TOP = RTL / "besm6_soc_complete_top.sv"
STORE = RTL / "besm6_sd_zone_store.sv"
SPI = RTL / "besm6_sd_spi.sv"
CATALOG = RTL / "besm6_sd_catalog.sv"
MEM = RTL / "besm6_a200t_mem.sv"
PAGING_CSR = RTL / "besm6_paging_csr.sv"
PAGED_MMU = RTL / "besm6_mmu_paged.sv"

RTL_COMMON = [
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
    RTL / "besm6_boot_copy.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    RTL / "besm6_mmu_paged.sv",
    RTL / "besm6_paging_csr.sv",
    RTL / "besm6_math.sv",
    RTL / "besm6_print.sv",
    RTL / "besm6_media.sv",
    RTL / "besm6_xc_wrapper.sv",
    RTL / "besm6_periph_bridge.sv",
    RTL / "besm6_uart.sv",
    RTL / "besm6_timer.sv",
    RTL / "besm6_soc_complete_top.sv",
    RTL / "besm6_a200t_mem.sv",
    RTL / "besm6_sd_spi.sv",
    RTL / "besm6_sd_zone_store.sv",
    RTL / "besm6_sd_catalog.sv",
    A200T_TOP,
]

STORE_SOURCES = [STORE, TB / "besm6_block_mem_sim.sv",
                 TB / "tb_besm6_sd_zone_store.sv"]

PAGING_SOURCES = [*RTL_COMMON, TB / "tb_besm6_a200t_paging.sv"]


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


def _compile_and_run(iverilog: Path, vvp: Path, top: str,
                     sources: list[Path], timeout: int = 300) -> str:
    tmp = Path(tempfile.mkdtemp(prefix=f"besm6_a200t_{top}_"))
    out = tmp / f"{top}.vvp"
    compiled = subprocess.run(
        [str(iverilog), "-g2012", "-s", top, "-I", str(RTL), "-o", str(out),
         *map(str, sources)],
        cwd=ROOT, capture_output=True, text=True, timeout=timeout,
    )
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                         capture_output=True, text=True, timeout=180)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


class A200TSourceTests(unittest.TestCase):
    def test_top_and_configuration_switches(self):
        for path in (A200T_TOP, STORE, SPI, CATALOG, MEM, PAGING_CSR,
                     PAGED_MMU, FPGA / "besm6_a200t.f",
                     FPGA / "besm6_a200t_top.xdc",
                     FPGA / "synth_a200t.tcl", FPGA / "README.md"):
            self.assertTrue(path.is_file(), f"missing {path}")
        top = A200T_TOP.read_text(encoding="utf-8")
        self.assertRegex(top, r"module\s+besm6_a200t_top\b")
        for token in ("MEM_WORDS", "PHYS_ADDR_W", "PAGED_MMU",
                      "besm6_sd_zone_store", "besm6_sd_spi"):
            self.assertIn(token, top)
        readme = (FPGA / "README.md").read_text(encoding="utf-8")
        for token in ("32768", "65536", "131072", "13.1 Mb", "33 MHz"):
            self.assertIn(token, readme)

    def test_paged_mmu_is_integrated_through_the_math_window(self):
        top = COMPLETE_TOP.read_text(encoding="utf-8")
        self.assertIn("besm6_mmu_paged", top)
        self.assertIn("besm6_paging_csr", top)
        self.assertIn(".req_i(math_req)", top)
        self.assertIn("paging_assignment_blocked", top)
        self.assertIn("paging_protection_blocked", top)
        # Historical direct MMU path remains available behind the parameter.
        self.assertIn("besm6_mmu u_mmu_fetch", top)
        self.assertIn("PAGED_MMU = 1'b0", top)
        csr = PAGING_CSR.read_text(encoding="utf-8")
        for token in ("pte_we_o", "rp_we_o", "rz_we_o",
                      "assignment_blocked_o", "protection_blocked_o",
                      "fault_valid_o", "fault_cause_o", "fault_addr_o"):
            self.assertIn(token, csr)


class A200TIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()
        for path in [*RTL_COMMON, *STORE_SOURCES, *PAGING_SOURCES]:
            if not path.is_file():
                raise AssertionError(f"missing {path}")

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_store_smoke(self):
        iverilog, vvp = self._require_sim()
        out = _compile_and_run(iverilog, vvp, "tb_besm6_sd_zone_store",
                               STORE_SOURCES)
        self.assertIn("TB_BESM6_SD_ZONE_STORE PASS", out, out)

    def test_paged_csr_integration(self):
        iverilog, vvp = self._require_sim()
        out = _compile_and_run(iverilog, vvp, "tb_besm6_a200t_paging",
                               PAGING_SOURCES, timeout=600)
        self.assertIn("TB_BESM6_A200T_PAGING PASS", out, out)

    def test_board_top_elaboration(self):
        iverilog, _ = self._require_sim()
        tmp = Path(tempfile.mkdtemp(prefix="besm6_a200t_top_elab_"))
        out = tmp / "besm6_a200t_top.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "besm6_a200t_top",
               "-I", str(RTL), "-o", str(out), *map(str, RTL_COMMON)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                  text=True, timeout=600)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)


if __name__ == "__main__":
    unittest.main()
