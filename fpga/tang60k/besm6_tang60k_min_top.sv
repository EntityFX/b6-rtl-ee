// besm6_tang60k_min_top -- measured Tang 60K MIN profile.
//
// This is the area experiment the 60K console-min profile was missing:
//
//   * 32K main memory          (MEM_PROFILE=0, 96 BSRAM)
//   * pipelined CPU            (PIPE_CORE=1)
//   * compact text video       (VIDEO_ENABLE=1, VIDEO_COMPACT=1, 5 BSRAM)
//   * FAT/.JOB SD menu         (SD_MENU=1, existing loader + media handover)
//   * print-only services      (synthesis defines BESM6_PRINT_ONLY +
//                               BESM6_PRINT_NO_REAL; media/math tied off)
//   * drums/disks on the SD store (DRUM_ON_SD=1)
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD (default 1) allow further area trims:
// no input front-end, no TMDS encoder, or no SD backend (disks then error).
//
// It is deliberately a *thin* board wrapper like
// besm6_tang60k_console_top: only the ports that are constrained by the real
// Dock CST are exposed, plus a 4-4-4 VGA port group.  The VGA pins are the
// PLACEHOLDER camera-header balls already used by the VGA bring-up work; see
// fpga/tang60k/tang60k_min_vga.cst and docs/60k-min-fit.md.  They are NOT a
// verified physical VGA pinout and no board/video claim is made here.
//
// The 4-4-4 conversion keeps the VGA pin count at 15 (12 colour + 3 sync/DE)
// and mirrors docs/vga-board.md: red = rgb[23:20], green = rgb[15:12],
// blue = rgb[7:4].
//
// Synthesis (print-only is a *define*, not a parameter):
//   yosys -s fpga/tang60k/besm6_tang60k_min.ys
// P&R:
//   pwsh -NoProfile -File fpga/tang60k/run_60k_min.ps1 -PnrOnly
//
// The same synthesis JSON is valid for GW5AT-60B and GW5AST-138C, but this
// wrapper is intended for the 60K (32K main + 118 BSRAM) budget.
`ifndef BESM6_TANG60K_MIN_TOP_SV
`define BESM6_TANG60K_MIN_TOP_SV

module besm6_tang60k_min_top #(
  // 25 MHz for the PLL_IMPL=0 divide-by-2 stub (50 MHz / 2).
  parameter int          CLK_HZ         = 25_000_000,
  parameter int          UART_BAUD      = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  // FAT/.JOB image lives at 12 MiB on the card, as in the SD_MENU path.
  parameter int          MEDIA_SD_BASE_SECTOR = 24576,
  parameter int          PLL_IMPL       = 0,
  // Block switches passed through to the shared top.  Defaults preserve the
  // existing MIN build; 0 omits the input front-end, TMDS encoder or SD.
  parameter bit          ENABLE_INPUT   = 1'b1,
  parameter bit          ENABLE_HDMI    = 1'b1,
  parameter bit          ENABLE_SD      = 1'b1
) (
  input  logic        clk_50m_i,
  input  logic        dock_rst_n_i,   // active-low Dock key AA13

  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  input  logic [1:0]  key_i,          // AB13 / Y12 (AA13 is reset)

  // 4-4-4 VGA (placeholder pins; see tang60k_min_vga.cst).
  output logic [3:0]  vga_r_o,
  output logic [3:0]  vga_g_o,
  output logic [3:0]  vga_b_o,
  output logic        vga_hsync_o,
  output logic        vga_vsync_o,
  output logic        vga_de_o,

  output logic [7:0]  led_o
);

  logic [23:0] rgb;
  logic        hsync;
  logic        vsync;
  logic        de;

  besm6_tang138k_top #(
    .MEM_PROFILE(0),          // 32K main, 96 BSRAM
    .MEM_128K_BACKEND(1),
    .CLK_HZ(CLK_HZ),
    .UART_BAUD(UART_BAUD),
    .MEDIA_UNIT(MEDIA_UNIT),
    .MEDIA_TAPE_ID(MEDIA_TAPE_ID),
    .MEDIA_PRESENT(MEDIA_PRESENT),
    .MEDIA_WRITABLE(MEDIA_WRITABLE),
    .DRUM_BSRAM_BANKS(0),
    .DRUM_ALIAS_BANKS(1'b0),
    .DRUM_ON_SD(1'b1),
    .PIPE_CORE(1'b1),
    .MEDIA_SD_BASE_SECTOR(MEDIA_SD_BASE_SECTOR),
    .SD_MENU(1'b1),           // existing FAT/.JOB menu + loader
    .VIDEO_ENABLE(1'b1),
    .VIDEO_COMPACT(1'b1),     // 5 BSRAM video history
    .ENABLE_INPUT(ENABLE_INPUT),
    .ENABLE_HDMI(ENABLE_HDMI),
    .ENABLE_SD(ENABLE_SD),
    .HDMI_PHY_IMPL(0),
    .PLL_IMPL(PLL_IMPL)
  ) dut (
    .clk_50m_i(clk_50m_i),
    .dock_rst_n_i(dock_rst_n_i),
    .uart_rx_i(uart_rx_i),
    .uart_tx_o(uart_tx_o),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),
    .key_i({1'b1, key_i}),
    .ps2_clk_i(1'b1),
    .ps2_data_i(1'b1),
    .pclk_o(),                // VGA monitors do not take the pixel clock
    .hsync_o(hsync),
    .vsync_o(vsync),
    .de_o(de),
    .rgb_o(rgb),
    .page_sel_o(),            // pages are switched by keys / UART F1-F3
    .tmds_d_p_o(),
    .tmds_d_n_o(),
    .tmds_clk_p_o(),
    .tmds_clk_n_o(),
    .hpd_en_o(),
    .led_o(led_o)
  );

  // 24-bit text core -> 4-4-4 board port.
  assign vga_r_o     = rgb[23:20];
  assign vga_g_o     = rgb[15:12];
  assign vga_b_o     = rgb[7:4];
  assign vga_hsync_o = hsync;
  assign vga_vsync_o = vsync;
  assign vga_de_o    = de;

endmodule

`endif  // BESM6_TANG60K_MIN_TOP_SV
