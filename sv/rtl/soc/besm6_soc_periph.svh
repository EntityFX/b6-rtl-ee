  // ---------------------------------------------------------------------
  // Peripheral bridge: sys_* CSR master, IRQ aggregate, real UART/timer.
  //
  // The external sys_* agent and the guest/supervisor *77 MMIO path share the
  // bridge's single slave port.  With no guest request the external path is
  // unchanged (static priority); the guest path has a starvation escape.
  // ---------------------------------------------------------------------
  besm6_guest_mmio u_guest_mmio (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),

    .req_i(sys_req_i),
    .write_i(sys_write_i),
    .addr_i(sys_addr_i),
    .wdata_i(sys_wdata_i),
    .be_i(sys_be_i),
    .size_i(sys_size_i),
    .ready_o(sys_ready_o),
    .rdata_o(sys_rdata_o),
    .error_o(sys_error_o),

    .guest_req_i(xc_mmio_req),
    .guest_write_i(xc_mmio_write),
    .guest_addr_i(xc_mmio_addr),
    .guest_wdata_i(xc_mmio_wdata),
    .guest_be_i(xc_mmio_be),
    .guest_size_i(xc_mmio_size),
    .guest_ready_o(xc_mmio_ready),
    .guest_rdata_o(xc_mmio_rdata),
    .guest_error_o(xc_mmio_error),

    .br_req_o(bridge_req),
    .br_write_o(bridge_write),
    .br_addr_o(bridge_addr),
    .br_wdata_o(bridge_wdata),
    .br_be_o(bridge_be),
    .br_size_o(bridge_size),
    .br_ready_i(bridge_ready),
    .br_rdata_i(bridge_rdata),
    .br_error_i(bridge_error),

    .owner_o(bridge_owner),
    .busy_o(bridge_busy),
    .grant_o(bridge_grant)
  );

  besm6_periph_bridge u_bridge (
    .clk(clk),
    .rst(rst_io),

    .req_i(bridge_req),
    .write_i(bridge_write),
    .addr_i(bridge_addr),
    .wdata_i(bridge_wdata),
    .be_i(bridge_be),
    .size_i(bridge_size),
    .ready_o(bridge_ready),
    .rdata_o(bridge_rdata),
    .error_o(bridge_error),

    .irq_src_i({7'd0, timer_irq}),
    .irq_o(bridge_irq),
    .irq_vector_o(bridge_irq_vector),

    .uart_rx_valid_i(uart_rx_valid),
    .uart_rx_data_i(uart_rx_data),

    // Math/print/media request windows are not attached in this top.
    .math_req_o(),
    .math_write_o(),
    .math_addr_o(),
    .math_wdata_o(),
    .math_done_i(1'b0),
    .math_rdata_i(48'd0),

    .print_req_o(),
    .print_write_o(),
    .print_addr_o(),
    .print_wdata_o(),
    .print_done_i(1'b0),
    .print_rdata_i(48'd0),

    .media_req_o(),
    .media_write_o(),
    .media_addr_o(),
    .media_wdata_o(),
    .media_done_i(1'b0),
    .media_rdata_i(48'd0),

    .uart_req_o(uart_req),
    .uart_write_o(uart_wr),
    .uart_addr_o(uart_addr),
    .uart_wdata_o(uart_wdata),
    .uart_done_i(uart_done),
    .uart_rdata_i(uart_rdata),

    .timer_req_o(timer_req),
    .timer_write_o(timer_wr),
    .timer_addr_o(timer_addr),
    .timer_wdata_o(timer_wdata),
    .timer_done_i(timer_done),
    .timer_rdata_i(timer_rdata),

    .periph_sel_o(periph_sel_o),
    .periph_busy_o(periph_busy_o)
  );

  assign periph_irq_o        = bridge_irq;
  assign periph_irq_vector_o = bridge_irq_vector;

