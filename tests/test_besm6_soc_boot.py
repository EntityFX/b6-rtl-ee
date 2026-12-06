"""Cold-start ROM -> RAM copy and reset-vector test for besm6_soc_boot_top.

This is a plumbing test: the 21-word MONSYS bootstrap image is copied into a
zeroed SRAM through the SoC service bus, the CPU is released at K=1032/H=0, and
the first fetch of 0o2010 is served from RAM with the overlay disabled.  It is
not a full MONSYS OS boot; the loader body is not executed.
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

BOOT_TOP = RTL / "besm6_soc_boot_top.sv"
TB_TOP = TB / "tb_besm6_soc_boot.sv"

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
    RTL / "besm6_boot_copy.sv",
    RTL / "besm6_bus.sv",
    RTL / "besm6_mem_controller.sv",
    RTL / "besm6_irq_ctrl.sv",
    RTL / "besm6_supervisor.sv",
    RTL / "besm6_mmu.sv",
    RTL / "besm6_soc_top.sv",
    BOOT_TOP,
    TB_TOP,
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


class SocBootSourceTests(unittest.TestCase):
    def test_new_files_exist(self) -> None:
        self.assertTrue(BOOT_TOP.is_file(), f"missing {BOOT_TOP}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")

    def test_wrapper_instantiates_soc_rom_and_copy_master(self) -> None:
        source = BOOT_TOP.read_text(encoding="utf-8")
        self.assertRegex(source, r"module\s+besm6_soc_boot_top\s*\(")
        for block in ("besm6_soc_top u_soc", "besm6_boot_rom u_copy_rom",
                      "besm6_boot_copy u_copy"):
            self.assertIn(block, source)

    def test_wrapper_uses_reset_vector_and_disables_overlay(self) -> None:
        source = BOOT_TOP.read_text(encoding="utf-8")
        self.assertIn(".boot_reset_k_o(boot_reset_k_o)", source)
        self.assertIn(".boot_reset_h_o(boot_reset_h_o)", source)
        self.assertIn("boot_k_sel = (state_q == ST_PULSE) ? boot_reset_k_o", source)
        self.assertIn("assign boot_overlay_en_o  = ~boot_done_q;", source)
        self.assertIn("assign boot_load_o        = ~boot_done_q;", source)

    def test_tb_declares_not_a_full_monsys_boot(self) -> None:
        source = TB_TOP.read_text(encoding="utf-8")
        self.assertIn("full MONSYS OS boot", source)
        self.assertIn("48'h1A7FFB038602", source)


class SocBootIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_cold_start_copy_and_reset_vector(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_soc_boot.vvp"
        cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc_boot",
               "-I", str(RTL), "-o", str(out), *map(str, SOURCES)]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn("SOC_BOOT_COPY words=21 service_writes=21", run.stdout,
                      run.stdout)
        self.assertIn("SOC_BOOT_VECTOR reset_K=2010 reset_H=0 cpu_K=2010 cpu_H=0",
                      run.stdout, run.stdout)
        self.assertIn("SOC_BOOT_SERVICE idle=1 mode=0 req=0 write=0",
                      run.stdout, run.stdout)
        self.assertIn("SOC_BOOT_FETCH addr=2010 data=1a7ffb038602 overlay_en=0",
                      run.stdout, run.stdout)
        self.assertIn("SOC_BOOT_TRAP none", run.stdout, run.stdout)
        self.assertIn("TB_BESM6_SOC_BOOT PASS", run.stdout, run.stdout)
        self.assertNotIn("SOC_BOOT_ERROR", run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
