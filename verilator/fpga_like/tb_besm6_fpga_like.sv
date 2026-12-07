// tb_besm6_fpga_like -- FPGA-like Verilator bench around the real 138K board top.
//
// Instantiates besm6_tang138k_full_top (the same RTL as the FPGA), a behavioural
// SPI SD card carrying the FAT/menu/job image, a 115200 UART key driver and a
// VGA frame capture.  The EXE selects a .JOB from the on-card menu with F1..F3
// and Enter, then runs the machine; the display and menu are real RTL frames.
//
// Not a board, monitor, SD-card or timing claim: simulation only.
`ifndef TB_BESM6_FPGA_LIKE_SV
`define TB_BESM6_FPGA_LIKE_SV

module tb_besm6_fpga_like #(
  parameter int H_VISIBLE = 640,
  parameter int V_VISIBLE = 480,
  parameter bit VIDEO_ON  = 1'b1
) (
  output logic        pclk_o,
  output logic        hsync_o,
  output logic        vsync_o,
  output logic        de_o,
  output logic [23:0] rgb_o,
  output logic        uart_tx_o
);
  localparam integer MAX_SECTORS = 65536;       // 32 MiB card window
  localparam integer UART_BIT_NS = 8680;        // 115200 baud

`ifdef BESM6_FPGA_LIKE_INTERACTIVE
  import "DPI-C" function int sim_key_poll();
`endif

  logic clk50 = 1'b0;
  logic rst = 1'b1;
  always #10 clk50 = ~clk50;                    // 50 MHz board input

  logic uart_rx_i = 1'b1;

  logic sd_sclk_o, sd_mosi_o, sd_miso_i, sd_cs_n_o;

  logic [1:0] page_sel_o;
  logic [7:0] led_o;
  logic [2:0] tmds_d_p_o, tmds_d_n_o;
  logic tmds_clk_p_o, tmds_clk_n_o, hpd_en_o;

  // -------------------------------------------------------------------------
  // Real board RTL: full 138K machine, SD/FAT/menu, video UI.
  // -------------------------------------------------------------------------
  besm6_tang138k_full_top #(
    .MEM_PROFILE(1),
    .CLK_HZ(8_333_333),
    .SOC_CLK_DIV(6),
    .UART_BAUD(115200),
    .MEDIA_TAPE_ID(48'hB6FBB3E73009),
    .MEDIA_SD_BASE_SECTOR(24576),
    .VIDEO_ENABLE(VIDEO_ON),
    .VIDEO_COMPACT(1'b0),
    .VIDEO_WIDE128(1'b1),
    .ENABLE_MATH(1'b1),
    .ENABLE_PRINT(1'b1),
    .ENABLE_MEDIA(1'b1),
    .ENABLE_INPUT(1'b1),
    .ENABLE_HDMI(1'b0),
    .ENABLE_SD(1'b1),
    .PLL_IMPL(0)
  ) dut (
    .clk_50m_i(clk50),
    .dock_rst_n_i(~rst),
    .uart_rx_i(uart_rx_i),
    .uart_tx_o(uart_tx_o),
    .sd_sclk_o(sd_sclk_o),
    .sd_mosi_o(sd_mosi_o),
    .sd_miso_i(sd_miso_i),
    .sd_cs_n_o(sd_cs_n_o),
    .key_i(3'b111),
    .ps2_clk_i(1'b1),
    .ps2_data_i(1'b1),
    .pclk_o(pclk_o),
    .hsync_o(hsync_o),
    .vsync_o(vsync_o),
    .de_o(de_o),
    .rgb_o(rgb_o),
    .page_sel_o(page_sel_o),
    .tmds_d_p_o(tmds_d_p_o),
    .tmds_d_n_o(tmds_d_n_o),
    .tmds_clk_p_o(tmds_clk_p_o),
    .tmds_clk_n_o(tmds_clk_n_o),
    .hpd_en_o(hpd_en_o),
    .led_o(led_o)
  );

  // -------------------------------------------------------------------------
  // Behavioural SPI-mode SD card (same contract as tb_besm6_menu_job_run).
  // -------------------------------------------------------------------------
  logic [4095:0] card [0:MAX_SECTORS-1];
  logic [7:0] rx_shift, rx_byte, tx_shift;
  logic [3:0] bitcnt;
  logic [2:0] byte_idx;
  logic [5:0] cmd_q;
  logic [31:0] arg_q;
  logic app_q, init_q;
  logic [7:0] resp [0:5];
  integer resp_len, resp_idx, data_idx;
  logic cmd17_q, cmd24_q;
  logic [31:0] sector_q, write_sector_q;
  logic [4095:0] wr_beat_q;
  integer write_idx, crc_cnt, busy_cnt;
  logic commit_q;

  localparam integer OUT_IDLE = 0, OUT_RESP = 1, OUT_DATA = 2,
                     OUT_WRITE_TOKEN = 3, OUT_WRITE_DATA = 4,
                     OUT_WRITE_CRC = 5, OUT_WRITE_RESP = 6,
                     OUT_WRITE_BUSY = 7;
  integer out_kind;

  assign sd_miso_i = sd_cs_n_o ? 1'b1 : tx_shift[7];
  assign rx_byte = {rx_shift[6:0], sd_mosi_o};

  function automatic logic [7:0] card_byte(input logic [31:0] sector,
                                           input integer index);
    card_byte = card[sector][index*8 +: 8];
  endfunction

  always_ff @(posedge sd_sclk_o or posedge rst) begin
    if (rst) begin
      rx_shift <= 8'd0; tx_shift <= 8'hFF; bitcnt <= 4'd0;
      byte_idx <= 3'd0; cmd_q <= 6'd0; arg_q <= 32'd0;
      app_q <= 1'b0; init_q <= 1'b0; resp_len <= 0; resp_idx <= 0;
      data_idx <= 0; cmd17_q <= 1'b0; cmd24_q <= 1'b0;
      sector_q <= 32'd0; write_sector_q <= 32'd0; wr_beat_q <= 4096'd0;
      write_idx <= 0; crc_cnt <= 0; busy_cnt <= 0; commit_q <= 1'b0;
      out_kind <= OUT_IDLE;
    end else if (sd_cs_n_o) begin
      bitcnt <= 4'd0; byte_idx <= 3'd0; tx_shift <= 8'hFF;
      out_kind <= OUT_IDLE; resp_idx <= 0; data_idx <= 0;
      cmd17_q <= 1'b0; cmd24_q <= 1'b0; app_q <= 1'b0;
      write_idx <= 0; crc_cnt <= 0; commit_q <= 1'b0;
    end else begin
      rx_shift <= {rx_shift[6:0], sd_mosi_o};
      if (bitcnt == 4'd7) begin
        bitcnt <= 4'd0;
        if (out_kind == OUT_WRITE_TOKEN) begin
          if (rx_byte == 8'hFE) begin
            out_kind <= OUT_WRITE_DATA; write_idx <= 0;
          end
        end else if (out_kind == OUT_WRITE_DATA) begin
          wr_beat_q[write_idx*8 +: 8] <= rx_byte;
          if (write_idx == 511) begin
            write_idx <= 0; out_kind <= OUT_WRITE_CRC; crc_cnt <= 0;
            commit_q <= 1'b1;
          end else begin
            write_idx <= write_idx + 1;
          end
        end else if (out_kind == OUT_WRITE_CRC) begin
          if (commit_q) begin
            card[write_sector_q] <= wr_beat_q; commit_q <= 1'b0; crc_cnt <= 1;
          end else if (crc_cnt == 1) begin
            crc_cnt <= 0; out_kind <= OUT_WRITE_RESP;
          end else begin
            crc_cnt <= crc_cnt + 1;
          end
        end else begin
          if (byte_idx == 3'd0) begin
            if (rx_byte[7:6] == 2'b01) begin
              cmd_q <= rx_byte[5:0]; arg_q <= 32'd0; byte_idx <= 3'd1;
            end
          end else if (byte_idx < 3'd5) begin
            arg_q <= {arg_q[23:0], rx_byte}; byte_idx <= byte_idx + 3'd1;
          end else begin
            byte_idx <= 3'd0; resp_idx <= 0; data_idx <= 0;
            cmd17_q <= 1'b0; cmd24_q <= 1'b0;
            if (cmd_q == 6'd0) begin
              resp[0] <= 8'h01; resp_len <= 1; init_q <= 1'b0; out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd8) begin
              resp[0] <= 8'h01; resp[1] <= 8'h00; resp[2] <= 8'h00;
              resp[3] <= 8'h01; resp[4] <= 8'hAA; resp_len <= 5; out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd55) begin
              resp[0] <= init_q ? 8'h00 : 8'h01; resp_len <= 1;
              app_q <= 1'b1; out_kind <= OUT_RESP;
            end else if ((cmd_q == 6'd41) && app_q) begin
              resp[0] <= 8'h00; resp_len <= 1; init_q <= 1'b1;
              app_q <= 1'b0; out_kind <= OUT_RESP;
            end else if (cmd_q == 6'd58) begin
              resp[0] <= 8'h00; resp[1] <= 8'h40; resp[2] <= 8'hFF;
              resp[3] <= 8'h80; resp[4] <= 8'h00; resp_len <= 5; out_kind <= OUT_RESP;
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
      tx_shift <= 8'hFF; busy_cnt <= 0;
    end else if (!sd_cs_n_o && (bitcnt == 4'd0)) begin
      if (out_kind == OUT_RESP) begin
        tx_shift <= resp[resp_idx];
        if (resp_idx + 1 >= resp_len) begin
          resp_idx <= 0;
          out_kind <= cmd24_q ? OUT_WRITE_TOKEN : cmd17_q ? OUT_DATA : OUT_IDLE;
        end else begin
          resp_idx <= resp_idx + 1;
        end
      end else if (out_kind == OUT_DATA) begin
        if (data_idx == 0) begin
          tx_shift <= 8'hFE; data_idx <= 1;
        end else if (data_idx <= 512) begin
          tx_shift <= card_byte(sector_q, data_idx - 1); data_idx <= data_idx + 1;
        end else if (data_idx <= 514) begin
          tx_shift <= 8'hFF; data_idx <= data_idx + 1;
        end else begin
          tx_shift <= 8'hFF; out_kind <= OUT_IDLE;
        end
      end else if (out_kind == OUT_WRITE_RESP) begin
        tx_shift <= 8'h05; out_kind <= OUT_WRITE_BUSY; busy_cnt <= 0;
      end else if (out_kind == OUT_WRITE_BUSY) begin
        if (busy_cnt < 3) begin tx_shift <= 8'h00; busy_cnt <= busy_cnt + 1; end
        else begin tx_shift <= 8'hFF; out_kind <= OUT_IDLE; end
      end else begin
        tx_shift <= 8'hFF;
      end
    end else if (!sd_cs_n_o) begin
      tx_shift <= {tx_shift[6:0], 1'b1};
    end
  end

  // -------------------------------------------------------------------------
  // UART key driver and menu transcript monitor.
  // -------------------------------------------------------------------------
  task automatic uart_send(input logic [7:0] b);
    integer k;
    begin
      uart_rx_i = 1'b0;
      #(UART_BIT_NS);
      for (k = 0; k < 8; k = k + 1) begin
        uart_rx_i = b[k];
        #(UART_BIT_NS);
      end
      uart_rx_i = 1'b1;
      #(UART_BIT_NS);
    end
  endtask

  integer tx_fd = 0;
  string transcript_path;
  initial begin : uart_monitor
    integer j;
    logic [7:0] b;
    if ($value$plusargs("TRANSCRIPT=%s", transcript_path))
      tx_fd = $fopen(transcript_path, "wb");
    forever begin
      @(negedge uart_tx_o);
      if (!rst) begin
        #(UART_BIT_NS + UART_BIT_NS/2);
        b = 8'd0;
        for (j = 0; j < 8; j = j + 1) begin
          b[j] = uart_tx_o;
          #(UART_BIT_NS);
        end
        #(UART_BIT_NS);
        if (tx_fd != 0) begin $fwrite(tx_fd, "%c", b); $fflush(tx_fd); end
      end
    end
  end

  // VGA capture is owned by the C++ harness (sim_fpga_like_main.cpp): it draws
  // the live window and can save a PPM screenshot on demand.

  // -------------------------------------------------------------------------
  // Sequence: load card, reset, wait for scan, F1..F3 + Enter, run, capture.
  // -------------------------------------------------------------------------
  string image_path;
  integer sectors = MAX_SECTORS;
  integer select_key = 1;
  integer wait_ms = 60;
  integer simtime_ms = 5000;
  integer noenter = 0;
  integer scripted = 0;
  integer i;

`ifdef BESM6_FPGA_LIKE_INTERACTIVE
  integer key;
  initial begin : keyboard
    #((wait_ms * 1_000_000));
    forever begin
      key = sim_key_poll();
      if (key >= 0) uart_send(key[7:0]);
      #(100_000);
    end
  end
`endif

  initial begin
    if (!$value$plusargs("IMAGE=%s", image_path)) begin
      $display("FPGA_LIKE_ERROR missing +IMAGE");
      $finish;
    end
    void'($value$plusargs("SECTORS=%d", sectors));
    void'($value$plusargs("SELECT=%d", select_key));
    void'($value$plusargs("WAIT_MS=%d", wait_ms));
    void'($value$plusargs("SIMTIME_MS=%d", simtime_ms));
    void'($value$plusargs("NOENTER=%d", noenter));
    void'($value$plusargs("SCRIPTED=%d", scripted));

    for (i = 0; i < MAX_SECTORS; i = i + 1) card[i] = 4096'd0;
    if (sectors > MAX_SECTORS) sectors = MAX_SECTORS;
    $readmemh(image_path, card, 0, sectors-1);
    $display("FPGA_LIKE_START sectors=%0d select=%0d wait_ms=%0d simtime_ms=%0d",
             sectors, select_key, wait_ms, simtime_ms);
    $fflush();

    rst = 1'b1;
    repeat (20) @(posedge clk50);
    rst = 1'b0;

    // Menu scan happens inside the DUT; wait, then select F1/F2/F3 + Enter.
    #((wait_ms * 1_000_000));
    if (scripted) begin
      if (select_key == 2) begin
        uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h51);
      end else if (select_key == 3) begin
        uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h52);
      end else begin
        uart_send(8'h1B); uart_send(8'h4F); uart_send(8'h50);
      end
      #(2_000_000);
      if (!noenter) uart_send(8'h0D);
    end

    #((simtime_ms * 1_000_000));
    $display("FPGA_LIKE_DONE");
    if (tx_fd != 0) $fclose(tx_fd);
    $finish;
  end



endmodule

`endif  // TB_BESM6_FPGA_LIKE_SV
