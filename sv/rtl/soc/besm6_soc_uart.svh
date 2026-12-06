  // ---------------------------------------------------------------------
  // Real UART and its 0xFF0B00 request-window adapter.
  // ---------------------------------------------------------------------
  logic [15:0] uart_baud_q;
  logic [7:0]  uart_tx_data_q;
  logic [7:0]  uart_rx_data_q;
  logic        uart_rx_valid_q;

  logic        uart_tx;
  logic        uart_tx_ready;
  logic        uart_tx_busy;
  logic        uart_rx_busy;
  logic        uart_frame_error;
  logic [4:0]  uart_status;

  logic        uart_tx_start;
  logic        uart_clear;

  logic        uart_req_d;
  logic        uart_pulse;
  logic        uart_wr_pulse;
  logic        uart_rd_pulse;

  logic [4:0]  uart_status_csr;
  assign uart_status_csr = {uart_frame_error, uart_rx_busy, uart_rx_valid_q,
                            uart_tx_busy, uart_tx_ready};

  assign uart_pulse    = uart_req && !uart_req_d;
  assign uart_wr_pulse = uart_pulse && uart_wr;
  assign uart_rd_pulse = uart_pulse && !uart_wr;

  always_ff @(posedge clk or posedge rst) begin
    if (rst)
      uart_req_d <= 1'b0;
    else
      uart_req_d <= uart_req;
  end

  besm6_uart u_uart (
    .clk(clk),
    .rst(rst_io),
    .clear_i(uart_clear),
    .baud_div_i(uart_baud_q),
    .tx_start_i(uart_tx_start),
    .tx_data_i(uart_tx_data_q),
    .tx_o(uart_tx),
    .tx_ready_o(uart_tx_ready),
    .tx_busy_o(uart_tx_busy),
    .rx_i(uart_rx_i),
    .rx_data_o(uart_rx_data),
    .rx_valid_o(uart_rx_valid),
    .rx_busy_o(uart_rx_busy),
    .rx_frame_error_o(uart_frame_error),
    .status_o(uart_status)
  );

  assign uart_tx_o = uart_tx;

