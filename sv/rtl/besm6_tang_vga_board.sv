// besm6_tang_vga_board -- VGA-only board wrapper for the Tang Mega 60K / 138K
// Dock, built from OSS tools.
//
// The board wrapper exposes only the signals that are actually used for the
// VGA bring-up:
//
//   clk_50m_i, dock_rst_n_i              -- Dock 50 MHz oscillator / reset key
//   uart_rx_i, uart_tx_o                 -- USB-UART console
//   sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o -- SD card in SPI mode
//   key_i[1:0]                           -- two general Dock keys
//   led_o[7:0]                           -- eight PMOD LEDs
//   vga_r_o[3:0], vga_g_o[3:0], vga_b_o[3:0]
//   vga_hsync_o, vga_vsync_o, vga_de_o   -- 4-4-4 VGA + syncs + DE
//
// TMDS/HPD, `pclk_o` and `page_sel_o` are deliberately absent.  VGA monitors
// do not take a pixel clock, the TMDS/HPD pins are not needed, and none of
// those signals is part of the 2x20P VGA plan.  The shared Tang top still
// contains the (tied-low) HDMI wrapper, but its pins are not brought out here.
//
// Resource profile:
//   * 60B default: MEM_PROFILE=0, VIDEO_COMPACT=1, VIDEO_WIDE128=0
//                  (80x30, 8x16, compact 5-BSRAM video)
//   * 138K:        override MEM_PROFILE (0 or 1) and VIDEO_COMPACT=0
//                  (full three-page video core)
//   * 138K wide:   add VIDEO_WIDE128=1 for 128x48 cells of 5x10 pixels
//                  (128-column АЦПУ page).  The wide three-page core is
//                  18 BSRAM and is not a 60B configuration.
//
// The VGA pin map in fpga/common/tang_vga_60k.cst / tang_vga_138k.cst is a
// PLACEHOLDER derived from the published OV5640 camera-net balls.  The
// physical 2x20P connector wiring is not verified; see docs/vga-board.md.
//
// The module-level VGA video scope used by the testbench and by the synthesis
// measurements is `besm6_tang_vga_video`; this board wrapper reuses the shared
// Tang top's equivalent video integration and only converts its 24-bit pixel
// stream to the 12-bit board port.
`ifndef BESM6_TANG_VGA_BOARD_SV
`define BESM6_TANG_VGA_BOARD_SV

