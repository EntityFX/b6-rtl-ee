  function automatic logic [7:0] hex_digit(input logic [3:0] v);
    hex_digit = (v < 4'd10) ? (8'h30 + {4'd0, v}) : (8'h41 + {4'd0, v} - 8'd10);
  endfunction

  function automatic logic [7:0] dec_digit(input logic [7:0] v);
    dec_digit = 8'h30 + (v % 8'd10);
  endfunction

  // Decimal digit for a 0..15 value: no divider, just one compare/subtract.
  function automatic logic [7:0] dec_digit4(input logic [3:0] v);
    dec_digit4 = 8'h30 + ((v >= 4'd10) ? (v - 4'd10) : {4'd0, v});
  endfunction

  // ── grouped octal formatting (BESM-6 monitor convention) ─────────────
  // A field of `digits` octal digits is grouped in threes from the right; the
  // leftmost group may be one or two digits.  Group separators are single
  // spaces.  Examples:
  //   48-bit: 0 000 000 000 000 000   (16 digits / 21 chars)
  //   64-bit: 0 000 000 000 000 000 000 000 (22 digits / 29 chars)
  //   15-bit: 00 000                  (5 digits / 6 chars)
  //    6-bit: 00                      (2 digits / 2 chars)
  function automatic logic [7:0] oct_digit(input logic [2:0] v);
    oct_digit = 8'h30 + {5'd0, v};
  endfunction

  // The digit index and shift amount are small unsigned fields.  Keeping them
  // narrow (instead of the original 32-bit signed `int`) removes a long adder
  // chain from the DEBUG/MEM page formatter, which is the register-to-register
  // path from the page column counter to the page RAM write data.  `digits`
  // and `start` are constant at every call site, so their arithmetic folds.
  function automatic logic [7:0] oct_digit_at(input logic [63:0] v,
                                               input int digits,
                                               input logic [5:0] n);
    automatic logic [5:0] shift;
    shift = 6'((digits - 1) * 3) - (n * 6'd3);
    oct_digit_at = oct_digit(3'((v >> shift) & 64'h7));
  endfunction

  function automatic logic [7:0] oct_field_char(input logic [63:0] v,
                                                 input int digits,
                                                 input int start,
                                                 input logic [6:0] col);
    automatic logic [7:0] off, loc, n;
    automatic logic [5:0] lead;
    if (int'(col) < start) begin
      // Compare in the narrow column domain so the old signed 32-bit `off < 0`
      // test does not synthesize a wide subtractor.
      oct_field_char = SPACE;
    end else begin
      off = 8'(int'(col) - start);
      lead = 6'(digits % 3);
      if (lead == 0)
        lead = 6'd3;
      if (off < lead)
        oct_field_char = oct_digit_at(v, digits, 6'(off));
      else begin
        loc = off - lead;
        if ((loc % 4) == 0)
          oct_field_char = SPACE;
        else begin
          // 8 bits keep the out-of-field value distinguishable so the
          // `n >= digits` test still yields SPACE, exactly as before.
          n = lead + 8'((loc / 4) * 3 + (loc % 4) - 1);
          if (n >= 8'(digits))
            oct_field_char = SPACE;
          else
            oct_field_char = oct_digit_at(v, digits, 6'(n));
        end
      end
    end
  endfunction

  // Memory addresses: exactly the view's octal digit count (5 for a 15-bit
  // main memory, 6 for 16/17-bit, 7 for 21-bit media), no group separators.
  function automatic logic [7:0] oct_addr_char(input logic [20:0] addr,
                                                input int digits,
                                                input int start,
                                                input logic [6:0] col);
    automatic logic [6:0] off;
    if (int'(col) < start) begin
      oct_addr_char = SPACE;
    end else begin
      off = 7'(int'(col) - start);
      if (off >= 7'(digits))
        oct_addr_char = SPACE;
      else
        oct_addr_char = oct_digit_at({43'd0, addr}, digits, 6'(off));
    end
  endfunction

  // Hex digit `col - start` of `digits` MSB-first digits.
  function automatic logic [7:0] hex_at(input logic [63:0] v,
                                        input int start,
                                        input int digits,
                                        input logic [6:0] col);
    automatic int idx;
    idx = int'(col) - start;
    if (idx < 0 || idx >= digits)
      hex_at = SPACE;
    else
      hex_at = hex_digit(v[4 * (digits - 1 - idx) +: 4]);
  endfunction
