// besm6_sd_loader_top -- SD FAT/menu loader that hands the card to the media store.
//
// Integration wrapper for the merged dub-loader prototype.  It owns:
//
//   * one SD SPI byte engine for the loader (besm6_sd_spi);
//   * the FAT root-directory reader, file sector streamer and job word writer;
//   * a UART terminal menu (besm6_uart_key + a small status transmitter);
//   * the existing besm6_media_sd_store with its own internal SD engine;
//   * besm6_sd_arbiter to share the physical CS/SCLK/MOSI pins.
//
// Boot / ownership flow:
//
//   1. The media store initialises the card first (arbiter grants client 1,
//      loader idle).  It keeps its own CMD0/CMD8/ACMD41/CMD58/CMD16 state.
//   2. The loader initialises the card next (client 0 has priority).  Both
//      engines are now initialised and agree on SDHC block addressing.
//   3. The menu scans the FAT root.  The loader holds the bus while the
//      directory reader is busy, and releases it whenever the reader waits.
//   4. A selected ``*.JOB`` is streamed through besm6_fat_file_stream into
//      besm6_job_image_loader, which writes media words at drum 1
//      (DEST_WORD_BASE = 0x008000).  Writes go through besm6_media_sd_store's
//      word port.  The arbiter shares the card between FAT reads and media
//      page loads/write-backs; neither block resets the card during a load.
//   5. When the job is complete the loader stops requesting the bus, the media
//      store flushes dirty pages, and the wrapper re-initialises the media
//      store engine (card handover) before asserting done.  From then on the
//      external media word port is routed to besm6_media_sd_store.
//
// The wrapper deliberately does not depend on the video core.  Menu input is
// F1/F2/F3/Enter from besm6_uart_key; status is short ASCII on the TX pin.
// Byte 0 of the media image is word bit 0 (little-endian 6-byte words), which
// matches both besm6_media_sd_store and the host tool output.

`ifndef BESM6_SD_LOADER_TOP_SV
`define BESM6_SD_LOADER_TOP_SV

