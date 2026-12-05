// besm6_tang138k_full_top -- 138K "full machine" board wrapper.
//
// This is the buildable full-service configuration for the Tang Mega 138K
// Dock (GW5AST-LV138PG484A):
//
//   * MEM_PROFILE=1: 65536 x 48 main memory in inferred BSRAM (192 blocks)
//   * SD_MENU=1:     FAT/.JOB menu + loader, then card handover
//   * PIPE_CORE=1:   pipelined CPU
//   * DRUM_ON_SD=1:  drums, disks and tapes all live on the SD-backed store
//   * full hosted services: besm6_math, besm6_print (real formatter) and
//     besm6_media are instantiated by the default besm6_xc_wrapper build;
//     no BESM6_PRINT_ONLY / BESM6_PRINT_NO_REAL / BESM6_MEDIA_ONLY define is
//     required or implied here
//   * PLL_IMPL=0:    divide-by-2 25 MHz clock stub (no vendor PLL)
//   * VIDEO_ENABLE selectable; VIDEO_COMPACT selects the smaller page store
//
// The 138K has 340 BSRAM and 138,240 LUT4.  The 64K main store is 192 BSRAM;
// the SD-menu store and the text-video history add the rest.  See
// docs/138k-full-machine.md for the measured module areas and the exact
// remaining blockers.
//
// Only the Dock ports that are actually constrained are exposed.  The shared
// top's DDR3/external-SRAM/MMU-CSR observability ports are intentionally left
// unconnected because MEM_PROFILE=1 never selects them.
`ifndef BESM6_TANG138K_FULL_TOP_SV
`define BESM6_TANG138K_FULL_TOP_SV

module besm6_tang138k_full_top #(
  // 25 MHz for the PLL_IMPL=0 divide-by-2 stub (50 MHz / 2).  Override to
  // 33_000_000 only together with a generated Gowin PLLA.
  parameter int          CLK_HZ         = 25_000_000,
  parameter int          UART_BAUD      = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  // FAT/.JOB menu image starts at 12 MiB (sector 24576), as on the 60K path.
  parameter int          MEDIA_SD_BASE_SECTOR = 24576,
  // Text video.  When 0 the VGA/TMDS pins are tied to their idle values and
  // only the UART terminal is live (useful for area experiments).
  parameter bit          VIDEO_ENABLE   = 1'b1,
  // 1 = 2-page compact history (6 BSRAM fewer); 0 = full three-page history.
  parameter bit          VIDEO_COMPACT  = 1'b0,
  parameter int          PLL_IMPL       = 0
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
  besm6_tang138k_top #(
    .MEM_PROFILE(1),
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
    .SD_MENU(1'b1),
    .VIDEO_ENABLE(VIDEO_ENABLE),
    .VIDEO_COMPACT(VIDEO_COMPACT),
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

`endif  // BESM6_TANG138K_FULL_TOP_SV
