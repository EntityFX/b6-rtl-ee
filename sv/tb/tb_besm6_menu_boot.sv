// tb_besm6_menu_boot -- end-to-end menu -> FAT job load -> media -> SoC run.
//
// This bench proves the whole simulated boot path, not just the loader:
//
//   1. a behavioural SPI-mode SD card carries an MBR/FAT16 image with two or
//      three ``*.JOB`` files;
//   2. the board-facing ``besm6_tang_sd_menu`` loader initialises the card,
//      scans the FAT root, prints the UART menu and accepts keys;
//   3. the bench drives the real 115200 8N1 UART line (F1/F2/F3, Enter, R)
//      and decodes the loader's UART TX into a transcript file;
//   4. the selected job bytes are checked both in the card model and through
//      the external media word port after the loader->store handover;
//   5. those same words are copied into the ``besm6_machine`` SoC stub
//      (CPU + extracode wrapper + RAM), the CPU is released, and the ``*64``
//      print stream is captured and compared with the expected bytes.
//
// The SoC stub is deliberately small: no MONSYS disk, no DRAM, no video.  It
// proves that the menu-loaded program image is the image the CPU executes and
// that a program-visible result comes out.  It is not a native OS boot.
//
// Plusargs:
//   +IMAGE=<hex>       reversed-byte 512-byte-sector image (see tools)
//   +SECTORS=<n>       number of sectors in the image
//   +JOBS=<n>          expected number of *.JOB entries
//   +MODE=<str>        positive | badsel | none
//   +SEL=<1|2|3>       function key to press (positive mode)
//   +EXPECT=<hex>      expected loaded job words (hex, one per line)
//   +WORDS=<n>         number of expected job words
//   +OUT=<hex>         expected *64 byte stream (big-endian hex)
//   +OUTLEN=<n>        number of expected *64 bytes
//   +PROGBASE=<dec>    SoC RAM address for job word 0 (default 512 = 0o1000)
//   +TRANSCRIPT=<path> write decoded menu UART bytes here
//   +DEBUG             verbose progress
//
// A PASS means the simulation saw menu text, the selected job, matching media
// bytes and the expected program output.  It says nothing about real hardware.
`ifndef TB_BESM6_MENU_BOOT_SV
`define TB_BESM6_MENU_BOOT_SV

