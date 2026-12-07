// Sipeed Tang Mega 60K Dock board top (Gowin GW5AT-LV60PG484A).
//
// This profile reuses the shared Tang BESM-6 SoC top, but only the 32K
// on-chip-BSRAM memory profile fits:
//
//   GW5AT-60B resources (OSS nextpnr chipdb): 59,904 LUT4 / 59,904 FF,
//   118 BSRAM blocks (~2.12 Mbit), 308 IOB.
//   32K main memory = 1.5 Mbit, ~96 BSRAM blocks (~81%).
//   64K main memory = 3.0 Mbit -> does not fit.
//   A 32K-word drum bank (~96 blocks) does not fit next to 32K main.
//
// Therefore this wrapper selects MEM_PROFILE=0, DRUM_BSRAM_BANKS=0 and
// DRUM_ON_SD=1: drums, disks and tapes all live on the SD-backed dense media
// store.  This is the buildable no-DDR3 configuration.  The DDR3 drum seam
// remains a future option (set DRUM_ON_SD=0 and supply a controller wrapper);
// simulation can select the full 24-bank behavioural model through
// `BESM6_SIM` when drums are not routed to SD.
//
// The DDR3 / external-SRAM / MMU-CSR observability ports of the shared top are
// intentionally left unconnected: this is a 32K board wrapper, and those
// blocks are not part of the 60K build.
//
// ENABLE_INPUT/ENABLE_HDMI/ENABLE_SD default to 1 (existing behaviour).  Set
// one to 0 for a smaller compile: input pins/chars idle, TMDS encoder removed,
// or SD pins idle plus disk accesses reporting an error.
`ifndef BESM6_TANG60K_TOP_SV
`define BESM6_TANG60K_TOP_SV

module besm6_tang60k_top #(
  // 25 MHz for the default PLL_IMPL=0 divide-by-2 stub (50 MHz / 2).
  // A PLL_IMPL=1 build must override CLK_HZ=33_000_000 together with the
  // generated Gowin PLLA; otherwise the UART/SD dividers run at the wrong rate.
  parameter int          CLK_HZ         = 25_000_000,
  parameter int          UART_BAUD      = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  // FAT/menu SD layout: media map starts at 12 MiB.  Set 0 for the legacy
  // media-only card image.
  parameter int          MEDIA_SD_BASE_SECTOR = 24576,
  // SD_MENU=1 wires the merged FAT/.JOB loader + SD arbiter into the board
  // path: SD init -> UART menu -> selected .JOB into drum 1 -> handover ->
  // hosted SoC start.  The SoC is held in reset and the UART is owned by the
  // menu until menu_done.  Set 0 for the legacy media-only path.
  parameter bit          SD_MENU = 1'b1,
  // 0 = divide-by-2 25 MHz clock stub; 1 = generated Gowin PLLA (supplied
  // separately).  See besm6_tang_clock.sv.
  parameter int          PLL_IMPL = 0,
  parameter bit          ENABLE_MATH  = 1'b1,
  parameter bit          ENABLE_PRINT = 1'b1,
  parameter bit          ENABLE_MEDIA = 1'b1,
  // Block switches passed through to besm6_tang138k_top.  Defaults preserve
  // the existing 32K board build; 0 removes input, TMDS encoder or SD.
  parameter bit          ENABLE_INPUT = 1'b1,
  parameter bit          ENABLE_HDMI  = 1'b1,
  parameter bit          ENABLE_SD    = 1'b1,
  // 0 is the compact 80x30 page used by this profile; 1 selects the wide
  // 128x48 grid for a larger area experiment.
  parameter bit          VIDEO_WIDE128 = 1'b0
) (
  input  logic        clk_50m_i,
  input  logic        dock_rst_n_i,   // active-low Dock key AA13

  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  // Text video / UI and keyboard inputs (see besm6_tang138k_top).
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
    .ENABLE_MATH(ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA),
    .ENABLE_INPUT(ENABLE_INPUT),
    .ENABLE_HDMI(ENABLE_HDMI),
    .ENABLE_SD(ENABLE_SD),
    .MEDIA_SD_BASE_SECTOR(MEDIA_SD_BASE_SECTOR),
    .SD_MENU(SD_MENU),
    .VIDEO_ENABLE(1'b1),
    .VIDEO_COMPACT(1'b1),
    .VIDEO_WIDE128(VIDEO_WIDE128),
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

`endif  // BESM6_TANG60K_TOP_SV
