  // ---------------------------------------------------------------------
  // Hosted services wrapper.  Service memory uses the service-bus master
  // selected above; media memory, chars and print lifecycle are exposed.
  // ---------------------------------------------------------------------
  besm6_xc_wrapper #(
    // The RTC (E50 067 DATE*, CTIME/STIME) derives its 10 Hz tick from this.
    .CLK_HZ(CLK_HZ),
    .ENABLE_MATH(ENABLE_MATH),
    .ENABLE_PRINT(ENABLE_PRINT),
    .ENABLE_MEDIA(ENABLE_MEDIA)
  ) u_xc (
    .clk(clk),
    .rst(rst_boot),
    .clear_i(clear_i),

    .profile_hosted_i(profile_hosted_i),
    .profile_we_i(1'b1),
    .profile_hosted_o(),
    .service_present_i(service_present_i),
    .service_present_we_i(1'b1),
    .service_present_o(),
    .hardware_service_mask_i(hardware_service_mask_i),
    .math_hw_mask_i(math_hw_mask_i),
    .math_hw_mask_we_i(math_hw_mask_we_i),
    .math_hw_mask_o(math_hw_mask_o),

    // See besm6_soc_full_top: the CPU's xc_supervisor_o is high for every
    // extracode, while the dispatcher's input is the narrower boundary class.
    // The six boundary opcodes never reach the wrapper, so tying this low is
    // the correct integration and keeps hosted *64 printing.
    .xc_supervisor_i(1'b0),
    .xc_privileged_i(xc_privileged),
    .supervisor_ret_i(sup_ret_pulse),
    .xc_vector_valid_o(xc_vector),
    .xc_vector_o(xc_vector_o),
    .xc_service_o(xc_service_o),
    .privileged_o(),
    .saved_privileged_o(),

    .req_i(xc_req),
    .opcode_i(xc_opcode),
    .ea_i(xc_ea),
    .m14_i(xc_m14),
    .a_i(xc_a),
    .r_i(xc_r),
    .m_flat_i(m_flat_o),

    .dbg_arm_valid_o(wr_dbg_arm_valid),
    .dbg_arm_xfer_o(wr_dbg_arm_xfer),
    .dbg_arm_print_o(dbg_arm_print_o),
    .dbg_arm_mode_o(wr_dbg_arm_mode),
    .dbg_arm_watch_o(wr_dbg_arm_watch),
    .dbg_arm_cont_o(wr_dbg_arm_cont),
    .dbg_k_i(k_o),
    .dbg_h_i(h_o),

    .done_o(xc_done),
    .a_o(xc_a_result),
    .a_we_o(xc_a_we),
    .r_o(xc_r_result),
    .r_we_o(xc_r_we),
    .halt_o(xc_halt),
    .trap_o(xc_trap),
    .unsupported_o(xc_unsupported),
    .intercept_set_o(xc_intercept_set),
    .busy_o(),

    .char_o(char_o),
    .char_we_o(char_we_o),

    .print_deferred_i(print_deferred_i),
    .print_finish_now_i(print_finish_now_i),
    .print_finished_o(print_finished_o),

    .mem_req_o(xc_mem_req),
    .mem_write_o(xc_mem_write),
    .mem_addr_o(xc_mem_addr),
    .mem_wdata_o(xc_mem_wdata),
    .mem_rdata_i(xc_mem_rdata),
    .mem_ready_i(xc_mem_ready),

    .media_config_we_i(media_config_we_i),
    .media_unit_i(media_unit_i),
    .media_tape_id_i(media_tape_id_i),
    .media_present_i(media_present_i),
    .media_writable_i(media_writable_i),

    .volume_query_req_o(volume_query_req_o),
    .volume_query_index_o(volume_query_index_o),
    .volume_query_ack_i(volume_query_ack_i),
    .volume_query_id_i(volume_query_id_i),
    .volume_query_present_i(volume_query_present_i),
    .volume_query_writable_i(volume_query_writable_i),
    .volume_attach_index_o(volume_attach_index_o),
    .volume_attach_unit_o(volume_attach_unit_o),
    .volume_attach_writable_o(volume_attach_writable_o),
    .file_req_o(file_req_o),
    .file_op_o(file_op_o),
    .file_disc_o(file_disc_o),
    .file_name_o(file_name_o),
    .file_unit_o(file_unit_o),
    .file_index_o(file_index_o),
    .file_zones_o(file_zones_o),
    .file_write_o(file_write_o),
    .file_ack_i(file_ack_i),
    .file_offset_i(file_offset_i),
    .file_error_i(file_error_i),
    .file_slot_i(file_slot_i),
    .file_slot_valid_i(file_slot_valid_i),
    .file_slot_zones_i(file_slot_zones_i),
    .release_pulse_o(release_pulse_o),
    .release_mask_o(release_mask_o),
    .attach_pulse_o(attach_pulse_o),
    .attach_mask_o(attach_mask_o),
    .attach_unit_o(attach_unit_o),
    .attach_slot_o(attach_slot_o),
    .attach_writable_o(attach_writable_o),
    .attach_kind_o(attach_kind_o),
    .attach_zero_o(attach_zero_o),

    .media_mem_rd_req_o(media_mem_rd_req_o),
    .media_mem_rd_addr_o(media_mem_rd_addr_o),
    .media_mem_rd_ready_i(media_mem_rd_ready_i),
    .media_mem_rd_rdata_i(media_mem_rd_rdata_i),
    .media_mem_rd_error_i(media_mem_rd_error_i),
    .media_mem_wr_req_o(media_mem_wr_req_o),
    .media_mem_wr_addr_o(media_mem_wr_addr_o),
    .media_mem_wr_wdata_o(media_mem_wr_wdata_o),
    .media_mem_wr_ready_i(media_mem_wr_ready_i),
    .media_mem_wr_error_i(media_mem_wr_error_i),

    .mmio_req_o(xc_mmio_req),
    .mmio_write_o(xc_mmio_write),
    .mmio_addr_o(xc_mmio_addr),
    .mmio_wdata_o(xc_mmio_wdata),
    .mmio_be_o(xc_mmio_be),
    .mmio_size_o(xc_mmio_size),
    .mmio_ready_i(xc_mmio_ready),
    .mmio_rdata_i(xc_mmio_rdata),
    .mmio_error_i(xc_mmio_error)
  );

  assign dbg_arm_valid_o = wr_dbg_arm_valid;
  assign dbg_arm_xfer_o  = wr_dbg_arm_xfer;
  assign dbg_arm_mode_o  = wr_dbg_arm_mode;
  assign dbg_arm_watch_o = wr_dbg_arm_watch;
  assign dbg_arm_cont_o  = wr_dbg_arm_cont;

  assign xc_req_o          = xc_req;
  assign xc_opcode_o       = xc_opcode;
  assign xc_ea_o           = xc_ea;
  assign xc_m14_o          = xc_m14;
  assign xc_a_o            = xc_a;
  assign xc_r_o            = xc_r;
  assign xc_return_k_o     = xc_return_k;
  assign xc_return_h_o     = xc_return_h;
  assign xc_supervisor_o   = xc_supervisor;
  assign xc_privileged_o   = xc_privileged;
  assign xc_vector_valid_o = xc_vector;
  assign sup_ret_o         = sup_ret_pulse;

