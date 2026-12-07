  // ---------------------------------------------------------------------
  // SD backend selection.
  //
  // SD_MENU=1: one besm6_tang_sd_menu owns the card, the FAT/menu loader and a
  //            besm6_media_sd_store; it exposes the same disk word port.  The
  //            hosted SoC is held in reset until the loader has flushed the
  //            selected .JOB and handed the bus back (menu_done_o).
  // SD_MENU=0: legacy media-only path (single media store, or the BESM6_SIM
  //            stub).  MEDIA_* semantics and BASE_SECTOR are unchanged.
  //
  // The job image is written at DEST_WORD_BASE = drum 1.  With DRUM_ON_SD=1
  // (the Tang 60K default) the router sends drum reads back to this same SD
  // store, so the loaded image is visible to the hosted job.  With
  // DRUM_ON_SD=0 the drums live in besm6_drum_store and the menu job load is
  // not visible; keep DRUM_ON_SD=1 when SD_MENU=1.
  // ---------------------------------------------------------------------
  generate
    if (USE_SD_MENU) begin : g_sd_menu
      besm6_tang_sd_menu #(
        .CLK_HZ        (SOC_CLK_HZ),
        .UART_BAUD     (UART_BAUD),
        .BASE_SECTOR   (MEDIA_SD_BASE_SECTOR),
        .MEDIA_ADDR_W  (21),
        .DEST_WORD_BASE(21'h008000)
      ) u_sd_menu (
        .clk(clk_soc),
        .rst(rst_menu),
        .uart_rx_i(uart_rx_i),
        .uart_tx_o(sd_menu_tx),

        .ext_menu_up_i       (kbd_menu_up),
        .ext_menu_down_i     (kbd_menu_down),
        .ext_menu_page_up_i  (kbd_menu_page_up),
        .ext_menu_page_down_i(kbd_menu_page_down),
        .ext_menu_home_i     (kbd_menu_home),
        .ext_menu_end_i      (kbd_menu_end),
        .ext_menu_enter_i    (kbd_menu_enter),
        .ext_menu_rescan_i   (kbd_menu_rescan),
        .ext_menu_cancel_i   (kbd_menu_cancel),

        .media_rd_req_i  (disk_rd_req),
        .media_rd_addr_i (disk_rd_addr),
        .media_rd_ready_o(disk_rd_ready),
        .media_rd_rdata_o(disk_rd_rdata),
        .media_rd_error_o(disk_rd_error),

        .media_wr_req_i  (disk_wr_req),
        .media_wr_addr_i (disk_wr_addr),
        .media_wr_wdata_i(disk_wr_wdata),
        .media_wr_ready_o(disk_wr_ready),
        .media_wr_error_o(disk_wr_error),

        .media_flush_i     (1'b0),
        .media_flush_done_o(disk_flush_done),

        .sd_sclk_o(sd_sclk_o),
        .sd_mosi_o(sd_mosi_o),
        .sd_miso_i(sd_miso_i),
        .sd_cs_n_o(sd_cs_n_o),

        .menu_done_o       (sd_menu_done),
        .menu_error_o      (sd_menu_error),
        .menu_ready_o      (sd_menu_ready),
        .menu_job_count_o  (sd_menu_job_count),
        .menu_selected_o   (sd_menu_selected),
        .menu_page_o       (sd_menu_page),
        .menu_state_o      (sd_menu_menu_state),
        .menu_visible_names_o(sd_menu_visible_names),
        .sd_owner_o        (sd_menu_owner),
        .media_init_done_o (sd_menu_media_init_done),
        .media_init_error_o(sd_menu_media_init_error),
        .loader_state_o    (sd_menu_loader_state),
        .busy_o            (sd_menu_busy)
      );

      assign sd_init_done  = sd_menu_media_init_done;
      assign sd_init_error = sd_menu_media_init_error;
      assign disk_busy     = sd_menu_busy;
    end else begin : g_sd_legacy
      // No menu: the SoC starts immediately and the UART belongs to it.
      assign sd_menu_done             = 1'b1;
      assign sd_menu_tx               = 1'b1;
      assign sd_menu_error            = 1'b0;
      assign sd_menu_ready            = 1'b0;
      assign sd_menu_job_count        = 8'd0;
      assign sd_menu_selected         = 8'd0;
      assign sd_menu_page             = 8'd0;
      assign sd_menu_menu_state       = 3'd0;
      assign sd_menu_visible_names    = {8*88{1'b0}};
      assign sd_menu_owner            = 2'd0;
      assign sd_menu_media_init_done  = 1'b0;
      assign sd_menu_media_init_error = 1'b0;
      assign sd_menu_loader_state     = 4'd0;
      assign sd_menu_busy             = 1'b0;

      if (ENABLE_SD) begin : g_sd_store
`ifdef BESM6_SIM
      besm6_media_stub u_disk_store (
        .clk(clk_soc),
        .rst(rst_menu),
        .init_start_i(sd_start_q),
        .init_done_o(sd_init_done),
        .init_error_o(sd_init_error),
        .busy_o(disk_busy),
        .rd_req_i(disk_rd_req),
        .rd_addr_i(disk_rd_addr),
        .rd_ready_o(disk_rd_ready),
        .rd_rdata_o(disk_rd_rdata),
        .rd_error_o(disk_rd_error),
        .wr_req_i(disk_wr_req),
        .wr_addr_i(disk_wr_addr),
        .wr_wdata_i(disk_wr_wdata),
        .wr_ready_o(disk_wr_ready),
        .wr_error_o(disk_wr_error),
        .flush_i(1'b0),
        .flush_done_o(disk_flush_done),
        .sd_sclk_o(sd_sclk_o),
        .sd_mosi_o(sd_mosi_o),
        .sd_miso_i(sd_miso_i),
        .sd_cs_n_o(sd_cs_n_o)
      );
`else
      besm6_media_sd_store #(
        .MEDIA_ADDR_W(21),
        .BASE_SECTOR(MEDIA_SD_BASE_SECTOR),
        .CLK_HZ(SOC_CLK_HZ)
      ) u_disk_store (
        .clk(clk_soc),
        .rst(rst_menu),
        .init_start_i(sd_start_q),
        .init_done_o(sd_init_done),
        .init_error_o(sd_init_error),
        .busy_o(disk_busy),
        .rd_req_i(disk_rd_req),
        .rd_addr_i(disk_rd_addr),
        .rd_ready_o(disk_rd_ready),
        .rd_rdata_o(disk_rd_rdata),
        .rd_error_o(disk_rd_error),
        .wr_req_i(disk_wr_req),
        .wr_addr_i(disk_wr_addr),
        .wr_wdata_i(disk_wr_wdata),
        .wr_ready_o(disk_wr_ready),
        .wr_error_o(disk_wr_error),
        .flush_i(1'b0),
        .flush_done_o(disk_flush_done),
        .sd_sclk_o(sd_sclk_o),
        .sd_mosi_o(sd_mosi_o),
        .sd_miso_i(sd_miso_i),
        .sd_cs_n_o(sd_cs_n_o)
      );
`endif
      end else begin : g_no_sd
        // No card backend: report init failure so media never attaches a
        // disk, but acknowledge every transfer with an explicit error.  A
        // ready=0/error=1 tie-off would hang the media FSM, which samples
        // the error only on the ready cycle.
        assign sd_init_done    = 1'b0;
        assign sd_init_error   = 1'b1;
        assign disk_busy       = 1'b0;
        assign disk_rd_ready   = 1'b1;
        assign disk_rd_rdata   = 48'd0;
        assign disk_rd_error   = 1'b1;
        assign disk_wr_ready   = 1'b1;
        assign disk_wr_error   = 1'b1;
        assign disk_flush_done = 1'b1;
        assign sd_sclk_o       = 1'b0;
        assign sd_mosi_o       = 1'b0;
        assign sd_cs_n_o       = 1'b1;
      end
    end
  endgenerate

  assign media_store_busy  = disk_busy;
  assign media_flush_done  = disk_flush_done | drum_flush_done;

  assign sd_init_done_o  = sd_init_done;
  assign sd_init_error_o = sd_init_error;

