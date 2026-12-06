// besm6_print -- external *64 print/formatting service.
//
// This is NOT part of the CPU and is not instantiated inside besm6_core.  It
// is an external service block behind the common service bus (see
// docs/extracode.md).
//
// Implemented (ported from HostedPrintService.*.cs):
//   * E64 descriptor walk (start/end index registers are required to be 0
//     because the service bus does not carry M[1..15]).
//   * GOST text (format 0/8): terminators, CR/NEWLINE, NEWPAGE, NULL_WIDTH,
//     SET_POS, EOLN/REPEAT, OVERPRINT flag, SPACE2/SPACE3.
//   * Dubna raw text (flags & 010): 0x7E end, packed spaces, printable bytes.
//   * ITM (format 4/12) with the GOST mapping table and end marker 0x60.
//   * Octal (2/10), hex (6/7/14/15), instruction (1/5/9/13) and real
//     (3/11) formatters.  The real formatter uses an integer decimal
//     normalizer (dec_scale/pow10) and emits the same GOST sequence as
//     HostedPrintService.E64Numeric.E64PrintReal, including the ⏨ exponent
//     mark and the +/-, two-digit exponent.
//   * 128-character line buffer with the C# E64PutChar/E64EmitLine/
//     E64FlushLine/E64Finish semantics: a pending (dirty) line is emitted
//     before a later lower-position write, overprint on an occupied cell
//     flushes the line and emits a backslash, CR/NEWLINE emits twice when a
//     line is pending, EOLN/REPEAT never overwrites an occupied cell, and the
//     finish flush emits the pending line plus the trailing record separator.
//     finish_i models the machine-stop E64Finish at the end of a *64 call; it
//     defaults to 1 so each call stays self-contained (the wrapper does not
//     drive it yet).  finish_i = 0 ends the call like E64Full does and keeps
//     the line buffer, position, dirty/overprint flags and skip/line counters
//     alive for the next call.
//   * finish_now_i/finished_o: the idle E64Finish handshake.  C# runs
//     E64Finish once at machine stop, after the last *64 call, not inside a
//     call.  Pulsing finish_now_i while busy_o = 0 runs the same S_FINAL
//     sequence (pending dirty line + trailing 0xFE, counter reset);
//     finished_o pulses for one cycle when that flush completes.  Both are
//     ignored/quiet while a call is in flight, so the wrapper can drive
//     finish_now_i straight from the machine-stop clear.  Re-pulsing
//     finish_now_i when nothing is pending is harmless (only finished_o).
//     finish_resume_i qualifies an in-flight finish_now_i: when set, the
//     separator debt C# leaves for the next record is preserved (one blank line
//     before the next *64 line).  The E71 mid-run _finishPrint() uses this;
//     machine stop leaves it clear because no record follows.
//
// Output protocol on char_o/char_we_o: one GOST code byte per cycle.  Line
// boundaries use 8'hFE, form feeds 8'hFD; both are outside the GOST text byte
// range emitted here.  A wrapper/terminal maps GOST to Unicode.
//
// The real formatter (formats 3/11) is a sequential decimal engine: the
// 160-bit exponent/mantissa scaling (multiply-by-10 + double-dabble BCD)
// replaces the original 192-bit combinational dec_scale chain that exhausted
// the Gowin ALU techmap.  It is bit-exact against the committed vectors; see
// docs/138k-full-machine.md and tests/test_besm6_print_tb.py.
//
// BESM6_PRINT_NO_REAL remains a reduced build option: the whole real engine
// is removed and formats 3/11 raise unsupported_o.  Every other format and
// the default build are unchanged.
`ifndef BESM6_PRINT_SV
`define BESM6_PRINT_SV

