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
`ifndef BESM6_TANG60K_TOP_SV
`define BESM6_TANG60K_TOP_SV

module besm6_tang60k_top #(
  parameter int          CLK_HZ         = 33_000_000,
  parameter int          UART_BAUD      = 115200,
  parameter logic [5:0]  MEDIA_UNIT     = 6'd24,
  parameter logic [47:0] MEDIA_TAPE_ID  = 48'd0,
  parameter bit          MEDIA_PRESENT  = 1'b1,
  parameter bit          MEDIA_WRITABLE = 1'b1,
  // FAT/menu SD layout: media map starts at 12 MiB.  Set 0 for the legacy
  // media-only card image.
  parameter int          MEDIA_SD_BASE_SECTOR = 24576
) (
  input  logic        clk_33m_i,
  input  logic        rst_btn_i,

  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,
  input  logic        sd_cd_n_i,
  input  logic        sd_wp_i,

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
    .MEDIA_SD_BASE_SECTOR(MEDIA_SD_BASE_SECTOR)
  ) dut (
    .clk_33m_i(clk_33m_i),
    .rst_btn_i(rst_btn_i),
    .uart_rx_i(uart_rx_i),
    .uart_tx_o(uart_tx_o),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),
    .sd_cd_n_i(sd_cd_n_i),
    .sd_wp_i(sd_wp_i),
    .led_o(led_o)
  );
endmodule

`endif  // BESM6_TANG60K_TOP_SV
