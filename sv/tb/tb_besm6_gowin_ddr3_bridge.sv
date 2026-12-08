// Directed testbench for the Gowin DDR3 48-bit-word adapter.
//
// Compile with -DBESM6_GOWIN_DDR3 and include besm6_gowin_ddr3_word_bridge.sv
// plus besm6_ddr3_app_model.sv.  The model is simulation-only; this TB does
// not require the encrypted Gowin IP.
//
// Coverage:
//   * init_calib_complete gate: a request held from reset does not complete
//     until calibration is reported;
//   * word write/read across the four-word beat boundary (words 3/4);
//   * beat-cache hit (one-cycle ready) and miss (longer ready);
//   * byte mask: writing one word preserves its three neighbours and leaves
//     the two padding bytes in the 8-byte slot untouched;
//   * cache update on a write hit (a following hit read sees the new word);
//   * 17-bit addresses including 65535/65536 and 131070/131071;
//   * command/data backpressure (model deasserts ready pseudo-randomly);
//   * out-of-range guard on a 64K-word instance (17-bit port, error_o, no
//     aliasing to word 0);
//   * one-cycle ready pulse (no duplicate completion while req is released).
`timescale 1ns/1ps
`ifndef TB_BESM6_GOWIN_DDR3_BRIDGE_SV
`define TB_BESM6_GOWIN_DDR3_BRIDGE_SV

module tb_besm6_gowin_ddr3_bridge;
  localparam int WORDS  = 131072;
  localparam int ADDR_W = 17;
  localparam int MAX_WAIT = 8000;

  logic clk = 1'b0;
  always #5 clk = ~clk;   // 100 MHz app clock

  logic rst = 1'b1;

  logic              req   = 1'b0;
  logic              wr    = 1'b0;
  logic [ADDR_W-1:0] addr  = '0;
  logic [47:0]       wdata = 48'd0;
  logic              ready;
  logic [47:0]       rdata;
  logic              error;

  // DDR3 device pins are inactive in the behavioral model.
  wire  [14:0] ddr3_a;
  wire  [2:0]  ddr3_ba;
  wire         ddr3_cas_n;
  wire         ddr3_cke;
  wire         ddr3_ck_p;
  wire         ddr3_ck_n;
  wire         ddr3_cs_n;
  wire         ddr3_ras_n;
  wire         ddr3_reset_n;
  wire         ddr3_we_n;
  wire         ddr3_odt;
  wire  [31:0] ddr3_dq;
  wire  [3:0]  ddr3_dqs_p;
  wire  [3:0]  ddr3_dqs_n;
  wire  [3:0]  ddr3_dm;

  besm6_gowin_ddr3_word_bridge #(
    .WORDS(WORDS),
    .ADDR_W(ADDR_W),
    .MODEL_BEATS(32768),
    .MODEL_INIT_CYCLES(64),
    .MODEL_READ_LATENCY(12),
    .MODEL_BP(1)
  ) dut (
    .clk(clk), .rst(rst),
    .req_i(req), .write_i(wr), .addr_i(addr), .wdata_i(wdata),
    .ready_o(ready), .rdata_o(rdata), .error_o(error),
    .ddr3_a(ddr3_a), .ddr3_ba(ddr3_ba), .ddr3_cas_n(ddr3_cas_n),
    .ddr3_cke(ddr3_cke), .ddr3_ck_p(ddr3_ck_p), .ddr3_ck_n(ddr3_ck_n),
    .ddr3_cs_n(ddr3_cs_n), .ddr3_ras_n(ddr3_ras_n),
    .ddr3_reset_n(ddr3_reset_n), .ddr3_we_n(ddr3_we_n),
    .ddr3_odt(ddr3_odt), .ddr3_dq(ddr3_dq),
    .ddr3_dqs_p(ddr3_dqs_p), .ddr3_dqs_n(ddr3_dqs_n), .ddr3_dm(ddr3_dm)
  );

  // 64K-word guard instance with the same 17-bit port.
  logic              greq   = 1'b0;
  logic              gwr    = 1'b0;
  logic [ADDR_W-1:0] gaddr  = '0;
  logic [47:0]       gwdata = 48'd0;
  logic              gready;
  logic [47:0]       grdata;
  logic              gerror;

  wire  [14:0] g_ddr3_a;
  wire  [2:0]  g_ddr3_ba;
  wire         g_ddr3_cas_n;
  wire         g_ddr3_cke;
  wire         g_ddr3_ck_p;
  wire         g_ddr3_ck_n;
  wire         g_ddr3_cs_n;
  wire         g_ddr3_ras_n;
  wire         g_ddr3_reset_n;
  wire         g_ddr3_we_n;
  wire         g_ddr3_odt;
  wire  [31:0] g_ddr3_dq;
  wire  [3:0]  g_ddr3_dqs_p;
  wire  [3:0]  g_ddr3_dqs_n;
  wire  [3:0]  g_ddr3_dm;

  besm6_gowin_ddr3_word_bridge #(
    .WORDS(65536),
    .ADDR_W(ADDR_W),
    .MODEL_BEATS(16384),
    .MODEL_INIT_CYCLES(16),
    .MODEL_READ_LATENCY(6),
    .MODEL_BP(1)
  ) dut_guard (
    .clk(clk), .rst(rst),
    .req_i(greq), .write_i(gwr), .addr_i(gaddr), .wdata_i(gwdata),
    .ready_o(gready), .rdata_o(grdata), .error_o(gerror),
    .ddr3_a(g_ddr3_a), .ddr3_ba(g_ddr3_ba), .ddr3_cas_n(g_ddr3_cas_n),
    .ddr3_cke(g_ddr3_cke), .ddr3_ck_p(g_ddr3_ck_p), .ddr3_ck_n(g_ddr3_ck_n),
    .ddr3_cs_n(g_ddr3_cs_n), .ddr3_ras_n(g_ddr3_ras_n),
    .ddr3_reset_n(g_ddr3_reset_n), .ddr3_we_n(g_ddr3_we_n),
    .ddr3_odt(g_ddr3_odt), .ddr3_dq(g_ddr3_dq),
    .ddr3_dqs_p(g_ddr3_dqs_p), .ddr3_dqs_n(g_ddr3_dqs_n), .ddr3_dm(g_ddr3_dm)
  );

  integer failures = 0;
  int     cmd_stalls = 0;
  int     data_stalls = 0;
  int     read_misses = 0;
  int     read_hits = 0;
  int     min_miss = 1_000_000;
  int     max_hit = 0;

  // Backpressure observation: the model deasserts ready for some cycles.
  always @(posedge clk) begin
    if (dut.u_model.init_calib_complete) begin
      if (dut.app_cmd_en && !dut.app_cmd_ready)
        cmd_stalls = cmd_stalls + 1;
      if (dut.app_wr_data_en && !dut.app_wr_data_rdy)
        data_stalls = data_stalls + 1;
    end
  end

  task automatic chk(input logic cond, input string what);
    begin
      if (!cond) begin
        $display("DDR3 TB FAIL: %s", what);
        failures = failures + 1;
      end
    end
  endtask

  task automatic do_access(
      input  logic              is_write,
      input  logic [ADDR_W-1:0] a,
      input  logic [47:0]       d,
      output logic [47:0]       q,
      output logic              err,
      output int                cycles
  );
    int guard;
    begin
      @(negedge clk);
      req = 1'b1; wr = is_write; addr = a; wdata = d;
      cycles = 0;
      guard  = 0;
      while (!ready && guard < MAX_WAIT) begin
        @(negedge clk);
        cycles = cycles + 1;
        guard  = guard + 1;
      end
      if (guard >= MAX_WAIT) begin
        q = 48'hX; err = 1'b1;
        $display("DDR3 TB FAIL: timeout a=%h wr=%b", a, is_write);
        failures = failures + 1;
      end else begin
        q = rdata;
        err = error;
      end
      req = 1'b0; wr = 1'b0;
      @(posedge clk);
      @(negedge clk);
      chk(!ready, "ready low after completion");
    end
  endtask

  task automatic do_write(input logic [ADDR_W-1:0] a, input logic [47:0] d);
    logic [47:0] q;
    logic        err;
    int          cycles;
    begin
      do_access(1'b1, a, d, q, err, cycles);
      chk(!err, $sformatf("write a=%h error", a));
      chk(cycles >= 1, "write took at least one cycle");
    end
  endtask

  task automatic do_read(
      input  logic [ADDR_W-1:0] a,
      input  logic [47:0]       exp,
      input  string             what
  );
    logic [47:0] q;
    logic        err;
    int          cycles;
    begin
      do_access(1'b0, a, 48'd0, q, err, cycles);
      chk(!err, $sformatf("%s: no error", what));
      chk(q === exp, $sformatf("%s: a=%h got=%012h want=%012h",
                               what, a, q, exp));
      if (cycles == 1) begin
        read_hits = read_hits + 1;
        if (cycles > max_hit) max_hit = cycles;
      end else begin
        read_misses = read_misses + 1;
        if (cycles < min_miss) min_miss = cycles;
      end
    end
  endtask

  // Same handshake for the 64K guard instance.
  task automatic g_access(
      input  logic              is_write,
      input  logic [ADDR_W-1:0] a,
      input  logic [47:0]       d,
      output logic [47:0]       q,
      output logic              err,
      output int                cycles
  );
    int guard;
    begin
      @(negedge clk);
      greq = 1'b1; gwr = is_write; gaddr = a; gwdata = d;
      cycles = 0;
      guard  = 0;
      while (!gready && guard < MAX_WAIT) begin
        @(negedge clk);
        cycles = cycles + 1;
        guard  = guard + 1;
      end
      if (guard >= MAX_WAIT) begin
        q = 48'hX; err = 1'b1;
        $display("DDR3 TB FAIL: guard timeout a=%h wr=%b", a, is_write);
        failures = failures + 1;
      end else begin
        q = grdata;
        err = gerror;
      end
      greq = 1'b0; gwr = 1'b0;
      @(posedge clk);
      @(negedge clk);
      chk(!gready, "guard ready low after completion");
    end
  endtask

  task automatic g_write(input logic [ADDR_W-1:0] a, input logic [47:0] d);
    logic [47:0] q;
    logic        err;
    int          cycles;
    begin
      g_access(1'b1, a, d, q, err, cycles);
      chk(!err, $sformatf("guard write a=%h error", a));
    end
  endtask

  task automatic g_read(
      input  logic [ADDR_W-1:0] a,
      input  logic [47:0]       exp,
      input  logic              exp_err,
      input  string             what
  );
    logic [47:0] q;
    logic        err;
    int          cycles;
    begin
      g_access(1'b0, a, 48'd0, q, err, cycles);
      chk(err === exp_err, $sformatf("%s: error=%b want=%b", what, err, exp_err));
      if (!exp_err)
        chk(q === exp, $sformatf("%s: a=%h got=%012h want=%012h",
                                 what, a, q, exp));
      else
        chk(q === 48'd0, $sformatf("%s: out-of-range rdata is zero", what));
    end
  endtask

  integer s;
  logic [47:0] q;
  logic        err;
  int          cycles;

  initial begin
    $display("DDR3 TB: adapter + app-interface model");
    req = 0; wr = 0; addr = 0; wdata = 0;
    greq = 0; gwr = 0; gaddr = 0; gwdata = 0;

    rst = 1'b1;
    repeat (4) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    // ---- init gate: hold a read from reset --------------------------------
    req = 1'b1; wr = 1'b0; addr = 17'd0;
    for (s = 0; s < 8; s = s + 1) begin
      @(negedge clk);
      chk(!dut.u_model.init_calib_complete,
          "calibration still low during first cycles");
      chk(!ready, "no completion before init_calib_complete");
    end
    cycles = 8;
    while (!ready && cycles < MAX_WAIT) begin
      @(negedge clk);
      cycles = cycles + 1;
    end
    chk(cycles < MAX_WAIT, "init-gated read completed");
    chk(ready, "ready after calibration");
    chk(rdata === 48'd0, "fresh word reads zero");
    chk(!error, "init-gated read has no error");
    req = 1'b0;
    @(posedge clk);
    @(negedge clk);

    // ---- writes/reads across a four-word beat boundary --------------------
    do_write(17'd0, 48'hA000_0000_0001);
    do_write(17'd1, 48'hA000_0000_0002);
    do_write(17'd3, 48'hA000_0000_0004);
    do_write(17'd4, 48'hA000_0000_0005);
    do_write(17'd7, 48'hA000_0000_0008);

    do_read(17'd0, 48'hA000_0000_0001, "word 0");
    do_read(17'd1, 48'hA000_0000_0002, "word 1 (same beat, cache hit)");
    do_read(17'd2, 48'd0,              "word 2 untouched");
    do_read(17'd3, 48'hA000_0000_0004, "word 3 (last slot of beat 0)");
    do_read(17'd4, 48'hA000_0000_0005, "word 4 (first slot of beat 1)");
    do_read(17'd5, 48'd0,              "word 5 untouched");
    do_read(17'd6, 48'd0,              "word 6 untouched");
    do_read(17'd7, 48'hA000_0000_0008, "word 7");
    chk(read_hits > 0, "at least one cache-hit read");
    chk(read_misses > 0, "at least one cache-miss read");

    // ---- 17-bit boundaries ------------------------------------------------
    do_write(17'd65535,  48'hB000_0000_0001);
    do_write(17'd65536,  48'hB000_0000_0002);
    do_write(17'd131070, 48'hB000_0000_0003);
    do_write(17'd131071, 48'hB000_0000_0004);
    do_read(17'd65535,  48'hB000_0000_0001, "word 65535");
    do_read(17'd65536,  48'hB000_0000_0002, "word 65536");
    do_read(17'd131070, 48'hB000_0000_0003, "word 131070");
    do_read(17'd131071, 48'hB000_0000_0004, "word 131071 (17-bit top)");

    // ---- byte mask and neighbour preservation -----------------------------
    // Preload beat 2000 (words 8000..8003) with a distinct data word in each
    // slot and 0xA5A5 in every padding byte.  A single-word write must change
    // only that slot's six data bytes.
    @(negedge clk);
    for (s = 0; s < 4; s = s + 1)
      dut.u_model.mem[2000][s*64 +: 64] = {16'hA5A5, 48'h5555_0000_0000 + s};
    @(posedge clk);

    do_write(17'd8001, 48'hDEAD_BEEF_0001);

    chk(dut.u_model.mem[2000][63:0] === {16'hA5A5, 48'h5555_0000_0000},
        "mask: slot 0 preserved");
    chk(dut.u_model.mem[2000][111:64] === 48'hDEAD_BEEF_0001,
        "mask: slot 1 data written");
    chk(dut.u_model.mem[2000][127:112] === 16'hA5A5,
        "mask: slot 1 padding untouched");
    chk(dut.u_model.mem[2000][191:128] === {16'hA5A5, 48'h5555_0000_0002},
        "mask: slot 2 preserved");
    chk(dut.u_model.mem[2000][255:192] === {16'hA5A5, 48'h5555_0000_0003},
        "mask: slot 3 preserved");

    do_read(17'd8000, 48'h5555_0000_0000, "mask read slot 0");
    do_read(17'd8001, 48'hDEAD_BEEF_0001, "mask read slot 1");
    do_read(17'd8002, 48'h5555_0000_0002, "mask read slot 2");

    // ---- write hit updates the beat cache ---------------------------------
    // The read of 8001 above filled beat 2000.  A write to 8002 is a cache
    // hit; the immediately following read of 8002 must see the new value
    // (it will be a one-cycle cache hit, not a stale DDR3 fetch).
    do_write(17'd8002, 48'hCAFE_F00D_0002);
    do_read(17'd8000, 48'h5555_0000_0000, "cache update: neighbour intact");
    do_read(17'd8002, 48'hCAFE_F00D_0002,   "cache update: new value");
    do_read(17'd8003, 48'h5555_0000_0003,   "cache update: slot 3 intact");

    // ---- 64K guard: out-of-range error, no aliasing -----------------------
    for (s = 0; s < 200 && !dut_guard.u_model.init_calib_complete; s = s + 1)
      @(negedge clk);
    chk(dut_guard.u_model.init_calib_complete, "guard calibration completed");
    repeat (2) @(negedge clk);

    g_write(17'h00000, 48'hAAAAAAAAAAAA);
    g_read(17'h00000, 48'hAAAAAAAAAAAA, 1'b0, "guard low word");
    g_read(17'h10000, 48'd0, 1'b1, "guard read 0x10000 errors");
    g_read(17'h1FFFF, 48'd0, 1'b1, "guard read 0x1FFFF errors");

    g_access(1'b1, 17'h1FFFF, 48'hBBBBBBBBBBBB, q, err, cycles);
    chk(err, "guard OOB write errors");
    g_read(17'h00000, 48'hAAAAAAAAAAAA, 1'b0,
           "guard OOB write did not alias to 0");

    // ---- summary ----------------------------------------------------------
    chk(cmd_stalls > 0, "command backpressure was exercised");
    chk(data_stalls > 0, "write-data backpressure was exercised");
    chk(read_hits > 0 && read_misses > 0, "both hit and miss reads observed");

    $display("DDR3 TB: cmd_stalls=%0d data_stalls=%0d read_hits=%0d read_misses=%0d min_miss=%0d max_hit=%0d",
             cmd_stalls, data_stalls, read_hits, read_misses, min_miss, max_hit);

    if (failures == 0)
      $display("TB_BESM6_GOWIN_DDR3_BRIDGE PASS");
    else
      $display("TB_BESM6_GOWIN_DDR3_BRIDGE FAIL (%0d)", failures);
    $fflush();
    $finish;
  end

  initial begin
    #5_000_000;
    $display("TB_BESM6_GOWIN_DDR3_BRIDGE FAIL: timeout");
    $fflush();
    $finish;
  end
endmodule

`endif  // TB_BESM6_GOWIN_DDR3_BRIDGE_SV
