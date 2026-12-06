"""Checks for the frozen CPU boundary `besm6_cpu_top`.

The source checks always run.  Icarus elaboration and the smoke/data run are
skipped when no Icarus Verilog executable is available.  This is Step 1 of the
SoC CPU boundary: fetch request/ready/error, byte enables and native IRQ are
explicit tie-offs/adapters, not new CPU functionality.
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

CPU_TOP = RTL / "besm6_cpu_top.sv"
TB_TOP = TB / "tb_besm6_cpu_top.sv"


CORE_SOURCES = [
    RTL / "besm6_pkg.sv",
    RTL / "besm6_decoder.sv",
    RTL / "besm6_alu.sv",
    RTL / "besm6_address_unit.sv",
    RTL / "besm6_memory_if.sv",
    RTL / "besm6_control.sv",
    RTL / "besm6_arch_regs.sv",
    RTL / "besm6_extracode.sv",
    RTL / "besm6_core.sv",
    CPU_TOP,
]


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


class CpuTopSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(CPU_TOP.is_file(), f"missing {CPU_TOP}")
        self.assertTrue(TB_TOP.is_file(), f"missing {TB_TOP}")
        self.source = CPU_TOP.read_text(encoding="utf-8")
        match = re.search(r"module\s+besm6_cpu_top\s*\((.*?)\);",
                          self.source, re.S)
        self.assertIsNotNone(match, "besm6_cpu_top module header not found")
        self.header = match.group(1)

    def test_ports(self):
        scalar_ports = [
            "clk", "rst", "clear_i", "privileged_i",
            "boot_load_i", "boot_h_i",
            "fetch_req_o", "fetch_ready_i", "fetch_error_i",
            "mem_req_o", "mem_write_o", "mem_ready_i", "mem_error_i",
            "xc_req_o", "xc_return_h_o", "xc_supervisor_o", "xc_privileged_o",
            "xc_done_i", "xc_a_we_i", "xc_r_we_i", "xc_halt_i", "xc_trap_i",
            "xc_unsupported_i", "xc_vector_i",
            "irq_i", "irq_ack_o", "irq_return_h_o", "irq_supervisor_o",
            "dbg_arm_valid_i", "dbg_prev_abort_o", "dbg_fetch_armed_o",
            "dbg_mem_armed_o", "dbg_hit_o",
            "commit_o", "halt_o", "trap_o", "unsupported_o",
            "retired_o", "a_o", "y_o", "r_o", "k_o", "h_o", "c_o",
            "c_active_o", "ea_o", "effective_addr_o", "m_flat_o",
        ]
        for name in scalar_ports:
            self.assertRegex(self.header, rf"\b{name}\b")
        self.assertRegex(self.header, r"\binput\s+logic\s+clk\b")
        self.assertRegex(self.header, r"\binput\s+logic\s+rst\b")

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

    def test_tieoffs_adapter_and_native_irq(self):
        self.assertIn("besm6_core u_core", self.source)
        self.assertRegex(self.source, r"assign\s+mem_be_o\s*=\s*6'h3F;")
        self.assertRegex(self.source, r"assign\s+mem_size_o\s*=\s*2'd0;")
        # Native IRQ is owned by the core, not tied off at the boundary.
        for port in ("irq_i", "irq_vector_i", "irq_ack_o",
                     "irq_return_k_o", "irq_return_h_o",
                     "irq_supervisor_o"):
            self.assertRegex(self.source, rf"\.{port}\({port}\)")
        self.assertNotRegex(self.source, r"assign\s+irq_ack_o\s*=\s*1'b0;")
        self.assertNotRegex(self.source, r"assign\s+irq_return_k_o\s*=\s*15'd0;")
        # The old core fetch strobes must be generated locally.
        self.assertRegex(self.source, r"phase_fetch_i\s*\(\s*1'b1\s*\)")
        self.assertRegex(self.source, r"fetch_valid_i\s*\(\s*fetch_valid\s*\)")
        self.assertIn("fetch_ready_i & ~fetch_error_i", self.source)
        # The CPU boundary must not smuggle service blocks into the CPU.
        self.assertIsNone(
            re.search(r"(?m)^\s*besm6_(math|print|media|xc_wrapper|irq_ctrl)\b",
                      self.source),
            "CPU boundary must not instantiate a service/IRQ block",
        )


class CpuTopIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def test_elaboration(self):
        iverilog, _ = self._require_sim()
        out = Path(tempfile.gettempdir()) / "besm6_cpu_top_elab.vvp"
        cmd = [
            str(iverilog), "-g2012", "-s", "besm6_cpu_top",
            "-I", str(RTL), "-o", str(out), *map(str, CORE_SOURCES),
        ]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

    def test_optional_icarus_smoke_data_run(self):
        iverilog, vvp = self._require_sim()
        out = Path(tempfile.gettempdir()) / "tb_besm6_cpu_top.vvp"
        sources = CORE_SOURCES + [TB_TOP]
        cmd = [
            str(iverilog), "-g2012", "-s", "tb_besm6_cpu_top",
            "-I", str(RTL), "-o", str(out), *map(str, sources),
        ]
        compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0,
                         compiled.stdout + compiled.stderr)

        # Same fixtures and retire counts as the committed core smoke harness.
        # smoke exercises a fetch, a data read and a data store; zero checks the
        # address-0 write rule; hello covers the left-half extracode/STOP pair.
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
            self.assertIn("CPU_TOP_CONST mem_be=3f mem_size=00 irq_ack=0",
                          run.stdout)
            self.assertIn("CPU_TOP_HALT", run.stdout, run.stdout)
            self.assertIn(f"retired={retired}", run.stdout, run.stdout)
            self.assertIn(f"commits={retired}", run.stdout, run.stdout)
            self.assertIn("K=1001 H=1", run.stdout, run.stdout)
            self.assertIn("fetch_req_seen=1", run.stdout, run.stdout)
            for text in expected:
                self.assertIn(text, run.stdout, run.stdout)


if __name__ == "__main__":
    unittest.main()
