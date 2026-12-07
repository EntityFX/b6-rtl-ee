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
  localparam logic [5:0] S_REAL_M10C0 = 6'd36;
  localparam logic [5:0] S_REAL_M10C1 = 6'd37;
  // Four-chunk BCD round-up: each 5-digit chunk registers its carry and the
  // next chunk consumes it one cycle later.  Print is not latency-critical, so
  // the extra cycles are free; the emitted bytes are unchanged.
  localparam logic [5:0] S_REAL_RND0  = 6'd38;
  localparam logic [5:0] S_REAL_RND1  = 6'd39;
  localparam logic [5:0] S_REAL_RND2  = 6'd40;
  localparam logic [5:0] S_REAL_RND3  = 6'd41;
  // Second cycle of one exponent-search step: the four per-chunk compare
  // results are registered in S_REAL_EXP and combined here, exactly like the
  // BCD round-up chunks.  This keeps the compare cone at 40 bits.
  localparam logic [5:0] S_REAL_EXP2  = 6'd42;
  // Remaining two 40-bit chunks of the four-chunk multiply-by-10.
  localparam logic [5:0] S_REAL_M10C2 = 6'd43;
  localparam logic [5:0] S_REAL_M10C3 = 6'd44;
  // Two-cycle 64-bit q = round(p / 2^96) (low 32 bits + carry, then high 32).
  localparam logic [5:0] S_REAL_Q0    = 6'd45;
  localparam logic [5:0] S_REAL_Q1    = 6'd46;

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

  `include "services/print/besm6_print_decimal_functions.svh"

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
  // No 192-bit multiplier, divider or modulo remains.  The wide operators are a
  // four-cycle 160-bit multiply-by-10 (four registered 40-bit chunks with a
  // carry between them) and a two-cycle compare (four parallel 40-bit chunk
  // compares, then a registered lexicographic combine); both are reused across
  // the exponent search and the k multiplications.  The extra cycles are free
  // because this engine is sequential and not latency-critical.
  // The pow10_192/dec_scale functions stay for the legacy testbench reference
  // but are not instantiated in this path.
  localparam logic [159:0] P20_160 = 160'h2f394219; // round(2^96/10^20)

  `include "services/print/besm6_print_bcd_functions.svh"

  logic [4:0]  real_dcount;
  logic signed [7:0] real_exp;
  logic        real_neg;
  logic [5:0]  real_idx;
  logic [79:0] real_bcd;
  logic [4:0]  real_base;

  // 160-bit v = |mantissa| << (exp-8) (or >> when exp < 8), matching the
  // original real_v_c computation exactly (including the exp<8 truncation).
  // num_word is stable for the whole number, so v is computed once in
  // S_NUM_SETUP and registered into real_v_q.  Keeping the sign-magnitude
  // negate + barrel shifter off the exponent-search comparator removes a
  // 41-cell ALU chain (plus the shifter glue) from a register-to-register
  // path; the register itself is a new, much shorter path boundary.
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
  logic [159:0] real_v_q;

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
  logic [5:0]   bcd_hi;
  // q = round(p / 2^96) = calc_a[159:96] + calc_a[95], of which only the low
  // 64 bits are used.  It is staged as two 32-bit halves (S_REAL_Q0/S_REAL_Q1)
  // so the adder chain is 32 bits instead of 65.
  logic [31:0]  real_q_lo_q;
  logic         real_q_carry_q;
  // The rounded word is assembled in real_bcd one 5-digit chunk per cycle
  // (S_REAL_RND0..S_REAL_RND3); bcd_carry_q carries between chunks.  bcd_high()
  // then reads the finished real_bcd in S_REAL_FIN.
  logic         bcd_carry_q;
  wire  [32:0]  real_q_lo33_c = {1'b0, calc_a[127:96]} + {32'd0, calc_a[95]};
  wire  [32:0]  real_q_hi33_c = {1'b0, calc_a[159:128]} +
                                {32'd0, real_q_carry_q};

  // Split 160-bit compare.  The old single-cycle lexicographic compare put
  // the high 80-bit half (plus the real_v_c negate/shift) on one 131-cell
  // register-to-register path.  Instead, four 40-bit chunks are compared in
  // parallel in S_REAL_EXP and their gt/eq results are registered; the next
  // cycle combines them high-chunk-first, consulting a lower chunk only when
  // every chunk above it is equal.  That is exactly v >= a, with a 40-cell
  // longest chain.  Chunk 3 is bits 159:120 (MSB), chunk 0 is bits 39:0.
  logic [3:0] real_ge_gt_q;
  logic [3:0] real_ge_eq_q;
  wire  [3:0] real_ge_gt_c;
  wire  [3:0] real_ge_eq_c;
  assign real_ge_gt_c = { (real_v_q[159:120] > calc_a[159:120]),
                          (real_v_q[119:80]  > calc_a[119:80]),
                          (real_v_q[79:40]   > calc_a[79:40]),
                          (real_v_q[39:0]    > calc_a[39:0]) };
  assign real_ge_eq_c = { (real_v_q[159:120] == calc_a[159:120]),
                          (real_v_q[119:80]  == calc_a[119:80]),
                          (real_v_q[79:40]   == calc_a[79:40]),
                          (real_v_q[39:0]    == calc_a[39:0]) };
  // Lexicographic combine of the registered chunk results.  The low chunk's
  // "greater or equal" is gt | eq; equal chunks never resolve the compare.
  wire real_v_ge_c =
      real_ge_gt_q[3] ||
      (real_ge_eq_q[3] && (real_ge_gt_q[2] ||
      (real_ge_eq_q[2] && (real_ge_gt_q[1] ||
      (real_ge_eq_q[1] && (real_ge_gt_q[0] || real_ge_eq_q[0]))))));

  // 160-bit x10 is four registered 40-bit chunks (S_REAL_M10C0..M10C3).  Each
  // chunk computes 10*a[40c+39:40c] (+ the carry from the chunk below), saves
  // its 40 result bits and registers the 4-bit carry for the next chunk.  The
  // completed word is written to calc_a in the last chunk; the chunk being
  // multiplied is still unmodified in calc_a.  The caller states return
  // through mul_return_mul_q.  The decimal engine is sequential and not
  // latency-critical.
  logic [39:0]  mul_r0_q;      // x10 result bits 39:0
  logic [39:0]  mul_r1_q;      // x10 result bits 79:40
  logic [39:0]  mul_r2_q;      // x10 result bits 119:80
  logic [3:0]   mul_carry_q;   // carry between 40-bit x10 chunks (0..9)
  logic         mul_return_mul_q;   // 0 = S_REAL_EXP, 1 = S_REAL_MUL
  logic [43:0]  mul_c0_44_c;
  logic [43:0]  mul_c1_44_c;
  logic [43:0]  mul_c2_44_c;
  logic [43:0]  mul_c3_44_c;
  always_comb begin
    mul_c0_44_c = ({4'd0, calc_a[39:0]} << 3) +
                  ({4'd0, calc_a[39:0]} << 1);
    mul_c1_44_c = ({4'd0, calc_a[79:40]} << 3) +
                  ({4'd0, calc_a[79:40]} << 1) +
                  {40'd0, mul_carry_q};
    mul_c2_44_c = ({4'd0, calc_a[119:80]} << 3) +
                  ({4'd0, calc_a[119:80]} << 1) +
                  {40'd0, mul_carry_q};
    mul_c3_44_c = ({4'd0, calc_a[159:120]} << 3) +
                  ({4'd0, calc_a[159:120]} << 1) +
                  {40'd0, mul_carry_q};
  end
  wire [4:0] real_emit_idx = real_base + real_dcount + 5'd1
                           - real_idx[4:0];
  wire [5:0] real_thresh = calc_base + {1'b0, (num_digits[4:0] - 5'd4)};
  wire [5:0] real_abs_c = (real_exp < 0) ? 6'(-real_exp) : 6'(real_exp);
  // Round-up control for the chunked BCD rounder.  calc_base is 1..24 for
  // reachable rounding cases (k < 0 implies digits < 24, so 5-digits+de <= 24);
  // any value above 20 means "no digit is rounded" and is clamped to 20, which
  // makes every chunk pass through unchanged (m >= 5 means "no digit is
  // rounded here").  Chunk c covers digits 5c..5c+4 of the 20-digit word; its
  // local m is the round position relative to the chunk (0 when the round
  // position lies below the chunk, so the incoming carry is added at the
  // chunk's first digit, and 5 when it lies above, so the chunk and the carry
  // pass through untouched).
  wire         bcd_rnd_en = calc_neg_k;
  wire [5:0]   bcd_base   = !bcd_rnd_en         ? 6'd20
                          : (calc_base > 6'd20) ? 6'd20 : calc_base;
  wire [4:0]   bcd_m0 = (bcd_base >= 6'd5)  ? 5'd5 : bcd_base[4:0];
  wire [4:0]   bcd_m1 = (bcd_base >= 6'd10) ? 5'd5
                      : (bcd_base >= 6'd5)  ? (bcd_base[4:0] - 5'd5) : 5'd0;
  wire [4:0]   bcd_m2 = (bcd_base >= 6'd15) ? 5'd5
                      : (bcd_base >= 6'd10) ? (bcd_base[4:0] - 5'd10) : 5'd0;
  wire [4:0]   bcd_m3 = (bcd_base >= 6'd20) ? 5'd5
                      : (bcd_base >= 6'd15) ? (bcd_base[4:0] - 5'd15) : 5'd0;
  wire         bcd_rup_c  = bcd_rnd_en &&
                            (bcd_digit(bcd_in, calc_base[4:0] - 5'd1) >= 4'd5);
  wire [20:0]  bcd_r0_round_c = bcd_round5(bcd_in[19:0],  bcd_m0, bcd_rup_c);
  wire [20:0]  bcd_r1_round_c = bcd_round5(bcd_in[39:20], bcd_m1, bcd_carry_q);
  wire [20:0]  bcd_r2_round_c = bcd_round5(bcd_in[59:40], bcd_m2, bcd_carry_q);
  wire [20:0]  bcd_r3_round_c = bcd_round5(bcd_in[79:60], bcd_m3, bcd_carry_q);
  always_comb bcd_hi = bcd_high(real_bcd);
`ifdef BESM6_PRINT_NO_REAL
  // Reduced build: the whole sequential engine is removed with the rest of
  // the real formatter.  Formats 3/11 trap in S_INFO_DEC.
`endif

  // ITM -> GOST mapping (HostedPrintService.Print.cs ItmToGost).
  `include "services/print/besm6_print_code_functions.svh"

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
      real_v_q    <= 160'd0;
      real_ge_gt_q <= 4'd0;
      real_ge_eq_q <= 4'd0;
      mul_r0_q    <= 40'd0;
      mul_r1_q    <= 40'd0;
      mul_r2_q    <= 40'd0;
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
      bcd_carry_q <= 1'b0;
      real_q_lo_q <= 32'd0;
      real_q_carry_q <= 1'b0;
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
          `include "services/print/besm6_print_decode_fsm.svh"

          // ── byte-stream formats ───────────────────────────────────────
          `include "services/print/besm6_print_stream_fsm.svh"

          `include "services/print/besm6_print_numeric_fsm.svh"

          // ── info-list control ─────────────────────────────────────────
          `include "services/print/besm6_print_finish_fsm.svh"

          // ── character output / line buffer ────────────────────────────
          `include "services/print/besm6_print_line_fsm.svh"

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
