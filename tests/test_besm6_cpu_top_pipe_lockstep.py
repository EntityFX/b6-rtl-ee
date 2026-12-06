"""M4b1 integration test: pipeline CPU boundary through the real SoC memory.

`besm6_cpu_top` and `besm6_cpu_top_pipe` each drive an independent
`besm6_mem_controller` + `besm6_ram`.  The TB runs one directed ordinary-ISA
program (FPU arithmetic loop, store/load, branch, STOP), then compares the
final architectural state, retired count, halt/trap/unsupported status and the
full 32768-word memory image.

The test skips cleanly when Icarus is not installed.
"""
from __future__ import annotations

from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")
TB = ROOT / "sv" / "tb"

sys.path.insert(0, str(TOOLS))

import rtl_sim  # noqa: E402


WRAPPER = RTL / "besm6_cpu_top_pipe.sv"
TB_TOP = TB / "besm6_cpu_top_pipe_lockstep_tb.sv"

SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_extracode.sv",
    RTL / "besm6_core.sv",
    RTL / "besm6_cpu_top.sv",
    RTL / "besm6_core_pipe.sv",
    WRAPPER,
    RTL / "besm6_mem_controller.sv",
    TB / "besm6_ram.sv",
    TB_TOP,
]


class CpuTopPipeSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(WRAPPER.is_file(), f"missing {WRAPPER}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")
        self.source = WRAPPER.read_text(encoding="utf-8")
        match = re.search(r"module\s+besm6_cpu_top_pipe\s*\((.*?)\);",
                          self.source, re.S)
        self.assertIsNotNone(match, "besm6_cpu_top_pipe module header not found")
        self.header = match.group(1)

    def test_same_external_ports_as_golden_boundary(self):
        ports = [
            "clk", "rst", "clear_i", "privileged_i",
            "boot_load_i", "boot_k_i", "boot_h_i",
            "fetch_addr_o", "fetch_req_o", "fetch_ready_i", "fetch_data_i",
            "fetch_error_i",
            "mem_req_o", "mem_write_o", "mem_addr_o", "mem_wdata_o",
            "mem_be_o", "mem_size_o", "mem_ready_i", "mem_rdata_i",
            "mem_error_i",
            "xc_req_o", "xc_opcode_o", "xc_ea_o", "xc_m14_o", "xc_a_o",
            "xc_r_o", "xc_return_k_o", "xc_return_h_o", "xc_supervisor_o",
            "xc_privileged_o", "xc_done_i", "xc_a_i", "xc_a_we_i", "xc_r_i",
            "xc_r_we_i", "xc_halt_i", "xc_trap_i", "xc_unsupported_i",
            "xc_vector_i", "xc_intercept_set_i",
            "irq_i", "irq_vector_i", "irq_ack_o", "irq_return_k_o",
            "irq_return_h_o", "irq_supervisor_o",
            "sup_mode_o", "sup_saved_flags_o", "sup_m26_o", "sup_m27_o",
            "sup_status_o", "sup_ret_o",
            "dbg_arm_valid_i", "dbg_arm_xfer_i", "dbg_arm_mode_i",
            "dbg_arm_watch_i", "dbg_arm_cont_i", "dbg_prev_abort_o",
            "dbg_fetch_armed_o", "dbg_mem_armed_o", "dbg_mode_o",
            "dbg_watch_addr_o", "dbg_hit_o", "dbg_hit_cont_o",
            "commit_o", "halt_o", "trap_o", "unsupported_o", "valid_o",
            "hold_o", "retired_o", "opcode_o", "stage_o", "a_o", "y_o",
            "r_o", "k_o", "h_o", "c_o", "c_active_o", "ea_o",
            "effective_addr_o", "m_flat_o",
        ]
        for name in ports:
            self.assertRegex(self.header, rf"\b{name}\b")

    def test_vector_widths(self):
        expected = {
            "boot_k_i": (14, 0),
            "fetch_addr_o": (14, 0),
            "fetch_data_i": (47, 0),
            "mem_addr_o": (14, 0),
            "mem_wdata_o": (47, 0),
            "mem_be_o": (5, 0),
            "mem_size_o": (1, 0),
            "mem_rdata_i": (47, 0),
            "xc_opcode_o": (6, 0),
            "xc_ea_o": (14, 0),
            "xc_m14_o": (14, 0),
            "xc_a_o": (47, 0),
            "xc_r_o": (5, 0),
            "xc_return_k_o": (14, 0),
            "xc_a_i": (47, 0),
            "xc_r_i": (5, 0),
            "irq_vector_i": (8, 0),
            "irq_return_k_o": (14, 0),
            "dbg_arm_xfer_i": (14, 0),
            "dbg_arm_mode_i": (1, 0),
            "dbg_arm_watch_i": (14, 0),
            "dbg_arm_cont_i": (14, 0),
            "retired_o": (63, 0),
            "r_o": (5, 0),
            "m_flat_o": (224, 0),
        }
        for name, (hi, lo) in expected.items():
            self.assertRegex(
                self.header,
                rf"\[\s*{hi}\s*:\s*{lo}\s*\]\s+{name}\b",
                f"{name} must be declared [{hi}:{lo}]",
            )

    def test_wrapper_mapping(self):
        self.assertIn("besm6_core_pipe u_pipe", self.source)
        self.assertRegex(self.source, r"assign\s+mem_be_o\s*=\s*6'h3F;")
        self.assertRegex(self.source, r"assign\s+mem_size_o\s*=\s*2'd0;")
        self.assertRegex(self.source, r"\.fetch_fault_i\s*\(\s*fetch_error_i\s*\)")
        self.assertRegex(self.source, r"\.data_fault_i\s*\(\s*mem_error_i\s*\)")
        self.assertRegex(self.source, r"\.retire_o\s*\(\s*commit_o\s*\)")
        self.assertRegex(self.source, r"\.pipe_halted_o\s*\(\s*halt_o\s*\)")
        self.assertRegex(self.source, r"\.pipe_trap_o\s*\(\s*trap_o\s*\)")
        self.assertRegex(
            self.source, r"\.pipe_unsupported_o\s*\(\s*unsupported_o\s*\)")
        self.assertRegex(
            self.source, r"\.ext_trap_i\s*\(\s*xc_trap_i\s*\|\s*"
                         r"xc_unsupported_i\s*\)")
        self.assertIn("~boot_load_i", self.source)


class CpuTopPipeLockstepTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = rtl_sim.locate_simulator()

    def _compile(self, out: Path) -> None:
        iverilog, _ = self.sim
        cmd = [
            str(iverilog), "-g2012", "-s", "besm6_cpu_top_pipe_lockstep_tb",
            "-I", str(RTL), "-o", str(out), *map(str, SOURCES),
        ]
        compiled = subprocess.run(
            cmd, cwd=ROOT, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

    def test_lockstep_against_golden_through_mem_controller(self) -> None:
        if self.sim is None:
            self.skipTest(
                "iverilog/vvp not found; install Icarus or set IVERILOG_BIN"
            )
        _, vvp = self.sim
        with tempfile.TemporaryDirectory(prefix="besm6_cpu_top_pipe_") as tmp:
            out = Path(tmp) / "besm6_cpu_top_pipe_lockstep.vvp"
            self._compile(out)
            run = subprocess.run(
                [str(vvp), str(out)], cwd=ROOT,
                capture_output=True, text=True, timeout=120,
            )
            output = run.stdout + run.stderr
            self.assertEqual(run.returncode, 0, output)
            self.assertIn("CPU_TOP_PIPE_LOCKSTEP PASS", run.stdout, output)
            self.assertNotIn("CPU_TOP_PIPE_DIVERGE", output)
            self.assertNotIn("CPU_TOP_PIPE_INIT_DIVERGE", output)
            match = re.search(
                r"CPU_TOP_PIPE_LOCKSTEP PASS retired=(\d+) commits=(\d+)",
                run.stdout,
            )
            self.assertIsNotNone(match, output)
            self.assertEqual(match.group(1), match.group(2), output)
            self.assertIn("memory_words=32768", run.stdout, output)
            self.assertIn("halt=1 trap=0 unsupported=0", run.stdout, output)


if __name__ == "__main__":
    unittest.main()
