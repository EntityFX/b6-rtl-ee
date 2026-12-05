// besm6_tang_sd_menu -- board-facing wrapper for the STD/FAT menu loader.
//
// The Tang tops used to instantiate `besm6_media_sd_store` directly, so the
// merged FAT/`.JOB` loader (`besm6_sd_loader_top`: FAT dir reader, file
// streamer, job word writer, UART menu and the two-client SD arbiter) was not
// reachable from the board.  This block is the small adapter that the board top
// selects with `SD_MENU=1`.
//
// It owns exactly one `besm6_sd_loader_top` and exposes:
//
//   * the media word port that `besm6_media_router` already drives
//     (`disk_rd_*` / `disk_wr_*`), including the optional flush hook;
//   * the physical SD SPI pins;
//   * the menu terminal UART pins;
//   * board observability (menu/loader/owner/init status).
//
// The media-map contract is unchanged from `besm6_sd_loader_top`:
//
//   * `BASE_SECTOR` is the first raw SD sector of the media map, so the FAT
//     volume can live below it (the Tang 60K default is 24576);
//   * `DEST_WORD_BASE` is the media word address of the selected job image
//     (drum 1 = 0x008000 for the hosted `.dub` flow);
//   * the store's page/sector/interior layout is not modified here.
//
// Boot flow on the board (all inside `besm6_sd_loader_top`):
//
//   SD init -> FAT scan -> UART menu (F1/F2/F3, Enter, R) -> stream the
//   selected `.JOB` into media drum 1 -> flush -> hand the SD bus to
//   `besm6_media_sd_store` -> re-init the store engine -> `menu_done_o`.
//
// The board top uses `menu_done_o` to release the hosted SoC and to hand the
// single physical UART from this menu to the SoC.  When SD_MENU=0 the top
// keeps the legacy single-store media-only path.
//
// This module contains no vendor primitive and no simulation-only code.  It is
// intended to be the only Tang-side instance of the loader: `besm6_sd_loader_top`
// already contains the arbiter and the media store, so nothing else may drive
// the SD pins at the same time.
`ifndef BESM6_TANG_SD_MENU_SV
`define BESM6_TANG_SD_MENU_SV

module besm6_tang_sd_menu #(
  // Must match the SoC/board clock actually driving `clk`.  With PLL_IMPL=0
  // the Tang tops use the 25 MHz divide-by-2 stub, not the 50 MHz oscillator.
  parameter int          CLK_HZ      = 25_000_000,
  parameter int          UART_BAUD   = 115_200,
  parameter int          DIV_W       = 16,
  // First raw SD sector of the media map (FAT below it).
  parameter int          BASE_SECTOR = 24_576,
  parameter int          MEDIA_ADDR_W = 21,
  // Media word address of job drum 1.
  parameter logic [20:0] DEST_WORD_BASE = 21'h008000
) (
  input  logic        clk,
  input  logic        rst,

  // Menu terminal (the same physical UART the SoC uses after handover).
  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  // PS/2-derived menu pulses from the always-on video/keyboard wrapper.
  input  logic        ext_menu_up_i,
  input  logic        ext_menu_down_i,
  input  logic        ext_menu_page_up_i,
  input  logic        ext_menu_page_down_i,
  input  logic        ext_menu_home_i,
  input  logic        ext_menu_end_i,
  input  logic        ext_menu_enter_i,
  input  logic        ext_menu_rescan_i,
  input  logic        ext_menu_cancel_i,

  // Media word port to besm6_media_router (disk/dense-media side).
  input  logic                    media_rd_req_i,
  input  logic [MEDIA_ADDR_W-1:0] media_rd_addr_i,
  output logic                    media_rd_ready_o,
  output logic [47:0]             media_rd_rdata_o,
  output logic                    media_rd_error_o,

  input  logic                    media_wr_req_i,
  input  logic [MEDIA_ADDR_W-1:0] media_wr_addr_i,
  input  logic [47:0]             media_wr_wdata_i,
  output logic                    media_wr_ready_o,
  output logic                    media_wr_error_o,

  input  logic                    media_flush_i,
  output logic                    media_flush_done_o,

  // SD card in SPI mode.
  output logic        sd_sclk_o,
  output logic        sd_mosi_o,
  input  logic        sd_miso_i,
  output logic        sd_cs_n_o,

  // Board/status observability.
  output logic        menu_done_o,       // handover complete; SoC may start
  output logic        menu_error_o,
  output logic        menu_ready_o,      // scan finished, keys accepted
  output logic [7:0]  menu_job_count_o,
  output logic [7:0]  menu_selected_o,
  output logic [7:0]  menu_page_o,
  output logic [2:0]  menu_state_o,
  output logic [8*88-1:0] menu_visible_names_o,
  output logic [1:0]  sd_owner_o,        // 0=idle, 1=loader, 2=media store
  output logic        media_init_done_o,
  output logic        media_init_error_o,
  output logic [3:0]  loader_state_o,
  output logic        busy_o             // loader still owns the boot phase
);

  assign busy_o = ~(menu_done_o | menu_error_o);

  besm6_sd_loader_top #(
    .CLK_HZ        (CLK_HZ),
    .UART_BAUD     (UART_BAUD),
    .DIV_W         (DIV_W),
    .BASE_SECTOR   (BASE_SECTOR),
    .MEDIA_ADDR_W  (MEDIA_ADDR_W),
    .DEST_WORD_BASE(DEST_WORD_BASE)
  ) u_loader (
    .clk(clk),
    .rst(rst),

    .uart_rx_i(uart_rx_i),
    .uart_tx_o(uart_tx_o),

    .ext_menu_up_i       (ext_menu_up_i),
    .ext_menu_down_i     (ext_menu_down_i),
    .ext_menu_page_up_i  (ext_menu_page_up_i),
    .ext_menu_page_down_i(ext_menu_page_down_i),
    .ext_menu_home_i     (ext_menu_home_i),
    .ext_menu_end_i      (ext_menu_end_i),
    .ext_menu_enter_i    (ext_menu_enter_i),
    .ext_menu_rescan_i   (ext_menu_rescan_i),
    .ext_menu_cancel_i   (ext_menu_cancel_i),

    .media_rd_req_i  (media_rd_req_i),
    .media_rd_addr_i (media_rd_addr_i),
    .media_rd_ready_o(media_rd_ready_o),
    .media_rd_rdata_o(media_rd_rdata_o),
    .media_rd_error_o(media_rd_error_o),

    .media_wr_req_i  (media_wr_req_i),
    .media_wr_addr_i (media_wr_addr_i),
    .media_wr_wdata_i(media_wr_wdata_i),
    .media_wr_ready_o(media_wr_ready_o),
    .media_wr_error_o(media_wr_error_o),

    .media_flush_i     (media_flush_i),
    .media_flush_done_o(media_flush_done_o),

    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),

    .menu_state_o     (menu_state_o),
    .menu_job_count_o (menu_job_count_o),
    .menu_selected_o  (menu_selected_o),
    .menu_page_o      (menu_page_o),
    .menu_visible_names_o(menu_visible_names_o),
    .menu_ready_o     (menu_ready_o),
    .menu_done_o      (menu_done_o),
    .menu_error_o     (menu_error_o),
    .sd_owner_o       (sd_owner_o),
    .media_init_done_o(media_init_done_o),
    .media_init_error_o(media_init_error_o),
    .loader_state_o   (loader_state_o)
  );

endmodule

`endif  // BESM6_TANG_SD_MENU_SV
