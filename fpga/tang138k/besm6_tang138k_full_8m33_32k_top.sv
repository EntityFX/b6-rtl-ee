// besm6_tang138k_full_8m33_32k_top -- 32K main-memory variant of the
// recommended first-bitstream clock profile.
//
// Same ports, clock profile and full feature set as
// `besm6_tang138k_full_8m33_top`, with the main-memory profile changed:
//
//   * MEM_PROFILE=0     32768 x 48 main memory (96 SP blocks)
//   * SD_MENU=1         FAT/.JOB menu + SD media handover
//   * PIPE_CORE=1       pipelined CPU
//   * DRUM_ON_SD=1      drums/disks/tapes on the SD store
//   * VIDEO_ENABLE=1    text video live
//   * VIDEO_COMPACT=0   full three-page ACPU/TERM history
//   * VIDEO_WIDE128=1   128x48 cells of 5x10 pixels
//   * UART, PS/2/keys, timer, RTC
//   * clk_pix = 50 MHz / 2 = 25.000 MHz
//   * clk_soc = 50 MHz / 6 =  8.333 MHz
//
// This is a REAL 32768-word BESM-6 machine profile, not a debug stub or a
// trimmed demo: the CPU, hosted services, SD/FAT menu, media and the full
// 128x48 three-page video are the same RTL as the 64K build.  Only the main
// array width changes (15-bit vs 16-bit physical word address).
//
// It is also a routing/fmax experiment.  The measured Gowin mapping of the
// 64K machine needs 235 BSRAM total, of which 192 are the main array.  32K
// uses 96 main SP blocks, freeing 96, so the expected total is ~139/340
// BSRAM.  The LUT count should be roughly unchanged because the array is
// BSRAM, not LUTRAM; the 15-bit address removes a little decode/compare
// logic.  Whether the freed blocks reduce congestion or improve fmax/P&R
// time is a hypothesis for a real routed build, not a claim here.
//
// Build/measure with the measurement recipe
// `fpga/tang138k/besm6_tang138k_full_meas_8m33_32k.ys`, or with the harness:
//
//   pwsh -NoProfile -File fpga/tang138k/run_138k_full.ps1 `
//        -Profile 8m33_32k -Stage All -RequireTimingGate -KeepRoutedJson
//
// The only difference from the 64K recipe is `chparam MEM_PROFILE=0`; the
// 8.333 MHz SoC / 25 MHz pixel clocks and the `tang138k_8m33.sdc` timing
// constraints are unchanged.  No fit, timing, fmax or hardware claim.
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD default to 1 and can be cleared for a
// smaller 32K compile; the video and clock profiles stay fixed here.
`ifndef BESM6_TANG138K_FULL_8M33_32K_TOP_SV
`define BESM6_TANG138K_FULL_8M33_32K_TOP_SV

module besm6_tang138k_full_8m33_32k_top #(
  // Block switches only; the video/memory profile stays the fixed full 32K
  // configuration so the 8m33_32k experiment remains comparable.
  parameter bit ENABLE_INPUT = 1'b1,
  parameter bit ENABLE_HDMI  = 1'b1,
  parameter bit ENABLE_SD    = 1'b1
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
    // 32K main memory: 32768 x 48, 96 SP blocks.  This is the only change
    // from besm6_tang138k_full_8m33_top; the clock profile is identical.
    .MEM_PROFILE (0),
    // 50 MHz / 6 with integer truncation is 8_333_333; the top checks that
    // CLK_HZ matches BOARD_CLK_HZ/SOC_CLK_DIV exactly.
    .CLK_HZ      (8_333_333),
    .SOC_CLK_DIV (6),
    .UART_BAUD   (115200),
    .VIDEO_ENABLE(1'b1),
    .VIDEO_COMPACT(1'b0),
    .VIDEO_WIDE128(1'b1),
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

`endif  // BESM6_TANG138K_FULL_8M33_32K_TOP_SV