module besm6_print (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  // Lifecycle control.  C# runs E64Finish (flush the pending 128-char line and
  // the trailing newline) at machine stop, not after every *64 call.  The
  // wrapper does not drive finish_i, so the default keeps one self-contained
  // finish per call (the historical RTL behaviour and what hello/smoke expect).
  // Driving finish_i = 0 across a sequence of *64 calls keeps the line buffer,
  // position, dirty/overprint flags and skip/line counters alive across calls
  // exactly like HostedPrintService, which is what tb_besm6_print checks.
  // finish_now_i is the out-of-band machine-stop flush: pulse it while idle
  // (after the last *64 call) to run E64Finish without a dummy call.
  input  logic        finish_i = 1'b1,
  input  logic        finish_now_i = 1'b0,
  // Resume qualifier for an out-of-band finish.  C# E64Finish leaves one
  // record separator owed for the next *64 line.  At machine stop nothing
  // follows, so the historical finish_now_i path clears that debt.  E71's
  // mid-run _finishPrint() does have a following record and must keep it:
  // assert this together with finish_now_i to preserve the pending separator.
  input  logic        finish_resume_i = 1'b0,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [14:0] m14_i,
  // M0..M15, indexed by the *64 pointer word's start/end register fields.
  input  logic [224:0] m_flat_i,

  output logic        busy_o,
  output logic        done_o,
  // One-cycle acknowledgement that a finish_now_i flush completed (the
  // pending line and trailing record separator, if any, have been emitted).
  output logic        finished_o,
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
  input  logic        mem_ready_i
);
  localparam logic [6:0] C_S64 = 7'd52;
  localparam logic [7:0] LINEW = 128;

  // FSM states.
  localparam logic [4:0] S_IDLE      = 5'd0;
  localparam logic [4:0] S_MREQ      = 5'd1;
  localparam logic [4:0] S_MWAIT     = 5'd2;
  localparam logic [4:0] S_PTR_DEC   = 5'd3;
  localparam logic [4:0] S_INFO_DEC  = 5'd4;
  localparam logic [4:0] S_DS_FETCH  = 5'd5;
  localparam logic [4:0] S_DS_HAVE   = 5'd6;
  localparam logic [4:0] S_DS_PROC   = 5'd7;
  localparam logic [4:0] S_NUM_FETCH = 5'd8;
  localparam logic [4:0] S_NUM_HAVE  = 5'd9;
  localparam logic [4:0] S_NUM_SETUP = 5'd10;
  localparam logic [4:0] S_NUM_EMIT  = 5'd11;
  localparam logic [4:0] S_NUM_ADV   = 5'd12;
  localparam logic [4:0] S_AFTER     = 5'd13;
  localparam logic [4:0] S_PUT       = 5'd14;
  localparam logic [4:0] S_FLUSH_SEP = 5'd15;
  localparam logic [4:0] S_FLUSH_CH  = 5'd16;
  localparam logic [4:0] S_FLUSH_END = 5'd17;
  localparam logic [4:0] S_FINAL     = 5'd18;
  localparam logic [4:0] S_FINAL2    = 5'd19;
  localparam logic [4:0] S_FINAL_NL  = 5'd20;
  localparam logic [4:0] S_DONE      = 5'd21;
  localparam logic [4:0] S_GREP      = 5'd22;
  localparam logic [4:0] S_GREPD     = 5'd23;
  localparam logic [4:0] S_NP2       = 5'd24;
  localparam logic [4:0] S_NP3       = 5'd25;
  localparam logic [4:0] S_PUT_REST  = 5'd26;
  localparam logic [4:0] S_PUT_BS    = 5'd27;
  localparam logic [4:0] S_CR2       = 5'd28;
  localparam logic [4:0] S_FIN_SKIP  = 5'd29;
  localparam logic [4:0] S_CALL_END  = 5'd30;
  // Sequential real-number engine (formats 3/11).  The old implementation
  // evaluated a 192-bit normalizer/divider combinationally, which made the
  // Gowin ALU techmap run out of memory.  These states walk the same decimal
  // algorithm with a narrow shared datapath instead; see docs/138k-full-machine.md.
  localparam logic [5:0] S_REAL_EXP   = 6'd31;
  localparam logic [5:0] S_REAL_K     = 6'd32;
  localparam logic [5:0] S_REAL_MUL   = 6'd33;
  localparam logic [5:0] S_REAL_BCD   = 6'd34;
  localparam logic [5:0] S_REAL_FIN   = 6'd35;
  localparam logic [5:0] S_REAL_M10L  = 6'd36;
  localparam logic [5:0] S_REAL_M10H  = 6'd37;

  // Data-stream modes.
  localparam logic [1:0] DSM_GOST = 2'd0;
  localparam logic [1:0] DSM_ITM  = 2'd1;
  localparam logic [1:0] DSM_DUB  = 2'd2;

  // GOST codes used by the formatter.
  localparam logic [7:0] G_SPACE   = 8'h0F;
  localparam logic [7:0] G_END_INFO= 8'h7A;
  localparam logic [7:0] G_SET_POS = 8'h7B;
  localparam logic [7:0] G_EOLN    = 8'h7C;
  localparam logic [7:0] G_CR      = 8'h7D;
  localparam logic [7:0] G_SPACE2  = 8'h7E;
  localparam logic [7:0] G_SET_POS2= 8'h80;
  localparam logic [7:0] G_NEWPAGE = 8'h81;
  localparam logic [7:0] G_OVERPR  = 8'h8A;
  localparam logic [7:0] G_NEWLINE = 8'h8C;
  localparam logic [7:0] G_SPACE3  = 8'hA2;
  localparam logic [7:0] G_REPEAT  = 8'hB5;
  localparam logic [7:0] G_NULL    = 8'h63;
  localparam logic [7:0] G_NULL2   = 8'hE1;
  localparam logic [7:0] G_EOF     = 8'hFF;
  localparam logic [7:0] G_EOF99   = 8'h99;

  logic [5:0]  state;
  logic        do_done;
  logic        fn_req;   // finish_now_i flush in flight -> pulse finished_o
  logic        fn_resume_q; // finish_now_i was an E71 mid-run resume finish

  // Control list.
  logic [14:0] ctl_base, ctl_addr, data_ptr, end_addr, mem_addr_r;
  logic [4:0]  mem_ret;
  logic [47:0] ptr_word, info_word, cur_word;
  logic [3:0]  start_reg, end_reg;
  logic [14:0] start_addr;
  logic [14:0] ptr_start_addr, ptr_end_addr;
  logic [4:0]  flags;

  function automatic logic [14:0] m_at(input logic [3:0] idx);
    m_at = (idx == 4'd0) ? 15'd0 : m_flat_i[(idx - 4'd1) * 15 +: 15];
  endfunction

  // C# E64 adds M[startReg]/M[endReg] to the pointer word fields.
  always_comb begin
    ptr_start_addr = (cur_word[38:24] + m_at(cur_word[47:44])) & 15'h7FFF;
    ptr_end_addr   = (cur_word[14:0]  + m_at(cur_word[23:20])) & 15'h7FFF;
  end
  logic [6:0]  fmt, offset, digits, width, rep_cnt;
  logic        finish_bit;
  logic [2:0]  skip_field;
  logic [14:0] prev_ptr;

  // Line buffer.
  logic [7:0]  lbuf [0:127];
  logic [7:0]  position;
  logic        line_dirty, overprint;
  logic [7:0]  fl_idx, fl_limit;
  // Highest written line-buffer index + 1.  lbuf cells start as spaces and
  // are only ever written with a non-space character, so this register is
  // exactly line_limit() without a 128-entry priority scan on the flush path.
  logic [7:0]  line_high_q;
  logic [4:0]  flush_resume;
  logic        flush_keep;    // 1 = E64FlushLine only (position/flags survive)
  logic [7:0]  put_save;      // saved E64 position around the dirty-line emit
  logic [7:0]  pending_ch;
  logic [4:0]  put_cont;
  int          skip_lines;
  int          line_count;

  // Data stream (GOST/ITM/Dubna).
  logic [1:0]  ds_mode;
  logic [14:0] ds_word_addr;
  logic [2:0]  ds_idx;
  logic [47:0] ds_word;
  logic        ds_valid;
  logic [7:0]  g_last;
  logic [1:0]  g_param;   // 0 none, 1 set position, 2 rep_cnt, 3 ITM rep_cnt
  logic [7:0]  g_rep;
  logic        g_space_only; // GOST/Dubna repeat advances over non-space cells
  wire  [7:0]  ds_byte = 8'(ds_word >> (40 - 8 * ds_idx));

  // Numeric formatter.
  logic [47:0] num_word;
  logic [63:0] w64;
  logic [6:0]  num_left;
  logic [4:0]  num_idx;
  logic [1:0]  num_mode;  // 0 octal, 1 hex, 2 instruction
  logic [6:0]  num_digits;

  assign busy_o = (state != S_IDLE);
  assign halt_o = 1'b0;
  assign trap_o = 1'b0;
  assign r_o = 6'd0;
  assign r_we_o = 1'b0;
  assign a_o = 48'd0;
  assign a_we_o = 1'b0;
  assign y_o = 48'd0;
  assign y_we_o = 1'b0;
  assign m14_o = 15'd0;
  assign m14_we_o = 1'b0;
  assign mem_write_o = 1'b0;
  assign mem_wdata_o = 48'd0;

  // ── decimal helpers for E64 real format (3/11) ───────────────────────
  localparam logic [191:0] P20 = 192'h2f394219; // round(2^96 / 10^20)

  function automatic logic [191:0] pow10_192(input int k);
    logic [191:0] p;
    p = 192'd1;
    // Arithmetic is modulo 2^192. 10^k is zero for k >= 192 because it
    // contains at least 192 factors of two; negative k retains the old 1.
    if (k >= 192) p = 192'd0;
    else if (k >= 0) begin
      if (k[0]) p = p * 192'h00000000000000000000000000000000000000000000000A;
      if (k[1]) p = p * 192'h000000000000000000000000000000000000000000000064;
      if (k[2]) p = p * 192'h000000000000000000000000000000000000000000002710;
      if (k[3]) p = p * 192'h000000000000000000000000000000000000000005F5E100;
      if (k[4]) p = p * 192'h00000000000000000000000000000000002386F26FC10000;
      if (k[5]) p = p * 192'h0000000000000000000004EE2D6D415B85ACEF8100000000;
      if (k[6]) p = p * 192'hE93FF9F4DAA797ED6E38ED64BF6A1F010000000000000000;
      if (k[7]) p = p * 192'h03DF99092E953E0100000000000000000000000000000000;
    end
    pow10_192 = p;
  endfunction

  function automatic logic [191:0] dec_scale(input logic [191:0] v,
                                              input int k);
    logic [383:0] prod;
    logic [191:0] den, d, rem;
    if (k >= 0) begin
      prod = {192'd0, v} * {192'd0, pow10_192(k)};
      d    = prod[287:96];
      rem  = {96'd0, prod[95:0]};
      if (rem >= (192'd1 << 95))
        d = d + 192'd1;
    end else begin
      den = pow10_192(-k) << 96;
      d   = v / den;
      rem = v % den;
      if (({1'b0, rem} << 1) >= {1'b0, den})
        d = d + 192'd1;
    end
    dec_scale = d;
  endfunction

  // ---------------------------------------------------------------------
  // Sequential decimal real formatter (formats 3/11).
  //
  // The historical formatter evaluated pow10_192/dec_scale as one giant
  // combinational 192-bit multiply/divide chain.  That is bit-exact but makes
  // the Gowin ALU techmap allocate ~16 GB and fail before ABC.  This version
  // walks the same algorithm over several cycles:
  //
  //   1. find the decimal exponent de in [-20,19] by comparing against
  //      P20*10^i (the same rounded constant chain as before);
  //   2. for k = digits-5-de >= 0, multiply the 160-bit mantissa by 10 k
  //      times and take the rounded 2^96 fixed-point quotient;
  //   3. for k < 0, divide by 10^-k in the decimal domain: the quotient is
  //      the 64-bit v>>96 with the low -k decimal digits dropped, and the
  //      round-up test is the top dropped digit >= 5 (the same half-up rule:
  //      10^m is even, so the discarded binary fraction can never tip it);
  //   4. convert the <=64-bit result to BCD with a shared double-dabble unit;
  //   5. apply the "carry one extra digit" correction and emit the digits.
  //
  // No 192-bit multiplier, divider or modulo remains.  The wide operators are
  // a two-cycle 160-bit multiply-by-10 (80-bit low + 4-bit carry, then 80-bit
  // high) and a split two-by-80-bit compare; both are reused across the
  // exponent search and the k multiplications.  The extra cycles are free
  // because this engine is sequential and not latency-critical.
  // The pow10_192/dec_scale functions stay for the legacy testbench reference
  // but are not instantiated in this path.
  localparam logic [159:0] P20_160 = 160'h2f394219; // round(2^96/10^20)

  // 160-bit x10 is now a two-cycle operation (S_REAL_M10L/S_REAL_M10H); the
  // old single-cycle helper is intentionally gone.

  function automatic logic [79:0] bcd_add3(input logic [79:0] q);
    for (int i = 0; i < 20; i = i + 1)
      bcd_add3[i*4 +: 4] = (q[i*4 +: 4] >= 4'd5)
                         ? (q[i*4 +: 4] + 4'd3) : q[i*4 +: 4];
  endfunction

  function automatic logic [3:0] bcd_digit(input logic [79:0] q,
                                           input logic [4:0] idx);
    bcd_digit = q[idx*4 +: 4];
  endfunction

  // Add the round-up carry at decimal position m and propagate upward.
  function automatic logic [79:0] bcd_round(input logic [79:0] q,
                                            input logic [4:0] m,
                                            input logic rup);
    logic [4:0] s;
    logic       carry;
    carry = rup;
    for (int i = 0; i < 20; i = i + 1) begin
      if (5'(i) >= m) begin
        s = {1'b0, q[i*4 +: 4]} + {4'd0, carry};
        if (s >= 5'd10) begin
          bcd_round[i*4 +: 4] = s - 5'd10;
          carry = 1'b1;
        end else begin
          bcd_round[i*4 +: 4] = s[3:0];
          carry = 1'b0;
        end
      end else begin
        bcd_round[i*4 +: 4] = q[i*4 +: 4];
      end
    end
  endfunction

  // {found, highest non-zero decimal digit index}
  function automatic logic [5:0] bcd_high(input logic [79:0] q);
    logic [4:0] h;
    logic       f;
    h = 5'd0; f = 1'b0;
    for (int i = 0; i < 20; i = i + 1)
      if (q[i*4 +: 4] != 4'd0) begin h = 5'(i); f = 1'b1; end
    bcd_high = {f, h};
  endfunction

  logic [4:0]  real_dcount;
  logic signed [7:0] real_exp;
  logic        real_neg;
  logic [5:0]  real_idx;
  logic [79:0] real_bcd;
  logic [4:0]  real_base;

  // 160-bit v = |mantissa| << (exp-8) (or >> when exp < 8), matching the
  // original real_v_c computation exactly (including the exp<8 truncation).
  logic [159:0] real_v_c;
  always_comb begin
    logic [40:0] mag;
    logic [6:0]  ex;
    ex  = num_word[47:41];
    mag = num_word[40] ? (~num_word[40:0] + 41'd1) : num_word[40:0];
    if (ex >= 7'd8)
      real_v_c = {119'd0, mag} << (ex - 7'd8);
    else
      real_v_c = {119'd0, mag} >> (7'd8 - ex);
  end

  // Decimal-engine state.
  logic [159:0] calc_a;      // limit chain, then scaled mantissa
  logic signed [7:0] calc_i; // -20..19
  logic signed [7:0] calc_de;
  logic [6:0]   calc_m;      // remaining multiply-by-10 steps
  logic [5:0]   calc_base;   // dropped low digit count (m = -k)
  logic         calc_neg_k;
  logic [79:0]  bcd_in;
  logic [63:0]  bcd_shift;
  logic [5:0]   bcd_cnt;
  logic [64:0]  real_q_c;
  logic [5:0]   bcd_hi;
  logic [79:0]  bcd_fin;
  assign real_q_c = {1'b0, calc_a[159:96]} + {64'd0, calc_a[95]};

  // Split 160-bit compare: two 80-bit compares instead of a 160-deep carry
  // chain.  Lexicographic: high half greater, or equal and low half >=.
  logic         real_hi_gt_c;
  logic         real_hi_eq_c;
  logic         real_lo_ge_c;
  logic         real_v_ge_c;
  assign real_hi_gt_c = (real_v_c[159:80] > calc_a[159:80]);
  assign real_hi_eq_c = (real_v_c[159:80] == calc_a[159:80]);
  assign real_lo_ge_c = (real_v_c[79:0] >= calc_a[79:0]);
  assign real_v_ge_c  = real_hi_gt_c || (real_hi_eq_c && real_lo_ge_c);

  // 160-bit x10 is a two-cycle operation: low 80 bits + 4-bit carry, then the
  // high 80 bits.  The caller states return through mul_return_mul_q.  The
  // decimal engine is sequential and not latency-critical.
  logic [79:0]  mul_lo_q;
  logic [3:0]   mul_carry_q;
  logic         mul_return_mul_q;   // 0 = S_REAL_EXP, 1 = S_REAL_MUL
  logic [83:0]  mul_lo84_c;
  logic [83:0]  mul_hi84_c;
  logic [80:0]  mul_hi_sum_c;
  always_comb begin
    mul_lo84_c = ({4'd0, calc_a[79:0]} << 3) +
                 ({4'd0, calc_a[79:0]} << 1);
    mul_hi84_c = ({4'd0, calc_a[159:80]} << 3) +
                 ({4'd0, calc_a[159:80]} << 1);
    mul_hi_sum_c = {1'b0, mul_hi84_c[79:0]} + {77'd0, mul_carry_q};
  end
  wire [4:0] real_emit_idx = real_base + real_dcount + 5'd1
                           - real_idx[4:0];
  wire [5:0] real_thresh = calc_base + {1'b0, (num_digits[4:0] - 5'd4)};
  wire [5:0] real_abs_c = (real_exp < 0) ? 6'(-real_exp) : 6'(real_exp);
  always_comb begin
    if (calc_neg_k)
      bcd_fin = bcd_round(bcd_in, calc_base[4:0],
                          bcd_digit(bcd_in, calc_base[4:0] - 5'd1) >= 4'd5);
    else
      bcd_fin = bcd_in;
  end
  always_comb bcd_hi = bcd_high(bcd_fin);
`ifdef BESM6_PRINT_NO_REAL
  // Reduced build: the whole sequential engine is removed with the rest of
  // the real formatter.  Formats 3/11 trap in S_INFO_DEC.
`endif

  // ITM -> GOST mapping (HostedPrintService.Print.cs ItmToGost).
  function automatic logic [7:0] itm_map(input logic [7:0] c);
    case (c)
      8'h00: itm_map = 8'h00;
      8'h01: itm_map = 8'h01;
      8'h02: itm_map = 8'h02;
      8'h03: itm_map = 8'h03;
      8'h04: itm_map = 8'h04;
      8'h05: itm_map = 8'h05;
      8'h06: itm_map = 8'h06;
      8'h07: itm_map = 8'h07;
      8'h08: itm_map = 8'h08;
      8'h09: itm_map = 8'h09;
      8'h0F: itm_map = G_SPACE;
      8'h20: itm_map = G_SPACE;
      8'h21: itm_map = 8'h1B;
      8'h22: itm_map = 8'h57;
      8'h23: itm_map = 8'h5A;
      8'h24: itm_map = 8'h58;
      8'h25: itm_map = 8'h16;
      8'h26: itm_map = 8'h0D;
      8'h27: itm_map = 8'h0E;
      8'h28: itm_map = 8'h4D;
      8'h29: itm_map = 8'h13;
      8'h2B: itm_map = 8'h17;
      8'h2C: itm_map = 8'h1E;
      8'h2D: itm_map = 8'h5E;
      8'h2E: itm_map = 8'h1F;
      8'h2F: itm_map = 8'h15;
      8'h30: itm_map = 8'h4A;
      8'h31: itm_map = 8'h0A;
      8'h32: itm_map = 8'h56;
      8'h33: itm_map = 8'h5B;
      8'h34: itm_map = 8'h1A;
      8'h35: itm_map = 8'h1F;
      8'h36: itm_map = 8'h18;
      8'h37: itm_map = 8'h0C;
      8'h38: itm_map = 8'h0B;
      8'h39: itm_map = 8'h51;
      8'h3A: itm_map = 8'h37;
      8'h3C: itm_map = 8'h1D;
      8'h3D: itm_map = 8'h1A;
      8'h3E: itm_map = 8'h12;
      8'h5E: itm_map = 8'h5C;
      8'h5F: itm_map = 8'h5D;
      8'h60: itm_map = 8'h11;
      8'h65: itm_map = 8'h53;
      8'h66: itm_map = 8'h1D;
      8'h67: itm_map = 8'h1E;
      8'h68: itm_map = 8'h0B;
      8'h6A: itm_map = 8'h1C;
      8'h79: itm_map = 8'h19;
      8'h7D: itm_map = 8'h24;
      8'h81: itm_map = 8'h33;
      8'h83: itm_map = 8'h2E;
      8'h85: itm_map = 8'h2A;
      8'h87: itm_map = 8'h2F;
      8'h89: itm_map = 8'h2B;
      8'h8B: itm_map = 8'h34;
      8'h8D: itm_map = 8'h22;
      8'h8F: itm_map = 8'h2D;
      8'h91: itm_map = 8'h24;
      8'h93: itm_map = 8'h28;
      8'h95: itm_map = 8'h32;
      8'h97: itm_map = 8'h20;
      8'h99: itm_map = 8'h31;
      8'h9B: itm_map = 8'h2C;
      8'h9D: itm_map = 8'h23;
      8'h9F: itm_map = 8'h21;
      8'hA1: itm_map = 8'h27;
      8'hA3: itm_map = 8'h39;
      8'hA5: itm_map = 8'h25;
      8'hA7: itm_map = 8'h35;
      8'hA9: itm_map = 8'h36;
      8'hAB: itm_map = 8'h26;
      8'hAD: itm_map = 8'h37;
      8'hAF: itm_map = 8'h29;
      8'hB1: itm_map = 8'h30;
      8'hB3: itm_map = 8'h38;
      8'hB5: itm_map = 8'h02;
      8'hB7: itm_map = 8'h03;
      8'hB9: itm_map = 8'h01;
      8'hBB: itm_map = 8'h00;
      8'hBD: itm_map = 8'h07;
      8'hBF: itm_map = 8'h06;
      8'hC1: itm_map = 8'h05;
      8'hC3: itm_map = 8'h04;
      8'hC5: itm_map = 8'h09;
      8'hC7: itm_map = 8'h08;
      default: itm_map = G_SPACE;
    endcase
  endfunction

  function automatic logic [7:0] instr_char(input logic [23:0] cmd,
                                            input logic [4:0] idx);
    case (idx)
      5'd0:  instr_char = {7'd0, cmd[23]};
      5'd1:  instr_char = {5'd0, cmd[22:20]};
      5'd2:  instr_char = G_SPACE;
      5'd3:  instr_char = cmd[21] ? {6'd0, cmd[19:18]} : {7'd0, cmd[18]};
      5'd4:  instr_char = {5'd0, cmd[17:15]};
      5'd5:  instr_char = cmd[21] ? G_SPACE : {5'd0, cmd[14:12]};
      5'd6:  instr_char = cmd[21] ? {5'd0, cmd[14:12]} : G_SPACE;
      5'd7:  instr_char = {5'd0, cmd[11:9]};
      5'd8:  instr_char = {5'd0, cmd[8:6]};
      5'd9:  instr_char = {5'd0, cmd[5:3]};
      5'd10: instr_char = {5'd0, cmd[2:0]};
      default: instr_char = G_SPACE;
    endcase
  endfunction

  task automatic ds_advance();
    if (ds_idx == 3'd5) begin
      ds_idx       <= 3'd0;
      ds_word_addr <= (ds_word_addr + 15'd1) & 15'h7FFF;
      ds_valid     <= 1'b0;
    end else begin
      ds_idx <= ds_idx + 3'd1;
    end
  endtask

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state       <= S_IDLE;
      ctl_base    <= 15'd0;
      ctl_addr    <= 15'd0;
      data_ptr    <= 15'd0;
      end_addr    <= 15'd0;
      mem_addr_r  <= 15'd0;
      mem_ret     <= S_IDLE;
      ptr_word    <= 48'd0;
      info_word   <= 48'd0;
      cur_word    <= 48'd0;
      start_reg   <= 4'd0;
      end_reg     <= 4'd0;
      start_addr  <= 15'd0;
      flags       <= 5'd0;
      fmt         <= 7'd0;
      offset      <= 7'd0;
      digits      <= 7'd0;
      width       <= 7'd0;
      rep_cnt     <= 7'd0;
      finish_bit  <= 1'b0;
      skip_field  <= 3'd0;
      prev_ptr    <= 15'd0;
      flush_resume <= S_IDLE;
      pending_ch  <= 8'd0;
      put_cont    <= S_IDLE;
      ds_mode     <= 2'd0;
      num_mode    <= 2'd0;
      num_digits  <= 7'd0;
      done_o      <= 1'b0;
      finished_o  <= 1'b0;
      fn_req      <= 1'b0;
      fn_resume_q <= 1'b0;
      unsupported_o <= 1'b0;
      mem_req_o   <= 1'b0;
      mem_addr_o  <= 15'd0;
      char_o      <= 8'd0;
      char_we_o   <= 1'b0;
      do_done     <= 1'b0;
      for (int i = 0; i < 128; i = i + 1)
        lbuf[i] <= G_SPACE;
      line_high_q <= 8'd0;
      position    <= 8'd0;
      line_dirty  <= 1'b0;
      overprint   <= 1'b0;
      skip_lines  <= 0;
      line_count  <= 0;
      ds_valid    <= 1'b0;
      ds_word     <= 48'd0;
      ds_idx      <= 3'd0;
      ds_word_addr<= 15'd0;
      g_last      <= G_SPACE;
      g_param     <= 2'd0;
      g_rep       <= 8'd0;
      g_space_only<= 1'b1;
      num_left    <= 7'd0;
      num_idx     <= 5'd0;
      w64         <= 64'd0;
      num_word    <= 48'd0;
      fl_idx      <= 8'd0;
      fl_limit    <= 8'd0;
      flush_keep  <= 1'b0;
      put_save    <= 8'd0;
      real_dcount <= 5'd0;
      real_exp    <= 8'sd0;
      real_neg    <= 1'b0;
      real_idx    <= 6'd0;
      real_bcd    <= 80'd0;
      real_base   <= 5'd0;
      calc_a      <= 160'd0;
      mul_lo_q    <= 80'd0;
      mul_carry_q <= 4'd0;
      mul_return_mul_q <= 1'b0;
      calc_i      <= 8'sd0;
      calc_de     <= 8'sd0;
      calc_m      <= 7'd0;
      calc_base   <= 6'd0;
      calc_neg_k  <= 1'b0;
      bcd_in      <= 64'd0;
      bcd_shift   <= 64'd0;
      bcd_cnt     <= 6'd0;
    end else begin
      done_o        <= 1'b0;
      finished_o    <= 1'b0;
      unsupported_o <= 1'b0;
      char_we_o     <= 1'b0;
      char_o        <= 8'd0;

      if (clear_i) begin
        state      <= S_IDLE;
        mem_req_o  <= 1'b0;
        position   <= 8'd0;
        line_dirty <= 1'b0;
        overprint  <= 1'b0;
        skip_lines <= 0;
        line_count <= 0;
        flush_keep <= 1'b0;
        fn_req     <= 1'b0;
        fn_resume_q <= 1'b0;
        for (int i = 0; i < 128; i = i + 1)
          lbuf[i] <= G_SPACE;
        line_high_q <= 8'd0;
      end else begin
        case (state)
          S_IDLE: begin
            if (finish_now_i) begin
              // Machine-stop E64Finish without a *64 call.  S_FINAL emits the
              // pending dirty line (through the skip/separator path) and
              // S_FINAL2 adds the trailing record marker, exactly like the
              // finish_i = 1 tail of a call.  start_i wins if both coincide:
              // a stop pulse must follow the last call, not pre-empt it.
              fn_req <= 1'b1;
              fn_resume_q <= finish_resume_i;
              state  <= S_FINAL;
            end else if (start_i) begin
              if (opcode_i != C_S64) begin
                unsupported_o <= 1'b1;
                state <= S_IDLE;
              end else begin
                ctl_base <= (m14_i != 15'd0) ? m14_i : ea_i;
                mem_addr_r <= (m14_i != 15'd0) ? m14_i : ea_i;
                mem_ret <= S_PTR_DEC;
                // skip_lines / line_count belong to the print lifecycle, not
                // to a single *64 call: they survive across calls and are
                // reset by clear_i or by E64Finish (see S_FINAL2).
                state   <= S_MREQ;
              end
            end
          end

          S_MREQ: begin
            mem_req_o  <= 1'b1;
            mem_addr_o <= mem_addr_r;
            state      <= S_MWAIT;
          end

          S_MWAIT: begin
            if (mem_ready_i) begin
              cur_word  <= mem_rdata_i;
              mem_req_o <= 1'b0;
              state     <= mem_ret;
            end else begin
              mem_req_o <= 1'b1;
            end
          end

          S_PTR_DEC: begin
            ptr_word  <= cur_word;
            start_reg <= cur_word[47:44];
            start_addr<= cur_word[38:24];
            end_reg   <= cur_word[23:20];
            end_addr  <= cur_word[14:0];
            flags     <= cur_word[43:39];
            if (ptr_start_addr == 15'd0) begin
              unsupported_o <= 1'b1;
              state <= S_IDLE;
            end else begin
              data_ptr <= ptr_start_addr;
              end_addr <= (ptr_end_addr <= ptr_start_addr) ? 15'd0
                                                           : ptr_end_addr;
              if (cur_word[42]) begin
                // Dubna raw mode (flags & 010).
                ds_mode      <= DSM_DUB;
                ds_word_addr <= ptr_start_addr;
                ds_idx       <= 3'd0;
                ds_valid     <= 1'b0;
                g_last       <= G_SPACE;
                g_param      <= 2'd0;
                state        <= S_DS_FETCH;
              end else begin
                ctl_addr   <= ctl_base + 15'd1;
                mem_addr_r <= ctl_base + 15'd1;
                mem_ret    <= S_INFO_DEC;
                state      <= S_MREQ;
              end
            end
          end

          S_INFO_DEC: begin
            info_word   <= cur_word;
            fmt         <= {3'd0, cur_word[47:44]};
            offset      <= cur_word[42:36];
            digits      <= cur_word[30:24];
            finish_bit  <= cur_word[23];
            skip_field  <= cur_word[22:20];
            width       <= cur_word[18:12];
            rep_cnt      <= cur_word[6:0];
            position    <= {1'b0, cur_word[42:36]};
            prev_ptr      <= data_ptr;
            case (cur_word[47:44])
              4'd0, 4'd8: begin
                ds_mode      <= DSM_GOST;
                ds_word_addr <= data_ptr;
                ds_idx       <= 3'd0;
                ds_valid     <= 1'b0;
                g_last       <= G_SPACE;
                g_param      <= 2'd0;
                state        <= S_DS_FETCH;
              end
              4'd1, 4'd5, 4'd9, 4'd13: begin
                num_mode    <= 2'd2;
                num_digits  <= 7'd23;
                state       <= S_NUM_FETCH;
              end
              4'd2, 4'd10: begin
                num_mode    <= 2'd0;
                num_digits  <= (cur_word[30:24] > 16) ? 16 : cur_word[30:24];
                state       <= S_NUM_FETCH;
              end
              4'd3, 4'd11: begin
`ifdef BESM6_PRINT_NO_REAL
                // Reduced print build: the 192-bit decimal real formatter is
                // not synthesized.  Real formats (3/11) are an explicit
                // unsupported trap instead of silent wrong text.
                unsupported_o <= 1'b1;
                state <= S_IDLE;
`else
                num_mode   <= 2'd3;
                num_digits <= (cur_word[30:24] < 4) ? 4 :
                              ((cur_word[30:24] > 20) ? 20 : cur_word[30:24]);
                state      <= S_NUM_FETCH;
`endif
              end
              4'd4, 4'd12: begin
                ds_mode      <= DSM_ITM;
                ds_word_addr <= data_ptr;
                ds_idx       <= 3'd0;
                ds_valid     <= 1'b0;
                g_last       <= G_SPACE;
                g_param      <= 2'd0;
                state        <= S_DS_FETCH;
              end
              4'd6, 4'd7, 4'd14, 4'd15: begin
                num_mode    <= 2'd1;
                num_digits  <= (cur_word[30:24] > 12) ? 12 : cur_word[30:24];
                state       <= S_NUM_FETCH;
              end
              default: begin
                unsupported_o <= 1'b1;
                state <= S_IDLE;
              end
            endcase
          end

          // ── byte-stream formats ───────────────────────────────────────
          S_DS_FETCH: begin
            if (ds_word_addr == 15'd0) begin
              data_ptr <= 15'd0;
              state    <= S_AFTER;
            end else if (end_addr != 15'd0 &&
                         ds_word_addr == ((end_addr + 15'd1) & 15'h7FFF)) begin
              data_ptr <= ds_word_addr;
              state    <= S_AFTER;
            end else if (ds_idx == 3'd0 && !ds_valid) begin
              mem_addr_r <= ds_word_addr;
              mem_ret    <= S_DS_HAVE;
              state      <= S_MREQ;
            end else begin
              state <= S_DS_PROC;
            end
          end

          S_DS_HAVE: begin
            ds_word  <= cur_word;
            ds_valid <= 1'b1;
            state    <= S_DS_FETCH;
          end

          S_DS_PROC: begin
            // cur byte = ds_word >> (40 - 8*ds_idx)
            if (ds_mode == DSM_GOST) begin
              if (g_param == 2'd1) begin
                position <= {1'b0, ds_byte[6:0]};
                g_param  <= 2'd0;
                ds_advance();
                state <= S_DS_FETCH;
              end else if (g_param == 2'd2) begin
                g_rep   <= ds_byte;
                g_param <= 2'd0;
                ds_advance();
                state <= S_GREP;
              end else begin
                g_param <= 2'd0;
                if (ds_byte == G_EOF || ds_byte == G_END_INFO ||
                    ds_byte == G_EOF99) begin
                  // BytePointer.Get() consumes the terminator before C# tests
                  // ByteIndex; even a marker in byte 0 advances to next word.
                  data_ptr <= (ds_word_addr + 15'd1) & 15'h7FFF;
                  ds_advance();
                  state <= S_AFTER;
                end else if (position >= 8'd128) begin
                  // HostedPrintService.E64Gost: at the 129th cell the line is
                  // emitted before the next byte (including control bytes) is
                  // interpreted.  Re-enter S_DS_PROC with the byte still here.
                  flush_resume <= S_DS_PROC;
                  flush_keep   <= 1'b0;
                  state        <= S_FLUSH_SEP;
                end else begin
                  case (ds_byte)
                    G_CR, G_NEWLINE: begin
                      // dirty && !overprint -> E64EmitLine(); always
                      // E64EmitLine() again, so a completed-but-unflushed
                      // line is followed by a blank record.
                      ds_advance();
                      if (line_dirty && !overprint) begin
                        flush_resume <= S_CR2;
                      end else begin
                        flush_resume <= S_DS_FETCH;
                      end
                      flush_keep <= 1'b0;
                      state      <= S_FLUSH_SEP;
                    end
                    G_NEWPAGE: begin
                      ds_advance();
                      if (line_dirty) begin
                        flush_resume <= S_NP2;
                        flush_keep   <= 1'b0;
                        state        <= S_FLUSH_SEP;
                      end else begin
                        state <= S_NP2;
                      end
                    end
                    G_NULL, G_NULL2: begin
                      ds_advance();
                      state <= S_DS_FETCH;
                    end
                    G_SET_POS, G_SET_POS2: begin
                      g_param <= 2'd1;
                      ds_advance();
                      state <= S_DS_FETCH;
                    end
                    G_EOLN, G_REPEAT: begin
                      g_param      <= 2'd2;
                      g_space_only <= 1'b1;
                      ds_advance();
                      state <= S_DS_FETCH;
                    end
                    G_OVERPR: begin
                      // C#: overprint = true; goto space case, which also
                      // resets lastCh to G_SPACE before E64PutChar.
                      overprint  <= 1'b1;
                      g_last     <= G_SPACE;
                      pending_ch <= G_SPACE;
                      put_cont   <= S_DS_FETCH;
                      ds_advance();
                      state <= S_PUT;
                    end
                    G_SPACE, G_SPACE2, G_SPACE3: begin
                      g_last     <= G_SPACE;
                      pending_ch <= G_SPACE;
                      put_cont   <= S_DS_FETCH;
                      ds_advance();
                      state <= S_PUT;
                    end
                    default: begin
                      g_last     <= ds_byte;
                      pending_ch <= ds_byte;
                      put_cont   <= S_DS_FETCH;
                      ds_advance();
                      state <= S_PUT;
                    end
                  endcase
                end
              end
            end else if (ds_mode == DSM_ITM) begin
              if (g_param == 2'd3) begin
                g_rep        <= ds_byte & 8'h0F;
                g_space_only <= 1'b0;   // ITM repeat always writes lastCh
                g_param      <= 2'd0;
                ds_advance();
                state <= S_GREP;
              end else begin
                case (ds_byte)
                  8'h60: begin
                    data_ptr <= (ds_idx != 3'd0) ? (ds_word_addr + 15'd1)
                                                 : ds_word_addr;
                    ds_advance();
                    state <= S_AFTER;
                  end
                  8'h20: begin
                    pending_ch <= G_SPACE;
                    put_cont   <= S_DS_FETCH;
                    ds_advance();
                    state <= S_PUT;
                  end
                  8'h7B: begin
                    g_param <= 2'd3;
                    ds_advance();
                    state <= S_DS_FETCH;
                  end
                  default: begin
                    g_last     <= itm_map(ds_byte);
                    pending_ch <= itm_map(ds_byte);
                    put_cont   <= S_DS_FETCH;
                    ds_advance();
                    state <= S_PUT;
                  end
                endcase
              end
            end else begin // DSM_DUB
              if (ds_byte == 8'h7E) begin
                data_ptr <= ds_word_addr;
                ds_advance();
                flush_resume <= S_AFTER;
                flush_keep   <= 1'b0;
                state        <= S_FLUSH_SEP;
              end else if (ds_byte >= 8'h80) begin
                g_rep        <= (ds_byte - 8'h7F);
                g_last       <= G_SPACE;
                g_space_only <= 1'b1;
                ds_advance();
                state <= S_GREP;
              end else if (ds_byte < 8'h60) begin
                pending_ch <= ds_byte;
                put_cont   <= S_DS_FETCH;
                ds_advance();
                state <= S_PUT;
              end else begin
                ds_advance();
                state <= S_DS_FETCH;
              end
            end
          end

          S_NP2: begin
            // C#: E64PutChar(G_SPACE) runs BEFORE _e64SkipLines = -1, so a
            // full-line emit inside the put still uses the previous separator.
            pending_ch <= G_SPACE;
            put_cont   <= S_NP3;
            state      <= S_PUT;
          end

          S_NP3: begin
            skip_lines <= -1;
            state      <= S_DS_FETCH;
          end

          S_GREP: begin
            if (g_rep == 8'd0) begin
              state <= S_DS_FETCH;
            end else if (position >= 8'd128) begin
              flush_resume <= S_GREP;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else if (g_space_only &&
                         (lbuf[position[6:0]] != G_SPACE)) begin
              // EOLN/REPEAT: an occupied cell is not overwritten, the cursor
              // only advances.
              position <= position + 8'd1;
              state    <= S_GREPD;
            end else begin
              pending_ch <= g_last;
              put_cont   <= S_GREPD;
              state      <= S_PUT;
            end
          end

          S_GREPD: begin
            g_rep <= g_rep - 8'd1;
            if (g_rep <= 8'd1)
              state <= S_DS_FETCH;
            else
              state <= S_GREP;
          end

          // ── numeric formats ───────────────────────────────────────────
          S_NUM_FETCH: begin
            if (data_ptr == 15'd0) begin
              state <= S_AFTER;
            end else if (end_addr != 15'd0 &&
                         data_ptr == ((end_addr + 15'd1) & 15'h7FFF)) begin
              state <= S_AFTER;
            end else begin
              mem_addr_r <= data_ptr;
              mem_ret    <= S_NUM_HAVE;
              state      <= S_MREQ;
            end
          end

          S_NUM_HAVE: begin
            num_word <= cur_word;
            data_ptr <= (data_ptr + 15'd1) & 15'h7FFF;
            state    <= S_NUM_SETUP;
          end

          S_NUM_SETUP: begin
            if (num_mode == 2'd2) begin
              num_left <= 7'd23;
              num_idx  <= 5'd0;
              state    <= S_NUM_EMIT;
            end else if (num_mode == 2'd0) begin
              w64      <= ({16'd0, num_word} << (64 - num_digits * 3));
              num_left <= num_digits;
              state    <= S_NUM_EMIT;
            end else if (num_mode == 2'd1) begin
              w64      <= ({16'd0, num_word} << (64 - num_digits * 4));
              num_left <= num_digits;
              state    <= S_NUM_EMIT;
            end else begin
              // Real format (3/11).  v == 0 and the 0x010000000000
              // representation produce all-zero digits; the historical code
              // skips the whole normalizer for those two words.
              real_dcount <= num_digits[4:0] - 5'd4;
              real_idx    <= 6'd0;
              num_left    <= num_digits + 7'd2;
              if (num_word == 48'd0 || num_word == 48'h010000000000) begin
                real_neg  <= num_word[40] && (num_word != 48'd0);
                real_exp  <= 8'sd0;
                real_bcd  <= 80'd0;
                real_base <= 5'd0;
                state     <= S_NUM_EMIT;
              end else begin
                real_neg <= num_word[40];
                calc_a   <= P20_160;
                calc_i   <= -8'sd20;
                calc_de  <= -8'sd20;
                state    <= S_REAL_EXP;
              end
            end
          end

          // ---- sequential real-number engine --------------------------------
          S_REAL_EXP: begin
            // de = largest i in [-20,19] with v >= P20*10^(i+20).
            if (real_v_ge_c)
              calc_de <= calc_i;
            if (calc_i == 8'sd19) begin
              // calc_a is not used after the exponent search; skip the last
              // multiply and go straight to the k selection.
              state <= S_REAL_K;
            end else begin
              calc_i <= calc_i + 8'sd1;
              mul_return_mul_q <= 1'b0;
              state <= S_REAL_M10L;
            end
          end

          S_REAL_M10L: begin
            // Low 80 bits of a*10 and the 4-bit carry into the high half.
            mul_lo_q    <= mul_lo84_c[79:0];
            mul_carry_q <= mul_lo84_c[83:80];
            state       <= S_REAL_M10H;
          end

          S_REAL_M10H: begin
            // High 80 bits of a*10 plus the carry; 160-bit overflow is
            // discarded exactly like the original 160-bit add.
            calc_a <= {mul_hi_sum_c[79:0], mul_lo_q};
            state  <= mul_return_mul_q ? S_REAL_MUL : S_REAL_EXP;
          end

          S_REAL_K: begin
            real_exp <= calc_de + 8'sd1;
            if ($signed({1'b0, num_digits}) - 8'sd5 - calc_de >= 0) begin
              // k >= 0: multiply v by 10^k, then round p/2^96.
              calc_neg_k <= 1'b0;
              calc_m     <= 7'($signed({1'b0, num_digits}) - 8'sd5 - calc_de);
              calc_base  <= 6'd0;
              calc_a     <= real_v_c;
              state      <= S_REAL_MUL;
            end else begin
              // k < 0: w = v>>96; drop m=-k low decimal digits of w.
              calc_neg_k <= 1'b1;
              calc_base  <= 6'(8'sd5 - $signed({1'b0, num_digits}) + calc_de);
              bcd_in     <= 80'd0;
              bcd_shift  <= real_v_c[159:96];
              bcd_cnt    <= 6'd0;
              state      <= S_REAL_BCD;
            end
          end

          S_REAL_MUL: begin
            if (calc_m == 7'd0) begin
              // q = round(p / 2^96); p < 2^160 so q fits in 64 bits.
              bcd_in    <= 80'd0;
              bcd_shift <= real_q_c[63:0];
              bcd_cnt   <= 6'd0;
              state     <= S_REAL_BCD;
            end else begin
              calc_m <= calc_m - 7'd1;
              mul_return_mul_q <= 1'b1;
              state <= S_REAL_M10L;
            end
          end

          S_REAL_BCD: begin
            // Shared double-dabble: 64 input bits -> 20 BCD digits.
            bcd_in    <= (bcd_add3(bcd_in) << 1) | {79'd0, bcd_shift[63]};
            bcd_shift <= {bcd_shift[62:0], 1'b0};
            if (bcd_cnt == 6'd63)
              state <= S_REAL_FIN;
            else
              bcd_cnt <= bcd_cnt + 6'd1;
          end

          S_REAL_FIN: begin
            // bcd_fin/bcd_hi are the combinational round-up result.
            real_bcd <= bcd_fin;
            if (bcd_hi[5] && ({1'b0, bcd_hi[4:0]} >= real_thresh)) begin
              // d >= 10^(digits-4): drop the lowest digit, bump exponent.
              real_base <= calc_base[4:0] + 5'd1;
              real_exp  <= real_exp + 8'sd1;
            end else begin
              real_base <= calc_base[4:0];
            end
            state <= S_NUM_EMIT;
          end

          S_NUM_EMIT: begin
            if (num_left == 7'd0) begin
              state <= S_NUM_ADV;
            end else begin
              num_left <= num_left - 7'd1;
              put_cont <= S_NUM_EMIT;
              if (num_mode == 2'd0) begin
                pending_ch <= {5'd0, w64[63:61]};
                w64        <= w64 << 3;
              end else if (num_mode == 2'd1) begin
                pending_ch <= (w64[63:60] < 4'd10) ? {4'd0, w64[63:60]}
                                                   : (8'h20 + {4'd0, w64[63:60]} - 8'd10);
                w64        <= w64 << 4;
              end else if (num_mode == 2'd2) begin
                if (num_idx == 5'd11) begin
                  pending_ch <= G_SPACE;
                end else if (num_idx < 5'd11) begin
                  pending_ch <= instr_char(num_word[47:24], num_idx);
                end else begin
                  pending_ch <= instr_char(num_word[23:0], num_idx - 5'd12);
                end
                num_idx <= num_idx + 5'd1;
              end else begin
                // real number: space, sign, digits, ⏨, exponent
                if (real_idx == 6'd0) begin
                  pending_ch <= G_SPACE;
                end else if (real_idx == 6'd1) begin
                  pending_ch <= real_neg ? 8'h0B : 8'h0A;
                end else if (real_idx < (2 + real_dcount)) begin
                  pending_ch <= {4'd0, bcd_digit(real_bcd, real_emit_idx)};
                end else if (real_idx == (2 + real_dcount)) begin
                  pending_ch <= 8'h10;
                end else if (real_idx == (3 + real_dcount)) begin
                  pending_ch <= (real_exp >= 0) ? 8'h0A : 8'h0B;
                end else if (real_idx == (4 + real_dcount)) begin
                  pending_ch <= 8'((real_abs_c / 10) % 10);
                end else begin
                  pending_ch <= 8'(real_abs_c % 10);
                end
                real_idx <= real_idx + 6'd1;
              end
              state <= S_PUT;
            end
          end

          S_NUM_ADV: begin
            if (rep_cnt == 7'd0) begin
              if (num_mode == 2'd0) begin
                state <= S_AFTER;
              end else if (end_addr != 15'd0 && data_ptr <= end_addr) begin
                rep_cnt       <= 7'd1;
                flush_resume  <= S_NUM_FETCH;
                flush_keep    <= 1'b0;
                state         <= S_FLUSH_SEP;
              end else begin
                state <= S_AFTER;
              end
            end else begin
              rep_cnt <= rep_cnt - 7'd1;
              if (num_mode == 2'd2) begin
                if (width > 7'd23)
                  position <= position + (width - 7'd23);
              end else if (num_mode == 2'd3) begin
                if (width > (num_digits + 7'd2))
                  position <= position + (width - num_digits - 7'd2);
              end else if (width > num_digits) begin
                position <= position + (width - num_digits);
              end
              state <= S_NUM_FETCH;
            end
          end

          // ── info-list control ─────────────────────────────────────────
          S_AFTER: begin
            if (end_addr != 15'd0 && data_ptr != 15'd0 &&
                data_ptr == prev_ptr) begin
              state <= S_CALL_END;
            end else if (finish_bit) begin
              if (end_addr != 15'd0 && data_ptr <= end_addr) begin
                // re-apply the same info entry
                mem_addr_r <= ctl_addr;
                mem_ret    <= S_INFO_DEC;
                state      <= S_MREQ;
              end else begin
                // HostedPrintService.E64Full finish block.  The skip field is
                // applied AFTER the line emit, because the emit itself resets
                // _e64SkipLines to 1.
                if (position != 8'd0) begin
                  if (!overprint && (line_dirty || (skip_field != 3'd0))) begin
                    flush_resume <= S_FIN_SKIP;
                    flush_keep   <= 1'b0;
                    state        <= S_FLUSH_SEP;
                  end else begin
                    line_dirty <= 1'b1;
                    overprint  <= 1'b0;
                    state      <= S_FIN_SKIP;
                  end
                end else begin
                  state <= S_FIN_SKIP;
                end
              end
            end else if (end_addr != 15'd0 && data_ptr > end_addr) begin
              flush_resume <= S_CALL_END;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else begin
              ctl_addr   <= ctl_addr + 15'd1;
              mem_addr_r <= ctl_addr + 15'd1;
              mem_ret    <= S_INFO_DEC;
              state      <= S_MREQ;
            end
          end

          S_FIN_SKIP: begin
            if (skip_field != 3'd0)
              skip_lines <= {29'd0, skip_field} + 32'd1;
            state <= S_CALL_END;
          end

          // End of the *64 descriptor walk.  finish_i = 1 reproduces the old
          // per-call E64Finish; finish_i = 0 ends the call like E64Full does
          // and leaves the line buffer for the next call / final finish.
          S_CALL_END: begin
            if (finish_i)
              state <= S_FINAL;
            else
              state <= S_DONE;
          end

          // ── character output / line buffer ────────────────────────────
          S_PUT: begin
            if (position >= 8'd128) begin
              // E64PutChar: position >= E64_LINE_WIDTH -> E64EmitLine() first,
              // then retry the same character on the fresh line.
              flush_resume <= S_PUT;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else if (pending_ch == G_SPACE) begin
              position <= position + 8'd1;
              state    <= put_cont;
            end else if (line_dirty && !overprint) begin
              // A completed line is pending: E64EmitLine(), then restore the
              // saved position and write the new character there.
              put_save     <= position;
              flush_resume <= S_PUT_REST;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else if (overprint && (lbuf[position[6:0]] != G_SPACE)) begin
              // Overprint on an occupied cell: E64FlushLine(); output("\\");
              // the cursor and the overprint flag survive the flush.
              flush_resume <= S_PUT_BS;
              flush_keep   <= 1'b1;
              state        <= S_FLUSH_SEP;
            end else begin
              lbuf[position[6:0]] <= pending_ch;
              if (({1'b0, position[6:0]} + 8'd1) > line_high_q)
                line_high_q <= {1'b0, position[6:0]} + 8'd1;
              position <= position + 8'd1;
              state    <= put_cont;
            end
          end

          S_PUT_REST: begin
            lbuf[put_save[6:0]] <= pending_ch;
            if (({1'b0, put_save[6:0]} + 8'd1) > line_high_q)
              line_high_q <= {1'b0, put_save[6:0]} + 8'd1;
            position <= put_save + 8'd1;
            state    <= put_cont;
          end

          S_PUT_BS: begin
            // _output("\\") bypasses the GOST codec in C#; the raw stream
            // carries the ASCII backslash byte here.
            char_o    <= 8'h5C;
            char_we_o <= 1'b1;
            lbuf[position[6:0]] <= pending_ch;
            if (({1'b0, position[6:0]} + 8'd1) > line_high_q)
              line_high_q <= {1'b0, position[6:0]} + 8'd1;
            position  <= position + 8'd1;
            state     <= put_cont;
          end

          S_CR2: begin
            // Second E64EmitLine() of the CR/NEWLINE handler.
            flush_resume <= S_DS_FETCH;
            flush_keep   <= 1'b0;
            state        <= S_FLUSH_SEP;
          end

          S_FLUSH_SEP: begin
            if (skip_lines > 0) begin
              char_o    <= 8'hFE;
              char_we_o <= 1'b1;
              skip_lines <= skip_lines - 1;
            end else if (skip_lines < 0) begin
              char_o    <= 8'hFD;
              char_we_o <= 1'b1;
              skip_lines <= 0;
            end else begin
              fl_limit <= line_high_q;
              fl_idx   <= 8'd0;
              state    <= S_FLUSH_CH;
            end
          end

          S_FLUSH_CH: begin
            if (fl_idx < fl_limit) begin
              char_o    <= lbuf[fl_idx[6:0]];
              char_we_o <= 1'b1;
              fl_idx    <= fl_idx + 8'd1;
            end else begin
              state <= S_FLUSH_END;
            end
          end

          S_FLUSH_END: begin
            for (int i = 0; i < 128; i = i + 1)
              lbuf[i] <= G_SPACE;
            line_high_q <= 8'd0;
            skip_lines <= 1;
            if (fl_limit != 8'd0)
              line_count <= line_count + 1;
            if (!flush_keep) begin
              position   <= 8'd0;
              overprint  <= 1'b0;
              line_dirty <= 1'b0;
            end
            state <= flush_resume;
          end

          S_FINAL: begin
            if (line_dirty) begin
              flush_resume <= S_FINAL2;
              flush_keep   <= 1'b0;
              state        <= S_FLUSH_SEP;
            end else begin
              state <= S_FINAL2;
            end
          end

          S_FINAL2: begin
            if (line_count > 0) begin
              char_o    <= 8'hFE;
              char_we_o <= 1'b1;
              line_count <= 0;
              // A machine-stop flush ends the record stream.  A mid-run E71
              // _finishPrint() resume keeps the separator debt C# leaves for
              // the next *64 record, producing the same blank line.
              skip_lines <= (fn_req && fn_resume_q) ? 32'd1 : 32'd0;
              state     <= S_FINAL_NL;
            end else begin
              if (fn_req && fn_resume_q)
                skip_lines <= 32'd1;
              state <= S_DONE;
            end
          end

          S_FINAL_NL: begin
            state <= S_DONE;
          end

          S_DONE: begin
            if (fn_req) begin
              finished_o <= 1'b1;
              fn_req     <= 1'b0;
            end
            done_o <= 1'b1;
            state  <= S_IDLE;
          end

          default: state <= S_IDLE;
        endcase
      end
    end
  end
endmodule

`endif  // BESM6_PRINT_SV
