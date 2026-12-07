// besm6_tang138k_full_8m33_top -- recommended first-bitstream clock profile.
//
// This is the Tang 138K full machine (64K main, SD/FAT menu + SD media, real
// print/media/math, full 128x48 three-page video, UART, PS/2/keys, timer, RTC)
// with the only change being the clock profile:
//
//   clk_pix = 50 MHz / 2 = 25.000 MHz   (VGA 640x480 pixel clock, unchanged)
//   clk_soc = 50 MHz / 6 =  8.333 MHz   (SoC, UART, SD, RTC, timer)
//
// The measured full-machine pre-route estimate on GW5AST-138C is 9.09 MHz for
// clk_soc against a 25 MHz target (docs/performance.md §2.9).  8.333 MHz is
// the first supported profile below that estimate, so it is the recommended
// starting point for a first working bitstream.  This is NOT a timing-closure
// claim: only a completed P&R with a positive WNS can establish closure.
//
// The SoC and pixel clocks are separate dividers of V22; the toggle-handshake
// CDC in besm6_tang_video_ui is valid for the resulting asynchronous domains.
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD and VIDEO_ENABLE/VIDEO_COMPACT/
// VIDEO_WIDE128 are elaboration-time pass-throughs; their defaults reproduce
// the full machine.  Override them with chparam for area experiments.
//
// Build/measure with this module as the top (the Gowin tcl template can also
// select it).  See docs/tang138k-clocking.md for the profile table.
`ifndef BESM6_TANG138K_FULL_8M33_TOP_SV
`define BESM6_TANG138K_FULL_8M33_TOP_SV

module besm6_tang138k_full_8m33_top #(
  // Block/video switches.  Defaults are the recommended full 8.33 MHz build.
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
    // 50 MHz / 6 with integer truncation is 8_333_333; the top checks that
    // CLK_HZ matches BOARD_CLK_HZ/SOC_CLK_DIV exactly.
    .CLK_HZ      (8_333_333),
    .SOC_CLK_DIV (6),
    .UART_BAUD   (115200),
    .VIDEO_ENABLE(VIDEO_ENABLE),
    .VIDEO_COMPACT(VIDEO_COMPACT),
    .VIDEO_WIDE128(VIDEO_WIDE128),
    .ENABLE_INPUT(ENABLE_INPUT),
    .ENABLE_HDMI(ENABLE_HDMI),
    .ENABLE_SD(ENABLE_SD),
    .PLL_IMPL    (0)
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

`endif  // BESM6_TANG138K_FULL_8M33_TOP_SV
