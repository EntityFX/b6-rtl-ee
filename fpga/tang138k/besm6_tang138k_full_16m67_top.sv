// besm6_tang138k_full_16m67_top -- intermediate 16.667 MHz clock profile.
//
// This is the Tang 138K full machine (64K main, SD/FAT menu + SD media, real
// print/media/math, full 128x48 three-page video, UART, PS/2/keys, timer, RTC)
// with the only change being the clock profile:
//
//   clk_pix = 50 MHz / 2 = 25.000 MHz   (VGA 640x480 pixel clock, unchanged)
//   clk_soc = 50 MHz / 3 = 16.667 MHz   (60 ns period; SoC/UART/SD/RTC/timer)
//
// This is an integer stub (PLL_IMPL=0): no vendor PLL.  It is the legitimate
// intermediate step between the 8.33 MHz first bring-up profile and the 20 MHz
// vendor-PLL profile.  The measured full-machine pre-route estimate is
// 9.09 MHz (docs/performance.md §2.9), so 16.667 MHz is above it and is NOT a
// bring-up profile; it is the next timing experiment after 8.33 MHz.  Only a
// completed P&R with a positive WNS can establish closure.
//
// SOC_CLK_HZ for the divider math is the integer 16_666_666 (50 MHz / 3),
// which the top's elaboration check requires CLK_HZ to match.  Derived values:
//
//   UART divider @115200 : 145 (actual ~114 943 baud, -0.22 %)
//   SD init half         : 21  -> 50/3 MHz / (2*21+1) = 387.6 kHz (< 400 kHz)
//   SD fast SCLK         : 4.17 MHz (clk/4)
//   RTC 10 Hz divider    : 1 666 666
//
// BESM6_NO_HOSTED_MATH is a synthesis-recipe concern (the full math formatter
// is the mapper blocker), not a wrapper parameter; this wrapper keeps the same
// feature set as the 8.33 MHz profile.
//
// The SoC and pixel clocks are separate dividers of V22; the toggle-handshake
// CDC in besm6_tang_video_ui is valid for the resulting asynchronous domains.
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD and VIDEO_ENABLE/VIDEO_COMPACT/
// VIDEO_WIDE128 are elaboration-time pass-throughs; defaults keep the full
// machine.  The clock parameters remain fixed by this wrapper.
//
// See docs/tang138k-clocking.md for the profile table and ordering.
`ifndef BESM6_TANG138K_FULL_16M67_TOP_SV
`define BESM6_TANG138K_FULL_16M67_TOP_SV

module besm6_tang138k_full_16m67_top #(
  // Block/video switches.  Defaults are the full 16.67 MHz experiment.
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
    // 50 MHz / 3, integer truncation: the top checks CLK_HZ == BOARD_CLK_HZ/3.
    .CLK_HZ      (16_666_666),
    .SOC_CLK_DIV (3),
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

`endif  // BESM6_TANG138K_FULL_16M67_TOP_SV
