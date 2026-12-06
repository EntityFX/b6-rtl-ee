  function automatic int hb41_floor(input logic [40:0] v);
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
    hb41_floor = h;
  endfunction

  function automatic logic [47:0] b6_finish_floor(input int er,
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
      return neg ? 48'hFF0000000000 : 48'hFEFFFFFFFFFF;
    m = neg ? (~mag + 41'd1) : mag;
    return {er[6:0], m};
  endfunction

  function automatic logic [47:0] b6_floor(input logic [47:0] word);
    int          ea;  // signed: normalization may make the exponent negative
    logic [40:0] ra;
    logic [40:0] rr;
    logic [63:0] mask64;
    logic        nres;
    int          h;
    int          d;
    int          sh;
    ea = int'(word[47:41]);
    ra = word[40:0];
    if (ra == 41'd0)
      return 48'd0;
    nres = ra[40];
    if (nres)
      ra = (~ra + 41'd1);
    h = hb41_floor(ra);
    if (h < 39) begin
      ra = ra << (39 - h);
      ea = ea - (39 - h);
    end else if (h > 39) begin
      ra = ra >> (h - 39);
      ea = ea + (h - 39);
    end
    d = ea - 64;
    if (d >= 40)
      return b6_finish_floor(ea, ra, nres);
    if (d < 0)
      return nres ? b6_finish_floor(64, (41'd1 << 40), 1'b1) : 48'd0;
    sh = 40 - d;
    rr = ra >> sh;
    mask64 = (64'd1 << sh) - 64'd1;
    if (nres && ((ra & mask64[40:0]) != 41'd0))
      rr = rr + 41'd1;
    if (rr == 41'd0)
      return 48'd0;
    h = hb41_floor(rr);
    rr = rr << (39 - h);
    return b6_finish_floor(65 + h, rr, nres);
  endfunction
