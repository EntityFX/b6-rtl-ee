  // ---------------------------------------------------------------------
  // Real timer and its 0xFF0C00 request-window adapter.
  // ---------------------------------------------------------------------
  logic [47:0] timer_count;
  logic [47:0] timer_compare_o;
  logic        timer_match;
  logic        timer_enable_q;
  logic        timer_clear_q;
  logic        timer_ack_q;
  logic        timer_cmp_we;
  logic [47:0] timer_compare_wdata;

  logic        timer_req_d;
  logic        timer_pulse;
  logic        timer_wr_pulse;

  assign timer_pulse    = timer_req && !timer_req_d;
  assign timer_wr_pulse = timer_pulse && timer_wr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      timer_req_d <= 1'b0;
    else
      timer_req_d <= timer_req;
  end

  besm6_timer #(.COUNT_W(48)) u_timer (
    .clk(clk),
    .rst(rst_io),
    .clear_i(timer_clear_q),
    .enable_i(timer_enable_q),
    .compare_we_i(timer_cmp_we),
    .compare_i(timer_compare_wdata),
    .compare_o(timer_compare_o),
    .count_o(timer_count),
    .match_o(timer_match),
    .irq_ack_i(timer_ack_q),
    .irq_o(timer_irq)
  );

  always_comb begin
    uart_done  = uart_req;
    timer_done = timer_req;

    uart_rdata  = 48'd0;
    timer_rdata = 48'd0;

    case (uart_addr)
      8'h00: uart_rdata = {32'd0, uart_baud_q};
      8'h04: uart_rdata = {40'd0, uart_tx_data_q};
      8'h0C: uart_rdata = {43'd0, uart_status_csr};
      8'h10: uart_rdata = {40'd0, uart_rx_data_q};
      default: uart_rdata = 48'd0;
    endcase

    case (timer_addr)
      8'h00: timer_rdata = timer_count;
      8'h08: timer_rdata = timer_compare_o;
      8'h18: timer_rdata = {45'd0, timer_irq, timer_match, timer_enable_q};
      default: timer_rdata = 48'd0;
    endcase

    uart_tx_start       = uart_wr_pulse && (uart_addr == 8'h08) &&
                          uart_wdata[0];
    uart_clear          = uart_wr_pulse && (uart_addr == 8'h14) &&
                          uart_wdata[0];

    timer_cmp_we        = timer_wr_pulse && (timer_addr == 8'h08);
    timer_compare_wdata = timer_wdata;
  end

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      uart_baud_q     <= 16'd16;
      uart_tx_data_q  <= 8'd0;
      uart_rx_data_q  <= 8'd0;
      uart_rx_valid_q <= 1'b0;
      timer_enable_q  <= 1'b0;
      timer_clear_q   <= 1'b0;
      timer_ack_q     <= 1'b0;
    end else begin
      timer_clear_q <= 1'b0;
      timer_ack_q   <= 1'b0;

      if (uart_wr_pulse) begin
        case (uart_addr)
          8'h00: uart_baud_q    <= uart_wdata[15:0];
          8'h04: uart_tx_data_q <= uart_wdata[7:0];
          default: ;
        endcase
      end

      if (uart_clear) begin
        uart_rx_data_q  <= 8'd0;
        uart_rx_valid_q <= 1'b0;
      end else if (uart_rx_valid) begin
        uart_rx_data_q  <= uart_rx_data;
        uart_rx_valid_q <= 1'b1;
      end else if (uart_rd_pulse && (uart_addr == 8'h10)) begin
        uart_rx_valid_q <= 1'b0;
      end

      if (timer_wr_pulse && (timer_addr == 8'h10)) begin
        timer_enable_q <= timer_wdata[0];
        timer_clear_q  <= timer_wdata[1];
        timer_ack_q    <= timer_wdata[2];
      end
    end
  end

