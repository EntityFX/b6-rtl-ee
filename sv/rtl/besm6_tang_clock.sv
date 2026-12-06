// besm6_tang_clock -- Tang Mega 60K/138K Dock 50 MHz clock wrapper.
//
// The Dock oscillator is 50 MHz on V22.  The BESM-6 top historically named its
// input clk_33m_i and defaulted CLK_HZ to 33 MHz; that is not what the board
// provides.  This wrapper is the single place that converts the 50 MHz board
// clock into the internal SoC and pixel clocks.
//
// PLL_IMPL = 0 (default, buildable in the OSS flow)
//   Two independent integer dividers from the same 50 MHz oscillator:
//
//     clk_pix = 50 MHz / 2      = 25.000 MHz   (VGA 640x480@60 pixel clock)
//     clk_soc = 50 MHz / N      (N = SOC_CLK_DIV)
//
//   Supported/recommended SoC divider profiles:
//
//     SOC_CLK_DIV = 2  -> 25.000 MHz   (legacy stub; == clk_pix)
//     SOC_CLK_DIV = 4  -> 12.500 MHz
//     SOC_CLK_DIV = 5  -> 10.000 MHz
//     SOC_CLK_DIV = 6  ->  8.333 MHz   (recommended first working bitstream)
//
//   The pixel clock is deliberately NOT lowered with the SoC clock: the VGA
//   timing and the text-video core need the ~25 MHz pixel rate.  The SoC clock
//   is the one that must close timing; the 138K full-machine pre-route estimate
//   is 9.09 MHz, so 8.33 MHz is the first profile below it (see
//   docs/tang138k-clocking.md).
//
//   N=2 shares the /2 register with the pixel clock (one clock net, the
//   historical behaviour).  N>2 generates a separate slower clock, so the SoC
//   and pixel domains are mesochronous/asynchronous; the toggle-handshake CDC
//   in besm6_tang_video_ui does not rely on any phase relationship.
//
//   BESM6_GOWIN_CLKDIV2 (set by the Tang synthesis recipes)
//     For board synthesis the stub uses the Gowin GW5A HCLK hardware
//     dividers: CLKDIV2 for the fixed 25 MHz pixel clock and, for the SoC
//     clock, either the CLKDIV2 output (N=2), a CLKDIV2 -> CLKDIV chain for
//     N=4/6/8/10, or a standalone CLKDIV for N=5.  This keeps the divided
//     clocks on the HCLK/global clock network instead of the fabric, which is
//     both the vendor-correct design and the fix for the lone raw `DFF` +
//     inverter `LUT1` pair that OSS nextpnr could not place on the dense 138K
//     full machine (create_passthrough_luts: d_net != nullptr).
//
//   The generic path (simulation, Icarus, Gowin-off) uses a toggle FF for the
//   pixel clock and a counter for the SoC clock.
//
//   The stub clock must free-run through reset.  A gated clock would stop the
//   SoC reset synchronizer from ever seeing an edge to initialize on power-up.
//   The divider FFs have initial values so simulation is deterministic; Gowin
//   maps the init value to the FF power-up state.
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
//   frequency.  SOC_CLK_DIV is ignored for PLL_IMPL=1.
//
// The generic stub branch has no vendor primitive and is fully simulatable.
`ifndef BESM6_TANG_CLOCK_SV
`define BESM6_TANG_CLOCK_SV

module besm6_tang_clock #(
  // 0 = integer-divider stub, 1 = use the generated Gowin PLLA wrapper.
  parameter int PLL_IMPL = 0,
  // Stub only: clk_soc = 50 MHz / SOC_CLK_DIV.  2 = 25 MHz (legacy),
  // 4 = 12.5 MHz, 5 = 10 MHz, 6 = 8.333 MHz.  Any integer >= 2 is legal; the
  // profile table in docs/tang138k-clocking.md documents the tested ones.
  parameter int SOC_CLK_DIV = 2
) (
  input  logic clk_50m_i,
  input  logic rst_i,          // asynchronous, active high

  output logic clk_soc_o,      // 50 MHz / SOC_CLK_DIV stub / PLL SoC clock
  output logic clk_pix_o,      // 50 MHz / 2 stub / 25.175 MHz PLL
  output logic clk_pix_5x_o,   // 0 in stub / 125.875 MHz PLL
  output logic pll_locked_o,
  output logic clock_stub_o    // 1 = clocks are the non-PLL stub
);

  // The stub pixel clock is fixed at 50/2 by the VGA 640x480 requirement.
  localparam int PIX_CLK_DIV = 2;

  // Stub SoC divider geometry: high phase is ceil(N/2), low phase floor(N/2).
  localparam int SOC_HI   = (SOC_CLK_DIV + 1) / 2;
  localparam int SOC_LAST = SOC_CLK_DIV - 1;
  localparam int SOC_CNT_W = (SOC_CLK_DIV <= 2) ? 1 : $clog2(SOC_CLK_DIV);

  // Elaboration checks.  Icarus/Verilator evaluate these; synthesis ignores
  // them, and the Python test suite also checks the parameter table.
  initial begin
    if (SOC_CLK_DIV < 2) begin
      $error("besm6_tang_clock: SOC_CLK_DIV must be >= 2");
    end
    if (SOC_CLK_DIV > 64) begin
      $error("besm6_tang_clock: SOC_CLK_DIV > 64 is not a sensible stub");
    end
    if (PLL_IMPL != 0 && PLL_IMPL != 1) begin
      $error("besm6_tang_clock: PLL_IMPL must be 0 or 1");
    end
  end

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
    end else begin : g_stub
