// Minimal OSS-flow TMDS probe: PLLA -> OSER10 -> ELVDS_OBUF on GW5AT-60B.
// Throw-away probe, not a board design.  No vendor IP is used.
//
// (* BEL = "X144Y37/PLL" *) below is the only way found to move the PLLA to
// the Tang Dock's TMDS PLL site PLL_R[0] in nextpnr-himbaechel; the CST
// `INS_LOC "u_pll" PLL_R[0];` form is rejected.  Removing the attribute
// leaves the PLL at the placer's default slot (X144Y64); routing still fails
// at the same OSER10 FCLK arc.  See docs/hdmi-oss-probe.md.
module tmds_pll_probe (
  input  wire       clk,          // 50 MHz Dock oscillator (V22)
  input  wire [9:0] d,            // fixed TMDS pattern
  output wire       tmds_d_p,
  output wire       tmds_d_n,
  output wire       tmds_clk_p,
  output wire       tmds_clk_n,
  output wire       pll_lock_o
);
  wire clk_pix, clk_5x, pll_lock;
  wire gw_gnd = 1'b0;
  wire clkfbout;

  (* BEL = "X144Y37/PLL" *) PLLA u_pll (
    .LOCK(pll_lock),
    .CLKOUT0(clk_pix),
    .CLKOUT1(clk_5x),
    .CLKOUT2(), .CLKOUT3(), .CLKOUT4(), .CLKOUT5(), .CLKOUT6(),
    .CLKFBOUT(clkfbout),
    .CLKIN(clk), .CLKFB(gw_gnd),
    .RESET(gw_gnd), .PLLPWD(gw_gnd), .RESET_I(gw_gnd), .RESET_O(gw_gnd),
    .PSSEL({gw_gnd, gw_gnd, gw_gnd}), .PSDIR(gw_gnd), .PSPULSE(gw_gnd),
    .SSCPOL(gw_gnd), .SSCON(gw_gnd),
    .SSCMDSEL({gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd}),
    .SSCMDSEL_FRAC({gw_gnd, gw_gnd, gw_gnd}),
    .MDCLK(gw_gnd), .MDOPC({gw_gnd, gw_gnd}), .MDAINC(gw_gnd),
    .MDWDI({gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd, gw_gnd})
  );
  defparam u_pll.FCLKIN = "50";
  defparam u_pll.IDIV_SEL = 1;
  defparam u_pll.FBDIV_SEL = 1;
  defparam u_pll.ODIV0_SEL = 4;
  defparam u_pll.ODIV1_SEL = 20;
  defparam u_pll.ODIV2_SEL = 8;
  defparam u_pll.ODIV3_SEL = 8;
  defparam u_pll.ODIV4_SEL = 8;
  defparam u_pll.ODIV5_SEL = 8;
  defparam u_pll.ODIV6_SEL = 8;
  defparam u_pll.MDIV_SEL = 16;
  defparam u_pll.MDIV_FRAC_SEL = 0;
  defparam u_pll.ODIV0_FRAC_SEL = 0;
  defparam u_pll.CLKOUT0_EN = "TRUE";
  defparam u_pll.CLKOUT1_EN = "TRUE";
  defparam u_pll.CLKOUT2_EN = "FALSE";
  defparam u_pll.CLKOUT3_EN = "FALSE";
  defparam u_pll.CLKOUT4_EN = "FALSE";
  defparam u_pll.CLKOUT5_EN = "FALSE";
  defparam u_pll.CLKOUT6_EN = "FALSE";
  defparam u_pll.CLKFB_SEL = "INTERNAL";
  defparam u_pll.CLKOUT0_DT_DIR = 1'b1;
  defparam u_pll.CLKOUT1_DT_DIR = 1'b1;
  defparam u_pll.CLKOUT2_DT_DIR = 1'b1;
  defparam u_pll.CLKOUT3_DT_DIR = 1'b1;
  defparam u_pll.CLKOUT0_DT_STEP = 0;
  defparam u_pll.CLKOUT1_DT_STEP = 0;
  defparam u_pll.CLKOUT2_DT_STEP = 0;
  defparam u_pll.CLKOUT3_DT_STEP = 0;
  defparam u_pll.DYN_DPA_EN = "FALSE";
  defparam u_pll.DYN_PE0_SEL = "FALSE";
  defparam u_pll.DYN_PE1_SEL = "FALSE";
  defparam u_pll.DYN_PE2_SEL = "FALSE";
  defparam u_pll.DYN_PE3_SEL = "FALSE";
  defparam u_pll.DYN_PE4_SEL = "FALSE";
  defparam u_pll.DYN_PE5_SEL = "FALSE";
  defparam u_pll.DYN_PE6_SEL = "FALSE";
  defparam u_pll.DE0_EN = "FALSE";
  defparam u_pll.DE1_EN = "FALSE";
  defparam u_pll.DE2_EN = "FALSE";
  defparam u_pll.DE3_EN = "FALSE";
  defparam u_pll.DE4_EN = "FALSE";
  defparam u_pll.DE5_EN = "FALSE";
  defparam u_pll.DE6_EN = "FALSE";
  defparam u_pll.RESET_I_EN = "FALSE";
  defparam u_pll.RESET_O_EN = "FALSE";
  defparam u_pll.LPF_CAP = 2'b00;
  defparam u_pll.SSC_EN = "FALSE";

  wire ser;
  OSER10 u_oser (
    .Q(ser),
    .D0(d[0]), .D1(d[1]), .D2(d[2]), .D3(d[3]), .D4(d[4]),
    .D5(d[5]), .D6(d[6]), .D7(d[7]), .D8(d[8]), .D9(d[9]),
    .PCLK(clk_pix), .FCLK(clk_5x), .RESET(1'b0)
  );

  ELVDS_OBUF u_data (.I(ser),     .O(tmds_d_p),   .OB(tmds_d_n));
  ELVDS_OBUF u_clk  (.I(clk_pix), .O(tmds_clk_p), .OB(tmds_clk_n));
  assign pll_lock_o = pll_lock;
endmodule
