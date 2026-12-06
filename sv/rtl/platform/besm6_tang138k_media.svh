  // ---------------------------------------------------------------------
  // Media: drums (BSRAM fallback / DDR3 seam) + SD dense-disk store.
  //
  // besm6_media's first 24*32768 words are the 24 drum controllers; the
  // remaining range is dense disk/tape images.  The router splits the two.
  // `besm6_drum_store` is a BSRAM fallback in this prototype; a future DDR3
  // wrapper (Gowin DDR3 Memory Controller IP) replaces it with the same
  // req/ready/addr/wdata/rdata/error word interface.  Simulation selects the
  // full behavioural drum model inside besm6_drum_store.
  // ---------------------------------------------------------------------
  logic                    drum_rd_req;
  logic [20:0]             drum_rd_addr;
  logic                    drum_rd_ready;
  logic [47:0]             drum_rd_rdata;
  logic                    drum_rd_error;
  logic                    drum_wr_req;
  logic [20:0]             drum_wr_addr;
  logic [47:0]             drum_wr_wdata;
  logic                    drum_wr_ready;
  logic                    drum_wr_error;
  logic                    drum_flush_done;

  logic                    disk_rd_req;
  logic [20:0]             disk_rd_addr;
  logic                    disk_rd_ready;
  logic [47:0]             disk_rd_rdata;
  logic                    disk_rd_error;
  logic                    disk_wr_req;
  logic [20:0]             disk_wr_addr;
  logic [47:0]             disk_wr_wdata;
  logic                    disk_wr_ready;
  logic                    disk_wr_error;
  logic                    disk_flush_done;
  logic                    disk_busy;

  besm6_media_router #(
    .MEDIA_ADDR_W(21),
    .DRUM_LIMIT(21'hC0000),
    .ROUTE_DRUMS_TO_SD(USE_SD_DRUMS)
  ) u_media_router (
    .rd_req_i(media_rd_req),
    .rd_addr_i(media_rd_addr),
    .rd_ready_o(media_rd_ready),
    .rd_rdata_o(media_rd_rdata),
    .rd_error_o(media_rd_error),
    .wr_req_i(media_wr_req),
    .wr_addr_i(media_wr_addr),
    .wr_wdata_i(media_wr_wdata),
    .wr_ready_o(media_wr_ready),
    .wr_error_o(media_wr_error),
    .drum_rd_req_o(drum_rd_req),
    .drum_rd_addr_o(drum_rd_addr),
    .drum_rd_ready_i(drum_rd_ready),
    .drum_rd_rdata_i(drum_rd_rdata),
    .drum_rd_error_i(drum_rd_error),
    .drum_wr_req_o(drum_wr_req),
    .drum_wr_addr_o(drum_wr_addr),
    .drum_wr_wdata_o(drum_wr_wdata),
    .drum_wr_ready_i(drum_wr_ready),
    .drum_wr_error_i(drum_wr_error),
    .disk_rd_req_o(disk_rd_req),
    .disk_rd_addr_o(disk_rd_addr),
    .disk_rd_ready_i(disk_rd_ready),
    .disk_rd_rdata_i(disk_rd_rdata),
    .disk_rd_error_i(disk_rd_error),
    .disk_wr_req_o(disk_wr_req),
    .disk_wr_addr_o(disk_wr_addr),
    .disk_wr_wdata_o(disk_wr_wdata),
    .disk_wr_ready_i(disk_wr_ready),
    .disk_wr_error_i(disk_wr_error)
  );

  generate
    if (!USE_SD_DRUMS) begin : g_drum_store
      besm6_drum_store #(
        .MEDIA_ADDR_W(21),
        .DRUM_WORDS(32768),
        .DRUM_BANKS(24),
        .BSRAM_BANKS(DRUM_BSRAM_BANKS),
        .ALIAS_BANKS(DRUM_ALIAS_BANKS)
      ) u_drum_store (
        .clk(clk_soc),
        .rst(rst_aux),
        .rd_req_i(drum_rd_req),
        .rd_addr_i(drum_rd_addr),
        .rd_ready_o(drum_rd_ready),
        .rd_rdata_o(drum_rd_rdata),
        .rd_error_o(drum_rd_error),
        .wr_req_i(drum_wr_req),
        .wr_addr_i(drum_wr_addr),
        .wr_wdata_i(drum_wr_wdata),
        .wr_ready_o(drum_wr_ready),
        .wr_error_o(drum_wr_error),
        .flush_i(1'b0),
        .flush_done_o(drum_flush_done)
      );
    end else begin : g_no_drum_store
      // Drums are routed to the SD store; the drum side is unused.
      assign drum_rd_ready  = 1'b0;
      assign drum_rd_rdata  = 48'd0;
      assign drum_rd_error  = 1'b1;
      assign drum_wr_ready  = 1'b0;
      assign drum_wr_error  = 1'b1;
      assign drum_flush_done = 1'b0;
    end
  endgenerate

