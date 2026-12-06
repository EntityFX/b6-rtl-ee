"""Self-contained SoC with hosted services (CPU + bus + SRAM + xc wrapper).

The full top wires ``besm6_soc_top`` (CPU, bus, memory controller, boot ROM,
IRQ/supervisor/MMU status) to ``besm6_xc_wrapper`` (math/print/media services
and the supervisor dispatch seam) and routes the wrapper's service memory port
onto the SoC bus service master.  There is no testbench xc stand-in.

Structure checks always run.  Icarus compile/run checks are skipped when Icarus
is not available.  hello.mem must produce exactly the GOST bytes 2D 42 FE
through the hosted *64 service; smoke.mem must keep the plain data path.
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

FULL_TOP = RTL / "besm6_soc_full_top.sv"
FULL_TB = TB / "tb_besm6_soc_full.sv"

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
    RTL / "besm6_math.sv",
    RTL / "besm6_print.sv",
    RTL / "besm6_media.sv",
    RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv",
    RTL / "besm6_soc_top.sv",
    FULL_TOP,
    TB / "besm6_media_mem_sim.sv",
    FULL_TB,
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


class SocFullSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.assertTrue(FULL_TOP.is_file(), f"missing {FULL_TOP}")
        self.assertTrue(FULL_TB.is_file(), f"missing {FULL_TB}")
        self.rtl = FULL_TOP.read_text(encoding="utf-8")
        self.tb = FULL_TB.read_text(encoding="utf-8")

    def test_blocks_are_soc_top_and_wrapper_only(self):
        self.assertRegex(self.rtl, r"module\s+besm6_soc_full_top\s*\(")
        self.assertIn("besm6_soc_top u_soc", self.rtl)
        self.assertIn("besm6_xc_wrapper u_xc", self.rtl)
        # Services are reached only through the wrapper, never instantiated
        # directly by the SoC top.
        for block in ("besm6_math u_", "besm6_print u_", "besm6_media u_",
                      "besm6_machine u_"):
            self.assertNotIn(block, self.rtl)

    def test_xc_boundary_wiring(self):
        for connection in (
            ".req_i(xc_req)",
            ".opcode_i(xc_opcode)",
            ".ea_i(xc_ea)",
            ".m14_i(xc_m14)",
            ".a_i(xc_a)",
            ".r_i(xc_r)",
            ".done_o(xc_done)",
            ".a_we_o(xc_a_we)",
            ".r_we_o(xc_r_we)",
            ".halt_o(xc_halt)",
            ".trap_o(xc_trap)",
            ".unsupported_o(xc_unsupported)",
            ".xc_vector_valid_o(xc_vector)",
            ".xc_done_i(xc_done)",
            ".xc_a_we_i(xc_a_we)",
            ".xc_r_we_i(xc_r_we)",
            ".xc_halt_i(xc_halt)",
            ".xc_trap_i(xc_trap)",
            ".xc_unsupported_i(xc_unsupported)",
            ".xc_vector_i(xc_vector)",
            ".dbg_k_i(k_o)",
            ".dbg_h_i(h_o)",
        ):
            self.assertIn(connection, self.rtl)
        # The result data path is the wrapper's A/R into the CPU.
        self.assertIn(".a_o(xc_a_result)", self.rtl)
        self.assertIn(".r_o(xc_r_result)", self.rtl)
        self.assertIn(".xc_a_i(xc_a_result)", self.rtl)
        self.assertIn(".xc_r_i(xc_r_result)", self.rtl)

    def test_wrapper_debug_arm_drives_cpu_owner(self):
        for field in ("valid", "xfer", "mode", "watch", "cont"):
            self.assertRegex(
                self.rtl,
                rf"\.dbg_arm_{field}_o\(wr_dbg_arm_{field}\)")
            self.assertRegex(
                self.rtl,
                rf"\.dbg_arm_{field}_i\(wr_dbg_arm_{field}\)")

    def test_service_master_wiring(self):
        self.assertRegex(
            self.rtl,
            r"\.service_req_i\(\s*xc_mem_req\s*\)")
        self.assertRegex(
            self.rtl,
            r"\.service_write_i\(\s*xc_mem_write\s*\)")
        self.assertRegex(
            self.rtl,
            r"\.service_addr_i\(\s*\{9'd0,\s*xc_mem_addr\}\s*\)")
        self.assertRegex(
            self.rtl,
            r"\.service_wdata_i\(\s*xc_mem_wdata\s*\)")
        self.assertRegex(self.rtl, r"\.service_be_i\(\s*6'h3F\s*\)")
        self.assertRegex(self.rtl, r"\.service_size_i\(\s*2'b00\s*\)")
        self.assertRegex(
            self.rtl,
            r"\.service_ready_o\(\s*xc_mem_ready\s*\)")
        self.assertRegex(
            self.rtl,
            r"\.mem_rdata_i\(\s*xc_mem_rdata\s*\)")
        self.assertRegex(
            self.rtl,
            r"\.mem_ready_i\(\s*xc_mem_ready\s*\)")

    def test_no_external_xc_standin_in_rtl(self):
        # The full top is structural: every handshake is owned by the CPU,
        # the SoC bus or the wrapper.  No local process may invent done/trap/
        # halt or acknowledge an extracode on its own.
        self.assertNotIn("always", self.rtl)
        self.assertNotRegex(self.rtl, r"xc_done\s*(?:<=|=)(?!=)")
        self.assertNotRegex(self.rtl, r"xc_trap\s*(?:<=|=)(?!=)")
        self.assertNotRegex(self.rtl, r"xc_halt\s*(?:<=|=)(?!=)")
        self.assertNotRegex(self.rtl, r"(?:stub|standin|stand_in)\b")
        # No simulation task or host substitution anywhere in the RTL.
        for token in ("$display", "$write", "$readmemh", "$value$plusargs",
                      "$fopen", "$fwrite"):
            self.assertNotIn(token, self.rtl)

    def test_cpu_all_extracode_supervisor_flag_is_not_the_boundary_class(self):
        # besm6_core raises xc_supervisor_o for every extracode; the dispatcher
        # input is the narrow ij/mod/ext/*33/*46/*47 boundary class.  Wiring the
        # CPU context flag straight in makes every hosted *64 a guest vector.
        # The top exports the CPU flag for observation and documents the tie.
        self.assertIn("assign xc_supervisor_o = xc_supervisor;", self.rtl)
        self.assertIn(".xc_supervisor_i(1'b0)", self.rtl)
        self.assertIn("xc_supervisor_o", self.rtl)
        self.assertIn("hosted *64", self.rtl)

    def test_tb_uses_real_media_memory_and_captures_chars(self):
        self.assertIn("besm6_media_mem_sim u_media_mem", self.tb)
        self.assertIn("FULL_SOC_CHARS", self.tb)
        self.assertIn("service_seen", self.tb)
        # The testbench must not acknowledge extracodes.
        self.assertNotIn("xc_done_i", self.tb)
        self.assertNotIn("xc_a_we_i", self.tb)


class SocFullIcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sim = find_iverilog()
        cls.out = Path(tempfile.gettempdir()) / "tb_besm6_soc_full.vvp"
        cls.compile_rc = None
        cls.compile_log = "no simulator"
        if cls.sim is not None:
            iverilog, _ = cls.sim
            cmd = [str(iverilog), "-g2012", "-s", "tb_besm6_soc_full",
                   "-I", str(RTL), "-o", str(cls.out),
                   *map(str, SOURCES)]
            compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True,
                                      text=True, timeout=300)
            cls.compile_rc = compiled.returncode
            cls.compile_log = compiled.stdout + compiled.stderr

    def _require_sim(self):
        if self.sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        return self.sim

    def _compile_ok(self) -> None:
        self._require_sim()
        self.assertEqual(self.compile_rc, 0, self.compile_log)

    def _run(self, fixture: str, expect: int) -> str:
        _, vvp = self.sim
        run = subprocess.run(
            [str(vvp), str(self.out), f"+MEM={FIXTURES / fixture}",
             f"+EXPECT={expect}"],
            cwd=ROOT, capture_output=True, text=True, timeout=300,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        return run.stdout

    def test_hello_prints_through_hosted_wrapper(self):
        self._compile_ok()
        out = self._run("hello.mem", 1)
        self.assertIn("FULL_SOC_CHARS n=3 2d 42 fe", out)
        self.assertIn("FULL_SOC_ROUTE service_seen=1 vector_seen=0", out)
        self.assertIn("FULL_SOC_TB PASS expect=1", out)
        self.assertIn("retired=2", out)
        self.assertIn("K=1001 H=1", out)
        self.assertIn("A=000000000000", out)
        self.assertIn("trap=0 unsupported=0", out)
        self.assertNotIn("FULL_SOC_TB FAIL", out)
        self.assertNotIn("FULL_SOC_BLOCK", out)

    def test_smoke_data_path(self):
        self._compile_ok()
        out = self._run("smoke.mem", 2)
        self.assertIn("FULL_SOC_CHARS n=0", out)
        self.assertIn("FULL_SOC_ROUTE service_seen=0 vector_seen=0", out)
        self.assertIn("FULL_SOC_TB PASS expect=2", out)
        self.assertIn("retired=3", out)
        self.assertIn("K=1001 H=1", out)
        self.assertIn("A=123456789abc", out)
        self.assertIn("MEM1=123456789abc", out)
        self.assertIn("trap=0 unsupported=0", out)
        self.assertNotIn("FULL_SOC_TB FAIL", out)
        self.assertNotIn("FULL_SOC_BLOCK", out)


if __name__ == "__main__":
    unittest.main()
