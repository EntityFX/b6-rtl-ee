// besm6_math -- external math service for the BESM-6 *50..*56 extracodes.
//
// This is NOT part of the CPU and is not instantiated inside besm6_core.  It
// is an external service block behind the common service bus (see
// docs/extracode.md).  The dispatcher selects it for an extracode,
// supplies A/M14/R/EA, and multiplexes the memory handshake.
//
// Scope:
//   * besm6_fp_core implements the exact BESM-6 value operations
//     add/sub/mul/div/compare/floor/sqrt/negate on the 7-bit exponent +
//     41-bit two's-complement mantissa format.  Results are normalized to the
//     canonical 40-bit magnitude with the same overflow/underflow saturation
//     as harness.double_to_besm6 and were checked bit-exactly against the
//     Python oracle on random 48-bit words (tests/test_besm6_math.py).
//   * besm6_math implements the HostedMathService *50 dispatch table:
//     sqrt/floor (000/007), sin/cos/atan/asin/log/exp (001..006), parse 014,
//     decimal format 017, plotter page (066), DATE (067), CTIME / constant /
//     no-op subcommands, and the E51..E56 sub-dispatch.
//   * Elementary functions use a 192-bit fixed-point modulo/quadrant reducer,
//     a 60-iteration CORDIC for sin/cos/atan/asin, and range-reduced atanh /
//     Taylor series in BESM arithmetic for log/exp.  Observed accuracy on the
//     randomized oracle set is 0..2 ulp of the 40-bit mantissa (cos exact).
//   * E50 017 uses an integer decimal formatter (fixed or .NET-style
//     scientific, selected by the HostedMathService length rule) and writes
//     the result through the memory write port.  It matches the Python/C#
//     oracle on the committed vector set.
//   * E50 014/017 honour the M[1..15] source/destination register fields
//     through the m_flat_i bus (M0 is the constant zero).  An unconnected
//     m_flat_i reads as zero, which preserves the register-0-only behaviour
//     of older harnesses until the wrapper drives the bus.
//
// Limitations:
//   * E50 017 with destAddr=0 and destReg=0 targets address 0 (a write that
//     the machine ignores).  HostedMathService instead reuses the previous
//     format destination in that case; that sticky policy is not modelled.
//   * HostedMathService reads the 017 source word before testing width==0.
//     This block returns immediately for width 0 and skips that read; no
//     result differs because the word is not observable.
//   * R-register modes are part of BESM-6 math semantics, but the reachable
//     E50 path follows HostedMathService, which rounds via double_to_besm6 and
//     ignores R.  r_o/r_we_o therefore stay 0; no historical R rounding mode
//     is invented.
//   * DATE/CTIME read the `date_word_i` / `time_seconds_i` inputs supplied by
//     `besm6_rtc` (E50 067 and the CTIME/STIME subcommands).  A standalone
//     bench that leaves them unconnected sees the historical fixed
//     2024-07-04 date and zero elapsed time; no host wall clock is read.
`ifndef BESM6_MATH_SV
`define BESM6_MATH_SV