`ifdef BESM6_GOWIN_CLKDIV2
      // ------------------------------------------------------------------
      // Board synthesis: Gowin GW5A HCLK hardware dividers.
      //
      //   clk_pix = CLKDIV2(50 MHz)          = 25 MHz
      //   clk_soc = N=2  : CLKDIV2 output
      //             N=4  : CLKDIV2 -> CLKDIV(2)
      //             N=5  : CLKDIV(5) from the 50 MHz pin
      //             N=6  : CLKDIV2 -> CLKDIV(3)
      //             N=8  : CLKDIV2 -> CLKDIV(4)
      //             N=10 : CLKDIV2 -> CLKDIV(5)
      //
      // place_5a_hclks() sees the CLKDIV2 -> CLKDIV connection and places the
      // pair in one HCLK section, which is the configuration the vendor IDE
      // uses.  Other divisors keep the portable counter below.
      // ------------------------------------------------------------------
      logic pix_clk_hw;

      CLKDIV2 u_pix_clkdiv2 (
        .HCLKIN (clk_50m_i),
        .RESETN (1'b1),           // free-running; board reset is separate
        .CLKOUT (pix_clk_hw)
      );

      assign clk_pix_o    = pix_clk_hw;
      assign clk_pix_5x_o = 1'b0;
      assign pll_locked_o = 1'b1;
      assign clock_stub_o = 1'b1;

      if (SOC_CLK_DIV == 2) begin : g_soc_hw_shared
        assign clk_soc_o = pix_clk_hw;
      end else if (SOC_CLK_DIV == 4) begin : g_soc_hw_div4
        CLKDIV #(.DIV_MODE("2")) u_soc_clkdiv (
          .HCLKIN (pix_clk_hw),
          .RESETN (1'b1),
          .CALIB  (1'b0),
          .CLKOUT (clk_soc_o)
        );
      end else if (SOC_CLK_DIV == 6) begin : g_soc_hw_div6
        CLKDIV #(.DIV_MODE("3")) u_soc_clkdiv (
          .HCLKIN (pix_clk_hw),
          .RESETN (1'b1),
          .CALIB  (1'b0),
          .CLKOUT (clk_soc_o)
        );
      end else if (SOC_CLK_DIV == 8) begin : g_soc_hw_div8
        CLKDIV #(.DIV_MODE("4")) u_soc_clkdiv (
          .HCLKIN (pix_clk_hw),
          .RESETN (1'b1),
          .CALIB  (1'b0),
          .CLKOUT (clk_soc_o)
        );
      end else if (SOC_CLK_DIV == 10) begin : g_soc_hw_div10
        CLKDIV #(.DIV_MODE("5")) u_soc_clkdiv (
          .HCLKIN (pix_clk_hw),
          .RESETN (1'b1),
          .CALIB  (1'b0),
          .CLKOUT (clk_soc_o)
        );
      end else if (SOC_CLK_DIV == 5) begin : g_soc_hw_div5
        // Odd divisor: a single /5 from the 50 MHz pin (25 MHz is 2.5x).
        CLKDIV #(.DIV_MODE("5")) u_soc_clkdiv (
          .HCLKIN (clk_50m_i),
          .RESETN (1'b1),
          .CALIB  (1'b0),
          .CLKOUT (clk_soc_o)
        );
      end else begin : g_soc_sw
        logic [SOC_CNT_W-1:0] soc_cnt_q = '0;
        logic                 soc_clk_q = 1'b0;

        always_ff @(posedge pix_clk_hw) begin
          if (soc_cnt_q == SOC_CNT_W'(SOC_LAST)) begin
            soc_cnt_q <= '0;
          end else begin
            soc_cnt_q <= soc_cnt_q + 1'b1;
          end

          if (soc_cnt_q == SOC_CNT_W'(SOC_LAST)) begin
            soc_clk_q <= 1'b1;
          end else if (soc_cnt_q == SOC_CNT_W'(SOC_HI - 1)) begin
            soc_clk_q <= 1'b0;
          end
        end

        assign clk_soc_o = soc_clk_q;
      end
`else
      // ------------------------------------------------------------------
      // Generic / simulation path: fabric toggle and counter.
      // ------------------------------------------------------------------
      logic pix_clk_q = 1'b0;

      always_ff @(posedge clk_50m_i) begin
        pix_clk_q <= ~pix_clk_q;
      end

      assign clk_pix_o    = pix_clk_q;
      assign clk_pix_5x_o = 1'b0;
      assign pll_locked_o = 1'b1;
      assign clock_stub_o = 1'b1;

      if (SOC_CLK_DIV == PIX_CLK_DIV) begin : g_soc_shared
        assign clk_soc_o = pix_clk_q;
      end else begin : g_soc_div
        logic [SOC_CNT_W-1:0] soc_cnt_q = '0;
        logic                 soc_clk_q = 1'b0;

        always_ff @(posedge clk_50m_i) begin
          if (soc_cnt_q == SOC_CNT_W'(SOC_LAST)) begin
            soc_cnt_q <= '0;
          end else begin
            soc_cnt_q <= soc_cnt_q + 1'b1;
          end

          // Register the comparator so the clock net is driven by a single
          // flop and cannot glitch when the counter changes several bits.
          if (soc_cnt_q == SOC_CNT_W'(SOC_LAST)) begin
            soc_clk_q <= 1'b1;                 // period boundary: high phase
          end else if (soc_cnt_q == SOC_CNT_W'(SOC_HI - 1)) begin
            soc_clk_q <= 1'b0;                 // after ceil(N/2) high cycles
          end
        end

        assign clk_soc_o = soc_clk_q;
      end
`endif
    end
  endgenerate

endmodule

`endif  // BESM6_TANG_CLOCK_SV
