  generate
    if (WIDE128) begin : g_wide_font
      besm6_font5x10 u_font (
        .code  (fb_q[7:0]),
        .row   (vc_d1[3:0]),
        .bitmap(glyph_bits)
      );
    end else begin : g_narrow_font
      besm6_font8x16 u_font (
        .code  (fb_q[7:0]),
        .row   (vc_d1[3:0]),
        .bitmap(glyph_bits)
      );
    end
  endgenerate
