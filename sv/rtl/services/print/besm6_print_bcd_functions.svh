  function automatic logic [79:0] bcd_add3(input logic [79:0] q);
    for (int i = 0; i < 20; i = i + 1)
      bcd_add3[i*4 +: 4] = (q[i*4 +: 4] >= 4'd5)
                         ? (q[i*4 +: 4] + 4'd3) : q[i*4 +: 4];
  endfunction

  function automatic logic [3:0] bcd_digit(input logic [79:0] q,
                                           input logic [4:0] idx);
    bcd_digit = q[idx*4 +: 4];
  endfunction

  // Round one 5-digit (20-bit) BCD chunk at local decimal position m and
  // propagate the carry upward within that chunk.  This is the original
  // 20-digit bcd_round recurrence restricted to digits 0..4; bit 20 is the
  // carry out of the chunk.  The 20-digit word is processed as four chunks in
  // four cycles, so the carry chain is five digits instead of ten.
  // `m` >= 5 means "no digit is rounded in this chunk" (the whole chunk passes
  // through, and the carry out is just the incoming carry).
  function automatic logic [20:0] bcd_round5(input logic [19:0] q,
                                             input logic [4:0] m,
                                             input logic rup);
    logic [4:0] s;
    logic       carry;
    carry = rup;
    for (int i = 0; i < 5; i = i + 1) begin
      if (5'(i) >= m) begin
        s = {1'b0, q[i*4 +: 4]} + {4'd0, carry};
        if (s >= 5'd10) begin
          bcd_round5[i*4 +: 4] = s - 5'd10;
          carry = 1'b1;
        end else begin
          bcd_round5[i*4 +: 4] = s[3:0];
          carry = 1'b0;
        end
      end else begin
        bcd_round5[i*4 +: 4] = q[i*4 +: 4];
      end
    end
    bcd_round5[20] = carry;
  endfunction

  // {found, highest non-zero decimal digit index}
  function automatic logic [5:0] bcd_high(input logic [79:0] q);
    logic [4:0] h;
    logic       f;
    h = 5'd0; f = 1'b0;
    for (int i = 0; i < 20; i = i + 1)
      if (q[i*4 +: 4] != 4'd0) begin h = 5'(i); f = 1'b1; end
    bcd_high = {f, h};
  endfunction
