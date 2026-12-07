// besm6_tang138k_full_meas_8m33_top -- 8.33 MHz SoC / 25 MHz pixel profile.
//
// Measurement wrapper for the first working-bitstream profile:
//
//   clk_soc = 50 MHz / 6 = 8_333_333 Hz   (CPU, UART, SD, RTC, timer)
//   clk_pix = 50 MHz / 2 = 25_000_000 Hz  (VGA text/video, unchanged)
//
// The full-machine feature set is the same as `besm6_tang138k_full_meas_top`:
// 64K main by default (MEM_PROFILE=1), SD/FAT menu + media, real print +
// real media, full 128x48 three-page video, UART/PS/2/keys/timer/RTC.  Set
// MEM_PROFILE=0 (the 8m33_32k recipe) for the real 32768-word main array.
// Hosted math is tied off with BESM6_NO_HOSTED_MATH because the real formatter
// still OOMs in Gowin techmap; that is a synthesis blocker, not a device
// feature removal.
//
// The 24-bit RGB / pclk / page_sel / TMDS board ports are trimmed exactly as
// in the 25 MHz measurement wrapper because the Dock CST has no verified pins
// for them.  The VGA balls in `tang138k_full_meas_vga.cst` are placeholders.
//
// Synthesis: fpga/tang138k/besm6_tang138k_full_meas_8m33.ys
// P&R:       pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 -Profile 8m33
`ifndef BESM6_TANG138K_FULL_MEAS_8M33_TOP_SV
`define BESM6_TANG138K_FULL_MEAS_8M33_TOP_SV

module besm6_tang138k_full_meas_8m33_top #(
  // Main-memory profile: 1 = 65536 x 48 (default), 0 = 32768 x 48.
  parameter int MEM_PROFILE = 1,
  // Default profile: 50 MHz / 6 = 8_333_333 Hz.  The synth script can override
  // these with `chparam` for the 6.25 MHz (/8) or 5 MHz (/10) fallbacks;
  // CLK_HZ must always equal BOARD_CLK_HZ / SOC_CLK_DIV.
  parameter int CLK_HZ      = 8_333_333,
  parameter int SOC_CLK_DIV = 6,
  parameter int UART_BAUD   = 115200,
  // Block/video switches are pass-throughs so 8m33 area experiments do not
  // need a new wrapper.  Defaults preserve the full measurement build.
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

  besm6_tang138k_full_meas_top #(
    .MEM_PROFILE (MEM_PROFILE),
    // 50 MHz / 6 truncates to 8_333_333; the top elaboration check enforces
    // CLK_HZ == BOARD_CLK_HZ / SOC_CLK_DIV.
    .CLK_HZ      (CLK_HZ),
    .SOC_CLK_DIV (SOC_CLK_DIV),
    .UART_BAUD   (UART_BAUD),
    .ENABLE_INPUT  (ENABLE_INPUT),
    .ENABLE_HDMI   (ENABLE_HDMI),
    .ENABLE_SD     (ENABLE_SD),
    .VIDEO_ENABLE  (VIDEO_ENABLE),
    .VIDEO_COMPACT (VIDEO_COMPACT),
    .VIDEO_WIDE128 (VIDEO_WIDE128)
  ) dut (
    .clk_50m_i  (clk_50m_i),
    .dock_rst_n_i(dock_rst_n_i),
    .uart_rx_i  (uart_rx_i),
    .uart_tx_o  (uart_tx_o),
    .sd_sclk_o  (sd_sclk_o),
    .sd_mosi_o  (sd_mosi_o),
    .sd_miso_i  (sd_miso_i),
    .sd_cs_n_o  (sd_cs_n_o),
    .key_i      (key_i),
    .vga_r_o    (vga_r_o),
    .vga_g_o    (vga_g_o),
    .vga_b_o    (vga_b_o),
    .vga_hsync_o(vga_hsync_o),
    .vga_vsync_o(vga_vsync_o),
    .vga_de_o   (vga_de_o),
    .led_o      (led_o)
  );

endmodule

`endif  // BESM6_TANG138K_FULL_MEAS_8M33_TOP_SV
