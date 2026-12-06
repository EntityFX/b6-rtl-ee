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
