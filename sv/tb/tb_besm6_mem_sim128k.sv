// Directed testbench for besm6_mem_sim128k -- the simulation-only 128K x 48
// word backend for the OS Dubna MEM_PROFILE=2 image.
//
// Covers:
//   * write/read at 0, 65535, 65536 and 131071 (the 64K boundary and the top
//     of the 17-bit space) with distinct patterns;
//   * no aliasing across the 64K boundary or at the top of memory;
//   * exact one-cycle read/write latency (ready_o high in the cycle after the
//     request, rdata_o registered with it);
//   * active-high byte enables (be[0] = wdata[7:0]) and lane preservation;
//   * $readmemh preload at 0, 65532 and 131056 via the module's
//     preload_from_file task (the module also auto-preloads +SIM128K_INIT);
//   * out-of-range requests on a smaller WORDS instance: error_o, rdata 0,
//     and no write/read aliasing to address 0;
//   * full-array $writememh dump at $finish, driven by +SIM128K_DUMP.
//
// The Python test (tests/test_besm6_mem_sim128k.py) generates the hex image,
// passes the plusargs and cross-checks the dump file.
`timescale 1ns/1ps
`ifndef TB_BESM6_MEM_SIM128K_SV
`define TB_BESM6_MEM_SIM128K_SV

module tb_besm6_mem_sim128k;
  localparam int WORDS         = 131072;
  localparam int ADDR_W        = 17;
  localparam int PRELOAD_WORDS = 16;
  localparam int PRE_BASE_LO   = 0;
  localparam int PRE_BASE_MID  = 65532;   // covers 65535 and 65536
  localparam int PRE_BASE_HI   = 131056;  // covers 131071

  logic clk = 1'b0;
  always #5 clk = ~clk;
  logic rst = 1'b1;

  // Main 128K instance.
  logic                 req   = 1'b0;
  logic                 wr    = 1'b0;
  logic [ADDR_W-1:0]    addr  = '0;
  logic [47:0]          wdata = 48'd0;
  logic [5:0]           be    = 6'h3F;
  logic                 ready;
  logic [47:0]          rdata;
  logic                 error;

  besm6_mem_sim128k #(
    .WORDS      (WORDS),
    .ADDR_W     (ADDR_W),
    .INIT_BASE  (PRE_BASE_LO),
    .INIT_WORDS (PRELOAD_WORDS)
  ) dut (
    .clk     (clk),
    .rst     (rst),
    .req_i   (req),
    .write_i (wr),
    .addr_i  (addr),
    .wdata_i (wdata),
    .be_i    (be),
    .ready_o (ready),
    .rdata_o (rdata),
    .error_o (error)
  );

  // Guard instance: half the address space, full 17-bit port.  Requests at or
  // above 65536 must complete with error_o and must not alias onto low words.
  logic              sreq   = 1'b0;
  logic              swr    = 1'b0;
  logic [ADDR_W-1:0] saddr  = '0;
  logic [47:0]       swdata = 48'd0;
  logic [5:0]        sbe    = 6'h3F;
  logic              sready;
  logic [47:0]       srdata;
  logic              serror;

  besm6_mem_sim128k #(
    .WORDS          (65536),
    .ADDR_W         (ADDR_W),
    .INIT_WORDS     (0),
    .DUMP_ON_FINISH (1'b0)
  ) u_small (
    .clk     (clk),
    .rst     (rst),
    .req_i   (sreq),
    .write_i (swr),
    .addr_i  (saddr),
    .wdata_i (swdata),
    .be_i    (sbe),
    .ready_o (sready),
    .rdata_o (srdata),
    .error_o (serror)
  );

  integer failures = 0;
  string  preload_path;
  bit     have_preload = 1'b0;

  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("MEM128 FAIL: %s", what);
        failures = failures + 1;
      end
    end
  endtask

  // Expected image word k: 0x012345678900 + k, 48 bits.
  function automatic logic [47:0] image_word(input int k);
    image_word = 48'h012345678900 + k;
  endfunction

  task automatic do_write(input logic [ADDR_W-1:0] a, input logic [47:0] d,
                          input logic [5:0] mask);
    begin
      @(negedge clk);
      req = 1'b1; wr = 1'b1; addr = a; wdata = d; be = mask;
      #1;
      chk(!ready, "write: ready low in request cycle");
      @(negedge clk);
      chk(ready, "write: ready high one cycle later");
      chk(!error, "write: no error in range");
      req = 1'b0; wr = 1'b0;
      @(posedge clk);
    end
  endtask

  task automatic do_read(input logic [ADDR_W-1:0] a, input logic [47:0] exp,
                         input string what);
    begin
      @(negedge clk);
      req = 1'b1; wr = 1'b0; addr = a; be = 6'h3F;
      #1;
      chk(!ready, "read: ready low in request cycle");
      @(negedge clk);
      chk(ready, "read: ready high one cycle later");
      chk(!error, "read: no error in range");
      if (rdata !== exp) begin
        $display("MEM128 FAIL: %s addr=%0d got=%012h want=%012h",
                 what, a, rdata, exp);
        failures = failures + 1;
      end
      req = 1'b0;
      @(posedge clk);
    end
  endtask

  // --- the same handshake on the range-guard instance ---------------------
  task automatic s_write(input logic [ADDR_W-1:0] a, input logic [47:0] d);
    begin
      @(negedge clk);
      sreq = 1'b1; swr = 1'b1; saddr = a; swdata = d; sbe = 6'h3F;
      @(negedge clk);
      chk(sready, "guard write: ready one cycle later");
      sreq = 1'b0; swr = 1'b0;
      @(posedge clk);
    end
  endtask

  task automatic s_read(input logic [ADDR_W-1:0] a, input logic [47:0] exp,
                        input logic exp_err, input string what);
    begin
      @(negedge clk);
      sreq = 1'b1; swr = 1'b0; saddr = a; sbe = 6'h3F;
      #1;
      chk(!sready, "guard read: ready low in request cycle");
      @(negedge clk);
      chk(sready, "guard read: ready one cycle later");
      chk(serror === exp_err, what);
      if (srdata !== exp) begin
        $display("MEM128 FAIL: %s addr=%0d got=%012h want=%012h",
                 what, a, srdata, exp);
        failures = failures + 1;
      end
      sreq = 1'b0;
      @(posedge clk);
    end
  endtask

  initial begin
    if ($value$plusargs("SIM128K_INIT=%s", preload_path))
      have_preload = 1'b1;

    repeat (4) @(posedge clk);
    rst = 1'b0;
    repeat (2) @(posedge clk);

    // ---- preload image at the runtime-loaded bases ----------------------
    if (have_preload) begin
      // The module already auto-loaded +SIM128K_INIT at INIT_BASE = 0.
      for (int k = 0; k < PRELOAD_WORDS; k = k + 1) begin
        chk(dut.mem[PRE_BASE_LO + k] === image_word(k),
            $sformatf("auto preload word %0d", k));
      end

      // Runtime loads exercise the task across the 64K and top boundaries.
      dut.preload_from_file(preload_path, PRE_BASE_MID, PRELOAD_WORDS);
      dut.preload_from_file(preload_path, PRE_BASE_HI, PRELOAD_WORDS);
      for (int k = 0; k < PRELOAD_WORDS; k = k + 1) begin
        chk(dut.mem[PRE_BASE_MID + k] === image_word(k),
            $sformatf("preload mid word %0d", k));
        chk(dut.mem[PRE_BASE_HI + k] === image_word(k),
            $sformatf("preload hi word %0d", k));
      end

      // Port reads of preloaded words around both edges of 64K.
      do_read(17'd0,     image_word(0),  "preload read 0");
      do_read(17'd65535, image_word(3),  "preload read 65535");
      do_read(17'd65536, image_word(4),  "preload read 65536");
      do_read(17'd131071, image_word(15), "preload read 131071");
    end else begin
      $display("MEM128 NOTE: no +SIM128K_INIT; preload checks skipped");
    end

    // ---- boundary writes with distinct patterns -------------------------
    do_write(17'd0,      48'h111111111111, 6'h3F);
    do_write(17'd65535,  48'h222222222222, 6'h3F);
    do_write(17'd65536,  48'h333333333333, 6'h3F);
    do_write(17'd131071, 48'h444444444444, 6'h3F);

    do_read(17'd0,      48'h111111111111, "read 0");
    do_read(17'd65535,  48'h222222222222, "read 65535");
    do_read(17'd65536,  48'h333333333333, "read 65536");
    do_read(17'd131071, 48'h444444444444, "read 131071");

    // Neighbouring words must not be disturbed by the boundary writes.
    if (have_preload) begin
      do_read(17'd1,     image_word(1),  "word 1 unchanged");
      do_read(17'd65534, image_word(2),  "word 65534 unchanged");
      do_read(17'd65537, image_word(5),  "word 65537 unchanged");
      do_read(17'd131070, image_word(14), "word 131070 unchanged");
    end

    // ---- byte enables (active high, be[0] = wdata[7:0]) ------------------
    do_write(17'h01234, 48'h112233445566, 6'h3F);
    do_write(17'h01234, 48'hFFFFFFFFFFAA, 6'b000001);
    do_read(17'h01234, 48'h1122334455AA, "byte enable lane 0");
    do_write(17'h01234, 48'h99FFFFFFFFFF, 6'b100000);
    do_read(17'h01234, 48'h9922334455AA, "byte enable lane 5");
    do_write(17'h01234, 48'h0000BBCC0000, 6'b000110);
    do_read(17'h01234, 48'h992233CC00AA, "byte enable lanes 1:2");

    // ---- out-of-range guard: 17-bit port, 64K array ----------------------
    s_write(17'h00000, 48'hAAAAAAAAAAAA);
    s_read(17'h00000, 48'hAAAAAAAAAAAA, 1'b0, "guard low word");
    s_read(17'h10000, 48'd0, 1'b1, "guard read 0x10000 errors");
    s_read(17'h1FFFF, 48'd0, 1'b1, "guard read 0x1FFFF errors");
    s_write(17'h1FFFF, 48'hBBBBBBBBBBBB);
    s_read(17'h00000, 48'hAAAAAAAAAAAA, 1'b0,
           "guard OOB write did not alias to 0");

    if (failures == 0)
      $display("TB_BESM6_MEM_SIM128K PASS");
    else
      $display("TB_BESM6_MEM_SIM128K FAIL (%0d)", failures);
    $fflush();
    $finish;
  end

  initial begin
    #2_000_000;
    $display("TB_BESM6_MEM_SIM128K FAIL: timeout");
    $fflush();
    $finish;
  end

endmodule

`endif  // TB_BESM6_MEM_SIM128K_SV
