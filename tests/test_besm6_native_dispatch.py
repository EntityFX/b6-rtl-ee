"""Checks for the native/hosted extracode service-dispatch boundary.

Three layers are covered:

* source structure: ``besm6_service_dispatch`` is a synthesizable policy seam
  around ``besm6_supervisor`` and exposes the profile/service-present CSRs and
  the vector/service/trap decision;
* wrapper integration: ``besm6_xc_wrapper`` includes the dispatcher, keeps the
  legacy hosted/all-present reset defaults, and consults the decision before
  entering any service FSM state;
* a directed Icarus testbench, ``sv/tb/tb_besm6_native_dispatch.sv``, that
  drives the wrapper through default hosted regression, explicit hosted
  service-present selection, hosted absent-service trap, native *20/*21 fixed
  vectors, a native ordinary-opcode vector, supervisor-boundary vectoring and
  unknown-opcode traps.

The dispatch test uses a local stub for ``besm6_media`` because it exercises
only system service *63 (the media subsystem is independently covered by the
wrapper/machine tests).  This keeps the routing test independent of the
media-memory refactor while still compiling the real wrapper and supervisor.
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


# Minimal media stub matching the wrapper's device-side media port set.  The
# dispatch TB never enters *70/*71, so no media behavior is needed.
MEDIA_STUB = r"""
module besm6_media (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [14:0] m14_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [224:0] m_flat_i,
  output logic        busy_o,
  output logic        done_o,
  output logic [47:0] a_o,
  output logic        a_we_o,
  output logic [47:0] y_o,
  output logic        y_we_o,
  output logic [5:0]  r_o,
  output logic        r_we_o,
  output logic [14:0] m14_o,
  output logic        m14_we_o,
  output logic        halt_o,
  output logic        trap_o,
  output logic        unsupported_o,
  output logic [7:0]  char_o,
  output logic        char_we_o,
  output logic        mem_req_o,
  output logic        mem_write_o,
  output logic [14:0] mem_addr_o,
  output logic [47:0] mem_wdata_o,
  input  logic [47:0] mem_rdata_i,
  input  logic        mem_ready_i,
  input  logic        media_config_we_i,
  input  logic [5:0]  media_unit_i,
  input  logic [47:0] media_tape_id_i,
  input  logic        media_present_i,
  input  logic        media_writable_i,
  output logic        volume_query_req_o,
  output logic [1:0]  volume_query_index_o,
  input  logic        volume_query_ack_i,
  input  logic [47:0] volume_query_id_i,
  input  logic        volume_query_present_i,
  input  logic        volume_query_writable_i,
  output logic [1:0]  volume_attach_index_o,
  output logic [5:0]  volume_attach_unit_o,
  output logic        volume_attach_writable_o,
  output logic        mem_rd_req_o,
  output logic [20:0] mem_rd_addr_o,
  input  logic        mem_rd_ready_i,
  input  logic [47:0] mem_rd_rdata_i,
  input  logic        mem_rd_error_i,
  output logic        mem_wr_req_o,
  output logic [20:0] mem_wr_addr_o,
  output logic [47:0] mem_wr_wdata_o,
  input  logic        mem_wr_ready_i,
  input  logic        mem_wr_error_i
);
  assign busy_o = 1'b0;
  assign done_o = 1'b0;
  assign a_o = 48'd0;
  assign a_we_o = 1'b0;
  assign y_o = 48'd0;
  assign y_we_o = 1'b0;
  assign r_o = 6'd0;
  assign r_we_o = 1'b0;
  assign m14_o = 15'd0;
  assign m14_we_o = 1'b0;
  assign halt_o = 1'b0;
  assign trap_o = 1'b0;
  assign unsupported_o = 1'b0;
  assign char_o = 8'd0;
  assign char_we_o = 1'b0;
  assign mem_req_o = 1'b0;
  assign mem_write_o = 1'b0;
  assign mem_addr_o = 15'd0;
  assign mem_wdata_o = 48'd0;
  assign mem_rd_req_o = 1'b0;
  assign mem_rd_addr_o = 21'd0;
  assign mem_wr_req_o = 1'b0;
  assign mem_wr_addr_o = 21'd0;
  assign mem_wr_wdata_o = 48'd0;
