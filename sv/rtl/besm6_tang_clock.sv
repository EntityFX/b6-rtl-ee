// besm6_tang_clock -- Tang Mega 60K/138K Dock 50 MHz clock wrapper.
//
// The Dock oscillator is 50 MHz on V22.  The BESM-6 top historically named its
// input clk_33m_i and defaulted CLK_HZ to 33 MHz; that is not what the board
// provides.  This wrapper is the single place that converts the 50 MHz board
// clock into the internal SoC and pixel clocks.
//
// PLL_IMPL = 0 (default, buildable in the OSS flow)
//   A simple divide-by-2 stub: 50 MHz -> 25 MHz for both the SoC and the
//   pixel clock.  25 MHz is within the allowed "25/33" SoC choice and is close
//   to the 25.175 MHz VGA clock.  It is NOT a PLL and the pixel timing is not
//   monitor-certified.  clk_pix_5x_o is low, so the HDMI PHY cannot be used
//   with this stub.  Board synthesis uses the Gowin CLKDIV2 hardware divider
//   when BESM6_GOWIN_CLKDIV2 is defined (see the Tang .ys recipes); simulation
//   and non-Gowin flows keep the portable toggle-FF stub.
//
// PLL_IMPL = 1 (Gowin EDA)
//   Requires a generated Gowin PLLA wrapper (not committed; see
//   docs/dock-pinout.md and docs/tang-video-ui.md).  Suggested settings for
//   the 60K Dock (verify the VCO range in the Gowin IP Core Generator):
//
//     fclkin = 50 MHz
//     IDIV   = 2   -> phase detector 25 MHz
//     MDIV   = 33  -> VCO 825 MHz
//     ODIV   = 25  -> CLKOUT0 33.0 MHz (SoC)
//
//   The pixel PLL needs 25.175 MHz (and 125.875 MHz for 5x TMDS); these are
//   separate generated outputs or a second PLLA instance.  The generated
//   wrapper/instance must replace the stub branch below.  Set BESM6_GOWIN_PLL
//   and instantiate the generated module; otherwise the outputs stay low and
//   pll_locked_o stays low, so a board build cannot silently run at the wrong
//   frequency.
//
// The stub branch has no vendor primitive and is fully simulatable.
`ifndef BESM6_TANG_CLOCK_SV
`define BESM6_TANG_CLOCK_SV

module besm6_tang_clock #(
  // 0 = divide-by-2 stub, 1 = use the generated Gowin PLLA wrapper.
  parameter int PLL_IMPL = 0
) (
  input  logic clk_50m_i,
  input  logic rst_i,          // asynchronous, active high

  output logic clk_soc_o,      // 25 MHz stub / 33 MHz PLL
  output logic clk_pix_o,      // 25 MHz stub / 25.175 MHz PLL
  output logic clk_pix_5x_o,   // 0 in stub / 125.875 MHz PLL
  output logic pll_locked_o,
  output logic clock_stub_o    // 1 = clocks are the non-PLL stub
);

  generate
    if (PLL_IMPL == 1) begin : g_pll
`ifdef BESM6_GOWIN_PLL
      // Replace this comment with the generated Gowin PLLA wrapper, e.g.:
      //
      //   besm6_gowin_pll u_pll (
      //     .clk_50m_i  (clk_50m_i),
      //     .rst_i      (rst_i),
      //     .clk_soc_o  (clk_soc_o),
      //     .clk_pix_o  (clk_pix_o),
      //     .clk_pix_5x_o(clk_pix_5x_o),
      //     .locked_o   (pll_locked_o)
      //   );
      //
      // The generated module is vendor IP and is intentionally not committed
      // to this MIT repository.
      assign clk_soc_o    = 1'b0;
      assign clk_pix_o    = 1'b0;
      assign clk_pix_5x_o = 1'b0;
      assign pll_locked_o = 1'b0;
      assign clock_stub_o = 1'b1;
`else
      // No generated PLL wrapper was supplied.  Hold the design in reset.
      assign clk_soc_o    = 1'b0;
      assign clk_pix_o    = 1'b0;
      assign clk_pix_5x_o = 1'b0;
      assign pll_locked_o = 1'b0;
      assign clock_stub_o = 1'b1;
`endif
    end else begin : g_div2
      // 50 MHz / 2 = 25 MHz.  This is a deliberate, documented stub: it does
      // not pretend to be 33 MHz or 25.175 MHz, and the 5x HDMI clock is
      // unavailable.
      //
      // Two implementations of the same divide-by-2:
      //
      //   BESM6_GOWIN_CLKDIV2 (set by the Tang synthesis recipe)
      //     Use the Gowin GW5A HCLK hardware divider.  This is the correct
      //     way to generate a board clock from a clock pin: the divided clock
      //     lands on the HCLK/global clock network instead of a fabric FF.
      //     It also avoids the lone raw `DFF` + inverter `LUT1` pair that
      //     OSS nextpnr could not place on this dense design (the LUT/DFF
      //     pairing can be broken during legalisation, after which
      //     create_passthrough_luts() asserts because the DFF has no D net).
      //
      //   generic fallback (simulation, Icarus, Gowin-off)
      //     A free-running toggle FF.  It must free-run through reset: a gated
      //     clock would stop the SoC reset synchronizer from ever seeing an
      //     edge to initialize on power-up.  The FF has an initial value so
      //     simulation is deterministic.
`ifdef BESM6_GOWIN_CLKDIV2
      logic clk_div2;

      CLKDIV2 u_clkdiv2 (
        .HCLKIN (clk_50m_i),
        .RESETN (1'b1),          // free-running; board reset is separate
        .CLKOUT (clk_div2)
      );

      assign clk_soc_o    = clk_div2;
      assign clk_pix_o    = clk_div2;
`else
      logic div2_q = 1'b0;

      always_ff @(posedge clk_50m_i) begin
        div2_q <= ~div2_q;
      end

      assign clk_soc_o    = div2_q;
      assign clk_pix_o    = div2_q;
`endif
      assign clk_pix_5x_o = 1'b0;
      assign pll_locked_o = 1'b1;
      assign clock_stub_o = 1'b1;
    end
  endgenerate

endmodule

`endif  // BESM6_TANG_CLOCK_SV