module besm6_sd_loader_top #(
  parameter int           CLK_HZ      = 33_000_000,
  parameter int           UART_BAUD   = 115200,
  parameter int           DIV_W       = 16,
  // First raw SD sector of the media map (see besm6_media_sd_store).
  parameter int           BASE_SECTOR = 24576,
  parameter int           MEDIA_ADDR_W = 21,
  // Media word address of job drum 1.
  parameter logic [20:0]  DEST_WORD_BASE = 21'h008000
) (
  input  logic        clk,
  input  logic        rst,

  // Terminal UART.
  input  logic        uart_rx_i,
  output logic        uart_tx_o,

  // Additional menu pulses from the board keyboard path (PS/2 via
  // besm6_tang_input).  UART keys are decoded locally; these are ORed in.
  input  logic        ext_menu_up_i,
  input  logic        ext_menu_down_i,
  input  logic        ext_menu_page_up_i,
  input  logic        ext_menu_page_down_i,
  input  logic        ext_menu_home_i,
  input  logic        ext_menu_end_i,
  input  logic        ext_menu_enter_i,
  input  logic        ext_menu_rescan_i,
  input  logic        ext_menu_cancel_i,

  // External media word port (besm6_media after the loader has finished).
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

  // Menu / ownership observability.
  output logic [2:0]  menu_state_o,
  output logic [7:0]  menu_job_count_o,
  output logic [7:0]  menu_selected_o,
  output logic [7:0]  menu_page_o,
  output logic        menu_ready_o,
  output logic        menu_done_o,
  output logic        menu_error_o,
  output logic [8*88-1:0] menu_visible_names_o,
  output logic [1:0]  sd_owner_o,
  output logic        media_init_done_o,
  output logic        media_init_error_o,
  output logic [3:0]  loader_state_o
);
  localparam int BAUD_EFF = (UART_BAUD < 1) ? 1 : UART_BAUD;
  // Round-to-nearest, matching besm6_tang138k_top's UART_DIV and besm6_uart_key.
  localparam int BAUD_DIV_RAW = (CLK_HZ + BAUD_EFF / 2) / BAUD_EFF;
  localparam int BAUD_DIV = (BAUD_DIV_RAW < 1) ? 1 : BAUD_DIV_RAW;

  // SD SPI dividers derived from the actual SoC clock, not a fixed 33 MHz
  // assumption.  Init SCLK <= 400 kHz (SD identification), fast SCLK = clk/4.
  localparam int SD_INIT_HZ       = 400_000;
  localparam int SD_DIV_INIT_HALF =
      (CLK_HZ + 2 * SD_INIT_HZ - 1) / (2 * SD_INIT_HZ);
  localparam int SD_DIV_FAST_HALF = 2;

  // Timeouts are wall-clock budgets, not a fixed cycle count, so the menu stays
  // usable and a large .JOB still fits the load window when the SoC clock is
  // lowered.  The old fixed 8_000_000 was 0.32 s at 25 MHz: shorter than the
  // SD spec init limit and shorter than a multi-MB job at 2 MHz SPI.
  localparam longint INIT_CYCLES = 64'(CLK_HZ) * 2;    // 2 s init/flush
  localparam longint MENU_CYCLES = 64'(CLK_HZ) * 60;   // 60 s menu wait
  localparam longint JOB_CYCLES  = 64'(CLK_HZ) * 60;   // 60 s job load

  // Loader sequencer states.
  localparam logic [3:0] T_INIT_MEDIA  = 4'd0;
  localparam logic [3:0] T_INIT_LOADER = 4'd1;
  localparam logic [3:0] T_START_MENU  = 4'd2;
  localparam logic [3:0] T_WAIT_LOAD   = 4'd3;
  localparam logic [3:0] T_LOAD        = 4'd4;
  localparam logic [3:0] T_FLUSH       = 4'd5;
  localparam logic [3:0] T_REINIT      = 4'd6;
  localparam logic [3:0] T_DONE        = 4'd7;
  localparam logic [3:0] T_ERROR       = 4'd8;

  localparam logic [31:0] INIT_TIMEOUT_C =
      (INIT_CYCLES > 64'h0000_0000_FFFF_FFFF) ? 32'hFFFF_FFFF
                                              : 32'(INIT_CYCLES);
  localparam logic [31:0] MENU_TIMEOUT_C =
      (MENU_CYCLES > 64'h0000_0000_FFFF_FFFF) ? 32'hFFFF_FFFF
                                              : 32'(MENU_CYCLES);
  localparam logic [31:0] JOB_TIMEOUT_C =
      (JOB_CYCLES > 64'h0000_0000_FFFF_FFFF) ? 32'hFFFF_FFFF
                                             : 32'(JOB_CYCLES);

  logic [3:0]  top_state_q;
  logic        init_issued_q;
  logic [31:0] timer_q;

  // Menu-facing signals (declared before the streamer/word-writer wiring).
  logic        menu_start;
  logic        menu_scan_begin;
  logic        menu_load_start;
  logic [31:0] menu_load_cluster;
  logic [31:0] menu_load_size;
  logic [31:0] menu_load_word_count;
  logic        menu_load_done;
  logic        menu_load_error;
  logic        menu_internal_error;
  logic        menu_cancel_start;
  logic [7:0]  menu_tx_data;
  logic        menu_tx_valid;

  // Arbiter ownership.
  logic [1:0]  sd_owner;

  // ---------------------------------------------------------------------
  // Terminal input.
  // ---------------------------------------------------------------------
  logic [7:0] key_char;
  logic       key_char_valid;
  logic [2:0] key_special;
  logic       key_special_valid;
  logic       key_menu_up;
  logic       key_menu_down;
  logic       key_menu_page_up;
  logic       key_menu_page_down;
  logic       key_menu_home;
  logic       key_menu_end;
  logic       key_menu_enter;
  logic       key_menu_rescan;
  logic       key_menu_cancel;

  logic       menu_up;
  logic       menu_down;
  logic       menu_page_up;
  logic       menu_page_down;
  logic       menu_home;
  logic       menu_end;
  logic       menu_enter;
  logic       menu_rescan;
  logic       menu_cancel;

  assign menu_up        = key_menu_up        | ext_menu_up_i;
  assign menu_down      = key_menu_down      | ext_menu_down_i;
  assign menu_page_up   = key_menu_page_up   | ext_menu_page_up_i;
  assign menu_page_down = key_menu_page_down | ext_menu_page_down_i;
  assign menu_home      = key_menu_home      | ext_menu_home_i;
  assign menu_end       = key_menu_end       | ext_menu_end_i;
  assign menu_enter     = key_menu_enter     | ext_menu_enter_i;
  assign menu_rescan    = key_menu_rescan    | ext_menu_rescan_i;
  assign menu_cancel    = key_menu_cancel    | ext_menu_cancel_i;

  besm6_uart_key #(
    .CLK_HZ(CLK_HZ),
    .BAUD(UART_BAUD),
    .DIV_W(DIV_W)
  ) u_key (
    .clk(clk),
    .rst(rst),
    .uart_rx_i(uart_rx_i),
    .page_sel_o(),
    .char_o(key_char),
    .char_valid_o(key_char_valid),
    .special_o(key_special),
    .special_valid_o(key_special_valid),
    .menu_up_o(key_menu_up),
    .menu_down_o(key_menu_down),
    .menu_page_up_o(key_menu_page_up),
    .menu_page_down_o(key_menu_page_down),
    .menu_home_o(key_menu_home),
    .menu_end_o(key_menu_end),
    .menu_enter_o(key_menu_enter),
    .menu_rescan_o(key_menu_rescan),
    .menu_cancel_o(key_menu_cancel),
    .raw_o(),
    .raw_valid_o(),
    .frame_error_o()
  );

  // ---------------------------------------------------------------------
  // Terminal output.
  // ---------------------------------------------------------------------
  logic [7:0] tx_data;
  logic       tx_start;
  logic       tx_ready;

  besm6_uart #(
    .DIV_W(DIV_W)
  ) u_tx (
    .clk(clk),
    .rst(rst),
    .clear_i(1'b0),
    .baud_div_i(BAUD_DIV[DIV_W-1:0]),
    .tx_start_i(tx_start),
    .tx_data_i(tx_data),
    .tx_o(uart_tx_o),
    .tx_ready_o(tx_ready),
    .tx_busy_o(),
    .rx_i(1'b1),
    .rx_data_o(),
    .rx_valid_o(),
    .rx_busy_o(),
    .rx_frame_error_o(),
    .status_o()
  );

  // ---------------------------------------------------------------------
  // Loader byte engine.
  // ---------------------------------------------------------------------
  logic        loader_start;
  logic        loader_ready;
  logic        loader_init_error;
  logic        loader_busy;

  logic        dir_start;
  logic        dir_busy;
  logic        dir_done;
  logic        dir_error;

  logic        dir_rd_req;
  logic [31:0] dir_rd_lba;
  logic        dir_rd_start;
  logic        dir_rd_byte_valid;
  logic [7:0]  dir_rd_byte;
  logic        dir_rd_byte_ready;
  logic        dir_rd_done;
  logic        dir_rd_error;

  logic        stream_start;
  logic [31:0] stream_cluster;
  logic [31:0] stream_size;
  logic [31:0] stream_fat_lba;
  logic [31:0] stream_data_lba;
  logic [7:0]  stream_spc;
  logic        stream_fat32;
  logic        stream_done;
  logic        stream_error;

  logic        stream_rd_req;
  logic [31:0] stream_rd_lba;
  logic        stream_rd_start;
  logic        stream_rd_byte_valid;
  logic [7:0]  stream_rd_byte;
  logic        stream_rd_byte_ready;
  logic        stream_rd_done;
  logic        stream_rd_error;

  logic        beat_valid;
  logic        beat_last;
  logic        beat_ready;
  logic [8:0]  beat_byte_addr;
  logic [7:0]  beat_byte_data;

  logic        loader_rd_req_raw;
  logic [31:0] loader_rd_lba;

  // Shared byte stream from the loader's SD engine.  The FAT directory reader
  // and the file streamer each stage the sector in their own 512x8 BSRAM; they
  // are never active together, so one request/byte-stream bus is enough.
  logic        loader_rd_req;
  logic        loader_rd_start;
  logic        loader_rd_byte_valid;
  logic [7:0]  loader_rd_byte;
  logic        loader_rd_byte_ready;
  logic        loader_rd_done;
  logic        loader_rd_error;

  logic        loader_grant;
  logic        media_grant;

  // besm6_sd_spi starts its init sequence as soon as it leaves reset.  Keep
  // each client in reset until the arbiter grants it for the first time, so
  // the two cards engines never initialize concurrently on an undriven bus.
  logic loader_released_q;
  logic media_released_q;
  wire  loader_rst = rst | ~loader_released_q;
  wire  media_rst  = rst | ~media_released_q;

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      loader_released_q <= 1'b0;
      media_released_q  <= 1'b0;
    end else begin
      if (loader_grant)
        loader_released_q <= 1'b1;
      if (media_grant)
        media_released_q <= 1'b1;
    end
  end

  logic        loader_sclk;
  logic        loader_mosi;
  logic        loader_cs_n;
  logic        media_sclk;
  logic        media_mosi;
  logic        media_cs_n;
  logic        sd_miso_bcast;

  // The directory reader and the file streamer are never active together, so
  // they share one loader sector port.  Each client's 512x8 sector buffer
  // qualifies its own request (one block session per request); the wrapper only
  // needs to select the sector number and broadcast the byte stream.
  assign loader_rd_req_raw = dir_rd_req | stream_rd_req;
  assign loader_rd_lba     = stream_rd_req ? stream_rd_lba : dir_rd_lba;
  assign loader_rd_req     = loader_rd_req_raw & loader_grant;

  assign dir_rd_start        = loader_rd_start;
  assign dir_rd_byte_valid   = loader_rd_byte_valid;
  assign dir_rd_byte         = loader_rd_byte;
  assign dir_rd_done         = loader_rd_done;
  assign dir_rd_error        = loader_rd_error;

  assign stream_rd_start      = loader_rd_start;
  assign stream_rd_byte_valid = loader_rd_byte_valid;
  assign stream_rd_byte       = loader_rd_byte;
  assign stream_rd_done       = loader_rd_done;
  assign stream_rd_error      = loader_rd_error;

  assign loader_rd_byte_ready = dir_rd_byte_ready & stream_rd_byte_ready;

  // Lean streaming SD engine: one byte at a time, no 4096-bit sector register.
  besm6_sd_spi_stream #(
    .DIV_INIT_HALF(SD_DIV_INIT_HALF),
    .DIV_FAST_HALF(SD_DIV_FAST_HALF)
  ) u_loader_sd (
    .clk(clk),
    .rst(loader_rst),
    .start_i(loader_start),
    .ready_o(loader_ready),
    .init_error_o(loader_init_error),
    .busy_o(loader_busy),
    .status_o(),
    .rd_req_i(loader_rd_req),
    .rd_sector_i(loader_rd_lba),
    .rd_start_o(loader_rd_start),
    .rd_byte_valid_o(loader_rd_byte_valid),
    .rd_byte_o(loader_rd_byte),
    .rd_byte_ready_i(loader_rd_byte_ready),
    .rd_done_o(loader_rd_done),
    .rd_error_o(loader_rd_error),
    .wr_req_i(1'b0),
    .wr_sector_i(32'd0),
    .wr_start_o(),
    .wr_byte_valid_i(1'b0),
    .wr_byte_i(8'd0),
    .wr_byte_ready_o(),
    .wr_done_o(),
    .wr_error_o(),
    .sd_sclk_o(loader_sclk),
    .sd_mosi_o(loader_mosi),
    .sd_miso_i(sd_miso_bcast),
    .sd_cs_n_o(loader_cs_n)
  );

  // ---------------------------------------------------------------------
  // FAT directory reader and file streamer.
  // ---------------------------------------------------------------------
  logic        entry_valid;
  logic [87:0] entry_name;
  logic [31:0] entry_cluster;
  logic [31:0] entry_size;

  logic [31:0] fat_lba;
  logic [31:0] data_lba;
  logic [7:0]  sectors_per_cluster;
  logic        fat32;

  besm6_fat_dir_reader u_dir (
    .clk(clk),
    .rst(rst),
    .start_i(dir_start),
    .busy_o(dir_busy),
    .done_o(dir_done),
    .error_o(dir_error),
    .rd_req_o(dir_rd_req),
    .rd_lba_o(dir_rd_lba),
    .rd_start_i(dir_rd_start),
    .rd_byte_valid_i(dir_rd_byte_valid),
    .rd_byte_i(dir_rd_byte),
    .rd_byte_ready_o(dir_rd_byte_ready),
    .rd_done_i(dir_rd_done),
    .rd_error_i(dir_rd_error),
    .entry_valid_o(entry_valid),
    .entry_name_o(entry_name),
    .entry_attr_o(),
    .entry_cluster_o(entry_cluster),
    .entry_size_o(entry_size),
    .part_lba_o(),
    .fat_lba_o(fat_lba),
    .data_lba_o(data_lba),
    .sectors_per_cluster_o(sectors_per_cluster),
    .fat32_o(fat32),
    .root_entries_o(),
    .root_cluster_o()
  );

  assign stream_cluster   = menu_load_cluster;
  assign stream_size      = menu_load_size;
  assign stream_fat_lba   = fat_lba;
  assign stream_data_lba  = data_lba;
  assign stream_spc       = sectors_per_cluster;
  assign stream_fat32     = fat32;

  besm6_fat_file_stream u_stream (
    .clk(clk),
    .rst(rst),
    .start_i(stream_start),
    .first_cluster_i(stream_cluster),
    .size_bytes_i(stream_size),
    .fat_lba_i(stream_fat_lba),
    .data_lba_i(stream_data_lba),
    .sectors_per_cluster_i(stream_spc),
    .fat32_i(stream_fat32),
    .busy_o(),
    .done_o(stream_done),
    .error_o(stream_error),
    .rd_req_o(stream_rd_req),
    .rd_lba_o(stream_rd_lba),
    .rd_start_i(stream_rd_start),
    .rd_byte_valid_i(stream_rd_byte_valid),
    .rd_byte_i(stream_rd_byte),
    .rd_byte_ready_o(stream_rd_byte_ready),
    .rd_done_i(stream_rd_done),
    .rd_error_i(stream_rd_error),
    .beat_valid_o(beat_valid),
    .beat_last_o(beat_last),
    .beat_ready_i(beat_ready),
    .beat_byte_addr_i(beat_byte_addr),
    .beat_byte_data_o(beat_byte_data)
  );

  // ---------------------------------------------------------------------
  // Job image writer (sector beats -> little-endian media words).
  // ---------------------------------------------------------------------
  logic        job_start;
  logic        job_done;
  logic        job_error;

  logic        job_wr_req;
  logic [20:0] job_wr_addr;
  logic [47:0] job_wr_wdata;
  logic        job_wr_ready;
  logic        job_wr_error;

  logic        job_beat_ready;

  // A short file makes besm6_job_image_loader finish in the middle of the last
  // beat without popping it.  The extra term lets the streamer retire the final
  // beat and assert done instead of waiting forever.
  assign beat_ready = job_beat_ready | job_done;

  besm6_job_image_loader u_job (
    .clk(clk),
    .rst(rst),
    .start_i(job_start),
    .dest_word_base_i(DEST_WORD_BASE),
    .word_count_i(menu_load_word_count),
    .busy_o(),
    .done_o(job_done),
    .error_o(job_error),
    .beat_valid_i(beat_valid),
    .beat_last_i(beat_last),
    .beat_ready_o(job_beat_ready),
    .beat_byte_addr_o(beat_byte_addr),
    .beat_byte_data_i(beat_byte_data),
    .wr_req_o(job_wr_req),
    .wr_addr_o(job_wr_addr),
    .wr_wdata_o(job_wr_wdata),
    .wr_ready_i(job_wr_ready),
    .wr_error_i(job_wr_error)
  );

  // ---------------------------------------------------------------------
  // Media store (unchanged internals) and shared SD bus.
  // ---------------------------------------------------------------------
  logic        store_init_start;
  logic        store_init_done;
  logic        store_init_error;
  logic        store_busy;

  logic                    store_rd_req;
  logic [MEDIA_ADDR_W-1:0] store_rd_addr;
  logic                    store_rd_ready;
  logic [47:0]             store_rd_rdata;
  logic                    store_rd_error;

  logic                    store_wr_req;
  logic [MEDIA_ADDR_W-1:0] store_wr_addr;
  logic [47:0]             store_wr_wdata;
  logic                    store_wr_ready;
  logic                    store_wr_error;

  logic                    store_flush;
  logic                    store_flush_done;

  logic                    media_ext_en;
  logic                    load_mode;
  logic                    media_init_busy_q;
  logic                    media_init_armed_q;

  assign load_mode    = (top_state_q == T_LOAD);
  assign media_ext_en = (top_state_q == T_DONE);

  // All media requests are held off unless the media store holds the grant.
  // This keeps its internal besm6_sd_spi idle while the loader drives the card.
  assign store_rd_req   = media_rd_req_i & media_grant & media_ext_en;
  assign store_rd_addr  = media_rd_addr_i;
  assign store_wr_req   = (load_mode ? job_wr_req
                                     : (media_wr_req_i & media_ext_en)) &
                          media_grant;
  assign store_wr_addr  = load_mode ? job_wr_addr : media_wr_addr_i;
  assign store_wr_wdata = load_mode ? job_wr_wdata : media_wr_wdata_i;
  assign store_flush    = ((top_state_q == T_FLUSH) |
                           (media_flush_i & media_ext_en)) & media_grant;

  assign job_wr_ready = store_wr_ready & load_mode;
  assign job_wr_error = store_wr_error & load_mode;

  // Media store handshake returns to the external port only after handover.
  assign media_rd_ready_o    = store_rd_ready & media_ext_en;
  assign media_rd_rdata_o    = store_rd_rdata;
  assign media_rd_error_o    = store_rd_error & media_ext_en;
  assign media_wr_ready_o    = store_wr_ready & ~load_mode & media_ext_en;
  assign media_wr_error_o    = store_wr_error & ~load_mode & media_ext_en;
  assign media_flush_done_o  = store_flush_done & media_flush_i & media_ext_en;
  assign media_init_done_o   = store_init_done;
  assign media_init_error_o  = store_init_error;

  besm6_media_sd_store #(
    .MEDIA_ADDR_W(MEDIA_ADDR_W),
    .BASE_SECTOR(BASE_SECTOR),
    .CLK_HZ(CLK_HZ)
  ) u_store (
    .clk(clk),
    .rst(media_rst),
    .init_start_i(store_init_start),
    .init_done_o(store_init_done),
    .init_error_o(store_init_error),
    .busy_o(store_busy),
    .rd_req_i(store_rd_req),
    .rd_addr_i(store_rd_addr),
    .rd_ready_o(store_rd_ready),
    .rd_rdata_o(store_rd_rdata),
    .rd_error_o(store_rd_error),
    .wr_req_i(store_wr_req),
    .wr_addr_i(store_wr_addr),
    .wr_wdata_i(store_wr_wdata),
    .wr_ready_o(store_wr_ready),
    .wr_error_o(store_wr_error),
    .flush_i(store_flush),
    .flush_done_o(store_flush_done),
    .sd_sclk_o(media_sclk),
    .sd_mosi_o(media_mosi),
    .sd_miso_i(sd_miso_bcast),
    .sd_cs_n_o(media_cs_n)
  );

  // Card init is exclusive while a client holds the grant.  The media store's
  // internal byte engine is busy for the whole init, even though its word FSM
  // reports idle, so track that window explicitly.
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      media_init_busy_q  <= 1'b0;
      media_init_armed_q <= 1'b0;
    end else if (store_init_start) begin
      media_init_busy_q  <= 1'b1;
      media_init_armed_q <= 1'b0;
    end else if (media_init_busy_q) begin
      if (!store_init_done)
        media_init_armed_q <= 1'b1;
      if (media_init_armed_q && (store_init_done || store_init_error)) begin
        media_init_busy_q  <= 1'b0;
        media_init_armed_q <= 1'b0;
      end
    end
  end

  assign sd_owner_o = sd_owner;
  assign loader_state_o = top_state_q;

  logic loader_req;
  logic loader_arb_busy;
  logic media_arb_busy;

  assign loader_req      = (top_state_q != T_ERROR) &&
                           ((top_state_q == T_INIT_LOADER) | dir_busy |
                            loader_rd_req_raw | loader_busy);
  assign loader_arb_busy = loader_busy | loader_rd_req_raw;
  assign media_arb_busy  = store_busy | media_init_busy_q;

  besm6_sd_arbiter #(
    .IDLE_CYCLES(2)
  ) u_arb (
    .clk(clk),
    .rst(rst),
    .c0_req_i(loader_req),
    .c0_busy_i(loader_arb_busy),
    .c0_cs_n_i(loader_cs_n),
    .c0_sclk_i(loader_sclk),
    .c0_mosi_i(loader_mosi),
    .c0_grant_o(loader_grant),
    .c1_req_i(1'b1),
    .c1_busy_i(media_arb_busy),
    .c1_cs_n_i(media_cs_n),
    .c1_sclk_i(media_sclk),
    .c1_mosi_i(media_mosi),
    .c1_grant_o(media_grant),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_cs_n_o(sd_cs_n_o),
    .sd_miso_i(sd_miso_i),
    .sd_miso_o(sd_miso_bcast),
    .owner_o(sd_owner),
    .owner_change_o()
  );

  // ---------------------------------------------------------------------
  // UART menu.
  // ---------------------------------------------------------------------
  assign dir_start   = menu_scan_begin;
  assign tx_start    = menu_tx_valid;
  assign tx_data     = menu_tx_data;
  assign menu_done_o = (top_state_q == T_DONE);
  assign menu_error_o = (top_state_q == T_ERROR);
  assign menu_load_done  = (top_state_q == T_DONE);
  assign menu_load_error = (top_state_q == T_ERROR);

  besm6_dub_menu u_menu (
    .clk(clk),
    .rst(rst),
    .start_i(menu_start),
    .entry_valid_i(entry_valid),
    .entry_name_i(entry_name),
    .entry_cluster_i(entry_cluster),
    .entry_size_i(entry_size),
    .scan_done_i(dir_done),
    .scan_error_i(dir_error),
    .scan_begin_o(menu_scan_begin),
    .key_special_i(key_special),
    .key_special_valid_i(key_special_valid),
    .key_char_i(key_char),
    .key_char_valid_i(key_char_valid),
    .menu_up_i(menu_up),
    .menu_down_i(menu_down),
    .menu_page_up_i(menu_page_up),
    .menu_page_down_i(menu_page_down),
    .menu_home_i(menu_home),
    .menu_end_i(menu_end),
    .menu_enter_i(menu_enter),
    .menu_rescan_i(menu_rescan),
    .menu_cancel_i(menu_cancel),
    .load_start_o(menu_load_start),
    .load_cluster_o(menu_load_cluster),
    .load_size_o(menu_load_size),
    .load_word_count_o(menu_load_word_count),
    .load_done_i(menu_load_done),
    .load_error_i(menu_load_error),
    .cancel_o(menu_cancel_start),
    .job_count_o(menu_job_count_o),
    .selected_o(menu_selected_o),
    .page_o(menu_page_o),
    .state_o(menu_state_o),
    .ready_o(menu_ready_o),
    .error_o(menu_internal_error),
    .visible_names_o(menu_visible_names_o),
    .tx_data_o(menu_tx_data),
    .tx_valid_o(menu_tx_valid),
    .tx_ready_i(tx_ready)
  );

  // ---------------------------------------------------------------------
  // Loader sequencer.
  // ---------------------------------------------------------------------
  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      top_state_q      <= T_INIT_MEDIA;
      init_issued_q    <= 1'b0;
      timer_q          <= 32'd0;
      store_init_start <= 1'b0;
      loader_start     <= 1'b0;
      stream_start     <= 1'b0;
      job_start        <= 1'b0;
      menu_start       <= 1'b0;
    end else begin
      store_init_start <= 1'b0;
      loader_start     <= 1'b0;
      stream_start     <= 1'b0;
      job_start        <= 1'b0;
      menu_start       <= 1'b0;
      timer_q          <= timer_q + 32'd1;

      case (top_state_q)
        T_INIT_MEDIA: begin
          if (!init_issued_q && media_grant) begin
            store_init_start <= 1'b1;
            init_issued_q    <= 1'b1;
          end else if (init_issued_q && !store_init_start &&
                       !media_init_busy_q) begin
            if (store_init_error) begin
              top_state_q <= T_ERROR;
            end else if (store_init_done) begin
              top_state_q   <= T_INIT_LOADER;
              init_issued_q <= 1'b0;
              timer_q       <= 32'd0;
            end
          end
          if (timer_q >= INIT_TIMEOUT_C)
            top_state_q <= T_ERROR;
        end

        T_INIT_LOADER: begin
          if (!init_issued_q && loader_grant) begin
            loader_start  <= 1'b1;
            init_issued_q <= 1'b1;
          end else if (init_issued_q && !loader_start && loader_ready) begin
            top_state_q   <= T_START_MENU;
            init_issued_q <= 1'b0;
            timer_q       <= 32'd0;
          end else if (init_issued_q && !loader_start && loader_init_error) begin
            top_state_q <= T_ERROR;
          end
          if (timer_q >= INIT_TIMEOUT_C)
            top_state_q <= T_ERROR;
        end

        T_START_MENU: begin
          menu_start  <= 1'b1;
          top_state_q <= T_WAIT_LOAD;
          timer_q     <= 32'd0;
        end

        T_WAIT_LOAD: begin
          if (menu_load_start) begin
            stream_start <= 1'b1;
            job_start    <= 1'b1;
            top_state_q  <= T_LOAD;
            timer_q      <= 32'd0;
          end else if (menu_cancel_start) begin
            // Esc on the boot menu skips the job load.  Flush cached media,
            // re-initialise the store and hand the card to the SoC; the normal
            // ACPU/TERM pages then show.
            top_state_q <= T_FLUSH;
            timer_q     <= 32'd0;
          end else if (menu_internal_error) begin
            top_state_q <= T_ERROR;
          end
          if (timer_q >= MENU_TIMEOUT_C)
            top_state_q <= T_ERROR;
        end

        T_LOAD: begin
          if (job_done && stream_done) begin
            top_state_q <= T_FLUSH;
            timer_q     <= 32'd0;
          end else if (job_error || stream_error) begin
            top_state_q <= T_ERROR;
          end else if (timer_q >= JOB_TIMEOUT_C) begin
            top_state_q <= T_ERROR;
          end
        end

        T_FLUSH: begin
          if (store_flush_done) begin
            top_state_q   <= T_REINIT;
            init_issued_q <= 1'b0;
            timer_q       <= 32'd0;
          end else if (timer_q >= INIT_TIMEOUT_C) begin
            top_state_q <= T_ERROR;
          end
        end

        T_REINIT: begin
          if (!init_issued_q && media_grant) begin
            store_init_start <= 1'b1;
            init_issued_q    <= 1'b1;
          end else if (init_issued_q && !store_init_start &&
                       !media_init_busy_q) begin
            if (store_init_error) begin
              top_state_q <= T_ERROR;
            end else if (store_init_done) begin
              top_state_q <= T_DONE;
              timer_q     <= 32'd0;
            end
          end
          if (timer_q >= INIT_TIMEOUT_C)
            top_state_q <= T_ERROR;
        end

        T_DONE: begin
          // The media store owns the card; the external media port is live.
        end

        T_ERROR: begin
          // Hold the error state; a rescan needs an external reset.
        end

        default: top_state_q <= T_INIT_MEDIA;
      endcase
    end
  end

endmodule

`endif  // BESM6_SD_LOADER_TOP_SV
