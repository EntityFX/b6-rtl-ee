// besm6_vga_444 -- 24-bit RGB pixel stream to a 4-4-4 VGA port.
//
// The text core produces 8:8:8 RGB.  A 12-bit VGA resistor DAC only needs the
// four MSBs per component, which is the standard 4-4-4 mapping:
//
//   vga_r_o = rgb_i[23:20]
//   vga_g_o = rgb_i[15:12]
//   vga_b_o = rgb_i[7:4]
//
// hsync/vsync are passed through unchanged (active low, VGA polarity) and de
// is the active-high display enable.  This block is purely combinational and
// contains no board, DAC or electrical model: it only selects the source bits.
// The analog network remains an external board item (see docs/vga-board.md).
`ifndef BESM6_VGA_444_SV
`define BESM6_VGA_444_SV

/* verilator lint_off UNUSEDSIGNAL */
module besm6_vga_444 (
  input  logic [23:0] rgb_i,
  input  logic        hsync_i,
  input  logic        vsync_i,
  input  logic        de_i,

  output logic [3:0]  vga_r_o,
  output logic [3:0]  vga_g_o,
  output logic [3:0]  vga_b_o,
  output logic        vga_hsync_o,
  output logic        vga_vsync_o,
  output logic        vga_de_o
);

  assign vga_r_o     = rgb_i[23:20];
  assign vga_g_o     = rgb_i[15:12];
  assign vga_b_o     = rgb_i[7:4];
  assign vga_hsync_o = hsync_i;
  assign vga_vsync_o = vsync_i;
  assign vga_de_o    = de_i;

endmodule
/* verilator lint_on UNUSEDSIGNAL */

`endif  // BESM6_VGA_444_SV
