// besm6_tang60k_console_top -- first fully-constrained Tang 60K/138K board
// build: 32K BESM-6 SoC + SD media + UART terminal + 2 user keys + 8 LEDs.
//
// Why this exists: the full board top exposes VGA/PS2/TMDS ports whose Dock
// pin map is not published (PMOD/2x20P) or, for TMDS, cannot be routed by the
// OSS flow (see docs/hdmi-oss-probe.md).  This wrapper exposes only the ports
// that are actually constrained in fpga/tang60k/tang60k_dock.cst, so it can be
// placed, routed and packed today.  It is the bring-up milestone; video is a
// later layer.
//
// The same synthesis JSON can be P&R'd on GW5AT-60B or GW5AST-138C.
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD default to 1.  For this no-video console
// ENABLE_HDMI=0 is the usual trim (the TMDS encoder has no board pins anyway);
// ENABLE_INPUT/ENABLE_SD=0 make a no-keyboard or no-card variant.
`ifndef BESM6_TANG60K_CONSOLE_TOP_SV
`define BESM6_TANG60K_CONSOLE_TOP_SV

module besm6_tang60k_console_top #(
  // 25 MHz for the PLL_IMPL=0 divide-by-2 stub (50 MHz / 2).  Override to
  // 33_000_000 only together with a generated Gowin PLLA.
  parameter int          CLK_HZ         = 25_000_000,
  parameter int          UART_BAUD      = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  parameter int          MEDIA_SD_BASE_SECTOR = 24576,
  // 0 = legacy raw SD media store (fits 60B with print-only).
  // 1 = FAT/`.JOB` menu + loader (needs the extra ~20K LUT; 138K profile).
  parameter bit          SD_MENU = 1'b0,
  parameter int          PLL_IMPL = 0,
  // Block switches passed through to the shared top.  Defaults preserve the
  // existing console build; 0 trims input, TMDS encoder or SD.
  parameter bit          ENABLE_INPUT = 1'b1,
  parameter bit          ENABLE_HDMI  = 1'b1,
  parameter bit          ENABLE_SD    = 1'b1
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
  output logic [7:0]  led_o
);
  besm6_tang138k_top #(
    .MEM_PROFILE(0),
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
    .SD_MENU(SD_MENU),
    .VIDEO_ENABLE(1'b0),
    .VIDEO_COMPACT(1'b1),
    .ENABLE_INPUT(ENABLE_INPUT),
    .ENABLE_HDMI(ENABLE_HDMI),
    .ENABLE_SD(ENABLE_SD),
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
    .led_o(led_o)
    // pclk/hsync/vsync/de/rgb/page_sel/tmds/hpd intentionally unconnected:
    // video is not part of this bring-up build.
  );
endmodule

`endif  // BESM6_TANG60K_CONSOLE_TOP_SV
