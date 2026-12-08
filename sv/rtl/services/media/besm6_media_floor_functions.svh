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

  // Floor is split into two registered stages so the media service FSM can
  // break the long single-cycle path (sign/abs + leading-one + normalization +
  // 41-bit mask/round on one cycle; second leading-one + final normalization +
  // finish on the next).  `res` carries the already-final result for every
  // early return, so stage 2 is a pure pass-through for those cases.
  typedef struct packed {
    logic [40:0] rr;     // rounded low part for the normal path
    logic [47:0] res;    // final word when `simple`
    logic        nres;   // original sign
    logic        simple; // early-return case already resolved in stage 1
  } b6_floor_pipe_t;

  function automatic b6_floor_pipe_t b6_floor_stage1(input logic [47:0] word);
    automatic b6_floor_pipe_t o;
    automatic int          ea;
    automatic logic [40:0] ra;
    automatic logic [40:0] mask41;
    automatic logic        nres;
    automatic int          h;
    automatic int          d;
    automatic int          sh;
    o = '0;
    ea = int'(word[47:41]);
    ra = word[40:0];
    if (ra == 41'd0) begin
      o.simple = 1'b1;
      o.res    = 48'd0;
      return o;
    end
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
    if (d >= 40) begin
      // Too many fractional bits to round: finish directly from the normalized
      // mantissa (no round-up), exactly as the original single-cycle path.
      o.simple = 1'b1;
      o.res    = b6_finish_floor(ea, ra, nres);
      return o;
    end
    if (d < 0) begin
      // |value| < 1: positive floors to 0, negative rounds toward -inf.
      o.simple = 1'b1;
      o.res    = nres ? b6_finish_floor(64, (41'd1 << 40), 1'b1) : 48'd0;
      return o;
    end
    sh = 40 - d;
    o.rr   = ra >> sh;
    // The compare only consumes bits [40:0], so a 41-bit mask is exact and
    // avoids a 64-bit shifter on the critical path.
    mask41 = (41'd1 << sh) - 41'd1;
    if (nres && ((ra & mask41) != 41'd0))
      o.rr = o.rr + 41'd1;
    o.nres = nres;
    if (o.rr == 41'd0) begin
      o.simple = 1'b1;
      o.res    = 48'd0;
    end else begin
      o.simple = 1'b0;
      o.res    = 48'd0;
    end
    return o;
  endfunction

  function automatic logic [47:0] b6_floor_stage2(input b6_floor_pipe_t p);
    automatic logic [40:0] rr;
    automatic int          h;
    if (p.simple)
      return p.res;
    rr = p.rr;
    if (rr == 41'd0)
      return 48'd0;
    h = hb41_floor(rr);
    rr = rr << (39 - h);
    return b6_finish_floor(65 + h, rr, p.nres);
  endfunction

  // Single-cycle reference: kept as the canonical combinational definition and
  // for the function-split source check.  The media FSM uses the two stages
  // above with a register in between, so this full path is not instantiated.
  function automatic logic [47:0] b6_floor(input logic [47:0] word);
    b6_floor = b6_floor_stage2(b6_floor_stage1(word));
  endfunction
