  // -------------------------------------------------------------------------
  // Supervisor decision boundary.  It is combinational while req_i is high,
  // so the FSM can classify a request in the same cycle it is accepted.
  // -------------------------------------------------------------------------
  besm6_service_dispatch u_dispatch (
    .clk(clk),
    .rst(rst),
    .clear_i(clear_i),
    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(profile_we_i),
    .profile_hosted_rst_i(profile_hosted_rst_i),
    .profile_hosted_o(profile_hosted_o),
    .service_present_i(service_present_i),
    .service_present_we_i(service_present_we_i),
    .service_present_rst_i(service_present_rst_i),
    .service_present_o(service_present_o),
    .hardware_service_mask_i(hardware_service_mask_i),
    .supervisor_ret_i(supervisor_ret_i),
    .privileged_o(privileged_o),
    .saved_privileged_o(saved_privileged_o),
    .xc_req_i(req_i),
    .xc_opcode_i(opcode_i),
    .xc_supervisor_i(xc_supervisor_i),
    .xc_privileged_i(xc_privileged_i),
    .xc_vector_valid_o(disp_vector_valid_raw),
    .xc_vector_o(disp_vector_raw),
    .service_select_o(disp_service_raw),
    .xc_trap_o(disp_trap),
    .fault_count_o(disp_fault_count),
    .fault_overflow_o(disp_fault_overflow),
    .fault_last_code_o(disp_fault_code)
  );

  assign dbg_arm_valid_o = d_arm_valid_q;
  assign dbg_arm_xfer_o  = d_arm_xfer_q;
  assign dbg_arm_print_o = d_arm_print_q;
  assign dbg_arm_mode_o  = d_arm_mode_q;
  assign dbg_arm_watch_o = d_arm_watch_q;
  assign dbg_arm_cont_o  = d_arm_cont_q;

