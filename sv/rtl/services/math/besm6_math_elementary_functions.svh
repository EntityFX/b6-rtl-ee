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
