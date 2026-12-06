// tb_besm6_menu_job_run -- real .dub job through SD/FAT/menu -> RTL machine -> STOP.
//
// This is the end-to-end functional bench that the menu-boot proof and the
// MONSYS boot proof did not connect before:
//
//   1. a behavioural SPI-mode SD card carries the FAT16 card built by
//      ``tools/dub_loader_image.py`` from a real ``.dub`` job card.  The
//      selected ``*.JOB`` is the host COSY-encoded job-drum image, not a
//      hand-written fixture program;
//   2. ``besm6_tang_sd_menu`` initialises the card, scans the FAT root and
//      prints the real UART menu;
//   3. the bench presses F1 and Enter on the 115200 8N1 UART line and waits
//      for the loader to stream the job into media drum 1 and hand the card
//      to ``besm6_media_sd_store``;
//   4. the loader's post-handover media word port supplies drum 1 to
//      ``besm6_soc_monsys_top``.  The MONSYS disk (unit 24) and all media
//      outside drum 1 come from the testbench ``besm6_media_mem_sim``; this
//      split is explicit so the job image is proven to come through the
//      SD/FAT/menu path;
//   5. the SoC starts from zero SRAM, runs the internal ROM cold-start
//      sequencer, boots the hosted MONSYS job path, reads the job from
//      drum 1, prints through ``*64`` and reaches STOP.
//
// The bench writes the raw ``*64`` character stream to ``+CHAROUT`` and the
// final 32768-word memory to ``+DUMPMEM``.  A Python driver compares both
// with the C# reference.  This is functional RTL simulation only: no real
// SD card, no board, no bitstream, no timing and no hardware boot claim.
//
// Plusargs:
//   +IMAGE=<hex>       reversed-byte 512-byte-sector card image
//   +SECTORS=<n>       number of sectors in the card image
//   +EXPECT=<hex>      expected loader job words (one per line)
//   +WORDS=<n>         number of job words
//   +DISK=<hex>        MONSYS disk image for +DISK (dense 288-zone layout)
//   +MAXC=<n>          SoC execution cycle budget after handover
//   +CHAROUT=<path>    raw *64 byte stream
//   +DUMPMEM=<path>    final 32768-word memory dump
//   +TRANSCRIPT=<path> decoded menu UART bytes
//   +DEBUG             verbose progress
`ifndef TB_BESM6_MENU_JOB_RUN_SV
`define TB_BESM6_MENU_JOB_RUN_SV

