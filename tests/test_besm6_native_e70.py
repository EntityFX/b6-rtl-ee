"""Directed native E70 hardware-service hook test.

The BESM-6 native hardware has real devices for *57 (tape/files), *64 (print),
*70 (disk/drum) and *71 (terminal).  These are not guest handlers: an E70
request must reach ``besm6_media`` even when ``profile_hosted=0``.  Without the
hook, the native dispatcher sends E70 to the guest vector 0x140+70 (octal
0o570), which is exactly the C# native blocker documented in ``docs/monsys.md``.

This test checks the pure routing decision in ``besm6_supervisor``:

* native + mask bit 56 set -> service, no vector;
* native + mask bit 56 clear -> vector 0o570, no service;
* hosted + mask bit 52 set -> service (E64 print);
* a supervisor-boundary *63 still vectors even with its mask bit set.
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
SUPERVISOR = RTL / "besm6_supervisor.sv"
MONSYS_TOP = RTL / "besm6_soc_monsys_top.sv"
MONSYS_TB = ROOT / "sv" / "tb" / "tb_besm6_soc_monsys.sv"

E57 = 47
E63 = 51
E64 = 52
E70 = 56
E71 = 57
DEVICE_MASK = (1 << E57) | (1 << E64) | (1 << E70) | (1 << E71)

TB = r"""module tb_native_e70;
  localparam int E57 = 47;
  localparam int E63 = 51;
  localparam int E64 = 52;
  localparam int E70 = 56;
  localparam int E71 = 57;

  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  logic        profile_hosted;
  logic [79:0] service_present;
  logic        profile_we;
  logic [79:0] hw_mask;
  logic        xc_req;
  logic [6:0]  xc_opcode;
  logic        xc_supervisor;
  logic        vector_valid;
  logic [8:0]  vector;
  logic        service_select;
  logic        trap;
  integer errors;

  besm6_supervisor dut (
    .clk(clk), .rst(rst), .clear_i(1'b0),
    .profile_hosted_i(profile_hosted), .profile_we_i(profile_we),
    .profile_hosted_o(),
    .supervisor_ret_i(1'b0), .privileged_o(), .saved_privileged_o(),
    .xc_req_i(xc_req), .xc_opcode_i(xc_opcode),
    .xc_supervisor_i(xc_supervisor), .xc_privileged_i(1'b0),
    .xc_vector_valid_o(vector_valid), .xc_vector_o(vector),
    .service_select_o(service_select), .xc_trap_o(trap),
    .service_present_i(service_present), .service_present_we_i(1'b0),
    .service_present_o(),
    .hardware_service_mask_i(hw_mask),
    .fault_we_i(1'b0), .fault_code_i(4'd0), .fault_opcode_i(7'd0),
    .fault_vector_i(9'd0), .fault_addr_i(15'd0), .fault_privileged_i(1'b0),
    .fault_index_i(2'd0), .fault_log_o(), .fault_log_valid_o(),
    .fault_count_o(), .fault_overflow_o(), .fault_last_code_o()
  );

  task automatic expect_route(input logic want_vec, input logic [8:0] want_addr,
                              input logic want_service, input string tag);
    if (vector_valid !== want_vec || service_select !== want_service ||
        trap !== 1'b0 || (want_vec && vector !== want_addr)) begin
      errors = errors + 1;
      $display("E70_FAIL %s vector_valid=%0d vector=%0o service=%0d trap=%0d",
               tag, vector_valid, vector, service_select, trap);
    end else begin
      $display("E70_OK %s vector_valid=%0d vector=%0o service=%0d",
               tag, vector_valid, vector, service_select);
    end
  endtask

  initial begin
    errors = 0;
    profile_hosted = 1'b0;
    profile_we = 1'b0;
    service_present = {80{1'b1}};
    hw_mask = 80'd0;
    xc_req = 1'b0;
    xc_opcode = 7'd0;
    xc_supervisor = 1'b0;
    repeat (2) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;
    @(negedge clk);

    // E70 with the mask bit: hardware service, no guest vector.
    hw_mask = (80'd1 << E70);
    xc_opcode = E70[6:0];
    xc_supervisor = 1'b0;
    xc_req = 1'b1;
    #1 expect_route(1'b0, 9'd0, 1'b1, "native-E70-masked");

    // E70 without the mask: the documented 0o570 guest vector.
    hw_mask = 80'd0;
    #1 expect_route(1'b1, 9'o570, 1'b0, "native-E70-unmasked");

    // E64 print with its bit is hardware in native profile.
    hw_mask = (80'd1 << E64);
    xc_opcode = E64[6:0];
    #1 expect_route(1'b0, 9'd0, 1'b1, "native-E64-masked");

    // A *63 supervisor boundary always vectors, even if its bit is set.
    hw_mask = (80'd1 << E63);
    xc_opcode = E63[6:0];
    xc_supervisor = 1'b1;
    #1 expect_route(1'b1, 9'h140 + E63[8:0], 1'b0, "native-E63-boundary");

    xc_req = 1'b0;
    #1;
    if (errors == 0)
      $display("TB_NATIVE_E70 PASS");
    else
      $display("TB_NATIVE_E70 FAIL errors=%0d", errors);
    $finish;
  end
endmodule
"""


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
        iverilog = directory / ("iverilog.exe" if os.name == "nt"
                                else "iverilog")
        vvp = directory / ("vvp.exe" if os.name == "nt" else "vvp")
        if iverilog.is_file() and vvp.is_file():
            return iverilog, vvp
    return None


class NativeE70SourceTests(unittest.TestCase):
    def test_supervisor_has_hardware_device_mask(self):
        text = SUPERVISOR.read_text(encoding="utf-8")
        self.assertIn("hardware_service_mask_i", text)
        self.assertIn("hardware_service_present", text)

    def test_monsys_top_and_tb_expose_native_mask(self):
        top = MONSYS_TOP.read_text(encoding="utf-8")
        tb = MONSYS_TB.read_text(encoding="utf-8")
        self.assertIn("native_hw_service_mask_i", top)
        self.assertIn(".hardware_service_mask_i(native_hw_service_mask_i)", top)
        self.assertIn("PROFILE_HOSTED", tb)
        self.assertIn("HW_MASK", tb)


class NativeE70IcarusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = find_iverilog()
        cls.tmp = Path(tempfile.mkdtemp(prefix="besm6_native_e70_"))
        cls.out = cls.tmp / "e70.vvp"
        cls.log = "no simulator"
        cls.rc = None
        if cls.sim is not None:
            tb = cls.tmp / "tb_native_e70.sv"
            tb.write_text(TB, encoding="utf-8")
            cls.rc = subprocess.run(
                [str(cls.sim[0]), "-g2012", "-s", "tb_native_e70",
                 "-I", str(RTL), "-o", str(cls.out),
                 str(RTL / "besm6_pkg.sv"), str(SUPERVISOR), str(tb)],
                cwd=ROOT, capture_output=True, text=True, timeout=180)
            cls.log = cls.rc.stdout + cls.rc.stderr

    def test_elaboration(self):
        if self.sim is None:
            self.skipTest("iverilog not found")
        self.assertEqual(self.rc.returncode, 0, self.log)

    def test_routes(self):
        if self.sim is None:
            self.skipTest("iverilog not found")
        self.assertEqual(self.rc.returncode, 0, self.log)
        run = subprocess.run([str(self.sim[1]), str(self.out)],
                             cwd=ROOT, capture_output=True, text=True,
                             timeout=60)
        out = run.stdout + run.stderr
        self.assertIn("TB_NATIVE_E70 PASS", out)
        self.assertIn("E70_OK native-E70-masked", out)
        self.assertIn("E70_OK native-E70-unmasked", out)
        self.assertIn("E70_OK native-E64-masked", out)


if __name__ == "__main__":
    unittest.main()
