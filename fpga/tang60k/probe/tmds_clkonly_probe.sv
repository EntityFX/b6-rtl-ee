// Supplementary probe: PLLA + TLVDS_OBUF clock lane only, no OSER10.
module tmds_clkonly_probe (
  input  wire clk,
  output wire tmds_clk_p,
  output wire tmds_clk_n,
  output wire pll_lock_o
);
  wire clk_pix, clk_5x, pll_lock;
  wire gw_gnd = 1'b0;
  wire clkfbout;
  PLLA u_pll (
    .LOCK(pll_lock), .CLKOUT0(clk_pix), .CLKOUT1(clk_5x),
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
  defparam u_pll.CLKOUT0_EN = "TRUE";
  defparam u_pll.CLKOUT1_EN = "TRUE";
  defparam u_pll.CLKOUT2_EN = "FALSE";
  defparam u_pll.CLKOUT3_EN = "FALSE";
  defparam u_pll.CLKOUT4_EN = "FALSE";
  defparam u_pll.CLKOUT5_EN = "FALSE";
  defparam u_pll.CLKOUT6_EN = "FALSE";
  defparam u_pll.CLKFB_SEL = "INTERNAL";
  defparam u_pll.DYN_DPA_EN = "FALSE";
  defparam u_pll.LPF_CAP = 2'b00;
  defparam u_pll.SSC_EN = "FALSE";

  TLVDS_OBUF u_clk (.I(clk_pix), .O(tmds_clk_p), .OB(tmds_clk_n));
  assign pll_lock_o = pll_lock;
endmodule
