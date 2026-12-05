// tb_besm6_sd_spi_stream -- streaming CMD17 path with consumer backpressure.
//
// The behavioural card is the same one used by tb_besm6_sd_spi.  The read
// consumer deliberately stalls rd_byte_ready for varying numbers of cycles
// before every byte, proving that the core pauses the SPI engine between
// bytes and does not lose or duplicate data when the sink is not always ready.
`ifndef TB_BESM6_SD_SPI_STREAM_SV
`define TB_BESM6_SD_SPI_STREAM_SV

module tb_besm6_sd_spi_stream;
  logic clk = 1'b0;
  logic rst = 1'b1;
  logic start_i;
  logic ready_o, init_error_o, busy_o;
  logic [7:0] status_o;

  logic        rd_req_i;
  logic [31:0] rd_sector_i;
  logic        rd_start_o;
  logic        rd_byte_valid_o;
  logic [7:0]  rd_byte_o;
  logic        rd_byte_ready_i;
  logic        rd_done_o;
  logic        rd_error_o;

  logic sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o;

  always #5 clk = ~clk;

  besm6_sd_spi_stream dut (
    .clk(clk), .rst(rst),
    .start_i(start_i), .ready_o(ready_o), .init_error_o(init_error_o),
    .busy_o(busy_o), .status_o(status_o),
    .rd_req_i(rd_req_i), .rd_sector_i(rd_sector_i),
    .rd_start_o(rd_start_o), .rd_byte_valid_o(rd_byte_valid_o),
    .rd_byte_o(rd_byte_o), .rd_byte_ready_i(rd_byte_ready_i),
    .rd_done_o(rd_done_o), .rd_error_o(rd_error_o),
    .wr_req_i(1'b0), .wr_sector_i(32'd0),
    .wr_start_o(), .wr_byte_valid_i(1'b0), .wr_byte_i(8'd0),
    .wr_byte_ready_o(), .wr_done_o(), .wr_error_o(),
    .sd_sclk_o(sd_sclk_o), .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i), .sd_cs_n_o(sd_cs_n_o)
  );

  // ---------------------------------------------------------------------
  // Behavioural SPI card (CMD0/8/55/41/58/16/17).
  // ---------------------------------------------------------------------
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
  logic [31:0] sector_q;

  localparam integer OUT_IDLE = 0;
  localparam integer OUT_RESP = 1;
  localparam integer OUT_DATA = 2;
  integer out_kind;

  assign sd_miso_i = sd_cs_n_o ? 1'b1 : tx_shift[7];
  assign rx_byte = {rx_shift[6:0], sd_mosi_o};

  function automatic logic [7:0] card_byte(input logic [31:0] sector,
                                           input integer index);
    card_byte = ((sector * 512) + index) * 7 + 32'h3C;
  endfunction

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
      sector_q  <= 32'd0;
      out_kind  <= OUT_IDLE;
    end else if (sd_cs_n_o) begin
      bitcnt   <= 4'd0;
      byte_idx <= 3'd0;
      tx_shift <= 8'hFF;
      out_kind <= OUT_IDLE;
      resp_idx <= 0;
      data_idx <= 0;
      cmd17_q  <= 1'b0;
      app_q    <= 1'b0;
    end else begin
      rx_shift <= {rx_shift[6:0], sd_mosi_o};
      if (bitcnt == 4'd7) begin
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
          if (cmd_q == 6'd0) begin
            resp[0] <= 8'h01; resp_len <= 1; init_q <= 1'b0;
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
          tx_shift <= card_byte(sector_q, data_idx - 1);
          data_idx <= data_idx + 1;
        end else if (data_idx <= 514) begin
          tx_shift <= 8'hFF;
          data_idx <= data_idx + 1;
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
  // Test sequence.
  // ---------------------------------------------------------------------
  integer cycles, errors, i, stalls;
  logic [7:0] got;

  always @(posedge clk) if (!rst) cycles = cycles + 1;

  initial begin
    start_i = 1'b0;
    rd_req_i = 1'b0;
    rd_sector_i = 32'd0;
    rd_byte_ready_i = 1'b0;
    cycles = 0;
    errors = 0;

    repeat (3) @(posedge clk);
    rst = 1'b0;
    @(negedge clk);
    start_i = 1'b1;
    @(negedge clk);
    start_i = 1'b0;

    wait (ready_o || init_error_o || (cycles > 200000));
    if (!ready_o || init_error_o) begin
      errors = errors + 1;
      $display("SD_STREAM_ERROR init ready=%b error=%b status=%02x",
               ready_o, init_error_o, status_o);
    end else begin
      $display("SD_STREAM_INIT_OK status=%02x", status_o);
      @(negedge clk);
      rd_sector_i = 32'd5;
      rd_req_i = 1'b1;

      // Hold the request until the data phase starts (or an early failure).
      while (!rd_start_o && !rd_done_o) @(negedge clk);
      rd_req_i = 1'b0;
      if (rd_done_o && rd_error_o) begin
        errors = errors + 1;
        $display("SD_STREAM_ERROR early done before data");
      end

      for (i = 0; i < 512; i = i + 1) begin
        // Wait for the byte, then stall the sink for a pseudo-random number
        // of cycles before accepting it.
        while (!rd_byte_valid_o) @(negedge clk);
        stalls = i % 5;
        repeat (stalls) @(negedge clk);
        if (!rd_byte_valid_o) begin
          errors = errors + 1;
          $display("SD_STREAM_ERROR byte %0d lost during stall", i);
        end
        rd_byte_ready_i = 1'b1;
        @(posedge clk);
        got = rd_byte_o;
        @(negedge clk);
        rd_byte_ready_i = 1'b0;
        if (got !== card_byte(32'd5, i)) begin
          errors = errors + 1;
          if (i < 8 || got !== card_byte(32'd5, i))
            $display("SD_STREAM_ERROR byte %0d got=%02x want=%02x",
                     i, got, card_byte(32'd5, i));
        end
      end

      while (!rd_done_o) @(negedge clk);
      if (rd_error_o) begin
        errors = errors + 1;
        $display("SD_STREAM_ERROR done with error");
      end
      $display("SD_STREAM_READ_OK sector=5 bytes=512");
    end

    if (errors == 0)
      $display("TB_BESM6_SD_SPI_STREAM PASS cycles=%0d", cycles);
    else
      $display("TB_BESM6_SD_SPI_STREAM FAIL errors=%0d cycles=%0d",
               errors, cycles);
    $finish;
  end
endmodule

`endif  // TB_BESM6_SD_SPI_STREAM_SV