module besm6_tang_vga_board #(
  // 0 = 32K on-chip BSRAM, 1 = 64K on-chip BSRAM.  The 60B default is 0;
  // a 138K build may select 1.  MEM_PROFILE=2 (128K) needs an external memory
  // backend and is outside this VGA bring-up scope.
  parameter int          MEM_PROFILE           = 0,
  // 1 = compact shared video page (60B, 5 BSRAM core), 0 = full three-page
  // history (138K; 9-block 80x30 / 18-block 128x48 mapping).  The inner
  // integration packing may report a different physical block count; see
  // docs/vga-board.md.
  parameter bit          VIDEO_COMPACT         = 1'b1,
  // 1 = 128x48 grid of 5x10 cells (128-column АЦПУ page).  The 60B default
  // is 0; a 138K build can set VIDEO_WIDE128=1 with VIDEO_COMPACT=0.  A
  // 128-column compact page does not fit the 5-BSRAM 60B budget.
  parameter bit          VIDEO_WIDE128         = 1'b0,
  // The SD menu is a UART-only loader.  It is off by default: the legacy media
  // path is the buildable 60B configuration.  The VGA path only displays the
  // SD/FAT status bits; it does not render the .JOB menu.
  parameter bit          SD_MENU               = 1'b0,
  parameter int          CLK_HZ                = 25_000_000,
  // Stub SoC divider (PLL_IMPL=0): 2=25 MHz, 4=12.5, 5=10, 6=8.33 MHz.
  // clk_pix remains 50/2 = 25 MHz.
  parameter int          SOC_CLK_DIV           = 2,
  parameter int          UART_BAUD             = 115200,
  parameter logic [5:0]  MEDIA_UNIT            = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID         = 48'd0,
  parameter bit          MEDIA_PRESENT         = 1'b1,
  parameter bit          MEDIA_WRITABLE        = 1'b1,
  parameter int          MEDIA_SD_BASE_SECTOR  = 24576,
  // 0 = divide-by-2 25 MHz stub; 1 = generated Gowin PLLA (supplied
  // separately).  The OSS-buildable default is the stub.
  parameter int          PLL_IMPL              = 0
) (
  // 50 MHz Dock oscillator (V22) and active-low reset/user key (AA13).
  input  logic        clk_50m_i,
  input  logic        dock_rst_n_i,

  // UART console.
  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  // SD card in SPI mode.
  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  // Two general Dock user keys (active-low): next / previous.  The reset key
  // AA13 is dock_rst_n_i, so there is no third board key here.
  input  logic [1:0]  key_i,

  // Eight PMOD LEDs.
  output logic [7:0]  led_o,

  // 4-4-4 VGA.  Colour is the four MSBs of each text-core component.
  output logic [3:0]  vga_r_o,
  output logic [3:0]  vga_g_o,
  output logic [3:0]  vga_b_o,
  output logic        vga_hsync_o,
  output logic        vga_vsync_o,
  output logic        vga_de_o
);

  logic [23:0] rgb;
  logic        hsync;
  logic        vsync;
  logic        de;

  besm6_tang138k_top #(
    .MEM_PROFILE          (MEM_PROFILE),
    .MEM_128K_BACKEND     (1),
    .CLK_HZ               (CLK_HZ),
    .SOC_CLK_DIV          (SOC_CLK_DIV),
    .UART_BAUD            (UART_BAUD),
    .MEDIA_UNIT           (MEDIA_UNIT),
    .MEDIA_TAPE_ID        (MEDIA_TAPE_ID),
    .MEDIA_PRESENT        (MEDIA_PRESENT),
    .MEDIA_WRITABLE       (MEDIA_WRITABLE),
    .DRUM_BSRAM_BANKS     (0),
    .DRUM_ALIAS_BANKS     (1'b0),
    .DRUM_ON_SD           (1'b1),
    .PIPE_CORE            (1'b1),
    .MEDIA_SD_BASE_SECTOR (MEDIA_SD_BASE_SECTOR),
    .SD_MENU              (SD_MENU),
    .VIDEO_ENABLE         (1'b1),
    .VIDEO_COMPACT        (VIDEO_COMPACT),
    .VIDEO_WIDE128        (VIDEO_WIDE128),
    .PLL_IMPL             (PLL_IMPL)
  ) u_soc_board (
    .clk_50m_i   (clk_50m_i),
    .dock_rst_n_i(dock_rst_n_i),
    .uart_rx_i   (uart_rx_i),
    .uart_tx_o   (uart_tx_o),
    .sd_sclk_o   (sd_sclk_o),
    .sd_mosi_o   (sd_mosi_o),
    .sd_miso_i   (sd_miso_i),
    .sd_cs_n_o   (sd_cs_n_o),
    .key_i       ({1'b1, key_i}),
    .ps2_clk_i   (1'b1),
    .ps2_data_i  (1'b1),
    // VGA-only boundary: the shared top's pclk, page-select, TMDS and HPD
    // outputs are intentionally not connected to board pins.
    .pclk_o      (),
    .hsync_o     (hsync),
    .vsync_o     (vsync),
    .de_o        (de),
    .rgb_o       (rgb),
    .page_sel_o  (),
    .tmds_d_p_o  (),
    .tmds_d_n_o  (),
    .tmds_clk_p_o(),
    .tmds_clk_n_o(),
    .hpd_en_o    (),
    .led_o       (led_o)
  );

  besm6_vga_444 u_vga_444 (
    .rgb_i       (rgb),
    .hsync_i     (hsync),
    .vsync_i     (vsync),
    .de_i        (de),
    .vga_r_o     (vga_r_o),
    .vga_g_o     (vga_g_o),
    .vga_b_o     (vga_b_o),
    .vga_hsync_o (vga_hsync_o),
    .vga_vsync_o (vga_vsync_o),
    .vga_de_o    (vga_de_o)
  );

endmodule

`endif  // BESM6_TANG_VGA_BOARD_SV