endmodule
"""


class TestDispatchSource(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dispatch = (RTL / "besm6_service_dispatch.sv").read_text(
            encoding="utf-8")
        cls.wrapper = (RTL / "besm6_xc_wrapper.sv").read_text(encoding="utf-8")
        cls.sup = (RTL / "besm6_supervisor.sv").read_text(encoding="utf-8")
        cls.tb = (TB / "tb_besm6_native_dispatch.sv").read_text(
            encoding="utf-8")

    def test_dispatch_module_and_decision_ports(self):
        self.assertIn("module besm6_service_dispatch (", self.dispatch)
        for port in ("clk", "rst", "clear_i", "profile_hosted_i",
                     "profile_we_i", "profile_hosted_o", "service_present_i",
                     "service_present_we_i", "service_present_o",
                     "supervisor_ret_i", "privileged_o", "saved_privileged_o",
                     "xc_req_i", "xc_opcode_i", "xc_supervisor_i",
                     "xc_privileged_i", "xc_vector_valid_o", "xc_vector_o",
                     "service_select_o", "xc_trap_o"):
            self.assertRegex(self.dispatch, rf"\b{port}\b",
                             f"missing dispatch port {port}")
        self.assertIn("besm6_supervisor u_supervisor", self.dispatch)
        self.assertIn('`include "besm6_supervisor.sv"', self.dispatch)

    def test_dispatch_defaults_are_legacy_hosted(self):
        self.assertIn("profile_hosted_rst_i = 1'b1", self.dispatch)
        self.assertIn("service_present_rst_i = {80{1'b1}}", self.dispatch)

    def test_supervisor_reset_values_remain_backward_compatible(self):
        self.assertIn("profile_hosted_rst_i = 1'b0", self.sup)
        self.assertIn("service_present_rst_i = 80'd0", self.sup)
        self.assertIn("profile_hosted_q  <= profile_hosted_rst_i;", self.sup)
        self.assertIn("service_present_q <= service_present_rst_i;", self.sup)

    def test_wrapper_integrates_the_dispatcher(self):
        self.assertIn('`include "besm6_service_dispatch.sv"', self.wrapper)
        self.assertIn("besm6_service_dispatch u_dispatch", self.wrapper)
        for port in ("profile_hosted_i", "profile_hosted_rst_i",
                     "profile_hosted_o", "service_present_i",
                     "service_present_we_i", "service_present_o",
                     "xc_supervisor_i", "xc_privileged_i",
                     "xc_vector_valid_o", "xc_vector_o", "xc_service_o"):
            self.assertRegex(self.wrapper, rf"\b{port}\b",
                             f"missing wrapper dispatch port {port}")
        self.assertIn("if (disp_service)", self.wrapper)
        self.assertIn("else if (disp_vector_valid)", self.wrapper)
        self.assertIn("d_vec_valid_q <= 1'b1;", self.wrapper)
        self.assertIn("d_vec_addr_q  <= disp_vector;", self.wrapper)
        # Native/all-present defaults keep old instantiations hosted.
        self.assertIn("input  logic        profile_hosted_i = 1'b1", self.wrapper)
        self.assertIn("service_present_i = {80{1'b1}}", self.wrapper)
        self.assertIn("profile_hosted_rst_i = 1'b1", self.wrapper)
        self.assertIn("service_present_rst_i = {80{1'b1}}", self.wrapper)

    def test_dispatch_has_no_host_calls(self):
        code = "\n".join(line.split("//", 1)[0]
                         for line in self.dispatch.splitlines())
        for forbidden in ("import ", "DPI", "dpi_", "$display", "$write",
                          "$fopen", "$fwrite", "$readmem", "$system",
                          "$value$plusargs"):
            self.assertNotIn(forbidden, code,
                             f"dispatch contains host call {forbidden}")
        # The TB may use $display, but stays free of plusargs/file I/O.
        for forbidden in ("$value$plusargs", "$fopen", "$fwrite", "$readmem"):
            self.assertNotIn(forbidden, self.tb,
                             f"TB contains host call {forbidden}")

    def test_tb_covers_the_required_routes(self):
        for text in ("native *20 vector", "native *21 vector",
                     "native *63 vector", "absent service traps",
                     "unknown trap", "default *61 hosted service",
                     "supervisor boundary not replaced by service",
                     "TB_BESM6_NATIVE_DISPATCH PASS"):
            self.assertIn(text, self.tb, f"missing TB case {text}")


class TestDispatchIcarus(unittest.TestCase):
    def test_native_and_hosted_dispatch(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        tmp = Path(tempfile.mkdtemp(prefix="besm6_native_"))
        stub = tmp / "besm6_media_stub.sv"
        stub.write_text(MEDIA_STUB, encoding="utf-8")
        sources = [
            RTL / "besm6_pkg.sv",
            RTL / "besm6_supervisor.sv",
            RTL / "besm6_service_dispatch.sv",
            RTL / "besm6_math.sv",
            RTL / "besm6_print.sv",
            stub,
            RTL / "besm6_xc_wrapper.sv",
            TB / "tb_besm6_native_dispatch.sv",
        ]
        output = compile_run(iverilog, vvp, sources,
                             "tb_besm6_native_dispatch",
                             tmp / "tb_besm6_native_dispatch.vvp")
        self.assertIn("TB_BESM6_NATIVE_DISPATCH PASS", output)
        self.assertNotIn("TB_BESM6_NATIVE_DISPATCH FAIL", output)
        self.assertNotIn("NATIVE_FAIL", output)


if __name__ == "__main__":
    unittest.main()
