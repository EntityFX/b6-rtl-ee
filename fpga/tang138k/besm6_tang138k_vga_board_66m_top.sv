// besm6_tang138k_vga_board_66m_top -- 66.667 MHz full machine, RGB666 LCD pins.
//
// UNVERIFIED TEMPLATE.  Gowin EDA is not installed in this environment, so this
// wrapper has not been synthesized, fitted, timed or programmed.  No fmax /
// closure / bitstream claim follows from this file.
//
// WHY THIS WRAPPER EXISTS (instead of the full_top 66 MHz wrapper)
// ---------------------------------------------------------------
// `besm6_tang138k_full_66m_pll_top` wraps `besm6_tang138k_full_top`, whose
// board ports are rgb_o[23:0] + tmds_* + ps2_* + page_sel_o.  No committed CST
// covers that port set: the Dock has no VGA connector and no PS/2 connector,
// and the HDMI block in tang138k_dock.cst is commented out.  Using that top
// for a vendor project would require inventing/deriving a new CST.
//
// The only in-tree CST whose bits exactly match a wrapper is
// `tang138k_dock_vga_rgb666.cst` (40 pins = 18 standard Dock + 22 RGB666),
// checked by `tools/check_board_cst.py` against
// `besm6_tang138k_vga_board_top`.  This wrapper keeps exactly that 40-bit
// board boundary (same port names), so the verified CST can be used as-is.
// It is the 66.667 MHz variant of `besm6_tang138k_vga_board_top`: the only
// differences are CLK_HZ=66_666_667, VIDEO_CLK_HZ=25_000_000 and PLL_IMPL=1.
//
// 66.667 MHz = 50 MHz * 4/3; the integer divider stub cannot make it, so this
// build needs the generated vendor PLLA (PLL_IMPL=1).  See
// `besm6_gowin_pll_66m_template.sv` and docs/vendor-gowin-66mhz.md.
//
// Board ties identical to `besm6_tang138k_vga_board_top`:
//   key_i[2] -> 1'b1, ps2_clk_i/ps2_data_i -> 1'b1 (no such Dock pins),
//   page_sel_o / tmds_* / hpd_en_o dropped (HDMI_PHY_IMPL=0; no pins),
//   rgb6_* = upper six bits of each 8-bit channel.
`ifndef BESM6_TANG138K_VGA_BOARD_66M_TOP_SV
`define BESM6_TANG138K_VGA_BOARD_66M_TOP_SV

module besm6_tang138k_vga_board_66m_top #(
  // Main memory: 1 = 65536 x 48 (default), 0 = 32768 x 48.
  parameter int MEM_PROFILE = 1,
  parameter int UART_BAUD   = 115200,
  parameter bit ENABLE_MATH  = 1'b1,
  parameter bit ENABLE_PRINT = 1'b1,
  parameter bit ENABLE_MEDIA = 1'b1,
  parameter bit ENABLE_INPUT = 1'b1,
  parameter bit ENABLE_HDMI  = 1'b1,
  parameter bit ENABLE_SD    = 1'b1
) (
  input  logic        clk_50m_i,
  input  logic        dock_rst_n_i,   // active-low Dock reset key AA13

  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  // Two general Dock keys (AB13 / Y12).  AA13 is dock_rst_n_i.
  input  logic [1:0]  key_i     = 2'b11,

  // 6:6:6 RGB + 640x480 timing.  Matches tang138k_dock_vga_rgb666.cst.
  output logic        pclk_o,
  output logic        hsync_o,
  output logic        vsync_o,
  output logic        de_o,
  output logic [5:0]  rgb6_r,
  output logic [5:0]  rgb6_g,
  output logic [5:0]  rgb6_b,

  output logic [7:0]  led_o
);
  // 24-bit internal video stream from the full machine.
  logic [23:0] rgb;

  besm6_tang138k_full_top #(
    .MEM_PROFILE (MEM_PROFILE),
    .CLK_HZ      (66_666_667),   // PLL_IMPL=1: actual SoC clock (15 ns)
    .SOC_CLK_DIV (2),            // ignored for the PLL path
    .VIDEO_CLK_HZ(25_000_000),   // pixel clock (40 ns)
    .UART_BAUD   (UART_BAUD),
    .VIDEO_ENABLE(1'b1),
    .VIDEO_COMPACT(1'b0),
    .VIDEO_WIDE128(1'b1),
    .ENABLE_MATH (ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA),
    .ENABLE_INPUT(ENABLE_INPUT),
    .ENABLE_HDMI (ENABLE_HDMI),
    .ENABLE_SD   (ENABLE_SD),
    .PLL_IMPL    (1)
  ) dut (
    .clk_50m_i   (clk_50m_i),
    .dock_rst_n_i(dock_rst_n_i),
    .uart_rx_i   (uart_rx_i),
    .uart_tx_o   (uart_tx_o),
    .sd_sclk_o   (sd_sclk_o),
    .sd_mosi_o   (sd_mosi_o),
    .sd_miso_i   (sd_miso_i),
    .sd_cs_n_o   (sd_cs_n_o),
    // Dock has only key 0/1; key 2 is tied released.
    .key_i       ({1'b1, key_i}),
    // No physical PS/2 pins: keep both lines idle high.
    .ps2_clk_i   (1'b1),
    .ps2_data_i  (1'b1),
    .pclk_o      (pclk_o),
    .hsync_o     (hsync_o),
    .vsync_o     (vsync_o),
    .de_o        (de_o),
    .rgb_o       (rgb),
    // Not board pins: page status and HDMI are intentionally dropped.
    .page_sel_o  (),
    .tmds_d_p_o  (),
    .tmds_d_n_o  (),
    .tmds_clk_p_o(),
    .tmds_clk_n_o(),
    .hpd_en_o    (),
    .led_o       (led_o)
  );

  // 6:6:6 RGB: upper six bits of each 8-bit channel.
  assign rgb6_r = rgb[23:18];
  assign rgb6_g = rgb[15:10];
  assign rgb6_b = rgb[7:2];

endmodule

`endif  // BESM6_TANG138K_VGA_BOARD_66M_TOP_SV
