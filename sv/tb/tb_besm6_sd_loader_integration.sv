// tb_besm6_sd_loader_integration -- FAT menu -> job drum -> media readback.
//
// The card image is a compact MBR/FAT16 image produced by
// tools/dub_loader_image.py.  The drum-1 media page is zeroed before the run, so
// a successful readback proves that the loader wrote it through
// besm6_media_sd_store rather than inheriting it from the host image.
//
// Sequence:
//   1. boot; media-store init, loader init, FAT scan;
//   2. send F1 + Enter over the UART line;
//   3. wait for the loader/handover done;
//   4. compare the card's drum-1 page with the expected little-endian words;
//   5. read the same words back through the media word port (forces SD loads);
//   6. check the media store was re-initialised on handover;
//   7. write a new media word, flush, and read it back to prove ownership.
//
// The behavioural card is SPI mode 0 and implements CMD0/8/55/41/58/16/17/24.
`ifndef TB_BESM6_SD_LOADER_INTEGRATION_SV
`define TB_BESM6_SD_LOADER_INTEGRATION_SV

module tb_besm6_sd_loader_integration;
  // Must match the image built by the Python test.
  localparam int BASE_SECTOR = 256;
  localparam logic [20:0] DEST_WORD = 21'h008000;
  localparam integer MAX_SECTORS = 2048;
  localparam integer MAX_WORDS   = 1024;
  localparam integer BIT_CYCLES  = 286;   // 33 MHz / 115200

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic uart_rx_i = 1'b1;
  logic uart_tx_o;

  logic                    media_rd_req;
  logic [20:0]             media_rd_addr;
  logic                    media_rd_ready;
  logic [47:0]             media_rd_rdata;
  logic                    media_rd_error;
  logic                    media_wr_req;
  logic [20:0]             media_wr_addr;
  logic [47:0]             media_wr_wdata;
  logic                    media_wr_ready;
  logic                    media_wr_error;
  logic                    media_flush;
  logic                    media_flush_done;

  logic sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o;

  logic [2:0] menu_state;
  logic [7:0] menu_job_count;
  logic [7:0] menu_selected;
  logic       menu_ready;
  logic       menu_done;
  logic       menu_error;
  logic [1:0] sd_owner;
  logic       media_init_done;
  logic       media_init_error;
  logic [3:0] loader_state;

  integer cycles = 0;
  integer errors = 0;
  integer cmd0_count = 0;
  integer debug_en = 0;

  function automatic logic [7:0] byte_at(input logic [4095:0] v, input integer i);
    byte_at = v[i*8 +: 8];
  endfunction

  always @(posedge clk) begin
    if (!rst && debug_en && dut.loader_rd_ready) begin
      $display("LOADER_RD lba=%0d b0=%02x b1=%02x b2=%02x b510=%02x b511=%02x err=%b",
               dut.loader_rd_lba, byte_at(dut.loader_rd_data, 0),
               byte_at(dut.loader_rd_data, 1), byte_at(dut.loader_rd_data, 2),
               byte_at(dut.loader_rd_data, 510),
               byte_at(dut.loader_rd_data, 511), dut.loader_rd_error);
      $fflush();
    end
    if (!rst && debug_en && dut.u_dir.error_o)
      $display("LOADER_DIR_ERROR state=%0d", dut.u_dir.state);
    if (!rst && debug_en && dut.store_init_start)
      $display("DBG store_init_start state=%0d", loader_state);
    if (!rst && debug_en && dut.loader_start)
      $display("DBG loader_start state=%0d", loader_state);
  end

  always #5 clk = ~clk;
  always @(posedge clk) if (!rst) cycles = cycles + 1;

  // Progress / watchdog so a stalled integration run is diagnosable.
  always @(posedge clk) begin
    if (!rst && debug_en && (cycles % 200000 == 0) && (cycles != 0)) begin
      $display("SD_INT_PROGRESS cycles=%0d loader=%0d menu=%0d owner=%0d",
               cycles, loader_state, menu_state, sd_owner);
      $fflush();
    end
    if (!rst && (cycles > 12_000_000)) begin
      $display("SD_INT_TIMEOUT cycles=%0d loader=%0d menu=%0d owner=%0d",
               cycles, loader_state, menu_state, sd_owner);
      $finish;
    end
  end

  besm6_sd_loader_top #(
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
    .media_rd_req_i(media_rd_req),
    .media_rd_addr_i(media_rd_addr),
    .media_rd_ready_o(media_rd_ready),
    .media_rd_rdata_o(media_rd_rdata),
    .media_rd_error_o(media_rd_error),
    .media_wr_req_i(media_wr_req),
    .media_wr_addr_i(media_wr_addr),
    .media_wr_wdata_i(media_wr_wdata),
    .media_wr_ready_o(media_wr_ready),
    .media_wr_error_o(media_wr_error),
    .media_flush_i(media_flush),
    .media_flush_done_o(media_flush_done),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),
    .menu_state_o(menu_state),
    .menu_job_count_o(menu_job_count),
    .menu_selected_o(menu_selected),
    .menu_ready_o(menu_ready),
    .menu_done_o(menu_done),
    .menu_error_o(menu_error),
    .sd_owner_o(sd_owner),
    .media_init_done_o(media_init_done),
    .media_init_error_o(media_init_error),
    .loader_state_o(loader_state)
  );

  // ---------------------------------------------------------------------
  // Behavioural SPI card model (read/write).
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

        // Write data path (token, 512 bytes, two CRC bytes).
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
          // Command byte collection.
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

  // TX side: shift out on the falling edge (SPI mode 0).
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
  // Test helpers.
  // ---------------------------------------------------------------------
  logic [47:0] exp_words [0:MAX_WORDS-1];
  integer words;
  integer image_sectors;
  string  image_path;
  string  expect_path;

  task automatic uart_send(input logic [7:0] b);
    integer i;
    begin
      uart_rx_i = 1'b0;
      repeat (BIT_CYCLES) @(posedge clk);
      for (i = 0; i < 8; i = i + 1) begin
        uart_rx_i = b[i];
        repeat (BIT_CYCLES) @(posedge clk);
      end
      uart_rx_i = 1'b1;
      repeat (BIT_CYCLES) @(posedge clk);
    end
  endtask

  task automatic media_read(input logic [20:0] addr,
                            output logic [47:0] data,
                            output logic err);
    integer guard;
    logic   done;
    begin
      @(negedge clk);
      media_rd_addr = addr;
      media_rd_req  = 1'b1;
      guard = 0;
      done  = 1'b0;
      data  = 48'd0;
      err   = 1'b0;
      while (!done) begin
        @(negedge clk);
        if (media_rd_ready) begin
          data = media_rd_rdata;
          err  = media_rd_error;
          media_rd_req = 1'b0;
          done = 1'b1;
        end else if (guard > 2_000_000) begin
          err = 1'b1;
          media_rd_req = 1'b0;
          done = 1'b1;
        end
        guard = guard + 1;
      end
    end
  endtask

  task automatic media_write(input logic [20:0] addr,
                             input logic [47:0] data,
                             output logic err);
    integer guard;
    logic   done;
    begin
      @(negedge clk);
      media_wr_addr  = addr;
      media_wr_wdata = data;
      media_wr_req   = 1'b1;
      guard = 0;
      done  = 1'b0;
      err   = 1'b0;
      while (!done) begin
        @(negedge clk);
        if (media_wr_ready) begin
          err = media_wr_error;
          media_wr_req = 1'b0;
          done = 1'b1;
        end else if (guard > 2_000_000) begin
          err = 1'b1;
          media_wr_req = 1'b0;
          done = 1'b1;
        end
        guard = guard + 1;
      end
    end
  endtask

  task automatic media_flush_now(output logic err);
    integer guard;
    logic   done;
    begin
      @(negedge clk);
      media_flush = 1'b1;
      guard = 0;
      done  = 1'b0;
      err   = 1'b0;
      while (!done) begin
        @(negedge clk);
        if (media_flush_done) begin
          media_flush = 1'b0;
          done = 1'b1;
        end else if (guard > 2_000_000) begin
          err = 1'b1;
          media_flush = 1'b0;
          done = 1'b1;
        end
        guard = guard + 1;
      end
    end
  endtask

  function automatic logic [47:0] card_word(input integer byte_off);
    integer sector;
    integer off;
    integer k;
    logic [47:0] w;
    begin
      sector = BASE_SECTOR + (byte_off / 512);
      off    = byte_off % 512;
      w = 48'd0;
      for (k = 0; k < 6; k = k + 1)
        w[k*8 +: 8] = card[sector][(off + k)*8 +: 8];
      card_word = w;
    end
  endfunction

  integer i;
  integer guard;
  logic [47:0] got;
  logic err;
  logic [47:0] magic;
  integer media_byte_off;

  initial begin
    if (!$value$plusargs("IMAGE=%s", image_path)) begin
      $display("TB_SD_INT FAIL missing +IMAGE");
      $finish;
    end
    if (!$value$plusargs("SECTORS=%d", image_sectors)) image_sectors = 1024;
    if (!$value$plusargs("EXPECT=%s", expect_path)) begin
      $display("TB_SD_INT FAIL missing +EXPECT");
      $finish;
    end
    if (!$value$plusargs("WORDS=%d", words)) words = 0;
    debug_en = $test$plusargs("DEBUG") ? 1 : 0;

    $display("SD_INT_LOAD sectors=%0d words=%0d", image_sectors, words);
    $fflush();
    for (i = 0; i < MAX_SECTORS; i = i + 1) card[i] = 4096'd0;
    for (i = 0; i < MAX_WORDS; i = i + 1) exp_words[i] = 48'd0;
    $readmemh(image_path, card, 0, image_sectors - 1);
    $display("SD_INT_LOADED");
    $fflush();
    if (words > 0)
      $readmemh(expect_path, exp_words, 0, words - 1);

    media_rd_req = 0; media_rd_addr = 21'd0;
    media_wr_req = 0; media_wr_addr = 21'd0; media_wr_wdata = 48'd0;
    media_flush = 0;

    repeat (5) @(posedge clk);
    rst = 1'b0;

    // 1. Wait for the FAT scan to finish and the menu to accept keys.
    guard = 0;
    while (!menu_ready && !menu_error && (guard < 4_000_000)) begin
      @(posedge clk);
      guard = guard + 1;
    end
    if (!menu_ready) begin
      errors = errors + 1;
      $display("SD_INT_ERROR menu not ready state=%0d guard=%0d", menu_state, guard);
    end
    if (menu_job_count !== 8'd1) begin
      errors = errors + 1;
      $display("SD_INT_ERROR job_count=%0d want=1", menu_job_count);
    end

    // 2. F1 then Enter.
    uart_send(8'h1B);
    uart_send(8'h4F);
    uart_send(8'h50);
    uart_send(8'h0D);

    // 3. Wait for load + handover.
    guard = 0;
    while (!menu_done && !menu_error && (guard < 8_000_000)) begin
      @(posedge clk);
      guard = guard + 1;
    end
    if (!menu_done || menu_error) begin
      errors = errors + 1;
      $display("SD_INT_ERROR load done=%b error=%b state=%0d guard=%0d",
               menu_done, menu_error, menu_state, guard);
    end
    if (sd_owner !== 2'd2) begin
      errors = errors + 1;
      $display("SD_INT_ERROR owner=%0d after handover (want media=2)", sd_owner);
    end
    if (!media_init_done || media_init_error) begin
      errors = errors + 1;
      $display("SD_INT_ERROR media init done=%b error=%b",
               media_init_done, media_init_error);
    end
    if (cmd0_count < 3) begin
      errors = errors + 1;
      $display("SD_INT_ERROR re-init count=%0d want>=3", cmd0_count);
    end

    // 4. The card's drum-1 page must now hold the selected .JOB words.
    for (i = 0; i < words; i = i + 1) begin
      got = card_word((DEST_WORD * 6) + i * 6);
      if (got !== exp_words[i]) begin
        errors = errors + 1;
        if (errors < 12)
          $display("SD_INT_ERROR card word %0d got=%012x want=%012x",
                   i, got, exp_words[i]);
      end
    end
    $display("SD_INT_CARD words=%0d sector=%0d", words,
             BASE_SECTOR + (DEST_WORD * 6) / 512);

    // 5. Read the same words back through the media word port.  The cache was
    // invalidated by the handover flush and re-init, so these hit the card.
    for (i = 0; i < words; i = i + 1) begin
      media_read(DEST_WORD + i, got, err);
      if (err || (got !== exp_words[i])) begin
        errors = errors + 1;
        if (errors < 24)
          $display("SD_INT_ERROR readback %0d got=%012x want=%012x err=%b",
                   i, got, exp_words[i], err);
      end
    end
    $display("SD_INT_READBACK words=%0d", words);

    // 6. Post-handover write/flush/read proves the media store owns the bus.
    magic = 48'h0123456789AB;
    media_write(DEST_WORD + 21'd64, magic, err);
    if (err) begin
      errors = errors + 1;
      $display("SD_INT_ERROR post-handover write error");
    end
    media_flush_now(err);
    if (err) begin
      errors = errors + 1;
      $display("SD_INT_ERROR post-handover flush error");
    end
    media_byte_off = (DEST_WORD + 64) * 6;
    got = card_word(media_byte_off);
    if (got !== magic) begin
      errors = errors + 1;
      $display("SD_INT_ERROR external write card got=%012x want=%012x",
               got, magic);
    end
    media_read(DEST_WORD + 21'd64, got, err);
    if (err || (got !== magic)) begin
      errors = errors + 1;
      $display("SD_INT_ERROR external read got=%012x want=%012x err=%b",
               got, magic, err);
    end
    $display("SD_INT_OWNER owner=%0d cmd0=%0d cycles=%0d",
             sd_owner, cmd0_count, cycles);

    if (errors == 0)
      $display("TB_BESM6_SD_LOADER_INTEGRATION PASS cycles=%0d", cycles);
    else
      $display("TB_BESM6_SD_LOADER_INTEGRATION FAIL errors=%0d cycles=%0d",
               errors, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SD_LOADER_INTEGRATION_SV

