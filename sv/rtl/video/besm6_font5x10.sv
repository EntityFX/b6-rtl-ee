// besm6_font5x10 -- original 5x7 glyphs in a 5x10 cell for the 128x48 grid.
//
// The glyph table is the same table authored for this project and used by
// besm6_font8x16.  A 5x7 pattern occupies rows 1..7 of the 5x10 cell, with
// row 0 and rows 8..9 blank: a 3-row vertical gap.  The cell is exactly one
// 640/128 = 5 pixel column and one 480/48 = 10 pixel line, so a 128-character
// printer record fills a 640-pixel line with no horizontal padding or fold.
//
// The returned bitmap uses bits [4:0], bit 4 leftmost.  The video core
// selects bit (CELL_W-1 - hc_in_cell) for a 5x10 cell.
`ifndef BESM6_FONT5X10_SV
`define BESM6_FONT5X10_SV

module besm6_font5x10 (
  input  logic [7:0] code,
  input  logic [3:0] row,      // 0..9; 0 and 8..9 are blank
  output logic [7:0] bitmap    // bits [4:0] valid, bit 4 leftmost
);

  // Printable ASCII only.  This is the same 35-bit (5 rows x 7 columns) table
  // authored for besm6_font8x16; no copied or vendor font data is included.
  function automatic logic [34:0] glyph5x7(input logic [7:0] c);
    case (c)
      8'h20: glyph5x7 = 35'h000000000;  // ' '
      8'h21: glyph5x7 = 35'h108421004;  // '!'
      8'h22: glyph5x7 = 35'h294000000;  // '"'
      8'h23: glyph5x7 = 35'h2beafa800;  // '#'
      8'h24: glyph5x7 = 35'h11f4717c4;  // '$'
      8'h25: glyph5x7 = 35'h6744458c0;  // '%'
      8'h26: glyph5x7 = 35'h32544564d;  // '&'
      8'h27: glyph5x7 = 35'h108000000;  // '''
      8'h28: glyph5x7 = 35'h088842082;  // '('
      8'h29: glyph5x7 = 35'h208210888;  // ')'
      8'h2a: glyph5x7 = 35'h02aefbaa0;  // '*'
      8'h2b: glyph5x7 = 35'h0084f9080;  // '+'
      8'h2c: glyph5x7 = 35'h000000188;  // ','
      8'h2d: glyph5x7 = 35'h0000f8000;  // '-'
      8'h2e: glyph5x7 = 35'h00000018c;  // '.'
      8'h2f: glyph5x7 = 35'h044444000;  // '/'
      8'h30: glyph5x7 = 35'h3a33ae62e;  // '0'
      8'h31: glyph5x7 = 35'h11842108e;  // '1'
      8'h32: glyph5x7 = 35'h3a211111f;  // '2'
      8'h33: glyph5x7 = 35'h7c441062e;  // '3'
      8'h34: glyph5x7 = 35'h08ca97c42;  // '4'
      8'h35: glyph5x7 = 35'h7e1e0862e;  // '5'
      8'h36: glyph5x7 = 35'h3110f462e;  // '6'
      8'h37: glyph5x7 = 35'h7c2222108;  // '7'
      8'h38: glyph5x7 = 35'h3a317462e;  // '8'
      8'h39: glyph5x7 = 35'h3a317844c;  // '9'
      8'h3a: glyph5x7 = 35'h018c03180;  // ':'
      8'h3b: glyph5x7 = 35'h018c03110;  // ';'
      8'h3c: glyph5x7 = 35'h088882082;  // '<'
      8'h3d: glyph5x7 = 35'h001f07c00;  // '='
      8'h3e: glyph5x7 = 35'h208208888;  // '>'
      8'h3f: glyph5x7 = 35'h3a2111004;  // '?'
      8'h40: glyph5x7 = 35'h3a216d6ae;  // '@'
      8'h41: glyph5x7 = 35'h3a31fc631;  // 'A'
      8'h42: glyph5x7 = 35'h7a31f463e;  // 'B'
      8'h43: glyph5x7 = 35'h3a308422e;  // 'C'
      8'h44: glyph5x7 = 35'h72518c65c;  // 'D'
      8'h45: glyph5x7 = 35'h7e10f421f;  // 'E'
      8'h46: glyph5x7 = 35'h7e10f4210;  // 'F'
      8'h47: glyph5x7 = 35'h3a30bc62f;  // 'G'
      8'h48: glyph5x7 = 35'h4631fc631;  // 'H'
      8'h49: glyph5x7 = 35'h38842108e;  // 'I'
      8'h4a: glyph5x7 = 35'h1c4210a4c;  // 'J'
      8'h4b: glyph5x7 = 35'h4654c5251;  // 'K'
      8'h4c: glyph5x7 = 35'h42108421f;  // 'L'
      8'h4d: glyph5x7 = 35'h4775ac631;  // 'M'
      8'h4e: glyph5x7 = 35'h47359c631;  // 'N'
      8'h4f: glyph5x7 = 35'h3a318c62e;  // 'O'
      8'h50: glyph5x7 = 35'h7a31f4210;  // 'P'
      8'h51: glyph5x7 = 35'h3a318d64d;  // 'Q'
      8'h52: glyph5x7 = 35'h7a31f5251;  // 'R'
      8'h53: glyph5x7 = 35'h3e107043e;  // 'S'
      8'h54: glyph5x7 = 35'h7c8421084;  // 'T'
      8'h55: glyph5x7 = 35'h46318c62e;  // 'U'
      8'h56: glyph5x7 = 35'h46318c544;  // 'V'
      8'h57: glyph5x7 = 35'h4631ad6aa;  // 'W'
      8'h58: glyph5x7 = 35'h462a22a31;  // 'X'
      8'h59: glyph5x7 = 35'h462a21084;  // 'Y'
      8'h5a: glyph5x7 = 35'h7c222221f;  // 'Z'
      8'h5b: glyph5x7 = 35'h39084210e;  // '['
      8'h5c: glyph5x7 = 35'h410410400;  // '\\'
      8'h5d: glyph5x7 = 35'h38421084e;  // ']'
      8'h5e: glyph5x7 = 35'h115100000;  // '^'
      8'h5f: glyph5x7 = 35'h00000001f;  // '_'
      8'h60: glyph5x7 = 35'h208000000;  // '`'
      8'h61: glyph5x7 = 35'h000e0be2f;  // 'a'
      8'h62: glyph5x7 = 35'h421e8c63e;  // 'b'
      8'h63: glyph5x7 = 35'h000e8422e;  // 'c'
      8'h64: glyph5x7 = 35'h042f8c62f;  // 'd'
      8'h65: glyph5x7 = 35'h000e8fe0e;  // 'e'
      8'h66: glyph5x7 = 35'h1928f2108;  // 'f'
      8'h67: glyph5x7 = 35'h01f18bc2e;  // 'g'
      8'h68: glyph5x7 = 35'h421e8c631;  // 'h'
      8'h69: glyph5x7 = 35'h100c2108e;  // 'i'
      8'h6a: glyph5x7 = 35'h080610a4c;  // 'j'
      8'h6b: glyph5x7 = 35'h4212a6292;  // 'k'
      8'h6c: glyph5x7 = 35'h30842108e;  // 'l'
      8'h6d: glyph5x7 = 35'h001aad631;  // 'm'
      8'h6e: glyph5x7 = 35'h001e8c631;  // 'n'
      8'h6f: glyph5x7 = 35'h000e8c62e;  // 'o'
      8'h70: glyph5x7 = 35'h03d18fa10;  // 'p'
      8'h71: glyph5x7 = 35'h01f18bc21;  // 'q'
      8'h72: glyph5x7 = 35'h0016cc210;  // 'r'
      8'h73: glyph5x7 = 35'h000f8383e;  // 's'
      8'h74: glyph5x7 = 35'h211e42126;  // 't'
      8'h75: glyph5x7 = 35'h00118c72d;  // 'u'
      8'h76: glyph5x7 = 35'h00118c544;  // 'v'
      8'h77: glyph5x7 = 35'h00118d6aa;  // 'w'
      8'h78: glyph5x7 = 35'h001151151;  // 'x'
      8'h79: glyph5x7 = 35'h02318bc2e;  // 'y'
      8'h7a: glyph5x7 = 35'h001f1111f;  // 'z'
      8'h7b: glyph5x7 = 35'h088441082;  // '{'
      8'h7c: glyph5x7 = 35'h108421084;  // '|'
      8'h7d: glyph5x7 = 35'h208411088;  // '}'
      8'h7e: glyph5x7 = 35'h0009b0000;  // '~'
      default: glyph5x7 = 35'h000000000;
    endcase
  endfunction

  logic [34:0] g;
  logic [2:0]  src_row;
  logic [4:0]  row_bits;

  always_comb begin
    // The table's default entry is blank, so the range test is redundant.
    g = glyph5x7(code);
    bitmap = 8'h00;
    src_row = 3'd0;
    row_bits = 5'd0;
    // Rows 1..7 carry the 5x7 glyph; row 0 and rows 8..9 are the 3-row gap.
    if (row >= 4'd1 && row <= 4'd7) begin
      src_row = 3'(row - 4'd1);
      row_bits = g[5*(3'd6 - src_row) +: 5];
      bitmap = {3'b000, row_bits};
    end
  end

endmodule

`endif  // BESM6_FONT5X10_SV
