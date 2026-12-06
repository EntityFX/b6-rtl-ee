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
