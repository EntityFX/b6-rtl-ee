// besm6_tang138k_full_meas_top -- 138K full-machine area/timing measurement top.
//
// This is the *measurement* build of the full Tang 138K machine.  It
// instantiates the shared board top `besm6_tang138k_top` with the full-service
// configuration:
//
//   * MEM_PROFILE=1        65536 x 48 main memory (192 BSRAM); the
//                          measurement recipe can chparam 0 for 32768 x 48
//                          (96 BSRAM, the 8m33_32k experiment)
//   * SD_MENU=1            FAT/.JOB loader + media handover (existing path)
//   * PIPE_CORE=1          pipelined core
//   * DRUM_ON_SD=1         drums/disks/tapes on the SD store
//   * ENABLE_INPUT=1         board keys/PS-2/UART input front-end live
//   * ENABLE_HDMI=1          TMDS encoder instantiated (PHY_IMPL=0 ties low)
//   * ENABLE_SD=1            SD backend + FAT/.JOB menu live
//   * VIDEO_ENABLE=1        text video live
//   * VIDEO_COMPACT=0       full three-page ACPU/TERM history
//   * VIDEO_WIDE128=1       128x48 cells of 5x10 pixels (18 BSRAM)
//   * HDMI_PHY_IMPL=0      TMDS tied low (OSS flow has no vendor PHY)
//   * PLL_IMPL=0           integer-divider stub: clk_pix = 25 MHz and
//                          clk_soc = 50/SOC_CLK_DIV (default 25 MHz; set
//                          SOC_CLK_DIV=6 + CLK_HZ=8333333 for 8.33 MHz)
//   * hosted services      default besm6_xc_wrapper: real math, real print,
//                          real media (no BESM6_* define)
//
// The DUT is exactly `besm6_tang138k_top`, i.e. the same SoC/routing logic the
// canonical `besm6_tang138k_full_top` wraps.  This file only TRIMS board I/O
// that has no verified Dock pin map (24-bit RGB + pclk + page_sel + the TMDS
// bundle): the full top exposes them, but the Dock CST has no pins for them and
// the OSS HDMI path is blocked.  Trimming I/O does not change the SoC, memory,
// media, print or video logic, so the LUT/ALU/DFF/BSRAM and fmax measured here
// are the full-machine numbers.  It is NOT a board-ready wrapper and the VGA
// balls in `tang138k_full_meas_vga.cst` are PLACEHOLDERS.
//
// Synthesis: fpga/tang138k/besm6_tang138k_full_meas.ys
// P&R:       pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Stage All
`ifndef BESM6_TANG138K_FULL_MEAS_TOP_SV
`define BESM6_TANG138K_FULL_MEAS_TOP_SV

module besm6_tang138k_full_meas_top #(
  // Main-memory profile: 1 = 65536 x 48 (192 BSRAM), 0 = 32768 x 48
  // (96 BSRAM).  The 8m33_32k recipe overrides this with chparam.
  parameter int          MEM_PROFILE    = 1,
  // 25 MHz for the PLL_IMPL=0 divide-by-2 stub (50 MHz / 2).
  parameter int          CLK_HZ         = 25_000_000,
  // Stub SoC divider: 2=25 MHz, 3=16.67, 4=12.5, 5=10, 6=8.33 MHz.
  parameter int          SOC_CLK_DIV    = 2,
  // PLL pixel clock (PLL_IMPL=1 only).
  parameter int          VIDEO_CLK_HZ   = 25_175_000,
  parameter int          UART_BAUD      = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  // FAT/.JOB image starts at 12 MiB (sector 24576), as on the 60K path.
  parameter int          MEDIA_SD_BASE_SECTOR = 24576,
  parameter int          PLL_IMPL       = 0,
  parameter bit          ENABLE_MATH    = 1'b1,
  parameter bit          ENABLE_PRINT   = 1'b1,
  parameter bit          ENABLE_MEDIA   = 1'b1,
  // Block switches passed through to besm6_tang138k_top.  Defaults preserve
  // the full measurement configuration; set 0 for area/compile-time studies.
  parameter bit          ENABLE_INPUT   = 1'b1,
  parameter bit          ENABLE_HDMI    = 1'b1,
  parameter bit          ENABLE_SD      = 1'b1,
  // Text-video selection.  Defaults are the full 128x48 three-page profile;
  // VIDEO_COMPACT=1 saves page history and VIDEO_ENABLE=0 removes the UI.
  parameter bit          VIDEO_ENABLE   = 1'b1,
  parameter bit          VIDEO_COMPACT  = 1'b0,
  parameter bit          VIDEO_WIDE128  = 1'b1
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

  // 4-4-4 VGA (PLACEHOLDER pins; see tang138k_full_meas_vga.cst).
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
    .MEM_PROFILE(MEM_PROFILE),
    .MEM_128K_BACKEND(1),     // unused at 32K/64K
    .CLK_HZ(CLK_HZ),
    .SOC_CLK_DIV(SOC_CLK_DIV),
    .VIDEO_CLK_HZ(VIDEO_CLK_HZ),
    .UART_BAUD(UART_BAUD),
    .MEDIA_UNIT(MEDIA_UNIT),
    .MEDIA_TAPE_ID(MEDIA_TAPE_ID),
    .MEDIA_PRESENT(MEDIA_PRESENT),
    .MEDIA_WRITABLE(MEDIA_WRITABLE),
    .DRUM_BSRAM_BANKS(0),
    .DRUM_ALIAS_BANKS(1'b0),
    .DRUM_ON_SD(1'b1),
    .PIPE_CORE(1'b1),
    .ENABLE_MATH(ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA),
    .ENABLE_INPUT(ENABLE_INPUT),
    .ENABLE_HDMI(ENABLE_HDMI),
    .ENABLE_SD(ENABLE_SD),
    .MEDIA_SD_BASE_SECTOR(MEDIA_SD_BASE_SECTOR),
    .SD_MENU(1'b1),
    .VIDEO_ENABLE(VIDEO_ENABLE),
    .VIDEO_COMPACT(VIDEO_COMPACT),  // full three-page history by default
    .VIDEO_WIDE128(VIDEO_WIDE128),  // 128x48 / 5x10 cells by default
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
    .page_sel_o(),            // pages switched by keys / UART F1-F3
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

`endif  // BESM6_TANG138K_FULL_MEAS_TOP_SV
