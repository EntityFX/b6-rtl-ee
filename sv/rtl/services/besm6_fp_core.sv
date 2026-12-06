// Combinational floating-point core used by the hosted math service.
// Extracted without arithmetic or latency changes from besm6_math.sv.
`ifndef BESM6_FP_CORE_SV
`define BESM6_FP_CORE_SV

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

`endif  // BESM6_FP_CORE_SV
