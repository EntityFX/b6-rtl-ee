"""Checks for the self-contained interrupt and supervisor policy blocks.

Two layers are tested:

* source structure: the two new modules expose the required CSR/trap ports,
  implement an explicit edge/level and priority policy, keep the 80-bit
  service-present bitmap, and own no CPU state or CPU instance;
* a directed Icarus testbench (`sv/tb/tb_besm6_irq.sv`) that covers mask,
  pending, priority, acknowledge, vector selection, native versus hosted
  profile, the service-present bitmap and the fault log.

The modules are intentionally not listed in ``besm6_rtl.f`` yet, so the test
compiles them explicitly.  No existing RTL or test file is modified.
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


def find_iverilog():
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


def compile_run(iverilog, vvp, sources, top, out_path):
    cmd = [str(iverilog), "-g2012", "-s", top, "-I", str(RTL),
           "-o", str(out_path), *map(str, sources)]
    compiled = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=300)
    if compiled.returncode != 0:
        raise AssertionError(compiled.stdout + compiled.stderr)
    run = subprocess.run([str(vvp), str(out_path)], cwd=ROOT,
                         capture_output=True, text=True, timeout=300)
    if run.returncode != 0:
        raise AssertionError(run.stdout + run.stderr)
    return run.stdout + run.stderr


class TestIrqSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.irq = (RTL / "besm6_irq_ctrl.sv").read_text(encoding="utf-8")
        cls.sup = (RTL / "besm6_supervisor.sv").read_text(encoding="utf-8")
        cls.tb = (TB / "tb_besm6_irq.sv").read_text(encoding="utf-8")

    def test_irq_module_and_required_ports(self):
        self.assertIn("module besm6_irq_ctrl (", self.irq)
        for port in ("clk", "rst", "clear_i", "irq_src_i", "irq_mask_i",
                     "irq_ack_i", "irq_vector_base_i", "irq_o",
                     "irq_vector_o", "pending_o", "irq_index_o",
                     "irq_valid_o"):
            self.assertRegex(self.irq, rf"\b{port}\b",
                             f"missing interrupt port {port}")
        self.assertIn("input  logic [7:0] irq_src_i", self.irq)
        self.assertIn("input  logic [7:0] irq_mask_i", self.irq)
        self.assertIn("output logic [8:0] irq_vector_o", self.irq)
        self.assertIn("output logic [7:0] pending_o", self.irq)

    def test_irq_policy_is_explicit(self):
        # Two-flop synchronizer and a sticky pending bit.
        self.assertIn("meta_q <= irq_src_i;", self.irq)
        self.assertIn("sync_q <= meta_q;", self.irq)
        self.assertIn("pending_q[sync_i] <= 1'b1;", self.irq)
        # Bit 7 is highest priority and the mask only gates visibility.
        self.assertIn("bit 7 is the highest priority", self.irq)
        self.assertIn("visible = pending_q & irq_mask_i;", self.irq)
        # Acknowledge clears the selected visible bit and blocks re-latch.
        self.assertIn("irq_ack_i && found && (sel == sync_i[2:0])", self.irq)
        self.assertIn("blocked_q[sync_i] <= 1'b1;", self.irq)
        # Vector = base + selected index; no request gives the base itself.
        self.assertIn("irq_vector_base_i + {6'd0, sel}", self.irq)
        self.assertIn("irq_vector_base_i;", self.irq)
        # Explicit no-X defaults in the combinational encoder.
        self.assertIn("sel     = 3'd0;", self.irq)
        self.assertIn("found   = 1'b0;", self.irq)

    def test_supervisor_module_and_required_ports(self):
        self.assertIn("module besm6_supervisor (", self.sup)
        for port in ("clk", "rst", "clear_i", "profile_hosted_i",
                     "profile_we_i", "profile_hosted_o", "supervisor_ret_i",
                     "privileged_o", "saved_privileged_o", "xc_req_i",
                     "xc_opcode_i", "xc_supervisor_i", "xc_privileged_i",
                     "xc_vector_valid_o", "xc_vector_o", "service_select_o",
                     "xc_trap_o", "service_present_i",
                     "service_present_we_i", "service_present_o"):
            self.assertRegex(self.sup, rf"\b{port}\b",
                             f"missing supervisor port {port}")
        self.assertIn("input  logic [79:0] service_present_i", self.sup)
        self.assertIn("output logic [79:0] service_present_o", self.sup)
        self.assertIn("input  logic [6:0]  xc_opcode_i", self.sup)
        self.assertIn("output logic [8:0]  xc_vector_o", self.sup)

    def test_supervisor_native_and_hosted_policy(self):
        # Guest vector base and the *20/*21 fixed boundaries.
        self.assertIn("SUP_VEC_BASE = EX_VECTOR_BASE", self.sup)
        self.assertIn("SUP_VEC_20   = EX_VECTOR_20", self.sup)
        self.assertIn("SUP_VEC_21   = EX_VECTOR_21", self.sup)
        self.assertIn("vector_for = SUP_VEC_BASE + {2'b00, op};", self.sup)
        # Supervisor boundaries are not replaced by hosted services.
        self.assertIn("is_supervisor_boundary = xc_supervisor_i || is_vec20;",
                      self.sup)
        # Native profile selects a guest vector; hosted needs a present bit.
        self.assertIn("else if (!profile_hosted_q)", self.sup)
        self.assertIn("else if (service_present)", self.sup)
        self.assertIn("service_select_o  = xc_req_i && service_sel;", self.sup)
        self.assertIn("xc_trap_o         = xc_req_i && trap_sel;", self.sup)
        self.assertIn("FAULT_SERVICE_ABSENT", self.sup)
        self.assertIn("FAULT_UNKNOWN_OPCODE", self.sup)

    def test_fault_log_has_independent_write_and_read_ports(self):
        for port in ("fault_we_i", "fault_code_i", "fault_opcode_i",
                     "fault_vector_i", "fault_addr_i", "fault_privileged_i",
                     "fault_index_i", "fault_log_o", "fault_log_valid_o",
                     "fault_count_o", "fault_overflow_o",
                     "fault_last_code_o"):
            self.assertRegex(self.sup, rf"\b{port}\b",
                             f"missing fault-log port {port}")
        self.assertIn("fault_log_q[fault_wr_q] <=", self.sup)
        self.assertIn("fault_log_q[fault_index_i]", self.sup)
        self.assertIn("fault_count_q != 3'd4", self.sup)

    def test_no_cpu_state_ownership(self):
        for text in (self.irq, self.sup):
            for instance in ("besm6_core", "besm6_machine", "besm6_xc_wrapper",
                             "besm6_extracode"):
                self.assertNotIn(instance, text,
                                 f"policy block instantiates {instance}")
        cpu_ports = ("k_i", "h_i", "a_i", "r_i", "c_i", "m_flat_i",
                     "c_active_i", "fetch_data_i", "retired_i")
        for port in cpu_ports:
            self.assertIsNone(
                re.search(rf"\b{port}\b", self.sup),
                f"supervisor owns CPU state port {port}")
        # No architectural register assignments either.
        for assignment in ("k_o", "h_o", "a_o", "r_o", "c_o"):
            self.assertIsNone(
                re.search(rf"\b{assignment}\b", self.sup),
                f"supervisor publishes CPU state {assignment}")

    def test_no_host_or_simulation_calls_in_rtl(self):
        for text in (self.irq, self.sup):
            self.assertIsNone(
                re.search(r"\$[A-Za-z_]", text),
                "RTL contains a system task/function call")
            for forbidden in ("DPI", "dpi_", "$value$plusargs",
                              "$readmem", "$fopen", "$display", "$finish"):
                self.assertNotIn(forbidden, text)

    def test_testbench_covers_the_acceptance_scenarios(self):
        for text in ("mask", "pending", "priority", "ack", "native",
                     "hosted", "service", "fault", "clear_i",
                     "TB_BESM6_IRQ PASS"):
            self.assertIn(text.lower(), self.tb.lower(),
                          f"testbench does not mention {text}")
        self.assertIn("besm6_irq_ctrl u_irq", self.tb)
        self.assertIn("besm6_supervisor u_sup", self.tb)


class TestIrqIcarus(unittest.TestCase):
    def test_directed_irq_and_supervisor_tb(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_irq_"))
        sources = [
            RTL / "besm6_pkg.sv",
            RTL / "besm6_irq_ctrl.sv",
            RTL / "besm6_supervisor.sv",
            TB / "tb_besm6_irq.sv",
        ]
        output = compile_run(iverilog, vvp, sources, "tb_besm6_irq",
                             tmp / "tb_besm6_irq.vvp")
        self.assertIn("TB_BESM6_IRQ PASS", output)
        self.assertNotIn("TB_BESM6_IRQ FAIL", output)
        self.assertNotIn("IRQ_FAIL", output)


if __name__ == "__main__":
    unittest.main()
