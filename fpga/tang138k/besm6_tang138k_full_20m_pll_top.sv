// besm6_tang138k_full_20m_pll_top -- optional 20 MHz performance profile.
//
// The integer-divider stub cannot produce a true 20 MHz clock from the 50 MHz
// V22 oscillator: a 20 MHz period is 2.5 input cycles, and any clock toggled on
// 50 MHz edges must alternate 2-cycle (40 ns) and 3-cycle (60 ns) periods.  The
// shortest period is therefore 40 ns = 25 MHz, so the timing constraint is
// still 25 MHz (and a fixed 2/3 duty pattern is only 10 MHz).  A jittered
// "20 MHz average" stub is therefore NOT a useful performance profile.
//
// 20 MHz is only feasible with the vendor PLLA (PLL_IMPL=1).  This wrapper
// selects that path:
//
//   clk_soc  = 20.000 MHz   (UART 174, SD init half 25, RTC 2 000 000)
//   clk_pix  = 25.175 MHz   (nominal VGA; unchanged pixel path)
//
// Suggested SoC PLLA settings (verify the VCO range in the Gowin IP Core
// Generator; the generated wrapper is vendor IP and is not committed):
//
//   fclkin = 50 MHz
//   IDIV   = 2      -> phase detector 25 MHz
//   MDIV   = 32     -> VCO 800 MHz
//   ODIV   = 40     -> CLKOUT0 20.000 MHz
//
// The pixel clock needs a separate output/PLLA at 25.175 MHz (and 5x =
// 125.875 MHz for TMDS).  The existing SDC records the 50 MHz x 1007/2000
// pixel ratio; the IP generator chooses the nearest legal PLLA settings, as
// on the existing 25.175 MHz path.
//
// STATUS: optional performance profile, NOT a first bring-up.  The full-machine
// pre-route estimate is 9.09 MHz, so 20 MHz is far above it; it is only viable
// after pipelining/optimisation or a completed P&R that closes at 20 MHz.
// 8.33 MHz (besm6_tang138k_full_8m33_top) remains the recommended first
// bitstream.  No timing-closure/bitstream claim is made here.
//
// This module has the same board ports as besm6_tang138k_full_top.  It
// elaborates without the vendor IP but holds the clocks low (the PLL_IMPL=1
// seam in besm6_tang_clock), so it cannot run in simulation until the generated
// wrapper is supplied.
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD and VIDEO_ENABLE/VIDEO_COMPACT/
// VIDEO_WIDE128 are pass-throughs; defaults keep the full 20 MHz build.
`ifndef BESM6_TANG138K_FULL_20M_PLL_TOP_SV
`define BESM6_TANG138K_FULL_20M_PLL_TOP_SV

module besm6_tang138k_full_20m_pll_top #(
  // Block/video switches.  Defaults are the optional full 20 MHz PLL profile.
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
    .CLK_HZ         (20_000_000),   // PLL_IMPL=1: actual SoC clock
    .SOC_CLK_DIV    (2),            // ignored for the PLL path
    .VIDEO_CLK_HZ   (25_175_000),   // nominal VGA pixel clock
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

`endif  // BESM6_TANG138K_FULL_20M_PLL_TOP_SV
