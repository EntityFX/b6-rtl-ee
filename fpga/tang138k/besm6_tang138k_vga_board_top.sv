// besm6_tang138k_vga_board_top -- 138K full machine with a 6:6:6 RGB output.
//
// The Tang Mega 138K Dock has no VGA connector.  The documented RGB output is
// the 40-pin RGB666 LCD interface (or an external RGB-to-VGA converter); HDMI
// needs the vendor differential PHY and is deliberately out of this wrapper.
//
// This is the full 138K machine, same feature set as
// `besm6_tang138k_full_8m33_top`:
//
//   * 64K main (MEM_PROFILE=1), SD_MENU=1, DRUM_ON_SD=1
//   * PIPE_CORE=1, real print/media/math
//   * full 128x48 three-page text video, UART, two Dock keys, timer, RTC
//   * ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD selectable (default 1); 0 removes
//     the input front-end, TMDS encoder or SD backend for area experiments
//   * portable clock wrapper; default SOC_CLK_DIV=6 (8.333 MHz SoC) and
//     50/2 = 25.000 MHz pixel clock (the existing 640x480@60 timing)
//
// Board boundary: only the 40 documented, assignable VGA-path bits are
// exposed.  The prior board-top audit counted 45 assignable bits: these 40
// plus five HDMI P/PSV bits.  This wrapper drops the HDMI five because the
// current tree has no vendor TMDS PHY path (HDMI_PHY_IMPL=0 inside the full
// top ties TMDS low).  The remaining 15 UNKNOWN bits are also not exposed.
//
// Deliberate ties / omissions (documented in docs/tangconsole-138k-pinout.md):
//
//   key_i[2]      -> 1'b1 (released).  The Dock has no separate home key:
//                    AA13 is the reset key and AB13/Y12 are key 0/1.
//   ps2_clk_i     -> 1'b1 (idle high).  No physical PS/2 pins are documented.
//   ps2_data_i    -> 1'b1 (idle high).
//   page_sel_o    -> open.  Status/debug only; no board pin.  The page is
//                    visible on screen and through UART.
//   tmds_*_o      -> open.  HDMI_PHY_IMPL=0 inside full_top ties TMDS low;
//   hpd_en_o         a real HDMI build needs the vendor PHY/5x clock and a
//                    separate wrapper, not this VGA board top.
//   rgb_o[17:16], rgb_o[9:8], rgb_o[1:0]
//                 -> not exposed.  RGB6 uses the upper six bits of each
//                    channel; the lower two bits have no documented balls.
//
// The companion CST is `fpga/tang138k/tang138k_dock_rgb666_lcd.cst` (a
// PROPOSAL; exact Sipeed example balls, pending schematic/continuity check).
// Use `tang138k_dock.cst` for the standard 18 pins; the RGB CST adds only the
// 22 RGB666/sync/clock pins, so the two files do not duplicate IO_LOCs.
`ifndef BESM6_TANG138K_VGA_BOARD_TOP_SV
`define BESM6_TANG138K_VGA_BOARD_TOP_SV

module besm6_tang138k_vga_board_top #(
  // Default is the first-bring-up 8.33 MHz profile.  Override both together
  // for 16.67 MHz (3/16_666_666), 25 MHz (2/25_000_000), etc.; the full top
  // checks CLK_HZ == 50_000_000/SOC_CLK_DIV for PLL_IMPL=0.
  parameter int CLK_HZ      = 8_333_333,
  parameter int SOC_CLK_DIV = 6,
  parameter int UART_BAUD   = 115200,
  // Main-memory profile: 1 = 65536 x 48 (default), 0 = 32768 x 48.
  // Override with 0 for the 32K routing/fmax experiment; the 6:6:6 VGA port
  // set is unchanged.
  parameter int MEM_PROFILE = 1,
  parameter bit ENABLE_MATH  = 1'b1,
  parameter bit ENABLE_PRINT = 1'b1,
  parameter bit ENABLE_MEDIA = 1'b1,
  // Block switches passed through to the full board top.  Defaults preserve
  // the full RGB666 behaviour; 0 omits the input front-end, TMDS encoder or
  // SD backend.  VIDEO_COMPACT/VIDEO_WIDE128 remain fixed to the full
  // 128x48 three-page profile for this board artifact.
  parameter bit ENABLE_INPUT = 1'b1,
  parameter bit ENABLE_HDMI  = 1'b1,
  parameter bit ENABLE_SD    = 1'b1,
  // 0 = integer-divider stub; 1 = generated Gowin PLLA (supplied separately).
  parameter int PLL_IMPL    = 0,
  // Extracode profile: 0 = hosted math/print/media services (default);
  // 1 = native guest vectors with no hosted service.  BESM6_NATIVE_XC selects
  // the native default; the native recipe also passes -G NATIVE_XC=1 and
  // -D BESM6_EXTERNAL_SERVICES=1 so the service logic is tied off.
`ifdef BESM6_NATIVE_XC
  parameter bit NATIVE_XC   = 1'b1
`else
  parameter bit NATIVE_XC   = 1'b0
`endif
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

  // 6:6:6 RGB + the 640x480 timing.  The companion CST maps these to the
  // documented 40-pin RGB666 LCD balls (pclk=L19, de=L14, hs=N20, vs=L15).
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
    .CLK_HZ      (CLK_HZ),
    .SOC_CLK_DIV (SOC_CLK_DIV),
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
    .PLL_IMPL    (PLL_IMPL),
    .NATIVE_XC   (NATIVE_XC)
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

  // 6:6:6 RGB: upper six bits of each 8-bit channel.  The lower two bits
  // (rgb[17:16], rgb[9:8], rgb[1:0]) have no documented RGB666 balls.
  assign rgb6_r = rgb[23:18];
  assign rgb6_g = rgb[15:10];
  assign rgb6_b = rgb[7:2];

endmodule

`endif  // BESM6_TANG138K_VGA_BOARD_TOP_SV
