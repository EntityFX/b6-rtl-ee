// tb_besm6_media_sd_store -- page-cache read/write/evict/write-back test.
//
// A behavioural SPI card stores 64 sectors in block RAM.  The test exercises:
//   * first access loads all 12 sectors of a page into the word cache;
//   * cache hits read the expected little-endian words;
//   * a write is visible before flush and is written back to the card;
//   * a word crossing a 512-byte sector boundary dirties two sectors;
//   * a page change evicts/loads the next page.
//
// This is a directed simulation test, not a real-card or timing test.
`ifndef TB_BESM6_MEDIA_SD_STORE_SV
`define TB_BESM6_MEDIA_SD_STORE_SV

module tb_besm6_media_sd_store;
  localparam int SECTORS = 64;

  logic clk = 1'b0;
  logic rst = 1'b1;

  logic init_start_i;
  logic init_done_o, init_error_o, busy_o;

  logic        rd_req_i;
  logic [20:0] rd_addr_i;
  logic        rd_ready_o;
  logic [47:0] rd_rdata_o;
  logic        rd_error_o;

  logic        wr_req_i;
  logic [20:0] wr_addr_i;
  logic [47:0] wr_wdata_i;
  logic        wr_ready_o;
  logic        wr_error_o;

  logic flush_i, flush_done_o;
  logic sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o;

  always #5 clk = ~clk;

  besm6_media_sd_store dut (
    .clk(clk), .rst(rst),
    .init_start_i(init_start_i),
    .init_done_o(init_done_o), .init_error_o(init_error_o), .busy_o(busy_o),
    .rd_req_i(rd_req_i), .rd_addr_i(rd_addr_i),
    .rd_ready_o(rd_ready_o), .rd_rdata_o(rd_rdata_o), .rd_error_o(rd_error_o),
    .wr_req_i(wr_req_i), .wr_addr_i(wr_addr_i), .wr_wdata_i(wr_wdata_i),
    .wr_ready_o(wr_ready_o), .wr_error_o(wr_error_o),
    .flush_i(flush_i), .flush_done_o(flush_done_o),
    .sd_sclk_o(sd_sclk_o), .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i), .sd_cs_n_o(sd_cs_n_o)
  );

  // ---------------------------------------------------------------------
  // Behavioural SPI card (CMD0/8/55/41/58/16/17/24).
  // ---------------------------------------------------------------------
  logic [7:0] card_mem [0:SECTORS-1][0:511];

  logic [7:0] rx_shift, rx_byte, tx_shift;
  logic [3:0] bitcnt;
  logic [2:0] byte_idx;
  logic [5:0] cmd_q;
  logic [31:0] arg_q;
  logic        app_q, init_q;
  logic [7:0]  resp [0:5];
  integer      resp_len, resp_idx;
  integer      data_idx;
  logic        cmd17_q, cmd24_q;
  logic [31:0] sector_q;
  logic        wr_token_q;
  integer      wr_idx;
  integer      out_kind;

  localparam integer OUT_IDLE   = 0;
  localparam integer OUT_RESP   = 1;
  localparam integer OUT_DATA   = 2;
  localparam integer OUT_WRRESP = 3;

  assign sd_miso_i = sd_cs_n_o ? 1'b1 : tx_shift[7];
  assign rx_byte = {rx_shift[6:0], sd_mosi_o};

  integer seed_i, seed_j;
  initial begin
    for (seed_i = 0; seed_i < SECTORS; seed_i = seed_i + 1)
      for (seed_j = 0; seed_j < 512; seed_j = seed_j + 1)
        card_mem[seed_i][seed_j] = (seed_i * 17 + seed_j * 5 + 8'hA5) & 8'hFF;
  end

  always_ff @(posedge sd_sclk_o or posedge rst) begin
    if (rst) begin
      rx_shift  <= 8'd0;
      tx_shift  <= 8'hFF;
      bitcnt    <= 4'd0;
      byte_idx  <= 3'd0;
      cmd_q     <= 6'd0;
      arg_q     <= 32'd0;
      app_q     <= 1'b0;
      init_q    <= 1'b0;
      resp_len  <= 0;
      resp_idx  <= 0;
      data_idx  <= 0;
      cmd17_q   <= 1'b0;
      cmd24_q   <= 1'b0;
      sector_q  <= 32'd0;
      wr_token_q<= 1'b0;
      wr_idx    <= 0;
      out_kind  <= OUT_IDLE;
    end else if (sd_cs_n_o) begin
      bitcnt    <= 4'd0;
      byte_idx  <= 3'd0;
      tx_shift  <= 8'hFF;
      out_kind  <= OUT_IDLE;
      resp_idx  <= 0;
      data_idx  <= 0;
      cmd17_q   <= 1'b0;
      cmd24_q   <= 1'b0;
      wr_token_q<= 1'b0;
      wr_idx    <= 0;
      app_q     <= 1'b0;
    end else begin
      rx_shift <= {rx_shift[6:0], sd_mosi_o};

      // A CMD24 data phase owns the incoming byte stream.
      if (cmd24_q && byte_idx == 3'd0) begin
        if (bitcnt == 4'd7) begin
          bitcnt <= 4'd0;
          if (!wr_token_q) begin
            if (rx_byte == 8'hFE)
              wr_token_q <= 1'b1;
          end else if (wr_idx < 512) begin
            card_mem[sector_q][wr_idx] <= rx_byte;
            wr_idx <= wr_idx + 1;
          end else if (wr_idx < 514) begin
            wr_idx <= wr_idx + 1;
            if (wr_idx == 513) begin
              out_kind <= OUT_WRRESP;
              cmd24_q  <= 1'b0;
            end
          end
        end else begin
          bitcnt <= bitcnt + 4'd1;
        end
      end else if (bitcnt == 4'd7) begin
        bitcnt <= 4'd0;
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
            resp[0] <= 8'h01; resp_len <= 1;
            init_q <= 1'b0; out_kind <= OUT_RESP;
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
            resp[0] <= 8'h00; resp_len <= 1; sector_q <= arg_q;
            cmd24_q <= 1'b1; wr_token_q <= 1'b0; wr_idx <= 0;
            out_kind <= OUT_RESP;
          end else begin
            resp[0] <= 8'h04; resp_len <= 1; out_kind <= OUT_RESP;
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
    end else if (!sd_cs_n_o && (bitcnt == 4'd0)) begin
      if (out_kind == OUT_RESP) begin
        tx_shift <= resp[resp_idx];
        if (resp_idx + 1 >= resp_len) begin
          resp_idx <= 0;
          out_kind <= cmd17_q ? OUT_DATA : OUT_IDLE;
        end else begin
          resp_idx <= resp_idx + 1;
        end
      end else if (out_kind == OUT_DATA) begin
        if (data_idx == 0) begin
          tx_shift <= 8'hFE;
          data_idx <= 1;
        end else if (data_idx <= 512) begin
          tx_shift <= card_mem[sector_q][data_idx - 1];
          data_idx <= data_idx + 1;
        end else if (data_idx <= 514) begin
          tx_shift <= 8'hFF;
          data_idx <= data_idx + 1;
        end else begin
          tx_shift <= 8'hFF;
          out_kind <= OUT_IDLE;
        end
      end else if (out_kind == OUT_WRRESP) begin
        tx_shift <= 8'h05;
        out_kind <= OUT_IDLE;
      end else begin
        tx_shift <= 8'hFF;
      end
    end else if (!sd_cs_n_o) begin
      tx_shift <= {tx_shift[6:0], 1'b1};
    end
  end

  // ---------------------------------------------------------------------
  // Word helpers: media word N starts at byte N*6, little-endian.
  // ---------------------------------------------------------------------
  function automatic logic [7:0] card_byte(input int byte_off);
    card_byte = card_mem[byte_off / 512][byte_off % 512];
  endfunction

  function automatic logic [47:0] card_word(input int word);
    int base;
    begin
      base = word * 6;
      for (int i = 0; i < 6; i = i + 1)
        card_word[i*8 +: 8] = card_byte(base + i);
    end
  endfunction

  task automatic do_read(input logic [20:0] addr, output logic [47:0] data);
    begin
      @(negedge clk);
      rd_addr_i = addr;
      rd_req_i  = 1'b1;
      @(posedge rd_ready_o);
      data = rd_rdata_o;
      @(negedge clk);
      rd_req_i = 1'b0;
    end
  endtask

  task automatic do_write(input logic [20:0] addr, input logic [47:0] data);
    begin
      @(negedge clk);
      wr_addr_i  = addr;
      wr_wdata_i = data;
      wr_req_i   = 1'b1;
      @(posedge wr_ready_o);
      @(negedge clk);
      wr_req_i = 1'b0;
    end
  endtask

  task automatic do_flush;
    begin
      @(negedge clk);
      flush_i = 1'b1;
      @(posedge flush_done_o);
      @(negedge clk);
      flush_i = 1'b0;
    end
  endtask

  integer errors, cycles, i, j;
  integer cross_off [0:10];
  integer cw;
  logic [47:0] got, want;
  logic [47:0] pattern;
  logic [47:0] cpat;

  always @(posedge clk) if (!rst) cycles = cycles + 1;

  initial begin
    init_start_i = 1'b0;
    rd_req_i = 1'b0;
    rd_addr_i = 21'd0;
    wr_req_i = 1'b0;
    wr_addr_i = 21'd0;
    wr_wdata_i = 48'd0;
    flush_i = 1'b0;
    errors = 0;
    cycles = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    init_start_i = 1'b1;
    @(negedge clk);
    init_start_i = 1'b0;
    wait (init_done_o || init_error_o);
    if (!init_done_o || init_error_o) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR init done=%b error=%b", init_done_o, init_error_o);
    end else begin
      $display("SD_STORE_INIT_OK");
    end

    // Page 0, word 0: load all 12 sectors and check the first word.
    do_read(21'd0, got);
    want = card_word(0);
    if (got !== want) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR word0 got=%012x want=%012x", got, want);
    end

    // Cache hit in the same page.
    do_read(21'd100, got);
    want = card_word(100);
    if (got !== want) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR word100 got=%012x want=%012x", got, want);
    end

    // Write a word and read it back from the cache before flush.
    pattern = 48'h112233445566;
    do_write(21'd200, pattern);
    do_read(21'd200, got);
    if (got !== pattern) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR cached write got=%012x want=%012x", got, pattern);
    end

    // Flush: the word must reach the card image.
    do_flush;
    if (card_word(200) !== pattern) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR flush word200 card=%012x want=%012x",
               card_word(200), pattern);
    end

    // Cross-sector word at byte 510 (word 85): touches sectors 0 and 1.
    pattern = 48'hA1B2C3D4E5F6;
    do_write(21'd85, pattern);
    do_flush;
    for (i = 0; i < 6; i = i + 1) begin
      if (card_byte(21'd85*6 + i) !== pattern[i*8 +: 8]) begin
        errors = errors + 1;
        $display("SD_STORE_ERROR cross byte %0d card=%02x want=%02x",
                 i, card_byte(21'd85*6 + i), pattern[i*8 +: 8]);
      end
    end

    // Dirty page change: this must write back the modified page-0 sector
    // before loading page 1 (no explicit flush).
    pattern = 48'hDEADBEEF1234;
    do_write(21'd200, pattern);
    do_read(21'd1024, got);
    want = card_word(1024);
    if (got !== want) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR page1 word1024 got=%012x want=%012x", got, want);
    end
    if (card_word(200) !== pattern) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR evict writeback card=%012x want=%012x",
               card_word(200), pattern);
    end

    // A clean flush after the page change must still complete.
    do_flush;

    // Exhaustive cross-sector writes in page 2.  These are exactly the words
    // whose six bytes straddle a 512-byte sector boundary (word bytes
    // sector_word(s).., lane sector_lane(s)=2 or 4), so they exercise both
    // halves of the streaming pack/unpack and the two-sector dirty mask.
    cross_off[0]  = 85;   cross_off[1]  = 170;  cross_off[2]  = 256;
    cross_off[3]  = 341;  cross_off[4]  = 426;  cross_off[5]  = 512;
    cross_off[6]  = 597;  cross_off[7]  = 682;  cross_off[8]  = 768;
    cross_off[9]  = 853;  cross_off[10] = 938;

    for (i = 0; i < 11; i = i + 1) begin
      cw   = 2048 + cross_off[i];
      cpat = 48'hC0DE00000000 + i;
      do_write(cw, cpat);
    end
    do_flush;
    for (i = 0; i < 11; i = i + 1) begin
      cw   = 2048 + cross_off[i];
      cpat = 48'hC0DE00000000 + i;
      for (j = 0; j < 6; j = j + 1) begin
        if (card_byte(cw*6 + j) !== cpat[j*8 +: 8]) begin
          errors = errors + 1;
          $display("SD_STORE_ERROR cross2 word=%0d byte %0d card=%02x want=%02x",
                   cw, j, card_byte(cw*6 + j), cpat[j*8 +: 8]);
        end
      end
    end

    // Evict page 2 with page 3, then reload page 2 from the card and verify
    // every cross-sector word through the streaming read path.
    do_read(21'd3072, got);
    want = card_word(3072);
    if (got !== want) begin
      errors = errors + 1;
      $display("SD_STORE_ERROR page3 word3072 got=%012x want=%012x", got, want);
    end
    for (i = 0; i < 11; i = i + 1) begin
      cw   = 2048 + cross_off[i];
      cpat = 48'hC0DE00000000 + i;
      do_read(cw, got);
      if (got !== cpat) begin
        errors = errors + 1;
        $display("SD_STORE_ERROR reload word=%0d got=%012x want=%012x",
                 cw, got, cpat);
      end
    end

    if (errors == 0)
      $display("TB_BESM6_MEDIA_SD_STORE PASS cycles=%0d", cycles);
    else
      $display("TB_BESM6_MEDIA_SD_STORE FAIL errors=%0d cycles=%0d",
               errors, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_MEDIA_SD_STORE_SV
