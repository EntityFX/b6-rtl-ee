// besm6_gowin_pll_66m_template -- PLLA wrapper placeholder for the 66.667 MHz profile.
//
// THIS FILE IS A TEMPLATE / PLACEHOLDER, NOT VENDOR IP.
// It is NOT synthesizable as a working clock source: the body ties every clock
// low and asserts nothing.  Do not program a board from a build that uses this
// file unchanged.  It exists only to pin down the port seam that the generated
// Gowin PLLA wrapper must satisfy.
//
// Seam: `besm6_tang_clock` (`PLL_IMPL=1`, `BESM6_GOWIN_PLL` defined) expects a
// module with exactly these ports:
//
//   input  clk_50m_i     50 MHz Dock oscillator (V22)
//   input  rst_i         asynchronous, active high
//   output clk_soc_o     SoC clock        -> 66.667 MHz
//   output clk_pix_o     pixel clock      -> 25.000 MHz
//   output clk_pix_5x_o  5x pixel clock   -> unused here (tie 0; no HDMI)
//   output pll_locked_o  PLLA lock
//
// Do NOT invent Gowin PLLA port names.  Generate the IP in the Gowin IP Core
// Generator, then copy its generated wrapper and connect its real ports by
// hand.  The generated module is vendor IP and is intentionally not committed.
//
// IP Core Generator settings (verify the VCO range in your Gowin version):
//
//   Device       : GW5AST-LV138PG484A  (GW5AST-138)
//   Module       : PLLA
//   fclkin       : 50.000 MHz
//   IDIV         : 2   -> phase detector 25 MHz
//   MDIV         : 32  -> VCO 800 MHz
//   CLKOUT0      : ODIV = 12 -> 66.667 MHz  (SoC)   [800 / 12]
//   CLKOUT1      : ODIV = 32 -> 25.000 MHz  (pixel) [800 / 32]
//   CLKOUT2      : not used (5x = 125 MHz = 800/6.4, not an integer ODIV)
//
// `clk_pix_5x_o` is unused by this profile: the selected board wrapper
// (`besm6_tang138k_vga_board_66m_top`) drops HDMI/TMDS and sets
// `HDMI_PHY_IMPL=0`, and VCO=800 MHz cannot produce an integer 125 MHz.  The
// generated PLLA therefore needs only two outputs; tie `clk_pix_5x_o` to 0.
//
// To use:
//   1. Generate the PLLA wrapper in Gowin EDA with the settings above.
//   2. Either rename that wrapper to `besm6_gowin_pll` and replace the body
//      below, or keep it and wire it inside the `BESM6_GOWIN_PLL` branch of
//      `sv/rtl/platform/besm6_tang_clock.sv`.
//   3. Define `BESM6_GOWIN_PLL` in the synthesis options and confirm 15 ns
//      SoC / 40 ns pixel in the vendor timing report.
`ifndef BESM6_GOWIN_PLL_66M_TEMPLATE_SV
`define BESM6_GOWIN_PLL_66M_TEMPLATE_SV

module besm6_gowin_pll_66m_template (
  input  logic clk_50m_i,
  input  logic rst_i,

  output logic clk_soc_o,
  output logic clk_pix_o,
  output logic clk_pix_5x_o,
  output logic pll_locked_o
);

  // ------------------------------------------------------------------------
  // PLACEHOLDER BODY -- replace with the generated Gowin PLLA instance.
  //
  // Holding every output low matches the current `PLL_IMPL=1` seam behaviour:
  // the SoC/pixel domains never start, so the design cannot silently run at
  // the wrong frequency.  It is intentionally not a usable clock source.
  // ------------------------------------------------------------------------
  assign clk_soc_o    = 1'b0;
  assign clk_pix_o    = 1'b0;
  assign clk_pix_5x_o = 1'b0;
  assign pll_locked_o = 1'b0;

endmodule

`endif  // BESM6_GOWIN_PLL_66M_TEMPLATE_SV
