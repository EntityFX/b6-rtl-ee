  function automatic logic [79:0] bcd_add3(input logic [79:0] q);
    for (int i = 0; i < 20; i = i + 1)
      bcd_add3[i*4 +: 4] = (q[i*4 +: 4] >= 4'd5)
                         ? (q[i*4 +: 4] + 4'd3) : q[i*4 +: 4];
  endfunction

  function automatic logic [3:0] bcd_digit(input logic [79:0] q,
                                           input logic [4:0] idx);
    bcd_digit = q[idx*4 +: 4];
  endfunction

  // Round one 10-digit (40-bit) BCD half at decimal position m and propagate
  // the carry upward within that half.  This is the original 20-digit
  // bcd_round recurrence restricted to digits 0..9; bit 40 is the carry out
  // of the half, so the low and high halves can run in separate cycles.
  // `m` >= 10 means "no digit is rounded here" (the whole half passes
  // through, and the carry out is just rup).
  function automatic logic [40:0] bcd_round10(input logic [39:0] q,
                                              input logic [4:0] m,
                                              input logic rup);
    logic [4:0] s;
    logic       carry;
    carry = rup;
    for (int i = 0; i < 10; i = i + 1) begin
      if (5'(i) >= m) begin
        s = {1'b0, q[i*4 +: 4]} + {4'd0, carry};
        if (s >= 5'd10) begin
          bcd_round10[i*4 +: 4] = s - 5'd10;
          carry = 1'b1;
        end else begin
          bcd_round10[i*4 +: 4] = s[3:0];
          carry = 1'b0;
        end
      end else begin
        bcd_round10[i*4 +: 4] = q[i*4 +: 4];
      end
    end
    bcd_round10[40] = carry;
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