module tb_besm6_menu_job_run #(
  parameter int BASE_SECTOR = 256
);
  localparam logic [20:0] DEST_WORD    = 21'h008000;  // drum 1
  localparam logic [20:0] DRUM1_LIMIT  = 21'h010000;  // end of drum 1
  localparam integer MAX_SECTORS = 8192;
  localparam integer MAX_WORDS   = 4096;
  localparam integer BIT_CYCLES  = 286;   // 33 MHz / 115200
  localparam integer TX_MAX      = 256;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic uart_rx_i = 1'b1;
  logic uart_tx_o;

  // Loader media word port.
  logic                    loader_rd_req;
  logic [20:0]             loader_rd_addr;
  logic                    loader_rd_ready;
  logic [47:0]             loader_rd_rdata;
  logic                    loader_rd_error;
  logic                    loader_wr_req;
  logic [20:0]             loader_wr_addr;
  logic [47:0]             loader_wr_wdata;
  logic                    loader_wr_ready;
  logic                    loader_wr_error;

  logic sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o;

  logic       menu_done;
  logic       menu_error;
  logic       menu_ready;
  logic [7:0] menu_job_count;
  logic [7:0] menu_selected;
  logic [2:0] menu_state;
  logic [1:0] sd_owner;
  logic       media_init_done;
  logic       media_init_error;
  logic [3:0] loader_state;
  logic       busy;

  // SoC interface.
  logic        soc_rst;
  logic        media_rd_req;
  logic [20:0] media_rd_addr;
  logic        media_rd_ready;
  logic [47:0] media_rd_rdata;
  logic        media_rd_error;
  logic        media_wr_req;
  logic [20:0] media_wr_addr;
  logic [47:0] media_wr_wdata;
  logic        media_wr_ready;
  logic        media_wr_error;

  logic        sram_req;
  logic        sram_write;
  logic [14:0] sram_addr;
  logic [47:0] sram_wdata;
  logic [5:0]  sram_be;
  logic        sram_ready;
  logic [47:0] sram_rdata;
  logic        sram_error;

  logic        boot_done;
  logic        boot_error;
  logic        boot_copy_busy;
  logic        boot_copy_done;
  logic [14:0] boot_reset_k;
  logic        boot_reset_h;
  logic        boot_overlay_en;
  logic        service_boot_mode;

  logic        volume_query_req;
  logic [1:0]  volume_query_index;
  logic        volume_query_ack;
  logic [47:0] volume_query_id;
  logic        volume_query_present;
  logic        volume_query_writable;
  logic [1:0]  volume_attach_index;
  logic [5:0]  volume_attach_unit;
  logic        volume_attach_writable;

  logic        file_req;
  logic [1:0]  file_op;
  logic [47:0] file_disc;
  logic [47:0] file_name;
  logic [5:0]  file_unit;
  logic [28:0] file_index;
  logic [13:0] file_zones;
  logic        file_write;
  logic        file_ack;
  logic [28:0] file_offset;
  logic [5:0]  file_error;
  logic [1:0]  file_slot;
  logic        file_slot_valid;
  logic [8:0]  file_slot_zones;
  logic        release_pulse;
  logic [47:0] release_mask;
  logic        attach_pulse;
  logic [47:0] attach_mask;

  logic [7:0]  char_o;
  logic        char_we_o;

  logic        commit_o;
  logic        halt_o;
  logic        trap_o;
  logic        unsupported_o;
  logic        valid_o;
  logic        hold_o;
  logic [63:0] retired_o;
  logic [6:0]  opcode_o;
  logic [1:0]  stage_o;
  logic [47:0] a_o;
  logic [47:0] y_o;
  logic [5:0]  r_o;
  logic [14:0] k_o;
  logic        h_o;
  logic [14:0] c_o;
  logic        c_active_o;
  logic [14:0] ea_o;
  logic [14:0] effective_addr_o;
  logic [224:0] m_flat_o;

  integer cycles = 0;
  integer errors = 0;
  integer debug_en = 0;

  always #5 clk = ~clk;
  always @(posedge clk) if (!rst) cycles = cycles + 1;

  // ---------------------------------------------------------------------
  // DUT: the same board wrapper the Tang top uses with SD_MENU=1.
  // ---------------------------------------------------------------------
  besm6_tang_sd_menu #(
    .CLK_HZ(33_000_000),
    .UART_BAUD(115200),
    .BASE_SECTOR(BASE_SECTOR),
    .MEDIA_ADDR_W(21),
    .DEST_WORD_BASE(DEST_WORD)
  ) dut (
    .clk(clk),
    .rst(rst),
    .uart_rx_i(uart_rx_i),
    .uart_tx_o(uart_tx_o),
    .ext_menu_up_i(1'b0),
    .ext_menu_down_i(1'b0),
    .ext_menu_page_up_i(1'b0),
    .ext_menu_page_down_i(1'b0),
    .ext_menu_home_i(1'b0),
    .ext_menu_end_i(1'b0),
    .ext_menu_enter_i(1'b0),
    .ext_menu_rescan_i(1'b0),
    .ext_menu_cancel_i(1'b0),
    .media_rd_req_i(loader_rd_req),
    .media_rd_addr_i(loader_rd_addr),
    .media_rd_ready_o(loader_rd_ready),
    .media_rd_rdata_o(loader_rd_rdata),
    .media_rd_error_o(loader_rd_error),
    .media_wr_req_i(loader_wr_req),
    .media_wr_addr_i(loader_wr_addr),
    .media_wr_wdata_i(loader_wr_wdata),
    .media_wr_ready_o(loader_wr_ready),
    .media_wr_error_o(loader_wr_error),
    .media_flush_i(1'b0),
    .media_flush_done_o(),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),
    .menu_done_o(menu_done),
    .menu_error_o(menu_error),
    .menu_ready_o(menu_ready),
    .menu_job_count_o(menu_job_count),
    .menu_selected_o(menu_selected),
    .menu_page_o(),
    .menu_state_o(menu_state),
    .menu_visible_names_o(),
    .sd_owner_o(sd_owner),
    .media_init_done_o(media_init_done),
    .media_init_error_o(media_init_error),
    .loader_state_o(loader_state),
    .busy_o(busy)
  );

  assign soc_rst = rst | ~menu_done;

  // ---------------------------------------------------------------------
  // Media router.  Drum 1 (the menu-loaded job) is served by the loader's
  // post-handover media store; every other address (including the MONSYS
  // disk and the physIo clone) is served by the testbench media model.
  // ---------------------------------------------------------------------
  wire drum1_rd = (media_rd_addr >= DEST_WORD) &&
                  (media_rd_addr < DRUM1_LIMIT);
  wire drum1_wr = (media_wr_addr >= DEST_WORD) &&
                  (media_wr_addr < DRUM1_LIMIT);

  assign loader_rd_req   = media_rd_req & drum1_rd;
  assign loader_rd_addr  = media_rd_addr;
  assign loader_wr_req   = media_wr_req & drum1_wr;
  assign loader_wr_addr  = media_wr_addr;
  assign loader_wr_wdata = media_wr_wdata;

  logic        memsim_rd_req;
  logic [20:0] memsim_rd_addr;
  logic        memsim_rd_ready;
  logic [47:0] memsim_rd_rdata;
  logic        memsim_rd_error;
  logic        memsim_wr_req;
  logic [20:0] memsim_wr_addr;
  logic [47:0] memsim_wr_wdata;
  logic        memsim_wr_ready;
  logic        memsim_wr_error;

  assign memsim_rd_req   = media_rd_req & ~drum1_rd;
  assign memsim_rd_addr  = media_rd_addr;
  assign memsim_wr_req   = media_wr_req & ~drum1_wr;
  assign memsim_wr_addr  = media_wr_addr;
  assign memsim_wr_wdata = media_wr_wdata;

  assign media_rd_ready = drum1_rd ? loader_rd_ready : memsim_rd_ready;
  assign media_rd_rdata = drum1_rd ? loader_rd_rdata : memsim_rd_rdata;
  assign media_rd_error = drum1_rd ? loader_rd_error : memsim_rd_error;
  assign media_wr_ready = drum1_wr ? loader_wr_ready : memsim_wr_ready;
  assign media_wr_error = drum1_wr ? loader_wr_error : memsim_wr_error;

  // Optional media transaction log (diagnostic only).
  always @(posedge clk) begin
    if (!soc_rst && $test$plusargs("MEDIA_DIAG")) begin
      if (media_rd_req && media_rd_ready)
        $display("MEDIA_RD addr=%h data=%012h drum1=%b err=%b",
                 media_rd_addr, media_rd_rdata, drum1_rd, media_rd_error);
      if (media_wr_req && media_wr_ready)
        $display("MEDIA_WR addr=%h data=%012h drum1=%b err=%b",
                 media_wr_addr, media_wr_wdata, drum1_wr, media_wr_error);
    end
  end

  // ---------------------------------------------------------------------
  // Behavioural SPI-mode SD card (read/write), same contract as the loader
  // and Tang-menu benches.  This is a card model, not a real-card claim.
  // ---------------------------------------------------------------------
  logic [4095:0] card [0:MAX_SECTORS-1];

  logic [7:0] rx_shift;
  logic [7:0] rx_byte;
  logic [7:0] tx_shift;
  logic [3:0] bitcnt;
  logic [2:0] byte_idx;
  logic [5:0] cmd_q;
  logic [31:0] arg_q;
  logic        app_q;
  logic        init_q;
  logic [7:0]  resp [0:5];
  integer      resp_len;
  integer      resp_idx;
  integer      data_idx;
  integer      cmd0_count = 0;

  logic        cmd17_q;
  logic        cmd24_q;
  logic [31:0] sector_q;
  logic [31:0] write_sector_q;
  logic [4095:0] wr_beat_q;

  integer write_idx;
  integer crc_cnt;
  integer busy_cnt;
  logic   commit_q;

  localparam integer OUT_IDLE        = 0;
  localparam integer OUT_RESP        = 1;
  localparam integer OUT_DATA        = 2;
  localparam integer OUT_WRITE_TOKEN = 3;
  localparam integer OUT_WRITE_DATA  = 4;
  localparam integer OUT_WRITE_CRC   = 5;
  localparam integer OUT_WRITE_RESP  = 6;
  localparam integer OUT_WRITE_BUSY  = 7;
  integer out_kind;

  assign sd_miso_i = sd_cs_n_o ? 1'b1 : tx_shift[7];
  assign rx_byte = {rx_shift[6:0], sd_mosi_o};

  function automatic logic [7:0] card_byte(input logic [31:0] sector,
                                           input integer index);
    card_byte = card[sector][index*8 +: 8];
  endfunction

  always_ff @(posedge sd_sclk_o or posedge rst) begin
    if (rst) begin
      rx_shift      <= 8'd0;
      tx_shift      <= 8'hFF;
      bitcnt        <= 4'd0;
      byte_idx      <= 3'd0;
      cmd_q         <= 6'd0;
      arg_q         <= 32'd0;
      app_q         <= 1'b0;
      init_q        <= 1'b0;
      resp_len      <= 0;
      resp_idx      <= 0;
      data_idx      <= 0;
      cmd17_q       <= 1'b0;
      cmd24_q       <= 1'b0;
      sector_q      <= 32'd0;
      write_sector_q<= 32'd0;
      wr_beat_q     <= 4096'd0;
      write_idx     <= 0;
      crc_cnt       <= 0;
      busy_cnt      <= 0;
      commit_q      <= 1'b0;
      out_kind      <= OUT_IDLE;
    end else if (sd_cs_n_o) begin
      bitcnt   <= 4'd0;
      byte_idx <= 3'd0;
      tx_shift <= 8'hFF;
      out_kind <= OUT_IDLE;
      resp_idx <= 0;
      data_idx <= 0;
      cmd17_q  <= 1'b0;
      cmd24_q  <= 1'b0;
      app_q    <= 1'b0;
      write_idx<= 0;
      crc_cnt  <= 0;
      commit_q <= 1'b0;
    end else begin
      rx_shift <= {rx_shift[6:0], sd_mosi_o};
      if (bitcnt == 4'd7) begin
        bitcnt <= 4'd0;

        if (out_kind == OUT_WRITE_TOKEN) begin
          if (rx_byte == 8'hFE) begin
            out_kind  <= OUT_WRITE_DATA;
            write_idx <= 0;
          end
        end else if (out_kind == OUT_WRITE_DATA) begin
          wr_beat_q[write_idx*8 +: 8] <= rx_byte;
          if (write_idx == 511) begin
            write_idx <= 0;
            out_kind  <= OUT_WRITE_CRC;
            crc_cnt   <= 0;
            commit_q  <= 1'b1;
          end else begin
            write_idx <= write_idx + 1;
          end
        end else if (out_kind == OUT_WRITE_CRC) begin
          if (commit_q) begin
            card[write_sector_q] <= wr_beat_q;
            commit_q <= 1'b0;
            crc_cnt  <= 1;
          end else if (crc_cnt == 1) begin
            crc_cnt  <= 0;
            out_kind <= OUT_WRITE_RESP;
          end else begin
            crc_cnt <= crc_cnt + 1;
          end
        end else begin
          if (byte_idx == 3'd0) begin
            if (rx_byte[7:6] == 2'b01) begin
              cmd_q    <= rx_byte[5:0];
              arg_q    <= 32'd0;
              byte_idx <= 3'd1;
            end
          end else if (byte_idx < 3'd5) begin
            arg_q    <= {arg_q[23:0], rx_byte};
            byte_idx <= byte_idx + 3'd1;
          end else begin
            byte_idx <= 3'd0;
            resp_idx <= 0;
            data_idx <= 0;
            cmd17_q  <= 1'b0;
            cmd24_q  <= 1'b0;
            if (cmd_q == 6'd0) begin
              resp[0] <= 8'h01; resp_len <= 1; init_q <= 1'b0;
              cmd0_count = cmd0_count + 1;
              out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd8) begin
              resp[0] <= 8'h01; resp[1] <= 8'h00; resp[2] <= 8'h00;
              resp[3] <= 8'h01; resp[4] <= 8'hAA; resp_len <= 5;
              out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd55) begin
              resp[0] <= init_q ? 8'h00 : 8'h01; resp_len <= 1;
              app_q <= 1'b1; out_kind <= OUT_RESP;
            end else if ((cmd_q == 6'd41) && app_q) begin
              resp[0] <= 8'h00; resp_len <= 1; init_q <= 1'b1;
              app_q <= 1'b0; out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd58) begin
              resp[0] <= 8'h00; resp[1] <= 8'h40; resp[2] <= 8'hFF;
              resp[3] <= 8'h80; resp[4] <= 8'h00; resp_len <= 5;
              out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd16) begin
              resp[0] <= 8'h00; resp_len <= 1; out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd17) begin
              resp[0] <= 8'h00; resp_len <= 1; sector_q <= arg_q;
              cmd17_q <= 1'b1; out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd24) begin
              resp[0] <= 8'h00; resp_len <= 1; write_sector_q <= arg_q;
              cmd24_q <= 1'b1; out_kind <= OUT_RESP;
            end else begin
              resp[0] <= 8'h04; resp_len <= 1; out_kind <= OUT_RESP;
            end
          end
        end
      end else begin
        bitcnt <= bitcnt + 4'd1;
      end
    end
  end

  always_ff @(negedge sd_sclk_o or posedge rst) begin
    if (rst) begin
      tx_shift <= 8'hFF;
      busy_cnt <= 0;
    end else if (!sd_cs_n_o && (bitcnt == 4'd0)) begin
      if (out_kind == OUT_RESP) begin
        tx_shift <= resp[resp_idx];
        if (resp_idx + 1 >= resp_len) begin
          resp_idx <= 0;
          out_kind <= cmd24_q ? OUT_WRITE_TOKEN :
                      cmd17_q ? OUT_DATA : OUT_IDLE;
        end else begin
          resp_idx <= resp_idx + 1;
        end
      end else if (out_kind == OUT_DATA) begin
        if (data_idx == 0) begin
          tx_shift <= 8'hFE;
          data_idx <= 1;
        end else if (data_idx <= 512) begin
          tx_shift <= card_byte(sector_q, data_idx - 1);
          data_idx <= data_idx + 1;
        end else if (data_idx <= 514) begin
          tx_shift <= 8'hFF;
          data_idx <= data_idx + 1;
        end else begin
          tx_shift <= 8'hFF;
          out_kind <= OUT_IDLE;
        end
      end else if (out_kind == OUT_WRITE_RESP) begin
        tx_shift <= 8'h05;
        out_kind <= OUT_WRITE_BUSY;
        busy_cnt <= 0;
      end else if (out_kind == OUT_WRITE_BUSY) begin
        if (busy_cnt < 3) begin
          tx_shift <= 8'h00;
          busy_cnt <= busy_cnt + 1;
        end else begin
          tx_shift <= 8'hFF;
          out_kind <= OUT_IDLE;
        end
      end else begin
        tx_shift <= 8'hFF;
      end
    end else if (!sd_cs_n_o) begin
      tx_shift <= {tx_shift[6:0], 1'b1};
    end
  end

  // ---------------------------------------------------------------------
  // Menu UART TX decoder.
  // ---------------------------------------------------------------------
  logic [7:0] tx_bytes [0:TX_MAX-1];
  integer     tx_len = 0;
  integer     tx_fd = 0;
  string      transcript_path;

  initial begin : uart_monitor
    integer j;
    logic [7:0] b;
    if ($value$plusargs("TRANSCRIPT=%s", transcript_path))
      tx_fd = $fopen(transcript_path, "wb");
    forever begin
      @(negedge uart_tx_o);
      if (!rst) begin
        repeat (BIT_CYCLES + BIT_CYCLES/2) @(posedge clk);
        b = 8'd0;
        for (j = 0; j < 8; j = j + 1) begin
          b[j] = uart_tx_o;
          repeat (BIT_CYCLES) @(posedge clk);
        end
        if (tx_len < TX_MAX) tx_bytes[tx_len] = b;
        tx_len = tx_len + 1;
        if (tx_fd != 0) $fwrite(tx_fd, "%c", b);
      end
    end
  end

  // ---------------------------------------------------------------------
  // SoC: MONSYS cold boot + hosted job execution.
  // ---------------------------------------------------------------------
  besm6_soc_monsys_top u_soc (
    .clk(clk),
    .rst(soc_rst),
    .clear_i(1'b0),
    .privileged_i(1'b0),
    .profile_hosted_i(1'b1),
    .native_hw_service_mask_i(80'd0),
    .boot_enable_i(1'b1),
    .boot_done_o(boot_done),
    .boot_error_o(boot_error),
    .boot_copy_busy_o(boot_copy_busy),
    .boot_copy_done_o(boot_copy_done),
    .boot_reset_k_o(boot_reset_k),
    .boot_reset_h_o(boot_reset_h),
    .boot_overlay_en_o(boot_overlay_en),
    .service_boot_mode_o(service_boot_mode),
    .sram_req_o(sram_req),
    .sram_write_o(sram_write),
    .sram_addr_o(sram_addr),
    .sram_wdata_o(sram_wdata),
    .sram_be_o(sram_be),
    .sram_ready_i(sram_ready),
    .sram_rdata_i(sram_rdata),
    .sram_error_i(sram_error),
    .media_mem_rd_req_o(media_rd_req),
    .media_mem_rd_addr_o(media_rd_addr),
    .media_mem_rd_ready_i(media_rd_ready),
    .media_mem_rd_rdata_i(media_rd_rdata),
    .media_mem_rd_error_i(media_rd_error),
    .media_mem_wr_req_o(media_wr_req),
    .media_mem_wr_addr_o(media_wr_addr),
    .media_mem_wr_wdata_o(media_wr_wdata),
    .media_mem_wr_ready_i(media_wr_ready),
    .media_mem_wr_error_i(media_wr_error),
    .volume_query_req_o(volume_query_req),
    .volume_query_index_o(volume_query_index),
    .volume_query_ack_i(volume_query_ack),
    .volume_query_id_i(volume_query_id),
    .volume_query_present_i(volume_query_present),
    .volume_query_writable_i(volume_query_writable),
    .volume_attach_index_o(volume_attach_index),
    .volume_attach_unit_o(volume_attach_unit),
    .volume_attach_writable_o(volume_attach_writable),
    .file_req_o(file_req),
    .file_op_o(file_op),
    .file_disc_o(file_disc),
    .file_name_o(file_name),
    .file_unit_o(file_unit),
    .file_index_o(file_index),
    .file_zones_o(file_zones),
    .file_write_o(file_write),
    .file_ack_i(file_ack),
    .file_offset_i(file_offset),
    .file_error_i(file_error),
    .file_slot_i(file_slot),
    .file_slot_valid_i(file_slot_valid),
    .file_slot_zones_i(file_slot_zones),
    .release_pulse_o(release_pulse),
    .release_mask_o(release_mask),
    .attach_pulse_o(attach_pulse),
    .attach_mask_o(attach_mask),
    .char_o(char_o),
    .char_we_o(char_we_o),
    .commit_o(commit_o),
    .halt_o(halt_o),
    .trap_o(trap_o),
    .unsupported_o(unsupported_o),
    .valid_o(valid_o),
    .hold_o(hold_o),
    .retired_o(retired_o),
    .opcode_o(opcode_o),
    .stage_o(stage_o),
    .a_o(a_o),
    .y_o(y_o),
    .r_o(r_o),
    .k_o(k_o),
    .h_o(h_o),
    .c_o(c_o),
    .c_active_o(c_active_o),
    .ea_o(ea_o),
    .effective_addr_o(effective_addr_o),
    .m_flat_o(m_flat_o)
  );

  // One-cycle synchronous 32K x 48 SRAM, zeroed at time zero.  The internal
  // ROM copy, not this initialiser, creates the bootstrap words.
  logic [47:0] mem [0:32767];
  logic        sram_ready_q;
  integer      init_i;

  always_ff @(posedge clk or posedge soc_rst) begin
    if (soc_rst)
      sram_ready_q <= 1'b0;
    else
      sram_ready_q <= sram_req;
  end

  assign sram_ready = sram_ready_q;
  assign sram_rdata = mem[sram_addr];
  assign sram_error = 1'b0;

  always_ff @(posedge clk) begin
    if (!soc_rst && sram_req && sram_write && sram_ready)
      mem[sram_addr] <= sram_wdata;
  end

  // External media model for the MONSYS disk and every non-drum-1 address.
  besm6_media_mem_sim u_media_mem (
    .clk(clk),
    .rst(rst),
    .rd_req_i(memsim_rd_req),
    .rd_addr_i(memsim_rd_addr),
    .rd_ready_o(memsim_rd_ready),
    .rd_rdata_o(memsim_rd_rdata),
    .rd_error_o(memsim_rd_error),
    .wr_req_i(memsim_wr_req),
    .wr_addr_i(memsim_wr_addr),
    .wr_wdata_i(memsim_wr_wdata),
    .wr_ready_o(memsim_wr_ready),
    .wr_error_o(memsim_wr_error),
    .media_we_i(1'b0),
    .media_sel_i(2'd0),
    .media_drum_unit_i(6'd0),
    .media_addr_i(19'd0),
    .media_wdata_i(48'd0),
    .media_rdata_o(),
    .volume_query_req_i(volume_query_req),
    .volume_query_index_i(volume_query_index),
    .volume_query_ack_o(volume_query_ack),
    .volume_query_id_o(volume_query_id),
    .volume_query_present_o(volume_query_present),
    .volume_query_writable_o(volume_query_writable),
    .file_req_i(file_req),
    .file_op_i(file_op),
    .file_disc_i(file_disc),
    .file_name_i(file_name),
    .file_unit_i(file_unit),
    .file_index_i(file_index),
    .file_zones_i(file_zones),
    .file_write_i(file_write),
    .file_ack_o(file_ack),
    .file_offset_o(file_offset),
    .file_error_o(file_error),
    .file_slot_o(file_slot),
    .file_slot_valid_o(file_slot_valid),
    .file_slot_zones_o(file_slot_zones),
    .release_pulse_i(release_pulse),
    .release_mask_i(release_mask),
    .attach_pulse_i(attach_pulse),
    .attach_mask_i(attach_mask)
  );

  // ---------------------------------------------------------------------
  // *64 character capture and first-blocker latch.  The SoC trap/unsupported
  // outputs are pulses, so a raw level test at the end of the run would hide
  // the actual blocker and report CYCLE_LIMIT.
  // ---------------------------------------------------------------------
  localparam integer OUT_MAX = 8192;
  logic [7:0] out_chars [0:OUT_MAX-1];
  integer     out_len = 0;
  integer     char_fd = 0;
  string      char_path;
  string      dump_path;

  logic        halt_l = 1'b0;
  logic        trap_l = 1'b0;
  logic        unsup_l = 1'b0;
  integer      blk_ret = 0;
  logic [14:0] blk_k = 15'd0;
  logic        blk_h = 1'b0;
  logic [6:0]  blk_op = 7'd0;

  // ---------------------------------------------------------------------
  // Optional full retire trace, same format as tb_besm6_soc_monsys.sv.
  // This is diagnostic only; it is not enabled in the acceptance run.
  // ---------------------------------------------------------------------
  integer trace_from = 0;
  integer trace_to = 0;
  integer commit_count = 0;
  integer trace_ret;
  logic [14:0] trace_pc;
  logic trace_h;
  logic [23:0] trace_word;
  logic [14:0] cur_k;
  logic        cur_h;
  logic [14:0] m1_now;
  logic [14:0] m15_now;

  assign m1_now  = m_flat_o[0  +: 15];
  assign m15_now = m_flat_o[210 +: 15];
  assign cur_k = h_o ? k_o : (k_o - 15'd1);
  assign cur_h = ~h_o;

  initial begin
    if (!$value$plusargs("TRACE_FROM=%d", trace_from)) trace_from = 0;
    if (!$value$plusargs("TRACE_TO=%d", trace_to)) trace_to = 0;
  end

  always @(posedge clk) begin
    if (!soc_rst && commit_o) begin
      commit_count = commit_count + 1;
      if ($test$plusargs("MONSYS_TRACE_ALL")) begin
        trace_ret = commit_count;
        trace_pc = cur_k;
        trace_h = cur_h;
        trace_word = u_soc.u_soc.g_golden_cpu.u_cpu.u_core.w_q;
        if ((trace_ret >= trace_from) &&
            ((trace_to == 0) || (trace_ret <= trace_to))) begin
          #1;
          $display("TRACE ret=%0d PC=%0o H=%0d W=%h K=%0o HH=%0d A=%h Y=%h R=%h C=%0o AC=%0d MFLAT=%h",
                   trace_ret, trace_pc, trace_h, trace_word, k_o, h_o,
                   a_o, y_o, r_o, c_o, c_active_o, m_flat_o);
        end
      end
    end
  end

  always_ff @(posedge clk) begin
    if (!soc_rst) begin
      if (char_we_o) begin
        if (out_len < OUT_MAX) out_chars[out_len] <= char_o;
        out_len <= out_len + 1;
      end
      if (!halt_l && halt_o) begin
        halt_l  <= 1'b1;
        blk_ret <= retired_o;
        blk_k   <= k_o;
        blk_h   <= h_o;
        blk_op  <= opcode_o;
        $display("MENU_JOB_BLOCK reason=HALT ret=%0d K=%0o H=%0d op=%0d",
                 retired_o, k_o, h_o, opcode_o);
      end
      if (!trap_l && trap_o) begin
        trap_l  <= 1'b1;
        blk_ret <= retired_o;
        blk_k   <= k_o;
        blk_h   <= h_o;
        blk_op  <= opcode_o;
        $display("MENU_JOB_BLOCK reason=TRAP ret=%0d K=%0o H=%0d op=%0d",
                 retired_o, k_o, h_o, opcode_o);
      end
      if (!unsup_l && unsupported_o) begin
        unsup_l <= 1'b1;
        blk_ret <= retired_o;
        blk_k   <= k_o;
        blk_h   <= h_o;
        blk_op  <= opcode_o;
        $display("MENU_JOB_BLOCK reason=UNSUPPORTED ret=%0d K=%0o H=%0d op=%0d",
                 retired_o, k_o, h_o, opcode_o);
      end
    end
  end

  // ---------------------------------------------------------------------
  // Test helpers.
  // ---------------------------------------------------------------------
  logic [47:0] exp_words [0:MAX_WORDS-1];
  integer words;
  integer image_sectors;
  string  image_path;
  string  expect_path;
  string  disk_path;
  integer max_cycles;
  integer i;
  integer guard;
  logic [47:0] got;

  task automatic uart_send(input logic [7:0] b);
    integer k;
    begin
      uart_rx_i = 1'b0;
      repeat (BIT_CYCLES) @(posedge clk);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx_i = b[k];
        repeat (BIT_CYCLES) @(posedge clk);
      end
      uart_rx_i = 1'b1;
      repeat (BIT_CYCLES) @(posedge clk);
    end
  endtask

  function automatic logic [47:0] card_word(input integer byte_off);
    integer abs_byte;
    integer sector;
    integer off;
    integer k;
    logic [47:0] w;
    begin
      w = 48'd0;
      for (k = 0; k < 6; k = k + 1) begin
        abs_byte = byte_off + k;
        sector   = BASE_SECTOR + (abs_byte / 512);
        off      = abs_byte % 512;
        w[k*8 +: 8] = card[sector][off*8 +: 8];
      end
      card_word = w;
    end
  endfunction

  task automatic fail(input string why);
    begin
      errors = errors + 1;
      $display("MENU_JOB_ERROR %s", why);
    end
  endtask

  task automatic check(input logic cond, input string why);
    begin
      if (!cond) fail(why);
    end
  endtask

  initial begin
    if (!$value$plusargs("IMAGE=%s", image_path)) begin
      $display("TB_BESM6_MENU_JOB_RUN FAIL missing +IMAGE");
      $finish;
    end
    if (!$value$plusargs("SECTORS=%d", image_sectors)) image_sectors = 1024;
    if (!$value$plusargs("WORDS=%d", words)) words = 0;
    if (!$value$plusargs("DISK=%s", disk_path)) disk_path = "";
    if (!$value$plusargs("MAXC=%d", max_cycles)) max_cycles = 40000000;
    if (!$value$plusargs("CHAROUT=%s", char_path)) char_path = "";
    if (!$value$plusargs("DUMPMEM=%s", dump_path)) dump_path = "";
    debug_en = $test$plusargs("DEBUG") ? 1 : 0;

    $display("MENU_JOB_START sectors=%0d words=%0d maxc=%0d",
             image_sectors, words, max_cycles);
    $fflush();

    for (i = 0; i < MAX_SECTORS; i = i + 1) card[i] = 4096'd0;
    for (i = 0; i < MAX_WORDS; i = i + 1) exp_words[i] = 48'd0;
    $readmemh(image_path, card, 0, image_sectors - 1);
    if (words > 0) begin
      if (!$value$plusargs("EXPECT=%s", expect_path)) begin
        $display("TB_BESM6_MENU_JOB_RUN FAIL missing +EXPECT");
        $finish;
      end
      $readmemh(expect_path, exp_words, 0, words - 1);
    end
    for (i = 0; i < 32768; i = i + 1) mem[i] = 48'd0;

    repeat (5) @(posedge clk);
    rst = 1'b0;

    // 1. Boot + FAT scan.
    guard = 0;
    while (!menu_ready && !menu_error && (guard < 8_000_000)) begin
      @(posedge clk);
      guard = guard + 1;
    end
    check(menu_ready, "menu never became ready");
    check(!menu_error, "menu reported an error during scan");
    check(menu_job_count == 8'd1, "expected exactly one .JOB entry");
    $display("MENU_JOB_SCAN jobs=%0d state=%0d owner=%0d cycles=%0d",
             menu_job_count, menu_state, sd_owner, cycles);
    $fflush();

    // 2. Select the first (only) job and run it.
    uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h50);  // F1
    guard = 0;
    while ((menu_selected != 8'd0) && (guard < 200000)) begin
      @(posedge clk);
      guard = guard + 1;
    end
    uart_send(8'h0D);  // Enter

    guard = 0;
    while (!menu_done && !menu_error && (guard < 16_000_000)) begin
      @(posedge clk);
      guard = guard + 1;
    end
    check(menu_done, "load never reached menu_done");
    check(!menu_error, "load reported a menu error");
    repeat (4) @(posedge clk);
    check(sd_owner == 2'd2, "media store does not own the SD bus");
    check(!media_init_error, "media store re-init failed");
    check(media_init_done, "media store not initialised after handover");
    $display("MENU_JOB_DONE state=%0d owner=%0d selected=%0d cmd0=%0d cycles=%0d",
             menu_state, sd_owner, menu_selected, cmd0_count, cycles);

    // 3. The selected words must be on the card at drum 1.
    for (i = 0; i < words; i = i + 1) begin
      got = card_word((DEST_WORD * 6) + i * 6);
      if (got !== exp_words[i]) begin
        errors = errors + 1;
        $display("MENU_JOB_ERROR card word %0d got=%012x want=%012x",
                 i, got, exp_words[i]);
      end
    end
    $display("MENU_JOB_CARD words=%0d sector=%0d",
             words, BASE_SECTOR + (DEST_WORD * 6) / 512);

    // 4. Run the machine.  soc_rst is released by menu_done.
    guard = 0;
    while (!halt_l && !trap_l && !unsup_l && (guard < max_cycles)) begin
      @(posedge clk);
      guard = guard + 1;
      if (debug_en && (guard % 1000000 == 0))
        $display("MENU_JOB_PROGRESS cycles=%0d retired=%0d K=%0o H=%0d",
                 guard, retired_o, k_o, h_o);
    end
    repeat (64) @(posedge clk);  // let the deferred print buffer flush

    if (char_fd != 0) $fclose(char_fd);
    if (char_path != "" && out_len > 0) begin
      char_fd = $fopen(char_path, "wb");
      for (i = 0; i < out_len && i < OUT_MAX; i = i + 1)
        $fwrite(char_fd, "%c", out_chars[i]);
      $fclose(char_fd);
    end
    if (dump_path != "") $writememh(dump_path, mem, 0, 32767);

    $display("MENU_JOB_CHARS n=%0d", out_len);
    $display("MENU_JOB_REG K=%0o H=%0d A=%012h Y=%012h R=%0o C=%0o MFLAT=%045h",
             k_o, h_o, a_o, y_o, r_o, c_o, m_flat_o);
    if (halt_l)
      $display("MENU_JOB_STOP reason=HALT ret=%0d cycles=%0d K=%0o H=%0d op=%0d",
               blk_ret, guard, blk_k, blk_h, blk_op);
    else if (trap_l)
      $display("MENU_JOB_STOP reason=TRAP ret=%0d cycles=%0d K=%0o H=%0d op=%0d",
               blk_ret, guard, blk_k, blk_h, blk_op);
    else if (unsup_l)
      $display("MENU_JOB_STOP reason=UNSUPPORTED ret=%0d cycles=%0d K=%0o H=%0d op=%0d",
               blk_ret, guard, blk_k, blk_h, blk_op);
    else
      $display("MENU_JOB_STOP reason=CYCLE_LIMIT ret=%0d cycles=%0d K=%0o H=%0d op=%0d",
               retired_o, guard, k_o, h_o, opcode_o);

    $write("MENU_JOB_TX_BYTES=%0d hex=", tx_len);
    for (i = 0; i < tx_len && i < TX_MAX; i = i + 1)
      $write("%02x", tx_bytes[i]);
    $write("\n");

    check(halt_l, "SoC did not reach STOP");
    check(!trap_l, "SoC trapped");
    check(!unsup_l, "SoC hit an unsupported opcode");
    check(out_len > 0, "SoC produced no *64 output");

    if (errors == 0)
      $display("TB_BESM6_MENU_JOB_RUN PASS cycles=%0d retired=%0d chars=%0d",
               cycles, blk_ret, out_len);
    else
      $display("TB_BESM6_MENU_JOB_RUN FAIL errors=%0d cycles=%0d retired=%0d",
               errors, cycles, retired_o);
    $finish;
  end

  // Backstop independent of the test sequence.
  initial begin
    #5_000_000_000;
    $display("TB_BESM6_MENU_JOB_RUN FAIL backstop-timeout state=%0d loader=%0d retired=%0d",
             menu_state, loader_state, retired_o);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MENU_JOB_RUN_SV
