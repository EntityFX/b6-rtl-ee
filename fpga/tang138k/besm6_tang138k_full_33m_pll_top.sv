// besm6_tang138k_full_33m_pll_top -- 33.333 MHz ("native" BESM-6 clock) profile.
//
// TARGET: this is the long-term performance target, not a bring-up profile.
// Reaching it requires a staged program (see docs/roadmap-frequency.md); the
// current routed full machine is 8.79 MHz and the core-only OOC is 20.31 MHz.
//
// 33.333 MHz cannot be produced by the integer stub: 50/33.333 = 1.5 input
// cycles, and a clock toggled on 50 MHz edges can only have integer high/low
// phases (20 ns granularity).  The only legal source is the vendor PLLA
// (PLL_IMPL=1).
//
// Suggested PLLA settings (verify the VCO range in the Gowin IP Core Generator;
// the generated wrapper is vendor IP and is not committed here):
//
//   fclkin = 50 MHz
//   IDIV   = 2      -> phase detector 25 MHz
//   MDIV   = 32     -> VCO 800 MHz
//   ODIV   = 24     -> CLKOUT0 33.333 MHz  (SoC)
//   ODIV   = 32     -> CLKOUT1 25.000 MHz  (pixel / VGA)
//
// STATUS: the PLL_IMPL=1 seam in besm6_tang_clock holds the clocks low until
// the generated PLLA wrapper is supplied, so this top elaborates but does not
// run in simulation and has no OSS bitstream (apycula/gowin_pack does not
// implement the GW5AST-138C PLLA fuse map).  No timing/bitstream claim follows
// from this file.  See docs/tang138k-clocking.md and docs/roadmap-frequency.md.
//
// Board ports match besm6_tang138k_full_top (the RGB666 board wrapper derives
// from the same full_top; a 33 MHz board artifact is a later stage).
`ifndef BESM6_TANG138K_FULL_33M_PLL_TOP_SV
`define BESM6_TANG138K_FULL_33M_PLL_TOP_SV

module besm6_tang138k_full_33m_pll_top #(
  parameter bit ENABLE_INPUT  = 1'b1,
  parameter bit ENABLE_HDMI   = 1'b1,
  parameter bit ENABLE_SD     = 1'b1,
  parameter bit VIDEO_ENABLE  = 1'b1,
  parameter bit VIDEO_COMPACT = 1'b0,
  parameter bit VIDEO_WIDE128 = 1'b1
) (
  input  logic        clk_50m_i,
  input  logic        dock_rst_n_i,   // active-low Dock key AA13

  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  input  logic [2:0]  key_i     = 3'b111,
  input  logic        ps2_clk_i = 1'b1,
  input  logic        ps2_data_i = 1'b1,
  output logic        pclk_o,
  output logic        hsync_o,
  output logic        vsync_o,
  output logic        de_o,
  output logic [23:0] rgb_o,
  output logic [1:0]  page_sel_o,
  output logic [2:0]  tmds_d_p_o,
  output logic [2:0]  tmds_d_n_o,
  output logic        tmds_clk_p_o,
  output logic        tmds_clk_n_o,
  output logic        hpd_en_o,

  output logic [7:0]  led_o
);
  besm6_tang138k_full_top #(
    .CLK_HZ         (33_333_333),   // PLL_IMPL=1: actual SoC clock
    .SOC_CLK_DIV    (2),            // ignored for the PLL path
    .VIDEO_CLK_HZ   (25_000_000),   // VGA pixel clock
    .UART_BAUD      (115200),
    .VIDEO_ENABLE   (VIDEO_ENABLE),
    .VIDEO_COMPACT  (VIDEO_COMPACT),
    .VIDEO_WIDE128  (VIDEO_WIDE128),
    .ENABLE_INPUT   (ENABLE_INPUT),
    .ENABLE_HDMI    (ENABLE_HDMI),
    .ENABLE_SD      (ENABLE_SD),
    .PLL_IMPL       (1)
  ) dut (
    .clk_50m_i(clk_50m_i),
    .dock_rst_n_i(dock_rst_n_i),
    .uart_rx_i(uart_rx_i),
    .uart_tx_o(uart_tx_o),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),
    .key_i(key_i),
    .ps2_clk_i(ps2_clk_i),
    .ps2_data_i(ps2_data_i),
    .pclk_o(pclk_o),
    .hsync_o(hsync_o),
    .vsync_o(vsync_o),
    .de_o(de_o),
    .rgb_o(rgb_o),
    .page_sel_o(page_sel_o),
    .tmds_d_p_o(tmds_d_p_o),
    .tmds_d_n_o(tmds_d_n_o),
    .tmds_clk_p_o(tmds_clk_p_o),
    .tmds_clk_n_o(tmds_clk_n_o),
    .hpd_en_o(hpd_en_o),
    .led_o(led_o)
  );
endmodule

`endif  // BESM6_TANG138K_FULL_33M_PLL_TOP_SV
