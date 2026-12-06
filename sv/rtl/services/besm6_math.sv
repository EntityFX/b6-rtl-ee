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
`include "services/besm6_fp_core.sv"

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

  `include "services/math/besm6_math_cordic_table.svh"

  `include "services/math/besm6_math_arith_functions.svh"

  `include "services/math/besm6_math_elementary_functions.svh"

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
  `include "services/math/besm6_math_decimal_functions.svh"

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