// ---------------------------------------------------------------------------
// Combinational BESM-6 floating core.
// ---------------------------------------------------------------------------
module besm6_fp_core (
  input  logic [47:0] a_i,
  input  logic [47:0] b_i,
  input  logic [2:0]  op_i,
  input  logic [5:0]  r_i,
  output logic [47:0] result_o,
  output logic        overflow_o,
  output logic        zero_o,
  output logic        negative_o,
  output logic        invalid_o
);
  localparam logic [2:0] FP_ADD   = 3'd0;
  localparam logic [2:0] FP_SUB   = 3'd1;
  localparam logic [2:0] FP_MUL   = 3'd2;
  localparam logic [2:0] FP_DIV   = 3'd3;
  localparam logic [2:0] FP_CMP   = 3'd4;
  localparam logic [2:0] FP_FLOOR = 3'd5;
  localparam logic [2:0] FP_SQRT  = 3'd6;
  localparam logic [2:0] FP_NEG   = 3'd7;

  localparam logic [47:0] OVF_POS = 48'hFEFFFFFFFFFF;
  localparam logic [47:0] OVF_NEG = 48'hFF0000000000;

  function automatic int hb82(input logic [81:0] v);
    logic [81:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[81:64]) begin h = h + 64; t = t >> 64; end
      if (|t[63:32]) begin h = h + 32; t = t >> 32; end
      if (|t[31:16]) begin h = h + 16; t = t >> 16; end
      if (|t[15:8])  begin h = h + 8;  t = t >> 8;  end
      if (|t[7:4])   begin h = h + 4;  t = t >> 4;  end
      if (|t[3:2])   begin h = h + 2;  t = t >> 2;  end
      if (t[1]) h = h + 1;
    end
    hb82 = h;
  endfunction

  function automatic int hb41(input logic [40:0] v);
    logic [40:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[40:32]) begin h = h + 32; t = t >> 32; end
      if (|t[31:16]) begin h = h + 16; t = t >> 16; end
      if (|t[15:8])  begin h = h + 8;  t = t >> 8;  end
      if (|t[7:4])   begin h = h + 4;  t = t >> 4;  end
      if (|t[3:2])   begin h = h + 2;  t = t >> 2;  end
      if (t[1]) h = h + 1;
    end
    hb41 = h;
  endfunction

  function automatic int hb176(input logic [175:0] v);
    logic [175:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[175:128]) begin h = h + 128; t = t >> 128; end
      if (|t[127:64])  begin h = h + 64;  t = t >> 64;  end
      if (|t[63:32])   begin h = h + 32;  t = t >> 32;  end
      if (|t[31:16])   begin h = h + 16;  t = t >> 16;  end
      if (|t[15:8])    begin h = h + 8;   t = t >> 8;   end
      if (|t[7:4])     begin h = h + 4;   t = t >> 4;   end
      if (|t[3:2])     begin h = h + 2;   t = t >> 2;   end
      if (t[1]) h = h + 1;
    end
    hb176 = h;
  endfunction

  function automatic logic [40:0] abs41(input logic [40:0] m);
    abs41 = m[40] ? (~m + 41'd1) : m;
  endfunction

  // Canonical encoder: r is a 40-bit magnitude with bit 39 set, except that a
  // negative value of exactly 2^39 is re-expressed as -2^40 with exponent-1
  // to match double_to_besm6.  er is a signed exponent.
  function automatic logic [47:0] b6_finish(input int er,
                                            input logic [40:0] r,
                                            input logic neg);
    logic [40:0] mag;
    logic [40:0] m;
    mag = r;
    if (mag == 41'd0)
      return 48'd0;
    if (neg && mag == (41'd1 << 39)) begin
      mag = (41'd1 << 40);
      er  = er - 1;
    end
    if (er < 0)
      return 48'd0;
    if (er > 127)
      return neg ? OVF_NEG : OVF_POS;
    m = neg ? (~mag + 41'd1) : mag;
    return ({41'd0, er[6:0]} << 41) | {7'd0, (m & 41'h1FFFFFFFFFF)};
  endfunction

  // Integer square root of an 82-bit value (restoring algorithm).
  function automatic logic [40:0] isqrt82(input logic [81:0] n);
    logic [40:0] root;
    logic [83:0] rem;
    logic [83:0] cand;
    root = 41'd0;
    rem  = 84'd0;
    for (int i = 40; i >= 0; i = i - 1) begin
      rem  = (rem << 2) | {82'd0, n[2 * i +: 2]};
      cand = ({43'd0, root} << 2) | 84'd1;
      if (rem >= cand) begin
        rem  = rem - cand;
        root = (root << 1) | 41'd1;
      end else begin
        root = (root << 1);
      end
    end
    isqrt82 = root;
  endfunction

  int                  ea, eb, er, d, sh, h, k, j;
  logic signed [175:0] aa, bb, ss, absS;
  logic [175:0]        magS, remS, roundBit;
  logic [40:0]         ra, rb, rr;
  logic [81:0]         prod;
  logic [81:0]         prodRem, thr82;
  logic [81:0]         num, quo, qrem;
  logic [81:0]         n82, tsq;
  logic [40:0]         root;
  logic [63:0]         mask64;
  logic                na, nb, nres;

  always @(*) begin
    result_o   = 48'd0;
    overflow_o = 1'b0;
    zero_o     = 1'b0;
    negative_o = 1'b0;
    invalid_o  = 1'b0;

    // Combinational intermediates have no state: initialize every one before
    // selecting an operation so unused branches cannot infer latches.
    er = 0; d = 0; sh = 0; h = 0; k = 0; j = 0;
    aa = '0; bb = '0; ss = '0; absS = '0;
    magS = '0; remS = '0; roundBit = '0; rr = '0;
    prod = '0; prodRem = '0; thr82 = '0;
    num = '0; quo = '0; qrem = '0; n82 = '0; tsq = '0;
    root = '0; mask64 = '0; nres = 1'b0;

    ea = {25'd0, a_i[47:41]};
    eb = {25'd0, b_i[47:41]};
    ra = a_i[40:0];
    rb = b_i[40:0];
    na = ra[40];
    nb = rb[40];

    case (op_i)
      // ------------------------------------------------------------------
      FP_ADD, FP_SUB: begin
        aa = $signed({{135{ra[40]}}, ra});
        bb = $signed({{135{rb[40]}}, rb});
        if (op_i == FP_SUB)
          bb = -bb;
        if (ea < eb) begin
          bb = bb <<< (eb - ea);
          er = ea;
        end else begin
          aa = aa <<< (ea - eb);
          er = eb;
        end
        ss   = aa + bb;
        absS = ss[175] ? -ss : ss;
        magS = absS;
        if (magS == 176'd0) begin
          result_o = 48'd0;
          zero_o   = 1'b1;
        end else begin
          h  = hb176(magS);
          sh = h - 39;
          rr = 41'd0;
          if (sh > 0) begin
            rr      = 41'(magS >> sh);
            remS    = magS & ((176'd1 << sh) - 176'd1);
            roundBit= (176'd1 << (sh - 1));
            if (remS >= roundBit) begin
              rr = rr + 41'd1;
              if (rr == (41'd1 << 40)) begin
                rr = rr >> 1;
                sh = sh + 1;
              end
            end
          end else begin
            rr = 41'(magS << (-sh));
          end
          result_o   = b6_finish(er + sh, rr, ss[175]);
          negative_o = ss[175];
          zero_o     = (result_o == 48'd0);
        end
      end
      // ------------------------------------------------------------------
      FP_MUL: begin
        if (ra == 41'd0 || rb == 41'd0) begin
          result_o = 48'd0;
          zero_o   = 1'b1;
        end else begin
          prod = abs41(ra) * abs41(rb);
          h    = hb82(prod);
          k    = h - 39;
          er   = ea + eb + h - 143;
          if (k > 0) begin
            rr      = 41'(prod >> k);
            prodRem = prod & ((82'd1 << k) - 82'd1);
            thr82   = (82'd1 << (k - 1));
            if (prodRem >= thr82) begin
              rr = rr + 41'd1;
              if (rr == (41'd1 << 40)) begin
                rr = rr >> 1;
                er = er + 1;
              end
            end
          end else begin
            rr = 41'(prod << (-k));
          end
          nres       = (ra[40] ^ rb[40]);
          result_o   = b6_finish(er, rr, nres);
          negative_o = nres;
          zero_o     = (result_o == 48'd0);
        end
      end
      // ------------------------------------------------------------------
      FP_DIV: begin
        if (rb == 41'd0 || ra == 41'd0) begin
          result_o = 48'd0;
          zero_o   = 1'b1;
        end else begin
          // Normalize both magnitudes to [2^39, 2^40).
          ea = {25'd0, a_i[47:41]};
          ra = abs41(a_i[40:0]);
          h  = hb41(ra);
          if (h < 39) begin
            ra = ra << (39 - h);
            ea = ea - (39 - h);
          end else if (h > 39) begin
            ra = ra >> (h - 39);
            ea = ea + (h - 39);
          end
          eb = {25'd0, b_i[47:41]};
          rb = abs41(b_i[40:0]);
          h  = hb41(rb);
          if (h < 39) begin
            rb = rb << (39 - h);
            eb = eb - (39 - h);
          end else if (h > 39) begin
            rb = rb >> (h - 39);
            eb = eb + (h - 39);
          end

          er = ea - eb + 64;
          if (ra >= rb) begin
            num = ({41'd0, ra} << 39);
            er  = er + 1;
          end else begin
            num = ({41'd0, ra} << 40);
          end
          quo  = num / {41'd0, rb};
          qrem = num % {41'd0, rb};
          if (({1'b0, qrem} << 1) >= {42'd0, rb}) begin
            quo = quo + 1;
            if (quo == (82'd1 << 40)) begin
              quo = quo >> 1;
              er  = er + 1;
            end
          end
          nres       = (na ^ nb);
          result_o   = b6_finish(er, quo[40:0], nres);
          negative_o = nres;
          zero_o     = (result_o == 48'd0);
        end
      end
      // ------------------------------------------------------------------
      FP_CMP: begin
        // result: 0 = equal, 1 = a < b, 2 = a > b.
        if (ra == 41'd0 && rb == 41'd0) begin
          result_o = 48'd0;
        end else if (ra == 41'd0) begin
          result_o = nb ? 48'd2 : 48'd1;
        end else if (rb == 41'd0) begin
          result_o = na ? 48'd1 : 48'd2;
        end else if (na != nb) begin
          result_o = na ? 48'd1 : 48'd2;
        end else begin
          ea = {25'd0, a_i[47:41]};
          ra = abs41(a_i[40:0]);
          h  = hb41(ra);
          if (h < 39) begin
            ra = ra << (39 - h);
            ea = ea - (39 - h);
          end else if (h > 39) begin
            ra = ra >> (h - 39);
            ea = ea + (h - 39);
          end
          eb = {25'd0, b_i[47:41]};
          rb = abs41(b_i[40:0]);
          h  = hb41(rb);
          if (h < 39) begin
            rb = rb << (39 - h);
            eb = eb - (39 - h);
          end else if (h > 39) begin
            rb = rb >> (h - 39);
            eb = eb + (h - 39);
          end
          if (ea == eb && ra == rb)
            result_o = 48'd0;
          else if (na)
            result_o = ({ea[6:0], ra[39:0]} > {eb[6:0], rb[39:0]}) ? 48'd1 : 48'd2;
          else
            result_o = ({ea[6:0], ra[39:0]} > {eb[6:0], rb[39:0]}) ? 48'd2 : 48'd1;
        end
      end
      // ------------------------------------------------------------------
      FP_FLOOR: begin
        ea = {25'd0, a_i[47:41]};
        ra = a_i[40:0];
        if (ra == 41'd0) begin
          result_o = 48'd0;
          zero_o   = 1'b1;
        end else begin
          nres = ra[40];
          if (nres)
            ra = (~ra + 41'd1);
          h = hb41(ra);
          if (h < 39) begin
            ra = ra << (39 - h);
            ea = ea - (39 - h);
          end else if (h > 39) begin
            ra = ra >> (h - 39);
            ea = ea + (h - 39);
          end
          d = ea - 64;
          if (d >= 40) begin
            result_o = b6_finish(ea, ra, nres);
          end else if (d < 0) begin
            result_o = nres ? b6_finish(64, (41'd1 << 40), 1'b1) : 48'd0;
          end else begin
            sh = 40 - d;
            rr = ra >> sh;
            mask64 = (64'd1 << sh) - 64'd1;
            if (nres && ((ra & mask64[40:0]) != 41'd0))
              rr = rr + 41'd1;
            if (rr == 41'd0) begin
              result_o = 48'd0;
              zero_o   = 1'b1;
            end else begin
              h  = hb41(rr);
              rr = rr << (39 - h);
              result_o = b6_finish(65 + h, rr, nres);
            end
          end
          negative_o = nres && (result_o != 48'd0);
        end
      end
      // ------------------------------------------------------------------
      FP_SQRT: begin
        ea = {25'd0, a_i[47:41]};
        ra = a_i[40:0];
        if (ra == 41'd0 || ra[40]) begin
          result_o = 48'd0;
          zero_o   = 1'b1;
        end else begin
          h = hb41(ra);
          if (h < 39) begin
            ra = ra << (39 - h);
            ea = ea - (39 - h);
          end
          d = ea - 64;
          if ((({1'b0, ra}) << (d & 1)) >= (42'd1 << 40)) begin
            er = 64 + ((d - (d & 1)) / 2) + 1;
            sh = 38;
          end else begin
            er = 64 + ((d - (d & 1)) / 2);
            sh = 40;
          end
          n82  = ({41'd0, ra} << (sh + (d & 1)));
          root = isqrt82(n82);
          tsq  = root * root;
          if ((n82 - tsq) > {41'd0, root}) begin
            root = root + 41'd1;
            if (root == (41'd1 << 40)) begin
              root = root >> 1;
              er   = er + 1;
            end
          end
          result_o = b6_finish(er, root, 1'b0);
          zero_o   = (result_o == 48'd0);
        end
      end
      // ------------------------------------------------------------------
      FP_NEG: begin
        ea = {25'd0, a_i[47:41]};
        ra = a_i[40:0];
        if (ra == 41'd0) begin
          result_o = 48'd0;
          zero_o   = 1'b1;
        end else begin
          nres = ~ra[40];
          if (ra[40])
            ra = (~ra + 41'd1);
          h = hb41(ra);
          if (h < 39) begin
            ra = ra << (39 - h);
            ea = ea - (39 - h);
          end else if (h > 39) begin
            ra = ra >> (h - 39);
            ea = ea + (h - 39);
          end
          result_o   = b6_finish(ea, ra, nres);
          negative_o = nres;
        end
      end
      default: begin
        result_o  = 48'd0;
        invalid_o = 1'b1;
      end
    endcase
    if (result_o == OVF_POS || result_o == OVF_NEG)
      overflow_o = 1'b1;
  end
endmodule

// ---------------------------------------------------------------------------
// *50..*56 service.
// ---------------------------------------------------------------------------
module besm6_math (
  input  logic        clk,
  input  logic        rst,
  input  logic        clear_i,
  input  logic        start_i,
  input  logic [6:0]  opcode_i,
  input  logic [14:0] ea_i,
  input  logic [47:0] a_i,
  input  logic [5:0]  r_i,
  input  logic [14:0] m14_i,
  // M0..M15 (M0 is the constant zero) for E50 014/017 register fields.
  // Standalone harnesses may leave it unconnected: the default is zero.
  input  logic [224:0] m_flat_i = 225'd0,
  // Time-of-day / elapsed-time inputs.  Defaults preserve the historical
  // fixed-date behaviour for unit benches that do not instantiate an RTC.
  input  logic [47:0] date_word_i   = 48'h101C92345560,
  input  logic [47:0] time_seconds_i = 48'd0,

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
  input  logic        mem_ready_i
);
  // Canonical opcode indices shared with besm6_pkg.
  localparam logic [6:0] C_S50 = 7'd40;
  localparam logic [6:0] C_S51 = 7'd41;
  localparam logic [6:0] C_S52 = 7'd42;
  localparam logic [6:0] C_S53 = 7'd43;
  localparam logic [6:0] C_S54 = 7'd44;
  localparam logic [6:0] C_S55 = 7'd45;
  localparam logic [6:0] C_S56 = 7'd46;
  localparam logic [6:0] C_S64 = 7'd52;

  localparam logic [47:0] DATE_WORD   = 48'h101C92345560; // 04.07.2024 23:45:56
  localparam logic [47:0] TIME_ZERO   = 48'h000000000000;
  localparam logic [47:0] CONST_070200= 48'h000000008000;
  localparam logic [47:0] CONST_070214= 48'h29CBB829CBB8; // 0o1234567012345670

  localparam logic [4:0] M_IDLE  = 5'd0;
  localparam logic [4:0] M_EXEC  = 5'd1;
  localparam logic [4:0] M_DONE  = 5'd2;
  localparam logic [4:0] P_TOP   = 5'd3;
  localparam logic [4:0] P_FETCH = 5'd4;
  localparam logic [4:0] P_WAIT  = 5'd5;
  localparam logic [4:0] P_HAVE  = 5'd6;
  localparam logic [4:0] P_PEEK  = 5'd7;
  localparam logic [4:0] P_PEEKW = 5'd8;
  localparam logic [4:0] P_PEEKD = 5'd9;
  localparam logic [4:0] P_IEMIT = 5'd10;
  localparam logic [4:0] F_REQ   = 5'd11;
  localparam logic [4:0] F_WAIT  = 5'd12;
  localparam logic [4:0] F_PREP  = 5'd13;
  localparam logic [4:0] F_WRITE = 5'd14;
  localparam logic [4:0] F_WWAIT = 5'd15;
  localparam logic [4:0] F_DONE  = 5'd16;

  localparam logic [1:0] PS_CLASS = 2'd0;
  localparam logic [1:0] PS_NUM   = 2'd1;
  localparam logic [1:0] PS_IDENT = 2'd2;

  localparam logic [2:0] FP_FLOOR = 3'd5;
  localparam logic [2:0] FP_SQRT  = 3'd6;

  logic [4:0]  state;
  logic [6:0]  op_lat;
  logic [14:0] ea_lat, m14_lat;
  logic [47:0] a_lat;
  logic [5:0]  r_lat;

  logic        do_a, do_y, do_m14;

  logic [14:0] bp_word;
  logic [2:0]  bp_idx;
  logic [47:0] parse_index;
  logic [47:0] word_buf;
  logic        word_valid;
  logic [7:0]  cur_byte, peek_byte;
  logic        p_char_mode, p_star_slash;
  logic [1:0]  p_stage;
  logic [63:0] p_value;
  logic        p_neg;
  logic [127:0] p_ident;
  logic [4:0]  p_ident_len;
  logic [14:0] saved_word;
  logic [2:0]  saved_idx;
  logic [47:0] saved_index;

  // E50 014/017 effective addresses (srcAddr + M[reg], mod 32K).
  logic [14:0] e50_src_addr, e50_fmt_src, e50_fmt_dst;

  logic [47:0] fp_a, fp_b, fp_result;
  logic [2:0]  fp_op;
  logic        fp_ovf, fp_zero, fp_neg, fp_inv;

  assign busy_o = (state != M_IDLE);
  assign halt_o = 1'b0;
  assign char_o = 8'd0;
  assign char_we_o = 1'b0;
  assign r_o = 6'd0;
  assign r_we_o = 1'b0;
  assign fp_a = a_lat;
  assign fp_b = 48'd0;

  besm6_fp_core u_fp (
    .a_i(fp_a), .b_i(fp_b), .op_i(fp_op), .r_i(r_lat),
    .result_o(fp_result), .overflow_o(fp_ovf), .zero_o(fp_zero),
    .negative_o(fp_neg), .invalid_o(fp_inv)
  );

  // ── BESM-6 transcendental engine (CORDIC + series) ────────────────
  localparam logic signed [191:0] TWO_PI = 192'h0000000000000006487ed5110b4611a62633145c06e0e640;
  localparam logic signed [191:0] HALFPI = 192'h0000000000000001921fb54442d18469898cc51701b83990;
  localparam logic signed [191:0] PI = 192'h0000000000000003243f6a8885a308d313198a2e03707320;
  localparam logic signed [191:0] THREEH = 192'h0000000000000004b65f1fccc8748d3c9ca64f450528acb0;
  localparam logic signed [191:0] QUARTER = 192'h0000000000000000c90fdaa22168c234c4c6628b80dc1cc8;
  localparam logic signed [191:0] THREEQ = 192'h00000000000000025b2f8fe6643a469e4e5327a282945658;
  localparam logic signed [191:0] FIVEQ = 192'h0000000000000003ed4f452aa70bcb07d7dfecb9844c8fe8;
  localparam logic signed [191:0] SEVENQ = 192'h00000000000000057f6efa6ee9dd4f71616cb1d08604c978;
  localparam logic signed [191:0] LN2 = 192'h0000000000000000b17217f7d1cf79abc9e3b39803f2f68a;
  localparam logic signed [191:0] HALF_LN2 = 192'h000000000000000058b90bfbe8e7bcd5e4f1d9cc01f97b45;
  localparam logic signed [63:0] HALFPI60 = 64'h1921fb54442d1846;
  localparam logic signed [63:0] PI60 = 64'h3243f6a8885a308d;
  localparam logic signed [63:0] TWOPI60 = 64'h6487ed5110b4611a;
  localparam logic signed [63:0] THREEH60 = 64'h4b65f1fccc8748d3;
  localparam logic signed [63:0] K60 = 64'h09b74eda8435e600;
  localparam logic [47:0] THRESH_EXP = 48'h94b17217f7d2;
  localparam logic signed [63:0] ONE60 = 64'h1000000000000000;

  localparam logic [47:0] ONE_B  = 48'h828000000000;
  localparam logic [47:0] TWO_B  = 48'h848000000000;
  localparam logic [47:0] OVF_P  = 48'hFEFFFFFFFFFF;
  localparam logic [47:0] OVF_N  = 48'hFF0000000000;

  function automatic logic [63:0] atan_tab(input logic [5:0] i);
    case (i)
      6'd0: atan_tab = 64'h0c90fdaa22168c00;
      6'd1: atan_tab = 64'h076b19c1586ed3c0;
      6'd2: atan_tab = 64'h03eb6ebf25901ba0;
      6'd3: atan_tab = 64'h01fd5ba9aac2f6e0;
      6'd4: atan_tab = 64'h00ffaaddb967ef50;
      6'd5: atan_tab = 64'h007ff556eea5d894;
      6'd6: atan_tab = 64'h003ffeaab776e536;
      6'd7: atan_tab = 64'h001fffd555bbba97;
      6'd8: atan_tab = 64'h000ffffaaaaddddc;
      6'd9: atan_tab = 64'h0007ffff55556eef;
      6'd10: atan_tab = 64'h0003ffffeaaaab78;
      6'd11: atan_tab = 64'h0001fffffd55555c;
      6'd12: atan_tab = 64'h0000ffffffaaaaab;
      6'd13: atan_tab = 64'h00007ffffff55555;
      6'd14: atan_tab = 64'h00003ffffffeaaab;
      6'd15: atan_tab = 64'h00001fffffffd555;
      6'd16: atan_tab = 64'h00000ffffffffaab;
      6'd17: atan_tab = 64'h000007ffffffff55;
      6'd18: atan_tab = 64'h000003ffffffffeb;
      6'd19: atan_tab = 64'h000001fffffffffd;
      6'd20: atan_tab = 64'h0000010000000000;
      6'd21: atan_tab = 64'h0000008000000000;
      6'd22: atan_tab = 64'h0000004000000000;
      6'd23: atan_tab = 64'h0000002000000000;
      6'd24: atan_tab = 64'h0000001000000000;
      6'd25: atan_tab = 64'h0000000800000000;
      6'd26: atan_tab = 64'h0000000400000000;
      6'd27: atan_tab = 64'h0000000200000000;
      6'd28: atan_tab = 64'h0000000100000000;
      6'd29: atan_tab = 64'h0000000080000000;
      6'd30: atan_tab = 64'h0000000040000000;
      6'd31: atan_tab = 64'h0000000020000000;
      6'd32: atan_tab = 64'h0000000010000000;
      6'd33: atan_tab = 64'h0000000008000000;
      6'd34: atan_tab = 64'h0000000004000000;
      6'd35: atan_tab = 64'h0000000002000000;
      6'd36: atan_tab = 64'h0000000001000000;
      6'd37: atan_tab = 64'h0000000000800000;
      6'd38: atan_tab = 64'h0000000000400000;
      6'd39: atan_tab = 64'h0000000000200000;
      6'd40: atan_tab = 64'h0000000000100000;
      6'd41: atan_tab = 64'h0000000000080000;
      6'd42: atan_tab = 64'h0000000000040000;
      6'd43: atan_tab = 64'h0000000000020000;
      6'd44: atan_tab = 64'h0000000000010000;
      6'd45: atan_tab = 64'h0000000000008000;
      6'd46: atan_tab = 64'h0000000000004000;
      6'd47: atan_tab = 64'h0000000000002000;
      6'd48: atan_tab = 64'h0000000000001000;
      6'd49: atan_tab = 64'h0000000000000800;
      6'd50: atan_tab = 64'h0000000000000400;
      6'd51: atan_tab = 64'h0000000000000200;
      6'd52: atan_tab = 64'h0000000000000100;
      6'd53: atan_tab = 64'h0000000000000080;
      6'd54: atan_tab = 64'h0000000000000040;
      6'd55: atan_tab = 64'h0000000000000020;
      6'd56: atan_tab = 64'h0000000000000010;
      6'd57: atan_tab = 64'h0000000000000008;
      6'd58: atan_tab = 64'h0000000000000004;
      6'd59: atan_tab = 64'h0000000000000002;
      default: atan_tab = 64'd0;
    endcase
  endfunction

  function automatic int hb192(input logic [191:0] v);
    logic [191:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[191:128]) begin h = h + 128; t = t >> 128; end
      if (|t[127:64])  begin h = h + 64;  t = t >> 64;  end
      if (|t[63:32])   begin h = h + 32;  t = t >> 32;  end
      if (|t[31:16])   begin h = h + 16;  t = t >> 16;  end
      if (|t[15:8])    begin h = h + 8;   t = t >> 8;   end
      if (|t[7:4])     begin h = h + 4;   t = t >> 4;   end
      if (|t[3:2])     begin h = h + 2;   t = t >> 2;   end
      if (t[1]) h = h + 1;
    end
    hb192 = h;
  endfunction

  function automatic int hb176(input logic [175:0] v);
    logic [175:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[175:128]) begin h = h + 128; t = t >> 128; end
      if (|t[127:64])  begin h = h + 64;  t = t >> 64;  end
      if (|t[63:32])   begin h = h + 32;  t = t >> 32;  end
      if (|t[31:16])   begin h = h + 16;  t = t >> 16;  end
      if (|t[15:8])    begin h = h + 8;   t = t >> 8;   end
      if (|t[7:4])     begin h = h + 4;   t = t >> 4;   end
      if (|t[3:2])     begin h = h + 2;   t = t >> 2;   end
      if (t[1]) h = h + 1;
    end
    hb176 = h;
  endfunction

  function automatic int hb41(input logic [40:0] v);
    logic [40:0] t;
    int h;
    h = -1;
    t = v;
    if (|v) begin
      h = 0;
      if (|t[40:32]) begin h = h + 32; t = t >> 32; end
      if (|t[31:16]) begin h = h + 16; t = t >> 16; end
      if (|t[15:8])  begin h = h + 8;  t = t >> 8;  end
      if (|t[7:4])   begin h = h + 4;  t = t >> 4;  end
      if (|t[3:2])   begin h = h + 2;  t = t >> 2;  end
      if (t[1]) h = h + 1;
    end
    hb41 = h;
  endfunction

  function automatic logic [47:0] b6_finish(input int er,
                                            input logic [40:0] r,
                                            input logic neg);
    logic [40:0] mag, m;
    mag = r;
    if (mag == 41'd0) return 48'd0;
    if (neg && mag == (41'd1 << 39)) begin
      mag = (41'd1 << 40); er = er - 1;
    end
    if (er < 0) return 48'd0;
    if (er > 127) return neg ? OVF_N : OVF_P;
    m = neg ? (~mag + 41'd1) : mag;
    return ({41'd0, er[6:0]} << 41) | {7'd0, (m & 41'h1FFFFFFFFFF)};
  endfunction

  function automatic logic [47:0] b6_neg(input logic [47:0] w);
    logic [40:0] mag;
    logic [6:0] e;
    e = w[47:41];
    if (!w[40]) begin // positive -> negative
      if (w[40:0] == (41'd1 << 39))
        b6_neg = {((e - 7'd1) & 7'h7F), 41'h10000000000};
      else
        b6_neg = {e, (~w[40:0] + 41'd1) & 41'h1FFFFFFFFFF};
    end else begin // negative -> positive
      mag = (~w[40:0] + 41'd1) & 41'h1FFFFFFFFFF;
      if (mag == (41'd1 << 40))
        b6_neg = {((e + 7'd1) & 7'h7F), 41'h08000000000};
      else
        b6_neg = {e, mag};
    end
  endfunction

  function automatic logic [47:0] int_to_b6(input int k);
    logic [40:0] a, m;
    logic neg;
    int h;
    if (k == 0) return 48'd0;
    neg = k < 0;
    a = neg ? 41'(-k) : 41'(k);
    h = hb41(a);
    a = a << (39 - h);
    return b6_finish(65 + h, a, neg);
  endfunction

  function automatic logic [47:0] f_add(input logic [47:0] a,
                                        input logic [47:0] b);
    logic signed [175:0] aa, bb, ss, absS;
    logic [175:0] magS, remS, roundBit;
    logic [40:0] ra, rb, rr;
    int ea, eb, er, h, sh;
    ea = {25'd0, a[47:41]}; eb = {25'd0, b[47:41]}; ra = a[40:0]; rb = b[40:0];
    aa = $signed({{135{ra[40]}}, ra});
    bb = $signed({{135{rb[40]}}, rb});
    if (ea < eb) begin bb = bb <<< (eb - ea); er = ea; end
    else begin aa = aa <<< (ea - eb); er = eb; end
    ss = aa + bb;
    absS = ss[175] ? -ss : ss;
    magS = absS;
    if (magS == 176'd0) return 48'd0;
    h = hb176(magS); sh = h - 39; rr = 41'd0;
    if (sh > 0) begin
      rr = 41'(magS >> sh);
      remS = magS & ((176'd1 << sh) - 176'd1);
      roundBit = (176'd1 << (sh - 1));
      if (remS >= roundBit) begin
        rr = rr + 41'd1;
        if (rr == (41'd1 << 40)) begin rr = rr >> 1; sh = sh + 1; end
      end
    end else rr = 41'(magS << (-sh));
    return b6_finish(er + sh, rr, ss[175]);
  endfunction

  function automatic logic [47:0] f_sub(input logic [47:0] a,
                                        input logic [47:0] b);
    return f_add(a, b6_neg(b));
  endfunction

  function automatic logic [47:0] f_mul(input logic [47:0] a,
                                        input logic [47:0] b);
    logic [81:0] prod, rem, thr;
    logic [40:0] ra, rb, rr;
    int ea, eb, er, h, k;
    logic neg;
    ea = {25'd0, a[47:41]}; eb = {25'd0, b[47:41]};
    ra = a[40:0]; rb = b[40:0];
    if (ra == 41'd0 || rb == 41'd0) return 48'd0;
    ra = a[40] ? (~ra + 41'd1) : ra;
    rb = b[40] ? (~rb + 41'd1) : rb;
    neg = a[40] ^ b[40];
    prod = ra * rb;
    h = -1;
    for (int j = 81; j >= 0; j = j - 1)
      if (prod[j] && h < 0) h = j;
    k = h - 39; er = ea + eb + h - 143;
    if (k > 0) begin
      rr = 41'(prod >> k);
      rem = prod & ((82'd1 << k) - 82'd1);
      thr = (82'd1 << (k - 1));
      if (rem >= thr) begin
        rr = rr + 41'd1;
        if (rr == (41'd1 << 40)) begin rr = rr >> 1; er = er + 1; end
      end
    end else rr = 41'(prod << (-k));
    return b6_finish(er, rr, neg);
  endfunction

  function automatic logic [47:0] f_div(input logic [47:0] a,
                                        input logic [47:0] b);
    logic [81:0] num, quo, qrem;
    logic [40:0] ra, rb;
    int ea, eb, er, h;
    logic neg;
    ea = {25'd0, a[47:41]}; eb = {25'd0, b[47:41]};
    ra = a[40:0]; rb = b[40:0];
    if (rb == 41'd0 || ra == 41'd0) return 48'd0;
    neg = a[40] ^ b[40];
    ra = a[40] ? (~ra + 41'd1) : ra;
    rb = b[40] ? (~rb + 41'd1) : rb;
    h = hb41(ra);
    if (h < 39) begin ra = ra << (39 - h); ea = ea - (39 - h); end
    else if (h > 39) begin ra = ra >> (h - 39); ea = ea + (h - 39); end
    h = hb41(rb);
    if (h < 39) begin rb = rb << (39 - h); eb = eb - (39 - h); end
    else if (h > 39) begin rb = rb >> (h - 39); eb = eb + (h - 39); end
    er = ea - eb + 64;
    if (ra >= rb) begin num = ({41'd0, ra} << 39); er = er + 1; end
    else num = ({41'd0, ra} << 40);
    quo = num / {41'd0, rb};
    qrem = num % {41'd0, rb};
    if (({1'b0, qrem} << 1) >= {42'd0, rb}) begin
      quo = quo + 1;
      if (quo == (82'd1 << 40)) begin quo = quo >> 1; er = er + 1; end
    end
    return b6_finish(er, quo[40:0], neg);
  endfunction

  function automatic logic [40:0] isqrt82(input logic [81:0] n);
    logic [40:0] root;
    logic [83:0] rem, cand;
    root = 41'd0; rem = 84'd0;
    for (int i = 40; i >= 0; i = i - 1) begin
      rem = (rem << 2) | {82'd0, n[2 * i +: 2]};
      cand = ({43'd0, root} << 2) | 84'd1;
      if (rem >= cand) begin rem = rem - cand; root = (root << 1) | 41'd1; end
      else root = root << 1;
    end
    isqrt82 = root;
  endfunction

  function automatic logic [47:0] f_sqrt(input logic [47:0] a);
    logic [81:0] n82, tsq;
    logic [40:0] ra, root;
    int ea, d, sh, er, h;
    ea = {25'd0, a[47:41]}; ra = a[40:0];
    if (ra == 41'd0 || ra[40]) return 48'd0;
    h = hb41(ra);
    if (h < 39) begin ra = ra << (39 - h); ea = ea - (39 - h); end
    d = ea - 64;
    if ((({1'b0, ra}) << (d & 1)) >= (42'd1 << 40)) begin
      er = 64 + ((d - (d & 1)) / 2) + 1; sh = 38;
    end else begin
      er = 64 + ((d - (d & 1)) / 2); sh = 40;
    end
    n82 = ({41'd0, ra} << (sh + (d & 1)));
    root = isqrt82(n82);
    tsq = root * root;
    if ((n82 - tsq) > {41'd0, root}) begin
      root = root + 41'd1;
      if (root == (41'd1 << 40)) begin root = root >> 1; er = er + 1; end
    end
    return b6_finish(er, root, 1'b0);
  endfunction

  function automatic logic [47:0] f_scale2(input logic [47:0] a, input int k);
    int e;
    if (a == 48'd0) return 48'd0;
    e = {25'd0, a[47:41]} + k;
    if (e < 0) return 48'd0;
    if (e > 127) return a[40] ? OVF_N : OVF_P;
    return ({41'd0, e[6:0]} << 41) | {7'd0, a[40:0]};
  endfunction

  function automatic logic signed [191:0] b6_to_fp(input logic [47:0] w);
    logic signed [40:0] m;
    int e, sh;
    e = {25'd0, w[47:41]}; m = $signed(w[40:0]);
    if (m == 0) b6_to_fp = 192'sd0;
    else begin
      sh = e + 24;
      if (sh >= 0) b6_to_fp = $signed({{151{m[40]}}, m}) <<< sh;
      else b6_to_fp = $signed({{151{m[40]}}, m}) >>> (-sh);
    end
  endfunction

  function automatic logic [47:0] fp192_to_b6(input logic signed [191:0] v,
                                               input int fbits);
    logic [191:0] a, m, rem, thr;
    logic [40:0] mant;
    logic neg; int h, sh, e;
    neg = v[191]; a = neg ? (-v) : v;
    if (a == 192'd0) fp192_to_b6 = 48'd0;
    else begin
      h = hb192(a); sh = h - 39;
      if (sh > 0) begin
        m = a >> sh; rem = a & ((192'd1 << sh) - 192'd1);
        thr = (192'd1 << (sh - 1));
        if (rem >= thr) begin
          m = m + 1;
          if (m == (192'd1 << 40)) begin m = m >> 1; h = h + 1; end
        end
      end else m = a << (-sh);
      e = h - fbits + 65;
      if (e < 0) fp192_to_b6 = 48'd0;
      else if (e > 127) fp192_to_b6 = neg ? OVF_N : OVF_P;
      else begin
        mant = 41'(neg ? (-m) : m);
        fp192_to_b6 = ({41'd0, e[6:0]} << 41) | {7'd0, mant};
      end
    end
  endfunction

  function automatic logic [47:0] fp60_to_b6(input logic signed [63:0] v);
    return fp192_to_b6({{128{v[63]}}, v}, 60);
  endfunction

  function automatic logic [127:0] cordic_rot(input logic signed [63:0] z0);
    logic signed [63:0] x, y, z, tx, ty, at;
    x = K60; y = 64'sd0; z = z0;
    for (int i = 0; i < 60; i = i + 1) begin
      tx = x; ty = y; at = $signed(atan_tab(i[5:0]));
      if (z >= 0) begin x = tx - (ty >>> i); y = ty + (tx >>> i); z = z - at; end
      else begin x = tx + (ty >>> i); y = ty - (tx >>> i); z = z + at; end
    end
    cordic_rot = {x, y};
  endfunction

  function automatic logic signed [63:0] cordic_vec(input logic signed [63:0] x0,
                                                    input logic signed [63:0] y0);
    logic signed [63:0] x, y, z, tx, ty, at;
    x = x0; y = y0; z = 64'sd0;
    for (int i = 0; i < 60; i = i + 1) begin
      tx = x; ty = y; at = $signed(atan_tab(i[5:0]));
      if (y >= 0) begin x = tx + (ty >>> i); y = ty - (tx >>> i); z = z + at; end
      else begin x = tx - (ty >>> i); y = ty + (tx >>> i); z = z - at; end
    end
    cordic_vec = z;
  endfunction

  function automatic logic [63:0] b6_to_q60(input logic [47:0] w);
    logic signed [40:0] m;
    int e, sh;
    logic signed [63:0] v;
    e = {25'd0, w[47:41]}; m = $signed(w[40:0]);
    sh = e - 44;
    if (sh >= 0) v = $signed({{23{m[40]}}, m}) <<< sh;
    else v = $signed({{23{m[40]}}, m}) >>> (-sh);
    b6_to_q60 = v;
  endfunction

  function automatic logic [47:0] b6_sin(input logic [47:0] w);
    logic signed [191:0] x, r, rem;
    logic signed [127:0] cs;
    logic signed [63:0] z60, c62, s62;
    logic [1:0] k;
    logic [47:0] sb, cb;
    logic [191:0] ar;
    x = b6_to_fp(w);
    if (x < 0) begin r = -((-x) % TWO_PI); r = r + TWO_PI; end
    else r = x % TWO_PI;
    if (r < QUARTER) begin k = 2'd0; rem = r; end
    else if (r < THREEQ) begin k = 2'd1; rem = r - HALFPI; end
    else if (r < FIVEQ) begin k = 2'd2; rem = r - PI; end
    else if (r < SEVENQ) begin k = 2'd3; rem = r - THREEH; end
    else begin k = 2'd0; rem = r - TWO_PI; end
    ar = rem[191] ? (-rem) : rem;
    if (ar < (192'd1 << 108)) begin
      sb = fp192_to_b6(rem, 128); cb = ONE_B;
    end else begin
      z60 = 64'(rem >>> 68); cs = cordic_rot(z60);
      c62 = cs[127:64]; s62 = cs[63:0];
      sb = fp60_to_b6(s62); cb = fp60_to_b6(c62);
    end
    case (k)
      2'd0: b6_sin = sb;
      2'd1: b6_sin = cb;
      2'd2: b6_sin = b6_neg(sb);
      default: b6_sin = b6_neg(cb);
    endcase
  endfunction

  function automatic logic [47:0] b6_cos(input logic [47:0] w);
    logic signed [191:0] x, r, rem;
    logic signed [127:0] cs;
    logic signed [63:0] z60, c62, s62;
    logic [1:0] k;
    logic [47:0] sb, cb;
    logic [191:0] ar;
    x = b6_to_fp(w);
    if (x < 0) begin r = -((-x) % TWO_PI); r = r + TWO_PI; end
    else r = x % TWO_PI;
    if (r < QUARTER) begin k = 2'd0; rem = r; end
    else if (r < THREEQ) begin k = 2'd1; rem = r - HALFPI; end
    else if (r < FIVEQ) begin k = 2'd2; rem = r - PI; end
    else if (r < SEVENQ) begin k = 2'd3; rem = r - THREEH; end
    else begin k = 2'd0; rem = r - TWO_PI; end
    ar = rem[191] ? (-rem) : rem;
    if (ar < (192'd1 << 108)) begin
      sb = fp192_to_b6(rem, 128); cb = ONE_B;
    end else begin
      z60 = 64'(rem >>> 68); cs = cordic_rot(z60);
      c62 = cs[127:64]; s62 = cs[63:0];
      sb = fp60_to_b6(s62); cb = fp60_to_b6(c62);
    end
    case (k)
      2'd0: b6_cos = cb;
      2'd1: b6_cos = b6_neg(sb);
      2'd2: b6_cos = b6_neg(cb);
      default: b6_cos = sb;
    endcase
  endfunction

  function automatic logic [47:0] b6_atan(input logic [47:0] w);
    logic [47:0] aw, inv, z;
    logic signed [63:0] z60, x62, y62;
    int e;
    if (w == 48'd0) return 48'd0;
    aw = w[40] ? b6_neg(w) : w;
    e = {25'd0, aw[47:41]};
    if (e > 105) begin // |x| > 2^41: atan rounds to pi/2
      z = fp192_to_b6(HALFPI, 128);
    end else if (e >= 65) begin // |x| >= 1
      inv = f_div(ONE_B, aw);
      y62 = b6_to_q60(inv);
      z60 = cordic_vec(ONE60, y62);
      z = fp192_to_b6({{128{z60[63]}}, z60}, 60);
      z = f_sub(fp192_to_b6(HALFPI, 128), z);
    end else begin
      if (e < 44) z = aw; // atan(x) rounds to x for |x| < 2^-20
      else begin
        x62 = b6_to_q60(aw);
        z60 = cordic_vec(ONE60, x62);
        z = fp192_to_b6({{128{z60[63]}}, z60}, 60);
      end
    end
    return w[40] ? b6_neg(z) : z;
  endfunction

  function automatic logic [47:0] b6_asin(input logic [47:0] w);
    logic [47:0] aw, t, z, one;
    logic signed [63:0] x62, y62, z60;
    int e;
    one = ONE_B;
    if (w == 48'd0) return 48'd0;
    aw = w[40] ? b6_neg(w) : w;
    e = {25'd0, aw[47:41]};
    if (e >= 65) z = fp192_to_b6(HALFPI, 128); // clamp |x|>=1
    else if (e < 44) z = aw; // asin(x) ~ x
    else begin
      t = f_sqrt(f_sub(one, f_mul(aw, aw)));
      x62 = b6_to_q60(t);
      y62 = b6_to_q60(aw);
      z60 = cordic_vec(x62, y62);
      z = fp192_to_b6({{128{z60[63]}}, z60}, 60);
    end
    return w[40] ? b6_neg(z) : z;
  endfunction

  function automatic logic [47:0] b6_log(input logic [47:0] w);
    logic [47:0] frac, z, z2, term, sum, p, kln2, one;
    logic signed [40:0] m;
    int e, k, n;
    if (w == 48'd0 || w[40]) return 48'd0; // x <= 0 -> 0
    e = {25'd0, w[47:41]}; m = $signed(w[40:0]);
    if (m <= 0) return 48'd0;
    frac = (48'd65 << 41) | {7'd0, (m & 41'h1FFFFFFFFFF)};
    one = ONE_B;
    z = f_div(f_sub(frac, one), f_add(frac, one));
    z2 = f_mul(z, z);
    term = z; sum = z;
    for (n = 3; n <= 39; n = n + 2) begin
      term = f_mul(term, z2);
      sum = f_add(sum, f_div(term, int_to_b6(n)));
    end
    sum = f_mul(sum, TWO_B);
    k = e - 65;
    kln2 = f_mul(int_to_b6(k), fp192_to_b6(LN2, 128));
    return f_add(sum, kln2);
  endfunction

  function automatic logic b6_gt(input logic [47:0] a, input logic [47:0] b);
    if (a[47:41] != b[47:41]) b6_gt = a[47:41] > b[47:41];
    else b6_gt = a[40:0] > b[40:0];
  endfunction

  function automatic logic [47:0] b6_exp(input logic [47:0] w);
    logic signed [191:0] x, q, rem, ln2v;
    logic [47:0] r, term, sum;
    int k, n;
    if (!w[40] && b6_gt(w, THRESH_EXP)) return 48'd0; // exp(x) = Inf -> 0
    x = b6_to_fp(w);
    ln2v = LN2;
    q = x / ln2v;
    rem = x - q * ln2v;
    if (rem > HALF_LN2) begin q = q + 1; rem = rem - ln2v; end
    else if (rem < -HALF_LN2) begin q = q - 1; rem = rem + ln2v; end
    k = q[31:0];
    r = fp192_to_b6(rem, 128);
    term = ONE_B; sum = ONE_B;
    for (n = 1; n <= 20; n = n + 1) begin
      term = f_div(f_mul(term, r), int_to_b6(n));
      sum = f_add(sum, term);
    end
    return f_scale2(sum, k);
  endfunction

  // ── Shared elementary-function results ───────────────────────────────
  // Each call also appears in the *5x dispatch arm.  Evaluating it once on
  // a_lat shares one inlined CORDIC/series/divider chain instead of
  // duplicating it in both arms; the functions are pure and a_lat is stable
  // for the whole M_EXEC request.
  logic [47:0] b6_sin_r, b6_cos_r, b6_atan_r, b6_asin_r, b6_log_r, b6_exp_r;
  assign b6_sin_r  = b6_sin(a_lat);
  assign b6_cos_r  = b6_cos(a_lat);
  assign b6_atan_r = b6_atan(a_lat);
  assign b6_asin_r = b6_asin(a_lat);
  assign b6_log_r  = b6_log(a_lat);
  assign b6_exp_r  = b6_exp(a_lat);

  // ── BESM-6 decimal formatter for E50 017 ─────────────────────────────
  // Value = M * 2^(e-104).  V = |value| * 2^96 (192-bit fixed point).
  // de = floor(log10|value|), D = round(|value| * 10^k) via dec_scale.
  // 10^-20 scaled by 2^96 was the old p10 chain seed; the exact folded
  // thresholds below start with round(2^96 / 10^20) = 0x2f394219.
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

  // Formatter-only exact power-of-ten tables.  fmt_prec is 4 bits (0..15)
  // and |p-de| is 0..35 for every reachable BESM-6 word, so two small case
  // muxes replace two inlined pow10_192 multiply chains.  pow10_192 remains
  // the exact reference used by the unit bench.
  function automatic logic [191:0] pow10_p16(input logic [3:0] k);
    case (k)
      4'd0 : pow10_p16 = 192'h000000000000000000000000000000000000000000000001;
      4'd1 : pow10_p16 = 192'h00000000000000000000000000000000000000000000000a;
      4'd2 : pow10_p16 = 192'h000000000000000000000000000000000000000000000064;
      4'd3 : pow10_p16 = 192'h0000000000000000000000000000000000000000000003e8;
      4'd4 : pow10_p16 = 192'h000000000000000000000000000000000000000000002710;
      4'd5 : pow10_p16 = 192'h0000000000000000000000000000000000000000000186a0;
      4'd6 : pow10_p16 = 192'h0000000000000000000000000000000000000000000f4240;
      4'd7 : pow10_p16 = 192'h000000000000000000000000000000000000000000989680;
      4'd8 : pow10_p16 = 192'h000000000000000000000000000000000000000005f5e100;
      4'd9 : pow10_p16 = 192'h00000000000000000000000000000000000000003b9aca00;
      4'd10: pow10_p16 = 192'h0000000000000000000000000000000000000002540be400;
      4'd11: pow10_p16 = 192'h00000000000000000000000000000000000000174876e800;
      4'd12: pow10_p16 = 192'h00000000000000000000000000000000000000e8d4a51000;
      4'd13: pow10_p16 = 192'h00000000000000000000000000000000000009184e72a000;
      4'd14: pow10_p16 = 192'h0000000000000000000000000000000000005af3107a4000;
      4'd15: pow10_p16 = 192'h0000000000000000000000000000000000038d7ea4c68000;
      default: pow10_p16 = 192'd1;
    endcase
  endfunction

  function automatic logic [191:0] pow10_k36(input logic [5:0] k);
    case (k)
      6'd0 : pow10_k36 = 192'h000000000000000000000000000000000000000000000001;
      6'd1 : pow10_k36 = 192'h00000000000000000000000000000000000000000000000a;
      6'd2 : pow10_k36 = 192'h000000000000000000000000000000000000000000000064;
      6'd3 : pow10_k36 = 192'h0000000000000000000000000000000000000000000003e8;
      6'd4 : pow10_k36 = 192'h000000000000000000000000000000000000000000002710;
      6'd5 : pow10_k36 = 192'h0000000000000000000000000000000000000000000186a0;
      6'd6 : pow10_k36 = 192'h0000000000000000000000000000000000000000000f4240;
      6'd7 : pow10_k36 = 192'h000000000000000000000000000000000000000000989680;
      6'd8 : pow10_k36 = 192'h000000000000000000000000000000000000000005f5e100;
      6'd9 : pow10_k36 = 192'h00000000000000000000000000000000000000003b9aca00;
      6'd10: pow10_k36 = 192'h0000000000000000000000000000000000000002540be400;
      6'd11: pow10_k36 = 192'h00000000000000000000000000000000000000174876e800;
      6'd12: pow10_k36 = 192'h00000000000000000000000000000000000000e8d4a51000;
      6'd13: pow10_k36 = 192'h00000000000000000000000000000000000009184e72a000;
      6'd14: pow10_k36 = 192'h0000000000000000000000000000000000005af3107a4000;
      6'd15: pow10_k36 = 192'h0000000000000000000000000000000000038d7ea4c68000;
      6'd16: pow10_k36 = 192'h00000000000000000000000000000000002386f26fc10000;
      6'd17: pow10_k36 = 192'h00000000000000000000000000000000016345785d8a0000;
      6'd18: pow10_k36 = 192'h000000000000000000000000000000000de0b6b3a7640000;
      6'd19: pow10_k36 = 192'h000000000000000000000000000000008ac7230489e80000;
      6'd20: pow10_k36 = 192'h000000000000000000000000000000056bc75e2d63100000;
      6'd21: pow10_k36 = 192'h0000000000000000000000000000003635c9adc5dea00000;
      6'd22: pow10_k36 = 192'h0000000000000000000000000000021e19e0c9bab2400000;
      6'd23: pow10_k36 = 192'h0000000000000000000000000000152d02c7e14af6800000;
      6'd24: pow10_k36 = 192'h0000000000000000000000000000d3c21bcecceda1000000;
      6'd25: pow10_k36 = 192'h00000000000000000000000000084595161401484a000000;
      6'd26: pow10_k36 = 192'h0000000000000000000000000052b7d2dcc80cd2e4000000;
      6'd27: pow10_k36 = 192'h000000000000000000000000033b2e3c9fd0803ce8000000;
      6'd28: pow10_k36 = 192'h000000000000000000000000204fce5e3e25026110000000;
      6'd29: pow10_k36 = 192'h000000000000000000000001431e0fae6d7217caa0000000;
      6'd30: pow10_k36 = 192'h00000000000000000000000c9f2c9cd04674edea40000000;
      6'd31: pow10_k36 = 192'h00000000000000000000007e37be2022c0914b2680000000;
      6'd32: pow10_k36 = 192'h0000000000000000000004ee2d6d415b85acef8100000000;
      6'd33: pow10_k36 = 192'h00000000000000000000314dc6448d9338c15b0a00000000;
      6'd34: pow10_k36 = 192'h00000000000000000001ed09bead87c0378d8e6400000000;
      6'd35: pow10_k36 = 192'h00000000000000000013426172c74d822b878fe800000000;
      default: pow10_k36 = 192'd1;
    endcase
  endfunction

  function automatic int dec_digits192(input logic [191:0] d);
    int n;
    // Digit count by exact 10^k threshold comparison.  A 192-bit unsigned
    // value has at most 58 decimal digits, so 10^1..10^57 decide the count.
    // This is the same result as the former 58-step divide-by-10 loop but
    // without 58 combinational 192-bit dividers.
    n = 1;
    if (d >= 192'h00000000000000000000000000000000000000000000000a) n = 2;
    if (d >= 192'h000000000000000000000000000000000000000000000064) n = 3;
    if (d >= 192'h0000000000000000000000000000000000000000000003e8) n = 4;
    if (d >= 192'h000000000000000000000000000000000000000000002710) n = 5;
    if (d >= 192'h0000000000000000000000000000000000000000000186a0) n = 6;
    if (d >= 192'h0000000000000000000000000000000000000000000f4240) n = 7;
    if (d >= 192'h000000000000000000000000000000000000000000989680) n = 8;
    if (d >= 192'h000000000000000000000000000000000000000005f5e100) n = 9;
    if (d >= 192'h00000000000000000000000000000000000000003b9aca00) n = 10;
    if (d >= 192'h0000000000000000000000000000000000000002540be400) n = 11;
    if (d >= 192'h00000000000000000000000000000000000000174876e800) n = 12;
    if (d >= 192'h00000000000000000000000000000000000000e8d4a51000) n = 13;
    if (d >= 192'h00000000000000000000000000000000000009184e72a000) n = 14;
    if (d >= 192'h0000000000000000000000000000000000005af3107a4000) n = 15;
    if (d >= 192'h0000000000000000000000000000000000038d7ea4c68000) n = 16;
    if (d >= 192'h00000000000000000000000000000000002386f26fc10000) n = 17;
    if (d >= 192'h00000000000000000000000000000000016345785d8a0000) n = 18;
    if (d >= 192'h000000000000000000000000000000000de0b6b3a7640000) n = 19;
    if (d >= 192'h000000000000000000000000000000008ac7230489e80000) n = 20;
    if (d >= 192'h000000000000000000000000000000056bc75e2d63100000) n = 21;
    if (d >= 192'h0000000000000000000000000000003635c9adc5dea00000) n = 22;
    if (d >= 192'h0000000000000000000000000000021e19e0c9bab2400000) n = 23;
    if (d >= 192'h0000000000000000000000000000152d02c7e14af6800000) n = 24;
    if (d >= 192'h0000000000000000000000000000d3c21bcecceda1000000) n = 25;
    if (d >= 192'h00000000000000000000000000084595161401484a000000) n = 26;
    if (d >= 192'h0000000000000000000000000052b7d2dcc80cd2e4000000) n = 27;
    if (d >= 192'h000000000000000000000000033b2e3c9fd0803ce8000000) n = 28;
    if (d >= 192'h000000000000000000000000204fce5e3e25026110000000) n = 29;
    if (d >= 192'h000000000000000000000001431e0fae6d7217caa0000000) n = 30;
    if (d >= 192'h00000000000000000000000c9f2c9cd04674edea40000000) n = 31;
    if (d >= 192'h00000000000000000000007e37be2022c0914b2680000000) n = 32;
    if (d >= 192'h0000000000000000000004ee2d6d415b85acef8100000000) n = 33;
    if (d >= 192'h00000000000000000000314dc6448d9338c15b0a00000000) n = 34;
    if (d >= 192'h00000000000000000001ed09bead87c0378d8e6400000000) n = 35;
    if (d >= 192'h00000000000000000013426172c74d822b878fe800000000) n = 36;
    if (d >= 192'h000000000000000000c097ce7bc90715b34b9f1000000000) n = 37;
    if (d >= 192'h00000000000000000785ee10d5da46d900f436a000000000) n = 38;
    if (d >= 192'h00000000000000004b3b4ca85a86c47a098a224000000000) n = 39;
    if (d >= 192'h0000000000000002f050fe938943acc45f65568000000000) n = 40;
    if (d >= 192'h000000000000001d6329f1c35ca4bfabb9f5610000000000) n = 41;
    if (d >= 192'h0000000000000125dfa371a19e6f7cb54395ca0000000000) n = 42;
    if (d >= 192'h0000000000000b7abc627050305adf14a3d9e40000000000) n = 43;
    if (d >= 192'h00000000000072cb5bd86321e38cb6ce6682e80000000000) n = 44;
    if (d >= 192'h0000000000047bf19673df52e37f2410011d100000000000) n = 45;
    if (d >= 192'h00000000002cd76fe086b93ce2f768a00b22a00000000000) n = 46;
    if (d >= 192'h0000000001c06a5ec5433c60ddaa16406f5a400000000000) n = 47;
    if (d >= 192'h00000000118427b3b4a05bc8a8a4de845986800000000000) n = 48;
    if (d >= 192'h00000000af298d050e4395d69670b12b7f41000000000000) n = 49;
    if (d >= 192'h00000006d79f82328ea3da61e066ebb2f88a000000000000) n = 50;
    if (d >= 192'h000000446c3b15f9926687d2c40534fdb564000000000000) n = 51;
    if (d >= 192'h000002ac3a4edbbfb8014e3ba83411e915e8000000000000) n = 52;
    if (d >= 192'h00001aba4714957d300d0e549208b31adb10000000000000) n = 53;
    if (d >= 192'h00010b46c6cdd6e3e0828f4db456ff0c8ea0000000000000) n = 54;
    if (d >= 192'h000a70c3c40a64e6c51999090b65f67d9240000000000000) n = 55;
    if (d >= 192'h006867a5a867f103b2fffa5a71fba0e7b680000000000000) n = 56;
    if (d >= 192'h04140c78940f6a24fdffc78873d4490d2100000000000000) n = 57;
    if (d >= 192'h28c87cb5c89a2571ebfdcb54864ada834a00000000000000) n = 58;
    dec_digits192 = n;
  endfunction

  // Formatter-only digit count, saturated at 8.  In the fixed-notation branch
  // flen <= slen <= 23 bounds int_len at 7, and any value of 8 or more forces
  // scientific notation in the use_sci test, so the exact count above 7 is not
  // observable.  Keeping this helper separate lets synthesis drop the 57-wide
  // exact threshold tree (it is retained for the unit bench).
  function automatic int dec_digits8(input logic [191:0] d);
    int n;
    n = 1;
    if (d >= 192'd10)       n = 2;
    if (d >= 192'd100)      n = 3;
    if (d >= 192'd1000)     n = 4;
    if (d >= 192'd10000)    n = 5;
    if (d >= 192'd100000)   n = 6;
    if (d >= 192'd1000000)  n = 7;
    if (d >= 192'd10000000) n = 8;
    dec_digits8 = n;
  endfunction

  // dec_scale with the 10^|k| value supplied by the caller.  The two call
  // sites in the formatter reuse 10^p and 10^|p-de| instead of instantiating
  // a separate pow10_192 multiplier bank for every branch and call.
  function automatic logic [191:0] dec_scale(input logic [191:0] v,
                                              input int k,
                                              input logic [191:0] pwk);
    logic [383:0] prod;
    logic [191:0] den, d, rem;
    if (k >= 0) begin
      prod = {192'd0, v} * {192'd0, pwk};
      d    = prod[287:96];
      rem  = {96'd0, prod[95:0]};
      if (rem >= (192'd1 << 95))
        d = d + 192'd1;
    end else begin
      den = pwk << 96;
      d   = v / den;
      rem = v % den;
      if (({1'b0, rem} << 1) >= {1'b0, den})
        d = d + 192'd1;
    end
    dec_scale = d;
  endfunction

  // Bounded formatter scratch.  fmt_width is 5 bits (<=31), so fbuf only
  // needs 0..35 (six 6-byte words, the last partially used).  In the fixed
  // notation branch int_len <= 7 (see flen <= slen), so ftmp/fdig are smaller.
  logic [7:0]  fbuf [0:35];
  logic [7:0]  ftmp [0:23];
  logic [3:0]  fdig [0:15];
  logic [47:0] fmt_word;
  logic [3:0]  fmt_prec;
  logic [4:0]  fmt_width;
  logic        fmt_right;
  logic [14:0] fmt_dest;
  logic [4:0]  fmt_widx;
  logic [5:0]  fmt_words;
  logic [7:0]  fmt_len;
  logic        fmt_ovf;
  int          fbase;
  assign fbase = fmt_widx * 6;

  always @* begin
    logic [191:0] V, Df, Ds, intp, fracp, p10p;
    logic [127:0] thr, thr_num;
    logic [63:0]  fracq, p10q, Dsq, limq, dtmp;
    logic [31:0]  intq;
    logic [191:0] pmd;
    logic [40:0]  mag;
    int           e, de, p, w, i, n, pos, int_len, flen, slen, clen, off, absde;
    int           kabs;
    logic         neg, good, use_sci, ovf;

    // The formatter is combinational; its temporary arrays and branch-local
    // values must not retain data from a previous request.
    V = '0; Df = '0; Ds = '0; intp = '0; fracp = '0;
    fracq = '0; p10q = '0; Dsq = '0; limq = '0; intq = '0; p10p = '0;
    pmd = '0; thr_num = '0; thr = '0; dtmp = '0; mag = '0;
    e = 0; de = 0; p = 0; w = 0; i = 0; n = 0; pos = 0;
    int_len = 0; flen = 0; slen = 0; clen = 0; off = 0; absde = 0; kabs = 0;
    neg = 1'b0; good = 1'b0; use_sci = 1'b0; ovf = 1'b0;
    fmt_len = 8'd0; fmt_ovf = 1'b0;
    for (i = 0; i < 36; i = i + 1) fbuf[i] = 8'h20;
    for (i = 0; i < 24; i = i + 1) ftmp[i] = 8'h20;
    for (i = 0; i < 16; i = i + 1) fdig[i] = 4'd0;

    neg = fmt_word[40];
    e   = {25'd0, fmt_word[47:41]};
    mag = fmt_word[40] ? (~fmt_word[40:0] + 41'd1) : fmt_word[40:0];

    if (e >= 8) V = ({151'd0, mag} << (e - 8));
    else        V = ({151'd0, mag} >> (8 - e));

    if (mag == 0) begin
      de = 0;
    end else begin
      // Exact fold of the former p10 = P20; p10 = p10*10 chain (mod 2^192).
      // 40 constant comparators replace 40 combinational 192x192 multipliers.
      de = -20;
      if (V >= 192'h00000000000000000000000000000000000000002f394219) de = -20;
      if (V >= 192'h0000000000000000000000000000000000000001d83c94fa) de = -19;
      if (V >= 192'h0000000000000000000000000000000000000012725dd1c4) de = -18;
      if (V >= 192'h00000000000000000000000000000000000000b877aa31a8) de = -17;
      if (V >= 192'h0000000000000000000000000000000000000734aca5f090) de = -16;
      if (V >= 192'h000000000000000000000000000000000000480ebe7b65a0) de = -15;
      if (V >= 192'h000000000000000000000000000000000002d09370d1f840) de = -14;
      if (V >= 192'h00000000000000000000000000000000001c25c26833b280) de = -13;
      if (V >= 192'h00000000000000000000000000000000011979981204f900) de = -12;
      if (V >= 192'h000000000000000000000000000000000afebff0b431ba00) de = -11;
      if (V >= 192'h000000000000000000000000000000006df37f6709f14400) de = -10;
      if (V >= 192'h000000000000000000000000000000044b82fa06636ca800) de = -9;
      if (V >= 192'h0000000000000000000000000000002af31dc43fe23e9000) de = -8;
      if (V >= 192'h000000000000000000000000000001ad7f29aa7ed671a000) de = -7;
      if (V >= 192'h000000000000000000000000000010c6f7a0a8f460704000) de = -6;
      if (V >= 192'h0000000000000000000000000000a7c5ac46998bc4628000) de = -5;
      if (V >= 192'h00000000000000000000000000068db8bac1ff75abd90000) de = -4;
      if (V >= 192'h000000000000000000000000004189374b93fa98b67a0000) de = -3;
      if (V >= 192'h000000000000000000000000028f5c28f3c7c9f720c40000) de = -2;
      if (V >= 192'h0000000000000000000000001999999985cde3a747a80000) de = -1;
      if (V >= 192'h000000000000000000000000ffffffff3a0ae488cc900000) de = 0;
      if (V >= 192'h000000000000000000000009fffffff8446ced57fda00000) de = 1;
      if (V >= 192'h000000000000000000000063ffffffb2ac41456fe8400000) de = 2;
      if (V >= 192'h0000000000000000000003e7fffffcfaba8cb65f12800000) de = 3;
      if (V >= 192'h00000000000000000000270fffffe1cb497f1fb6b9000000) de = 4;
      if (V >= 192'h00000000000000000001869ffffed1f0def73d233a000000) de = 5;
      if (V >= 192'h0000000000000000000f423ffff43368b5a8636044000000) de = 6;
      if (V >= 192'h00000000000000000098967fff8a02171893e1c2a8000000) de = 7;
      if (V >= 192'h000000000000000005f5e0fffb6414e6f5c6d19a90000000) de = 8;
      if (V >= 192'h00000000000000003b9ac9ffd1e8d10599c43009a0000000) de = 9;
      if (V >= 192'h0000000000000002540be3fe33182a3801a9e06040000000) de = 10;
      if (V >= 192'h00000000000000174876e7edfef1a63010a2c3c280000000) de = 11;
      if (V >= 192'h00000000000000e8d4a50f4bf5707de0a65ba59900000000) de = 12;
      if (V >= 192'h00000000000009184e7298f79664eac67f9477fa00000000) de = 13;
      if (V >= 192'h0000000000005af31079f9abdff12bc0fbccafc400000000) de = 14;
      if (V >= 192'h0000000000038d7ea4c3c0b6bf6bb589d5fedda800000000) de = 15;
      if (V >= 192'h00000000002386f26fa587237a3517625bf4a89000000000) de = 16;
      if (V >= 192'h00000000016345785c774762c612e9d7978e95a000000000) de = 17;
      if (V >= 192'h000000000de0b6b39ca8c9dbbcbd226beb91d84000000000) de = 18;
      if (V >= 192'h000000008ac723041e97e2955f63583733b2728000000000) de = 19;
    end

    p = {28'd0, fmt_prec};
    w = {27'd0, fmt_width};
    // 10^p is a pure function of the 4-bit precision; evaluate it once.
    p10p = pow10_p16(p[3:0]);
    p10q = p10p[63:0];              // p <= 15, so 10^p < 2^50
    Df   = dec_scale(V, p, p10p);
    // The threshold numerator is < 2^97 and 10^p < 2^50, so this is a
    // 128/64 divider, not 192/192.
    thr_num = (128'd1 << 96) + {64'd0, p10q} - 128'd1;
    thr  = thr_num / {64'd0, p10q};
    good = (mag == 0) || (de >= 0) || (V >= {64'd0, thr});
    kabs = (p >= de) ? (p - de) : (de - p);
    pmd  = pow10_k36(kabs[5:0]);
    Ds   = dec_scale(V, p - de, pmd);
    // de is floor(log10|value|), so Ds < 10^(p+2) <= 10^17 < 2^57.
    Dsq  = Ds[63:0];
    limq = (p10q << 3) + (p10q << 1); // exact 10*10^p = 10^(p+1)
    if (Dsq >= limq) begin
      Dsq = Dsq / 64'd10;
      de = de + 1;
    end

    intp    = (p == 0) ? Df : Df / p10p;
    int_len = dec_digits8(intp);
    flen    = (neg ? 1 : 0) + int_len + ((p > 0) ? (1 + p) : 0);
    slen    = (neg ? 1 : 0) + ((p > 0) ? (2 + p) : 1) + 5;
    use_sci = !(good && (flen <= slen));
    clen    = use_sci ? slen : flen;
    ovf     = (clen > w);

    pos = 0;
    if (neg) begin ftmp[pos] = 8'h2D; pos = pos + 1; end
    if (!use_sci) begin
      fracp = (p == 0) ? 192'd0 : Df % p10p;
      // This branch is reachable only when flen <= slen <= 23, which bounds
      // int_len at 7 (intp < 10^7).  Narrowing after the wide Df/pow10_192
      // division keeps the digit extraction 32-bit instead of 192-bit.
      intq = intp[31:0]; n = int_len;
      for (i = 0; i < 8; i = i + 1) begin
        if (i < n) begin
          fdig[i] = 4'(intq % 32'd10); intq = intq / 32'd10;
        end
      end
      for (i = 7; i >= 0; i = i - 1) begin
        if (i < n) begin
          ftmp[pos] = 8'h30 + {4'd0, fdig[i]}; pos = pos + 1;
        end
      end
      if (p > 0) begin
        ftmp[pos] = 8'h2E; pos = pos + 1;
        // fracp < 10^p <= 10^15 < 2^50, so a 64-bit extraction is exact.
        fracq = fracp[63:0];
        for (i = 0; i < 16; i = i + 1) begin
          if (i < p) begin
            fdig[i] = 4'(fracq % 64'd10); fracq = fracq / 64'd10;
          end
        end
        for (i = 15; i >= 0; i = i - 1) begin
          if (i < p) begin
            ftmp[pos] = 8'h30 + {4'd0, fdig[i]}; pos = pos + 1;
          end
        end
      end
    end else begin
      // After the de adjustment Ds < 10^(p+1) <= 10^16, so both the integer
      // digit and the fractional remainder fit in 64 bits.
      fracq = Dsq;
      dtmp  = fracq / p10q;
      ftmp[pos] = 8'h30 + dtmp[7:0]; pos = pos + 1;
      if (p > 0) begin
        ftmp[pos] = 8'h2E; pos = pos + 1;
        fracq = fracq % p10q;
        for (i = 0; i < 16; i = i + 1) begin
          if (i < p) begin
            fdig[i] = 4'(fracq % 64'd10); fracq = fracq / 64'd10;
          end
        end
        for (i = 15; i >= 0; i = i - 1) begin
          if (i < p) begin
            ftmp[pos] = 8'h30 + {4'd0, fdig[i]}; pos = pos + 1;
          end
        end
      end
      ftmp[pos] = 8'h45; pos = pos + 1; // 'E'
      if (de >= 0) begin ftmp[pos] = 8'h2B; absde = de; end
      else begin ftmp[pos] = 8'h2D; absde = -de; end
      pos = pos + 1;
      ftmp[pos] = 8'h30 + 8'((absde / 100) % 10); pos = pos + 1;
      ftmp[pos] = 8'h30 + 8'((absde / 10) % 10); pos = pos + 1;
      ftmp[pos] = 8'h30 + 8'(absde % 10); pos = pos + 1;
    end

    if (!fmt_right) begin
      if (ovf) begin
        for (i = 0; i < 32; i = i + 1) if (i < w) fbuf[i] = ftmp[i];
      end else begin
        for (i = 0; i < 24; i = i + 1) if (i < clen) fbuf[i] = ftmp[i];
      end
    end else begin
      if (ovf) begin
        off = clen - w;
        for (i = 0; i < 32; i = i + 1) if (i < w) fbuf[i] = ftmp[off + i];
      end else begin
        off = w - clen;
        for (i = 0; i < 24; i = i + 1) if (i < clen) fbuf[off + i] = ftmp[i];
      end
    end
    fmt_len = w[7:0];
    fmt_ovf = ovf;
  end

  function automatic logic is_e50_noop(input logic [14:0] fn);
    case (fn)
      15'd52, 15'd57, 15'd61, 15'd62, 15'd66, 15'd67,
      15'd130, 15'd131, 15'd133, 15'd136, 15'd139,
      15'd28815, 15'd28819, 15'd28830, 15'd29331,
      15'd29824, 15'd29833, 15'd29836, 15'd29838,
      15'd29840, 15'd29841, 15'd29842,
      15'd30848, 15'd31161, 15'd31163, 15'd31872:
        is_e50_noop = 1'b1;
      default:
        is_e50_noop = 1'b0;
    endcase
  endfunction

  function automatic logic is_digit(input logic [7:0] b);
    is_digit = (b >= 8'h30) && (b <= 8'h39);
  endfunction

  function automatic logic is_char(input logic [7:0] b);
    is_char = ((b >= 8'd65) && (b <= 8'd90)) ||
              ((b >= 8'd96) && (b <= 8'd126));
  endfunction

  function automatic logic ident_ok(input logic [7:0] b, input logic star);
    ident_ok = is_char(b) || is_digit(b) ||
               (star && ((b == 8'h2A) || (b == 8'h2F)));
  endfunction

  // M0 is the constant zero; M1..M15 live in m_flat_i (same layout as
  // besm6_arch_regs/besm6_print: (idx-1)*15 +: 15).
  function automatic logic [14:0] m_at(input logic [3:0] idx);
    m_at = (idx == 4'd0) ? 15'd0 : m_flat_i[(idx - 4'd1) * 15 +: 15];
  endfunction

  // HostedMathService.E50: srcAddr/srcReg for 014, and srcAddr/srcReg plus
  // destAddr/destReg for 017.  Both sums wrap modulo 32K.
  always @* begin
    e50_src_addr = (a_lat[14:0] + m_at(a_lat[23:20])) & 15'h7FFF;
    e50_fmt_src  = (a_lat[38:24] + m_at(a_lat[47:44])) & 15'h7FFF;
    e50_fmt_dst  = (a_lat[14:0] + m_at(a_lat[23:20])) & 15'h7FFF;
  end

  // Advance the byte pointer by one byte (wrap to the next word).
  task automatic bp_advance();
    if (bp_idx == 3'd5) begin
      bp_idx     <= 3'd0;
      bp_word    <= (bp_word + 15'd1) & 15'h7FFF;
      word_valid <= 1'b0;
    end else begin
      bp_idx <= bp_idx + 3'd1;
    end
    parse_index <= parse_index + 48'd1;
  endtask

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      state         <= M_IDLE;
      op_lat        <= 7'd0;
      ea_lat        <= 15'd0;
      m14_lat       <= 15'd0;
      a_lat         <= 48'd0;
      r_lat         <= 6'd0;
      cur_byte      <= 8'd0;
      peek_byte     <= 8'd0;
      done_o        <= 1'b0;
      a_we_o        <= 1'b0;
      y_we_o        <= 1'b0;
      m14_we_o      <= 1'b0;
      trap_o        <= 1'b0;
      unsupported_o <= 1'b0;
      mem_req_o     <= 1'b0;
      mem_write_o   <= 1'b0;
      mem_addr_o    <= 15'd0;
      mem_wdata_o   <= 48'd0;
      a_o           <= 48'd0;
      y_o           <= 48'd0;
      m14_o         <= 15'd0;
      fp_op         <= FP_SQRT;
      bp_word       <= 15'd0;
      bp_idx        <= 3'd0;
      parse_index   <= 48'd0;
      word_valid    <= 1'b0;
      word_buf      <= 48'd0;
      p_value       <= 64'd0;
      p_neg         <= 1'b0;
      p_ident       <= 128'h20202020202020202020202020202020;
      p_ident_len   <= 5'd0;
      p_stage       <= PS_CLASS;
      p_char_mode   <= 1'b0;
      p_star_slash  <= 1'b0;
      saved_word    <= 15'd0;
      saved_idx     <= 3'd0;
      saved_index   <= 48'd0;
      do_a          <= 1'b0;
      do_y          <= 1'b0;
      do_m14        <= 1'b0;
      fmt_word      <= 48'd0;
      fmt_prec      <= 4'd0;
      fmt_width     <= 5'd0;
      fmt_right     <= 1'b0;
      fmt_dest      <= 15'd0;
      fmt_widx      <= 5'd0;
      fmt_words     <= 6'd0;
    end else begin
      done_o        <= 1'b0;
      a_we_o        <= 1'b0;
      y_we_o        <= 1'b0;
      m14_we_o      <= 1'b0;
      trap_o        <= 1'b0;
      unsupported_o <= 1'b0;
      mem_req_o     <= 1'b0;
      mem_write_o   <= 1'b0;
      mem_wdata_o   <= 48'd0;

      if (clear_i) begin
        state       <= M_IDLE;
        bp_word     <= 15'd0;
        bp_idx      <= 3'd0;
        parse_index <= 48'd0;
        word_valid  <= 1'b0;
      end else begin
        case (state)
          M_IDLE: begin
            if (start_i) begin
              op_lat  <= opcode_i;
              ea_lat  <= ea_i;
              m14_lat <= m14_i;
              a_lat   <= a_i;
              r_lat   <= r_i;
              do_a    <= 1'b0;
              do_y    <= 1'b0;
              do_m14  <= 1'b0;
              fp_op   <= FP_SQRT;
              if (opcode_i == C_S50) begin
                if (m14_i == 15'd7)
                  fp_op <= FP_FLOOR;
              end
              state <= M_EXEC;
            end
          end

          M_EXEC: begin
            case (op_lat)
              C_S50: begin
                if (m14_lat == 15'd0) begin
                  a_o  <= fp_result;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd1) begin
                  a_o  <= b6_sin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd2) begin
                  a_o  <= b6_cos_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd3) begin
                  a_o  <= b6_atan_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd4) begin
                  a_o  <= b6_asin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd5) begin
                  a_o  <= b6_log_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd6) begin
                  a_o  <= b6_exp_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd7) begin
                  a_o  <= fp_result;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd12) begin
                  // E50 014: text parser.
                  bp_word      <= 15'd0;
                  bp_idx       <= 3'd0;
                  parse_index  <= 48'd0;
                  word_valid   <= 1'b0;
                  p_char_mode  <= a_lat[18];
                  p_star_slash <= a_lat[16];
                  p_stage      <= PS_CLASS;
                  p_neg        <= 1'b0;
                  p_ident      <= 128'h20202020202020202020202020202020;
                  p_ident_len  <= 5'd0;
                  if (e50_src_addr != 15'd0) begin
                    bp_word <= e50_src_addr;
                    state   <= P_TOP;
                  end else begin
                    bp_word     <= saved_word;
                    bp_idx      <= saved_idx;
                    parse_index <= saved_index;
                    word_valid  <= 1'b0;
                    if (saved_word == 15'd0) begin
                      m14_o  <= 15'd0;
                      do_m14 <= 1'b1;
                      a_o    <= 48'd0;
                      do_a   <= 1'b1;
                      state  <= M_DONE;
                    end else begin
                      state <= P_TOP;
                    end
                  end
                end else if (m14_lat == 15'd15) begin
                  // E50 017: decimal format through the BESM formatter.
                  fmt_prec  <= a_lat[18:15];
                  fmt_right <= a_lat[19];
                  fmt_width <= a_lat[43:39];
                  fmt_dest  <= e50_fmt_dst;
                  if (a_lat[43:39] == 5'd0) begin
                    m14_o  <= 15'd0;
                    do_m14 <= 1'b1;
                    a_o    <= 48'd0;
                    do_a   <= 1'b1;
                    state  <= M_DONE;
                  end else begin
                    fmt_word    <= 48'd0;
                    mem_addr_o  <= e50_fmt_src;
                    mem_write_o <= 1'b0;
                    state <= F_REQ;
                  end
                end else if (m14_lat == 15'd54) begin
                  a_o  <= 48'd0;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd55) begin
                  a_o  <= date_word_i;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd137) begin
                  trap_o <= 1'b1;
                  state  <= M_IDLE;
                end else if (m14_lat == 15'd28735 ||
                             m14_lat == 15'd28808) begin
                  a_o  <= time_seconds_i;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd28800) begin
                  a_o  <= CONST_070200;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (m14_lat == 15'd28812) begin
                  a_o  <= CONST_070214;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (is_e50_noop(m14_lat)) begin
                  state <= M_DONE;
                end else begin
                  unsupported_o <= 1'b1;
                  state <= M_IDLE;
                end
              end

              C_S51, C_S52, C_S53, C_S54, C_S55, C_S56: begin
                if (op_lat == C_S51 && m14_lat == 15'd0) begin
                  a_o  <= b6_sin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if ((op_lat == C_S51 && m14_lat == 15'd1) ||
                             (op_lat == C_S52 && m14_lat == 15'd0)) begin
                  a_o  <= b6_cos_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (op_lat == C_S53 && m14_lat == 15'd0) begin
                  a_o  <= b6_atan_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (op_lat == C_S54 && m14_lat == 15'd0) begin
                  a_o  <= b6_asin_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (op_lat == C_S55 && m14_lat == 15'd0) begin
                  a_o  <= b6_log_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else if (op_lat == C_S56 && m14_lat == 15'd0) begin
                  a_o  <= b6_exp_r;
                  do_a <= 1'b1;
                  state <= M_DONE;
                end else begin
                  unsupported_o <= 1'b1;
                  state <= M_IDLE;
                end
              end

              C_S64: begin
                // *64 belongs to besm6_print; never claim it here.
                unsupported_o <= 1'b1;
                state <= M_IDLE;
              end

              default: begin
                unsupported_o <= 1'b1;
                state <= M_IDLE;
              end
            endcase
          end

          M_DONE: begin
            a_we_o   <= do_a;
            y_we_o   <= do_y;
            m14_we_o <= do_m14;
            done_o   <= 1'b1;
            state    <= M_IDLE;
          end

          // ── E50 014 parser ─────────────────────────────────────────────
          P_TOP: begin
            if (bp_word == 15'd0) begin
              m14_o  <= 15'd0;
              do_m14 <= 1'b1;
              a_o    <= 48'd0;
              do_a   <= 1'b1;
              if (p_char_mode) begin
                y_o  <= (parse_index << 24);
                do_y <= 1'b1;
              end
              state <= M_DONE;
            end else begin
              p_stage <= PS_CLASS;
              state   <= P_FETCH;
            end
          end

          P_FETCH: begin
            if (bp_idx == 3'd0 && !word_valid) begin
              mem_req_o   <= 1'b1;
              mem_write_o <= 1'b0;
              mem_addr_o  <= bp_word;
              state <= P_WAIT;
            end else begin
              cur_byte <= 8'(word_buf >> (40 - 8 * bp_idx));
              bp_advance();
              state <= P_HAVE;
            end
          end

          P_WAIT: begin
            if (mem_ready_i) begin
              word_buf   <= mem_rdata_i;
              word_valid <= 1'b1;
              mem_req_o  <= 1'b0;
              state      <= P_FETCH;
            end else begin
              mem_req_o  <= 1'b1;
              mem_addr_o <= bp_word;
            end
          end

          P_HAVE: begin
            if (p_char_mode) begin
              if (cur_byte == 8'h00 || cur_byte == 8'h0A) begin
                m14_o  <= 15'd0;
                do_m14 <= 1'b1;
                y_o    <= (parse_index << 24) | {40'd0, cur_byte};
                do_y   <= 1'b1;
                a_o    <= {cur_byte, 40'h2020202020};
                do_a   <= 1'b1;
                saved_word  <= bp_word;
                saved_idx   <= bp_idx;
                saved_index <= parse_index;
                state <= M_DONE;
              end else if (is_digit(cur_byte)) begin
                m14_o  <= 15'd1;
                do_m14 <= 1'b1;
                y_o    <= (parse_index << 24) | {40'd0, cur_byte};
                do_y   <= 1'b1;
                a_o    <= {cur_byte, 40'h2020202020};
                do_a   <= 1'b1;
                saved_word  <= bp_word;
                saved_idx   <= bp_idx;
                saved_index <= parse_index;
                state <= M_DONE;
              end else if (((cur_byte == 8'h2A) || (cur_byte == 8'h2F)) &&
                           p_star_slash) begin
                m14_o  <= 15'd2;
                do_m14 <= 1'b1;
                y_o    <= (parse_index << 24) | {40'd0, cur_byte};
                do_y   <= 1'b1;
                a_o    <= {cur_byte, 40'h2020202020};
                do_a   <= 1'b1;
                saved_word  <= bp_word;
                saved_idx   <= bp_idx;
                saved_index <= parse_index;
                state <= M_DONE;
              end else if (is_char(cur_byte)) begin
                m14_o  <= 15'd2;
                do_m14 <= 1'b1;
                y_o    <= (parse_index << 24) | {40'd0, cur_byte};
                do_y   <= 1'b1;
                a_o    <= {cur_byte, 40'h2020202020};
                do_a   <= 1'b1;
                saved_word  <= bp_word;
                saved_idx   <= bp_idx;
                saved_index <= parse_index;
                state <= M_DONE;
              end else begin
                m14_o  <= 15'd3;
                do_m14 <= 1'b1;
                y_o    <= (parse_index << 24) | {40'd0, cur_byte};
                do_y   <= 1'b1;
                a_o    <= {cur_byte, 40'h2020202020};
                do_a   <= 1'b1;
                saved_word  <= bp_word;
                saved_idx   <= bp_idx;
                saved_index <= parse_index;
                state <= M_DONE;
              end
            end else begin
              case (p_stage)
                PS_CLASS: begin
                  if (cur_byte == 8'h00 || cur_byte == 8'h0A) begin
                    m14_o  <= 15'd6;
                    do_m14 <= 1'b1;
                    a_o    <= {40'd0, cur_byte};
                    do_a   <= 1'b1;
                    saved_word  <= bp_word;
                    saved_idx   <= bp_idx;
                    saved_index <= parse_index;
                    state <= M_DONE;
                  end else if (cur_byte == 8'h20) begin
                    state <= P_TOP;
                  end else if (is_digit(cur_byte)) begin
                    p_value <= {56'd0, cur_byte} - 64'd48;
                    p_stage <= PS_NUM;
                    state   <= P_FETCH;
                  end else if (cur_byte == 8'h2D) begin
                    state <= P_PEEK;
                  end else if ((cur_byte == 8'h2A) || (cur_byte == 8'h2F)) begin
                    if (p_star_slash) begin
                      p_ident     <= {cur_byte,
                                      120'h202020202020202020202020202020};
                      p_ident_len <= 5'd1;
                      p_stage     <= PS_IDENT;
                      state       <= P_FETCH;
                    end else begin
                      m14_o  <= 15'd6;
                      do_m14 <= 1'b1;
                      a_o    <= {40'd0, cur_byte};
                      do_a   <= 1'b1;
                      saved_word  <= bp_word;
                      saved_idx   <= bp_idx;
                      saved_index <= parse_index;
                      state <= M_DONE;
                    end
                  end else if (!is_char(cur_byte)) begin
                    m14_o  <= 15'd6;
                    do_m14 <= 1'b1;
                    a_o    <= {40'd0, cur_byte};
                    do_a   <= 1'b1;
                    saved_word  <= bp_word;
                    saved_idx   <= bp_idx;
                    saved_index <= parse_index;
                    state <= M_DONE;
                  end else begin
                    p_ident     <= {cur_byte,
                                    120'h202020202020202020202020202020};
                    p_ident_len <= 5'd1;
                    p_stage     <= PS_IDENT;
                    state       <= P_FETCH;
                  end
                end
                PS_NUM: begin
                  if (is_digit(cur_byte)) begin
                    p_value <= (p_value << 3) +
                               ({56'd0, cur_byte} - 64'd48);
                    state <= P_FETCH;
                  end else begin
                    m14_o  <= 15'd1;
                    do_m14 <= 1'b1;
                    y_o    <= (parse_index << 24) | {40'd0, cur_byte};
                    do_y   <= 1'b1;
                    a_o    <= 48'(p_neg ? ((~p_value) + 64'd1) : p_value);
                    do_a   <= 1'b1;
                    saved_word  <= bp_word;
                    saved_idx   <= bp_idx;
                    saved_index <= parse_index;
                    state <= M_DONE;
                  end
                end
                PS_IDENT: begin
                  if (ident_ok(cur_byte, p_star_slash) &&
                      p_ident_len < 5'd16) begin
                    p_ident[127 - 8 * p_ident_len -: 8] <= cur_byte;
                    if (p_ident_len == 5'd15) begin
                      state <= P_IEMIT;
                    end else begin
                      p_ident_len <= p_ident_len + 5'd1;
                      state       <= P_FETCH;
                    end
                  end else begin
                    state <= P_IEMIT;
                  end
                end
                default: state <= P_FETCH;
              endcase
            end
          end

          P_IEMIT: begin
            m14_o  <= 15'd4;
            do_m14 <= 1'b1;
            y_o    <= p_ident[79:32];
            do_y   <= 1'b1;
            a_o    <= p_ident[127:80];
            do_a   <= 1'b1;
            saved_word  <= bp_word;
            saved_idx   <= bp_idx;
            saved_index <= parse_index;
            state <= M_DONE;
          end

          P_PEEK: begin
            if (bp_idx == 3'd0 && !word_valid) begin
              mem_req_o   <= 1'b1;
              mem_write_o <= 1'b0;
              mem_addr_o  <= bp_word;
              state <= P_PEEKW;
            end else begin
              peek_byte <= 8'(word_buf >> (40 - 8 * bp_idx));
              state <= P_PEEKD;
            end
          end

          P_PEEKW: begin
            if (mem_ready_i) begin
              word_buf   <= mem_rdata_i;
              word_valid <= 1'b1;
              mem_req_o  <= 1'b0;
              state      <= P_PEEK;
            end else begin
              mem_req_o  <= 1'b1;
              mem_addr_o <= bp_word;
            end
          end

          P_PEEKD: begin
            if (is_digit(peek_byte)) begin
              p_value <= {56'd0, peek_byte} - 64'd48;
              p_neg   <= 1'b1;
              p_stage <= PS_NUM;
              bp_advance();
              state <= P_FETCH;
            end else begin
              m14_o  <= 15'd6;
              do_m14 <= 1'b1;
              a_o    <= {40'd0, 8'h2D};
              do_a   <= 1'b1;
              saved_word  <= bp_word;
              saved_idx   <= bp_idx;
              saved_index <= parse_index;
              state <= M_DONE;
            end
          end

          // ── E50 017 write path ────────────────────────────────────────
          F_REQ: begin
            mem_req_o   <= 1'b1;
            mem_write_o <= 1'b0;
            state       <= F_WAIT;
          end

          F_WAIT: begin
            if (mem_ready_i) begin
              fmt_word    <= mem_rdata_i;
              mem_req_o   <= 1'b0;
              state       <= F_PREP;
            end else begin
              mem_req_o   <= 1'b1;
            end
          end

          F_PREP: begin
            fmt_widx  <= 5'd0;
            fmt_words <= ({1'b0, fmt_width} + 6'd5) / 6'd6;
            state     <= F_WRITE;
          end

          F_WRITE: begin
            mem_wdata_o <= {fbuf[fbase], fbuf[fbase + 1], fbuf[fbase + 2],
                            fbuf[fbase + 3], fbuf[fbase + 4], fbuf[fbase + 5]};
            mem_addr_o  <= (fmt_dest + {10'd0, fmt_widx}) & 15'h7FFF;
            mem_req_o   <= 1'b1;
            mem_write_o <= 1'b1;
            state       <= F_WWAIT;
          end

          F_WWAIT: begin
            if (mem_ready_i) begin
              mem_req_o   <= 1'b0;
              mem_write_o <= 1'b0;
              if (({1'b0, fmt_widx} + 6'd1) >= fmt_words) begin
                state <= F_DONE;
              end else begin
                fmt_widx <= fmt_widx + 5'd1;
                state    <= F_WRITE;
              end
            end else begin
              mem_req_o   <= 1'b1;
              mem_write_o <= 1'b1;
            end
          end

          F_DONE: begin
            m14_o  <= fmt_ovf ? 15'd1 : 15'd0;
            do_m14 <= 1'b1;
            a_o    <= {43'd0, fmt_width};
            do_a   <= 1'b1;
            state  <= M_DONE;
          end

          default: state <= M_IDLE;
        endcase
      end
    end
  end
endmodule

`endif  // BESM6_MATH_SV
