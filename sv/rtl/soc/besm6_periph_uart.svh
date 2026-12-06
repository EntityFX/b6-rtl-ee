  // -------------------------------------------------------------------------
  // UART CSR block.  This is a register/status model; serial framing belongs
  // to the external UART block reached through the UART request window.
  // -------------------------------------------------------------------------
  logic uart_baud_we_c;
  logic uart_tx_we_c;
  logic uart_ctrl_we_c;
  logic uart_ctrl_clear_c;
  logic uart_rx_read_c;

  // Lane validity is enforced by csr_field_err_c; either of the two
  // implemented lanes may update the 16-bit divider.
  assign uart_baud_we_c = csr_we_c && (sel_c == SEL_UART) &&
                          (off_c == UART_BAUD);
  assign uart_tx_we_c = csr_we_c && (sel_c == SEL_UART) &&
                        (off_c == UART_TX) && be_i[0];
  assign uart_ctrl_we_c = csr_we_c && (sel_c == SEL_UART) &&
                          (off_c == UART_CONTROL) && be_i[0];
  assign uart_ctrl_clear_c = uart_ctrl_we_c && wdata_i[0];
  assign uart_rx_read_c = csr_re_c && (sel_c == SEL_UART) &&
                          (off_c == UART_RX);

  always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
      uart_baud_q        <= 16'd0;
      uart_tx_q          <= 8'd0;
      uart_rx_q          <= 8'd0;
      uart_tx_busy_q     <= 1'b0;
      uart_tx_cnt_q      <= 16'd0;
      uart_rx_valid_q    <= 1'b0;
      uart_frame_error_q <= 1'b0;
    end else begin
      if (uart_ctrl_clear_c) begin
        uart_tx_busy_q     <= 1'b0;
        uart_tx_cnt_q      <= 16'd0;
        uart_rx_q          <= 8'd0;
        uart_rx_valid_q    <= 1'b0;
        uart_frame_error_q <= 1'b0;
      end else begin
        if (uart_baud_we_c)
          // 16-bit field: field-specific merge of implemented lanes 0 and 1.
          uart_baud_q <= {
            be_i[1] ? wdata_i[15:8] : uart_baud_q[15:8],
            be_i[0] ? wdata_i[7:0]  : uart_baud_q[7:0]
          };

        if (uart_tx_we_c) begin
          uart_tx_q      <= wdata_i[7:0];
          uart_tx_busy_q <= 1'b1;
          // Keep a useful busy window even for a tiny programmed divider.
          uart_tx_cnt_q  <= (uart_baud_q > 16'd8) ? uart_baud_q : 16'd8;
        end else if (uart_tx_busy_q) begin
          if (uart_tx_cnt_q == 16'd0)
            uart_tx_busy_q <= 1'b0;
          else
            uart_tx_cnt_q <= uart_tx_cnt_q - 16'd1;
        end

        if (uart_rx_valid_i) begin
          uart_rx_q       <= uart_rx_data_i;
          uart_rx_valid_q <= 1'b1;
        end
        if (uart_rx_read_c)
          uart_rx_valid_q <= 1'b0;
      end
    end
  end

