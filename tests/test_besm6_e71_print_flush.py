"""Directed checks for the E71 -> *64 deferred-print flush handshake.

C# HostedTerminalService.E71 calls ``_finishPrint()`` before writing terminal
bytes.  With deferred *64 printing the pending E64 line must therefore be
emitted before the first E71 byte, not at machine stop.  These tests exercise
the real wrapper-level handshake (besm6_media -> besm6_print) and prove:

* ordering: the pending *64 line precedes the E71 text;
* no flush for E71 flags 0 (no-op) and flags 1 (unsupported puncher);
* no deadlock when the print service is idle (empty line buffer);
* the machine-stop deferred finish still works and does not duplicate output.

The testbench is generated in a temporary directory so the repository keeps a
single source of truth for the RTL wiring.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

from tests.test_besm6_service_fabric import find_iverilog


ROOT = Path(__file__).resolve().parents[1]
from tests.rtl_paths import RtlRoot
RTL = RtlRoot(ROOT / "sv" / "rtl")


E71_FLUSH_TB = r"""
`timescale 1ns/1ps
module tb_e71_flush;
  logic clk = 0, rst = 1, req = 0, finish_now = 0;
  logic [6:0] opcode = 0;
  logic [14:0] ea = 0, m14 = 0;
  logic done, trap, unsup, finished, mem_req, mem_write, char_we;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata;
  logic [7:0] char_data;
  logic [47:0] mem [0:32767];
  logic [7:0] chars [0:63];
  integer n = 0;
  integer guard = 0;
  integer phase_errors = 0;
  integer hit_done = 0, hit_trap = 0, hit_unsup = 0;

  always #5 clk = ~clk;

  always @(posedge clk)
    if (!rst && char_we) begin
      if (n < 64) chars[n] = char_data;
      n = n + 1;
    end

  besm6_xc_wrapper dut (
    .clk(clk), .rst(rst), .clear_i(1'b0), .req_i(req),
    .opcode_i(opcode), .ea_i(ea), .m14_i(m14), .a_i(48'd0),
    .r_i(6'd0), .m_flat_i(225'd0),
    .done_o(done), .trap_o(trap), .unsupported_o(unsup),
    .char_o(char_data), .char_we_o(char_we),
    .print_deferred_i(1'b1), .print_finish_now_i(finish_now),
    .print_finished_o(finished),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata),
    .mem_rdata_i(mem[mem_addr]), .mem_ready_i(mem_req),
    .media_config_we_i(1'b0), .media_unit_i(6'd24),
    .media_tape_id_i(48'd0), .media_present_i(1'b0),
    .media_writable_i(1'b0)
  );

  task automatic do_reset;
    begin
      rst = 1;
      req = 0;
      finish_now = 0;
      opcode = 0;
      ea = 0;
      m14 = 0;
      n = 0;
      repeat (4) @(negedge clk);
      rst = 0;
      repeat (2) @(negedge clk);
    end
  endtask

  // Issue one extracode and wait for done, trap or unsupported.
  task automatic run_op(input [6:0] op, input [14:0] ea_v, input [14:0] m14_v);
    begin
      @(negedge clk);
      opcode = op;
      ea = ea_v;
      m14 = m14_v;
      req = 1;
      guard = 0;
      hit_done = 0;
      hit_trap = 0;
      hit_unsup = 0;
      while (!done && !trap && !unsup && guard < 20000) begin
        @(negedge clk);
        guard = guard + 1;
      end
      if (done) hit_done = 1;
      if (trap) hit_trap = 1;
      if (unsup) hit_unsup = 1;
      if (!done && !trap && !unsup) begin
        $display("FAIL timeout op=%0o ea=%0o", op, ea_v);
        phase_errors = phase_errors + 1;
      end
      @(negedge clk);
      req = 0;
      repeat (2) @(negedge clk);
    end
  endtask

  task automatic pulse_finish;
    begin
      finish_now = 1;
      @(negedge clk);
      finish_now = 0;
      guard = 0;
      while (!finished && guard < 20000) begin
        @(negedge clk);
        guard = guard + 1;
      end
      if (!finished) begin
        $display("FAIL print finish timeout");
        phase_errors = phase_errors + 1;
      end
      repeat (2) @(negedge clk);
    end
  endtask

  task automatic expect_chars(input integer count,
                              input [7:0] c0, input [7:0] c1,
                              input [7:0] c2, input [7:0] c3,
                              input [7:0] c4, input [7:0] c5);
    begin
      if (n != count) begin
        $display("FAIL char count got=%0d want=%0d", n, count);
        phase_errors = phase_errors + 1;
      end
      if (count > 0 && chars[0] != c0) begin
        $display("FAIL char0 got=%02h want=%02h", chars[0], c0);
        phase_errors = phase_errors + 1;
      end
      if (count > 1 && chars[1] != c1) begin
        $display("FAIL char1 got=%02h want=%02h", chars[1], c1);
        phase_errors = phase_errors + 1;
      end
      if (count > 2 && chars[2] != c2) begin
        $display("FAIL char2 got=%02h want=%02h", chars[2], c2);
        phase_errors = phase_errors + 1;
      end
      if (count > 3 && chars[3] != c3) begin
        $display("FAIL char3 got=%02h want=%02h", chars[3], c3);
        phase_errors = phase_errors + 1;
      end
      if (count > 4 && chars[4] != c4) begin
        $display("FAIL char4 got=%02h want=%02h", chars[4], c4);
        phase_errors = phase_errors + 1;
      end
      if (count > 5 && chars[5] != c5) begin
        $display("FAIL char5 got=%02h want=%02h", chars[5], c5);
        phase_errors = phase_errors + 1;
      end
    end
  endtask

  // Memory image:
  //   *64 pointer at 10, info at 11, data "-B" + END_INFO at 13.
  //   *71 terminal control at 40, text "HI" + NUL at 50.
  task automatic init_mem;
    begin
      for (integer i = 0; i < 32768; i = i + 1)
        mem[i] = 48'd0;
      mem[10] = (48'd13 << 24) | 48'd13;
      mem[11] = 48'h000000800000;
      mem[13] = 48'h2D427A000000;
      // flags=4 (terminal output), start_reg=0, start=50, end_reg=0, end=0
      mem[40] = (48'd4 << 39) | (48'd50 << 24);
      // flags=0 (no-op), start=50
      mem[41] = (48'd50 << 24);
      // flags=1 (puncher, unsupported), start=50
      mem[42] = (48'd1 << 39) | (48'd50 << 24);
      mem[50] = 48'h484900000000;
    end
  endtask

  initial begin
    init_mem();
    // ---- Phase 1: pending *64 line must precede E71 terminal text --------
    do_reset();
    run_op(7'd52, 15'd10, 15'd10);
    if (!hit_done || hit_trap || hit_unsup) begin
      $display("FAIL deferred *64 setup done=%0d trap=%0d unsup=%0d",
               done, trap, unsup);
      phase_errors = phase_errors + 1;
    end
    if (n != 0) begin
      $display("FAIL deferred *64 emitted %0d chars early", n);
      phase_errors = phase_errors + 1;
    end
    run_op(7'd57, 15'd40, 15'd0);
    if (!hit_done || hit_trap || hit_unsup) begin
      $display("FAIL E71 terminal done=%0d trap=%0d unsup=%0d",
               done, trap, unsup);
      phase_errors = phase_errors + 1;
    end
    // "-B" + 0xFE from the flushed *64 line, then "HI" + LF from E71.
    expect_chars(6, 8'h2D, 8'h42, 8'hFE, 8'h48, 8'h49, 8'h0A);
    // C# E64Finish leaves one separator owed.  A *64 record after the E71
    // must therefore start after one blank line: FE C D FE on top of the six
    // bytes above.  This also proves the already flushed line is not repeated.
    mem[13] = 48'h43447A000000;
    run_op(7'd52, 15'd10, 15'd10);
    pulse_finish();
    if (n != 10 || chars[6] != 8'hFE || chars[7] != 8'h43 ||
        chars[8] != 8'h44 || chars[9] != 8'hFE) begin
      $display("FAIL resume separator n=%0d tail=%02h %02h %02h %02h",
               n, chars[6], chars[7], chars[8], chars[9]);
      phase_errors = phase_errors + 1;
    end
    $display("E71_FLUSH_ORDER n=%0d", n);

    // ---- Phase 2: flags 0 is a no-op and must not flush ------------------
    do_reset();
    mem[13] = 48'h2D427A000000;
    run_op(7'd52, 15'd10, 15'd10);
    run_op(7'd57, 15'd41, 15'd0);
    if (!hit_done || hit_trap || hit_unsup) begin
      $display("FAIL E71 flags0 done=%0d trap=%0d unsup=%0d",
               done, trap, unsup);
      phase_errors = phase_errors + 1;
    end
    if (n != 0) begin
      $display("FAIL E71 flags0 flushed %0d chars", n);
      phase_errors = phase_errors + 1;
    end
    pulse_finish();
    expect_chars(3, 8'h2D, 8'h42, 8'hFE, 8'h00, 8'h00, 8'h00);
    $display("E71_FLAGS0_NO_FLUSH n=%0d", n);

    // ---- Phase 3: flags 1 puncher refusal must not flush ----------------
    do_reset();
    mem[13] = 48'h2D427A000000;
    run_op(7'd52, 15'd10, 15'd10);
    run_op(7'd57, 15'd42, 15'd0);
    if (!hit_trap || !hit_unsup) begin
      $display("FAIL E71 flags1 expected trap+unsup trap=%0d unsup=%0d",
               trap, unsup);
      phase_errors = phase_errors + 1;
    end
    if (n != 0) begin
      $display("FAIL E71 flags1 flushed %0d chars", n);
      phase_errors = phase_errors + 1;
    end
    pulse_finish();
    expect_chars(3, 8'h2D, 8'h42, 8'hFE, 8'h00, 8'h00, 8'h00);
    $display("E71_FLAGS1_NO_FLUSH n=%0d", n);

    // ---- Phase 4: idle print service must not deadlock ------------------
    do_reset();
    run_op(7'd57, 15'd40, 15'd0);
    if (!hit_done || hit_trap || hit_unsup) begin
      $display("FAIL idle E71 done=%0d trap=%0d unsup=%0d",
               done, trap, unsup);
      phase_errors = phase_errors + 1;
    end
    expect_chars(3, 8'h48, 8'h49, 8'h0A, 8'h00, 8'h00, 8'h00);
    $display("E71_IDLE_NO_DEADLOCK n=%0d", n);

    if (phase_errors != 0)
      $fatal(1, "E71_FLUSH_TB FAIL errors=%0d", phase_errors);
    $display("E71_FLUSH_TB PASS");
    $finish;
  end
endmodule
"""


class E71PrintFlushTests(unittest.TestCase):
    def test_e71_flushes_pending_deferred_print(self):
        sim = find_iverilog()
        if sim is None:
            self.skipTest("iverilog not found; set IVERILOG_BIN or install Icarus")
        iverilog, vvp = sim
        with tempfile.TemporaryDirectory(prefix="besm6_e71_flush_") as tmp:
            tmp = Path(tmp)
            tb_file = tmp / "tb_e71_flush.sv"
            tb_file.write_text(E71_FLUSH_TB, encoding="utf-8")
            out = tmp / "tb_e71_flush.vvp"
            sources = [RTL / "besm6_pkg.sv", RTL / "besm6_math.sv",
                       RTL / "besm6_print.sv", RTL / "besm6_media.sv",
                       RTL / "besm6_rtc.sv", RTL / "besm6_xc_wrapper.sv", tb_file]
            compiled = subprocess.run(
                [str(iverilog), "-g2012", "-s", "tb_e71_flush", "-I",
                 str(RTL), "-o", str(out), *map(str, sources)],
                cwd=ROOT, capture_output=True, text=True, timeout=180,
            )
            self.assertEqual(compiled.returncode, 0,
                             compiled.stdout + compiled.stderr)
            run = subprocess.run([str(vvp), str(out)], cwd=ROOT,
                                 capture_output=True, text=True, timeout=120)
        output = run.stdout + run.stderr
        self.assertEqual(run.returncode, 0, output)
        self.assertIn("E71_FLUSH_TB PASS", output)
        self.assertIn("E71_FLUSH_ORDER n=10", output)
        self.assertIn("E71_FLAGS0_NO_FLUSH n=3", output)
        self.assertIn("E71_FLAGS1_NO_FLUSH n=3", output)
        self.assertIn("E71_IDLE_NO_DEADLOCK n=3", output)
        self.assertNotIn("FAIL", output)


if __name__ == "__main__":
    unittest.main()
