  // ---------------------------------------------------------------------
  // Shared bus.  Fetch/data addresses come from the translated MMU paddr.
  // ---------------------------------------------------------------------
  besm6_bus u_bus (
    .clk(clk),
    .rst(rst_cpu),
    .refresh_req_i(refresh_req_i),
    .refresh_ack_o(refresh_ack_o),

    .fetch_req_i(bus_fetch_req),
    .fetch_write_i(1'b0),
    .fetch_addr_i({9'd0, fetch_mmu_paddr}),
    .fetch_wdata_i(48'd0),
    .fetch_be_i(6'h3F),
    .fetch_size_i(2'b00),
    .fetch_ready_o(bus_fetch_ready),
    .fetch_rdata_o(bus_fetch_rdata),
    .fetch_error_o(bus_fetch_error),

    .data_req_i(bus_data_req),
    .data_write_i(cpu_mem_write),
    .data_addr_i({9'd0, data_mmu_paddr}),
    .data_wdata_i(cpu_mem_wdata),
    .data_be_i(cpu_mem_be),
    .data_size_i(cpu_mem_size),
    .data_ready_o(bus_data_ready),
    .data_rdata_o(bus_data_rdata),
    .data_error_o(bus_data_error),

    .service_req_i(service_req),
    .service_write_i(service_write),
    .service_addr_i(service_addr),
    .service_wdata_i(service_wdata),
    .service_be_i(service_be),
    .service_size_i(service_size),
    .service_ready_o(service_ready),
    .service_rdata_o(service_rdata),
    .service_error_o(service_error),

    .mc_req_o(mc_req),
    .mc_write_o(mc_write),
    .mc_addr_o(mc_addr),
    .mc_wdata_o(mc_wdata),
    .mc_be_o(mc_be),
    .mc_size_o(mc_size),
    .mc_src_o(mc_src),
    .mc_ready_i(mc_ready),
    .mc_rdata_i(mc_rdata),
    .mc_error_i(mc_error)
  );

  assign mc_fetch_req = mc_req && (mc_src == MC_SRC_FETCH);
  assign mc_data_req  = mc_req && (mc_src != MC_SRC_FETCH);

  assign mc_ready = (mc_src == MC_SRC_FETCH) ? mc_fetch_ready : mc_data_ready;
  assign mc_rdata = (mc_src == MC_SRC_FETCH) ? mc_fetch_rdata : mc_data_rdata;
  assign mc_error = (mc_src == MC_SRC_FETCH) ? mc_fetch_error : mc_data_error;

  besm6_mem_controller #(.ADDR_W(PHYS_ADDR_W)) u_mc (
    .clk(clk),
    .rst(rst_mem),
    .clear_i(clear_i),

    .data_req_i(mc_data_req),
    .data_write_i(mc_write),
    .data_addr_i(mc_addr),
    .data_wdata_i(mc_wdata),
    .data_be_i(mc_be),
    .data_size_i(mc_size),
    .data_ready_o(mc_data_ready),
    .data_rdata_o(mc_data_rdata),
    .data_error_o(mc_data_error),

    .fetch_req_i(mc_fetch_req),
    .fetch_addr_i(mc_addr),
    .fetch_ready_o(mc_fetch_ready),
    .fetch_rdata_o(mc_fetch_rdata),
    .fetch_error_o(mc_fetch_error),

    .mem_req_o(sram_req_o),
    .mem_write_o(sram_write_o),
    .mem_addr_o(sram_addr_o),
    .mem_wdata_o(sram_wdata_o),
    .mem_be_o(sram_be_o),
    .mem_ready_i(sram_ready_i),
    .mem_rdata_i(sram_rdata_i),
    .mem_error_i(sram_error_i),

    .page_write_protect_i(1'b0),
    .refresh_busy_i(dram_refresh_busy_i),
    .page_index_o(page_index_o),
    .page_fault_o(page_fault_o),
    .write_error_o(write_error_o)
  );

