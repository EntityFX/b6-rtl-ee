  // ---------------------------------------------------------------------
  // Supervisor policy/status.  Decisions are observational, as in
  // besm6_soc_top; the hosted wrapper owns the CPU xc result handshake.
  // ---------------------------------------------------------------------
  assign current_privileged = privileged_i | irq_supervisor_o;

  besm6_supervisor u_sup (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),

    .profile_hosted_i(sup_profile_hosted_i),
    .profile_we_i(1'b1),
    .profile_hosted_o(sup_profile_hosted_o),

    .supervisor_ret_i(sup_ret_pulse),
    .privileged_o(sup_privileged_o),
    .saved_privileged_o(sup_saved_privileged_o),

    .xc_req_i(xc_req),
    .xc_opcode_i(xc_opcode),
    .xc_supervisor_i(xc_supervisor),
    .xc_privileged_i(xc_privileged),

    .xc_vector_valid_o(sup_xc_vector_valid_o),
    .xc_vector_o(sup_xc_vector_o),
    .service_select_o(sup_service_select_o),
    .xc_trap_o(sup_xc_trap_o),

    .service_present_i(sup_service_present_i),
    .service_present_we_i(1'b1),
    .service_present_o(sup_service_present_o),
    .hardware_service_mask_i(hardware_service_mask_i),

    .fault_we_i(1'b0),
    .fault_code_i(4'd0),
    .fault_opcode_i(7'd0),
    .fault_vector_i(9'd0),
    .fault_addr_i(15'd0),
    .fault_privileged_i(1'b0),
    .fault_index_i(2'd0),
    .fault_log_o(),
    .fault_log_valid_o(),
    .fault_count_o(sup_fault_count_o),
    .fault_overflow_o(sup_fault_overflow_o),
    .fault_last_code_o(sup_fault_last_code_o)
  );