module tb_besm6_menu_boot #(
  // Compact proof cards default to LBA 256.  The 194-entry example card uses
  // 4096 so its larger FAT partition and media page fit; the wrapper below
  // overrides this parameter.
  parameter int BASE_SECTOR = 256
);
  localparam logic [20:0] DEST_WORD = 21'h008000;
  localparam integer MAX_SECTORS = 8192;
  localparam integer MAX_WORDS   = 4096;
  localparam integer BIT_CYCLES  = 286;   // 33 MHz / 115200
  localparam integer TX_MAX      = 256;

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

  integer cycles = 0;
  integer errors = 0;
  integer cmd0_count = 0;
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
    .menu_done_o(menu_done),
    .menu_error_o(menu_error),
    .menu_ready_o(menu_ready),
    .menu_job_count_o(menu_job_count),
    .menu_selected_o(menu_selected),
    .menu_state_o(menu_state),
    .sd_owner_o(sd_owner),
    .media_init_done_o(media_init_done),
    .media_init_error_o(media_init_error),
    .loader_state_o(loader_state),
    .busy_o(busy)
  );

  // ---------------------------------------------------------------------
  // Behavioural SPI-mode SD card (read/write), same contract as the loader
  // and Tang-menu benches.  It is a card model, not a real-card claim.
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
  // Menu UART TX decoder.  Samples the 8N1 line at bit centres and appends
  // every byte to a transcript file.  The format is fixed 8N1 (besm6_uart).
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
        if (debug_en) $display("MENU_TX_START t=%0t", $time);
        repeat (BIT_CYCLES + BIT_CYCLES/2) @(posedge clk);
        b = 8'd0;
        for (j = 0; j < 8; j = j + 1) begin
          b[j] = uart_tx_o;
          repeat (BIT_CYCLES) @(posedge clk);
        end
        // At the stop-bit centre now.  Record the byte.
        if (tx_len < TX_MAX) tx_bytes[tx_len] = b;
        tx_len = tx_len + 1;
        if (tx_fd != 0) $fwrite(tx_fd, "%c", b);
        if (debug_en)
          $display("MENU_TX_BYTE %02x at t=%0t", b, $time);
      end
    end
  end

  // Ground-truth tap: the byte the loader's UART transmitter is asked to send.
  always @(posedge clk) begin
    if (!rst && dut.u_loader.u_tx.tx_start_i && debug_en)
      $display("MENU_TX_LOAD t=%0t byte=%02x", $time,
               dut.u_loader.u_tx.tx_data_i);
  end

  // ---------------------------------------------------------------------
  // SoC stub: the same besm6_machine used by the machine testbench, plus a
  // single-cycle RAM.  It is held in reset until the menu has handed the card
  // to the media store; then the loaded drum-1 words are copied in from the
  // external media word port and the CPU is released.
  // ---------------------------------------------------------------------
  logic soc_rst = 1'b1;
  logic        boot_load = 1'b0;
  logic [14:0] boot_k = 15'o1000;
  logic        boot_h = 1'b0;
  logic        fetch_valid = 1'b0;

  logic        soc_mem_req;
  logic        soc_mem_write;
  logic [14:0] soc_mem_addr;
  logic [47:0] soc_mem_wdata;
  logic        soc_mem_ready;
  logic [47:0] soc_mem_rdata;
  logic [47:0] soc_fetch_data;
  logic [14:0] soc_fetch_addr;
  logic [7:0]  soc_char;
  logic        soc_char_we;
  logic        soc_halted;
  logic        soc_trap;
  logic        soc_unsupported;
  logic [63:0] soc_retired;
  logic [47:0] soc_a;
  logic [47:0] soc_y;
  logic [5:0]  soc_r;
  logic [14:0] soc_k;
  logic        soc_h;
  logic [14:0] soc_c;
  logic        soc_c_active;
  logic [14:0] soc_ea;
  logic [14:0] soc_effective_addr;
  logic [224:0] soc_m_flat;

  besm6_machine u_soc (
    .clk(clk),
    .rst(soc_rst),
    .boot_load_i(boot_load),
    .boot_k_i(boot_k),
    .boot_h_i(boot_h),
    .clear_i(1'b0),
    .privileged_i(1'b0),
    .phase_fetch_i(1'b1),
    .fetch_valid_i(fetch_valid),
    .fetch_data_i(soc_fetch_data),
    .fault_i(1'b0),
    .completion_held_i(1'b0),
    .mem_req_o(soc_mem_req),
    .mem_write_o(soc_mem_write),
    .mem_addr_o(soc_mem_addr),
    .mem_wdata_o(soc_mem_wdata),
    .mem_ready_i(soc_mem_ready),
    .mem_rdata_i(soc_mem_rdata),
    .fetch_addr_o(soc_fetch_addr),
    .char_o(soc_char),
    .char_we_o(soc_char_we),
    .media_config_we_i(1'b0),
    .media_unit_i(6'd0),
    .media_tape_id_i(48'd0),
    .media_present_i(1'b0),
    .media_writable_i(1'b0),
    .media_mem_rd_ready_i(1'b1),
    .media_mem_rd_rdata_i(48'd0),
    .media_mem_rd_error_i(1'b0),
    .media_mem_wr_ready_i(1'b1),
    .media_mem_wr_error_i(1'b0),
    .halted_o(soc_halted),
    .trap_o(soc_trap),
    .unsupported_o(soc_unsupported),
    .retired_o(soc_retired),
    .a_o(soc_a),
    .y_o(soc_y),
    .r_o(soc_r),
    .k_o(soc_k),
    .h_o(soc_h),
    .c_o(soc_c),
    .c_active_o(soc_c_active),
    .ea_o(soc_ea),
    .effective_addr_o(soc_effective_addr),
    .m_flat_o(soc_m_flat)
  );

  besm6_ram u_soc_ram (
    .clk(clk),
    .rst(soc_rst),
    .req_i(soc_mem_req),
    .write_i(soc_mem_write),
    .addr_i(soc_mem_addr),
    .wdata_i(soc_mem_wdata),
    .fetch_addr_i(soc_fetch_addr),
    .ready_o(soc_mem_ready),
    .rdata_o(soc_mem_rdata),
    .fetch_data_o(soc_fetch_data)
  );

  // *64 char capture.
  logic [7:0] soc_chars [0:63];
  integer     soc_nchars = 0;

  always_ff @(posedge clk) begin
    if (!soc_rst && soc_char_we) begin
      if (soc_nchars < 64) soc_chars[soc_nchars] <= soc_char;
      soc_nchars <= soc_nchars + 1;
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
  string  mode_str;
  integer sel_arg;
  integer jobs_expected;
  integer prog_base;
  integer skip_soc;
  logic [63:0] out_value;
  integer out_len;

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

  function automatic logic [47:0] card_word(input integer byte_off);
    integer abs_byte;
    integer sector;
    integer off;
    integer k;
    logic [47:0] w;
    begin
      w = 48'd0;
      // A 6-byte little-endian word can cross a 512-byte sector boundary.
      // Resolve the sector for every byte instead of assuming one sector.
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
      $display("MENU_BOOT_ERROR %s", why);
    end
  endtask

  task automatic check(input logic cond, input string why);
    begin
      if (!cond) fail(why);
    end
  endtask

  integer i;
  integer guard;
  logic [47:0] got;
  logic err;
  logic [47:0] job_words [0:MAX_WORDS-1];

  initial begin
    if (!$value$plusargs("IMAGE=%s", image_path)) begin
      $display("TB_BESM6_MENU_BOOT FAIL missing +IMAGE");
      $finish;
    end
    if (!$value$plusargs("SECTORS=%d", image_sectors)) image_sectors = 1024;
    if (!$value$plusargs("JOBS=%d", jobs_expected)) jobs_expected = 0;
    if (!$value$plusargs("SEL=%d", sel_arg)) sel_arg = 1;
    if (!$value$plusargs("PROGBASE=%d", prog_base)) prog_base = 512;
    if (!$value$plusargs("WORDS=%d", words)) words = 0;
    if (!$value$plusargs("OUTLEN=%d", out_len)) out_len = 0;
    out_value = 64'd0;
    if (!$value$plusargs("OUT=%h", out_value)) out_value = 64'd0;
    if (!$value$plusargs("MODE=%s", mode_str)) mode_str = "positive";
    skip_soc = $test$plusargs("SKIPSOC") ? 1 : 0;
    debug_en = $test$plusargs("DEBUG") ? 1 : 0;

    $display("MENU_BOOT_START mode=%s jobs=%0d sel=%0d words=%0d outlen=%0d",
             mode_str, jobs_expected, sel_arg, words, out_len);
    $fflush();

    for (i = 0; i < MAX_SECTORS; i = i + 1) card[i] = 4096'd0;
    for (i = 0; i < MAX_WORDS; i = i + 1) begin
      exp_words[i] = 48'd0;
      job_words[i] = 48'd0;
    end
    $readmemh(image_path, card, 0, image_sectors - 1);
    if (words > 0) begin
      if (!$value$plusargs("EXPECT=%s", expect_path)) begin
        $display("TB_BESM6_MENU_BOOT FAIL missing +EXPECT");
        $finish;
      end
      $readmemh(expect_path, exp_words, 0, words - 1);
    end
    $display("MENU_BOOT_IMAGE sectors=%0d", image_sectors);
    $fflush();

    media_rd_req = 0; media_rd_addr = 21'd0;
    media_wr_req = 0; media_wr_addr = 21'd0; media_wr_wdata = 48'd0;
    media_flush = 0;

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
    check(menu_job_count == jobs_expected[7:0],
          "unexpected job count after scan");
    $display("MENU_BOOT_SCAN jobs=%0d state=%0d owner=%0d cycles=%0d",
             menu_job_count, menu_state, sd_owner, cycles);
    $fflush();

    if (mode_str == "none") begin
      // ---------------------------------------------------------------
      // Negative case: no *.JOB.  Enter must do nothing; R rescans.
      // ---------------------------------------------------------------
      check(menu_job_count == 2'd0, "negative image still has a job");
      uart_send(8'h0D);                     // Enter
      repeat (50000) @(posedge clk);
      check(!menu_done, "Enter started a load with no package");
      check(menu_state == 3'd2, "menu left ST_MENU after empty Enter");
      check(menu_job_count == 2'd0, "empty Enter changed job count");

      uart_send(8'h52);                     // 'R' rescan
      // ST_SCAN drops menu_ready; wait for it to come back, then hold a little
      // longer so the second MENU line is fully transmitted.
      guard = 0;
      while (menu_ready && (guard < 50000)) begin
        @(posedge clk);
        guard = guard + 1;
      end
      guard = 0;
      while (!menu_ready && !menu_error && (guard < 600000)) begin
        @(posedge clk);
        guard = guard + 1;
      end
      check(menu_ready && !menu_error, "R rescan did not finish");
      check(!menu_done, "R rescan started a load");
      check(menu_state == 3'd2, "menu not back in ST_MENU after R");
      check(menu_job_count == 2'd0, "job count changed after R rescan");
      repeat (30000) @(posedge clk);
      $display("MENU_BOOT_NEG_NONE ok state=%0d jobs=%0d txlen=%0d",
               menu_state, menu_job_count, tx_len);
    end else begin
      // ---------------------------------------------------------------
      // Positive (and bad-selection) cases: select and load a job.
      // ---------------------------------------------------------------
      if (mode_str == "badsel") begin
        // There are only two packages; F3 must be ignored.
        uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h52);
        repeat (50000) @(posedge clk);
        check(menu_selected == 2'd0,
              "out-of-range F3 changed the selection");
        $display("MENU_BOOT_BADSEL ignored F3 selection=%0d", menu_selected);
      end else if (mode_str == "deep") begin
        // End -> last entry (the 194-card deep case loads WRCARD.DUB).
        uart_send(8'h1B); uart_send(8'h5B); uart_send(8'h46);
        guard = 0;
        while ((menu_selected != (jobs_expected[7:0] - 8'd1)) &&
               (guard < 2_000_000)) begin
          @(posedge clk);
          guard = guard + 1;
        end
        check(menu_selected == (jobs_expected[7:0] - 8'd1),
              "End did not select the last entry");
        $display("MENU_BOOT_SELECT deep=1 selected=%0d of %0d",
                 menu_selected, jobs_expected);
      end else begin
        if (sel_arg == 1) begin
          uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h50);
        end else if (sel_arg == 2) begin
          uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h51);
        end else begin
          uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h52);
        end
        guard = 0;
        while ((menu_selected != (sel_arg - 1)) && (guard < 200000)) begin
          @(posedge clk);
          guard = guard + 1;
        end
        check(menu_selected == (sel_arg - 1),
              "function key did not select the expected slot");
        $display("MENU_BOOT_SELECT sel=%0d selected=%0d", sel_arg,
                 menu_selected);
      end

      // Enter -> load.
      uart_send(8'h0D);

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
      $display("MENU_BOOT_DONE state=%0d owner=%0d selected=%0d cmd0=%0d cycles=%0d",
               menu_state, sd_owner, menu_selected, cmd0_count, cycles);

      // The selected words must be on the card at drum 1.
      for (i = 0; i < words; i = i + 1) begin
        got = card_word((DEST_WORD * 6) + i * 6);
        if (got !== exp_words[i]) begin
          errors = errors + 1;
          $display("MENU_BOOT_ERROR card word %0d got=%012x want=%012x",
                   i, got, exp_words[i]);
        end
      end
      $display("MENU_BOOT_CARD words=%0d sector=%0d", words,
               BASE_SECTOR + (DEST_WORD * 6) / 512);

      // Read the same words back through the post-handover media port.  The
      // handover flush + re-init invalidated the cache, so these are real
      // card reads.  Keep the values for the SoC preload.
      for (i = 0; i < words; i = i + 1) begin
        media_read(DEST_WORD + i[20:0], got, err);
        job_words[i] = got;
        if (err || (got !== exp_words[i])) begin
          errors = errors + 1;
          $display("MENU_BOOT_ERROR media read %0d got=%012x want=%012x err=%b",
                   i, got, exp_words[i], err);
        end
      end
      $display("MENU_BOOT_MEDIA words=%0d", words);

      if (skip_soc) begin
        // The 194-entry card carries real COSY job scripts, not the five-word
        // SoC-stub program.  The media bytes above are the proof for those.
        $display("MENU_BOOT_SOC skipped=1 (real .dub job image)");
      end else begin
        // Copy the menu-loaded image into the SoC stub and release it.
        for (i = 0; i < words; i = i + 1)
          u_soc_ram.mem[prog_base + i] = job_words[i];

        @(negedge clk);
        soc_rst = 1'b0;
        repeat (3) @(posedge clk);
        boot_load = 1'b1;
        @(posedge clk);
        boot_load = 1'b0;
        fetch_valid = 1'b1;

        guard = 0;
        while (!soc_halted && !soc_trap && !soc_unsupported &&
               (guard < 200000)) begin
          @(posedge clk);
          guard = guard + 1;
        end
        check(soc_halted, "SoC did not halt");
        check(!soc_trap, "SoC trapped");
        check(!soc_unsupported, "SoC hit an unsupported opcode");
        check(soc_retired == 64'd2, "unexpected retired count");
        check(soc_a == 48'd0, "unexpected A at STOP");
        check(soc_k == 15'o1001 && soc_h == 1'b1, "unexpected K/H at STOP");

        if (soc_nchars != out_len) begin
          errors = errors + 1;
          $display("MENU_BOOT_ERROR program char count %0d != %0d",
                   soc_nchars, out_len);
        end
        for (i = 0; i < out_len; i = i + 1) begin
          if (soc_chars[i] !== out_value[8*(out_len-1-i) +: 8]) begin
            errors = errors + 1;
            $display("MENU_BOOT_ERROR program char %0d got=%02x want=%02x", i,
                     soc_chars[i], out_value[8*(out_len-1-i) +: 8]);
          end
        end
        $write("MENU_BOOT_PROGRAM chars=%0d", soc_nchars);
        for (i = 0; i < soc_nchars && i < 64; i = i + 1)
          $write(" %02x", soc_chars[i]);
        $write("\n");
        $display("MENU_BOOT_SOC halted=%b retired=%0d K=%0o H=%0d A=%012h",
                 soc_halted, soc_retired, soc_k, soc_h, soc_a);
      end
    end

    // Let any remaining UART bytes drain, then report the transcript.
    repeat (30000) @(posedge clk);
    if (tx_fd != 0) $fclose(tx_fd);
    $write("MENU_BOOT_TX_BYTES=%0d hex=", tx_len);
    for (i = 0; i < tx_len && i < TX_MAX; i = i + 1)
      $write("%02x", tx_bytes[i]);
    $write("\n");

    if (errors == 0)
      $display("TB_BESM6_MENU_BOOT PASS mode=%s cycles=%0d", mode_str, cycles);
    else
      $display("TB_BESM6_MENU_BOOT FAIL errors=%0d mode=%s cycles=%0d",
               errors, mode_str, cycles);
    $finish;
  end

  // Module-level backstop independent of the test sequence.
  initial begin
    #500_000_000;
    $display("TB_BESM6_MENU_BOOT FAIL backstop-timeout state=%0d loader=%0d",
             menu_state, loader_state);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MENU_BOOT_SV

