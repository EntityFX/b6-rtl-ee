// Standalone Icarus testbench for besm6_fp_core and the besm6_math service.
//
// Vectors are taken from the Python/C# oracle (harness.double_to_besm6) and
// from HostedMathService.E50.  The committed checks are a fixed subset; the
// Python test regenerates a wider random vector program and compares the same
// fp_core against the oracle.
`ifndef TB_BESM6_MATH_SV
`define TB_BESM6_MATH_SV

module tb_besm6_math;
  logic clk = 1'b0;
  logic rst = 1'b1;
  always #5 clk = ~clk;

  // fp core
  logic [47:0] fp_a, fp_b, fp_r;
  logic [2:0]  fp_op;
  logic        fp_ovf, fp_zero, fp_neg, fp_inv;

  besm6_fp_core u_fp (
    .a_i(fp_a), .b_i(fp_b), .op_i(fp_op), .r_i(6'd0),
    .result_o(fp_r), .overflow_o(fp_ovf), .zero_o(fp_zero),
    .negative_o(fp_neg), .invalid_o(fp_inv)
  );

  // service
  logic        start, clear;
  logic [6:0]  opcode;
  logic [14:0] ea, m14_i;
  logic [47:0] a_i, a_o, y_o;
  logic [5:0]  r_i;
  logic        busy, done, a_we, y_we, m14_we, halt, trap, unsup, r_we;
  logic [5:0]  r_o;
  logic [7:0]  char_o;
  logic        char_we;
  logic [14:0] m14_o;
  logic [224:0] m_flat;
  logic        mem_req, mem_write;
  logic [14:0] mem_addr;
  logic [47:0] mem_wdata, mem_rdata;
  logic        mem_ready;

  logic [47:0] mem [0:63];

  assign mem_ready = mem_req;
  assign mem_rdata = mem[mem_addr[5:0]];

  always @(posedge clk) begin
    if (mem_req && mem_write && mem_ready)
      mem[mem_addr[5:0]] <= mem_wdata;
  end

  besm6_math dut (
    .clk(clk), .rst(rst), .clear_i(clear), .start_i(start),
    .opcode_i(opcode), .ea_i(ea), .a_i(a_i), .r_i(r_i), .m14_i(m14_i),
    .m_flat_i(m_flat),
    .busy_o(busy), .done_o(done), .a_o(a_o), .a_we_o(a_we),
    .y_o(y_o), .y_we_o(y_we), .r_o(r_o), .r_we_o(r_we),
    .m14_o(m14_o), .m14_we_o(m14_we), .halt_o(halt),
    .trap_o(trap), .unsupported_o(unsup),
    .char_o(char_o), .char_we_o(char_we),
    .mem_req_o(mem_req), .mem_write_o(mem_write), .mem_addr_o(mem_addr),
    .mem_wdata_o(mem_wdata), .mem_rdata_i(mem_rdata),
    .mem_ready_i(mem_ready)
  );

  integer errors = 0;
  integer checks = 0;
  logic [191:0] old_power;
  integer power_k, power_j;
  logic [191:0] digit_value, digit_tmp;
  integer digit_expected;
  logic [40:0] hb_value;
  logic [191:0] hb_wide;
  integer hb_expected;

  function automatic integer hb41_reference(input logic [40:0] value);
    integer highest;
    highest = -1;
    for (int j = 40; j >= 0; j = j - 1)
      if (value[j] && highest < 0) highest = j;
    hb41_reference = highest;
  endfunction

  function automatic integer hb192_reference(input logic [191:0] value);
    integer highest;
    highest = -1;
    for (int j = 191; j >= 0; j = j - 1)
      if (value[j] && highest < 0) highest = j;
    hb192_reference = highest;
  endfunction

  // Captured service results (sampled on the cycle the terminal flag is high).
  logic [47:0] cap_a, cap_y;
  logic [14:0] cap_m14;
  logic [5:0]  cap_r;
  logic        cap_a_we, cap_y_we, cap_m14_we, cap_done, cap_unsup, cap_trap;
  logic        cap_r_we;

  function automatic logic [47:0] fmt_a(input int dest, input int prec,
                                        input int right, input int src,
                                        input int width);
    fmt_a = ((dest & 32767) | ((prec & 15) << 15) |
             ((right & 1) << 19) | ((src & 32767) << 24) |
             ((width & 31) << 39));
  endfunction

  // E50 017 A word including destReg [23:20] and srcReg [47:44].
  function automatic logic [47:0] fmt_reg(input int dest, input int prec,
                                          input int right, input int src,
                                          input int width, input int dest_reg,
                                          input int src_reg);
    fmt_reg = ((dest & 32767) | ((prec & 15) << 15) |
               ((right & 1) << 19) | ((dest_reg & 15) << 20) |
               ((src & 32767) << 24) | ((width & 31) << 39) |
               ((src_reg & 15) << 44));
  endfunction

  // E50 014 A word: srcAddr [14:0], '*'/'/' flag [16], char mode [18],
  // srcReg [23:20].
  function automatic logic [47:0] parse_a(input int src_reg, input int src_addr,
                                          input int star, input int char_mode);
    parse_a = ((src_addr & 32767) | ((star & 1) << 16) |
               ((char_mode & 1) << 18) | ((src_reg & 15) << 20));
  endfunction

  task automatic check48(input [47:0] got, input [47:0] exp,
                         input string label);
    checks = checks + 1;
    if (got !== exp) begin
      errors = errors + 1;
      $display("FAIL %s got=%012h exp=%012h", label, got, exp);
    end
  endtask

  task automatic check_fp(input [2:0] op, input [47:0] a, input [47:0] b,
                          input [47:0] exp, input string label);
    fp_op = op; fp_a = a; fp_b = b; #1;
    check48(fp_r, exp, label);
  endtask

  task automatic run_svc(input [6:0] op, input [14:0] ea_v, input [47:0] a_v,
                         input [14:0] m14_v);
    integer guard;
    logic found;
    opcode = op; ea = ea_v; a_i = a_v; m14_i = m14_v; r_i = 6'd0;
    @(negedge clk);
    start = 1'b1;
    @(posedge clk);
    #1;
    start = 1'b0;
    found = 1'b0;
    cap_a = 48'd0; cap_y = 48'd0; cap_m14 = 15'd0;
    cap_a_we = 1'b0; cap_y_we = 1'b0; cap_m14_we = 1'b0;
    cap_r = 6'd0; cap_r_we = 1'b0;
    cap_done = 1'b0; cap_unsup = 1'b0; cap_trap = 1'b0;
    for (guard = 0; guard < 400 && !found; guard = guard + 1) begin
      @(posedge clk);
      #1;
      if (done || unsup || trap) begin
        cap_a      = a_o;
        cap_y      = y_o;
        cap_m14    = m14_o;
        cap_r      = r_o;
        cap_r_we   = r_we;
        cap_a_we   = a_we;
        cap_y_we   = y_we;
        cap_m14_we = m14_we;
        cap_done   = done;
        cap_unsup  = unsup;
        cap_trap   = trap;
        found = 1'b1;
      end
    end
    if (!found) begin
      $display("FAIL service timeout op=%0d", op);
      errors = errors + 1;
    end
    #1;
  endtask

  task automatic run_fmt(input [47:0] val, input [47:0] aw,
                         input int nw);
    mem[32] = val;
    run_svc(7'd40, 15'd0, aw, 15'd15);
    $write("FMT %012h %0d %0d", val, cap_a[4:0], cap_m14);
    for (int k = 0; k < nw; k = k + 1)
      $write(" %012h", mem[48 + k]);
    $write("\n");
  endtask

  initial begin
    // Compare the bounded power implementation to repeated modulo-2^192
    // multiplication, including negative k and the 192-bit overflow boundary.
    for (power_k = -2; power_k <= 200; power_k = power_k + 1) begin
      old_power = 192'd1;
      for (power_j = 0; power_j < power_k; power_j = power_j + 1)
        old_power = old_power * 192'd10;
      checks = checks + 1;
      if (dut.pow10_192(power_k) !== old_power) begin
        errors = errors + 1;
        $display("FAIL math_pow10 k=%0d", power_k);
      end
    end
    for (power_k = 0; power_k < 200; power_k = power_k + 1) begin
      digit_value = {$urandom, $urandom, $urandom, $urandom, $urandom, $urandom};
      if (power_k == 0) digit_value = 0;
      if (power_k == 1) digit_value = {192{1'b1}};
      digit_tmp = digit_value;
      digit_expected = 1;
      while (digit_tmp >= 192'd10) begin
        digit_tmp = digit_tmp / 192'd10;
        digit_expected = digit_expected + 1;
      end
      checks = checks + 1;
      if (dut.dec_digits192(digit_value) !== digit_expected) begin
        errors = errors + 1;
        $display("FAIL math_dec_digits value=%h", digit_value);
      end
    end
    // The formatter uses small exact tables for 10^p (p<=15) and 10^|p-de|
    // (|p-de|<=35); they must equal the full pow10_192 reference.
    for (power_k = 0; power_k <= 15; power_k = power_k + 1) begin
      checks = checks + 1;
      if (dut.pow10_p16(power_k[3:0]) !== dut.pow10_192(power_k)) begin
        errors = errors + 1; $display("FAIL pow10_p16 k=%0d", power_k);
      end
    end
    for (power_k = 0; power_k <= 35; power_k = power_k + 1) begin
      checks = checks + 1;
      if (dut.pow10_k36(power_k[5:0]) !== dut.pow10_192(power_k)) begin
        errors = errors + 1; $display("FAIL pow10_k36 k=%0d", power_k);
      end
    end
    // Directed boundaries of the threshold implementation: every 10^k with
    // k = 0..57, plus 10^k-1 and 10^k+1, must give the same digit count as the
    // former repeated-divide reference.
    digit_value = 192'd1;
    for (power_k = 0; power_k <= 57; power_k = power_k + 1) begin
      checks = checks + 1;
      if (dut.dec_digits192(digit_value) !== power_k + 1) begin
        errors = errors + 1;
        $display("FAIL dec_digits 10^%0d value=%h", power_k, digit_value);
      end
      if (power_k > 0) begin
        checks = checks + 1;
        if (dut.dec_digits192(digit_value - 192'd1) !== power_k) begin
          errors = errors + 1;
          $display("FAIL dec_digits 10^%0d-1 value=%h", power_k, digit_value - 192'd1);
        end
      end
      if (power_k < 57) begin
        checks = checks + 1;
        if (dut.dec_digits192(digit_value + 192'd1) !== power_k + 1) begin
          errors = errors + 1;
          $display("FAIL dec_digits 10^%0d+1 value=%h", power_k, digit_value + 192'd1);
        end
      end
      digit_value = digit_value * 192'd10;
    end
    // The formatter uses the saturated-at-8 helper: exact below 10^8 and
    // deliberately clamped above it.
    checks = checks + 1;
    if (dut.dec_digits8(192'd9999999) !== 7) begin
      errors = errors + 1; $display("FAIL dec_digits8 9999999");
    end
    checks = checks + 1;
    if (dut.dec_digits8(192'd10000000) !== 8) begin
      errors = errors + 1; $display("FAIL dec_digits8 10000000");
    end
    checks = checks + 1;
    if (dut.dec_digits8({192{1'b1}}) !== 8) begin
      errors = errors + 1; $display("FAIL dec_digits8 max");
    end
    for (power_k = 0; power_k < 1000; power_k = power_k + 1) begin
      hb_value = {$urandom, $urandom};
      if (power_k < 41) hb_value = 41'd1 << power_k;
      if (power_k == 41) hb_value = 0;
      if (power_k == 42) hb_value = {41{1'bx}};
      if (power_k > 42 && (power_k % 7) == 0)
        hb_value[power_k % 41] = 1'bx;
      hb_expected = hb41_reference(hb_value);
      checks = checks + 1;
      if (dut.hb41(hb_value) !== hb_expected || u_fp.hb41(hb_value) !== hb_expected) begin
        errors = errors + 1;
        $display("FAIL hb41 value=%h expected=%0d", hb_value, hb_expected);
      end
    end
    for (power_k = 0; power_k < 1000; power_k = power_k + 1) begin
      hb_wide = {$urandom, $urandom, $urandom, $urandom, $urandom, $urandom};
      if (power_k < 192) hb_wide = 192'd1 << power_k;
      if (power_k == 192) hb_wide = 0;
      if (power_k == 193) hb_wide = {192{1'bx}};
      if (power_k > 193 && (power_k % 7) == 0)
        hb_wide[power_k % 192] = 1'bx;
      checks = checks + 1;
      if (dut.hb192(hb_wide) !== hb192_reference(hb_wide) ||
          dut.hb176(hb_wide[175:0]) !== hb192_reference({16'd0, hb_wide[175:0]}) ||
          u_fp.hb176(hb_wide[175:0]) !== hb192_reference({16'd0, hb_wide[175:0]}) ||
          u_fp.hb82(hb_wide[81:0]) !== hb192_reference({110'd0, hb_wide[81:0]})) begin
        errors = errors + 1;
        $display("FAIL hb wide value=%h", hb_wide);
      end
    end
    for (int i = 0; i < 64; i = i + 1)
      mem[i] = 48'd0;
    mem[16] = {8'h31, 8'h32, 8'h41, 8'h20, 8'h20, 8'h0A}; // "12A  \n"
    mem[17] = {8'h41, 8'h42, 8'h43, 8'h20, 8'h20, 8'h20}; // "ABC   "
    mem[18] = {8'h2D, 8'h33, 8'h34, 8'h20, 8'h20, 8'h20}; // "-34   "

    fp_op = 3'd0; fp_a = 48'd0; fp_b = 48'd0;
    start = 1'b0; clear = 1'b0; opcode = 7'd0; ea = 15'd0;
    a_i = 48'd0; m14_i = 15'd0; r_i = 6'd0;
    m_flat = 225'd0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(posedge clk);

    // ── fp_core: add/sub/mul/div ────────────────────────────────────────
    check_fp(3'd0, 48'h82c000000000, 48'h849000000000, 48'h84f000000000, "add 1.5+2.25");
    check_fp(3'd1, 48'h82c000000000, 48'h849000000000, 48'h814000000000, "sub 1.5-2.25");
    check_fp(3'd2, 48'h82c000000000, 48'h849000000000, 48'h84d800000000, "mul 1.5*2.25");
    check_fp(3'd3, 48'h82c000000000, 48'h849000000000, 48'h80aaaaaaaaab, "div 1.5/2.25");
    check_fp(3'd0, 48'h852000000000, 48'h808000000000, 48'h854000000000, "add -3.5+0.5");
    check_fp(3'd1, 48'h852000000000, 48'h808000000000, 48'h850000000000, "sub -3.5-0.5");
    check_fp(3'd2, 48'h852000000000, 48'h808000000000, 48'h832000000000, "mul -3.5*0.5");
    check_fp(3'd3, 48'h852000000000, 48'h808000000000, 48'h872000000000, "div -3.5/0.5");
    check_fp(3'd0, 48'ha8f424000000, 48'h84c000000000, 48'ha8f424300000, "add 1e6+3");
    check_fp(3'd2, 48'ha8f424000000, 48'h84c000000000, 48'hacb71b000000, "mul 1e6*3");
    check_fp(3'd3, 48'h7e8000000000, 48'h7b0000000000, 48'h830000000000, "div .25/-.125");

    // ── fp_core: compare (0 eq, 1 lt, 2 gt) ─────────────────────────────
    check_fp(3'd4, 48'h82c000000000, 48'h849000000000, 48'h1, "cmp 1.5<2.25");
    check_fp(3'd4, 48'h849000000000, 48'h82c000000000, 48'h2, "cmp 2.25>1.5");
    check_fp(3'd4, 48'h82c000000000, 48'h82c000000000, 48'h0, "cmp eq");
    check_fp(3'd4, 48'h852000000000, 48'h808000000000, 48'h1, "cmp -3.5<0.5");

    // ── fp_core: floor / sqrt / neg ─────────────────────────────────────
    check_fp(3'd5, 48'h82c000000000, 48'd0, 48'h828000000000, "floor 1.5");
    check_fp(3'd5, 48'h834000000000, 48'd0, 48'h830000000000, "floor -1.5");
    check_fp(3'd5, 48'h7b3333333333, 48'd0, 48'h810000000000, "floor -0.1");
    check_fp(3'd5, 48'h80e666666666, 48'd0, 48'h000000000000, "floor 0.9");
    check_fp(3'd5, 48'h9cc0e6b645a2, 48'd0, 48'h9cc0e4000000, "floor 12345.678");
    check_fp(3'd6, 48'h848000000000, 48'd0, 48'h82b504f333fa, "sqrt 2");
    check_fp(3'd6, 48'h868000000000, 48'd0, 48'h848000000000, "sqrt 4");
    check_fp(3'd6, 48'h7e8000000000, 48'd0, 48'h808000000000, "sqrt .25");
    check_fp(3'd6, 48'h876000000000, 48'd0, 48'h000000000000, "sqrt -5 clamp");
    check_fp(3'd6, 48'h9cc0e6b645a2, 48'd0, 48'h8ede38e2f55d, "sqrt 12345.678");
    check_fp(3'd7, 48'h82c000000000, 48'd0, 48'h834000000000, "neg 1.5");

    // ── service: E50 000 sqrt, 007 floor ────────────────────────────────
    run_svc(7'd40, 15'd0, 48'h848000000000, 15'd0);
    check48(cap_a_we, 48'd1, "sqrt a_we");
    check48(cap_a, 48'h82b504f333fa, "svc sqrt 2");
    run_svc(7'd40, 15'd0, 48'h9cc0e6b645a2, 15'd7);
    check48(cap_a, 48'h9cc0e4000000, "svc floor 12345.678");

    // ── service: DATE (067) and no-op / constants ───────────────────────
    run_svc(7'd40, 15'd0, 48'd0, 15'd55);
    check48(cap_a, 48'h101c92345560, "svc DATE");

    // ── clock policy: fixed DATE, guest CTIME/STIME = 0 ─────────────────
    // HostedClockService.DateWord() with UseWallClock=false is a constant, and
    // CTIME/STIME use GuestTimeSeconds (0 in the bridge).  A second DATE after
    // more than a hundred cycles must not change, so no host wall clock is
    // sampled.
    repeat (128) @(posedge clk);
    run_svc(7'd40, 15'd0, 48'd0, 15'd55);
    check48(cap_a, 48'h101c92345560, "DATE fixed repeat");
    run_svc(7'd40, 15'd0, 48'd0, 15'd28735);
    check48(cap_a, 48'd0, "CTIME guest seconds 0");
    check48(cap_a_we, 48'd1, "CTIME a_we");
    run_svc(7'd40, 15'd0, 48'd0, 15'd28808);
    check48(cap_a, 48'd0, "STIME guest seconds 0");
    check48(cap_a_we, 48'd1, "STIME a_we");

    run_svc(7'd40, 15'd0, 48'd0, 15'd52);
    check48(cap_done, 48'd1, "svc noop done");
    check48(cap_a_we, 48'd0, "svc noop a_we");
    run_svc(7'd40, 15'd0, 48'd0, 15'd28800);
    check48(cap_a, 48'h000000008000, "svc 070200");
    run_svc(7'd40, 15'd0, 48'd0, 15'd28812);
    check48(cap_a, 48'h29cbb829cbb8, "svc 070214");

    // ── service: elementary functions (000..007 / *51..*56) ─────────────
    run_svc(7'd40, 15'd0, 48'h82c000000000, 15'd1);
    check48(cap_a, 48'h80ff5bd4d963, "E50 sin 1.5");
    run_svc(7'd40, 15'd0, 48'h82c000000000, 15'd2);
    check48(cap_a, 48'h7a90deaa7e30, "E50 cos 1.5");
    run_svc(7'd40, 15'd0, 48'h82c000000000, 15'd3);
    check48(cap_a, 48'h80fb985e940f, "E50 atan 1.5");
    run_svc(7'd40, 15'd0, 48'h808000000000, 15'd4);
    check48(cap_a, 48'h80860a91c16c, "E50 asin 0.5");
    run_svc(7'd40, 15'd0, 48'h848000000000, 15'd5);
    check48(cap_a, 48'h80b17217f7d2, "E50 log 2");
    run_svc(7'd40, 15'd0, 48'h828000000000, 15'd6);
    check48(cap_a, 48'h84adf85458a4, "E50 exp 1");
    run_svc(7'd41, 15'd0, 48'h808000000000, 15'd0);
    check48(cap_a, 48'h7ef57743a258, "*51 sin 0.5");
    run_svc(7'd41, 15'd0, 48'h808000000000, 15'd1);
    check48(cap_a, 48'h80e0a94032dc, "*51 cos 0.5");
    run_svc(7'd43, 15'd0, 48'h808000000000, 15'd0);
    check48(cap_a, 48'h7eed63382b0e, "*53 atan 0.5");
    run_svc(7'd44, 15'd0, 48'h828000000000, 15'd0);
    check48(cap_a, 48'h82c90fdaa221, "*54 asin 1");
    run_svc(7'd45, 15'd0, 48'h808000000000, 15'd0);
    check48(cap_a, 48'h814e8de8082e, "*55 log 0.5");
    run_svc(7'd46, 15'd0, 48'h848000000000, 15'd0);
    check48(cap_a, 48'h86ec7325c6a8, "*56 exp 2");
    run_svc(7'd52, 15'd0, 48'h828000000000, 15'd1);
    check48(cap_unsup, 48'd1, "*52 bad sub unsupported");

    // ── service: explicit unsupported (no false done) ───────────────────
    run_svc(7'd40, 15'd0, 48'd0, 15'd13); // 015 octal is not implemented
    check48(cap_unsup, 48'd1, "E50 015 unsupported");
    run_svc(7'd52, 15'd0, 48'd0, 15'd0);
    check48(cap_unsup, 48'd1, "*64 refused by math");

    // ── service: E50 014 parse ──────────────────────────────────────────
    run_svc(7'd40, 15'd0, 48'h000000000010, 15'd12);
    check48(cap_a, 48'h00000000000a, "parse token A");
    check48(cap_y, 48'h000003000041, "parse token Y");
    check48(cap_m14, 48'h0001, "parse token M14");

    // Resume from the saved byte pointer (src_addr = 0).
    run_svc(7'd40, 15'd0, 48'h000000000000, 15'd12);
    check48(cap_a, 48'h00000000000a, "parse resume newline A");
    check48(cap_m14, 48'h0006, "parse resume newline M14");
    run_svc(7'd40, 15'd0, 48'h000000000000, 15'd12);
    check48(cap_a, 48'h414243202020, "parse resume ident A");
    check48(cap_y, 48'h202020202020, "parse resume ident Y");
    check48(cap_m14, 48'h0004, "parse resume ident M14");

    run_svc(7'd40, 15'd0, 48'h000000040010, 15'd12); // char_mode bit 18
    check48(cap_a, 48'h312020202020, "parse char A");
    check48(cap_y, 48'h000001000031, "parse char Y");
    check48(cap_m14, 48'h0001, "parse char M14");

    run_svc(7'd40, 15'd0, 48'h000000010012, 15'd12); // '-' at word 0x12
    check48(cap_a, 48'hffffffffffe4, "parse minus A");
    check48(cap_y, 48'h000004000020, "parse minus Y");
    check48(cap_m14, 48'h0001, "parse minus M14");

    run_svc(7'd40, 15'd0, 48'h000000000011, 15'd12);
    check48(cap_a, 48'h414243202020, "parse ident A");
    check48(cap_y, 48'h202020202020, "parse ident Y");
    check48(cap_m14, 48'h0004, "parse ident M14");

    // ── E50 014: M[srcReg] indexing (M0 is the constant zero) ───────────
    m_flat[4*15 +: 15] = 15'h0010; // M[5] = word 0x10
    run_svc(7'd40, 15'd0, parse_a(5, 0, 0, 0), 15'd12);
    check48(cap_a, 48'h00000000000a, "parse M[5] A");
    check48(cap_y, 48'h000003000041, "parse M[5] Y");
    check48(cap_m14, 48'h0001, "parse M[5] M14");
    check48(cap_r_we, 48'd0, "parse M[5] r_we");

    m_flat[2*15 +: 15] = 15'h0010; // M[3] = 0x10, srcAddr 2 -> 0x12
    run_svc(7'd40, 15'd0, parse_a(3, 2, 0, 0), 15'd12);
    check48(cap_a, 48'hffffffffffe4, "parse M[3]+2 A");
    check48(cap_y, 48'h000004000020, "parse M[3]+2 Y");
    check48(cap_m14, 48'h0001, "parse M[3]+2 M14");

    m_flat[5*15 +: 15] = 15'h0010; // M[6] = 0x10, char mode
    run_svc(7'd40, 15'd0, parse_a(6, 0, 0, 1), 15'd12);
    check48(cap_a, 48'h312020202020, "parse M[6] char A");
    check48(cap_y, 48'h000001000031, "parse M[6] char Y");
    check48(cap_m14, 48'h0001, "parse M[6] char M14");

    // ── E50 017 decimal formatter (dest 0x30) ───────────────────────────
    run_fmt(48'h9cc0e6b645a2, fmt_a(16'h30, 4, 0, 16'h20, 12), 2);
    check48(cap_a, 48'h00000000000c, "fmt width A");
    check48(cap_m14, 48'h0000, "fmt no overflow");
    check48(mem[48], 48'h31323334352E, "fmt word0");
    check48(mem[49], 48'h363738302020, "fmt word1");
    run_fmt(48'h84c90fdaa221, fmt_a(16'h30, 6, 1, 16'h20, 10), 2);
    check48(mem[48], 48'h2020332E3134, "fmt right word0");
    check48(mem[49], 48'h313539332020, "fmt right word1");
    run_fmt(48'h6e83126e978d, fmt_a(16'h30, 3, 0, 16'h20, 8), 2);
    check48(cap_m14, 48'h0001, "fmt overflow flag");
    run_fmt(48'h893800000000, fmt_a(16'h30, 2, 1, 16'h20, 10), 2);
    run_fmt(48'ha8f424000000, fmt_a(16'h30, 2, 0, 16'h20, 12), 2);
    run_fmt(48'h000000000000, fmt_a(16'h30, 2, 0, 16'h20, 6), 1);
    run_fmt(48'h848000000000, fmt_a(16'h30, 2, 0, 16'h20, 8), 2);
    run_fmt(48'h82c000000000, fmt_a(16'h30, 0, 1, 16'h20, 6), 1);
    // Precision/width boundaries touched by the narrowed formatter state.
    run_fmt(48'h84c90fdaa221, fmt_a(16'h30, 15, 0, 16'h20, 31), 6);
    check48(cap_a, 48'h00000000001f, "fmt p15 w31 width A");
    check48(cap_m14, 48'h0000, "fmt p15 w31 no overflow");
    check48(mem[48], 48'h332E31343135, "fmt p15 w31 word0");
    check48(mem[49], 48'h393236353335, "fmt p15 w31 word1");
    check48(mem[50], 48'h383833303520, "fmt p15 w31 word2");
    check48(mem[51], 48'h202020202020, "fmt p15 w31 word3");
    check48(mem[52], 48'h202020202020, "fmt p15 w31 word4");
    check48(mem[53], 48'h202020202020, "fmt p15 w31 word5");

    run_fmt(48'h94c90fdaa221, fmt_a(16'h30, 15, 1, 16'h20, 31), 6);
    check48(mem[48], 48'h202020202020, "fmt p15 w31 right word0");
    check48(mem[49], 48'h202020202020, "fmt p15 w31 right word1");
    check48(mem[50], 48'h3830342E3234, "fmt p15 w31 right word2");
    check48(mem[51], 48'h373731393331, "fmt p15 w31 right word3");
    check48(mem[52], 48'h383630353935, "fmt p15 w31 right word4");
    check48(mem[53], 48'h392020202020, "fmt p15 w31 right word5");

    run_fmt(48'h7fffffffffff, fmt_a(16'h30, 0, 0, 16'h20, 31), 6);
    check48(mem[48], 48'h2D35452D3031, "fmt p0 w31 max word0");
    check48(mem[49], 48'h332020202020, "fmt p0 w31 max word1");
    check48(mem[50], 48'h202020202020, "fmt p0 w31 max word2");

    run_fmt(48'h000000000001, fmt_a(16'h30, 15, 0, 16'h20, 31), 6);
    check48(mem[48], 48'h302E30303030, "fmt tiny word0");
    check48(mem[49], 48'h303030303030, "fmt tiny word1");
    check48(mem[50], 48'h303030303045, "fmt tiny word2");
    check48(mem[51], 48'h2D3032302020, "fmt tiny word3");

    run_fmt(48'h6e83126e978d, fmt_a(16'h30, 15, 0, 16'h20, 31), 6);
    check48(mem[48], 48'h302E30303039, "fmt small word0");
    check48(mem[49], 48'h393939393939, "fmt small word1");
    check48(mem[50], 48'h393939393920, "fmt small word2");

    // ── E50 017: M[srcReg]/M[destReg] indexing ──────────────────────────
    mem[36] = 48'h9cc0e6b645a2;
    m_flat[6*15 +: 15] = 15'd36; // M[7] = source base
    m_flat[7*15 +: 15] = 15'd48; // M[8] = destination base
    run_svc(7'd40, 15'd0, fmt_reg(0, 4, 0, 0, 12, 8, 7), 15'd15);
    check48(cap_a, 48'h00000000000c, "fmt reg width A");
    check48(cap_m14, 48'h0000, "fmt reg no overflow");
    check48(mem[48], 48'h31323334352E, "fmt reg word0");
    check48(mem[49], 48'h363738302020, "fmt reg word1");
    check48(cap_r_we, 48'd0, "fmt reg r_we");

    // destAddr 0x28 + M[9]=2 -> 0x2a; srcAddr 8 + M[7]=36 -> 0x2c.
    mem[44] = 48'h84c90fdaa221;
    m_flat[8*15 +: 15] = 15'd2;   // M[9]
    mem[48] = 48'hDEADBEEF0000;   // sentinel: dest must not fall back to 0x30
    run_svc(7'd40, 15'd0, fmt_reg(40, 6, 1, 8, 10, 9, 7), 15'd15);
    check48(cap_a, 48'h00000000000a, "fmt reg dest width A");
    check48(mem[42], 48'h2020332E3134, "fmt reg dest word0");
    check48(mem[43], 48'h313539332020, "fmt reg dest word1");
    check48(mem[48], 48'hDEADBEEF0000, "fmt reg dest not 0x30");

    if (errors == 0)
      $display("TB_BESM6_MATH PASS checks=%0d", checks);
    else
      $display("TB_BESM6_MATH FAIL errors=%0d checks=%0d", errors, checks);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MATH_SV
