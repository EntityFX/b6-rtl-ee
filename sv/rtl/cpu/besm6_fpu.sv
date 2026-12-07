// BESM-6 CPU floating-point combinational block.
//
// This package is a direct port of the normative Python oracle
// `hardware/chips/floating.py` (itself a port of the C# mantissa/exponent path used by
// MachineCore).  It is CPU arithmetic only: it contains no extracode, math
// service, print or media semantics.
//
// Format: 48-bit word = 7-bit exponent [47:41] + 41-bit two's-complement
// mantissa [40:0].  Functions keep the same intermediate representations as
// the oracle (signed arbitrary-precision integers are modelled as signed
// 64-bit values with the oracle's explicit masks).
//
// The package is `include`d from besm6_pkg.sv so the single-package compile
// list used by older harnesses keeps working; it is not a module and creates
// no additional hardware instance.
`ifndef BESM6_FPU_SV
`define BESM6_FPU_SV

package besm6_fpu_pkg;

  // Bit masks exactly as in hardware/chips/floating.py.
  localparam logic [63:0] M48  = 64'hFFFFFFFFFFFF;   // 2^48 - 1
  localparam logic [63:0] B40  = 64'hFFFFFFFFFF;     // 2^40 - 1
  localparam logic [63:0] B41  = 64'h1FFFFFFFFFF;    // 2^41 - 1
  localparam logic [63:0] B42  = 64'h3FFFFFFFFFF;    // 2^42 - 1
  localparam logic [63:0] BIT40 = 64'h8000000000;    // 2^39
  localparam logic [63:0] BIT41 = 64'h10000000000;   // 2^40
  localparam logic [47:0] SAT  = 48'hFEFFFFFFFFFF;   // saturation word

  // R flags.
  localparam logic [5:0] R_NORM_DISABLE = 6'h01;
  localparam logic [5:0] R_ROUND_DISABLE = 6'h02;
  localparam logic [5:0] R_LOG = 6'h04;
  localparam logic [5:0] R_MULT = 6'h08;
  localparam logic [5:0] R_ADD = 6'h10;
  localparam logic [5:0] R_OVF_DISABLE = 6'h20;

  // Floating operations selected by the decoder.
  localparam logic [4:0] FPU_ADD          = 5'd0;
  localparam logic [4:0] FPU_SUB          = 5'd1;
  localparam logic [4:0] FPU_REVSUB       = 5'd2;
  localparam logic [4:0] FPU_AMX          = 5'd3;
  localparam logic [4:0] FPU_MUL          = 5'd4;
  localparam logic [4:0] FPU_DIV          = 5'd5;
  localparam logic [4:0] FPU_EXP_MEM_ADD  = 5'd6;
  localparam logic [4:0] FPU_EXP_MEM_SUB  = 5'd7;
  localparam logic [4:0] FPU_EXP_IMM_ADD  = 5'd8;
  localparam logic [4:0] FPU_EXP_IMM_SUB  = 5'd9;
  localparam logic [4:0] FPU_CHSIGN       = 5'd10;
  localparam logic [4:0] FPU_SHIFT_MEM    = 5'd11;
  localparam logic [4:0] FPU_SHIFT_IMM    = 5'd12;
  localparam logic [4:0] FPU_PACK         = 5'd13;
  localparam logic [4:0] FPU_UNPACK       = 5'd14;
  localparam logic [4:0] FPU_CYCLIC       = 5'd15;
  localparam logic [4:0] FPU_COUNT        = 5'd16;
  localparam logic [4:0] FPU_ANX          = 5'd17;
  localparam logic [4:0] FPU_YTA          = 5'd18;
  localparam logic [4:0] FPU_RTE          = 5'd19;
  localparam logic [4:0] FPU_NONE         = 5'd31;

  function automatic int hb64(input logic [63:0] v);
    int h;
    logic [63:0] t;
    begin
      // Balanced leading-one encoder: six binary steps instead of a 64-deep
      // priority chain.  The bit position is unchanged (63..0, or -1 for 0).
      h = -1;
      t = v;
      if (t != 64'd0) begin
        h = 0;
        if (|t[63:32]) begin h = h + 32; t = t >> 32; end
        if (|t[31:16]) begin h = h + 16; t = t >> 16; end
        if (|t[15:8])  begin h = h + 8;  t = t >> 8;  end
        if (|t[7:4])   begin h = h + 4;  t = t >> 4;  end
        if (|t[3:2])   begin h = h + 2;  t = t >> 2;  end
        if (t[1])      h = h + 1;
      end
      hb64 = h;
    end
  endfunction

  function automatic logic signed [63:0] me_man(input logic [47:0] w);
    me_man = $signed({{23{w[40]}}, w[40:0]});
  endfunction

  function automatic logic [31:0] me_exp(input logic [47:0] w);
    me_exp = {25'd0, w[47:41]};
  endfunction

  function automatic logic signed [63:0] abs64(input logic signed [63:0] v);
    abs64 = (v < 0) ? -v : v;
  endfunction

  // Zero result: A=0, Y keeps the previous high eight Y bits.
  function automatic logic [96:0] fpu_zero(input logic [47:0] prev_y);
    fpu_zero = {1'b0, prev_y & 48'hFF0000000000, 48'd0};
  endfunction

  // Port of NormalizationAndRounding.Evaluate.
  // Result packing: [96]=overflow, [95:48]=Y, [47:0]=A (not saturated here).
  function automatic logic [96:0] fpu_norm(
      input logic [31:0] ex_in,
      input logic signed [63:0] man_in,
      input logic [47:0] y_in,
      input logic rflag_in,
      input logic [5:0] r,
      input logic [47:0] prev_y);
    logic signed [63:0] m;
    logic [31:0] ex;
    logic [47:0] y;
    logic rflag;
    logic [63:0] nb;
    logic [63:0] rr;
    logic [63:0] unrounded;
    logic [63:0] a64;
    logic [47:0] aout;
    logic [47:0] yout;
    logic rnd_out;
    logic ovf;
    logic zero_result;
    int cnt, hb, i;
    begin
      m = man_in;
      ex = ex_in;
      y = y_in;
      rflag = rflag_in;
      zero_result = 1'b0;
      rr = 64'd0;
      if ((r & R_NORM_DISABLE) == 6'd0) begin
        i = {30'd0, m[40:39]};
        if (i == 0) begin
          nb = m & B40;
          if (nb != 0) begin
            hb = hb64(nb);
            cnt = 39 - hb;
            nb = nb << cnt;
            rr = ({16'd0, y} >> (40 - cnt)) & B40;
            m = nb | rr;
            y = y << cnt;
            ex = ex - cnt;
          end else begin
            nb = {16'd0, y} & B40;
            if (nb != 0) begin
              hb = hb64(nb);
              cnt = 39 - hb;
              rr = {16'd0, y};
              nb = nb << cnt;
              m = nb;
              y = 48'd0;
              ex = ex - (40 + cnt);
            end else begin
              zero_result = 1'b1;
            end
          end
        end else if (i == 3) begin
          nb = (~m) & B40;
          if (nb != 0) begin
            hb = hb64(nb);
            cnt = 39 - hb;
            nb = (nb << cnt) | ((64'd1 << cnt) - 64'd1);
            rr = ({16'd0, y} >> (40 - cnt)) & B40;
            m = BIT41 | ((~nb) & B40) | rr;
            y = y << cnt;
            ex = ex - cnt;
          end else begin
            nb = ({16'd0, ~y}) & B40;
            if (nb != 0) begin
              hb = hb64(nb);
              cnt = 39 - hb;
              rr = {16'd0, y};
              nb = (nb << cnt) | ((64'd1 << cnt) - 64'd1);
              m = BIT41 | ((~nb) & B40);
              y = 48'd0;
              ex = ex - (40 + cnt);
            end else begin
              rr = 64'd1;
              m = BIT41;
              y = 48'd0;
              ex = ex - 80;
            end
          end
        end
        if (rr != 0)
          rflag = 1'b0;
      end
      // The oracle tests bit 15 of a 32-bit two's-complement exponent.
      if (ex[15])
        zero_result = 1'b1;
      rnd_out = ((r & R_ROUND_DISABLE) == 6'd0) && rflag;
      unrounded = m;
      if (rnd_out)
        m = m | 64'd1;
      if ((m == 64'd0) && ((r & R_NORM_DISABLE) == 6'd0))
        zero_result = 1'b1;
      ovf = ex[7] && ((r & R_OVF_DISABLE) == 6'd0);
      a64 = ({57'd0, ex[6:0]} << 41) & M48;
      aout = a64[47:0] | {7'd0, unrounded[40:0]};
      yout = y[47:0] & 48'hFFFFFFFFFF;   // oracle: Y = y & BITS40
      fpu_norm = zero_result ? fpu_zero(prev_y) : {ovf, yout, aout};
    end
  endfunction

  // ME.multiply: returns {new mantissa, 40-bit remainder}.
  // Split of me_multiply for the FPU unit's pipelined multiplier.  The
  // mag/prod/finish split is exactly the original function cut after operand
  // magnitude formation and after the two magnitude products; me_multiply
  // below is their composition, so the architectural result is unchanged.
  // The FPU unit registers the magnitudes at issue and the partial products
  // in the next fast-path stage, which keeps both the 41-bit abs/negate chain
  // and the multiplier array out of the issue cycle and splits them from each
  // other.  finish (the carry-propagate tail) runs one stage later.
  typedef struct packed {
    logic [40:0] man;  // |me_man(acc)| & B41
    logic [40:0] x;    // |me_man(val)| & B41
    logic        neg;  // sign of the original operands
  } fpu_mul_mag_t;

  typedef struct packed {
    logic signed [63:0] hi;   // |man| * x[40:20]
    logic signed [63:0] lo;   // |man| * x[19:0]
    logic               neg;  // sign of the original operands
  } fpu_mul_pre_t;

  function automatic fpu_mul_mag_t me_multiply_mag(
      input logic signed [63:0] man_in,
      input logic signed [63:0] x_in);
    logic signed [63:0] man, x;
    fpu_mul_mag_t m;
    begin
      man = man_in;
      x = x_in;
      m.neg = 1'b0;
      if (man < 0) begin
        man = -man;
        m.neg = ~m.neg;
      end
      if (x < 0) begin
        x = -x;
        m.neg = ~m.neg;
      end
      // me_man() hands in a sign-extended 41-bit mantissa, so |man| and |x|
      // fit in 41 bits (the extreme is |-2^40| = 2^40).  Masking the
      // sign-extension makes the upper operand bits constant zero for the two
      // multipliers, without changing the numeric value or the tail.
      man = man & B41;
      x   = x   & B41;
      m.man = man[40:0];
      m.x   = x[40:0];
      me_multiply_mag = m;
    end
  endfunction

  // Partial products of one magnitude pair.  This is the second cut point:
  // both operands are already positive 41-bit values, so the two products are
  // pure unsigned multiplier arrays with no sign/negate logic in front.
  function automatic fpu_mul_pre_t me_multiply_prod(input fpu_mul_mag_t m);
    logic signed [63:0] man;
    fpu_mul_pre_t s;
    begin
      man = {23'd0, m.man};   // zero-extend the 41-bit magnitude
      s.neg = m.neg;
      s.lo = man * $signed({44'd0, m.x[19:0]});
      s.hi = man * $signed({43'd0, m.x[40:20]});
      me_multiply_prod = s;
    end
  endfunction

  function automatic fpu_mul_pre_t me_multiply_pre(
      input logic signed [63:0] man_in,
      input logic signed [63:0] x_in);
    begin
      me_multiply_pre = me_multiply_prod(me_multiply_mag(man_in, x_in));
    end
  endfunction

  function automatic logic [127:0] me_multiply_finish(
      input fpu_mul_pre_t s);
    logic signed [63:0] man, mr;
    logic zero;
    begin
      man = s.hi;
      mr  = s.lo;
      mr = mr + ((man & 64'hFFFFF) << 20);
      man = man >>> 20;
      man = man + (mr >>> 40);
      mr = mr & B40;
      if (s.neg) begin
        // Two's-complement the {man, mr} magnitude.  The carry out of the
        // 40-bit remainder negation is one exactly when mr == 0, so the man
        // increment does not have to wait for mr+1: compute both in parallel.
        zero = (mr == 64'd0);
        man = ~man;
        mr  = (~mr + 64'd1) & B40;
        man = man + (zero ? 64'd1 : 64'd0);
      end
      me_multiply_finish = {man, mr};
    end
  endfunction

  function automatic logic [127:0] me_multiply(
      input logic signed [63:0] man_in,
      input logic signed [63:0] x_in);
    begin
      me_multiply = me_multiply_finish(me_multiply_pre(man_in, x_in));
    end
  endfunction

  // Port of nr_div.  Returns {exponent, mantissa}.
  function automatic logic [95:0] nr_div(
      input logic signed [63:0] nm,
      input logic [31:0] ne,
      input logic signed [63:0] dm,
      input logic [31:0] de);
    logic signed [63:0] n, d, rem, div, quot;
    logic [31:0] qe;
    logic [63:0] bitmask, tmp;
    logic stop;
    begin
      n = nm;
      d = dm;
      qe = 32'd0;
      quot = 64'd0;
      if (d == $signed(BIT40)) begin
        nr_div = {ne - de + 32'd64 + 32'd1, nm};
      end else begin
        n = n << 1;
        d = d << 1;
        if (abs64(n) >= abs64(d)) begin
          n = n >>> 1;
          ne = ne + 32'd1;
        end
        qe = ne - de + 32'd64;
        rem = n;
        div = d;
        bitmask = BIT40;
        stop = 1'b0;
        for (int k = 0; k < 40; k = k + 1) begin
          if (!stop) begin
            if (rem == 0) begin
              stop = 1'b1;
            end else begin
              tmp = rem + BIT40 - 64'd1;
              if (tmp < (64'd2 * BIT40 - 64'd1)) begin
                rem = rem * 2;
              end else if ($signed(rem ^ div) >= 0) begin
                quot = quot + bitmask;
                rem = rem * 2 - div;
              end else begin
                quot = quot - bitmask;
                rem = rem * 2 + div;
              end
              bitmask = bitmask >> 1;
            end
          end
        end
        nr_div = {qe, quot};
      end
    end
  endfunction

  // Port of ShiftOperations.Shift.  Returns {A, Y}.
  function automatic logic [95:0] fpu_shift(
      input logic [47:0] acc,
      input logic [47:0] yreg,
      input int nbits);
    logic [47:0] a4, y4;
    int n;
    begin
      a4 = acc;
      y4 = 48'd0;
      if (nbits > 0) begin
        if (nbits < 48) begin
          y4 = (acc << (48 - nbits)) & 48'hFFFFFFFFFFFF;
          a4 = (acc >> nbits) & 48'hFFFFFFFFFFFF;
        end else begin
          if ((nbits - 48) < 48)
            y4 = (acc >> (nbits - 48)) & 48'hFFFFFFFFFFFF;
          else
            y4 = 48'd0;
          a4 = 48'd0;
        end
      end else if (nbits < 0) begin
        n = -nbits;
        if (n < 48) begin
          y4 = (acc >> (48 - n)) & 48'hFFFFFFFFFFFF;
          a4 = (acc << n) & 48'hFFFFFFFFFFFF;
        end else begin
          if ((n - 48) < 48)
            y4 = (acc << (n - 48)) & 48'hFFFFFFFFFFFF;
          else
            y4 = 48'd0;
          a4 = 48'd0;
        end
      end else begin
        y4 = 48'd0;
      end
      fpu_shift = {a4, y4};
    end
  endfunction

  function automatic logic [47:0] fpu_pack(input logic [47:0] val,
                                           input logic [47:0] mask);
    logic [47:0] result;
    begin
      result = 48'd0;
      for (int k = 0; k < 48; k = k + 1) begin
        if (mask[k]) begin
          result = result >> 1;
          if (val[k])
            result[47] = 1'b1;
        end
      end
      fpu_pack = result;
    end
  endfunction

  function automatic logic [47:0] fpu_unpack(input logic [47:0] val,
                                             input logic [47:0] mask);
    logic [47:0] result;
    logic [47:0] v;
    logic [63:0] m;
    begin
      result = 48'd0;
      v = val;
      m = {16'd0, mask};
      for (int k = 0; k < 48; k = k + 1) begin
        result = result << 1;
        if (m[47]) begin
          if (v[47])
            result[0] = 1'b1;
          v = v << 1;
        end
        m = m << 1;
      end
      fpu_unpack = result;
    end
  endfunction

  function automatic logic [47:0] fpu_cyclic_add(input logic [47:0] a,
                                                 input logic [47:0] b);
    logic [48:0] sum;
    begin
      sum = {1'b0, a} + {1'b0, b};
      if (sum[48])
        sum = sum + 49'd1;
      fpu_cyclic_add = sum[47:0];
    end
  endfunction

  function automatic int fpu_count_ones(input logic [47:0] w);
    int n;
    begin
      n = 0;
      for (int k = 0; k < 48; k = k + 1)
        if (w[k])
          n = n + 1;
      fpu_count_ones = n;
    end
  endfunction

  // C# ProcessorBitOperations.Besm6HighestBit numbering (0 = MSB).
  function automatic int fpu_highest_bit(input logic [47:0] w);
    int h;
    begin
      h = -1;
      for (int k = 47; k >= 0; k = k - 1)
        if (w[k] && h < 0)
          h = k;
      if (h < 0)
        fpu_highest_bit = 48;
      else
        fpu_highest_bit = 48 - h;   // oracle: 49 - bit_length()
    end
  endfunction

  function automatic logic [96:0] fpu_add(
      input logic [47:0] acc,
      input logic [47:0] val,
      input logic neg_a,
      input logic neg_v,
      input logic [5:0] r,
      input logic [47:0] prev_y);
    logic signed [63:0] m1, m2, tm;
    logic [31:0] e1, e2, te;
    int diff, d2;
    logic [47:0] y;
    logic rflag, neg;
    logic [63:0] yy;
    begin
      m1 = me_man(acc);
      e1 = me_exp(acc);
      m2 = me_man(val);
      e2 = me_exp(val);
      if (!neg_a) begin
        if (neg_v)
          m2 = -m2;
      end else begin
        if (!neg_v) begin
          m1 = -m1;
        end else begin
          if (m1[41])
            m1 = -m1;
          if (!m2[41])
            m2 = -m2;
        end
      end
      diff = 32'($signed({1'b0, e1}) - $signed({1'b0, e2}));
      if (diff < 0) begin
        diff = -diff;
      end else begin
        tm = m1; m1 = m2; m2 = tm;
        te = e1; e1 = e2; e2 = te;
      end
      y = 48'd0;
      rflag = 1'b0;
      neg = m1[41];
      if (diff == 0) begin
        // No alignment or remainder.
      end else if (diff <= 40) begin
        yy = (m1 << (40 - diff)) & B40;
        y = yy[47:0];
        rflag = (y != 48'd0);
        m1 = ((m1 >>> diff) |
              (neg ? (-64'sd1 << (40 - diff)) : 64'sd0)) & B42;
      end else if (diff <= 80) begin
        d2 = diff - 40;
        rflag = (m1 != 0);
        yy = ((m1 >>> d2) |
              (neg ? (-64'sd1 << (40 - d2)) : 64'sd0)) & B40;
        y = yy[47:0];
        m1 = neg ? $signed(B42) : 64'sd0;
      end else begin
        rflag = (m1 != 0);
        if (neg) begin
          y = 48'hFFFFFFFFFF;
          m1 = $signed(B42);
        end else begin
          y = 48'd0;
          m1 = 64'sd0;
        end
      end
      m1 = m1 + m2;
      if (m1[40] ^ m1[41]) begin
        rflag = rflag | m1[0];
        y = (y >> 1) | (m1[0] ? 48'h8000000000 : 48'd0);
        m1 = m1 >>> 1;
        e2 = e2 + 32'd1;
      end
      fpu_add = fpu_norm(e2, m1, y, rflag, r, prev_y);
    end
  endfunction

  function automatic logic [96:0] fpu_add_exponent(
      input logic [47:0] acc,
      input int delta,
      input logic [5:0] r,
      input logic [47:0] prev_y);
    logic [31:0] e;
    begin
      e = me_exp(acc) + delta[31:0];
      fpu_add_exponent = fpu_norm(e, me_man(acc), 48'd0, 1'b0, r, prev_y);
    end
  endfunction

  function automatic logic [96:0] fpu_change_sign(
      input logic [47:0] acc,
      input logic negate,
      input logic [5:0] r,
      input logic [47:0] prev_y);
    logic signed [63:0] m;
    logic [31:0] e;
    begin
      m = me_man(acc);
      e = me_exp(acc);
      if (negate) begin
        m = -m;
        if (m[40] ^ m[41]) begin
          m = m >>> 1;
          e = e + 32'd1;
        end
      end
      fpu_change_sign = fpu_norm(e, m, 48'd0, 1'b0, r, prev_y);
    end
  endfunction

  function automatic logic [96:0] fpu_multiply(
      input logic [47:0] acc,
      input logic [47:0] val,
      input logic [5:0] r,
      input logic [47:0] prev_y);
    logic signed [63:0] m1, m2;
    logic [31:0] e;
    logic [63:0] y;
    logic [127:0] p;
    begin
      if ((acc == 48'd0) || (val == 48'd0)) begin
        fpu_multiply = fpu_zero(prev_y);
      end else begin
        m1 = me_man(acc);
        m2 = me_man(val);
        e = me_exp(acc) + me_exp(val) - 32'd64;
        p = me_multiply(m1, m2);
        m1 = p[127:64];
        y = p[63:0];
        if (m1[40] ^ m1[41]) begin
          m1 = m1 >>> 1;
          e = e + 32'd1;
        end
        fpu_multiply = fpu_norm(e, m1, y[47:0], (y != 64'd0), r, prev_y);
      end
    end
  endfunction

  function automatic logic [96:0] fpu_divide(
      input logic [47:0] acc,
      input logic [47:0] val,
      input logic [5:0] r,
      input logic [47:0] prev_y);
    logic [63:0] t;
    logic [95:0] q;
    logic signed [63:0] nm, dm;
    begin
      t = {16'd0, val} ^ ({16'd0, val} << 1);
      if ((t & BIT41) == 64'd0) begin
        fpu_divide = {1'b0, 48'd0, 48'd0};
      end else begin
        nm = me_man(acc);
        dm = me_man(val);
        q = nr_div(nm, me_exp(acc), dm, me_exp(val));
        fpu_divide = fpu_norm(q[95:64], q[63:0], 48'd0, 1'b0, r, prev_y);
      end
    end
  endfunction

  // Top-level CPU floating operation.
  // Result packing: [96]=overflow, [95:48]=Y, [47:0]=A (saturated already).
  function automatic logic [96:0] fpu_exec(
      input logic [4:0] op,
      input logic [47:0] acc,
      input logic [47:0] val,
      input logic [5:0] r,
      input logic [47:0] prev_y,
      input logic [14:0] imm);
    logic [96:0] res;
    logic [95:0] sh;
    logic [47:0] a0;
    int nbits;
    int delta;
    logic [63:0] a64;
    begin
      res = {1'b0, prev_y, 48'd0};
      case (op)
        FPU_ADD:    res = fpu_add(acc, val, 1'b0, 1'b0, r, prev_y);
        FPU_SUB:    res = fpu_add(acc, val, 1'b0, 1'b1, r, prev_y);
        FPU_REVSUB: res = fpu_add(acc, val, 1'b1, 1'b0, r, prev_y);
        FPU_AMX:    res = fpu_add(acc, val, 1'b1, 1'b1, r, prev_y);
        FPU_MUL:    res = fpu_multiply(acc, val, r, prev_y);
        FPU_DIV:    res = fpu_divide(acc, val, r, prev_y);
        FPU_EXP_MEM_ADD: begin
          delta = $signed({25'd0, val[47:41]}) - 64;
          res = fpu_add_exponent(acc, delta, r, prev_y);
        end
        FPU_EXP_MEM_SUB: begin
          delta = 64 - $signed({25'd0, val[47:41]});
          res = fpu_add_exponent(acc, delta, r, prev_y);
        end
        FPU_EXP_IMM_ADD: begin
          delta = $signed({25'd0, imm[6:0]}) - 64;
          res = fpu_add_exponent(acc, delta, r, prev_y);
        end
        FPU_EXP_IMM_SUB: begin
          delta = 64 - $signed({25'd0, imm[6:0]});
          res = fpu_add_exponent(acc, delta, r, prev_y);
        end
        FPU_CHSIGN: res = fpu_change_sign(acc, val[40], r, prev_y);
        FPU_SHIFT_MEM: begin
          nbits = $signed({25'd0, val[47:41]}) - 64;
          sh = fpu_shift(acc, prev_y, nbits);
          res = {1'b0, sh[47:0], sh[95:48]};
        end
        FPU_SHIFT_IMM: begin
          nbits = $signed({25'd0, imm[6:0]}) - 64;
          sh = fpu_shift(acc, prev_y, nbits);
          res = {1'b0, sh[47:0], sh[95:48]};
        end
        FPU_PACK:   res = {1'b0, 48'd0, fpu_pack(acc, val)};
        FPU_UNPACK: res = {1'b0, 48'd0, fpu_unpack(acc, val)};
        FPU_CYCLIC: res = {1'b0, 48'd0, fpu_cyclic_add(acc, val)};
        FPU_COUNT:  res = {1'b0, 48'd0,
                           fpu_cyclic_add(48'(fpu_count_ones(acc)), val)};
        FPU_ANX: begin
          if (acc != 48'd0) begin
            nbits = 48 - fpu_highest_bit(acc);
            sh = fpu_shift(acc, prev_y, nbits);
            res = {1'b0, sh[47:0],
                   fpu_cyclic_add(48'(fpu_highest_bit(acc)), val)};
          end else begin
            res = {1'b0, 48'd0, fpu_cyclic_add(48'd0, val)};
          end
        end
        FPU_YTA: begin
          if ((r & R_LOG) != 6'd0) begin
            res = {1'b0, prev_y, prev_y};
          end else begin
            a0 = (acc & 48'hFE0000000000) | (prev_y & 48'hFFFFFFFFFF);
            delta = $signed({25'd0, imm[6:0]}) - 64;
            res = fpu_add_exponent(a0, delta, r, prev_y);
            if (res[96])
              res[47:0] = SAT;
            res[95:48] = prev_y;
          end
        end
        FPU_RTE: begin
          a64 = ({57'd0, ({1'b0, r} & imm[6:0])} << 41) & M48;
          res = {1'b0, prev_y, a64[47:0]};
        end
        default: res = {1'b0, prev_y, acc};
      endcase
      // The oracle saturates A on overflow for every floating result.
      if (res[96])
        res[47:0] = SAT;
      fpu_exec = res;
    end
  endfunction

endpackage

`endif  // BESM6_FPU_SV
