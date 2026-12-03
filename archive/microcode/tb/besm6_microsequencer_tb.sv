// Self-checking Icarus testbench for archive/microcode/rtl/besm6_microsequencer.sv.
//
// Scenarios:
//   1. linear sequence                  (MOVE, ALU, HALT)
//   2. conditional branch taken         (PC skip)
//   3. conditional branch not taken
//   4. nested CALL/RET (depth 2)
//   5. WAIT until DONE                  (condition released by the TB)
//   6. WAIT timeout -> fault code 1
//
// The ROM is behavioral and combinational, matching the Phase 0 ROM port.
// Expected cycle counts are printed as "SCENARIO <name> cycles=<n>"; the
// Python test checks those exact values and the final PASS line.
`ifndef TB_BESM6_MICROSEQUENCER_SV
`define TB_BESM6_MICROSEQUENCER_SV

module besm6_microsequencer_tb;
  logic clk = 1'b0;
  always #5 clk = ~clk;

  logic        rst = 1'b1;
  logic        clear = 1'b0;
  logic        start = 1'b0;
  logic [11:0] entry = 12'd0;
  logic [15:0] wait_limit = 16'd64;
  logic        cond_zero = 1'b0;
  logic        cond_nzero = 1'b0;
  logic        cond_carry = 1'b0;
  logic        cond_busy = 1'b0;
  logic        cond_done = 1'b0;
  logic        cond_error = 1'b0;

  logic        busy, done, fault;
  logic [3:0]  fault_code;
  logic [11:0] rom_addr, pc;
  logic [63:0] rom_data;
  logic [3:0]  op;
  logic [2:0]  cond;
  logic [11:0] next;
  logic [3:0]  dst, src_a, src_b;
  logic [15:0] imm;
  logic [6:0]  service;
  logic [9:0]  flags;
  logic [63:0] insn;

  logic [63:0] rom [0:255];
  assign rom_data = rom[rom_addr];

  besm6_microsequencer dut (
    .clk(clk), .rst(rst), .clear_i(clear), .start_i(start),
    .entry_i(entry), .wait_limit_i(wait_limit),
    .cond_zero_i(cond_zero), .cond_nzero_i(cond_nzero),
    .cond_carry_i(cond_carry), .cond_busy_i(cond_busy),
    .cond_done_i(cond_done), .cond_error_i(cond_error),
    .busy_o(busy), .done_o(done), .fault_o(fault),
    .fault_code_o(fault_code),
    .rom_addr_o(rom_addr), .rom_data_i(rom_data),
    .op_o(op), .cond_o(cond), .next_o(next),
    .dst_o(dst), .src_a_o(src_a), .src_b_o(src_b),
    .imm_o(imm), .service_o(service), .flags_o(flags),
    .pc_o(pc), .insn_o(insn)
  );

  localparam logic [3:0] OP_NOP     = 4'd0;
  localparam logic [3:0] OP_MOVE    = 4'd1;
  localparam logic [3:0] OP_ALU     = 4'd2;
  localparam logic [3:0] OP_SERVICE = 4'd5;
  localparam logic [3:0] OP_WAIT    = 4'd6;
  localparam logic [3:0] OP_BRANCH  = 4'd7;
  localparam logic [3:0] OP_CALL    = 4'd8;
  localparam logic [3:0] OP_RET     = 4'd9;
  localparam logic [3:0] OP_HALT    = 4'd10;

  localparam logic [2:0] C_ALWAYS = 3'd0;
  localparam logic [2:0] C_ZERO   = 3'd1;
  localparam logic [2:0] C_NZERO  = 3'd2;
  localparam logic [2:0] C_ERROR  = 3'd6;

  function automatic logic [63:0] mk(
    input logic [3:0]  o,
    input logic [2:0]  c,
    input logic [11:0] n,
    input logic [3:0]  d,
    input logic [3:0]  a,
    input logic [3:0]  b,
    input logic [15:0] i,
    input logic [6:0]  s,
    input logic [9:0]  f
  );
    mk = {o, c, n, d, a, b, i, s, f};
  endfunction

  initial begin
    for (int j = 0; j < 256; j++) begin
      rom[j] = mk(OP_NOP, C_ALWAYS, j[11:0] + 12'd1,
                  4'd0, 4'd0, 4'd0, 16'd0, 7'd0, 10'd0);
    end

    // 0x000: linear sequence.
    rom[12'h000] = mk(OP_MOVE, C_ALWAYS, 12'h001, 4'd1, 4'd0, 4'd0,
                      16'd1, 7'd0, 10'd0);
    rom[12'h001] = mk(OP_ALU, C_ALWAYS, 12'h002, 4'd1, 4'd1, 4'd0,
                      16'd1, 7'd0, 10'd0);
    rom[12'h002] = mk(OP_HALT, C_ALWAYS, 12'h003, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);

    // 0x010: branch over two words when NZERO.
    rom[12'h010] = mk(OP_BRANCH, C_NZERO, 12'h013, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h011] = mk(OP_MOVE, C_ALWAYS, 12'h012, 4'd2, 4'd0, 4'd0,
                      16'h0BAD, 7'd0, 10'd0);
    rom[12'h012] = mk(OP_HALT, C_ALWAYS, 12'h013, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h013] = mk(OP_MOVE, C_ALWAYS, 12'h014, 4'd2, 4'd0, 4'd0,
                      16'h600D, 7'd0, 10'd0);
    rom[12'h014] = mk(OP_HALT, C_ALWAYS, 12'h015, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);

    // 0x020: two nested calls (depth 2).
    rom[12'h020] = mk(OP_CALL, C_ALWAYS, 12'h024, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h021] = mk(OP_MOVE, C_ALWAYS, 12'h022, 4'd3, 4'd0, 4'd0,
                      16'd3, 7'd0, 10'd0);
    rom[12'h022] = mk(OP_HALT, C_ALWAYS, 12'h023, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h024] = mk(OP_MOVE, C_ALWAYS, 12'h025, 4'd4, 4'd0, 4'd0,
                      16'd4, 7'd0, 10'd0);
    rom[12'h025] = mk(OP_CALL, C_ALWAYS, 12'h028, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h026] = mk(OP_RET, C_ALWAYS, 12'h027, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h027] = mk(OP_NOP, C_ALWAYS, 12'h028, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h028] = mk(OP_MOVE, C_ALWAYS, 12'h029, 4'd5, 4'd0, 4'd0,
                      16'd5, 7'd0, 10'd0);
    rom[12'h029] = mk(OP_RET, C_ALWAYS, 12'h02A, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);

    // 0x030: WAIT for DONE, then finish.
    rom[12'h030] = mk(OP_WAIT, 3'd5, 12'h031, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h031] = mk(OP_MOVE, C_ALWAYS, 12'h032, 4'd6, 4'd0, 4'd0,
                      16'd6, 7'd0, 10'd0);
    rom[12'h032] = mk(OP_HALT, C_ALWAYS, 12'h033, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);

    // 0x040: WAIT that must time out.
    rom[12'h040] = mk(OP_WAIT, 3'd5, 12'h041, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
    rom[12'h041] = mk(OP_HALT, C_ALWAYS, 12'h042, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);

    // 0x050: five recursive CALLs -> the fifth overflows the 4-deep stack.
    rom[12'h050] = mk(OP_CALL, C_ALWAYS, 12'h050, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);

    // 0x060: RET with an empty stack.
    rom[12'h060] = mk(OP_RET, C_ALWAYS, 12'h061, 4'd0, 4'd0, 4'd0,
                      16'd0, 7'd0, 10'd0);
  end

  integer cycle_count = 0;
  always @(posedge clk) cycle_count <= cycle_count + 1;

  integer trace_n = 0;
  logic [11:0] trace_pc [0:63];
  logic [3:0]  trace_op [0:63];
  logic [15:0] trace_imm [0:63];

  always_ff @(posedge clk) begin
    if (busy) begin
      if (trace_n < 64) begin
        trace_pc[trace_n]  <= pc;
        trace_op[trace_n]  <= op;
        trace_imm[trace_n] <= imm;
      end
      trace_n <= trace_n + 1;
    end
  end

  integer errors = 0;
  integer base_cycle = 0;

  task automatic check(input logic ok, input string msg);
    if (ok) begin
      $display("PASS %s", msg);
    end else begin
      errors = errors + 1;
      $display("FAIL %s", msg);
    end
  endtask

  task automatic pulse_clear;
    @(negedge clk);
    clear = 1'b1;
    @(negedge clk);
    clear = 1'b0;
    trace_n = 0;
  endtask

  task automatic begin_level(input logic [11:0] e, input logic [15:0] lim);
    @(negedge clk);
    entry      = e;
    wait_limit = lim;
    trace_n    = 0;
    base_cycle = cycle_count;
    start      = 1'b1;
    @(negedge clk);
    start = 1'b0;
  endtask

  task automatic wait_end(output integer cycles);
    wait (done || fault);
    @(negedge clk);
    cycles = cycle_count - base_cycle;
  endtask

  integer cyc;

  initial begin
    repeat (3) @(posedge clk);
    @(negedge clk);
    rst = 1'b0;

    // 1. Linear sequence: 3 instructions + start edge = 4 cycles.
    pulse_clear();
    cond_zero = 0; cond_nzero = 0; cond_carry = 0;
    cond_busy = 0; cond_done = 0; cond_error = 0;
    begin_level(12'h000, 16'd64);
    wait_end(cyc);
    $display("SCENARIO sequence cycles=%0d trace=%0d", cyc, trace_n);
    check(cyc == 4, "sequence cycle count");
    check(trace_n == 3, "sequence trace count");
    check(trace_op[0] == OP_MOVE && trace_op[1] == OP_ALU &&
          trace_op[2] == OP_HALT, "sequence op trace");
    check(done == 1'b1 && fault == 1'b0, "sequence done pulse");

    // 2. Branch taken: 0x010 -> 0x013 -> 0x014.
    pulse_clear();
    cond_nzero = 1'b1;
    begin_level(12'h010, 16'd64);
    wait_end(cyc);
    $display("SCENARIO branch_taken cycles=%0d trace=%0d", cyc, trace_n);
    check(cyc == 4, "branch taken cycle count");
    check(trace_n == 3, "branch taken trace count");
    check(trace_pc[0] == 12'h010 && trace_pc[1] == 12'h013 &&
          trace_pc[2] == 12'h014, "branch taken pc trace");
    check(trace_imm[1] == 16'h600D, "branch taken target imm");

    // 3. Branch not taken: 0x010 -> 0x011 -> 0x012.
    pulse_clear();
    cond_nzero = 1'b0;
    begin_level(12'h010, 16'd64);
    wait_end(cyc);
    $display("SCENARIO branch_not_taken cycles=%0d trace=%0d", cyc, trace_n);
    check(cyc == 4, "branch not taken cycle count");
    check(trace_n == 3, "branch not taken trace count");
    check(trace_pc[0] == 12'h010 && trace_pc[1] == 12'h011 &&
          trace_pc[2] == 12'h012, "branch not taken pc trace");
    check(trace_imm[1] == 16'h0BAD, "branch not taken fallthrough imm");

    // 4. Nested CALL/RET: 0x020, 0x024, 0x025, 0x028, 0x029,
    //    0x026, 0x021, 0x022.
    pulse_clear();
    begin_level(12'h020, 16'd64);
    wait_end(cyc);
    $display("SCENARIO call_ret cycles=%0d trace=%0d", cyc, trace_n);
    check(cyc == 9, "call/ret cycle count");
    check(trace_n == 8, "call/ret trace count");
    check(trace_pc[0] == 12'h020 && trace_pc[1] == 12'h024 &&
          trace_pc[2] == 12'h025 && trace_pc[3] == 12'h028 &&
          trace_pc[4] == 12'h029 && trace_pc[5] == 12'h026 &&
          trace_pc[6] == 12'h021 && trace_pc[7] == 12'h022,
          "call/ret pc trace");
    check(trace_op[2] == OP_CALL && trace_op[4] == OP_RET &&
          trace_op[5] == OP_RET && trace_op[7] == OP_HALT,
          "call/ret op trace");

    // 5. WAIT until DONE.  Release DONE after 5 counted cycles; the WAIT
    //    is re-evaluated for 5 cycles, then MOVE+HALT.
    pulse_clear();
    cond_done = 1'b0;
    begin_level(12'h030, 16'd64);
    repeat (4) @(negedge clk);
    cond_done = 1'b1;
    wait_end(cyc);
    $display("SCENARIO wait_done cycles=%0d trace=%0d", cyc, trace_n);
    check(cyc == 8, "wait done cycle count");
    check(trace_n == 7, "wait done trace count");
    check(trace_op[0] == OP_WAIT && trace_op[1] == OP_WAIT &&
          trace_op[2] == OP_WAIT && trace_op[3] == OP_WAIT &&
          trace_op[4] == OP_WAIT, "wait done repeated WAIT");
    check(trace_pc[0] == 12'h030 && trace_pc[4] == 12'h030,
          "wait done holds PC");
    check(trace_op[5] == OP_MOVE && trace_op[6] == OP_HALT &&
          trace_pc[5] == 12'h031 && trace_pc[6] == 12'h032,
          "wait done resumes at next word");
    check(done == 1'b1 && fault == 1'b0, "wait done completion");

    // 6. WAIT timeout with limit 4 -> fault code 1.
    pulse_clear();
    cond_done = 1'b0;
    begin_level(12'h040, 16'd4);
    wait_end(cyc);
    $display("SCENARIO wait_timeout cycles=%0d trace=%0d fault=%0d",
             cyc, trace_n, fault_code);
    check(cyc == 6, "wait timeout cycle count");
    check(trace_n == 5, "wait timeout trace count");
    check(trace_op[0] == OP_WAIT && trace_op[4] == OP_WAIT,
          "wait timeout stays on WAIT");
    check(fault == 1'b1 && done == 1'b0, "wait timeout fault pulse");
    check(fault_code == 4'd1, "wait timeout fault code");

    // 7. Four pushes are legal; the fifth CALL faults with overflow.
    pulse_clear();
    cond_done = 1'b0;
    begin_level(12'h050, 16'd64);
    wait_end(cyc);
    $display("SCENARIO call_overflow cycles=%0d trace=%0d fault=%0d",
             cyc, trace_n, fault_code);
    check(cyc == 6, "call overflow cycle count");
    check(trace_n == 5, "call overflow trace count");
    check(trace_op[0] == OP_CALL && trace_op[4] == OP_CALL,
          "call overflow stays on CALL");
    check(fault == 1'b1 && fault_code == 4'd2,
          "call overflow fault code");

    // 8. RET with an empty stack faults with underflow.
    pulse_clear();
    begin_level(12'h060, 16'd64);
    wait_end(cyc);
    $display("SCENARIO ret_underflow cycles=%0d trace=%0d fault=%0d",
             cyc, trace_n, fault_code);
    check(cyc == 2, "ret underflow cycle count");
    check(trace_n == 1, "ret underflow trace count");
    check(trace_op[0] == OP_RET, "ret underflow trace");
    check(fault == 1'b1 && fault_code == 4'd3,
          "ret underflow fault code");

    // One more edge in idle must clear the fault pulse.
    @(posedge clk);
    @(negedge clk);
    check(fault == 1'b0, "fault pulse is one cycle");

    if (errors == 0) begin
      $display("MICROSEQUENCER_TB PASS");
    end else begin
      $display("MICROSEQUENCER_TB FAIL errors=%0d", errors);
    end
    $finish;
  end

  // Watchdog: a broken WAIT must not hang the simulation.
  initial begin
    #200000;
    $display("MICROSEQUENCER_TB FAIL watchdog");
    $finish;
  end

endmodule

`endif
