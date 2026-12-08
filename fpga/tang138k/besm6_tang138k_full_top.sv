// besm6_tang138k_full_top -- 138K "full machine" board wrapper.
//
// This is the buildable full-service configuration for the Tang Mega 138K
// Dock (GW5AST-LV138PG484A):
//
//   * MEM_PROFILE:  default 1 = 65536 x 48 main memory in inferred BSRAM
//                   (192 blocks); 0 = 32768 x 48 (96 blocks), a real 32K
//                   machine profile used by the 8m33_32k experiment
//   * SD_MENU=1:     FAT/.JOB menu + loader, then card handover
//   * PIPE_CORE=1:   pipelined CPU
//   * DRUM_ON_SD=1:  drums, disks and tapes all live on the SD-backed store
//   * VIDEO_WIDE128=1: full 128x48 text grid (VIDEO_COMPACT=0 keeps three pages)
//   * full hosted services: besm6_math, besm6_print (real formatter) and
//     besm6_media are instantiated by the default besm6_xc_wrapper build;
//     no BESM6_PRINT_ONLY / BESM6_PRINT_NO_REAL / BESM6_MEDIA_ONLY define is
//     required or implied here
//   * PLL_IMPL=0:    integer-divider stub; clk_pix = 25 MHz and
//                    clk_soc = 50/SOC_CLK_DIV (25/16.67/12.5/10/8.33 MHz)
//   * VIDEO_ENABLE selectable; VIDEO_COMPACT selects the smaller page store
//   * ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD selectable (all default 1); 0 omits
//     the input front-end, the TMDS encoder, or the SD backend respectively
//
// The recommended first-bitstream clock profile is SOC_CLK_DIV=6 (8.33 MHz
// SoC / 25 MHz pixel); see fpga/tang138k/besm6_tang138k_full_8m33_top.sv and
// docs/tang138k-clocking.md.
//
// The 138K has 340 BSRAM and 138,240 LUT4.  The 64K main store is 192 BSRAM;
// the SD-menu store and the text-video history add the rest.  See
// docs/performance.md §2.9 for the measured module areas and the exact
// remaining blockers.
//
// Only the Dock ports that are actually constrained are exposed.  The shared
// top's DDR3/external-SRAM/MMU-CSR observability ports are intentionally left
// unconnected because MEM_PROFILE=1 never selects them.
`ifndef BESM6_TANG138K_FULL_TOP_SV
`define BESM6_TANG138K_FULL_TOP_SV

module besm6_tang138k_full_top #(
  // Main-memory profile: 1 = 65536 x 48 (192 BSRAM), 0 = 32768 x 48
  // (96 BSRAM).  Both are real machine sizes; the 32K profile is the
  // routing/fmax experiment.  Keep 1 as the board default.
  parameter int          MEM_PROFILE    = 1,
  // 25 MHz for the PLL_IMPL=0 divide-by-2 stub (50 MHz / 2).  For a lower SoC
  // clock use SOC_CLK_DIV and set CLK_HZ to the same derived value (the top
  // has an elaboration check).  For PLL_IMPL=1 CLK_HZ is the actual PLL SoC
  // clock (e.g. 20_000_000 for the optional performance profile).
  parameter int          CLK_HZ         = 25_000_000,
  // Stub SoC divider: 2=25 MHz, 3=16.67, 4=12.5, 5=10, 6=8.33 MHz.  clk_pix
  // always stays 50/2 = 25 MHz.  Ignored for PLL_IMPL=1.
  parameter int          SOC_CLK_DIV    = 2,
  // Pixel clock for PLL_IMPL=1 (the stub always uses 25 MHz).  The optional
  // 20 MHz SoC profile keeps the nominal 25.175 MHz VGA clock.
  parameter int          VIDEO_CLK_HZ   = 25_175_000,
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
  // 1 = 128x48 grid of 5x10 cells (128-column АЦПУ page).  This is the full
  // 138K video profile; set 0 for the smaller 80x30 8x16 page.
  parameter bit          VIDEO_WIDE128  = 1'b1,
  parameter bit          ENABLE_MATH    = 1'b1,
  parameter bit          ENABLE_PRINT   = 1'b1,
  parameter bit          ENABLE_MEDIA   = 1'b1,
  // Block switches passed through to besm6_tang138k_top.  Defaults keep the
  // existing full board behaviour; set 0 for area/compile-time experiments.
  // ENABLE_HDMI only removes the TMDS encoder (HDMI_PHY_IMPL stays 0 here).
  parameter bit          ENABLE_INPUT   = 1'b1,
  parameter bit          ENABLE_HDMI    = 1'b1,
  parameter bit          ENABLE_SD      = 1'b1,
  parameter int          PLL_IMPL       = 0,
  // Extracode profile: 0 = hosted services (default), 1 = native guest
  // vectors.  BESM6_NATIVE_XC selects the native default at elaboration time;
  // the native board recipe also passes -G NATIVE_XC=1 explicitly.
`ifdef BESM6_NATIVE_XC
  parameter bit          NATIVE_XC      = 1'b1
`else
  parameter bit          NATIVE_XC      = 1'b0
`endif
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
    .MEM_PROFILE(MEM_PROFILE),
    .MEM_128K_BACKEND(1),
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
    .VIDEO_COMPACT(VIDEO_COMPACT),
    .VIDEO_WIDE128(VIDEO_WIDE128),
    .HDMI_PHY_IMPL(0),
    .PLL_IMPL(PLL_IMPL),
    .NATIVE_XC(NATIVE_XC)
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
